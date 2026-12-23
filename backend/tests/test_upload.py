"""Tests for streamed uploads and database registration."""

import asyncio
import hashlib
from io import BytesIO

import pytest
from app.config import settings
from app.db.base import Base
from app.db.session import create_database_engine
from app.models import ConversionJob, FileAsset
from app.services import upload as upload_module
from app.services.storage import StorageService
from app.services.upload import (
    UploadService,
    UploadTooLargeError,
    UploadValidationError,
)
from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session


@pytest.fixture
def upload_environment(tmp_path, monkeypatch):
    """Provide an isolated database, storage, and test conversion route."""

    monkeypatch.setattr(
        upload_module.registry,
        "can_convert",
        lambda source, target: source == "png" and target in {"webp", "jpg"},
    )

    database_path = tmp_path / "upload_test.db"
    engine = create_database_engine(f"sqlite:///{database_path.as_posix()}")

    Base.metadata.create_all(engine)

    storage = StorageService(tmp_path / "storage")

    try:
        with Session(engine) as db:
            yield db, storage
    finally:
        engine.dispose()


def make_upload(
    filename="photo.png",
    content=b"sample image bytes",
    content_type="image/png",
):
    """Create an in-memory upload for testing."""

    return UploadFile(
        filename=filename,
        file=BytesIO(content),
        headers={"content-type": content_type},
    )


def test_successful_upload_persists_file_and_database_records(
    upload_environment,
):
    db, storage = upload_environment
    content = b"real upload content"

    job, asset = asyncio.run(
        UploadService(storage).save_upload(
            make_upload(content=content),
            "webp",
            db,
        )
    )

    stored_file = storage.resolve_storage_key(asset.storage_key)

    assert stored_file.is_file()
    assert stored_file.read_bytes() == content
    assert job.status == "queued"
    assert job.source_format == "png"
    assert job.target_format == "webp"
    assert job.input_size_bytes == len(content)
    assert asset.role == "source"
    assert asset.size_bytes == len(content)
    assert asset.sha256 == hashlib.sha256(content).hexdigest()

    assert (
        db.scalar(select(ConversionJob).where(ConversionJob.id == job.id)) is not None
    )

    assert db.scalar(select(FileAsset).where(FileAsset.id == asset.id)) is not None


def test_original_path_is_not_used_as_storage_path(
    upload_environment,
):
    db, storage = upload_environment

    job, asset = asyncio.run(
        UploadService(storage).save_upload(
            make_upload(filename=r"C:\fakepath\photo.png"),
            "webp",
            db,
        )
    )

    assert asset.original_filename == "photo.png"
    assert asset.storage_key.startswith(f"jobs/{job.id}/")
    assert "\\" not in asset.storage_key


def test_upload_hash_matches_saved_content(upload_environment):
    db, storage = upload_environment
    content = b"hash verification content"

    _, asset = asyncio.run(
        UploadService(storage).save_upload(
            make_upload(content=content),
            "jpg",
            db,
        )
    )

    assert asset.sha256 == hashlib.sha256(content).hexdigest()


def test_oversized_upload_is_rejected_and_cleaned(
    upload_environment,
    monkeypatch,
):
    db, storage = upload_environment

    monkeypatch.setattr(settings, "max_upload_size_bytes", 5)
    monkeypatch.setattr(settings, "upload_chunk_size_bytes", 3)

    with pytest.raises(UploadTooLargeError):
        asyncio.run(
            UploadService(storage).save_upload(
                make_upload(content=b"123456789"),
                "webp",
                db,
            )
        )

    assert db.scalar(select(ConversionJob)) is None
    assert db.scalar(select(FileAsset)) is None

    jobs_directory = storage.root / "jobs"

    if jobs_directory.exists():
        assert list(jobs_directory.iterdir()) == []


def test_empty_upload_is_rejected_and_cleaned(upload_environment):
    db, storage = upload_environment

    with pytest.raises(UploadValidationError):
        asyncio.run(
            UploadService(storage).save_upload(
                make_upload(content=b""),
                "webp",
                db,
            )
        )

    assert db.scalar(select(ConversionJob)) is None
    assert db.scalar(select(FileAsset)) is None


@pytest.mark.parametrize(
    "filename",
    [
        None,
        "",
        "no_extension",
        ".hidden",
        "invalid.exe/../../",
    ],
)
def test_invalid_filenames_are_rejected(
    upload_environment,
    filename,
):
    db, storage = upload_environment

    with pytest.raises(UploadValidationError):
        asyncio.run(
            UploadService(storage).save_upload(
                make_upload(filename=filename),
                "webp",
                db,
            )
        )


@pytest.mark.parametrize(
    "target_format",
    [
        "",
        "../webp",
        "webp/png",
        "format.with.dots",
        "verylongformat123456",
    ],
)
def test_invalid_target_formats_are_rejected(
    upload_environment,
    target_format,
):
    db, storage = upload_environment

    with pytest.raises(UploadValidationError):
        asyncio.run(
            UploadService(storage).save_upload(
                make_upload(),
                target_format,
                db,
            )
        )

    assert db.scalar(select(ConversionJob)) is None


def test_upload_rejects_unregistered_conversion(upload_environment):
    db, storage = upload_environment

    with pytest.raises(UploadValidationError, match="not currently supported"):
        asyncio.run(
            UploadService(storage).save_upload(
                make_upload(filename="photo.png"),
                "pdf",
                db,
            )
        )

    assert db.scalar(select(ConversionJob)) is None


def test_upload_cleans_partial_file_if_storage_reserve_is_breached(
    upload_environment,
):
    from app.services.storage import StorageSpaceError

    db, storage = upload_environment
    calls = 0

    def fail_during_write(required_bytes=0):
        nonlocal calls
        calls += 1
        if calls >= 3:
            raise StorageSpaceError("simulated low disk space")
        return 1024 * 1024

    storage.ensure_available = fail_during_write

    with pytest.raises(StorageSpaceError):
        asyncio.run(
            UploadService(storage).save_upload(
                make_upload(content=b"some upload content" + b"x" * 2048),
                "webp",
                db,
            )
        )

    assert db.scalar(select(ConversionJob)) is None
    assert db.scalar(select(FileAsset)) is None

    jobs_directory = storage.root / "jobs"
    if jobs_directory.exists():
        assert list(jobs_directory.iterdir()) == []
