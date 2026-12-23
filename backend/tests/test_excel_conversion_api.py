"""Real API end-to-end tests for CSV and XLSX conversions."""

import csv
import hashlib
import tempfile
from io import BytesIO
from pathlib import Path

import pytest
from app.api.routes import jobs, uploads
from app.db.base import Base
from app.db.session import create_database_engine, get_db
from app.main import app
from app.models import FileAsset
from app.services.conversion_worker import ConversionWorker
from app.services.storage import StorageService
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session


@pytest.fixture
def excel_api_environment(monkeypatch):
    """Provide isolated database and short-path storage for API tests."""

    temporary_root = tempfile.TemporaryDirectory(
        prefix="ac-excel-",
        dir=tempfile.gettempdir(),
    )
    root = Path(temporary_root.name)

    engine = create_database_engine(
        f"sqlite:///{(root / 'api.db').as_posix()}"
    )
    Base.metadata.create_all(engine)

    storage = StorageService(root / "storage")

    monkeypatch.setattr(
        uploads,
        "upload_service",
        uploads.UploadService(storage),
    )
    monkeypatch.setattr(
        jobs,
        "conversion_worker",
        ConversionWorker(storage=storage),
    )

    def override_get_db():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            yield client, engine, storage
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
        temporary_root.cleanup()


def create_xlsx_bytes():
    """Create a genuine XLSX workbook in memory."""

    stream = BytesIO()
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["account_id", "name"])
    sheet.append(["00123", "Sumit"])
    sheet["C1"] = "formula"
    sheet["C2"] = "=1+1"
    workbook.save(stream)
    workbook.close()
    return stream.getvalue()


def verify_output_asset(engine, storage, job_id, expected_extension):
    """Verify output asset metadata, bytes, and SHA256."""

    with Session(engine) as db:
        output_asset = db.scalar(
            select(FileAsset).where(
                FileAsset.job_id == job_id,
                FileAsset.role == "output",
            )
        )

        assert output_asset is not None
        assert output_asset.extension == expected_extension

        output_path = storage.resolve_storage_key(
            output_asset.storage_key
        )

        assert output_path.is_file()

        output_bytes = output_path.read_bytes()

        assert output_asset.size_bytes == len(output_bytes)
        assert output_asset.sha256 == hashlib.sha256(
            output_bytes
        ).hexdigest()

        return output_bytes, output_asset.media_type


def test_csv_to_xlsx_upload_process_download_end_to_end(
    excel_api_environment,
):
    """Verify real CSV upload, XLSX conversion, and download."""

    client, engine, storage = excel_api_environment

    content = (
        b"account_id,name\r\n"
        b"00123,Sumit\r\n"
        b"00456,Test\r\n"
    )

    upload_response = client.post(
        "/api/v1/uploads",
        data={"target_format": "xlsx"},
        files={
            "file": (
                "accounts.csv",
                content,
                "text/csv",
            )
        },
    )

    assert upload_response.status_code == 201

    uploaded = upload_response.json()
    assert uploaded["source_format"] == "csv"
    assert uploaded["target_format"] == "xlsx"
    assert uploaded["status"] == "queued"

    job_id = uploaded["job_id"]

    process_response = client.post(
        f"/api/v1/jobs/{job_id}/process"
    )

    assert process_response.status_code == 200
    assert process_response.json()["status"] == "completed"

    download_response = client.get(
        f"/api/v1/jobs/{job_id}/download"
    )

    assert download_response.status_code == 200
    assert download_response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    output_bytes, media_type = verify_output_asset(
        engine,
        storage,
        job_id,
        "xlsx",
    )

    assert output_bytes == download_response.content
    assert media_type == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    workbook = load_workbook(
        BytesIO(download_response.content),
        read_only=True,
        data_only=False,
    )

    try:
        sheet = workbook.active
        assert sheet["A2"].value == "00123"
        assert sheet["B2"].value == "Sumit"
        assert sheet["A3"].value == "00456"
    finally:
        workbook.close()


def test_xlsx_to_csv_upload_process_download_end_to_end(
    excel_api_environment,
):
    """Verify real XLSX upload, CSV conversion, and download."""

    client, engine, storage = excel_api_environment

    content = create_xlsx_bytes()

    upload_response = client.post(
        "/api/v1/uploads",
        data={"target_format": "csv"},
        files={
            "file": (
                "accounts.xlsx",
                content,
                (
                    "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet"
                ),
            )
        },
    )

    assert upload_response.status_code == 201

    uploaded = upload_response.json()
    assert uploaded["source_format"] == "xlsx"
    assert uploaded["target_format"] == "csv"
    assert uploaded["status"] == "queued"

    job_id = uploaded["job_id"]

    process_response = client.post(
        f"/api/v1/jobs/{job_id}/process"
    )

    assert process_response.status_code == 200
    assert process_response.json()["status"] == "completed"

    download_response = client.get(
        f"/api/v1/jobs/{job_id}/download"
    )

    assert download_response.status_code == 200
    assert download_response.headers["content-type"].startswith(
        "text/csv"
    )

    output_bytes, media_type = verify_output_asset(
        engine,
        storage,
        job_id,
        "csv",
    )

    assert output_bytes == download_response.content
    assert media_type == "text/csv; charset=utf-8"
    assert output_bytes.startswith(b"\xef\xbb\xbf")

    csv_text = output_bytes.decode("utf-8-sig")
    rows = list(csv.reader(csv_text.splitlines()))

    assert rows[0] == ["account_id", "name", "formula"]
    assert rows[1][0] == "00123"
    assert rows[1][1] == "Sumit"
    assert rows[1][2] == "'=1+1"
