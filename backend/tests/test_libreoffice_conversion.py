"""Real LibreOffice adapter and worker integration tests."""

import hashlib
import tempfile
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from app.api.routes import jobs, uploads
from app.db.base import Base
from app.db.session import create_database_engine, get_db
from app.main import app
from app.models import ConversionJob, FileAsset
from app.services.conversion_worker import ConversionWorker
from app.services.media_libreoffice import (
    LibreOfficeConversionError,
    LibreOfficeDocumentAdapter,
    resolve_libreoffice_executable,
)
from app.services.storage import StorageService
from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

pytestmark = pytest.mark.skipif(
    resolve_libreoffice_executable() is None,
    reason="LibreOffice is not installed.",
)


def make_docx(path: Path) -> None:
    document = Document()
    document.add_heading("Advanced Converter Verification", level=1)
    document.add_paragraph("Real DOCX to PDF integration test.")
    document.save(path)


def test_libreoffice_adapter_performs_real_docx_to_pdf(tmp_path):
    source = tmp_path / "source.docx"
    destination = tmp_path / "result.pdf"
    make_docx(source)

    result = LibreOfficeDocumentAdapter().convert_docx_to_pdf(
        source,
        destination,
    )

    reader = PdfReader(str(destination), strict=True)
    extracted = "\\n".join(page.extract_text() or "" for page in reader.pages)

    assert result.output_path == destination.resolve()
    assert result.output_size_bytes == destination.stat().st_size
    assert result.media_type == "application/pdf"
    assert len(reader.pages) >= 1
    assert "Advanced Converter Verification" in extracted


def test_libreoffice_adapter_never_overwrites_existing_output(tmp_path):
    source = tmp_path / "source.docx"
    destination = tmp_path / "existing.pdf"
    make_docx(source)
    destination.write_bytes(b"keep existing content")

    with pytest.raises(LibreOfficeConversionError, match="already exists"):
        LibreOfficeDocumentAdapter().convert_docx_to_pdf(source, destination)

    assert destination.read_bytes() == b"keep existing content"


def test_worker_completes_real_docx_to_pdf_job(tmp_path):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'libreoffice_worker.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    short_storage = tempfile.TemporaryDirectory(
        prefix="ac-lo-", dir=tempfile.gettempdir()
    )
    storage = StorageService(Path(short_storage.name))

    try:
        source = tmp_path / "worker_source.docx"
        make_docx(source)
        content = source.read_bytes()

        job_id = str(uuid4())
        asset_id = str(uuid4())
        storage.create_job_directory(job_id)
        storage_key = storage.build_storage_key(job_id, asset_id, "docx")
        stored_source = storage.resolve_storage_key(storage_key)
        stored_source.write_bytes(content)

        with Session(engine, expire_on_commit=False) as db:
            db.add_all([
                ConversionJob(
                    id=job_id,
                    status="queued",
                    source_format="docx",
                    target_format="pdf",
                    input_size_bytes=len(content),
                ),
                FileAsset(
                    id=asset_id,
                    job_id=job_id,
                    role="source",
                    storage_key=storage_key,
                    original_filename="worker_source.docx",
                    extension="docx",
                    media_type=(
                        "application/vnd.openxmlformats-officedocument."
                        "wordprocessingml.document"
                    ),
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                ),
            ])
            db.commit()

            worker = ConversionWorker(storage=storage)
            job = worker.process_job(job_id, db)

            assert job.status == "completed"
            assert job.output_size_bytes > 0

            output_assets = db.scalars(
                select(FileAsset).where(
                    FileAsset.job_id == job_id,
                    FileAsset.role == "output",
                )
            ).all()

            assert len(output_assets) == 1
            output_asset = output_assets[0]
            output_path = storage.resolve_storage_key(
                output_asset.storage_key
            )

            assert output_asset.extension == "pdf"
            assert output_asset.media_type == "application/pdf"
            assert output_path.is_file()
            assert output_path.stat().st_size == output_asset.size_bytes
            assert len(output_asset.sha256) == 64
            assert len(PdfReader(str(output_path), strict=True).pages) >= 1
    finally:
        engine.dispose()
        short_storage.cleanup()


@pytest.fixture
def libreoffice_api_environment(tmp_path, monkeypatch):
    """Isolated API environment with short storage paths for LibreOffice."""

    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'libreoffice-api.db').as_posix()}"
    )
    Base.metadata.create_all(engine)

    short_storage_root = tempfile.TemporaryDirectory(
        prefix="ac-lo-api-",
        dir=tempfile.gettempdir(),
    )
    storage = StorageService(Path(short_storage_root.name))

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
        short_storage_root.cleanup()


def test_libreoffice_upload_process_download_end_to_end(
    libreoffice_api_environment,
):
    """Verify real DOCX upload, LibreOffice processing, and PDF download."""

    client, engine, storage = libreoffice_api_environment

    source = BytesIO()
    document = Document()
    document.add_heading("Advanced Converter API Verification", level=1)
    document.add_paragraph(
        "Real DOCX to PDF API end-to-end verification."
    )
    document.save(source)
    content = source.getvalue()

    upload_response = client.post(
        "/api/v1/uploads",
        data={"target_format": "pdf"},
        files={
            "file": (
                "api-end-to-end.docx",
                content,
                (
                    "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document"
                ),
            )
        },
    )

    assert upload_response.status_code == 201
    uploaded = upload_response.json()
    assert uploaded["source_format"] == "docx"
    assert uploaded["target_format"] == "pdf"
    assert uploaded["status"] == "queued"
    assert uploaded["input_size_bytes"] == len(content)

    job_id = uploaded["job_id"]
    process_response = client.post(
        f"/api/v1/jobs/{job_id}/process"
    )

    assert process_response.status_code == 200
    processed = process_response.json()
    assert processed["status"] == "completed"
    assert processed["download_url"] == (
        f"/api/v1/jobs/{job_id}/download"
    )
    assert len(processed["assets"]) == 2

    download_response = client.get(
        f"/api/v1/jobs/{job_id}/download"
    )

    assert download_response.status_code == 200
    assert download_response.headers["content-type"].startswith(
        "application/pdf"
    )
    assert download_response.content.startswith(b"%PDF-")

    reader = PdfReader(
        BytesIO(download_response.content),
        strict=True,
    )
    assert len(reader.pages) >= 1

    extracted = "\n".join(
        page.extract_text() or "" for page in reader.pages
    )
    assert "Advanced Converter API Verification" in extracted
    assert "Real DOCX to PDF API end-to-end verification." in extracted

    with Session(engine) as db:
        output_asset = db.scalar(
            select(FileAsset).where(
                FileAsset.job_id == job_id,
                FileAsset.role == "output",
            )
        )

        assert output_asset is not None
        assert output_asset.extension == "pdf"
        assert output_asset.media_type == "application/pdf"
        assert output_asset.size_bytes == len(download_response.content)
        assert output_asset.sha256 == hashlib.sha256(
            download_response.content
        ).hexdigest()

        output_path = storage.resolve_storage_key(
            output_asset.storage_key
        )
        assert output_path.is_file()
        assert output_path.read_bytes() == download_response.content
