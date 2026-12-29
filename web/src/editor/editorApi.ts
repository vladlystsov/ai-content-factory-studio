import {
  ApiError,
  JOB_TERMINAL_STATUSES,
  watchJob,
  type JobInfo,
  type ProjectManifest,
  type SyncOutcome,
} from "../api";
import type { VideoKeyframe } from "./keyframes";

// ---------------------------------------------------------------------- M4 contracts
export type FootageAnalysis = {
  motion: number;
  brightness: number;
  color: string;
  faces: number;
  stability: number;
  tags: string[];
};

export type FootageItem = {
  asset_id: string;
  name: string;
  stream_url: string;
  thumb_url: string;
  duration_sec: number;
  width: number | null;
  height: number | null;
  fps: number | null;
  analysis: FootageAnalysis | null;
  analyzed: boolean;
  favorite: boolean;
  excluded: boolean;
  locked: boolean;
};

export type FootagePatch = Partial<Pick<FootageItem, "favorite" | "excluded" | "locked">>;

export type FootagePlanRequest = {
  variant?: number;
  seed?: number | null;
  keep_locked?: boolean;
  duration_limit_sec?: number | null;
  start_sec?: number | null;
  start_mode?: "start" | "chorus" | "auto";
  allow_fallback_background?: boolean;
  background_mode?: "auto" | "mood" | "footage";
};

export type AudioTrack = {
  asset_id: string;
  in: number;
  out: number;
  timeline_start?: number;
  timeline_end?: number | null;
  fade_in: number;
  fade_out: number;
  loudness_lufs: number;
  volume?: number;
};

export type VideoSegment = {
  asset_id: string;
  in: number;
  out: number;
  timeline_start: number;
  timeline_end: number;
  speed: number;
  zoom: [number, number] | null;
  opacity?: number;
  transition: "cut" | "fade" | "wipe";
  pos_x?: number;
  pos_y?: number;
  rotation?: number;
  scale?: number;
  crop_top?: number;
  crop_bottom?: number;
  crop_left?: number;
  crop_right?: number;
  keyframes?: VideoKeyframe[];
};

export type VideoTrack = {
  name: string;
  segments: VideoSegment[];
};

export type Hook = {
  text: string;
  start: number;
  end: number;
};

export type SubtitleEvent = {
  start: number;
  end: number;
  text: string;
};

export type EditDecisionList = {
  schema_version: number;
  edl_id: string;
  track_id: string;
  fps: number;
  resolution: [number, number];
  duration_sec: number;
  fragment: { start: number; end: number };
  audio: AudioTrack;
  audio_tracks?: AudioTrack[];
  video_tracks: VideoTrack[];
  subtitles: {
    style_id: string;
    hook: Hook | null;
    events: SubtitleEvent[];
    offset_x?: number;
    offset_y?: number;
    scale?: number;
    rotation?: number;
  };
  overlays: Record<string, unknown>[];
  seed: number | null;
};

export type EdlBundle = {
  edl: EditDecisionList;
  path: string;
  version: number;
  manifest: ProjectManifest;
  sync?: SyncOutcome | null;
};

export type PreviewData = {
  edl: EditDecisionList;
  subtitle_events: SubtitleEvent[];
  proxy_urls: Record<string, string>;
  proxies_ready?: boolean;
  audio_url: string;
};

export type FontItem = {
  id: string;
  family: string;
  style: string;
  weight: number;
  has_cyrillic: boolean;
  license: string;
  source: "bundled" | "user";
  url: string | null;
};

export type SubtitleStyle = {
  font_family: string;
  font_size: number;
  color: string;
  outline_color: string;
  outline_width: number;
  shadow: number;
  box: boolean;
  letter_spacing: number;
  safe_top: number;
  safe_bottom: number;
  animation: "none" | "fade" | "pop" | "slide";
  karaoke: boolean;
};

export type StylePresetKind = "hook" | "lyrics" | "caption";

export type StylePreset = {
  id: string;
  name: string;
  kind: StylePresetKind;
  config: SubtitleStyle;
  builtin: boolean;
};

export type StylePresetCreate = {
  name: string;
  kind: StylePresetKind;
  config?: Partial<SubtitleStyle>;
};

export const DEFAULT_SUBTITLE_STYLE: SubtitleStyle = {
  font_family: "Inter",
  font_size: 64,
  color: "#FFFFFF",
  outline_color: "#000000",
  outline_width: 4,
  shadow: 0,
  box: false,
  letter_spacing: 0,
  safe_top: 250,
  safe_bottom: 350,
  animation: "fade",
  karaoke: false,
};

export function errorText(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err);
}

// ---------------------------------------------------------------------- transport
async function parseError(response: Response, url: string): Promise<ApiError> {
  let code = `http_${response.status}`;
  let message = `${url}: HTTP ${response.status}`;
  try {
    const payload = (await response.json()) as { detail?: unknown };
    const detail = payload?.detail;
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      const obj = detail as { code?: string; message?: string };
      code = obj.code ?? code;
      message = obj.message ?? message;
    } else if (typeof detail === "string") {
      message = detail;
    } else if (Array.isArray(detail)) {
      message = detail
        .map((item) =>
          item && typeof item === "object" && "msg" in item ? String(item.msg) : JSON.stringify(item),
        )
        .join("; ");
    }
  } catch {
    // keep defaults
  }
  return new ApiError(response.status, code, message);
}

async function jsonRequest<T>(url: string, options: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, { credentials: "include", ...options });
  } catch (err) {
    throw new ApiError(0, "network_error", err instanceof Error ? err.message : "Backend недоступен");
  }
  if (!response.ok) {
    throw await parseError(response, url);
  }
  return (await response.json()) as T;
}

function jsonBody(method: string, body: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export function waitForJob(job: JobInfo): Promise<JobInfo> {
  if (JOB_TERMINAL_STATUSES.has(job.status)) return Promise.resolve(job);
  return new Promise((resolve, reject) => {
    let settled = false;
    let stop: (() => void) | null = null;
    const finish = (fn: () => void) => {
      if (settled) return;
      settled = true;
      stop?.();
      fn();
    };
    stop = watchJob(
      job.id,
      (update) => {
        if (JOB_TERMINAL_STATUSES.has(update.status)) finish(() => resolve(update));
      },
      (err) => finish(() => reject(err)),
    );
  });
}

async function awaitJob(response: { job: JobInfo; job_id: string }): Promise<JobInfo> {
  const job = response.job ?? null;
  if (!job) throw new ApiError(0, "invalid_job_response", "Сервер не вернул задачу");
  return waitForJob(job);
}

// ---------------------------------------------------------------------- footage / EDL
export function listFootage(projectId: string): Promise<{ footage: FootageItem[] }> {
  return jsonRequest(`/api/projects/${encodeURIComponent(projectId)}/footage`);
}

export function patchFootage(
  projectId: string,
  assetId: string,
  patch: FootagePatch,
): Promise<{ footage: FootageItem }> {
  return jsonRequest(
    `/api/projects/${encodeURIComponent(projectId)}/footage/${encodeURIComponent(assetId)}`,
    jsonBody("PATCH", patch),
  );
}

export async function analyzeFootage(
  projectId: string,
  request: { asset_ids?: string[]; force?: boolean } = {},
): Promise<JobInfo> {
  const response = await jsonRequest<{ job: JobInfo; job_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/footage/analyze`,
    jsonBody("POST", request),
  );
  return awaitJob(response);
}

export async function planFootage(
  trackId: string,
  request: FootagePlanRequest = {},
): Promise<JobInfo> {
  const response = await jsonRequest<{ job: JobInfo; job_id: string }>(
    `/api/tracks/${encodeURIComponent(trackId)}/footage/plan`,
    jsonBody("POST", request),
  );
  return awaitJob(response);
}

export async function regenerateFootagePlan(
  trackId: string,
  request: FootagePlanRequest = {},
): Promise<JobInfo> {
  const response = await jsonRequest<{ job: JobInfo; job_id: string }>(
    `/api/tracks/${encodeURIComponent(trackId)}/footage/plan/regenerate`,
    jsonBody("POST", request),
  );
  return awaitJob(response);
}

export function getTrackEdl(trackId: string): Promise<EdlBundle> {
  return jsonRequest(`/api/tracks/${encodeURIComponent(trackId)}/edl`);
}

export function saveTrackEdl(trackId: string, edl: EditDecisionList): Promise<EdlBundle> {
  return jsonRequest(
    `/api/tracks/${encodeURIComponent(trackId)}/edl`,
    jsonBody("PUT", edl),
  );
}

export function getPreviewData(trackId: string): Promise<PreviewData> {
  return jsonRequest(`/api/tracks/${encodeURIComponent(trackId)}/preview/data`);
}

export async function buildPreviewProxy(trackId: string): Promise<JobInfo> {
  const response = await jsonRequest<{ job: JobInfo; job_id: string }>(
    `/api/tracks/${encodeURIComponent(trackId)}/preview/proxy`,
    { method: "POST" },
  );
  return awaitJob(response);
}

// ---------------------------------------------------------------------- fonts / presets
export function listFonts(): Promise<{ fonts: FontItem[] }> {
  return jsonRequest("/api/fonts");
}

export async function uploadFont(file: File): Promise<{ font: FontItem }> {
  const form = new FormData();
  form.append("file", file, file.name);
  return jsonRequest("/api/fonts", { method: "POST", body: form });
}

export function listPresets(): Promise<{ presets: StylePreset[] }> {
  return jsonRequest("/api/presets");
}

export function createPreset(payload: StylePresetCreate): Promise<{ preset: StylePreset }> {
  return jsonRequest("/api/presets", jsonBody("POST", payload));
}

// ---------------------------------------------------------------------- M5: render / QA / promo / export
export type QaStatus = "pass" | "warn" | "fail";

export type QaCheck = {
  id: string;
  status: QaStatus;
  metric: unknown;
  expected: unknown;
  threshold: unknown;
  message?: string | null;
};

export type QaReport = {
  schema_version?: number;
  job_id: string;
  variant: number;
  status: QaStatus;
  score: number;
  checks: QaCheck[];
  llm_review?: Record<string, unknown> | null;
  artifacts?: Record<string, string>;
};

export type RenderManifestSegment = {
  index: number;
  asset_id: string;
  in: number;
  out: number;
  frames: number;
  timeline_start_frame: number;
  timeline_end_frame: number;
};

export type RenderManifest = {
  schema_version: number;
  job_id: string;
  variant: number;
  fps: number;
  resolution: [number, number] | number[];
  duration_frames: number;
  duration_sec: number;
  encoder: string;
  cuts_frames: number[];
  cuts_sec: number[];
  segments: RenderManifestSegment[];
  audio: { asset_id: string; in: number; out: number };
  subtitles?: { ass_sha256?: string | null };
  models?: Record<string, string>;
};

export type RenderReportResponse = {
  job_id: string;
  variant: number;
  manifest: RenderManifest;
  qa: QaReport;
  video_url: string | null;
  audio_url?: string | null;
};

export type RenderRequest = {
  variants?: number;
  seed?: number | null;
  qa_strict?: boolean | null;
  output_mode?: "video_audio" | "audio_only" | "both";
};

export type RenderVariantResult = {
  variant: number;
  video_path: string;
  manifest_path: string;
  qa_path: string;
  ass_path: string;
  qa_status: QaStatus;
  qa_score: number;
};

export type RenderJobResult = {
  job_id: string;
  track_id: string;
  status: string;
  qa_strict: boolean;
  variants: RenderVariantResult[];
  manifest?: ProjectManifest;
  sync?: SyncOutcome | null;
};

export function renderJobResult(job: JobInfo): RenderJobResult | null {
  const result = job.result;
  if (!result || typeof result !== "object") return null;
  const candidates = (result as { variants?: unknown }).variants;
  if (!Array.isArray(candidates)) return null;
  const variants = candidates
    .filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object")
    .map((item) => ({
      variant: Number(item.variant ?? 1),
      video_path: String(item.video_path ?? ""),
      manifest_path: String(item.manifest_path ?? ""),
      qa_path: String(item.qa_path ?? ""),
      ass_path: String(item.ass_path ?? ""),
      qa_status: (item.qa_status === "pass" || item.qa_status === "warn" || item.qa_status === "fail"
        ? item.qa_status
        : "warn") as QaStatus,
      qa_score: Number(item.qa_score ?? 0),
    }));
  if (variants.length === 0) return null;
  return {
    job_id: String((result as Record<string, unknown>).job_id ?? job.id),
    track_id: String((result as Record<string, unknown>).track_id ?? ""),
    status: String((result as Record<string, unknown>).status ?? "done"),
    qa_strict: Boolean((result as Record<string, unknown>).qa_strict),
    variants,
    manifest:
      (result as { manifest?: ProjectManifest }).manifest ?? undefined,
    sync: (result as { sync?: SyncOutcome | null }).sync ?? null,
  };
}

export type PromoValidation = {
  schema: "pass" | "fail";
  rules: "pass" | "fail";
  critic: "pass" | "fail";
};

export type MomentAnalysis = {
  section: string;
  mood: string;
  energy: number;
  hook_line: string;
};

export type PromoPlan = {
  schema_version?: number;
  track_id: string;
  video_hook: string;
  post_caption: string;
  filming_idea: string;
  promo_strategy: string[];
  moment_analysis?: MomentAnalysis | null;
  validation: PromoValidation;
};

export type PromoSkillMeta = {
  source: string;
  provider?: string | null;
  model?: string | null;
  attempts?: number;
  revisions?: number;
  error?: string | null;
};

export type PromoMeta = {
  schema_version?: number;
  track_id?: string;
  platform?: string;
  source?: string;
  provider?: string | null;
  model?: string | null;
  skills?: Record<string, PromoSkillMeta>;
  validation?: Partial<Record<"schema" | "rules" | "critic", string>>;
  created_at?: string;
};

export type PromoBundle = {
  promo: PromoPlan;
  path: string;
  manifest?: ProjectManifest;
  sync?: SyncOutcome | null;
  meta?: PromoMeta | null;
};

export type ExportDriveResponse = {
  job_id: string;
  variant: number;
  drive_folder_id: string;
  uploaded: Record<string, unknown>[];
};

export type ExportTelegramResponse = {
  job_id: string;
  variant: number;
  ok: boolean;
  chat_id: string;
  message_id: number | null;
};

function queryString(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined) continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

export function renderFileUrl(jobId: string, variant: number): string {
  return `/api/renders/${encodeURIComponent(jobId)}/file${queryString({ variant })}`;
}

export function renderContactSheetUrl(jobId: string, variant: number): string {
  return `/api/renders/${encodeURIComponent(jobId)}/contact-sheet${queryString({ variant })}`;
}

export function renderExportUrl(
  jobId: string,
  variant: number,
  strict?: boolean,
): string {
  return `/api/renders/${encodeURIComponent(jobId)}/export${queryString({ variant, strict })}`;
}

export async function startRender(
  trackId: string,
  request: RenderRequest = {},
): Promise<JobInfo> {
  const response = await jsonRequest<{ job: JobInfo; job_id: string }>(
    `/api/tracks/${encodeURIComponent(trackId)}/render`,
    jsonBody("POST", request),
  );
  if (!response.job) throw new ApiError(0, "invalid_job_response", "Сервер не вернул задачу рендера");
  return response.job;
}

export function getRenderQa(jobId: string, variant = 1): Promise<RenderReportResponse> {
  return jsonRequest(
    `/api/renders/${encodeURIComponent(jobId)}/qa${queryString({ variant })}`,
  );
}

export function exportRenderDrive(
  jobId: string,
  variant: number,
  strict?: boolean,
): Promise<ExportDriveResponse> {
  return jsonRequest(
    `/api/renders/${encodeURIComponent(jobId)}/export/drive${queryString({ variant, strict })}`,
    { method: "POST" },
  );
}

export function exportRenderTelegram(
  jobId: string,
  variant: number,
  options: { strict?: boolean; chatId?: string | null } = {},
): Promise<ExportTelegramResponse> {
  const body = options.chatId ? { chat_id: options.chatId } : {};
  return jsonRequest(
    `/api/renders/${encodeURIComponent(jobId)}/export/telegram${queryString({
      variant,
      strict: options.strict,
    })}`,
    jsonBody("POST", body),
  );
}

export function getPromo(trackId: string): Promise<PromoBundle> {
  return jsonRequest(`/api/tracks/${encodeURIComponent(trackId)}/promo`);
}

export function generatePromo(
  trackId: string,
  platform = "reels",
): Promise<PromoBundle> {
  return jsonRequest(
    `/api/tracks/${encodeURIComponent(trackId)}/promo/generate`,
    jsonBody("POST", { platform }),
  );
}


export type LibraryItem = {
  id: string;
  provider: string;
  kind: "video" | "image" | "audio";
  title: string;
  thumb_url?: string | null;
  preview_url?: string | null;
  source_url?: string | null;
  mime?: string | null;
  width?: number | null;
  height?: number | null;
  duration_sec?: number | null;
  license?: string | null;
  author?: string | null;
  tags?: string[];
};

export async function searchWikimedia(q: string, kind: "video" | "image" | "audio" = "video", limit = 20): Promise<LibraryItem[]> {
  const params = new URLSearchParams({ q, kind, limit: String(limit) });
  const response = await jsonRequest<{ items: LibraryItem[] }>(`/api/library/wikimedia/search?${params.toString()}`);
  return response.items ?? [];
}

export type MediaCapabilities = {
  freesound_configured: boolean;
  jamendo_configured: boolean;
  asset_manifest_configured: boolean;
};

export async function loadMediaCapabilities(): Promise<MediaCapabilities> {
  const data = await jsonRequest<{ capabilities?: Partial<MediaCapabilities> }>("/api/settings/effective");
  const caps = data.capabilities ?? {};
  return {
    freesound_configured: caps.freesound_configured === true,
    jamendo_configured: caps.jamendo_configured === true,
    asset_manifest_configured: caps.asset_manifest_configured === true,
  };
}

export async function searchFreesound(q: string, limit = 20, license: "any"|"cc0"|"cc-by"|"cc-by-nc" = "any"): Promise<{ items: LibraryItem[]; error?: string }> {
  const params = new URLSearchParams({ q, limit: String(limit), license });
  return jsonRequest<{ items: LibraryItem[]; error?: string }>(`/api/library/freesound/search?${params.toString()}`);
}

export async function searchJamendo(q: string, limit = 20): Promise<{ items: LibraryItem[]; error?: string }> {
  const params = new URLSearchParams({ q, limit: String(limit) });
  return jsonRequest<{ items: LibraryItem[]; error?: string }>(`/api/library/jamendo/search?${params.toString()}`);
}

export async function importAssetFromUrl(projectId: string, body: { url: string; kind?: string; filename?: string | null }): Promise<{ asset: { id: string; original_name?: string | null; kind: string }; deduped: boolean; manifest: ProjectManifest | null }> {
  return jsonRequest(`/api/projects/${encodeURIComponent(projectId)}/assets/import-url`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}


export async function fontsCatalog(): Promise<Array<{family: string}>> {
  const response = await jsonRequest<{ items: Array<{family: string}> }>("/api/library/fonts/catalog");
  return response.items ?? [];
}

export async function resolveFont(family: string): Promise<{ family: string; variants: Array<{name:string;weight:number;style:string;url:string}>; error?: string; preview_css_url?: string }> {
  const params = new URLSearchParams({ family });
  return jsonRequest(`/api/library/fonts/resolve?${params.toString()}`);
}

export type AssetLibraryCategory = "sounds" | "music" | "effects" | "fonts" | "video" | "image";

export type AssetLibraryItem = {
  id: string;
  name: string;
  category: AssetLibraryCategory;
  kind: "audio" | "font" | "video" | "image";
  file: string;
  bytes: number;
  sha256: string;
  license: string;
  author: string;
  source: string;
  description: string;
  duration_sec?: number | null;
  cached: boolean;
};

export type AssetLibraryCatalog = {
  configured: boolean;
  name: string;
  version: number;
  source: "remote" | "cache" | "none";
  stale: boolean;
  skipped: number;
  assets: AssetLibraryItem[];
};

export function assetLibraryCatalog(refresh = false): Promise<AssetLibraryCatalog> {
  const params = new URLSearchParams();
  if (refresh) params.set("refresh", "true");
  const query = params.toString();
  return jsonRequest<AssetLibraryCatalog>(`/api/library/assets/catalog${query ? `?${query}` : ""}`);
}

export function downloadLibraryAsset(assetId: string): Promise<{ asset: AssetLibraryItem; downloaded: boolean; bytes: number; file_url: string }> {
  return jsonRequest(`/api/library/assets/${encodeURIComponent(assetId)}/download`, { method: "POST" });
}

export function libraryAssetFileUrl(assetId: string): string {
  return `/api/library/assets/${encodeURIComponent(assetId)}/file`;
}


export function buildMotionInput(trackId: string): Promise<{ motion_input: any; path: string }> {
  return jsonRequest(`/api/tracks/${encodeURIComponent(trackId)}/motion/build`, { method: "POST" });
}

export function startMotionOverlayRender(trackId: string, format: "webm" | "mp4" = "webm", attachToTimeline = false): Promise<{ job_id: string; job: any }> {
  return jsonRequest(`/api/tracks/${encodeURIComponent(trackId)}/motion/render-overlay`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ format, attach_to_timeline: attachToTimeline }),
  });
}
