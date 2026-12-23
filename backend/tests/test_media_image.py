"""Tests for safe Pillow image conversion."""

import pytest
from app.services.media_image import ImageConversionError, PillowImageAdapter
from PIL import Image


def make_png(path, mode="RGBA", color=(255, 0, 0, 128)):
    Image.new(mode, (24, 24), color).save(path, format="PNG")
    return path


def test_png_to_webp_creates_verified_output(tmp_path):
    source = make_png(tmp_path / "source.png")
    output = tmp_path / "output.webp"

    result = PillowImageAdapter().convert_image(source, output)

    assert output.is_file()
    assert result.output_size_bytes == output.stat().st_size
    assert result.media_type == "image/webp"
    with Image.open(output) as image:
        assert image.format == "WEBP"
        assert image.size == (24, 24)


def test_transparent_png_to_jpeg_composites_on_white(tmp_path):
    source = make_png(tmp_path / "source.png")
    output = tmp_path / "output.jpg"

    PillowImageAdapter().convert_image(source, output)

    with Image.open(output) as image:
        pixel = image.convert("RGB").getpixel((12, 12))
        assert image.format == "JPEG"
        assert pixel[0] > 240
        assert 100 < pixel[1] < 160
        assert 100 < pixel[2] < 160


def test_extension_content_mismatch_is_rejected(tmp_path):
    source = make_png(tmp_path / "wrong.webp")
    output = tmp_path / "output.jpg"

    with pytest.raises(ImageConversionError, match="extension"):
        PillowImageAdapter().convert_image(source, output)

    assert not output.exists()


def test_corrupt_image_is_rejected(tmp_path):
    source = tmp_path / "broken.png"
    source.write_bytes(b"not an image")
    output = tmp_path / "output.webp"

    with pytest.raises(ImageConversionError):
        PillowImageAdapter().convert_image(source, output)


def test_animated_gif_is_rejected(tmp_path):
    source = tmp_path / "animated.gif"
    first = Image.new("RGB", (8, 8), "red")
    second = Image.new("RGB", (8, 8), "blue")
    first.save(source, save_all=True, append_images=[second], duration=100, loop=0)
    output = tmp_path / "output.png"

    with pytest.raises(ImageConversionError, match="Animated GIF"):
        PillowImageAdapter().convert_image(source, output)


def test_existing_output_is_never_overwritten(tmp_path):
    source = make_png(tmp_path / "source.png")
    output = tmp_path / "output.webp"
    output.write_bytes(b"preserve this")

    with pytest.raises(ImageConversionError, match="already exists"):
        PillowImageAdapter().convert_image(source, output)

    assert output.read_bytes() == b"preserve this"


def test_missing_source_is_rejected(tmp_path):
    with pytest.raises(ImageConversionError, match="does not exist"):
        PillowImageAdapter().convert_image(
            tmp_path / "missing.png",
            tmp_path / "output.webp",
        )


def test_pixel_limit_is_enforced(tmp_path):
    source = Image.new("RGB", (20, 20), "red")
    source.save(tmp_path / "source.png")

    with pytest.raises(ImageConversionError, match="pixel limit"):
        PillowImageAdapter(max_pixels=100).convert_image(
            tmp_path / "source.png",
            tmp_path / "output.webp",
        )


def test_successful_conversion_leaves_no_temporary_files(tmp_path):
    source = make_png(tmp_path / "source.png")
    output = tmp_path / "output.tiff"

    PillowImageAdapter().convert_image(source, output)

    assert output.is_file()
    assert not list(tmp_path.glob("*.tmp.*"))
    assert not list(tmp_path.glob(".*.tmp.*"))
