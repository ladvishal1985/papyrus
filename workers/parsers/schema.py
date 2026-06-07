"""
Canonical parsed-document schema.

Every parser adapter must produce a ParsedDocument. Downstream workers
(summarizer, vectorizer) consume only this type — they are decoupled from
whichever parser backend is active.
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class ParsedTable(BaseModel):
    columns: list[str]
    rows: list[list[str]]
    page: int | None = None


class ParsedImage(BaseModel):
    caption: str = ""
    page: int | None = None


class ParsedDocument(BaseModel):
    document_id: str
    filename: str
    page_count: int
    paragraphs: list[str]
    tables: list[ParsedTable] = Field(default_factory=list)
    images: list[ParsedImage] = Field(default_factory=list)
    parser: str = ""          # which adapter produced this
    metadata: dict = Field(default_factory=dict)

    def to_storage_dict(self) -> dict:
        return self.model_dump()
