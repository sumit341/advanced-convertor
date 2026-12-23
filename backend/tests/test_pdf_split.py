import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from app.services.media_pdf_split import (
    PDFSplitAdapter,
    PDFSplitError,
)
from pypdf import PdfReader, PdfWriter


def make_pdf(path: Path, page_count: int = 4, encrypted: bool = False) -> Path:
    writer = PdfWriter()

    for index in range(page_count):
        writer.add_blank_page(
            width=200 + index * 10,
            height=300 + index * 10,
        )

    if encrypted:
        writer.encrypt("test-password")

    with path.open("wb") as handle:
        writer.write(handle)

    return path


def page_dimensions(path: Path) -> list[tuple[float, float]]:
    reader = PdfReader(path, strict=True)
    return [
        (float(page.mediabox.width), float(page.mediabox.height))
        for page in reader.pages
    ]


def test_extract_pages_preserves_requested_order(tmp_path):
    source = make_pdf(tmp_path / "source.pdf")
    output = tmp_path / "extracted.pdf"

    result = PDFSplitAdapter().extract_pages(
        source,
        [3, 1],
        output,
    )

    assert result.output_path == output.resolve()
    assert result.page_count == 2
    assert result.output_size_bytes == output.stat().st_size
    assert page_dimensions(output) == [(220.0, 320.0), (200.0, 300.0)]


@pytest.mark.parametrize(
    "page_numbers",
    [
        [],
        [1, 1],
        [0],
        [5],
        [True],
        ["1"],
        [1, 2.5],
        None,
    ],
)
def test_extract_rejects_invalid_page_selections(tmp_path, page_numbers):
    source = make_pdf(tmp_path / "source.pdf")

    with pytest.raises(PDFSplitError):
        PDFSplitAdapter().extract_pages(
            source,
            page_numbers,
            tmp_path / "output.pdf",
        )


def test_extract_rejects_existing_output_without_overwriting(tmp_path):
    source = make_pdf(tmp_path / "source.pdf")
    output = tmp_path / "existing.pdf"
    output.write_bytes(b"DO NOT OVERWRITE")
    original = output.read_bytes()

    with pytest.raises(PDFSplitError):
        PDFSplitAdapter().extract_pages(source, [1], output)

    assert output.read_bytes() == original


def test_extract_rejects_same_source_and_destination(tmp_path):
    source = make_pdf(tmp_path / "source.pdf")

    with pytest.raises(PDFSplitError):
        PDFSplitAdapter().extract_pages(source, [1], source)


def test_extract_rejects_encrypted_pdf(tmp_path):
    source = make_pdf(tmp_path / "encrypted.pdf", encrypted=True)

    with pytest.raises(PDFSplitError, match="Encrypted"):
        PDFSplitAdapter().extract_pages(
            source,
            [1],
            tmp_path / "output.pdf",
        )


def test_extract_rejects_malformed_pdf(tmp_path):
    source = tmp_path / "malformed.pdf"
    source.write_bytes(b"%PDF-this-is-not-a-valid-pdf")

    with pytest.raises(PDFSplitError):
        PDFSplitAdapter().extract_pages(
            source,
            [1],
            tmp_path / "output.pdf",
        )


def test_extract_enforces_page_limit(tmp_path):
    source = make_pdf(tmp_path / "source.pdf", page_count=3)

    with pytest.raises(PDFSplitError, match="page"):
        PDFSplitAdapter(max_pages=2).extract_pages(
            source,
            [1],
            tmp_path / "output.pdf",
        )


def test_extract_rejects_oversized_input(tmp_path):
    source = make_pdf(tmp_path / "source.pdf")

    with pytest.raises(PDFSplitError, match="size"):
        PDFSplitAdapter(max_input_bytes=10).extract_pages(
            source,
            [1],
            tmp_path / "output.pdf",
        )


def test_split_ranges_creates_correct_files(tmp_path):
    source = make_pdf(tmp_path / "source.pdf")
    output_dir = tmp_path / "ranges"
    output_dir.mkdir()

    result = PDFSplitAdapter().split_ranges(
        source,
        [(1, 2), (4, 4)],
        output_dir,
    )

    assert result.file_count == 2
    assert result.page_counts == (2, 1)
    assert [path.name for path in result.output_paths] == [
        "split-001.pdf",
        "split-002.pdf",
    ]
    assert page_dimensions(result.output_paths[0]) == [
        (200.0, 300.0),
        (210.0, 310.0),
    ]
    assert page_dimensions(result.output_paths[1]) == [(230.0, 330.0)]


@pytest.mark.parametrize(
    "ranges",
    [
        [],
        [(0, 1)],
        [(3, 2)],
        [(1, 5)],
        [(1, 3), (3, 4)],
        [(1, True)],
        [(1, 2, 3)],
        [[1, 2]],
        None,
    ],
)
def test_split_ranges_rejects_invalid_ranges(tmp_path, ranges):
    source = make_pdf(tmp_path / "source.pdf")
    output_dir = tmp_path / "ranges"
    output_dir.mkdir()

    with pytest.raises(PDFSplitError):
        PDFSplitAdapter().split_ranges(source, ranges, output_dir)

    assert list(output_dir.iterdir()) == []


def test_split_ranges_rejects_existing_output_without_overwriting(tmp_path):
    source = make_pdf(tmp_path / "source.pdf")
    output_dir = tmp_path / "ranges"
    output_dir.mkdir()

    existing = output_dir / "split-002.pdf"
    existing.write_bytes(b"KEEP THIS FILE")
    original = existing.read_bytes()

    with pytest.raises(PDFSplitError):
        PDFSplitAdapter().split_ranges(
            source,
            [(1, 1), (2, 2)],
            output_dir,
        )

    assert existing.read_bytes() == original
    assert list(output_dir.iterdir()) == [existing]


def test_split_ranges_rolls_back_when_later_output_fails(tmp_path, monkeypatch):
    source = make_pdf(tmp_path / "source.pdf")
    output_dir = tmp_path / "ranges"
    output_dir.mkdir()

    adapter = PDFSplitAdapter()
    original = adapter._write_verified_pdf
    calls = 0

    def fail_on_second(writer, destination, expected_pages):
        nonlocal calls
        calls += 1

        if calls == 2:
            raise PDFSplitError("Simulated second-output failure.")

        return original(writer, destination, expected_pages)

    monkeypatch.setattr(adapter, "_write_verified_pdf", fail_on_second)

    with pytest.raises(PDFSplitError, match="Simulated"):
        adapter.split_ranges(source, [(1, 1), (2, 2)], output_dir)

    assert list(output_dir.iterdir()) == []


def test_split_every_page_creates_verified_zip(tmp_path):
    source = make_pdf(tmp_path / "source.pdf", page_count=3)
    output = tmp_path / "split.zip"

    result = PDFSplitAdapter().split_every_page_to_zip(source, output)

    assert result.output_path == output.resolve()
    assert result.page_count == 3
    assert result.media_type == "application/zip"
    assert result.output_size_bytes == output.stat().st_size

    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        assert archive.namelist() == [
            "page-001.pdf",
            "page-002.pdf",
            "page-003.pdf",
        ]

        dimensions = []

        for name in archive.namelist():
            reader = PdfReader(BytesIO(archive.read(name)), strict=True)
            assert len(reader.pages) == 1
            page = reader.pages[0]
            dimensions.append((float(page.mediabox.width), float(page.mediabox.height)))

        assert dimensions == [
            (200.0, 300.0),
            (210.0, 310.0),
            (220.0, 320.0),
        ]


def test_split_every_page_rejects_existing_zip_without_overwriting(tmp_path):
    source = make_pdf(tmp_path / "source.pdf")
    output = tmp_path / "existing.zip"
    output.write_bytes(b"DO NOT OVERWRITE")
    original = output.read_bytes()

    with pytest.raises(PDFSplitError):
        PDFSplitAdapter().split_every_page_to_zip(source, output)

    assert output.read_bytes() == original


def test_split_every_page_rejects_invalid_extension(tmp_path):
    source = make_pdf(tmp_path / "source.pdf")

    with pytest.raises(PDFSplitError):
        PDFSplitAdapter().split_every_page_to_zip(
            source,
            tmp_path / "output.pdf",
        )


def test_split_every_page_rejects_encrypted_pdf(tmp_path):
    source = make_pdf(tmp_path / "encrypted.pdf", encrypted=True)

    with pytest.raises(PDFSplitError):
        PDFSplitAdapter().split_every_page_to_zip(
            source,
            tmp_path / "output.zip",
        )


def test_extract_rejects_dangling_symlink_destination(tmp_path):
    source = make_pdf(tmp_path / "source.pdf")
    destination = tmp_path / "dangling.pdf"
    target = tmp_path / "missing-target.pdf"

    try:
        destination.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this Windows environment.")

    with pytest.raises(PDFSplitError, match="already exists"):
        PDFSplitAdapter().extract_pages(source, [1], destination)

    assert destination.is_symlink()
    assert not target.exists()


def test_split_ranges_rolls_back_on_unexpected_exception(tmp_path, monkeypatch):
    source = make_pdf(tmp_path / "source.pdf")
    output_dir = tmp_path / "ranges"
    output_dir.mkdir()

    adapter = PDFSplitAdapter()
    original = adapter._write_verified_pdf
    calls = 0

    def fail_on_second(writer, destination, expected_pages):
        nonlocal calls
        calls += 1

        if calls == 2:
            raise RuntimeError("Unexpected simulated failure.")

        return original(writer, destination, expected_pages)

    monkeypatch.setattr(adapter, "_write_verified_pdf", fail_on_second)

    with pytest.raises(RuntimeError, match="Unexpected simulated"):
        adapter.split_ranges(source, [(1, 1), (2, 2)], output_dir)

    assert list(output_dir.iterdir()) == []


def test_split_zip_cleans_temporary_file_after_publish_failure(tmp_path, monkeypatch):
    source = make_pdf(tmp_path / "source.pdf")
    output = tmp_path / "failed.zip"

    def fail_publish(temporary, destination):
        raise PDFSplitError("Simulated publication failure.")

    monkeypatch.setattr(
        PDFSplitAdapter,
        "_publish_no_overwrite",
        staticmethod(fail_publish),
    )

    with pytest.raises(PDFSplitError, match="publication failure"):
        PDFSplitAdapter().split_every_page_to_zip(source, output)

    assert not output.exists()
    assert list(tmp_path.glob(".failed.*.tmp.zip")) == []
