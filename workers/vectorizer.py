"""
Vectorizer worker — reads parsed JSON from MinIO, performs hierarchical
chunking (stub), saves chunk metadata to MinIO.

Hierarchical chunking strategy (stub — real embeddings added in a later phase):
  Level 1: Paragraph (one chunk per paragraph)
  Level 2: Section (group of N consecutive paragraphs)
  Level 3: Document (full-text chunk for global context)

Run with:
  celery -A workers.vectorizer worker --loglevel=info -Q celery
"""
import logging
import socket

from sqlalchemy.orm import Session

from api import storage
from api.config import settings
from api.models import Document, DocumentStatus
from workers.base import BaseWorker
from workers.celery_app import celery_app
from workers.stream_consumer import consume_forever

logger = logging.getLogger(__name__)

_SECTION_SIZE = 5  # paragraphs per section-level chunk


class VectorizerWorker(BaseWorker):
    worker_name = "vectorizer"
    in_progress_status = DocumentStatus.vectorizing
    success_status = DocumentStatus.vectorized

    def _build_chunks(self, paragraphs: list[str], document_id: str) -> list[dict]:
        chunks: list[dict] = []

        # Level 1 — paragraph chunks
        for i, para in enumerate(paragraphs):
            chunks.append({
                "chunk_id": f"{document_id}:para:{i}",
                "level": "paragraph",
                "index": i,
                "text": para,
                "embedding": None,  # placeholder — fill with real model output later
            })

        # Level 2 — section chunks (sliding groups of _SECTION_SIZE paragraphs)
        for i in range(0, len(paragraphs), _SECTION_SIZE):
            section_text = " ".join(paragraphs[i : i + _SECTION_SIZE])
            chunks.append({
                "chunk_id": f"{document_id}:section:{i // _SECTION_SIZE}",
                "level": "section",
                "index": i // _SECTION_SIZE,
                "text": section_text,
                "embedding": None,
            })

        # Level 3 — document chunk
        if paragraphs:
            chunks.append({
                "chunk_id": f"{document_id}:document",
                "level": "document",
                "index": 0,
                "text": " ".join(paragraphs),
                "embedding": None,
            })

        return chunks

    def process(self, doc: Document, fields: dict, session: Session) -> dict:
        parsed_key = fields.get("parsed_key") or doc.parsed_key
        if not parsed_key:
            raise ValueError(f"No parsed_key for doc {doc.id}")

        parsed = storage.download_json(settings.minio_bucket_parsed, parsed_key)
        paragraphs: list[str] = parsed.get("paragraphs", [])

        chunks = self._build_chunks(paragraphs, str(doc.id))

        vector_obj = {
            "document_id": str(doc.id),
            "filename": doc.original_filename,
            "chunk_count": len(chunks),
            "chunks": chunks,
        }

        vector_key = f"{doc.id}/vectors.json"
        storage.upload_json(settings.minio_bucket_vectors, vector_key, vector_obj)

        doc.vector_key = vector_key
        doc.chunk_count = len(chunks)
        session.commit()

        logger.info(
            "Vectorized doc_id=%s paragraphs=%d → %d chunks",
            doc.id, len(paragraphs), len(chunks),
        )
        return vector_obj


@celery_app.task(name="workers.vectorizer.run_consumer", bind=True, max_retries=None)
def run_consumer(self):  # type: ignore[no-untyped-def]
    worker = VectorizerWorker()
    consume_forever(
        stream=settings.stream_vectorize,
        group=settings.consumer_group_vectorizer,
        consumer_name=f"vectorizer-{self.request.id or 'local'}",
        handler=worker.run,
    )


if __name__ == "__main__":
    worker = VectorizerWorker()
    consume_forever(
        stream=settings.stream_vectorize,
        group=settings.consumer_group_vectorizer,
        consumer_name=f"vectorizer-{socket.gethostname()}",
        handler=worker.run,
    )
