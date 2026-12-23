"""API integration tests for standalone PDF merge."""

from io import BytesIO

import pytest
from app.api.routes import jobs, pdf_tools, uploads
from app.config import settings
from app.db.base import Base
from app.db.session import create_database_engine, get_db
from app.main import app
from app.services.conversion_worker import ConversionWorker
from app.services.storage import StorageService
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from sqlalchemy.orm import Session


def make_pdf_bytes(width: float = 300, height: float = 400) -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=width, height=height)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.fixture
def pdf_merge_client(tmp_path, monkeypatch):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'pdf-merge-api.db').as_posix()}"
    )
    Base.metadata.create_all(engine)

    storage = StorageService(tmp_path / "pdf-merge-storage")
    monkeypatch.setattr(
        uploads, "upload_service", uploads.UploadService(storage)
    )
    monkeypatch.setattr(
        jobs, "conversion_worker", ConversionWorker(storage=storage)
    )

    def override_get_db():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def upload_parts(*items):
    return [
        ("files", (filename, content, "application/pdf"))
        for filename, content in items
    ]


def test_merge_two_pdfs_returns_valid_download(pdf_merge_client):
    first_pdf = make_pdf_bytes(300, 400)
    second_pdf = make_pdf_bytes(500, 600)

    response = pdf_merge_client.post(
        "/api/v1/pdf-tools/merge",
        files=upload_parts(
            ("first.pdf", first_pdf),
            ("second.pdf", second_pdf),
        ),
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert 'filename="merged.pdf"' in response.headers["content-disposition"]
    assert response.headers["x-merged-file-count"] == "2"
    assert response.headers["x-merged-page-count"] == "2"

    reader = PdfReader(BytesIO(response.content))
    assert len(reader.pages) == 2
    assert float(reader.pages[0].mediabox.width) == 300
    assert float(reader.pages[0].mediabox.height) == 400
    assert float(reader.pages[1].mediabox.width) == 500
    assert float(reader.pages[1].mediabox.height) == 600


def test_merge_rejects_invalid_pdf_content(pdf_merge_client):
    response = pdf_merge_client.post(
        "/api/v1/pdf-tools/merge",
        files=upload_parts(
            ("first.pdf", b"not a real PDF"),
            ("second.pdf", make_pdf_bytes()),
        ),
    )

    assert response.status_code == 422


def test_merge_rejects_non_pdf_extension(pdf_merge_client):
    response = pdf_merge_client.post(
        "/api/v1/pdf-tools/merge",
        files=upload_parts(
            ("first.txt", make_pdf_bytes()),
            ("second.pdf", make_pdf_bytes()),
        ),
    )

    assert response.status_code == 422
    assert "PDF extension" in response.json()["detail"]


@pytest.mark.parametrize("file_count", [0, 1, 21])
def test_merge_rejects_invalid_file_count(pdf_merge_client, file_count):
    files = upload_parts(
        *[
            (f"file-{index}.pdf", make_pdf_bytes())
            for index in range(file_count)
        ]
    )

    response = pdf_merge_client.post(
        "/api/v1/pdf-tools/merge",
        files=files if files else None,
    )

    assert response.status_code == 422


def test_merge_rejects_empty_pdf(pdf_merge_client):
    response = pdf_merge_client.post(
        "/api/v1/pdf-tools/merge",
        files=upload_parts(
            ("empty.pdf", b""),
            ("second.pdf", make_pdf_bytes()),
        ),
    )

    assert response.status_code == 422


def test_merge_enforces_combined_input_size_limit(
    pdf_merge_client, monkeypatch
):
    monkeypatch.setattr(settings, "max_upload_size_bytes", 100)

    response = pdf_merge_client.post(
        "/api/v1/pdf-tools/merge",
        files=upload_parts(
            ("first.pdf", make_pdf_bytes()),
            ("second.pdf", make_pdf_bytes()),
        ),
    )

    assert response.status_code == 413
    assert "upload limit" in response.json()["detail"].lower()


def test_merge_cleans_temporary_directory_after_download(
    pdf_merge_client, tmp_path, monkeypatch
):
    import tempfile

    original_mkdtemp = tempfile.mkdtemp
    created_directories = []

    def tracked_mkdtemp(prefix):
        directory = original_mkdtemp(prefix=prefix, dir=tmp_path)
        created_directories.append(directory)
        return directory

    monkeypatch.setattr(pdf_tools.tempfile, "mkdtemp", tracked_mkdtemp)

    response = pdf_merge_client.post(
        "/api/v1/pdf-tools/merge",
        files=upload_parts(
            ("first.pdf", make_pdf_bytes()),
            ("second.pdf", make_pdf_bytes()),
        ),
    )

    assert response.status_code == 200
    assert len(created_directories) == 1
    assert not __import__("pathlib").Path(created_directories[0]).exists()
