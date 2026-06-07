"""
Summarizer worker — reads parsed JSON from MinIO, generates a summary
(placeholder: first 500 chars of concatenated paragraphs), saves to MinIO.

Run with:
  celery -A workers.summarizer worker --loglevel=info -Q celery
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

_SUMMARY_MAX_CHARS = 500


class SummarizerWorker(BaseWorker):
    worker_name = "summarizer"
    in_progress_status = DocumentStatus.summarizing
    success_status = DocumentStatus.summarized

    def process(self, doc: Document, fields: dict, session: Session) -> dict:
        parsed_key = fields.get("parsed_key") or doc.parsed_key
        if not parsed_key:
            raise ValueError(f"No parsed_key for doc {doc.id}")

        parsed = storage.download_json(settings.minio_bucket_parsed, parsed_key)

        # ----------------------------------------------------------------
        # Placeholder summarization — concatenate paragraphs, take first N chars.
        # Replace this with an LLM call (e.g. Claude API) in a later phase.
        # ----------------------------------------------------------------
        full_text = "\n".join(parsed.get("paragraphs", []))
        summary_text = full_text[:_SUMMARY_MAX_CHARS]
        if len(full_text) > _SUMMARY_MAX_CHARS:
            summary_text += "…"

        summary_obj = {
            "document_id": str(doc.id),
            "filename": doc.original_filename,
            "summary": summary_text,
            "char_count": len(full_text),
            "paragraph_count": len(parsed.get("paragraphs", [])),
        }

        summary_key = f"{doc.id}/summary.json"
        storage.upload_json(settings.minio_bucket_summaries, summary_key, summary_obj)

        doc.summary_key = summary_key
        session.commit()

        logger.info(
            "Summarized doc_id=%s chars=%d → %d chars summary",
            doc.id, len(full_text), len(summary_text),
        )
        return summary_obj


@celery_app.task(name="workers.summarizer.run_consumer", bind=True, max_retries=None)
def run_consumer(self):  # type: ignore[no-untyped-def]
    worker = SummarizerWorker()
    consume_forever(
        stream=settings.stream_summarize,
        group=settings.consumer_group_summarizer,
        consumer_name=f"summarizer-{self.request.id or 'local'}",
        handler=worker.run,
    )


if __name__ == "__main__":
    worker = SummarizerWorker()
    consume_forever(
        stream=settings.stream_summarize,
        group=settings.consumer_group_summarizer,
        consumer_name=f"summarizer-{socket.gethostname()}",
        handler=worker.run,
    )
