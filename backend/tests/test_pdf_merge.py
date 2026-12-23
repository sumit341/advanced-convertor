"""Tests for secure PDF merging."""

from pathlib import Path

import pytest
from app.services.media_pdf_merge import PDFMergeAdapter, PDFMergeError
from pypdf import PdfReader, PdfWriter


def create_pdf(
    path: Path,
    page_sizes: list[tuple[int, int]],
    password: str | None = None,
) -> Path:
    """Create a small real PDF with distinguishable page dimensions."""
    writer = PdfWriter()

    for width, height in page_sizes:
        writer.add_blank_page(width=width, height=height)

    if password:
        writer.encrypt(password)

    with path.open("wb") as stream:
        writer.write(stream)

    return path


def test_merge_preserves_input_order_and_page_dimensions(tmp_path: Path) -> None:
    first = create_pdf(tmp_path / "first.pdf", [(100, 200), (110, 210)])
    second = create_pdf(tmp_path / "second.pdf", [(300, 400)])
    output = tmp_path / "merged.pdf"

    result = PDFMergeAdapter().merge_pdfs([first, second], output)

    assert result.output_path == output
    assert result.file_count == 2
    assert result.page_count == 3
    assert result.output_size_bytes == output.stat().st_size

    reader = PdfReader(output, strict=True)
    dimensions = [
        (float(page.mediabox.width), float(page.mediabox.height))
        for page in reader.pages
    ]

    assert dimensions == [(100.0, 200.0), (110.0, 210.0), (300.0, 400.0)]


def test_merge_rejects_fewer_than_two_files(tmp_path: Path) -> None:
    source = create_pdf(tmp_path / "one.pdf", [(100, 100)])

    with pytest.raises(PDFMergeError, match="between 2"):
        PDFMergeAdapter().merge_pdfs([source], tmp_path / "out.pdf")


def test_merge_rejects_encrypted_pdf(tmp_path: Path) -> None:
    first = create_pdf(tmp_path / "first.pdf", [(100, 100)])
    encrypted = create_pdf(
        tmp_path / "encrypted.pdf",
        [(200, 200)],
        password="secret",
    )

    with pytest.raises(PDFMergeError, match="Encrypted PDFs"):
        PDFMergeAdapter().merge_pdfs(
            [first, encrypted],
            tmp_path / "out.pdf",
        )

    assert not (tmp_path / "out.pdf").exists()


def test_merge_rejects_malformed_pdf(tmp_path: Path) -> None:
    first = create_pdf(tmp_path / "first.pdf", [(100, 100)])
    malformed = tmp_path / "malformed.pdf"
    malformed.write_bytes(b"%PDF-this-is-not-a-valid-pdf")

    with pytest.raises(PDFMergeError):
        PDFMergeAdapter().merge_pdfs(
            [first, malformed],
            tmp_path / "out.pdf",
        )

    assert not (tmp_path / "out.pdf").exists()


def test_merge_rejects_page_limit_and_cleans_temporary_file(
    tmp_path: Path,
) -> None:
    first = create_pdf(tmp_path / "first.pdf", [(100, 100), (110, 110)])
    second = create_pdf(tmp_path / "second.pdf", [(120, 120)])
    output = tmp_path / "out.pdf"

    adapter = PDFMergeAdapter(max_pages=2)

    with pytest.raises(PDFMergeError, match="page limit"):
        adapter.merge_pdfs([first, second], output)

    assert not output.exists()
    assert not list(tmp_path.glob("*.tmp.pdf"))
    assert not list(tmp_path.glob(".*.tmp.pdf"))


def test_merge_never_overwrites_existing_output(tmp_path: Path) -> None:
    first = create_pdf(tmp_path / "first.pdf", [(100, 100)])
    second = create_pdf(tmp_path / "second.pdf", [(200, 200)])
    output = tmp_path / "existing.pdf"
    original = b"keep-existing-output-unchanged"
    output.write_bytes(original)

    with pytest.raises(PDFMergeError, match="already exists"):
        PDFMergeAdapter().merge_pdfs([first, second], output)

    assert output.read_bytes() == original


def test_merge_rejects_duplicate_input_paths(tmp_path: Path) -> None:
    source = create_pdf(tmp_path / "source.pdf", [(100, 100)])

    with pytest.raises(PDFMergeError, match="more than once"):
        PDFMergeAdapter().merge_pdfs(
            [source, source],
            tmp_path / "out.pdf",
        )


def test_merge_rejects_excessive_file_count(tmp_path: Path) -> None:
    first = create_pdf(tmp_path / "first.pdf", [(100, 100)])
    second = create_pdf(tmp_path / "second.pdf", [(200, 200)])
    third = create_pdf(tmp_path / "third.pdf", [(300, 300)])

    adapter = PDFMergeAdapter(max_files=2)

    with pytest.raises(PDFMergeError, match="between 2 and 2"):
        adapter.merge_pdfs(
            [first, second, third],
            tmp_path / "out.pdf",
        )