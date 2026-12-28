import pytest
import requests
from fake_gmail import API, FakeSession, part
from google.auth.exceptions import RefreshError, TransportError

from gmail_attachments_mcp_server.auth import AuthError
from gmail_attachments_mcp_server.errors import AgentError
from gmail_attachments_mcp_server.gmail import GmailClient, GmailError


@pytest.fixture
def session():
    return FakeSession()


@pytest.fixture
def gmail(session):
    return GmailClient(lambda: session)


def summary(attachments):
    return [(a.part_id, a.filename, a.mime_type, a.size, a.inline) for a in attachments]


def test_attachments_are_found_at_any_depth(gmail, session):
    session.add_message("m1", part("", "multipart/mixed", parts=[
        part("0", "multipart/related", parts=[
            part("0.0", "multipart/alternative", parts=[
                part("0.0.0", "text/plain", data=b"Hello"),
                part("0.0.1", "text/html", data=b"<p>Hello</p>"),
            ]),
            part("0.1", "image/png", "logo.png", attachment_id="A", size=10,
                 headers={"Content-Disposition": "inline; filename=logo.png", "Content-ID": "<x>"}),
        ]),
        part("1", "application/pdf", "invoice.pdf", attachment_id="B", size=20,
             headers={"content-disposition": "attachment; filename=invoice.pdf", "Content-ID": "<y>"}),
    ]))

    assert summary(gmail.list_attachments("m1")) == [
        ("0.1", "logo.png", "image/png", 10, True),
        ("1", "invoice.pdf", "application/pdf", 20, False),
    ]


def test_message_without_attachments(gmail, session):
    session.add_message("m1", part("", "text/plain", data=b"Hi"))

    assert gmail.list_attachments("m1") == []


def test_unnamed_attachments_get_a_name_but_unnamed_bodies_are_ignored(gmail, session):
    session.add_message("m1", part("", "multipart/mixed", parts=[
        part("0", "text/html", attachment_id="big-body", size=999999),
        part("1", "image/png", attachment_id="A", size=1),
    ]))

    assert summary(gmail.list_attachments("m1")) == [
        ("1", "attachment.png", "image/png", 1, False)
    ]


def test_fetch_gets_separate_attachment_data(gmail, session):
    session.add_message("m1", part("", "multipart/mixed", parts=[
        part("1", "application/pdf", "a.pdf", attachment_id="A", size=3),
    ]))
    session.add_attachment("m1", "A", b"\xfb\xff\xfe")  # uses the URL-safe alphabet

    attachment, data = gmail.fetch("m1", "1")

    assert attachment.filename == "a.pdf"
    assert data == b"\xfb\xff\xfe"


def test_fetch_uses_data_already_in_the_message(gmail, session):
    session.add_message("m1", part("", "multipart/mixed", parts=[
        part("1", "text/csv", "a.csv", data=b"a,b"),
    ]))

    assert gmail.fetch("m1", "1")[1] == b"a,b"
    assert session.requested == [API + "m1"]


def test_unpadded_data_is_decoded(gmail, session):
    message = part("", "text/csv", "a.csv", data=b"a,b,c")
    message["body"]["data"] = message["body"]["data"].rstrip("=")
    session.add_message("m1", message)

    assert gmail.fetch("m1", "")[1] == b"a,b,c"


def test_unknown_part_is_reported_with_the_choices(gmail, session):
    session.add_message("m1", part("", "multipart/mixed", parts=[
        part("1", "text/csv", "a.csv", data=b"a,b"),
    ]))

    with pytest.raises(GmailError, match=r'no attachment with part ID "7".*"1"'):
        gmail.fetch("m1", "7")


def test_invalid_message_id_is_refused_without_a_request(gmail, session):
    with pytest.raises(AgentError, match="message ID"):
        gmail.list_attachments("../profile")

    assert session.requested == []


@pytest.mark.parametrize("status", [400, 404])
def test_unknown_message_mentions_the_account(session, status):
    session.responses[API + "m1"] = (status, {"error": {"message": "Invalid id value"}})

    with pytest.raises(GmailError, match="not found.*me@example.com"):
        GmailClient(lambda: session).list_attachments("m1")


@pytest.mark.parametrize(
    "failure, message",
    [
        (RefreshError("invalid_grant", {"error": "invalid_grant"}), "expired or was revoked.*auth"),
        ((401, {"error": {"message": "Invalid Credentials"}}), "expired or was revoked.*auth"),
        (RefreshError("server_error", {}, retryable=True), "try again"),
        (TransportError("dns"), "try again"),
        (requests.ConnectionError("dns"), "try again"),
        ((429, {"error": {"message": "Rate limit"}}), "try again"),
        ((503, "<html>"), "try again"),
        ((403, {"error": {"message": "Gmail API has not been used"}}), "Gmail API has not been used"),
        ((403, "<html>"), "403"),
    ],
    ids=str,
)
def test_failures_are_explained(gmail, session, failure, message):
    session.responses[API + "m1"] = failure

    with pytest.raises(AgentError, match=message):
        gmail.list_attachments("m1")


def test_signing_in_again_works_without_a_restart(session):
    session.add_message("m1", part("", "text/csv", "a.csv", data=b"a"))
    expired = FakeSession()
    expired.responses[API + "m1"] = RefreshError("invalid_grant", {"error": "invalid_grant"})
    sessions = iter([expired, session])
    gmail = GmailClient(lambda: next(sessions))

    with pytest.raises(AuthError):
        gmail.list_attachments("m1")

    assert len(gmail.list_attachments("m1")) == 1
