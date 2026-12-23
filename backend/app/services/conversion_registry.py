"""Central registry of file formats, engines, and conversion routes."""

import importlib.util
import os
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class FormatInfo:
    """Describe a recognized file format."""

    extension: str
    category: str
    label: str


@dataclass(frozen=True)
class EngineInfo:
    """Describe an optional conversion engine."""

    name: str
    executable: str
    purpose: str
    python_module: str | None = None

    @property
    def available(self) -> bool:
        """Check an executable or an installed Python module."""
        if self.name == "libreoffice":
            return resolve_libreoffice_executable() is not None
        if self.python_module:
            return importlib.util.find_spec(self.python_module) is not None
        return shutil.which(self.executable) is not None


def resolve_libreoffice_executable() -> str | None:
    """Find LibreOffice on PATH or in standard Windows install folders."""
    for executable in ("soffice.com", "soffice"):
        found = shutil.which(executable)
        if found:
            return found

    candidates = []
    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        root = os.environ.get(variable)
        if root:
            candidates.extend([
                Path(root) / "LibreOffice" / "program" / "soffice.com",
                Path(root) / "LibreOffice" / "program" / "soffice.exe",
            ])

    candidates.extend([
        Path("C:/Program Files/LibreOffice/program/soffice.com"),
        Path("C:/Program Files/LibreOffice/program/soffice.exe"),
        Path("C:/Program Files (x86)/LibreOffice/program/soffice.com"),
        Path("C:/Program Files (x86)/LibreOffice/program/soffice.exe"),
    ])

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)

    return None


@dataclass(frozen=True)
class ConversionRoute:
    """Describe a genuinely implemented conversion route."""

    source: str
    target: str
    engine: str
    adapter: str


_FORMATS = (
    FormatInfo("pdf", "documents", "PDF"),
    FormatInfo("doc", "documents", "Word 97-2003"),
    FormatInfo("docx", "documents", "Word"),
    FormatInfo("odt", "documents", "OpenDocument Text"),
    FormatInfo("rtf", "documents", "Rich Text"),
    FormatInfo("txt", "documents", "Plain Text"),
    FormatInfo("md", "documents", "Markdown"),
    FormatInfo("html", "documents", "HTML"),

    FormatInfo("xls", "spreadsheets", "Excel 97-2003"),
    FormatInfo("xlsx", "spreadsheets", "Excel"),
    FormatInfo("csv", "spreadsheets", "CSV"),
    FormatInfo("ods", "spreadsheets", "OpenDocument Spreadsheet"),

    FormatInfo("ppt", "presentations", "PowerPoint 97-2003"),
    FormatInfo("pptx", "presentations", "PowerPoint"),
    FormatInfo("odp", "presentations", "OpenDocument Presentation"),

    FormatInfo("png", "images", "PNG"),
    FormatInfo("jpg", "images", "JPEG"),
    FormatInfo("jpeg", "images", "JPEG"),
    FormatInfo("webp", "images", "WebP"),
    FormatInfo("gif", "images", "GIF"),
    FormatInfo("bmp", "images", "Bitmap"),
    FormatInfo("tif", "images", "TIFF"),
    FormatInfo("tiff", "images", "TIFF"),

    FormatInfo("mp3", "audio", "MP3"),
    FormatInfo("wav", "audio", "WAV"),
    FormatInfo("m4a", "audio", "M4A"),
    FormatInfo("aac", "audio", "AAC"),
    FormatInfo("flac", "audio", "FLAC"),
    FormatInfo("ogg", "audio", "Ogg"),
    FormatInfo("opus", "audio", "Opus"),

    FormatInfo("mp4", "video", "MP4"),
    FormatInfo("mkv", "video", "Matroska"),
    FormatInfo("mov", "video", "QuickTime"),
    FormatInfo("avi", "video", "AVI"),
    FormatInfo("webm", "video", "WebM"),
    FormatInfo("m4v", "video", "M4V"),

    FormatInfo("zip", "archives", "ZIP"),
    FormatInfo("tar", "archives", "TAR"),
    FormatInfo("gz", "archives", "GZIP"),
    FormatInfo("bz2", "archives", "BZIP2"),
    FormatInfo("xz", "archives", "XZ"),
    FormatInfo("7z", "archives", "7-Zip"),
    FormatInfo("rar", "archives", "RAR"),

    FormatInfo("epub", "ebooks", "EPUB"),
    FormatInfo("mobi", "ebooks", "MOBI"),
    FormatInfo("azw3", "ebooks", "AZW3"),
)

_ENGINES = (
    EngineInfo("ffmpeg", "ffmpeg", "Audio and video processing"),
    EngineInfo("ffprobe", "ffprobe", "Media metadata inspection"),
    EngineInfo("libreoffice", "soffice", "Documents and office formats"),
    EngineInfo("imagemagick", "magick", "Image processing"),
    EngineInfo("7zip", "7z", "Archive processing"),
    EngineInfo("pandoc", "pandoc", "Document format conversion"),
    EngineInfo("calibre", "ebook-convert", "Ebook conversion"),
    EngineInfo("pillow", "python", "Local raster image conversion", "PIL"),
    EngineInfo("pypdf", "python", "PDF text extraction", "pypdf"),
    EngineInfo("python_docx", "python", "DOCX text extraction", "docx"),
    EngineInfo("openpyxl", "python", "Spreadsheet conversion", "openpyxl"),
)

# Only routes backed by implemented and tested adapters are registered.
_IMAGE_FORMATS = ("png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff")
_ROUTES: tuple[ConversionRoute, ...] = (
    ConversionRoute("wav", "mp3", "ffmpeg", "ffmpeg_audio"),
    ConversionRoute("pdf", "txt", "pypdf", "pypdf_text"),
    ConversionRoute("pdf", "docx", "python_docx", "pypdf_docx"),
    ConversionRoute("docx", "txt", "python_docx", "python_docx_text"),
    ConversionRoute("txt", "docx", "python_docx", "python_docx_create"),
    ConversionRoute("docx", "pdf", "libreoffice", "libreoffice_docx_pdf"),
    ConversionRoute("pptx", "pdf", "libreoffice", "libreoffice_pptx_pdf"),
    ConversionRoute("csv", "xlsx", "openpyxl", "csv_xlsx"),
    ConversionRoute("xlsx", "csv", "openpyxl", "xlsx_csv"),
    *(
        ConversionRoute(source, target, "pillow", "pillow_image")
        for source in _IMAGE_FORMATS
        for target in _IMAGE_FORMATS
        if source != target
    ),
)


class ConversionRegistry:
    """Read-only registry for formats, engines, and tested routes."""

    def __init__(self) -> None:
        self._formats = {item.extension: item for item in _FORMATS}
        self._engines = {item.name: item for item in _ENGINES}
        self._routes = {
            (item.source, item.target): item for item in _ROUTES
        }

    @staticmethod
    def normalize_format(value: str) -> str:
        """Normalize an extension without accepting paths or filenames."""
        if not isinstance(value, str):
            raise ValueError("Invalid file format.")

        normalized = value.strip().lower().lstrip(".")

        if (
            not normalized
            or len(normalized) > 16
            or not normalized.isascii()
            or not normalized.isalnum()
        ):
            raise ValueError("Invalid file format.")

        return normalized

    def get_format(self, extension: str) -> FormatInfo | None:
        """Return format information, or None for unknown extensions."""
        try:
            normalized = self.normalize_format(extension)
        except ValueError:
            return None

        return self._formats.get(normalized)

    def list_formats(self) -> list[FormatInfo]:
        """Return all recognized formats."""
        return list(_FORMATS)

    def list_formats_by_category(self) -> dict[str, list[FormatInfo]]:
        """Group recognized formats by category."""
        grouped: dict[str, list[FormatInfo]] = {}

        for item in _FORMATS:
            grouped.setdefault(item.category, []).append(item)

        return grouped

    def get_engine(self, name: str) -> EngineInfo | None:
        """Return engine information by its registry name."""
        return self._engines.get(name)

    def get_engine_status(self) -> list[dict[str, object]]:
        """Return live executable availability for registered engines."""
        return [
            {
                "name": engine.name,
                "executable": engine.executable,
                "purpose": engine.purpose,
                "available": engine.available,
            }
            for engine in _ENGINES
        ]

    def get_route(
        self,
        source_format: str,
        target_format: str,
    ) -> ConversionRoute | None:
        """Return a route only when an implemented adapter is registered."""
        try:
            source = self.normalize_format(source_format)
            target = self.normalize_format(target_format)
        except ValueError:
            return None

        return self._routes.get((source, target))

    def can_convert(
        self,
        source_format: str,
        target_format: str,
    ) -> bool:
        """Check whether a tested conversion route is registered."""
        return self.get_route(source_format, target_format) is not None

    def get_snapshot(self) -> dict[str, object]:
        """Return a serializable registry overview."""
        return {
            "categories": {
                category: [asdict(item) for item in formats]
                for category, formats in self.list_formats_by_category().items()
            },
            "engines": self.get_engine_status(),
            "registered_routes": [
                asdict(route) for route in self._routes.values()
            ],
            "format_count": len(self._formats),
            "route_count": len(self._routes),
        }


registry = ConversionRegistry()

