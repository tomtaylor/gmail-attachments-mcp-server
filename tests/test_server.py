import asyncio
import base64

import pytest
import samples
from fake_gmail import API, FakeSession, part
from mcp import Client

from gmail_attachments_mcp_server.gmail import GmailClient
from gmail_attachments_mcp_server.server import TEXT_CHUNK, create_server
from gmail_attachments_mcp_server.storage import AttachmentStore

PNG = b"\x89PNG\r\n\x1a\n" + b"rest of image"


@pytest.fixture
def host_dir(tmp_path):
    return tmp_path / "host-side"


@pytest.fixture
def session():
    return FakeSession()


@pytest.fixture
def server(session, host_dir):
    return create_server(
        GmailClient(lambda: session), AttachmentStore(host_dir, "/mnt/attachments")
    )


@pytest.fixture
def call(server):
    def call(tool, **arguments):
        async def run():
            async with Client(server) as client:
                return await client.call_tool(tool, arguments)

        return asyncio.run(run())

    return call


def add(session, *attachments):
    """Add message m1 with (filename, mime type, content) attachments."""
    session.add_message("m1", part("", "multipart/mixed", parts=[
        part("0", "text/plain", data=b"The message body"),
        *(
            part(str(number), mime_type, filename, attachment_id=f"A{number}", size=len(data))
            for number, (filename, mime_type, data) in enumerate(attachments, start=1)
        ),
    ]))
    for number, (_, _, data) in enumerate(attachments, start=1):
        session.add_attachment("m1", f"A{number}", data)


def text(result):
    return "\n".join(c.text for c in result.content if c.type == "text")


# list_attachments


def test_list(call, session):
    add(session, ("a.csv", "text/csv", b"a,b"))

    assert call("list_attachments", message_id="m1").structured_content == {
        "result": [
            {"part_id": "1", "filename": "a.csv", "mime_type": "text/csv", "size": 3, "inline": False}
        ]
    }


def test_tools_declare_what_they_do(server):
    async def run():
        async with Client(server) as client:
            return (await client.list_tools()).tools

    tools = {tool.name: tool for tool in asyncio.run(run())}
    assert set(tools) == {"list_attachments", "view_attachment", "download_attachments"}
    assert tools["list_attachments"].annotations.read_only_hint is True
    assert tools["view_attachment"].annotations.read_only_hint is True
    assert tools["download_attachments"].annotations.read_only_hint is False
    assert tools["download_attachments"].annotations.destructive_hint is False
    assert tools["download_attachments"].annotations.idempotent_hint is True


# download_attachments


def test_download_everything_by_default(call, session, host_dir):
    add(session, ("a.csv", "text/csv", b"a,b"), ("b.pdf", "application/pdf", b"%PDF-"))

    files = call("download_attachments", message_id="m1").structured_content["result"]

    assert [f["path"] for f in files] == [
        "/mnt/attachments/m1/1-a.csv",
        "/mnt/attachments/m1/2-b.pdf",
    ]
    assert files[0]["size"] == 3
    assert (host_dir / "m1" / "2-b.pdf").read_bytes() == b"%PDF-"


def test_download_chosen_parts(call, session, host_dir):
    add(session, ("a.csv", "text/csv", b"a,b"), ("b.csv", "text/csv", b"c,d"))

    call("download_attachments", message_id="m1", part_ids=["2"])

    assert [p.name for p in (host_dir / "m1").iterdir()] == ["2-b.csv"]


def test_one_failed_download_does_not_hide_the_others(call, session, host_dir):
    add(session, ("a.csv", "text/csv", b"a,b"), ("b.csv", "text/csv", b"c,d"))
    session.responses[API + "m1/attachments/A1"] = (503, {})

    result = call("download_attachments", message_id="m1", part_ids=["1", "2", "9"])

    failed, saved, unknown = result.structured_content["result"]
    assert failed["path"] is None and "try again" in failed["error"]
    assert saved["path"] == "/mnt/attachments/m1/2-b.csv" and saved["error"] is None
    assert unknown["part_id"] == "9" and "no attachment" in unknown["error"]


def test_a_failure_to_save_does_not_reveal_the_host_path(call, session, host_dir):
    add(session, ("a.csv", "text/csv", b"a,b"))
    host_dir.write_text("in the way")

    result = call("download_attachments", message_id="m1")

    assert "Could not save" in str(result)
    assert str(host_dir) not in str(result)


def test_unexpected_errors_do_not_reveal_details(call, session, host_dir):
    session.responses[API + "m1"] = OSError(f"cannot read {host_dir}")

    result = call("list_attachments", message_id="m1")

    assert result.is_error
    assert str(host_dir) not in str(result)


# view_attachment


def test_view_an_image(call, session, host_dir):
    add(session, ("a.png", "application/octet-stream", PNG))

    result = call("view_attachment", message_id="m1", part_id="1")

    image = result.content[-1]
    assert (image.type, image.mime_type) == ("image", "image/png")
    assert base64.b64decode(image.data) == PNG
    assert not host_dir.exists()


def test_an_oversized_image_must_be_downloaded(call, session):
    add(session, ("a.png", "image/png", PNG + bytes(4 * 1024 * 1024)))

    result = call("view_attachment", message_id="m1", part_id="1")

    assert result.is_error
    assert "too large" in text(result) and "download_attachments" in text(result)


@pytest.mark.parametrize(
    "mime_type, headers, data, expected",
    [
        ("text/plain", {}, "café".encode(), "café"),
        ("application/octet-stream", {}, "café".encode(), "café"),
        ("text/plain", {}, "\ufeffcafé".encode("utf-8"), "café"),
        ("text/csv", {}, "café".encode("utf-16"), "café"),
        ("text/plain", {}, "café “x”".encode("cp1252"), "café “x”"),
        ("text/plain", {"Content-Type": 'text/plain; charset="iso-2022-jp"'}, "日本".encode("iso-2022-jp"), "日本"),
        ("text/plain", {"Content-Type": "text/plain; charset=nonsense"}, b"hello", "hello"),
    ],
    ids=["utf-8", "mislabelled", "utf-8-bom", "utf-16", "windows", "declared", "bad-charset"],
)
def test_view_text_in_various_encodings(call, session, mime_type, headers, data, expected):
    session.add_message("m1", part("", "multipart/mixed", parts=[
        part("1", mime_type, "a.txt", data=data, headers=headers),
    ]))

    result = call("view_attachment", message_id="m1", part_id="1")

    assert result.content[-1].text == expected


def test_view_documents_as_text_whatever_their_label(call, session):
    add(
        session,
        ("a.pdf", "application/octet-stream", samples.pdf("Invoice 42")),
        ("a.docx", "application/octet-stream", samples.word(lambda d: d.add_paragraph("Dear Tom"))),
    )

    assert "Invoice 42" in text(call("view_attachment", message_id="m1", part_id="1"))
    assert "Dear Tom" in text(call("view_attachment", message_id="m1", part_id="2"))


def test_long_text_is_read_in_chunks(call, session):
    content = "a" * TEXT_CHUNK + "the end"
    add(session, ("a.txt", "text/plain", content.encode()))

    first = call("view_attachment", message_id="m1", part_id="1")
    assert first.content[-1].text == "a" * TEXT_CHUNK
    assert f"offset={TEXT_CHUNK}" in first.content[0].text
    assert str(len(content)) in first.content[0].text

    last = call("view_attachment", message_id="m1", part_id="1", offset=TEXT_CHUNK)
    assert last.content[-1].text == "the end"
    assert "offset=" not in last.content[0].text


def test_offset_past_the_end_is_an_error(call, session):
    add(session, ("a.txt", "text/plain", b"short"))

    result = call("view_attachment", message_id="m1", part_id="1", offset=99)

    assert result.is_error and "5 characters" in text(result)


def test_an_empty_attachment_says_so(call, session):
    add(session, ("a.txt", "text/plain", b""))

    assert "empty" in text(call("view_attachment", message_id="m1", part_id="1"))


@pytest.mark.parametrize(
    "data",
    [b"\x00\x01\x02", samples.pdf(""), samples.encrypted_pdf("x", "secret")],
    ids=["binary", "scanned", "password"],
)
def test_what_cannot_be_viewed_suggests_downloading(call, session, data):
    add(session, ("a.bin", "application/octet-stream", data))

    result = call("view_attachment", message_id="m1", part_id="1")

    assert result.is_error and "download_attachments" in text(result)
