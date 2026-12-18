import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  ApiError,
  clearCache,
  downloadDiagnosticsExport,
  formatBytes,
  loadCacheInfo,
  loadEffectiveSettings,
  loadLogs,
  resetSettings,
  updateSettings,
  type CacheInfo,
  type EffectiveSettings,
  type LogsTail,
  type SettingsUpdate,
  type SettingsValues,
} from "./api";

const FIELD_LABEL: Record<keyof SettingsValues, string> = {
  render_encoder: "Видеокодер",
  qa_strict: "QA_STRICT",
  llm_provider: "LLM-провайдер",
  llm_model: "LLM-модель",
  ollama_url: "Ollama URL",
  content_language: "Язык промо-текстов",
};

function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Неизвестная ошибка";
}

function SourceBadge({ source }: { source: string }) {
  return (
    <span className={`settings-source settings-source-${source}`}>
      {source === "override" ? "локально" : "из .env"}
    </span>
  );
}

export function SettingsPanel({
  onChanged,
  onRestartOnboarding,
}: {
  onChanged?: () => void;
  onRestartOnboarding?: () => void;
}) {
  const [data, setData] = useState<EffectiveSettings | null>(null);
  const [form, setForm] = useState<SettingsValues | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [cache, setCache] = useState<CacheInfo | null>(null);
  const [logs, setLogs] = useState<LogsTail | null>(null);
  const [logsLoading, setLogsLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const applyData = useCallback((next: EffectiveSettings) => {
    setData(next);
    setForm({ ...next.effective });
  }, []);

  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const next = await loadEffectiveSettings();
      applyData(next);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, [applyData]);

  const loadLogsTail = useCallback(async () => {
    setLogsLoading(true);
    try {
      setLogs(await loadLogs(200));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLogsLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
    void loadCacheInfo()
      .then(setCache)
      .catch(() => undefined);
  }, [reload]);

  const dirty = useMemo(() => {
    if (!data || !form) return false;
    return (Object.keys(FIELD_LABEL) as (keyof SettingsValues)[]).some(
      (key) => form[key] !== data.effective[key],
    );
  }, [data, form]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!data || !form || saving || !dirty) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    const patch: SettingsUpdate = {};
    for (const key of Object.keys(FIELD_LABEL) as (keyof SettingsValues)[]) {
      if (form[key] === data.effective[key]) continue;
      if (form[key] === data.baseline[key]) {
        // Returning to the .env value clears the local override instead of pinning it.
        (patch as Record<string, unknown>)[key] = null;
      } else {
        (patch as Record<string, unknown>)[key] = form[key];
      }
    }
    try {
      const next = await updateSettings(patch);
      applyData(next);
      setNotice("Настройки сохранены и применены без перезапуска.");
      onChanged?.();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    if (!window.confirm("Сбросить все локальные настройки к значениям из .env?")) return;
    setBusy("reset");
    setError(null);
    setNotice(null);
    try {
      const next = await resetSettings();
      applyData(next);
      setNotice("Локальные настройки сброшены к значениям из .env.");
      onChanged?.();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  };

  const handleClearCache = async () => {
    if (!window.confirm("Очистить локальный кэш ассетов? Проекты и исходники не затрагиваются.")) {
      return;
    }
    setBusy("cache");
    setError(null);
    setNotice(null);
    try {
      const result = await clearCache();
      setNotice(`Кэш очищен, освобождено ${formatBytes(result.freed_bytes)}.`);
      setCache(await loadCacheInfo());
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  };

  const overridesCount = data ? Object.keys(data.overrides).length : 0;

  return (
    <section className="panel" id="settings">
      <div className="panel-head">
        <h2>Настройки</h2>
        <span className="panel-meta">
          {data
            ? `${data.env} · локальных переопределений: ${overridesCount}`
            : loading
              ? "загрузка…"
              : "—"}
        </span>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-ok">{notice}</div>}

      {!data || !form ? (
        <div className="empty">{loading ? "Читаем настройки…" : "Нет данных"}</div>
      ) : (
        <form className="settings-form" onSubmit={submit}>
          <div className="settings-grid">
            <label className="field">
              <span>
                {FIELD_LABEL.render_encoder} <SourceBadge source={data.sources.render_encoder} />
              </span>
              <select
                value={form.render_encoder}
                onChange={(event) =>
                  setForm({ ...form, render_encoder: event.target.value as SettingsValues["render_encoder"] })
                }
              >
                <option value="auto">auto — nvenc с откатом на CPU</option>
                <option value="nvenc">nvenc — только GPU (ошибка, если недоступен)</option>
                <option value="libx264">libx264 — всегда CPU</option>
              </select>
              <em className="settings-hint">Используется для следующих запусков рендера.</em>
            </label>

            <label className="field">
              <span>
                {FIELD_LABEL.content_language} <SourceBadge source={data.sources.content_language} />
              </span>
              <select
                value={form.content_language}
                onChange={(event) =>
                  setForm({ ...form, content_language: event.target.value as SettingsValues["content_language"] })
                }
              >
                <option value="auto">auto — по языку лирики</option>
                <option value="ru">русский</option>
                <option value="en">english</option>
              </select>
              <em className="settings-hint">Влияет на генерацию промо-плана через LLM.</em>
            </label>

            <label className="field settings-check">
              <span>
                {FIELD_LABEL.qa_strict} <SourceBadge source={data.sources.qa_strict} />
              </span>
              <input
                type="checkbox"
                checked={form.qa_strict}
                onChange={(event) => setForm({ ...form, qa_strict: event.target.checked })}
              />
              <em className="settings-hint">
                Блокировать экспорт ZIP / Drive / Telegram, если QA-отчёт имеет статус fail.
              </em>
            </label>

            <label className="field">
              <span>
                {FIELD_LABEL.llm_provider} <SourceBadge source={data.sources.llm_provider} />
              </span>
              <select
                value={form.llm_provider}
                onChange={(event) =>
                  setForm({ ...form, llm_provider: event.target.value as SettingsValues["llm_provider"] })
                }
              >
                <option value="none">none — только детерминированный промо-план</option>
                <option value="ollama">ollama — локальная модель</option>
                <option value="groq">groq — зарезервировано</option>
              </select>
              <em className="settings-hint">Для офлайн-работы выберите none или ollama.</em>
            </label>

            <label className="field">
              <span>
                {FIELD_LABEL.llm_model} <SourceBadge source={data.sources.llm_model} />
              </span>
              <input
                value={form.llm_model}
                onChange={(event) => setForm({ ...form, llm_model: event.target.value })}
                placeholder="llama3.1:8b"
                maxLength={120}
                disabled={form.llm_provider !== "ollama"}
              />
            </label>

            <label className="field">
              <span>
                {FIELD_LABEL.ollama_url} <SourceBadge source={data.sources.ollama_url} />
              </span>
              <input
                value={form.ollama_url}
                onChange={(event) => setForm({ ...form, ollama_url: event.target.value })}
                placeholder="http://127.0.0.1:11434"
                maxLength={300}
                disabled={form.llm_provider !== "ollama"}
              />
            </label>
          </div>

          <div className="settings-actions">
            <button className="btn btn-primary" type="submit" disabled={saving || !dirty}>
              {saving ? "Сохраняем…" : "Сохранить настройки"}
            </button>
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => setForm({ ...data.effective })}
              disabled={saving || !dirty}
            >
              Отменить правки
            </button>
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => void handleReset()}
              disabled={busy !== null || saving || overridesCount === 0}
              title={overridesCount === 0 ? "Нет локальных переопределений" : undefined}
            >
              {busy === "reset" ? "Сбрасываем…" : "Сбросить к .env"}
            </button>
          </div>

          <p className="settings-hint settings-note">
            Локальные настройки хранятся в <code>{data.settings_file}</code> (папка workspace, не
            коммитится). Секреты — Google OAuth, Telegram-бот, Groq API-ключ — задаются только в{" "}
            <code>.env</code>. Рабочая папка: <code>{data.workspace_root}</code>.
          </p>
        </form>
      )}

      <div className="settings-sections">
        <div className="settings-card">
          <div className="settings-card-head">
            <h3>Кэш и диск</h3>
            <span className="panel-meta">{cache ? formatBytes(cache.size_bytes) : "—"}</span>
          </div>
          <p className="settings-hint">
            {cache
              ? `${cache.files} файлов в ${cache.path}. Очистка безопасна: проекты, исходники и токены не удаляются.`
              : "Размер кэша недоступен."}
          </p>
          <div className="settings-actions">
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => void loadCacheInfo().then(setCache).catch(() => undefined)}
              disabled={busy !== null}
            >
              Обновить
            </button>
            <button
              className="btn btn-danger-ghost"
              type="button"
              onClick={() => void handleClearCache()}
              disabled={busy !== null || !cache || cache.size_bytes === 0}
            >
              {busy === "cache" ? "Очищаем…" : "Очистить кэш"}
            </button>
          </div>
        </div>

        <div className="settings-card">
          <div className="settings-card-head">
            <h3>Логи и диагностика</h3>
            <span className="panel-meta">{logs ? formatBytes(logs.size_bytes) : "—"}</span>
          </div>
          <p className="settings-hint">
            Экспорт содержит ZIP с логами, результатом диагностики и безопасными настройками (без
            секретов). Приложите его к описанию проблемы.
          </p>
          <div className="settings-actions">
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => void loadLogsTail()}
              disabled={logsLoading}
            >
              {logsLoading ? "Читаем…" : logs ? "Обновить лог" : "Показать лог"}
            </button>
            <button className="btn btn-primary" type="button" onClick={downloadDiagnosticsExport}>
              Скачать диагностику (ZIP)
            </button>
          </div>
          {logs && (
            <pre className="settings-log" aria-label="Последние строки лога">
              {logs.lines.length > 0 ? logs.lines.join("\n") : "Лог пока пуст."}
            </pre>
          )}
          {logs && <div className="settings-hint settings-log-path">{logs.path}</div>}
        </div>

        <div className="settings-card">
          <div className="settings-card-head">
            <h3>Знакомство</h3>
          </div>
          <p className="settings-hint">
            Повторно пройти мастер первого запуска: аккаунт, папка, диагностика и первый проект.
          </p>
          <div className="settings-actions">
            <button
              className="btn btn-ghost"
              type="button"
              onClick={onRestartOnboarding}
              disabled={!onRestartOnboarding}
            >
              Пройти знакомство заново
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
