"""Integration tests for conversion job API endpoints."""

import hashlib
import shutil
import wave
from io import BytesIO
from uuid import uuid4

import pytest
from app.api.routes import jobs
from app.db.base import Base
from app.db.session import create_database_engine, get_db
from app.main import app
from app.models import ConversionJob, FileAsset
from app.services.conversion_worker import ConversionWorker
from app.services.media_ffmpeg import FFmpegAudioAdapter
from app.services.storage import StorageService
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session


def make_wav_bytes():
    """Generate a valid one-second PCM WAV file in memory."""

    buffer = BytesIO()

    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(44100)
        audio.writeframes(b"\x00\x00" * 44100)

    return buffer.getvalue()


@pytest.fixture
def jobs_environment(tmp_path, monkeypatch):
    """Create isolated database and storage for job API integration tests."""

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and FFprobe are required.")

    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'jobs_api.db').as_posix()}"
    )
    Base.metadata.create_all(engine)

    storage = StorageService(tmp_path / "jobs_api_storage")
    worker = ConversionWorker(
        storage=storage,
        adapter=FFmpegAudioAdapter(timeout_seconds=30),
    )

    monkeypatch.setattr(jobs, "conversion_worker", worker)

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


def create_queued_job(engine, storage):
    """Persist a queued WAV-to-MP3 job and its valid source file."""

    job_id = str(uuid4())
    asset_id = str(uuid4())
    content = make_wav_bytes()

    storage.create_job_directory(job_id)

    storage_key = storage.build_storage_key(
        job_id,
        asset_id,
        "wav",
    )

    source_path = storage.resolve_storage_key(storage_key)
    source_path.write_bytes(content)

    with Session(engine) as db:
        job = ConversionJob(
            id=job_id,
            status="queued",
            source_format="wav",
            target_format="mp3",
            input_size_bytes=len(content),
        )

        asset = FileAsset(
            id=asset_id,
            job_id=job_id,
            role="source",
            storage_key=storage_key,
            original_filename="api-test.wav",
            extension="wav",
            media_type="audio/wav",
            size_bytes=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )

        db.add_all([job, asset])
        db.commit()

    return job_id


def test_job_status_endpoint_returns_queued_job(jobs_environment):
    client, engine, storage = jobs_environment
    job_id = create_queued_job(engine, storage)

    response = client.get(f"/api/v1/jobs/{job_id}")

    assert response.status_code == 200

    payload = response.json()

    assert payload["job_id"] == job_id
    assert payload["status"] == "queued"
    assert payload["source_format"] == "wav"
    assert payload["target_format"] == "mp3"
    assert payload["download_url"] is None
    assert len(payload["assets"]) == 1


def test_process_endpoint_converts_and_registers_output(jobs_environment):
    client, engine, storage = jobs_environment
    job_id = create_queued_job(engine, storage)

    response = client.post(f"/api/v1/jobs/{job_id}/process")

    assert response.status_code == 200

    payload = response.json()

    assert payload["status"] == "completed"
    assert payload["output_size_bytes"] > 0
    assert payload["download_url"] == (
        f"/api/v1/jobs/{job_id}/download"
    )
    assert len(payload["assets"]) == 2

    with Session(engine) as db:
        job = db.get(ConversionJob, job_id)
        output = db.scalar(
            select(FileAsset).where(
                FileAsset.job_id == job_id,
                FileAsset.role == "output",
            )
        )

        assert job.status == "completed"
        assert output is not None
        assert storage.resolve_storage_key(output.storage_key).is_file()


def test_download_endpoint_returns_real_mp3(jobs_environment):
    client, engine, storage = jobs_environment
    job_id = create_queued_job(engine, storage)

    process_response = client.post(
        f"/api/v1/jobs/{job_id}/process"
    )
    assert process_response.status_code == 200

    response = client.get(
        f"/api/v1/jobs/{job_id}/download"
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("audio/mpeg")
    assert len(response.content) > 0
    assert response.headers.get("content-disposition") is not None


def test_download_rejected_before_conversion(jobs_environment):
    client, engine, storage = jobs_environment
    job_id = create_queued_job(engine, storage)

    response = client.get(
        f"/api/v1/jobs/{job_id}/download"
    )

    assert response.status_code == 409


def test_processing_same_job_twice_returns_conflict(jobs_environment):
    client, engine, storage = jobs_environment
    job_id = create_queued_job(engine, storage)

    first = client.post(
        f"/api/v1/jobs/{job_id}/process"
    )
    assert first.status_code == 200

    second = client.post(
        f"/api/v1/jobs/{job_id}/process"
    )
    assert second.status_code == 409


def test_unknown_job_returns_404(jobs_environment):
    client, _, _ = jobs_environment

    response = client.get(
        f"/api/v1/jobs/{uuid4()}"
    )

    assert response.status_code == 404


def test_job_history_returns_paginated_real_jobs(jobs_environment):
    client, engine, storage = jobs_environment
    first_id = create_queued_job(engine, storage)
    second_id = create_queued_job(engine, storage)

    response = client.get("/api/v1/jobs?limit=1&offset=0")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert payload["active_count"] == 2
    assert payload["limit"] == 1
    assert payload["offset"] == 0
    assert len(payload["items"]) == 1
    assert payload["items"][0]["status"] == "queued"
    assert payload["items"][0]["source_format"] == "wav"
    assert payload["items"][0]["target_format"] == "mp3"
    assert payload["items"][0]["assets"]

    next_response = client.get("/api/v1/jobs?limit=1&offset=1")
    assert next_response.status_code == 200
    next_payload = next_response.json()
    assert next_payload["total"] == 2
    assert len(next_payload["items"]) == 1
    assert next_payload["items"][0]["job_id"] != payload["items"][0]["job_id"]
    assert {
        payload["items"][0]["job_id"],
        next_payload["items"][0]["job_id"],
    } == {first_id, second_id}


def test_job_history_empty_database_returns_empty_page(jobs_environment):
    client, _, _ = jobs_environment

    response = client.get("/api/v1/jobs")

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "total": 0,
        "active_count": 0,
        "limit": 20,
        "offset": 0,
    }


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=101",
        "offset=-1",
    ],
)
def test_job_history_rejects_invalid_pagination(jobs_environment, query):
    client, _, _ = jobs_environment

    response = client.get(f"/api/v1/jobs?{query}")

    assert response.status_code == 422
