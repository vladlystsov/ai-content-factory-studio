import { useEffect, useRef, useState, type ReactNode } from "react";
import { createTrack, listAssets, type AssetItem, type ProjectManifest } from "../api";
import { AssetLibraryPanel } from "./AssetLibraryPanel";
import type { EditorDataSource } from "./adapter/editorDataSource";
import { errorText, fontsCatalog, importAssetFromUrl, resolveFont, searchFreesound, searchJamendo, searchWikimedia, type AssetLibraryCategory, type FontItem, type FootageItem, type FootagePatch, type LibraryItem } from "./editorApi";

const AUDIO_LIBRARY_CATEGORIES: AssetLibraryCategory[] = ["sounds", "music", "effects"];
const EFFECTS_LIBRARY_CATEGORIES: AssetLibraryCategory[] = ["effects"];
const FONTS_LIBRARY_CATEGORIES: AssetLibraryCategory[] = ["fonts"];

export type MediaBinProps = {
  projectId: string;
  manifest: ProjectManifest;
  dataSource: EditorDataSource;
  footage: FootageItem[];
  loading: boolean;
  error: string | null;
  refreshKey: number;
  onRefresh: () => void;
  onManifest: (manifest: ProjectManifest) => void;
  onChanged?: () => void;
};

function formatSeconds(value: number): string {
  return `${Math.max(0, value).toFixed(1)} с`;
}

function formatClock(value: number): string {
  const safe = Math.max(0, Math.round(value || 0));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function FootageThumb({ item }: { item: FootageItem }) {
  const [thumbFailed, setThumbFailed] = useState(false);
  if (item.thumb_url && !thumbFailed) {
    return (
      <img
        className="editor-footage-thumb"
        src={item.thumb_url}
        alt=""
        loading="lazy"
        onError={() => setThumbFailed(true)}
      />
    );
  }
  if (item.stream_url) {
    return <video className="editor-footage-thumb" src={item.stream_url} muted playsInline preload="metadata" />;
  }
  return <div className="editor-footage-thumb editor-footage-thumb-fallback" />;
}

export function MediaBin({
  projectId,
  manifest,
  dataSource,
  footage,
  loading,
  error,
  refreshKey,
  onRefresh,
  onManifest,
  onChanged,
}: MediaBinProps) {
  const [fonts, setFonts] = useState<FontItem[]>([]);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [busyAsset, setBusyAsset] = useState<string | null>(null);
  const uploadRef = useRef<HTMLInputElement | null>(null);
  const [category, setCategory] = useState<"project" | "video" | "audio" | "subtitles" | "effects" | "fonts">("project");
  const [importUrl, setImportUrl] = useState("");
  const [importingUrl, setImportingUrl] = useState(false);
  const [libQuery, setLibQuery] = useState("nature vertical");
  const [libKind, setLibKind] = useState<"video" | "image">("video");
  const [libProvider, setLibProvider] = useState<"wikimedia" | "freesound" | "jamendo">("wikimedia");
  const [libLicense, setLibLicense] = useState<"any"|"cc0"|"cc-by"|"cc-by-nc">("any");
  const [libItems, setLibItems] = useState<LibraryItem[]>([]);
  const [libLoading, setLibLoading] = useState(false);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [recentLib, setRecentLib] = useState<LibraryItem[]>(() => {
    try { const raw = localStorage.getItem(`acf_recent_lib_${projectId}`); const v = raw ? JSON.parse(raw) : []; return Array.isArray(v) ? v.slice(0,12) : []; } catch { return []; }
  });

  const autoMoodKeyRef = useRef<string>("");
  useEffect(() => {
    const mood = (manifest.track?.mood || "").toLowerCase().trim();
    if (!mood) return;
    if (category !== "audio" && category !== "video") return;
    const key = `${projectId}|${category}|${mood}`;
    if (autoMoodKeyRef.current === key) return;
    if (libItems.length > 0 || libLoading) return;
    autoMoodKeyRef.current = key;
    const q = category === "video"
      ? (mood === "calm" ? "nature calm landscape" : mood === "energetic" ? "city night motion" : mood === "dark" ? "dark clouds night" : mood === "happy" ? "sunny nature" : "cinematic landscape")
      : (mood === "calm" ? "ambient calm" : mood === "energetic" ? "upbeat energetic" : mood === "dark" ? "dark cinematic" : mood === "sad" || mood === "melancholic" ? "sad emotional piano" : mood === "happy" ? "happy upbeat" : "cinematic ambient");
    const provider = category === "video" ? "wikimedia" : "jamendo";
    void handleLibrarySearch({ q, provider, kind: "video" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [category, manifest.track?.mood, projectId]);
  const [fontCatalog, setFontCatalog] = useState<Array<{family:string}>>([]);
  const [fontBusy, setFontBusy] = useState<string | null>(null);
  const [audioAssets, setAudioAssets] = useState<AssetItem[]>([]);

  useEffect(() => {
    let cancelled = false;
    void dataSource
      .listFonts()
      .then((items) => { if (!cancelled) setFonts(items); })
      .catch(() => { if (!cancelled) setFonts([]); });
    return () => { cancelled = true; };
  }, [dataSource, refreshKey]);

  useEffect(() => {
    let cancelled = false;
    void fontsCatalog().then((items) => { if (!cancelled) setFontCatalog(items); }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    void listAssets(projectId).then((items) => { if (!cancelled) setAudioAssets(items.filter((a) => a.kind === "audio")); }).catch(() => { if (!cancelled) setAudioAssets([]); });
    return () => { cancelled = true; };
  }, [projectId, refreshKey]);

  useEffect(() => {
    if (fontCatalog.length === 0) return;
    const families = fontCatalog.map((f) => `family=${encodeURIComponent(f.family).replace(/%20/g, "+")}`).join("&");
    const href = `https://fonts.googleapis.com/css2?${families}&display=swap`;
    const id = "acf-font-catalog-preview";
    let link = document.getElementById(id) as HTMLLinkElement | null;
    if (!link) { link = document.createElement("link"); link.id = id; link.rel = "stylesheet"; document.head.appendChild(link); }
    link.href = href;
  }, [fontCatalog]);

  async function handleUpload(file: File): Promise<void> {
    if (uploading) return;
    setUploading(true); setActionError(null); setNotice(null);
    try {
      const result = await dataSource.uploadVideo(projectId, file);
      if (result.manifest) onManifest(result.manifest);
      setNotice(result.deduped ? "Видео уже было в пуле" : `Загружено: ${result.item.name}`);
      onChanged?.();
      onRefresh();
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setUploading(false);
    }
  }

  async function handleImportUrl(): Promise<void> {
    const url = importUrl.trim();
    if (!url || importingUrl) return;
    setImportingUrl(true); setActionError(null); setNotice(null);
    try {
      const result = await importAssetFromUrl(projectId, { url });
      if (result.manifest) onManifest(result.manifest);
      setNotice(result.deduped ? "Файл уже был в проекте" : `Импортировано: ${result.asset.original_name || result.asset.id}`);
      setImportUrl("");
      onChanged?.();
      onRefresh();
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setImportingUrl(false);
    }
  }

  async function handleLibrarySearch(override?: { q?: string; provider?: "wikimedia"|"freesound"|"jamendo"; kind?: "video"|"image" }): Promise<void> {
    const q = (override?.q ?? libQuery).trim();
    const provider = override?.provider ?? libProvider;
    const kind = override?.kind ?? libKind;
    if (!q || libLoading) return;
    if (override?.q) setLibQuery(override.q);
    if (override?.provider) setLibProvider(override.provider);
    setLibLoading(true); setActionError(null);
    try {
      if (provider === "freesound") {
        const r = await searchFreesound(q, 18, libLicense);
        setLibItems(r.items ?? []);
        if (r.error) setActionError(r.error);
        else if ((r.items ?? []).length === 0) setNotice("Ничего не найдено.");
      } else if (provider === "jamendo") {
        const r = await searchJamendo(q, 18);
        setLibItems(r.items ?? []);
        if (r.error) setActionError(r.error);
        else if ((r.items ?? []).length === 0) setNotice("Ничего не найдено.");
      } else {
        const items = await searchWikimedia(q, kind, 18);
        setLibItems(items);
        if (items.length === 0) setNotice("Ничего не найдено. Попробуйте другой запрос.");
      }
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setLibLoading(false);
    }
  }

  function rememberRecentLib(item: LibraryItem): void {
    setRecentLib((prev) => {
      const next = [item, ...prev.filter((x) => !(x.provider === item.provider && x.id === item.id))].slice(0, 12);
      try { localStorage.setItem(`acf_recent_lib_${projectId}`, JSON.stringify(next)); } catch {}
      return next;
    });
  }

  async function importLibraryItem(item: LibraryItem): Promise<void> {
    if (!item.preview_url && !item.source_url) return;
    setImportingUrl(true); setActionError(null); setNotice(null);
    try {
      const url = item.preview_url || item.source_url || "";
      const result = await importAssetFromUrl(projectId, { url, kind: item.kind, filename: item.title });
      if (result.manifest) onManifest(result.manifest);
      rememberRecentLib(item);
      setNotice(`Импортировано: ${item.title}`);
      onChanged?.();
      onRefresh();
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setImportingUrl(false);
    }
  }

  async function handleImportFontFamily(family: string): Promise<void> {
    if (fontBusy) return;
    setFontBusy(family); setActionError(null); setNotice(null);
    try {
      const resolved = await resolveFont(family);
      const variant = resolved.variants?.[0];
      if (!variant?.url) throw new Error(resolved.error || "Не удалось получить файл шрифта");
      const result = await importAssetFromUrl(projectId, { url: variant.url, kind: "font", filename: variant.name || `${family}.ttf` });
      if (result.manifest) onManifest(result.manifest);
      setNotice(`Шрифт импортирован: ${family}`);
      onRefresh();
      onChanged?.();
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setFontBusy(null);
    }
  }

  function handleLibraryImported(nextManifest: ProjectManifest | null): void {
    if (nextManifest) onManifest(nextManifest);
    onRefresh();
    onChanged?.();
  }

  async function handleUseAsTrack(asset: AssetItem): Promise<void> {
    setActionError(null); setNotice(null);
    try {
      const created = await createTrack(projectId, { asset_id: asset.id });
      if (created.manifest) onManifest(created.manifest);
      setNotice(`Активный трек: ${created.track.title || asset.original_name}`);
      onRefresh();
      onChanged?.();
    } catch (err) {
      setActionError(errorText(err));
    }
  }

  async function handleAnalyze(): Promise<void> {
    if (analyzing) return;
    setAnalyzing(true); setActionError(null); setNotice(null);
    try {
      const job = await dataSource.analyzeFootage(projectId, { force: true });
      if (job.status !== "done") throw new Error(job.error || `Анализ футажей завершился: ${job.status}`);
      setNotice("Анализ футажей выполнен");
      onRefresh();
      onChanged?.();
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setAnalyzing(false);
    }
  }

  async function toggleFlag(item: FootageItem, key: "favorite" | "excluded" | "locked"): Promise<void> {
    if (busyAsset) return;
    setBusyAsset(item.asset_id); setActionError(null); setNotice(null);
    try {
      const patch: FootagePatch = {};
      patch[key] = !item[key];
      await dataSource.patchFootage(projectId, item.asset_id, patch);
      onRefresh();
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setBusyAsset(null);
    }
  }

  const track = manifest.track;
  const families = Array.from(new Set(fonts.map((font) => font.family)));
  const analyzedCount = footage.filter((item) => item.analyzed).length;
  const shownError = actionError ?? error;
    const categories: Array<{ id: typeof category; label: string; icon: ReactNode }> = [
    { id: "project", label: "Этот проект", icon: (<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M4 5h5v4H4zM11 5h5v4h-5zM4 11h5v4H4zM11 11h5v4h-5z" fill="none" stroke="currentColor" strokeWidth="1.4"/></svg>) },
    { id: "video", label: "Видео", icon: (<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><rect x="3" y="4.5" width="14" height="11" rx="2" fill="none" stroke="currentColor" strokeWidth="1.5"/><path d="M8 8l4 2.5L8 13z" fill="currentColor"/></svg>) },
    { id: "audio", label: "Аудио", icon: (<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M8.5 14.2V5.8l7-1.4v8" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/><circle cx="7.2" cy="14.2" r="1.3" fill="currentColor"/><circle cx="14.2" cy="12.8" r="1.3" fill="currentColor"/></svg>) },
    { id: "subtitles", label: "Текст", icon: (<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M5 5.5h10M10 5.5v9.5M7.5 15h5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"/></svg>) },
    { id: "effects", label: "Эффекты", icon: (<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M10 3.5l1.4 3.9 3.9 1.4-3.9 1.4L10 14.1l-1.4-3.9-3.9-1.4 3.9-1.4z" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round"/><path d="M14.8 11.2l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z" fill="currentColor"/></svg>) },
    { id: "fonts", label: "Шрифты", icon: (<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M4 15.5 8.4 5h1.2L14 15.5M6.2 12h5.8" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"/></svg>) },
  ];

  return (
    <div className="editor-media" aria-label="Медиа">
      <div className="editor-panel-head editor-panel-head-row">
        <span>Медиа</span>
        {dataSource.mock && <span className="editor-badge editor-badge-demo">demo</span>}
      </div>

      <div className="editor-media-layout">
        <div className="editor-media-rail" role="tablist" aria-label="Категории медиа" aria-orientation="vertical">
          {categories.map((c) => (
            <button
              key={c.id}
              type="button"
              role="tab"
              aria-selected={category === c.id}
              className={"editor-cat-btn editor-cat-rail-btn" + (category === c.id ? " is-active" : "")}
              onClick={() => setCategory(c.id)}
              title={c.label}
            >
              <span className="editor-cat-icon">{c.icon}</span>
              <span className="editor-cat-label">{c.label}</span>
            </button>
          ))}
        </div>
        <div className="editor-media-content">

        {category === "project" && (
          <div className="editor-section">
            <div className="editor-section-title">Элементы проекта</div>
            <div className="editor-placeholder-muted" style={{fontSize:11, marginBottom:8}}>Все медиа проекта. Перетаскивайте на таймлайн для повторного использования.</div>
            <div className="editor-section-title">Видео / Фото ({footage.length})</div>
            {footage.length === 0 ? <div className="editor-placeholder-muted" style={{fontSize:11, marginBottom:8}}>Нет видео.</div> : (
              <div className="editor-lib-grid">
                {footage.slice(0, 24).map((item) => (
                  <div key={item.asset_id} className="editor-lib-card" draggable title={item.name} onDragStart={(e) => {
                    e.dataTransfer.setData("application/x-acf-asset", JSON.stringify({ kind: "video", assetId: item.asset_id, name: item.name }));
                    e.dataTransfer.effectAllowed = "copy";
                  }}>
                    <div className="editor-lib-thumb" style={{position:"relative"}}>
                      {item.thumb_url ? <img src={item.thumb_url} alt="" loading="lazy" /> : <div className="editor-footage-thumb-fallback">▣</div>}
                    </div>
                    <div className="editor-lib-meta"><div className="editor-lib-title">{item.name}</div><div className="editor-lib-sub">video{item.duration_sec ? ` · ${Math.round(item.duration_sec)}s` : ""}</div></div>
                  </div>
                ))}
              </div>
            )}
            <div className="editor-section-title" style={{marginTop:10}}>Аудио ({audioAssets.length})</div>
            {audioAssets.length === 0 ? <div className="editor-placeholder-muted" style={{fontSize:11, marginBottom:8}}>Нет аудио.</div> : (
              <div className="editor-lib-grid">
                {audioAssets.slice(0, 24).map((asset) => (
                  <div key={asset.id} className="editor-lib-card" draggable title={asset.original_name} onDragStart={(e) => {
                    e.dataTransfer.setData("application/x-acf-asset", JSON.stringify({ kind: "audio", assetId: asset.id, name: asset.original_name }));
                    e.dataTransfer.effectAllowed = "copy";
                  }}>
                    <div className="editor-lib-thumb"><div className="editor-footage-thumb-fallback">♪</div></div>
                    <div className="editor-lib-meta"><div className="editor-lib-title">{asset.original_name}</div><div className="editor-lib-sub">audio{asset.duration_sec ? ` · ${Math.round(asset.duration_sec)}s` : ""}</div></div>
                  </div>
                ))}
              </div>
            )}
            <div className="editor-section-title" style={{marginTop:10}}>Шрифты ({Array.from(new Set(fonts.map((f)=>f.family))).length})</div>
            {fonts.length === 0 ? <div className="editor-placeholder-muted" style={{fontSize:11}}>Нет шрифтов.</div> : (
              <div className="editor-lib-grid">
                {Array.from(new Set(fonts.map((f)=>f.family))).slice(0, 18).map((family) => (
                  <div key={family} className="editor-lib-card" title={family}>
                    <div className="editor-lib-thumb"><div className="editor-recent-thumb-font" style={{width:"100%",height:"100%",display:"flex",alignItems:"center",justifyContent:"center"}}><span style={{fontFamily: family}}>Aa</span></div></div>
                    <div className="editor-lib-meta"><div className="editor-lib-title">{family}</div><div className="editor-lib-sub">font</div></div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {category === "audio" && (
        <div className="editor-section">
          <div className="editor-section-title">Активный трек</div>
          <div className="editor-placeholder-card">
            <strong>{track?.title || "Трек не выбран"}</strong>
            <span>
              {track?.artist || "—"}
              {track?.duration_sec ? ` · ${Math.round(track.duration_sec)} с` : ""}
            </span>
          </div>

          <div className="editor-section-title" style={{marginTop:10}}>Аудио-ассеты (перетащите на таймлайн)</div>
          {audioAssets.length === 0 ? (
            <div className="editor-placeholder-card editor-placeholder-muted">Аудио-ассетов пока нет.</div>
          ) : (
            <div className="editor-footage-list">
              {audioAssets.map((asset) => (
                <article
                  key={asset.id}
                  className="editor-footage-card"
                  draggable
                  onDragStart={(e) => {
                    e.dataTransfer.setData("application/x-acf-asset", JSON.stringify({ kind: "audio", assetId: asset.id, name: asset.original_name }));
                    e.dataTransfer.effectAllowed = "copy";
                  }}
                  title="Перетащите на таймлайн или сделайте активным треком"
                >
                  <div className="editor-footage-body">
                    <div className="editor-footage-name" title={asset.original_name}>{asset.original_name}</div>
                    <div className="editor-footage-meta"><span>{asset.mime || "audio"}</span>{asset.duration_sec ? <span>{Math.round(asset.duration_sec)}с</span> : null}</div>
                    <div className="editor-footage-actions">
                      <button type="button" className="editor-chip-btn" onClick={() => void handleUseAsTrack(asset)}>Сделать треком</button>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          )}

                    {audioAssets.length > 0 && (
            <div className="editor-recent-block">
              <div className="editor-section-title">Недавние аудио</div>
              <div className="editor-recent-strip">
                {audioAssets.slice(0, 6).map((asset) => (
                  <div key={asset.id} className="editor-recent-card" title={asset.original_name} draggable onDragStart={(e) => {
                    e.dataTransfer.setData("application/x-acf-asset", JSON.stringify({ kind: "audio", assetId: asset.id, name: asset.original_name }));
                    e.dataTransfer.effectAllowed = "copy";
                  }}>
                    <div className="editor-recent-thumb editor-recent-thumb-audio"><span>♪</span></div>
                    <div className="editor-recent-name">{asset.original_name}</div>
                    <div className="editor-recent-meta">{asset.duration_sec ? `${Math.round(asset.duration_sec)}s` : "audio"}</div>
                  </div>
                ))}
              </div>
            </div>
          )}
          <div className="editor-import-box">
            <div className="editor-section-title">Поиск внешнего аудио (Freesound / Jamendo)</div>
            <div className="editor-import-row">
              <input value={libQuery} onChange={(e) => setLibQuery(e.target.value)} placeholder="Поиск (например: whoosh, ambient, piano)" />
              <select value={libProvider} onChange={(e) => setLibProvider(e.target.value as "wikimedia"|"freesound"|"jamendo")}>
                <option value="freesound">Freesound (SFX)</option>
                <option value="jamendo">Jamendo (Music)</option>
                <option value="wikimedia">Wikimedia</option>
              </select>
              <button type="button" className="editor-chip-btn" disabled={libLoading || !libQuery.trim()} onClick={() => void handleLibrarySearch()}>{libLoading ? "..." : "Найти"}</button>
            </div>
            <div className="editor-lib-grid">
              {libItems.filter((i) => i.kind === "audio" || libProvider === "freesound" || libProvider === "jamendo").map((item) => (
                <div key={`${item.provider}-${item.id}`} className="editor-lib-card" draggable onDragStart={(e) => {
                  const url = item.preview_url || item.source_url || "";
                  e.dataTransfer.setData("application/x-acf-library-item", JSON.stringify({ url, kind: item.kind, name: item.title }));
                  e.dataTransfer.effectAllowed = "copy";
                }} title={item.title}>
                  <div className="editor-lib-thumb">
                    {item.thumb_url ? <img src={item.thumb_url} alt="" loading="lazy" /> : <div className="editor-footage-thumb-fallback" />}
                  </div>
                  <div className="editor-lib-meta">
                    <div className="editor-lib-title">{item.title}</div>
                    <div className="editor-lib-sub">{item.provider}{item.duration_sec ? ` · ${Math.round(item.duration_sec)}s` : ""}</div>
                  </div>
                  <button type="button" className="editor-lib-add" disabled={importingUrl} onClick={() => void importLibraryItem(item)} title="Импортировать в проект">+</button>
                </div>
              ))}
            </div>
            <div className="editor-placeholder-muted" style={{fontSize:11, marginTop:8}}>
              Для Freesound нужен ACF_FREESOUND_API_KEY, для Jamendo — ACF_JAMENDO_CLIENT_ID. Wikimedia работает без ключа. После изменения .env перезапустите backend.
            </div>
          </div>
          <div className="editor-import-box">
            <div className="editor-section-title">Внешнее аудио (Freesound / Jamendo / Wikimedia)</div>
            <div className="editor-import-row">
              <input value={libQuery} onChange={(e) => setLibQuery(e.target.value)} placeholder="Поиск (whoosh, ambient, piano...)" />
              <select value={libProvider} onChange={(e) => setLibProvider(e.target.value as "wikimedia"|"freesound"|"jamendo")}>
                <option value="freesound">Freesound (SFX)</option>
                <option value="jamendo">Jamendo (Music)</option>
                <option value="wikimedia">Wikimedia</option>
              </select>
              {libProvider === "freesound" && (
                <select value={libLicense} onChange={(e) => setLibLicense(e.target.value as any)}>
                  <option value="any">Любая лицензия</option>
                  <option value="cc0">CC0</option>
                  <option value="cc-by">CC-BY</option>
                  <option value="cc-by-nc">CC-BY-NC</option>
                </select>
              )}
              <button type="button" className="editor-chip-btn" disabled={libLoading || !libQuery.trim()} onClick={() => void handleLibrarySearch()}>{libLoading ? "..." : "Найти"}</button>
            </div>
            {previewUrl && (
              <div style={{marginBottom:8}}>
                <audio controls autoPlay src={previewUrl} style={{width:"100%", height:28}} onEnded={() => setPreviewUrl(null)} />
              </div>
            )}
            {manifest.track?.mood && (
              <div className="editor-placeholder-muted" style={{fontSize:11, marginBottom:8, display:"flex", gap:8, alignItems:"center", flexWrap:"wrap"}}>
                <span>Настроение: <strong>{manifest.track.mood}</strong></span>
                <button type="button" className="editor-chip-btn" onClick={() => {
                  const mood = (manifest.track?.mood || "").toLowerCase();
                  const q = mood === "calm" ? "ambient calm" : mood === "energetic" ? "upbeat energetic" : mood === "dark" ? "dark cinematic" : mood === "sad" || mood === "melancholic" ? "sad emotional piano" : mood === "happy" ? "happy upbeat" : "cinematic ambient";
                  void handleLibrarySearch({ q, provider: "jamendo" });
                }}>Подобрать музыку</button>
                <button type="button" className="editor-chip-btn" onClick={() => {
                  const mood = (manifest.track?.mood || "").toLowerCase();
                  const q = mood === "calm" ? "soft wind" : mood === "energetic" ? "impact whoosh" : mood === "dark" ? "drone suspense" : "cinematic whoosh";
                  void handleLibrarySearch({ q, provider: "freesound" });
                }}>Подобрать SFX</button>
              </div>
            )}
            <div className="editor-lib-grid">
              {libItems.filter((i) => i.kind === "audio" || libProvider === "freesound" || libProvider === "jamendo").map((item) => (
                <div key={`${item.provider}-${item.id}`} className="editor-lib-card" draggable onDragStart={(e) => {
                  const url = item.preview_url || item.source_url || "";
                  e.dataTransfer.setData("application/x-acf-library-item", JSON.stringify({ url, kind: item.kind, name: item.title }));
                  e.dataTransfer.effectAllowed = "copy";
                  rememberRecentLib(item);
                }} title={item.title}>
                  <div className="editor-lib-thumb" style={{position:"relative"}}>
                    {item.thumb_url ? <img src={item.thumb_url} alt="" loading="lazy" /> : <div className="editor-footage-thumb-fallback">{item.kind === "audio" ? "♪" : "▣"}</div>}
                    {item.preview_url && (
                      <button type="button" className="editor-lib-play" onClick={(e) => { e.preventDefault(); e.stopPropagation(); setPreviewUrl((cur) => cur === item.preview_url ? null : (item.preview_url || null)); }} aria-label="Предпросмотр">{previewUrl === item.preview_url ? "■" : "▶"}</button>
                    )}
                  </div>
                  <div className="editor-lib-meta">
                    <div className="editor-lib-title">{item.title}</div>
                    <div className="editor-lib-sub">{item.provider}{item.duration_sec ? ` · ${Math.round(item.duration_sec)}s` : ""}</div>
                  </div>
                  <button type="button" className="editor-lib-add" disabled={importingUrl} onClick={() => void importLibraryItem(item)} title="Импортировать в проект">+</button>
                </div>
              ))}
            </div>
            {recentLib.length > 0 && (
              <div style={{marginTop:10}}>
                <div className="editor-section-title">Недавно использованные (внешние)</div>
                <div className="editor-lib-grid">
                  {recentLib.slice(0, 6).map((item) => (
                    <div key={`recent-${item.provider}-${item.id}`} className="editor-lib-card" draggable onDragStart={(e) => {
                      const url = item.preview_url || item.source_url || "";
                      e.dataTransfer.setData("application/x-acf-library-item", JSON.stringify({ url, kind: item.kind, name: item.title }));
                      e.dataTransfer.effectAllowed = "copy";
                    }} title={item.title}>
                      <div className="editor-lib-thumb" style={{position:"relative"}}>
                        {item.thumb_url ? <img src={item.thumb_url} alt="" loading="lazy" /> : <div className="editor-footage-thumb-fallback">{item.kind === "audio" ? "♪" : "▣"}</div>}
                      </div>
                      <div className="editor-lib-meta"><div className="editor-lib-title">{item.title}</div><div className="editor-lib-sub">{item.provider}</div></div>
                    </div>
                  ))}
                </div>
              </div>
            )}
            <div className="editor-placeholder-muted" style={{fontSize:11, marginTop:8}}>
              Freesound: нужен ACF_FREESOUND_API_KEY. Jamendo: ACF_JAMENDO_CLIENT_ID. Wikimedia — без ключа. После изменения .env перезапустите backend.
            </div>
          </div>
<AssetLibraryPanel
            projectId={projectId}
            categories={AUDIO_LIBRARY_CATEGORIES}
            title="Библиотека ассетов: звуки и эффекты"
            onImported={handleLibraryImported}
          />

          <div className="editor-import-box" style={{marginTop:10}}>
            <div className="editor-section-title">Импорт аудио по URL</div>
            <div className="editor-import-row">
              <input value={importUrl} onChange={(e) => setImportUrl(e.target.value)} placeholder="https://... (.mp3/.wav/...)" />
              <button type="button" className="editor-chip-btn" disabled={importingUrl || !importUrl.trim()} onClick={() => void handleImportUrl()}>{importingUrl ? "..." : "Импорт"}</button>
            </div>
          </div>
        </div>
      )}

      {category === "video" && (
        <div className="editor-section">
          <div className="editor-section-title editor-section-title-row">
            <span>Видео-пул · {footage.length}{footage.length > 0 ? ` (${analyzedCount} проанализировано)` : ""}</span>
          </div>

          {footage.length > 0 && (
            <div className="editor-recent-block">
              <div className="editor-section-title">Недавние / Рекомендуемые</div>
              <div className="editor-recent-strip">
                {footage.slice(0, 6).map((item) => (
                  <div key={item.asset_id} className="editor-recent-card" title={item.name} draggable onDragStart={(e) => {
                    e.dataTransfer.setData("application/x-acf-asset", JSON.stringify({ kind: "video", assetId: item.asset_id, name: item.name }));
                    e.dataTransfer.effectAllowed = "copy";
                  }}>
                    <div className="editor-recent-thumb">{item.thumb_url ? <img src={item.thumb_url} alt="" loading="lazy" /> : <div className="editor-footage-thumb-fallback" />}</div>
                    <div className="editor-recent-name">{item.name}</div>
                    <div className="editor-recent-meta">{item.duration_sec ? `${Math.round(item.duration_sec)}s` : "video"}</div>
                  </div>
                ))}
              </div>
            </div>
          )}
          <div className="editor-import-box">
            <div className="editor-section-title">Импорт по URL</div>
            <div className="editor-import-row">
              <input value={importUrl} onChange={(e) => setImportUrl(e.target.value)} placeholder="https://... (видео/изображение/аудио)" />
              <button type="button" className="editor-chip-btn" disabled={importingUrl || !importUrl.trim()} onClick={() => void handleImportUrl()}>{importingUrl ? "..." : "Импорт"}</button>
            </div>
            <div className="editor-placeholder-muted" style={{fontSize:11, marginBottom:8}}>Подходит для прямых ссылок на файл. Для стоков: откройте каталог, скачайте файл или скопируйте прямую ссылку.</div>
            <div className="editor-media-actions">
              <a className="editor-chip-btn" href="https://mixkit.co/free-stock-video/" target="_blank" rel="noreferrer">Mixkit</a>
              <a className="editor-chip-btn" href="https://coverr.co/" target="_blank" rel="noreferrer">Coverr</a>
              <a className="editor-chip-btn" href="https://www.videezy.com/" target="_blank" rel="noreferrer">Videezy</a>
              <a className="editor-chip-btn" href="https://commons.wikimedia.org/wiki/Category:Videos" target="_blank" rel="noreferrer">Wikimedia</a>
            </div>
          </div>

          <div className="editor-import-box">
            <div className="editor-section-title">Библиотека медиа (Wikimedia / Freesound / Jamendo)</div>
            <div className="editor-import-row">
              <input value={libQuery} onChange={(e) => setLibQuery(e.target.value)} placeholder="Поиск (например: city night, whoosh, ambient)" />
              <select value={libProvider} onChange={(e) => setLibProvider(e.target.value as "wikimedia"|"freesound"|"jamendo")}>
                <option value="wikimedia">Wikimedia</option>
                <option value="freesound">Freesound (SFX)</option>
                <option value="jamendo">Jamendo (Music)</option>
              </select>
              {libProvider === "freesound" && (
                <select value={libLicense} onChange={(e) => setLibLicense(e.target.value as any)}>
                  <option value="any">Любая лицензия</option>
                  <option value="cc0">CC0</option>
                  <option value="cc-by">CC-BY</option>
                  <option value="cc-by-nc">CC-BY-NC</option>
                </select>
              )}
              {libProvider === "wikimedia" && (
                <select value={libKind} onChange={(e) => setLibKind(e.target.value as "video"|"image")}>
                  <option value="video">Видео</option>
                  <option value="image">Фото</option>
                </select>
              )}
              <button type="button" className="editor-chip-btn" disabled={libLoading || !libQuery.trim()} onClick={() => void handleLibrarySearch()}>{libLoading ? "..." : "Найти"}</button>
            </div>
            {previewUrl && (
              <div style={{marginBottom:8}}>
                <audio controls autoPlay src={previewUrl} style={{width:"100%", height:28}} onEnded={() => setPreviewUrl(null)} />
              </div>
            )}
            <div className="editor-lib-grid">
              {libItems.map((item) => (
                <div key={`${item.provider}-${item.id}`} className="editor-lib-card" draggable onDragStart={(e) => {
                  const url = item.preview_url || item.source_url || "";
                  e.dataTransfer.setData("application/x-acf-library-item", JSON.stringify({ url, kind: item.kind, name: item.title }));
                  e.dataTransfer.effectAllowed = "copy";
                }} title={item.title}>
                  <div className="editor-lib-thumb">
                    {item.thumb_url ? <img src={item.thumb_url} alt="" loading="lazy" /> : <div className="editor-footage-thumb-fallback" />}
                  </div>
                  <div className="editor-lib-meta">
                    <div className="editor-lib-title">{item.title}</div>
                    <div className="editor-lib-sub">{item.license || item.kind}{item.duration_sec ? ` · ${Math.round(item.duration_sec)}с` : ""}</div>
                  </div>
                  <button type="button" className="editor-lib-add" disabled={importingUrl} onClick={() => void importLibraryItem(item)} title="Импортировать в проект">+</button>
                </div>
              ))}
            </div>
          </div>
          <div className="editor-media-actions">
            <input
              ref={uploadRef}
              type="file"
              accept="video/*,.mp4,.mov,.mkv,.webm"
              className="editor-file-input"
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) void handleUpload(file);
              }}
            />
            <button type="button" className="editor-chip-btn" disabled={uploading} onClick={() => uploadRef.current?.click()}>
              {uploading ? "Загрузка..." : "+ Видео"}
            </button>
            <button type="button" className="editor-chip-btn" disabled={analyzing || loading || footage.length === 0} onClick={() => void handleAnalyze()}>
              {analyzing ? "Анализ..." : "Анализ"}
            </button>
            <button type="button" className="editor-chip-btn" disabled={loading} onClick={onRefresh}>Обновить</button>
          </div>
          {notice && <div className="editor-lrc-notice editor-spaced">{notice}</div>}
          {shownError && <div className="editor-lrc-error editor-spaced" role="alert">{shownError}</div>}
          {loading && footage.length === 0 ? (
            <div className="editor-placeholder-muted editor-spaced">Загрузка футажей...</div>
          ) : footage.length === 0 ? (
            <div className="editor-placeholder-card editor-placeholder-muted">Видео пока нет. Загрузите 2-3 вертикальных клипа (MP4/MOV/WebM), затем запустите анализ.</div>
          ) : (
            <div className="editor-footage-list editor-footage-grid">
              {footage.map((item) => (
                <article
                  key={item.asset_id}
                  className={`editor-footage-card${item.excluded ? " editor-footage-card-excluded" : ""}`}
                  draggable
                  onDragStart={(e) => {
                    e.dataTransfer.setData("application/x-acf-asset", JSON.stringify({ kind: "video", assetId: item.asset_id, name: item.name }));
                    e.dataTransfer.effectAllowed = "copy";
                  }}
                  title="Перетащите на таймлайн"
                >
                  <div className="editor-footage-thumb-wrap">
                    <FootageThumb item={item} />
                    {item.duration_sec ? <span className="editor-footage-duration-badge">{formatClock(item.duration_sec)}</span> : null}
                    {item.excluded ? <span className="editor-footage-excluded-badge">скрыт</span> : null}
                  </div>
                  <div className="editor-footage-body">
                    <div className="editor-footage-name" title={item.name}>{item.name}</div>
                    <div className="editor-footage-meta">
                      {item.width && item.height ? <span>{item.width}×{item.height}</span> : <span>{formatSeconds(item.duration_sec)}</span>}
                      {item.analyzed ? <span className="editor-footage-tag">analyzed</span> : <span className="editor-footage-tag editor-footage-tag-muted">нет анализа</span>}
                    </div>
                    <div className="editor-footage-actions">
                      <button type="button" className={"editor-chip-btn" + (item.favorite ? " editor-chip-btn-active" : "")} disabled={busyAsset === item.asset_id} onClick={() => void toggleFlag(item, "favorite")}>{item.favorite ? "★ Fav" : "☆ Fav"}</button>
                      <button type="button" className={"editor-chip-btn" + (item.locked ? " editor-chip-btn-active" : "")} disabled={busyAsset === item.asset_id} onClick={() => void toggleFlag(item, "locked")}>{item.locked ? "Lock" : "Unlock"}</button>
                      <button type="button" className={"editor-chip-btn" + (item.excluded ? " editor-chip-btn-warn" : "")} disabled={busyAsset === item.asset_id} onClick={() => void toggleFlag(item, "excluded")}>{item.excluded ? "Вернуть" : "Скрыть"}</button>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>
      )}

      {category === "subtitles" && (
        <div className="editor-section">
          <div className="editor-section-title">Субтитры</div>
          <div className="editor-recent-block">
            <div className="editor-section-title">Рекомендуемые стили текста</div>
            <div className="editor-recent-strip">
              {[
                {name:'Классика', sample:'Aa'},
                {name:'Жирный', sample:'Aa'},
                {name:'Контур', sample:'Aa'},
              ].map((p)=> (
                <div key={p.name} className="editor-recent-card" title={p.name}>
                  <div className="editor-recent-thumb editor-recent-thumb-text"><span>{p.sample}</span></div>
                  <div className="editor-recent-name">{p.name}</div>
                  <div className="editor-recent-meta">text</div>
                </div>
              ))}
            </div>
          </div>
          <div className="editor-placeholder-card editor-placeholder-muted">Субтитры берутся из Lyrics/LRC. Перетаскивайте блоки на таймлайне или редактируйте во вкладке Lyrics справа.</div>
        </div>
      )}

      {category === "effects" && (
        <div className="editor-section">
          <div className="editor-section-title">Эффекты</div>
          <div className="editor-recent-block">
            <div className="editor-section-title">Рекомендуемые эффекты</div>
            <div className="editor-recent-strip">
              {['Fade','Zoom','Blur','Glow','Shake','Slide'].map((name)=> (
                <div key={name} className="editor-recent-card" title={name}>
                  <div className="editor-recent-thumb editor-recent-thumb-effect"><span>FX</span></div>
                  <div className="editor-recent-name">{name}</div>
                  <div className="editor-recent-meta">effect</div>
                </div>
              ))}
            </div>
          </div>
          <AssetLibraryPanel
            projectId={projectId}
            categories={EFFECTS_LIBRARY_CATEGORIES}
            title="Библиотека ассетов: эффекты"
            onImported={handleLibraryImported}
          />
          <div className="editor-placeholder-card editor-placeholder-muted">Каталог эффектов/переходов (скелет). Сюда можно подключать внешние библиотеки.</div>
        </div>
      )}

      {category === "fonts" && (
        <div className="editor-section">
          <div className="editor-section-title">Шрифты проекта</div>
          {families.length > 0 && (
            <div className="editor-recent-block">
              <div className="editor-section-title">Рекомендуемые шрифты</div>
              <div className="editor-recent-strip">
                {families.slice(0, 6).map((family) => (
                  <div key={family} className="editor-recent-card" title={family}>
                    <div className="editor-recent-thumb editor-recent-thumb-font"><span style={{fontFamily: family}}>Aa</span></div>
                    <div className="editor-recent-name">{family}</div>
                    <div className="editor-recent-meta">font</div>
                  </div>
                ))}
              </div>
            </div>
          )}
          {fonts.length === 0 ? (
            <div className="editor-placeholder-card editor-placeholder-muted">В проекте пока нет импортированных шрифтов.</div>
          ) : (
            <div className="editor-footage-list">
              {families.map((family) => (
                <div key={family} className="editor-placeholder-card">
                  <strong>{family}</strong>
                  <span style={{ fontSize: 12, color: "#9aa0a6" }}>{fonts.filter((f) => f.family === family).length} файл(ов)</span>
                </div>
              ))}
            </div>
          )}

          <AssetLibraryPanel
            projectId={projectId}
            categories={FONTS_LIBRARY_CATEGORIES}
            title="Библиотека ассетов: шрифты"
            onImported={handleLibraryImported}
          />

          <div className="editor-import-box" style={{marginTop:12}}>
            <div className="editor-section-title">Каталог Google Fonts (превью + импорт)</div>
            <div className="editor-lib-grid">
              {fontCatalog.map((f) => (
                <div key={f.family} className="editor-lib-card" style={{gridTemplateColumns:"1fr auto"}}>
                  <div className="editor-lib-meta">
                    <div className="editor-lib-title" style={{fontFamily: `'${f.family}', sans-serif`, fontSize:14}}>{f.family}</div>
                    <div className="editor-lib-sub">Aa Bb Cc 0123 — Превью</div>
                  </div>
                  <button type="button" className="editor-chip-btn" disabled={fontBusy === f.family} onClick={() => void handleImportFontFamily(f.family)}>
                    {fontBusy === f.family ? "..." : "Импорт"}
                  </button>
                </div>
              ))}
            </div>
            <div className="editor-placeholder-muted" style={{fontSize:11, marginTop:8}}>Шрифт скачивается через backend и сохраняется в ассеты проекта. Для превью может потребоваться доступ к fonts.googleapis.com.</div>
          </div>

          <div className="editor-import-box">
            <div className="editor-section-title">Импорт шрифта по URL</div>
            <div className="editor-import-row">
              <input value={importUrl} onChange={(e) => setImportUrl(e.target.value)} placeholder="https://... (.ttf/.otf)" />
              <button type="button" className="editor-chip-btn" disabled={importingUrl || !importUrl.trim()} onClick={() => void handleImportUrl()}>{importingUrl ? "..." : "Импорт"}</button>
            </div>
          </div>
        </div>
      )}
        </div>
      </div>
    </div>
  );
}
