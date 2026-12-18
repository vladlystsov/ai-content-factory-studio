import { useEffect, useState } from "react";
import type { ProjectManifest } from "../api";
import { LrcStudio } from "./LrcStudio";
import "./editor.css";

/**
 * Editor workspace (CapCut-style Pro mode).
 *
 * Ownership: @Himax94 (UI) / @vladlystsov (integration, contracts).
 * Everything inside web/src/editor/** belongs to the editor workstream; see
 * docs/EDITOR_UI_CONTRACT.md and web/src/editor/README.md before changing it.
 *
 * This placeholder is intentionally minimal: replace the layout and add the
 * LRC studio, timeline, preview, inspector and QA panels inside this folder.
 */
export type EditorWorkspaceProps = {
  projectId: string;
  manifest: ProjectManifest;
  onClose: () => void;
  onManifest: (manifest: ProjectManifest) => void;
  onChanged?: () => void;
};

const INSPECTOR_TABS = ["Track", "Lyrics", "Style", "Footage", "QA"];
const TIMELINE_LANES = [
  { id: "audio", label: "audio", hint: "Волна + бит-сетка" },
  { id: "cuts", label: "cuts", hint: "Каты по битам" },
  { id: "subs", label: "subs", hint: "Субтитры и хук" },
  { id: "video", label: "video", hint: "Видео-сегменты EDL" },
];

export function EditorWorkspace({
  projectId,
  manifest,
  onClose,
  onManifest,
  onChanged,
}: EditorWorkspaceProps) {
  const [tab, setTab] = useState<string>(manifest.track ? "Lyrics" : "Track");
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const track = manifest.track;
  const [width, height] = manifest.settings.resolution;

  return (
    <div className="editor-shell" role="dialog" aria-modal="true" aria-label="Редактор проекта">
      <header className="editor-topbar">
        <button type="button" className="editor-back" onClick={onClose}>
          ← К проекту
        </button>
        <div className="editor-title">
          <span className="editor-eyebrow">Редактор · Pro</span>
          <strong>{manifest.name}</strong>
          <span className="editor-slug">
            {manifest.slug} · {projectId.slice(0, 8)}
          </span>
        </div>
        <div className="editor-badges">
          <span className="editor-badge">rev {manifest.revision}</span>
          <span className="editor-badge">
            {width}×{height}
          </span>
          <span className="editor-badge">{manifest.settings.fps} fps</span>
          {track?.bpm && <span className="editor-badge">{track.bpm} BPM</span>}
          {track?.key && <span className="editor-badge">{track.key}</span>}
        </div>
      </header>

      <div className="editor-note">
        M3: LRC Studio — вкладка <strong>Lyrics</strong> в инспекторе (список строк, активная
        строка, seek/play, импорт и экспорт). UI-трек ведёт <strong>@Himax94</strong> в{" "}
        <code>web/src/editor/**</code>; контракт — <code>docs/EDITOR_UI_CONTRACT.md</code>.
      </div>

      <div className="editor-body">
        <aside className="editor-media" aria-label="Медиа-бин">
          <div className="editor-panel-head">Медиа-бин</div>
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
            <div className="editor-section-title">Видео-пул</div>
            <div className="editor-placeholder-card editor-placeholder-muted">
              Футажи появятся в M4
            </div>
          </div>
          <div className="editor-section">
            <div className="editor-section-title">Шрифты</div>
            <div className="editor-placeholder-card editor-placeholder-muted">
              OFL-шрифты с кириллицей
            </div>
          </div>
        </aside>

        <section className="editor-stage" aria-label="Превью 9:16">
          <div className="editor-stage-head">
            <span>Превью 9:16</span>
            <span className="editor-stage-meta">
              {track?.genre || "жанр —"} · {track?.mood || "настроение —"}
            </span>
          </div>
          <div className="editor-phone">
            <div className="editor-safe editor-safe-top">safe zone · top 250</div>
            <div className="editor-phone-center">
              <div className="editor-phone-hook">{track?.title || "Hook"}</div>
              <div className="editor-phone-sub">Здесь будет real-time preview (E3) или proxy-рендер</div>
            </div>
            <div className="editor-safe editor-safe-bottom">safe zone · bottom 350</div>
          </div>
          <div className="editor-transport">
            <button type="button" className="editor-btn" disabled>
              ▶ Play
            </button>
            <button type="button" className="editor-btn" disabled>
              Loop
            </button>
            <span className="editor-transport-time">00:00.0 / {track?.duration_sec ? formatClock(track.duration_sec) : "00:00.0"}</span>
          </div>
        </section>

        <aside className="editor-inspector" aria-label="Инспектор">
          <div className="editor-tabs" role="tablist" aria-label="Панели инспектора">
            {INSPECTOR_TABS.map((item) => (
              <button
                key={item}
                type="button"
                role="tab"
                aria-selected={tab === item}
                className={`editor-tab${tab === item ? " editor-tab-active" : ""}`}
                onClick={() => setTab(item)}
              >
                {item}
              </button>
            ))}
          </div>
          <div className="editor-inspector-body">
            {tab === "Track" && (
              <div className="editor-inspector-block">
                <div className="editor-section-title">Track</div>
                <dl className="editor-kv">
                  <div>
                    <dt>BPM</dt>
                    <dd>{track?.bpm ?? "—"}</dd>
                  </div>
                  <div>
                    <dt>Key</dt>
                    <dd>{track?.key ?? "—"}</dd>
                  </div>
                  <div>
                    <dt>Genre</dt>
                    <dd>{track?.genre ?? "—"}</dd>
                  </div>
                  <div>
                    <dt>Mood</dt>
                    <dd>{track?.mood ?? "—"}</dd>
                  </div>
                  <div>
                    <dt>Analysis</dt>
                    <dd>{manifest.analysis ? `v${manifest.analysis.version}` : "нет"}</dd>
                  </div>
                </dl>
              </div>
            )}
            {tab === "Lyrics" && (
              <LrcStudio
                projectId={projectId}
                manifest={manifest}
                onManifest={onManifest}
                onChanged={onChanged}
              />
            )}
            {tab !== "Track" && tab !== "Lyrics" && (
              <div className="editor-inspector-block editor-placeholder-muted">
                Панель {tab} будет наполняться по мере готовности API (см. контракт).
              </div>
            )}
          </div>
        </aside>
      </div>

      <section className="editor-timeline" aria-label="Таймлайн">
        <div className="editor-timeline-head">
          <span>Таймлайн</span>
          <span className="editor-stage-meta">LRC Studio · EDL · субтитры</span>
        </div>
        <div className="editor-ruler" aria-hidden="true">
          {Array.from({ length: 13 }, (_, index) => (
            <span key={index}>{formatClock(index * 5)}</span>
          ))}
        </div>
        <div className="editor-lanes">
          {TIMELINE_LANES.map((lane) => (
            <div key={lane.id} className="editor-lane">
              <span className="editor-lane-label">{lane.label}</span>
              <div className={`editor-lane-track editor-lane-${lane.id}`}>
                <span>{lane.hint}</span>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

function formatClock(seconds: number): string {
  const safe = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(safe / 60);
  const rest = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;
}
