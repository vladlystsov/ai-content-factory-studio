import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  ApiError,
  createProject,
  deleteProject,
  downloadDiagnosticsExport,
  formatBytes,
  getProject,
  listProjects,
  loadDashboard,
  loadMe,
  loadStorage,
  loginLocal,
  logout,
  refreshDrive,
  syncProject,
  updateProject,
  type Diagnostics,
  type Health,
  type Me,
  type Meta,
  type ProjectCreateInput,
  type ProjectDetail,
  type ProjectManifest,
  type ProjectSummary,
  type StorageOverview,
  type SyncOutcome,
} from "./api";
import { Onboarding, ONBOARDING_DONE_KEY, ONBOARDING_STEP_KEY } from "./Onboarding";
import { SettingsPanel } from "./SettingsPanel";
import { TrackPanel } from "./TrackPanel";
import { QuickCreatePanel } from "./QuickCreatePanel";
import { EditorWorkspace } from "./editor/EditorWorkspace";

const STATUS_LABEL: Record<string, string> = {
  ok: "OK",
  warn: "Внимание",
  error: "Ошибка",
};

const SYNC_LABEL: Record<string, string> = {
  synced: "Синхронизирован",
  local: "Только локально",
  conflict: "Конфликт",
  error: "Ошибка синхронизации",
};

const RESOLUTIONS: { value: string; label: string }[] = [
  { value: "1080x1920", label: "1080 × 1920 (9:16)" },
  { value: "720x1280", label: "720 × 1280 (9:16)" },
  { value: "1080x1350", label: "1080 × 1350 (4:5)" },
];

const AUTH_ERROR_TEXT: Record<string, string> = {
  access_denied: "Доступ через Google отклонён.",
  invalid_state: "Сессия входа истекла или уже использована. Попробуйте войти снова.",
  missing_code: "Google не вернул код авторизации. Попробуйте снова.",
  google_not_configured: "Google OAuth не настроен: задайте GOOGLE_CLIENT_ID и GOOGLE_CLIENT_SECRET.",
};

function StatusDot({ status }: { status: string }) {
  return <span className={`dot dot-${status}`} aria-label={status} />;
}

function formatVersion(version: string) {
  return version.startsWith("v") ? version : `v${version}`;
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Неизвестная ошибка";
}

function readOnboardingDone(): boolean {
  try {
    return window.localStorage.getItem(ONBOARDING_DONE_KEY) === "1";
  } catch {
    return false;
  }
}

function syncLabel(project: ProjectSummary): string {
  if (
    project.sync_status === "local" &&
    !project.drive_folder_id &&
    project.synced_revision < project.revision
  ) {
    return SYNC_LABEL.local;
  }
  return SYNC_LABEL[project.sync_status] ?? project.sync_status;
}

function resultText(sync: SyncOutcome): string {
  if (sync.action === "conflict_remote" || sync.action === "conflict_local") {
    return `Обнаружен конфликт ревизий. Создана копия ${sync.conflict_file ?? ""}. Победа: ${
      sync.action === "conflict_remote" ? "версия из Drive" : "локальная версия"
    }.`;
  }
  if (sync.status === "error") return sync.message ?? "Ошибка синхронизации";
  if (sync.status === "synced") {
    return sync.action === "created"
      ? "Проект создан, папка и project.json загружены в Google Drive."
      : sync.action === "pushed"
        ? "Изменения загружены в Google Drive."
        : sync.action === "pulled"
          ? "Актуальная версия загружена из Google Drive."
          : "Проект синхронизирован.";
  }
  if (sync.status === "local") return "Проект сохранён локально.";
  return "Синхронизация завершена.";
}

// ---------------------------------------------------------------------- Diagnostics & roadmap
function DiagnosticsPanel({
  diagnostics,
  loading,
  meta,
}: {
  diagnostics: Diagnostics | null;
  loading: boolean;
  meta: Meta | null;
}) {
  return (
    <section className="grid" id="diagnostics">
      <div className="panel">
        <div className="panel-head">
          <h2>Окружение</h2>
          <div className="panel-head-actions">
            <span className="panel-meta">{diagnostics?.platform ?? "—"}</span>
            <button
              className="btn btn-ghost btn-sm"
              type="button"
              onClick={downloadDiagnosticsExport}
            >
              Скачать диагностику
            </button>
          </div>
        </div>
        {diagnostics ? (
          <ul className="check-list">
            {diagnostics.checks.map((check) => (
              <li key={check.id} className="check-row">
                <StatusDot status={check.status} />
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
        ) : (
          <div className="empty">{loading ? "Проверяем окружение…" : "Нет данных"}</div>
        )}
      </div>

      {meta && (
        <div className="panel">
          <div className="panel-head">
            <h2>Дорожная карта</h2>
            <span className="panel-meta">этап {meta.milestone}</span>
          </div>
          <ol className="roadmap roadmap-compact">
            {meta.milestones.map((item) => (
              <li key={item.id} className={`roadmap-item roadmap-${item.status}`}>
                <span className="roadmap-id">{item.id}</span>
                <span className="roadmap-title">{item.title}</span>
                <span className="roadmap-status">
                  {item.status === "in_progress" ? "в работе" : item.status === "done" ? "готово" : "план"}
                </span>
              </li>
            ))}
          </ol>
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------------- Login
function LoginPanel({
  me,
  authError,
  busy,
  onLocalLogin,
}: {
  me: Me | null;
  authError: string | null;
  busy: string | null;
  onLocalLogin: () => void;
}) {
  const googleConfigured = me?.auth.google_configured ?? false;
  const localEnabled = me?.auth.local_mode_enabled ?? false;
  const redirectUri = me?.auth.google_redirect_uri ?? "http://127.0.0.1:8000/auth/google/callback";

  return (
    <>
      <section className="hero">
        <div>
          <div className="eyebrow">ACF Studio · local-first · M6</div>
          <h1>Войдите, чтобы начать работу над промо-роликами</h1>
          <p className="hero-text">
            Загружайте треки, анализируйте BPM, тональность, энергию, секции, жанр и настроение
            офлайн, правьте параметры вручную. Проекты хранятся локально и синхронизируются с Google
            Drive: переносимый <code>project.json</code> и материалы остаются под вашим контролем.
          </p>
        </div>
        <div className="hero-card">
          <div className="hero-card-label">Вход в студию</div>
          <div className="hero-card-title">Аккаунт и синхронизация</div>
          {authError && <div className="alert alert-error">{authError}</div>}
          {googleConfigured ? (
            <a className="btn btn-primary btn-block" href="/auth/google/login">
              Войти через Google
            </a>
          ) : (
            <div className="setup-note">
              <strong>Google OAuth пока не настроен.</strong> Добавьте в <code>.env</code>:
              <ul>
                <li>
                  <code>GOOGLE_CLIENT_ID</code>
                </li>
                <li>
                  <code>GOOGLE_CLIENT_SECRET</code>
                </li>
                <li>
                  <code>DRIVE_SCOPE=full</code>
                </li>
              </ul>
              Redirect URI в Google Cloud Console: <code>{redirectUri}</code>. После изменения
              переменных перезапустите backend.
            </div>
          )}
          {localEnabled && (
            <button
              className="btn btn-ghost btn-block"
              onClick={onLocalLogin}
              disabled={busy === "local"}
            >
              {busy === "local" ? "Входим…" : "Продолжить в локальном режиме"}
            </button>
          )}
          <div className="hero-card-hint">
            Токены Google хранятся зашифрованными и никогда не попадают в интерфейс.
          </div>
        </div>
      </section>
    </>
  );
}

// ---------------------------------------------------------------------- New project modal
function NewProjectModal({
  onClose,
  onCreate,
}: {
  onClose: () => void;
  onCreate: (input: ProjectCreateInput) => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [fps, setFps] = useState(30);
  const [resolution, setResolution] = useState("1080x1920");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim() || saving) return;
    setSaving(true);
    setError(null);
    const [width, height] = resolution.split("x").map(Number);
    try {
      await onCreate({
        name: name.trim(),
        slug: slug.trim() ? slug.trim() : null,
        settings: { fps, resolution: [width, height] },
      });
    } catch (err) {
      setError(errorText(err));
      setSaving(false);
    }
  };

  return (
    <div className="modal-overlay" role="dialog" aria-modal="true" aria-label="Новый проект">
      <form className="modal" onSubmit={submit}>
        <div className="modal-head">
          <div>
            <div className="modal-kicker">Проект</div>
            <h2>Новый проект</h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} disabled={saving} aria-label="Закрыть">
            ✕
          </button>
        </div>
        <div className="modal-body">
          <label className="field">
            <span>Название</span>
            <input
              autoFocus
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="Например, Промо нового трека"
              maxLength={120}
              required
            />
          </label>
          <label className="field">
            <span>
              Slug <em>необязательно</em>
            </span>
            <input
              value={slug}
              onChange={(event) => setSlug(event.target.value)}
              placeholder="генерируется из названия"
              pattern="[A-Za-z0-9\- ]*"
              maxLength={64}
            />
          </label>
          <div className="field-row">
            <label className="field">
              <span>FPS</span>
              <select value={fps} onChange={(event) => setFps(Number(event.target.value))}>
                <option value={24}>24</option>
                <option value={25}>25</option>
                <option value={30}>30</option>
                <option value={50}>50</option>
                <option value={60}>60</option>
              </select>
            </label>
            <label className="field field-grow">
              <span>Разрешение</span>
              <select value={resolution} onChange={(event) => setResolution(event.target.value)}>
                {RESOLUTIONS.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {error && <div className="alert alert-error">{error}</div>}
          <p className="modal-hint">
            В рабочей папке появится <code>project.json</code>. Если Google Drive подключён, там
            будет создана папка проекта и загружен манифест.
          </p>
        </div>
        <div className="modal-foot">
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={saving}>
            Отмена
          </button>
          <button type="submit" className="btn btn-primary" disabled={saving || !name.trim()}>
            {saving ? "Создаём…" : "Создать проект"}
          </button>
        </div>
      </form>
    </div>
  );
}

// ---------------------------------------------------------------------- Project detail modal
function ProjectDetailModal({
  detail,
  loading,
  busy,
  driveConnected,
  onClose,
  onSync,
  onRefresh,
  onRename,
  onManifest,
  onChanged,
}: {
  detail: ProjectDetail | null;
  loading: boolean;
  busy: string | null;
  driveConnected: boolean;
  onClose: () => void;
  onSync: () => void;
  onRefresh: () => void;
  onRename: (name: string) => Promise<void>;
  onManifest: (manifest: ProjectManifest) => void;
  onChanged: () => void;
}) {
  const [name, setName] = useState(detail?.manifest.name ?? "");
  const [renameError, setRenameError] = useState<string | null>(null);
  const [renaming, setRenaming] = useState(false);
  const [editorOpen, setEditorOpen] = useState(false);

  useEffect(() => {
    setName(detail?.manifest.name ?? "");
    setRenameError(null);
  }, [detail?.project.id, detail?.manifest.name]);

  if (loading || !detail) {
    return (
      <div className="modal-overlay" role="dialog" aria-modal="true" aria-label="Проект">
        <div className="modal modal-wide">
          <div className="empty modal-loading">Загружаем проект…</div>
        </div>
      </div>
    );
  }

  const { project, manifest, remote_files: remoteFiles } = detail;
  const dirty = name.trim() !== manifest.name && name.trim().length > 0;

  const submitRename = async (event: FormEvent) => {
    event.preventDefault();
    if (!dirty || renaming) return;
    setRenaming(true);
    setRenameError(null);
    try {
      await onRename(name.trim());
    } catch (err) {
      setRenameError(errorText(err));
    } finally {
      setRenaming(false);
    }
  };

  return (
    <>
    <div className="modal-overlay" role="dialog" aria-modal="true" aria-label="Проект">
      <div className="modal modal-wide">
        <div className="modal-head">
          <div>
            <div className="modal-kicker">Проект · {project.slug}</div>
            <h2>{project.name}</h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Закрыть">
            ✕
          </button>
        </div>
        <div className="modal-body">
          <div className="detail-badges">
            <span className={`badge badge-${project.sync_status}`}>{syncLabel(project)}</span>
            <span className="badge badge-muted">ревизия {project.revision}</span>
            <span className="badge badge-muted">в Drive: {project.synced_revision}</span>
            <span className="badge badge-muted">статус: {project.status}</span>
          </div>

          {project.last_sync_error && (
            <div className="alert alert-error">Синхронизация: {project.last_sync_error}</div>
          )}

          <QuickCreatePanel projectId={project.id} onOpenEditor={() => setEditorOpen(true)} />

          <details className="details-block">
            <summary className="details-summary">Подробнее: треки, файлы, настройки проекта</summary>
            <div className="details-body">
              <div className="editor-entry">
                <div className="editor-entry-text">
                  <strong>Редактор (Pro)</strong>
                  <span>
                    CapCut-style рабочая область: LRC-студия, таймлайн с бит-сеткой, превью 9:16,
                    storyboard, стили, QA и рендер-очередь.
                  </span>
                </div>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => setEditorOpen(true)}>
                  Открыть редактор
                </button>
              </div>

              <div className="stat-row">
                <div className="stat">
                  <div className="stat-label">Локально</div>
                  <div className="stat-value">{formatBytes(detail.storage.local_bytes)}</div>
                  <div className="stat-sub">{detail.local_dir}</div>
                </div>
                <div className="stat">
                  <div className="stat-label">В Google Drive</div>
                  <div className="stat-value">{formatBytes(detail.storage.drive_bytes)}</div>
                  <div className="stat-sub">
                    {project.drive_folder_id ? `папка ${project.drive_folder_id}` : "папка ещё не создана"}
                  </div>
                </div>
                <div className="stat">
                  <div className="stat-label">Обновлён</div>
                  <div className="stat-value stat-value-sm">{formatDate(project.updated_at)}</div>
                  <div className="stat-sub">device: {manifest.device_id}</div>
                </div>
              </div>

              <form className="rename-form" onSubmit={submitRename}>
                <label className="field field-grow">
                  <span>Название проекта</span>
                  <input value={name} onChange={(event) => setName(event.target.value)} maxLength={120} />
                </label>
                <button type="submit" className="btn btn-ghost" disabled={!dirty || renaming}>
                  {renaming ? "Сохраняем…" : "Сохранить"}
                </button>
              </form>
              {renameError && <div className="alert alert-error">{renameError}</div>}

              <TrackPanel
                key={project.id}
                projectId={project.id}
                manifest={manifest}
                onManifest={onManifest}
                onChanged={onChanged}
              />

          <div className="detail-columns">
            <div>
              <h3 className="subhead">Файлы в папке Drive</h3>
              {remoteFiles.length === 0 ? (
                <div className="empty">
                  {driveConnected
                    ? "Файлы ещё не загружены. Нажмите «Синхронизировать»."
                    : "Google Drive не подключён."}
                </div>
              ) : (
                <div className="file-table-wrap">
                  <table className="file-table">
                    <thead>
                      <tr>
                        <th>Имя</th>
                        <th>Тип</th>
                        <th>Размер</th>
                        <th>Изменён</th>
                      </tr>
                    </thead>
                    <tbody>
                      {remoteFiles.map((file) => (
                        <tr key={file.id}>
                          <td className="file-name" title={file.id}>
                            {file.is_folder ? "📁 " : "📄 "}
                            {file.name}
                          </td>
                          <td>{file.is_folder ? "папка" : file.mime_type.replace("application/", "")}</td>
                          <td>{file.is_folder ? "—" : formatBytes(file.size)}</td>
                          <td>{formatDate(file.modified_time)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <p className="modal-hint">
                Файлы, положенные в папку проекта вручную, появятся здесь после синхронизации или
                «Обновить из Drive».
              </p>
            </div>
            <div>
              <h3 className="subhead">project.json</h3>
              <pre className="manifest-view">{JSON.stringify(manifest, null, 2)}</pre>
            </div>
          </div>
            </div>
          </details>
        </div>
        <div className="modal-foot">
          <button type="button" className="btn btn-ghost" onClick={onRefresh} disabled={busy !== null}>
            Обновить
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={onSync}
            disabled={!driveConnected || busy !== null}
            title={driveConnected ? undefined : "Google Drive не подключён"}
          >
            {busy === "sync" ? "Синхронизируем…" : "Синхронизировать с Drive"}
          </button>
        </div>
      </div>
    </div>
    {editorOpen && (
      <EditorWorkspace
        projectId={project.id}
        manifest={manifest}
        onClose={() => setEditorOpen(false)}
        onManifest={onManifest}
        onChanged={onChanged}
      />
    )}
    </>
  );
}

// ---------------------------------------------------------------------- Main app
function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [diagnostics, setDiagnostics] = useState<Diagnostics | null>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [storage, setStorage] = useState<StorageOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [backendError, setBackendError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: "ok" | "error" | "info"; text: string } | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [showNew, setShowNew] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [onboardingDone, setOnboardingDone] = useState<boolean>(() => readOnboardingDone());
  const authenticated = me?.authenticated === true;
  const driveConnected = me?.drive.connected === true;
  const isGoogleUser = authenticated && me?.user?.is_local === false;

  const loadWorkspaceData = useCallback(async () => {
    const currentMe = await loadMe();
    setMe(currentMe);
    if (currentMe.authenticated) {
      const [projectList, storageData] = await Promise.all([listProjects(), loadStorage()]);
      setProjects(projectList);
      setStorage(storageData);
    } else {
      setProjects([]);
      setStorage(null);
      setDetail(null);
      setSelectedId(null);
      setShowNew(false);
    }
  }, []);

  const refreshAll = useCallback(async () => {
    setLoading(true);
    setBackendError(null);
    try {
      const data = await loadDashboard();
      setHealth(data.health);
      setDiagnostics(data.diagnostics);
      setMeta(data.meta);
      await loadWorkspaceData();
    } catch (err) {
      setBackendError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, [loadWorkspaceData]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    // Existing users with projects should not be forced through the first-run wizard.
    if (!authenticated || onboardingDone || projects.length === 0) return;
    try {
      window.localStorage.setItem(ONBOARDING_DONE_KEY, "1");
    } catch {
      // ignore storage errors
    }
    setOnboardingDone(true);
  }, [authenticated, onboardingDone, projects.length]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("auth") === "error") {
      const reason = params.get("reason") ?? "unknown";
      setAuthError(AUTH_ERROR_TEXT[reason] ?? `Не удалось войти через Google (${reason}).`);
      window.history.replaceState({}, "", window.location.pathname);
    }
  }, []);

  const reloadAfterChange = useCallback(async () => {
    await loadWorkspaceData();
  }, [loadWorkspaceData]);

  const openProject = useCallback(async (id: string, silent = false) => {
    setSelectedId(id);
    if (!silent) {
      setDetail(null);
      setDetailLoading(true);
    }
    try {
      const data = await getProject(id);
      setDetail(data);
    } catch (err) {
      setNotice({ kind: "error", text: errorText(err) });
      if (!silent) {
        setSelectedId(null);
      }
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const handleLocalLogin = async () => {
    setBusy("local");
    setAuthError(null);
    setNotice(null);
    try {
      await loginLocal();
      await refreshAll();
    } catch (err) {
      setAuthError(errorText(err));
    } finally {
      setBusy(null);
    }
  };

  const handleLogout = async () => {
    setBusy("logout");
    try {
      await logout();
      setNotice(null);
      setDetail(null);
      setSelectedId(null);
      await refreshAll();
    } catch (err) {
      setNotice({ kind: "error", text: errorText(err) });
    } finally {
      setBusy(null);
    }
  };

  const handleCreate = async (input: ProjectCreateInput) => {
    const result = await createProject(input);
    setShowNew(false);
    const project = result.project;
    setNotice({
      kind: result.sync.status === "error" ? "error" : "ok",
      text: `«${project.name}»: ${resultText(result.sync)}`,
    });
    await reloadAfterChange();
    await openProject(project.id);
  };

  const handleSync = async (id: string) => {
    setBusy("sync");
    try {
      const result = await syncProject(id);
      setNotice({
        kind: result.sync.status === "error" || result.sync.status === "conflict" ? "error" : "ok",
        text: `«${result.project.name}»: ${resultText(result.sync)}`,
      });
      await reloadAfterChange();
      if (selectedId === id) {
        await openProject(id, true);
      }
    } catch (err) {
      setNotice({ kind: "error", text: errorText(err) });
    } finally {
      setBusy(null);
    }
  };

  const handleDelete = async (project: ProjectSummary) => {
    const ok = window.confirm(
      `Удалить проект «${project.name}» из списка? Файлы на диске и папка в Google Drive сохранятся.`,
    );
    if (!ok) return;
    setBusy(`delete:${project.id}`);
    try {
      await deleteProject(project.id);
      if (selectedId === project.id) {
        setSelectedId(null);
        setDetail(null);
      }
      setNotice({ kind: "info", text: `Проект «${project.name}» скрыт из списка. Файлы сохранены.` });
      await reloadAfterChange();
    } catch (err) {
      setNotice({ kind: "error", text: errorText(err) });
    } finally {
      setBusy(null);
    }
  };

  const handleRefreshDrive = async () => {
    setBusy("refresh-drive");
    setNotice(null);
    try {
      const result = await refreshDrive();
      const discovered = result.discovered.length;
      const changes = result.changes.changes.length;
      const parts: string[] = [];
      parts.push(discovered > 0 ? `Найдено новых проектов: ${discovered}.` : "Новых проектов в Drive нет.");
      if (result.changes.reset) {
        parts.push("Лента изменений сброшена (токен устарел).");
      } else if (result.changes.initialized) {
        parts.push("Отслеживание изменений Drive инициализировано.");
      } else {
        parts.push(`Изменений в Drive: ${changes}.`);
      }
      setNotice({ kind: "ok", text: parts.join(" ") });
      await reloadAfterChange();
    } catch (err) {
      setNotice({ kind: "error", text: errorText(err) });
    } finally {
      setBusy(null);
    }
  };

  const handleRename = async (newName: string) => {
    if (!selectedId) return;
    const result = await updateProject(selectedId, { name: newName });
    setDetail((prev) =>
      prev && prev.project.id === result.project.id
        ? { ...prev, project: result.project, manifest: result.manifest }
        : prev,
    );
    setNotice({
      kind: "ok",
      text:
        result.sync === null
          ? "Название не изменилось."
          : `«${result.project.name}»: ${resultText(result.sync)}`,
    });
    await reloadAfterChange();
    await openProject(selectedId, true);
  };

  const handleManifest = useCallback((manifest: ProjectManifest) => {
    setDetail((prev) =>
      prev && prev.project.id === manifest.project_id ? { ...prev, manifest } : prev,
    );
  }, []);

  const handleProjectChanged = useCallback(() => {
    if (!selectedId) return;
    void reloadAfterChange()
      .then(() => openProject(selectedId, true))
      .catch((err) => setNotice({ kind: "error", text: errorText(err) }));
  }, [selectedId, reloadAfterChange, openProject]);

  const finishOnboarding = useCallback(() => {
    try {
      window.localStorage.setItem(ONBOARDING_DONE_KEY, "1");
      window.localStorage.removeItem(ONBOARDING_STEP_KEY);
    } catch {
      // ignore storage errors
    }
    setOnboardingDone(true);
  }, []);

  const restartOnboarding = useCallback(() => {
    try {
      window.localStorage.removeItem(ONBOARDING_DONE_KEY);
      window.localStorage.removeItem(ONBOARDING_STEP_KEY);
    } catch {
      // ignore storage errors
    }
    setSelectedId(null);
    setDetail(null);
    setShowNew(false);
    setOnboardingDone(false);
  }, []);

  const backendOk = health?.status === "ok";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">AC</div>
          <div>
            <div className="brand-name">ACF Studio</div>
            <div className="brand-sub">AI Content Factory</div>
          </div>
        </div>
        {authenticated && (
          <nav className="nav">
            <a className="nav-item nav-item-active" href="#projects">
              Проекты
            </a>
            <a className="nav-item" href="#storage">
              Хранилище
            </a>
            <a className="nav-item" href="#settings">
              Настройки
            </a>
            <a className="nav-item" href="#diagnostics">
              Диагностика
            </a>
          </nav>
        )}
        <div className="topbar-right">
          <span className={`chip ${backendOk ? "chip-ok" : backendError ? "chip-error" : "chip-muted"}`}>
            <StatusDot status={backendOk ? "ok" : backendError ? "error" : "warn"} />
            {backendOk
              ? `Backend ${formatVersion(health?.version ?? "")}`
              : backendError
                ? "Backend offline"
                : "Проверка…"}
          </span>
          {authenticated && me?.user && (
            <>
              <span className="user-chip" title={me.user.email || me.user.id}>
                {me.user.picture_url ? (
                  <img className="avatar" src={me.user.picture_url} alt="" referrerPolicy="no-referrer" />
                ) : (
                  <span className="avatar avatar-fallback">
                    {(me.user.name || me.user.email || "?").slice(0, 1).toUpperCase()}
                  </span>
                )}
                <span className="user-name">{me.user.name || "Пользователь"}</span>
              </span>
              <button
                className="btn btn-ghost btn-sm"
                onClick={() => void handleLogout()}
                disabled={busy === "logout"}
              >
                {busy === "logout" ? "Выходим…" : "Выйти"}
              </button>
            </>
          )}
          <button className="btn btn-ghost btn-sm" onClick={() => void refreshAll()} disabled={loading}>
            {loading ? "Обновление…" : "Обновить"}
          </button>
        </div>
      </header>

      <main className="content">
        {backendError && (
          <div className="alert alert-error">
            <strong>Backend недоступен.</strong> Запусти <code>scripts\run.ps1</code> (или{" "}
            <code>uvicorn app.main:app --reload</code>) в корне репозитория и нажми «Обновить».{" "}
            <span className="alert-detail">{backendError}</span>
          </div>
        )}

        {authenticated && authError && (
          <div className="alert alert-error alert-dismissible">
            <span>{authError}</span>
            <button className="alert-close" onClick={() => setAuthError(null)} aria-label="Скрыть">
              ✕
            </button>
          </div>
        )}

        {notice && (
          <div className={`alert alert-${notice.kind} alert-dismissible`}>
            <span>{notice.text}</span>
            <button className="alert-close" onClick={() => setNotice(null)} aria-label="Скрыть">
              ✕
            </button>
          </div>
        )}

        {!authenticated ? (
          <LoginPanel
            me={me}
            authError={authError}
            busy={busy}
            onLocalLogin={() => void handleLocalLogin()}
          />
        ) : (
          <>
            {isGoogleUser && me?.drive.reauth_required && (
              <div className="alert alert-warn alert-action">
                <div>
                  <strong>Требуется повторный вход через Google.</strong> Срок действия токена истёк
                  или доступ отозван (в Testing mode Google ограничивает refresh token 7 днями).
                  Локальные проекты сохранены — войдите снова, чтобы продолжить синхронизацию.
                </div>
                <a className="btn btn-primary btn-sm" href="/auth/google/login">
                  Войти снова
                </a>
              </div>
            )}
            {!isGoogleUser && !driveConnected && (
              <div className="alert alert-info alert-action">
                <div>
                  <strong>Локальный режим.</strong> Проекты хранятся только в рабочей папке на этом
                  компьютере. Вход через Google подключает синхронизацию с Drive для вашего
                  Google-аккаунта; локальные проекты остаются в локальном рабочем пространстве.
                </div>
                {me?.auth.google_configured && (
                  <a className="btn btn-ghost btn-sm" href="/auth/google/login">
                    Подключить Google Drive
                  </a>
                )}
              </div>
            )}

            <section className="hero hero-compact">
              <div>
                <div className="eyebrow">ACF Studio · local-first · M6</div>
                <h1>Проекты</h1>
                <p className="hero-text">
                  Каждый проект — это папка с переносимым <code>project.json</code> и материалами.
                  Откройте проект, чтобы загрузить аудио, запустить офлайн-анализ трека (BPM, доли,
                  тональность, энергия, секции, жанр, настроение, вокал) и сохранить результат в{" "}
                  <code>track_analysis.json</code>. Локальная копия — источник истины, Google Drive —
                  синхронизация между устройствами.
                </p>
              </div>
              <div className="hero-card">
                <div className="hero-card-label">Рабочее пространство</div>
                <div className="hero-card-title">
                  {driveConnected ? "Google Drive подключён" : "Локальное хранилище"}
                </div>
                <p className="hero-card-text">
                  {driveConnected
                    ? `Папка «AI Content Factory», режим доступа: ${me?.drive.scope_mode ?? "full"}. Ревизия project.json растёт при каждом изменении.`
                    : "Google Drive не подключён: проекты создаются и открываются локально."}
                </p>
                <button className="btn btn-primary btn-block" onClick={() => setShowNew(true)}>
                  Новый проект
                </button>
                <button
                  className="btn btn-ghost btn-block"
                  onClick={() => void handleRefreshDrive()}
                  disabled={!driveConnected || busy !== null}
                  title={driveConnected ? undefined : "Google Drive не подключён"}
                >
                  {busy === "refresh-drive" ? "Проверяем Drive…" : "Обновить из Drive"}
                </button>
              </div>
            </section>

            {storage && (
              <section className="panel" id="storage">
                <div className="panel-head">
                  <h2>Хранилище</h2>
                  <span className="panel-meta">
                    {storage.drive.connected ? `Google Drive · scope ${storage.drive.scope_mode}` : "Google Drive не подключён"}
                  </span>
                </div>
                <div className="storage-grid">
                  <div className="storage-card">
                    <div className="storage-title">Google Drive</div>
                    {storage.drive.connected && storage.drive.quota_bytes ? (
                      <>
                        <div className="storage-numbers">
                          <span>{formatBytes(storage.drive.usage_bytes)}</span>
                          <span className="muted">из {formatBytes(storage.drive.quota_bytes)}</span>
                        </div>
                        <div className="bar" role="progressbar" aria-valuemin={0} aria-valuemax={100}>
                          <div
                            className="bar-fill"
                            style={{
                              width: `${Math.min(
                                100,
                                ((storage.drive.usage_bytes ?? 0) / storage.drive.quota_bytes) * 100,
                              ).toFixed(2)}%`,
                            }}
                          />
                        </div>
                        <div className="storage-sub">
                          Свободно: {formatBytes(storage.drive.available_bytes)} · занято в Drive:{" "}
                          {formatBytes(storage.drive.usage_in_drive_bytes)}
                        </div>
                      </>
                    ) : storage.drive.connected ? (
                      <div className="storage-sub">Квота недоступна для этого аккаунта.</div>
                    ) : (
                      <div className="storage-sub">
                        {storage.drive.reauth_required
                          ? "Требуется повторный вход через Google."
                          : "Подключите Google, чтобы видеть квоту и синхронизировать проекты."}
                      </div>
                    )}
                    {storage.drive.error && (
                      <div className="storage-error">Drive: {storage.drive.error}</div>
                    )}
                  </div>
                  <div className="storage-card">
                    <div className="storage-title">Локальная рабочая папка</div>
                    <div className="storage-numbers">
                      <span>{formatBytes(storage.local.total_bytes)}</span>
                      <span className="muted">всего</span>
                    </div>
                    <div className="storage-sub">
                      Проекты: {formatBytes(storage.local.projects_bytes)} · кэш:{" "}
                      {formatBytes(storage.local.cache_bytes)}
                    </div>
                    <div className="storage-projects">
                      {storage.projects.length === 0 ? (
                        <span className="muted">Проектов пока нет.</span>
                      ) : (
                        storage.projects.map((item) => (
                          <button
                            key={item.id}
                            className="storage-project"
                            onClick={() => void openProject(item.id)}
                            title="Открыть проект"
                          >
                            <span className="storage-project-name">{item.name}</span>
                            <span className="storage-project-size">
                              {formatBytes(item.local_bytes)} локально · {formatBytes(item.drive_bytes)} в
                              Drive
                            </span>
                          </button>
                        ))
                      )}
                    </div>
                  </div>
                </div>
              </section>
            )}

            <SettingsPanel
              onChanged={() => void refreshAll()}
              onRestartOnboarding={restartOnboarding}
            />

            <section className="panel" id="projects">
              <div className="panel-head">
                <h2>Проекты</h2>
                <span className="panel-meta">{projects.length}</span>
              </div>
              {projects.length === 0 ? (
                <div className="empty-state">
                  <div className="empty-icon">♪</div>
                  <div className="empty-title">Пока нет проектов</div>
                  <div className="empty-text">
                    Создайте первый проект: появится локальная папка с project.json, а при
                    подключённом Google Drive — папка и манифест в облаке.
                  </div>
                  <button className="btn btn-primary" onClick={() => setShowNew(true)}>
                    Создать первый проект
                  </button>
                </div>
              ) : (
                <div className="project-grid">
                  {projects.map((project) => (
                    <article key={project.id} className="project-card">
                      <div className="project-card-top">
                        <div className="project-title-wrap">
                          <div className="project-name">{project.name}</div>
                          <div className="project-slug">{project.slug}</div>
                        </div>
                        <span className={`badge badge-${project.sync_status}`}>{syncLabel(project)}</span>
                      </div>
                      {project.last_sync_error && (
                        <div className="project-error">{project.last_sync_error}</div>
                      )}
                      <dl className="project-meta">
                        <div>
                          <dt>Ревизия</dt>
                          <dd>
                            {project.revision}
                            {project.synced_revision !== project.revision && (
                              <span className="muted"> · в Drive {project.synced_revision}</span>
                            )}
                          </dd>
                        </div>
                        <div>
                          <dt>Обновлён</dt>
                          <dd>{formatDate(project.updated_at)}</dd>
                        </div>
                        <div>
                          <dt>Размер</dt>
                          <dd>
                            {formatBytes(project.local_bytes)}
                            <span className="muted"> · файлов в Drive: {project.remote_files_count}</span>
                          </dd>
                        </div>
                      </dl>
                      <div className="project-actions">
                        <button className="btn btn-primary btn-sm" onClick={() => void openProject(project.id)}>
                          Открыть
                        </button>
                        <button
                          className="btn btn-ghost btn-sm"
                          onClick={() => void handleSync(project.id)}
                          disabled={!driveConnected || busy !== null}
                          title={driveConnected ? undefined : "Google Drive не подключён"}
                        >
                          {busy === "sync" ? "…" : "Синхронизировать"}
                        </button>
                        <button
                          className="btn btn-danger-ghost btn-sm"
                          onClick={() => void handleDelete(project)}
                          disabled={busy !== null}
                        >
                          Удалить
                        </button>
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </section>
          </>
        )}

        <DiagnosticsPanel diagnostics={diagnostics} loading={loading} meta={meta} />
      </main>

      {authenticated && !onboardingDone && (
        <Onboarding
          me={me}
          diagnostics={diagnostics}
          loading={loading}
          projectsCount={projects.length}
          busy={busy}
          onRefresh={refreshAll}
          onCreateProject={() => setShowNew(true)}
          onFinish={finishOnboarding}
        />
      )}

      {showNew && (
        <NewProjectModal
          onClose={() => setShowNew(false)}
          onCreate={handleCreate}
        />
      )}

      {selectedId && (
        <ProjectDetailModal
          detail={detail}
          loading={detailLoading}
          busy={busy}
          driveConnected={driveConnected}
          onClose={() => {
            setSelectedId(null);
            setDetail(null);
          }}
          onSync={() => void handleSync(selectedId)}
          onRefresh={() => void openProject(selectedId, true)}
          onRename={handleRename}
          onManifest={handleManifest}
          onChanged={handleProjectChanged}
        />
      )}

      <footer className="footer">
        <span>{health?.name ?? "AI Content Factory Studio"}</span>
        <span>schema v{health?.schema_version ?? 1} · local-first · Windows MVP</span>
      </footer>
    </div>
  );
}

export default App;
