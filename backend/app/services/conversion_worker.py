"""Database-backed conversion worker with renewable ownership leases."""

import hashlib
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.models import ConversionJob, FileAsset
from app.services.conversion_registry import registry
from app.services.media_docx import DOCXConversionError, DOCXTextAdapter
from app.services.media_excel import ExcelConversionAdapter, ExcelConversionError
from app.services.media_ffmpeg import (
    FFmpegAudioAdapter,
    FFmpegConversionError,
)
from app.services.media_image import ImageConversionError, PillowImageAdapter
from app.services.media_libreoffice import (
    LibreOfficeConversionError,
    LibreOfficeDocumentAdapter,
    resolve_libreoffice_executable,
)
from app.services.media_pdf import PDFConversionError, PDFDocxAdapter, PDFTextAdapter
from app.services.storage import StorageService

LEASE_SECONDS = 180
HEARTBEAT_SECONDS = 30


class JobNotAvailableError(RuntimeError):
    """Raised when a job cannot be claimed for processing."""


class JobProcessingError(RuntimeError):
    """Raised when a claimed conversion job fails."""


class _LeaseLostError(RuntimeError):
    """Raised when the worker no longer owns its processing lease."""


class _LeaseHeartbeat:
    """Renew a worker lease using an independent database session."""

    def __init__(
        self,
        *,
        bind,
        job_id: str,
        token: str,
        lease_seconds: int = LEASE_SECONDS,
        interval_seconds: int = HEARTBEAT_SECONDS,
    ) -> None:
        self.job_id = job_id
        self.token = token
        self.lease_seconds = lease_seconds
        self.interval_seconds = interval_seconds
        self.session_factory = sessionmaker(
            bind=bind,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        self.stop_event = threading.Event()
        self.lost_event = threading.Event()
        self.thread = threading.Thread(
            target=self._run,
            name=f"conversion-lease-{job_id[:8]}",
            daemon=True,
        )

    @property
    def lost(self) -> bool:
        return self.lost_event.is_set()

    def start(self) -> None:
        self.thread.start()

    def renew_once(self) -> bool:
        """Extend the lease only while this token still owns an active lease."""

        now = datetime.now(UTC)
        session = self.session_factory()

        try:
            result = session.execute(
                update(ConversionJob)
                .where(
                    ConversionJob.id == self.job_id,
                    ConversionJob.status == "processing",
                    ConversionJob.processing_token == self.token,
                    ConversionJob.processing_lease_expires_at > now,
                )
                .values(
                    processing_lease_expires_at=(
                        now + timedelta(seconds=self.lease_seconds)
                    )
                )
                .execution_options(synchronize_session=False)
            )

            session.commit()
            return result.rowcount == 1

        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _run(self) -> None:
        while not self.stop_event.wait(self.interval_seconds):
            try:
                if not self.renew_once():
                    self.lost_event.set()
                    return
            except Exception:
                # Fail closed: uncertain ownership must never publish output.
                self.lost_event.set()
                return

    def stop(self) -> bool:
        """Stop heartbeat and report whether ownership was retained."""

        self.stop_event.set()

        if self.thread.is_alive():
            self.thread.join(timeout=max(10, self.interval_seconds + 5))

        if self.thread.is_alive():
            self.lost_event.set()

        return not self.lost


class ConversionWorker:
    """Execute supported conversion jobs with token-based ownership."""

    def __init__(
        self,
        storage: StorageService | None = None,
        adapter: FFmpegAudioAdapter | None = None,
        image_adapter: PillowImageAdapter | None = None,
        pdf_adapter: PDFTextAdapter | None = None,
        docx_adapter: DOCXTextAdapter | None = None,
        libreoffice_adapter: LibreOfficeDocumentAdapter | None = None,
        excel_adapter: ExcelConversionAdapter | None = None,
    ) -> None:
        self.storage = storage or StorageService()
        self.adapter = adapter or FFmpegAudioAdapter()
        self.image_adapter = image_adapter or PillowImageAdapter()
        self.pdf_adapter = pdf_adapter or PDFTextAdapter()
        self.docx_adapter = docx_adapter or DOCXTextAdapter()
        self.excel_adapter = excel_adapter or ExcelConversionAdapter()
        self.libreoffice_adapter = libreoffice_adapter
        if (
            self.libreoffice_adapter is None
            and resolve_libreoffice_executable() is not None
        ):
            self.libreoffice_adapter = LibreOfficeDocumentAdapter()

    def process_job(self, job_id: str, db: Session) -> ConversionJob:
        """Claim, convert, verify, and complete one queued WAV-to-MP3 job."""

        now = datetime.now(UTC)
        token = str(uuid4())

        claimed = db.execute(
            update(ConversionJob)
            .where(
                ConversionJob.id == job_id,
                ConversionJob.status == "queued",
            )
            .values(
                status="processing",
                error_code=None,
                processing_started_at=now,
                processing_lease_expires_at=(
                    now + timedelta(seconds=LEASE_SECONDS)
                ),
                processing_token=token,
                attempt_count=ConversionJob.attempt_count + 1,
                completed_at=None,
            )
            .execution_options(synchronize_session=False)
        )

        if claimed.rowcount != 1:
            db.rollback()
            raise JobNotAvailableError(
                "Job does not exist or is not queued."
            )

        db.commit()

        heartbeat = _LeaseHeartbeat(
            bind=db.get_bind(),
            job_id=job_id,
            token=token,
        )
        heartbeat.start()

        output_path: Path | None = None
        committed_successfully = False

        try:
            db.expire_all()
            job = db.get(ConversionJob, job_id)

            if job is None:
                raise JobProcessingError("Claimed job could not be loaded.")

            route = registry.get_route(job.source_format, job.target_format)
            if route is None:
                raise JobProcessingError(
                    "This worker does not support the requested conversion."
                )

            source_asset = db.scalar(
                select(FileAsset).where(
                    FileAsset.job_id == job_id,
                    FileAsset.role == "source",
                )
            )

            if source_asset is None:
                raise JobProcessingError("Source asset was not found.")

            source_path = self.storage.resolve_storage_key(
                source_asset.storage_key
            )

            if not source_path.is_file():
                raise JobProcessingError("Source file is missing.")

            actual_size = source_path.stat().st_size

            if actual_size != source_asset.size_bytes:
                raise JobProcessingError(
                    "Source file size does not match its recorded metadata."
                )

            if not source_asset.sha256:
                raise JobProcessingError(
                    "Source file integrity metadata is missing."
                )

            source_digest = hashlib.sha256()

            with source_path.open("rb") as source_file:
                for chunk in iter(
                    lambda: source_file.read(1024 * 1024),
                    b"",
                ):
                    source_digest.update(chunk)

            if source_digest.hexdigest() != source_asset.sha256:
                raise JobProcessingError(
                    "Source file integrity verification failed."
                )

            if heartbeat.lost:
                raise _LeaseLostError("Worker lease was lost.")

            output_asset_id = str(uuid4())
            output_key = self.storage.build_storage_key(
                job_id,
                output_asset_id,
                job.target_format,
            )
            output_path = self.storage.resolve_storage_key(output_key)

            if not output_path.parent.is_dir():
                raise JobProcessingError(
                    "Job storage directory is missing."
                )

            if route.adapter == "ffmpeg_audio":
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
            elif route.adapter == "pypdf_text":
                result = self.pdf_adapter.convert_pdf_to_txt(
                    source_path,
                    output_path,
                )
                output_media_type = result.media_type
            elif route.adapter == "pypdf_docx":
                result = PDFDocxAdapter().convert_pdf_to_docx(
                    source_path,
                    output_path,
                )
                output_media_type = result.media_type
            elif route.adapter == "python_docx_text":
                result = self.docx_adapter.convert_docx_to_txt(
                    source_path,
                    output_path,
                )
                output_media_type = result.media_type
            elif route.adapter == "python_docx_create":
                result = self.docx_adapter.convert_txt_to_docx(
                    source_path,
                    output_path,
                )
                output_media_type = result.media_type
            elif route.adapter == "libreoffice_docx_pdf":
                if self.libreoffice_adapter is None:
                    raise LibreOfficeConversionError(
                        "LibreOffice is not installed or unavailable."
                    )
                result = self.libreoffice_adapter.convert_docx_to_pdf(
                    source_path,
                    output_path,
                )
                output_media_type = result.media_type
            elif route.adapter == "libreoffice_pptx_pdf":
                if self.libreoffice_adapter is None:
                    raise LibreOfficeConversionError(
                        "LibreOffice is not installed or unavailable."
                    )
                result = self.libreoffice_adapter.convert_pptx_to_pdf(
                    source_path,
                    output_path,
                )
                output_media_type = result.media_type
            elif route.adapter == "csv_xlsx":
                result = self.excel_adapter.convert_csv_to_xlsx(
                    source_path,
                    output_path,
                )
                output_media_type = (
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )
            elif route.adapter == "xlsx_csv":
                result = self.excel_adapter.convert_xlsx_to_csv(
                    source_path,
                    output_path,
                )
                output_media_type = "text/csv; charset=utf-8"
            else:
                raise JobProcessingError("No adapter is registered for this route.")

            digest = hashlib.sha256()

            with output_path.open("rb") as converted_file:
                for chunk in iter(
                    lambda: converted_file.read(1024 * 1024),
                    b"",
                ):
                    digest.update(chunk)

            if not heartbeat.stop():
                raise _LeaseLostError("Worker lease was lost.")

            completed_at = datetime.now(UTC)

            completed = db.execute(
                update(ConversionJob)
                .where(
                    ConversionJob.id == job_id,
                    ConversionJob.status == "processing",
                    ConversionJob.processing_token == token,
                    ConversionJob.processing_lease_expires_at > completed_at,
                )
                .values(
                    status="completed",
                    output_size_bytes=result.output_size_bytes,
                    completed_at=completed_at,
                    processing_token=None,
                    processing_lease_expires_at=None,
                )
                .execution_options(synchronize_session=False)
            )

            if completed.rowcount != 1:
                db.rollback()
                raise _LeaseLostError(
                    "Worker no longer owns this job."
                )

            output_name = (
                Path(source_asset.original_filename).stem[:251]
                + f".{job.target_format}"
            )

            db.add(
                FileAsset(
                    id=output_asset_id,
                    job_id=job_id,
                    role="output",
                    storage_key=output_key,
                    original_filename=output_name,
                    extension=job.target_format,
                    media_type=output_media_type,
                    size_bytes=result.output_size_bytes,
                    sha256=digest.hexdigest(),
                )
            )

            db.commit()
            committed_successfully = True
            db.expire_all()

            completed_job = db.get(ConversionJob, job_id)

            if completed_job is None:
                raise JobProcessingError(
                    "Completed job could not be reloaded."
                )

            return completed_job

        except Exception as exc:
            heartbeat.stop()

            # A committed job and its output must never be deleted by
            # post-commit cleanup if a later reload or response step fails.
            if committed_successfully:
                raise JobProcessingError(
                    "Job completed and output was committed, but a "
                    "post-commit operation failed. The completed output "
                    "has been preserved."
                ) from exc

            db.rollback()

            if output_path is not None:
                output_path.unlink(missing_ok=True)

            failure_time = datetime.now(UTC)
            error_code = (
                "CONVERSION_FAILED"
                if isinstance(
                    exc,
                    (
                        FFmpegConversionError,
                        ImageConversionError,
                        PDFConversionError,
                        DOCXConversionError,
                        LibreOfficeConversionError,
                        ExcelConversionError,
                    ),
                )
                else "JOB_EXECUTION_FAILED"
            )

            try:
                failed = db.execute(
                    update(ConversionJob)
                    .where(
                        ConversionJob.id == job_id,
                        ConversionJob.status == "processing",
                        ConversionJob.processing_token == token,
                    )
                    .values(
                        status="failed",
                        error_code=error_code,
                        completed_at=failure_time,
                        processing_token=None,
                        processing_lease_expires_at=None,
                    )
                    .execution_options(synchronize_session=False)
                )

                db.commit()

            except Exception as persistence_error:
                db.rollback()
                raise JobProcessingError(
                    "Conversion failed and failure status could not be saved."
                ) from persistence_error

            if isinstance(exc, _LeaseLostError) or failed.rowcount != 1:
                raise JobProcessingError(
                    "Conversion stopped because worker ownership was lost."
                ) from exc

            raise JobProcessingError(
                "Conversion job failed."
            ) from exc
