"""
Parser worker — reads PDFs from MinIO, runs the configured parser adapter,
fans out to summarize and vectorize streams.

Switch parsers by setting PARSER_BACKEND in .env / docker-compose.yml.

Run with:
  python -m workers.parser
"""
import logging
import socket

from sqlalchemy.orm import Session

from api import storage, streams
from api.config import settings
from api.models import Document, DocumentStatus
from workers.base import BaseWorker
from workers.parsers import get_adapter
from workers.stream_consumer import consume_forever

logger = logging.getLogger(__name__)


class ParserWorker(BaseWorker):
    worker_name = "parser"
    in_progress_status = DocumentStatus.parsing
    success_status = DocumentStatus.parsed

    def __init__(self) -> None:
        super().__init__()
        self._adapter = get_adapter(settings.parser_backend)
        logger.info("Parser using backend: %s", self._adapter.name)

    def process(self, doc: Document, fields: dict, session: Session) -> dict:
        raw_key = fields.get("raw_key") or doc.raw_key
        if not raw_key:
            raise ValueError(f"No raw_key for doc {doc.id}")

        pdf_bytes = storage.download_bytes(settings.minio_bucket_raw, raw_key)
        logger.info("Downloaded %d bytes for doc_id=%s", len(pdf_bytes), doc.id)

        parsed = self._adapter.parse(pdf_bytes, str(doc.id), doc.original_filename)

        parsed_key = f"{doc.id}/parsed.json"
        storage.upload_json(settings.minio_bucket_parsed, parsed_key, parsed.to_storage_dict())

        doc.parsed_key = parsed_key
        doc.page_count = parsed.page_count
        session.commit()

        payload = {
            "document_id": str(doc.id),
            "parsed_key": parsed_key,
            "filename": doc.original_filename,
        }
        streams.publish_to_stream(settings.stream_summarize, payload)
        streams.publish_to_stream(settings.stream_vectorize, payload)

        logger.info(
            "Parsed doc_id=%s backend=%s pages=%d paragraphs=%d tables=%d",
            doc.id, parsed.parser, parsed.page_count,
            len(parsed.paragraphs), len(parsed.tables),
        )

        return parsed.to_storage_dict()


if __name__ == "__main__":
    worker = ParserWorker()
    consume_forever(
        stream=settings.stream_parse,
        group=settings.consumer_group_parser,
        consumer_name=f"parser-{socket.gethostname()}",
        handler=worker.run,
    )
