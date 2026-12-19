import { useEffect, useRef, useState } from "react";
import type { ProjectManifest } from "../api";
import type { EditorDataSource } from "./adapter/editorDataSource";
import {
  errorText,
  type FontItem,
  type FootageItem,
  type FootagePatch,
} from "./editorApi";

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

  useEffect(() => {
    let cancelled = false;
    void dataSource
      .listFonts()
      .then((items) => {
        if (!cancelled) setFonts(items);
      })
      .catch(() => {
        if (!cancelled) setFonts([]);
      });
    return () => {
      cancelled = true;
    };
  }, [dataSource, refreshKey]);

  async function handleUpload(file: File): Promise<void> {
    if (uploading) return;
    setUploading(true);
    setActionError(null);
    setNotice(null);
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
    setAnalyzing(true);
    setActionError(null);
    setNotice(null);
    try {
      const job = await dataSource.analyzeFootage(projectId, { force: true });
      if (job.status !== "done") {
        throw new Error(job.error || `Анализ футажей завершился: ${job.status}`);
      }
      setNotice("Анализ футажей завершён");
      onRefresh();
      onChanged?.();
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setAnalyzing(false);
    }
  }

  async function toggleFlag(
    item: FootageItem,
    key: "favorite" | "excluded" | "locked",
  ): Promise<void> {
    if (busyAsset) return;
    setBusyAsset(item.asset_id);
    setActionError(null);
    setNotice(null);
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

  return (
    <aside className="editor-media" aria-label="Медиа-бин">
      <div className="editor-panel-head editor-panel-head-row">
        <span>Медиа-бин</span>
        {dataSource.mock && <span className="editor-badge editor-badge-demo">Демо-данные</span>}
      </div>

      <div className="editor-section">
        <div className="editor-section-title">Аудио</div>
        <div className="editor-placeholder-card">
          <strong>{track?.title || "Трек не выбран"}</strong>
          <span>
            {track?.artist || "—"}
            {track?.duration_sec ? ` · ${Math.round(track.duration_sec)} с` : ""}
          </span>
        </div>
      </div>

      <div className="editor-section">
        <div className="editor-section-title editor-section-title-row">
          <span>
            Видео-пул · {footage.length}
            {footage.length > 0 ? ` (${analyzedCount} проанализировано)` : ""}
          </span>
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
          <button
            type="button"
            className="editor-chip-btn"
            disabled={uploading}
            onClick={() => uploadRef.current?.click()}
          >
            {uploading ? "Загрузка…" : "+ Видео"}
          </button>
          <button
            type="button"
            className="editor-chip-btn"
            disabled={analyzing || loading || footage.length === 0}
            onClick={() => void handleAnalyze()}
          >
            {analyzing ? "Анализ…" : "Анализ"}
          </button>
          <button type="button" className="editor-chip-btn" disabled={loading} onClick={onRefresh}>
            Обновить
          </button>
        </div>
        {notice && <div className="editor-lrc-notice editor-spaced">{notice}</div>}
        {shownError && (
          <div className="editor-lrc-error editor-spaced" role="alert">
            {shownError}
          </div>
        )}
        {loading && footage.length === 0 ? (
          <div className="editor-placeholder-muted editor-spaced">Загружаем пул футажей…</div>
        ) : footage.length === 0 ? (
          <div className="editor-placeholder-card editor-placeholder-muted">
            Видео ещё нет. Загрузите 2–3 вертикальных клипа (MP4/MOV/WebM), затем запустите анализ.
          </div>
        ) : (
          <div className="editor-footage-list">
            {footage.map((item) => (
              <article
                key={item.asset_id}
                className={`editor-footage-card${item.excluded ? " editor-footage-card-excluded" : ""}`}
                draggable
                onDragStart={(e) => {
                  e.dataTransfer.setData(
                    "application/x-acf-asset",
                    JSON.stringify({ kind: "video", assetId: item.asset_id, name: item.name }),
                  );
                  e.dataTransfer.effectAllowed = "copy";
                }}
                title="Перетащите на дорожку video внизу"
              >
                <div className="editor-footage-thumb-wrap">
                  {item.stream_url ? (
                    <video
                      className="editor-footage-thumb"
                      src={item.stream_url}
                      muted
                      playsInline
                      preload="metadata"
                    />
                  ) : (
                    <div className="editor-footage-thumb editor-footage-thumb-fallback">
                      {item.name.slice(0, 2).toUpperCase()}
                    </div>
                  )}
                  <span className="editor-footage-duration">{formatSeconds(item.duration_sec)}</span>
                </div>
                <div className="editor-footage-info">
                  <strong title={item.name}>{item.name}</strong>
                  <span>
                    {item.width && item.height ? `${item.width}×${item.height}` : "размер —"}
                    {item.fps ? ` · ${Math.round(item.fps)} fps` : ""}
                  </span>
                  {item.analysis ? (
                    <div className="editor-footage-tags">
                      <span>{item.analysis.color}</span>
                      <span>motion {item.analysis.motion.toFixed(2)}</span>
                      <span>bright {item.analysis.brightness.toFixed(2)}</span>
                      {item.analysis.tags.slice(0, 2).map((tag) => (
                        <span key={tag}>{tag}</span>
                      ))}
                    </div>
                  ) : (
                    <span className="editor-footage-muted">
                      {item.analyzed ? "анализ без тегов" : "не проанализирован"}
                    </span>
                  )}
                  <div className="editor-footage-flags">
                    <button
                      type="button"
                      className={`editor-chip-btn${item.favorite ? " editor-chip-active" : ""}`}
                      disabled={busyAsset === item.asset_id}
                      title="В избранное"
                      onClick={() => void toggleFlag(item, "favorite")}
                    >
                      {item.favorite ? "★ Избранное" : "☆ Избранное"}
                    </button>
                    <button
                      type="button"
                      className={`editor-chip-btn${item.excluded ? " editor-chip-danger" : ""}`}
                      disabled={busyAsset === item.asset_id}
                      title="Исключить из авто-плана"
                      onClick={() => void toggleFlag(item, "excluded")}
                    >
                      {item.excluded ? "⊘ Исключён" : "⊘ Исключить"}
                    </button>
                    <button
                      type="button"
                      className={`editor-chip-btn${item.locked ? " editor-chip-active" : ""}`}
                      disabled={busyAsset === item.asset_id}
                      title="Сохранять сегмент при перегенерации"
                      onClick={() => void toggleFlag(item, "locked")}
                    >
                      {item.locked ? "🔒 Зафиксирован" : "🔒 Зафиксировать"}
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>

      <div className="editor-section">
        <div className="editor-section-title">Шрифты · {fonts.length}</div>
        <div className="editor-placeholder-card">
          <div className="editor-font-chips">
            {families.slice(0, 5).map((family) => (
              <span key={family} className="editor-font-chip">
                {family}
              </span>
            ))}
            {families.length > 5 && <span className="editor-font-chip">+{families.length - 5}</span>}
          </div>
          <span>Загрузка TTF/OTF/WOFF с проверкой кириллицы — во вкладке Style.</span>
        </div>
      </div>
    </aside>
  );
}
