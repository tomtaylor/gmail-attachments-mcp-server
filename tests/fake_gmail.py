"""A stand-in for the Gmail REST API, shaped like its real responses."""

import base64
from types import SimpleNamespace

API = "https://gmail.googleapis.com/gmail/v1/users/me/messages/"


def encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode()


def part(part_id, mime_type, filename="", data=None, attachment_id=None, headers=None,
         parts=None, size=None):
    body = {"size": len(data or b"") if size is None else size}
    if attachment_id:
        body["attachmentId"] = attachment_id
    elif data is not None:
        body["data"] = encode(data)
    result = {
        "partId": part_id,
        "mimeType": mime_type,
        "filename": filename,
        "headers": [{"name": k, "value": v} for k, v in (headers or {}).items()],
        "body": body,
    }
    if parts:
        result["parts"] = parts
    return result


class Response:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.ok = status_code < 400
        self._body = body

    def json(self):
        if isinstance(self._body, str):
            raise ValueError("not JSON")
        return self._body


class FakeSession:
    """Maps URLs to response bodies, (status, body) pairs, or exceptions to raise."""

    def __init__(self):
        self.credentials = SimpleNamespace(account="me@example.com")
        self.responses = {}
        self.requested = []

    def add_message(self, message_id, payload):
        self.responses[API + message_id] = {"id": message_id, "payload": payload}

    def add_attachment(self, message_id, attachment_id, data):
        self.responses[f"{API}{message_id}/attachments/{attachment_id}"] = {
            "size": len(data),
            "data": encode(data),
        }

    def get(self, url, timeout=None):
        assert timeout, "every request needs a timeout"
        self.requested.append(url)
        result = self.responses.get(url, (404, {"error": {"message": "Requested entity was not found."}}))
        if isinstance(result, Exception):
            raise result
        return Response(*result) if isinstance(result, tuple) else Response(200, result)
