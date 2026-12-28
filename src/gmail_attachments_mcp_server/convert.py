"""Converting PDF and Word documents to plain text.

Attachments are untrusted, and a crafted document can make a parser use huge
amounts of time or memory. Parsing therefore happens in a separate process,
started by running this module, which can be stopped without harming the server.
"""

import io
import json
import logging
import subprocess
import sys
import zipfile
from collections.abc import Iterator
from typing import Literal

from .errors import AgentError

Kind = Literal["pdf", "docx"]

TIMEOUT_SECONDS = 30
MEMORY_LIMIT_BYTES = 1024 * 1024 * 1024
MAX_UNZIPPED_BYTES = 100 * 1024 * 1024

logger = logging.getLogger(__name__)


class ConversionError(AgentError):
    """A failure to convert. The message is safe to show to the agent."""


def document_kind(data: bytes) -> Kind | None:
    """Work out the document type from its content, as labels are often wrong."""
    if b"%PDF-" in data[:1024]:
        return "pdf"
    if data.startswith(b"PK"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if any(name.startswith("word/") for name in archive.namelist()):
                    return "docx"
        except (zipfile.BadZipFile, ValueError, NotImplementedError):
            pass
    return None


def document_text(data: bytes, kind: Kind, timeout: float = TIMEOUT_SECONDS) -> str:
    """Convert a document to plain text in a separate process."""
    command = [sys.executable, "-I", "-m", __spec__.name, kind]
    try:
        process = subprocess.run(
            command, input=data, capture_output=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        raise ConversionError("The document took too long to convert") from None
    try:
        result = json.loads(process.stdout)
    except ValueError:
        # The process died, for example by running out of memory.
        logger.error(
            "Conversion exited with status %s: %s",
            process.returncode,
            process.stderr.decode(errors="replace")[-2000:],
        )
        raise ConversionError("The document could not be read") from None
    if "error" in result:
        raise ConversionError(result["error"])
    return result["text"]


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ConversionError("The PDF needs a password")
    pages = [_trim_lines(page.extract_text()) for page in reader.pages]
    if not any(pages):
        raise ConversionError(
            "The PDF has no extractable text. It may be a scanned document"
        )
    return "\n\n".join(
        f"--- Page {number} ---\n{text or '[No extractable text]'}"
        for number, text in enumerate(pages, start=1)
    )


def _trim_lines(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.splitlines()).strip()


def _docx_text(data: bytes) -> str:
    import docx

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(entry.file_size for entry in archive.infolist()) > MAX_UNZIPPED_BYTES:
            raise ConversionError("The document is too large to convert")
    document = docx.Document(io.BytesIO(data))
    text = "\n".join(_blocks(document.element.body)).strip()
    if not text:
        raise ConversionError("The document has no text")
    return text


# The functions below walk the XML instead of using python-docx's `.text`, which
# silently leaves out form fields and text inserted with tracked changes.

# Properties, the source of moved text, and duplicate content for old versions
# of Word. Deleted text needs no entry because it uses its own tag, `delText`.
_SKIPPED = {"pPr", "rPr", "tblPr", "sdtPr", "moveFrom", "Fallback"}


def _children(element) -> Iterator[tuple[str, object]]:
    for child in element.iterchildren("*"):
        name = child.tag.rpartition("}")[2]
        if name not in _SKIPPED:
            yield name, child


def _blocks(element) -> Iterator[str]:
    """Yield a line for each paragraph and table row, in document order."""
    for name, child in _children(element):
        if name == "p":
            yield _inline(child)
        elif name == "tr":
            yield "\t".join(_cells(child))
        else:
            yield from _blocks(child)


def _cells(row) -> Iterator[str]:
    for name, child in _children(row):
        if name == "tc":
            yield " ".join(line for line in _blocks(child) if line)
        else:
            yield from _cells(child)


def _inline(element) -> str:
    parts = []
    for name, child in _children(element):
        if name == "t":
            parts.append(child.text or "")
        elif name == "tab":
            parts.append("\t")
        elif name in ("br", "cr"):
            parts.append("\n")
        elif name == "noBreakHyphen":
            parts.append("-")
        elif name == "txbxContent":
            parts.append("\n" + "\n".join(_blocks(child)) + "\n")
        else:
            parts.append(_inline(child))
    return "".join(parts)


def _limit_resources() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (TIMEOUT_SECONDS, TIMEOUT_SECONDS))
    try:
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    except (ValueError, OSError):
        pass  # macOS doesn't support limiting memory this way


def _main() -> None:
    _limit_resources()
    convert = {"pdf": _pdf_text, "docx": _docx_text}[sys.argv[1]]
    try:
        result = {"text": convert(sys.stdin.buffer.read())}
    except ConversionError as error:
        result = {"error": str(error)}
    except Exception as error:
        logger.error("Could not convert document: %r", error)
        result = {"error": "The document could not be read"}
    print(json.dumps(result))


if __name__ == "__main__":
    _main()
