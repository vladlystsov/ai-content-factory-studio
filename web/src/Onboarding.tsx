import { useEffect, useState } from "react";
import {
  loadEffectiveSettings,
  type Diagnostics,
  type EffectiveSettings,
  type Me,
} from "./api";

export const ONBOARDING_DONE_KEY = "acf.onboarding.done.v1";
export const ONBOARDING_STEP_KEY = "acf.onboarding.step.v1";

const STEPS = ["Старт", "Аккаунт", "Папка", "Диагностика", "Первый проект"] as const;

const STATUS_LABEL: Record<string, string> = {
  ok: "OK",
  warn: "Внимание",
  error: "Ошибка",
};

function readStep(): number {
  try {
    const raw = Number(window.localStorage.getItem(ONBOARDING_STEP_KEY));
    if (Number.isInteger(raw) && raw >= 0 && raw < STEPS.length) return raw;
  } catch {
    // ignore storage errors
  }
  return 0;
}

function saveStep(step: number): void {
  try {
    window.localStorage.setItem(ONBOARDING_STEP_KEY, String(step));
  } catch {
    // ignore storage errors
  }
}

export function Onboarding({
  me,
  diagnostics,
  loading,
  projectsCount,
  busy,
  onRefresh,
  onCreateProject,
  onFinish,
}: {
  me: Me | null;
  diagnostics: Diagnostics | null;
  loading: boolean;
  projectsCount: number;
  busy: string | null;
  onRefresh: () => Promise<void> | void;
  onCreateProject: () => void;
  onFinish: () => void;
}) {
  const [step, setStep] = useState<number>(() => readStep());
  const [settings, setSettings] = useState<EffectiveSettings | null>(null);

  useEffect(() => {
    void loadEffectiveSettings()
      .then(setSettings)
      .catch(() => undefined);
  }, []);

  const goTo = (next: number) => {
    const bounded = Math.max(0, Math.min(STEPS.length - 1, next));
    setStep(bounded);
    saveStep(bounded);
  };

  const finish = () => {
    try {
      window.localStorage.removeItem(ONBOARDING_STEP_KEY);
    } catch {
      // ignore storage errors
    }
    onFinish();
  };

  const driveConnected = me?.drive.connected === true;
  const googleConfigured = me?.auth.google_configured ?? false;
  const isGoogleUser = me?.user?.is_local === false;
  const errorChecks = diagnostics?.checks.filter((check) => check.status === "error") ?? [];
  const warnChecks = diagnostics?.checks.filter((check) => check.status === "warn") ?? [];
  const ffmpegMissing = errorChecks.some((check) => check.id === "media.ffmpeg");
  const workspacePath = settings?.workspace_root ?? diagnostics?.workspace_root ?? "workspace";

  return (
    <div className="onboarding-overlay" role="dialog" aria-modal="true" aria-label="Знакомство с ACF Studio">
      <div className="onboarding-card">
        <div className="onboarding-head">
          <div className="onboarding-brand">
            <div className="brand-mark">AC</div>
            <div>
              <div className="onboarding-title">AI Content Factory Studio</div>
              <div className="onboarding-sub">первый запуск · шаг {step + 1} из {STEPS.length}</div>
            </div>
          </div>
          <button className="btn btn-ghost btn-sm" type="button" onClick={finish}>
            Пропустить
          </button>
        </div>

        <ol className="onboarding-steps" aria-label="Шаги знакомства">
          {STEPS.map((label, index) => (
            <li
              key={label}
              className={`onboarding-step ${index === step ? "onboarding-step-active" : ""} ${
                index < step ? "onboarding-step-done" : ""
              }`}
              aria-current={index === step ? "step" : undefined}
            >
              <span className="onboarding-step-num">{index < step ? "✓" : index + 1}</span>
              <span className="onboarding-step-label">{label}</span>
            </li>
          ))}
        </ol>

        <div className="onboarding-body">
          {step === 0 && (
            <div className="onboarding-pane">
              <h2>Трек → готовый промо-ролик за один пайплайн</h2>
              <p className="onboarding-text">
                ACF Studio работает локально на вашем компьютере: проекты хранятся в рабочей папке, а
                при подключении Google Drive синхронизируются с облаком. Секреты и токены остаются
                на этой машине.
              </p>
              <ul className="onboarding-features">
                <li>
                  <strong>Импорт и анализ.</strong> Загрузите аудио и видео: BPM, тональность,
                  энергия, секции, жанр и настроение считаются офлайн.
                </li>
                <li>
                  <strong>LRC-студия и футажи.</strong> Отредактируйте лирику, соберите сториборд под
                  бит и настройте стиль субтитров.
                </li>
                <li>
                  <strong>Рендер и QA.</strong> Получите вертикальные варианты 1080×1920 с
                  субтитрами, автоматическим QA-отчётом и контактным листом.
                </li>
                <li>
                  <strong>Промо и экспорт.</strong> Сгенерируйте промо-план, скачайте ZIP или
                  отправьте результат в Drive / Telegram.
                </li>
              </ul>
              <p className="onboarding-text">
                Дальше — короткая настройка: аккаунт, папка проектов, проверка окружения и создание
                первого проекта. Это займёт меньше минуты.
              </p>
            </div>
          )}

          {step === 1 && (
            <div className="onboarding-pane">
              <h2>Аккаунт и синхронизация</h2>
              {me?.user ? (
                <div className="onboarding-user">
                  {me.user.picture_url ? (
                    <img className="avatar" src={me.user.picture_url} alt="" referrerPolicy="no-referrer" />
                  ) : (
                    <span className="avatar avatar-fallback">
                      {(me.user.name || me.user.email || "?").slice(0, 1).toUpperCase()}
                    </span>
                  )}
                  <div>
                    <div className="onboarding-user-name">{me.user.name || "Пользователь"}</div>
                    <div className="onboarding-user-sub">
                      {me.user.email || me.user.id} · {isGoogleUser ? "Google-аккаунт" : "локальный режим"}
                    </div>
                  </div>
                </div>
              ) : (
                <p className="onboarding-text">Аккаунт ещё не выбран.</p>
              )}

              {driveConnected ? (
                <div className="alert alert-ok">
                  <strong>Google Drive подключён.</strong> Проекты и <code>project.json</code> будут
                  синхронизироваться в папку <code>{settings?.capabilities.drive_root_folder ?? "AI Content Factory"}</code>.
                </div>
              ) : (
                <div className="alert alert-info">
                  <strong>Google Drive пока не подключён.</strong>{" "}
                  {googleConfigured
                    ? "Можно подключить его сейчас или работать локально — синхронизацию можно включить позже."
                    : "Google OAuth не настроен в .env; приложение работает в локальном режиме."}
                </div>
              )}

              <p className="onboarding-text">
                {isGoogleUser
                  ? "Вы вошли через Google: токены хранятся зашифрованными, а Drive используется только для папок проектов."
                  : "Локальный режим не требует аккаунта Google: проекты хранятся только на этом компьютере."}
              </p>

              <div className="onboarding-actions-inline">
                {!driveConnected && googleConfigured && (
                  <a className="btn btn-primary" href="/auth/google/login">
                    {isGoogleUser ? "Переподключить Google Drive" : "Подключить Google Drive"}
                  </a>
                )}
                {!driveConnected && busy === "local" && (
                  <span className="muted">Входим…</span>
                )}
              </div>
            </div>
          )}

          {step === 2 && (
            <div className="onboarding-pane">
              <h2>Где хранить проекты</h2>
              <p className="onboarding-text">
                Проекты, исходники, рендеры и логи лежат в локальной рабочей папке. Каждый проект —
                это отдельная папка с <code>project.json</code> и материалами.
              </p>
              <dl className="onboarding-kv">
                <div>
                  <dt>Рабочая папка</dt>
                  <dd>
                    <code>{workspacePath}</code>
                  </dd>
                </div>
                <div>
                  <dt>Папка в Google Drive</dt>
                  <dd>
                    <code>{settings?.capabilities.drive_root_folder ?? "AI Content Factory"}</code>
                    {driveConnected ? " · синхронизация включена" : " · Drive не подключён"}
                  </dd>
                </div>
                <div>
                  <dt>Режим доступа Drive</dt>
                  <dd>
                    <code>{settings?.capabilities.drive_scope ?? me?.drive.scope_mode ?? "full"}</code>
                    {me?.drive.scope_mode === "file"
                      ? " (приложение видит только созданные им файлы)"
                      : " (полный доступ к папке проектов)"}
                  </dd>
                </div>
              </dl>
              <p className="onboarding-hint">
                Чтобы перенести рабочую папку, задайте <code>ACF_WORKSPACE_ROOT</code> в{" "}
                <code>.env</code> и перезапустите приложение. Название папки в Drive меняется через{" "}
                <code>ACF_DRIVE_ROOT_FOLDER</code>.
              </p>
            </div>
          )}

          {step === 3 && (
            <div className="onboarding-pane">
              <h2>Проверка окружения</h2>
              <p className="onboarding-text">
                Проверяем то, без чего не обойтись: FFmpeg, кодировщик видео, место на диске,
                OAuth/Drive, доступность локальной LLM и экспорт в Telegram.
              </p>
              {diagnostics ? (
                <>
                  <div
                    className={`alert ${
                      diagnostics.status === "ok"
                        ? "alert-ok"
                        : diagnostics.status === "error"
                          ? "alert-error"
                          : "alert-warn"
                    }`}
                  >
                    {diagnostics.status === "ok" && (
                      <>Всё готово: критичных проблем не найдено.</>
                    )}
                    {diagnostics.status === "warn" && (
                      <>
                        Есть предупреждения ({warnChecks.length}): приложение запустится, но часть
                        возможностей может быть недоступна.
                      </>
                    )}
                    {diagnostics.status === "error" && (
                      <>
                        Найдены ошибки ({errorChecks.length}): без них ключевые функции не
                        заработают. Исправьте и нажмите «Проверить снова».
                      </>
                    )}
                  </div>
                  <ul className="check-list">
                    {diagnostics.checks.map((check) => (
                      <li key={check.id} className="check-row">
                        <span className={`dot dot-${check.status}`} aria-label={check.status} />
                        <div className="check-main">
                          <div className="check-label">
                            {check.label}
                            <span className={`check-status check-${check.status}`}>
                              {STATUS_LABEL[check.status] ?? check.status}
                            </span>
                          </div>
                          <div className="check-detail" title={check.path ?? check.detail}>
                            {check.detail}
                          </div>
                        </div>
                      </li>
                    ))}
                  </ul>
                  {ffmpegMissing && (
                    <div className="alert alert-error">
                      <strong>FFmpeg не найден.</strong> Установите его командой{" "}
                      <code>winget install Gyan.FFmpeg</code> (или положите в <code>C:\ffmpeg\bin</code>),
                      перезапустите backend и нажмите «Проверить снова». Без FFmpeg недоступны импорт
                      не-WAV аудио, анализ видео и рендер.
                    </div>
                  )}
                </>
              ) : (
                <div className="empty">{loading ? "Проверяем окружение…" : "Нет данных диагностики"}</div>
              )}
              <div className="onboarding-actions-inline">
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={() => void onRefresh()}
                  disabled={loading}
                >
                  {loading ? "Проверяем…" : "Проверить снова"}
                </button>
              </div>
            </div>
          )}

          {step === 4 && (
            <div className="onboarding-pane">
              <h2>{projectsCount > 0 ? "Проекты уже есть" : "Первый проект"}</h2>
              {projectsCount > 0 ? (
                <>
                  <p className="onboarding-text">
                    В рабочем пространстве уже {projectsCount}{" "}
                    {projectsCount === 1 ? "проект" : projectsCount < 5 ? "проекта" : "проектов"}. Можно
                    сразу перейти к работе.
                  </p>
                  <div className="onboarding-actions-inline">
                    <button className="btn btn-primary" type="button" onClick={finish}>
                      Завершить знакомство
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <p className="onboarding-text">
                    Создайте первый проект: появится локальная папка с <code>project.json</code>
                    {driveConnected ? ", а также папка и манифест в Google Drive" : ""}. Внутри
                    проекта вы загрузите трек, лирику, футажи и запустите рендер.
                  </p>
                  <div className="onboarding-actions-inline">
                    <button
                      className="btn btn-primary"
                      type="button"
                      onClick={() => {
                        finish();
                        onCreateProject();
                      }}
                    >
                      Создать первый проект
                    </button>
                  </div>
                </>
              )}
              <p className="onboarding-hint">
                Знакомство можно открыть снова из раздела «Настройки» → «Пройти знакомство заново».
              </p>
            </div>
          )}
        </div>

        <div className="onboarding-foot">
          <button
            className="btn btn-ghost"
            type="button"
            onClick={() => goTo(step - 1)}
            disabled={step === 0}
          >
            Назад
          </button>
          <div className="onboarding-foot-right">
            {step < STEPS.length - 1 ? (
              <button className="btn btn-primary" type="button" onClick={() => goTo(step + 1)}>
                Далее
              </button>
            ) : (
              <button className="btn btn-ghost" type="button" onClick={finish}>
                Пропустить
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
