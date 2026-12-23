"""Integration tests for the conversion worker."""

import hashlib
import shutil
import wave

import pytest
from app.db.base import Base
from app.db.session import create_database_engine
from app.models import ConversionJob, FileAsset
from app.services.conversion_worker import (
    ConversionWorker,
    JobNotAvailableError,
    JobProcessingError,
)
from app.services.media_ffmpeg import FFmpegAudioAdapter
from app.services.storage import StorageService
from sqlalchemy import select
from sqlalchemy.orm import Session


@pytest.fixture
def worker_environment(tmp_path):
    """Create an isolated database, storage root, and real FFmpeg worker."""

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and FFprobe are required.")

    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'worker.db').as_posix()}"
    )
    Base.metadata.create_all(engine)

    storage = StorageService(tmp_path / "worker_storage")
    adapter = FFmpegAudioAdapter(timeout_seconds=30)
    worker = ConversionWorker(storage=storage, adapter=adapter)

    try:
        with Session(engine, expire_on_commit=False) as db:
            yield db, storage, worker
    finally:
        engine.dispose()


def create_wav(path):
    """Create a valid one-second PCM WAV file."""

    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(44100)
        audio.writeframes(b"\x00\x00" * 44100)


def create_job(db, storage, content, filename="sample.wav"):
    """Create a queued WAV job and its source asset."""

    from uuid import uuid4

    job_id = str(uuid4())
    asset_id = str(uuid4())

    storage.create_job_directory(job_id)
    storage_key = storage.build_storage_key(job_id, asset_id, "wav")
    source_path = storage.resolve_storage_key(storage_key)
    source_path.write_bytes(content)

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
        original_filename=filename,
        extension="wav",
        media_type="audio/wav",
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )

    db.add_all([job, asset])
    db.commit()

    return job_id, source_path


def test_worker_completes_real_wav_to_mp3_job(worker_environment):
    db, storage, worker = worker_environment

    from pathlib import Path
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as temporary:
        wav_path = Path(temporary) / "source.wav"
        create_wav(wav_path)
        content = wav_path.read_bytes()

    job_id, _ = create_job(db, storage, content)

    job = worker.process_job(job_id, db)

    assert job.status == "completed"
    assert job.output_size_bytes > 0
    assert job.completed_at is not None

    assets = db.scalars(
        select(FileAsset).where(FileAsset.job_id == job_id)
    ).all()

    output_assets = [asset for asset in assets if asset.role == "output"]
    assert len(output_assets) == 1

    output_asset = output_assets[0]
    output_path = storage.resolve_storage_key(output_asset.storage_key)

    assert output_path.is_file()
    assert output_path.stat().st_size == output_asset.size_bytes
    assert output_asset.extension == "mp3"
    assert output_asset.media_type == "audio/mpeg"
    assert len(output_asset.sha256) == 64


def test_worker_rejects_duplicate_processing(worker_environment):
    db, storage, worker = worker_environment

    job_id, _ = create_job(db, storage, b"placeholder")

    # First claim the job without executing it.
    db.execute(
        __import__("sqlalchemy").update(ConversionJob)
        .where(ConversionJob.id == job_id)
        .values(status="processing")
    )
    db.commit()

    with pytest.raises(JobNotAvailableError):
        worker.process_job(job_id, db)

    assert db.get(ConversionJob, job_id).status == "processing"


def test_worker_marks_invalid_audio_as_failed(worker_environment):
    db, storage, worker = worker_environment

    job_id, _ = create_job(
        db,
        storage,
        b"This is not valid WAV content.",
    )

    with pytest.raises(JobProcessingError):
        worker.process_job(job_id, db)

    db.expire_all()
    job = db.get(ConversionJob, job_id)

    assert job.status == "failed"
    assert job.error_code == "CONVERSION_FAILED"
    assert job.output_size_bytes is None

    output_assets = db.scalars(
        select(FileAsset).where(
            FileAsset.job_id == job_id,
            FileAsset.role == "output",
        )
    ).all()

    assert output_assets == []


def test_worker_rejects_source_size_mismatch(worker_environment):
    db, storage, worker = worker_environment

    job_id, source_path = create_job(
        db,
        storage,
        b"original source content",
    )

    source_path.write_bytes(b"modified content with another size")

    with pytest.raises(JobProcessingError):
        worker.process_job(job_id, db)

    db.expire_all()
    job = db.get(ConversionJob, job_id)

    assert job.status == "failed"
    assert job.error_code == "JOB_EXECUTION_FAILED"

    output_assets = db.scalars(
        select(FileAsset).where(
            FileAsset.job_id == job_id,
            FileAsset.role == "output",
        )
    ).all()

    assert output_assets == []


def test_worker_rejects_source_hash_mismatch(worker_environment):
    db, storage, worker = worker_environment

    original_content = b"original source content"
    job_id, source_path = create_job(
        db,
        storage,
        original_content,
    )

    # Change bytes without changing the file size.
    source_path.write_bytes(b"tampered source content")

    assert source_path.stat().st_size == len(original_content)

    with pytest.raises(JobProcessingError):
        worker.process_job(job_id, db)

    db.expire_all()
    job = db.get(ConversionJob, job_id)

    assert job.status == "failed"
    assert job.error_code == "JOB_EXECUTION_FAILED"

    output_assets = db.scalars(
        select(FileAsset).where(
            FileAsset.job_id == job_id,
            FileAsset.role == "output",
        )
    ).all()

    assert output_assets == []


def test_worker_rejects_unsupported_conversion(worker_environment):
    db, storage, worker = worker_environment

    job_id, _ = create_job(db, storage, b"placeholder")

    job = db.get(ConversionJob, job_id)
    job.target_format = "wav"
    db.commit()

    with pytest.raises(JobProcessingError):
        worker.process_job(job_id, db)

    db.expire_all()
    assert db.get(ConversionJob, job_id).status == "failed"



def test_successful_job_increments_attempt_and_clears_lease(worker_environment):
    from sqlalchemy import update

    db, storage, worker = worker_environment

    storage.root.mkdir(parents=True, exist_ok=True)
    wav_path = storage.root / "regression_source.wav"
    create_wav(wav_path)
    job_id, _ = create_job(db, storage, wav_path.read_bytes())

    job = worker.process_job(job_id, db)

    assert job.status == "completed"
    assert job.attempt_count == 1
    assert job.processing_token is None
    assert job.processing_lease_expires_at is None

    # A second claim must increment the attempt counter only if queued.
    # The completed job must remain completed.
    result = db.execute(
        update(ConversionJob)
        .where(
            ConversionJob.id == job_id,
            ConversionJob.status == "queued",
        )
        .values(attempt_count=ConversionJob.attempt_count + 1)
    )
    db.commit()

    assert result.rowcount == 0
    db.expire_all()
    assert db.get(ConversionJob, job_id).attempt_count == 1


def test_post_commit_reload_failure_preserves_completed_output(
    worker_environment,
    monkeypatch,
):
    db, storage, worker = worker_environment

    from pathlib import Path
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as temporary:
        wav_path = Path(temporary) / "post_commit_source.wav"
        create_wav(wav_path)
        job_id, _ = create_job(db, storage, wav_path.read_bytes())

    original_get = db.get
    conversion_job_get_count = 0

    def fail_post_commit_reload(entity, *args, **kwargs):
        nonlocal conversion_job_get_count

        if entity is ConversionJob:
            conversion_job_get_count += 1
            if conversion_job_get_count == 2:
                raise RuntimeError("Simulated post-commit reload failure.")

        return original_get(entity, *args, **kwargs)

    monkeypatch.setattr(db, "get", fail_post_commit_reload)

    with pytest.raises(JobProcessingError, match="completed output"):
        worker.process_job(job_id, db)

    monkeypatch.setattr(db, "get", original_get)
    db.expire_all()

    job = db.get(ConversionJob, job_id)
    assert job.status == "completed"
    assert job.processing_token is None
    assert job.processing_lease_expires_at is None

    output_assets = db.scalars(
        select(FileAsset).where(
            FileAsset.job_id == job_id,
            FileAsset.role == "output",
        )
    ).all()

    assert len(output_assets) == 1

    output_path = storage.resolve_storage_key(output_assets[0].storage_key)
    assert output_path.is_file()
    assert output_path.stat().st_size == output_assets[0].size_bytes


def test_heartbeat_renews_only_owned_active_lease(worker_environment):
    from datetime import UTC, datetime, timedelta
    from uuid import uuid4

    from app.services.conversion_worker import _LeaseHeartbeat
    from sqlalchemy import update

    db, storage, _ = worker_environment

    job_id, _ = create_job(db, storage, b"heartbeat-test")
    token = str(uuid4())
    initial_expiry = datetime.now(UTC) + timedelta(seconds=60)

    db.execute(
        update(ConversionJob)
        .where(ConversionJob.id == job_id)
        .values(
            status="processing",
            processing_token=token,
            processing_lease_expires_at=initial_expiry,
        )
    )
    db.commit()

    heartbeat = _LeaseHeartbeat(
        bind=db.get_bind(),
        job_id=job_id,
        token=token,
        lease_seconds=180,
    )

    assert heartbeat.renew_once() is True

    db.expire_all()
    renewed = db.get(ConversionJob, job_id).processing_lease_expires_at

    if renewed.tzinfo is None:
        renewed = renewed.replace(tzinfo=UTC)

    assert renewed > initial_expiry


def test_heartbeat_cannot_renew_another_workers_lease(worker_environment):
    from datetime import UTC, datetime, timedelta
    from uuid import uuid4

    from app.services.conversion_worker import _LeaseHeartbeat
    from sqlalchemy import update

    db, storage, _ = worker_environment

    job_id, _ = create_job(db, storage, b"heartbeat-owner-test")
    actual_token = str(uuid4())
    stale_token = str(uuid4())
    expiry = datetime.now(UTC) + timedelta(seconds=90)

    db.execute(
        update(ConversionJob)
        .where(ConversionJob.id == job_id)
        .values(
            status="processing",
            processing_token=actual_token,
            processing_lease_expires_at=expiry,
        )
    )
    db.commit()

    heartbeat = _LeaseHeartbeat(
        bind=db.get_bind(),
        job_id=job_id,
        token=stale_token,
        lease_seconds=180,
    )

    assert heartbeat.renew_once() is False

    db.expire_all()
    job = db.get(ConversionJob, job_id)

    assert job.processing_token == actual_token
    actual_expiry = job.processing_lease_expires_at

    if actual_expiry.tzinfo is None:
        actual_expiry = actual_expiry.replace(tzinfo=UTC)

    assert actual_expiry == expiry

def test_stale_worker_cannot_publish_after_lease_recovery(
    worker_environment,
    monkeypatch,
):
    """A recovered job must reject its former worker's output."""

    from datetime import UTC, datetime, timedelta
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace

    from app.services.worker_lease import recover_expired_jobs
    from sqlalchemy import update

    db, storage, worker = worker_environment

    with TemporaryDirectory() as temporary:
        wav_path = Path(temporary) / "stale_worker_source.wav"
        create_wav(wav_path)
        job_id, _ = create_job(db, storage, wav_path.read_bytes())

    class RecoveringAdapter:
        def convert_wav_to_mp3(self, source_path, output_path):
            """Simulate lease expiry and recovery during conversion."""

            expired_at = datetime.now(UTC) - timedelta(seconds=5)

            db.execute(
                update(ConversionJob)
                .where(ConversionJob.id == job_id)
                .values(processing_lease_expires_at=expired_at)
            )
            db.commit()

            recovered = recover_expired_jobs(
                db,
                now=datetime.now(UTC),
            )
            db.commit()

            assert recovered == 1

            # Simulate an output produced by the stale worker.
            output_path.write_bytes(b"stale-worker-output")

            return SimpleNamespace(
                output_size_bytes=output_path.stat().st_size,
            )

    monkeypatch.setattr(
        worker,
        "adapter",
        RecoveringAdapter(),
    )

    with pytest.raises(JobProcessingError):
        worker.process_job(job_id, db)

    db.expire_all()
    job = db.get(ConversionJob, job_id)

    assert job.status == "failed"
    assert job.error_code == "WORKER_LEASE_EXPIRED"
    assert job.processing_token is None
    assert job.processing_lease_expires_at is None

    output_assets = db.scalars(
        select(FileAsset).where(
            FileAsset.job_id == job_id,
            FileAsset.role == "output",
        )
    ).all()

    assert output_assets == []

    job_directory = storage.root / job_id

    remaining_mp3_files = list(job_directory.glob("*.mp3"))

    assert remaining_mp3_files == []


