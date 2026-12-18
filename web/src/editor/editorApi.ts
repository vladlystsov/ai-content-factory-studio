import {
  ApiError,
  JOB_TERMINAL_STATUSES,
  watchJob,
  type JobInfo,
  type ProjectManifest,
  type SyncOutcome,
} from "../api";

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
};

export type AudioTrack = {
  asset_id: string;
  in: number;
  out: number;
  fade_in: number;
  fade_out: number;
  loudness_lufs: number;
};

export type VideoSegment = {
  asset_id: string;
  in: number;
  out: number;
  timeline_start: number;
  timeline_end: number;
  speed: number;
  zoom: [number, number] | null;
  transition: "cut" | "fade" | "wipe";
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
  video_tracks: VideoTrack[];
  subtitles: {
    style_id: string;
    hook: Hook | null;
    events: SubtitleEvent[];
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
