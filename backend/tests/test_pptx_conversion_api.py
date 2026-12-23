"""Real PPTX-to-PDF API end-to-end integration tests."""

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
from app.services.media_libreoffice import resolve_libreoffice_executable
from app.services.storage import StorageService
from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

pytestmark = pytest.mark.skipif(
    resolve_libreoffice_executable() is None,
    reason="LibreOffice is not installed.",
)


def make_pptx_bytes() -> bytes:
    """Create a genuine two-slide PowerPoint presentation."""

    presentation = Presentation()

    first_slide = presentation.slides.add_slide(
        presentation.slide_layouts[6]
    )
    first_box = first_slide.shapes.add_textbox(
        Inches(1), Inches(1), Inches(8), Inches(1)
    )
    first_box.text_frame.text = "Advanced Converter PPTX Verification"

    second_slide = presentation.slides.add_slide(
        presentation.slide_layouts[6]
    )
    second_box = second_slide.shapes.add_textbox(
        Inches(1), Inches(1), Inches(8), Inches(1)
    )
    second_box.text_frame.text = "Real PPTX to PDF API End-to-End Test"

    stream = BytesIO()
    presentation.save(stream)
    presentation.slide_width = Inches(13.333)
    return stream.getvalue()


@pytest.fixture
def pptx_api_environment(monkeypatch):
    """Provide isolated database and short-path storage."""

    temporary_root = tempfile.TemporaryDirectory(
        prefix="ac-pptx-api-",
        dir=tempfile.gettempdir(),
    )
    root = Path(temporary_root.name)

    engine = create_database_engine(
        f"sqlite:///{(root / 'pptx-api.db').as_posix()}"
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


def test_pptx_upload_process_and_pdf_download_end_to_end(
    pptx_api_environment,
):
    """Verify genuine PPTX upload, conversion, and PDF download."""

    client, engine, storage = pptx_api_environment
    content = make_pptx_bytes()

    upload_response = client.post(
        "/api/v1/uploads",
        data={"target_format": "pdf"},
        files={
            "file": (
                "presentation.pptx",
                content,
                (
                    "application/vnd.openxmlformats-officedocument."
                    "presentationml.presentation"
                ),
            )
        },
    )

    assert upload_response.status_code == 201, upload_response.text

    uploaded = upload_response.json()
    assert uploaded["source_format"] == "pptx"
    assert uploaded["target_format"] == "pdf"
    assert uploaded["status"] == "queued"
    assert uploaded["input_size_bytes"] == len(content)

    job_id = uploaded["job_id"]

    status_response = client.get(f"/api/v1/jobs/{job_id}")
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "queued"

    process_response = client.post(
        f"/api/v1/jobs/{job_id}/process"
    )

    assert process_response.status_code == 200, process_response.text

    processed = process_response.json()
    assert processed["status"] == "completed"
    assert processed["output_size_bytes"] > 0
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

    assert len(reader.pages) == 2

    extracted = "\n".join(
        page.extract_text() or "" for page in reader.pages
    )

    assert "Advanced Converter PPTX Verification" in extracted
    assert "Real PPTX to PDF API End-to-End Test" in extracted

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


def test_pptx_upload_rejects_fake_office_package(
    pptx_api_environment,
):
    """Reject invalid content disguised as a PPTX presentation."""

    client, _, _ = pptx_api_environment

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "pdf"},
        files={
            "file": (
                "fake.pptx",
                b"This is not a valid PPTX package.",
                (
                    "application/vnd.openxmlformats-officedocument."
                    "presentationml.presentation"
                ),
            )
        },
    )

    assert response.status_code == 422
