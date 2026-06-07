"""
PyMuPDF parser adapter.

Schema transformer: PyMuPDF blocks/tables/images → ParsedDocument.
Lightweight, no ML models, ~50 MB footprint.
"""
from __future__ import annotations

import fitz  # PyMuPDF

from .base import BaseParserAdapter
from .schema import ParsedDocument, ParsedImage, ParsedTable


class PyMuPDFAdapter(BaseParserAdapter):

    @property
    def name(self) -> str:
        return "pymupdf"

    def parse(self, pdf_bytes: bytes, doc_id: str, filename: str) -> ParsedDocument:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        page_count = doc.page_count

        paragraphs: list[str] = []
        tables: list[ParsedTable] = []
        images: list[ParsedImage] = []

        for page_num, page in enumerate(doc, start=1):
            # block_type 0 = text, 1 = image
            for block in page.get_text("blocks"):
                if block[6] == 0:
                    text = block[4].strip()
                    if text:
                        paragraphs.append(text)

            try:
                for table in page.find_tables():
                    cells = table.extract()
                    if not cells:
                        continue
                    headers = [str(h or "") for h in cells[0]]
                    rows = [[str(c or "") for c in row] for row in cells[1:]]
                    tables.append(ParsedTable(columns=headers, rows=rows, page=page_num))
            except Exception:
                pass

            for _ in page.get_images(full=False):
                images.append(ParsedImage(caption="", page=page_num))

        doc.close()

        return ParsedDocument(
            document_id=doc_id,
            filename=filename,
            page_count=page_count,
            paragraphs=paragraphs,
            tables=tables,
            images=images,
            parser=self.name,
        )
