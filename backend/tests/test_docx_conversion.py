"""Tests for secure DOCX-to-TXT conversion."""

import hashlib
import zipfile
from io import BytesIO
from uuid import uuid4

import pytest
from app.api.routes import jobs, uploads
from app.db.base import Base
from app.db.session import create_database_engine, get_db
from app.main import app
from app.models import ConversionJob, FileAsset
from app.services.conversion_worker import ConversionWorker, JobProcessingError
from app.services.media_docx import DOCXConversionError, DOCXTextAdapter
from app.services.storage import StorageService
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session


def make_docx_bytes(with_table=True):
    document = Document()
    document.add_heading("DOCX extraction test", level=1)
    document.add_paragraph("This is a real Word document.")

    if with_table:
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "Name"
        table.cell(0, 1).text = "Amount"
        table.cell(1, 0).text = "Example"
        table.cell(1, 1).text = "125"

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_docx_adapter_extracts_paragraphs_and_tables(tmp_path):
    source = tmp_path / "source.docx"
    output = tmp_path / "result.txt"
    source.write_bytes(make_docx_bytes())

    result = DOCXTextAdapter().convert_docx_to_txt(source, output)
    text = output.read_text(encoding="utf-8")

    assert "DOCX extraction test" in text
    assert "This is a real Word document." in text
    assert "Name | Amount" in text
    assert "Example | 125" in text
    assert result.output_path == output.resolve()
    assert result.output_size_bytes == output.stat().st_size
    assert result.media_type.startswith("text/plain")


def test_docx_adapter_rejects_malformed_package(tmp_path):
    source = tmp_path / "broken.docx"
    output = tmp_path / "broken.txt"
    source.write_bytes(b"not a real office document")

    with pytest.raises(DOCXConversionError):
        DOCXTextAdapter().convert_docx_to_txt(source, output)

    assert not output.exists()


def test_docx_adapter_rejects_zip_without_office_document(tmp_path):
    import zipfile

    source = tmp_path / "fake.docx"
    output = tmp_path / "fake.txt"

    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("hello.txt", "not a Word document")

    with pytest.raises(DOCXConversionError, match="Office Open XML"):
        DOCXTextAdapter().convert_docx_to_txt(source, output)

    assert not output.exists()


def test_docx_adapter_rejects_wrong_extensions(tmp_path):
    source = tmp_path / "source.pdf"
    output = tmp_path / "result.txt"
    source.write_bytes(make_docx_bytes())

    with pytest.raises(DOCXConversionError, match="docx extension"):
        DOCXTextAdapter().convert_docx_to_txt(source, output)


def test_docx_adapter_never_overwrites_existing_output(tmp_path):
    source = tmp_path / "source.docx"
    output = tmp_path / "existing.txt"
    source.write_bytes(make_docx_bytes())
    output.write_bytes(b"preserve existing output")

    with pytest.raises(DOCXConversionError, match="already exists"):
        DOCXTextAdapter().convert_docx_to_txt(source, output)

    assert output.read_bytes() == b"preserve existing output"


def test_docx_adapter_rejects_empty_document(tmp_path):
    source = tmp_path / "empty.docx"
    output = tmp_path / "empty.txt"

    document = Document()
    document.save(source)

    with pytest.raises(DOCXConversionError, match="no extractable text"):
        DOCXTextAdapter().convert_docx_to_txt(source, output)

    assert not output.exists()


def test_docx_worker_completes_real_docx_to_txt_job(tmp_path):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'docx-worker.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    storage = StorageService(tmp_path / "docx-worker-storage")
    worker = ConversionWorker(storage=storage)

    try:
        with Session(engine, expire_on_commit=False) as db:
            job_id = str(uuid4())
            asset_id = str(uuid4())
            content = make_docx_bytes()
            storage.create_job_directory(job_id)
            key = storage.build_storage_key(job_id, asset_id, "docx")
            source_path = storage.resolve_storage_key(key)
            source_path.write_bytes(content)

            db.add_all([
                ConversionJob(
                    id=job_id,
                    status="queued",
                    source_format="docx",
                    target_format="txt",
                    input_size_bytes=len(content),
                ),
                FileAsset(
                    id=asset_id,
                    job_id=job_id,
                    role="source",
                    storage_key=key,
                    original_filename="worker-source.docx",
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

            output_path = storage.resolve_storage_key(output_asset.storage_key)
            assert "This is a real Word document." in output_path.read_text(
                encoding="utf-8"
            )
    finally:
        engine.dispose()


def test_docx_worker_records_invalid_document_failure(tmp_path):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'docx-failure.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    storage = StorageService(tmp_path / "docx-failure-storage")
    worker = ConversionWorker(storage=storage)

    try:
        with Session(engine, expire_on_commit=False) as db:
            job_id = str(uuid4())
            asset_id = str(uuid4())
            content = b"invalid docx package"
            storage.create_job_directory(job_id)
            key = storage.build_storage_key(job_id, asset_id, "docx")
            storage.resolve_storage_key(key).write_bytes(content)

            db.add_all([
                ConversionJob(
                    id=job_id,
                    status="queued",
                    source_format="docx",
                    target_format="txt",
                    input_size_bytes=len(content),
                ),
                FileAsset(
                    id=asset_id,
                    job_id=job_id,
                    role="source",
                    storage_key=key,
                    original_filename="broken.docx",
                    extension="docx",
                    media_type="application/octet-stream",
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
def docx_api_environment(tmp_path, monkeypatch):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'docx-api.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    storage = StorageService(tmp_path / "docx-api-storage")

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


def test_docx_upload_process_and_download_end_to_end(docx_api_environment):
    client, engine, storage = docx_api_environment
    content = make_docx_bytes()

    upload_response = client.post(
        "/api/v1/uploads",
        data={"target_format": "txt"},
        files={
            "file": (
                "end-to-end.docx",
                content,
                "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.document",
            )
        },
    )

    assert upload_response.status_code == 201
    uploaded = upload_response.json()
    assert uploaded["source_format"] == "docx"
    assert uploaded["target_format"] == "txt"
    assert uploaded["status"] == "queued"

    job_id = uploaded["job_id"]
    process_response = client.post(f"/api/v1/jobs/{job_id}/process")

    assert process_response.status_code == 200
    processed = process_response.json()
    assert processed["status"] == "completed"
    assert len(processed["assets"]) == 2

    download_response = client.get(f"/api/v1/jobs/{job_id}/download")
    assert download_response.status_code == 200
    assert download_response.headers["content-type"].startswith("text/plain")
    assert b"This is a real Word document." in download_response.content

    with Session(engine) as db:
        output_asset = db.scalar(
            select(FileAsset).where(
                FileAsset.job_id == job_id,
                FileAsset.role == "output",
            )
        )
        assert output_asset is not None
        assert output_asset.sha256 == hashlib.sha256(
            download_response.content
        ).hexdigest()
        output_path = storage.resolve_storage_key(output_asset.storage_key)
        assert output_path.read_bytes() == download_response.content


def test_docx_upload_rejects_fake_office_package(docx_api_environment):
    client, _, _ = docx_api_environment

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "txt"},
        files={
            "file": (
                "fake.docx",
                b"this is not a valid docx package",
                "application/octet-stream",
            )
        },
    )

    assert response.status_code == 422


def test_txt_adapter_creates_verified_docx_and_preserves_lines(tmp_path):
    source = tmp_path / "source.txt"
    output = tmp_path / "result.docx"
    expected = "First line\\nSecond line\\n\\nFourth line\\n"
    source.write_text(expected, encoding="utf-8", newline="")

    result = DOCXTextAdapter().convert_txt_to_docx(source, output)
    reopened = Document(str(output))
    actual = "\\n".join(paragraph.text for paragraph in reopened.paragraphs)

    assert actual == expected
    assert result.output_path == output.resolve()
    assert result.output_size_bytes == output.stat().st_size
    assert result.media_type == (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )


def test_txt_adapter_rejects_invalid_utf8(tmp_path):
    source = tmp_path / "invalid.txt"
    output = tmp_path / "invalid.docx"
    source.write_bytes(
        bytes([
            118, 97, 108, 105, 100, 32, 112, 114, 101, 102,
            105, 120, 255, 105, 110, 118, 97, 108, 105, 100,
        ])
    )

    with pytest.raises(DOCXConversionError, match="valid UTF-8"):
        DOCXTextAdapter().convert_txt_to_docx(source, output)

    assert not output.exists()


def test_txt_adapter_rejects_empty_or_whitespace_input(tmp_path):
    for name, content in (("empty", b""), ("blank", bytes([32, 32, 10, 9]))):
        source = tmp_path / f"{name}.txt"
        output = tmp_path / f"{name}.docx"
        source.write_bytes(content)

        with pytest.raises(DOCXConversionError):
            DOCXTextAdapter().convert_txt_to_docx(source, output)

        assert not output.exists()


def test_txt_adapter_never_overwrites_existing_docx(tmp_path):
    source = tmp_path / "source.txt"
    output = tmp_path / "existing.docx"
    source.write_text("Do not overwrite.", encoding="utf-8")
    output.write_bytes(b"existing destination")

    with pytest.raises(DOCXConversionError, match="already exists"):
        DOCXTextAdapter().convert_txt_to_docx(source, output)

    assert output.read_bytes() == b"existing destination"


def test_txt_adapter_rejects_oversized_input(tmp_path):
    from app.services.media_docx import MAX_TXT_INPUT_BYTES

    source = tmp_path / "large.txt"
    output = tmp_path / "large.docx"
    source.write_bytes(b"x" * (MAX_TXT_INPUT_BYTES + 1))

    with pytest.raises(DOCXConversionError, match="size limit"):
        DOCXTextAdapter().convert_txt_to_docx(source, output)

    assert not output.exists()


def test_txt_upload_process_and_download_end_to_end(docx_api_environment):
    client, engine, storage = docx_api_environment
    text_content = "First paragraph.\\nSecond paragraph.\\n\\nLast paragraph.\\n"

    upload_response = client.post(
        "/api/v1/uploads",
        data={"target_format": "docx"},
        files={
            "file": (
                "source.txt",
                text_content.encode("utf-8"),
                "text/plain",
            )
        },
    )

    assert upload_response.status_code == 201
    uploaded = upload_response.json()
    assert uploaded["source_format"] == "txt"
    assert uploaded["target_format"] == "docx"
    assert uploaded["status"] == "queued"

    job_id = uploaded["job_id"]
    process_response = client.post(f"/api/v1/jobs/{job_id}/process")

    assert process_response.status_code == 200
    processed = process_response.json()
    assert processed["status"] == "completed"
    assert len(processed["assets"]) == 2

    download_response = client.get(f"/api/v1/jobs/{job_id}/download")
    assert download_response.status_code == 200
    assert download_response.content.startswith(b"PK")
    assert "word/document.xml" in zipfile.ZipFile(
        BytesIO(download_response.content)
    ).namelist()

    downloaded_docx = Document(BytesIO(download_response.content))
    downloaded_text = "\\n".join(
        paragraph.text for paragraph in downloaded_docx.paragraphs
    )
    assert downloaded_text == text_content

    with Session(engine) as db:
        output_asset = db.scalar(
            select(FileAsset).where(
                FileAsset.job_id == job_id,
                FileAsset.role == "output",
            )
        )
        assert output_asset is not None
        assert output_asset.sha256 == hashlib.sha256(
            download_response.content
        ).hexdigest()
        output_path = storage.resolve_storage_key(output_asset.storage_key)
        assert output_path.read_bytes() == download_response.content


def test_txt_upload_process_rejects_invalid_utf8(docx_api_environment):
    client, _, _ = docx_api_environment
    upload_response = client.post(
        "/api/v1/uploads",
        data={"target_format": "docx"},
        files={
            "file": (
                "invalid.txt",
                bytes([98, 97, 100, 255, 116, 101, 120, 116]),
                "text/plain",
            )
        },
    )
    assert upload_response.status_code == 201

    job_id = upload_response.json()["job_id"]
    process_response = client.post(f"/api/v1/jobs/{job_id}/process")

    # jobs.py intentionally maps JobProcessingError to HTTP 500.
    assert process_response.status_code == 500

    status_response = client.get(f"/api/v1/jobs/{job_id}")
    assert status_response.status_code == 200

    job_status = status_response.json()
    assert job_status["status"] == "failed"
    assert job_status["error_code"] == "CONVERSION_FAILED"
