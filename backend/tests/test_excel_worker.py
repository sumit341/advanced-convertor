"""Worker integration tests for CSV and XLSX conversions."""

import hashlib
from uuid import uuid4

import pytest
from app.db.base import Base
from app.db.session import create_database_engine
from app.models import ConversionJob, FileAsset
from app.services.conversion_worker import ConversionWorker, JobProcessingError
from app.services.media_excel import ExcelConversionAdapter
from app.services.storage import StorageService
from openpyxl import Workbook, load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session


@pytest.fixture
def excel_worker_environment(tmp_path):
    """Create an isolated database and storage root for Excel worker tests."""
    engine = create_database_engine(
        f"sqlite:///{(tmp_path / 'excel_worker.db').as_posix()}"
    )
    Base.metadata.create_all(engine)

    storage = StorageService(tmp_path / "excel_worker_storage")
    worker = ConversionWorker(
        storage=storage,
        excel_adapter=ExcelConversionAdapter(),
    )

    try:
        with Session(engine, expire_on_commit=False) as db:
            yield db, storage, worker
    finally:
        engine.dispose()


def create_excel_job(db, storage, content, source_format, target_format):
    """Create a queued job and persist its source asset."""
    job_id = str(uuid4())
    asset_id = str(uuid4())

    storage.create_job_directory(job_id)
    storage_key = storage.build_storage_key(
        job_id,
        asset_id,
        source_format,
    )
    source_path = storage.resolve_storage_key(storage_key)
    source_path.write_bytes(content)

    media_types = {
        "csv": "text/csv",
        "xlsx": (
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
    }

    job = ConversionJob(
        id=job_id,
        status="queued",
        source_format=source_format,
        target_format=target_format,
        input_size_bytes=len(content),
    )

    asset = FileAsset(
        id=asset_id,
        job_id=job_id,
        role="source",
        storage_key=storage_key,
        original_filename=f"sample.{source_format}",
        extension=source_format,
        media_type=media_types[source_format],
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )

    db.add_all([job, asset])
    db.commit()
    return job_id


def get_output_asset(db, job_id):
    assets = db.scalars(
        select(FileAsset).where(
            FileAsset.job_id == job_id,
            FileAsset.role == "output",
        )
    ).all()

    assert len(assets) == 1
    return assets[0]


def test_worker_completes_csv_to_xlsx(excel_worker_environment):
    db, storage, worker = excel_worker_environment

    content = b"account_id,name\r\n00123,Sumit\r\n00456,Test\r\n"
    job_id = create_excel_job(db, storage, content, "csv", "xlsx")

    job = worker.process_job(job_id, db)

    assert job.status == "completed"
    assert job.output_size_bytes > 0
    assert job.attempt_count == 1

    output_asset = get_output_asset(db, job_id)
    output_path = storage.resolve_storage_key(output_asset.storage_key)

    assert output_path.is_file()
    assert output_asset.extension == "xlsx"
    assert output_asset.media_type == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert output_asset.size_bytes == output_path.stat().st_size
    assert output_asset.sha256 == hashlib.sha256(
        output_path.read_bytes()
    ).hexdigest()

    workbook = load_workbook(output_path, read_only=True, data_only=False)
    try:
        sheet = workbook.active
        assert sheet["A2"].value == "00123"
        assert sheet["A3"].value == "00456"
    finally:
        workbook.close()


def test_worker_completes_xlsx_to_csv(excel_worker_environment, tmp_path):
    db, storage, worker = excel_worker_environment

    source_path = tmp_path / "source.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["account_id", "name"])
    sheet.append(["00123", "Sumit"])
    sheet["C2"] = "=1+1"
    workbook.save(source_path)
    workbook.close()

    job_id = create_excel_job(
        db,
        storage,
        source_path.read_bytes(),
        "xlsx",
        "csv",
    )

    job = worker.process_job(job_id, db)

    assert job.status == "completed"
    assert job.output_size_bytes > 0

    output_asset = get_output_asset(db, job_id)
    output_path = storage.resolve_storage_key(output_asset.storage_key)
    output_bytes = output_path.read_bytes()

    assert output_asset.extension == "csv"
    assert output_asset.media_type == "text/csv; charset=utf-8"
    assert output_asset.size_bytes == len(output_bytes)
    assert output_asset.sha256 == hashlib.sha256(output_bytes).hexdigest()
    assert output_bytes.startswith(b"\xef\xbb\xbf")

    csv_text = output_bytes.decode("utf-8-sig")
    assert "00123" in csv_text
    assert "'=1+1" in csv_text


def test_worker_marks_invalid_xlsx_as_conversion_failed(
    excel_worker_environment,
):
    db, storage, worker = excel_worker_environment

    job_id = create_excel_job(
        db,
        storage,
        b"not a valid xlsx archive",
        "xlsx",
        "csv",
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