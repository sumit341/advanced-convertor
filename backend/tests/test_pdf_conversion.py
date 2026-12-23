"""Real PDF-to-TXT adapter, worker, upload, and download tests."""

import hashlib
from io import BytesIO
from uuid import uuid4

import pytest
from app.api.routes import jobs, uploads
from app.db.base import Base
from app.db.session import create_database_engine, get_db
from app.main import app
from app.models import ConversionJob, FileAsset
from app.services.conversion_worker import (
    ConversionWorker,
    JobProcessingError,
)
from app.services.media_pdf import PDFConversionError, PDFTextAdapter
from app.services.storage import StorageService
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
)
from sqlalchemy import select
from sqlalchemy.orm import Session


def make_pdf_bytes(text="Hello PDF extraction", page_count=1, encrypted=False):
    """Build a small valid PDF with real embedded text, without external tools."""

    writer = PdfWriter()
    for _ in range(page_count):
        page = writer.add_blank_page(width=300, height=300)
        if text:
            font = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({
                    NameObject("/F1"): font,
                }),
            })
            stream = DecodedStreamObject()
            safe_text = (
                text.replace("\\", "\\\\")
                .replace("(", "\\(")
                .replace(")", "\\)")
            )
            stream.set_data(
                f"BT /F1 12 Tf 40 200 Td ({safe_text}) Tj ET".encode("ascii")
            )
            page[NameObject("/Contents")] = writer._add_object(stream)

    if encrypted:
        writer.encrypt("test-password")

    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_pdf_adapter_extracts_real_embedded_text(tmp_path):
    source = tmp_path / "source.pdf"
    output = tmp_path / "result.txt"
    source.write_bytes(make_pdf_bytes("A real PDF text extraction test"))

    result = PDFTextAdapter().convert_pdf_to_txt(source, output)

    content = output.read_text(encoding="utf-8")
    assert "A real PDF text extraction test" in content
    assert "--- Page 1 ---" in content
    assert result.output_path == output.resolve()
    assert result.output_size_bytes == output.stat().st_size
    assert result.media_type.startswith("text/plain")
    assert result.output_size_bytes > 0


def test_pdf_adapter_rejects_malformed_pdf(tmp_path):
    source = tmp_path / "broken.pdf"
    output = tmp_path / "broken.txt"
    source.write_bytes(b"%PDF-1.7\nthis is not a valid PDF document")

    with pytest.raises(PDFConversionError):
        PDFTextAdapter().convert_pdf_to_txt(source, output)

    assert not output.exists()


def test_pdf_adapter_rejects_encrypted_pdf(tmp_path):
    source = tmp_path / "locked.pdf"
    output = tmp_path / "locked.txt"
    source.write_bytes(make_pdf_bytes(encrypted=True))

    with pytest.raises(PDFConversionError, match="Encrypted PDFs"):
        PDFTextAdapter().convert_pdf_to_txt(source, output)

    assert not output.exists()


def test_pdf_adapter_rejects_pdf_without_extractable_text(tmp_path):
    source = tmp_path / "scanned.pdf"
    output = tmp_path / "scanned.txt"
    source.write_bytes(make_pdf_bytes(text=""))

    with pytest.raises(PDFConversionError, match="no extractable text"):
        PDFTextAdapter().convert_pdf_to_txt(source, output)

    assert not output.exists()


def test_pdf_adapter_enforces_page_limit(tmp_path):
    source = tmp_path / "two-pages.pdf"
    output = tmp_path / "two-pages.txt"
    source.write_bytes(make_pdf_bytes(page_count=2))

    with pytest.raises(PDFConversionError, match="page processing limit"):
        PDFTextAdapter(max_pages=1).convert_pdf_to_txt(source, output)

    assert not output.exists()


def test_pdf_adapter_never_overwrites_existing_output(tmp_path):
    source = tmp_path / "source.pdf"
    output = tmp_path / "existing.txt"
    source.write_bytes(make_pdf_bytes())
    output.write_bytes(b"preserve this existing file")

    with pytest.raises(PDFConversionError, match="already exists"):
        PDFTextAdapter().convert_pdf_to_txt(source, output)

    assert output.read_bytes() == b"preserve this existing file"


def test_pdf_worker_completes_real_pdf_to_txt_job(tmp_path):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'pdf-worker.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    storage = StorageService(tmp_path / "pdf-worker-storage")
    worker = ConversionWorker(storage=storage)

    try:
        with Session(engine, expire_on_commit=False) as db:
            job_id = str(uuid4())
            asset_id = str(uuid4())
            content = make_pdf_bytes("Worker extracted this exact text")
            storage.create_job_directory(job_id)
            key = storage.build_storage_key(job_id, asset_id, "pdf")
            source_path = storage.resolve_storage_key(key)
            source_path.write_bytes(content)

            db.add_all([
                ConversionJob(
                    id=job_id,
                    status="queued",
                    source_format="pdf",
                    target_format="txt",
                    input_size_bytes=len(content),
                ),
                FileAsset(
                    id=asset_id,
                    job_id=job_id,
                    role="source",
                    storage_key=key,
                    original_filename="worker-source.pdf",
                    extension="pdf",
                    media_type="application/pdf",
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                ),
            ])
            db.commit()

            job = worker.process_job(job_id, db)
            assert job.status == "completed"
            assert job.output_size_bytes > 0

            output_asset = db.scalar(
                select(FileAsset).where(
                    FileAsset.job_id == job_id,
                    FileAsset.role == "output",
                )
            )
            assert output_asset is not None
            assert output_asset.extension == "txt"
            assert output_asset.media_type.startswith("text/plain")
            assert output_asset.original_filename == "worker-source.txt"
            assert len(output_asset.sha256) == 64

            output_path = storage.resolve_storage_key(output_asset.storage_key)
            assert "Worker extracted this exact text" in output_path.read_text(
                encoding="utf-8"
            )
    finally:
        engine.dispose()


def test_pdf_worker_records_conversion_failure_without_output(tmp_path):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'pdf-failure.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    storage = StorageService(tmp_path / "pdf-failure-storage")
    worker = ConversionWorker(storage=storage)

    try:
        with Session(engine, expire_on_commit=False) as db:
            job_id = str(uuid4())
            asset_id = str(uuid4())
            content = b"%PDF-1.7\nmalformed content"
            storage.create_job_directory(job_id)
            key = storage.build_storage_key(job_id, asset_id, "pdf")
            source_path = storage.resolve_storage_key(key)
            source_path.write_bytes(content)

            db.add_all([
                ConversionJob(
                    id=job_id,
                    status="queued",
                    source_format="pdf",
                    target_format="txt",
                    input_size_bytes=len(content),
                ),
                FileAsset(
                    id=asset_id,
                    job_id=job_id,
                    role="source",
                    storage_key=key,
                    original_filename="broken.pdf",
                    extension="pdf",
                    media_type="application/pdf",
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                ),
            ])
            db.commit()

            with pytest.raises(JobProcessingError):
                worker.process_job(job_id, db)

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


@pytest.fixture
def pdf_api_environment(tmp_path, monkeypatch):
    """Use isolated SQLite and local storage for the PDF API E2E test."""

    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'pdf-api.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    storage = StorageService(tmp_path / "pdf-api-storage")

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


def test_pdf_upload_process_and_download_end_to_end(pdf_api_environment):
    client, engine, storage = pdf_api_environment
    pdf_content = make_pdf_bytes("Full API PDF conversion verified")

    upload_response = client.post(
        "/api/v1/uploads",
        data={"target_format": "txt"},
        files={
            "file": (
                "end-to-end.pdf",
                pdf_content,
                "application/pdf",
            )
        },
    )

    assert upload_response.status_code == 201
    uploaded = upload_response.json()
    assert uploaded["source_format"] == "pdf"
    assert uploaded["target_format"] == "txt"
    assert uploaded["status"] == "queued"
    assert uploaded["input_size_bytes"] == len(pdf_content)

    job_id = uploaded["job_id"]
    process_response = client.post(f"/api/v1/jobs/{job_id}/process")

    assert process_response.status_code == 200
    processed = process_response.json()
    assert processed["status"] == "completed"
    assert processed["download_url"] == f"/api/v1/jobs/{job_id}/download"
    assert len(processed["assets"]) == 2

    download_response = client.get(f"/api/v1/jobs/{job_id}/download")
    assert download_response.status_code == 200
    assert download_response.headers["content-type"].startswith("text/plain")
    assert b"Full API PDF conversion verified" in download_response.content

    with Session(engine) as db:
        output_asset = db.scalar(
            select(FileAsset).where(
                FileAsset.job_id == job_id,
                FileAsset.role == "output",
            )
        )
        assert output_asset is not None
        assert output_asset.extension == "txt"
        assert output_asset.sha256 == hashlib.sha256(
            download_response.content
        ).hexdigest()
        output_path = storage.resolve_storage_key(output_asset.storage_key)
        assert output_path.read_bytes() == download_response.content


def test_pdf_upload_rejects_invalid_pdf_signature(pdf_api_environment):
    client, _, _ = pdf_api_environment

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "txt"},
        files={
            "file": (
                "not-a-pdf.pdf",
                b"this is not a PDF file",
                "application/pdf",
            )
        },
    )

    assert response.status_code == 422
    assert "PDF header" in response.json()["detail"]
