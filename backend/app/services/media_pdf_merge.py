"""Secure local PDF merging using pypdf."""

import os
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from pypdf import PdfReader, PdfWriter

MAX_MERGE_FILES = 20
MAX_MERGE_PAGES = 500
MAX_TOTAL_INPUT_BYTES = 500 * 1024 * 1024
PDF_MEDIA_TYPE = "application/pdf"


class PDFMergeError(RuntimeError):
    """Raised when PDF files cannot be safely merged."""


@dataclass(frozen=True)
class PDFMergeResult:
    """Details about a successfully verified merged PDF."""

    output_path: Path
    output_size_bytes: int
    page_count: int
    file_count: int
    media_type: str = PDF_MEDIA_TYPE


class PDFMergeAdapter:
    """Merge multiple local PDFs without overwriting existing files."""

    def __init__(
        self,
        max_files: int = MAX_MERGE_FILES,
        max_pages: int = MAX_MERGE_PAGES,
        max_total_input_bytes: int = MAX_TOTAL_INPUT_BYTES,
    ) -> None:
        if not isinstance(max_files, int) or not 2 <= max_files <= 100:
            raise ValueError("max_files must be between 2 and 100.")
        if not isinstance(max_pages, int) or max_pages < 1:
            raise ValueError("max_pages must be a positive integer.")
        if (
            not isinstance(max_total_input_bytes, int)
            or max_total_input_bytes < 1
        ):
            raise ValueError("max_total_input_bytes must be positive.")

        self.max_files = max_files
        self.max_pages = max_pages
        self.max_total_input_bytes = max_total_input_bytes

    def merge_pdfs(
        self,
        source_paths: list[str | Path],
        output_path: str | Path,
    ) -> PDFMergeResult:
        """Merge PDFs in input order and atomically publish verified output."""

        if not isinstance(source_paths, list):
            raise PDFMergeError("PDF inputs must be supplied as a list.")

        if not 2 <= len(source_paths) <= self.max_files:
            raise PDFMergeError(
                f"Select between 2 and {self.max_files} PDF files."
            )

        try:
            sources = [Path(item).resolve(strict=True) for item in source_paths]
            destination = Path(output_path).resolve()
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise PDFMergeError("Invalid PDF input or output path.") from exc

        if len(set(sources)) != len(sources):
            raise PDFMergeError("The same PDF cannot be selected more than once.")

        if any(source == destination for source in sources):
            raise PDFMergeError("Input and output paths must differ.")

        if not destination.parent.is_dir():
            raise PDFMergeError("Output directory does not exist.")

        if destination.exists() or destination.is_symlink():
            raise PDFMergeError("Output file already exists.")

        total_input_bytes = 0

        for source in sources:
            if not source.is_file():
                raise PDFMergeError("Every input must be a regular PDF file.")
            if source.suffix.lower() != ".pdf":
                raise PDFMergeError("Every input file must use the PDF extension.")

            size = source.stat().st_size
            if size <= 0:
                raise PDFMergeError("Empty PDF files are not accepted.")

            total_input_bytes += size

        if total_input_bytes > self.max_total_input_bytes:
            raise PDFMergeError("Combined PDF input size exceeds the limit.")

        writer = PdfWriter()
        handles = []
        temporary = destination.with_name(
            f".{destination.stem}.{uuid4().hex}.tmp.pdf"
        )
        total_pages = 0
        published = False

        try:
            for source in sources:
                handle = source.open("rb")
                handles.append(handle)

                if b"%PDF-" not in handle.read(1024):
                    raise PDFMergeError(
                        "An input file does not contain a valid PDF header."
                    )

                handle.seek(0)
                reader = PdfReader(handle, strict=True)

                if reader.is_encrypted:
                    raise PDFMergeError(
                        "Encrypted PDFs are not supported. Remove passwords first."
                    )

                page_count = len(reader.pages)
                if page_count < 1:
                    raise PDFMergeError("PDF contains no pages.")

                total_pages += page_count
                if total_pages > self.max_pages:
                    raise PDFMergeError(
                        f"Merged PDF exceeds the {self.max_pages}-page limit."
                    )

                writer.append(reader)

            if total_pages < 1:
                raise PDFMergeError("No pages are available to merge.")

            with temporary.open("xb") as handle:
                writer.write(handle)
                handle.flush()
                os.fsync(handle.fileno())

            # Verify the generated file before making it visible as final output.
            with temporary.open("rb") as handle:
                if b"%PDF-" not in handle.read(1024):
                    raise PDFMergeError("Merged PDF header verification failed.")

                handle.seek(0)
                verified_reader = PdfReader(handle, strict=True)

                if verified_reader.is_encrypted:
                    raise PDFMergeError("Merged PDF unexpectedly requires a password.")

                verified_pages = len(verified_reader.pages)

                if verified_pages != total_pages:
                    raise PDFMergeError("Merged PDF page-count verification failed.")

            if temporary.stat().st_size <= 0:
                raise PDFMergeError("Merged PDF output is empty.")

            try:
                # Hard-link publication fails rather than replacing an existing file.
                os.link(temporary, destination)
                published = True
            except FileExistsError as exc:
                raise PDFMergeError("Output file already exists.") from exc

            return PDFMergeResult(
                output_path=destination,
                output_size_bytes=destination.stat().st_size,
                page_count=total_pages,
                file_count=len(sources),
            )

        except PDFMergeError:
            raise
        except Exception as exc:
            raise PDFMergeError(
                "A PDF is malformed, unsupported, or could not be merged safely."
            ) from exc
        finally:
            for handle in handles:
                handle.close()

            temporary.unlink(missing_ok=True)

            # Do not leave a partial final file if publication did not complete.
            if published and (
                not destination.is_file() or destination.stat().st_size <= 0
            ):
                destination.unlink(missing_ok=True)