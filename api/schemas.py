import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from api.models import DocumentStatus


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    original_filename: str
    status: DocumentStatus
    error_message: str | None
    page_count: int | None
    chunk_count: int | None
    created_at: datetime
    updated_at: datetime


class UploadResponse(BaseModel):
    uploaded: list[DocumentResponse]
    count: int


class StatusSummary(BaseModel):
    total: int
    by_status: dict[str, int]
    documents: list[DocumentResponse]


class HealthResponse(BaseModel):
    status: str
    postgres: bool
    redis: bool
    minio: bool
