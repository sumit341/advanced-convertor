"""Secure PPTX package validation."""

import zipfile
from pathlib import Path, PurePosixPath

MAX_PPTX_INPUT_BYTES = 25 * 1024 * 1024
MAX_PPTX_MEMBERS = 2000
MAX_PPTX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_PPTX_COMPRESSION_RATIO = 200

REQUIRED_PPTX_MEMBERS = {
    "[Content_Types].xml",
    "ppt/presentation.xml",
}


class PPTXConversionError(RuntimeError):
    """Raised when a PPTX package is invalid or unsafe."""


def validate_pptx_file(source: Path) -> None:
    """Validate PPTX ZIP structure and enforce resource limits."""

    source = Path(source)

    if not source.is_file():
        raise PPTXConversionError("PPTX source file does not exist.")

    try:
        size = source.stat().st_size
    except OSError as exc:
        raise PPTXConversionError("Could not inspect PPTX source file.") from exc

    if size <= 0:
        raise PPTXConversionError("Empty PPTX files are not accepted.")

    if size > MAX_PPTX_INPUT_BYTES:
        raise PPTXConversionError("PPTX file exceeds the 25 MiB processing limit.")

    try:
        with zipfile.ZipFile(source, "r") as archive:
            members = archive.infolist()

            if len(members) > MAX_PPTX_MEMBERS:
                raise PPTXConversionError(
                    "PPTX archive contains too many package members."
                )

            names: set[str] = set()
            total_uncompressed = 0

            for member in members:
                name = member.filename
                normalized = name.replace("\\", "/")
                path = PurePosixPath(normalized)

                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or normalized.startswith("/")
                    or (len(normalized) >= 2 and normalized[1] == ":")
                    or "\x00" in name
                ):
                    raise PPTXConversionError(
                        "PPTX archive contains an unsafe package path."
                    )

                if member.flag_bits & 0x1:
                    raise PPTXConversionError(
                        "Encrypted PPTX package members are not supported."
                    )

                if name in names:
                    raise PPTXConversionError(
                        "PPTX archive contains duplicate package members."
                    )

                names.add(name)

                if member.file_size < 0 or member.compress_size < 0:
                    raise PPTXConversionError(
                        "PPTX archive contains invalid package metadata."
                    )

                total_uncompressed += member.file_size

                if total_uncompressed > MAX_PPTX_UNCOMPRESSED_BYTES:
                    raise PPTXConversionError(
                        "PPTX archive exceeds the 100 MiB uncompressed size limit."
                    )

                if member.file_size > 0:
                    if member.compress_size == 0:
                        raise PPTXConversionError(
                            "PPTX archive has an invalid compression entry."
                        )

                    ratio = member.file_size / member.compress_size

                    if ratio > MAX_PPTX_COMPRESSION_RATIO:
                        raise PPTXConversionError(
                            "PPTX archive exceeds the compression ratio limit."
                        )

            if not REQUIRED_PPTX_MEMBERS.issubset(names):
                raise PPTXConversionError(
                    "File is not a valid Office Open XML PPTX presentation."
                )

            corrupt_member = archive.testzip()

            if corrupt_member is not None:
                raise PPTXConversionError(
                    "PPTX archive contains a corrupted package member."
                )

    except PPTXConversionError:
        raise
    except (
        OSError,
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        RuntimeError,
        ValueError,
    ) as exc:
        raise PPTXConversionError(
            "PPTX file is malformed or cannot be read."
        ) from exc
