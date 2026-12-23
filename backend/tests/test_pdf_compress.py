"""Tests for standalone PDF compression."""

from pathlib import Path

import pikepdf
import pytest
from app.services.media_pdf_compress import (
    PDFCompressAdapter,
    PDFCompressError,
)
from pypdf import PdfReader, PdfWriter


def make_pdf(path: Path, pages: int = 2) -> None:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=300, height=400)
    with path.open("wb") as handle:
        writer.write(handle)


def test_compression_returns_valid_pdf_and_preserves_pages(tmp_path):
    source = tmp_path / "source.pdf"
    output = tmp_path / "compressed.pdf"
    make_pdf(source, 3)

    result = PDFCompressAdapter().compress_pdf(source, output)

    assert output.is_file()
    assert result.page_count == 3
    assert result.output_size_bytes == output.stat().st_size
    assert result.original_size_bytes == source.stat().st_size
    assert result.reduced == (result.output_size_bytes < result.original_size_bytes)
    assert len(PdfReader(output).pages) == 3


def test_output_is_not_overwritten(tmp_path):
    source = tmp_path / "source.pdf"
    output = tmp_path / "existing.pdf"
    make_pdf(source)
    output.write_bytes(b"keep-existing-content")

    with pytest.raises(PDFCompressError, match="already exists"):
        PDFCompressAdapter().compress_pdf(source, output)

    assert output.read_bytes() == b"keep-existing-content"


def test_rejects_invalid_pdf(tmp_path):
    source = tmp_path / "invalid.pdf"
    output = tmp_path / "output.pdf"
    source.write_bytes(b"not a PDF")

    with pytest.raises(PDFCompressError):
        PDFCompressAdapter().compress_pdf(source, output)


def test_rejects_non_pdf_extension(tmp_path):
    source = tmp_path / "source.txt"
    output = tmp_path / "output.pdf"
    source.write_bytes(b"%PDF-1.4")

    with pytest.raises(PDFCompressError, match="regular PDF"):
        PDFCompressAdapter().compress_pdf(source, output)


def test_rejects_oversized_input(tmp_path):
    source = tmp_path / "source.pdf"
    output = tmp_path / "output.pdf"
    make_pdf(source)

    with pytest.raises(PDFCompressError, match="upload size limit"):
        PDFCompressAdapter(max_input_bytes=10).compress_pdf(source, output)


def test_rejects_page_limit(tmp_path):
    source = tmp_path / "source.pdf"
    output = tmp_path / "output.pdf"
    make_pdf(source, 3)

    with pytest.raises(PDFCompressError, match="page limit"):
        PDFCompressAdapter(max_pages=2).compress_pdf(source, output)


def test_rejects_encrypted_pdf(tmp_path):
    source = tmp_path / "encrypted.pdf"
    output = tmp_path / "output.pdf"
    make_pdf(source)

    with pikepdf.Pdf.open(source) as pdf:
        pdf.save(source.with_name("encrypted-temp.pdf"), encryption={
            "owner": "owner",
            "user": "user",
        })
    source.with_name("encrypted-temp.pdf").replace(source)

    with pytest.raises(PDFCompressError, match="Password-protected"):
        PDFCompressAdapter().compress_pdf(source, output)


def test_no_temporary_files_left_after_success(tmp_path):
    source = tmp_path / "source.pdf"
    output = tmp_path / "output.pdf"
    make_pdf(source)

    PDFCompressAdapter().compress_pdf(source, output)

    assert not list(tmp_path.glob("*.tmp.pdf"))
    assert not list(tmp_path.glob(".*.tmp.pdf"))