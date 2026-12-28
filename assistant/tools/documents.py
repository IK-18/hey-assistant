"""Read PDF, Word, and plain-text documents so they can be summarized or spoken."""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger("hey_ik.tools.documents")

TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".log", ".json", ".xml", ".html", ".htm"}
PDF_EXTENSIONS = {".pdf"}
DOCX_EXTENSIONS = {".docx"}


class DocumentReadError(Exception):
    pass


def read_text_file(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def read_pdf(path: Path, max_pages: int | None = None) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = reader.pages
    if max_pages is not None:
        pages = pages[:max_pages]
    chunks: list[str] = []
    for page in pages:
        try:
            chunks.append(page.extract_text() or "")
        except Exception as exc:
            logger.debug("PDF page extract failed: %s", exc)
    text = "\n".join(chunk.strip() for chunk in chunks if chunk and chunk.strip())
    if not text.strip():
        raise DocumentReadError("This PDF has no readable text. It may be a scan.")
    return text


def read_docx(path: Path) -> str:
    from docx import Document

    document = Document(str(path))
    paragraphs = [p.text.strip() for p in document.paragraphs if p.text and p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text and cell.text.strip()]
            if cells:
                paragraphs.append(" | ".join(cells))
    text = "\n".join(paragraphs)
    if not text.strip():
        raise DocumentReadError("This Word document looks empty.")
    return text


def read_document(path: str | Path, max_chars: int = 20000) -> str:
    file_path = Path(path)
    if not file_path.exists() or not file_path.is_file():
        raise DocumentReadError(f"I could not find {file_path.name}.")
    suffix = file_path.suffix.lower()
    if suffix in PDF_EXTENSIONS:
        text = read_pdf(file_path)
    elif suffix in DOCX_EXTENSIONS:
        text = read_docx(file_path)
    elif suffix in TEXT_EXTENSIONS or suffix == "":
        text = read_text_file(file_path)
    else:
        raise DocumentReadError(f"I can read PDF, Word, and text files. {file_path.suffix} is not supported yet.")
    text = text.strip()
    if len(text) > max_chars:
        return text[:max_chars] + "\n[Document truncated]"
    return text


def preview_document(path: str | Path, sentences: int = 4) -> str:
    text = read_document(path, max_chars=4000)
    parts = [part.strip() for part in text.replace("\n", " ").split(".") if part.strip()]
    chosen = parts[:sentences]
    if not chosen:
        return text[:400]
    return ". ".join(chosen) + "."
