"""Tests for the central conversion registry."""

from app.services import conversion_registry as registry_module
from app.services.conversion_registry import ConversionRegistry


def test_registry_contains_all_eight_categories():
    registry = ConversionRegistry()

    categories = registry.list_formats_by_category()

    assert set(categories) == {
        "documents",
        "spreadsheets",
        "presentations",
        "images",
        "audio",
        "video",
        "archives",
        "ebooks",
    }


def test_registry_contains_expected_formats():
    registry = ConversionRegistry()

    assert registry.get_format("pdf").category == "documents"
    assert registry.get_format(".PNG").category == "images"
    assert registry.get_format("mp4").category == "video"
    assert registry.get_format("epub").category == "ebooks"


def test_unknown_format_is_not_recognized():
    registry = ConversionRegistry()

    assert registry.get_format("string") is None
    assert registry.get_format("exe") is None
    assert registry.get_format("unknown") is None


def test_invalid_format_values_are_rejected():
    registry = ConversionRegistry()

    for value in ("", "../pdf", "pdf/docx", "two words", "a" * 17):
        assert registry.get_format(value) is None


def test_no_conversion_route_is_claimed_ready_without_adapter():
    registry = ConversionRegistry()

    assert registry.can_convert("wav", "mp3") is True
    assert registry.can_convert("pdf", "txt") is True
    assert registry.can_convert("docx", "txt") is True
    assert registry.can_convert("txt", "docx") is True
    assert registry.can_convert("png", "webp") is True
    assert registry.can_convert("webp", "png") is True
    assert registry.can_convert("mp4", "mp3") is False
    assert registry.can_convert("docx", "pdf") is True
    assert registry.can_convert("pptx", "pdf") is True
    assert registry.can_convert("pdf", "string") is False


def test_route_lookup_returns_none_for_unimplemented_route():
    registry = ConversionRegistry()

    image_route = registry.get_route("png", "webp")
    assert image_route is not None
    assert image_route.engine == "pillow"
    assert image_route.adapter == "pillow_image"

    pdf_route = registry.get_route("pdf", "txt")
    assert pdf_route is not None
    assert pdf_route.engine == "pypdf"
    assert pdf_route.adapter == "pypdf_text"

    docx_create_route = registry.get_route("txt", "docx")
    assert docx_create_route is not None
    assert docx_create_route.engine == "python_docx"
    assert docx_create_route.adapter == "python_docx_create"

    docx_pdf_route = registry.get_route("docx", "pdf")
    assert docx_pdf_route is not None
    assert docx_pdf_route.engine == "libreoffice"
    assert docx_pdf_route.adapter == "libreoffice_docx_pdf"

    pptx_pdf_route = registry.get_route("pptx", "pdf")
    assert pptx_pdf_route is not None
    assert pptx_pdf_route.engine == "libreoffice"
    assert pptx_pdf_route.adapter == "libreoffice_pptx_pdf"

    route = registry.get_route("wav", "mp3")
    assert route is not None
    assert route.engine == "ffmpeg"
    assert route.adapter == "ffmpeg_audio"


def test_engine_availability_uses_executable_detection(monkeypatch):
    registry = ConversionRegistry()

    monkeypatch.setattr(
        registry_module.shutil,
        "which",
        lambda executable: "C:/tools/ffmpeg.exe"
        if executable == "ffmpeg"
        else None,
    )
    monkeypatch.setattr(
        registry_module,
        "resolve_libreoffice_executable",
        lambda: None,
    )

    status = {
        item["name"]: item["available"]
        for item in registry.get_engine_status()
    }

    assert status["ffmpeg"] is True
    assert status["ffprobe"] is False
    assert status["libreoffice"] is False


def test_registry_snapshot_is_serializable():
    registry = ConversionRegistry()

    snapshot = registry.get_snapshot()

    assert snapshot["format_count"] == len(registry.list_formats())
    assert snapshot["route_count"] == 64
    assert len(snapshot["categories"]) == 8
    assert len(snapshot["engines"]) == 11

