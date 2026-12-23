"""Lossless PDF optimization using pikepdf/qpdf."""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pikepdf

MAX_COMPRESS_PAGES = 500
MAX_COMPRESS_INPUT_BYTES = 100 * 1024 * 1024
PDF_MEDIA_TYPE = "application/pdf"


class PDFCompressError(RuntimeError):
    """Raised when a PDF cannot be safely optimized."""


@dataclass(frozen=True)
class PDFCompressResult:
    output_path: Path
    original_size_bytes: int
    output_size_bytes: int
    page_count: int
    reduced: bool
    media_type: str = PDF_MEDIA_TYPE

    @property
    def saved_bytes(self) -> int:
        return max(0, self.original_size_bytes - self.output_size_bytes)

    @property
    def saved_percent(self) -> float:
        if self.original_size_bytes <= 0:
            return 0.0
        return self.saved_bytes * 100 / self.original_size_bytes


class PDFCompressAdapter:
    """Optimize a PDF and publish a verified output without overwriting."""

    def __init__(
        self,
        max_pages: int = MAX_COMPRESS_PAGES,
        max_input_bytes: int = MAX_COMPRESS_INPUT_BYTES,
    ) -> None:
        if not isinstance(max_pages, int) or max_pages < 1:
            raise ValueError("max_pages must be positive.")
        if not isinstance(max_input_bytes, int) or max_input_bytes < 1:
            raise ValueError("max_input_bytes must be positive.")
        self.max_pages = max_pages
        self.max_input_bytes = max_input_bytes

    def compress_pdf(
        self, source_path: str | Path, output_path: str | Path
    ) -> PDFCompressResult:
        try:
            source = Path(source_path).resolve(strict=True)
            destination = Path(output_path).resolve()
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise PDFCompressError("Invalid PDF input or output path.") from exc

        if not source.is_file() or source.suffix.lower() != ".pdf":
            raise PDFCompressError("Input must be a regular PDF file.")
        if source == destination:
            raise PDFCompressError("Input and output paths must differ.")
        if not destination.parent.is_dir():
            raise PDFCompressError("Output directory does not exist.")
        if destination.exists() or destination.is_symlink():
            raise PDFCompressError("Output file already exists.")

        original_size = source.stat().st_size
        if original_size <= 0:
            raise PDFCompressError("Empty PDF files are not accepted.")
        if original_size > self.max_input_bytes:
            raise PDFCompressError("PDF input exceeds the upload size limit.")

        try:
            with source.open("rb") as handle:
                if b"%PDF-" not in handle.read(1024):
                    raise PDFCompressError("Input does not contain a valid PDF header.")

            temporary = destination.with_name(
                f".{destination.stem}.{uuid4().hex}.tmp.pdf"
            )
            published = False

            try:
                with pikepdf.Pdf.open(source) as pdf:
                    page_count = len(pdf.pages)
                    if page_count < 1:
                        raise PDFCompressError("PDF contains no pages.")
                    if page_count > self.max_pages:
                        raise PDFCompressError(
                            f"PDF exceeds the {self.max_pages}-page limit."
                        )

                    pdf.save(
                        temporary,
                        compress_streams=True,
                        recompress_flate=True,
                        object_stream_mode=pikepdf.ObjectStreamMode.generate,
                    )

                with pikepdf.Pdf.open(temporary) as verified:
                    if len(verified.pages) != page_count:
                        raise PDFCompressError(
                            "Optimized PDF page-count verification failed."
                        )

                if temporary.stat().st_size <= 0:
                    raise PDFCompressError("Optimized PDF output is empty.")

                # Never return a larger file as a successful size reduction.
                if temporary.stat().st_size >= original_size:
                    temporary.unlink()
                    with source.open("rb") as original, temporary.open("xb") as copy:
                        shutil.copyfileobj(original, copy)
                        copy.flush()
                        os.fsync(copy.fileno())

                with pikepdf.Pdf.open(temporary) as verified:
                    if len(verified.pages) != page_count:
                        raise PDFCompressError("Final PDF verification failed.")

                try:
                    os.link(temporary, destination)
                    published = True
                except FileExistsError as exc:
                    raise PDFCompressError("Output file already exists.") from exc

                output_size = destination.stat().st_size
                return PDFCompressResult(
                    output_path=destination,
                    original_size_bytes=original_size,
                    output_size_bytes=output_size,
                    page_count=page_count,
                    reduced=output_size < original_size,
                )
            finally:
                temporary.unlink(missing_ok=True)
                if published and (
                    not destination.is_file() or destination.stat().st_size <= 0
                ):
                    destination.unlink(missing_ok=True)

        except PDFCompressError:
            raise
        except pikepdf.PasswordError as exc:
            raise PDFCompressError(
                "Password-protected PDFs are not supported. Remove the password first."
            ) from exc
        except (pikepdf.PdfError, ValueError, RuntimeError) as exc:
            raise PDFCompressError(
                "PDF is malformed, encrypted, or unsupported."
            ) from exc
        except OSError as exc:
            raise PDFCompressError(
                "PDF compression could not complete due to a storage error."
            ) from exc