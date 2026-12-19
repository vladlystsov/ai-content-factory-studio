import { ApiError, type ProjectManifest, type SyncOutcome } from "../api";

export type LyricsWord = {
  index: number;
  start_ms: number;
  end_ms: number;
  text: string;
  confidence: number;
};

export type LyricsLine = {
  index: number;
  start_ms: number;
  end_ms: number;
  text: string;
  raw_text?: string | null;
  confidence: number;
  flags: string[];
  words: LyricsWord[];
};

export type LyricsFlags = {
  low_confidence_lines: number[];
  unknown_words: string[];
  too_fast_lines: number[];
  too_long_lines: number[];
  overlapping_lines: number[];
  empty_lines: number[];
  approximate_lines: number[];
};

export type LyricsDocument = {
  schema_version: number;
  document_id: string;
  track_id: string;
  language: string;
  source: "whisper" | "aligned" | "manual" | "imported" | string;
  version: number;
  raw_text: string;
  normalized_text: string;
  lines: LyricsLine[];
  flags: LyricsFlags;
};

export type LyricsIssue = {
  code: string;
  line: number;
  message: string;
};

export type LyricsBundle = {
  lyrics: LyricsDocument;
  lrc: string;
  path: string;
  version: number;
  manifest: ProjectManifest;
  sync: SyncOutcome | null;
};

export type LyricsValidateResponse = {
  flags: LyricsFlags;
  issues: LyricsIssue[];
  lyrics: LyricsDocument;
  normalized_text: string;
};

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
    // keep default message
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

function trackUrl(trackId: string, suffix: string): string {
  return `/api/tracks/${encodeURIComponent(trackId)}/lyrics${suffix}`;
}

export function getTrackLyrics(trackId: string): Promise<LyricsBundle> {
  return jsonRequest<LyricsBundle>(trackUrl(trackId, ""));
}

export function saveTrackLyrics(trackId: string, document: LyricsDocument): Promise<LyricsBundle> {
  return jsonRequest<LyricsBundle>(trackUrl(trackId, ""), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(document),
  });
}

export function validateTrackLyrics(
  trackId: string,
  document: LyricsDocument,
): Promise<LyricsValidateResponse> {
  return jsonRequest<LyricsValidateResponse>(trackUrl(trackId, "/validate"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(document),
  });
}

export function transcribeTrackLyrics(
  trackId: string,
  options?: { provider?: string; durationLimitSec?: number; text?: string },
): Promise<{ job: { id: string; status: string; progress: number; stage?: string | null }; job_id: string }> {
  const params = new URLSearchParams();
  if (options?.provider) params.set("provider", options.provider);
  if (options?.durationLimitSec) params.set("duration_limit_sec", String(options.durationLimitSec));
  const q = params.toString();
  return jsonRequest(trackUrl(trackId, "/transcribe") + (q ? `?${q}` : ""), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider: options?.provider, duration_limit_sec: options?.durationLimitSec, text: options?.text }),
  });
}

export function getJob(jobId: string): Promise<{ job: { id: string; status: string; progress: number; stage?: string | null; result?: any; error?: string | null } }> {
  return jsonRequest(`/api/jobs/${encodeURIComponent(jobId)}`);
}

export type LyricsTranscriberInfo = { id: string; label: string; available: boolean; requires_model_path?: boolean };

export function getLyricsTranscribers(): Promise<{ default: string; items: LyricsTranscriberInfo[] }> {
  return jsonRequest(`/api/lyrics/transcribers`);
}


export function importTrackLyrics(trackId: string, file: File): Promise<LyricsBundle> {
  const form = new FormData();
  form.append("file", file, file.name);
  return jsonRequest<LyricsBundle>(trackUrl(trackId, "/import"), {
    method: "POST",
    body: form,
  });
}

function filenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (utf8?.[1]) {
    try {
      return decodeURIComponent(utf8[1]);
    } catch {
      // fall through
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header);
  return plain?.[1] ?? fallback;
}

export async function exportTrackLyrics(
  trackId: string,
  format: "lrc" | "srt" | "ass",
  enhanced = false,
): Promise<{ blob: Blob; filename: string }> {
  const params = new URLSearchParams({ format });
  if (format === "lrc" && enhanced) params.set("enhanced", "true");
  const url = `${trackUrl(trackId, "/export")}?${params.toString()}`;
  let response: Response;
  try {
    response = await fetch(url, { credentials: "include" });
  } catch (err) {
    throw new ApiError(0, "network_error", err instanceof Error ? err.message : "Backend недоступен");
  }
  if (!response.ok) {
    throw await parseError(response, url);
  }
  return {
    blob: await response.blob(),
    filename: filenameFromDisposition(
      response.headers.get("content-disposition"),
      `lyrics-${trackId.slice(0, 8)}.${format}`,
    ),
  };
}
