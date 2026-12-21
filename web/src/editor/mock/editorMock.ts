import type { JobInfo } from "../../api";
import {
  DEFAULT_SUBTITLE_STYLE,
  type EditDecisionList,
  type ExportDriveResponse,
  type ExportTelegramResponse,
  type FontItem,
  type FootageAnalysis,
  type FootageItem,
  type FootagePatch,
  type FootagePlanRequest,
  type PreviewData,
  type PromoBundle,
  type PromoPlan,
  type QaCheck,
  type QaReport,
  type RenderManifest,
  type RenderReportResponse,
  type RenderRequest,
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

function reportKey(jobId: string, variant: number): string {
  return `${jobId}:${variant}`;
}

function demoContactSheetUrl(): string {
  const colors = ["#20323f", "#2b3a2f", "#3a2c3f", "#3f3324", "#24364a", "#3b2a2a"];
  const labels = ["0:00", "0:03", "0:06", "0:09", "0:12", "0:15"];
  const tiles = labels
    .map((label, index) => {
      const col = index % 3;
      const row = Math.floor(index / 3);
      const x = 8 + col * 116;
      const y = 8 + row * 88;
      return (
        `<rect x="${x}" y="${y}" width="108" height="80" rx="7" fill="${colors[index]}"/>` +
        `<rect x="${x + 8}" y="${y + 8}" width="40" height="6" rx="3" fill="rgba(255,255,255,0.22)"/>` +
        `<circle cx="${x + 78}" cy="${y + 30}" r="14" fill="rgba(200,245,96,0.22)"/>` +
        `<text x="${x + 8}" y="${y + 69}" font-family="monospace" font-size="10" fill="rgba(255,255,255,0.72)">${label}</text>`
      );
    })
    .join("");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="360" height="180" viewBox="0 0 360 180">` +
    `<rect width="360" height="180" fill="#111820"/>${tiles}</svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

function demoRenderManifest(jobId: string, variant: number): RenderManifest {
  const fps = 30;
  const cutsFrames = [0, 90, 180, 270, 360];
  return {
    schema_version: 1,
    job_id: jobId,
    variant,
    fps,
    resolution: [1080, 1920],
    duration_frames: 360,
    duration_sec: 12,
    encoder: "libx264",
    cuts_frames: cutsFrames,
    cuts_sec: cutsFrames.map((frame) => Number((frame / fps).toFixed(3))),
    segments: cutsFrames.slice(0, -1).map((startFrame, index) => ({
      index: index + 1,
      asset_id: `demo-clip-${(index % 3) + 1}`,
      in: 0,
      out: 3,
      frames: 90,
      timeline_start_frame: startFrame,
      timeline_end_frame: cutsFrames[index + 1],
    })),
    audio: { asset_id: "demo-audio", in: 0, out: 12 },
    subtitles: { ass_sha256: null },
    models: { renderer: "ffmpeg", encoder: "libx264" },
  };
}

function demoRenderReport(jobId: string, variant: number): RenderReportResponse {
  const checks: QaCheck[] = [
    { id: "media.resolution", status: "pass", metric: [1080, 1920], expected: [1080, 1920], threshold: null },
    {
      id: "media.duration",
      status: "pass",
      metric: { actual_sec: 12.0, expected_sec: 12.0 },
      expected: null,
      threshold: { tolerance_sec: 0.05 },
    },
    { id: "media.fps", status: "pass", metric: { actual: 30, expected: 30 }, expected: 30, threshold: null },
    {
      id: "media.streams",
      status: "pass",
      metric: { has_video: true, has_audio: true },
      expected: { has_video: true, has_audio: true },
      threshold: null,
    },
    {
      id: "sync.cuts",
      status: "pass",
      metric: { cuts_count: 5, first: 0, last: 360, duration_frames: 360 },
      expected: "cuts start at 0 and end at duration_frames",
      threshold: null,
    },
    {
      id: "sync.scene_cut",
      status: "pass",
      metric: { matched: 3, expected: 3, max_error_ms: 22.4, mean_error_ms: 11.8, scene_count: 4 },
      expected: null,
      threshold: { max_error_ms: 100, mean_error_ms: 50 },
    },
    { id: "subs.empty", status: "pass", metric: { empty_events: [] }, expected: "no empty subtitle events", threshold: null },
    {
      id: "subs.overlap",
      status: "pass",
      metric: { overlaps: [], count: 0 },
      expected: null,
      threshold: { max_overlap_sec: 0.05 },
    },
    {
      id: "subs.reading_speed",
      status: "warn",
      metric: { too_fast: [{ index: 1, cps: 22.4, text: "вторая строка демо-текста" }], count: 1 },
      expected: null,
      threshold: { max_cps: 20 },
      message: "Есть строки с высокой скоростью чтения",
    },
    {
      id: "audio.loudness",
      status: "pass",
      metric: { mean_volume_db: -16.8 },
      expected: null,
      threshold: { min_db: -45, max_db: -5 },
    },
    {
      id: "visual.black_frames",
      status: "pass",
      metric: { black_duration_sec: 0 },
      expected: null,
      threshold: { max_black_duration_sec: 0.5 },
    },
    {
      id: "visual.freeze",
      status: "pass",
      metric: { freeze_duration_sec: 0 },
      expected: null,
      threshold: { max_freeze_duration_sec: 1 },
    },
  ];
  const warnCount = checks.filter((check) => check.status === "warn").length;
  const failCount = checks.filter((check) => check.status === "fail").length;
  const passCount = checks.length - warnCount - failCount;
  const qa: QaReport = {
    schema_version: 1,
    job_id: jobId,
    variant,
    status: failCount > 0 ? "fail" : warnCount > 0 ? "warn" : "pass",
    score: Math.round(((passCount + warnCount * 0.5) / checks.length) * 10000) / 10000,
    checks,
    llm_review: null,
    artifacts: { contact_sheet: `renders/${jobId}/variant_${variant}.contact_sheet.jpg` },
  };
  return {
    job_id: jobId,
    variant,
    manifest: demoRenderManifest(jobId, variant),
    qa,
    video_url: null,
  };
}

function demoPromoPlan(trackId: string, platform: string): PromoPlan {
  const normalized = platform.toLowerCase();
  const strategy =
    normalized === "tiktok"
      ? [
          "Выложи вертикальный ролик с хуком в первые 2 секунды и крупным субтитром.",
          "Добавь 4–5 тематических хэштегов и призыв сохранить звук.",
          "Через 24 часа опубликуй альтернативное начало и сравни удержание.",
        ]
      : normalized === "shorts" || normalized === "youtube_shorts"
        ? [
            "Опубликуй Shorts с хуком в первые 2 секунды и названием трека в подписи.",
            "Закрепи комментарий с вопросом к зрителям и ссылкой на полный трек.",
            "Сделай второй Shorts с другим фрагментом и сравни удержание.",
          ]
        : [
            "Опубликуй Reels с хуком в первые 2 секунды и названием трека в подписи.",
            "Ответь на первые комментарии вопросом, чтобы поднять вовлечение.",
            "Повтори пост с другим кадром и отметь лучший вариант по удержанию.",
          ];
  return {
    schema_version: 1,
    track_id: trackId,
    video_hook: "Демо-хук трека — покажи самый громкий момент в первые 2 секунды",
    post_caption:
      "Демо-трек — ACF Studio. Фрагмент с настроением dark (trap). Какой момент зашёл больше всего?\n\n#music #newmusic #reels #shorts #trap #dark",
    filming_idea:
      "Сними крупный план под первый хук, добавь движение камеры и смену кадра на припев.",
    promo_strategy: strategy,
    moment_analysis: {
      section: "chorus",
      mood: "dark",
      energy: 0.78,
      hook_line: "Демо-хук трека — покажи самый громкий момент в первые 2 секунды",
    },
    validation: { schema: "pass", rules: "pass", critic: "pass" },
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
  let renderCounter = 1;
  const reports = new Map<string, RenderReportResponse>();
  const promoByTrack = new Map<string, PromoPlan>();
  const seedReport = demoRenderReport("mock-render-1", 1);
  reports.set(reportKey("mock-render-1", 1), seedReport);
  const seedNow = new Date().toISOString();
  let renderJobs: JobInfo[] = [
    {
      id: "mock-render-1",
      type: "render_video",
      project_id: "mock-project",
      status: "done",
      progress: 1,
      stage: "done",
      result: {
        job_id: "mock-render-1",
        track_id: "demo-track",
        status: "done",
        qa_strict: false,
        variants: [
          {
            variant: 1,
            video_path: "renders/mock-render-1/variant_1.mp4",
            manifest_path: "renders/mock-render-1/variant_1.render_manifest.json",
            qa_path: "renders/mock-render-1/variant_1.qa_report.json",
            ass_path: "renders/mock-render-1/variant_1.ass",
            qa_status: seedReport.qa.status,
            qa_score: seedReport.qa.score,
          },
        ],
      },
      error: null,
      cancel_requested: false,
      payload: { track_id: "demo-track", variants: 1, seed: null, qa_strict: false },
      created_at: seedNow,
      started_at: seedNow,
      finished_at: seedNow,
    },
  ];
  promoByTrack.set("demo-track", demoPromoPlan("demo-track", "reels"));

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
        proxies_ready: true,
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
    async listRenderJobs() {
      return clone(renderJobs);
    },
    async startRender(trackId, request: RenderRequest = {}) {
      if (!trackId) throw new Error("Нет активного трека (демо-данные)");
      const variantsCount = Math.max(1, Math.min(5, Math.trunc(request.variants ?? 1)));
      renderCounter += 1;
      const jobId = `mock-render-${renderCounter}`;
      const strict = Boolean(request.qa_strict);
      const seed = request.seed ?? null;
      const variants = Array.from({ length: variantsCount }, (_, index) => {
        const variant = index + 1;
        const report = demoRenderReport(jobId, variant);
        reports.set(reportKey(jobId, variant), report);
        return {
          variant,
          video_path: `renders/${jobId}/variant_${variant}.mp4`,
          manifest_path: `renders/${jobId}/variant_${variant}.render_manifest.json`,
          qa_path: `renders/${jobId}/variant_${variant}.qa_report.json`,
          ass_path: `renders/${jobId}/variant_${variant}.ass`,
          qa_status: report.qa.status,
          qa_score: report.qa.score,
        };
      });
      const now = new Date().toISOString();
      const job: JobInfo = {
        id: jobId,
        type: "render_video",
        project_id: "mock-project",
        status: "done",
        progress: 1,
        stage: "done",
        result: {
          job_id: jobId,
          track_id: trackId,
          status: "done",
          qa_strict: strict,
          variants,
        },
        error: null,
        cancel_requested: false,
        payload: {
          track_id: trackId,
          variants: variantsCount,
          seed,
          qa_strict: strict,
        },
        created_at: now,
        started_at: now,
        finished_at: now,
      };
      renderJobs = [job, ...renderJobs];
      return clone(job);
    },
    async cancelJob(jobId) {
      const job = renderJobs.find((item) => item.id === jobId);
      if (!job) throw new Error("Задача не найдена (демо-данные)");
      if (job.status === "done" || job.status === "failed" || job.status === "cancelled") {
        return clone(job);
      }
      const updated: JobInfo = {
        ...job,
        status: "cancelled",
        stage: "cancelled",
        finished_at: new Date().toISOString(),
      };
      renderJobs = renderJobs.map((item) => (item.id === jobId ? updated : item));
      return clone(updated);
    },
    async getRenderQa(jobId, variant) {
      const report = reports.get(reportKey(jobId, variant));
      if (!report) throw new Error("QA-отчёт не найден (демо-данные)");
      return clone(report);
    },
    renderFileUrl() {
      return "";
    },
    contactSheetUrl() {
      return demoContactSheetUrl();
    },
    exportRenderZipUrl() {
      return null;
    },
    async exportRenderDrive(jobId, variant): Promise<ExportDriveResponse> {
      return {
        job_id: jobId,
        variant,
        drive_folder_id: "demo-drive-folder",
        uploaded: [
          { id: "demo-drive-file-1", name: `variant_${variant}.mp4` },
          { id: "demo-drive-file-2", name: `variant_${variant}.qa_report.json` },
        ],
      };
    },
    async exportRenderTelegram(
      jobId,
      variant,
      options = {},
    ): Promise<ExportTelegramResponse> {
      return {
        job_id: jobId,
        variant,
        ok: true,
        chat_id: options.chatId || "demo-chat",
        message_id: 42,
      };
    },
    async getPromo(trackId) {
      const promo = promoByTrack.get(trackId);
      if (!promo) return null;
      return {
        promo: clone(promo),
        path: `tracks/${trackId}/promo_plan.json`,
        meta: {
          schema_version: 1,
          track_id: trackId,
          platform: "reels",
          source: "deterministic",
          provider: "deterministic",
          model: null,
          skills: {},
          validation: { ...promo.validation },
        },
      };
    },
    async generatePromo(trackId, platform = "reels"): Promise<PromoBundle> {
      const promo = demoPromoPlan(trackId, platform);
      promoByTrack.set(trackId, promo);
      return {
        promo: clone(promo),
        path: `tracks/${trackId}/promo_plan.json`,
        manifest: undefined,
        sync: null,
        meta: {
          schema_version: 1,
          track_id: trackId,
          platform,
          source: "deterministic",
          provider: "deterministic",
          model: null,
          skills: {},
          validation: { ...promo.validation },
        },
      };
    },
  };
}
