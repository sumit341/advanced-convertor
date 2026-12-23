"""Request-body and concurrency protection for conversion uploads."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from app.config import settings

ASGIMessage = dict[str, Any]
ASGIReceive = Callable[[], Awaitable[ASGIMessage]]
ASGISend = Callable[[ASGIMessage], Awaitable[None]]

PDF_UPLOAD_PATHS = {
    "/api/v1/pdf-tools/merge",
    "/api/v1/pdf-tools/split/extract",
    "/api/v1/pdf-tools/split/ranges",
    "/api/v1/pdf-tools/split/every-page",
}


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
            settings.max_upload_size_bytes + settings.upload_request_overhead_bytes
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

        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": headers,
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
            or (
                scope.get("path") != "/api/v1/uploads"
                and scope.get("path") not in PDF_UPLOAD_PATHS
            )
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
