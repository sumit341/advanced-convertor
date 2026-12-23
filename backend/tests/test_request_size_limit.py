"""Tests for upload request-body size protection."""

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
