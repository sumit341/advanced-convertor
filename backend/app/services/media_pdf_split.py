"""Secure local PDF splitting and page extraction using pypdf."""

import os
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from pypdf import PdfReader, PdfWriter

MAX_SPLIT_PAGES = 500
MAX_SPLIT_RANGES = 100
MAX_TOTAL_INPUT_BYTES = 100 * 1024 * 1024
PDF_MEDIA_TYPE = "application/pdf"
ZIP_MEDIA_TYPE = "application/zip"


class PDFSplitError(RuntimeError):
    """Raised when a PDF cannot be safely split."""


@dataclass(frozen=True)
class PDFSplitResult:
    """Details about a verified PDF output."""

    output_path: Path
    output_size_bytes: int
    page_count: int
    media_type: str = PDF_MEDIA_TYPE


@dataclass(frozen=True)
class PDFRangeSplitResult:
    """Details about a collection of split PDF files."""

    output_paths: tuple[Path, ...]
    page_counts: tuple[int, ...]
    file_count: int


class PDFSplitAdapter:
    """Extract pages and split PDFs without overwriting existing files."""

    def __init__(
        self,
        max_pages: int = MAX_SPLIT_PAGES,
        max_input_bytes: int = MAX_TOTAL_INPUT_BYTES,
        max_ranges: int = MAX_SPLIT_RANGES,
    ) -> None:
        if not isinstance(max_pages, int) or max_pages < 1:
            raise ValueError("max_pages must be a positive integer.")
        if not isinstance(max_input_bytes, int) or max_input_bytes < 1:
            raise ValueError("max_input_bytes must be positive.")
        if not isinstance(max_ranges, int) or max_ranges < 1:
            raise ValueError("max_ranges must be positive.")

        self.max_pages = max_pages
        self.max_input_bytes = max_input_bytes
        self.max_ranges = max_ranges

    def _load_reader(self, source_path: str | Path):
        """Validate and open a local PDF for processing."""

        try:
            source = Path(source_path).resolve(strict=True)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise PDFSplitError("Invalid PDF input path.") from exc

        if not source.is_file():
            raise PDFSplitError("Input must be a regular PDF file.")

        if source.suffix.lower() != ".pdf":
            raise PDFSplitError("Input file must use the PDF extension.")

        size = source.stat().st_size

        if size <= 0:
            raise PDFSplitError("Empty PDF files are not accepted.")

        if size > self.max_input_bytes:
            raise PDFSplitError("PDF input exceeds the upload size limit.")

        handle = source.open("rb")

        try:
            if b"%PDF-" not in handle.read(1024):
                raise PDFSplitError("File content does not contain a valid PDF header.")

            handle.seek(0)
            reader = PdfReader(handle, strict=True)

            if reader.is_encrypted:
                raise PDFSplitError(
                    "Encrypted PDFs are not supported. Remove the password first."
                )

            page_count = len(reader.pages)

            if page_count < 1:
                raise PDFSplitError("PDF contains no pages.")

            if page_count > self.max_pages:
                raise PDFSplitError(
                    f"PDF exceeds the {self.max_pages}-page processing limit."
                )

            return source, handle, reader, page_count

        except PDFSplitError:
            handle.close()
            raise
        except Exception as exc:
            handle.close()
            raise PDFSplitError(
                "PDF is malformed, unsupported, or could not be read safely."
            ) from exc

    @staticmethod
    def _validate_destination(
        output_path: str | Path,
        expected_suffix: str,
    ) -> Path:
        try:
            raw_destination = Path(output_path)

            if raw_destination.is_symlink():
                raise PDFSplitError("Output file already exists.")

            destination = raw_destination.resolve()
        except PDFSplitError:
            raise
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise PDFSplitError("Invalid output path.") from exc

        if destination.suffix.lower() != expected_suffix:
            raise PDFSplitError(
                f"Output file must use the {expected_suffix} extension."
            )

        if not destination.parent.is_dir():
            raise PDFSplitError("Output directory does not exist.")

        if destination.exists() or destination.is_symlink():
            raise PDFSplitError("Output file already exists.")

        return destination

    @staticmethod
    def _publish_no_overwrite(
        temporary: Path,
        destination: Path,
    ) -> None:
        """Publish a complete file using an atomic no-overwrite hard link."""

        try:
            os.link(temporary, destination)
        except FileExistsError as exc:
            raise PDFSplitError("Output file already exists.") from exc
        except OSError as exc:
            raise PDFSplitError("Could not safely publish the output file.") from exc

    @staticmethod
    def _write_verified_pdf(
        writer: PdfWriter,
        destination: Path,
        expected_pages: int,
    ) -> int:
        """Write, verify and publish one PDF without replacing existing files."""

        temporary = destination.with_name(f".{destination.stem}.{uuid4().hex}.tmp.pdf")

        try:
            with temporary.open("xb") as handle:
                writer.write(handle)
                handle.flush()
                os.fsync(handle.fileno())

            if temporary.stat().st_size <= 0:
                raise PDFSplitError("Generated PDF output is empty.")

            with temporary.open("rb") as handle:
                if b"%PDF-" not in handle.read(1024):
                    raise PDFSplitError("Generated PDF header is invalid.")

                handle.seek(0)
                verified = PdfReader(handle, strict=True)

                if verified.is_encrypted:
                    raise PDFSplitError(
                        "Generated PDF unexpectedly requires a password."
                    )

                if len(verified.pages) != expected_pages:
                    raise PDFSplitError("Generated PDF page-count verification failed.")

            PDFSplitAdapter._publish_no_overwrite(temporary, destination)

            return destination.stat().st_size

        except PDFSplitError:
            raise
        except Exception as exc:
            raise PDFSplitError(
                "Could not safely generate or verify the PDF output."
            ) from exc
        finally:
            temporary.unlink(missing_ok=True)

    def extract_pages(
        self,
        source_path: str | Path,
        page_numbers: list[int],
        output_path: str | Path,
    ) -> PDFSplitResult:
        """Extract selected 1-based page numbers in the requested order."""

        if not isinstance(page_numbers, list) or not page_numbers:
            raise PDFSplitError("Select at least one page to extract.")

        if len(page_numbers) > self.max_pages:
            raise PDFSplitError("Selected page count exceeds the processing limit.")

        if any(
            not isinstance(number, int) or isinstance(number, bool)
            for number in page_numbers
        ):
            raise PDFSplitError("Page numbers must be integers.")

        if len(set(page_numbers)) != len(page_numbers):
            raise PDFSplitError("Duplicate page numbers are not allowed.")

        destination = self._validate_destination(output_path, ".pdf")
        source, handle, reader, total_pages = self._load_reader(source_path)

        try:
            if source == destination:
                raise PDFSplitError("Input and output paths must differ.")

            if any(number < 1 or number > total_pages for number in page_numbers):
                raise PDFSplitError(
                    f"Page numbers must be between 1 and {total_pages}."
                )

            writer = PdfWriter()

            for number in page_numbers:
                writer.add_page(reader.pages[number - 1])

            size = self._write_verified_pdf(
                writer,
                destination,
                len(page_numbers),
            )

            return PDFSplitResult(
                output_path=destination,
                output_size_bytes=size,
                page_count=len(page_numbers),
            )

        finally:
            handle.close()

    def split_ranges(
        self,
        source_path: str | Path,
        page_ranges: list[tuple[int, int]],
        output_directory: str | Path,
    ) -> PDFRangeSplitResult:
        """Create one PDF per inclusive, non-overlapping 1-based page range."""

        if not isinstance(page_ranges, list) or not page_ranges:
            raise PDFSplitError("Provide at least one page range.")

        if len(page_ranges) > self.max_ranges:
            raise PDFSplitError(f"At most {self.max_ranges} page ranges are allowed.")

        try:
            directory = Path(output_directory).resolve(strict=True)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise PDFSplitError("Invalid output directory.") from exc

        if not directory.is_dir():
            raise PDFSplitError("Output path must be a directory.")

        source, handle, reader, total_pages = self._load_reader(source_path)
        published: list[Path] = []
        results: list[Path] = []
        counts: list[int] = []

        try:
            validated_ranges: list[tuple[int, int]] = []
            occupied: set[int] = set()

            for item in page_ranges:
                if (
                    not isinstance(item, tuple)
                    or len(item) != 2
                    or any(
                        not isinstance(value, int) or isinstance(value, bool)
                        for value in item
                    )
                ):
                    raise PDFSplitError(
                        "Each page range must contain two integer values."
                    )

                start, end = item

                if start < 1 or end < start or end > total_pages:
                    raise PDFSplitError(
                        f"Page ranges must be within 1 and {total_pages}."
                    )

                selected = set(range(start, end + 1))

                if occupied.intersection(selected):
                    raise PDFSplitError("Page ranges must not overlap.")

                occupied.update(selected)
                validated_ranges.append((start, end))

            destinations = [
                directory / f"split-{index:03d}.pdf"
                for index in range(1, len(validated_ranges) + 1)
            ]

            for destination in destinations:
                if destination.exists() or destination.is_symlink():
                    raise PDFSplitError("One or more split output files already exist.")

            for (start, end), destination in zip(
                validated_ranges, destinations, strict=True
            ):
                writer = PdfWriter()

                for number in range(start, end + 1):
                    writer.add_page(reader.pages[number - 1])

                self._write_verified_pdf(
                    writer,
                    destination,
                    end - start + 1,
                )

                published.append(destination)
                results.append(destination)
                counts.append(end - start + 1)

            return PDFRangeSplitResult(
                output_paths=tuple(results),
                page_counts=tuple(counts),
                file_count=len(results),
            )

        except Exception:
            for path in published:
                path.unlink(missing_ok=True)
            raise
        finally:
            handle.close()

    def split_every_page_to_zip(
        self,
        source_path: str | Path,
        output_path: str | Path,
    ) -> PDFSplitResult:
        """Create a verified ZIP containing one PDF for every input page."""

        destination = self._validate_destination(output_path, ".zip")
        source, handle, reader, total_pages = self._load_reader(source_path)

        temporary = destination.with_name(f".{destination.stem}.{uuid4().hex}.tmp.zip")

        try:
            if source == destination:
                raise PDFSplitError("Input and output paths must differ.")

            with zipfile.ZipFile(
                temporary,
                mode="x",
                compression=zipfile.ZIP_DEFLATED,
                compresslevel=6,
            ) as archive:
                for number in range(1, total_pages + 1):
                    writer = PdfWriter()
                    writer.add_page(reader.pages[number - 1])

                    buffer = BytesIO()
                    writer.write(buffer)

                    archive.writestr(
                        f"page-{number:03d}.pdf",
                        buffer.getvalue(),
                    )

            if temporary.stat().st_size <= 0:
                raise PDFSplitError("Generated ZIP output is empty.")

            with zipfile.ZipFile(temporary, "r") as archive:
                if archive.testzip() is not None:
                    raise PDFSplitError("ZIP integrity verification failed.")

                names = archive.namelist()
                expected_names = [
                    f"page-{number:03d}.pdf" for number in range(1, total_pages + 1)
                ]

                if names != expected_names:
                    raise PDFSplitError("ZIP file-list verification failed.")

                for name in names:
                    extracted = PdfReader(
                        BytesIO(archive.read(name)),
                        strict=True,
                    )

                    if len(extracted.pages) != 1:
                        raise PDFSplitError(
                            "A split PDF in the ZIP has an invalid page count."
                        )

            size = temporary.stat().st_size
            self._publish_no_overwrite(temporary, destination)

            return PDFSplitResult(
                output_path=destination,
                output_size_bytes=size,
                page_count=total_pages,
                media_type=ZIP_MEDIA_TYPE,
            )

        except PDFSplitError:
            raise
        except Exception as exc:
            raise PDFSplitError(
                "Could not safely create or verify the split PDF archive."
            ) from exc
        finally:
            handle.close()
            temporary.unlink(missing_ok=True)
