import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.database import Base


class DocumentStatus(str, enum.Enum):
    pending = "pending"
    parsing = "parsing"
    parsed = "parsed"
    summarizing = "summarizing"
    summarized = "summarized"
    vectorizing = "vectorizing"
    vectorized = "vectorized"
    complete = "complete"
    failed = "failed"


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[DocumentStatus] = mapped_column(
        Enum(DocumentStatus), nullable=False, default=DocumentStatus.pending, index=True
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # MinIO object keys
    raw_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    parsed_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    summary_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    vector_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    # Metadata populated by workers
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
