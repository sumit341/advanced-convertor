"""Tests for application startup worker lease recovery."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import app.main as main_module
import pytest
from app.db.base import Base
from app.db.session import create_database_engine
from app.models import ConversionJob
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def startup_database(tmp_path):
    """Create an isolated database for application lifespan tests."""
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'startup_recovery.db').as_posix()}"
    )
    Base.metadata.create_all(engine)

    factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    try:
        yield factory
    finally:
        engine.dispose()


def add_processing_job(db, *, lease_expires_at):
    """Insert a processing job with an ownership token."""
    job_id = str(uuid4())
    db.add(
        ConversionJob(
            id=job_id,
            status="processing",
            source_format="wav",
            target_format="mp3",
            input_size_bytes=100,
            processing_started_at=datetime.now(UTC) - timedelta(minutes=5),
            processing_lease_expires_at=lease_expires_at,
            processing_token=str(uuid4()),
            attempt_count=1,
        )
    )
    db.commit()
    return job_id


def test_startup_recovers_expired_jobs_and_preserves_active_leases(
    startup_database,
    monkeypatch,
):
    """Recover expired leases at startup without touching active workers."""
    now = datetime.now(UTC)

    with startup_database() as db:
        expired_id = add_processing_job(
            db,
            lease_expires_at=now - timedelta(seconds=1),
        )
        active_id = add_processing_job(
            db,
            lease_expires_at=now + timedelta(minutes=2),
        )

    monkeypatch.setattr(main_module, "SessionLocal", startup_database)

    with TestClient(main_module.app) as client:
        response = client.get("/")

    assert response.status_code == 200

    with startup_database() as db:
        expired = db.get(ConversionJob, expired_id)
        active = db.get(ConversionJob, active_id)

        assert expired.status == "failed"
        assert expired.error_code == "WORKER_LEASE_EXPIRED"
        assert expired.completed_at is not None
        assert expired.processing_token is None
        assert expired.processing_lease_expires_at is None

        assert active.status == "processing"
        assert active.processing_token is not None
        assert active.processing_lease_expires_at is not None


def test_startup_recovery_failure_rolls_back_and_closes_session(
    monkeypatch,
):
    """Do not start the application when startup recovery fails."""

    class BrokenSession:
        rollback_called = False
        close_called = False

        def execute(self, statement):
            raise RuntimeError("Simulated recovery database failure")

        def rollback(self):
            self.rollback_called = True

        def close(self):
            self.close_called = True

    broken_session = BrokenSession()
    monkeypatch.setattr(
        main_module,
        "SessionLocal",
        lambda: broken_session,
    )

    with pytest.raises(
        RuntimeError,
        match="Simulated recovery database failure",
    ):
        with TestClient(main_module.app):
            pass

    assert broken_session.rollback_called is True
    assert broken_session.close_called is True
