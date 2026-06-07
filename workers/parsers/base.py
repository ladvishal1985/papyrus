from __future__ import annotations

from abc import ABC, abstractmethod

from .schema import ParsedDocument


class BaseParserAdapter(ABC):
    """
    All parser adapters implement this interface.

    parse() receives raw PDF bytes and must return a ParsedDocument.
    The adapter is responsible for transforming its parser's native output
    into the canonical schema — this is the schema transformer layer.
    """

    @abstractmethod
    def parse(self, pdf_bytes: bytes, doc_id: str, filename: str) -> ParsedDocument:
        ...

    @property
    @abstractmethod
    def name(self) -> str:
        """Identifier stored in ParsedDocument.parser for traceability."""
        ...
