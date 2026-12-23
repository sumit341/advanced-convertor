"""Tests for secure local storage path management."""

from uuid import uuid4

import pytest
from app.services.storage import StorageService


def test_storage_root_creation(tmp_path):
    service = StorageService(tmp_path / "storage")

    root = service.ensure_root()

    assert root.is_dir()
    assert root == (tmp_path / "storage").resolve()


def test_job_directory_creation(tmp_path):
    service = StorageService(tmp_path / "storage")
    job_id = str(uuid4())

    directory = service.create_job_directory(job_id)

    assert directory.is_dir()
    assert directory.parent.name == "jobs"
    assert directory.name == job_id


def test_storage_key_generation_and_resolution(tmp_path):
    service = StorageService(tmp_path / "storage")
    job_id = str(uuid4())
    asset_id = str(uuid4())

    key = service.build_storage_key(job_id, asset_id, "PNG")
    resolved = service.resolve_storage_key(key)

    assert key.endswith(f"{asset_id}.png")
    assert resolved == service.root / "jobs" / job_id / f"{asset_id}.png"
    assert resolved.is_relative_to(service.root)


@pytest.mark.parametrize(
    "storage_key",
    [
        "../outside.txt",
        "/absolute/path.txt",
        r"jobs\outside\file.txt",
        "jobs/../outside.txt",
        "jobs/not-a-uuid/file.txt",
        "jobs/00000000-0000-0000-0000-000000000000/../../outside.txt",
        "",
        "jobs/00000000-0000-0000-0000-000000000000/"
        "00000000-0000-0000-0000-000000000001.exe/extra",
    ],
)
def test_unsafe_storage_keys_are_rejected(tmp_path, storage_key):
    service = StorageService(tmp_path / "storage")

    with pytest.raises(ValueError):
        service.resolve_storage_key(storage_key)


@pytest.mark.parametrize(
    "extension",
    [
        "",
        "../txt",
        "png/../../outside",
        "verylongextension123",
        "png.exe",
    ],
)
def test_unsafe_extensions_are_rejected(tmp_path, extension):
    service = StorageService(tmp_path / "storage")

    with pytest.raises(ValueError):
        service.build_storage_key(
            str(uuid4()),
            str(uuid4()),
            extension,
        )


def test_invalid_job_identifier_is_rejected(tmp_path):
    service = StorageService(tmp_path / "storage")

    with pytest.raises(ValueError):
        service.create_job_directory("../../outside")


def test_storage_available_when_reserve_can_be_preserved(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.services import storage as storage_module

    service = StorageService(tmp_path / "storage")
    monkeypatch.setattr(
        storage_module.shutil,
        "disk_usage",
        lambda path: SimpleNamespace(free=1024),
    )
    monkeypatch.setattr(
        storage_module.settings,
        "min_free_storage_bytes",
        512,
    )

    assert service.ensure_available(100) == 1024


def test_storage_rejects_when_reserve_would_be_breached(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.services import storage as storage_module
    from app.services.storage import StorageSpaceError

    service = StorageService(tmp_path / "storage")
    monkeypatch.setattr(
        storage_module.shutil,
        "disk_usage",
        lambda path: SimpleNamespace(free=600),
    )
    monkeypatch.setattr(
        storage_module.settings,
        "min_free_storage_bytes",
        512,
    )

    with pytest.raises(StorageSpaceError):
        service.ensure_available(100)


def test_storage_rejects_disk_usage_failure(tmp_path, monkeypatch):
    from app.services import storage as storage_module
    from app.services.storage import StorageSpaceError

    service = StorageService(tmp_path / "storage")

    def fail_disk_usage(path):
        raise OSError("simulated disk error")

    monkeypatch.setattr(storage_module.shutil, "disk_usage", fail_disk_usage)

    with pytest.raises(StorageSpaceError):
        service.ensure_available()
