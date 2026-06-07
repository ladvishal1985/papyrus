"""
Parser registry — returns the correct adapter for a given backend name.

To add a new parser:
  1. Implement BaseParserAdapter in a new module
  2. Add an entry to _REGISTRY below
"""
from __future__ import annotations

from .base import BaseParserAdapter

_REGISTRY: dict[str, str] = {
    "pymupdf":  "workers.parsers.pymupdf_adapter.PyMuPDFAdapter",
    "docling":  "workers.parsers.docling_adapter.DoclingAdapter",
}


def get_adapter(backend: str) -> BaseParserAdapter:
    path = _REGISTRY.get(backend)
    if path is None:
        available = ", ".join(_REGISTRY)
        raise ValueError(f"Unknown parser backend '{backend}'. Available: {available}")

    module_path, cls_name = path.rsplit(".", 1)
    import importlib
    module = importlib.import_module(module_path)
    cls = getattr(module, cls_name)
    return cls()
