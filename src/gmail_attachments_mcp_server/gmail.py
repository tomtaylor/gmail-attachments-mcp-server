"""Reading attachments from the Gmail REST API."""

import base64
import logging
import mimetypes
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import requests
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import AuthorizedSession

from .auth import SIGN_IN_HELP, AuthError
from .errors import AgentError
from .ids import check_message_id, check_part_id

API = "https://gmail.googleapis.com/gmail/v1/users/me/messages/"
TIMEOUT_SECONDS = 60

logger = logging.getLogger(__name__)


class GmailError(AgentError):
    """A failure from Gmail. The message is safe to show to the agent."""


@dataclass(frozen=True)
class Attachment:
    part_id: str
    filename: str
    mime_type: str
    size: int
    inline: bool
    """Shown within the message body, such as a logo in a signature."""

    content_type: str = field(default="", repr=False)
    body: dict = field(default_factory=dict, repr=False)


class GmailClient:
    def __init__(self, open_session: Callable[[], AuthorizedSession]):
        """`open_session` returns an authorised session, or raises AuthError."""
        self._open_session = open_session
        self._session = None

    def list_attachments(self, message_id: str) -> list[Attachment]:
        check_message_id(message_id)
        message = self._get(message_id)
        return list(_find_attachments(message.get("payload", {})))

    def fetch(self, message_id: str, part_id: str) -> tuple[Attachment, bytes]:
        """Return one attachment and its content."""
        check_part_id(part_id)
        attachments = self.list_attachments(message_id)
        for attachment in attachments:
            if attachment.part_id == part_id:
                return attachment, self.content(message_id, attachment)
        choices = ", ".join(f'"{a.part_id}"' for a in attachments) or "none"
        raise GmailError(
            f'This message has no attachment with part ID "{part_id}". '
            f"Its attachments are: {choices}"
        )

    def content(self, message_id: str, attachment: Attachment) -> bytes:
        body = attachment.body
        if "attachmentId" in body:
            body = self._get(f"{message_id}/attachments/{body['attachmentId']}")
        data = body.get("data", "")
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))

    def _get(self, path: str) -> dict:
        session = self._session or self._open_session()
        # Kept only while it works, so that signing in again takes effect
        # without restarting the server.
        self._session = None
        try:
            response = session.get(API + path, timeout=TIMEOUT_SECONDS)
        except RefreshError as error:
            logger.warning("Could not refresh credentials: %s", error)
            if error.retryable:
                raise GmailError("Google sign-in is unavailable, try again") from None
            raise _expired() from None
        except (TransportError, requests.RequestException) as error:
            logger.warning("Could not reach Gmail: %s", error)
            raise GmailError("Could not reach Gmail, try again") from None
        if response.status_code == 401:
            raise _expired()
        self._session = session
        if response.ok:
            return response.json()
        raise _error_for(response, session.credentials.account)


def _expired() -> AuthError:
    return AuthError(f"The Gmail sign-in has expired or was revoked. {SIGN_IN_HELP}")


def _error_for(response: requests.Response, account: str | None) -> GmailError:
    status = response.status_code
    if status in (400, 404):
        return GmailError(
            "Message not found. Message IDs only work in their own mailbox, and "
            f"this server is signed in as {account or 'an unknown account'}"
        )
    if status == 429 or status >= 500:
        return GmailError("Gmail is busy or unavailable, try again shortly")
    try:
        detail = response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        detail = "no details given"
    return GmailError(f"Gmail refused the request ({status}): {detail}")


def _find_attachments(part: dict) -> Iterator[Attachment]:
    body = part.get("body", {})
    mime_type = part.get("mimeType", "application/octet-stream")
    filename = part.get("filename", "")
    # A long message body can also be stored separately, so an unnamed text part
    # with an attachment ID isn't necessarily an attachment.
    is_message_body = mime_type in ("text/plain", "text/html")
    if filename or ("attachmentId" in body and not is_message_body):
        headers = {h["name"].lower(): h["value"] for h in part.get("headers", [])}
        disposition = headers.get("content-disposition", "").strip().lower()
        yield Attachment(
            part_id=part.get("partId", ""),
            filename=filename
            or "attachment" + (mimetypes.guess_extension(mime_type) or ""),
            mime_type=mime_type,
            size=body.get("size", 0),
            inline="content-id" in headers and not disposition.startswith("attachment"),
            content_type=headers.get("content-type", ""),
            body=body,
        )
    for child in part.get("parts", []):
        yield from _find_attachments(child)
