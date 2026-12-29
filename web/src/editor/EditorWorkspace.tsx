import { memo, useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from "react";
import { ApiError, assetStreamUrl, createTrack, listTracks, getTrackAnalysis, type ProjectManifest } from "../api";
import { importAssetFromUrl, type EdlBundle, type EditDecisionList, type FootageItem, type PreviewData } from "./editorApi";
import { getTrackLyrics, saveTrackLyrics } from "./lyricsApi";
import { MediaBin } from "./MediaBin";
import { PromoPanel } from "./PromoPanel";
import { QaPanel } from "./QaPanel";
import { RenderPanel } from "./RenderPanel";
import { StoryboardPanel } from "./StoryboardPanel";
import { StylePanel } from "./StylePanel";
import { useRenderQueue } from "./useRenderQueue";
import { errorText, type StylePreset, type SubtitleStyle } from "./editorApi";
import { getEditorDataSource, type EditorDataSource } from "./adapter/editorDataSource";
import { LrcStudio } from "./LrcStudio";
import { Waveform } from "./Waveform";
import { sampleKeyframes, sortKeyframes, type VideoKeyframe } from "./keyframes";
import "./editor.css";

export type EditorWorkspaceProps = {
  projectId: string;
  manifest: ProjectManifest;
  dataSource?: EditorDataSource;
  onManifest: (manifest: ProjectManifest) => void;
  onClose: () => void;
  onChanged?: () => void;
};

type TimelineItem = {
  id: string;
  kind: "video" | "audio" | "subtitle";
  trackId: string;
  start: number;
  end: number;
  label: string;
  assetId?: string;
  subtitleIndex?: number;
  videoTrackIndex?: number;
  videoSegmentIndex?: number;
  payload?: Record<string, unknown>;
};

type TimelineTrack = {
  id: string;
  name: string;
  muted: boolean;
  hidden: boolean;
};

const DEFAULT_STYLE: SubtitleStyle = {
  font_family: "Arial",
  font_size: 52,
  color: "#FFFFFF",
  outline_color: "#000000",
  outline_width: 3,
  shadow: 0,
  box: false,
  letter_spacing: 0,
  safe_top: 0.08,
  safe_bottom: 0.12,
  animation: "none",
  karaoke: false,
};

const INSPECTOR_TABS = ["Свойства", "Track", "Lyrics", "Style", "Footage", "Render", "QA", "Promo"];

function fmtTime(sec: number): string {
  const safe = Math.max(0, sec);
  const m = Math.floor(safe / 60);
  const s = Math.floor(safe % 60);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function fmtTimecode(sec: number, _fps: number, totalDurationSec?: number): string {
  const safe = Math.max(0, sec);
  const totalSec = Math.floor(safe);
  const s = totalSec % 60;
  const m = Math.floor(totalSec / 60) % 60;
  const h = Math.floor(totalSec / 3600);
  const showHours = (totalDurationSec ?? safe) >= 3600;
  if (showHours) return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  const mm = Math.floor(totalSec / 60);
  return `${String(mm).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function Icon({ size = 14, children }: { size?: number; children: ReactNode }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {children}
    </svg>
  );
}
const IconRefresh = () => <Icon><path d="M21 12a9 9 0 1 1-2.64-6.36" /><path d="M21 3v6h-6" /></Icon>;
const IconExport = () => <Icon size={13}><path d="M12 16V4" /><path d="m7 9 5-5 5 5" /><path d="M4 20h16" /></Icon>;
const IconSkipStart = () => <Icon size={15}><path d="M19 20 9 12l10-8v16Z" /><path d="M5 19V5" /></Icon>;
const IconSkipEnd = () => <Icon size={15}><path d="m5 4 10 8-10 8V4Z" /><path d="M19 5v14" /></Icon>;
const IconStepBack = () => <Icon size={15}><path d="m15 18-6-6 6-6" /></Icon>;
const IconStepForward = () => <Icon size={15}><path d="m9 18 6-6-6-6" /></Icon>;
const IconPlay = () => <Icon size={16}><path d="m7 4 13 8-13 8V4Z" fill="currentColor" /></Icon>;
const IconPause = () => <Icon size={16}><path d="M8 4v16" /><path d="M16 4v16" /></Icon>;
const IconEye = () => <Icon size={13}><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z" /><circle cx="12" cy="12" r="3" /></Icon>;
const IconEyeOff = () => <Icon size={13}><path d="m3 3 18 18" /><path d="M10.6 5.2A10.9 10.9 0 0 1 12 5c6.4 0 10 7 10 7a17.6 17.6 0 0 1-3.2 4.2" /><path d="M6.3 6.5A17.4 17.4 0 0 0 2 12s3.6 7 10 7a10 10 0 0 0 4.2-.9" /><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" /></Icon>;
const IconVolume = () => <Icon size={13}><path d="M11 5 6 9H2v6h4l5 4Z" /><path d="M15.5 8.5a5 5 0 0 1 0 7" /><path d="M18.5 5.5a9 9 0 0 1 0 13" /></Icon>;
const IconVolumeOff = () => <Icon size={13}><path d="M11 5 6 9H2v6h4l5 4Z" /><path d="m22 9-6 6" /><path d="m16 9 6 6" /></Icon>;
const IconTrash = () => <Icon size={13}><path d="M3 6h18" /><path d="M8 6V4h8v2" /><path d="m19 6-1 14H6L5 6" /></Icon>;
const IconScissors = () => <Icon size={14}><circle cx="6" cy="6" r="2.5" /><circle cx="6" cy="18" r="2.5" /><path d="M20 4 8.1 15.9" /><path d="m20 20-8.2-8.2" /><path d="M8.1 8.1 20 20" /></Icon>;
const IconCopy = () => <Icon size={14}><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" /></Icon>;

function clamp(v: number, min: number, max: number): number { return Math.min(max, Math.max(min, v)); }

function sampleSegmentTransform(seg: any, localTime: number) {
  const base = {
    x: Number(seg?.pos_x ?? 0),
    y: Number(seg?.pos_y ?? 0),
    scale: Number(seg?.scale ?? 1),
    rotation: Number(seg?.rotation ?? 0),
    opacity: Number(seg?.opacity ?? 1),
  };
  const sampled = sampleKeyframes(base, seg?.keyframes as VideoKeyframe[] | undefined, localTime);
  return {
    x: sampled.x,
    y: sampled.y,
    scale: sampled.scale,
    rotation: sampled.rotation,
    opacity: sampled.opacity,
    cropTop: Number(seg?.crop_top ?? 0),
    cropBottom: Number(seg?.crop_bottom ?? 0),
    cropLeft: Number(seg?.crop_left ?? 0),
    cropRight: Number(seg?.crop_right ?? 0),
  };
}

function gainToDb(gain: number): number {
  const g = Math.max(0.0001, gain);
  return 20 * Math.log10(g);
}
function dbToGain(db: number): number {
  const clamped = Math.max(-60, Math.min(12, db));
  return Math.pow(10, clamped / 20);
}
function fmtDb(db: number): string {
  const v = Math.max(-60, Math.min(12, db));
  return `${v >= 0 ? '+' : ''}${v.toFixed(1)} dB`;
}

function expandEdlToFit(edl: EditDecisionList): EditDecisionList {
  let maxEnd = edl.duration_sec;
  for (const t of edl.video_tracks ?? []) for (const seg of t.segments ?? []) maxEnd = Math.max(maxEnd, seg.timeline_end ?? 0);
  for (const a of (edl.audio_tracks ?? []) as any[]) maxEnd = Math.max(maxEnd, Number(a.timeline_end ?? 0));
  for (const ev of edl.subtitles?.events ?? []) maxEnd = Math.max(maxEnd, ev.end ?? 0);
  const nextDur = maxEnd > edl.duration_sec + 0.01 ? Math.ceil(maxEnd + 0.01) : edl.duration_sec;
  const fragStart = edl.fragment?.start ?? 0;
  const video_tracks = (edl.video_tracks ?? []).map((t) => ({
    ...t,
    segments: [...(t.segments ?? [])].sort((a, b) => (a.timeline_start - b.timeline_start) || (a.timeline_end - b.timeline_end)),
  }));
  if (nextDur === edl.duration_sec && video_tracks.every((t, i) => t.segments === (edl.video_tracks ?? [])[i]?.segments)) return edl;
  return {
    ...edl,
    duration_sec: nextDur,
    fragment: { start: fragStart, end: fragStart + nextDur },
    audio: { ...edl.audio, out: fragStart + nextDur } as any,
    video_tracks,
  };
}

function snapValue(v: number, points: number[], threshold: number): number {
  let best = v;
  let bestDist = threshold;
  for (const p of points) {
    const d = Math.abs(p - v);
    if (d <= bestDist) { best = p; bestDist = d; }
  }
  return best;
}

const filmstripCache = new Map<string, string[]>();
const filmstripInflight = new Map<string, Promise<string[]>>();
let filmstripActive = 0;
const filmstripQueue: Array<() => void> = [];

function runFilmstripTask<T>(fn: () => Promise<T>): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const run = () => {
      filmstripActive += 1;
      fn().then(resolve, reject).finally(() => {
        filmstripActive -= 1;
        const next = filmstripQueue.shift();
        if (next) next();
      });
    };
    if (filmstripActive < 2) run();
    else filmstripQueue.push(run);
  });
}

async function loadFilmstrip(src: string, inSec: number, outSec: number, count: number): Promise<string[]> {
  const key = `${src}|${inSec.toFixed(2)}|${outSec.toFixed(2)}|${count}`;
  const cached = filmstripCache.get(key);
  if (cached) return cached;
  const inflight = filmstripInflight.get(key);
  if (inflight) return inflight;
  const promise = runFilmstripTask(async () => {
    const video = document.createElement("video");
    video.muted = true;
    video.preload = "metadata";
    video.playsInline = true;
    video.src = src;
    const dur = Math.max(0.1, outSec - inSec);
    const times = Array.from({ length: count }, (_, i) => inSec + (i / Math.max(1, count - 1)) * Math.max(0, dur - 0.05));
    const out: string[] = [];
    const canvas = document.createElement("canvas");
    canvas.width = 96; canvas.height = 160;
    const ctx = canvas.getContext("2d");
    const seek = (t: number) => new Promise<void>((resolve) => {
      const done = () => { video.removeEventListener("seeked", done); resolve(); };
      video.addEventListener("seeked", done, { once: true });
      try { video.currentTime = Math.max(0, t); } catch { done(); }
    });
    try {
      await new Promise<void>((resolve, reject) => {
        video.addEventListener("loadedmetadata", () => resolve(), { once: true });
        video.addEventListener("error", () => reject(new Error("video")), { once: true });
      });
      for (const t of times) {
        await seek(t);
        if (!ctx) break;
        const w = video.videoWidth || 96;
        const h = video.videoHeight || 160;
        const scale = Math.max(canvas.width / w, canvas.height / h);
        const dw = w * scale; const dh = h * scale;
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(video, (canvas.width - dw) / 2, (canvas.height - dh) / 2, dw, dh);
        out.push(canvas.toDataURL("image/jpeg", 0.42));
      }
    } finally {
      video.removeAttribute("src");
      video.load();
    }
    filmstripCache.set(key, out);
    // simple cap
    if (filmstripCache.size > 120) {
      const first = filmstripCache.keys().next().value;
      if (first) filmstripCache.delete(first);
    }
    return out;
  }).finally(() => {
    filmstripInflight.delete(key);
  });
  filmstripInflight.set(key, promise);
  return promise;
}

function assetIdFromSrc(src: string): string | null {
  const match = /\/api\/assets\/([^/?#]+)\//.exec(src);
  return match ? decodeURIComponent(match[1]) : null;
}

const VideoFilmstrip = memo(function VideoFilmstrip({ src, assetId, inSec, outSec }: { src: string; assetId?: string; inSec: number; outSec: number }) {
  const resolvedId = assetId ?? assetIdFromSrc(src);
  const start = Math.max(0, inSec);
  const end = Math.max(start + 0.1, outSec);
  const spriteUrl = resolvedId
    ? `/api/assets/${encodeURIComponent(resolvedId)}/filmstrip?in=${start.toFixed(2)}&out=${end.toFixed(2)}&count=5`
    : null;
  const [spriteFailed, setSpriteFailed] = useState(false);
  const [shots, setShots] = useState<string[]>(() => {
    const key = `${src}|${inSec.toFixed(2)}|${outSec.toFixed(2)}|5`;
    return filmstripCache.get(key) ?? [];
  });
  useEffect(() => { setSpriteFailed(false); }, [spriteUrl]);
  useEffect(() => {
    let cancelled = false;
    if (spriteUrl && !spriteFailed) { setShots([]); return; }
    if (!src) { setShots([]); return; }
    const key = `${src}|${inSec.toFixed(2)}|${outSec.toFixed(2)}|5`;
    const cached = filmstripCache.get(key);
    if (cached) { setShots(cached); return; }
    // Fallback: decode frames in the browser only if the server sprite is unavailable.
    void loadFilmstrip(src, inSec, outSec, 5).then((out) => {
      if (!cancelled) setShots(out);
    }).catch(() => {
      if (!cancelled) setShots([]);
    });
    return () => { cancelled = true; };
  }, [src, inSec, outSec, spriteUrl, spriteFailed]);
  if (spriteUrl && !spriteFailed) {
    return (
      <span className="editor-clip-filmstrip editor-clip-filmstrip-real editor-clip-filmstrip-sprite" aria-hidden="true">
        <img src={spriteUrl} alt="" draggable={false} loading="lazy" onError={() => setSpriteFailed(true)} />
      </span>
    );
  }
  if (shots.length === 0) return <span className="editor-clip-filmstrip" aria-hidden="true" />;
  return <span className="editor-clip-filmstrip editor-clip-filmstrip-real" aria-hidden="true">{shots.map((s, i) => (<img key={i} src={s} alt="" loading="lazy" />))}</span>;
});

export function EditorWorkspace({ projectId, manifest, dataSource, onManifest, onClose, onChanged }: EditorWorkspaceProps) {
  const ds = dataSource ?? getEditorDataSource();
  const [trackId, setTrackId] = useState<string | null>(null);
  const [resolvingTrack, setResolvingTrack] = useState(true);
  const [footage, setFootage] = useState<FootageItem[]>([]);
  const [footageLoading, setFootageLoading] = useState(false);
  const [footageError, setFootageError] = useState<string | null>(null);
  const [bundle, setBundleState] = useState<EdlBundle | null>(null);
  const bundleRef = useRef<EdlBundle | null>(null);
  useEffect(() => { bundleRef.current = bundle; }, [bundle]);
  const [edlLoading, setEdlLoading] = useState(false);
  const [edlError, setEdlError] = useState<string | null>(null);
  const [preview, setPreview] = useState<PreviewData | null>(null);
  const previewRef = useRef<PreviewData | null>(null);
  useEffect(() => { previewRef.current = preview; }, [preview]);

  useEffect(() => {
    if (!trackId) { setBeatTimes([]); return; }
    let cancelled = false;
    getTrackAnalysis(trackId)
      .then((res: any) => {
        if (cancelled) return;
        const beats = Array.isArray(res?.analysis?.beat_times) ? res.analysis.beat_times.filter((n: any) => typeof n === 'number' && Number.isFinite(n)) : [];
        setBeatTimes(beats);
      })
      .catch(() => { if (!cancelled) setBeatTimes([]); });
    return () => { cancelled = true; };
  }, [trackId]);
  const [selectedPreset, setSelectedPreset] = useState<StylePreset | null>(null);
  const [tab, setTab] = useState<string>("Свойства");

  const [pendingTimelineNotice, setPendingTimelineNotice] = useState<string | null>(null);
  const pendingLyricsRollbackRef = useRef<any | null>(null);
  const subtitleTimingSaveRef = useRef<number | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const [playing, setPlaying] = useState(false);
  const [playhead, setPlayhead] = useState(0);
  const [zoom, setZoom] = useState(80); // px per second
  const [tracks, setTracks] = useState<TimelineTrack[]>([
    { id: "t-video", name: "Дорожка 1", muted: false, hidden: false },
    { id: "t-subs", name: "Дорожка 2", muted: false, hidden: false },
    { id: "t-audio", name: "Дорожка 3", muted: false, hidden: false },
  ]);
  const [itemTrackMap, setItemTrackMap] = useState<Record<string, string>>({});
  const [selectedItemId, setSelectedItemIdState] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const setSelectedItemId = useCallback((id: string | null) => {
    setSelectedItemIdState(id);
    setSelectedIds(id ? [id] : []);
  }, []);
  const [dropNotice, setDropNotice] = useState<string | null>(null);
  const [proxyBusy, setProxyBusy] = useState(false);
  const [proxyNotice, setProxyNotice] = useState<string | null>(null);
  const [proxyError, setProxyError] = useState<string | null>(null);
  const [previewMode, setPreviewMode] = useState<"timeline" | "render">("timeline");
  const [snapEnabled, setSnapEnabled] = useState(true);
  const [rippleDrag, setRippleDrag] = useState(false);

  const [ctxMenu, setCtxMenu] = useState<{x:number;y:number;itemId:string} | null>(null);
  useEffect(() => {
    if (!ctxMenu) return;
    const close = () => setCtxMenu(null);
    window.addEventListener('click', close);
    window.addEventListener('scroll', close, true);
    return () => { window.removeEventListener('click', close); window.removeEventListener('scroll', close, true); };
  }, [ctxMenu]);
  const [beatTimes, setBeatTimes] = useState<number[]>([]);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const preloadVideoRef = useRef<HTMLVideoElement | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const extraAudioRefs = useRef<Record<string, HTMLAudioElement | null>>({});
  const playheadRef = useRef(0);
  const lastPlayheadUiRef = useRef(0);
  const lastVideoClockRef = useRef<number>(-1);
  const lastVideoClockAtRef = useRef<number>(0);
  const overlayRefs = useRef<Record<string, HTMLVideoElement | null>>({});
  const playTimer = useRef<number | null>(null);
  const dragItemRef = useRef<{ id: string; kind: TimelineItem["kind"]; startX: number; startY: number; origStart: number; origEnd: number; mode: "move" | "resize-l" | "resize-r"; moved: boolean } | null>(null);
  type GroupDragMember =
    | { id: string; kind: "video"; isFx: true; overlayIndex: number; start: number; end: number }
    | { id: string; kind: "video"; isFx: false; videoTrackIndex: number; videoSegmentIndex: number; start: number; end: number }
    | { id: string; kind: "audio"; audioIndex: number; start: number; end: number }
    | { id: string; kind: "subtitle"; subtitleIndex: number; start: number; end: number };
  const groupDragRef = useRef<{
    startX: number;
    ids: string[];
    members: GroupDragMember[];
    baseBundle: EdlBundle;
    basePreview: PreviewData | null;
    primaryId: string;
    primaryStart: number;
    primaryEnd: number;
    delta: number;
    hasEdlMembers: boolean;
  } | null>(null);
  const volDragRef = useRef<{ itemId: string; startY: number; origDb: number } | null>(null);
  const fadeDragRef = useRef<{ itemId: string; kind: 'in'|'out'; startX: number; orig: number; dur: number } | null>(null);
  const dragTrackRef = useRef<string | null>(null);

  // Undo/Redo history for EDL edits (video/audio timeline operations)
  const [, setHistoryVersion] = useState(0);
  const undoStackRef = useRef<EdlBundle[]>([]);
  const redoStackRef = useRef<EdlBundle[]>([]);
  const loadedTrackRef = useRef<string | null>(null);
  const dragSnapshotRef = useRef<EdlBundle | null>(null);
  const volSnapshotRef = useRef<EdlBundle | null>(null);
  const bumpHistory = useCallback(() => setHistoryVersion((v) => v + 1), []);
  const pushUndoSnapshot = useCallback((snapshot: EdlBundle | null) => {
    if (!snapshot) return;
    const stack = undoStackRef.current;
    stack.push(snapshot);
    if (stack.length > 60) stack.shift();
    redoStackRef.current = [];
    bumpHistory();
  }, [bumpHistory]);
  const setBundle = useCallback((value: EdlBundle | null | ((prev: EdlBundle | null) => EdlBundle | null), opts?: { history?: boolean }) => {
    const prev = bundleRef.current;
    const next = typeof value === "function" ? value(prev) : value;
    if (next === prev) return;
    const transient = dragItemRef.current != null || volDragRef.current != null || fadeDragRef.current != null;
    if (opts?.history !== false && !transient && prev && next) pushUndoSnapshot(prev);
    bundleRef.current = next;
    setBundleState(next);
  }, [pushUndoSnapshot]);
  const applyHistory = useCallback((direction: "undo" | "redo") => {
    const from = direction === "undo" ? undoStackRef.current : redoStackRef.current;
    const to = direction === "undo" ? redoStackRef.current : undoStackRef.current;
    const prev = bundleRef.current;
    const target = from.pop();
    if (!target) return;
    if (prev) to.push(prev);
    bundleRef.current = target;
    setBundleState(target);
    setHistoryVersion((v) => v + 1);
    if (trackId) {
      void ds.saveEdl(trackId, expandEdlToFit(target.edl))
        .then(() => { setDropNotice(direction === "undo" ? "Действие отменено." : "Действие повторено."); onChanged?.(); })
        .catch((err: unknown) => setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"));
    }
  }, [trackId, ds, onChanged]);
  const undo = useCallback(() => applyHistory("undo"), [applyHistory]);
  const redo = useCallback(() => applyHistory("redo"), [applyHistory]);
  const canUndo = undoStackRef.current.length > 0;
  const canRedo = redoStackRef.current.length > 0;

  const renderQueue = useRenderQueue({ projectId, dataSource: ds, trackId, onManifest, onChanged });
  const refresh = useCallback(() => setRefreshKey((v) => v + 1), []);

  useEffect(() => {
    let cancelled = false;
    setResolvingTrack(true);
    void listTracks(projectId)
      .then((result) => {
        if (cancelled) return;
        const fallback = result.tracks[result.tracks.length - 1]?.id ?? null;
        setTrackId((prev) => (prev && result.tracks.some((t) => t.id === prev)) ? prev : (result.active_track_id ?? fallback));
      })
      .catch(() => { if (!cancelled) setTrackId((prev) => prev); })
      .finally(() => { if (!cancelled) setResolvingTrack(false); });
    return () => { cancelled = true; };
  }, [projectId, refreshKey, manifest.track?.asset_id, manifest.track?.title]);

  useEffect(() => {
    let cancelled = false;
    setFootageLoading(true);
    setFootageError(null);
    void ds.listFootage(projectId)
      .then((items) => { if (!cancelled) setFootage(items); })
      .catch((err: unknown) => { if (!cancelled) setFootageError(errorText(err)); })
      .finally(() => { if (!cancelled) setFootageLoading(false); });
    return () => { cancelled = true; };
  }, [projectId, ds, refreshKey]);

  useEffect(() => {
    if (!trackId) { bundleRef.current = null; setBundleState(null); setPreview(null); return; }
    let cancelled = false;
    if (loadedTrackRef.current !== trackId) {
      loadedTrackRef.current = trackId;
      undoStackRef.current = [];
      redoStackRef.current = [];
      setHistoryVersion((v) => v + 1);
      setSelectedItemId(null);
    }
    setEdlLoading(true);
    setEdlError(null);
    void ds.getEdl(trackId)
      .then(async (result) => {
        if (cancelled) return;
        bundleRef.current = result as EdlBundle;
        setBundleState(result as EdlBundle);
        try { const pd = await ds.getPreviewData(trackId); if (!cancelled) setPreview(pd); }
        catch { if (!cancelled) setPreview(null); }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.code === "edl_not_found") { bundleRef.current = null; setBundleState(null); setPreview(null); setEdlError(null); }
        else setEdlError(errorText(err));
      })
      .finally(() => { if (!cancelled) setEdlLoading(false); });
    return () => { cancelled = true; };
  }, [trackId, ds, refreshKey]);

  const duration = Math.max(0.1, bundle?.edl.duration_sec ?? manifest.track?.duration_sec ?? 12);
  const events = preview?.subtitle_events ?? [];
  const videoTracks = bundle?.edl.video_tracks ?? [];
  // Base track for preview playback: first visible video track that has segments.
  // Other visible tracks are composited as overlays on top. No special "main" track.
  const baseTrackIndex = (() => {
    for (let i = 0; i < videoTracks.length; i++) {
      const hidden = tracks.find((t) => t.id === `vtrack-${i}`)?.hidden;
      if (!hidden && (videoTracks[i].segments?.length ?? 0) > 0) return i;
    }
    return 0;
  })();
  const baseVideoTrack = videoTracks[baseTrackIndex] ?? videoTracks[0];
  const segments = baseVideoTrack?.segments ?? [];
  const style: SubtitleStyle = selectedPreset?.config ?? DEFAULT_STYLE;
  const [width, height] = manifest.settings.resolution;
  const fps = Math.max(1, Math.round(manifest.settings.fps || 30));

  // Sync UI tracks with real EDL tracks (preserve mute/hidden state)
  useEffect(() => {
    const edl = bundle?.edl;
    if (!edl) return;
    setTracks((prev) => {
      const prevById = new Map(prev.map((t) => [t.id, t]));
      const next: TimelineTrack[] = [];
      const vts = edl.video_tracks ?? [];
      for (let i = 0; i < vts.length; i++) {
        const id = `vtrack-${i}`;
        const old = prevById.get(id);
        next.push({ id, name: vts[i].name || `Видео ${i + 1}`, muted: old?.muted ?? false, hidden: old?.hidden ?? false });
      }
      if (next.length === 0) next.push({ id: "vtrack-0", name: "Видео 1", muted: prevById.get("vtrack-0")?.muted ?? false, hidden: prevById.get("vtrack-0")?.hidden ?? false });
      const aId = "atrack-main";
      const aOld = prevById.get(aId) ?? prevById.get("t-audio");
      next.push({ id: aId, name: "Аудио 1", muted: aOld?.muted ?? false, hidden: aOld?.hidden ?? false });
      const extraAudio = edl.audio_tracks ?? [];
      for (let i = 0; i < extraAudio.length; i++) {
        const id = `atrack-${i + 1}`;
        const old = prevById.get(id);
        next.push({ id, name: `Аудио ${i + 2}`, muted: old?.muted ?? false, hidden: old?.hidden ?? false });
      }
      const sId = "strack-0";
      const sOld = prevById.get(sId) ?? prevById.get("t-subs");
      next.push({ id: sId, name: "Субтитры 1", muted: sOld?.muted ?? false, hidden: sOld?.hidden ?? false });
      for (const t of prev) {
        if (!next.some((n) => n.id === t.id) && !["t-video","t-audio","t-subs"].includes(t.id) && !t.id.startsWith("vtrack-") && !t.id.startsWith("atrack-") && !t.id.startsWith("strack-")) {
          next.push(t);
        }
      }
      const same = prev.length === next.length && prev.every((t, i) => t.id === next[i].id && t.name === next[i].name && t.muted === next[i].muted && t.hidden === next[i].hidden);
      return same ? prev : next;
    });
  }, [bundle?.edl?.video_tracks?.length, bundle?.edl?.audio_tracks?.length, bundle?.edl?.edl_id]);

  const currentSegment = segments.find((s) => playhead >= s.timeline_start && playhead < s.timeline_end);
  const currentProxyUrl = currentSegment && preview ? preview.proxy_urls[currentSegment.asset_id] : undefined;
  const currentSource = currentSegment ? footage.find((it) => it.asset_id === currentSegment.asset_id)?.stream_url : undefined;
  const timelineVideoUrl = currentProxyUrl ?? currentSource ?? "";
  const audioUrl = preview?.audio_url ?? "";
  const nextSegment = currentSegment
    ? segments.find((s) => s.timeline_start >= currentSegment.timeline_end - 0.02)
    : undefined;
  const nextSegmentUrl = nextSegment
    ? (preview?.proxy_urls?.[nextSegment.asset_id] || footage.find((it) => it.asset_id === nextSegment.asset_id)?.stream_url || "")
    : "";

  // Warm up 540p proxies in the background as soon as the timeline loads so
  // playback uses small H.264 files instead of 4K originals.
  const autoProxyRef = useRef<string | null>(null);
  useEffect(() => {
    if (ds.mock || !trackId || !preview || preview.proxies_ready) return;
    if (Object.keys(preview.proxy_urls ?? {}).length === 0) return;
    if (autoProxyRef.current === trackId) return;
    autoProxyRef.current = trackId;
    void ds.buildProxy(trackId).catch(() => undefined);
  }, [ds, trackId, preview]);

  // Pre-seek hidden next-segment video to reduce stutter on cut boundaries.
  useEffect(() => {
    const el = preloadVideoRef.current;
    if (!el || !nextSegment) return;
    const want = Math.max(0, nextSegment.in ?? 0);
    const sync = () => {
      try { if (Math.abs((el.currentTime || 0) - want) > 0.25) el.currentTime = want; } catch { /* ignore */ }
    };
    if (el.readyState >= 1) sync();
    else el.addEventListener("loadedmetadata", sync, { once: true });
  }, [nextSegmentUrl, nextSegment?.asset_id, nextSegment?.in]);

  const extraAudios = useMemo(() => {
    const arr = (bundle?.edl?.audio_tracks ?? []) as any[];
    return arr.map((at, i) => {
      const start = Number(at.timeline_start ?? 0);
      const end = Number(at.timeline_end ?? start);
      const inSec = Number(at.in ?? 0);
      const outSec = Number(at.out ?? (inSec + Math.max(0, end - start)));
      return {
        id: `extra-audio-${i}`,
        assetId: String(at.asset_id ?? ''),
        src: at.asset_id ? assetStreamUrl(String(at.asset_id)) : '',
        start,
        end,
        inSec,
        outSec,
        volume: Math.max(0, Math.min(4, Number(at.volume ?? 1))),
        fadeIn: Math.max(0, Number(at.fade_in ?? 0)),
        fadeOut: Math.max(0, Number(at.fade_out ?? 0)),
      };
    }).filter((x) => x.assetId && x.end > x.start);
  }, [bundle?.edl?.audio_tracks]);
  const renderedVideoUrl = renderQueue.selectedJob && renderQueue.selectedJob.status === "done"
    ? ds.renderFileUrl(renderQueue.selectedJob.id, renderQueue.selectedVariant || 1)
    : "";
  const previewVideoUrl = (previewMode === "render" && renderedVideoUrl) ? renderedVideoUrl : timelineVideoUrl;

  const activeEffects = useMemo(() => {
    const overlays = (((bundle?.edl as any)?.overlays ?? []) as any[]);
    return overlays
      .map((ov, i) => ({ i, name: String(ov?.name || "Effect"), start: Number(ov?.start ?? 0), end: Number(ov?.end ?? 0), track: String(ov?.track || ""), opacity: Number(ov?.opacity ?? 1), scale: Number(ov?.scale ?? 1), x: Number(ov?.x ?? 0), y: Number(ov?.y ?? 0), rotation: Number(ov?.rotation ?? 0) }))
      .filter((ov) => ov.end > ov.start && playhead >= ov.start && playhead < ov.end);
  }, [bundle?.edl, playhead]);


  const activeOverlays = useMemo(() => {
    if (previewMode === "render" && renderedVideoUrl) return [];
    const out: Array<{ id: string; src: string; inSec: number; start: number; end: number; opacity: number; transform: string }> = [];
    for (let ti = 0; ti < videoTracks.length; ti++) {
      if (ti === baseTrackIndex) continue;
      const trackUiId = `vtrack-${ti}`;
      const hidden = tracks.find((t) => t.id === trackUiId)?.hidden;
      if (hidden) continue;
      for (let si = 0; si < (videoTracks[ti].segments ?? []).length; si++) {
        const seg = videoTracks[ti].segments[si] as any;
        if (playhead < seg.timeline_start || playhead >= seg.timeline_end) continue;
        const src = preview?.proxy_urls?.[seg.asset_id] || footage.find((f) => f.asset_id === seg.asset_id)?.stream_url || "";
        if (!src) continue;
        const tf = sampleSegmentTransform(seg, Math.max(0, playhead - Number(seg.timeline_start ?? 0)));
        out.push({
          id: `ov-${ti}-${si}-${seg.asset_id}`,
          src,
          inSec: seg.in ?? 0,
          start: seg.timeline_start,
          end: seg.timeline_end,
          opacity: tf.opacity,
          transform: `translate(${tf.x}px, ${tf.y}px) scale(${tf.scale}) rotate(${tf.rotation}deg)`,
        });
      }
    }
    return out;
  }, [previewMode, renderedVideoUrl, videoTracks, tracks, playhead, preview?.proxy_urls, footage]);

  const segmentOffset = (seg: typeof currentSegment, abs: number) => {
    if (!seg) return 0;
    const local = Math.max(0, abs - seg.timeline_start);
    return (seg.in ?? 0) + local;
  };

  // Build timeline items
  const items: TimelineItem[] = useMemo(() => {
    const out: TimelineItem[] = [];
    for (let ti = 0; ti < videoTracks.length; ti++) {
      const track = videoTracks[ti];
      const trackId = `vtrack-${ti}`;
      for (let i = 0; i < (track.segments ?? []).length; i++) {
        const seg = track.segments[i];
        const id = `v-${ti}-${i}-${seg.asset_id}`;
        const mapped = itemTrackMap[id];
        out.push({ id, kind: "video", trackId: mapped ?? trackId, start: seg.timeline_start, end: seg.timeline_end, label: footage.find(f => f.asset_id === seg.asset_id)?.name ?? `Клип ${i + 1}`, assetId: seg.asset_id, videoTrackIndex: ti, videoSegmentIndex: i });
      }
    }
    for (let i = 0; i < events.length; i++) {
      const ev = events[i];
      const id = `s-${i}`;
      out.push({ id, kind: "subtitle", trackId: itemTrackMap[id] ?? "strack-0", start: ev.start, end: ev.end, label: ev.text || "(пусто)", subtitleIndex: i });
    }
    const assetDuration = (assetId?: string): number => {
      const ref = (manifest.assets ?? []).find((a) => a.id === assetId);
      const dur = Number(ref?.duration_sec ?? 0);
      return Number.isFinite(dur) && dur > 0 ? dur : 0;
    };
    if (audioUrl) {
      out.push({ id: "a-main", kind: "audio", trackId: itemTrackMap["a-main"] ?? "atrack-main", start: 0, end: duration, label: manifest.track?.title || "Аудио", assetId: bundle?.edl?.audio?.asset_id, payload: { src: audioUrl, volume: (bundle?.edl?.audio as any)?.volume ?? 1, fadeIn: bundle?.edl?.audio?.fade_in ?? 0, fadeOut: bundle?.edl?.audio?.fade_out ?? 0, inSec: 0, outSec: duration, sourceDurationSec: Math.max(duration, assetDuration(bundle?.edl?.audio?.asset_id)) } });
    }
    const extraAudio = bundle?.edl?.audio_tracks ?? [];
    for (let i = 0; i < extraAudio.length; i++) {
      const at = extraAudio[i] as any;
      const tStart = at.timeline_start ?? 0;
      const tEnd = at.timeline_end ?? Math.max(tStart, (at.out - at.in) + tStart);
      const src = at.asset_id ? `/api/assets/${at.asset_id}/stream` : "";
      const inSec = Number(at.in ?? 0);
      const outSec = Number(at.out ?? (inSec + Math.max(0, tEnd - tStart)));
      const srcDur = assetDuration(at.asset_id);
      out.push({ id: `a-extra-${i}`, kind: "audio", trackId: itemTrackMap[`a-extra-${i}`] ?? `atrack-${i + 1}`, start: tStart, end: Math.min(duration, tEnd), label: `Аудио ${i + 2}`, assetId: at.asset_id, payload: { src, volume: at.volume ?? 1, fadeIn: at.fade_in ?? 0, fadeOut: at.fade_out ?? 0, inSec, outSec, sourceDurationSec: Math.max(srcDur, outSec) } });
    }
    const overlays = ((bundle?.edl as any)?.overlays ?? []) as any[];
    for (let i = 0; i < overlays.length; i++) {
      const ov = overlays[i] || {};
      const start = Number(ov.start ?? 0);
      const end = Number(ov.end ?? Math.max(start + 0.2, start + 1));
      out.push({
        id: `fx-${i}`,
        kind: "video",
        trackId: itemTrackMap[`fx-${i}`] ?? String(ov.track || "vtrack-0"),
        start,
        end: Math.min(duration, Math.max(start + 0.1, end)),
        label: `FX: ${String(ov.name || "Effect")}`,
        payload: { effect: ov, overlayIndex: i },
      } as any);
    }
    return out;
  }, [videoTracks, events, audioUrl, duration, footage, itemTrackMap, manifest.track?.title, manifest.assets, bundle?.edl?.audio_tracks, bundle?.edl?.audio, (bundle?.edl as any)?.overlays]);

  const timelineDuration = useMemo(() => {
    const ends = items.map((it) => it.end);
    const maxEnd = ends.length ? Math.max(...ends) : duration;
    return Math.max(duration, 30, maxEnd + 15);
  }, [duration, items]);

  const selectedIdSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const selectedItem = items.find((it) => it.id === selectedItemId) ?? null;
  const selectedItemRef = useRef<any>(null);
  selectedItemRef.current = selectedItem;
  const selectedItemsRef = useRef<TimelineItem[]>([]);
  const selectedItemsNow = useMemo(() => items.filter((it) => selectedIdSet.has(it.id)), [items, selectedIdSet]);
  selectedItemsRef.current = selectedItemsNow;
  useEffect(() => {
    if (selectedIds.length === 0 && !selectedItemId) return;
    const valid = selectedIds.filter((id) => items.some((it) => it.id === id));
    const primaryValid = selectedItemId != null && items.some((it) => it.id === selectedItemId);
    if (valid.length !== selectedIds.length) {
      setSelectedIds(valid);
    }
    if (!primaryValid) {
      setSelectedItemIdState(valid[valid.length - 1] ?? null);
    }
  }, [items, selectedIds, selectedItemId]);
  const orderedSelectableItems = useMemo(() => {
    const trackOrder = new Map(tracks.map((t, i) => [t.id, i]));
    return [...items].sort((a, b) => {
      const ta = trackOrder.get(a.trackId) ?? 999;
      const tb = trackOrder.get(b.trackId) ?? 999;
      return ta - tb || a.start - b.start || a.id.localeCompare(b.id);
    });
  }, [items, tracks]);
  const toggleSelectItem = (id: string) => {
    if (selectedIds.includes(id)) {
      const next = selectedIds.filter((x) => x !== id);
      setSelectedIds(next);
      if (selectedItemId === id) setSelectedItemIdState(next[next.length - 1] ?? null);
    } else {
      setSelectedIds([...selectedIds, id]);
      setSelectedItemIdState(id);
    }
  };
  const selectRangeToItem = (id: string) => {
    const sorted = orderedSelectableItems;
    const anchor = selectedItemId && sorted.some((it) => it.id === selectedItemId) ? selectedItemId : id;
    const a = sorted.findIndex((it) => it.id === anchor);
    const b = sorted.findIndex((it) => it.id === id);
    if (a < 0 || b < 0) { setSelectedItemId(id); return; }
    const [lo, hi] = a <= b ? [a, b] : [b, a];
    setSelectedIds(sorted.slice(lo, hi + 1).map((it) => it.id));
    setSelectedItemIdState(id);
  };
  const selectAllTimelineItems = () => {
    if (items.length === 0) return;
    setSelectedIds(items.map((it) => it.id));
    if (!selectedItemId || !items.some((it) => it.id === selectedItemId)) {
      setSelectedItemIdState(items[0].id);
    }
    setDropNotice(`Выбрано элементов: ${items.length}.`);
  };
  const clearItemSelection = () => {
    setSelectedItemIdState(null);
    setSelectedIds([]);
    groupDragRef.current = null;
  };
  const activeVideoTransform = useMemo(() => {
    const tracks = bundle?.edl?.video_tracks ?? [];
    // Prefer selected segment
    if (selectedItem?.kind === "video" && selectedItem.videoTrackIndex != null && selectedItem.videoSegmentIndex != null) {
      const seg: any = tracks[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex];
      if (seg) {
        const local = clamp(playhead - Number(seg.timeline_start ?? 0), 0, Math.max(0, Number(seg.timeline_end ?? 0) - Number(seg.timeline_start ?? 0)));
        return sampleSegmentTransform(seg, local);
      }
    }
    // Fallback: segment at playhead on first track
    for (let ti = 0; ti < tracks.length; ti++) {
      const segs: any[] = (tracks[ti] as any)?.segments ?? [];
      for (const seg of segs) {
        const s = Number(seg.timeline_start ?? 0), e = Number(seg.timeline_end ?? 0);
        if (playhead >= s && playhead < e) return sampleSegmentTransform(seg, playhead - s);
      }
    }
    return { x: 0, y: 0, scale: 1, rotation: 0, opacity: 1, cropTop: 0, cropBottom: 0, cropLeft: 0, cropRight: 0 };
  }, [bundle?.edl?.video_tracks, selectedItem, playhead]);

  const mainAudioGainAt = (sec: number): number => {
    const edlAudio = bundle?.edl?.audio as any;
    const vol = Math.max(0, Math.min(4, Number(edlAudio?.volume ?? 1)));
    const fadeIn = Math.max(0, Number(edlAudio?.fade_in ?? 0));
    const fadeOut = Math.max(0, Number(edlAudio?.fade_out ?? 0));
    const start = Number(edlAudio?.timeline_start ?? 0);
    const local = Math.max(0, sec - start);
    const dur = Math.max(0.001, Number(edlAudio?.timeline_end ?? duration) - start);
    let gain = vol;
    if (fadeIn > 0) gain *= clamp(local / fadeIn, 0, 1);
    if (fadeOut > 0) gain *= clamp((dur - local) / fadeOut, 0, 1);
    return clamp(gain, 0, 1);
  };

  useEffect(() => {
    const a = audioRef.current;
    if (!a) return;
    const useSeparateAudio = !(previewMode === "render" && renderedVideoUrl);
    const muted = !useSeparateAudio || tracks.some((t) => t.muted && items.some((it) => it.trackId === t.id && it.kind === "audio"));
    a.muted = muted;
    if (!useSeparateAudio) { a.pause(); return; }
    const target = clamp(playhead, 0, duration);
    if (a.ended || Math.abs(a.currentTime - target) > 0.35) {
      try { a.currentTime = target; } catch { /* ignore */ }
    }
    a.volume = mainAudioGainAt(playhead);
  }, [playhead, tracks, items, duration, previewMode, renderedVideoUrl, bundle?.edl?.audio]);

  // Playback sync (single source of truth = video element when present)
  useEffect(() => {
    const v = videoRef.current;
    const a = audioRef.current;
    const useSeparateAudio = !(previewMode === "render" && renderedVideoUrl);
    if (playing) {
      if (a && useSeparateAudio) {
        if (a.ended) { try { a.currentTime = 0; } catch { /* ignore */ } }
        void a.play().catch(() => undefined);
      } else {
        a?.pause();
      }
      if (v) {
        if (v.ended) {
          const seg = segments.find((s) => playheadRef.current >= s.timeline_start && playheadRef.current < s.timeline_end) ?? segments[0];
          try {
            v.currentTime = previewMode === "render" && renderedVideoUrl
              ? clamp(playheadRef.current, 0, duration)
              : Math.max(0, (seg?.in ?? 0) + Math.max(0, playheadRef.current - (seg?.timeline_start ?? 0)));
          } catch { /* ignore */ }
        }
        void v.play().catch(() => undefined);
      }
    } else {
      v?.pause();
      a?.pause();
    }
  }, [playing, previewMode, renderedVideoUrl, audioUrl]);

  // Sync extra audio tracks (preview support; basic fades/volume)
  useEffect(() => {
    const useSeparateAudio = !(previewMode === "render" && renderedVideoUrl);
    for (const ex of extraAudios) {
      const el = extraAudioRefs.current[ex.id];
      if (!el) continue;
      const active = useSeparateAudio && playing && playhead >= ex.start && playhead < ex.end;
      const local = Math.max(0, playhead - ex.start);
      const want = Math.min(ex.outSec, ex.inSec + local);
      if (Math.abs((el.currentTime || 0) - want) > 0.35) {
        try { el.currentTime = Math.max(0, want); } catch { /* ignore */ }
      }
      const trackMuted = tracks.some((t) => t.muted && items.some((it) => it.trackId === t.id && it.kind === "audio" && it.assetId === ex.assetId));
      el.muted = !useSeparateAudio || trackMuted;
      const dur = Math.max(0.001, ex.end - ex.start);
      let gain = ex.volume;
      const fadeIn = Number((ex as any).fadeIn ?? 0);
      const fadeOut = Number((ex as any).fadeOut ?? 0);
      if (fadeIn > 0) gain *= clamp(local / fadeIn, 0, 1);
      if (fadeOut > 0) gain *= clamp((dur - local) / fadeOut, 0, 1);
      el.volume = clamp(gain, 0, 1); // browser limit; full >1 gain is in render
      if (active) { void el.play().catch(() => undefined); }
      else { el.pause(); }
    }
    // pause removed ones
    for (const [id, el] of Object.entries(extraAudioRefs.current)) {
      if (!el) continue;
      if (!extraAudios.some((x) => x.id === id)) { try { el.pause(); } catch {} }
    }
  }, [extraAudios, playhead, playing, tracks, items, previewMode, renderedVideoUrl]);

  // when segment/source changes, seek to correct in-point
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    if (previewMode === "render" && renderedVideoUrl) {
      if (Math.abs(v.currentTime - playhead) > 0.35) {
        try { v.currentTime = clamp(playhead, 0, duration); } catch { /* ignore */ }
      }
      if (playing) void v.play().catch(() => undefined);
      return;
    }
    if (!currentSegment) return;
    const want = segmentOffset(currentSegment, playhead);
    const sync = () => {
      try {
        if (Math.abs(v.currentTime - want) > 0.25) v.currentTime = Math.max(0, want);
      } catch { /* ignore */ }
      if (playing) void v.play().catch(() => undefined);
    };
    if (v.readyState >= 1) sync();
    else v.addEventListener("loadedmetadata", sync, { once: true });
  }, [previewVideoUrl, currentSegment?.asset_id, currentSegment?.timeline_start, previewMode, renderedVideoUrl]);

  // sync overlay videos (skeleton preview composition)
  useEffect(() => {
    for (const ov of activeOverlays) {
      const el = overlayRefs.current[ov.id];
      if (!el) continue;
      const want = (ov.inSec ?? 0) + Math.max(0, playhead - ov.start);
      if (Math.abs((el.currentTime || 0) - want) > 0.35) {
        try { el.currentTime = Math.max(0, want); } catch { /* ignore */ }
      }
      if (playing) void el.play().catch(() => undefined);
      else el.pause();
    }
    // pause removed overlays
    for (const [id, el] of Object.entries(overlayRefs.current)) {
      if (!el) continue;
      if (!activeOverlays.some((o) => o.id === id)) el.pause();
    }
  }, [activeOverlays, playhead, playing]);



  useEffect(() => {
    if (!playing) return;
    if (previewMode === "render" && renderedVideoUrl) return;
    // Fallback clock for gaps/audio-only playback and for cases where the base
    // video exists but cannot advance (missing/undecodable source, hidden-base switch).
    playTimer.current = window.setInterval(() => {
      const v = videoRef.current;
      const hasVideoClock =
        Boolean(previewVideoUrl && currentSegment) &&
        Boolean(v) &&
        !v!.paused &&
        !v!.seeking &&
        (v!.readyState ?? 0) >= 2;
      if (hasVideoClock) {
        const t = v!.currentTime ?? 0;
        if (Math.abs(t - lastVideoClockRef.current) > 0.01) {
          lastVideoClockRef.current = t;
          lastVideoClockAtRef.current = Date.now();
          return;
        }
        // Video looks "playing" but time is not advancing -> fall back to timer.
        if (Date.now() - lastVideoClockAtRef.current < 700) return;
      } else {
        lastVideoClockRef.current = -1;
        lastVideoClockAtRef.current = 0;
      }
      const cur = playheadRef.current;
      const next = cur + 0.1;
      if (next >= duration) {
        setPlaying(false);
        commitPlayhead(duration, true);
        return;
      }
      commitPlayhead(next);
    }, 100);
    return () => {
      if (playTimer.current) window.clearInterval(playTimer.current);
      playTimer.current = null;
    };
  }, [playing, previewVideoUrl, currentSegment?.timeline_start, currentSegment?.asset_id, duration]);

  const commitPlayhead = (next: number, force = false) => {
    const clamped = clamp(next, 0, Math.max(duration, timelineDuration));
    playheadRef.current = clamped;
    if (force || Math.abs(clamped - lastPlayheadUiRef.current) >= 0.12 || clamped === 0 || clamped >= duration) {
      lastPlayheadUiRef.current = clamped;
      setPlayhead(clamped);
    }
  };

  const onVideoTime = () => {
    const v = videoRef.current;
    if (!v) return;
    if (previewMode === "render" && renderedVideoUrl) {
      commitPlayhead(v.currentTime || 0);
      return;
    }
    if (!currentSegment) return;
    if (v.seeking || v.readyState < 2) return;
    const local = (v.currentTime || 0) - (currentSegment.in ?? 0);
    // Ignore stale 0/currentTime right after source switch before we seek to in-point.
    if (local < -0.25) return;
    const abs = currentSegment.timeline_start + Math.max(0, local);
    // Avoid visible backward jump during segment transitions.
    if (playing && abs < playheadRef.current - 0.35) return;
    if (abs >= currentSegment.timeline_end - 0.05) {
      const nextSeg = segments.find((s) => s.timeline_start >= currentSegment.timeline_end - 0.02);
      if (nextSeg) { commitPlayhead(nextSeg.timeline_start + 0.01, true); return; }
      setPlaying(false);
      commitPlayhead(duration, true);
      return;
    }
    commitPlayhead(abs);
  };

  const onVideoEnded = () => {
    if (previewMode === "render" && renderedVideoUrl) {
      setPlaying(false);
      commitPlayhead(duration, true);
      return;
    }
    const nextSeg = segments.find((s) => s.timeline_start >= (currentSegment?.timeline_end ?? playheadRef.current) - 0.02);
    if (nextSeg) { commitPlayhead(nextSeg.timeline_start + 0.01, true); return; }
    setPlaying(false);
    commitPlayhead(duration, true);
  };

  const seekTo = (sec: number) => {
    const maxT = Math.max(duration, timelineDuration);
    const next = clamp(sec, 0, maxT);
    commitPlayhead(next, true);
    const v = videoRef.current;
    if (!v) return;
    if (previewMode === "render" && renderedVideoUrl) {
      try { v.currentTime = Math.min(next, duration); } catch { /* ignore */ }
      return;
    }
    const seg = segments.find((s) => next >= s.timeline_start && next < s.timeline_end);
    if (seg) {
      const want = (seg.in ?? 0) + Math.max(0, next - seg.timeline_start);
      try { v.currentTime = Math.max(0, want); } catch { /* ignore */ }
    }
  };

  const startPlaybackAt = (sec: number, opts?: { restart?: boolean }): void => {
    const useSeparateAudio = !(previewMode === "render" && renderedVideoUrl);
    const maxT = Math.max(duration, timelineDuration);
    const target = clamp(sec, 0, maxT);
    commitPlayhead(target, true);
    const a = audioRef.current;
    if (a) {
      const muted = !useSeparateAudio || tracks.some((t) => t.muted && items.some((it) => it.trackId === t.id && it.kind === "audio"));
      a.muted = muted;
      if (!useSeparateAudio) {
        a.pause();
      } else {
        const audioTarget = clamp(target, 0, (a.duration && Number.isFinite(a.duration) ? a.duration : target));
        if (a.ended || opts?.restart || Math.abs(a.currentTime - audioTarget) > 0.25) {
          try { a.currentTime = audioTarget; } catch { /* ignore */ }
        }
        a.volume = mainAudioGainAt(target);
        void a.play().catch(() => undefined);
      }
    }
    for (const ex of extraAudios) {
      const el = extraAudioRefs.current[ex.id];
      if (!el) continue;
      const active = useSeparateAudio && target >= ex.start && target < ex.end;
      if (!active) { el.pause(); continue; }
      const local = Math.max(0, target - ex.start);
      const want = ex.inSec + local;
      if (el.ended || opts?.restart || Math.abs((el.currentTime || 0) - want) > 0.25) {
        try { el.currentTime = Math.max(0, want); } catch { /* ignore */ }
      }
      const dur = Math.max(0.001, ex.end - ex.start);
      let gain = ex.volume;
      if (ex.fadeIn > 0) gain *= clamp(local / ex.fadeIn, 0, 1);
      if (ex.fadeOut > 0) gain *= clamp((dur - local) / ex.fadeOut, 0, 1);
      el.muted = tracks.some((t) => t.muted && items.some((it) => it.trackId === t.id && it.kind === "audio" && it.assetId === ex.assetId));
      el.volume = clamp(gain, 0, 1);
      void el.play().catch(() => undefined);
    }
    const v = videoRef.current;
    if (v) {
      if (previewMode === "render" && renderedVideoUrl) {
        if (v.ended || opts?.restart || Math.abs(v.currentTime - clamp(target, 0, duration)) > 0.25) {
          try { v.currentTime = clamp(target, 0, duration); } catch { /* ignore */ }
        }
      } else {
        const seg = segments.find((s) => target >= s.timeline_start && target < s.timeline_end) ?? segments[0];
        if (seg) {
          const want = Math.max(0, (seg.in ?? 0) + Math.max(0, target - seg.timeline_start));
          if (v.ended || opts?.restart || Math.abs(v.currentTime - want) > 0.25) {
            try { v.currentTime = want; } catch { /* ignore */ }
          }
        }
      }
      void v.play().catch(() => undefined);
    }
    setPlaying(true);
  };

  const handleTransportPlay = (): void => {
    if (playing) {
      setPlaying(false);
      return;
    }
    const atEnd = playheadRef.current >= duration - 0.05;
    startPlaybackAt(atEnd ? 0 : playheadRef.current, { restart: atEnd });
  };

  async function handleBuildProxy(): Promise<void> {
    if (!trackId || proxyBusy) return;
    setProxyBusy(true); setProxyError(null); setProxyNotice(null);
    try {
      const job = await ds.buildProxy(trackId);
      if (job.status !== "done") throw new Error(job.error || `Proxy: ${job.status}`);
      const count = typeof (job.result as any)?.count === "number" ? (job.result as any).count : 0;
      setProxyNotice(`Proxy готово: ${count}`);
      refresh();
    } catch (err) { setProxyError(errorText(err)); }
    finally { setProxyBusy(false); }
  }

  const addTrack = async () => {
    if (!bundle || !trackId) {
      const n = tracks.length + 1;
      setTracks((prev) => [...prev, { id: `t-${Date.now()}-${n}`, name: `Дорожка ${n}`, muted: false, hidden: false }]);
      return;
    }
    const nextTracks = [...(bundle.edl.video_tracks ?? [])];
    nextTracks.push({ name: `Дорожка ${nextTracks.length + 1}`, segments: [] });
    const next = { ...bundle, edl: { ...bundle.edl, video_tracks: nextTracks } };
    setBundle(next); bundleRef.current = next;
    try {
      await ds.saveEdl(trackId, expandEdlToFit(next.edl));
      setDropNotice("Добавлена видео-дорожка (overlay) в EDL.");
      onChanged?.();
    } catch (err) {
      setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL");
    }
  };
  const toggleMute = (id: string) => setTracks((prev) => prev.map((t) => t.id === id ? { ...t, muted: !t.muted } : t));
  const toggleHide = (id: string) => setTracks((prev) => prev.map((t) => t.id === id ? { ...t, hidden: !t.hidden } : t));

  const renameTrack = (id: string) => {
    const tr = tracks.find((t) => t.id === id);
    const name = window.prompt('Название дорожки', tr?.name ?? '');
    if (name == null) return;
    const nextName = name.trim() || tr?.name || 'Дорожка';
    setTracks((prev) => prev.map((t) => t.id === id ? { ...t, name: nextName } : t));
    // persist video track names in EDL
    const m = id.match(/^vtrack-(\d+)$/);
    if (m && bundleRef.current?.edl && trackId) {
      const idx = parseInt(m[1], 10);
      const edl = bundleRef.current.edl;
      if (edl.video_tracks[idx]) {
        const vts = [...edl.video_tracks];
        vts[idx] = { ...vts[idx], name: nextName };
        const next = { ...bundleRef.current, edl: { ...edl, video_tracks: vts } };
        setBundle(next); bundleRef.current = next;
        void ds.saveEdl(trackId, expandEdlToFit(next.edl)).catch(() => undefined);
      }
    }
  };

  const deleteTrack = async (id: string) => {
    if (id === 'atrack-main' || id === 'strack-0') {
      setDropNotice('??? ??????? ?????? ??????? (????? ??????).');
      return;
    }
    const vm = id.match(/^vtrack-(\d+)$/);
    if (vm && bundleRef.current?.edl && trackId) {
      const idx = parseInt(vm[1], 10);
      const edl = bundleRef.current.edl;
      if (!edl.video_tracks[idx]) return;
      if (edl.video_tracks.length <= 1) {
        setDropNotice('????? ???? ?? ???? ?????-???????.');
        return;
      }
      const vts = edl.video_tracks.filter((_, i) => i !== idx);
      const next = { ...bundleRef.current, edl: { ...edl, video_tracks: vts } };
      setBundle(next); bundleRef.current = next;
      // Track ids shift after removal; refresh resyncs UI track list from EDL.
      try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice('??????? ???????.'); onChanged?.(); refresh(); }
      catch (err) { setDropNotice(err instanceof Error ? err.message : '?? ??????? ????????? EDL'); }
      return;
    }
    const am = id.match(/^atrack-(\d+)$/);
    if (am && bundleRef.current?.edl && trackId) {
      const idx = parseInt(am[1], 10) - 1;
      const edl = bundleRef.current.edl;
      const arr = [...(edl.audio_tracks ?? [])];
      if (idx < 0 || !arr[idx]) { setTracks((prev) => prev.filter((t) => t.id !== id)); return; }
      arr.splice(idx, 1);
      const next = { ...bundleRef.current, edl: { ...edl, audio_tracks: arr } };
      setBundle(next); bundleRef.current = next;
      try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice('Аудио-дорожка удалена.'); onChanged?.(); refresh(); }
      catch (err) { setDropNotice(err instanceof Error ? err.message : 'Не удалось сохранить EDL'); }
      return;
    }
    setTracks((prev) => prev.filter((t) => t.id !== id));
  };

  const handleTimelineDrop = async (trackLaneId: string, e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.classList.remove("drag-over");
    const itemRaw = e.dataTransfer.getData("application/x-acf-item");
    const raw = e.dataTransfer.getData("application/x-acf-asset");
    const subRaw = e.dataTransfer.getData("application/x-acf-sub");
    const libRaw = e.dataTransfer.getData("application/x-acf-library-item");
    const textRaw = e.dataTransfer.getData("application/x-acf-text");
    const effectRaw = e.dataTransfer.getData("application/x-acf-effect");

    if (textRaw) {
      try {
        const payload = JSON.parse(textRaw) as { name?: string; sample?: string };
        if (!trackId) { setDropNotice("Сначала выберите трек."); return; }
        const rect = e.currentTarget.getBoundingClientRect();
        const ratio = clamp((e.clientX - rect.left) / Math.max(1, rect.width), 0, 1);
        const start = ratio * duration;
        const end = clamp(start + 2, start + 0.2, Math.max(duration, timelineDuration));
        const text = (payload.name || payload.sample || "Текст").trim() || "Текст";
        const bundleL = await getTrackLyrics(trackId).catch(() => null);
        const base = bundleL?.lyrics;
        if (base) {
          const newLine = {
            index: base.lines.length,
            start_ms: Math.round(start * 1000),
            end_ms: Math.round(end * 1000),
            text,
            raw_text: text,
            confidence: 1,
            flags: ["manual"],
            words: [{ index: 0, start_ms: Math.round(start * 1000), end_ms: Math.round(end * 1000), text, confidence: 1 }],
          } as any;
          const nextLines = [...base.lines, newLine].sort((a: any,b: any)=>a.start_ms-b.start_ms).map((l: any,i: number)=>({ ...l, index: i }));
          await saveTrackLyrics(trackId, { ...base, lines: nextLines } as any);
          setDropNotice(`Текст добавлен как субтитр: ${text}`);
          onChanged?.();
          refresh();
        } else {
          setPreview((prev) => {
            const cur = prev ?? { edl: bundle?.edl as any, subtitle_events: [], proxy_urls: {}, audio_url: audioUrl };
            return { ...cur, subtitle_events: [...(cur.subtitle_events ?? []), { start, end, text }].sort((a,b)=>a.start-b.start) };
          });
          setDropNotice("Текст добавлен в превью (сохраните lyrics для постоянного хранения).");
        }
      } catch (err) {
        setDropNotice(err instanceof Error ? err.message : "Не удалось добавить текст");
      }
      return;
    }

    if (effectRaw) {
      try {
        const payload = JSON.parse(effectRaw) as { name?: string };
        const name = (payload.name || "Effect").trim() || "Effect";
        if (!trackId || !bundleRef.current?.edl) { setDropNotice(`Эффект ${name}: откройте/создайте EDL, затем перетащите снова.`); return; }
        const rect = e.currentTarget.getBoundingClientRect();
        const ratio = clamp((e.clientX - rect.left) / Math.max(1, rect.width), 0, 1);
        const start = ratio * duration;
        const end = clamp(start + 1.5, start + 0.2, Math.max(duration, timelineDuration));
        const next = {
          ...bundleRef.current,
          edl: {
            ...bundleRef.current.edl,
            overlays: [...((bundleRef.current.edl as any).overlays ?? []), { type: "effect", name, start, end, track: trackLaneId }],
          },
        } as any;
        setBundle(next); bundleRef.current = next;
        await ds.saveEdl(trackId, expandEdlToFit(next.edl));
        setDropNotice(`Эффект ${name} добавлен на таймлайн.`);
        onChanged?.();
        refresh();
      } catch (err) {
        setDropNotice(err instanceof Error ? err.message : "Не удалось добавить эффект");
      }
      return;
    }

    if (libRaw) {
      try {
        const payload = JSON.parse(libRaw) as { url?: string; kind?: string; name?: string };
        if (!payload.url) return;
        setDropNotice(`Импортируем «${payload.name ?? "asset"}»...`);
        const result = await importAssetFromUrl(projectId, { url: payload.url, kind: payload.kind, filename: payload.name ?? null });
        if (result.manifest) onManifest(result.manifest);
        setDropNotice(`Импортировано: ${result.asset.original_name || payload.name || "asset"}. Можно добавить в монтаж.`);
        refresh();
        onChanged?.();
      } catch (err) {
        setDropNotice(err instanceof Error ? err.message : "Не удалось импортировать элемент");
      }
      return;
    }

    if (itemRaw) {
      try {
        const payload = JSON.parse(itemRaw) as { id?: string; kind?: string; videoTrackIndex?: number; videoSegmentIndex?: number };
        if (payload.id && payload.kind === "video" && bundle && trackId) {
          const srcTi = payload.videoTrackIndex;
          const segIdx = payload.videoSegmentIndex;
          const dstMatch = trackLaneId.match(/^vtrack-(\d+)$/);
          if (srcTi != null && segIdx != null && dstMatch) {
            const dstTi = parseInt(dstMatch[1], 10);
            if (srcTi === dstTi) { return; }
            const edl = bundleRef.current?.edl ?? bundle.edl;
            const srcTrack = edl.video_tracks[srcTi];
            const dstTrack = edl.video_tracks[dstTi];
            const seg = srcTrack?.segments?.[segIdx];
            if (!srcTrack || !dstTrack || !seg) return;
            const overlaps = dstTrack.segments.some((ss) => seg.timeline_start < ss.timeline_end - 1e-6 && seg.timeline_end > ss.timeline_start + 1e-6);
            if (overlaps) { setDropNotice("Нельзя перенести: сегмент пересекается с сегментом на целевой дорожке."); return; }
            const nextTracks = [...edl.video_tracks];
            nextTracks[srcTi] = { ...srcTrack, segments: srcTrack.segments.filter((_, i) => i !== segIdx) };
            nextTracks[dstTi] = { ...dstTrack, segments: [...dstTrack.segments, seg].sort((a,b)=>a.timeline_start-b.timeline_start) };
            const next = { ...(bundleRef.current ?? bundle), edl: { ...edl, video_tracks: nextTracks } };
            setBundle(next); bundleRef.current = next;
            try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Сегмент перенесён на другую дорожку."); onChanged?.(); refresh(); }
            catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
            return;
          }
        }
        if (payload.id) setItemTrackMap((m) => ({ ...m, [payload.id as string]: trackLaneId }));
        setDropNotice("Элемент перемещён на дорожку.");
      } catch { /* ignore */ }
      return;
    }
    if (subRaw) {
      try {
        const payload = JSON.parse(subRaw) as { id?: string; index: number; start: number; end: number; text?: string };
        const rect = e.currentTarget.getBoundingClientRect();
        const ratio = clamp((e.clientX - rect.left) / Math.max(1, rect.width), 0, 1);
        const newStart = ratio * duration;
        const len = Math.max(0.2, payload.end - payload.start);
        const nextStart = clamp(newStart, 0, Math.max(0, duration - len));
        const deltaSec = nextStart - payload.start;
        const itemId = payload.id ?? `s-${payload.index}`;
        setItemTrackMap((m) => ({ ...m, [itemId]: trackLaneId }));
        setPreview((prev) => {
          if (!prev) return prev;
          const evs = [...(prev.subtitle_events ?? [])];
          const item = evs[payload.index];
          if (!item) return prev;
          evs[payload.index] = { ...item, start: nextStart, end: nextStart + len };
          return { ...prev, subtitle_events: evs };
        });
        if (trackId) {
          try {
            const bundleL = await getTrackLyrics(trackId);
            const doc = bundleL.lyrics;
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
                const shiftedWords = (line.words ?? []).map((w) => ({ ...w, start_ms: Math.max(0, w.start_ms + deltaMs), end_ms: Math.max(100, w.end_ms + deltaMs) }));
                return { ...line, start_ms: shiftedStart, end_ms: shiftedEnd, words: shiftedWords };
              });
              await saveTrackLyrics(trackId, { ...doc, lines: nextLines });
              setDropNotice(`Субтитр сохранён: ${nextStart.toFixed(2)}с`);
              onChanged?.();
            } else {
              setDropNotice(`Субтитр сдвинут в превью (совпадение в лирике не найдено для автосохранения).`);
            }
          } catch {
            setDropNotice(`Субтитр сдвинут в превью (не удалось сохранить в лирику).`);
          }
        }
      } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось переместить субтитр"); }
      return;
    }
    if (!raw) return;
    try {
      const payload = JSON.parse(raw) as { kind?: string; assetId?: string; name?: string };
      if (payload.kind === "video" && payload.assetId) {
        if (!trackId) { setDropNotice("Сначала выберите трек."); return; }
        const dstMatch = trackLaneId.match(/^vtrack-(\d+)$/);
        const dstTi = dstMatch ? parseInt(dstMatch[1], 10) : 0;
        const current = bundleRef.current ?? bundle;
        if (current?.edl) {
          const edl = current.edl;
          const vt = edl.video_tracks[dstTi] ?? edl.video_tracks[0];
          const realTi = edl.video_tracks[dstTi] ? dstTi : 0;
          if (!vt) { setDropNotice("Дорожка не найдена."); return; }
          const durClip = 3;
          // Place at playhead; if occupied, place after the last segment on this track.
          let start = clamp(playhead, 0, Math.max(0, timelineDuration - 0.2));
          let end = clamp(start + durClip, start + 0.2, Math.max(duration, timelineDuration));
          const overlapsAt = (s: number, e: number) => vt.segments.some((ss) => s < ss.timeline_end - 1e-6 && e > ss.timeline_start + 1e-6);
          if (overlapsAt(start, end)) {
            const tail = vt.segments.reduce((m, ss) => Math.max(m, ss.timeline_end), 0);
            start = tail;
            end = start + durClip;
          }
          if (overlapsAt(start, end)) { setDropNotice("На этой дорожке нет свободного места (передвиньте клипы)."); return; }
          const newSeg = { asset_id: payload.assetId, in: 0, out: Math.max(0.2, end - start), timeline_start: start, timeline_end: end, speed: 1, zoom: null, transition: "cut" as const };
          const nextTracks = [...edl.video_tracks];
          nextTracks[realTi] = { ...vt, segments: [...vt.segments, newSeg].sort((a,b)=>a.timeline_start-b.timeline_start) };
          const next = { ...current, edl: { ...edl, video_tracks: nextTracks } };
          setBundle(next); bundleRef.current = next;
          try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice(`Клип добавлен на дорожку (${vt.name || `Видео ${realTi+1}`}).`); onChanged?.(); }
          catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
          return;
        }
        // No EDL yet: fall back to planner to create initial EDL.
        setDropNotice(`Добавляем клип «${payload.name ?? payload.assetId}»...`);
        await ds.patchFootage(projectId, payload.assetId, { excluded: false, favorite: true });
        await ds.planFootage(trackId, { variant: 1, keep_locked: true, allow_fallback_background: false });
        setDropNotice("Клип добавлен и план обновлён.");
        refresh();
        onChanged?.();
      } else if (payload.kind === "audio" && payload.assetId) {
        const current = bundleRef.current ?? bundle;
        if (current?.edl && trackId) {
          const edl = current.edl;
          const dstMatch = trackLaneId.match(/^atrack-(\d+)$/);
          const isMainLane = trackLaneId === "atrack-main" || trackLaneId === "t-audio";
          const dstAi = dstMatch ? parseInt(dstMatch[1], 10) : -1;
          if (isMainLane || (!dstMatch && !trackLaneId.startsWith("atrack-"))) {
            const prev = edl.audio as any;
            const nextAudio = {
              ...prev,
              asset_id: payload.assetId,
              in: 0,
              out: Math.max(0.2, prev?.out ?? duration),
              timeline_start: 0,
              timeline_end: Math.max(0.2, prev?.timeline_end ?? prev?.out ?? duration),
            };
            const next = { ...current, edl: { ...edl, audio: nextAudio } };
            setBundle(next); bundleRef.current = next;
            try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice(`Аудио добавлено на основную дорожку: ${payload.name ?? payload.assetId}`); onChanged?.(); refresh(); }
            catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
            return;
          }
          if (dstAi > 0) {
            const nextAudioTracks = [...(edl.audio_tracks ?? [])];
            const item = { asset_id: payload.assetId, in: 0, out: Math.max(0.2, duration), timeline_start: 0, timeline_end: Math.max(0.2, duration), fade_in: 0, fade_out: 0, loudness_lufs: -14, volume: 1 };
            const idx = dstAi - 1;
            if (idx < nextAudioTracks.length) nextAudioTracks[idx] = item; else nextAudioTracks.push(item);
            const next = { ...current, edl: { ...edl, audio_tracks: nextAudioTracks } };
            setBundle(next); bundleRef.current = next;
            try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Аудио добавлено на дополнительную аудио-дорожку EDL."); onChanged?.(); refresh(); }
            catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
            return;
          }
        }
        setDropNotice(`Использование аудио «${payload.name ?? payload.assetId}» как главный трек...`);
        const created = await createTrack(projectId, { asset_id: payload.assetId });
        if (created.manifest) onManifest(created.manifest);
        setTrackId(created.track.id);
        setDropNotice(`Аудио-трек обновлён: ${created.track.title || payload.name || "audio"}`);
        refresh();
        onChanged?.();
      } else {
        setDropNotice("Этот тип элемента пока можно добавить через соответствующую панель.");
      }
    } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось обработать перетаскивание"); }
  };

  const buildGroupDragMembers = (ids: string[]): GroupDragMember[] => {
    const idSet = new Set(ids);
    const out: GroupDragMember[] = [];
    for (const it of orderedSelectableItems) {
      if (!idSet.has(it.id)) continue;
      if (it.kind === "video") {
        if (String(it.id).startsWith("fx-")) {
          const overlayIndex = Number((it.payload as any)?.overlayIndex ?? parseInt(String(it.id).replace("fx-", ""), 10));
          if (Number.isFinite(overlayIndex)) out.push({ id: it.id, kind: "video", isFx: true, overlayIndex, start: it.start, end: it.end });
        } else if (it.videoTrackIndex != null && it.videoSegmentIndex != null) {
          out.push({ id: it.id, kind: "video", isFx: false, videoTrackIndex: it.videoTrackIndex, videoSegmentIndex: it.videoSegmentIndex, start: it.start, end: it.end });
        }
      } else if (it.kind === "audio" && String(it.id).startsWith("a-extra-")) {
        const audioIndex = parseInt(String(it.id).replace("a-extra-", ""), 10);
        if (Number.isFinite(audioIndex)) out.push({ id: it.id, kind: "audio", audioIndex, start: it.start, end: it.end });
      } else if (it.kind === "subtitle" && it.subtitleIndex != null) {
        out.push({ id: it.id, kind: "subtitle", subtitleIndex: it.subtitleIndex, start: it.start, end: it.end });
      }
    }
    return out;
  };

  const onItemPointerDown = (e: React.PointerEvent, item: TimelineItem, mode: "move" | "resize-l" | "resize-r") => {
    e.stopPropagation();
    const multi = e.ctrlKey || e.metaKey;
    const range = e.shiftKey;
    if (mode === "move" && multi) { toggleSelectItem(item.id); setTab("Свойства"); return; }
    if (mode === "move" && range) { selectRangeToItem(item.id); setTab("Свойства"); return; }
    const alreadySelected = selectedIdSet.has(item.id);
    if (mode !== "move" || !alreadySelected) {
      setSelectedItemId(item.id);
    } else if (selectedItemId !== item.id) {
      setSelectedItemIdState(item.id);
    }
    if (item.kind === "video" || (item.kind === "audio" && item.id.startsWith("a-extra-"))) dragSnapshotRef.current = bundleRef.current;
    dragItemRef.current = { id: item.id, kind: item.kind, startX: e.clientX, startY: e.clientY, origStart: item.start, origEnd: item.end, mode, moved: false };
    if (mode === "move" && alreadySelected && selectedIds.length > 1 && bundleRef.current) {
      const members = buildGroupDragMembers(selectedIds);
      if (members.length > 1) {
        groupDragRef.current = {
          startX: e.clientX,
          ids: selectedIds,
          members,
          baseBundle: bundleRef.current,
          basePreview: previewRef.current,
          primaryId: item.id,
          primaryStart: item.start,
          primaryEnd: item.end,
          delta: 0,
          hasEdlMembers: members.some((m) => m.kind !== "subtitle"),
        };
      } else {
        groupDragRef.current = null;
      }
    } else {
      groupDragRef.current = null;
    }
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };

  const getSnapPoints = (excludeIds?: string | string[]): number[] => {
    if (!snapEnabled) return [];
    const excluded = new Set(Array.isArray(excludeIds) ? excludeIds : excludeIds ? [excludeIds] : []);
    const pts: number[] = [0, playhead, duration];
    for (const it of items) {
      if (excluded.has(it.id)) continue;
      pts.push(it.start, it.end);
    }
    // light grid
    for (let t = 0; t <= duration; t += 1) pts.push(t);
    for (const bt of beatTimes) {
      if (bt >= 0 && bt <= duration + 1) pts.push(bt);
    }
    return pts;
  };

  const updateAudioLocal = (item: TimelineItem, mode: "move" | "resize-l" | "resize-r", dxSec: number) => {
    setBundle((prev) => {
      if (!prev) return prev;
      const tracks = [ ...(((prev.edl as any).audio_tracks ?? []) as any[]) ];
      const idx = parseInt(String(item.id).replace('a-extra-',''), 10);
      const at = tracks[idx];
      if (!at) return prev;
      const origStart = dragItemRef.current?.origStart ?? Number(at.timeline_start ?? 0);
      const origEnd = dragItemRef.current?.origEnd ?? Number(at.timeline_end ?? (origStart + (Number(at.out)-Number(at.in))));
      const origIn = Number(at.in ?? 0);
      const origOut = Number(at.out ?? (origIn + Math.max(0, origEnd - origStart)));
      const minDur = 0.2;
      const threshold = 10 / Math.max(10, zoom);
      const pts = getSnapPoints(item.id);
      const limit = Math.max(timelineDuration, duration, 30);
      const payload = (item.payload ?? {}) as any;
      const srcDur = Number(payload.sourceDurationSec ?? 0);
      const sourceLimit = Number.isFinite(srcDur) && srcDur > 0 ? Math.max(srcDur, origOut) : Infinity;
      let ns = origStart;
      let ne = origEnd;
      let newIn = origIn;
      let newOut = origOut;
      if (mode === "move") {
        const len = origEnd - origStart;
        const maxStart = Math.max(0, limit - len);
        ns = clamp(origStart + dxSec, 0, maxStart);
        const snapped = snapValue(ns, pts, threshold);
        if (snapped >= 0 && snapped <= maxStart) ns = snapped;
        ne = ns + len;
      } else if (mode === "resize-l") {
        // Trimming from the left moves both the timeline start and the source in-point.
        const minStart = Math.max(0, origStart - origIn);
        const maxStart = origEnd - minDur;
        ns = clamp(origStart + dxSec, minStart, maxStart);
        const snapped = snapValue(ns, pts, threshold);
        if (snapped >= minStart && snapped <= maxStart) ns = snapped;
        newIn = Math.max(0, origIn + (ns - origStart));
        ne = origEnd;
      } else {
        // Trimming from the right changes out-point and timeline end, keeping in-point fixed.
        const minEnd = origStart + minDur;
        const maxEnd = Math.max(minEnd, Math.min(limit, sourceLimit === Infinity ? limit : origStart + (sourceLimit - origIn)));
        ne = clamp(origEnd + dxSec, minEnd, maxEnd);
        const snapped = snapValue(ne, pts, threshold);
        if (snapped >= minEnd && snapped <= maxEnd) ne = snapped;
        newOut = newIn + (ne - origStart);
      }
      tracks[idx] = { ...at, timeline_start: ns, timeline_end: ne, in: newIn, out: newOut };
      const next = { ...prev, edl: { ...(prev.edl as any), audio_tracks: tracks } as any };
      bundleRef.current = next;
      return next;
    });
  };

  const updateOverlayLocal = (item: TimelineItem, mode: "move" | "resize-l" | "resize-r", dxSec: number) => {
    setBundle((prev) => {
      if (!prev) return prev;
      const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
      const idx = Number((item.payload as any)?.overlayIndex ?? parseInt(String(item.id).replace('fx-',''),10));
      const ov = overlays[idx];
      if (!ov) return prev;
      const origStart = dragItemRef.current?.origStart ?? Number(ov.start ?? 0);
      const origEnd = dragItemRef.current?.origEnd ?? Number(ov.end ?? origStart + 1);
      const minDur = 0.2;
      let ns = origStart;
      let ne = origEnd;
      if (mode === "move") { ns = clamp(origStart + dxSec, 0, Math.max(0, duration - minDur)); ne = ns + (origEnd - origStart); }
      else if (mode === "resize-l") { ns = clamp(origStart + dxSec, 0, origEnd - minDur); ne = origEnd; }
      else { ns = origStart; ne = clamp(origEnd + dxSec, origStart + minDur, Math.max(duration, origStart + minDur)); }
      overlays[idx] = { ...ov, start: ns, end: ne };
      const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
      bundleRef.current = next;
      return next;
    });
  };

  const updateVideoSegmentLocal = (item: TimelineItem, mode: "move" | "resize-l" | "resize-r", dxSec: number) => {
    setBundle((prev) => {
      if (!prev) return prev;
      const ti = item.videoTrackIndex ?? 0;
      const segIndex = item.videoSegmentIndex ?? -1;
      const vt = prev.edl.video_tracks?.[ti];
      if (!vt || !vt.segments[segIndex]) return prev;
      const seg = vt.segments[segIndex];
      const origStart = dragItemRef.current?.origStart ?? seg.timeline_start;
      const origEnd = dragItemRef.current?.origEnd ?? seg.timeline_end;
      const minDur = 0.2;
      const threshold = 10 / Math.max(10, zoom);
      const pts = getSnapPoints(item.id);
      let ns = origStart;
      let ne = origEnd;
      const limit = Math.max(timelineDuration, duration, 30);
      // Prevent overlaps with neighbour segments on the same track for stable free movement.
      const others = vt.segments
        .map((s, i) => ({ s, i }))
        .filter(({ i }) => i !== segIndex)
        .sort((a, b) => a.s.timeline_start - b.s.timeline_start);
      const prevBound = others.filter(({ s }) => s.timeline_end <= origStart + 0.001).reduce((m, { s }) => Math.max(m, s.timeline_end), 0);
      const nextBound = others.filter(({ s }) => s.timeline_start >= origEnd - 0.001).reduce((m, { s }) => Math.min(m, s.timeline_start), limit);
      if (mode === "move") {
        const len = origEnd - origStart;
        const lo = prevBound;
        const hi = Math.max(lo, nextBound - len);
        ns = clamp(origStart + dxSec, lo, hi);
        const snapped = snapValue(ns, pts, threshold);
        if (snapped >= lo && snapped + len <= nextBound) ns = snapped;
        const snappedEnd = snapValue(ns + len, pts, threshold);
        if (snappedEnd - len >= lo && snappedEnd <= nextBound) ns = snappedEnd - len;
        ns = clamp(ns, lo, hi);
        ne = ns + len;
      } else if (mode === "resize-l") {
        const lo = prevBound;
        const hi = ne - minDur;
        ns = clamp(snapValue(origStart + dxSec, pts, threshold), lo, hi);
      } else if (mode === "resize-r") {
        const lo = ns + minDur;
        const hi = nextBound;
        ne = clamp(snapValue(origEnd + dxSec, pts, threshold), lo, hi);
      }
      const newSeg = { ...seg, timeline_start: ns, timeline_end: ne };
      if (mode === "resize-r") {
        const delta = ne - origEnd;
        newSeg.out = Math.max((seg.in ?? 0) + 0.1, (seg.out ?? 0) + delta);
      } else if (mode === "resize-l") {
        const delta = ns - origStart;
        const newIn = (seg.in ?? 0) + delta;
        if (newIn >= 0) newSeg.in = newIn;
        else { newSeg.in = 0; newSeg.timeline_start = seg.timeline_start - (seg.in ?? 0); }
      }
      const segmentsNext = [...vt.segments];
      segmentsNext[segIndex] = newSeg;
      const videoTracksNext = [...prev.edl.video_tracks];
      videoTracksNext[ti] = { ...vt, segments: segmentsNext };
      return { ...prev, edl: { ...prev.edl, video_tracks: videoTracksNext } };
    });
  };

  const applyGroupDrag = (dxSec: number) => {
    const g = groupDragRef.current;
    if (!g) return;
    const limit = Math.max(timelineDuration, duration, 30);
    const minStart = Math.min(...g.members.map((m) => m.start));
    const maxEnd = Math.max(...g.members.map((m) => m.end));
    let lo = -minStart;
    let hi = limit - maxEnd;
    const baseEdl: any = g.baseBundle.edl;
    const baseVts: any[] = baseEdl.video_tracks ?? [];
    const selectedByTrack = new Map<number, Set<number>>();
    for (const m of g.members) {
      if (m.kind === "video" && !m.isFx) {
        const set = selectedByTrack.get(m.videoTrackIndex) ?? new Set<number>();
        set.add(m.videoSegmentIndex);
        selectedByTrack.set(m.videoTrackIndex, set);
      }
    }
    for (const [ti, selectedSet] of selectedByTrack.entries()) {
      const segs: any[] = baseVts[ti]?.segments ?? [];
      const membersOnTrack = g.members.filter((m): m is Extract<GroupDragMember, { kind: "video"; isFx: false }> => m.kind === "video" && !m.isFx && m.videoTrackIndex === ti);
      for (const m of membersOnTrack) {
        const others = segs
          .map((s, i) => ({ s, i }))
          .filter(({ i }) => !selectedSet.has(i));
        const prevBound = others
          .filter(({ s }) => Number(s.timeline_end ?? 0) <= m.start + 0.001)
          .reduce((acc, { s }) => Math.max(acc, Number(s.timeline_end ?? 0)), 0);
        const nextBound = others
          .filter(({ s }) => Number(s.timeline_start ?? 0) >= m.end - 0.001)
          .reduce((acc, { s }) => Math.min(acc, Number(s.timeline_start ?? 0)), limit);
        lo = Math.max(lo, prevBound - m.start);
        hi = Math.min(hi, nextBound - m.end);
      }
    }
    const rawDelta = dxSec;
    const snaps = getSnapPoints(g.ids);
    const threshold = 10 / Math.max(10, zoom);
    const snappedStart = snapValue(g.primaryStart + rawDelta, snaps, threshold);
    const snappedEnd = snapValue(g.primaryEnd + rawDelta, snaps, threshold);
    const candidates = [rawDelta];
    if (Math.abs(snappedStart - (g.primaryStart + rawDelta)) > 1e-9) candidates.push(snappedStart - g.primaryStart);
    if (Math.abs(snappedEnd - (g.primaryEnd + rawDelta)) > 1e-9) candidates.push(snappedEnd - g.primaryEnd);
    let delta = candidates.reduce((best, c) => Math.abs(c - rawDelta) < Math.abs(best - rawDelta) ? c : best, rawDelta);
    delta = lo <= hi ? clamp(delta, lo, hi) : 0;
    g.delta = delta;

    let nextBundle = g.baseBundle;
    if (g.hasEdlMembers) {
      const vts: any[] = [...baseVts];
      const overlays: any[] = [...(baseEdl.overlays ?? [])];
      const audioTracks: any[] = [...(baseEdl.audio_tracks ?? [])];
      let vtsChanged = false;
      let overlaysChanged = false;
      let audioChanged = false;
      for (const m of g.members) {
        if (m.kind === "video" && m.isFx) {
          const ov = overlays[m.overlayIndex];
          if (!ov) continue;
          overlays[m.overlayIndex] = { ...ov, start: Math.max(0, m.start + delta), end: Math.max(0, m.start + delta) + Math.max(0.1, m.end - m.start) };
          overlaysChanged = true;
        } else if (m.kind === "video" && !m.isFx) {
          const vt = vts[m.videoTrackIndex];
          const seg = vt?.segments?.[m.videoSegmentIndex];
          if (!vt || !seg) continue;
          const segs = [...vt.segments];
          segs[m.videoSegmentIndex] = { ...seg, timeline_start: Math.max(0, m.start + delta), timeline_end: Math.max(0.1, m.end + delta) };
          vts[m.videoTrackIndex] = { ...vt, segments: segs };
          vtsChanged = true;
        } else if (m.kind === "audio") {
          const at = audioTracks[m.audioIndex];
          if (!at) continue;
          audioTracks[m.audioIndex] = { ...at, timeline_start: Math.max(0, m.start + delta), timeline_end: Math.max(0.1, m.end + delta) };
          audioChanged = true;
        }
      }
      const nextEdl = {
        ...baseEdl,
        video_tracks: vtsChanged ? vts : baseEdl.video_tracks,
        overlays: overlaysChanged ? overlays : baseEdl.overlays,
        audio_tracks: audioChanged ? audioTracks : baseEdl.audio_tracks,
      };
      nextBundle = { ...g.baseBundle, edl: nextEdl };
    }

    let nextPreview = g.basePreview;
    const subtitleMembers = g.members.filter((m): m is Extract<GroupDragMember, { kind: "subtitle" }> => m.kind === "subtitle");
    if (subtitleMembers.length > 0 && g.basePreview) {
      const evs = [...(g.basePreview.subtitle_events ?? [])];
      for (const m of subtitleMembers) {
        const ev = evs[m.subtitleIndex];
        if (!ev) continue;
        evs[m.subtitleIndex] = { ...ev, start: Math.max(0, m.start + delta), end: Math.max(0.2, m.end + delta) };
      }
      nextPreview = { ...g.basePreview, subtitle_events: evs };
    }
    setBundle(nextBundle, { history: false });
    if (nextPreview !== g.basePreview) {
      previewRef.current = nextPreview;
      setPreview(nextPreview);
    }
  };

  const onItemPointerMove = (e: React.PointerEvent) => {
    const drag = dragItemRef.current;
    if (!drag) return;
    if (Math.abs(e.clientX - drag.startX) > 2 || Math.abs(e.clientY - drag.startY) > 2) drag.moved = true;
    const dxSec = (e.clientX - drag.startX) / Math.max(10, zoom);
    if (groupDragRef.current) {
      applyGroupDrag(dxSec);
      return;
    }
    if (drag.kind === "subtitle") {
      setPreview((prev) => {
        if (!prev) return prev;
        const idx = parseInt(drag.id.replace("s-", ""), 10);
        const evs = [...(prev.subtitle_events ?? [])];
        const cur = evs[idx];
        if (!cur) return prev;
        let ns = drag.origStart;
        let ne = drag.origEnd;
        const threshold = 10 / Math.max(10, zoom);
        const pts = getSnapPoints(drag.id);
        const limit = Math.max(timelineDuration, duration, 30);
        if (drag.mode === "move") { const len = drag.origEnd - drag.origStart; ns = clamp(drag.origStart + dxSec, 0, Math.max(0, limit - len)); ns = snapValue(ns, pts, threshold); ne = ns + len; }
        if (drag.mode === "resize-l") { ns = snapValue(clamp(drag.origStart + dxSec, 0, ne - 0.2), pts, threshold); }
        if (drag.mode === "resize-r") { ne = snapValue(clamp(drag.origEnd + dxSec, ns + 0.2, limit), pts, threshold); }
        evs[idx] = { ...cur, start: ns, end: ne };
        return { ...prev, subtitle_events: evs };
      });
    } else if (drag.kind === "video") {
      const it = items.find((x) => x.id === drag.id);
      if (it && String(it.id).startsWith("fx-")) updateOverlayLocal(it, drag.mode, dxSec);
      else if (it) updateVideoSegmentLocal(it, drag.mode, dxSec);
    }
    if (drag.kind === "audio" && drag.id.startsWith("a-extra-")) {
      const it = items.find((x) => x.id === drag.id);
      if (it) updateAudioLocal(it, drag.mode, dxSec);
    }
  };

  const onItemPointerUp = async (e: React.PointerEvent) => {
    const drag = dragItemRef.current;
    if (!drag) return;
    dragItemRef.current = null;
    (e.currentTarget as HTMLElement).releasePointerCapture?.(e.pointerId);
    const group = groupDragRef.current;
    if (group) {
      groupDragRef.current = null;
      dragSnapshotRef.current = null;
      if (!drag.moved) {
        setSelectedItemId(drag.id);
        return;
      }
      if (Math.abs(group.delta) < 1e-4) return;
      const delta = group.delta;
      if (group.hasEdlMembers && bundleRef.current?.edl) {
        pushUndoSnapshot(group.baseBundle);
        if (trackId) {
          try {
            await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl));
          } catch (err) {
            setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL");
            return;
          }
        }
      }
      const subMembers = group.members.filter((m): m is Extract<GroupDragMember, { kind: "subtitle" }> => m.kind === "subtitle");
      if (subMembers.length > 0 && trackId) {
        try {
          const bundleL = await getTrackLyrics(trackId);
          const doc = bundleL.lyrics;
          if (!pendingLyricsRollbackRef.current) pendingLyricsRollbackRef.current = doc;
          const deltaMs = Math.round(delta * 1000);
          const selectedLines = new Set<number>();
          for (const m of subMembers) {
            let idx = doc.lines.findIndex((l: any) => Math.abs(l.start_ms - Math.round(m.start * 1000)) < 80 && Math.abs(l.end_ms - Math.round(m.end * 1000)) < 80);
            if (idx < 0) idx = subtitleEventToLineIndex(m.subtitleIndex, doc, group.basePreview?.subtitle_events ?? []);
            if (idx >= 0 && idx < doc.lines.length) selectedLines.add(idx);
          }
          const nextLines = doc.lines.map((l: any, i: number) => {
            if (!selectedLines.has(i)) return l;
            return {
              ...l,
              start_ms: Math.max(0, l.start_ms + deltaMs),
              end_ms: Math.max(200, l.end_ms + deltaMs),
              words: (l.words || []).map((w: any) => ({
                ...w,
                start_ms: Math.max(0, w.start_ms + deltaMs),
                end_ms: Math.max(0, w.end_ms + deltaMs),
              })),
            };
          });
          await saveTrackLyrics(trackId, { ...doc, lines: nextLines } as any);
          setPendingTimelineNotice("Субтитры перемещены и сохранены. Можно откатить в окне Lyrics.");
        } catch (err) {
          setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить тайминг субтитров");
        }
      }
      setDropNotice(`Перемещено элементов: ${group.members.length}.`);
      onChanged?.();
      refresh();
      return;
    }
    if (!drag.moved) {
      if (drag.kind === "video" || drag.kind === "audio") dragSnapshotRef.current = null;
      return;
    }

    if (drag.kind === "video" && String(drag.id).startsWith("fx-") && trackId && bundleRef.current?.edl) {
      try {
        let nextEdl = bundleRef.current.edl as any;
        // apply ripple on move / resize
        if (rippleDrag && (drag.mode === "move" || drag.mode === "resize-r" || drag.mode === "resize-l")) {
          const item = items.find((x:any)=>x.id===drag.id) as any;
          const idx = Number(item?.payload?.overlayIndex ?? parseInt(String(drag.id).replace('fx-',''),10));
          const overlays = [ ...(((nextEdl.overlays ?? []) as any[])) ];
          const ov = overlays[idx];
          const delta = ov ? (drag.mode === "resize-r" ? (Number(ov.end ?? drag.origEnd) - drag.origEnd) : (Number(ov.start ?? drag.origStart) - drag.origStart)) : 0;
          if (delta !== 0 && ov) {
            const track = String(ov.track || "");
            for (let i=0;i<overlays.length;i++) {
              if (i===idx) continue;
              const o = overlays[i];
              if (String(o?.track || "") !== track) continue;
              if (Number(o?.start ?? 0) >= drag.origStart - 0.001) {
                overlays[i] = { ...o, start: Math.max(0, Number(o.start ?? 0) + delta), end: Math.max(0.1, Number(o.end ?? 0) + delta) };
              }
            }
            nextEdl = { ...nextEdl, overlays };
            const next = { ...bundleRef.current, edl: nextEdl };
            setBundle(next as any); bundleRef.current = next as any;
          }
        }
        await ds.saveEdl(trackId, expandEdlToFit(nextEdl));
        setDropNotice(rippleDrag && drag.mode === "move" ? "Эффект перемещён (ripple)." : "Эффект обновлён на таймлайне.");
        onChanged?.();
      } catch (err) {
        setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить эффект");
      }
      return;
    }


    if (drag.kind === "audio" && String(drag.id).startsWith("a-extra-") && trackId && bundleRef.current?.edl) {
      const snapshot = dragSnapshotRef.current;
      dragSnapshotRef.current = null;
      if (snapshot && bundleRef.current !== snapshot) pushUndoSnapshot(snapshot);
      try {
        let nextEdl = bundleRef.current.edl as any;
        if (rippleDrag && (drag.mode === "move" || drag.mode === "resize-r" || drag.mode === "resize-l")) {
          const idx = parseInt(String(drag.id).replace('a-extra-',''), 10);
          const tracks = [ ...(((nextEdl.audio_tracks ?? []) as any[])) ];
          const at = tracks[idx];
          const delta = at ? (drag.mode === "resize-r" ? (Number(at.timeline_end ?? 0) - drag.origEnd) : (Number(at.timeline_start ?? 0) - drag.origStart)) : 0;
          if (at && Math.abs(delta) > 0.001) {
            for (let i=0;i<tracks.length;i++) {
              if (i===idx) continue;
              if (Number(tracks[i]?.timeline_start ?? 0) >= drag.origStart - 0.001) {
                tracks[i] = { ...tracks[i], timeline_start: Math.max(0, Number(tracks[i].timeline_start ?? 0) + delta), timeline_end: tracks[i].timeline_end == null ? null : Math.max(0.1, Number(tracks[i].timeline_end) + delta) };
              }
            }
            nextEdl = { ...nextEdl, audio_tracks: tracks };
            const next = { ...bundleRef.current, edl: nextEdl } as any;
            setBundle(next, { history: false }); bundleRef.current = next;
          }
        }
        const idx = parseInt(String(drag.id).replace('a-extra-',''), 10);
        const at = (nextEdl.audio_tracks ?? [])[idx] as any;
        if (at) {
          const inSec = Number(at.in ?? 0);
          const outSec = Number(at.out ?? 0);
          if (drag.mode === "move") setDropNotice(`Аудио перемещено: ${Number(at.timeline_start ?? 0).toFixed(2)} с.`);
          else setDropNotice(`Аудио обрезано: in ${inSec.toFixed(2)} с → out ${outSec.toFixed(2)} с (длина ${Math.max(0, outSec - inSec).toFixed(2)} с).`);
        } else {
          setDropNotice("Аудио обновлено.");
        }
        await ds.saveEdl(trackId, expandEdlToFit(nextEdl));
        onChanged?.();
      } catch (err) {
        setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить аудио");
      }
      return;
    }

        if (drag.kind === "subtitle" && trackId) {
      const idx = parseInt(drag.id.replace("s-", ""), 10);
      const ev = (previewRef.current?.subtitle_events ?? [])[idx];
      if (!ev) return;
      try {
        const bundleL = await getTrackLyrics(trackId);
        const doc = bundleL.lyrics;
        if (!pendingLyricsRollbackRef.current) pendingLyricsRollbackRef.current = doc;
        const lineIndex = subtitleEventToLineIndex(idx, doc, previewRef.current?.subtitle_events ?? []);
        const line = lineIndex >= 0 ? doc.lines[lineIndex] : null;
        if (line) {
          const deltaMs = drag.mode === "resize-r"
            ? Math.round((ev.end - drag.origEnd) * 1000)
            : Math.round((ev.start - drag.origStart) * 1000);
          const nextLines = doc.lines.map((l: any, i: number) => {
            if (i !== lineIndex) {
              if (rippleDrag && (drag.mode === "move" || drag.mode === "resize-r" || drag.mode === "resize-l") && deltaMs !== 0 && i > lineIndex) {
                return {
                  ...l,
                  start_ms: Math.max(0, l.start_ms + deltaMs),
                  end_ms: Math.max(200, l.end_ms + deltaMs),
                  words: (l.words || []).map((w: any) => ({ ...w, start_ms: Math.max(0, w.start_ms + deltaMs), end_ms: Math.max(0, w.end_ms + deltaMs) })),
                };
              }
              return l;
            }
            const start_ms = Math.round(ev.start * 1000);
            const end_ms = Math.round(ev.end * 1000);
            const words = (l.words?.length ?? 0) <= 1
              ? (l.text ? [{ index: 0, start_ms, end_ms, text: l.text, confidence: l.confidence ?? 1 }] : [])
              : (l.words ?? []).map((w: any) => {
                  const origSpan = Math.max(1, drag.origEnd - drag.origStart);
                  const relS = (w.start_ms / 1000 - drag.origStart) / origSpan;
                  const relE = (w.end_ms / 1000 - drag.origStart) / origSpan;
                  const ns = Math.round((ev.start + relS * (ev.end - ev.start)) * 1000);
                  const ne = Math.round((ev.start + relE * (ev.end - ev.start)) * 1000);
                  return { ...w, start_ms: Math.max(0, ns), end_ms: Math.max(ns + 50, ne) };
                });
            return { ...l, start_ms, end_ms, words };
          });
          await saveTrackLyrics(trackId, { ...doc, lines: nextLines });
          setPendingTimelineNotice("Тайминг субтитра сохранён. Можно откатить в окне Lyrics.");
          setDropNotice("Тайминг субтитра сохранён.");
          refresh();
          onChanged?.();
        }
      } catch (err) {
        setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить тайминг субтитра");
      }
      return;
    }
if (drag.kind === "video" && trackId && bundleRef.current?.edl) {
      const snapshot = dragSnapshotRef.current;
      dragSnapshotRef.current = null;
      const laneEl = (typeof document !== "undefined" ? document.elementsFromPoint(e.clientX, e.clientY) : [])
        .map((el) => (el as HTMLElement).closest?.("[data-track-id]") as HTMLElement | null)
        .find((el): el is HTMLElement => Boolean(el && el.dataset.trackId));
      const targetTrackId = laneEl?.dataset.trackId;
      const current = bundleRef.current;
      const it = items.find((x) => x.id === drag.id);

      // Cross-track move (free between any video tracks).
      if (it && targetTrackId && targetTrackId !== it.trackId && targetTrackId.startsWith("vtrack-")) {
        const srcTi = it.videoTrackIndex ?? 0;
        const segIdx = it.videoSegmentIndex ?? -1;
        const dstMatch = targetTrackId.match(/^vtrack-(\d+)$/);
        const dstTi = dstMatch ? parseInt(dstMatch[1], 10) : -1;
        const srcTrack = current.edl.video_tracks[srcTi];
        const dstTrack = current.edl.video_tracks[dstTi];
        const seg = srcTrack?.segments?.[segIdx];
        if (dstTi >= 0 && srcTrack && dstTrack && seg && srcTi !== dstTi) {
          const overlaps = dstTrack.segments.some((ss) => seg.timeline_start < ss.timeline_end - 1e-6 && seg.timeline_end > ss.timeline_start + 1e-6);
          if (overlaps) {
            setDropNotice("Нельзя перенести: сегмент пересекается с сегментом на целевой дорожке.");
            if (snapshot) { setBundle(snapshot, { history: false }); bundleRef.current = snapshot; }
            return;
          }
          const nextTracks = [...current.edl.video_tracks];
          nextTracks[srcTi] = { ...srcTrack, segments: srcTrack.segments.filter((_, i) => i !== segIdx) };
          nextTracks[dstTi] = { ...dstTrack, segments: [...dstTrack.segments, seg].sort((a, b) => a.timeline_start - b.timeline_start) };
          const next = { ...current, edl: { ...current.edl, video_tracks: nextTracks } };
          // restore pre-drag snapshot as "prev" for undo, then apply final
          if (snapshot) { bundleRef.current = snapshot; }
          setBundle(next);
          try {
            await ds.saveEdl(trackId, expandEdlToFit(next.edl));
            setDropNotice("Сегмент перенесён на другую дорожку.");
            onChanged?.();
            refresh();
          } catch (err) {
            setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL");
          }
          return;
        }
      }

      if (snapshot && bundleRef.current !== snapshot) pushUndoSnapshot(snapshot);
      try {
        if (rippleDrag && (drag.mode === "move" || drag.mode === "resize-r" || drag.mode === "resize-l") && it && it.videoTrackIndex != null && it.videoSegmentIndex != null && bundleRef.current?.edl) {
          const cur = bundleRef.current as any;
          const ti = it.videoTrackIndex;
          const segIndex = it.videoSegmentIndex;
          const vt = cur.edl.video_tracks?.[ti];
          const seg: any = vt?.segments?.[segIndex];
          const delta = seg
            ? (drag.mode === "resize-r"
              ? (Number(seg.timeline_end) - drag.origEnd)
              : (Number(seg.timeline_start) - drag.origStart))
            : 0;
          if (vt && seg && Math.abs(delta) > 0.001) {
            const segs = vt.segments.map((s:any, i:number) => i <= segIndex ? s : ({ ...s, timeline_start: Math.max(0, Number(s.timeline_start) + delta), timeline_end: Math.max(0.1, Number(s.timeline_end) + delta) }));
            const nextTracks = [...cur.edl.video_tracks];
            nextTracks[ti] = { ...vt, segments: segs };
            const nextB = { ...cur, edl: { ...cur.edl, video_tracks: nextTracks } as any };
            setBundle(nextB as any, { history: false }); bundleRef.current = nextB as any;
          }
        }
        const curB: any = bundleRef.current;
        const edl = expandEdlToFit(curB.edl);
        if (edl !== curB.edl) {
          const next = { ...curB, edl };
          setBundle(next, { history: false }); bundleRef.current = next;
        }
        await ds.saveEdl(trackId, edl);
        setDropNotice(rippleDrag && drag.mode === "move" ? "Видео-сегмент перемещён (ripple)." : "Видео-сегмент обновлён в EDL.");
        onChanged?.();
      } catch (err) {
        setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL");
      }
    }
  };

  const getAudioVolume = (item: TimelineItem): number => {
    if (item.id === "a-main") return Number((bundleRef.current?.edl?.audio as any)?.volume ?? 1);
    if (item.id.startsWith("a-extra-")) {
      const idx = parseInt(item.id.replace("a-extra-", ""), 10);
      return Number((bundleRef.current?.edl?.audio_tracks ?? [])[idx]?.volume ?? 1);
    }
    return 1;
  };

  const setAudioVolumeLocal = (item: TimelineItem, volume: number) => {
    setBundle((prev) => {
      if (!prev) return prev;
      if (item.id === "a-main") {
        const next = { ...prev, edl: { ...prev.edl, audio: { ...prev.edl.audio, volume } as any } };
        bundleRef.current = next; return next;
      }
      if (item.id.startsWith("a-extra-")) {
        const idx = parseInt(item.id.replace("a-extra-", ""), 10);
        const arr = [...(prev.edl.audio_tracks ?? [])];
        if (!arr[idx]) return prev;
        arr[idx] = { ...arr[idx], volume } as any;
        const next = { ...prev, edl: { ...prev.edl, audio_tracks: arr } };
        bundleRef.current = next; return next;
      }
      return prev;
    });
  };

  const onVolumePointerDown = (e: React.PointerEvent, item: TimelineItem) => {
    e.stopPropagation();
    e.preventDefault();
    setSelectedItemId(item.id);
    volSnapshotRef.current = bundleRef.current;
    volDragRef.current = { itemId: item.id, startY: e.clientY, origDb: gainToDb(getAudioVolume(item)) };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };
  const onVolumePointerMove = (e: React.PointerEvent) => {
    const drag = volDragRef.current;
    if (!drag) return;
    const dy = drag.startY - e.clientY; // up = louder
    const nextDb = clamp(drag.origDb + dy / 2, -60, 12);
    const item = items.find((it) => it.id === drag.itemId);
    if (item) setAudioVolumeLocal(item, dbToGain(nextDb));
  };
  const onVolumePointerUp = async (e: React.PointerEvent) => {
    const drag = volDragRef.current;
    if (!drag) return;
    volDragRef.current = null;
    const snapshot = volSnapshotRef.current;
    volSnapshotRef.current = null;
    (e.currentTarget as HTMLElement).releasePointerCapture?.(e.pointerId);
    if (snapshot && bundleRef.current !== snapshot) pushUndoSnapshot(snapshot);
    if (trackId && bundleRef.current?.edl) {
      try { await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl)); onChanged?.(); } catch { /* keep local */ }
    }
  };

  const setAudioFadeLocal = (item: TimelineItem, kind: 'in'|'out', value: number) => {
    const v = clamp(value, 0, 30);
    setBundle((prev) => {
      if (!prev) return prev;
      if (item.id === 'a-primary') {
        const key = kind === 'in' ? 'fade_in' : 'fade_out';
        const next = { ...prev, edl: { ...prev.edl, audio: { ...prev.edl.audio, [key]: v } as any } as any };
        bundleRef.current = next as any; return next as any;
      }
      if (item.id.startsWith('a-extra-')) {
        const idx = Number(item.id.replace('a-extra-',''));
        const tracks = [ ...((((prev.edl as any).audio_tracks ?? []) as any[])) ];
        if (!tracks[idx]) return prev;
        const key = kind === 'in' ? 'fade_in' : 'fade_out';
        tracks[idx] = { ...tracks[idx], [key]: v };
        const next = { ...prev, edl: { ...(prev.edl as any), audio_tracks: tracks } as any };
        bundleRef.current = next as any; return next as any;
      }
      return prev;
    });
  };

  const onFadePointerDown = (e: React.PointerEvent, item: TimelineItem, kind: 'in'|'out') => {
    e.stopPropagation(); e.preventDefault();
    setSelectedItemId(item.id);
    volSnapshotRef.current = bundleRef.current;
    const fadeIn = item.id === 'a-primary'
      ? Number((bundle?.edl?.audio as any)?.fade_in ?? 0)
      : Number((bundle?.edl?.audio_tracks ?? [])[parseInt(item.id.replace('a-extra-',''),10)]?.fade_in ?? (item.payload as any)?.fadeIn ?? 0);
    const fadeOut = item.id === 'a-primary'
      ? Number((bundle?.edl?.audio as any)?.fade_out ?? 0)
      : Number((bundle?.edl?.audio_tracks ?? [])[parseInt(item.id.replace('a-extra-',''),10)]?.fade_out ?? (item.payload as any)?.fadeOut ?? 0);
    fadeDragRef.current = { itemId: item.id, kind, startX: e.clientX, orig: kind === 'in' ? fadeIn : fadeOut, dur: Math.max(0.1, item.end - item.start) };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };
  const onFadePointerMove = (e: React.PointerEvent) => {
    const drag = fadeDragRef.current;
    if (!drag) return;
    const item = items.find((it) => it.id === drag.itemId);
    if (!item) return;
    const pxPerSec = (e.currentTarget as HTMLElement).parentElement ? ((e.currentTarget as HTMLElement).parentElement!.getBoundingClientRect().width / Math.max(0.1, drag.dur)) : 40;
    const dxSec = (e.clientX - drag.startX) / Math.max(10, pxPerSec);
    const next = drag.kind === 'in' ? (drag.orig + dxSec) : (drag.orig - dxSec);
    setAudioFadeLocal(item, drag.kind, next);
  };
  const onFadePointerUp = async (e: React.PointerEvent) => {
    const drag = fadeDragRef.current;
    if (!drag) return;
    fadeDragRef.current = null;
    const snapshot = volSnapshotRef.current;
    volSnapshotRef.current = null;
    (e.currentTarget as HTMLElement).releasePointerCapture?.(e.pointerId);
    if (snapshot && bundleRef.current !== snapshot) pushUndoSnapshot(snapshot);
    if (trackId && bundleRef.current?.edl) {
      try { await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl)); onChanged?.(); } catch { /* keep local */ }
    }
  };

  const splitSelectedItem = async () => {
    if (!selectedItem || !bundle?.edl || !trackId) return;
    const ph = playheadRef.current;
    if (selectedItem.kind === "video" && !String(selectedItem.id).startsWith("fx-")) {
      const ti = selectedItem.videoTrackIndex ?? 0;
      const segIndex = selectedItem.videoSegmentIndex ?? -1;
      const vt = bundle.edl.video_tracks?.[ti];
      const seg = vt?.segments?.[segIndex];
      if (!vt || !seg) return;
      if (ph <= seg.timeline_start + 0.05 || ph >= seg.timeline_end - 0.05) { setDropNotice("Поставьте playhead внутри клипа для разреза."); return; }
      const speed = seg.speed || 1;
      const splitIn = Number((seg as any).in ?? 0) + (ph - seg.timeline_start) * speed;
      if (splitIn <= Number((seg as any).in ?? 0) + 0.05 || splitIn >= Number((seg as any).out ?? 0) - 0.05) { setDropNotice("Слишком близко к краю клипа."); return; }
      const left = { ...seg, out: splitIn, timeline_end: ph };
      const right = { ...seg, in: splitIn, timeline_start: ph };
      const nextTracks = [...bundle.edl.video_tracks];
      const segs = [...vt.segments];
      segs.splice(segIndex, 1, left as any, right as any);
      nextTracks[ti] = { ...vt, segments: segs };
      const next = { ...bundle, edl: { ...bundle.edl, video_tracks: nextTracks } as any };
      setBundle(next); bundleRef.current = next;
      try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Клип разрезан."); onChanged?.(); refresh(); } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
      return;
    }
    if (selectedItem.kind === "video" && String(selectedItem.id).startsWith("fx-")) {
      const overlays = [ ...((((bundle.edl as any).overlays ?? []) as any[])) ];
      const idx = Number((selectedItem.payload as any)?.overlayIndex ?? parseInt(String(selectedItem.id).replace('fx-',''),10));
      const ov = overlays[idx];
      if (!ov) return;
      const start = Number(ov.start ?? 0); const end = Number(ov.end ?? start);
      if (ph <= start + 0.05 || ph >= end - 0.05) { setDropNotice("Поставьте playhead внутри эффекта для разреза."); return; }
      const left = { ...ov, start, end: ph };
      const right = { ...ov, start: ph, end };
      overlays.splice(idx, 1, left, right);
      const next = { ...bundle, edl: { ...(bundle.edl as any), overlays } as any };
      setBundle(next); bundleRef.current = next;
      try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Эффект разрезан."); onChanged?.(); refresh(); } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
      return;
    }
    if (selectedItem.kind === "audio" && String(selectedItem.id).startsWith("a-extra-")) {
      const idx = Number(String(selectedItem.id).replace("a-extra-", ""));
      const at = (bundle.edl.audio_tracks ?? [])[idx] as any;
      if (!at) return;
      const tStart = Number(at.timeline_start ?? 0);
      const tEnd = Number(at.timeline_end ?? (tStart + (at.out - at.in)));
      if (ph <= tStart + 0.05 || ph >= tEnd - 0.05) { setDropNotice("Поставьте playhead внутри аудио для разреза."); return; }
      const splitIn = Number(at.in) + (ph - tStart);
      if (splitIn <= Number(at.in) + 0.05 || splitIn >= Number(at.out) - 0.05) { setDropNotice("Слишком близко к краю аудио."); return; }
      const left = { ...at, out: splitIn, timeline_end: ph };
      const right = { ...at, in: splitIn, timeline_start: ph };
      const tracks = [...(bundle.edl.audio_tracks ?? [])];
      tracks.splice(idx, 1, left, right);
      const next = { ...bundle, edl: { ...bundle.edl, audio_tracks: tracks } as any };
      setBundle(next); bundleRef.current = next;
      try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Аудио разрезано."); onChanged?.(); refresh(); } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
      return;
    }
    if (selectedItem.kind === "subtitle") {
      const ev = (previewRef.current?.subtitle_events ?? [])[selectedItem.subtitleIndex ?? -1];
      if (!ev) return;
      if (ph <= ev.start + 0.05 || ph >= ev.end - 0.05) { setDropNotice("Поставьте playhead внутри субтитра для разреза."); return; }
      try {
        const bundleL = await getTrackLyrics(trackId);
        const doc = bundleL.lyrics;
        const lineIndex = subtitleEventToLineIndex(selectedItem.subtitleIndex ?? -1, doc);
        const line = doc.lines[lineIndex];
        if (!line) return;
        const midMs = Math.round(ph * 1000);
        const words = [...(line.words ?? [])].sort((a,b)=>a.start_ms-b.start_ms);
        let leftWords = words.filter((w) => w.end_ms <= midMs);
        let rightWords = words.filter((w) => w.start_ms >= midMs);
        const midWord = words.find((w) => w.start_ms < midMs && w.end_ms > midMs);
        if (midWord) { leftWords = [...leftWords, { ...midWord, end_ms: midMs }]; rightWords = [{ ...midWord, start_ms: midMs }, ...rightWords]; }
        const ratio = Math.min(0.9, Math.max(0.1, (midMs - line.start_ms) / Math.max(1, line.end_ms - line.start_ms)));
        const splitChar = Math.min(line.text.length - 1, Math.max(1, Math.round(line.text.length * ratio)));
        const splitAtSpace = line.text.lastIndexOf(" ", splitChar);
        const cut = splitAtSpace > 0 ? splitAtSpace : splitChar;
        const leftText = (leftWords.length ? leftWords.map(w=>w.text).join(" ") : line.text.slice(0, cut)).trim();
        const rightText = (rightWords.length ? rightWords.map(w=>w.text).join(" ") : line.text.slice(cut)).trim();
        if (!leftText || !rightText) { setDropNotice("Не удалось разделить текст субтитра."); return; }
        const left = { ...line, end_ms: midMs, text: leftText, raw_text: leftText, words: leftWords.map((w,i)=>({ ...w, index:i })) };
        const right = { ...line, start_ms: midMs, text: rightText, raw_text: rightText, words: rightWords.map((w,i)=>({ ...w, index:i })) };
        const nextLines = [...doc.lines];
        nextLines.splice(lineIndex, 1, left as any, right as any);
        await saveTrackLyrics(trackId, { ...doc, lines: nextLines.map((l:any,i:number)=>({ ...l, index:i })) } as any);
        setDropNotice("Субтитр разрезан.");
        onChanged?.(); refresh();
      } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось разрезать субтитр"); }
      return;
    }
    setDropNotice("Разрез поддерживается для видео/аудио/FX/субтитров.");
  };

  const copySelectedItem = () => {
    const targets = selectedItemsRef.current;
    if (targets.length === 0 || !bundleRef.current?.edl) return;
    const edl: any = bundleRef.current.edl;
    const origin = Math.min(...targets.map((t) => t.start));
    const payloads: Array<{ kind: "video" | "fx" | "audio" | "subtitle"; item: any; trackIndex?: number; offset: number }> = [];
    for (const it of targets) {
      const offset = it.start - origin;
      if (it.kind === "video" && !String(it.id).startsWith("fx-") && it.videoTrackIndex != null && it.videoSegmentIndex != null) {
        const seg = edl.video_tracks?.[it.videoTrackIndex]?.segments?.[it.videoSegmentIndex];
        if (seg) payloads.push({ kind: "video", trackIndex: it.videoTrackIndex, item: JSON.parse(JSON.stringify(seg)), offset });
      } else if (String(it.id).startsWith("fx-")) {
        const idx = Number((it.payload as any)?.overlayIndex ?? parseInt(String(it.id).replace("fx-", ""), 10));
        const ov = (edl.overlays ?? [])[idx];
        if (ov) payloads.push({ kind: "fx", item: JSON.parse(JSON.stringify(ov)), offset });
      } else if (it.kind === "audio" && String(it.id).startsWith("a-extra-")) {
        const idx = Number(String(it.id).replace("a-extra-", ""));
        const at = (edl.audio_tracks ?? [])[idx];
        if (at) payloads.push({ kind: "audio", item: JSON.parse(JSON.stringify(at)), offset });
      } else if (it.kind === "subtitle" && it.subtitleIndex != null) {
        const ev = (previewRef.current?.subtitle_events ?? [])[it.subtitleIndex];
        if (ev) payloads.push({ kind: "subtitle", item: JSON.parse(JSON.stringify(ev)), offset });
      }
    }
    if (payloads.length === 0) return;
    clipClipboardRef.current = { items: payloads };
    setDropNotice(payloads.length > 1 ? `Скопировано элементов: ${payloads.length}.` : "Скопировано.");
  };

  const pasteClipboardItem = async () => {
    const clip = clipClipboardRef.current;
    if (!clip || !bundleRef.current?.edl || !trackId) return;
    const payloads: Array<{ kind: string; item: any; trackIndex?: number; offset?: number }> = Array.isArray(clip.items)
      ? clip.items
      : [{ kind: clip.kind, item: clip.item, trackIndex: clip.trackIndex, offset: 0 }];
    if (payloads.length === 0) return;
    const baseBundle = bundleRef.current as any;
    const edl: any = baseBundle.edl;
    const ph = playheadRef.current;
    const vts: any[] = [...(edl.video_tracks ?? [])];
    const overlays: any[] = [...(edl.overlays ?? [])];
    const audioTracks: any[] = [...(edl.audio_tracks ?? [])];
    let edlChanged = false;
    const newSubtitleEvents: Array<{ start: number; end: number; text: string }> = [];
    for (const payload of payloads) {
      const at = Math.max(0, ph + Number(payload.offset ?? 0));
      if (payload.kind === "video") {
        const ti = Math.min(payload.trackIndex ?? 0, Math.max(0, vts.length - 1));
        const vt = vts[ti];
        if (!vt) continue;
        const seg = { ...payload.item };
        const dur = Math.max(0.1, Number(seg.timeline_end) - Number(seg.timeline_start));
        seg.timeline_start = at;
        seg.timeline_end = at + dur;
        vts[ti] = { ...vt, segments: [...(vt.segments ?? []), seg].sort((a: any, b: any) => a.timeline_start - b.timeline_start) };
        edlChanged = true;
      } else if (payload.kind === "fx") {
        const ov = { ...payload.item };
        const dur = Math.max(0.1, Number(ov.end ?? 1) - Number(ov.start ?? 0));
        ov.start = at;
        ov.end = at + dur;
        overlays.push(ov);
        edlChanged = true;
      } else if (payload.kind === "audio") {
        const atData = { ...payload.item };
        const dur = Math.max(0.1, Number(atData.out) - Number(atData.in));
        atData.timeline_start = at;
        atData.timeline_end = at + dur;
        audioTracks.push(atData);
        edlChanged = true;
      } else if (payload.kind === "subtitle") {
        const base = payload.item;
        const dur = Math.max(0.2, Number(base.end) - Number(base.start));
        newSubtitleEvents.push({ start: at, end: at + dur, text: String(base.text || "") });
      }
    }
    if (edlChanged) {
      const nextEdl = { ...edl, video_tracks: vts, overlays, audio_tracks: audioTracks };
      const next = { ...baseBundle, edl: nextEdl };
      setBundle(next as any, { history: true });
      bundleRef.current = next as any;
      await ds.saveEdl(trackId, expandEdlToFit(nextEdl));
    }
    if (newSubtitleEvents.length > 0) {
      setPreview((prev) => {
        const cur = prev ?? { edl: baseBundle.edl as any, subtitle_events: [], proxy_urls: {}, audio_url: audioUrl };
        return { ...cur, subtitle_events: [...(cur.subtitle_events ?? []), ...newSubtitleEvents].sort((a, b) => a.start - b.start) };
      });
      try {
        const b = await getTrackLyrics(trackId);
        const doc = b.lyrics as any;
        let nextIndex = (doc.lines[doc.lines.length - 1]?.index ?? 0) + 1;
        const newLines = newSubtitleEvents.map((ev) => ({
          index: nextIndex++,
          text: ev.text,
          raw_text: ev.text,
          start_ms: Math.round(ev.start * 1000),
          end_ms: Math.round(ev.end * 1000),
          words: [],
          confidence: null,
          flags: [],
        }));
        const lines = [...doc.lines, ...newLines].sort((a: any, b: any) => a.start_ms - b.start_ms).map((l: any, i: number) => ({ ...l, index: i }));
        await saveTrackLyrics(trackId, { ...doc, lines } as any);
      } catch { /* keep preview events even if lyrics unavailable */ }
    }
    setDropNotice(payloads.length > 1 ? `Вставлено элементов: ${payloads.length}.` : "Вставлено.");
    onChanged?.();
    refresh();
  };

  const copyPasteRef = useRef({ copy: () => {}, paste: async () => {} });
  copyPasteRef.current = { copy: copySelectedItem, paste: pasteClipboardItem };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || (e.target as HTMLElement | null)?.isContentEditable) return;
      const key = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && key === "c") { e.preventDefault(); copyPasteRef.current.copy(); }
      if ((e.ctrlKey || e.metaKey) && key === "v") { e.preventDefault(); void copyPasteRef.current.paste(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const duplicateSelectedItem = async () => {
    if (!selectedItem || !bundle?.edl || !trackId) return;
    if (selectedItem.kind === "video" && String(selectedItem.id).startsWith("fx-")) {
      const overlays = [ ...((((bundle.edl as any).overlays ?? []) as any[])) ];
      const idx = Number((selectedItem.payload as any)?.overlayIndex ?? parseInt(String(selectedItem.id).replace('fx-',''),10));
      const ov = overlays[idx];
      if (!ov) return;
      const dur = Math.max(0.2, Number(ov.end ?? 1) - Number(ov.start ?? 0));
      const start = Number(ov.end ?? 0);
      const copy = { ...ov, start, end: start + dur };
      const shifted = overlays.map((o:any, i:number) => i <= idx ? o : ({ ...o, start: Number(o.start ?? 0) + dur, end: Number(o.end ?? 0) + dur }));
      shifted.splice(idx + 1, 0, copy);
      const next = { ...bundle, edl: { ...(bundle.edl as any), overlays: shifted } as any };
      setBundle(next); bundleRef.current = next;
      try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Эффект дублирован."); onChanged?.(); refresh(); } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
      return;
    }
    if (selectedItem.kind === "video") {
      const ti = selectedItem.videoTrackIndex ?? 0;
      const segIndex = selectedItem.videoSegmentIndex ?? -1;
      const vt = bundle.edl.video_tracks?.[ti];
      const seg = vt?.segments?.[segIndex];
      if (!vt || !seg) return;
      const dur = Math.max(0.2, seg.timeline_end - seg.timeline_start);
      const copy = { ...seg, timeline_start: seg.timeline_end, timeline_end: seg.timeline_end + dur };
      const nextTracks = [...bundle.edl.video_tracks];
      const segs = vt.segments.map((s:any, i:number) => i <= segIndex ? s : ({ ...s, timeline_start: s.timeline_start + dur, timeline_end: s.timeline_end + dur }));
      segs.splice(segIndex + 1, 0, copy as any);
      nextTracks[ti] = { ...vt, segments: segs };
      const next = { ...bundle, edl: { ...bundle.edl, video_tracks: nextTracks } as any };
      setBundle(next); bundleRef.current = next;
      try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Клип дублирован (хвост сдвинут)."); onChanged?.(); refresh(); } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
      return;
    }
    if (selectedItem.kind === "audio" && String(selectedItem.id).startsWith("a-extra-")) {
      const idx = Number(String(selectedItem.id).replace("a-extra-", ""));
      const tracks = [...(bundle.edl.audio_tracks ?? [])];
      const at: any = tracks[idx];
      if (!at) return;
      const tStart = Number(at.timeline_start ?? 0);
      const tEnd = Number(at.timeline_end ?? (tStart + (Number(at.out) - Number(at.in))));
      const dur = Math.max(0.2, tEnd - tStart);
      const copy = { ...at, timeline_start: tEnd, timeline_end: tEnd + dur };
      const shifted = tracks.map((t:any, i:number) => i <= idx ? t : ({ ...t, timeline_start: Number(t.timeline_start ?? 0) + dur, timeline_end: t.timeline_end == null ? null : Number(t.timeline_end) + dur }));
      shifted.splice(idx + 1, 0, copy);
      const next = { ...bundle, edl: { ...bundle.edl, audio_tracks: shifted } as any };
      setBundle(next); bundleRef.current = next;
      try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Аудио дублировано (хвост сдвинут)."); onChanged?.(); refresh(); } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
      return;
    }
    if (selectedItem.kind === "subtitle") {
      const ev = (previewRef.current?.subtitle_events ?? [])[selectedItem.subtitleIndex ?? -1];
      if (!ev || !trackId) return;
      try {
        const bundleL = await getTrackLyrics(trackId);
        const doc = bundleL.lyrics;
        const lineIdx = subtitleEventToLineIndex(selectedItem.subtitleIndex ?? -1, doc);
        const line = doc.lines[lineIdx];
        if (!line) return;
        const dur = Math.max(200, line.end_ms - line.start_ms);
        const copy = { ...line, start_ms: line.end_ms, end_ms: line.end_ms + dur, words: [] as any[] };
        const nextLines = doc.lines.map((l:any, i:number) => {
          if (i <= lineIdx) return l;
          return { ...l, start_ms: l.start_ms + dur, end_ms: l.end_ms + dur, words: (l.words || []).map((w:any)=>({ ...w, start_ms: w.start_ms + dur, end_ms: w.end_ms + dur })) };
        });
        nextLines.splice(lineIdx + 1, 0, copy as any);
        await saveTrackLyrics(trackId, { ...doc, lines: nextLines.map((l:any,i:number)=>({ ...l, index:i })) } as any);
        setDropNotice("Субтитр дублирован (последующие сдвинуты)."); onChanged?.(); refresh();
      } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось дублировать субтитр"); }
      return;
    }
    setDropNotice("Дублирование пока не поддерживается для этого элемента.");
  };

  const deleteSelectedItem = async () => {
    if (!selectedItem) return;
    if (selectedItem.kind === "audio" && String(selectedItem.id).startsWith("a-extra-") && bundle?.edl && trackId) {
      const idx = Number(String(selectedItem.id).replace("a-extra-", ""));
      const tracks = [...(bundle.edl.audio_tracks ?? [])];
      if (idx < 0 || idx >= tracks.length) return;
      const removed: any = tracks[idx];
      const dur = Math.max(0, Number(removed.timeline_end ?? (Number(removed.timeline_start ?? 0) + (Number(removed.out) - Number(removed.in)))) - Number(removed.timeline_start ?? 0));
      tracks.splice(idx, 1);
      const shifted = tracks.map((t:any, i:number) => i < idx ? t : ({ ...t, timeline_start: Math.max(0, Number(t.timeline_start ?? 0) - dur), timeline_end: t.timeline_end == null ? null : Math.max(0, Number(t.timeline_end) - dur) }));
      const next = { ...bundle, edl: { ...bundle.edl, audio_tracks: shifted } as any };
      setBundle(next); bundleRef.current = next;
      setSelectedItemId(null);
      try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Аудио удалено (ripple)."); onChanged?.(); refresh(); } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
      return;
    }
    if (selectedItem.kind === "video" && String(selectedItem.id).startsWith("fx-") && bundle?.edl && trackId) {
      const overlays = [ ...((((bundle.edl as any).overlays ?? []) as any[])) ];
      const idx = Number((selectedItem.payload as any)?.overlayIndex ?? parseInt(String(selectedItem.id).replace('fx-',''),10));
      if (idx < 0 || idx >= overlays.length) return;
      const removed: any = overlays[idx];
      const dur = Math.max(0, Number(removed.end ?? 0) - Number(removed.start ?? 0));
      overlays.splice(idx, 1);
      const shifted = overlays.map((o:any, i:number) => i < idx ? o : ({ ...o, start: Math.max(0, Number(o.start ?? 0) - dur), end: Math.max(0.1, Number(o.end ?? 0) - dur) }));
      const next = { ...bundle, edl: { ...(bundle.edl as any), overlays: shifted } as any };
      setBundle(next); bundleRef.current = next;
      setSelectedItemId(null);
      try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Эффект удалён (ripple)."); onChanged?.(); refresh(); } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
      return;
    }
    if (selectedItem.kind === "video" && bundle?.edl && trackId) {
      const ti = selectedItem.videoTrackIndex ?? 0;
      const segIndex = selectedItem.videoSegmentIndex ?? -1;
      const vt = bundle.edl.video_tracks?.[ti];
      if (!vt || segIndex < 0 || !vt.segments[segIndex]) return;
      const removed: any = vt.segments[segIndex];
      const dur = Math.max(0, Number(removed.timeline_end) - Number(removed.timeline_start));
      const nextTracks = [...bundle.edl.video_tracks];
      const segs = vt.segments.filter((_:any, i:number) => i !== segIndex).map((seg:any, i:number) => i < segIndex ? seg : ({ ...seg, timeline_start: Math.max(0, Number(seg.timeline_start) - dur), timeline_end: Math.max(0, Number(seg.timeline_end) - dur) }));
      nextTracks[ti] = { ...vt, segments: segs };
      const next = { ...bundle, edl: { ...bundle.edl, video_tracks: nextTracks } as any };
      setBundle(next); bundleRef.current = next;
      setSelectedItemId(null);
      try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Видео-сегмент удалён (ripple)."); onChanged?.(); refresh(); } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
      return;
    }
    if (selectedItem.kind === "subtitle") {
      const idx = selectedItem.subtitleIndex;
      if (idx == null) return;
      const ev = (previewRef.current?.subtitle_events ?? [])[idx];
      setPreview((prev) => {
        if (!prev) return prev;
        const evs = [...(prev.subtitle_events ?? [])];
        evs.splice(idx, 1);
        return { ...prev, subtitle_events: evs };
      });
      setSelectedItemId(null);
      if (trackId && ev) {
        try {
          const bundleL = await getTrackLyrics(trackId);
          const doc = bundleL.lyrics;
          const targetStart = Math.round(ev.start * 1000);
          const targetEnd = Math.round(ev.end * 1000);
          const dur = Math.max(0, targetEnd - targetStart);
          let removeIdx = subtitleEventToLineIndex(idx, doc);
          if (removeIdx < 0) removeIdx = doc.lines.findIndex((l: any) => Math.abs(l.start_ms - targetStart) < 300 && Math.abs(l.end_ms - targetEnd) < 300);
          const nextLines = doc.lines
            .filter((_: any, i: number) => i !== removeIdx)
            .map((l: any, i: number) => {
              if (i < removeIdx) return l;
              return {
                ...l,
                start_ms: Math.max(0, l.start_ms - dur),
                end_ms: Math.max(200, l.end_ms - dur),
                words: (l.words || []).map((w: any) => ({
                  ...w,
                  start_ms: Math.max(0, w.start_ms - dur),
                  end_ms: Math.max(0, w.end_ms - dur),
                })),
              };
            })
            .map((l: any, i: number) => ({ ...l, index: i }));
          await saveTrackLyrics(trackId, { ...doc, lines: nextLines } as any);
          setDropNotice("Субтитр удалён (ripple).");
          onChanged?.();
          refresh();
        } catch (err) {
          setDropNotice(err instanceof Error ? err.message : "Не удалось удалить субтитр");
        }
      }
      return;
    }
    setDropNotice("Этот элемент нельзя удалить (пока).");
  };

  const duplicateSelectedItems = async () => {
    const targets = selectedItemsRef.current;
    if (targets.length === 0) return;
    if (targets.length === 1) {
      if (selectedItemId !== targets[0].id) setSelectedItemId(targets[0].id);
      await duplicateSelectedItem();
      return;
    }
    const base = bundleRef.current;
    if (!base?.edl || !trackId) return;
    const edl: any = base.edl;
    const groupStart = Math.min(...targets.map((t) => t.start));
    const groupEnd = Math.max(...targets.map((t) => t.end));
    const span = Math.max(0.1, groupEnd - groupStart);
    const vts: any[] = (edl.video_tracks ?? []).map((vt: any) => ({ ...vt, segments: [...(vt.segments ?? [])] }));
    const overlays: any[] = [...(edl.overlays ?? [])];
    const audioTracks: any[] = [...(edl.audio_tracks ?? [])];
    let edlChanged = false;

    const videoTargets = targets.filter((t): t is TimelineItem & { videoTrackIndex: number; videoSegmentIndex: number } =>
      t.kind === "video" && !String(t.id).startsWith("fx-") && t.videoTrackIndex != null && t.videoSegmentIndex != null
    );
    const videoByTrack = new Map<number, Array<{ target: TimelineItem; segIndex: number }>>();
    for (const t of videoTargets) {
      const list = videoByTrack.get(t.videoTrackIndex) ?? [];
      list.push({ target: t, segIndex: t.videoSegmentIndex });
      videoByTrack.set(t.videoTrackIndex, list);
    }
    for (const [ti, list] of videoByTrack.entries()) {
      const vt = vts[ti];
      if (!vt) continue;
      const selectedIdx = new Set(list.map((x) => x.segIndex));
      const shifted = (vt.segments ?? []).map((seg: any, idx: number) => {
        if (selectedIdx.has(idx)) return seg;
        if (Number(seg.timeline_start ?? 0) >= groupEnd - 0.001) {
          return { ...seg, timeline_start: Number(seg.timeline_start) + span, timeline_end: Number(seg.timeline_end) + span };
        }
        return seg;
      });
      const copies = list.flatMap(({ target, segIndex }) => {
        const seg = vt.segments?.[segIndex];
        if (!seg) return [];
        const copy = JSON.parse(JSON.stringify(seg));
        const dur = Math.max(0.1, Number(seg.timeline_end) - Number(seg.timeline_start));
        const newStart = groupEnd + (target.start - groupStart);
        copy.timeline_start = newStart;
        copy.timeline_end = newStart + dur;
        return [copy];
      });
      vts[ti] = { ...vt, segments: [...shifted, ...copies].sort((a: any, b: any) => a.timeline_start - b.timeline_start) };
      edlChanged = true;
    }

    const fxTargets = targets
      .filter((t) => t.kind === "video" && String(t.id).startsWith("fx-"))
      .map((t) => ({
        target: t,
        idx: Number((t.payload as any)?.overlayIndex ?? parseInt(String(t.id).replace("fx-", ""), 10)),
      }))
      .filter((x) => Number.isFinite(x.idx));
    if (fxTargets.length > 0) {
      const selectedIdx = new Set(fxTargets.map((x) => x.idx));
      const shifted = overlays.map((ov, i) => {
        if (selectedIdx.has(i)) return ov;
        if (Number(ov.start ?? 0) >= groupEnd - 0.001) {
          return { ...ov, start: Number(ov.start ?? 0) + span, end: Number(ov.end ?? 0) + span };
        }
        return ov;
      });
      const copies = fxTargets.flatMap(({ target, idx }) => {
        const ov = overlays[idx];
        if (!ov) return [];
        const copy = JSON.parse(JSON.stringify(ov));
        const dur = Math.max(0.1, Number(ov.end ?? 1) - Number(ov.start ?? 0));
        const newStart = groupEnd + (target.start - groupStart);
        copy.start = newStart;
        copy.end = newStart + dur;
        return [copy];
      });
      overlays.splice(0, overlays.length, ...shifted, ...copies);
      edlChanged = true;
    }

    const audioTargets = targets
      .filter((t) => t.kind === "audio" && String(t.id).startsWith("a-extra-"))
      .map((t) => ({ target: t, idx: Number(String(t.id).replace("a-extra-", "")) }))
      .filter((x) => Number.isFinite(x.idx));
    if (audioTargets.length > 0) {
      const selectedIdx = new Set(audioTargets.map((x) => x.idx));
      const shifted = audioTracks.map((at, i) => {
        if (selectedIdx.has(i)) return at;
        if (Number(at.timeline_start ?? 0) >= groupEnd - 0.001) {
          return {
            ...at,
            timeline_start: Number(at.timeline_start ?? 0) + span,
            timeline_end: at.timeline_end == null ? null : Number(at.timeline_end) + span,
          };
        }
        return at;
      });
      const copies = audioTargets.flatMap(({ target, idx }) => {
        const at = audioTracks[idx];
        if (!at) return [];
        const copy = JSON.parse(JSON.stringify(at));
        const dur = Math.max(0.1, Number(at.out ?? 0) - Number(at.in ?? 0));
        const newStart = groupEnd + (target.start - groupStart);
        copy.timeline_start = newStart;
        copy.timeline_end = newStart + dur;
        return [copy];
      });
      audioTracks.splice(0, audioTracks.length, ...shifted, ...copies);
      edlChanged = true;
    }

    if (edlChanged) {
      const nextEdl = { ...edl, video_tracks: vts, overlays, audio_tracks: audioTracks };
      const next = { ...base, edl: nextEdl };
      setBundle(next as any);
      bundleRef.current = next as any;
      try {
        await ds.saveEdl(trackId, expandEdlToFit(nextEdl));
      } catch (err) {
        setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL");
        return;
      }
    }

    const subtitleTargets = targets.filter((t) => t.kind === "subtitle" && t.subtitleIndex != null);
    if (subtitleTargets.length > 0) {
      try {
        const bundleL = await getTrackLyrics(trackId);
        const doc = bundleL.lyrics;
        const baseEvents = previewRef.current?.subtitle_events ?? [];
        const selectedLineIndices = new Set<number>();
        const copies: any[] = [];
        for (const target of subtitleTargets) {
          const ev = baseEvents[target.subtitleIndex ?? -1];
          if (!ev) continue;
          let lineIdx = doc.lines.findIndex((l: any) => Math.abs(l.start_ms - Math.round(ev.start * 1000)) < 80 && Math.abs(l.end_ms - Math.round(ev.end * 1000)) < 80);
          if (lineIdx < 0) lineIdx = target.subtitleIndex ?? -1;
          if (lineIdx < 0 || lineIdx >= doc.lines.length) continue;
          selectedLineIndices.add(lineIdx);
          const line = doc.lines[lineIdx];
          const durMs = Math.max(200, Number(ev.end) * 1000 - Number(ev.start) * 1000);
          const newStartMs = Math.round((groupEnd + (target.start - groupStart)) * 1000);
          copies.push({ ...line, start_ms: newStartMs, end_ms: newStartMs + durMs, words: [] as any[] });
        }
        const spanMs = Math.round(span * 1000);
        const shiftedLines = doc.lines.map((l: any, i: number) => {
          if (selectedLineIndices.has(i)) return l;
          if (l.start_ms >= Math.round(groupEnd * 1000) - 1) {
            return {
              ...l,
              start_ms: l.start_ms + spanMs,
              end_ms: l.end_ms + spanMs,
              words: (l.words || []).map((w: any) => ({ ...w, start_ms: w.start_ms + spanMs, end_ms: w.end_ms + spanMs })),
            };
          }
          return l;
        });
        const nextLines = [...shiftedLines, ...copies]
          .sort((a: any, b: any) => a.start_ms - b.start_ms)
          .map((l: any, i: number) => ({ ...l, index: i }));
        await saveTrackLyrics(trackId, { ...doc, lines: nextLines } as any);
      } catch (err) {
        setDropNotice(err instanceof Error ? err.message : "Не удалось дублировать субтитры");
        return;
      }
    }
    setDropNotice(`Дублировано элементов: ${targets.length} (хвост сдвинут).`);
    onChanged?.();
    refresh();
  };

  const deleteSelectedItems = async () => {
    const targets = selectedItemsRef.current;
    if (targets.length === 0) return;
    if (targets.length === 1) {
      if (selectedItemId !== targets[0].id) setSelectedItemId(targets[0].id);
      await deleteSelectedItem();
      return;
    }
    const base = bundleRef.current;
    if (!base?.edl) return;
    const edl: any = base.edl;
    const vts: any[] = (edl.video_tracks ?? []).map((vt: any) => ({ ...vt, segments: [...(vt.segments ?? [])] }));
    const overlays: any[] = [...(edl.overlays ?? [])];
    const audioTracks: any[] = [...(edl.audio_tracks ?? [])];
    let edlChanged = false;

    const videoByTrack = new Map<number, Map<number, number>>();
    for (const t of targets) {
      if (t.kind !== "video" || String(t.id).startsWith("fx-") || t.videoTrackIndex == null || t.videoSegmentIndex == null) continue;
      const seg = (edl.video_tracks ?? [])[t.videoTrackIndex]?.segments?.[t.videoSegmentIndex];
      const dur = seg ? Math.max(0, Number(seg.timeline_end) - Number(seg.timeline_start)) : Math.max(0, t.end - t.start);
      const byIndex = videoByTrack.get(t.videoTrackIndex) ?? new Map<number, number>();
      byIndex.set(t.videoSegmentIndex, dur);
      videoByTrack.set(t.videoTrackIndex, byIndex);
    }
    for (const [ti, removedMap] of videoByTrack.entries()) {
      const vt = vts[ti];
      if (!vt) continue;
      const removed = [...removedMap.entries()].sort((a, b) => a[0] - b[0]);
      const segs: any[] = [];
      (edl.video_tracks[ti]?.segments ?? []).forEach((seg: any, i: number) => {
        if (removedMap.has(i)) return;
        const shift = removed.reduce((acc, [idx, dur]) => idx < i ? acc + dur : acc, 0);
        if (shift > 0) {
          const start = Math.max(0, Number(seg.timeline_start) - shift);
          segs.push({ ...seg, timeline_start: start, timeline_end: Math.max(start + 0.1, Number(seg.timeline_end) - shift) });
        } else {
          segs.push(seg);
        }
      });
      vts[ti] = { ...vt, segments: segs };
      edlChanged = true;
    }

    const removedOverlayIdx = new Map<number, number>();
    for (const t of targets) {
      if (t.kind !== "video" || !String(t.id).startsWith("fx-")) continue;
      const idx = Number((t.payload as any)?.overlayIndex ?? parseInt(String(t.id).replace("fx-", ""), 10));
      const ov = overlays[idx];
      const dur = ov ? Math.max(0, Number(ov.end ?? 0) - Number(ov.start ?? 0)) : Math.max(0, t.end - t.start);
      if (Number.isFinite(idx)) removedOverlayIdx.set(idx, dur);
    }
    if (removedOverlayIdx.size > 0) {
      const removed = [...removedOverlayIdx.entries()].sort((a, b) => a[0] - b[0]);
      const nextOverlays: any[] = [];
      overlays.forEach((ov, i) => {
        if (removedOverlayIdx.has(i)) return;
        const shift = removed.reduce((acc, [idx, dur]) => idx < i ? acc + dur : acc, 0);
        if (shift > 0) {
          const start = Math.max(0, Number(ov.start ?? 0) - shift);
          nextOverlays.push({ ...ov, start, end: Math.max(start + 0.1, Number(ov.end ?? 0) - shift) });
        } else {
          nextOverlays.push(ov);
        }
      });
      overlays.splice(0, overlays.length, ...nextOverlays);
      edlChanged = true;
    }

    const removedAudioIdx = new Map<number, number>();
    for (const t of targets) {
      if (t.kind !== "audio" || !String(t.id).startsWith("a-extra-")) continue;
      const idx = Number(String(t.id).replace("a-extra-", ""));
      const at = audioTracks[idx];
      const dur = at
        ? Math.max(0, Number(at.timeline_end ?? (Number(at.timeline_start ?? 0) + (Number(at.out) - Number(at.in)))) - Number(at.timeline_start ?? 0))
        : Math.max(0, t.end - t.start);
      if (Number.isFinite(idx)) removedAudioIdx.set(idx, dur);
    }
    if (removedAudioIdx.size > 0) {
      const removed = [...removedAudioIdx.entries()].sort((a, b) => a[0] - b[0]);
      const nextAudio: any[] = [];
      audioTracks.forEach((at, i) => {
        if (removedAudioIdx.has(i)) return;
        const shift = removed.reduce((acc, [idx, dur]) => idx < i ? acc + dur : acc, 0);
        if (shift > 0) {
          const start = Math.max(0, Number(at.timeline_start ?? 0) - shift);
          nextAudio.push({
            ...at,
            timeline_start: start,
            timeline_end: at.timeline_end == null ? null : Math.max(start + 0.1, Number(at.timeline_end) - shift),
          });
        } else {
          nextAudio.push(at);
        }
      });
      audioTracks.splice(0, audioTracks.length, ...nextAudio);
      edlChanged = true;
    }

    const removedSubtitleIndices = Array.from(new Set(
      targets
        .filter((t) => t.kind === "subtitle" && t.subtitleIndex != null)
        .map((t) => t.subtitleIndex as number)
    )).sort((a, b) => a - b);
    const baseSubtitleEvents = previewRef.current?.subtitle_events ?? [];
    if (removedSubtitleIndices.length > 0) {
      const removeSet = new Set(removedSubtitleIndices);
      setPreview((prev) => {
        if (!prev) return prev;
        const prevEvents = prev.subtitle_events ?? [];
        const removedDur = new Map<number, number>();
        for (const idx of removedSubtitleIndices) {
          const ev = prevEvents[idx];
          if (ev) removedDur.set(idx, Math.max(0, ev.end - ev.start));
        }
        const shifted = prevEvents.flatMap((ev, i) => {
          if (removeSet.has(i)) return [];
          const shift = removedSubtitleIndices.reduce((acc, idx) => idx < i ? acc + (removedDur.get(idx) ?? 0) : acc, 0);
          if (shift <= 0) return [ev];
          return [{ ...ev, start: Math.max(0, ev.start - shift), end: Math.max(0.2, ev.end - shift) }];
        });
        return { ...prev, subtitle_events: shifted };
      });
    }

    if (edlChanged) {
      const nextEdl = { ...edl, video_tracks: vts, overlays, audio_tracks: audioTracks };
      const next = { ...base, edl: nextEdl };
      setBundle(next as any);
      bundleRef.current = next as any;
      if (trackId) {
        try {
          await ds.saveEdl(trackId, expandEdlToFit(nextEdl));
        } catch (err) {
          setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL");
          return;
        }
      }
    }

    if (removedSubtitleIndices.length > 0 && trackId) {
      try {
        const bundleL = await getTrackLyrics(trackId);
        const doc = bundleL.lyrics;
        const removedLineMap = new Map<number, number>();
        for (const eventIdx of removedSubtitleIndices) {
          const ev = baseSubtitleEvents[eventIdx];
          if (!ev) continue;
          let lineIdx = doc.lines.findIndex((l: any) => Math.abs(l.start_ms - Math.round(ev.start * 1000)) < 300 && Math.abs(l.end_ms - Math.round(ev.end * 1000)) < 300);
          if (lineIdx < 0) lineIdx = eventIdx;
          if (lineIdx >= 0 && lineIdx < doc.lines.length) {
            removedLineMap.set(lineIdx, Math.max(0, Math.round((ev.end - ev.start) * 1000)));
          }
        }
        const removedLines = [...removedLineMap.entries()].sort((a, b) => a[0] - b[0]);
        const nextLines = doc.lines.flatMap((l: any, i: number) => {
          if (removedLineMap.has(i)) return [];
          const shift = removedLines.reduce((acc, [idx, dur]) => idx < i ? acc + dur : acc, 0);
          if (shift <= 0) return [l];
          return [{
            ...l,
            start_ms: Math.max(0, l.start_ms - shift),
            end_ms: Math.max(200, l.end_ms - shift),
            words: (l.words || []).map((w: any) => ({
              ...w,
              start_ms: Math.max(0, w.start_ms - shift),
              end_ms: Math.max(0, w.end_ms - shift),
            })),
          }];
        }).map((l: any, i: number) => ({ ...l, index: i }));
        await saveTrackLyrics(trackId, { ...doc, lines: nextLines } as any);
      } catch (err) {
        setDropNotice(err instanceof Error ? err.message : "Не удалось удалить субтитры");
        return;
      }
    }

    clearItemSelection();
    setDropNotice(`Удалено элементов: ${targets.length} (ripple).`);
    onChanged?.();
    refresh();
  };

  const insertSubtitleAtPlayhead = async () => {
    if (!trackId) { setDropNotice("Сначала выберите трек."); return; }
    const limit = Math.max(timelineDuration, duration, 30);
    const start = clamp(playhead, 0, Math.max(0, limit - 0.5));
    const end = clamp(start + 2, start + 0.2, limit);
    const text = "Новый субтитр";
    try {
      const bundleL = await getTrackLyrics(trackId).catch(() => null);
      const base = bundleL?.lyrics;
      if (!base) {
        setPreview((prev) => {
          const cur = prev ?? { edl: bundle?.edl as any, subtitle_events: [], proxy_urls: {}, audio_url: audioUrl };
          return { ...cur, subtitle_events: [...(cur.subtitle_events ?? []), { start, end, text }].sort((a,b)=>a.start-b.start) };
        });
        setDropNotice("Субтитр добавлен в превью (документ лирики не найден).");
        return;
      }
      const newLine = {
        index: base.lines.length,
        start_ms: Math.round(start * 1000),
        end_ms: Math.round(end * 1000),
        text,
        raw_text: text,
        confidence: 1,
        flags: [],
        words: [{ index: 0, start_ms: Math.round(start * 1000), end_ms: Math.round(end * 1000), text, confidence: 1 }],
      };
      const nextLines = [...base.lines, newLine].sort((a,b)=>a.start_ms-b.start_ms).map((l,i)=>({ ...l, index: i }));
      await saveTrackLyrics(trackId, { ...base, lines: nextLines } as any);
      setDropNotice("Субтитр добавлен и сохранён в лирику.");
      onChanged?.();
      refresh();
    } catch (err) {
      setDropNotice(err instanceof Error ? err.message : "Не удалось добавить субтитр");
    }
  };

  const splitSelectedAtPlayhead = async () => {
    if (!selectedItem || selectedItem.kind !== "video" || !bundle?.edl || !trackId) return;
    const ti = selectedItem.videoTrackIndex ?? 0;
    const segIndex = selectedItem.videoSegmentIndex ?? -1;
    const vt = bundle.edl.video_tracks?.[ti];
    const seg = vt?.segments?.[segIndex];
    if (!vt || !seg) return;
    const t = clamp(playhead, seg.timeline_start + 0.1, seg.timeline_end - 0.1);
    if (t <= seg.timeline_start + 0.05 || t >= seg.timeline_end - 0.05) { setDropNotice("Переместите playhead внутрь клипа для разреза."); return; }
    const leftDur = t - seg.timeline_start;
    const left = { ...seg, timeline_end: t, out: (seg.in ?? 0) + leftDur };
    const right = { ...seg, timeline_start: t, in: (seg.in ?? 0) + leftDur };
    const segmentsNext = [...vt.segments];
    segmentsNext.splice(segIndex, 1, left, right);
    const nextTracks = [...bundle.edl.video_tracks];
    nextTracks[ti] = { ...vt, segments: segmentsNext };
    const next = { ...bundle, edl: { ...bundle.edl, video_tracks: nextTracks } };
    setBundle(next); bundleRef.current = next;
    try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Клип разрезан."); onChanged?.(); } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select") return;
      const key = e.key.toLowerCase();
      if (e.key === "Escape") {
        clearItemSelection();
        setCtxMenu(null);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && !e.altKey) {
        if (key === "z") {
          e.preventDefault();
          if (e.shiftKey) redo(); else undo();
          return;
        }
        if (key === "y") {
          e.preventDefault();
          redo();
          return;
        }
        if (key === "a") {
          e.preventDefault();
          selectAllTimelineItems();
          return;
        }
      }
      if ((e.ctrlKey || e.metaKey) && key === "d" && selectedItemsRef.current.length > 0) {
        e.preventDefault();
        void duplicateSelectedItems();
        return;
      }
      if (!e.ctrlKey && !e.metaKey && !e.altKey && key === "s" && selectedItem) {
        e.preventDefault();
        void splitSelectedItem();
        return;
      }
      if ((e.key === "Delete" || e.key === "Backspace") && selectedItemsRef.current.length > 0) {
        e.preventDefault();
        void deleteSelectedItems();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedItem, bundle, trackId, undo, redo, deleteSelectedItem, duplicateSelectedItem, splitSelectedItem, duplicateSelectedItems, deleteSelectedItems, selectAllTimelineItems]);

  const activeSubtitle = events.find((ev) => playhead >= ev.start && playhead < ev.end) ?? null;
  const activeSubtitleIndex = activeSubtitle ? events.indexOf(activeSubtitle) : -1;
  const activeSubtitleItemId = activeSubtitleIndex >= 0 ? `s-${activeSubtitleIndex}` : null;
  const subtitleSelected = !!activeSubtitleItemId && selectedItemId === activeSubtitleItemId;

  const subtitleEventToLineIndex = (evIdx: number, doc: any, evs?: Array<{start:number;end:number;text:string}>) => {
    const lines = Array.isArray(doc?.lines) ? doc.lines : [];
    const source = evs ?? (previewRef.current?.subtitle_events ?? []);
    const ev = source[evIdx];
    if (!ev || lines.length === 0) return -1;
    const byExact = lines.findIndex((l: any) => Math.abs(Number(l.start_ms ?? 0) - Math.round(ev.start * 1000)) < 80 && Math.abs(Number(l.end_ms ?? 0) - Math.round(ev.end * 1000)) < 80 && String(l.text ?? "").trim() === String(ev.text ?? "").trim());
    if (byExact >= 0) return byExact;
    const byTime = lines.findIndex((l: any) => Math.abs(Number(l.start_ms ?? 0) - Math.round(ev.start * 1000)) < 800 && Math.abs(Number(l.end_ms ?? 0) - Math.round(ev.end * 1000)) < 1200);
    if (byTime >= 0) return byTime;
    const hasHook = source.length === lines.length + 1 && !!bundleRef.current?.edl?.subtitles?.hook;
    if (hasHook) {
      const li = evIdx - 1;
      return li >= 0 && li < lines.length ? li : -1;
    }
    return evIdx >= 0 && evIdx < lines.length ? evIdx : -1;
  };

  const persistSubtitleTimingNow = async (subtitleIndex: number) => {
    if (!trackId) return;
    const ev = (previewRef.current?.subtitle_events ?? [])[subtitleIndex];
    if (!ev) return;
    const bundleL = await getTrackLyrics(trackId);
    const doc = bundleL.lyrics;
    if (!pendingLyricsRollbackRef.current) pendingLyricsRollbackRef.current = doc;
    const lineIndex = subtitleEventToLineIndex(subtitleIndex, doc, previewRef.current?.subtitle_events ?? []);
    if (lineIndex < 0) return;
    const line = doc.lines[lineIndex];
    const start_ms = Math.max(0, Math.round(ev.start * 1000));
    const end_ms = Math.max(start_ms + 100, Math.round(ev.end * 1000));
    const nextLines = doc.lines.map((l: any, i: number) => {
      if (i !== lineIndex) return l;
      const words = (l.words?.length === 1)
        ? [{ ...l.words[0], start_ms, end_ms }]
        : (l.words ?? []).map((w: any) => {
            const origSpan = Math.max(1, (line.end_ms - line.start_ms));
            const relS = (w.start_ms - line.start_ms) / origSpan;
            const relE = (w.end_ms - line.start_ms) / origSpan;
            const ns = start_ms + relS * (end_ms - start_ms);
            const ne = start_ms + relE * (end_ms - start_ms);
            return { ...w, start_ms: Math.max(0, Math.round(ns)), end_ms: Math.max(Math.round(ns) + 20, Math.round(ne)) };
          });
      return { ...l, start_ms, end_ms, words };
    });
    await saveTrackLyrics(trackId, { ...doc, lines: nextLines });
    refresh();
    onChanged?.();
  };

  const scheduleSubtitleTimingPersist = (subtitleIndex: number) => {
    if (subtitleTimingSaveRef.current) window.clearTimeout(subtitleTimingSaveRef.current);
    subtitleTimingSaveRef.current = window.setTimeout(() => {
      subtitleTimingSaveRef.current = null;
      void persistSubtitleTimingNow(subtitleIndex).catch((err) => {
        setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить тайминг субтитра");
      });
    }, 250);
  };
  const [subTransform, setSubTransform] = useState({ x: 0, y: 0, scale: 1, rotate: 0 });
  const fxDragRef = useRef<{ startX:number; startY:number; baseX:number; baseY:number; overlayIndex:number } | null>(null);
  const videoDragRef = useRef<{ startX:number; startY:number; baseX:number; baseY:number; trackIndex:number; segIndex:number } | null>(null);
  const subTransformInitRef = useRef<string | null>(null);
  const subTransformRef = useRef(subTransform);
  useEffect(() => { subTransformRef.current = subTransform; }, [subTransform]);
  const clipClipboardRef = useRef<any>(null);
  useEffect(() => {
    if (!trackId || !bundle?.edl) return;
    if (subTransformInitRef.current === trackId) return;
    const s = (bundle.edl as any)?.subtitles || {};
    setSubTransform({
      x: Number(s.offset_x ?? 0),
      y: Number(s.offset_y ?? 0),
      scale: Number(s.scale ?? 1),
      rotate: Number(s.rotation ?? 0),
    });
    subTransformInitRef.current = trackId;
  }, [trackId, bundle?.edl]);
  const subDragRef = useRef<null | { mode: "move" | "scale"; startX: number; startY: number; baseX: number; baseY: number; baseScale: number }>(null);
  useEffect(() => {
    setSubTransform({ x: 0, y: 0, scale: 1, rotate: 0 });
  }, [activeSubtitleItemId]);
  const subtitleScalePct = Math.round(((style.font_size * subTransform.scale) / Math.max(1, DEFAULT_STYLE.font_size)) * 100);

  const persistSubtitleTransform = async (next: {x:number;y:number;scale:number;rotate:number}) => {
    if (!trackId || !bundleRef.current?.edl) return;
    const cur = bundleRef.current as any;
    const edl = { ...cur.edl, subtitles: { ...(cur.edl.subtitles || {}), offset_x: next.x, offset_y: next.y, scale: next.scale, rotation: next.rotate } };
    const nextBundle = { ...cur, edl };
    setBundle(nextBundle, { history: false }); bundleRef.current = nextBundle;
    try { await ds.saveEdl(trackId, expandEdlToFit(edl)); onChanged?.(); }
    catch { /* keep local */ }
  };

  const beginSubtitleMove = (event: React.PointerEvent<HTMLSpanElement>) => {
    if (!subtitleSelected) return;
    event.preventDefault();
    event.stopPropagation();
    subDragRef.current = { mode: "move", startX: event.clientX, startY: event.clientY, baseX: subTransform.x, baseY: subTransform.y, baseScale: subTransform.scale };
    const onMove = (ev: PointerEvent) => {
      const drag = subDragRef.current;
      if (!drag || drag.mode !== "move") return;
      setSubTransform((prev) => ({ ...prev, x: drag.baseX + (ev.clientX - drag.startX), y: drag.baseY + (ev.clientY - drag.startY) }));
    };
    const onUp = () => {
      subDragRef.current = null;
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      void persistSubtitleTransform(subTransformRef.current);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const beginSubtitleScale = (event: React.PointerEvent<HTMLSpanElement>) => {
    if (!subtitleSelected) return;
    event.preventDefault();
    event.stopPropagation();
    subDragRef.current = { mode: "scale", startX: event.clientX, startY: event.clientY, baseX: subTransform.x, baseY: subTransform.y, baseScale: subTransform.scale };
    const onMove = (ev: PointerEvent) => {
      const drag = subDragRef.current;
      if (!drag || drag.mode !== "scale") return;
      const dx = ev.clientX - drag.startX;
      const dy = ev.clientY - drag.startY;
      const delta = (dx - dy) / 220;
      const nextScale = clamp(drag.baseScale + delta, 0.5, 2.2);
      setSubTransform((prev) => ({ ...prev, scale: nextScale }));
    };
    const onUp = () => {
      subDragRef.current = null;
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      void persistSubtitleTransform(subTransformRef.current);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const beginVideoMove = (event: React.PointerEvent<HTMLVideoElement>) => {
    // Only drag when a video segment is selected (avoid conflicting with normal preview clicks).
    if (!(selectedItem?.kind === "video" && selectedItem.videoTrackIndex != null && selectedItem.videoSegmentIndex != null) || String(selectedItem.id).startsWith("fx-")) return;
    event.preventDefault();
    event.stopPropagation();
    const ti = selectedItem.videoTrackIndex;
    const si = selectedItem.videoSegmentIndex;
    const seg: any = (bundleRef.current?.edl as any)?.video_tracks?.[ti]?.segments?.[si] || {};
    videoDragRef.current = { startX: event.clientX, startY: event.clientY, baseX: Number(seg.pos_x ?? 0), baseY: Number(seg.pos_y ?? 0), trackIndex: ti, segIndex: si };
    const onMove = (ev: PointerEvent) => {
      const drag = videoDragRef.current;
      if (!drag) return;
      const nx = Math.round(drag.baseX + (ev.clientX - drag.startX));
      const ny = Math.round(drag.baseY + (ev.clientY - drag.startY));
      setBundle((prev) => {
        if (!prev) return prev;
        const vts = [...(prev.edl.video_tracks || [])];
        const vt = vts[drag.trackIndex]; const seg0: any = vt?.segments?.[drag.segIndex];
        if (!vt || !seg0) return prev;
        const segs = [...vt.segments]; segs[drag.segIndex] = { ...seg0, pos_x: nx, pos_y: ny };
        vts[drag.trackIndex] = { ...vt, segments: segs };
        const next = { ...prev, edl: { ...prev.edl, video_tracks: vts } };
        bundleRef.current = next; return next;
      });
    };
    const onUp = async () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      videoDragRef.current = null;
      if (!trackId || !bundleRef.current?.edl) return;
      try { await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl)); onChanged?.(); } catch { /* keep local */ }
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const beginFxMove = (event: React.PointerEvent<HTMLDivElement>, overlayIndex: number) => {
    event.preventDefault();
    event.stopPropagation();
    const ov = (((bundleRef.current?.edl as any)?.overlays ?? []) as any[])[overlayIndex] || {};
    fxDragRef.current = { startX: event.clientX, startY: event.clientY, baseX: Number(ov.x ?? 0), baseY: Number(ov.y ?? 0), overlayIndex };
    const onMove = (ev: PointerEvent) => {
      const drag = fxDragRef.current;
      if (!drag) return;
      const nx = Math.round(drag.baseX + (ev.clientX - drag.startX));
      const ny = Math.round(drag.baseY + (ev.clientY - drag.startY));
      setBundle((prev) => {
        if (!prev) return prev;
        const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
        if (!overlays[drag.overlayIndex]) return prev;
        overlays[drag.overlayIndex] = { ...overlays[drag.overlayIndex], x: nx, y: ny };
        const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
        bundleRef.current = next as any;
        return next as any;
      });
    };
    const onUp = async () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      fxDragRef.current = null;
      if (!trackId || !bundleRef.current?.edl) return;
      try { await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl)); onChanged?.(); }
      catch { /* keep local state */ }
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const getSelectedVideoKeyframeContext = () => {
    if (!selectedItem || selectedItem.kind !== "video" || String(selectedItem.id).startsWith("fx-")) return null;
    if (selectedItem.videoTrackIndex == null || selectedItem.videoSegmentIndex == null) return null;
    const seg: any = bundleRef.current?.edl?.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex];
    if (!seg) return null;
    const segDuration = Math.max(0.1, Number(seg.timeline_end ?? 0) - Number(seg.timeline_start ?? 0));
    const local = clamp(playheadRef.current - Number(seg.timeline_start ?? 0), 0, segDuration);
    return { ti: selectedItem.videoTrackIndex, si: selectedItem.videoSegmentIndex, seg, segDuration, local };
  };

  const replaceSegmentKeyframes = (ti: number, si: number, keyframes: VideoKeyframe[]) => {
    setBundle((prev) => {
      if (!prev) return prev;
      const vt = prev.edl.video_tracks?.[ti];
      const seg: any = vt?.segments?.[si];
      if (!vt || !seg) return prev;
      const segs = [...vt.segments];
      segs[si] = { ...seg, keyframes: sortKeyframes(keyframes) } as any;
      const vts = [...prev.edl.video_tracks];
      vts[ti] = { ...vt, segments: segs };
      const next = { ...prev, edl: { ...prev.edl, video_tracks: vts } };
      bundleRef.current = next;
      return next;
    });
  };

  const addKeyframeAtPlayhead = () => {
    const ctx = getSelectedVideoKeyframeContext();
    if (!ctx) return;
    const sampled = sampleSegmentTransform(ctx.seg, ctx.local);
    const existing = (ctx.seg.keyframes ?? []) as VideoKeyframe[];
    const keyframe: VideoKeyframe = {
      time: Number(ctx.local.toFixed(3)),
      opacity: Number(sampled.opacity.toFixed(3)),
      scale: Number(sampled.scale.toFixed(3)),
      pos_x: Number(sampled.x.toFixed(1)),
      pos_y: Number(sampled.y.toFixed(1)),
      rotation: Number(sampled.rotation.toFixed(1)),
    };
    const withoutNear = existing.filter((k) => Math.abs(Number(k.time) - keyframe.time) > 0.03);
    replaceSegmentKeyframes(ctx.ti, ctx.si, [...withoutNear, keyframe]);
    setDropNotice(`Ключ добавлен: ${keyframe.time.toFixed(2)} с. Нажмите «Сохранить сегмент».`);
  };

  const updateSegmentKeyframe = (kfIndex: number, patch: Partial<VideoKeyframe>) => {
    const ctx = getSelectedVideoKeyframeContext();
    if (!ctx) return;
    const list = [...((ctx.seg.keyframes ?? []) as VideoKeyframe[])];
    if (!list[kfIndex]) return;
    list[kfIndex] = { ...list[kfIndex], ...patch };
    list[kfIndex].time = clamp(Number(list[kfIndex].time ?? 0), 0, ctx.segDuration);
    replaceSegmentKeyframes(ctx.ti, ctx.si, list);
  };

  const removeSegmentKeyframe = (kfIndex: number) => {
    const ctx = getSelectedVideoKeyframeContext();
    if (!ctx) return;
    const list = [...((ctx.seg.keyframes ?? []) as VideoKeyframe[])];
    list.splice(kfIndex, 1);
    replaceSegmentKeyframes(ctx.ti, ctx.si, list);
  };

  const beginRulerScrub = (event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    const el = event.currentTarget;
    const seekAt = (clientX: number) => {
      const rect = el.getBoundingClientRect();
      const t = ((clientX - rect.left) / Math.max(1, rect.width)) * timelineDuration;
      seekTo(clamp(t, 0, timelineDuration));
    };
    seekAt(event.clientX);
    const onMove = (ev: PointerEvent) => seekAt(ev.clientX);
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  };

  return (
    <div className="editor-shell" aria-label="Редактор">
      <div className="editor-topbar">
        <div className="editor-topbar-left">
          <button type="button" className="editor-topbar-icon" onClick={onClose} title="Назад к проектам" aria-label="Назад к проектам">←</button>
          <button type="button" className="editor-topbar-icon" onClick={refresh} title="Обновить проект" aria-label="Обновить проект"><IconRefresh /></button>
        </div>
        <div className="editor-title editor-title-center">
          <span className="editor-title-name">
            {manifest.name || "Проект"}
            <span className="editor-title-saved">сохранён</span>
          </span>
          <span className="editor-title-sub">{trackId ? "Трек активен" : "Трек не выбран"} · {Math.round(duration)} с · {fps} fps</span>
        </div>
        <div className="editor-topbar-right">
          <button type="button" className="btn btn-primary btn-sm editor-export-btn" onClick={() => setTab("Render")}><IconExport />Экспорт</button>
        </div>
      </div>

      <div className={"editor-main" + (height >= width ? " editor-main-vertical" : " editor-main-horizontal")}>
        <aside className="editor-left" aria-label="Медиа">
          <MediaBin
            projectId={projectId}
            manifest={manifest}
            dataSource={ds}
            footage={footage}
            loading={footageLoading}
            error={footageError}
            refreshKey={refreshKey}
            onRefresh={refresh}
            onManifest={onManifest}
            onChanged={onChanged}
          />
        </aside>

        <section className="editor-center" aria-label="Превью">
          <div className="editor-preview-head">
            <span className="editor-preview-title">Превью</span>
            <span className="editor-preview-meta">{width} × {height} · {fps} fps</span>
            <span className="editor-preview-head-side">{previewMode === "render" && renderedVideoUrl ? "Рендер" : "Таймлайн"}</span>
          </div>
          <div className="editor-preview-wrap">
            <div className="editor-preview-stage" style={{ aspectRatio: `${width} / ${height}` }}>
              {previewVideoUrl ? (
                <video
                  ref={videoRef}
                  className="editor-preview-video"
                  src={previewVideoUrl}
                  preload="auto"
                  onTimeUpdate={onVideoTime}
                  onEnded={onVideoEnded}
                  onLoadedMetadata={onVideoTime}
                  playsInline
                  muted={previewMode === "render" && renderedVideoUrl ? (tracks.find(t => t.id === 't-video' || t.id === 'vtrack-0')?.muted ?? false) : true}
                  onPointerDown={beginVideoMove}
                  style={{
                    transform: `translate(${activeVideoTransform.x}px, ${activeVideoTransform.y}px) scale(${activeVideoTransform.scale}) rotate(${activeVideoTransform.rotation}deg)`,
                    transformOrigin: "center center",
                    opacity: activeVideoTransform.opacity,
                    cursor: (selectedItem?.kind === "video" && selectedItem.videoTrackIndex != null && !String(selectedItem.id).startsWith("fx-")) ? "grab" : undefined,
                    clipPath: (activeVideoTransform.cropTop || activeVideoTransform.cropBottom || activeVideoTransform.cropLeft || activeVideoTransform.cropRight)
                      ? `inset(${activeVideoTransform.cropTop}% ${activeVideoTransform.cropRight}% ${activeVideoTransform.cropBottom}% ${activeVideoTransform.cropLeft}%)`
                      : undefined,
                  }}
                />
              ) : (
                <div className="editor-preview-empty">
                  <div className="editor-preview-empty-title">Превью появится после плана/рендера</div>
                  <div className="editor-preview-empty-sub">Соберите ролик в «Быстром ролике» или постройте EDL в Storyboard.</div>
                </div>
              )}
              {nextSegmentUrl && nextSegmentUrl !== previewVideoUrl && !(previewMode === "render" && renderedVideoUrl) && (
                <video
                  key={`preload-${nextSegmentUrl}`}
                  ref={preloadVideoRef}
                  className="editor-preview-preload"
                  src={nextSegmentUrl}
                  preload="auto"
                  playsInline
                  muted
                  aria-hidden="true"
                  tabIndex={-1}
                />
              )}
              {activeOverlays.map((ov) => (
                <video
                  key={ov.id}
                  ref={(el) => { overlayRefs.current[ov.id] = el; }}
                  className="editor-preview-video editor-preview-overlay"
                  src={ov.src}
                  playsInline
                  muted
                  style={{ opacity: ov.opacity, transform: ov.transform, transformOrigin: "center center" }}
                />
              ))}
              {activeEffects.length > 0 && (
                <div style={{position:"absolute", inset:0, pointerEvents:"none", display:"flex", alignItems:"flex-start", justifyContent:"flex-end", padding:10, opacity: Math.max(0.1, Math.min(1, activeEffects[0]?.opacity ?? 1))}}>
                  <div
                    style={{background:"rgba(0,0,0,.45)", color:"#fff", padding:"4px 8px", borderRadius:6, fontSize:12, transform:`translate(${activeEffects[0]?.x ?? 0}px, ${activeEffects[0]?.y ?? 0}px) scale(${activeEffects[0]?.scale ?? 1}) rotate(${activeEffects[0]?.rotation ?? 0}deg)`, transformOrigin:"top right", pointerEvents:"auto", cursor:"grab", userSelect:"none"}}
                    title="Перетащите FX для позиционирования"
                    onPointerDown={(e) => beginFxMove(e, activeEffects[0].i)}
                    onClick={() => { setSelectedItemId(`fx-${activeEffects[0].i}`); setTab("Inspector"); }}
                  >
                    FX: {activeEffects.map((e) => e.name).join(", ")}
                  </div>
                </div>
              )}
              {activeEffects.some((e) => /blur/i.test(e.name)) && <div style={{position:"absolute", inset:0, backdropFilter:"blur(4px)", pointerEvents:"none", opacity: Math.max(0.1, Math.min(1, activeEffects.find((e)=>/blur/i.test(e.name))?.opacity ?? 1))}} />}
              {activeEffects.some((e) => /glow/i.test(e.name)) && <div style={{position:"absolute", inset:0, boxShadow:"inset 0 0 60px rgba(255,230,120,.45)", pointerEvents:"none", opacity: Math.max(0.1, Math.min(1, activeEffects.find((e)=>/glow/i.test(e.name))?.opacity ?? 1))}} />}
              {activeEffects.some((e) => /fade/i.test(e.name)) && <div style={{position:"absolute", inset:0, background:"rgba(0,0,0,.25)", pointerEvents:"none", opacity: Math.max(0.1, Math.min(1, activeEffects.find((e)=>/fade/i.test(e.name))?.opacity ?? 1))}} />}
              {(selectedItem?.kind === "video" || subtitleSelected) && (
                <div style={{position:"absolute", inset:0, pointerEvents:"none"}}>
                  <div style={{position:"absolute", left:"50%", top:0, bottom:0, width:1, background:"rgba(255,255,255,.22)"}} />
                  <div style={{position:"absolute", top:"50%", left:0, right:0, height:1, background:"rgba(255,255,255,.22)"}} />
                  <div style={{position:"absolute", inset:"10% 8%", border:"1px dashed rgba(255,255,255,.18)"}} />
                </div>
              )}
              {activeSubtitle && !tracks.find(t => t.id === itemTrackMap[`s-${events.indexOf(activeSubtitle)}`] || 't-subs')?.hidden && (
                <div className="editor-sub-overlay" style={{
                  left: "8%", right: "8%",
                  bottom: `${Math.max(8, style.safe_bottom * 100)}%`,
                  transform: `translate(${subTransform.x}px, ${subTransform.y}px) rotate(${subTransform.rotate}deg)`,
                  transformOrigin: "center bottom",
                }}>
                  <span
                    className={"editor-sub-box" + (subtitleSelected ? " is-selected" : "")}
                    style={{
                      fontFamily: style.font_family,
                      fontSize: `clamp(14px, ${Math.max(14, (style.font_size * subTransform.scale) / 3)}px, 42px)`,
                      color: style.color,
                      textShadow: `0 0 ${style.outline_width}px ${style.outline_color}, 0 1px 2px rgba(0,0,0,.8)`,
                    }}
                    title="Нажмите, чтобы выбрать субтитр"
                    onPointerDown={beginSubtitleMove}
                    onClick={() => {
                      if (!activeSubtitleItemId) return;
                      setSelectedItemId(activeSubtitleItemId);
                      setTab("Свойства");
                    }}
                  >
                    {activeSubtitle.text}
                    {subtitleSelected && (
                      <>
                        <span className="editor-sub-frame" aria-hidden="true" />
                        <span className="editor-sub-handle editor-sub-handle-tl" aria-hidden="true" />
                        <span className="editor-sub-handle editor-sub-handle-tr" aria-hidden="true" />
                        <span className="editor-sub-handle editor-sub-handle-bl" aria-hidden="true" />
                        <span className="editor-sub-handle editor-sub-handle-br" aria-hidden="true" onPointerDown={beginSubtitleScale} />
                        <span className="editor-sub-rotate" aria-hidden="true"><span className="editor-sub-rotate-dot" /></span>
                        <span className="editor-sub-badge">{subtitleScalePct}% · {Math.round(subTransform.rotate)}°</span>
                      </>
                    )}
                  </span>
                </div>
              )}
            </div>
            {audioUrl && <audio ref={audioRef} src={audioUrl} preload="auto" />}
            {extraAudios.map((ex) => (
              <audio
                key={ex.id}
                ref={(el) => { extraAudioRefs.current[ex.id] = el; }}
                src={ex.src}
                preload="auto"
              />
            ))}
          </div>

          <div className="editor-player-bar">
            <div className="editor-timecode" aria-label="Позиция воспроизведения">
              <span className="editor-timecode-current">{fmtTimecode(playhead, fps, duration)}</span>
              <span className="editor-timecode-sep">/</span>
              <span className="editor-timecode-total">{fmtTimecode(duration, fps, duration)}</span>
            </div>
            <div className="editor-transport-group" role="group" aria-label="Транспорт">
              <button type="button" className="editor-transport-btn" title="В начало" aria-label="В начало" onClick={() => seekTo(0)}><IconSkipStart /></button>
              <button type="button" className="editor-transport-btn" title="Предыдущий кадр" aria-label="Предыдущий кадр" onClick={() => seekTo(playhead - 1 / fps)}><IconStepBack /></button>
              <button type="button" className="editor-transport-btn editor-transport-play" title={playing ? "Пауза" : "Играть"} aria-label={playing ? "Пауза" : "Играть"} onClick={handleTransportPlay}>{playing ? <IconPause /> : <IconPlay />}</button>
              <button type="button" className="editor-transport-btn" title="Следующий кадр" aria-label="Следующий кадр" onClick={() => seekTo(playhead + 1 / fps)}><IconStepForward /></button>
              <button type="button" className="editor-transport-btn" title="В конец" aria-label="В конец" onClick={() => seekTo(duration)}><IconSkipEnd /></button>
            </div>
            <div className="editor-player-extra">
              <button type="button" className={"btn btn-ghost btn-sm" + (proxyBusy ? " disabled" : "")} disabled={!trackId || proxyBusy || resolvingTrack} onClick={() => void handleBuildProxy()}>{proxyBusy ? "..." : "Proxy 540p"}</button>
              {renderedVideoUrl && (
                <button type="button" className={"btn btn-ghost btn-sm" + (previewMode === "render" ? " editor-tab-active" : "")} onClick={() => setPreviewMode((m) => m === "render" ? "timeline" : "render")}>
                  {previewMode === "render" ? "Рендер ✓" : "Показать рендер"}
                </button>
              )}
              {audioUrl && <span className="editor-audio-note" title={audioUrl}>🔊</span>}
            </div>
            <input className="editor-seek" aria-label="Перемотка" type="range" min={0} max={duration} step={0.01} value={Math.min(playhead, duration)} onChange={(e) => seekTo(Number(e.target.value))} />
          </div>
          {proxyNotice && <div className="editor-lrc-notice">{proxyNotice}</div>}
          {proxyError && <div className="editor-lrc-error" role="alert">{proxyError}</div>}
          {ctxMenu && (
            <div
              style={{position:'fixed', left:ctxMenu.x, top:ctxMenu.y, zIndex:9999, background:'#1f2937', color:'#fff', border:'1px solid rgba(255,255,255,.15)', borderRadius:8, padding:6, minWidth:180, boxShadow:'0 8px 24px rgba(0,0,0,.35)'}}
              onClick={(e)=>e.stopPropagation()}
              onContextMenu={(e)=>e.preventDefault()}
            >
              {[
                ...(selectedItemsNow.length > 1
                  ? [
                      {label:`Duplicate selected (${selectedItemsNow.length})`, action: () => { void duplicateSelectedItems(); }},
                      {label:`Delete selected (${selectedItemsNow.length})`, action: () => { void deleteSelectedItems(); }},
                      {label:`Copy selected (${selectedItemsNow.length})`, action: () => { copySelectedItem(); }},
                    ]
                  : [
                      {label:'Split (Playhead)', action: () => { void splitSelectedAtPlayhead(); }},
                      {label:'Duplicate', action: () => { void duplicateSelectedItems(); }},
                      {label:'Delete', action: () => { void deleteSelectedItems(); }},
                    ]),
                {label:'Select all (Ctrl+A)', action: selectAllTimelineItems},
                ...(selectedItemsNow.length > 0 ? [{label:'Clear selection (Esc)', action: clearItemSelection}] : []),
                {label: rippleDrag ? 'Ripple: ON' : 'Ripple: OFF', action: () => { setRippleDrag((v)=>!v); }},
              ].map((it) => (
                <button key={it.label} type="button" style={{display:'block', width:'100%', textAlign:'left', background:'transparent', color:'#fff', border:'none', padding:'8px 10px', cursor:'pointer'}}
                  onClick={() => { setCtxMenu(null); it.action(); }}>
                  {it.label}
                </button>
              ))}
            </div>
          )}
          {dropNotice && <div className="editor-lrc-notice">{dropNotice}</div>}
        </section>

        <aside className="editor-right" aria-label="Инспектор">
          <div className="editor-tabs" role="tablist">
            {INSPECTOR_TABS.map((item) => (
              <button key={item} type="button" role="tab" aria-selected={tab === item}
                className={`editor-tab${tab === item ? " editor-tab-active" : ""}`} onClick={() => setTab(item)}>{item}</button>
            ))}
          </div>
          <div className="editor-inspector-body">
            {tab === "Свойства" && (
              <div className="editor-inspector-block">
                <div className="editor-section-title">Свойства элемента</div>
                {selectedItem ? (
                  <div className="editor-props">
                    <label className="editor-prop-row"><span>Тип</span><input value={selectedItem.kind} readOnly /></label>
                    <label className="editor-prop-row"><span>Название</span><input value={selectedItem.label} readOnly /></label>
                    <label className="editor-prop-row"><span>Начало (с)</span>
                      <input type="number" step="0.05" min={0} max={duration}
                        value={selectedItem.start.toFixed(2)}
                        onChange={(e) => {
                          const v = clamp(Number(e.target.value || 0), 0, Math.max(0, selectedItem.end - 0.1));
                          if (selectedItem.kind === "subtitle" && selectedItem.subtitleIndex != null) {
                            const idx = selectedItem.subtitleIndex;
                            setPreview((prev) => { if (!prev) return prev; const evs=[...(prev.subtitle_events??[])]; const it=evs[idx]; if(!it) return prev; evs[idx] = {...it, start:v}; return {...prev, subtitle_events:evs}; });
                            scheduleSubtitleTimingPersist(idx);
                          }
                          if (selectedItem.kind === "video" && selectedItem.videoTrackIndex != null && selectedItem.videoSegmentIndex != null) {
                            setBundle((prev) => {
                              if (!prev) return prev;
                              const ti = selectedItem.videoTrackIndex!; const si = selectedItem.videoSegmentIndex!;
                              const vt = prev.edl.video_tracks?.[ti]; const seg = vt?.segments?.[si]; if (!vt || !seg) return prev;
                              const nextSeg = { ...seg, timeline_start: v, in: Math.max(0, seg.in + (v - seg.timeline_start)) };
                              const segs = [...vt.segments]; segs[si] = nextSeg; const vts=[...prev.edl.video_tracks]; vts[ti] = { ...vt, segments: segs };
                              const next = { ...prev, edl: { ...prev.edl, video_tracks: vts } }; bundleRef.current = next; return next;
                            });
                          }
                        }} />
                    </label>
                    <label className="editor-prop-row"><span>Конец (с)</span>
                      <input type="number" step="0.05" min={0} max={duration}
                        value={selectedItem.end.toFixed(2)}
                        onChange={(e) => {
                          const v = clamp(Number(e.target.value || 0), selectedItem.start + 0.1, duration);
                          if (selectedItem.kind === "subtitle" && selectedItem.subtitleIndex != null) {
                            const idx = selectedItem.subtitleIndex;
                            setPreview((prev) => { if (!prev) return prev; const evs=[...(prev.subtitle_events??[])]; const it=evs[idx]; if(!it) return prev; evs[idx] = {...it, end:v}; return {...prev, subtitle_events:evs}; });
                            scheduleSubtitleTimingPersist(idx);
                          }
                          if (selectedItem.kind === "video" && selectedItem.videoTrackIndex != null && selectedItem.videoSegmentIndex != null) {
                            setBundle((prev) => {
                              if (!prev) return prev;
                              const ti = selectedItem.videoTrackIndex!; const si = selectedItem.videoSegmentIndex!;
                              const vt = prev.edl.video_tracks?.[ti]; const seg = vt?.segments?.[si]; if (!vt || !seg) return prev;
                              const nextSeg = { ...seg, timeline_end: v, out: Math.max(seg.in + 0.1, seg.out + (v - seg.timeline_end)) };
                              const segs = [...vt.segments]; segs[si] = nextSeg; const vts=[...prev.edl.video_tracks]; vts[ti] = { ...vt, segments: segs };
                              const next = { ...prev, edl: { ...prev.edl, video_tracks: vts } }; bundleRef.current = next; return next;
                            });
                          }
                        }} />
                    </label>
                    <label className="editor-prop-row"><span>Дорожка</span>
                      <select value={selectedItem.trackId} onChange={(e) => setItemTrackMap((m) => ({ ...m, [selectedItem.id]: e.target.value }))}>
                        {tracks.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                      </select>
                    </label>
                    {selectedItem.kind === "subtitle" && (
                      <>
                        <label className="editor-prop-row"><span>Sub X</span>
                          <input type="number" step="1" value={Math.round(subTransform.x)} onChange={(e) => {
                            const next = { ...subTransformRef.current, x: Number(e.target.value || 0) };
                            setSubTransform(next); void persistSubtitleTransform(next);
                          }} />
                        </label>
                        <label className="editor-prop-row"><span>Sub Y</span>
                          <input type="number" step="1" value={Math.round(subTransform.y)} onChange={(e) => {
                            const next = { ...subTransformRef.current, y: Number(e.target.value || 0) };
                            setSubTransform(next); void persistSubtitleTransform(next);
                          }} />
                        </label>
                        <label className="editor-prop-row"><span>Sub Scale</span>
                          <input type="number" step="0.05" min={0.2} max={4} value={Number(subTransform.scale).toFixed(2)} onChange={(e) => {
                            const next = { ...subTransformRef.current, scale: clamp(Number(e.target.value || 1), 0.2, 4) };
                            setSubTransform(next); void persistSubtitleTransform(next);
                          }} />
                        </label>
                        <label className="editor-prop-row"><span>Sub Rotate</span>
                          <input type="number" step="1" min={-180} max={180} value={Math.round(subTransform.rotate)} onChange={(e) => {
                            const next = { ...subTransformRef.current, rotate: clamp(Number(e.target.value || 0), -180, 180) };
                            setSubTransform(next); void persistSubtitleTransform(next);
                          }} />
                        </label>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => { const next = { x:0,y:0,scale:1,rotate:0 }; setSubTransform(next); void persistSubtitleTransform(next); }}>Сбросить transform субтитров</button>
                      </>
                    )}
                    {selectedItem.kind === "video" && selectedItem.videoTrackIndex != null && selectedItem.videoSegmentIndex != null && (
                      <>
                        <label className="editor-prop-row"><span>Opacity</span>
                          <input type="number" step="0.05" min={0} max={1}
                            value={Number((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.opacity ?? 1).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 0), 0, 1);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const ti = selectedItem.videoTrackIndex!; const si = selectedItem.videoSegmentIndex!;
                                const vt = prev.edl.video_tracks?.[ti]; const seg = vt?.segments?.[si]; if (!vt || !seg) return prev;
                                const segs = [...vt.segments]; segs[si] = { ...seg, opacity: v } as any;
                                const vts=[...prev.edl.video_tracks]; vts[ti] = { ...vt, segments: segs };
                                const next = { ...prev, edl: { ...prev.edl, video_tracks: vts } }; bundleRef.current = next; return next;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Speed</span>
                          <input type="number" step="0.1" min={0.25} max={4}
                            value={Number((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.speed ?? 1).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 1), 0.25, 4);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const ti = selectedItem.videoTrackIndex!; const si = selectedItem.videoSegmentIndex!;
                                const vt = prev.edl.video_tracks?.[ti]; const seg: any = vt?.segments?.[si]; if (!vt || !seg) return prev;
                                const dur = Math.max(0.1, (Number(seg.out) - Number(seg.in)) / v);
                                const segs = [...vt.segments]; segs[si] = { ...seg, speed: v, timeline_end: Number(seg.timeline_start) + dur };
                                const vts=[...prev.edl.video_tracks]; vts[ti] = { ...vt, segments: segs };
                                const next = { ...prev, edl: { ...prev.edl, video_tracks: vts } }; bundleRef.current = next; return next;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Zoom</span>
                          <input type="number" step="0.05" min={1} max={3}
                            value={Number(((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.zoom?.[0]) ?? 1).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 1), 1, 3);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const ti = selectedItem.videoTrackIndex!; const si = selectedItem.videoSegmentIndex!;
                                const vt = prev.edl.video_tracks?.[ti]; const seg: any = vt?.segments?.[si]; if (!vt || !seg) return prev;
                                const segs = [...vt.segments]; segs[si] = { ...seg, zoom: [v, v] } as any;
                                const vts=[...prev.edl.video_tracks]; vts[ti] = { ...vt, segments: segs };
                                const next = { ...prev, edl: { ...prev.edl, video_tracks: vts } }; bundleRef.current = next; return next;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Transition</span>
                          <select
                            value={String((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.transition ?? "cut")}
                            onChange={(e) => {
                              const v = e.target.value as any;
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const ti = selectedItem.videoTrackIndex!; const si = selectedItem.videoSegmentIndex!;
                                const vt = prev.edl.video_tracks?.[ti]; const seg: any = vt?.segments?.[si]; if (!vt || !seg) return prev;
                                const segs = [...vt.segments]; segs[si] = { ...seg, transition: v };
                                const vts=[...prev.edl.video_tracks]; vts[ti] = { ...vt, segments: segs };
                                const next = { ...prev, edl: { ...prev.edl, video_tracks: vts } }; bundleRef.current = next; return next;
                              });
                            }}>
                            <option value="cut">cut</option>
                            <option value="fade">fade</option>
                            <option value="wipe">wipe</option>
                          </select>
                        </label>
                        <label className="editor-prop-row"><span>Pos X</span>
                          <input type="number" step="1" value={Number((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.pos_x ?? 0)}
                            onChange={(e) => {
                              const v = Number(e.target.value || 0);
                              setBundle((prev) => { if (!prev) return prev; const ti=selectedItem.videoTrackIndex!; const si=selectedItem.videoSegmentIndex!; const vt=prev.edl.video_tracks?.[ti]; const seg:any=vt?.segments?.[si]; if(!vt||!seg) return prev; const segs=[...vt.segments]; segs[si]={...seg,pos_x:v}; const vts=[...prev.edl.video_tracks]; vts[ti]={...vt,segments:segs}; const next={...prev,edl:{...prev.edl,video_tracks:vts}}; bundleRef.current=next; return next; });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Pos Y</span>
                          <input type="number" step="1" value={Number((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.pos_y ?? 0)}
                            onChange={(e) => {
                              const v = Number(e.target.value || 0);
                              setBundle((prev) => { if (!prev) return prev; const ti=selectedItem.videoTrackIndex!; const si=selectedItem.videoSegmentIndex!; const vt=prev.edl.video_tracks?.[ti]; const seg:any=vt?.segments?.[si]; if(!vt||!seg) return prev; const segs=[...vt.segments]; segs[si]={...seg,pos_y:v}; const vts=[...prev.edl.video_tracks]; vts[ti]={...vt,segments:segs}; const next={...prev,edl:{...prev.edl,video_tracks:vts}}; bundleRef.current=next; return next; });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Scale</span>
                          <input type="number" step="0.05" min={0.1} max={4} value={Number((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.scale ?? 1).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 1), 0.1, 4);
                              setBundle((prev) => { if (!prev) return prev; const ti=selectedItem.videoTrackIndex!; const si=selectedItem.videoSegmentIndex!; const vt=prev.edl.video_tracks?.[ti]; const seg:any=vt?.segments?.[si]; if(!vt||!seg) return prev; const segs=[...vt.segments]; segs[si]={...seg,scale:v}; const vts=[...prev.edl.video_tracks]; vts[ti]={...vt,segments:segs}; const next={...prev,edl:{...prev.edl,video_tracks:vts}}; bundleRef.current=next; return next; });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Rotate</span>
                          <input type="number" step="1" min={-180} max={180} value={Number((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.rotation ?? 0).toFixed(0)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 0), -180, 180);
                              setBundle((prev) => { if (!prev) return prev; const ti=selectedItem.videoTrackIndex!; const si=selectedItem.videoSegmentIndex!; const vt=prev.edl.video_tracks?.[ti]; const seg:any=vt?.segments?.[si]; if(!vt||!seg) return prev; const segs=[...vt.segments]; segs[si]={...seg,rotation:v}; const vts=[...prev.edl.video_tracks]; vts[ti]={...vt,segments:segs}; const next={...prev,edl:{...prev.edl,video_tracks:vts}}; bundleRef.current=next; return next; });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Crop T/B</span>
                          <div style={{display:"flex",gap:4}}>
                            <input type="number" step="1" min={0} max={45} value={Number((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.crop_top ?? 0)} onChange={(e)=>{ const v=clamp(Number(e.target.value||0),0,45); setBundle((prev)=>{ if(!prev) return prev; const ti=selectedItem.videoTrackIndex!; const si=selectedItem.videoSegmentIndex!; const vt=prev.edl.video_tracks?.[ti]; const seg:any=vt?.segments?.[si]; if(!vt||!seg) return prev; const segs=[...vt.segments]; segs[si]={...seg,crop_top:v}; const vts=[...prev.edl.video_tracks]; vts[ti]={...vt,segments:segs}; const next={...prev,edl:{...prev.edl,video_tracks:vts}}; bundleRef.current=next; return next; }); }} />
                            <input type="number" step="1" min={0} max={45} value={Number((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.crop_bottom ?? 0)} onChange={(e)=>{ const v=clamp(Number(e.target.value||0),0,45); setBundle((prev)=>{ if(!prev) return prev; const ti=selectedItem.videoTrackIndex!; const si=selectedItem.videoSegmentIndex!; const vt=prev.edl.video_tracks?.[ti]; const seg:any=vt?.segments?.[si]; if(!vt||!seg) return prev; const segs=[...vt.segments]; segs[si]={...seg,crop_bottom:v}; const vts=[...prev.edl.video_tracks]; vts[ti]={...vt,segments:segs}; const next={...prev,edl:{...prev.edl,video_tracks:vts}}; bundleRef.current=next; return next; }); }} />
                          </div>
                        </label>
                        <label className="editor-prop-row"><span>Crop L/R</span>
                          <div style={{display:"flex",gap:4}}>
                            <input type="number" step="1" min={0} max={45} value={Number((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.crop_left ?? 0)} onChange={(e)=>{ const v=clamp(Number(e.target.value||0),0,45); setBundle((prev)=>{ if(!prev) return prev; const ti=selectedItem.videoTrackIndex!; const si=selectedItem.videoSegmentIndex!; const vt=prev.edl.video_tracks?.[ti]; const seg:any=vt?.segments?.[si]; if(!vt||!seg) return prev; const segs=[...vt.segments]; segs[si]={...seg,crop_left:v}; const vts=[...prev.edl.video_tracks]; vts[ti]={...vt,segments:segs}; const next={...prev,edl:{...prev.edl,video_tracks:vts}}; bundleRef.current=next; return next; }); }} />
                            <input type="number" step="1" min={0} max={45} value={Number((bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex]?.segments?.[selectedItem.videoSegmentIndex] as any)?.crop_right ?? 0)} onChange={(e)=>{ const v=clamp(Number(e.target.value||0),0,45); setBundle((prev)=>{ if(!prev) return prev; const ti=selectedItem.videoTrackIndex!; const si=selectedItem.videoSegmentIndex!; const vt=prev.edl.video_tracks?.[ti]; const seg:any=vt?.segments?.[si]; if(!vt||!seg) return prev; const segs=[...vt.segments]; segs[si]={...seg,crop_right:v}; const vts=[...prev.edl.video_tracks]; vts[ti]={...vt,segments:segs}; const next={...prev,edl:{...prev.edl,video_tracks:vts}}; bundleRef.current=next; return next; }); }} />
                          </div>
                        </label>
                        {(() => {
                          const seg: any = bundle?.edl.video_tracks?.[selectedItem.videoTrackIndex!]?.segments?.[selectedItem.videoSegmentIndex!];
                          if (!seg) return null;
                          const keyframes = ((seg.keyframes ?? []) as VideoKeyframe[]);
                          const segDur = Math.max(0.1, Number(seg.timeline_end ?? 0) - Number(seg.timeline_start ?? 0));
                          return (
                            <div style={{ borderTop: "1px solid rgba(255,255,255,.12)", marginTop: 8, paddingTop: 8 }}>
                              <div className="editor-section-title" style={{ marginTop: 0 }}>Keyframes</div>
                              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 6 }}>
                                <button type="button" className="btn btn-ghost btn-sm" onClick={addKeyframeAtPlayhead}>+ Ключ в playhead</button>
                                <button type="button" className="btn btn-ghost btn-sm" disabled={keyframes.length === 0} onClick={() => { const ctx = getSelectedVideoKeyframeContext(); if (ctx) replaceSegmentKeyframes(ctx.ti, ctx.si, []); }}>Очистить</button>
                              </div>
                              {keyframes.length === 0 && (
                                <p className="editor-placeholder" style={{ margin: "4px 0 8px", fontSize: 11 }}>Нет ключей: используются статические значения. Поставьте playhead и добавьте ключ.</p>
                              )}
                              {keyframes.map((kf, kfIndex) => (
                                <div key={kfIndex} style={{ border: "1px solid rgba(255,255,255,.12)", borderRadius: 6, padding: 6, marginBottom: 6 }}>
                                  <div style={{ display: "flex", alignItems: "center", gap: 4, marginBottom: 4 }}>
                                    <button type="button" className="btn btn-ghost btn-sm" title="Перейти к ключу" onClick={() => seekTo(Number(seg.timeline_start ?? 0) + Number(kf.time ?? 0))}>→</button>
                                    <input type="number" step="0.05" min={0} max={segDur} value={Number(kf.time ?? 0)} aria-label="Время ключа" style={{ width: 58 }}
                                      onChange={(e) => updateSegmentKeyframe(kfIndex, { time: clamp(Number(e.target.value || 0), 0, segDur) })} />
                                    <span style={{ fontSize: 11 }}>с</span>
                                    <span style={{ flex: 1 }} />
                                    <button type="button" className="btn btn-ghost btn-sm" title="Удалить ключ" onClick={() => removeSegmentKeyframe(kfIndex)}>×</button>
                                  </div>
                                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 4 }}>
                                    <label className="editor-prop-row"><span>O</span><input type="number" step="0.05" min={0} max={1} value={Number(kf.opacity ?? seg.opacity ?? 1).toFixed(2)} onChange={(e) => updateSegmentKeyframe(kfIndex, { opacity: clamp(Number(e.target.value || 0), 0, 1) })} /></label>
                                    <label className="editor-prop-row"><span>S</span><input type="number" step="0.05" min={0.1} max={4} value={Number(kf.scale ?? seg.scale ?? 1).toFixed(2)} onChange={(e) => updateSegmentKeyframe(kfIndex, { scale: clamp(Number(e.target.value || 1), 0.1, 4) })} /></label>
                                    <label className="editor-prop-row"><span>X</span><input type="number" step="1" value={Number(kf.pos_x ?? seg.pos_x ?? 0)} onChange={(e) => updateSegmentKeyframe(kfIndex, { pos_x: Number(e.target.value || 0) })} /></label>
                                    <label className="editor-prop-row"><span>Y</span><input type="number" step="1" value={Number(kf.pos_y ?? seg.pos_y ?? 0)} onChange={(e) => updateSegmentKeyframe(kfIndex, { pos_y: Number(e.target.value || 0) })} /></label>
                                    <label className="editor-prop-row"><span>R</span><input type="number" step="1" min={-180} max={180} value={Number(kf.rotation ?? seg.rotation ?? 0)} onChange={(e) => updateSegmentKeyframe(kfIndex, { rotation: clamp(Number(e.target.value || 0), -180, 180) })} /></label>
                                  </div>
                                </div>
                              ))}
                            </div>
                          );
                        })()}
                                                <button type="button" className="btn btn-ghost btn-sm" onClick={async () => {
                          if (!trackId || !bundleRef.current?.edl) return;
                          try { await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl)); setDropNotice("Изменения сегмента сохранены."); onChanged?.(); refresh(); }
                          catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
                        }}>Сохранить сегмент</button>
                      </>
                    )}
                    {selectedItem.kind === "video" && String(selectedItem.id).startsWith("fx-") && (
                      <>
                        <label className="editor-prop-row"><span>FX name</span>
                          <input value={String((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.name) ?? selectedItem.label)}
                            onChange={(e) => {
                              const name = e.target.value;
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                                const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                                if (!overlays[idx]) return prev;
                                overlays[idx] = { ...overlays[idx], name };
                                const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                                bundleRef.current = next as any; return next as any;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Opacity</span>
                          <input type="number" step="0.05" min={0} max={1}
                            value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.opacity) ?? 1).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 0), 0, 1);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                                const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                                if (!overlays[idx]) return prev;
                                overlays[idx] = { ...overlays[idx], opacity: v };
                                const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                                bundleRef.current = next as any; return next as any;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Scale</span>
                          <input type="number" step="0.05" min={0.1} max={3}
                            value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.scale) ?? 1).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 1), 0.1, 3);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                                const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                                if (!overlays[idx]) return prev;
                                overlays[idx] = { ...overlays[idx], scale: v };
                                const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                                bundleRef.current = next as any; return next as any;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>X</span>
                          <input type="number" step="1" value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.x) ?? 0)}
                            onChange={(e) => {
                              const v = Number(e.target.value || 0);
                              setBundle((prev) => { if (!prev) return prev; const overlays=[...((((prev.edl as any).overlays ?? []) as any[]))]; const idx=Number((selectedItem.payload as any)?.overlayIndex ?? 0); if(!overlays[idx]) return prev; overlays[idx]={...overlays[idx], x:v}; const next={...prev, edl:{...(prev.edl as any), overlays} as any}; bundleRef.current=next as any; return next as any; });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Y</span>
                          <input type="number" step="1" value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.y) ?? 0)}
                            onChange={(e) => {
                              const v = Number(e.target.value || 0);
                              setBundle((prev) => { if (!prev) return prev; const overlays=[...((((prev.edl as any).overlays ?? []) as any[]))]; const idx=Number((selectedItem.payload as any)?.overlayIndex ?? 0); if(!overlays[idx]) return prev; overlays[idx]={...overlays[idx], y:v}; const next={...prev, edl:{...(prev.edl as any), overlays} as any}; bundleRef.current=next as any; return next as any; });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Rotation</span>
                          <input type="number" step="1" value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.rotation) ?? 0)}
                            onChange={(e) => {
                              const v = Number(e.target.value || 0);
                              setBundle((prev) => { if (!prev) return prev; const overlays=[...((((prev.edl as any).overlays ?? []) as any[]))]; const idx=Number((selectedItem.payload as any)?.overlayIndex ?? 0); if(!overlays[idx]) return prev; overlays[idx]={...overlays[idx], rotation:v}; const next={...prev, edl:{...(prev.edl as any), overlays} as any}; bundleRef.current=next as any; return next as any; });
                            }} />
                        </label>
                                                <button type="button" className="btn btn-ghost btn-sm" onClick={() => {
                          setBundle((prev) => {
                            if (!prev) return prev;
                            const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                            const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                            if (!overlays[idx]) return prev;
                            overlays[idx] = { ...overlays[idx], x: 0, y: 0, rotation: 0, scale: 1, opacity: 1 };
                            const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                            bundleRef.current = next as any; return next as any;
                          });
                        }}>Сбросить FX transform</button>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={async () => {
                          if (!trackId || !bundleRef.current?.edl) return;
                          try { await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl)); setDropNotice("FX сохранён."); onChanged?.(); refresh(); }
                          catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
                        }}>Сохранить FX</button>
                      </>
                    )}
                    {selectedItem.kind === "audio" && (
                      <>
                        <label className="editor-prop-row"><span>Gain (dB)</span>
                          <input type="number" step="0.5" min={-60} max={12}
                            value={gainToDb(getAudioVolume(selectedItem)).toFixed(1)}
                            onChange={(e) => {
                              const db = clamp(Number(e.target.value || 0), -60, 12);
                              setAudioVolumeLocal(selectedItem, dbToGain(db));
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Fade in (s)</span>
                          <input type="number" step="0.1" min={0} max={10}
                            value={Number(((selectedItem.id === 'a-primary' ? (bundle?.edl as any)?.audio : (bundle?.edl as any)?.audio_tracks?.[Number(String(selectedItem.id).replace('a-extra-',''))])?.fade_in) ?? 0).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 0), 0, 10);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                if (selectedItem.id === 'a-primary') {
                                  const next = { ...prev, edl: { ...prev.edl, audio: { ...prev.edl.audio, fade_in: v } as any } as any };
                                  bundleRef.current = next as any; return next as any;
                                }
                                const idxA = Number(String(selectedItem.id).replace('a-extra-',''));
                                const tracks = [ ...((((prev.edl as any).audio_tracks ?? []) as any[])) ];
                                if (!tracks[idxA]) return prev;
                                tracks[idxA] = { ...tracks[idxA], fade_in: v };
                                const next = { ...prev, edl: { ...(prev.edl as any), audio_tracks: tracks } as any };
                                bundleRef.current = next as any; return next as any;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Fade out (s)</span>
                          <input type="number" step="0.1" min={0} max={10}
                            value={Number(((selectedItem.id === 'a-primary' ? (bundle?.edl as any)?.audio : (bundle?.edl as any)?.audio_tracks?.[Number(String(selectedItem.id).replace('a-extra-',''))])?.fade_out) ?? 0).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 0), 0, 10);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                if (selectedItem.id === 'a-primary') {
                                  const next = { ...prev, edl: { ...prev.edl, audio: { ...prev.edl.audio, fade_out: v } as any } as any };
                                  bundleRef.current = next as any; return next as any;
                                }
                                const idxA = Number(String(selectedItem.id).replace('a-extra-',''));
                                const tracks = [ ...((((prev.edl as any).audio_tracks ?? []) as any[])) ];
                                if (!tracks[idxA]) return prev;
                                tracks[idxA] = { ...tracks[idxA], fade_out: v };
                                const next = { ...prev, edl: { ...(prev.edl as any), audio_tracks: tracks } as any };
                                bundleRef.current = next as any; return next as any;
                              });
                            }} />
                        </label>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={async () => {
                          if (!trackId || !bundleRef.current?.edl) return;
                          try { await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl)); setDropNotice("Audio сохранён."); onChanged?.(); refresh(); }
                          catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
                        }}>Сохранить audio</button>
                      </>
                    )}
                    {selectedItem.kind === "video" && String(selectedItem.id).startsWith("fx-") && (
                      <>
                        <label className="editor-prop-row"><span>FX name</span>
                          <input value={String((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.name) ?? selectedItem.label)}
                            onChange={(e) => {
                              const name = e.target.value;
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                                const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                                if (!overlays[idx]) return prev;
                                overlays[idx] = { ...overlays[idx], name };
                                const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                                bundleRef.current = next as any; return next as any;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Opacity</span>
                          <input type="number" step="0.05" min={0} max={1}
                            value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.opacity) ?? 1).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 0), 0, 1);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                                const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                                if (!overlays[idx]) return prev;
                                overlays[idx] = { ...overlays[idx], opacity: v };
                                const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                                bundleRef.current = next as any; return next as any;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Scale</span>
                          <input type="number" step="0.05" min={0.1} max={3}
                            value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.scale) ?? 1).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 1), 0.1, 3);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                                const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                                if (!overlays[idx]) return prev;
                                overlays[idx] = { ...overlays[idx], scale: v };
                                const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                                bundleRef.current = next as any; return next as any;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>X</span>
                          <input type="number" step="1" value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.x) ?? 0)}
                            onChange={(e) => {
                              const v = Number(e.target.value || 0);
                              setBundle((prev) => { if (!prev) return prev; const overlays=[...((((prev.edl as any).overlays ?? []) as any[]))]; const idx=Number((selectedItem.payload as any)?.overlayIndex ?? 0); if(!overlays[idx]) return prev; overlays[idx]={...overlays[idx], x:v}; const next={...prev, edl:{...(prev.edl as any), overlays} as any}; bundleRef.current=next as any; return next as any; });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Y</span>
                          <input type="number" step="1" value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.y) ?? 0)}
                            onChange={(e) => {
                              const v = Number(e.target.value || 0);
                              setBundle((prev) => { if (!prev) return prev; const overlays=[...((((prev.edl as any).overlays ?? []) as any[]))]; const idx=Number((selectedItem.payload as any)?.overlayIndex ?? 0); if(!overlays[idx]) return prev; overlays[idx]={...overlays[idx], y:v}; const next={...prev, edl:{...(prev.edl as any), overlays} as any}; bundleRef.current=next as any; return next as any; });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Rotation</span>
                          <input type="number" step="1" value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.rotation) ?? 0)}
                            onChange={(e) => {
                              const v = Number(e.target.value || 0);
                              setBundle((prev) => { if (!prev) return prev; const overlays=[...((((prev.edl as any).overlays ?? []) as any[]))]; const idx=Number((selectedItem.payload as any)?.overlayIndex ?? 0); if(!overlays[idx]) return prev; overlays[idx]={...overlays[idx], rotation:v}; const next={...prev, edl:{...(prev.edl as any), overlays} as any}; bundleRef.current=next as any; return next as any; });
                            }} />
                        </label>
                                                <button type="button" className="btn btn-ghost btn-sm" onClick={() => {
                          setBundle((prev) => {
                            if (!prev) return prev;
                            const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                            const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                            if (!overlays[idx]) return prev;
                            overlays[idx] = { ...overlays[idx], x: 0, y: 0, rotation: 0, scale: 1, opacity: 1 };
                            const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                            bundleRef.current = next as any; return next as any;
                          });
                        }}>Сбросить FX transform</button>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={async () => {
                          if (!trackId || !bundleRef.current?.edl) return;
                          try { await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl)); setDropNotice("FX сохранён."); onChanged?.(); refresh(); }
                          catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
                        }}>Сохранить FX</button>
                      </>
                    )}
                    {selectedItem.kind === "audio" && (
                      <>
                        <label className="editor-prop-row"><span>Fade in (с)</span>
                          <input type="number" step="0.05" min={0} max={30}
                            value={Number((selectedItem.id === 'a-main' ? bundle?.edl?.audio?.fade_in : (bundle?.edl?.audio_tracks ?? [])[parseInt(selectedItem.id.replace('a-extra-',''),10)]?.fade_in) ?? 0).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 0), 0, 30);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                if (selectedItem.id === 'a-main') { const next = { ...prev, edl: { ...prev.edl, audio: { ...prev.edl.audio, fade_in: v } } }; bundleRef.current = next; return next; }
                                if (selectedItem.id.startsWith('a-extra-')) { const idx = parseInt(selectedItem.id.replace('a-extra-',''),10); const arr=[...(prev.edl.audio_tracks ?? [])]; if(!arr[idx]) return prev; arr[idx] = { ...arr[idx], fade_in: v }; const next = { ...prev, edl: { ...prev.edl, audio_tracks: arr } }; bundleRef.current = next; return next; }
                                return prev;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Fade out (с)</span>
                          <input type="number" step="0.05" min={0} max={30}
                            value={Number((selectedItem.id === 'a-main' ? bundle?.edl?.audio?.fade_out : (bundle?.edl?.audio_tracks ?? [])[parseInt(selectedItem.id.replace('a-extra-',''),10)]?.fade_out) ?? 0).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 0), 0, 30);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                if (selectedItem.id === 'a-main') { const next = { ...prev, edl: { ...prev.edl, audio: { ...prev.edl.audio, fade_out: v } } }; bundleRef.current = next; return next; }
                                if (selectedItem.id.startsWith('a-extra-')) { const idx = parseInt(selectedItem.id.replace('a-extra-',''),10); const arr=[...(prev.edl.audio_tracks ?? [])]; if(!arr[idx]) return prev; arr[idx] = { ...arr[idx], fade_out: v }; const next = { ...prev, edl: { ...prev.edl, audio_tracks: arr } }; bundleRef.current = next; return next; }
                                return prev;
                              });
                            }} />
                        </label>
                      </>
                    )}
                    {selectedItem.kind === "video" && String(selectedItem.id).startsWith("fx-") && (
                      <>
                        <label className="editor-prop-row"><span>FX name</span>
                          <input value={String((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.name) ?? selectedItem.label)}
                            onChange={(e) => {
                              const name = e.target.value;
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                                const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                                if (!overlays[idx]) return prev;
                                overlays[idx] = { ...overlays[idx], name };
                                const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                                bundleRef.current = next as any; return next as any;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Opacity</span>
                          <input type="number" step="0.05" min={0} max={1}
                            value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.opacity) ?? 1).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 0), 0, 1);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                                const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                                if (!overlays[idx]) return prev;
                                overlays[idx] = { ...overlays[idx], opacity: v };
                                const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                                bundleRef.current = next as any; return next as any;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Scale</span>
                          <input type="number" step="0.05" min={0.1} max={3}
                            value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.scale) ?? 1).toFixed(2)}
                            onChange={(e) => {
                              const v = clamp(Number(e.target.value || 1), 0.1, 3);
                              setBundle((prev) => {
                                if (!prev) return prev;
                                const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                                const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                                if (!overlays[idx]) return prev;
                                overlays[idx] = { ...overlays[idx], scale: v };
                                const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                                bundleRef.current = next as any; return next as any;
                              });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>X</span>
                          <input type="number" step="1" value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.x) ?? 0)}
                            onChange={(e) => {
                              const v = Number(e.target.value || 0);
                              setBundle((prev) => { if (!prev) return prev; const overlays=[...((((prev.edl as any).overlays ?? []) as any[]))]; const idx=Number((selectedItem.payload as any)?.overlayIndex ?? 0); if(!overlays[idx]) return prev; overlays[idx]={...overlays[idx], x:v}; const next={...prev, edl:{...(prev.edl as any), overlays} as any}; bundleRef.current=next as any; return next as any; });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Y</span>
                          <input type="number" step="1" value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.y) ?? 0)}
                            onChange={(e) => {
                              const v = Number(e.target.value || 0);
                              setBundle((prev) => { if (!prev) return prev; const overlays=[...((((prev.edl as any).overlays ?? []) as any[]))]; const idx=Number((selectedItem.payload as any)?.overlayIndex ?? 0); if(!overlays[idx]) return prev; overlays[idx]={...overlays[idx], y:v}; const next={...prev, edl:{...(prev.edl as any), overlays} as any}; bundleRef.current=next as any; return next as any; });
                            }} />
                        </label>
                        <label className="editor-prop-row"><span>Rotation</span>
                          <input type="number" step="1" value={Number((((bundle?.edl as any)?.overlays ?? [])[Number((selectedItem.payload as any)?.overlayIndex ?? 0)]?.rotation) ?? 0)}
                            onChange={(e) => {
                              const v = Number(e.target.value || 0);
                              setBundle((prev) => { if (!prev) return prev; const overlays=[...((((prev.edl as any).overlays ?? []) as any[]))]; const idx=Number((selectedItem.payload as any)?.overlayIndex ?? 0); if(!overlays[idx]) return prev; overlays[idx]={...overlays[idx], rotation:v}; const next={...prev, edl:{...(prev.edl as any), overlays} as any}; bundleRef.current=next as any; return next as any; });
                            }} />
                        </label>
                                                <button type="button" className="btn btn-ghost btn-sm" onClick={() => {
                          setBundle((prev) => {
                            if (!prev) return prev;
                            const overlays = [ ...((((prev.edl as any).overlays ?? []) as any[])) ];
                            const idx = Number((selectedItem.payload as any)?.overlayIndex ?? 0);
                            if (!overlays[idx]) return prev;
                            overlays[idx] = { ...overlays[idx], x: 0, y: 0, rotation: 0, scale: 1, opacity: 1 };
                            const next = { ...prev, edl: { ...(prev.edl as any), overlays } as any };
                            bundleRef.current = next as any; return next as any;
                          });
                        }}>Сбросить FX transform</button>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={async () => {
                          if (!trackId || !bundleRef.current?.edl) return;
                          try { await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl)); setDropNotice("FX сохранён."); onChanged?.(); refresh(); }
                          catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
                        }}>Сохранить FX</button>
                      </>
                    )}
                    {selectedItem.kind === "audio" && (
                      <button type="button" className="btn btn-ghost btn-sm" onClick={async () => {
                        if (!trackId || !bundleRef.current?.edl) return;
                        try { await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl)); setDropNotice("Аудио-настройки сохранены."); onChanged?.(); }
                        catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
                      }}>Сохранить аудио</button>
                    )}
                    {selectedItem.kind === "video" && selectedItem.assetId && (
                      <button type="button" className="btn btn-ghost btn-sm" onClick={async () => {
                        if (!trackId || !bundleRef.current?.edl) return;
                        const ti = selectedItem.videoTrackIndex ?? 0;
                        const si = selectedItem.videoSegmentIndex ?? -1;
                        const seg = bundleRef.current.edl.video_tracks?.[ti]?.segments?.[si];
                        if (!seg) { setDropNotice("Сегмент не найден."); return; }
                        const at = {
                          asset_id: selectedItem.assetId,
                          in: seg.in ?? 0,
                          out: seg.out ?? Math.max((seg.in ?? 0) + 0.1, (seg.in ?? 0) + (selectedItem.end - selectedItem.start)),
                          timeline_start: selectedItem.start,
                          timeline_end: selectedItem.end,
                          fade_in: 0,
                          fade_out: 0,
                          loudness_lufs: -14,
                          volume: 1,
                        } as any;
                        const next = { ...bundleRef.current, edl: { ...bundleRef.current.edl, audio_tracks: [...(bundleRef.current.edl.audio_tracks ?? []), at] } };
                        setBundle(next); bundleRef.current = next;
                        try { await ds.saveEdl(trackId, expandEdlToFit(next.edl)); setDropNotice("Аудио из видео добавлено как отдельная аудио-дорожка (можно настроить громкость/fade)." ); onChanged?.(); refresh(); }
                        catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
                      }}>Отделить аудио</button>
                    )}
                    {selectedItem.kind === "video" && (
                      <button type="button" className="btn btn-ghost btn-sm" onClick={async () => {
                        if (!trackId || !bundleRef.current?.edl) return;
                        try {
                          await ds.saveEdl(trackId, expandEdlToFit(bundleRef.current.edl));
                          setDropNotice("Тайминг видео-сегмента сохранён.");
                          onChanged?.();
                        } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось сохранить EDL"); }
                      }}>Сохранить тайминг видео</button>
                    )}
                    {selectedItem.assetId && <div className="editor-prop-row"><span>Asset</span><span style={{fontSize:11,opacity:.7,wordBreak:"break-all"}}>{selectedItem.assetId}</span></div>}
                  </div>
                ) : (
                  <p className="editor-placeholder">Выберите элемент на таймлайне, чтобы увидеть и изменить свойства.</p>
                )}
                <div className="editor-section-title" style={{marginTop:12}}>Проект</div>
                <dl className="editor-kv">
                  <div><dt>Разрешение</dt><dd>{width}×{height}</dd></div>
                  <div><dt>FPS</dt><dd>{manifest.settings.fps}</dd></div>
                  <div><dt>Длительность</dt><dd>{duration.toFixed(2)} с</dd></div>
                  <div><dt>EDL</dt><dd>{bundle ? `v${bundle.version}` : "нет"}</dd></div>
                </dl>
              </div>
            )}
            {tab === "Track" && (
              <div className="editor-inspector-block">
                <div className="editor-section-title">Track</div>
                <dl className="editor-kv">
                  <div><dt>BPM</dt><dd>{manifest.track?.bpm ?? "-"}</dd></div>
                  <div><dt>Key</dt><dd>{manifest.track?.key ?? "-"}</dd></div>
                  <div><dt>Genre</dt><dd>{manifest.track?.genre ?? "-"}</dd></div>
                  <div><dt>Mood</dt><dd>{manifest.track?.mood ?? "-"}</dd></div>
                </dl>
              </div>
            )}
            {tab === "Lyrics" && <LrcStudio projectId={projectId} manifest={manifest} onManifest={onManifest} onChanged={() => { refresh(); onChanged?.(); }} pendingTimelineNotice={pendingTimelineNotice} onRollbackPendingTimeline={() => { void (async () => { if (!trackId || !pendingLyricsRollbackRef.current) { setPendingTimelineNotice(null); return; } try { await saveTrackLyrics(trackId, pendingLyricsRollbackRef.current); pendingLyricsRollbackRef.current = null; setPendingTimelineNotice(null); refresh(); onChanged?.(); } catch (err) { setDropNotice(err instanceof Error ? err.message : "Не удалось откатить таймкоды"); } })(); }} />}
            {tab === "Style" && <StylePanel dataSource={ds} selectedPresetId={selectedPreset?.id ?? null} onSelectPreset={setSelectedPreset} refreshKey={refreshKey} onChanged={onChanged} />}
            {tab === "Footage" && <StoryboardPanel trackId={trackId} manifest={manifest} dataSource={ds} footage={footage} bundle={bundle} loading={edlLoading || resolvingTrack} error={edlError} onRefresh={refresh} onManifest={onManifest} onChanged={onChanged} />}
            {tab === "Render" && <RenderPanel queue={renderQueue} onOpenQa={() => setTab("QA")} />}
            {tab === "QA" && <QaPanel queue={renderQueue} dataSource={ds} onGotoTab={setTab} />}
            {tab === "Promo" && <PromoPanel trackId={trackId} dataSource={ds} onChanged={onChanged} onRefresh={refresh} />}
          </div>
        </aside>
      </div>

      <section className="editor-timeline editor-timeline-capcut" aria-label="Таймлайн">
        <div className="editor-timeline-tabs" role="tablist" aria-label="Вкладки таймлайна">
          <button type="button" role="tab" aria-selected="true" className="editor-timeline-tab is-active">
            <svg viewBox="0 0 20 20" width="13" height="13" aria-hidden="true"><rect x="3" y="5" width="14" height="10" rx="2" fill="none" stroke="currentColor" strokeWidth="1.5"/><path d="M3 9h14M7.5 9v6M12.5 9v6" fill="none" stroke="currentColor" strokeWidth="1.2"/></svg>
            Core
          </button>
          <button type="button" className="editor-timeline-add" title="Добавить дорожку" aria-label="Добавить дорожку" onClick={() => void addTrack()}>+</button>
        </div>
        <div className="editor-timeline-head">
          <div className="editor-timeline-head-left">
            <span className="editor-timeline-tab">Таймлайн</span>
            <span className="editor-stage-meta">{segments.length} видео · {events.length} субтитров · {fmtTime(duration)}</span>
            {selectedIds.length > 1 && (
              <span className="editor-selection-bar">
                <span className="editor-selection-count">Выбрано: {selectedIds.length}</span>
                <button type="button" className="editor-history-btn" onClick={() => void duplicateSelectedItems()} title="Дублировать выбранные" aria-label="Дублировать выбранные"><IconCopy /></button>
                <button type="button" className="editor-history-btn" onClick={() => void deleteSelectedItems()} title="Удалить выбранные" aria-label="Удалить выбранные"><IconTrash /></button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={clearItemSelection}>Снять</button>
              </span>
            )}
          </div>
          <div className="editor-timeline-head-right">
            <div className="editor-history-btns" role="group" aria-label="История изменений">
              <button type="button" className="editor-history-btn" title="Отменить (Ctrl+Z)" aria-label="Отменить" disabled={!canUndo} onClick={undo}>
                <svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true"><path d="M7.5 5 4 8.5 7.5 12" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"/><path d="M4.5 8.5h7a4 4 0 0 1 0 8H9" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"/></svg>
              </button>
              <button type="button" className="editor-history-btn" title="Повторить (Ctrl+Shift+Z)" aria-label="Повторить" disabled={!canRedo} onClick={redo}>
                <svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true"><path d="M12.5 5 16 8.5 12.5 12" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"/><path d="M15.5 8.5h-7a4 4 0 0 0 0 8H11" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"/></svg>
              </button>
            </div>
            <label className="editor-zoom-label">Масштаб
              <input type="range" min={30} max={220} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} />
            </label>
            <button type="button" className={"btn btn-ghost btn-sm" + (snapEnabled ? " editor-tab-active" : "")} onClick={() => setSnapEnabled((v) => !v)}>Snap {snapEnabled ? "ON" : "OFF"}</button>
            <button type="button" className={"btn btn-ghost btn-sm" + (rippleDrag ? " editor-tab-active" : "")} onClick={() => setRippleDrag((v) => !v)} title="При перемещении сдвигать соседние клипы">Ripple {rippleDrag ? "ON" : "OFF"}</button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => void insertSubtitleAtPlayhead()}>+ Субтитр</button>
            <button type="button" className="editor-history-btn" onClick={() => void splitSelectedItem()} disabled={!selectedItem} title="Разрезать по playhead (S)" aria-label="Разрезать">
              <IconScissors />
            </button>
            <button type="button" className="editor-history-btn" onClick={() => void duplicateSelectedItems()} disabled={!selectedItem && selectedIds.length === 0} title="Дублировать (Ctrl+D)" aria-label="Дублировать">
              <IconCopy />
            </button>
            <button type="button" className="editor-history-btn" onClick={() => void deleteSelectedItems()} disabled={!selectedItem && selectedIds.length === 0} title="Удалить (Delete)" aria-label="Удалить">
              <IconTrash />
            </button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => void addTrack()}>+ Дорожка</button>
          </div>
        </div>
        <div className="editor-timeline-scroll">
          <div className="editor-ruler" style={{ marginLeft: 120, width: Math.max(600, timelineDuration * zoom), position: 'relative', cursor: 'pointer' }} onPointerDown={beginRulerScrub}>
            {Array.from({ length: Math.max(1, Math.floor(timelineDuration / 2)) + 1 }, (_, i) => {
              const sec = i * 2;
              return <span key={i} style={{ left: sec * zoom, position: "absolute" }}>{fmtTime(sec)}</span>;
            })}
            <div className="editor-ruler-playhead" style={{ left: playhead * zoom }} aria-hidden="true" />
          </div>
          <div className="editor-tracks" style={{ width: Math.max(600, timelineDuration * zoom + 120) }}>
            {tracks.map((tr) => {
              const trackItems = items.filter((it) => it.trackId === tr.id);
              const trackKind = tr.id.startsWith('vtrack-') ? 'video' : tr.id.startsWith('atrack-') ? 'audio' : tr.id.startsWith('strack-') ? 'subtitle' : (trackItems[0]?.kind ?? 'generic');
              return (
                <div key={tr.id} className={"editor-track-row" + (tr.hidden ? " is-hidden" : "") + ` editor-track-kind-${trackKind}`}
                  onDragOver={(e) => { if (dragTrackRef.current) e.preventDefault(); }}
                  onDrop={() => {
                    const from = dragTrackRef.current;
                    dragTrackRef.current = null;
                    if (!from || from === tr.id) return;
                    setTracks((prev) => {
                      const arr = [...prev];
                      const fi = arr.findIndex((x) => x.id === from);
                      const ti = arr.findIndex((x) => x.id === tr.id);
                      if (fi < 0 || ti < 0) return prev;
                      const [m] = arr.splice(fi, 1);
                      arr.splice(ti, 0, m);
                      return arr;
                    });
                    // Persist video-track reorder in EDL when both are vtracks
                    const fm = from.match(/^vtrack-(\d+)$/);
                    const tm = tr.id.match(/^vtrack-(\d+)$/);
                    if (fm && tm && bundleRef.current?.edl && trackId) {
                      const fromIdx = parseInt(fm[1], 10);
                      const toIdx = parseInt(tm[1], 10);
                      const edl = bundleRef.current.edl;
                      if (fromIdx >= 0 && toIdx >= 0 && edl.video_tracks[fromIdx] && edl.video_tracks[toIdx] && fromIdx !== toIdx) {
                        const vts = [...edl.video_tracks];
                        const [moved] = vts.splice(fromIdx, 1);
                        vts.splice(toIdx, 0, moved);
                        const next = { ...bundleRef.current, edl: { ...edl, video_tracks: vts } };
                        setBundle(next); bundleRef.current = next;
                        void ds.saveEdl(trackId, expandEdlToFit(next.edl)).then(() => { setDropNotice('Порядок видео-дорожек сохранён.'); onChanged?.(); refresh(); }).catch(() => undefined);
                      }
                    }
                    // Persist extra audio track reorder
                    const fam = from.match(/^atrack-(\d+)$/);
                    const tam = tr.id.match(/^atrack-(\d+)$/);
                    if (fam && tam && bundleRef.current?.edl && trackId) {
                      const fromIdx = parseInt(fam[1], 10) - 1;
                      const toIdx = parseInt(tam[1], 10) - 1;
                      const arr = [...(bundleRef.current.edl.audio_tracks ?? [])];
                      if (fromIdx >= 0 && toIdx >= 0 && arr[fromIdx] && arr[toIdx] && fromIdx !== toIdx) {
                        const [moved] = arr.splice(fromIdx, 1);
                        arr.splice(toIdx, 0, moved);
                        const next = { ...bundleRef.current, edl: { ...bundleRef.current.edl, audio_tracks: arr } };
                        setBundle(next); bundleRef.current = next;
                        void ds.saveEdl(trackId, expandEdlToFit(next.edl)).then(() => { setDropNotice('Порядок аудио-дорожек сохранён.'); onChanged?.(); refresh(); }).catch(() => undefined);
                      }
                    }
                  }}
                >
                  <div className="editor-track-controls" draggable onDragStart={() => { dragTrackRef.current = tr.id; }} onDragEnd={() => { dragTrackRef.current = null; }}>
                    <span className="editor-track-name" title={tr.name} onDoubleClick={() => renameTrack(tr.id)} style={{cursor:'text'}}>{tr.name}</span>
                    <div className="editor-track-btns">
                      <button type="button" className={"editor-track-btn" + (tr.hidden ? " is-off" : "")} title={tr.hidden ? "Показать дорожку" : "Скрыть дорожку"} aria-label={tr.hidden ? "Показать дорожку" : "Скрыть дорожку"} aria-pressed={tr.hidden} onClick={() => toggleHide(tr.id)}>{tr.hidden ? <IconEyeOff /> : <IconEye />}</button>
                      <button type="button" className={"editor-track-btn" + (tr.muted ? " is-off" : "")} title={tr.muted ? "Включить звук" : "Заглушить дорожку"} aria-label={tr.muted ? "Включить звук" : "Заглушить дорожку"} aria-pressed={tr.muted} onClick={() => toggleMute(tr.id)}>{tr.muted ? <IconVolumeOff /> : <IconVolume />}</button>
                      <button type="button" className="editor-track-btn" title="Удалить дорожку" aria-label="Удалить дорожку" onClick={() => void deleteTrack(tr.id)}><IconTrash /></button>
                    </div>
                  </div>
                  <div
                    className="editor-track-lane"
                    data-track-id={tr.id}
                    style={{ width: Math.max(600, timelineDuration * zoom) }}
                    onDragOver={(e) => { e.preventDefault(); e.currentTarget.classList.add("drag-over"); }}
                    onDragLeave={(e) => e.currentTarget.classList.remove("drag-over")}
                    onDrop={(e) => void handleTimelineDrop(tr.id, e)}
                    onClick={(e) => {
                      if (dragItemRef.current) return;
                      const rect = (e.currentTarget as HTMLDivElement).getBoundingClientRect();
                      const t = ((e.clientX - rect.left) / Math.max(1, rect.width)) * timelineDuration;
                      startPlaybackAt(t);
                    }}
                  >
                    {trackItems.map((it) => {
                      const left = it.start * zoom;
                      const w = Math.max(8, (it.end - it.start) * zoom);
                      const selected = selectedIdSet.has(it.id);
                      const primarySelected = selectedItemId === it.id;
                      const vti = it.videoTrackIndex ?? 0;
                      const vsi = it.videoSegmentIndex ?? -1;
                      const seg = (it.kind === "video" && vsi >= 0) ? (videoTracks[vti]?.segments?.[vsi]) : undefined;
                      const src = seg ? (preview?.proxy_urls?.[seg.asset_id] || footage.find((f) => f.asset_id === seg.asset_id)?.stream_url || "") : "";
                      return (
                        <div
                          key={it.id}
                          className={`editor-clip editor-clip-${it.kind}${it.kind === "video" && vti > 0 ? " editor-clip-overlay" : ""}${selected ? " is-selected" : ""}${primarySelected ? " is-primary-selected" : ""}`}
                          style={{ left, width: w }}
                          title={it.label}
                          onPointerDown={(e) => {
                            if ((e.target as HTMLElement).closest(".editor-clip-handle, .editor-audio-volume-handle")) return;
                            onItemPointerDown(e, it, "move");
                          }}
                          onPointerMove={onItemPointerMove}
                          onPointerUp={(e) => void onItemPointerUp(e)}
                          onClick={(e) => { e.stopPropagation(); setTab("Свойства"); }}
                          onContextMenu={(e) => {
                            e.preventDefault();
                            e.stopPropagation();
                            if (selectedIdSet.has(it.id)) setSelectedItemIdState(it.id);
                            else setSelectedItemId(it.id);
                            setCtxMenu({ x: e.clientX, y: e.clientY, itemId: it.id });
                          }}
                        >
                          {!(it.kind === "audio" && it.id === "a-main") && (
                            <span className="editor-clip-handle editor-clip-handle-l" title={it.kind === "audio" && it.id.startsWith("a-extra-") ? "Потяните, чтобы обрезать начало (in)" : undefined} onPointerDown={(e) => { e.stopPropagation(); onItemPointerDown(e, it, "resize-l"); }} onPointerMove={onItemPointerMove} onPointerUp={(e) => void onItemPointerUp(e)} />
                          )}
                          <span className="editor-clip-label">{it.label}</span>
                          {it.kind === "video" && seg && (seg.keyframes?.length ?? 0) > 0 && (
                            <div style={{ position: "absolute", inset: 0, pointerEvents: "none", zIndex: 4 }} aria-hidden="true">
                              {(seg.keyframes ?? []).map((kf, kfIndex) => (
                                <span
                                  key={kfIndex}
                                  title={`Keyframe ${Number(kf.time ?? 0).toFixed(2)} с`}
                                  style={{
                                    position: "absolute",
                                    left: `${clamp(Number(kf.time ?? 0) / Math.max(0.1, it.end - it.start), 0, 1) * 100}%`,
                                    top: 3,
                                    width: 7,
                                    height: 7,
                                    background: "#fbbf24",
                                    transform: "translateX(-50%) rotate(45deg)",
                                    border: "1px solid #111",
                                  }}
                                />
                              ))}
                            </div>
                          )}
                          {it.kind === "video" && vti > 0 && <span className="editor-clip-fx" title="Overlay / эффект-дорожка">fx</span>}
                          {it.kind === "video" && seg && <VideoFilmstrip src={src} assetId={seg.asset_id} inSec={seg.in ?? 0} outSec={seg.out ?? Math.max((seg.in ?? 0) + 0.1, (seg.in ?? 0) + (it.end - it.start))} />}
                          {it.kind === "video" && !seg && <span className="editor-clip-filmstrip" aria-hidden="true" />}
                          {it.kind === "video" && src && (
                            <div className="editor-clip-video-wave" title="Аудио видео (можно отделить в инспекторе)">
                              <Waveform src={src} height={14} volume={1} fadeInSec={0} fadeOutSec={0} durationSec={Math.max(0.1, (seg?.out ?? it.end) - (seg?.in ?? it.start))} />
                            </div>
                          )}
                          {it.kind === "audio" && (() => {
                            const vol = getAudioVolume(it);
                            const extraIdx = it.id.startsWith("a-extra-") ? parseInt(it.id.replace("a-extra-", ""), 10) : -1;
                            const extraTrack = extraIdx >= 0 ? ((bundle?.edl?.audio_tracks ?? [])[extraIdx] as any) : null;
                            const fadeIn = it.id === 'a-main'
                              ? Number((bundle?.edl?.audio as any)?.fade_in ?? 0)
                              : Number(extraTrack?.fade_in ?? (it.payload as any)?.fadeIn ?? 0);
                            const fadeOut = it.id === 'a-main'
                              ? Number((bundle?.edl?.audio as any)?.fade_out ?? 0)
                              : Number(extraTrack?.fade_out ?? (it.payload as any)?.fadeOut ?? 0);
                            const inSec = it.id === 'a-main' ? 0 : Number(extraTrack?.in ?? (it.payload as any)?.inSec ?? 0);
                            const outSec = it.id === 'a-main'
                              ? Math.max(0.1, it.end - it.start)
                              : Number(extraTrack?.out ?? (it.payload as any)?.outSec ?? (inSec + Math.max(0.1, it.end - it.start)));
                            const srcDur = Math.max(0.1, Number((it.payload as any)?.sourceDurationSec ?? 0), outSec);
                            const trimSpan = Math.max(0.1, it.end - it.start);
                            const volY = Math.max(2, 28 - (Math.min(1.2, vol) / 1.2) * 24);
                            return (
                              <>
                                <div className="editor-clip-waveform">
                                  <Waveform src={String((it.payload as any)?.src || "")} height={28} volume={vol} fadeInSec={fadeIn} fadeOutSec={fadeOut} durationSec={trimSpan} offsetSec={inSec} sourceDurationSec={srcDur} />
                                </div>
                                {it.id.startsWith("a-extra-") && (selected || dragItemRef.current?.id === it.id) && (
                                  <span className="editor-audio-trim-badge" title="Выбранный фрагмент источника (in → out)">
                                    In {inSec.toFixed(2)} · Out {outSec.toFixed(2)} · {(Math.max(0, outSec - inSec)).toFixed(2)} с
                                  </span>
                                )}
                                {it.id.startsWith("a-extra-") && (
                                  <span className="editor-audio-trim-region" aria-hidden="true" />
                                )}
                                <div className="editor-audio-volume-line" style={{ bottom: `${2 + (28 - volY)}px` }} />
                                <div
                                  className="editor-audio-volume-handle"
                                  style={{ bottom: `${2 + (28 - volY) - 5}px` }}
                                  title={`Gain ${fmtDb(gainToDb(vol))}`}
                                  onPointerDown={(e) => onVolumePointerDown(e, it)}
                                  onPointerMove={onVolumePointerMove}
                                  onPointerUp={(e) => void onVolumePointerUp(e)}
                                />
                                <div
                                  style={{ position:'absolute', top:2, bottom:2, left: `${Math.max(0, Math.min(100, (fadeIn / Math.max(0.1, it.end - it.start)) * 100))}%`, width: 6, background: 'rgba(120,220,255,.45)', cursor:'ew-resize', zIndex: 3, borderRadius:2 }}
                                  title={`Fade in: ${fadeIn.toFixed(2)}s`}
                                  onPointerDown={(e) => { e.stopPropagation(); onFadePointerDown(e, it, 'in'); }}
                                  onPointerMove={onFadePointerMove}
                                  onPointerUp={(e) => void onFadePointerUp(e)}
                                />
                                <div
                                  style={{ position:'absolute', top:2, bottom:2, right: `${Math.max(0, Math.min(100, (fadeOut / Math.max(0.1, it.end - it.start)) * 100))}%`, width: 6, background: 'rgba(120,220,255,.45)', cursor:'ew-resize', zIndex: 3, borderRadius:2 }}
                                  title={`Fade out: ${fadeOut.toFixed(2)}s`}
                                  onPointerDown={(e) => { e.stopPropagation(); onFadePointerDown(e, it, 'out'); }}
                                  onPointerMove={onFadePointerMove}
                                  onPointerUp={(e) => void onFadePointerUp(e)}
                                />
                              </>
                            );
                          })()}
                          {!(it.kind === "audio" && it.id === "a-main") && (
                            <span className="editor-clip-handle editor-clip-handle-r" title={it.kind === "audio" && it.id.startsWith("a-extra-") ? "Потяните, чтобы обрезать конец (out)" : undefined} onPointerDown={(e) => { e.stopPropagation(); onItemPointerDown(e, it, "resize-r"); }} onPointerMove={onItemPointerMove} onPointerUp={(e) => void onItemPointerUp(e)} />
                          )}
                        </div>
                      );
                    })}
                    <div className="editor-playhead" style={{ left: playhead * zoom }} />
                  </div>
                </div>
              );
            })}
            <div className="editor-track-row editor-track-add-row">
              <div className="editor-track-controls">
                <button type="button" className="editor-track-add-btn" onClick={() => void addTrack()} title="Добавить дорожку">+</button>
              </div>
              <div className="editor-track-lane editor-track-lane-add" style={{ width: Math.max(600, timelineDuration * zoom) }} />
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
