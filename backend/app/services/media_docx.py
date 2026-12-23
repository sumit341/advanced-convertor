"""Secure DOCX-to-TXT conversion using python-docx."""

import os
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from docx import Document
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

MAX_DOCX_INPUT_BYTES = 25 * 1024 * 1024
MAX_TXT_INPUT_BYTES = 10 * 1024 * 1024
MAX_DOCX_MEMBERS = 2000
MAX_DOCX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_DOCX_COMPRESSION_RATIO = 200

DOCX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument."
    "wordprocessingml.document"
)
TXT_MEDIA_TYPE = "text/plain; charset=utf-8"

REQUIRED_DOCX_MEMBERS = {
    "[Content_Types].xml",
    "word/document.xml",
}


class DOCXConversionError(RuntimeError):
    """Raised when a DOCX document cannot be safely converted."""


@dataclass(frozen=True)
class DOCXConversionResult:
    """Describe a successfully generated conversion output."""

    output_path: Path
    output_size_bytes: int
    media_type: str


def validate_docx_file(source: Path) -> None:
    """Validate DOCX ZIP structure and enforce resource limits."""

    source = Path(source)

    if not source.is_file():
        raise DOCXConversionError("DOCX source file does not exist.")

    size = source.stat().st_size

    if size <= 0:
        raise DOCXConversionError("Empty DOCX files are not accepted.")

    if size > MAX_DOCX_INPUT_BYTES:
        raise DOCXConversionError("DOCX file exceeds the processing size limit.")

    try:
        with zipfile.ZipFile(source, "r") as archive:
            members = archive.infolist()

            if len(members) > MAX_DOCX_MEMBERS:
                raise DOCXConversionError(
                    "DOCX archive contains too many package members."
                )

            names = set()
            total_uncompressed = 0

            for member in members:
                name = member.filename
                normalized = name.replace("\\", "/")
                parts = PurePosixPath(normalized).parts

                if (
                    normalized.startswith("/")
                    or ".." in parts
                    or "\x00" in normalized
                ):
                    raise DOCXConversionError(
                        "DOCX archive contains an unsafe package path."
                    )

                if member.flag_bits & 0x1:
                    raise DOCXConversionError(
                        "Encrypted DOCX package members are not supported."
                    )

                if member.file_size < 0 or member.compress_size < 0:
                    raise DOCXConversionError("Invalid DOCX package metadata.")

                total_uncompressed += member.file_size

                if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
                    raise DOCXConversionError(
                        "DOCX archive exceeds the uncompressed size limit."
                    )

                if member.file_size > 0:
                    if member.compress_size == 0:
                        raise DOCXConversionError(
                            "DOCX archive has an invalid compression ratio."
                        )

                    ratio = member.file_size / member.compress_size

                    if ratio > MAX_DOCX_COMPRESSION_RATIO:
                        raise DOCXConversionError(
                            "DOCX archive exceeds the compression ratio limit."
                        )

                names.add(name)

            if not REQUIRED_DOCX_MEMBERS.issubset(names):
                raise DOCXConversionError(
                    "File is not a valid Office Open XML DOCX document."
                )

            bad_member = archive.testzip()

            if bad_member is not None:
                raise DOCXConversionError(
                    "DOCX archive contains a corrupted package member."
                )

    except DOCXConversionError:
        raise
    except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as exc:
        raise DOCXConversionError(
            "DOCX file is malformed or cannot be read."
        ) from exc


class DOCXTextAdapter:
    """Convert genuine DOCX files into readable UTF-8 plain text."""

    @staticmethod
    def _validate_paths(source: Path, destination: Path) -> tuple[Path, Path]:
        source = Path(source)
        destination = Path(destination)

        if source.suffix.lower() != ".docx":
            raise DOCXConversionError("Source file must have a .docx extension.")

        if destination.suffix.lower() != ".txt":
            raise DOCXConversionError("Output file must have a .txt extension.")

        try:
            if source.resolve() == destination.resolve():
                raise DOCXConversionError(
                    "Source and destination must be different files."
                )
        except OSError as exc:
            raise DOCXConversionError("Invalid conversion file path.") from exc

        if not source.is_file():
            raise DOCXConversionError("DOCX source file does not exist.")

        if not destination.parent.is_dir():
            raise DOCXConversionError("Output directory does not exist.")

        if destination.exists():
            raise DOCXConversionError("Output file already exists.")

        return source, destination

    @staticmethod
    def _extract_document_text(document) -> str:
        """Extract paragraphs and tables in document body order."""

        blocks: list[str] = []

        for child in document.element.body.iterchildren():
            if isinstance(child, CT_P):
                paragraph = Paragraph(child, document)
                text = paragraph.text.strip()

                if text:
                    blocks.append(text)

            elif isinstance(child, CT_Tbl):
                table = Table(child, document)
                rows: list[str] = []

                for row in table.rows:
                    cells = [
                        cell.text.replace("\n", " ").strip()
                        for cell in row.cells
                    ]

                    if any(cells):
                        rows.append(" | ".join(cells))

                if rows:
                    blocks.append("\n".join(rows))

        return "\n\n".join(blocks).strip()

    def convert_txt_to_docx(
        self,
        source: Path,
        destination: Path,
    ) -> DOCXConversionResult:
        """Create a verified DOCX document from strict UTF-8 plain text."""

        source = Path(source)
        destination = Path(destination)

        if source.suffix.lower() != ".txt":
            raise DOCXConversionError("Source file must have a .txt extension.")
        if destination.suffix.lower() != ".docx":
            raise DOCXConversionError("Output file must have a .docx extension.")

        try:
            if source.resolve() == destination.resolve():
                raise DOCXConversionError(
                    "Source and destination must be different files."
                )
        except OSError as exc:
            raise DOCXConversionError("Invalid conversion file path.") from exc

        if not source.is_file():
            raise DOCXConversionError("TXT source file does not exist.")
        if not destination.parent.is_dir():
            raise DOCXConversionError("Output directory does not exist.")
        if destination.exists():
            raise DOCXConversionError("Output file already exists.")

        temporary_path: Path | None = None

        try:
            source_size = source.stat().st_size
            if source_size <= 0:
                raise DOCXConversionError("Empty TXT files are not accepted.")
            if source_size > MAX_TXT_INPUT_BYTES:
                raise DOCXConversionError(
                    "TXT file exceeds the processing size limit."
                )

            try:
                raw_text = source.read_bytes().decode("utf-8-sig", errors="strict")
            except UnicodeDecodeError as exc:
                raise DOCXConversionError(
                    "TXT file must contain valid UTF-8 text."
                ) from exc

            normalized_text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
            if not normalized_text.strip():
                raise DOCXConversionError(
                    "TXT file contains no meaningful text."
                )

            descriptor, temporary_name = tempfile.mkstemp(
                prefix=".txt-to-docx-",
                suffix=".tmp.docx",
                dir=destination.parent,
            )
            os.close(descriptor)
            temporary_path = Path(temporary_name)

            document = Document()
            for line in normalized_text.split("\n"):
                document.add_paragraph(line)
            document.save(str(temporary_path))

            validate_docx_file(temporary_path)
            verified_document = Document(str(temporary_path))
            verified_text = "\n".join(
                paragraph.text for paragraph in verified_document.paragraphs
            )

            if verified_text != normalized_text:
                raise DOCXConversionError(
                    "Generated DOCX output failed text verification."
                )

            output_size = temporary_path.stat().st_size
            if output_size <= 0:
                raise DOCXConversionError("Generated DOCX output is empty.")

            # Atomic publication: never replace an existing destination.
            os.link(temporary_path, destination)
            temporary_path.unlink()
            temporary_path = None

            return DOCXConversionResult(
                output_path=destination.resolve(),
                output_size_bytes=output_size,
                media_type=DOCX_MEDIA_TYPE,
            )

        except DOCXConversionError:
            raise
        except FileExistsError as exc:
            raise DOCXConversionError(
                "Output file already exists."
            ) from exc
        except Exception as exc:
            raise DOCXConversionError(
                "TXT-to-DOCX conversion failed."
            ) from exc
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def convert_docx_to_txt(
        self,
        source: Path,
        destination: Path,
    ) -> DOCXConversionResult:
        """Extract text and tables from a DOCX document."""

        source, destination = self._validate_paths(source, destination)
        validate_docx_file(source)

        temporary_path: Path | None = None

        try:
            document = Document(str(source))
            extracted_text = self._extract_document_text(document)

            if not extracted_text:
                raise DOCXConversionError(
                    "DOCX document contains no extractable text."
                )

            descriptor, temporary_name = tempfile.mkstemp(
                prefix=".docx-convert-",
                suffix=".tmp.txt",
                dir=destination.parent,
            )
            temporary_path = Path(temporary_name)

            try:
                with os.fdopen(
                    descriptor, "w", encoding="utf-8", newline="\n"
                ) as output:
                    output.write(extracted_text)
                    output.write("\n")
                    output.flush()
                    os.fsync(output.fileno())
            except Exception:
                temporary_path.unlink(missing_ok=True)
                raise

            verified_text = temporary_path.read_text(encoding="utf-8")

            if verified_text != extracted_text + "\n":
                raise DOCXConversionError(
                    "Generated TXT output failed verification."
                )

            output_size = temporary_path.stat().st_size

            if output_size <= 0:
                raise DOCXConversionError("Generated TXT output is empty.")

            # Hard-link publication fails rather than overwriting an existing file.
            os.link(temporary_path, destination)
            temporary_path.unlink()
            temporary_path = None

            return DOCXConversionResult(
                output_path=destination.resolve(),
                output_size_bytes=output_size,
                media_type=TXT_MEDIA_TYPE,
            )

        except DOCXConversionError:
            raise
        except Exception as exc:
            raise DOCXConversionError(
                "DOCX-to-TXT conversion failed."
            ) from exc
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
