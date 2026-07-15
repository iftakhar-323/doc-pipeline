// Central place for talking to the FastAPI backend.
// Change this if your backend runs somewhere other than localhost:8000.
const API_BASE = process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";

const TOKEN_KEY = "doc_pipeline_token";

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string) {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY);
}

function authHeaders(): HeadersInit {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

// FastAPI error bodies come in two shapes:
//   { detail: "Some message" }                      -- our own HTTPException calls
//   { detail: [{ type, loc, msg, ... }, ...] }       -- pydantic validation errors
// This normalizes both into a single readable string.
async function extractErrorMessage(res: Response, fallback: string): Promise<string> {
  let body: unknown;
  try {
    body = await res.json();
  } catch {
    return fallback;
  }
  const detail = (body as { detail?: unknown })?.detail;
  if (!detail) return fallback;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        if (d && typeof d === "object" && "msg" in d) {
          const loc = Array.isArray((d as { loc?: unknown[] }).loc)
            ? (d as { loc: unknown[] }).loc.join(".")
            : "";
          return loc ? `${loc}: ${(d as { msg: string }).msg}` : (d as { msg: string }).msg;
        }
        return String(d);
      })
      .join("; ");
  }
  return fallback;
}

export interface DocumentSummary {
  id: number;
  filename: string;
  status: string;
  synthesis_text: string;
  created_at: string;
}

export interface DocumentDetail extends DocumentSummary {
  markdown_text: string;
}

export async function register(email: string, password: string) {
  const res = await fetch(`${API_BASE}/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Registration failed"));
  }
  return res.json();
}

export async function login(email: string, password: string) {
  // Backend expects OAuth2PasswordRequestForm -> form-urlencoded, field name "username"
  const body = new URLSearchParams();
  body.set("username", email);
  body.set("password", password);

  const res = await fetch(`${API_BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: body.toString(),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Login failed"));
  }
  const data = await res.json();
  setToken(data.access_token);
  return data;
}

export async function uploadDocument(file: File) {
  const formData = new FormData();
  formData.append("file", file);

  const res = await fetch(`${API_BASE}/upload`, {
    method: "POST",
    headers: authHeaders(),
    body: formData,
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Upload failed"));
  }
  return res.json();
}

export async function uploadBatch(files: File[], batchName?: string) {
  // Sends several files as one multipart/form-data POST. The backend
  // bundles them under a single shared batch_id in MinIO, then converts
  // and summarizes them together so the result lands as ONE document
  // row containing a combined markdown string (with per-file section
  // headers) and ONE synthesis text.
  const formData = new FormData();
  for (const file of files) formData.append("files", file);
  if (batchName) formData.append("batch_name", batchName);

  const res = await fetch(`${API_BASE}/upload-batch`, {
    method: "POST",
    headers: authHeaders(),
    body: formData,
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Batch upload failed"));
  }
  return res.json();
}

export async function listDocuments(): Promise<DocumentSummary[]> {
  const res = await fetch(`${API_BASE}/documents`, {
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error(await extractErrorMessage(res, "Failed to fetch documents"));
  return res.json();
}

export async function getDocument(id: number): Promise<DocumentDetail> {
  const res = await fetch(`${API_BASE}/documents/${id}`, {
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error(await extractErrorMessage(res, "Failed to fetch document"));
  return res.json();
}