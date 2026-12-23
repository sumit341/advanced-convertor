"""Integration tests for the upload API."""

from pathlib import Path

import pytest
from app.api.routes import uploads
from app.db.base import Base
from app.db.session import create_database_engine, get_db
from app.main import app
from app.models import ConversionJob, FileAsset
from app.services import upload as upload_module
from app.services.storage import StorageService
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session


@pytest.fixture
def api_environment(tmp_path, monkeypatch):
    """Provide an isolated API database, storage, and test conversion route."""

    monkeypatch.setattr(
        upload_module.registry,
        "can_convert",
        lambda source, target: source == "png" and target == "webp",
    )

    database_path = tmp_path / "api_test.db"
    engine = create_database_engine(f"sqlite:///{database_path.as_posix()}")
    Base.metadata.create_all(engine)

    storage = StorageService(tmp_path / "api_storage")
    monkeypatch.setattr(
        uploads,
        "upload_service",
        uploads.UploadService(storage),
    )

    def override_get_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            yield client, engine, storage
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_upload_endpoint_creates_job(api_environment):
    client, engine, storage = api_environment

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "webp"},
        files={
            "file": (
                "photo.png",
                b"test upload content",
                "image/png",
            )
        },
    )

    assert response.status_code == 201

    payload = response.json()

    assert payload["status"] == "queued"
    assert payload["source_format"] == "png"
    assert payload["target_format"] == "webp"
    assert payload["input_size_bytes"] == len(b"test upload content")
    assert len(payload["sha256"]) == 64

    with Session(engine) as db:
        job = db.scalar(
            select(ConversionJob).where(ConversionJob.id == payload["job_id"])
        )
        assert job is not None

        asset = db.scalar(
            select(FileAsset).where(FileAsset.job_id == payload["job_id"])
        )
        assert asset is not None

        stored_file = storage.resolve_storage_key(asset.storage_key)
        assert stored_file.read_bytes() == b"test upload content"


def test_upload_endpoint_rejects_missing_file(api_environment):
    client, _, _ = api_environment

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "webp"},
    )

    assert response.status_code == 422


def test_upload_endpoint_rejects_missing_target_format(api_environment):
    client, _, _ = api_environment

    response = client.post(
        "/api/v1/uploads",
        files={
            "file": (
                "photo.png",
                b"test content",
                "image/png",
            )
        },
    )

    assert response.status_code == 422


def test_upload_endpoint_rejects_invalid_target_format(api_environment):
    client, engine, _ = api_environment

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "../outside"},
        files={
            "file": (
                "photo.png",
                b"test content",
                "image/png",
            )
        },
    )

    assert response.status_code == 422

    with Session(engine) as db:
        assert db.scalar(select(ConversionJob)) is None


def test_upload_endpoint_returns_413_for_oversized_file(
    api_environment,
    monkeypatch,
):
    client, engine, storage = api_environment

    monkeypatch.setattr(
        uploads.upload_service,
        "save_upload",
        None,
    )

    # Use the real service with a reduced upload limit.
    from app.config import settings

    monkeypatch.setattr(settings, "max_upload_size_bytes", 5)
    monkeypatch.setattr(settings, "upload_chunk_size_bytes", 3)

    uploads.upload_service = uploads.UploadService(storage)

    try:
        response = client.post(
            "/api/v1/uploads",
            data={"target_format": "webp"},
            files={
                "file": (
                    "photo.png",
                    b"123456789",
                    "image/png",
                )
            },
        )

        assert response.status_code == 413

        with Session(engine) as db:
            assert db.scalar(select(ConversionJob)) is None

        jobs_directory = Path(storage.root) / "jobs"

        if jobs_directory.exists():
            assert list(jobs_directory.iterdir()) == []

    finally:
        uploads.upload_service = uploads.UploadService(storage)


def test_upload_endpoint_rejects_unknown_target_format(api_environment):
    client, engine, storage = api_environment

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "string"},
        files={"file": ("photo.png", b"test content", "image/png")},
    )

    assert response.status_code == 422

    with Session(engine) as db:
        assert db.scalar(select(ConversionJob)) is None

    jobs_directory = Path(storage.root) / "jobs"
    assert not jobs_directory.exists() or list(jobs_directory.iterdir()) == []


def test_upload_endpoint_rejects_unimplemented_conversion(api_environment):
    client, engine, _ = api_environment

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "pdf"},
        files={"file": ("photo.png", b"test content", "image/png")},
    )

    assert response.status_code == 422

    with Session(engine) as db:
        assert db.scalar(select(ConversionJob)) is None


def test_upload_endpoint_rejects_unknown_source_format(api_environment):
    client, engine, _ = api_environment

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "webp"},
        files={"file": ("malware.exe", b"test content", "application/octet-stream")},
    )

    assert response.status_code == 422

    with Session(engine) as db:
        assert db.scalar(select(ConversionJob)) is None



def test_upload_endpoint_returns_507_when_storage_is_insufficient(
    api_environment,
    monkeypatch,
):
    """Verify insufficient storage is returned as HTTP 507."""

    from app.services.storage import StorageSpaceError

    client, _, storage = api_environment

    def reject_upload(required_bytes=0):
        raise StorageSpaceError("Simulated insufficient storage.")

    monkeypatch.setattr(storage, "ensure_available", reject_upload)

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "webp"},
        files={
            "file": (
                "photo.png",
                b"test upload content",
                "image/png",
            )
        },
    )

    assert response.status_code == 507
    assert "insufficient storage" in response.json()["detail"].lower()

    jobs_directory = Path(storage.root) / "jobs"
    assert not jobs_directory.exists() or list(jobs_directory.iterdir()) == []


def test_upload_endpoint_rejects_concurrent_request_with_429(
    api_environment,
    monkeypatch,
):
    """Reject the request exceeding the configured concurrent upload limit."""

    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, Lock

    from app.config import settings
    from app.services.upload import UploadValidationError

    client, _, _ = api_environment
    limit = settings.max_concurrent_uploads

    all_requests_entered = Event()
    release_requests = Event()
    counter_lock = Lock()
    entered_count = 0

    async def blocked_upload(*args, **kwargs):
        nonlocal entered_count

        with counter_lock:
            entered_count += 1
            if entered_count == limit:
                all_requests_entered.set()

        await asyncio.to_thread(release_requests.wait, 10)
        raise UploadValidationError("Integration test request released.")

    monkeypatch.setattr(
        uploads.upload_service,
        "save_upload",
        blocked_upload,
    )

    request_data = {"target_format": "webp"}
    request_files = {
        "file": ("photo.png", b"test upload content", "image/png")
    }

    with ThreadPoolExecutor(max_workers=limit) as executor:
        futures = [
            executor.submit(
                client.post,
                "/api/v1/uploads",
                data=request_data,
                files=request_files,
            )
            for _ in range(limit)
        ]

        try:
            assert all_requests_entered.wait(timeout=10), (
                f"Expected {limit} uploads to enter concurrently; "
                f"observed {entered_count}."
            )

            excess_response = client.post(
                "/api/v1/uploads",
                data=request_data,
                files=request_files,
            )
        finally:
            release_requests.set()

        active_responses = [future.result(timeout=15) for future in futures]

    assert excess_response.status_code == 429
    assert excess_response.headers.get("retry-after") == "1"
    assert len(active_responses) == limit
    assert all(response.status_code == 422 for response in active_responses)


# EXCEL_UPLOAD_API_VALIDATION_TESTS

def _make_valid_xlsx_bytes():
    """Create a genuine in-memory XLSX workbook for upload testing."""
    from io import BytesIO

    from openpyxl import Workbook

    stream = BytesIO()
    workbook = Workbook()
    workbook.active.append(["Account ID", "Amount"])
    workbook.active.append(["00123", "250"])
    workbook.save(stream)
    workbook.close()
    return stream.getvalue()


def _enable_excel_upload_routes(monkeypatch):
    monkeypatch.setattr(
        upload_module.registry,
        "can_convert",
        lambda source, target: (source, target) in {
            ("csv", "xlsx"),
            ("xlsx", "csv"),
        },
    )


def test_csv_upload_accepts_valid_utf8(api_environment, monkeypatch):
    client, engine, storage = api_environment
    _enable_excel_upload_routes(monkeypatch)

    content = b"Account ID,Amount\\r\\n00123,250\\r\\n"

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "xlsx"},
        files={"file": ("accounts.csv", content, "text/csv")},
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["source_format"] == "csv"
    assert payload["target_format"] == "xlsx"

    with Session(engine) as db:
        job = db.get(ConversionJob, payload["job_id"])
        assert job is not None
        asset = db.scalar(
            select(FileAsset).where(FileAsset.job_id == payload["job_id"])
        )
        assert asset is not None
        assert storage.resolve_storage_key(asset.storage_key).read_bytes() == content


def test_xlsx_upload_accepts_valid_workbook(api_environment, monkeypatch):
    client, engine, storage = api_environment
    _enable_excel_upload_routes(monkeypatch)

    content = _make_valid_xlsx_bytes()

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "csv"},
        files={
            "file": (
                "accounts.xlsx",
                content,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["source_format"] == "xlsx"
    assert payload["target_format"] == "csv"

    with Session(engine) as db:
        job = db.get(ConversionJob, payload["job_id"])
        assert job is not None
        asset = db.scalar(
            select(FileAsset).where(FileAsset.job_id == payload["job_id"])
        )
        assert asset is not None
        assert storage.resolve_storage_key(asset.storage_key).read_bytes() == content


def test_csv_upload_rejects_invalid_utf8(api_environment, monkeypatch):
    client, engine, storage = api_environment
    _enable_excel_upload_routes(monkeypatch)

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "xlsx"},
        files={"file": ("invalid.csv", b"Name,Value\n\xff,10", "text/csv")},
    )

    assert response.status_code == 422
    assert "UTF-8" in response.json()["detail"]

    with Session(engine) as db:
        assert db.scalar(select(ConversionJob)) is None

    jobs_directory = Path(storage.root) / "jobs"
    assert not jobs_directory.exists() or list(jobs_directory.iterdir()) == []


def test_xlsx_upload_rejects_invalid_package(api_environment, monkeypatch):
    client, engine, storage = api_environment
    _enable_excel_upload_routes(monkeypatch)

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "csv"},
        files={
            "file": (
                "invalid.xlsx",
                b"not a valid xlsx",
                "application/octet-stream",
            )
        },
    )

    assert response.status_code == 422
    assert "XLSX" in response.json()["detail"]

    with Session(engine) as db:
        assert db.scalar(select(ConversionJob)) is None

    jobs_directory = Path(storage.root) / "jobs"
    assert not jobs_directory.exists() or list(jobs_directory.iterdir()) == []
