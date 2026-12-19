import { useEffect, useRef, useState } from "react";
import type { ProjectManifest } from "../api";
import type { EditorDataSource } from "./adapter/editorDataSource";
import { errorText, type FontItem, type FootageItem, type FootagePatch } from "./editorApi";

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
  const [category, setCategory] = useState<"video" | "audio" | "subtitles" | "effects" | "fonts">("video");

  useEffect(() => {
    let cancelled = false;
    void dataSource
      .listFonts()
      .then((items) => { if (!cancelled) setFonts(items); })
      .catch(() => { if (!cancelled) setFonts([]); });
    return () => { cancelled = true; };
  }, [dataSource, refreshKey]);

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
  const categories: Array<{ id: typeof category; label: string }> = [
    { id: "video", label: "Футажи" },
    { id: "audio", label: "Аудио" },
    { id: "subtitles", label: "Субтитры" },
    { id: "effects", label: "Эффекты" },
    { id: "fonts", label: "Шрифты" },
  ];

  return (
    <aside className="editor-media" aria-label="Медиа">
      <div className="editor-panel-head editor-panel-head-row">
        <span>Медиа</span>
        {dataSource.mock && <span className="editor-badge editor-badge-demo">demo</span>}
      </div>

      <div className="editor-media-cats">
        {categories.map((c) => (
          <button
            key={c.id}
            type="button"
            className={"editor-cat-btn" + (category === c.id ? " is-active" : "")}
            onClick={() => setCategory(c.id)}
          >
            {c.label}
          </button>
        ))}
      </div>

      {category === "audio" && (
        <div className="editor-section">
          <div className="editor-section-title">Аудио</div>
          <div className="editor-placeholder-card">
            <strong>{track?.title || "Трек не выбран"}</strong>
            <span>
              {track?.artist || "—"}
              {track?.duration_sec ? ` · ${Math.round(track.duration_sec)} с` : ""}
            </span>
          </div>
          <div className="editor-lrc-notice editor-spaced">Аудио-дорожка берётся из активного трека проекта. Замену/добавление внешнего аудио подключим следующим шагом.</div>
        </div>
      )}

      {category === "video" && (
        <div className="editor-section">
          <div className="editor-section-title editor-section-title-row">
            <span>Видео-пул · {footage.length}{footage.length > 0 ? ` (${analyzedCount} проанализировано)` : ""}</span>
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
            <div className="editor-footage-list">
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
                    {item.stream_url ? (
                      <video className="editor-footage-thumb" src={item.stream_url} muted playsInline preload="metadata" />
                    ) : (
                      <div className="editor-footage-thumb editor-footage-thumb-fallback" />
                    )}
                  </div>
                  <div className="editor-footage-body">
                    <div className="editor-footage-name" title={item.name}>{item.name}</div>
                    <div className="editor-footage-meta">
                      <span>{formatSeconds(item.duration_sec)}</span>
                      {item.width && item.height ? <span>{item.width}×{item.height}</span> : null}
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
          <div className="editor-placeholder-card editor-placeholder-muted">Субтитры берутся из Lyrics/LRC. Перетаскивайте блоки на таймлайне или редактируйте во вкладке Lyrics справа.</div>
        </div>
      )}

      {category === "effects" && (
        <div className="editor-section">
          <div className="editor-section-title">Эффекты</div>
          <div className="editor-placeholder-card editor-placeholder-muted">Каталог эффектов/переходов (скелет). Сюда можно подключать внешние библиотеки.</div>
        </div>
      )}

      {category === "fonts" && (
        <div className="editor-section">
          <div className="editor-section-title">Шрифты</div>
          {fonts.length === 0 ? (
            <div className="editor-placeholder-card editor-placeholder-muted">Шрифты не найдены.</div>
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
        </div>
      )}
    </aside>
  );
}
