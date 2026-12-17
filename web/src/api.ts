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

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url, { headers: { Accept: "application/json" } });
  if (!response.ok) {
    throw new Error(`${url}: HTTP ${response.status}`);
  }
  return (await response.json()) as T;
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
