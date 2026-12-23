"""Tests for conversion database models."""

import pytest
from app.db.base import Base
from app.models import ConversionJob, FileAsset
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def test_conversion_job_and_file_assets(tmp_path):
    """Persist and retrieve a job with its source and output assets."""
    database_path = tmp_path / "models_test.db"
    test_engine = create_engine(f"sqlite:///{database_path.as_posix()}")

    try:
        Base.metadata.create_all(test_engine)

        with Session(test_engine) as session:
            job = ConversionJob(
                source_format="png",
                target_format="webp",
                input_size_bytes=1024,
            )
            job.assets.extend(
                [
                    FileAsset(
                        role="source",
                        storage_key="jobs/test/source.png",
                        original_filename="source.png",
                        extension="png",
                        media_type="image/png",
                        size_bytes=1024,
                    ),
                    FileAsset(
                        role="output",
                        storage_key="jobs/test/output.webp",
                        original_filename="output.webp",
                        extension="webp",
                        media_type="image/webp",
                        size_bytes=512,
                    ),
                ]
            )

            session.add(job)
            session.commit()

            job_id = job.id
            session.expire_all()

            saved_job = session.get(ConversionJob, job_id)

            assert saved_job is not None
            assert saved_job.status == "queued"
            assert saved_job.source_format == "png"
            assert saved_job.target_format == "webp"
            assert len(saved_job.assets) == 2
            assert {asset.role for asset in saved_job.assets} == {
                "source",
                "output",
            }
    finally:
        test_engine.dispose()


def test_conversion_job_rejects_invalid_status(tmp_path):
    """Reject a job with a status outside the supported lifecycle."""
    database_path = tmp_path / "invalid_status_test.db"
    test_engine = create_engine(f"sqlite:///{database_path.as_posix()}")

    try:
        Base.metadata.create_all(test_engine)

        with Session(test_engine) as session:
            session.add(
                ConversionJob(
                    status="unknown",
                    source_format="png",
                    target_format="webp",
                    input_size_bytes=100,
                )
            )

            with pytest.raises(IntegrityError):
                session.commit()
    finally:
        test_engine.dispose()


def test_models_register_expected_tables():
    """Ensure both ORM tables are registered."""
    assert "conversion_jobs" in Base.metadata.tables
    assert "file_assets" in Base.metadata.tables
