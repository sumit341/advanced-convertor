"""Secure local file-storage path management."""

import re
import shutil
from pathlib import Path, PurePosixPath
from uuid import UUID

from app.config import settings


class StorageSpaceError(RuntimeError):
    """Raised when storage cannot preserve the configured free-space reserve."""


class StorageService:
    """Manage safe, application-generated storage paths."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = (
            Path(root if root is not None else settings.storage_dir)
            .expanduser()
            .resolve()
        )

    @staticmethod
    def _normalize_uuid(value: str) -> str:
        """Validate and normalize a UUID identifier."""

        try:
            return str(UUID(value))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Invalid storage identifier.") from exc

    @staticmethod
    def _validate_extension(extension: str) -> str:
        """Accept only short alphanumeric extensions."""

        normalized = extension.lower().lstrip(".")

        if not re.fullmatch(r"[a-z0-9]{1,16}", normalized):
            raise ValueError("Invalid file extension.")

        return normalized

    def ensure_root(self) -> Path:
        """Create and return the configured storage root."""

        self.root.mkdir(parents=True, exist_ok=True)
        resolved = self.root.resolve()

        if not resolved.is_dir():
            raise ValueError("Storage root is not a directory.")

        self.root = resolved
        return resolved

    def ensure_available(self, required_bytes: int = 0) -> int:
        """Ensure storage can accept bytes while preserving a free-space reserve."""

        if not isinstance(required_bytes, int) or required_bytes < 0:
            raise ValueError("Required storage bytes must be a non-negative integer.")

        candidate = self.root
        while not candidate.exists() and candidate != candidate.parent:
            candidate = candidate.parent

        if not candidate.is_dir():
            raise StorageSpaceError("Storage location is not an available directory.")

        try:
            free_bytes = shutil.disk_usage(candidate).free
        except OSError as exc:
            raise StorageSpaceError(
                "Unable to inspect available storage space."
            ) from exc

        reserve = settings.min_free_storage_bytes

        if free_bytes - required_bytes < reserve:
            raise StorageSpaceError(
                "Insufficient storage space. Free-space reserve would be breached."
            )

        return free_bytes

    def create_job_directory(self, job_id: str) -> Path:
        """Create an isolated directory for one conversion job."""

        normalized_id = self._normalize_uuid(job_id)
        root = self.ensure_root()

        job_directory = root / "jobs" / normalized_id
        job_directory.mkdir(parents=True, exist_ok=True)

        resolved = job_directory.resolve()

        if not resolved.is_relative_to(root):
            raise ValueError("Storage path escapes the configured root.")

        if not resolved.is_dir():
            raise ValueError("Job storage path is not a directory.")

        return resolved

    def build_storage_key(
        self,
        job_id: str,
        asset_id: str,
        extension: str,
    ) -> str:
        """Generate an opaque relative storage key."""

        normalized_job = self._normalize_uuid(job_id)
        normalized_asset = self._normalize_uuid(asset_id)
        normalized_extension = self._validate_extension(extension)

        return f"jobs/{normalized_job}/{normalized_asset}.{normalized_extension}"

    def resolve_storage_key(self, storage_key: str) -> Path:
        """Resolve a validated relative key inside the storage root."""

        if not isinstance(storage_key, str):
            raise ValueError("Invalid storage key.")

        if not storage_key or "\x00" in storage_key:
            raise ValueError("Invalid storage key.")

        if "\\" in storage_key or storage_key.startswith("/"):
            raise ValueError("Invalid storage key.")

        relative = PurePosixPath(storage_key)

        if relative.is_absolute() or len(relative.parts) != 3:
            raise ValueError("Invalid storage key structure.")

        if relative.parts[0] != "jobs":
            raise ValueError("Invalid storage key structure.")

        job_id = self._normalize_uuid(relative.parts[1])

        filename = relative.parts[2]

        if filename.count(".") != 1:
            raise ValueError("Invalid storage filename.")

        asset_id, extension = filename.rsplit(".", 1)

        asset_id = self._normalize_uuid(asset_id)
        extension = self._validate_extension(extension)

        expected_key = self.build_storage_key(
            job_id,
            asset_id,
            extension,
        )

        if storage_key != expected_key:
            raise ValueError("Non-canonical storage key.")

        root = self.root.resolve()
        candidate = (root / Path(*relative.parts)).resolve()

        if not candidate.is_relative_to(root):
            raise ValueError("Storage path escapes the configured root.")

        return candidate
