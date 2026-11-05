"""Deterministic, synthetic PDF/DOCX bytes; no document fixtures touch disk."""

import zlib
from io import BytesIO
from zipfile import ZIP_STORED, ZipFile

from docx import Document
from pypdf import PdfWriter
from pypdf.actions import JavaScript
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    EncodedStreamObject,
    NameObject,
    NumberObject,
)

SYNTHETIC_TEXT = "Synthetic clinical teaching and research experience. " * 8


def make_pdf(
    text: str = SYNTHETIC_TEXT,
    *,
    pages: int = 1,
    encrypted: bool = False,
    active: str | None = None,
    compressed_stream: bytes | None = None,
) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
        )
        stream: EncodedStreamObject | DecodedStreamObject
        if compressed_stream is not None:
            stream = EncodedStreamObject()
            stream[NameObject("/Filter")] = NameObject("/FlateDecode")
            stream._data = compressed_stream
        else:
            stream = DecodedStreamObject()
            escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream.set_data(f"BT /F1 10 Tf 50 700 Td ({escaped}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    if encrypted:
        writer.encrypt("synthetic-password")
    if active == "javascript":
        writer.add_open_action(JavaScript("synthetic_never_execute()"))
    elif active == "attachment":
        writer.add_attachment("synthetic.txt", b"synthetic-private-attachment")
    elif active == "xfa":
        writer._root_object[NameObject("/XFA")] = NumberObject(1)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def make_docx(text: str = SYNTHETIC_TEXT, *, table: bool = False) -> bytes:
    document = Document()
    document.add_paragraph(text)
    if table:
        grid = document.add_table(rows=2, cols=2)
        grid.cell(0, 0).text = "Synthetic first cell"
        grid.cell(0, 1).text = "Synthetic second cell"
        grid.cell(1, 0).merge(grid.cell(1, 1)).text = "Synthetic merged cell"
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def rewrite_docx(data: bytes, replacements: dict[str, bytes], *, stored: bool = False) -> bytes:
    output = BytesIO()
    with ZipFile(BytesIO(data)) as source, ZipFile(output, "w", compression=ZIP_STORED) as target:
        for info in source.infolist():
            content = replacements.get(info.filename, source.read(info.filename))
            target.writestr(
                info.filename, content, compress_type=ZIP_STORED if stored else info.compress_type
            )
        existing = set(source.namelist())
        for name, content in replacements.items():
            if name not in existing:
                target.writestr(name, content)
    return output.getvalue()


def compressed_pdf_bomb(size: int) -> bytes:
    return make_pdf(compressed_stream=zlib.compress(b" " * size))
