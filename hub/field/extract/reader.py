"""Entry point for reading one document. Placeholder until the readers land."""
from . import DocumentReading


def read_document(pages: list[bytes], doc_type: str, llama_url: str = "") -> DocumentReading:
    return DocumentReading(doc_type)
