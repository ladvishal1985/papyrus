# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Papyrus is a document processing pipeline built to learn Kubernetes, Celery, and Redis Streams. It ingests PDFs, parses them with PyMuPDF, then fans out to summarization and vectorization stages. Status is tracked in Postgres and visible via a Streamlit dashboard.

## Kubernetes learning approach

The `k8s/` directory contains phase-by-phase Kubernetes exercises. Each phase has a README explaining concepts and a hands-on section.

**When working through a phase, do NOT just apply files automatically.** Instead:
1. Explain what each file/concept does before running any command
2. Show the user the command and explain what it does
3. Let the user run it (or confirm before running)
4. After each command, explain what the output means
5. Ask before moving to the next step

The goal is learning Kubernetes, not just getting resources applied. Treat each `kubectl` command as a teaching moment.

## First-time setup

```bash
cp .env.example .env
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Prerequisites: PostgreSQL 16, Redis, MinIO running locally.

## Running locally

```bash
source .venv/bin/activate
alembic upgrade head      # run once before first start
honcho start              # starts all 5 processes from Procfile
honcho start api          # or start individual processes
```

Endpoints: API at `http://localhost:8000`, dashboard at `http://localhost:8501`, MinIO console at `http://localhost:9001` (minioadmin/minioadmin).

```bash
curl -X POST http://localhost:8000/upload -F "files=@doc.pdf"
curl http://localhost:8000/documents | python -m json.tool
curl http://localhost:8000/health
```

## Docker

```bash
docker compose up --build
```

The `migrate` service runs `alembic upgrade head` before API and workers start. MinIO console is on port 9001 (S3 API on 9000).

## Database migrations

```bash
alembic upgrade head                                    # apply migrations
alembic revision --autogenerate -m "description"        # generate new migration
```

Migrations live in `db/migrations/versions/`.

## Architecture

```
Client → FastAPI → MinIO (raw-uploads) → docs:parse stream → Postgres (pending)
Parser worker  → PyMuPDF → MinIO (parsed-docs) → docs:summarize + docs:vectorize (fan-out)
Summarizer     → MinIO (summaries) → Postgres (summarized)
Vectorizer     → MinIO (vectors)   → Postgres (vectorized)
```

**Document status flow:** `pending → parsing → parsed → summarizing → summarized → vectorizing → vectorized` (any stage can go to `failed`; `complete` exists in the enum but nothing sets it yet)

**Key modules:**
- `api/main.py` — FastAPI app; upload + status endpoints
- `api/streams.py` — Redis Streams publisher (API side)
- `api/storage.py` — MinIO S3 helpers (upload/download bytes and JSON)
- `api/config.py` — all config via `Settings` (pydantic-settings, reads `.env`)
- `workers/stream_consumer.py` — Redis Streams consumer loop with PEL recovery, graceful shutdown
- `workers/base.py` — `BaseWorker` abstract class; all workers subclass this
- `workers/{parser,summarizer,vectorizer}.py` — concrete worker implementations
- `dashboard/app.py` — Streamlit dashboard; Monitor tab polls Postgres every 2s; Upload tab is a **simulation only** (does not call the real API)

**Worker execution modes:**

In local dev (via `honcho`), workers run directly as `python -m workers.<name>` — no Celery daemon needed. The Celery task wrappers in each worker file exist for future distributed deployment; the `__main__` blocks at the bottom of each file call `consume_forever` directly and are what honcho uses.

**Stub workers:**

`SummarizerWorker` and `VectorizerWorker` are intentional stubs:
- Summarizer: truncates paragraphs to 500 chars (placeholder for an LLM call)
- Vectorizer: builds paragraph/section/document chunks with `embedding: null` (placeholder for a real embedding model)

**Adding a new processing stage (future-slot pattern):**
1. Subclass `BaseWorker`; set `worker_name`, `in_progress_status`, `success_status`
2. Implement `process(doc, fields, session) → object` (raise on failure, never return None silently)
3. Fan out to the new stream from the upstream worker that produces the input
4. Add stream name + consumer group to `.env` / `api/config.py`
5. Add a service to `docker-compose.yml` and a line to `Procfile`

`BaseWorker.run()` handles all status transitions, DB sessions, error marking, and lifecycle hooks (`before_process`, `after_process`, `on_success`, `on_failure`).
