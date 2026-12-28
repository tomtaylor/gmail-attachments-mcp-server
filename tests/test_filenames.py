import pytest

from gmail_attachments_mcp_server.storage import clean_filename


def test_ordinary_names_are_unchanged():
    assert clean_filename("Invoice (March) – café.pdf") == "Invoice (March) – café.pdf"


@pytest.mark.parametrize(
    "hostile, expected",
    [
        ("../../etc/passwd", "_.._etc_passwd"),
        ("/etc/passwd", "_etc_passwd"),
        ("..\\..\\boot.ini", "_.._boot.ini"),
        (".bashrc", "bashrc"),
        ("a\x00b\nc\x1b[31m.txt", "abc[31m.txt"),
        # Right-to-left override makes "exe.pdf" display as "fdp.exe" and vice versa
        ("invoice\u202efdp.exe", "invoicefdp.exe"),
        ("trailing. . ", "trailing"),
    ],
)
def test_unsafe_characters_are_removed(hostile, expected):
    assert clean_filename(hostile) == expected


@pytest.mark.parametrize("empty", ["", "...", "\x00", "  "])
def test_names_with_nothing_left_get_a_default(empty):
    assert clean_filename(empty) == "attachment"


def test_long_names_are_shortened_in_bytes_and_keep_their_extension():
    result = clean_filename("é" * 300 + ".pdf")

    assert len(result.encode()) <= 200
    assert result.endswith("é.pdf")


def test_a_very_long_extension_is_still_shortened():
    assert len(clean_filename("a." + "b" * 500).encode()) <= 200
