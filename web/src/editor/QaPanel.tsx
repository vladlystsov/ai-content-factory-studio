import { useEffect, useState } from "react";
import type { EditorDataSource } from "./adapter/editorDataSource";
import { errorText, type QaCheck, type QaStatus } from "./editorApi";
import type { RenderQueueController } from "./useRenderQueue";

export type QaPanelProps = {
  queue: RenderQueueController;
  dataSource: EditorDataSource;
  onGotoTab: (tab: string) => void;
};

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return `[${value.map(formatValue).join(", ")}]`;
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return "{}";
    return entries.map(([key, item]) => `${key}=${formatValue(item)}`).join(", ");
  }
  return String(value);
}

function statusLabel(status: QaStatus): string {
  if (status === "pass") return "PASS";
  if (status === "warn") return "WARN";
  return "FAIL";
}

function fixTargets(checks: QaCheck[]): string[] {
  const targets = new Set<string>();
  for (const check of checks) {
    if (check.status === "pass") continue;
    if (check.id.startsWith("subs.")) {
      targets.add("Lyrics");
      targets.add("Style");
    } else {
      targets.add("Footage");
    }
  }
  return Array.from(targets);
}

export function QaPanel({ queue, dataSource, onGotoTab }: QaPanelProps) {
  const selectedJob = queue.selectedJob;
  const report = queue.report;
  const jobStrict =
    selectedJob?.payload.qa_strict === true || queue.selectedResult?.qa_strict === true;
  const [exportStrict, setExportStrict] = useState(false);
  const [exportAction, setExportAction] = useState<"zip" | "drive" | "telegram" | null>(null);
  const [exportNotice, setExportNotice] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [chatId, setChatId] = useState("");
  const [contactSheetFailed, setContactSheetFailed] = useState(false);

  useEffect(() => {
    setExportStrict(jobStrict);
  }, [queue.selectedJobId, jobStrict]);

  useEffect(() => {
    setExportNotice(null);
    setExportError(null);
    setContactSheetFailed(false);
  }, [queue.selectedJobId, queue.selectedVariant]);

  const exportBlocked = Boolean(exportStrict && report && report.qa.status === "fail");
  const variants = queue.selectedResult?.variants ?? [];

  function handleDownloadZip(): void {
    if (!report || exportBlocked || exportAction) return;
    setExportError(null);
    setExportNotice(null);
    const url = dataSource.exportRenderZipUrl(report.job_id, report.variant, exportStrict);
    if (!url) {
      setExportNotice("Демо-режим: скачивание zip имитировано, файлы не создаются.");
      return;
    }
    const link = document.createElement("a");
    link.href = url;
    link.rel = "noopener";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setExportNotice("ZIP-архив скачивается…");
  }

  async function handleExportDrive(): Promise<void> {
    if (!report || exportBlocked || exportAction) return;
    setExportAction("drive");
    setExportNotice(null);
    setExportError(null);
    try {
      const result = await dataSource.exportRenderDrive(
        report.job_id,
        report.variant,
        exportStrict,
      );
      setExportNotice(
        `Google Drive: загружено файлов ${result.uploaded.length} · папка ${result.drive_folder_id.slice(0, 12)}`,
      );
    } catch (err) {
      setExportError(errorText(err));
    } finally {
      setExportAction(null);
    }
  }

  async function handleExportTelegram(): Promise<void> {
    if (!report || exportBlocked || exportAction) return;
    setExportAction("telegram");
    setExportNotice(null);
    setExportError(null);
    try {
      const result = await dataSource.exportRenderTelegram(
        report.job_id,
        report.variant,
        { strict: exportStrict, chatId: chatId.trim() || null },
      );
      setExportNotice(
        `Telegram: отправлено · chat ${result.chat_id}${result.message_id ? ` · message ${result.message_id}` : ""}`,
      );
    } catch (err) {
      setExportError(errorText(err));
    } finally {
      setExportAction(null);
    }
  }

  if (!queue.selectedJobId) {
    return (
      <div className="editor-inspector-block editor-m5" aria-label="QA-отчёт">
        <div className="editor-section-title">QA · Render</div>
        <div className="editor-placeholder-card editor-placeholder-muted">
          <strong>QA-отчёт ещё не выбран</strong>
          <span>Запустите рендер или выберите готовый в очереди — здесь появятся проверки, метрики и контактный лист.</span>
          <button
            type="button"
            className="editor-chip-btn editor-chip-primary"
            onClick={() => onGotoTab("Render")}
          >
            Открыть очередь рендера
          </button>
        </div>
      </div>
    );
  }

  if (selectedJob && selectedJob.status !== "done") {
    return (
      <div className="editor-inspector-block editor-m5" aria-label="QA-отчёт">
        <div className="editor-section-title">QA · Render</div>
        <div className="editor-placeholder-card editor-placeholder-muted">
          {selectedJob.status === "failed" ? (
            <>
              <strong>Рендер завершился с ошибкой</strong>
              <span>{selectedJob.error || "Проверьте FFmpeg, EDL и футажи."}</span>
            </>
          ) : selectedJob.status === "cancelled" ? (
            <>
              <strong>Рендер отменён</strong>
              <span>Запустите новый рендер во вкладке Render.</span>
            </>
          ) : (
            <>
              <strong>Рендер ещё выполняется</strong>
              <span>
                {selectedJob.stage || selectedJob.status} ·{" "}
                {Math.round((selectedJob.progress ?? 0) * 100)}%. QA появится после завершения.
              </span>
            </>
          )}
          <button
            type="button"
            className="editor-chip-btn"
            onClick={() => onGotoTab("Render")}
          >
            К очереди рендера
          </button>
        </div>
      </div>
    );
  }

  if (queue.reportLoading && !report) {
    return (
      <div className="editor-inspector-block editor-m5" aria-label="QA-отчёт">
        <div className="editor-section-title">QA · Render</div>
        <div className="editor-placeholder-muted">Загружаем QA-отчёт…</div>
      </div>
    );
  }

  if (queue.reportError) {
    return (
      <div className="editor-inspector-block editor-m5" aria-label="QA-отчёт">
        <div className="editor-section-title">QA · Render</div>
        <div className="editor-lrc-error" role="alert">
          <span>{queue.reportError}</span>
          <button type="button" className="editor-chip-btn" onClick={queue.reloadReport}>
            Повторить
          </button>
        </div>
      </div>
    );
  }

  if (!report) {
    return (
      <div className="editor-inspector-block editor-m5" aria-label="QA-отчёт">
        <div className="editor-section-title">QA · Render</div>
        <div className="editor-placeholder-muted">
          {queue.reportLoading ? "Загружаем QA-отчёт…" : "QA-отчёт для выбранного варианта не найден."}
        </div>
      </div>
    );
  }

  const { qa, manifest } = report;
  const contactSheetUrl = dataSource.contactSheetUrl(report.job_id, report.variant);
  const videoUrl = report.video_url || "";
  const targets = fixTargets(qa.checks);
  const resolution = manifest.resolution;
  const resolutionLabel =
    resolution.length >= 2 ? `${resolution[0]}×${resolution[1]}` : resolution.join("×");

  return (
    <div className="editor-inspector-block editor-m5" aria-label="QA-отчёт">
      <div className="editor-lrc-head">
        <div>
          <div className="editor-section-title">QA · Render</div>
          <div className="editor-lrc-meta">
            {report.job_id.slice(0, 8)} · v{report.variant} · {manifest.encoder}
          </div>
        </div>
        <div className="editor-lrc-actions">
          <button
            type="button"
            className="editor-chip-btn"
            disabled={queue.reportLoading}
            onClick={queue.reloadReport}
          >
            {queue.reportLoading ? "…" : "Обновить"}
          </button>
        </div>
      </div>

      {variants.length > 1 && (
        <div className="editor-variant-row">
          {variants.map((variant) => (
            <button
              key={variant.variant}
              type="button"
              className={`editor-variant-chip${queue.selectedVariant === variant.variant ? " editor-variant-chip-active" : ""}`}
              onClick={() => queue.selectVariant(variant.variant)}
            >
              <span className={`editor-qa-dot editor-qa-dot-${variant.qa_status}`} />
              v{variant.variant} · {variant.qa_status} · {variant.qa_score.toFixed(2)}
            </button>
          ))}
        </div>
      )}

      <div className={`editor-qa-summary editor-qa-summary-${qa.status}`}>
        <div className="editor-qa-summary-main">
          <span className={`editor-status-pill editor-status-${qa.status}`}>
            QA {statusLabel(qa.status)}
          </span>
          <strong className="editor-qa-score">{qa.score.toFixed(2)}</strong>
        </div>
        <div className="editor-qa-summary-meta">
          <span>{qa.checks.length} проверок</span>
          <span>
            pass {qa.checks.filter((check) => check.status === "pass").length} · warn{" "}
            {qa.checks.filter((check) => check.status === "warn").length} · fail{" "}
            {qa.checks.filter((check) => check.status === "fail").length}
          </span>
          {jobStrict && <span className="editor-strict-badge">рендер с QA_STRICT</span>}
        </div>
      </div>

      <div className="editor-qa-preview">
        {videoUrl ? (
          <>
            <video
              key={videoUrl}
              className="editor-qa-video"
              src={videoUrl}
              controls
              playsInline
              preload="metadata"
            />
            <a
              className="editor-chip-btn"
              href={videoUrl}
              download={`variant_${report.variant}.mp4`}
            >
              Скачать mp4
            </a>
          </>
        ) : (
          <div className="editor-placeholder-muted">
            {dataSource.mock
              ? "Демо-режим: mp4 не создаётся, метрики и QA-отчёт сгенерированы моком."
              : "Видеофайл варианта недоступен."}
          </div>
        )}
      </div>

      <div className="editor-qa-section">
        <div className="editor-section-title-row">
          <span className="editor-section-title">Контактный лист</span>
          <span className="editor-lrc-meta">3×2 · каждые 3 с</span>
        </div>
        {contactSheetUrl && !contactSheetFailed ? (
          <img
            key={`${report.job_id}-${report.variant}`}
            className="editor-contact-sheet"
            src={contactSheetUrl}
            alt={`Контактный лист варианта ${report.variant}`}
            loading="lazy"
            onError={() => setContactSheetFailed(true)}
          />
        ) : (
          <div className="editor-placeholder-card editor-placeholder-muted">
            <span>Контактный лист недоступен для этого варианта.</span>
          </div>
        )}
      </div>

      <div className="editor-qa-section">
        <div className="editor-section-title">Render manifest</div>
        <dl className="editor-kv">
          <div>
            <dt>Разрешение</dt>
            <dd>{resolutionLabel}</dd>
          </div>
          <div>
            <dt>FPS</dt>
            <dd>{manifest.fps}</dd>
          </div>
          <div>
            <dt>Длительность</dt>
            <dd>
              {manifest.duration_sec.toFixed(2)} с · {manifest.duration_frames} кадров
            </dd>
          </div>
          <div>
            <dt>Сегменты</dt>
            <dd>
              {manifest.segments.length} · каты {manifest.cuts_sec.length}
            </dd>
          </div>
          <div className="editor-kv-wide">
            <dt>Аудио</dt>
            <dd>
              {manifest.audio.asset_id.slice(0, 8)} · in {manifest.audio.in.toFixed(2)} → out{" "}
              {manifest.audio.out.toFixed(2)} с
            </dd>
          </div>
        </dl>
      </div>

      {targets.length > 0 && (
        <div className="editor-qa-fix">
          <span>Исправить замечания:</span>
          {targets.map((target) => (
            <button
              key={target}
              type="button"
              className="editor-chip-btn"
              onClick={() => onGotoTab(target)}
            >
              {target}
            </button>
          ))}
        </div>
      )}

      <div className="editor-qa-section">
        <div className="editor-section-title">Проверки</div>
        <div className="editor-qa-checks">
          {qa.checks.map((check) => (
            <div
              key={check.id}
              className={`editor-qa-check editor-qa-check-${check.status}`}
            >
              <div className="editor-qa-check-head">
                <span className={`editor-qa-dot editor-qa-dot-${check.status}`} />
                <strong>{check.id}</strong>
                <span className={`editor-status-pill editor-status-${check.status}`}>
                  {statusLabel(check.status)}
                </span>
              </div>
              <div className="editor-qa-check-line" title={JSON.stringify(check.metric)}>
                <span>metric</span> {formatValue(check.metric)}
              </div>
              {check.expected !== null && check.expected !== undefined && (
                <div className="editor-qa-check-line" title={JSON.stringify(check.expected)}>
                  <span>expected</span> {formatValue(check.expected)}
                </div>
              )}
              {check.threshold !== null && check.threshold !== undefined && (
                <div className="editor-qa-check-line" title={JSON.stringify(check.threshold)}>
                  <span>threshold</span> {formatValue(check.threshold)}
                </div>
              )}
              {check.message && <div className="editor-qa-check-message">{check.message}</div>}
            </div>
          ))}
        </div>
      </div>

      <div className="editor-qa-section editor-export">
        <div className="editor-section-title-row">
          <span className="editor-section-title">Экспорт</span>
          <span className={`editor-strict-badge${exportStrict ? "" : " editor-strict-badge-off"}`}>
            QA_STRICT: {exportStrict ? "вкл" : "выкл"}
          </span>
        </div>
        <label className="editor-lrc-check">
          <input
            type="checkbox"
            checked={exportStrict}
            onChange={(event) => setExportStrict(event.target.checked)}
          />
          Блокировать экспорт при QA fail (QA_STRICT)
        </label>
        {exportBlocked && (
          <div className="editor-export-lock" role="alert">
            Экспорт заблокирован: QA статус fail при QA_STRICT=true. Исправьте замечания или
            снимите галочку строгого режима.
          </div>
        )}
        <div className="editor-export-actions">
          <button
            type="button"
            className="editor-chip-btn editor-chip-primary"
            disabled={Boolean(exportAction) || exportBlocked}
            onClick={handleDownloadZip}
          >
            Скачать zip
          </button>
          <button
            type="button"
            className="editor-chip-btn"
            disabled={Boolean(exportAction) || exportBlocked}
            onClick={() => void handleExportDrive()}
          >
            {exportAction === "drive" ? "Загружаем…" : "В Google Drive"}
          </button>
          <button
            type="button"
            className="editor-chip-btn"
            disabled={Boolean(exportAction) || exportBlocked}
            onClick={() => void handleExportTelegram()}
          >
            {exportAction === "telegram" ? "Отправляем…" : "В Telegram"}
          </button>
        </div>
        <label className="editor-field">
          <span>Telegram chat_id (опционально)</span>
          <input
            className="editor-lrc-input"
            type="text"
            placeholder="по умолчанию из .env"
            value={chatId}
            onChange={(event) => setChatId(event.target.value)}
          />
        </label>
        <div className="editor-lrc-meta">
          ZIP содержит mp4, render_manifest, QA-отчёт, ASS, контактный лист и promo_plan.json (если
          есть). Drive и Telegram используют подключения из настроек сервера; токены не попадают во
          фронтенд.
        </div>
        {exportNotice && <div className="editor-lrc-notice">{exportNotice}</div>}
        {exportError && (
          <div className="editor-lrc-error" role="alert">
            {exportError}
          </div>
        )}
      </div>
    </div>
  );
}
