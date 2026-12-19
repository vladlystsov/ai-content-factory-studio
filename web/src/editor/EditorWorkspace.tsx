import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import { ApiError, listTracks, type JobInfo, type ProjectManifest } from "../api";
import { getEditorDataSource, type EdlSaveResult } from "./adapter/editorDataSource";
import {
  DEFAULT_SUBTITLE_STYLE,
  errorText,
  type FootageItem,
  type PreviewData,
  type StylePreset,
  type SubtitleStyle,
} from "./editorApi";
import { LrcStudio } from "./LrcStudio";
import { getTrackLyrics, saveTrackLyrics } from "./lyricsApi";
import { MediaBin } from "./MediaBin";
import { PromoPanel } from "./PromoPanel";
import { QaPanel } from "./QaPanel";
import { RenderPanel } from "./RenderPanel";
import { StoryboardPanel } from "./StoryboardPanel";
import { StylePanel } from "./StylePanel";
import { useRenderQueue } from "./useRenderQueue";
import "./editor.css";

/**
 * Editor workspace (CapCut-style Pro mode).
 *
 * Ownership: @Himax94 (UI) / @vladlystsov (integration, contracts).
 * Everything inside web/src/editor/** belongs to the editor workstream; see
 * docs/EDITOR_UI_CONTRACT.md and web/src/editor/README.md before changing it.
 */
export type EditorWorkspaceProps = {
  projectId: string;
  manifest: ProjectManifest;
  onClose: () => void;
  onManifest: (manifest: ProjectManifest) => void;
  onChanged?: () => void;
};

const INSPECTOR_TABS = ["Track", "Lyrics", "Style", "Footage", "Render", "QA", "Promo"];
const MOCK_TRACK_ID = "demo-track";

function formatClock(seconds: number): string {
  const safe = Math.max(0, seconds);
  const minutes = Math.floor(safe / 60);
  const rest = safe - minutes * 60;
  return `${String(minutes).padStart(2, "0")}:${rest.toFixed(1).padStart(4, "0")}`;
}

function resultNumber(job: JobInfo, key: string): number | null {
  const result = job.result;
  if (!result || typeof result !== "object") return null;
  const value = (result as Record<string, unknown>)[key];
  return typeof value === "number" ? value : null;
}

export function EditorWorkspace({
  projectId,
  manifest,
  onClose,
  onManifest,
  onChanged,
}: EditorWorkspaceProps) {
  const dataSource = useMemo(() => getEditorDataSource(), []);
  const [tab, setTab] = useState<string>(manifest.track ? "Lyrics" : "Track");
  const [refreshKey, setRefreshKey] = useState(0);

  const [trackId, setTrackId] = useState<string | null>(null);
  const [resolvingTrack, setResolvingTrack] = useState(true);

  const [footage, setFootage] = useState<FootageItem[]>([]);
  const [footageLoading, setFootageLoading] = useState(false);
  const [footageError, setFootageError] = useState<string | null>(null);

  const [bundle, setBundle] = useState<EdlSaveResult | null>(null);
  const [edlLoading, setEdlLoading] = useState(false);
  const [edlError, setEdlError] = useState<string | null>(null);

  const [preview, setPreview] = useState<PreviewData | null>(null);
  const [proxyBusy, setProxyBusy] = useState(false);
  const [proxyNotice, setProxyNotice] = useState<string | null>(null);
  const [proxyError, setProxyError] = useState<string | null>(null);
  const [dropNotice, setDropNotice] = useState<string | null>(null);

  const handleTimelineDrop = async (lane: "video" | "audio" | "subs", e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    const raw = e.dataTransfer.getData("application/x-acf-asset");
    const subRaw = e.dataTransfer.getData("application/x-acf-sub");
    if (subRaw && lane === "subs") {
      try {
        const payload = JSON.parse(subRaw) as { index: number; start: number; end: number; text?: string };
        const rect = (e.currentTarget as HTMLDivElement).getBoundingClientRect();
        const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / Math.max(1, rect.width)));
        const newStart = ratio * duration;
        const len = Math.max(0.2, payload.end - payload.start);
        const newEnd = Math.min(duration, newStart + len);
        const nextStart = Math.max(0, newEnd - len);
        const deltaSec = nextStart - payload.start;

        setPreview((prev) => {
          if (!prev) return prev;
          const events = [...(prev.subtitle_events ?? [])];
          const item = events[payload.index];
          if (!item) return prev;
          events[payload.index] = { ...item, start: nextStart, end: nextStart + len };
          return { ...prev, subtitle_events: events };
        });

        if (trackId) {
          try {
            const bundle = await getTrackLyrics(trackId);
            const doc = bundle.lyrics;
            const targetStartMs = Math.round(payload.start * 1000);
            const targetEndMs = Math.round(payload.end * 1000);
            const deltaMs = Math.round(deltaSec * 1000);
            let matched = -1;
            for (let i = 0; i < doc.lines.length; i++) {
              const line = doc.lines[i];
              const sameText = payload.text && line.text.trim() === payload.text.trim();
              const closeTime = Math.abs(line.start_ms - targetStartMs) < 800 && Math.abs(line.end_ms - targetEndMs) < 1200;
              if (sameText && closeTime) { matched = i; break; }
              if (matched < 0 && closeTime) matched = i;
            }
            if (matched >= 0) {
              const nextLines = doc.lines.map((line, i) => {
                if (i !== matched) return line;
                const shiftedStart = Math.max(0, line.start_ms + deltaMs);
                const shiftedEnd = Math.max(shiftedStart + 100, line.end_ms + deltaMs);
                const shiftedWords = (line.words ?? []).map((w) => ({
                  ...w,
                  start_ms: Math.max(0, w.start_ms + deltaMs),
                  end_ms: Math.max(100, w.end_ms + deltaMs),
                }));
                return { ...line, start_ms: shiftedStart, end_ms: shiftedEnd, words: shiftedWords };
              });
              await saveTrackLyrics(trackId, { ...doc, lines: nextLines });
              setDropNotice(`Субтитр сохранён: ${nextStart.toFixed(2)}с.`);
              onChanged?.();
            } else {
              setDropNotice(`Субтитр сдвинут в превью на ${nextStart.toFixed(2)}с (не найдено совпадение в лирике для автосохранения).`);
            }
          } catch {
            setDropNotice(`Субтитр сдвинут в превью на ${nextStart.toFixed(2)}с (не удалось сохранить в лирику).`);
          }
        } else {
          setDropNotice(`Субтитр сдвинут в превью на ${nextStart.toFixed(2)}с.`);
        }
      } catch (err) {
        setDropNotice(err instanceof Error ? err.message : "Не удалось переместить субтитр");
      }
      return;
    }
    if (!raw) return;
    try {
      const payload = JSON.parse(raw) as { kind?: string; assetId?: string; name?: string };
      if (lane === "video" && payload.kind === "video" && payload.assetId) {
        if (!trackId) {
          setDropNotice("Сначала выберите/создайте трек.");
          return;
        }
        setDropNotice(`Добавляем клип «${payload.name ?? payload.assetId}» в монтаж...`);
        await dataSource.patchFootage(projectId, payload.assetId, { excluded: false, favorite: true });
        await dataSource.planFootage(trackId, { variant: 1, keep_locked: true, allow_fallback_background: false });
        setDropNotice("Клип добавлен и план обновлён.");
        setRefreshKey((v) => v + 1);
        onChanged?.();
      } else if (lane === "audio") {
        setDropNotice("Аудио-дорожка привязана к активному треку проекта.");
      } else {
        setDropNotice("Перетащите видео-клип из медиа-бина на дорожку video.");
      }
    } catch (err) {
      setDropNotice(err instanceof Error ? err.message : "Не удалось обработать перетаскивание");
    }
  };

  const [selectedPreset, setSelectedPreset] = useState<StylePreset | null>(null);
  const [playhead, setPlayhead] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [loop, setLoop] = useState(false);
  const playTimer = useRef<number | null>(null);

  const refresh = useCallback(() => setRefreshKey((value) => value + 1), []);

  const renderQueue = useRenderQueue({
    dataSource,
    projectId,
    trackId,
    onManifest,
    onChanged,
  });

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      const editing = tag === "input" || tag === "textarea" || tag === "select";
      const mod = event.ctrlKey || event.metaKey;
      if (mod && event.key === "Enter") {
        event.preventDefault();
        void renderQueue.startRender();
        return;
      }
      if (event.key === "Escape" && !editing) onClose();
      if (event.key === " " && !editing && trackId) {
        event.preventDefault();
        setPlaying((value) => !value);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose, trackId, renderQueue.startRender]);

  // Resolve active track id (ProjectManifest.track summary has no id).
  useEffect(() => {
    let cancelled = false;
    setResolvingTrack(true);
    if (dataSource.mock) {
      setTrackId(MOCK_TRACK_ID);
      setResolvingTrack(false);
      return;
    }
    void listTracks(projectId)
      .then((result) => {
        if (cancelled) return;
        const fallback = result.tracks[result.tracks.length - 1]?.id ?? null;
        setTrackId(result.active_track_id ?? fallback);
      })
      .catch(() => {
        if (!cancelled) setTrackId(null);
      })
      .finally(() => {
        if (!cancelled) setResolvingTrack(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, dataSource]);

  // Footage pool.
  useEffect(() => {
    let cancelled = false;
    setFootageLoading(true);
    setFootageError(null);
    void dataSource
      .listFootage(projectId)
      .then((items) => {
        if (!cancelled) setFootage(items);
      })
      .catch((err: unknown) => {
        if (!cancelled) setFootageError(errorText(err));
      })
      .finally(() => {
        if (!cancelled) setFootageLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, dataSource, refreshKey]);

  // EDL + preview data for the active track.
  useEffect(() => {
    if (!trackId) {
      setBundle(null);
      setPreview(null);
      return;
    }
    let cancelled = false;
    setEdlLoading(true);
    setEdlError(null);
    setProxyNotice(null);
    setProxyError(null);
    void dataSource
      .getEdl(trackId)
      .then(async (result) => {
        if (cancelled) return;
        setBundle(result);
        try {
          const previewData = await dataSource.getPreviewData(trackId);
          if (!cancelled) setPreview(previewData);
        } catch {
          if (!cancelled) setPreview(null);
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.code === "edl_not_found") {
          setBundle(null);
          setPreview(null);
          setEdlError(null);
        } else {
          setEdlError(errorText(err));
        }
      })
      .finally(() => {
        if (!cancelled) setEdlLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [trackId, dataSource, refreshKey]);

  const duration = Math.max(0.1, bundle?.edl.duration_sec ?? manifest.track?.duration_sec ?? 12);

  useEffect(() => {
    if (!playing) return;
    playTimer.current = window.setInterval(() => {
      setPlayhead((current) => {
        const next = current + 0.05;
        if (next >= duration) {
          if (loop) return 0;
          setPlaying(false);
          return duration;
        }
        return next;
      });
    }, 50);
    return () => {
      if (playTimer.current !== null) {
        window.clearInterval(playTimer.current);
        playTimer.current = null;
      }
    };
  }, [playing, loop, duration]);

  async function handleBuildProxy(): Promise<void> {
    if (!trackId || proxyBusy) return;
    setProxyBusy(true);
    setProxyError(null);
    setProxyNotice(null);
    try {
      const job = await dataSource.buildProxy(trackId);
      if (job.status !== "done") {
        throw new Error(job.error || `Сборка proxy завершилась: ${job.status}`);
      }
      const count = resultNumber(job, "count") ?? 0;
      setProxyNotice(`Proxy-версии готовы: ${count}`);
      refresh();
    } catch (err) {
      setProxyError(errorText(err));
    } finally {
      setProxyBusy(false);
    }
  }

  const track = manifest.track;
  const [width, height] = manifest.settings.resolution;
  const style: SubtitleStyle = selectedPreset?.config ?? DEFAULT_SUBTITLE_STYLE;
  const events = preview?.subtitle_events ?? [];
  const activeSubtitle =
    events.find((event) => playhead >= event.start && playhead < event.end) ?? null;
  const segments = bundle?.edl.video_tracks[0]?.segments ?? [];
  const currentSegment = segments.find(
    (segment) => playhead >= segment.timeline_start && playhead < segment.timeline_end,
  );
  const currentProxyUrl =
    currentSegment && preview ? preview.proxy_urls[currentSegment.asset_id] : undefined;
  const currentSource = currentSegment
    ? footage.find((item) => item.asset_id === currentSegment.asset_id)?.stream_url
    : undefined;
  const previewVideoUrl = currentProxyUrl ?? currentSource ?? "";
  const audioUrl = preview?.audio_url ?? "";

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
          {dataSource.mock && (
            <span className="editor-badge editor-badge-demo">Демо-данные</span>
          )}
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
        M5: Render Queue с вариантами и QA_STRICT, QA-панель с метриками и контактным листом,
        промо-план и экспорт (zip / Drive / Telegram). UI-трек ведёт <strong>@Himax94</strong> в{" "}
        <code>web/src/editor/**</code>; контракт — <code>docs/EDITOR_UI_CONTRACT.md</code>.
      </div>

      <div className="editor-body">
        <MediaBin
          projectId={projectId}
          manifest={manifest}
          dataSource={dataSource}
          footage={footage}
          loading={footageLoading}
          error={footageError}
          refreshKey={refreshKey}
          onRefresh={refresh}
          onManifest={onManifest}
          onChanged={onChanged}
        />

        <section className="editor-stage" aria-label="Превью 9:16">
          <div className="editor-stage-head">
            <span>Превью 9:16</span>
            <span className="editor-stage-meta">
              {track?.genre || "жанр —"} · {track?.mood || "настроение —"}
              {bundle ? ` · EDL v${bundle.version}` : ""}
              {selectedPreset ? ` · ${selectedPreset.name}` : ""}
            </span>
          </div>
          <div className="editor-phone">
            <div
              className="editor-safe editor-safe-top"
              style={{ height: `${Math.min(45, (style.safe_top / 1920) * 100)}%` }}
            >
              safe zone · top {style.safe_top}
            </div>
            {previewVideoUrl ? (
              <video
                key={previewVideoUrl}
                className="editor-phone-video"
                src={previewVideoUrl}
                muted
                playsInline
                preload="metadata"
              />
            ) : (
              <div className="editor-phone-center">
                <div className="editor-phone-hook">{track?.title || "Hook"}</div>
                <div className="editor-phone-sub">
                  {preview
                    ? "Превью-сценарий готов · соберите proxy или воспроизведите"
                    : "Соберите EDL, чтобы увидеть субтитры и обложку сцены"}
                </div>
              </div>
            )}
            {activeSubtitle && (
              <div
                className={`editor-phone-subtitle${style.box ? " editor-phone-subtitle-box" : ""} editor-anim-${style.animation}`}
                style={{
                  bottom: `${Math.max(4, Math.min(48, (style.safe_bottom / 1920) * 100))}%`,
                  color: style.color,
                  fontFamily: `${style.font_family}, Inter, sans-serif`,
                  fontSize: `${Math.max(11, Math.round(style.font_size * 0.34))}px`,
                  fontWeight: style.karaoke ? 800 : 700,
                  letterSpacing: `${style.letter_spacing * 0.1}px`,
                  WebkitTextStroke:
                    style.outline_width > 0
                      ? `${Math.max(0.5, style.outline_width * 0.25)}px ${style.outline_color}`
                      : undefined,
                  textShadow: style.shadow > 0 ? `0 2px ${style.shadow}px rgba(0, 0, 0, 0.7)` : undefined,
                }}
              >
                {activeSubtitle.text}
              </div>
            )}
            {events.length > 0 && (
              <div className="editor-phone-events" aria-label="События субтитров">
                {events.slice(0, 6).map((event, index) => (
                  <button
                    key={`${event.start}-${index}`}
                    type="button"
                    className={`editor-phone-event${activeSubtitle === event ? " editor-phone-event-active" : ""}`}
                    title={`${event.start.toFixed(1)}–${event.end.toFixed(1)} с`}
                    onClick={() => setPlayhead(event.start)}
                  >
                    {event.text}
                  </button>
                ))}
              </div>
            )}
            <div
              className="editor-safe editor-safe-bottom"
              style={{ height: `${Math.min(45, (style.safe_bottom / 1920) * 100)}%` }}
            >
              safe zone · bottom {style.safe_bottom}
            </div>
          </div>
          <div className="editor-transport">
            <button
              type="button"
              className="editor-btn"
              disabled={!trackId && !dataSource.mock}
              onClick={() => setPlaying((value) => !value)}
            >
              {playing ? "⏸ Pause" : "▶ Play"}
            </button>
            <button
              type="button"
              className={`editor-btn${loop ? " editor-btn-active" : ""}`}
              onClick={() => setLoop((value) => !value)}
            >
              Loop
            </button>
            <input
              type="range"
              className="editor-scrub"
              min={0}
              max={duration}
              step={0.05}
              value={Math.min(playhead, duration)}
              aria-label="Позиция воспроизведения"
              onChange={(event) => setPlayhead(Number(event.target.value))}
            />
            <span className="editor-transport-time">
              {formatClock(playhead)} / {formatClock(duration)}
            </span>
          </div>
          <div className="editor-stage-tools">
            <button
              type="button"
              className="editor-chip-btn"
              disabled={!trackId || proxyBusy || resolvingTrack}
              onClick={() => void handleBuildProxy()}
            >
              {proxyBusy ? "Proxy…" : "Собрать proxy 540p"}
            </button>
            {audioUrl && (
              <audio className="editor-audio-preview" src={audioUrl} controls preload="none" />
            )}
            {proxyNotice && <span className="editor-lrc-notice">{proxyNotice}</span>}
            {proxyError && (
              <span className="editor-lrc-error" role="alert">
                {proxyError}
              </span>
            )}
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
                  <div>
                    <dt>EDL</dt>
                    <dd>{bundle ? `v${bundle.version}` : "—"}</dd>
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
            {tab === "Style" && (
              <StylePanel
                dataSource={dataSource}
                selectedPresetId={selectedPreset?.id ?? null}
                onSelectPreset={setSelectedPreset}
                refreshKey={refreshKey}
                onChanged={onChanged}
              />
            )}
            {tab === "Footage" && (
              <StoryboardPanel
                trackId={trackId}
                manifest={manifest}
                dataSource={dataSource}
                footage={footage}
                bundle={bundle}
                loading={edlLoading || resolvingTrack}
                error={edlError}
                onRefresh={refresh}
                onManifest={onManifest}
                onChanged={onChanged}
              />
            )}
            {tab === "Render" && (
              <RenderPanel queue={renderQueue} onOpenQa={() => setTab("QA")} />
            )}
            {tab === "QA" && (
              <QaPanel queue={renderQueue} dataSource={dataSource} onGotoTab={setTab} />
            )}
            {tab === "Promo" && (
              <PromoPanel trackId={trackId} dataSource={dataSource} onChanged={onChanged} />
            )}
          </div>
        </aside>
      </div>

      <section className="editor-timeline" aria-label="Таймлайн">
        <div className="editor-timeline-head">
          <span>Таймлайн</span>
          <span className="editor-stage-meta">
            {bundle
              ? `EDL v${bundle.version} · ${segments.length} сцен · ${events.length} субтитров · seed ${bundle.edl.seed ?? "—"}`
              : "LRC Studio · EDL · субтитры"}
          </span>
        </div>
        {dropNotice && <div className="editor-lrc-notice editor-spaced">{dropNotice}</div>}
        <div className="editor-ruler" aria-hidden="true">
          {Array.from({ length: 13 }, (_, index) => (
            <span key={index}>{formatClock((index * duration) / 12)}</span>
          ))}
        </div>
        <div className="editor-lanes">
          <div className="editor-lane">
            <span className="editor-lane-label">audio</span>
            <div className="editor-lane-track editor-lane-audio" onDragOver={(e) => { e.preventDefault(); e.currentTarget.classList.add("drag-over"); }} onDragLeave={(e) => e.currentTarget.classList.remove("drag-over")} onDrop={(e) => { e.currentTarget.classList.remove("drag-over"); void handleTimelineDrop("audio", e); }}>
              {audioUrl ? (
                <span>Аудио-дорожка · {duration.toFixed(1)} с</span>
              ) : (
                <span>Волна + бит-сетка</span>
              )}
            </div>
          </div>
          <div className="editor-lane">
            <span className="editor-lane-label">cuts</span>
            <div className="editor-lane-track editor-lane-cuts">
              {segments.length === 0 ? (
                <span>Каты по битам</span>
              ) : (
                segments.map((segment, index) => (
                  <span
                    key={`${segment.timeline_start}-${index}`}
                    className="editor-cut-tick"
                    style={{ left: `${(segment.timeline_start / duration) * 100}%` }}
                    title={`${segment.timeline_start.toFixed(2)} с`}
                  />
                ))
              )}
            </div>
          </div>
          <div className="editor-lane">
            <span className="editor-lane-label">subs</span>
            <div className="editor-lane-track editor-lane-subs" onDragOver={(e) => { e.preventDefault(); e.currentTarget.classList.add("drag-over"); }} onDragLeave={(e) => e.currentTarget.classList.remove("drag-over")} onDrop={(e) => { e.currentTarget.classList.remove("drag-over"); void handleTimelineDrop("subs", e); }}>
              {events.length === 0 ? (
                <span>Субтитры и хук</span>
              ) : (
                events.map((event, index) => (
                  <span
                    key={`${event.start}-${index}`}
                    className="editor-timeline-clip editor-timeline-clip-sub"
                    draggable
                    onDragStart={(e) => {
                      e.dataTransfer.setData(
                        "application/x-acf-sub",
                        JSON.stringify({ index, start: event.start, end: event.end, text: event.text }),
                      );
                      e.dataTransfer.effectAllowed = "move";
                    }}
                    style={{
                      left: `${(event.start / duration) * 100}%`,
                      width: `${Math.max(1, ((event.end - event.start) / duration) * 100)}%`,
                    }}
                    title={`${event.start.toFixed(2)}–${event.end.toFixed(2)} с: ${event.text} (перетащите для сдвига)`}
                  />
                ))
              )}
            </div>
          </div>
          <div className="editor-lane">
            <span className="editor-lane-label">video</span>
            <div className="editor-lane-track editor-lane-video" onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; e.currentTarget.classList.add("drag-over"); }} onDragLeave={(e) => e.currentTarget.classList.remove("drag-over")} onDrop={(e) => { e.currentTarget.classList.remove("drag-over"); void handleTimelineDrop("video", e); }}>
              {segments.length === 0 ? (
                <span>Видео-сегменты EDL</span>
              ) : (
                segments.map((segment, index) => {
                  const clip = footage.find((item) => item.asset_id === segment.asset_id);
                  const active =
                    currentSegment && currentSegment.timeline_start === segment.timeline_start;
                  return (
                    <span
                      key={`${segment.asset_id}-${index}`}
                      className={`editor-timeline-clip editor-timeline-clip-video${active ? " editor-timeline-clip-active" : ""}`}
                      style={{
                        left: `${(segment.timeline_start / duration) * 100}%`,
                        width: `${Math.max(1.5, ((segment.timeline_end - segment.timeline_start) / duration) * 100)}%`,
                      }}
                      title={`${clip?.name ?? segment.asset_id} · ${segment.timeline_start.toFixed(1)}–${segment.timeline_end.toFixed(1)} с`}
                    >
                      {clip?.name ?? `#${index + 1}`}
                    </span>
                  );
                })
              )}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
