# doc-pipeline

Self-hosted document intelligence pipeline. Upload one or many documents (PDF / DOCX / PPTX / image); they get converted to Markdown by **Docling**, summarized by a local **llama.cpp** model, and persisted in **Postgres** — all orchestrated through **MinIO** object-storage events. A **Next.js 16** frontend shows the raw converted document and an AI analysis per file, with embedded images rendered inline.

See **[`PROJECT.md`](./PROJECT.md)** for the full architecture, route map, module breakdown, and run / restart / stop commands.

## Quick start

```bash
# 1. Backend stack
docker compose up -d --build

# 2. Frontend dev server
cd doc-pipeline-frontend
npm install
npm run dev
```

Open <http://localhost:3000> → register an account → upload files → view Analysis / Converted Document tabs.

| Service | URL |
|---|---|
| Web UI | http://localhost:3000 |
| FastAPI | http://localhost:8000 |
| Postgres | localhost:5433 (`docuser` / `docpass` / `docpipeline`) |
| MinIO API | http://localhost:9002 |
| MinIO console | http://localhost:9003 (`minioadmin` / `minioadmin`) |
| llama.cpp | http://localhost:8081 |

## Repository layout

```
doc-pipeline/
├── docker-compose.yml          # minio, llm (llama.cpp), postgres, docling-worker
├── docling-worker/             # FastAPI backend + Docling pipeline
├── doc-pipeline-frontend/      # Next.js 16 + Tailwind 4 frontend
└── models/                     # local GGUF models (gitignored)
```

The `models/` directory and the `venv/`, `node_modules/`, `.next/`, `outputs/`, `downloads/` folders are gitignored — pull the GGUF (e.g. from Hugging Face) into `models/` before `docker compose up` for the LLM service to start.
