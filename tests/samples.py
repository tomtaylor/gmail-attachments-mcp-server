"""Builds small sample documents for the tests."""

import io
import zipfile

import docx
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas


def pdf(*pages: str) -> bytes:
    """A PDF with one line of text per page. An empty string makes a blank page."""
    buffer = io.BytesIO()
    drawing = canvas.Canvas(buffer)
    for text in pages:
        drawing.drawString(72, 700, text)
        drawing.showPage()
    drawing.save()
    return buffer.getvalue()


def pdf_lines(*lines: str) -> bytes:
    """A one-page PDF with several lines of text."""
    buffer = io.BytesIO()
    drawing = canvas.Canvas(buffer)
    for number, text in enumerate(lines):
        drawing.drawString(72, 700 - 20 * number, text)
    drawing.save()
    return buffer.getvalue()


def encrypted_pdf(text: str, user_password: str) -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf(text))))
    writer.encrypt(user_password, "owner-password", algorithm="AES-256")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def word(build) -> bytes:
    """A .docx file. `build` receives the empty document and fills it in."""
    document = docx.Document()
    build(document)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def add_body_xml(document, xml: str) -> None:
    """Append raw WordprocessingML, for features python-docx can't create."""
    element = parse_xml(xml.replace(">", f" {nsdecls('w')}>", 1))
    document.element.body.insert(len(document.element.body) - 1, element)


def zip_file(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()
