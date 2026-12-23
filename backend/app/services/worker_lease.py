"""Lease recovery operations for conversion workers."""

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import ConversionJob


def recover_expired_jobs(
    db: Session,
    *,
    now: datetime | None = None,
    limit: int = 100,
) -> int:
    """Mark expired, token-owned processing jobs as failed.

    NULL leases and NULL ownership tokens are deliberately excluded.
    The caller controls the transaction and must commit or roll back.
    """

    if limit < 1:
        raise ValueError("limit must be at least 1.")

    recovery_time = now or datetime.now(UTC)

    if recovery_time.tzinfo is None or recovery_time.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")

    candidate_ids = (
        select(ConversionJob.id)
        .where(
            ConversionJob.status == "processing",
            ConversionJob.processing_token.is_not(None),
            ConversionJob.processing_lease_expires_at.is_not(None),
            ConversionJob.processing_lease_expires_at <= recovery_time,
        )
        .order_by(ConversionJob.processing_lease_expires_at.asc())
        .limit(limit)
    )

    result = db.execute(
        update(ConversionJob)
        .where(
            ConversionJob.id.in_(candidate_ids),
            ConversionJob.status == "processing",
            ConversionJob.processing_token.is_not(None),
            ConversionJob.processing_lease_expires_at.is_not(None),
            ConversionJob.processing_lease_expires_at <= recovery_time,
        )
        .values(
            status="failed",
            error_code="WORKER_LEASE_EXPIRED",
            completed_at=recovery_time,
            processing_token=None,
            processing_lease_expires_at=None,
        )
        .execution_options(synchronize_session=False)
    )

    return max(result.rowcount or 0, 0)
