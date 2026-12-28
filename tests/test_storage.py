import os
import stat

import pytest

from gmail_attachments_mcp_server.ids import InvalidId
from gmail_attachments_mcp_server.storage import AttachmentStore, StorageError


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


@pytest.mark.parametrize("message_id", ["", "..", "../x", "a/b", "/etc", "a\n", "a" * 200])
def test_invalid_message_ids_are_refused(store, message_id):
    with pytest.raises(InvalidId, match="message ID"):
        store.save(message_id, "1", "a.txt", b"x")


@pytest.mark.parametrize("part_id", ["..", "1/2", "x", "1.", "1\n"])
def test_invalid_part_ids_are_refused(store, part_id):
    with pytest.raises(InvalidId, match="part ID"):
        store.save("18f2ab", part_id, "a.txt", b"x")


def test_a_message_that_is_itself_the_attachment_has_an_empty_part_id(store):
    assert store.save("18f2ab", "", "a.pdf", b"x") == "/mnt/attachments/18f2ab/0-a.pdf"


def test_same_filename_in_two_parts_does_not_collide(store, host_dir):
    store.save("18f2ab", "1", "image.png", b"one")
    store.save("18f2ab", "2", "image.png", b"two")

    assert (host_dir / "18f2ab" / "1-image.png").read_bytes() == b"one"
    assert (host_dir / "18f2ab" / "2-image.png").read_bytes() == b"two"


def test_saving_again_replaces_the_file_and_leaves_nothing_extra(store, host_dir):
    store.save("18f2ab", "1", "a.txt", b"a longer first version")
    store.save("18f2ab", "1", "a.txt", b"second")

    assert (host_dir / "18f2ab" / "1-a.txt").read_bytes() == b"second"
    assert os.listdir(host_dir / "18f2ab") == ["1-a.txt"]


def test_files_are_not_executable(store, host_dir):
    store.save("18f2ab", "1", "run.sh", b"#!/bin/sh")

    mode = (host_dir / "18f2ab" / "1-run.sh").stat().st_mode
    assert not mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def test_a_planted_directory_symlink_is_refused(store, host_dir, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    host_dir.mkdir(exist_ok=True)
    (host_dir / "18f2ab").symlink_to(outside)

    with pytest.raises(StorageError):
        store.save("18f2ab", "1", "a.txt", b"x")

    assert os.listdir(outside) == []


def test_a_planted_file_symlink_is_replaced_not_followed(store, host_dir, tmp_path):
    victim = tmp_path / "victim"
    victim.write_bytes(b"precious")
    (host_dir / "18f2ab").mkdir(parents=True)
    (host_dir / "18f2ab" / "1-a.txt").symlink_to(victim)

    store.save("18f2ab", "1", "a.txt", b"x")

    assert victim.read_bytes() == b"precious"
    assert (host_dir / "18f2ab" / "1-a.txt").read_bytes() == b"x"


def test_errors_do_not_reveal_the_host_path_and_leave_no_temporary_file(store, host_dir):
    (host_dir / "18f2ab" / "1-a.txt").mkdir(parents=True)  # rename onto this fails

    with pytest.raises(StorageError) as error:
        store.save("18f2ab", "1", "a.txt", b"x")

    assert str(host_dir) not in str(error.value)
    assert os.listdir(host_dir / "18f2ab") == ["1-a.txt"]


def test_an_unusable_download_directory_gives_a_clean_error(host_dir):
    host_dir.write_text("a file, not a directory")

    with pytest.raises(StorageError) as error:
        AttachmentStore(host_dir, "/mnt/attachments").save("18f2ab", "1", "a.txt", b"x")

    assert str(host_dir) not in str(error.value)


def test_agent_dir_must_be_absolute(host_dir):
    with pytest.raises(ValueError, match="absolute"):
        AttachmentStore(host_dir, agent_dir="attachments")
