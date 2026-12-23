"""Secure local raster-image conversion using Pillow."""

import io
import os
import warnings
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_IMAGE_PIXELS = 40_000_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

FORMAT_MAP = {
    "png": ("PNG", "image/png"),
    "jpg": ("JPEG", "image/jpeg"),
    "jpeg": ("JPEG", "image/jpeg"),
    "webp": ("WEBP", "image/webp"),
    "gif": ("GIF", "image/gif"),
    "bmp": ("BMP", "image/bmp"),
    "tif": ("TIFF", "image/tiff"),
    "tiff": ("TIFF", "image/tiff"),
}

DETECTED_EXTENSIONS = {
    "PNG": {"png"},
    "JPEG": {"jpg", "jpeg"},
    "WEBP": {"webp"},
    "GIF": {"gif"},
    "BMP": {"bmp"},
    "TIFF": {"tif", "tiff"},
}


class ImageConversionError(RuntimeError):
    """Raised when an image cannot be safely converted."""


@dataclass(frozen=True)
class ImageConversionResult:
    output_path: Path
    output_size_bytes: int
    media_type: str


class PillowImageAdapter:
    """Validate, normalize and convert static raster images."""

    def __init__(self, max_pixels: int = MAX_IMAGE_PIXELS) -> None:
        if not isinstance(max_pixels, int) or max_pixels < 1:
            raise ValueError("max_pixels must be a positive integer.")
        self.max_pixels = max_pixels

    def _open_validated(self, source_path: Path, source_ext: str):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(source_path) as probe:
                    detected = probe.format
                    if detected not in DETECTED_EXTENSIONS:
                        raise ImageConversionError("Unsupported image encoding.")
                    if source_ext not in DETECTED_EXTENSIONS[detected]:
                        raise ImageConversionError(
                            "File extension does not match image content."
                        )
                    if probe.width * probe.height > self.max_pixels:
                        raise ImageConversionError(
                            "Image exceeds the configured pixel limit."
                        )
                    if detected == "GIF" and getattr(probe, "n_frames", 1) > 1:
                        raise ImageConversionError(
                            "Animated GIF files are not supported; use a static GIF."
                        )
                    probe.verify()

                image = Image.open(source_path)
                if image.width * image.height > self.max_pixels:
                    image.close()
                    raise ImageConversionError(
                        "Image exceeds the configured pixel limit."
                    )
                image.load()
                return image, detected

        except ImageConversionError:
            raise
        except (
            UnidentifiedImageError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
            OSError,
            ValueError,
        ) as exc:
            raise ImageConversionError(
                "Image is corrupt, invalid, or unsafe to decode."
            ) from exc

    @staticmethod
    def _normalize(image: Image.Image, target: str) -> Image.Image:
        image = ImageOps.exif_transpose(image)
        has_alpha = (
            image.mode in ("RGBA", "LA")
            or "transparency" in image.info
        )

        if target in ("jpg", "jpeg"):
            rgba = image.convert("RGBA") if has_alpha else None
            if rgba is not None:
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.getchannel("A"))
                return background
            return image.convert("RGB")

        if target == "gif":
            if has_alpha:
                rgba = image.convert("RGBA")
                return rgba.convert("P", palette=Image.Palette.ADAPTIVE)
            return image.convert("RGB").convert(
                "P", palette=Image.Palette.ADAPTIVE
            )

        if target == "bmp":
            return image.convert("RGB")

        if target == "webp":
            return image.convert("RGBA" if has_alpha else "RGB")

        if target in ("png", "tif", "tiff"):
            return image.convert("RGBA" if has_alpha else "RGB")

        raise ImageConversionError("Unsupported target image format.")

    def convert_image(
        self,
        source_path: Path,
        output_path: Path,
    ) -> ImageConversionResult:
        source_path = Path(source_path)
        output_path = Path(output_path)
        source_ext = source_path.suffix.lower().lstrip(".")
        target_ext = output_path.suffix.lower().lstrip(".")

        if source_ext not in FORMAT_MAP or target_ext not in FORMAT_MAP:
            raise ImageConversionError("Unsupported image extension.")
        if not source_path.is_file():
            raise ImageConversionError("Source image file does not exist.")
        if source_path.resolve() == output_path.resolve():
            raise ImageConversionError("Input and output paths must be different.")
        if output_path.exists():
            raise ImageConversionError("Output file already exists.")
        if not output_path.parent.is_dir():
            raise ImageConversionError("Output directory does not exist.")

        image, _ = self._open_validated(source_path, source_ext)
        temp_path = output_path.with_name(
            f".{output_path.stem}.{uuid4().hex}.tmp.{target_ext}"
        )

        try:
            normalized = self._normalize(image, target_ext)
            image_format, media_type = FORMAT_MAP[target_ext]

            save_options = {}
            if image_format == "WEBP":
                save_options = {"quality": 90, "method": 4}
            elif image_format == "JPEG":
                save_options = {"quality": 92, "optimize": True}
            elif image_format == "PNG":
                save_options = {"optimize": True}

            normalized.save(temp_path, format=image_format, **save_options)
            normalized.close()

            # Verify from memory to avoid Windows file-handle locks.
            with temp_path.open("rb") as output_file:
                output_bytes = output_file.read()

            with Image.open(io.BytesIO(output_bytes)) as check:
                if check.format != image_format:
                    raise ImageConversionError(
                        "Output verification detected an unexpected format."
                    )
                if check.width * check.height > self.max_pixels:
                    raise ImageConversionError("Output pixel limit exceeded.")
                check.load()
                verified_size = check.width * check.height

            size = temp_path.stat().st_size
            if verified_size < 1:
                raise ImageConversionError("Output image dimensions are invalid.")
            if size <= 0:
                raise ImageConversionError("Converted image is empty.")

            # Hard-link publication is atomic and refuses to replace a file.
            os.link(temp_path, output_path)
            temp_path.unlink()

            return ImageConversionResult(
                output_path=output_path,
                output_size_bytes=output_path.stat().st_size,
                media_type=media_type,
            )

        except ImageConversionError:
            raise
        except (
            OSError,
            ValueError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
        ) as exc:
            raise ImageConversionError(
                "Image conversion or output verification failed."
            ) from exc
        finally:
            image.close()
            if temp_path.exists():
                temp_path.unlink()
