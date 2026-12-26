from pathlib import Path
from datetime import datetime
import shutil

root = Path.cwd()
config_path = root / "backend/app/config.py"
main_path = root / "backend/app/main.py"
middleware_path = root / "backend/app/middleware/request_size.py"
test_path = root / "backend/tests/test_request_size_limit.py"

required = [config_path, main_path]
for path in required:
    if not path.is_file():
        raise SystemExit(f"Required file missing: {path}")

config = config_path.read_text(encoding="utf-8")
main = main_path.read_text(encoding="utf-8")

config_anchor = '''    ffmpeg_timeout_seconds: int = Field(
        default=120,
        ge=1,
        le=600,
    )
'''

main_import_anchor = "from fastapi import FastAPI\n"
main_app_anchor = ")\n\napp.include_router(health_router, prefix=\"/api/v1\")\n"

if "upload_request_overhead_bytes" in config:
    raise SystemExit("Step 9F config setting already exists. Stopping safely.")

if "RequestBodyLimitMiddleware" in main:
    raise SystemExit("Request size middleware already registered. Stopping safely.")

if config.count(config_anchor) != 1:
    raise SystemExit("Config anchor mismatch. No files changed.")

if main.count(main_import_anchor) != 1 or main.count(main_app_anchor) != 1:
    raise SystemExit("Main application anchor mismatch. No files changed.")

if middleware_path.exists() or test_path.exists():
    raise SystemExit("Step 9F target file already exists. No files changed.")

# Create a timestamped backup before modifying any existing source.
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = root / "backups" / f"step9f_prepatch_{stamp}"
backup.mkdir(parents=True, exist_ok=False)

for path in required:
    destination = backup / path.relative_to(root)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, destination)

print(f"Backup created: {backup}")

new_config = config.replace(
    config_anchor,
    '''    upload_request_overhead_bytes: int = Field(
        default=1024 * 1024,
        gt=0,
        le=16 * 1024 * 1024,
    )
''' + config_anchor,
    1,
)

new_main = main.replace(
    main_import_anchor,
    main_import_anchor + "from app.middleware.request_size import RequestBodyLimitMiddleware\n",
    1,
).replace(
    main_app_anchor,
    ''')
app.add_middleware(RequestBodyLimitMiddleware)

app.include_router(health_router, prefix="/api/v1")
''',
    1,
)

middleware_source = r'''"""Request-body size protection for conversion uploads."""

from collections.abc import Awaitable, Callable
from typing import Any

from app.config import settings

ASGIMessage = dict[str, Any]
ASGIReceive = Callable[[], Awaitable[ASGIMessage]]
ASGISend = Callable[[ASGIMessage], Awaitable[None]]


class RequestBodyTooLarge(Exception):
    """Raised when an upload request exceeds its body limit."""


class RequestBodyLimitMiddleware:
    """Enforce an early and streaming request-body limit on upload requests."""

    def __init__(
        self,
        app: Callable[..., Awaitable[None]],
        max_bytes: int | None = None,
    ) -> None:
        self.app = app
        self.max_bytes = (
            settings.max_upload_size_bytes
            + settings.upload_request_overhead_bytes
            if max_bytes is None
            else max_bytes
        )

        if self.max_bytes <= 0:
            raise ValueError("Request body limit must be positive.")

    @staticmethod
    async def _reject(send: ASGISend) -> None:
        body = b'{"detail":"Request body too large."}'
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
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

        content_length = None
        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    content_length = int(value)
                except (ValueError, TypeError):
                    content_length = None
                break

        if content_length is not None and content_length > self.max_bytes:
            await self._reject(send)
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
                await self._reject(send)
'''

test_source = r'''"""Tests for upload request-body size protection."""

import asyncio

from app.middleware.request_size import RequestBodyLimitMiddleware


def make_scope(headers=None):
    return {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/uploads",
        "headers": headers or [],
    }


def run_request(headers, chunks, max_bytes=5):
    app_called = False
    responses = []
    chunk_index = 0

    async def inner_app(scope, receive, send):
        nonlocal app_called
        app_called = True

        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                break
            if not message.get("more_body", False):
                break

        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [],
            }
        )
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive():
        nonlocal chunk_index

        if chunk_index < len(chunks):
            body = chunks[chunk_index]
            chunk_index += 1
            return {
                "type": "http.request",
                "body": body,
                "more_body": chunk_index < len(chunks),
            }

        return {
            "type": "http.request",
            "body": b"",
            "more_body": False,
        }

    async def send(message):
        responses.append(message)

    middleware = RequestBodyLimitMiddleware(inner_app, max_bytes=max_bytes)

    asyncio.run(middleware(make_scope(headers), receive, send))

    status = next(
        item["status"]
        for item in responses
        if item["type"] == "http.response.start"
    )
    return app_called, status, responses


def test_rejects_oversized_content_length_before_app():
    called, status, _ = run_request(
        [(b"content-length", b"6")],
        [],
    )

    assert not called
    assert status == 413


def test_rejects_chunked_body_when_limit_is_exceeded():
    called, status, _ = run_request(
        [],
        [b"123", b"456"],
    )

    assert called
    assert status == 413


def test_allows_request_within_limit():
    called, status, _ = run_request(
        [(b"content-length", b"5")],
        [b"12", b"345"],
    )

    assert called
    assert status == 200


def test_does_not_apply_to_other_paths():
    called = False
    responses = []

    async def inner_app(scope, receive, send):
        nonlocal called
        called = True
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [],
            }
        )
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        responses.append(message)

    scope = make_scope([(b"content-length", b"999")])
    scope["path"] = "/api/v1/jobs"

    asyncio.run(RequestBodyLimitMiddleware(inner_app, 5)(scope, receive, send))

    assert called
    assert responses[0]["status"] == 200
'''

# Write new files first, then replace existing source files.
middleware_path.parent.mkdir(parents=True, exist_ok=True)
middleware_path.write_text(middleware_source, encoding="utf-8")
test_path.write_text(test_source, encoding="utf-8")
config_path.write_text(new_config, encoding="utf-8")
main_path.write_text(new_main, encoding="utf-8")

print("Config updated: upload request overhead limit added.")
print("ASGI middleware created.")
print("Middleware registered in FastAPI.")
print("Four middleware tests created.")
print("Patch applied successfully.")
