"""Secure LibreOffice-backed document conversion adapter."""

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

from app.services.media_docx import DOCXConversionError, validate_docx_file
from app.services.media_pptx import PPTXConversionError, validate_pptx_file


class LibreOfficeConversionError(RuntimeError):
    """Raised when LibreOffice conversion or output validation fails."""


@dataclass(frozen=True)
class LibreOfficeConversionResult:
    """Details about a successfully verified document conversion."""

    output_path: Path
    output_size_bytes: int
    media_type: str


def resolve_libreoffice_executable() -> str | None:
    """Find LibreOffice on PATH or in standard Windows installation paths."""

    for executable in ("soffice.com", "soffice"):
        found = shutil.which(executable)
        if found:
            return found

    candidates = []

    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        root = os.environ.get(variable)
        if root:
            candidates.append(
                Path(root) / "LibreOffice" / "program" / "soffice.com"
            )
            candidates.append(
                Path(root) / "LibreOffice" / "program" / "soffice.exe"
            )

    candidates.extend(
        [
            Path("C:/Program Files/LibreOffice/program/soffice.com"),
            Path("C:/Program Files/LibreOffice/program/soffice.exe"),
            Path("C:/Program Files (x86)/LibreOffice/program/soffice.com"),
            Path("C:/Program Files (x86)/LibreOffice/program/soffice.exe"),
        ]
    )

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)

    return None


class LibreOfficeDocumentAdapter:
    """Convert validated DOCX documents into verified PDF files."""

    def __init__(
        self,
        executable: str | None = None,
        timeout_seconds: int = 120,
    ) -> None:
        self.executable = executable or resolve_libreoffice_executable()
        self.timeout_seconds = timeout_seconds

        if not self.executable:
            raise LibreOfficeConversionError(
                "LibreOffice is not installed or could not be located."
            )

        if not 1 <= self.timeout_seconds <= 600:
            raise ValueError("Timeout must be between 1 and 600 seconds.")

    def convert_docx_to_pdf(
        self,
        input_path: str | Path,
        output_path: str | Path,
    ) -> LibreOfficeConversionResult:
        """Convert a DOCX file to PDF without overwriting existing data."""

        try:
            source = Path(input_path).resolve(strict=True)
            destination = Path(output_path).resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise LibreOfficeConversionError(
                "Invalid input or output path."
            ) from exc

        if not source.is_file():
            raise LibreOfficeConversionError("Input must be a regular file.")

        if source.suffix.lower() != ".docx":
            raise LibreOfficeConversionError(
                "Input file must have a DOCX extension."
            )

        if destination.suffix.lower() != ".pdf":
            raise LibreOfficeConversionError(
                "Output file must use the PDF extension."
            )

        if source == destination:
            raise LibreOfficeConversionError(
                "Input and output paths must differ."
            )

        if not destination.parent.is_dir():
            raise LibreOfficeConversionError(
                "Output directory does not exist."
            )

        if destination.exists():
            raise LibreOfficeConversionError(
                "Output file already exists."
            )

        try:
            validate_docx_file(source)
        except DOCXConversionError as exc:
            raise LibreOfficeConversionError(
                "Input DOCX validation failed."
            ) from exc


        try:
            # Keep temporary output on the destination filesystem so
            # publication through os.link remains atomic.
            with tempfile.TemporaryDirectory(
                prefix=".libreoffice-",
                dir=destination.parent,
            ) as temporary_directory:
                temporary_root = Path(temporary_directory)
                profile_directory = temporary_root / "profile"
                output_directory = temporary_root / "output"
                output_directory.mkdir()

                expected_pdf = output_directory / f"{source.stem}.pdf"

                command = [
                    self.executable,
                    f"-env:UserInstallation={profile_directory.as_uri()}",
                    "--headless",
                    "--nologo",
                    "--nodefault",
                    "--nofirststartwizard",
                    "--convert-to",
                    "pdf:writer_pdf_Export",
                    "--outdir",
                    str(output_directory),
                    str(source),
                ]

                try:
                    result = subprocess.run(
                        command,
                        capture_output=True,
                        text=True,
                        timeout=self.timeout_seconds,
                        check=False,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise LibreOfficeConversionError(
                        "LibreOffice conversion timed out."
                    ) from exc
                except OSError as exc:
                    raise LibreOfficeConversionError(
                        "Could not execute LibreOffice."
                    ) from exc

                if result.returncode != 0:
                    stdout = (result.stdout or "")[-2000:]
                    stderr = (result.stderr or "")[-4000:]
                    raise LibreOfficeConversionError(
                        "LibreOffice document conversion failed "
                        f"(exit={result.returncode}). "
                        f"stdout={stdout!r}; stderr={stderr!r}"
                    )

                if not expected_pdf.is_file():
                    raise LibreOfficeConversionError(
                        "LibreOffice did not produce the expected PDF."
                    )

                if expected_pdf.stat().st_size < 8:
                    raise LibreOfficeConversionError(
                        "LibreOffice produced an empty or invalid PDF."
                    )

                with expected_pdf.open("rb") as converted:
                    header = converted.read(1024)

                if b"%PDF-" not in header:
                    raise LibreOfficeConversionError(
                        "Output verification failed: PDF header not found."
                    )

                try:
                    reader = PdfReader(str(expected_pdf), strict=True)
                    if len(reader.pages) < 1:
                        raise LibreOfficeConversionError(
                            "Generated PDF contains no pages."
                        )
                except LibreOfficeConversionError:
                    raise
                except Exception as exc:
                    raise LibreOfficeConversionError(
                        "Generated PDF could not be parsed."
                    ) from exc

                # Recheck before publication. Never replace user data.
                if destination.exists():
                    raise LibreOfficeConversionError(
                        "Output file already exists."
                    )

                try:
                    os.link(expected_pdf, destination)
                except FileExistsError as exc:
                    raise LibreOfficeConversionError(
                        "Output file already exists."
                    ) from exc
                except OSError as exc:
                    raise LibreOfficeConversionError(
                        "Could not publish the converted PDF safely."
                    ) from exc

            return LibreOfficeConversionResult(
                output_path=destination,
                output_size_bytes=destination.stat().st_size,
                media_type="application/pdf",
            )

        except LibreOfficeConversionError:
            raise
        except OSError as exc:
            raise LibreOfficeConversionError(
                "Document conversion could not be completed."
            ) from exc

    def convert_pptx_to_pdf(
        self,
        input_path: str | Path,
        output_path: str | Path,
    ) -> LibreOfficeConversionResult:
        """Convert a validated PPTX presentation into a verified PDF."""

        try:
            source = Path(input_path).resolve(strict=True)
            destination = Path(output_path).resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise LibreOfficeConversionError(
                "Invalid input or output path."
            ) from exc

        if not source.is_file():
            raise LibreOfficeConversionError("Input must be a regular file.")

        if source.suffix.lower() != ".pptx":
            raise LibreOfficeConversionError(
                "Input file must have a PPTX extension."
            )

        if destination.suffix.lower() != ".pdf":
            raise LibreOfficeConversionError(
                "Output file must use the PDF extension."
            )

        if source == destination:
            raise LibreOfficeConversionError(
                "Input and output paths must differ."
            )

        if not destination.parent.is_dir():
            raise LibreOfficeConversionError(
                "Output directory does not exist."
            )

        if destination.exists():
            raise LibreOfficeConversionError(
                "Output file already exists."
            )

        try:
            validate_pptx_file(source)
        except PPTXConversionError as exc:
            raise LibreOfficeConversionError(
                "Input PPTX validation failed."
            ) from exc

        try:
            with tempfile.TemporaryDirectory(
                prefix=".libreoffice-",
                dir=destination.parent,
            ) as temporary_directory:
                temporary_root = Path(temporary_directory)
                profile_directory = temporary_root / "profile"
                output_directory = temporary_root / "output"
                output_directory.mkdir()

                expected_pdf = output_directory / f"{source.stem}.pdf"

                command = [
                    self.executable,
                    f"-env:UserInstallation={profile_directory.as_uri()}",
                    "--headless",
                    "--nologo",
                    "--nodefault",
                    "--nofirststartwizard",
                    "--convert-to",
                    "pdf:impress_pdf_Export",
                    "--outdir",
                    str(output_directory),
                    str(source),
                ]

                try:
                    result = subprocess.run(
                        command,
                        capture_output=True,
                        text=True,
                        timeout=self.timeout_seconds,
                        check=False,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise LibreOfficeConversionError(
                        "LibreOffice conversion timed out."
                    ) from exc
                except OSError as exc:
                    raise LibreOfficeConversionError(
                        "Could not execute LibreOffice."
                    ) from exc

                if result.returncode != 0:
                    stdout = (result.stdout or "")[-2000:]
                    stderr = (result.stderr or "")[-4000:]
                    raise LibreOfficeConversionError(
                        "LibreOffice presentation conversion failed "
                        f"(exit={result.returncode}). "
                        f"stdout={stdout!r}; stderr={stderr!r}"
                    )

                if not expected_pdf.is_file():
                    raise LibreOfficeConversionError(
                        "LibreOffice did not produce the expected PDF."
                    )

                if expected_pdf.stat().st_size < 8:
                    raise LibreOfficeConversionError(
                        "LibreOffice produced an empty or invalid PDF."
                    )

                with expected_pdf.open("rb") as converted:
                    header = converted.read(1024)

                if b"%PDF-" not in header:
                    raise LibreOfficeConversionError(
                        "Output verification failed: PDF header not found."
                    )

                try:
                    reader = PdfReader(str(expected_pdf), strict=True)
                    if len(reader.pages) < 1:
                        raise LibreOfficeConversionError(
                            "Generated PDF contains no pages."
                        )
                except LibreOfficeConversionError:
                    raise
                except Exception as exc:
                    raise LibreOfficeConversionError(
                        "Generated PDF could not be parsed."
                    ) from exc

                if destination.exists():
                    raise LibreOfficeConversionError(
                        "Output file already exists."
                    )

                try:
                    os.link(expected_pdf, destination)
                except FileExistsError as exc:
                    raise LibreOfficeConversionError(
                        "Output file already exists."
                    ) from exc
                except OSError as exc:
                    raise LibreOfficeConversionError(
                        "Could not publish the converted PDF safely."
                    ) from exc

            return LibreOfficeConversionResult(
                output_path=destination,
                output_size_bytes=destination.stat().st_size,
                media_type="application/pdf",
            )

        except LibreOfficeConversionError:
            raise
        except OSError as exc:
            raise LibreOfficeConversionError(
                "Presentation conversion could not be completed."
            ) from exc

