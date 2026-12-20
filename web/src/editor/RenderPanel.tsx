import type { JobInfo } from "../api";
import { renderJobResult } from "./editorApi";
import type { RenderQueueController } from "./useRenderQueue";

export type RenderPanelProps = {
  queue: RenderQueueController;
  onOpenQa: () => void;
};

function formatTimestamp(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function statusLabel(job: JobInfo): string {
  if (job.status === "queued") return "в очереди";
  if (job.status === "running") return "рендер";
  if (job.status === "done") return "готово";
  if (job.status === "failed") return "ошибка";
  if (job.status === "cancelled") return "отменён";
  return job.status;
}

function statusTone(job: JobInfo): string {
  if (job.status === "queued" || job.status === "running") return "running";
  if (job.status === "done" || job.status === "failed" || job.status === "cancelled") {
    return job.status;
  }
  return "queued";
}

export function RenderPanel({ queue, onOpenQa }: RenderPanelProps) {
  const activeCount = queue.jobs.filter(
    (job) => job.status === "queued" || job.status === "running",
  ).length;
  const selectedJob = queue.selectedJob;
  const selectedVariants = queue.selectedResult?.variants ?? [];

  return (
    <div className="editor-inspector-block editor-m5" aria-label="Очередь рендеров">
      <div className="editor-lrc-head">
        <div>
          <div className="editor-section-title">Render Queue</div>
          <div className="editor-lrc-meta">
            {queue.jobs.length} рендеров · активных {activeCount}
            {queue.selectedJobId ? ` · выбран ${queue.selectedJobId.slice(0, 8)}` : ""}
          </div>
        </div>
        <div className="editor-lrc-actions">
          <button
            type="button"
            className="editor-chip-btn"
            disabled={queue.loading}
            onClick={queue.refresh}
          >
            {queue.loading ? "Обновляем…" : "Обновить"}
          </button>
        </div>
      </div>

      <form
        className="editor-render-form"
        onSubmit={(event) => {
          event.preventDefault();
          void queue.startRender();
        }}
      >
        <div className="editor-render-form-grid">
          <label className="editor-field">
            <span>Варианты</span>
            <select
              className="editor-lrc-select"
              value={queue.formVariants}
              onChange={(event) => queue.setFormVariants(Number(event.target.value))}
            >
              {[1, 2, 3, 4, 5].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label className="editor-field">
            <span>Seed</span>
            <input
              className="editor-lrc-input"
              type="number"
              inputMode="numeric"
              placeholder="авто"
              value={queue.formSeed}
              onChange={(event) => queue.setFormSeed(event.target.value)}
            />
          </label>
        </div>
        <label className="editor-lrc-field">
          <span className="editor-lrc-label">Режим</span>
          <select
            className="editor-lrc-input"
            value={queue.formOutputMode}
            onChange={(event) => queue.setFormOutputMode(event.target.value as any)}
          >
            <option value="video_audio">Видео + аудио</option>
            <option value="audio_only">Только аудио</option>
            <option value="both">Видео и аудио отдельно</option>
          </select>
        </label>
        <label className="editor-lrc-check">
          <input
            type="checkbox"
            checked={queue.formStrict}
            onChange={(event) => queue.setFormStrict(event.target.checked)}
          />
          QA_STRICT: блокировать экспорт при QA fail
        </label>
        <div className="editor-render-actions">
          <button
            type="submit"
            className="editor-chip-btn editor-chip-primary"
            disabled={queue.starting}
          >
            {queue.starting ? "Запускаем…" : "Рендерить"}
          </button>
          <span className="editor-m5-hint">Ctrl+Enter</span>
        </div>
      </form>

      {queue.actionNotice && <div className="editor-lrc-notice">{queue.actionNotice}</div>}
      {queue.actionError && (
        <div className="editor-lrc-error" role="alert">
          {queue.actionError}
        </div>
      )}
      {queue.error && (
        <div className="editor-lrc-error" role="alert">
          <span>{queue.error}</span>
          <button type="button" className="editor-chip-btn" onClick={queue.refresh}>
            Повторить
          </button>
        </div>
      )}

      {queue.loading && queue.jobs.length === 0 ? (
        <div className="editor-placeholder-muted">Загружаем очередь рендеров…</div>
      ) : queue.jobs.length === 0 ? (
        <div className="editor-placeholder-card editor-placeholder-muted">
          <strong>Рендеров ещё нет</strong>
          <span>
            Соберите EDL во вкладке Footage и нажмите «Рендерить»: появятся mp4, render_manifest,
            QA-отчёт, ASS и контактный лист.
          </span>
        </div>
      ) : (
        <div className="editor-queue-list">
          {queue.jobs.map((job) => {
            const result = renderJobResult(job);
            const variants = result?.variants ?? [];
            const strict = job.payload.qa_strict === true || result?.qa_strict === true;
            const seed = job.payload.seed;
            const active = job.status === "queued" || job.status === "running";
            const selected = job.id === queue.selectedJobId;
            const progress = Math.max(0, Math.min(100, Math.round((job.progress ?? 0) * 100)));
            return (
              <article
                key={job.id}
                className={`editor-queue-card${selected ? " editor-queue-card-active" : ""}`}
              >
                <button
                  type="button"
                  className="editor-queue-head"
                  aria-pressed={selected}
                  onClick={() => queue.selectJob(job.id)}
                >
                  <span className="editor-queue-id" title={job.id}>
                    {job.id.slice(0, 8)}
                  </span>
                  <span className={`editor-status-pill editor-status-${statusTone(job)}`}>
                    {statusLabel(job)}
                  </span>
                </button>
                <div className="editor-queue-meta">
                  <span>{formatTimestamp(job.created_at)}</span>
                  <span>{variants.length || Number(job.payload.variants ?? 1)} вар.</span>
                  <span>seed {typeof seed === "number" ? seed : "авто"}</span>
                  {strict && <span className="editor-strict-badge">QA_STRICT</span>}
                  {result?.status === "failed" && (
                    <span className="editor-status-pill editor-status-fail">strict fail</span>
                  )}
                </div>
                {active && (
                  <>
                    <div
                      className="editor-progress"
                      role="progressbar"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={progress}
                      aria-label={`Прогресс рендера ${progress}%`}
                    >
                      <span style={{ width: `${progress}%` }} />
                    </div>
                    <div className="editor-queue-stage">
                      {job.stage || job.status} · {progress}%
                    </div>
                  </>
                )}
                {job.error && <div className="editor-queue-error">{job.error}</div>}
                {variants.length > 0 && (
                  <div className="editor-variant-row">
                    {variants.map((variant) => {
                      const activeVariant =
                        selected && queue.selectedVariant === variant.variant;
                      return (
                        <button
                          key={variant.variant}
                          type="button"
                          className={`editor-variant-chip${activeVariant ? " editor-variant-chip-active" : ""}`}
                          title={`Вариант ${variant.variant}: QA ${variant.qa_status}, score ${variant.qa_score}`}
                          onClick={() => queue.selectJob(job.id, variant.variant)}
                        >
                          <span className={`editor-qa-dot editor-qa-dot-${variant.qa_status}`} />
                          v{variant.variant} · {variant.qa_status} ·{" "}
                          {variant.qa_score.toFixed(2)}
                        </button>
                      );
                    })}
                  </div>
                )}
                <div className="editor-queue-actions">
                  {active && (
                    <button
                      type="button"
                      className="editor-chip-btn editor-chip-danger"
                      disabled={job.cancel_requested}
                      onClick={() => void queue.cancelJob(job.id)}
                    >
                      {job.cancel_requested ? "Отменяем…" : "Отменить"}
                    </button>
                  )}
                  {selected && job.status === "done" && (
                    <button type="button" className="editor-chip-btn" onClick={onOpenQa}>
                      Открыть QA
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}

      {selectedJob && selectedVariants.length > 1 && (
        <div className="editor-lrc-meta">
          Выбран вариант v{queue.selectedVariant} из {selectedVariants.length}; переключить можно
          чипами выше или в QA.
        </div>
      )}
    </div>
  );
}
