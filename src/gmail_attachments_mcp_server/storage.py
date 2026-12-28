"""Writing attachments to disk, and translating paths for the agent."""

import os
import unicodedata

# Most filesystems allow 255 bytes. This leaves room for the part ID prefix.
MAX_FILENAME_BYTES = 200
MAX_EXTENSION_BYTES = 20


def clean_filename(name: str) -> str:
    """Make a sender-supplied filename safe to use as a single path component."""
    # Unicode category C covers control characters, invisible formatting such as
    # right-to-left overrides, and unpaired surrogates that can't be encoded.
    name = "".join(c for c in name if not unicodedata.category(c).startswith("C"))
    name = name.replace("/", "_").replace("\\", "_")
    name = name.lstrip(". ").rstrip(". ")
    return _shorten(name) or "attachment"


def _shorten(name: str) -> str:
    if len(name.encode()) <= MAX_FILENAME_BYTES:
        return name
    stem, extension = os.path.splitext(name)
    if len(extension.encode()) > MAX_EXTENSION_BYTES:
        stem, extension = name, ""
    room = MAX_FILENAME_BYTES - len(extension.encode())
    return stem.encode()[:room].decode(errors="ignore") + extension
