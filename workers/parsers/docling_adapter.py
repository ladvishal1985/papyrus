"""
Docling parser adapter — NOT active (memory requirements exceed typical Docker limits).

To enable:
  1. Resolve OOM issue (increase Docker memory or run parser outside Docker)
  2. Set PARSER_BACKEND=docling in .env / docker-compose.yml
  3. Ensure docling is in requirements.txt

Schema transformer: Docling document model → ParsedDocument.
"""
from __future__ import annotations

from .base import BaseParserAdapter
from .schema import ParsedDocument, ParsedImage, ParsedTable


class DoclingAdapter(BaseParserAdapter):

    @property
    def name(self) -> str:
        return "docling"

    def parse(self, pdf_bytes: bytes, doc_id: str, filename: str) -> ParsedDocument:
        import os
        import tempfile

        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption

        pipeline_opts = PdfPipelineOptions(do_ocr=False, do_table_structure=False)
        converter = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_opts)}
        )

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(pdf_bytes)
            tmp_path = tmp.name

        try:
            result = converter.convert(tmp_path)
        finally:
            os.unlink(tmp_path)

        dl_doc = result.document

        # --- schema transformer ---
        paragraphs: list[str] = []
        tables: list[ParsedTable] = []
        images: list[ParsedImage] = []

        for element, _level in dl_doc.iterate_items():
            tag = type(element).__name__
            if tag == "TextItem":
                text = element.text.strip()
                if text:
                    paragraphs.append(text)
            elif tag == "TableItem":
                try:
                    df = element.export_to_dataframe()
                    tables.append(ParsedTable(
                        columns=list(df.columns),
                        rows=[[str(c) for c in row] for row in df.values.tolist()],
                    ))
                except Exception:
                    pass
            elif tag == "PictureItem":
                images.append(ParsedImage(caption=getattr(element, "caption", "")))

        page_count = len(dl_doc.pages) if hasattr(dl_doc, "pages") else 0

        return ParsedDocument(
            document_id=doc_id,
            filename=filename,
            page_count=page_count,
            paragraphs=paragraphs,
            tables=tables,
            images=images,
            parser=self.name,
        )
