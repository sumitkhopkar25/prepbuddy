export type Status = "PENDING" | "PROCESSING" | "FAILED" | "SUCCEEDED";
export type CV = { id: string; status: Status; original_filename: string | null; created_at: string };
export type Extraction = {
  id: string;
  status: Status;
  failure_code: string | null;
  draft_version_id: string | null;
  new_revision_available: boolean;
};
export const labels = {
  current_role: "Current role",
  experience_years: "Years of experience",
  skills: "Skills",
  projects: "Projects",
  domains: "Domains",
  achievements: "Achievements",
  seniority_signals: "Seniority signals",
};
export type Fields = { current_role: string | null; experience_years: string | null } & Record<
  "skills" | "projects" | "domains" | "achievements" | "seniority_signals", string[]
>;
type JsonValue = null | boolean | number | string | JsonValue[] | { [key: string]: JsonValue };
type SnapshotFields = Pick<Fields, "current_role" | "experience_years" | "skills"> & Record<
  "projects" | "domains" | "achievements" | "seniority_signals", JsonValue
>;
export type Metadata = {
  id: string;
  version: number;
  is_active: boolean;
  is_user_confirmed: boolean;
  created_at: string;
};
export type Profile = Metadata & {
  fields: SnapshotFields;
  evidence: { field_name: string; excerpt: string }[];
  corrected_fields: string[];
  confirmed_version_id: string | null;
  is_reviewable: boolean;
};
export type Page<T, C = string> = { items: T[]; next_cursor: C | null };

const root = "/api/prep";
export const candidate = "/candidates/me";
export const documents = `${candidate}/cv/documents`;
export const profileRuns = `${candidate}/profile-extractions`;
export const profiles = `${candidate}/profiles`;

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

function failure(status: number, body: unknown) {
  const detail = (body as { detail?: unknown } | null)?.detail;
  return new ApiError(
    status,
    status === 401 ? "Your session ended. Sign in again to continue." :
      typeof detail === "string" ? detail : "The request could not be completed.",
  );
}

export async function api<T>(path: string, data?: object, method: "POST" | "PUT" = "POST"): Promise<T> {
  const response = await fetch(root + path, data === undefined ? { cache: "no-store" } : {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  if (!response.ok) throw failure(response.status, await response.json().catch(() => null));
  try {
    return await response.json() as T;
  } catch {
    // A parse error can include a fragment of the response, including CV data.
    throw new ApiError(response.status, "The response could not be read. Please try again.");
  }
}

export async function optional<T>(path: string) {
  try {
    return await api<T>(path);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

const uploadIdleMs = 35_000;
const uploadResponseMs = 35_000;

export function upload(file: File, onProgress: (progress: number) => void): Promise<CV> {
  return new Promise((resolve, reject) => {
    const data = new FormData();
    data.set("file", file);
    const request = new XMLHttpRequest();
    request.open("POST", `${root}${candidate}/cv/files`);
    request.responseType = "json";
    // XHR's built-in timeout includes the entire transfer, even on an active link.
    let timer: number;
    let transferred = 0;
    function setDeadline(ms: number) {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => request.abort(), ms);
    }
    request.upload.onprogress = (event) => {
      if (event.loaded <= transferred) return;
      transferred = event.loaded;
      setDeadline(uploadIdleMs);
      if (event.lengthComputable) onProgress(Math.round(event.loaded / event.total * 100));
    };
    request.upload.onload = () => setDeadline(uploadResponseMs);
    request.onloadend = () => window.clearTimeout(timer);
    request.onload = () => {
      if (request.status === 202) resolve(request.response);
      else reject(failure(request.status, request.response));
    };
    request.onerror = request.onabort = () => reject(new Error("The CV upload could not be completed."));
    request.send(data);
    setDeadline(uploadIdleMs);
  });
}

export function requestError(problem: unknown) {
  return problem instanceof Error ? problem : new Error("Something went wrong.");
}
