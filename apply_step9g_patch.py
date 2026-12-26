from pathlib import Path
from datetime import datetime
import shutil

root = Path.cwd()

files = [
    "backend/app/config.py",
    "backend/app/services/storage.py",
    "backend/app/services/upload.py",
    "backend/app/api/routes/uploads.py",
    "backend/app/middleware/request_size.py",
    "backend/tests/test_storage.py",
    "backend/tests/test_upload.py",
    "backend/tests/test_request_size_limit.py",
]

paths = {name: root / name for name in files}

for name, path in paths.items():
    if not path.is_file():
        raise SystemExit(f"Required file missing: {name}")

content = {name: path.read_text(encoding="utf-8") for name, path in paths.items()}

checks = {
    "backend/app/config.py": [
        "    storage_dir: Path = DEFAULT_STORAGE_PATH\n",
    ],
    "backend/app/services/storage.py": [
        "    def create_job_directory(self, job_id: str) -> Path:\n",
    ],
    "backend/app/services/upload.py": [
        "        job_id = str(uuid4())\n",
        "                output.write(header)\n",
        "                    output.write(chunk)\n",
    ],
    "backend/app/api/routes/uploads.py": [
        "from app.services.upload import (\n",
        "    except UploadTooLargeError as exc:\n",
    ],
}

for name, anchors in checks.items():
    for anchor in anchors:
        if content[name].count(anchor) != 1:
            raise SystemExit(f"Unexpected source anchor in {name}: {anchor!r}")

if "max_concurrent_uploads" in content["backend/app/config.py"]:
    raise SystemExit("Step 9G config already exists. Stopping.")

if "class StorageSpaceError" in content["backend/app/services/storage.py"]:
    raise SystemExit("Storage protection already exists. Stopping.")

if "max_concurrent_uploads" in content["backend/app/middleware/request_size.py"]:
    raise SystemExit("Concurrency middleware already exists. Stopping.")

if "test_rejects_upload_when_concurrency_limit_is_reached" in content["backend/tests/test_request_size_limit.py"]:
    raise SystemExit("Step 9G tests already exist. Stopping.")

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = root / "backups" / f"step9g_prepatch_{stamp}"
backup.mkdir(parents=True, exist_ok=False)

for name, path in paths.items():
    destination = backup / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, destination)

print(f"Backup created: {backup}")

# 1. Configuration
name = "backend/app/config.py"
content[name] = content[name].replace(
    "    storage_dir: Path = DEFAULT_STORAGE_PATH\n",
    """    storage_dir: Path = DEFAULT_STORAGE_PATH
    max_concurrent_uploads: int = Field(
        default=3,
        ge=1,
        le=32,
    )
    min_free_storage_bytes: int = Field(
        default=256 * 1024 * 1024,
        gt=0,
        le=10 * 1024 * 1024 * 1024,
    )
""",
    1,
)

# 2. Storage free-space validation
name = "backend/app/services/storage.py"
content[name] = content[name].replace(
    "import re\n",
    "import re\nimport shutil\n",
    1,
)
content[name] = content[name].replace(
    "from app.config import settings\n",
    "from app.config import settings\n\n\nclass StorageSpaceError(RuntimeError):\n    \"\"\"Raised when storage cannot preserve the configured free-space reserve.\"\"\"\n",
    1,
)
content[name] = content[name].replace(
    "    def create_job_directory(self, job_id: str) -> Path:\n",
    """    def ensure_available(self, required_bytes: int = 0) -> int:
        \"\"\"Ensure storage can accept bytes while preserving a free-space reserve.\"\"\"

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
            raise StorageSpaceError("Unable to inspect available storage space.") from exc

        reserve = settings.min_free_storage_bytes

        if free_bytes - required_bytes < reserve:
            raise StorageSpaceError(
                "Insufficient storage space. Free-space reserve would be breached."
            )

        return free_bytes

    def create_job_directory(self, job_id: str) -> Path:
""",
    1,
)

# 3. Upload service checks before creating storage and before every write
name = "backend/app/services/upload.py"
content[name] = content[name].replace(
    "from app.services.storage import StorageService\n",
    "from app.services.storage import StorageService\n",
    1,
)
content[name] = content[name].replace(
    "        job_id = str(uuid4())\n",
    """        # Fail early if storage cannot preserve the configured reserve.
        self.storage.ensure_available()

        job_id = str(uuid4())
""",
    1,
)
content[name] = content[name].replace(
    "                output.write(header)\n",
    """                self.storage.ensure_available(len(header))
                output.write(header)
""",
    1,
)
content[name] = content[name].replace(
    "                    output.write(chunk)\n",
    """                    self.storage.ensure_available(len(chunk))
                    output.write(chunk)
""",
    1,
)

# 4. API maps insufficient storage to HTTP 507
name = "backend/app/api/routes/uploads.py"
content[name] = content[name].replace(
    "from app.services.upload import (\n",
    "from app.services.storage import StorageSpaceError\nfrom app.services.upload import (\n",
    1,
)
content[name] = content[name].replace(
    "    except UploadTooLargeError as exc:\n",
    """    except StorageSpaceError as exc:
        raise HTTPException(
            status_code=507,
            detail=str(exc),
        ) from exc

    except UploadTooLargeError as exc:
""",
    1,
)

# 5. Combined request-size and concurrency middleware
name = "backend/app/middleware/request_size.py"
content[name] = '''"""Request-body and concurrency protection for conversion uploads."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from app.config import settings

ASGIMessage = dict[str, Any]
ASGIReceive = Callable[[], Awaitable[ASGIMessage]]
ASGISend = Callable[[ASGIMessage], Awaitable[None]]


class RequestBodyTooLarge(Exception):
    """Raised when an upload request exceeds its body limit."""


class RequestBodyLimitMiddleware:
    """Limit upload request size and concurrent upload requests per process."""

    def __init__(
        self,
        app: Callable[..., Awaitable[None]],
        max_bytes: int | None = None,
        max_concurrent_uploads: int | None = None,
    ) -> None:
        self.app = app
        self.max_bytes = (
            settings.max_upload_size_bytes
            + settings.upload_request_overhead_bytes
            if max_bytes is None
            else max_bytes
        )
        self.max_concurrent_uploads = (
            settings.max_concurrent_uploads
            if max_concurrent_uploads is None
            else max_concurrent_uploads
        )
        if self.max_bytes <= 0:
            raise ValueError("Request body limit must be positive.")
        if self.max_concurrent_uploads <= 0:
            raise ValueError("Concurrent upload limit must be positive.")

        self._active_uploads = 0
        self._active_lock = asyncio.Lock()

    @staticmethod
    async def _reject(
        send: ASGISend,
        status: int,
        detail: str,
        extra_headers: list[tuple[bytes, bytes]] | None = None,
    ) -> None:
        import json

        body = json.dumps({"detail": detail}).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]
        if extra_headers:
            headers.extend(extra_headers)

        await send({
            "type": "http.response.start",
            "status": status,
            "headers": headers,
        })
        await send({"type": "http.response.body", "body": body})

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: ASGIReceive,
        send: ASGISend,
    ) -> None:
        if (
            scope["type"] != "http"
            or scope.get("method") != "POST"
            or scope.get("path") != "/api/v1/uploads"
        ):
            await self.app(scope, receive, send)
            return

        async with self._active_lock:
            if self._active_uploads >= self.max_concurrent_uploads:
                await self._reject(
                    send,
                    429,
                    "Too many concurrent uploads. Please retry shortly.",
                    [(b"retry-after", b"1")],
                )
                return
            self._active_uploads += 1

        try:
            content_length = None
            for name, value in scope.get("headers", []):
                if name.lower() == b"content-length":
                    try:
                        content_length = int(value)
                    except (ValueError, TypeError):
                        content_length = None
                    break

            if content_length is not None and content_length > self.max_bytes:
                await self._reject(send, 413, "Request body too large.")
                return

            received = 0
            response_started = False

            async def limited_receive() -> ASGIMessage:
                nonlocal received
                message = await receive()

                if message["type"] == "http.request":
                    received += len(message.get("body", b""))
                    if received > self.max_bytes:
                        raise RequestBodyTooLarge

                return message

            async def tracked_send(message: ASGIMessage) -> None:
                nonlocal response_started
                if message["type"] == "http.response.start":
                    response_started = True
                await send(message)

            try:
                await self.app(scope, limited_receive, tracked_send)
            except RequestBodyTooLarge:
                if not response_started:
                    await self._reject(send, 413, "Request body too large.")
        finally:
            async with self._active_lock:
                self._active_uploads -= 1
'''

# 6. Tests for storage reserve
name = "backend/tests/test_storage.py"
content[name] += '''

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
'''

# 7. Upload cleanup if storage becomes insufficient during streaming
name = "backend/tests/test_upload.py"
content[name] += '''

def test_upload_cleans_partial_file_if_storage_reserve_is_breached(
    upload_environment,
):
    from app.services.storage import StorageSpaceError

    db, storage = upload_environment
    calls = 0

    def fail_during_write(required_bytes=0):
        nonlocal calls
        calls += 1
        if calls >= 3:
            raise StorageSpaceError("simulated low disk space")
        return 1024 * 1024

    storage.ensure_available = fail_during_write

    with pytest.raises(StorageSpaceError):
        asyncio.run(
            UploadService(storage).save_upload(
                make_upload(content=b"some upload content"),
                "webp",
                db,
            )
        )

    assert db.scalar(select(ConversionJob)) is None
    assert db.scalar(select(FileAsset)) is None

    jobs_directory = storage.root / "jobs"
    if jobs_directory.exists():
        assert list(jobs_directory.iterdir()) == []
'''

# 8. Middleware concurrency test
name = "backend/tests/test_request_size_limit.py"
content[name] += '''

def test_rejects_upload_when_concurrency_limit_is_reached():
    async def scenario():
        import asyncio

        entered = asyncio.Event()
        release = asyncio.Event()
        responses = []

        async def inner_app(scope, receive, send):
            entered.set()
            await release.wait()
            await send({
                "type": "http.response.start",
                "status": 200,
                "headers": [],
            })
            await send({"type": "http.response.body", "body": b"ok"})

        async def receive():
            return {
                "type": "http.request",
                "body": b"",
                "more_body": False,
            }

        async def send(message):
            responses.append(message)

        middleware = RequestBodyLimitMiddleware(
            inner_app,
            max_bytes=10,
            max_concurrent_uploads=1,
        )
        scope = make_scope()

        first = asyncio.create_task(middleware(scope, receive, send))
        await entered.wait()

        await middleware(scope, receive, send)
        release.set()
        await first

        statuses = [
            item["status"]
            for item in responses
            if item["type"] == "http.response.start"
        ]
        assert 429 in statuses
        assert 200 in statuses

    asyncio.run(scenario())
'''

# 9. Write only after every preflight check and backup succeeded.
for name, text in content.items():
    paths[name].write_text(text, encoding="utf-8")

print("Configuration updated.")
print("Storage free-space reserve protection added.")
print("Upload checks added before file writes.")
print("HTTP 507 insufficient-storage response added.")
print("Per-process concurrent upload limit added.")
print("Storage and upload cleanup tests added.")
print("Concurrency test added.")
print("Step 9G patch applied.")
