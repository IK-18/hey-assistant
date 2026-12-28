from pathlib import Path

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from assistant.tools.documents import preview_document, read_document


def _write_simple_pdf(path: Path, text: str) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    # pypdf blank pages have no text; write a tiny content stream.
    stream = DecodedStreamObject()
    safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream.set_data(f"BT /F1 12 Tf 40 250 Td ({safe}) Tj ET".encode("latin-1", errors="replace"))
    page[NameObject("/Contents")] = stream
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    resources = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    page[NameObject("/Resources")] = resources
    with path.open("wb") as handle:
        writer.write(handle)


def test_read_plain_text(tmp_path):
    path = tmp_path / "note.txt"
    path.write_text("Please collect the prescription on Friday.", encoding="utf-8")
    assert "prescription" in read_document(path)


def test_read_docx(tmp_path):
    path = tmp_path / "letter.docx"
    document = Document()
    document.add_paragraph("Dear Mr Okonkwo,")
    document.add_paragraph("Your appointment is on Monday at 10.")
    document.save(path)
    text = read_document(path)
    assert "Okonkwo" in text
    assert "Monday" in text


def test_read_pdf(tmp_path):
    path = tmp_path / "bill.pdf"
    _write_simple_pdf(path, "Hospital bill total 40")
    text = read_document(path)
    assert "Hospital bill total 40" in text


def test_preview_is_short(tmp_path):
    path = tmp_path / "long.txt"
    path.write_text("One. Two. Three. Four. Five. Six.", encoding="utf-8")
    preview = preview_document(path, sentences=2)
    assert "One" in preview
    assert "Six" not in preview
