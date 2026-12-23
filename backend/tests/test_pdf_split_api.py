"""API integration tests for PDF split operations."""

import zipfile
from io import BytesIO

import pytest
from app.api.routes import jobs, uploads
from app.config import settings
from app.db.base import Base
from app.db.session import create_database_engine, get_db
from app.main import app
from app.services.conversion_worker import ConversionWorker
from app.services.storage import StorageService
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter


def make_pdf_bytes(page_count=4):
    writer = PdfWriter()
    for index in range(page_count):
        writer.add_blank_page(width=300 + index * 10, height=400 + index * 10)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.fixture
def pdf_split_client(tmp_path, monkeypatch):
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'pdf-split-api.db').as_posix()}"
    )
    Base.metadata.create_all(engine)

    storage = StorageService(tmp_path / "pdf-split-storage")
    monkeypatch.setattr(uploads, "upload_service", uploads.UploadService(storage))
    monkeypatch.setattr(jobs, "conversion_worker", ConversionWorker(storage=storage))

    def override_get_db():
        from sqlalchemy.orm import Session

        with Session(engine, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def pdf_upload(content=None, filename="source.pdf"):
    return {
        "file": (
            filename,
            make_pdf_bytes() if content is None else content,
            "application/pdf",
        )
    }


def read_zip(response):
    return zipfile.ZipFile(BytesIO(response.content))


def test_extract_selected_pages_returns_pdf_in_requested_order(pdf_split_client):
    response = pdf_split_client.post(
        "/api/v1/pdf-tools/split/extract",
        files=pdf_upload(),
        data={"pages": "4,1,2"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert 'filename="extracted.pdf"' in response.headers["content-disposition"]
    assert response.headers["x-extracted-page-count"] == "3"

    reader = PdfReader(BytesIO(response.content))
    assert len(reader.pages) == 3
    assert [float(page.mediabox.width) for page in reader.pages] == [330, 300, 310]


@pytest.mark.parametrize("pages", ["", "1,,2", "0", "1-2", "1,1", "abc"])
def test_extract_rejects_invalid_page_selection(pdf_split_client, pages):
    response = pdf_split_client.post(
        "/api/v1/pdf-tools/split/extract",
        files=pdf_upload(),
        data={"pages": pages},
    )
    assert response.status_code == 422


def test_extract_rejects_non_pdf_extension(pdf_split_client):
    response = pdf_split_client.post(
        "/api/v1/pdf-tools/split/extract",
        files=pdf_upload(filename="source.txt"),
        data={"pages": "1"},
    )
    assert response.status_code == 422


def test_extract_rejects_invalid_pdf_content(pdf_split_client):
    response = pdf_split_client.post(
        "/api/v1/pdf-tools/split/extract",
        files=pdf_upload(b"not a PDF"),
        data={"pages": "1"},
    )
    assert response.status_code == 422


def test_extract_enforces_upload_limit(pdf_split_client, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_size_bytes", 100)
    response = pdf_split_client.post(
        "/api/v1/pdf-tools/split/extract",
        files=pdf_upload(),
        data={"pages": "1"},
    )
    assert response.status_code == 413


def test_split_ranges_returns_individual_pdfs_in_zip(pdf_split_client):
    response = pdf_split_client.post(
        "/api/v1/pdf-tools/split/ranges",
        files=pdf_upload(),
        data={"ranges": "1-2,4-4"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
    assert response.headers["x-split-file-count"] == "2"
    assert response.headers["x-split-page-count"] == "3"

    with read_zip(response) as archive:
        assert archive.testzip() is None
        assert archive.namelist() == ["range-001.pdf", "range-002.pdf"]
        first = PdfReader(BytesIO(archive.read("range-001.pdf")))
        second = PdfReader(BytesIO(archive.read("range-002.pdf")))
        assert len(first.pages) == 2
        assert len(second.pages) == 1
        assert float(first.pages[0].mediabox.width) == 300
        assert float(second.pages[0].mediabox.width) == 330


@pytest.mark.parametrize("ranges", ["", "1", "0-2", "3-2", "1-2,2-3", "a-b"])
def test_split_ranges_rejects_invalid_ranges(pdf_split_client, ranges):
    response = pdf_split_client.post(
        "/api/v1/pdf-tools/split/ranges",
        files=pdf_upload(),
        data={"ranges": ranges},
    )
    assert response.status_code == 422


def test_split_every_page_returns_one_pdf_per_page(pdf_split_client):
    response = pdf_split_client.post(
        "/api/v1/pdf-tools/split/every-page",
        files=pdf_upload(),
    )

    assert response.status_code == 200
    assert response.headers["x-split-file-count"] == "4"
    assert response.headers["x-split-page-count"] == "4"

    with read_zip(response) as archive:
        assert archive.testzip() is None
        assert archive.namelist() == [
            "page-001.pdf",
            "page-002.pdf",
            "page-003.pdf",
            "page-004.pdf",
        ]

        for name in archive.namelist():
            reader = PdfReader(BytesIO(archive.read(name)))
            assert len(reader.pages) == 1


def test_every_page_rejects_invalid_pdf(pdf_split_client):
    response = pdf_split_client.post(
        "/api/v1/pdf-tools/split/every-page",
        files=pdf_upload(b"invalid"),
    )
    assert response.status_code == 422


def test_split_endpoints_are_registered_in_openapi(pdf_split_client):
    schema = pdf_split_client.get("/openapi.json").json()
    paths = schema["paths"]

    assert "/api/v1/pdf-tools/split/extract" in paths
    assert "/api/v1/pdf-tools/split/ranges" in paths
    assert "/api/v1/pdf-tools/split/every-page" in paths
