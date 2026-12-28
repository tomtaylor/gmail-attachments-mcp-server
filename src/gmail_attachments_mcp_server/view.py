"""Turning attachment content into something an agent can read."""

import codecs
from email.message import Message
from typing import Literal

ImageFormat = Literal["png", "jpeg", "gif", "webp"]


def image_format(data: bytes) -> ImageFormat | None:
    """Recognise the image formats that agents can view."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def decode_text(data: bytes, mime_type: str, content_type: str = "") -> str | None:
    """Decode text, or return None if the content doesn't look like text.

    `content_type` is the part's full header, which may declare a character set.
    """
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    if b"\x00" in data:
        return None

    header = Message()
    header["Content-Type"] = content_type
    for encoding in (header.get_content_charset(), "utf-8-sig"):
        # A declared "utf-8" is left to utf-8-sig, which also drops the marker
        # that some programs put at the start of a file.
        if encoding and encoding not in ("utf-8", "utf8", "us-ascii"):
            try:
                return data.decode(encoding)
            except (LookupError, ValueError):
                pass
    if mime_type.startswith("text/"):
        return data.decode("cp1252", errors="replace")
    return None
