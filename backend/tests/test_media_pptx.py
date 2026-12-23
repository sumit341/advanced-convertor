"""Security tests for PPTX package validation."""

import zipfile

import pytest
from app.services.media_pptx import (
    PPTXConversionError,
    validate_pptx_file,
)


def create_pptx(path, extra_members=None):
    members = {
        "[Content_Types].xml": b"<Types></Types>",
        "ppt/presentation.xml": b"<presentation></presentation>",
    }
    if extra_members:
        members.update(extra_members)

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)


def test_valid_minimal_pptx_package_passes(tmp_path):
    source = tmp_path / "valid.pptx"
    create_pptx(source)

    validate_pptx_file(source)


def test_missing_presentation_file_is_rejected(tmp_path):
    source = tmp_path / "missing.pptx"

    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("[Content_Types].xml", b"<Types/>")

    with pytest.raises(PPTXConversionError, match="valid Office Open XML"):
        validate_pptx_file(source)


def test_non_zip_file_is_rejected(tmp_path):
    source = tmp_path / "invalid.pptx"
    source.write_bytes(b"not a zip package")

    with pytest.raises(PPTXConversionError, match="malformed"):
        validate_pptx_file(source)


def test_empty_file_is_rejected(tmp_path):
    source = tmp_path / "empty.pptx"
    source.write_bytes(b"")

    with pytest.raises(PPTXConversionError, match="Empty"):
        validate_pptx_file(source)


def test_unsafe_traversal_path_is_rejected(tmp_path):
    source = tmp_path / "traversal.pptx"
    create_pptx(source, {"ppt/../outside.xml": b"unsafe"})

    with pytest.raises(PPTXConversionError, match="unsafe package path"):
        validate_pptx_file(source)


def test_absolute_path_is_rejected(tmp_path):
    source = tmp_path / "absolute.pptx"
    create_pptx(source, {"/outside.xml": b"unsafe"})

    with pytest.raises(PPTXConversionError, match="unsafe package path"):
        validate_pptx_file(source)


def test_duplicate_package_member_is_rejected(tmp_path):
    source = tmp_path / "duplicate.pptx"

    with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", b"<Types/>")
        archive.writestr("ppt/presentation.xml", b"<presentation/>")
        archive.writestr("ppt/presentation.xml", b"<malicious/>")

    with pytest.raises(PPTXConversionError, match="duplicate"):
        validate_pptx_file(source)


def test_member_count_limit_is_enforced(tmp_path, monkeypatch):
    import app.services.media_pptx as module

    source = tmp_path / "many.pptx"
    create_pptx(source)

    monkeypatch.setattr(module, "MAX_PPTX_MEMBERS", 1)

    with pytest.raises(PPTXConversionError, match="too many"):
        validate_pptx_file(source)


def test_uncompressed_size_limit_is_enforced(tmp_path, monkeypatch):
    import app.services.media_pptx as module

    source = tmp_path / "large.pptx"
    create_pptx(source, {"ppt/media/large.bin": b"x" * 4096})

    monkeypatch.setattr(module, "MAX_PPTX_UNCOMPRESSED_BYTES", 1024)

    with pytest.raises(PPTXConversionError, match="uncompressed size"):
        validate_pptx_file(source)


def test_compression_ratio_limit_is_enforced(tmp_path, monkeypatch):
    import app.services.media_pptx as module

    source = tmp_path / "compressed.pptx"
    create_pptx(source, {"ppt/media/repetitive.bin": b"A" * 10000})

    monkeypatch.setattr(module, "MAX_PPTX_COMPRESSION_RATIO", 2)

    with pytest.raises(PPTXConversionError, match="compression ratio"):
        validate_pptx_file(source)


def test_missing_source_is_rejected(tmp_path):
    with pytest.raises(PPTXConversionError, match="does not exist"):
        validate_pptx_file(tmp_path / "missing.pptx")
