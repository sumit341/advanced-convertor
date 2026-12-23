"""Integration tests for image conversion worker dispatch."""

import hashlib
from uuid import uuid4

from app.db.base import Base
from app.db.session import create_database_engine
from app.models import ConversionJob, FileAsset
from app.services.conversion_worker import ConversionWorker, JobProcessingError
from app.services.storage import StorageService
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session


def test_worker_completes_png_to_webp(tmp_path):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'image-worker.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    storage = StorageService(tmp_path / "image-storage")
    worker = ConversionWorker(storage=storage)

    try:
        with Session(engine, expire_on_commit=False) as db:
            job_id = str(uuid4())
            asset_id = str(uuid4())
            storage.create_job_directory(job_id)
            key = storage.build_storage_key(job_id, asset_id, "png")
            source_path = storage.resolve_storage_key(key)
            Image.new("RGBA", (32, 32), (255, 0, 0, 128)).save(source_path)

            content = source_path.read_bytes()
            db.add_all([
                ConversionJob(
                    id=job_id,
                    status="queued",
                    source_format="png",
                    target_format="webp",
                    input_size_bytes=len(content),
                ),
                FileAsset(
                    id=asset_id,
                    job_id=job_id,
                    role="source",
                    storage_key=key,
                    original_filename="sample.png",
                    extension="png",
                    media_type="image/png",
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                ),
            ])
            db.commit()

            job = worker.process_job(job_id, db)
            assert job.status == "completed"
            assert job.output_size_bytes > 0

            assets = db.scalars(
                select(FileAsset).where(
                    FileAsset.job_id == job_id,
                    FileAsset.role == "output",
                )
            ).all()
            assert len(assets) == 1
            output_asset = assets[0]
            assert output_asset.extension == "webp"
            assert output_asset.media_type == "image/webp"
            assert output_asset.original_filename == "sample.webp"
            assert len(output_asset.sha256) == 64
            assert storage.resolve_storage_key(output_asset.storage_key).is_file()

    finally:
        engine.dispose()


def test_worker_records_image_conversion_failure(tmp_path):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'image-failure.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    storage = StorageService(tmp_path / "image-failure-storage")
    worker = ConversionWorker(storage=storage)

    try:
        with Session(engine, expire_on_commit=False) as db:
            job_id = str(uuid4())
            asset_id = str(uuid4())
            storage.create_job_directory(job_id)
            key = storage.build_storage_key(job_id, asset_id, "png")
            source_path = storage.resolve_storage_key(key)
            source_path.write_bytes(b"invalid image bytes")
            content = source_path.read_bytes()

            db.add_all([
                ConversionJob(
                    id=job_id,
                    status="queued",
                    source_format="png",
                    target_format="webp",
                    input_size_bytes=len(content),
                ),
                FileAsset(
                    id=asset_id,
                    job_id=job_id,
                    role="source",
                    storage_key=key,
                    original_filename="broken.png",
                    extension="png",
                    media_type="image/png",
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                ),
            ])
            db.commit()

            try:
                worker.process_job(job_id, db)
                raise AssertionError("Expected image conversion failure.")
            except JobProcessingError:
                pass

            db.expire_all()
            job = db.get(ConversionJob, job_id)
            assert job.status == "failed"
            assert job.error_code == "CONVERSION_FAILED"
            outputs = db.scalars(
                select(FileAsset).where(
                    FileAsset.job_id == job_id,
                    FileAsset.role == "output",
                )
            ).all()
            assert outputs == []

    finally:
        engine.dispose()
