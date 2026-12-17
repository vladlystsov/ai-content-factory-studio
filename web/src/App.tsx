import { useCallback, useEffect, useState } from "react";
import { loadDashboard, type Diagnostics, type Health, type Meta } from "./api";

const STATUS_LABEL: Record<string, string> = {
  ok: "OK",
  warn: "Внимание",
  error: "Ошибка",
};

function StatusDot({ status }: { status: string }) {
  return <span className={`dot dot-${status}`} aria-label={status} />;
}

function formatVersion(version: string) {
  return version.startsWith("v") ? version : `v${version}`;
}

function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [diagnostics, setDiagnostics] = useState<Diagnostics | null>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await loadDashboard();
      setHealth(data.health);
      setDiagnostics(data.diagnostics);
      setMeta(data.meta);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось связаться с backend");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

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
        <nav className="nav">
          <span className="nav-item nav-item-active">Проекты</span>
          <span className="nav-item">Хранилище</span>
          <span className="nav-item">Настройки</span>
        </nav>
        <div className="topbar-right">
          <span className={`chip ${backendOk ? "chip-ok" : error ? "chip-error" : "chip-muted"}`}>
            <StatusDot status={backendOk ? "ok" : error ? "error" : "warn"} />
            {backendOk ? `Backend ${formatVersion(health?.version ?? "")}` : error ? "Backend offline" : "Проверка…"}
          </span>
          <button className="btn btn-ghost" onClick={() => void refresh()} disabled={loading}>
            {loading ? "Проверка…" : "Обновить"}
          </button>
        </div>
      </header>

      <main className="content">
        <section className="hero">
          <div>
            <div className="eyebrow">M0 · Foundations</div>
            <h1>Рабочее пространство для промо-роликов под трек</h1>
            <p className="hero-text">
              Локальный пайплайн: анализ трека, LRC-студия, футажи под бит, точный рендер и
              программный QA. Сейчас заложен фундамент: контракты, API, тесты и фикстуры.
            </p>
          </div>
          <div className="hero-card">
            <div className="hero-card-label">Следующий этап</div>
            <div className="hero-card-title">M1 · Auth + Drive + Projects</div>
            <p className="hero-card-text">
              Вход через Google, полный доступ к папке проектов в Drive и переносимый
              <code>project.json</code>.
            </p>
            <button className="btn btn-primary" disabled title="Появится в M1">
              Новый проект
            </button>
            <div className="hero-card-hint">Кнопка станет активной в M1</div>
          </div>
        </section>

        {error && (
          <div className="alert alert-error">
            <strong>Backend недоступен.</strong> Запусти <code>uvicorn app.main:app --reload</code> в
            корне репозитория и нажми «Обновить». <span className="alert-detail">{error}</span>
          </div>
        )}

        <section className="grid">
          <div className="panel">
            <div className="panel-head">
              <h2>Окружение</h2>
              <span className="panel-meta">{diagnostics?.platform ?? "—"}</span>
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

          <div className="panel">
            <div className="panel-head">
              <h2>Проекты</h2>
              <span className="panel-meta">0</span>
            </div>
            <div className="empty-state">
              <div className="empty-icon">♪</div>
              <div className="empty-title">Пока нет проектов</div>
              <div className="empty-text">
                Импорт трека, авто-LRC и подбор футажей появятся в следующих этапах.
              </div>
            </div>
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>Что уже в фундаменте</h2>
            <span className="panel-meta">M0</span>
          </div>
          <div className="feature-grid">
            <div className="feature">
              <div className="feature-kicker">01</div>
              <div className="feature-title">Контракты</div>
              <div className="feature-text">
                Pydantic-модели project.json, TrackAnalysis, LyricsDocument, EDL, RenderManifest,
                QaReport, PromoPlan.
              </div>
            </div>
            <div className="feature">
              <div className="feature-kicker">02</div>
              <div className="feature-title">Cut builder</div>
              <div className="feature-text">
                Каты по реальным битам, квантование к кадрам, хвост не добивается фиксированным
                интервалом.
              </div>
            </div>
            <div className="feature">
              <div className="feature-kicker">03</div>
              <div className="feature-title">LRC</div>
              <div className="feature-text">
                Парсер simple/enhanced LRC, offset, несколько таймкодов, экспорт и cp1251.
              </div>
            </div>
            <div className="feature">
              <div className="feature-kicker">04</div>
              <div className="feature-title">Фикстуры и тесты</div>
              <div className="feature-text">
                Клик-трек 120 BPM, клипы, sample LRC и project.json; pytest + CI под Windows.
              </div>
            </div>
          </div>
        </section>

        {meta && (
          <section className="panel">
            <div className="panel-head">
              <h2>Дорожная карта</h2>
              <span className="panel-meta">{meta.milestone}</span>
            </div>
            <ol className="roadmap">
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
          </section>
        )}
      </main>

      <footer className="footer">
        <span>{health?.name ?? "AI Content Factory Studio"}</span>
        <span>schema v{health?.schema_version ?? 1} · local-first · Windows MVP</span>
      </footer>
    </div>
  );
}

export default App;
