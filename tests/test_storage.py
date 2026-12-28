import pytest

from gmail_attachments_mcp_server.storage import AttachmentStore


@pytest.fixture
def host_dir(tmp_path):
    return tmp_path / "host-side"


@pytest.fixture
def store(host_dir):
    return AttachmentStore(host_dir, agent_dir="/mnt/attachments")


def test_save_writes_to_the_host_and_returns_the_agent_path(store, host_dir):
    path = store.save("18f2ab", "0.1", "invoice.pdf", b"content")

    assert path == "/mnt/attachments/18f2ab/0.1-invoice.pdf"
    assert (host_dir / "18f2ab" / "0.1-invoice.pdf").read_bytes() == b"content"


def test_without_an_agent_dir_the_real_path_is_returned(host_dir):
    path = AttachmentStore(host_dir).save("18f2ab", "1", "a.txt", b"x")

    assert path == str(host_dir / "18f2ab" / "1-a.txt")
