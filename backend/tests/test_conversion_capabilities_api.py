"""Tests for the conversion capabilities API."""

from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_conversion_capabilities_endpoint():
    response = client.get("/api/v1/conversions/capabilities")

    assert response.status_code == 200

    payload = response.json()

    assert payload["format_count"] == 46
    assert payload["route_count"] == 65
    assert len(payload["categories"]) == 8
    assert len(payload["engines"]) == 11

    routes = payload["registered_routes"]
    assert {
        (route["source"], route["target"])
        for route in routes
    } == (
        {
            ("wav", "mp3"),
            ("pdf", "txt"),
            ("pdf", "docx"),
            ("docx", "txt"),
            ("txt", "docx"),
            ("docx", "pdf"),
            ("csv", "xlsx"),
            ("xlsx", "csv"),
            ("pptx", "pdf"),
        }
        | {
            (source, target)
            for source in ("png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff")
            for target in ("png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff")
            if source != target
        }
    )


def test_capabilities_do_not_claim_unimplemented_routes():
    response = client.get("/api/v1/conversions/capabilities")

    assert response.status_code == 200

    routes = response.json()["registered_routes"]

    pairs = {
        (route["source"], route["target"])
        for route in routes
    }
    assert ("wav", "mp3") in pairs
    assert ("docx", "txt") in pairs
    assert ("txt", "docx") in pairs
    assert ("png", "webp") in pairs
    assert ("webp", "png") in pairs
    assert ("mp4", "mp3") not in pairs
    assert ("docx", "pdf") in pairs


def test_capabilities_endpoint_is_read_only():
    response = client.post("/api/v1/conversions/capabilities")

    assert response.status_code == 405

