import { useState } from "react";
import type { JobInfo, ProjectManifest } from "../api";
import type { EditorDataSource, EdlSaveResult } from "./adapter/editorDataSource";
import { errorText, type FootageItem } from "./editorApi";

export type StoryboardPanelProps = {
  trackId: string | null;
  manifest: ProjectManifest;
  dataSource: EditorDataSource;
  footage: FootageItem[];
  bundle: EdlSaveResult | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  onManifest: (manifest: ProjectManifest) => void;
  onChanged?: () => void;
};

function manifestFromJob(job: JobInfo): ProjectManifest | null {
  const result = job.result;
  if (!result || typeof result !== "object") return null;
  const raw = (result as { manifest?: unknown }).manifest;
  if (!raw || typeof raw !== "object") return null;
  return raw as ProjectManifest;
}

function resultNumber(job: JobInfo, key: string): number | null {
  const result = job.result;
  if (!result || typeof result !== "object") return null;
  const value = (result as Record<string, unknown>)[key];
  return typeof value === "number" ? value : null;
}

function formatRange(start: number, end: number): string {
  return `${start.toFixed(2)}–${end.toFixed(2)} с`;
}

export function StoryboardPanel({
  trackId,
  dataSource,
  footage,
  bundle,
  loading,
  error,
  onRefresh,
  onManifest,
  onChanged,
}: StoryboardPanelProps) {
  const [variant, setVariant] = useState(1);
  const [keepLocked, setKeepLocked] = useState(true);
  const [busy, setBusy] = useState<"plan" | "regenerate" | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function runPlan(regenerate: boolean): Promise<void> {
    if (!trackId || busy) return;
    setBusy(regenerate ? "regenerate" : "plan");
    setActionError(null);
    setNotice(null);
    try {
      const request = { variant, keep_locked: keepLocked };
      const job = regenerate
        ? await dataSource.regeneratePlan(trackId, request)
        : await dataSource.planFootage(trackId, request);
      if (job.status !== "done") {
        throw new Error(job.error || `Сборка плана завершилась: ${job.status}`);
      }
      const updated = manifestFromJob(job);
      if (updated) onManifest(updated);
      const version = resultNumber(job, "version");
      const segments = resultNumber(job, "segments");
      setNotice(
        `План готов${version ? ` · v${version}` : ""}${segments ? ` · ${segments} сцен` : ""}`,
      );
      onRefresh();
      onChanged?.();
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setBusy(null);
    }
  }

  const segments = bundle?.edl.video_tracks[0]?.segments ?? [];
  const footageById = new Map(footage.map((item) => [item.asset_id, item]));
  const shownError = actionError ?? error;
  const disabled = busy !== null;

  return (
    <div className="editor-inspector-block editor-storyboard" aria-label="Storyboard и EDL">
      <div className="editor-story-head">
        <div>
          <div className="editor-section-title">Storyboard · EDL</div>
          <div className="editor-lrc-meta">
            {bundle
              ? `v${bundle.version} · ${segments.length} сцен · seed ${bundle.edl.seed ?? "—"} · ${bundle.edl.fps} fps`
              : trackId
                ? "EDL ещё не собран"
                : "Нет активного трека"}
          </div>
        </div>
      </div>

      {!trackId ? (
        <div className="editor-placeholder-muted">
          Создайте трек в медиа-бине / на дашборде, затем вернитесь сюда — план покроет длительность
          активного трека.
        </div>
      ) : (
        <>
          <div className="editor-story-controls">
            <label className="editor-field">
              <span>Вариант</span>
              <select
                className="editor-lrc-select"
                value={variant}
                aria-label="Вариант авто-плана"
                onChange={(event) => setVariant(Number(event.target.value))}
              >
                {[1, 2, 3, 4].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <label className="editor-lrc-check">
              <input
                type="checkbox"
                checked={keepLocked}
                onChange={(event) => setKeepLocked(event.target.checked)}
              />
              сохранять locked
            </label>
          </div>

          <div className="editor-story-actions">
            <button
              type="button"
              className="editor-chip-btn editor-chip-primary"
              disabled={disabled || loading}
              onClick={() => void runPlan(false)}
            >
              {busy === "plan" ? "Собираем…" : bundle ? "Пересобрать" : "Собрать план"}
            </button>
            {bundle && (
              <button
                type="button"
                className="editor-chip-btn"
                disabled={disabled || loading}
                onClick={() => void runPlan(true)}
              >
                {busy === "regenerate" ? "Генерируем…" : "Перегенерировать"}
              </button>
            )}
            <button
              type="button"
              className="editor-chip-btn"
              disabled={disabled || loading}
              onClick={onRefresh}
            >
              Обновить
            </button>
          </div>

          {notice && <div className="editor-lrc-notice">{notice}</div>}
          {shownError && (
            <div className="editor-lrc-error" role="alert">
              <span>{shownError}</span>
              <button
                type="button"
                className="editor-chip-btn"
                onClick={() => {
                  setActionError(null);
                  onRefresh();
                }}
              >
                Повторить
              </button>
            </div>
          )}

          {loading && !bundle ? (
            <div className="editor-placeholder-muted">Загружаем EDL…</div>
          ) : !bundle ? (
            <div className="editor-placeholder-card editor-placeholder-muted">
              {footage.length === 0
                ? "Сначала загрузите видео в медиа-бин слева."
                : "Нажмите «Собрать план»: каты будут нарезаны по битам BPM, а субтитры — из LRC."}
            </div>
          ) : (
            <div className="editor-story-list">
              {segments.map((segment, index) => {
                const asset = footageById.get(segment.asset_id);
                const duration = segment.timeline_end - segment.timeline_start;
                return (
                  <article
                    key={`${segment.asset_id}-${segment.timeline_start}-${index}`}
                    className="editor-story-card"
                  >
                    <div className="editor-story-thumb-wrap">
                      {asset?.thumb_url ? (
                        <img
                          className="editor-story-thumb"
                          src={asset.thumb_url}
                          alt=""
                          loading="lazy"
                        />
                      ) : asset?.stream_url ? (
                        <video
                          className="editor-story-thumb"
                          src={asset.stream_url}
                          muted
                          playsInline
                          preload="metadata"
                        />
                      ) : (
                        <div className="editor-story-thumb editor-story-thumb-fallback">
                          #{index + 1}
                        </div>
                      )}
                      <span className="editor-story-index">#{index + 1}</span>
                    </div>
                    <div className="editor-story-info">
                      <strong title={asset?.name ?? segment.asset_id}>
                        {asset?.name ?? segment.asset_id}
                      </strong>
                      <span>
                        {formatRange(segment.timeline_start, segment.timeline_end)} · {duration.toFixed(2)}{" "}
                        с
                      </span>
                      <span className="editor-story-source">
                        in {segment.in.toFixed(2)} → out {segment.out.toFixed(2)} · ×
                        {segment.speed.toFixed(2)} · {segment.transition}
                      </span>
                      <div className="editor-story-flags">
                        {asset?.favorite && <span className="editor-chip-active">★</span>}
                        {asset?.locked && <span>🔒 locked</span>}
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
