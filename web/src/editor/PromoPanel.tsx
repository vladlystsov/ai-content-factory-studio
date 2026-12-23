import { useEffect, useState } from "react";
import type { EditorDataSource } from "./adapter/editorDataSource";
import { errorText, type PromoMeta, type PromoPlan } from "./editorApi";
import { getJob, planFootage } from "../api";
import { startMotionOverlayRender } from "./editorApi";

export type PromoPanelProps = {
  trackId: string | null;
  dataSource: EditorDataSource;
  onChanged?: () => void;
  onRefresh?: () => void;
};

const PLATFORMS = [
  { value: "reels", label: "Reels" },
  { value: "shorts", label: "Shorts" },
  { value: "tiktok", label: "TikTok" },
];

export function PromoPanel({ trackId, dataSource, onChanged, onRefresh }: PromoPanelProps) {
  const [promo, setPromo] = useState<PromoPlan | null>(null);
  const [promoMeta, setPromoMeta] = useState<PromoMeta | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [platform, setPlatform] = useState("reels");
  const [generating, setGenerating] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);
  const [copied, setCopied] = useState<string | null>(null);
  const [motionBusy, setMotionBusy] = useState(false);

  useEffect(() => {
    if (!trackId) {
      setPromo(null);
      setPromoMeta(null);
      setError(null);
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    setNotice(null);
    void dataSource
      .getPromo(trackId)
      .then((bundle) => {
        if (cancelled) return;
        setPromo(bundle?.promo ?? null);
        setPromoMeta(bundle?.meta ?? null);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(errorText(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [dataSource, trackId, reloadToken]);

  useEffect(() => {
    setCopied(null);
    setNotice(null);
  }, [trackId]);


  async function handleMotionOverlay(): Promise<void> {
    if (!trackId || motionBusy) return;
    setMotionBusy(true);
    setError(null);
    setNotice(null);
    try {
      const started = await startMotionOverlayRender(trackId, "webm", true);
      const jobId = (started as any).job_id || (started as any).job?.id;
      if (!jobId) throw new Error("Не удалось запустить motion overlay job");
      setNotice("Motion overlay: рендер запущен...");
      for (;;) {
        const job = await getJob(jobId);
        if (job.status === "done") {
          const assetId = (job.result as any)?.overlay_asset_id;
          const attached = Boolean((job.result as any)?.attached_to_timeline);
          setNotice(
            assetId
              ? `Motion overlay готов (asset: ${assetId})${attached ? ", добавлен в таймлайн как дорожка motion_overlay" : ""}.`
              : "Motion overlay готов."
          );
          onRefresh?.();
          onChanged?.();
          break;
        }
        if (job.status === "failed" || job.status === "cancelled") {
          throw new Error(String(job.error || `Job ${job.status}`));
        }
        await new Promise((r) => setTimeout(r, 1500));
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setMotionBusy(false);
    }
  }
  async function handleGenerate(withMoodBg = false): Promise<void> {
    if (!trackId || generating) return;
    setGenerating(true);
    setError(null);
    setNotice(null);
    try {
      const bundle = await dataSource.generatePromo(trackId, platform);
      setPromo(bundle.promo);
      setPromoMeta(bundle.meta ?? null);
      let extra = "";
      if (withMoodBg) {
        try {
          await planFootage(trackId, { variant: 1, duration_limit_sec: 20, background_mode: "mood", start_mode: "start", allow_fallback_background: true });
          extra = " Mood-фон (цвет по настроению) запланирован.";
        } catch {
          extra = " Mood-фон не удалось запланировать.";
        }
      }
      setNotice("Промо-план сгенерирован и сохранён в трек." + extra);
      onChanged?.();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setGenerating(false);
    }
  }

  async function copyText(key: string, value: string): Promise<void> {
    try {
      if (navigator.clipboard) await navigator.clipboard.writeText(value);
      setCopied(key);
    } catch {
      setError("Не удалось скопировать текст в буфер обмена");
    }
  }

  const validation = promo?.validation;
  const validationOk =
    validation &&
    validation.schema === "pass" &&
    validation.rules === "pass" &&
    validation.critic === "pass";
  const sourceLabel = promoMeta
    ? promoMeta.source === "ollama" || promoMeta.source === "llm"
      ? `LLM · ${promoMeta.provider || "ollama"}${promoMeta.model ? ` · ${promoMeta.model}` : ""}`
      : promoMeta.source === "deterministic"
        ? "детерминированный план"
        : promoMeta.source || "неизвестно"
    : null;
  const skillSteps = promoMeta?.skills ? Object.keys(promoMeta.skills) : [];

  return (
    <div className="editor-inspector-block editor-m5" aria-label="Промо-план">
      <div className="editor-lrc-head">
        <div>
          <div className="editor-section-title">Promo Plan</div>
          <div className="editor-lrc-meta">
            {trackId ? `трек ${trackId.slice(0, 8)} · ${platform}` : "нет активного трека"}
            {promo ? " · план сохранён" : ""}
          </div>
        </div>
        <div className="editor-lrc-actions">
          <button
            type="button"
            className="editor-chip-btn"
            disabled={!trackId || loading}
            onClick={() => setReloadToken((value) => value + 1)}
          >
            Обновить
          </button>
        </div>
      </div>

      {!trackId ? (
        <div className="editor-placeholder-card editor-placeholder-muted">
          <strong>Нет активного трека</strong>
          <span>Создайте трек и соберите LRC/EDL — промо-план возьмёт хук, секцию и настроение из них.</span>
        </div>
      ) : (
        <>
          <div className="editor-promo-controls">
            <label className="editor-field">
              <span>Площадка</span>
              <select
                className="editor-lrc-select"
                value={platform}
                onChange={(event) => setPlatform(event.target.value)}
              >
                {PLATFORMS.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="editor-chip-btn editor-chip-primary"
              disabled={generating}
              onClick={() => void handleGenerate(false)}
            >
              {generating
                ? "Генерируем…"
                : promo
                  ? "Перегенерировать"
                  : "Сгенерировать"}
            </button>
            <button
              type="button"
              className="editor-chip-btn"
              disabled={generating}
              onClick={() => void handleGenerate(true)}
              title="Сгенерировать промо и подобрать mood-фон (цвет по настроению трека)"
            >
              Промо + mood-фон
            </button>
            <button
              type="button"
              className="editor-chip-btn"
              disabled={generating || motionBusy || !trackId}
              onClick={() => void handleMotionOverlay()}
              title="Собрать motion overlay (Remotion) и зарегистрировать как ассет"
            >
              {motionBusy ? "Motion..." : "Motion overlay в таймлайн"}
            </button>
          </div>

          {notice && <div className="editor-lrc-notice">{notice}</div>}
          {error && (
            <div className="editor-lrc-error" role="alert">
              <span>{error}</span>
              <button
                type="button"
                className="editor-chip-btn"
                onClick={() => setReloadToken((value) => value + 1)}
              >
                Повторить
              </button>
            </div>
          )}

          {loading && !promo ? (
            <div className="editor-placeholder-muted">Загружаем промо-план…</div>
          ) : !promo ? (
            <div className="editor-placeholder-card editor-placeholder-muted">
              <strong>Промо-план ещё не создан</strong>
              <span>
                Нажмите «Сгенерировать» — video_hook, подпись, идея съёмки и стратегия соберутся из
                хука LRC/EDL, секции и настроения трека. Схема и правила проверяются на бэкенде.
              </span>
            </div>
          ) : (
            <>
              <div className="editor-promo-validation">
                <span
                  className={`editor-status-pill ${validationOk ? "editor-status-pass" : "editor-status-fail"}`}
                >
                  {validationOk ? "валиден" : "есть fail"}
                </span>
                <span className={`editor-status-pill editor-status-${validation?.schema === "pass" ? "pass" : "fail"}`}>
                  schema {validation?.schema ?? "—"}
                </span>
                <span className={`editor-status-pill editor-status-${validation?.rules === "pass" ? "pass" : "fail"}`}>
                  rules {validation?.rules ?? "—"}
                </span>
                <span className={`editor-status-pill editor-status-${validation?.critic === "pass" ? "pass" : "fail"}`}>
                  critic {validation?.critic ?? "—"}
                </span>
              </div>

              {sourceLabel && (
                <div className="editor-promo-source">
                  <span>
                    Источник: {sourceLabel}
                    {promoMeta?.platform ? ` · ${promoMeta.platform}` : ""}
                  </span>
                  {skillSteps.length > 0 && (
                    <span title={skillSteps.map((step) => `${step}: ${promoMeta?.skills?.[step]?.source ?? "—"}`).join("; ")}>
                      шаги: {skillSteps.join(" → ")}
                    </span>
                  )}
                </div>
              )}

              <div className="editor-promo-field">
                <div className="editor-promo-field-head">
                  <span>Видео-хук</span>
                  <button
                    type="button"
                    className="editor-chip-btn"
                    onClick={() => void copyText("hook", promo.video_hook)}
                  >
                    {copied === "hook" ? "Скопировано" : "Копировать"}
                  </button>
                </div>
                <p className="editor-promo-text editor-promo-hook">{promo.video_hook}</p>
              </div>

              <div className="editor-promo-field">
                <div className="editor-promo-field-head">
                  <span>Подпись к посту</span>
                  <button
                    type="button"
                    className="editor-chip-btn"
                    onClick={() => void copyText("caption", promo.post_caption)}
                  >
                    {copied === "caption" ? "Скопировано" : "Копировать"}
                  </button>
                </div>
                <p className="editor-promo-text">{promo.post_caption}</p>
              </div>

              <div className="editor-promo-field">
                <div className="editor-promo-field-head">
                  <span>Идея съёмки</span>
                  <button
                    type="button"
                    className="editor-chip-btn"
                    onClick={() => void copyText("idea", promo.filming_idea)}
                  >
                    {copied === "idea" ? "Скопировано" : "Копировать"}
                  </button>
                </div>
                <p className="editor-promo-text">{promo.filming_idea}</p>
              </div>

              <div className="editor-promo-field">
                <div className="editor-promo-field-head">
                  <span>Стратегия</span>
                </div>
                <ol className="editor-promo-strategy">
                  {promo.promo_strategy.map((step, index) => (
                    <li key={`${index}-${step}`}>{step}</li>
                  ))}
                </ol>
              </div>

              {promo.moment_analysis && (
                <div className="editor-promo-field">
                  <div className="editor-promo-field-head">
                    <span>Анализ момента</span>
                  </div>
                  <dl className="editor-kv">
                    <div>
                      <dt>Секция</dt>
                      <dd>{promo.moment_analysis.section}</dd>
                    </div>
                    <div>
                      <dt>Настроение</dt>
                      <dd>{promo.moment_analysis.mood}</dd>
                    </div>
                    <div>
                      <dt>Энергия</dt>
                      <dd>{promo.moment_analysis.energy.toFixed(2)}</dd>
                    </div>
                    <div>
                      <dt>Хук-строка</dt>
                      <dd>{promo.moment_analysis.hook_line}</dd>
                    </div>
                  </dl>
                </div>
              )}

              <div className="editor-lrc-meta">
                План сохраняется в <code>tracks/{promo.track_id}/promo_plan.json</code> и попадает в
                zip-экспорт рендера. Если на сервере включён Ollama, используется LLM-раннер с
                fallback на детерминированный план.
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
