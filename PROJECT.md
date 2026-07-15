# Doc Pipeline

Self-hosted, end-to-end document intelligence pipeline. Upload one or many documents (PDF / DOCX / PPTX / image); they get converted to Markdown by **Docling**, summarized by a local **llama.cpp** model, and persisted in **Postgres** — all orchestrated through **MinIO** object-storage events. A **Next.js 16** frontend shows the raw converted document and an AI analysis per file, with embedded images rendered inline.

The whole stack runs on **Docker Compose**: a reverse-proxy-friendly single-port UI on `:3000`, an auth-protected REST API on `:8000`, MinIO on `:9002/:9003`, Postgres on `:5433`, and the LLM server on `:8081`.

---

## Repository layout

```
doc-pipeline/
├── docker-compose.yml          # minio, llm (llama.cpp), postgres, docling-worker
├── app.py                      # (legacy/out-of-date root stub, kept for archive)
├── PROJECT.md                  # this file
├── docling-worker/             # FastAPI backend + Docling pipeline
│   ├── app.py                  # routes: /auth/*, /upload, /upload-batch, /documents, /minio-webhook
│   ├── auth.py                 # JWT (HS256) password hashing + bearer auth
│   ├── converter.py            # Docling wrapper (single-file & multi-file batch → Markdown + base64 images)
│   ├── synthesizer.py          # llama.cpp client (OpenAI-compatible /v1/chat/completions)
│   ├── storage.py              # MinIO S3 client (upload/download + .dockerignore excludes venv)
│   ├── db.py                   # SQLAlchemy models: User, Document; init/get/insert helpers
│   ├── requirements.txt
│   ├── Dockerfile              # python:3.12-slim + Docling system libs
│   └── .dockerignore           # excludes venv/, __pycache__/, downloads/, outputs/
├── doc-pipeline-frontend/      # Next.js 16 + Tailwind 4 frontend
│   ├── src/app/
│   │   ├── layout.tsx          # root layout (dark theme)
│   │   ├── globals.css         # Tailwind + typography plugin
│   │   ├── page.tsx            # login + register UI (combined form)
│   │   ├── upload/page.tsx     # drag-and-drop multi-file uploader
│   │   └── documents/
│   │       ├── page.tsx        # list of user's documents (status pills)
│   │       └── [id]/page.tsx   # detail with Analysis / Converted Document tabs (tabbed Markdown render)
│   ├── src/lib/
│   │   ├── api.ts              # REST client + typed Doc models; localStorage token store
│   │   └── useRequireAuth.ts   # client-side auth gate hook
│   └── src/components/Navbar.tsx
└── models/
    └── Llama-3.2-3B-Instruct-Q4_K_M.gguf  # local summarizer
```

---

## How the pipeline works

```
┌─────────────┐  multipart/JSON  ┌─────────────────┐  PutObject  ┌─────────┐
│ Next.js UI  │ ───────────────▶ │  FastAPI worker │ ─────────▶ │  MinIO  │
│  :3000      │ ◀─────── JWT ─── │     :8000       │            │ :9002   │
└─────────────┘                  └────────┬────────┘            └────┬────┘
                                          │                          │
                                          │ create_user / token      │ webhook (per object)
                                          ▼                          ▼
                                   ┌─────────────────┐         ┌─────────────────┐
                                   │    Postgres     │ ◀────── │  Docling        │
                                   │   users + docs  │         │  → Markdown     │
                                   │      :5433      │         │  → llama.cpp    │
                                   └─────────────────┘         │  → DB insert    │
                                                                 │     :8081       │
                                                                 └─────────────────┘
```

1. User registers / logs in → receives a **JWT** (`POST /auth/register` or `/auth/login`). The frontend stores it in `localStorage` and sends it as `Authorization: Bearer …`.
2. User drops one **or many** files onto `/upload`. Each file is uploaded either via `/upload` (single, key = `{user_id}/{filename}`) or `/upload-batch` (multi, key = `{user_id}/{batch_id}/{filename}`).
3. MinIO fires a `s3:ObjectCreated:*` event → FastAPI webhook at `/minio-webhook`.
4. The webhook:
   - **Single-file keys** (`{user_id}/foo.pdf`) → downloaded, converted, summarized, inserted as one row.
   - **Batch keys** (`{user_id}/{batch_id}/foo.pdf`) → first event waits a few seconds for siblings, then converts **all files together** (one Markdown with per-file sections + one merged synthesis) and inserts a single row.
5. The frontend polls `/documents` and renders the result on `/documents/<id>`.

---

## Backend (`docling-worker/`)

### `app.py` routes

| Route | Auth | Purpose |
|---|---|---|
| `GET /` | — | health check |
| `POST /auth/register` | — | create user (`{email, password}`) |
| `POST /auth/login` | — | OAuth2 form → JWT (`{access_token, token_type}`) |
| `POST /upload` | bearer | upload **one** file → MinIO key `{user_id}/{filename}` |
| `POST /upload-batch` | bearer | upload **many** files in one request; optional `batch_name` form field |
| `GET /documents` | bearer | list the caller's documents (no `markdown_text`) |
| `GET /documents/{id}` | bearer | fetch one document incl. `markdown_text` |
| `POST /minio-webhook` | — | receives MinIO events, dispatches single-file or batch pipeline |

CORS: `allow_origins=["http://localhost:3000"]`.

### `converter.py`

- `convert_to_markdown(path)` — single Docling conversion; images embedded as **base64 data URIs** (so the frontend can render inline without a separate image endpoint).
- `convert_files_to_markdown(paths, original_filenames)` — converts several files in one Docling batch (`convert_all`); outputs one Markdown body with `# <file_name>` per file, concatenating image embeds; used by the batch webhook.

### `synthesizer.py`

Calls the local llama.cpp OpenAI-compatible endpoint at `http://llm:8080/v1/chat/completions`. Sends up to ~12 KB of the converted Markdown and asks for a structured summary; falls back to a leading slice if the document is huge.

### `storage.py`

Thin S3 (boto3) client wrapper around MinIO: `upload_file(local, key)` and `download_file(key)`. Bucket `documents` auto-created on first use.

### `auth.py`

JWT HS256 with a fixed secret (see the `InsecureKeyLengthWarning` in logs — fine for local dev). Passwords hashed with passlib/bcrypt. `get_current_user` decodes the bearer token and loads the user row.

### `db.py`

Two tables:

```sql
users(id, email UNIQUE, hashed_password, created_at)
documents(id, user_id FK, filename, s3_key, markdown_text, synthesis_text, status, created_at)
```

`init_db()` creates them on startup. `get_documents_for_user(uid)` and `get_document_for_user(id, uid)` enforce per-user isolation.

---

## Frontend (`doc-pipeline-frontend/`)

- **Next.js 16**, App Router, **React 19**, **Tailwind 4** + `@tailwindcss/typography`.
- Auth gate: `useRequireAuth` redirects unauthenticated requests to `/`.
- `src/lib/api.ts` is the single source for backend calls; it reads `NEXT_PUBLIC_API_BASE` (default `http://localhost:8000`).
- Pages:
  - `/` — combined **register / login** form (email + password, switches in place).
  - `/upload` — **multi-file** dropzone, accepts `.pdf,.docx,.pptx,.png,.jpg,.jpeg`, lets you name the batch, uploads once.
  - `/documents` — list with status pills (`completed` / `processing`).
  - `/documents/[id]` — **Analysis** (LLM summary) and **Converted Document** (raw Docling Markdown) tabs; `allowDataUri` lets `react-markdown` pass `data:image/...;base64,…` through so embedded images render.
- Tailwind for layout, dark theme by default; `Navbar` shows `Upload | My Documents | Logout`.

---

## Running it

### Prereqs

- Docker + Docker Compose v2
- NVIDIA GPU recommended for the LLM (the `docker-compose.yml` requests `nvidia` capabilities for the `llm` service; on a CPU-only box the service still runs but is slow).
- ~10 GB free for the GGUF model + HF `docling-*` model cache (mounted as the `hf_cache` named volume).

### Start

```bash
cd /home/iftakhar/doc-pipeline
docker compose up -d --build        # builds docling-worker image, pulls others
```

That brings up:

| Service | Port |
|---|---|
| Next.js (frontend, runs on host via `npm run dev` — see below) | `localhost:3000` |
| FastAPI worker | `localhost:8000` |
| Postgres | `localhost:5433` |
| MinIO API | `localhost:9002` |
| MinIO console | `localhost:9003` (root: `minioadmin` / `minioadmin`) |
| llama.cpp | `localhost:8081` |

### Frontend dev server

The frontend is not in compose; run it on the host:

```bash
cd doc-pipeline-frontend
npm install
npm run dev                         # binds http://localhost:3000
```

### Restart just the worker (after pulling new code)

```bash
cd /home/iftakhar/doc-pipeline
docker compose build docling-worker
docker compose up -d --no-deps docling-worker
```

### Stop everything

```bash
docker compose down
# add -v to wipe Postgres data and the HF cache
docker compose down -v
```

### Use it

1. Open `http://localhost:3000` → click **Register** → enter email + password.
2. Land on **Upload** → drag in 1+ files → optionally name the batch → **Upload**.
3. Watch the status card (Uploading… → Converting & analyzing…), then you're redirected to `/documents/<id>`.
4. Toggle between **Analysis** (LLM summary) and **Converted Document** (full Markdown + inline images).
5. **My Documents** lists every doc and its status.

---

## Notes & gotchas

- **Why base64-embedded images?** Keeps the markdown self-contained — no separate image-serving endpoint, no broken `src="…/assets/x.png"` paths. Trade-off: doc rows can be large (multi-MB).
- **Batch coalescing.** MinIO emits one webhook per object; the worker holds a small in-process map per `{user_id}/{batch_id}/` to gather siblings. The first event waits ~5 s for stragglers, then processes the whole batch once.
- **First-run slowness.** Docling downloads layout + table-former models from HuggingFace on first conversion (~500 MB). They're cached in the `hf_cache` volume and reused.
- **JWT secret.** Comes from the `SECRET_KEY` env (or a default) — length warning is intentional in dev only. Set a strong value before exposing publicly.
- **`auth.py` InsecureKeyLengthWarning.** Same reason; ignored.
- **CORS.** Only `http://localhost:3000` is allow-listed. If you put the frontend behind a different origin, edit `CORS_ALLOW_ORIGINS` in `app.py`.
- **Build context.** `docling-worker/.dockerignore` excludes `venv/`, `__pycache__/`, `downloads/`, and `outputs/` so the build context stays under a few MB instead of GBs.

---

## Tested end-to-end

- `POST /auth/register` → 200 → user row created.
- `POST /auth/login` → 200 → JWT returned.
- `POST /upload-batch` (with two PDFs) → 200 → two MinIO objects under `{user_id}/{batch_id}/…`.
- MinIO webhook → downloads both → Docling `convert_all` → one Markdown with two sections → llama.cpp synthesis → single `documents` row (status `completed`).
- `GET /documents` → returns the combined doc.
- `GET /documents/{id}` → returns full `markdown_text` and `synthesis_text` for the frontend's tabbed render.
