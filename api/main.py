import logging
import uuid
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from api import storage, streams
from api.config import settings
from api.database import Base, check_connection as db_ok, engine, get_db
from api.models import Document, DocumentStatus
from api.schemas import DocumentResponse, HealthResponse, StatusSummary, UploadResponse

logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info("Starting Papyrus API")
    Base.metadata.create_all(bind=engine)
    storage.ensure_buckets()
    yield
    logger.info("Shutting down Papyrus API")


app = FastAPI(title="Papyrus", version="0.1.0", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Upload endpoint
# ---------------------------------------------------------------------------

@app.post("/upload", response_model=UploadResponse, status_code=201)
async def upload_documents(
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
) -> UploadResponse:
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")

    results: list[DocumentResponse] = []

    for file in files:
        if not file.filename or not file.filename.lower().endswith(".pdf"):
            raise HTTPException(
                status_code=422,
                detail=f"Only PDF files are accepted. Got: {file.filename}",
            )

        doc_id = uuid.uuid4()
        safe_name = f"{doc_id}/{file.filename}"

        # Read file content
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail=f"File {file.filename} is empty")

        if not content.lstrip()[:4] == b"%PDF":
            raise HTTPException(
                status_code=422,
                detail=f"{file.filename} is not a valid PDF (wrong file signature)",
            )

        # Save to MinIO raw-uploads bucket
        storage.upload_bytes(
            bucket=settings.minio_bucket_raw,
            key=safe_name,
            data=content,
            content_type="application/pdf",
        )
        logger.info("Stored raw PDF s3://%s/%s (%d bytes)", settings.minio_bucket_raw, safe_name, len(content))

        # Create Postgres record
        doc = Document(
            id=doc_id,
            filename=safe_name,
            original_filename=file.filename,
            status=DocumentStatus.pending,
            raw_key=safe_name,
        )
        db.add(doc)
        db.flush()  # get the id before commit

        # Publish to parse stream
        streams.publish_parse_event(doc_id, safe_name, file.filename)

        db.commit()
        db.refresh(doc)
        results.append(DocumentResponse.model_validate(doc))
        logger.info("Queued document doc_id=%s filename=%s", doc_id, file.filename)

    return UploadResponse(uploaded=results, count=len(results))


# ---------------------------------------------------------------------------
# Status endpoints
# ---------------------------------------------------------------------------

@app.get("/documents", response_model=StatusSummary)
def list_documents(db: Session = Depends(get_db)) -> StatusSummary:
    docs = db.query(Document).order_by(Document.created_at.desc()).all()
    by_status: dict[str, int] = {}
    for doc in docs:
        by_status[doc.status.value] = by_status.get(doc.status.value, 0) + 1
    return StatusSummary(
        total=len(docs),
        by_status=by_status,
        documents=[DocumentResponse.model_validate(d) for d in docs],
    )


@app.get("/documents/{document_id}", response_model=DocumentResponse)
def get_document(document_id: uuid.UUID, db: Session = Depends(get_db)) -> DocumentResponse:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return DocumentResponse.model_validate(doc)


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@app.get("/documents/{document_id}/parsed")
def get_parsed_content(document_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    if not doc.parsed_key:
        raise HTTPException(status_code=404, detail="Document has not been parsed yet")
    return storage.download_json(settings.minio_bucket_parsed, doc.parsed_key)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    pg = db_ok()
    rd = streams.check_connection()
    mn = storage.check_connection()
    return HealthResponse(
        status="ok" if all([pg, rd, mn]) else "degraded",
        postgres=pg,
        redis=rd,
        minio=mn,
    )
