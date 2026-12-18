import type { JobInfo } from "../../api";
import {
  DEFAULT_SUBTITLE_STYLE,
  type EditDecisionList,
  type FontItem,
  type FootageAnalysis,
  type FootageItem,
  type FootagePatch,
  type FootagePlanRequest,
  type PreviewData,
  type StylePreset,
  type StylePresetCreate,
  type SubtitleEvent,
  type SubtitleStyle,
} from "../editorApi";
import type { EditorDataSource, EdlSaveResult } from "../adapter/editorDataSource";

const DEMO_DURATION_SEC = 12;
const DEMO_FPS = 30;

function analysisFor(index: number, name: string): FootageAnalysis {
  const colors = ["warm", "cool", "neutral", "vivid"];
  return {
    motion: 0.3 + index * 0.15,
    brightness: 0.45 + index * 0.1,
    color: colors[index % colors.length],
    faces: index % 3,
    stability: 0.8 + (index % 2) * 0.1,
    tags: ["vertical", "short", name.replace(/\.[^.]+$/, "").toLowerCase()],
  };
}

function initialFootage(): FootageItem[] {
  return ["demo_street.mp4", "demo_studio.mp4", "demo_sunset.mp4"].map((name, index) => {
    const id = `demo-clip-${index + 1}`;
    return {
      asset_id: id,
      name,
      stream_url: "",
      thumb_url: "",
      duration_sec: 4,
      width: 540,
      height: 960,
      fps: 30,
      analysis: null,
      analyzed: false,
      favorite: index === 0,
      excluded: false,
      locked: false,
    };
  });
}

const BUNDLED_FONTS: FontItem[] = [
  {
    id: "bundled-inter",
    family: "Inter",
    style: "Regular",
    weight: 400,
    has_cyrillic: true,
    license: "OFL-1.1",
    source: "bundled",
    url: null,
  },
  {
    id: "bundled-pt-sans",
    family: "PT Sans",
    style: "Regular",
    weight: 400,
    has_cyrillic: true,
    license: "OFL-1.1",
    source: "bundled",
    url: null,
  },
  {
    id: "bundled-montserrat",
    family: "Montserrat",
    style: "SemiBold",
    weight: 600,
    has_cyrillic: true,
    license: "OFL-1.1",
    source: "bundled",
    url: null,
  },
  {
    id: "bundled-noto-sans",
    family: "Noto Sans",
    style: "Regular",
    weight: 400,
    has_cyrillic: true,
    license: "OFL-1.1",
    source: "bundled",
    url: null,
  },
];

const BUNDLED_PRESETS: StylePreset[] = [
  {
    id: "hook-dark-01",
    name: "Hook Dark",
    kind: "hook",
    builtin: true,
    config: {
      ...DEFAULT_SUBTITLE_STYLE,
      font_size: 72,
      outline_width: 6,
      shadow: 2,
      animation: "pop",
    },
  },
  {
    id: "lyrics-clean-01",
    name: "Lyrics Clean",
    kind: "lyrics",
    builtin: true,
    config: {
      ...DEFAULT_SUBTITLE_STYLE,
      font_family: "PT Sans",
      font_size: 52,
      outline_color: "#111111",
    },
  },
  {
    id: "lyrics-karaoke-01",
    name: "Lyrics Karaoke",
    kind: "lyrics",
    builtin: true,
    config: {
      ...DEFAULT_SUBTITLE_STYLE,
      font_size: 54,
      color: "#C8F560",
      outline_width: 5,
      animation: "pop",
      karaoke: true,
    },
  },
  {
    id: "caption-pill-01",
    name: "Caption Pill",
    kind: "caption",
    builtin: true,
    config: {
      ...DEFAULT_SUBTITLE_STYLE,
      font_family: "Noto Sans",
      font_size: 42,
      outline_width: 2,
      box: true,
      animation: "slide",
    },
  },
];

let jobCounter = 0;

function doneJob(type: string, result: Record<string, unknown>): JobInfo {
  jobCounter += 1;
  const now = new Date().toISOString();
  return {
    id: `mock-job-${jobCounter}`,
    type,
    project_id: "mock-project",
    status: "done",
    progress: 1,
    stage: "done",
    result,
    error: null,
    cancel_requested: false,
    payload: {},
    created_at: now,
    started_at: now,
    finished_at: now,
  };
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

export function createMockEditorDataSource(): EditorDataSource {
  let footage = initialFootage();
  let fonts = clone(BUNDLED_FONTS);
  let presets = clone(BUNDLED_PRESETS);
  const edls = new Map<string, EdlSaveResult>();
  let presetCounter = 0;
  let fontCounter = 0;

  const patchItem = (assetId: string, patch: FootagePatch): FootageItem => {
    const item = footage.find((candidate) => candidate.asset_id === assetId);
    if (!item) throw new Error("Футаж не найден (демо-данные)");
    Object.assign(item, patch);
    return clone(item);
  };

  const buildEdl = (
    trackId: string,
    request: FootagePlanRequest,
    previous: EdlSaveResult | null,
    regenerate: boolean,
  ): EdlSaveResult => {
    const pool = footage.filter((item) => !item.excluded);
    if (pool.length === 0) throw new Error("В пуле нет доступных видеофрагментов");
    const keepLocked = request.keep_locked !== false;
    const lockedIds = new Set(footage.filter((item) => item.locked).map((item) => item.asset_id));
    const variant = request.variant ?? 1;
    const seed = regenerate && previous?.edl.seed != null
      ? previous.edl.seed + 1
      : request.seed ?? variant * 1009 + 12345;
    const slotFrames = 60;
    const totalFrames = DEMO_DURATION_SEC * DEMO_FPS;
    const previousSegments = previous?.edl.video_tracks[0]?.segments ?? [];
    const segments = [];
    let poolIndex = 0;
    for (let frame = 0; frame < totalFrames; frame += slotFrames) {
      const timelineStart = frame / DEMO_FPS;
      const timelineEnd = Math.min(DEMO_DURATION_SEC, (frame + slotFrames) / DEMO_FPS);
      if (keepLocked && frame === 0) {
        const lockedSegment = previousSegments.find((segment) => lockedIds.has(segment.asset_id));
        if (lockedSegment) {
          segments.push({
            ...clone(lockedSegment),
            in: 0,
            out: timelineEnd - timelineStart,
            timeline_start: timelineStart,
            timeline_end: timelineEnd,
            speed: 1,
          });
          continue;
        }
      }
      const clip = pool[poolIndex % pool.length];
      poolIndex += 1;
      const offset = (seed + frame) % Math.max(1, Math.floor(clip.duration_sec * DEMO_FPS) - slotFrames);
      const inSec = Math.max(0, offset) / DEMO_FPS;
      segments.push({
        asset_id: clip.asset_id,
        in: Number(inSec.toFixed(3)),
        out: Number(Math.min(clip.duration_sec, inSec + timelineEnd - timelineStart).toFixed(3)),
        timeline_start: timelineStart,
        timeline_end: timelineEnd,
        speed: 1,
        zoom: null,
        transition: "cut" as const,
      });
    }
    const version = (previous?.version ?? 0) + 1;
    const edl: EditDecisionList = {
      schema_version: 1,
      edl_id: previous?.edl.edl_id ?? `demo-edl-${trackId.slice(0, 8)}`,
      track_id: trackId,
      fps: DEMO_FPS,
      resolution: [1080, 1920],
      duration_sec: DEMO_DURATION_SEC,
      fragment: { start: 0, end: DEMO_DURATION_SEC },
      audio: {
        asset_id: "demo-audio",
        in: 0,
        out: DEMO_DURATION_SEC,
        fade_in: 0.2,
        fade_out: 0.5,
        loudness_lufs: -14,
      },
      video_tracks: [{ name: "main", segments }],
      subtitles: {
        style_id: previous?.edl.subtitles.style_id ?? "hook-dark-01",
        hook: previous?.edl.subtitles.hook ?? {
          text: "Демо-хук трека",
          start: 0,
          end: Math.min(3.2, DEMO_DURATION_SEC),
        },
        events: previous?.edl.subtitles.events ?? [
          { start: 1.2, end: 4.0, text: "первая строка демо-текста" },
          { start: 4.5, end: 7.0, text: "вторая строка демо-текста" },
          { start: 7.5, end: 10.5, text: "третья строка демо-текста" },
        ],
      },
      overlays: [],
      seed,
    };
    const result: EdlSaveResult = {
      edl,
      path: `tracks/${trackId}/edl.json`,
      version,
      manifest: null,
      sync: null,
    };
    edls.set(trackId, result);
    return result;
  };

  const ensureEdl = (trackId: string): EdlSaveResult => {
    const existing = edls.get(trackId);
    if (existing) return existing;
    return buildEdl(trackId, { variant: 1 }, null, false);
  };

  return {
    mock: true,
    async listFootage() {
      return clone(footage);
    },
    async uploadVideo(_projectId, file) {
      const name = file.name || "demo_clip.mp4";
      const id = `demo-upload-${footage.length + 1}`;
      const item: FootageItem = {
        asset_id: id,
        name,
        stream_url: "",
        thumb_url: "",
        duration_sec: 4,
        width: 540,
        height: 960,
        fps: 30,
        analysis: null,
        analyzed: false,
        favorite: false,
        excluded: false,
        locked: false,
      };
      footage = [...footage, item];
      return { item: clone(item), manifest: null, deduped: false };
    },
    async patchFootage(_projectId, assetId, patch) {
      return patchItem(assetId, patch);
    },
    async analyzeFootage(_projectId, request) {
      const wanted = request?.asset_ids ? new Set(request.asset_ids) : null;
      const force = request?.force !== false;
      let analyzed = 0;
      let skipped = 0;
      footage = footage.map((item) => {
        if (wanted && !wanted.has(item.asset_id)) return item;
        if (!force && item.analyzed) {
          skipped += 1;
          return item;
        }
        analyzed += 1;
        const index = Number(item.asset_id.replace(/\D+/g, "")) || footage.length + analyzed;
        return {
          ...item,
          analyzed: true,
          analysis: analysisFor(index, item.name),
        };
      });
      return doneJob("analyze_footage", {
        analyzed,
        skipped,
        total: wanted ? wanted.size : footage.length,
        footage: footage.length,
      });
    },
    async planFootage(trackId, request = {}) {
      const previous = edls.get(trackId) ?? null;
      const result = buildEdl(trackId, request, previous, false);
      return doneJob("plan_footage", {
        track_id: trackId,
        edl_id: result.edl.edl_id,
        version: result.version,
        seed: result.edl.seed,
        segments: result.edl.video_tracks[0].segments.length,
      });
    },
    async regeneratePlan(trackId, request = {}) {
      const previous = edls.get(trackId) ?? null;
      const result = buildEdl(trackId, request, previous, true);
      return doneJob("plan_footage", {
        track_id: trackId,
        edl_id: result.edl.edl_id,
        version: result.version,
        seed: result.edl.seed,
        segments: result.edl.video_tracks[0].segments.length,
      });
    },
    async getEdl(trackId) {
      return clone(ensureEdl(trackId));
    },
    async saveEdl(trackId, edl) {
      const previous = edls.get(trackId);
      const result: EdlSaveResult = {
        edl: clone(edl),
        path: `tracks/${trackId}/edl.json`,
        version: (previous?.version ?? 0) + 1,
        manifest: null,
        sync: null,
      };
      edls.set(trackId, result);
      return clone(result);
    },
    async getPreviewData(trackId) {
      const bundle = ensureEdl(trackId);
      const edl = bundle.edl;
      const events: SubtitleEvent[] = [];
      if (edl.subtitles.hook) {
        events.push({
          start: edl.subtitles.hook.start,
          end: edl.subtitles.hook.end,
          text: edl.subtitles.hook.text,
        });
      }
      events.push(...edl.subtitles.events);
      events.sort((a, b) => a.start - b.start || a.end - b.end);
      const preview: PreviewData = {
        edl: clone(edl),
        subtitle_events: clone(events),
        proxy_urls: {},
        audio_url: "",
      };
      return preview;
    },
    async buildProxy() {
      return doneJob("preview_proxy", { proxies: {}, count: 0, errors: {} });
    },
    async listFonts() {
      return clone(fonts);
    },
    async uploadFont(file) {
      fontCounter += 1;
      const family = file.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim() || "Demo Font";
      const font: FontItem = {
        id: `mock-font-${fontCounter}`,
        family,
        style: "Regular",
        weight: 400,
        has_cyrillic: true,
        license: "user-uploaded",
        source: "user",
        url: null,
      };
      fonts = [...fonts, font];
      return clone(font);
    },
    async listPresets() {
      return clone(presets);
    },
    async createPreset(payload: StylePresetCreate) {
      const name = payload.name.trim();
      if (!name) throw new Error("Название пресета не может быть пустым");
      presetCounter += 1;
      const config: SubtitleStyle = {
        ...DEFAULT_SUBTITLE_STYLE,
        ...(payload.config ?? {}),
      };
      if (!/^#[0-9A-Fa-f]{6}$/.test(config.color) || !/^#[0-9A-Fa-f]{6}$/.test(config.outline_color)) {
        throw new Error("Цвет должен быть в формате #RRGGBB");
      }
      if (config.safe_top + config.safe_bottom >= 1920) {
        throw new Error("Safe zones должны оставлять видимую область");
      }
      const preset: StylePreset = {
        id: `preset-mock-${presetCounter}`,
        name,
        kind: payload.kind,
        config: { ...config, color: config.color.toUpperCase(), outline_color: config.outline_color.toUpperCase() },
        builtin: false,
      };
      presets = [...presets, preset];
      return clone(preset);
    },
  };
}
