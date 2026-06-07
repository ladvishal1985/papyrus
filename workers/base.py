"""
Abstract BaseWorker — the future-slot pattern.

To add a new processing stage:
  1. Subclass BaseWorker
  2. Override `process(doc_id, fields)` — all infrastructure is inherited
  3. Register a new Celery task that calls `worker.run(msg_id, fields)`
  4. Add a new Redis stream and consumer group in config
"""
import logging
import uuid
from abc import ABC, abstractmethod

from sqlalchemy.orm import Session

from api.config import settings  # noqa: F401 — available to subclasses via self.settings
from api.database import SessionLocal
from api.models import Document, DocumentStatus

logger = logging.getLogger(__name__)


class BaseWorker(ABC):
    """
    Lifecycle hooks called by `run()`:
      before_process  → process  → after_process
      on_success / on_failure called after process completes or raises.
    """

    settings = settings  # convenience alias

    # Subclasses set these
    worker_name: str = "base"
    in_progress_status: DocumentStatus = DocumentStatus.parsing
    success_status: DocumentStatus = DocumentStatus.parsed

    # ------------------------------------------------------------------
    # Infrastructure helpers (not overridden by subclasses normally)
    # ------------------------------------------------------------------

    def _get_session(self) -> Session:
        return SessionLocal()

    def _get_document(self, session: Session, doc_id: uuid.UUID) -> Document | None:
        return session.get(Document, doc_id)

    def _update_status(
        self,
        session: Session,
        doc: Document,
        status: DocumentStatus,
        error_message: str | None = None,
        **kwargs: object,
    ) -> None:
        doc.status = status
        if error_message is not None:
            doc.error_message = error_message
        for k, v in kwargs.items():
            setattr(doc, k, v)
        session.commit()
        logger.info("doc_id=%s status → %s", doc.id, status.value)

    # ------------------------------------------------------------------
    # Hooks — override any of these in subclasses
    # ------------------------------------------------------------------

    def before_process(self, doc: Document, fields: dict) -> None:
        """Called before process(). Useful for pre-flight checks."""

    def after_process(self, doc: Document, fields: dict, result: object) -> None:
        """Called after a successful process(). Useful for cleanup or metrics."""

    def on_success(self, doc: Document, result: object) -> None:
        """Called when process() returns without raising."""

    def on_failure(self, doc: Document, exc: Exception) -> None:
        """Called when process() raises. Default marks doc as failed."""
        logger.error("doc_id=%s worker=%s failed: %s", doc.id, self.worker_name, exc, exc_info=True)

    # ------------------------------------------------------------------
    # Core — subclasses MUST implement this
    # ------------------------------------------------------------------

    @abstractmethod
    def process(self, doc: Document, fields: dict, session: Session) -> object:
        """
        Do the actual work.
        Must return a truthy value on success.
        Must raise on failure — never silently return None.
        """

    # ------------------------------------------------------------------
    # Entry point called by Celery tasks
    # ------------------------------------------------------------------

    def run(self, msg_id: str, fields: dict) -> bool:
        doc_id_str = fields.get("document_id", "")
        try:
            doc_id = uuid.UUID(doc_id_str)
        except ValueError:
            logger.error("Invalid document_id in stream message: %r", doc_id_str)
            return False  # do not ack — message is malformed but don't crash

        session = self._get_session()
        try:
            doc = self._get_document(session, doc_id)
            if doc is None:
                logger.error("Document %s not found in DB", doc_id)
                return False

            self._update_status(session, doc, self.in_progress_status)
            self.before_process(doc, fields)

            result = self.process(doc, fields, session)

            self._update_status(session, doc, self.success_status)
            self.after_process(doc, fields, result)
            self.on_success(doc, result)
            return True

        except Exception as exc:
            try:
                doc = self._get_document(session, doc_id)
                if doc:
                    self._update_status(session, doc, DocumentStatus.failed, error_message=str(exc))
                    self.on_failure(doc, exc)
            except Exception:
                logger.exception("Failed to update error status for doc_id=%s", doc_id)
            return False

        finally:
            session.close()
