"""Tests for API health and root endpoints."""

from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_root_endpoint() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["name"] == "Advanced Converter API"
    assert response.json()["status"] == "running"


def test_health_endpoint() -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "service": "advanced-converter-api",
        "version": "0.1.0",
    }


def test_openapi_documentation_available() -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert response.json()["info"]["title"] == "Advanced Converter API"