"""Secure local PDF text extraction using pypdf."""

import os
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from pypdf import PdfReader

MAX_PDF_PAGES = 500
PDF_MEDIA_TYPE = "text/plain; charset=utf-8"


class PDFConversionError(RuntimeError):
    """Raised when a PDF cannot be safely converted to text."""


@dataclass(frozen=True)
class PDFConversionResult:
    output_path: Path
    output_size_bytes: int
    media_type: str = PDF_MEDIA_TYPE


class PDFTextAdapter:
    """Extract embedded text from PDFs. OCR is intentionally not supported."""

    def __init__(self, max_pages: int = MAX_PDF_PAGES) -> None:
        if not isinstance(max_pages, int) or max_pages < 1:
            raise ValueError("max_pages must be a positive integer.")
        self.max_pages = max_pages

    def convert_pdf_to_txt(
        self,
        source_path: str | Path,
        output_path: str | Path,
    ) -> PDFConversionResult:
        source = Path(source_path)
        destination = Path(output_path)

        try:
            source = source.resolve(strict=True)
            destination = destination.resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise PDFConversionError("Invalid PDF input or output path.") from exc

        if not source.is_file():
            raise PDFConversionError("Input must be a regular PDF file.")
        if source.suffix.lower() != ".pdf":
            raise PDFConversionError("Input file must use the PDF extension.")
        if destination.suffix.lower() != ".txt":
            raise PDFConversionError("Output file must use the TXT extension.")
        if source == destination:
            raise PDFConversionError("Input and output paths must differ.")
        if not destination.parent.is_dir():
            raise PDFConversionError("Output directory does not exist.")
        if destination.exists():
            raise PDFConversionError("Output file already exists.")
        if source.stat().st_size == 0:
            raise PDFConversionError("PDF input is empty.")

        try:
            with source.open("rb") as handle:
                if b"%PDF-" not in handle.read(1024):
                    raise PDFConversionError(
                        "File content does not contain a valid PDF header."
                    )

            reader = PdfReader(str(source), strict=True)

            if reader.is_encrypted:
                raise PDFConversionError(
                    "Encrypted PDFs are not supported. Remove the password first."
                )

            page_count = len(reader.pages)
            if page_count < 1:
                raise PDFConversionError("PDF contains no pages.")
            if page_count > self.max_pages:
                raise PDFConversionError(
                    f"PDF exceeds the {self.max_pages}-page processing limit."
                )

            extracted_pages = []
            for page_number, page in enumerate(reader.pages, start=1):
                text = page.extract_text()
                text = text.strip() if isinstance(text, str) else ""
                if text:
                    extracted_pages.append(
                        f"--- Page {page_number} ---\n\n{text}"
                    )

            if not extracted_pages:
                raise PDFConversionError(
                    "PDF contains no extractable text; scanned PDFs require OCR, "
                    "which is not supported yet."
                )

            output_bytes = ("\n\n".join(extracted_pages) + "\n").encode("utf-8")
            if not output_bytes.strip():
                raise PDFConversionError("Text extraction produced empty output.")

        except PDFConversionError:
            raise
        except Exception as exc:
            raise PDFConversionError(
                "PDF is malformed, unsupported, or could not be read safely."
            ) from exc

        temporary = destination.with_name(
            f".{destination.stem}.{uuid4().hex}.tmp.txt"
        )

        try:
            with temporary.open("xb") as handle:
                handle.write(output_bytes)
                handle.flush()
                os.fsync(handle.fileno())

            # Verify exact UTF-8 output before atomic, no-overwrite publication.
            verified = temporary.read_bytes()
            verified.decode("utf-8")
            if verified != output_bytes or not verified.strip():
                raise PDFConversionError("TXT output verification failed.")

            try:
                os.link(temporary, destination)
            except FileExistsError as exc:
                raise PDFConversionError(
                    "Output file already exists."
                ) from exc

            temporary.unlink()
            return PDFConversionResult(
                output_path=destination,
                output_size_bytes=destination.stat().st_size,
            )

        except PDFConversionError:
            raise
        except OSError as exc:
            raise PDFConversionError(
                "Could not safely publish the TXT output."
            ) from exc
        finally:
            temporary.unlink(missing_ok=True)


class PDFDocxAdapter:
    """Create an editable DOCX from extractable PDF text.

    This is a text-first conversion: it does not promise to reproduce the
    original PDF layout, images, or complex tables. OCR is not performed.
    """

    def __init__(self, max_pages: int = MAX_PDF_PAGES) -> None:
        self.max_pages = max_pages

    def convert_pdf_to_docx(
        self,
        source_path: Path,
        output_path: Path,
    ) -> PDFConversionResult:
        import os
        from uuid import uuid4

        from docx import Document

        from app.services.media_docx import (
            DOCX_MEDIA_TYPE,
            DOCXConversionError,
            validate_docx_file,
        )

        source_path = Path(source_path)
        output_path = Path(output_path)

        if not source_path.exists() or not source_path.is_file():
            raise PDFConversionError(
                "The source PDF does not exist or is not a regular file."
            )
        if source_path.suffix.lower() != ".pdf":
            raise PDFConversionError("The source file must have a .pdf extension.")
        if output_path.suffix.lower() != ".docx":
            raise PDFConversionError("The output file must have a .docx extension.")
        if source_path.resolve() == output_path.resolve():
            raise PDFConversionError("Source and destination paths must be different.")
        if not output_path.parent.is_dir():
            raise PDFConversionError("The output directory does not exist.")
        if output_path.exists():
            raise PDFConversionError(
                "The output file already exists; overwriting is not allowed."
            )

        try:
            if source_path.stat().st_size <= 0:
                raise PDFConversionError("The source PDF is empty.")
            with source_path.open("rb") as handle:
                if b"%PDF-" not in handle.read(1024):
                    raise PDFConversionError(
                        "The source file does not have a valid PDF header."
                    )

            reader = PdfReader(str(source_path), strict=True)
            if reader.is_encrypted:
                try:
                    unlocked = reader.decrypt("")
                except Exception as exc:
                    raise PDFConversionError(
                        "Encrypted PDFs are not supported."
                    ) from exc
                if not unlocked:
                    raise PDFConversionError("Encrypted PDFs are not supported.")

            page_count = len(reader.pages)
            if page_count < 1:
                raise PDFConversionError("The PDF contains no pages.")
            if page_count > self.max_pages:
                raise PDFConversionError(
                    f"The PDF exceeds the {self.max_pages}-page conversion limit."
                )

            extracted_pages = []
            total_characters = 0
            for page_number, page in enumerate(reader.pages, start=1):
                try:
                    page_text = page.extract_text() or ""
                except Exception as exc:
                    raise PDFConversionError(
                        f"Text extraction failed on PDF page {page_number}."
                    ) from exc
                total_characters += len(page_text)
                if total_characters > 20_000_000:
                    raise PDFConversionError(
                        "The extracted PDF text exceeds the conversion limit."
                    )
                extracted_pages.append(page_text)

            if not any(text.strip() for text in extracted_pages):
                raise PDFConversionError(
                    "This PDF contains no extractable text. Scanned PDFs require OCR, "
                    "which is not supported by this conversion."
                )

            document = Document()
            for page_index, page_text in enumerate(extracted_pages):
                if page_index:
                    document.add_page_break()

                for line in page_text.splitlines():
                    cleaned = line.strip()
                    if cleaned:
                        document.add_paragraph(cleaned)

            if not any(paragraph.text.strip() for paragraph in document.paragraphs):
                raise PDFConversionError(
                    "No editable text could be created from this PDF."
                )

            temporary_path = output_path.with_name(
                f".{output_path.stem}.{uuid4().hex}.tmp.docx"
            )
            descriptor = None
            try:
                descriptor = os.open(
                    temporary_path,
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    0o600,
                )
                os.close(descriptor)
                descriptor = None

                document.save(str(temporary_path))

                with temporary_path.open("rb+") as handle:
                    handle.flush()
                    os.fsync(handle.fileno())

                try:
                    validate_docx_file(temporary_path)
                except DOCXConversionError as exc:
                    raise PDFConversionError(
                        "The generated DOCX failed package validation."
                    ) from exc

                verified = Document(str(temporary_path))
                generated_text = "\n".join(p.text for p in verified.paragraphs)
                if not generated_text.strip():
                    raise PDFConversionError(
                        "The generated DOCX contains no editable text."
                    )

                output_size = temporary_path.stat().st_size
                if output_size <= 0:
                    raise PDFConversionError("The generated DOCX is empty.")

                try:
                    os.link(temporary_path, output_path)
                except FileExistsError as exc:
                    raise PDFConversionError(
                        "The output file already exists; overwriting is not allowed."
                    ) from exc

                return PDFConversionResult(
                    output_path=output_path,
                    output_size_bytes=output_size,
                    media_type=DOCX_MEDIA_TYPE,
                )
            finally:
                if descriptor is not None:
                    os.close(descriptor)
                temporary_path.unlink(missing_ok=True)

        except PDFConversionError:
            raise
        except Exception as exc:
            raise PDFConversionError(f"PDF to DOCX conversion failed: {exc}") from exc
