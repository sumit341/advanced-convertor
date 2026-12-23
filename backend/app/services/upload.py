"""Streamed upload handling and database registration."""

import hashlib
import re
from pathlib import Path, PurePosixPath
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ConversionJob, FileAsset
from app.services.conversion_registry import registry
from app.services.media_docx import DOCXConversionError, validate_docx_file
from app.services.media_excel import ExcelConversionAdapter, ExcelConversionError
from app.services.media_pptx import PPTXConversionError, validate_pptx_file
from app.services.storage import StorageService


class UploadValidationError(ValueError):
    """Raised when uploaded file metadata or content is invalid."""


class UploadTooLargeError(ValueError):
    """Raised when an upload exceeds the configured size limit."""


class UploadService:
    """Save uploaded files and register supported conversion jobs."""

    def __init__(self, storage: StorageService | None = None) -> None:
        self.storage = storage or StorageService()

    @staticmethod
    def _validate_conversion(
        source_format: str,
        target_format: str,
    ) -> str:
        """Validate both formats and require an implemented conversion route."""

        if not isinstance(target_format, str):
            raise UploadValidationError("Invalid target format.")

        try:
            normalized_target = registry.normalize_format(target_format)
        except ValueError as exc:
            raise UploadValidationError("Invalid target format.") from exc

        if registry.get_format(source_format) is None:
            raise UploadValidationError(
                f"Unsupported source format: {source_format}."
            )

        if registry.get_format(normalized_target) is None:
            raise UploadValidationError(
                f"Unsupported target format: {normalized_target}."
            )

        if not registry.can_convert(source_format, normalized_target):
            raise UploadValidationError(
                f"Conversion from {source_format} to "
                f"{normalized_target} is not currently supported."
            )

        return normalized_target

    @staticmethod
    def _prepare_filename(filename: str | None) -> tuple[str, str]:
        """Extract a safe display filename and its extension."""

        if not filename or not isinstance(filename, str):
            raise UploadValidationError("A filename is required.")

        basename = PurePosixPath(filename.replace("\\", "/")).name
        basename = "".join(
            char for char in basename if char.isprintable() and ord(char) >= 32
        )
        basename = basename.strip(" .")

        if not basename or basename in {".", ".."}:
            raise UploadValidationError("Invalid filename.")

        extension = Path(basename).suffix.lstrip(".").lower()

        if not re.fullmatch(r"[a-z0-9]{1,16}", extension):
            raise UploadValidationError("File must have a valid extension.")

        if len(basename) > 255:
            suffix = Path(basename).suffix
            stem = basename[: -len(suffix)]
            basename = stem[: 255 - len(suffix)] + suffix

        return basename, extension

    async def save_upload(
        self,
        upload: UploadFile,
        target_format: str,
        db: Session,
    ) -> tuple[ConversionJob, FileAsset]:
        """Stream an upload and register a supported conversion job."""

        safe_filename, source_format = self._prepare_filename(upload.filename)

        # Reject unsupported formats and routes before creating storage paths.
        normalized_target = self._validate_conversion(
            source_format,
            target_format,
        )

        # Fail early if storage cannot preserve the configured reserve.
        self.storage.ensure_available()

        job_id = str(uuid4())
        asset_id = str(uuid4())

        storage_key = self.storage.build_storage_key(
            job_id,
            asset_id,
            source_format,
        )

        job_directory = self.storage.create_job_directory(job_id)
        destination = self.storage.resolve_storage_key(storage_key)

        if destination.parent != job_directory:
            raise UploadValidationError("Invalid destination directory.")

        total_bytes = 0
        digest = hashlib.sha256()

        try:
            header = await upload.read(1024)
            total_bytes = len(header)

            if total_bytes > settings.max_upload_size_bytes:
                raise UploadTooLargeError("Maximum upload size exceeded.")

            if source_format == "wav" and (
                len(header) < 12
                or header[:4] != b"RIFF"
                or header[8:12] != b"WAVE"
            ):
                raise UploadValidationError(
                    "File content is not a valid RIFF/WAVE file."
                )

            if source_format == "pdf" and b"%PDF-" not in header:
                raise UploadValidationError(
                    "File content does not contain a valid PDF header."
                )

            digest.update(header)

            with destination.open("xb") as output:
                self.storage.ensure_available(len(header))
                output.write(header)

                while True:
                    chunk = await upload.read(settings.upload_chunk_size_bytes)

                    if not chunk:
                        break

                    total_bytes += len(chunk)

                    if total_bytes > settings.max_upload_size_bytes:
                        raise UploadTooLargeError("Maximum upload size exceeded.")

                    digest.update(chunk)
                    self.storage.ensure_available(len(chunk))
                    output.write(chunk)

            if total_bytes == 0:
                raise UploadValidationError("Empty files are not accepted.")

            if source_format == "docx":
                try:
                    validate_docx_file(destination)
                except DOCXConversionError as exc:
                    raise UploadValidationError(str(exc)) from exc

            elif source_format == "pptx":
                try:
                    validate_pptx_file(destination)
                except PPTXConversionError as exc:
                    raise UploadValidationError(str(exc)) from exc

            elif source_format == "xlsx":
                try:
                    ExcelConversionAdapter().validate_xlsx(destination)
                except ExcelConversionError as exc:
                    raise UploadValidationError(str(exc)) from exc

            elif source_format == "csv":
                try:
                    with destination.open(
                        "r",
                        encoding="utf-8-sig",
                        newline="",
                    ) as stream:
                        while stream.read(64 * 1024):
                            pass
                except UnicodeDecodeError as exc:
                    raise UploadValidationError(
                        "CSV file must use UTF-8 or UTF-8 BOM encoding."
                    ) from exc

            media_type = upload.content_type

            if media_type is not None:
                media_type = media_type[:127]

            job = ConversionJob(
                id=job_id,
                status="queued",
                source_format=source_format,
                target_format=normalized_target,
                input_size_bytes=total_bytes,
            )

            asset = FileAsset(
                id=asset_id,
                job_id=job_id,
                role="source",
                storage_key=storage_key,
                original_filename=safe_filename,
                extension=source_format,
                media_type=media_type,
                size_bytes=total_bytes,
                sha256=digest.hexdigest(),
            )

            db.add(job)
            db.add(asset)
            db.commit()

            return job, asset

        except Exception:
            db.rollback()

            if destination.exists():
                destination.unlink()

            try:
                job_directory.rmdir()
            except OSError:
                pass

            raise


