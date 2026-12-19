export type Health = {
  status: string;
  name: string;
  version: string;
  schema_version: number;
  env: string;
};

export type DiagnosticCheck = {
  id: string;
  label: string;
  status: "ok" | "warn" | "error" | string;
  detail: string;
  path?: string | null;
};

export type Diagnostics = {
  status: "ok" | "warn" | "error" | string;
  platform: string;
  generated_at?: string;
  workspace_root?: string;
  checks: DiagnosticCheck[];
};

export type Milestone = {
  id: string;
  title: string;
  status: string;
};

export type Meta = {
  name: string;
  version: string;
  schema_version: number;
  milestone: string;
  milestones: Milestone[];
};

export type User = {
  id: string;
  email: string;
  name: string;
  picture_url: string | null;
  locale: string | null;
  is_local: boolean;
};

export type Me = {
  authenticated: boolean;
  user: User | null;
  workspace: { id: string; name: string; drive_root_id: string | null } | null;
  drive: {
    connected: boolean;
    reauth_required: boolean;
    scope_mode: "full" | "file" | string;
    google_configured: boolean;
  };
  auth: {
    google_configured: boolean;
    google_redirect_uri: string;
    local_mode_enabled: boolean;
  };
};

export type ProjectSummary = {
  id: string;
  name: string;
  slug: string;
  status: string;
  revision: number;
  synced_revision: number;
  sync_status: "local" | "synced" | "conflict" | "error" | string;
  last_sync_error: string | null;
  last_synced_at: string | null;
  created_at: string;
  updated_at: string;
  drive_folder_id: string | null;
  local_bytes: number;
  remote_files_count: number;
};

export type SyncOutcome = {
  status: string;
  action: string;
  message: string | null;
  conflict_file: string | null;
};

export type RemoteFile = {
  id: string;
  name: string;
  mime_type: string;
  size: number | null;
  modified_time: string | null;
  is_folder: boolean;
};

export type ProjectSettings = {
  fps: number;
  resolution: [number, number];
  default_style_id: string | null;
};

export type TrackSummaryInfo = {
  asset_id: string;
  title: string;
  artist: string;
  category: string | null;
  bpm: number | null;
  key: string | null;
  genre: string | null;
  mood: string | null;
  language: string | null;
  duration_sec: number;
};

export type TrackAnalysisRef = {
  track_id: string;
  path: string;
  version: number;
  analysis_version: string | null;
};

export type AssetKind = "audio" | "video" | "image" | "font" | "render" | string;

export type AssetRef = {
  id: string;
  kind: AssetKind;
  role: string;
  path: string;
  sha256: string;
  size_bytes: number;
  mime: string | null;
  drive_file_id: string | null;
  duration_sec: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  status: string;
  meta: Record<string, unknown>;
};

export type ProjectManifest = {
  schema_version: number;
  project_id: string;
  name: string;
  slug: string;
  revision: number;
  device_id: string;
  updated_at: string;
  status: string;
  settings: ProjectSettings;
  track?: TrackSummaryInfo | null;
  analysis?: TrackAnalysisRef | null;
  assets?: AssetRef[];
};

export type ProjectDetail = {
  project: ProjectSummary;
  manifest: ProjectManifest;
  local_dir: string;
  remote_files: RemoteFile[];
  storage: { local_bytes: number; drive_bytes: number };
};

export type DriveInfo = {
  connected: boolean;
  scope_mode: string;
  reauth_required: boolean;
  quota_bytes: number | null;
  usage_bytes: number | null;
  usage_in_drive_bytes: number | null;
  available_bytes: number | null;
  error: string | null;
};

export type StorageOverview = {
  drive: DriveInfo;
  local: { projects_bytes: number; cache_bytes: number; total_bytes: number };
  projects: {
    id: string;
    name: string;
    local_bytes: number;
    drive_bytes: number;
    remote_files_count: number;
  }[];
};

export type DriveChange = {
  file_id: string;
  change_type: string;
  removed: boolean;
  file: RemoteFile | null;
};

export type DriveRefresh = {
  discovered: ProjectSummary[];
  changes: {
    initialized: boolean;
    reset: boolean;
    changes: DriveChange[];
    new_token: string;
  };
};

export type ProjectCreateInput = {
  name: string;
  slug?: string | null;
  settings?: { fps?: number; resolution?: [number, number]; default_style_id?: string | null };
};

// ---------------------------------------------------------------------- M2: assets, tracks, analysis, jobs
export type AssetItem = {
  id: string;
  project_id: string;
  kind: AssetKind;
  role: string;
  original_name: string;
  path: string;
  local_path: string;
  sha256: string;
  size_bytes: number;
  mime: string | null;
  duration_sec: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  status: string;
  meta: Record<string, unknown>;
  drive_file_id: string | null;
  created_at: string;
  updated_at: string;
};

export type KeyInfo = {
  note: string;
  mode: "major" | "minor" | string;
  confidence: number;
};

export type EnergyCurvePoint = {
  t: number;
  v: number;
};

export type EnergyInfo = {
  mean: number;
  curve: EnergyCurvePoint[];
  peak: number;
};

export type SectionInfo = {
  start: number;
  end: number;
  label: string;
  confidence: number;
};

export type GenreInfo = {
  label: string;
  confidence: number;
  alternatives: [string, number][];
};

export type MoodInfo = {
  label: string;
  confidence: number;
  tags: string[];
};

export type VocalInfo = {
  present: boolean;
  density: number;
};

export type FeaturesInfo = {
  spectral_centroid: number | null;
  percussiveness: number | null;
  brightness: number | null;
};

export type ModelsInfo = {
  beat: string | null;
  key: string | null;
  section: string | null;
  genre: string | null;
  mood: string | null;
  whisper: string | null;
  alignment: string | null;
};

export type TrackAnalysis = {
  schema_version: number;
  track_id: string;
  duration_sec: number;
  bpm: number;
  beat_times: number[];
  downbeats: number[];
  key: KeyInfo | null;
  energy: EnergyInfo | null;
  sections: SectionInfo[];
  genre: GenreInfo | null;
  mood: MoodInfo | null;
  vocal: VocalInfo | null;
  features: FeaturesInfo | null;
  models: ModelsInfo;
};

export type JobStatus = "queued" | "running" | "done" | "failed" | "cancelled" | string;

export type JobInfo = {
  id: string;
  type: string;
  project_id: string;
  status: JobStatus;
  progress: number;
  stage: string;
  result: Record<string, unknown> | null;
  error: string | null;
  cancel_requested: boolean;
  payload: Record<string, unknown>;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};

export type TrackItem = {
  id: string;
  project_id: string;
  asset_id: string;
  title: string;
  artist: string;
  category: string | null;
  bpm: number | null;
  key_note: string | null;
  key_mode: string | null;
  genre: string | null;
  mood: string | null;
  language: string | null;
  duration_sec: number;
  analysis_version: string | null;
  analysis_revision: number;
  analysis_path: string | null;
  has_analysis: boolean;
  active_job: JobInfo | null;
  created_at: string;
  updated_at: string;
};

export type TrackDetail = TrackItem & {
  analysis: TrackAnalysis | null;
};

export type TrackUpdateInput = {
  title?: string;
  artist?: string;
  category?: string | null;
  bpm?: number;
  key_note?: string | null;
  key_mode?: "major" | "minor" | null;
  genre?: string | null;
  mood?: string | null;
  language?: string | null;
};

export type TrackAnalysisResponse = {
  track: TrackDetail;
  analysis: TrackAnalysis;
  path: string;
  version: number;
  analysis_version: string | null;
};

export type UploadAssetResponse = {
  asset: AssetItem;
  deduped: boolean;
  manifest: ProjectManifest;
  sync: SyncOutcome | null;
};

export const TRACK_GENRES = ["trap", "hip-hop", "drill", "r&b", "pop", "rock", "electronic", "lo-fi"];
export const TRACK_MOODS = ["dark", "energetic", "calm", "happy", "sad", "aggressive", "neutral"];
export const KEY_NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
export const JOB_TERMINAL_STATUSES = new Set(["done", "failed", "cancelled"]);

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...(options.body && !isFormData ? { "Content-Type": "application/json" } : {}),
    ...((options.headers as Record<string, string> | undefined) ?? {}),
  };
  let response: Response;
  try {
    response = await fetch(url, { credentials: "include", ...options, headers });
  } catch (err) {
    throw new ApiError(0, "network_error", err instanceof Error ? err.message : "Backend недоступен");
  }
  if (!response.ok) {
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
          .map((item) => (item && typeof item === "object" && "msg" in item ? String(item.msg) : JSON.stringify(item)))
          .join("; ");
      }
    } catch {
      // keep default message
    }
    throw new ApiError(response.status, code, message);
  }
  return (await response.json()) as T;
}

function getJson<T>(url: string): Promise<T> {
  return request<T>(url);
}

export async function loadDashboard(): Promise<{
  health: Health;
  diagnostics: Diagnostics;
  meta: Meta;
}> {
  const [health, diagnostics, meta] = await Promise.all([
    getJson<Health>("/api/health"),
    getJson<Diagnostics>("/api/diagnostics"),
    getJson<Meta>("/api/meta"),
  ]);
  return { health, diagnostics, meta };
}

export function loadMe(): Promise<Me> {
  return getJson<Me>("/api/me");
}

export function loginLocal(): Promise<{ user: User; redirect_to: string }> {
  return request("/api/auth/local", { method: "POST" });
}

export function logout(): Promise<{ ok: boolean }> {
  return request("/api/auth/logout", { method: "POST" });
}

export async function listProjects(): Promise<ProjectSummary[]> {
  const payload = await getJson<{ projects: ProjectSummary[] }>("/api/projects");
  return payload.projects;
}

export function createProject(body: ProjectCreateInput): Promise<{ project: ProjectSummary; sync: SyncOutcome }> {
  return request("/api/projects", { method: "POST", body: JSON.stringify(body) });
}

export function getProject(id: string): Promise<ProjectDetail> {
  return getJson<ProjectDetail>(`/api/projects/${encodeURIComponent(id)}`);
}

export function updateProject(
  id: string,
  body: { name?: string; settings?: Partial<ProjectSettings> },
): Promise<{ project: ProjectSummary; manifest: ProjectManifest; sync: SyncOutcome | null }> {
  return request(`/api/projects/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export function deleteProject(id: string): Promise<{ deleted: boolean; project_id: string }> {
  return request(`/api/projects/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function syncProject(id: string): Promise<{ project: ProjectSummary; sync: SyncOutcome }> {
  return request(`/api/projects/${encodeURIComponent(id)}/sync`, { method: "POST" });
}

export function refreshDrive(): Promise<DriveRefresh> {
  return request("/api/drive/refresh", { method: "POST" });
}

export function loadStorage(): Promise<StorageOverview> {
  return getJson<StorageOverview>("/api/storage");
}

// ---------------------------------------------------------------------- M6: settings, cache, logs
export type SettingsValues = {
  render_encoder: "auto" | "nvenc" | "libx264";
  qa_strict: boolean;
  llm_provider: "none" | "ollama" | "groq";
  llm_model: string;
  ollama_url: string;
  content_language: "auto" | "ru" | "en";
};

export type SettingsUpdate = {
  [K in keyof SettingsValues]?: SettingsValues[K] | null;
};

export type EffectiveSettings = {
  schema_version: number;
  workspace_root: string;
  env: string;
  host: string;
  port: number;
  effective: SettingsValues;
  overrides: Partial<SettingsValues>;
  sources: Record<keyof SettingsValues, "env" | "override" | string>;
  baseline: SettingsValues;
  capabilities: {
    google_configured: boolean;
    telegram_configured: boolean;
    local_mode_enabled: boolean;
    drive_scope: string;
    drive_root_folder: string;
    genre_classifier: string;
    llm_provider: string;
    content_language: string;
  };
  settings_file: string;
};

export type CacheInfo = {
  path: string;
  size_bytes: number;
  files: number;
};

export type CacheClearResult = {
  path: string;
  freed_bytes: number;
  size_bytes: number;
};

export type LogsTail = {
  path: string;
  size_bytes: number;
  lines: string[];
  error?: string;
};

export function loadEffectiveSettings(): Promise<EffectiveSettings> {
  return getJson<EffectiveSettings>("/api/settings/effective");
}

export function updateSettings(body: SettingsUpdate): Promise<EffectiveSettings> {
  return request<EffectiveSettings>("/api/settings", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export function resetSettings(): Promise<EffectiveSettings> {
  return request<EffectiveSettings>("/api/settings/reset", { method: "POST" });
}

export function loadCacheInfo(): Promise<CacheInfo> {
  return getJson<CacheInfo>("/api/settings/cache");
}

export function clearCache(): Promise<CacheClearResult> {
  return request<CacheClearResult>("/api/settings/cache/clear", { method: "POST" });
}

export function loadLogs(lines = 200): Promise<LogsTail> {
  return getJson<LogsTail>(`/api/settings/logs?lines=${encodeURIComponent(String(lines))}`);
}

export const DIAGNOSTICS_EXPORT_URL = "/api/settings/logs/export";

export function downloadDiagnosticsExport(): void {
  window.location.assign(DIAGNOSTICS_EXPORT_URL);
}

// ---------------------------------------------------------------------- M2 API calls
export async function listAssets(projectId: string): Promise<AssetItem[]> {
  const payload = await getJson<{ assets: AssetItem[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/assets`,
  );
  return payload.assets;
}

export function uploadAsset(projectId: string, file: File, options?: { kind?: string; role?: string }): Promise<UploadAssetResponse> {
  const form = new FormData();
  form.append("file", file, file.name);
  if (options?.kind) form.append("kind", options.kind);
  if (options?.role) form.append("role", options.role);
  return request(`/api/projects/${encodeURIComponent(projectId)}/assets`, {
    method: "POST",
    body: form,
  });
}

export function deleteAsset(assetId: string): Promise<{ deleted: boolean; asset_id: string; sync: SyncOutcome | null }> {
  return request(`/api/assets/${encodeURIComponent(assetId)}`, { method: "DELETE" });
}

export function assetStreamUrl(assetId: string): string {
  return `/api/assets/${encodeURIComponent(assetId)}/stream`;
}

export async function listTracks(
  projectId: string,
): Promise<{ tracks: TrackItem[]; active_track_id: string | null }> {
  return getJson(`/api/projects/${encodeURIComponent(projectId)}/tracks`);
}

export function createTrack(
  projectId: string,
  body: { asset_id: string; title?: string | null; artist?: string | null; category?: string | null },
): Promise<{ track: TrackDetail; created: boolean; manifest: ProjectManifest; sync: SyncOutcome | null }> {
  return request(`/api/projects/${encodeURIComponent(projectId)}/tracks`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getTrack(trackId: string): Promise<{ track: TrackDetail }> {
  return getJson(`/api/tracks/${encodeURIComponent(trackId)}`);
}

export function getTrackAnalysis(trackId: string): Promise<TrackAnalysisResponse> {
  return getJson(`/api/tracks/${encodeURIComponent(trackId)}/analysis`);
}

export function analyzeTrack(
  trackId: string,
  body: { classifier?: string | null; activate?: boolean } = {},
): Promise<{ job: JobInfo; job_id: string }> {
  return request(`/api/tracks/${encodeURIComponent(trackId)}/analyze`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function updateTrack(
  trackId: string,
  body: TrackUpdateInput,
): Promise<{ track: TrackDetail; manifest: ProjectManifest; sync: SyncOutcome | null }> {
  return request(`/api/tracks/${encodeURIComponent(trackId)}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export async function listProjectJobs(
  projectId: string,
  options?: { limit?: number; activeOnly?: boolean },
): Promise<JobInfo[]> {
  const params = new URLSearchParams();
  if (options?.limit) params.set("limit", String(options.limit));
  if (options?.activeOnly) params.set("active_only", "true");
  const query = params.toString();
  const payload = await getJson<{ jobs: JobInfo[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/jobs${query ? `?${query}` : ""}`,
  );
  return payload.jobs;
}

export async function getJob(jobId: string): Promise<JobInfo> {
  const payload = await getJson<{ job: JobInfo }>(`/api/jobs/${encodeURIComponent(jobId)}`);
  return payload.job;
}

export async function cancelJob(jobId: string): Promise<JobInfo> {
  const payload = await request<{ job: JobInfo }>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: "POST",
  });
  return payload.job;
}

/**
 * Subscribe to a job's SSE progress stream (`GET /api/jobs/{id}/events`).
 * Falls back to short polling if EventSource fails before a terminal event.
 * Returns an unsubscribe function.
 */
export function watchJob(
  jobId: string,
  onUpdate: (job: JobInfo) => void,
  onError?: (err: unknown) => void,
): () => void {
  let closed = false;
  let source: EventSource | null = null;
  let interval: number | null = null;

  const stop = () => {
    if (closed) return;
    closed = true;
    if (source) {
      source.close();
      source = null;
    }
    if (interval !== null) {
      window.clearInterval(interval);
      interval = null;
    }
  };

  const handle = (job: JobInfo) => {
    if (closed) return;
    onUpdate(job);
    if (JOB_TERMINAL_STATUSES.has(job.status)) {
      stop();
    }
  };

  const startPolling = () => {
    if (closed || interval !== null) return;
    interval = window.setInterval(() => {
      void getJob(jobId)
        .then(handle)
        .catch((err) => {
          if (!closed && onError) onError(err);
        });
    }, 600);
  };

  if (typeof EventSource !== "undefined") {
    source = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/events`);
    source.onmessage = (event) => {
      try {
        handle(JSON.parse(event.data) as JobInfo);
      } catch {
        // ignore malformed heartbeat/frame
      }
    };
    source.onerror = () => {
      if (closed) return;
      if (source) {
        source.close();
        source = null;
      }
      // Stream ended unexpectedly: make sure we still learn the final state.
      void getJob(jobId)
        .then(handle)
        .catch(() => startPolling());
    };
  } else {
    startPolling();
  }

  return () => {
    closed = true;
    if (source) {
      source.close();
      source = null;
    }
    if (interval !== null) {
      window.clearInterval(interval);
      interval = null;
    }
  };
}

export async function generateLyricsDraft(trackId: string, durationLimitSec?: number) {
  const q = durationLimitSec ? `?duration_limit_sec=${encodeURIComponent(String(durationLimitSec))}` : "";
  return request<any>(`/api/tracks/${encodeURIComponent(trackId)}/lyrics/generate${q}`, { method: "POST" });
}

export function planFootage(
  trackId: string,
  body: { variant?: number; seed?: number | null; keep_locked?: boolean; duration_limit_sec?: number | null; start_sec?: number | null; start_mode?: "start" | "chorus" | "auto"; allow_fallback_background?: boolean; background_mode?: "auto" | "mood" | "footage" },
) {
  return request<any>(`/api/tracks/${encodeURIComponent(trackId)}/footage/plan`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function startRender(
  trackId: string,
  body: { variants?: number; seed?: number | null; qa_strict?: boolean },
) {
  return request<any>(`/api/tracks/${encodeURIComponent(trackId)}/render`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getRenderReport(jobId: string, variant = 1) {
  return request<any>(`/api/renders/${encodeURIComponent(jobId)}/report?variant=${variant}`);
}

export function renderFileUrl(jobId: string, variant = 1): string {
  return `/api/renders/${encodeURIComponent(jobId)}/file?variant=${variant}`;
}

export function formatDuration(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const total = Math.max(0, Math.round(value));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (value < 1024) return `${value} Б`;
  const units = ["КБ", "МБ", "ГБ", "ТБ"];
  let size = value / 1024;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  const digits = size >= 100 ? 0 : size >= 10 ? 1 : 2;
  return `${size.toFixed(digits).replace(".", ",")} ${units[unit]}`;
}
