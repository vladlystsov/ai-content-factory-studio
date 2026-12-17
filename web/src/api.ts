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
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...(options.body ? { "Content-Type": "application/json" } : {}),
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
