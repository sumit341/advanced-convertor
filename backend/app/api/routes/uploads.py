"""File upload API endpoints."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.storage import StorageSpaceError
from app.services.upload import (
    UploadService,
    UploadTooLargeError,
    UploadValidationError,
)

router = APIRouter(prefix="/uploads", tags=["Uploads"])

upload_service = UploadService()


@router.post("", status_code=201, summary="Upload a file for conversion")
async def create_upload(
    file: UploadFile = File(...),  # noqa: B008
    target_format: str = Form(...),
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, str | int]:
    """Save an uploaded file and create a queued conversion job."""

    try:
        job, asset = await upload_service.save_upload(
            file,
            target_format,
            db,
        )

        return {
            "job_id": job.id,
            "status": job.status,
            "source_format": job.source_format,
            "target_format": job.target_format,
            "input_size_bytes": job.input_size_bytes,
            "original_filename": asset.original_filename,
            "sha256": asset.sha256 or "",
        }

    except StorageSpaceError as exc:
        raise HTTPException(
            status_code=507,
            detail=str(exc),
        ) from exc

    except UploadTooLargeError as exc:
        raise HTTPException(
            status_code=413,
            detail=str(exc),
        ) from exc

    except UploadValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    finally:
        await file.close()
