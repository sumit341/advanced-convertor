"""Tests for explicit worker lease recovery."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.db.base import Base
from app.db.session import create_database_engine
from app.models import ConversionJob
from app.services.worker_lease import recover_expired_jobs
from sqlalchemy.orm import Session


@pytest.fixture
def recovery_db(tmp_path):
    """Create an isolated SQLite database for lease recovery tests."""

    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'lease_recovery.db').as_posix()}"
    )
    Base.metadata.create_all(engine)

    try:
        with Session(engine, expire_on_commit=False) as db:
            yield db
    finally:
        engine.dispose()


def add_processing_job(
    db,
    *,
    lease_expires_at,
    token=True,
):
    job = ConversionJob(
        id=str(uuid4()),
        status="processing",
        source_format="wav",
        target_format="mp3",
        input_size_bytes=100,
        processing_started_at=datetime.now(UTC) - timedelta(minutes=5),
        processing_lease_expires_at=lease_expires_at,
        processing_token=str(uuid4()) if token else None,
        attempt_count=1,
    )
    db.add(job)
    db.commit()
    return job.id


def test_recovery_marks_expired_owned_job_failed(recovery_db):
    now = datetime.now(UTC)
    job_id = add_processing_job(
        recovery_db,
        lease_expires_at=now - timedelta(seconds=1),
    )

    recovered = recover_expired_jobs(recovery_db, now=now)
    recovery_db.commit()
    recovery_db.expire_all()

    job = recovery_db.get(ConversionJob, job_id)

    assert recovered == 1
    assert job.status == "failed"
    assert job.error_code == "WORKER_LEASE_EXPIRED"
    assert job.completed_at is not None
    assert job.processing_token is None
    assert job.processing_lease_expires_at is None


def test_recovery_does_not_touch_active_lease(recovery_db):
    now = datetime.now(UTC)
    job_id = add_processing_job(
        recovery_db,
        lease_expires_at=now + timedelta(minutes=2),
    )

    recovered = recover_expired_jobs(recovery_db, now=now)
    recovery_db.commit()
    recovery_db.expire_all()

    job = recovery_db.get(ConversionJob, job_id)

    assert recovered == 0
    assert job.status == "processing"
    assert job.processing_token is not None


def test_recovery_does_not_touch_legacy_null_lease(recovery_db):
    now = datetime.now(UTC)
    job_id = add_processing_job(
        recovery_db,
        lease_expires_at=None,
    )

    recovered = recover_expired_jobs(recovery_db, now=now)
    recovery_db.commit()
    recovery_db.expire_all()

    job = recovery_db.get(ConversionJob, job_id)

    assert recovered == 0
    assert job.status == "processing"
    assert job.processing_token is not None


def test_recovery_does_not_touch_null_ownership_token(recovery_db):
    now = datetime.now(UTC)
    job_id = add_processing_job(
        recovery_db,
        lease_expires_at=now - timedelta(seconds=1),
        token=False,
    )

    recovered = recover_expired_jobs(recovery_db, now=now)
    recovery_db.commit()
    recovery_db.expire_all()

    job = recovery_db.get(ConversionJob, job_id)

    assert recovered == 0
    assert job.status == "processing"
    assert job.processing_token is None


def test_recovery_is_idempotent(recovery_db):
    now = datetime.now(UTC)
    add_processing_job(
        recovery_db,
        lease_expires_at=now - timedelta(seconds=1),
    )

    first = recover_expired_jobs(recovery_db, now=now)
    recovery_db.commit()

    second = recover_expired_jobs(recovery_db, now=now)
    recovery_db.commit()

    assert first == 1
    assert second == 0


def test_recovery_respects_limit(recovery_db):
    now = datetime.now(UTC)

    for _ in range(3):
        add_processing_job(
            recovery_db,
            lease_expires_at=now - timedelta(seconds=1),
        )

    recovered = recover_expired_jobs(
        recovery_db,
        now=now,
        limit=2,
    )
    recovery_db.commit()

    assert recovered == 2


def test_recovery_rejects_invalid_arguments(recovery_db):
    with pytest.raises(ValueError):
        recover_expired_jobs(recovery_db, limit=0)

    with pytest.raises(ValueError):
        recover_expired_jobs(
            recovery_db,
            now=datetime(2026, 1, 1),
        )
