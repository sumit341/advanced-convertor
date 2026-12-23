"""End-to-end WAV upload, conversion, and download test."""

import hashlib
import shutil
import wave
from io import BytesIO

import pytest
from app.api.routes import jobs, uploads
from app.db.base import Base
from app.db.session import create_database_engine, get_db
from app.main import app
from app.models import ConversionJob, FileAsset
from app.services.conversion_worker import ConversionWorker
from app.services.media_ffmpeg import FFmpegAudioAdapter
from app.services.storage import StorageService
from app.services.upload import UploadService
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session


def make_wav_bytes() -> bytes:
    """Generate a valid one-second PCM WAV file."""

    buffer = BytesIO()

    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(44100)
        audio.writeframes(b"\x00\x00" * 44100)

    return buffer.getvalue()


@pytest.fixture
def e2e_environment(tmp_path, monkeypatch):
    """Provide isolated API database and storage."""

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and FFprobe are required.")

    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'e2e.db').as_posix()}"
    )
    Base.metadata.create_all(engine)

    storage = StorageService(tmp_path / "e2e_storage")

    worker = ConversionWorker(
        storage=storage,
        adapter=FFmpegAudioAdapter(timeout_seconds=30),
    )

    monkeypatch.setattr(uploads, "upload_service", UploadService(storage))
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


def test_complete_wav_upload_conversion_and_download(e2e_environment):
    client, engine, storage = e2e_environment
    original = make_wav_bytes()

    # 1. Upload a genuine WAV file through the public upload endpoint.
    upload_response = client.post(
        "/api/v1/uploads",
        data={"target_format": "mp3"},
        files={"file": ("e2e-test.wav", original, "audio/wav")},
    )

    assert upload_response.status_code == 201, upload_response.text

    upload_data = upload_response.json()
    job_id = upload_data["job_id"]

    assert upload_data["status"] == "queued"
    assert upload_data["source_format"] == "wav"
    assert upload_data["target_format"] == "mp3"
    assert upload_data["input_size_bytes"] == len(original)

    # 2. Verify the job is visible through the status endpoint.
    status_response = client.get(f"/api/v1/jobs/{job_id}")
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "queued"

    # 3. Execute the real conversion through the processing endpoint.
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

    # 4. Verify persisted job and output asset metadata.
    with Session(engine) as db:
        job = db.get(ConversionJob, job_id)
        output_asset = db.scalar(
            select(FileAsset).where(
                FileAsset.job_id == job_id,
                FileAsset.role == "output",
            )
        )

        assert job is not None
        assert job.status == "completed"
        assert output_asset is not None

        output_path = storage.resolve_storage_key(
            output_asset.storage_key
        )

        assert output_path.is_file()
        assert output_path.stat().st_size == output_asset.size_bytes

        expected_hash = output_asset.sha256

    # 5. Download the converted MP3 through the public endpoint.
    download_response = client.get(
        f"/api/v1/jobs/{job_id}/download"
    )

    assert download_response.status_code == 200
    assert download_response.headers["content-type"].startswith(
        "audio/mpeg"
    )
    assert len(download_response.content) > 0

    # 6. Verify downloaded bytes match the stored output checksum.
    downloaded_hash = hashlib.sha256(
        download_response.content
    ).hexdigest()

    assert downloaded_hash == expected_hash

    # 7. Confirm the final status endpoint reports completion.
    final_status = client.get(f"/api/v1/jobs/{job_id}")

    assert final_status.status_code == 200
    assert final_status.json()["status"] == "completed"


def test_fake_wav_content_is_rejected(e2e_environment):
    client, _, _ = e2e_environment

    response = client.post(
        "/api/v1/uploads",
        data={"target_format": "mp3"},
        files={
            "file": (
                "fake.wav",
                b"this is not a real wav file",
                "audio/wav",
            )
        },
    )

    assert response.status_code == 422
