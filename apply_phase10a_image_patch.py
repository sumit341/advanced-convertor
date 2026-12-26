from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
BACKUP = Path(sys.argv[1]).resolve()

def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")

def write(rel, content):
    path = ROOT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    print("UPDATED:", rel)

def replace_once(text, old, new, label):
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"{label}: expected exactly one match, found {count}")
    return text.replace(old, new, 1)

def create_new(rel, content):
    path = ROOT / rel
    if path.exists():
        raise RuntimeError(f"Refusing to overwrite: {rel}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    print("CREATED:", rel)

# ------------------------------------------------------------
# 1. Pillow image adapter
# ------------------------------------------------------------

image_adapter = r'''"""Secure local raster-image conversion using Pillow."""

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

            with Image.open(temp_path) as check:
                if check.format != image_format:
                    raise ImageConversionError(
                        "Output verification detected an unexpected format."
                    )
                if check.width * check.height > self.max_pixels:
                    raise ImageConversionError("Output pixel limit exceeded.")
                check.load()

            size = temp_path.stat().st_size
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
'''

create_new("backend/app/services/media_image.py", image_adapter)

# ------------------------------------------------------------
# 2. Registry: Pillow engine and 56 image routes
# ------------------------------------------------------------

p = "backend/app/services/conversion_registry.py"
s = read(p)
s = replace_once(
    s,
    "import shutil\nfrom dataclasses import asdict, dataclass\n",
    "import importlib.util\nimport shutil\nfrom dataclasses import asdict, dataclass\n",
    "registry imports",
)
s = replace_once(
    s,
    "    purpose: str\n\n    @property\n    def available(self) -> bool:\n        \"\"\"Check whether the engine executable is on PATH.\"\"\"\n        return shutil.which(self.executable) is not None\n",
    "    purpose: str\n    python_module: str | None = None\n\n    @property\n    def available(self) -> bool:\n        \"\"\"Check an executable or an installed Python module.\"\"\"\n        if self.python_module:\n            return importlib.util.find_spec(self.python_module) is not None\n        return shutil.which(self.executable) is not None\n",
    "engine availability",
)
s = replace_once(
    s,
    '    EngineInfo("calibre", "ebook-convert", "Ebook conversion"),\n)',
    '    EngineInfo("calibre", "ebook-convert", "Ebook conversion"),\n    EngineInfo("pillow", "python", "Local raster image conversion", "PIL"),\n)',
    "Pillow engine",
)
s = replace_once(
    s,
    '_ROUTES: tuple[ConversionRoute, ...] = (\n    ConversionRoute("wav", "mp3", "ffmpeg", "ffmpeg_audio"),\n)',
    '''_IMAGE_FORMATS = ("png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff")
_ROUTES: tuple[ConversionRoute, ...] = (
    ConversionRoute("wav", "mp3", "ffmpeg", "ffmpeg_audio"),
    *(
        ConversionRoute(source, target, "pillow", "pillow_image")
        for source in _IMAGE_FORMATS
        for target in _IMAGE_FORMATS
        if source != target
    ),
)''',
    "image routes",
)
write(p, s)

# ------------------------------------------------------------
# 3. Worker dispatch by registered adapter
# ------------------------------------------------------------

p = "backend/app/services/conversion_worker.py"
s = read(p)
s = replace_once(
    s,
    "from app.services.storage import StorageService\n",
    "from app.services.storage import StorageService\nfrom app.services.conversion_registry import registry\nfrom app.services.media_image import ImageConversionError, PillowImageAdapter\n",
    "worker imports",
)
s = replace_once(
    s,
    "        adapter: FFmpegAudioAdapter | None = None,\n    ) -> None:\n        self.storage = storage or StorageService()\n        self.adapter = adapter or FFmpegAudioAdapter()\n",
    "        adapter: FFmpegAudioAdapter | None = None,\n        image_adapter: PillowImageAdapter | None = None,\n    ) -> None:\n        self.storage = storage or StorageService()\n        self.adapter = adapter or FFmpegAudioAdapter()\n        self.image_adapter = image_adapter or PillowImageAdapter()\n",
    "worker constructor",
)
s = replace_once(
    s,
    '''            if (job.source_format, job.target_format) != ("wav", "mp3"):
                raise JobProcessingError(
                    "This worker does not support the requested conversion."
                )

''',
    '''            route = registry.get_route(job.source_format, job.target_format)
            if route is None:
                raise JobProcessingError(
                    "This worker does not support the requested conversion."
                )

''',
    "worker route check",
)
s = replace_once(
    s,
    '''            output_key = self.storage.build_storage_key(
                job_id,
                output_asset_id,
                "mp3",
            )
''',
    '''            output_key = self.storage.build_storage_key(
                job_id,
                output_asset_id,
                job.target_format,
            )
''',
    "dynamic output key",
)
s = replace_once(
    s,
    '''            result = self.adapter.convert_wav_to_mp3(
                source_path,
                output_path,
            )
''',
    '''            if route.adapter == "ffmpeg_audio":
                result = self.adapter.convert_wav_to_mp3(
                    source_path,
                    output_path,
                )
                output_media_type = "audio/mpeg"
            elif route.adapter == "pillow_image":
                result = self.image_adapter.convert_image(
                    source_path,
                    output_path,
                )
                output_media_type = result.media_type
            else:
                raise JobProcessingError("No adapter is registered for this route.")
''',
    "adapter dispatch",
)
s = replace_once(
    s,
    '''            output_name = (
                Path(source_asset.original_filename).stem[:251] + ".mp3"
            )
''',
    '''            output_name = (
                Path(source_asset.original_filename).stem[:251]
                + f".{job.target_format}"
            )
''',
    "dynamic output filename",
)
s = replace_once(
    s,
    '''                    extension="mp3",
                    media_type="audio/mpeg",
''',
    '''                    extension=job.target_format,
                    media_type=output_media_type,
''',
    "dynamic output metadata",
)
s = replace_once(
    s,
    '''                if isinstance(exc, FFmpegConversionError)
''',
    '''                if isinstance(exc, (FFmpegConversionError, ImageConversionError))
''',
    "image error classification",
)
write(p, s)

# ------------------------------------------------------------
# 4. Adapter tests
# ------------------------------------------------------------

image_tests = r'''"""Tests for safe Pillow image conversion."""

from PIL import Image
import pytest

from app.services.media_image import ImageConversionError, PillowImageAdapter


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
'''

create_new("backend/tests/test_media_image.py", image_tests)

# ------------------------------------------------------------
# 5. Image worker integration test
# ------------------------------------------------------------

worker_tests = r'''"""Integration tests for image conversion worker dispatch."""

import hashlib
from uuid import uuid4

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.session import create_database_engine
from app.models import ConversionJob, FileAsset
from app.services.conversion_worker import ConversionWorker, JobProcessingError
from app.services.storage import StorageService


def test_worker_completes_png_to_webp(tmp_path):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'image-worker.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    storage = StorageService(tmp_path / "image-storage")
    worker = ConversionWorker(storage=storage)

    try:
        with Session(engine, expire_on_commit=False) as db:
            job_id = str(uuid4())
            asset_id = str(uuid4())
            storage.create_job_directory(job_id)
            key = storage.build_storage_key(job_id, asset_id, "png")
            source_path = storage.resolve_storage_key(key)
            Image.new("RGBA", (32, 32), (255, 0, 0, 128)).save(source_path)

            content = source_path.read_bytes()
            db.add_all([
                ConversionJob(
                    id=job_id,
                    status="queued",
                    source_format="png",
                    target_format="webp",
                    input_size_bytes=len(content),
                ),
                FileAsset(
                    id=asset_id,
                    job_id=job_id,
                    role="source",
                    storage_key=key,
                    original_filename="sample.png",
                    extension="png",
                    media_type="image/png",
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                ),
            ])
            db.commit()

            job = worker.process_job(job_id, db)
            assert job.status == "completed"
            assert job.output_size_bytes > 0

            assets = db.scalars(
                select(FileAsset).where(
                    FileAsset.job_id == job_id,
                    FileAsset.role == "output",
                )
            ).all()
            assert len(assets) == 1
            output_asset = assets[0]
            assert output_asset.extension == "webp"
            assert output_asset.media_type == "image/webp"
            assert output_asset.original_filename == "sample.webp"
            assert len(output_asset.sha256) == 64
            assert storage.resolve_storage_key(output_asset.storage_key).is_file()

    finally:
        engine.dispose()


def test_worker_records_image_conversion_failure(tmp_path):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'image-failure.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    storage = StorageService(tmp_path / "image-failure-storage")
    worker = ConversionWorker(storage=storage)

    try:
        with Session(engine, expire_on_commit=False) as db:
            job_id = str(uuid4())
            asset_id = str(uuid4())
            storage.create_job_directory(job_id)
            key = storage.build_storage_key(job_id, asset_id, "png")
            source_path = storage.resolve_storage_key(key)
            source_path.write_bytes(b"invalid image bytes")
            content = source_path.read_bytes()

            db.add_all([
                ConversionJob(
                    id=job_id,
                    status="queued",
                    source_format="png",
                    target_format="webp",
                    input_size_bytes=len(content),
                ),
                FileAsset(
                    id=asset_id,
                    job_id=job_id,
                    role="source",
                    storage_key=key,
                    original_filename="broken.png",
                    extension="png",
                    media_type="image/png",
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                ),
            ])
            db.commit()

            try:
                worker.process_job(job_id, db)
                raise AssertionError("Expected image conversion failure.")
            except JobProcessingError:
                pass

            db.expire_all()
            job = db.get(ConversionJob, job_id)
            assert job.status == "failed"
            assert job.error_code == "CONVERSION_FAILED"
            outputs = db.scalars(
                select(FileAsset).where(
                    FileAsset.job_id == job_id,
                    FileAsset.role == "output",
                )
            ).all()
            assert outputs == []

    finally:
        engine.dispose()
'''

create_new("backend/tests/test_image_conversion_worker.py", worker_tests)

# ------------------------------------------------------------
# 6. Existing registry tests
# ------------------------------------------------------------

p = "backend/tests/test_conversion_registry.py"
s = read(p)
s = replace_once(
    s,
    '    assert registry.can_convert("png", "webp") is False\n',
    '    assert registry.can_convert("png", "webp") is True\n    assert registry.can_convert("webp", "png") is True\n',
    "registry image support",
)
s = replace_once(
    s,
    '    assert registry.get_route("png", "webp") is None\n\n    route = registry.get_route("wav", "mp3")\n',
    '    image_route = registry.get_route("png", "webp")\n    assert image_route is not None\n    assert image_route.engine == "pillow"\n    assert image_route.adapter == "pillow_image"\n\n    route = registry.get_route("wav", "mp3")\n',
    "registry image route lookup",
)
s = replace_once(
    s,
    '    assert snapshot["route_count"] == 1\n    assert len(snapshot["categories"]) == 8\n    assert len(snapshot["engines"]) == 7\n',
    '    assert snapshot["route_count"] == 57\n    assert len(snapshot["categories"]) == 8\n    assert len(snapshot["engines"]) == 8\n',
    "registry snapshot counts",
)
write(p, s)

# ------------------------------------------------------------
# 7. Capabilities API tests
# ------------------------------------------------------------

p = "backend/tests/test_conversion_capabilities_api.py"
s = read(p)
s = replace_once(
    s,
    '    assert payload["route_count"] == 1\n    assert len(payload["categories"]) == 8\n    assert len(payload["engines"]) == 7\n\n    assert payload["registered_routes"] == [\n        {\n            "source": "wav",\n            "target": "mp3",\n            "engine": "ffmpeg",\n            "adapter": "ffmpeg_audio",\n        }\n    ]\n',
    '''    assert payload["route_count"] == 57
    assert len(payload["categories"]) == 8
    assert len(payload["engines"]) == 8

    routes = payload["registered_routes"]
    assert {
        (route["source"], route["target"])
        for route in routes
    } == (
        {("wav", "mp3")}
        | {
            (source, target)
            for source in ("png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff")
            for target in ("png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff")
            if source != target
        }
    )
''',
    "capabilities route assertions",
)
s = replace_once(
    s,
    '    assert {\n        (route["source"], route["target"])\n        for route in routes\n    } == {("wav", "mp3")}\n',
    '''    pairs = {
        (route["source"], route["target"])
        for route in routes
    }
    assert ("wav", "mp3") in pairs
    assert ("png", "webp") in pairs
    assert ("webp", "png") in pairs
    assert ("mp4", "mp3") not in pairs
    assert ("docx", "pdf") not in pairs
''',
    "capabilities supported-route assertions",
)
write(p, s)

# ------------------------------------------------------------
# 8. Frontend route-aware selector and upload form
# ------------------------------------------------------------

p = "apps/web/src/app/page.tsx"
s = read(p)
s = replace_once(
    s,
    '  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);\n',
    '  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);\n  const [selectedRouteKey, setSelectedRouteKey] = useState("wav->mp3");\n',
    "frontend selected route state",
)
s = replace_once(
    s,
    '''  const wavRoute = routes.find((route) => route.source === "wav" && route.target === "mp3");
  const canUpload = Boolean(wavRoute && status.api === "online" && status.database === "online");

  async function uploadFile() {
    if (selectedFiles.length === 0 || !wavRoute) return;
''',
    '''  const activeRoute =
    routes.find((route) => `${route.source}->${route.target}` === selectedRouteKey)
    ?? routes[0];
  const canUpload = Boolean(activeRoute && status.api === "online" && status.database === "online");

  async function uploadFile() {
    if (selectedFiles.length === 0 || !activeRoute) return;
''',
    "frontend active route",
)
s = replace_once(
    s,
    '        form.append("target_format", wavRoute.target);\n',
    '        form.append("target_format", activeRoute.target);\n',
    "frontend dynamic target",
)
s = replace_once(
    s,
    '''                  <div className="flex items-center gap-2">
                    <CloudUpload size={19} className="text-indigo-600" />
                    <h2 className="text-base font-bold">WAV to MP3 converter</h2>
                  </div>
                  <p className="mt-2 text-xs leading-5 text-slate-500">
                    Upload a WAV audio file. The verified conversion route uses FFmpeg to produce an MP3.
                  </p>

                  <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-5">
''',
    '''                  <div className="flex items-center gap-2">
                    <CloudUpload size={19} className="text-indigo-600" />
                    <h2 className="text-base font-bold">Universal file converter</h2>
                  </div>
                  <p className="mt-2 text-xs leading-5 text-slate-500">
                    Choose a verified conversion route. Only formats with an implemented local engine are selectable.
                  </p>

                  <label htmlFor="conversion-route" className="mt-4 block text-xs font-semibold text-slate-700">
                    Conversion format
                  </label>
                  <select
                    id="conversion-route"
                    value={activeRoute ? `${activeRoute.source}->${activeRoute.target}` : ""}
                    onChange={(event) => {
                      setSelectedRouteKey(event.target.value);
                      setSelectedFiles([]);
                      setJob(null);
                      setUploadError(null);
                    }}
                    disabled={uploading || processing || routes.length === 0}
                    className="mt-2 w-full rounded-xl border border-slate-200 bg-white px-3 py-3 text-sm font-semibold text-slate-800 outline-none focus:border-indigo-500"
                  >
                    {routes.map((route) => (
                      <option key={`${route.source}->${route.target}`} value={`${route.source}->${route.target}`}>
                        {route.source.toUpperCase()} → {route.target.toUpperCase()} · {route.engine}
                      </option>
                    ))}
                  </select>

                  <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-5">
''',
    "frontend converter panel",
)
s = replace_once(
    s,
    '''                    <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600">
                      <FileAudio size={23} />
                    </div>
                    <label htmlFor="audio-file" className="mt-3 block cursor-pointer text-center text-sm font-bold text-slate-800">
                      {selectedFiles.length > 0
                        ? `${selectedFiles.length} WAV file(s) selected`
                        : "Choose WAV files"}
                    </label>
                    <p className="mt-1 text-center text-[11px] text-slate-500">
                      {selectedFiles.length > 0
                        ? `${selectedFiles.map((file) => file.name).join(", ")} · Total ${formatBytes(selectedFiles.reduce((total, file) => total + file.size, 0))}`
                        : "WAV format · Maximum 100 MB per file"}
                    </p>
                    <input
                      id="audio-file"
                      type="file"
                      multiple
                      accept=".wav,audio/wav,audio/x-wav"
''',
    '''                    <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600">
                      {activeRoute?.engine === "pillow" ? <FileImage size={23} /> : <FileAudio size={23} />}
                    </div>
                    <label htmlFor="conversion-file" className="mt-3 block cursor-pointer text-center text-sm font-bold text-slate-800">
                      {selectedFiles.length > 0
                        ? `${selectedFiles.length} ${activeRoute?.source.toUpperCase()} file(s) selected`
                        : `Choose ${activeRoute?.source.toUpperCase() ?? "supported"} files`}
                    </label>
                    <p className="mt-1 text-center text-[11px] text-slate-500">
                      {selectedFiles.length > 0
                        ? `${selectedFiles.map((file) => file.name).join(", ")} · Total ${formatBytes(selectedFiles.reduce((total, file) => total + file.size, 0))}`
                        : `${activeRoute?.source.toUpperCase() ?? "Supported format"} format · Maximum 100 MB per file`}
                    </p>
                    <input
                      id="conversion-file"
                      type="file"
                      multiple
                      accept={activeRoute ? `.${activeRoute.source}` : ""}
''',
    "frontend dynamic file picker",
)
s = replace_once(
    s,
    '''                      onChange={(event) => {
                        const files = Array.from(event.target.files ?? []);
                        setSelectedFiles(files);
                        setJob(null);
                        setUploadError(null);
                      }}
''',
    '''                      onChange={(event) => {
                        const files = Array.from(event.target.files ?? []);
                        const expected = activeRoute?.source.toLowerCase();
                        const invalid = files.find((file) =>
                          file.name.split(".").pop()?.toLowerCase() !== expected
                        );
                        if (invalid) {
                          setSelectedFiles([]);
                          setUploadError(`Select only ${expected?.toUpperCase()} files for this conversion route.`);
                        } else {
                          setSelectedFiles(files);
                          setUploadError(null);
                        }
                        setJob(null);
                      }}
''',
    "frontend source extension check",
)
s = replace_once(
    s,
    '''                      {uploading ? <><Loader2 size={15} className="animate-spin" /> Uploading files...</> : <><CloudUpload size={15} /> Upload {selectedFiles.length || ""} WAV file(s)</>}
''',
    '''                      {uploading ? <><Loader2 size={15} className="animate-spin" /> Uploading files...</> : <><CloudUpload size={15} /> Upload {selectedFiles.length || ""} {activeRoute?.source.toUpperCase() ?? "file"} file(s)</>}
''',
    "frontend upload label",
)
write(p, s)

print()
print("PHASE 10A PATCH CONTENTS APPLIED.")
print("Backup:", BACKUP)
