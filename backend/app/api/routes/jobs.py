"""Conversion job status, execution, and download endpoints."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import ConversionJob, FileAsset
from app.services.conversion_worker import (
    ConversionWorker,
    JobNotAvailableError,
    JobProcessingError,
)

router = APIRouter(prefix="/jobs", tags=["Conversion Jobs"])

conversion_worker = ConversionWorker()


def _get_job_or_404(job_id: str, db: Session) -> ConversionJob:
    """Retrieve a job or return a 404 response."""

    job = db.get(ConversionJob, job_id)

    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    return job


def _serialize_job(job: ConversionJob, db: Session) -> dict:
    """Return public job metadata without exposing internal storage paths."""

    assets = db.scalars(
        select(FileAsset)
        .where(FileAsset.job_id == job.id)
        .order_by(FileAsset.created_at)
    ).all()

    return {
        "job_id": job.id,
        "status": job.status,
        "source_format": job.source_format,
        "target_format": job.target_format,
        "input_size_bytes": job.input_size_bytes,
        "output_size_bytes": job.output_size_bytes,
        "error_code": job.error_code,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "completed_at": (
            job.completed_at.isoformat() if job.completed_at else None
        ),
        "assets": [
            {
                "role": asset.role,
                "filename": asset.original_filename,
                "format": asset.extension,
                "size_bytes": asset.size_bytes,
                "sha256": asset.sha256,
            }
            for asset in assets
        ],
        "download_url": (
            f"/api/v1/jobs/{job.id}/download"
            if job.status == "completed"
            and any(asset.role == "output" for asset in assets)
            else None
        ),
    }


@router.get("", summary="List conversion job history")
def list_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),  # noqa: B008
) -> dict:
    """Return paginated conversion history, newest jobs first."""

    total = db.scalar(
        select(func.count()).select_from(ConversionJob)
    ) or 0

    active_count = db.scalar(
        select(func.count())
        .select_from(ConversionJob)
        .where(ConversionJob.status.in_(("queued", "processing")))
    ) or 0

    jobs_page = db.scalars(
        select(ConversionJob)
        .order_by(
            ConversionJob.created_at.desc(),
            ConversionJob.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    ).all()

    return {
        "items": [_serialize_job(job, db) for job in jobs_page],
        "total": total,
        "active_count": active_count,
        "limit": limit,
        "offset": offset,
    }


@router.get("/{job_id}", summary="Get conversion job status")
def get_job_status(
    job_id: str,
    db: Session = Depends(get_db),  # noqa: B008
) -> dict:
    """Return the current job status and registered asset metadata."""

    job = _get_job_or_404(job_id, db)
    return _serialize_job(job, db)


@router.post("/{job_id}/process", summary="Process a queued conversion job")
def process_job(
    job_id: str,
    db: Session = Depends(get_db),  # noqa: B008
) -> dict:
    """Execute one queued conversion using the registered worker."""

    try:
        job = conversion_worker.process_job(job_id, db)
        return _serialize_job(job, db)

    except JobNotAvailableError as exc:
        raise HTTPException(
            status_code=409,
            detail="Job does not exist or is not queued.",
        ) from exc

    except JobProcessingError as exc:
        raise HTTPException(
            status_code=500,
            detail="Conversion failed. Check the job status for its error code.",
        ) from exc


@router.get("/{job_id}/download", summary="Download converted output")
def download_job_output(
    job_id: str,
    db: Session = Depends(get_db),  # noqa: B008
) -> FileResponse:
    """Download the verified output asset of a completed job."""

    job = _get_job_or_404(job_id, db)

    if job.status != "completed":
        raise HTTPException(
            status_code=409,
            detail="Conversion output is not ready.",
        )

    asset = db.scalar(
        select(FileAsset).where(
            FileAsset.job_id == job_id,
            FileAsset.role == "output",
        )
    )

    if asset is None:
        raise HTTPException(
            status_code=404,
            detail="Conversion output was not found.",
        )

    try:
        output_path = conversion_worker.storage.resolve_storage_key(
            asset.storage_key
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail="Conversion output was not found.",
        ) from exc

    if not output_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Conversion output file is missing.",
        )

    return FileResponse(
        path=Path(output_path),
        media_type=asset.media_type or "application/octet-stream",
        filename=asset.original_filename,
    )
