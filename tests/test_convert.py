import pytest
import samples

from gmail_attachments_mcp_server.convert import (
    ConversionError,
    document_kind,
    document_text,
)


def test_kind_is_detected_from_content():
    assert document_kind(samples.pdf("x")) == "pdf"
    assert document_kind(samples.word(lambda d: None)) == "docx"


@pytest.mark.parametrize(
    "data",
    [b"", b"plain text", b"PK\x03\x04 broken zip", samples.zip_file({"xl/workbook.xml": b""})],
    ids=["empty", "text", "broken-zip", "spreadsheet"],
)
def test_other_content_has_no_kind(data):
    assert document_kind(data) is None


def test_pdf_text_is_split_by_page():
    assert document_text(samples.pdf("First", "Second"), "pdf") == (
        "--- Page 1 ---\nFirst\n\n--- Page 2 ---\nSecond"
    )


def test_pdf_lines_lose_trailing_padding():
    assert document_text(samples.pdf("Padded      ", "End"), "pdf") == (
        "--- Page 1 ---\nPadded\n\n--- Page 2 ---\nEnd"
    )
    assert document_text(samples.pdf_lines("One     ", "Two"), "pdf") == (
        "--- Page 1 ---\nOne\nTwo"
    )


def test_a_page_without_text_is_pointed_out():
    assert "--- Page 2 ---\n[No extractable text]" in document_text(
        samples.pdf("First", ""), "pdf"
    )


def test_a_pdf_with_no_text_at_all_says_it_may_be_scanned():
    with pytest.raises(ConversionError, match="scanned"):
        document_text(samples.pdf("", ""), "pdf")


def test_a_pdf_needing_a_password_says_so():
    with pytest.raises(ConversionError, match="password"):
        document_text(samples.encrypted_pdf("Secret", "hunter2"), "pdf")


def test_an_encrypted_pdf_that_opens_without_a_password_is_read():
    assert "Readable" in document_text(samples.encrypted_pdf("Readable", ""), "pdf")


@pytest.mark.parametrize(
    "data, kind",
    [(b"%PDF-1.7 rubbish", "pdf"), (samples.zip_file({"word/document.xml": b"<"}), "docx")],
    ids=["pdf", "docx"],
)
def test_corrupt_files_give_a_clean_error(data, kind):
    with pytest.raises(ConversionError, match="could not be read"):
        document_text(data, kind)


def test_word_paragraphs_and_tables_keep_their_order():
    def build(document):
        document.add_paragraph("Before")
        table = document.add_table(2, 2)
        for cell, text in zip(table._cells, ["Item", "Price", "Tea", "£3"]):
            cell.text = text
        document.add_paragraph("After")

    assert document_text(samples.word(build), "docx") == (
        "Before\nItem\tPrice\nTea\t£3\nAfter"
    )


def test_merged_word_cells_are_not_repeated():
    def build(document):
        table = document.add_table(1, 3)
        table.cell(0, 0).merge(table.cell(0, 1)).text = "Wide"
        table.cell(0, 2).text = "Narrow"

    assert document_text(samples.word(build), "docx") == "Wide\tNarrow"


def test_word_tracked_changes_read_as_if_accepted():
    def build(document):
        samples.add_body_xml(
            document,
            "<w:p><w:r><w:t>Pay </w:t></w:r>"
            '<w:del w:id="1" w:author="a"><w:r><w:delText>£100</w:delText></w:r></w:del>'
            '<w:ins w:id="2" w:author="a"><w:r><w:t>£900</w:t></w:r></w:ins></w:p>',
        )

    assert document_text(samples.word(build), "docx") == "Pay £900"


def test_word_form_fields_are_included():
    def build(document):
        samples.add_body_xml(
            document,
            "<w:sdt><w:sdtContent><w:p><w:r><w:t>Filled in</w:t></w:r></w:p>"
            "</w:sdtContent></w:sdt>",
        )

    assert document_text(samples.word(build), "docx") == "Filled in"


def test_an_empty_word_document_says_so():
    with pytest.raises(ConversionError, match="no text"):
        document_text(samples.word(lambda d: None), "docx")


def test_a_word_file_that_expands_enormously_is_refused():
    bomb = samples.zip_file({"word/document.xml": bytes(101 * 1024 * 1024)})
    assert len(bomb) < 1024 * 1024

    with pytest.raises(ConversionError, match="too large"):
        document_text(bomb, "docx")


def test_slow_conversions_are_stopped():
    with pytest.raises(ConversionError, match="too long"):
        document_text(samples.pdf("x"), "pdf", timeout=0.001)
