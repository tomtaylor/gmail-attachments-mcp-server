"""Writing attachments to disk, and translating paths for the agent."""

import logging
import os
import re
import secrets
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from .errors import AgentError

logger = logging.getLogger(__name__)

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


class StorageError(AgentError):
    """A failure to save. The message is safe to show to the agent."""


def check_message_id(message_id: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", message_id):
        raise StorageError("Invalid message ID")


def check_part_id(part_id: str) -> None:
    if not re.fullmatch(r"([0-9]+(\.[0-9]+)*)?", part_id) or len(part_id) > 64:
        raise StorageError("Invalid part ID")


class AttachmentStore:
    """Saves attachments under one directory.

    The agent may see that directory at a different path, for example through a
    sandbox mount. Only agent paths are ever returned.
    """

    def __init__(self, download_dir: Path, agent_dir: str | None = None):
        self._download_dir = Path(download_dir).absolute()
        self._agent_dir = PurePosixPath(agent_dir or self._download_dir)
        if not self._agent_dir.is_absolute():
            raise ValueError("the agent directory must be an absolute path")

    def save(self, message_id: str, part_id: str, filename: str, data: bytes) -> str:
        """Write one attachment and return its path as the agent sees it."""
        check_message_id(message_id)
        check_part_id(part_id)
        # Gmail gives an empty part ID when the whole message is one attachment.
        name = f"{part_id or '0'}-{clean_filename(filename)}"
        try:
            self._write(message_id, name, data)
        except OSError as error:
            logger.exception("Could not save attachment")
            # strerror leaves out the path, which the agent shouldn't see.
            raise StorageError(
                f"Could not save the attachment: {error.strerror or 'unknown error'}"
            ) from None
        return str(self._agent_dir / message_id / name)

    def _write(self, message_id: str, name: str, data: bytes) -> None:
        """Write atomically, without following symlinks inside the directory.

        A sandboxed agent may be able to write to this directory, so anything in
        it could be a symlink planted to make this process write elsewhere. Every
        step works from an open directory handle, so swapping a directory for a
        symlink part-way through has no effect.
        """
        self._download_dir.mkdir(parents=True, exist_ok=True)
        with _open_directory(self._download_dir) as root:
            try:
                os.mkdir(message_id, dir_fd=root)
            except FileExistsError:
                pass
            with _open_directory(message_id, os.O_NOFOLLOW, dir_fd=root) as directory:
                temporary = f".{secrets.token_hex(8)}.tmp"
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                file = os.open(temporary, flags, 0o644, dir_fd=directory)
                try:
                    with open(file, "wb") as stream:
                        stream.write(data)
                    os.replace(
                        temporary, name, src_dir_fd=directory, dst_dir_fd=directory
                    )
                except BaseException:
                    os.unlink(temporary, dir_fd=directory)
                    raise


@contextmanager
def _open_directory(
    path: str | Path, extra_flags: int = 0, dir_fd: int | None = None
) -> Iterator[int]:
    handle = os.open(path, os.O_RDONLY | os.O_DIRECTORY | extra_flags, dir_fd=dir_fd)
    try:
        yield handle
    finally:
        os.close(handle)
