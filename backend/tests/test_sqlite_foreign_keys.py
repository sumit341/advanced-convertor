"""Tests for SQLite foreign-key enforcement."""

from app.db.base import Base
from app.db.session import create_database_engine
from app.models import ConversionJob, FileAsset
from sqlalchemy import text
from sqlalchemy.orm import Session


def test_sqlite_foreign_keys_and_cascade_delete(tmp_path):
    """Verify SQLite enforces ON DELETE CASCADE for file assets."""

    database_path = tmp_path / "foreign_keys_test.db"
    test_engine = create_database_engine(f"sqlite:///{database_path.as_posix()}")

    try:
        with test_engine.connect() as connection:
            foreign_keys_enabled = connection.exec_driver_sql(
                "PRAGMA foreign_keys"
            ).scalar_one()

        assert foreign_keys_enabled == 1

        Base.metadata.create_all(test_engine)

        with Session(test_engine) as session:
            job = ConversionJob(
                source_format="png",
                target_format="webp",
                input_size_bytes=1024,
            )

            job.assets.append(
                FileAsset(
                    role="source",
                    storage_key="jobs/cascade/source.png",
                    original_filename="source.png",
                    extension="png",
                    media_type="image/png",
                    size_bytes=1024,
                )
            )

            session.add(job)
            session.commit()
            job_id = job.id

        # Execute a direct SQL delete to test the database constraint,
        # not SQLAlchemy ORM relationship cascade behavior.
        with test_engine.begin() as connection:
            connection.execute(
                text("DELETE FROM conversion_jobs WHERE id = :job_id"),
                {"job_id": job_id},
            )

            remaining_assets = connection.execute(
                text("SELECT COUNT(*) FROM file_assets WHERE job_id = :job_id"),
                {"job_id": job_id},
            ).scalar_one()

        assert remaining_assets == 0

    finally:
        test_engine.dispose()
