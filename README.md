# Papyrus

A production-style document processing pipeline for learning Kubernetes, Celery, and Redis Streams.

## Architecture

```
Client → FastAPI → MinIO (raw-uploads) → docs:parse stream
                 ↘ Postgres (pending)

Parser worker   → Docling → MinIO (parsed-docs) → docs:summarize + docs:vectorize (fan-out)
                           → Postgres (parsed)

Summarizer      → MinIO (summaries) → Postgres (summarized)
Vectorizer      → MinIO (vectors)   → Postgres (vectorized)

Streamlit dashboard polls Postgres every 2s
```

## Phase 1 — Local (no Docker)

### Prerequisites

```bash
brew install postgresql@16 redis minio
brew services start postgresql@16
brew services start redis
minio server ~/minio-data &   # or brew services start minio
```

### Setup

```bash
cd papyrus
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Create database
createdb papyrus
createuser papyrus
psql -c "ALTER USER papyrus WITH PASSWORD 'papyrus';"
psql -c "GRANT ALL PRIVILEGES ON DATABASE papyrus TO papyrus;"

# Copy and edit env
cp .env.example .env

# Run migrations
alembic upgrade head
```

### Run

```bash
honcho start
```

This starts all 5 processes (api, parser, summarizer, vectorizer, dashboard) with prefixed, colour-coded log output. Ctrl-C stops all of them cleanly.

To run a single process:

```bash
honcho start api
honcho start parser
```

### Upload a PDF

```bash
curl -X POST http://localhost:8000/upload \
  -F "files=@/path/to/document.pdf"
```

### Check status

```bash
curl http://localhost:8000/documents | python -m json.tool
curl http://localhost:8000/health
```

Dashboard: http://localhost:8501  
MinIO Console: http://localhost:9000 (minioadmin / minioadmin)  
API docs: http://localhost:8000/docs

## Phase 2 — Docker Compose

```bash
docker compose up --build
```

The `migrate` service runs `alembic upgrade head` as an init container before the API and workers start.

## Adding a new processing stage (future-slot pattern)

1. Subclass `BaseWorker` in a new file under `workers/`
2. Set `worker_name`, `in_progress_status`, `success_status`
3. Implement `process(doc, fields, session) → dict`
4. Add a new stream name + consumer group to `.env`
5. Fan out to the new stream from whichever upstream worker produces the input
6. Add a service to `docker-compose.yml`

No changes needed to `BaseWorker` itself.

## Document status flow

```
pending → parsing → parsed → summarizing → summarized → vectorizing → vectorized → complete
                                                                                  ↘ failed (any stage)
```
