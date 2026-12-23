"""Tests for the database health endpoint."""

from app.db.session import get_db
from app.main import app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker


def test_database_health_endpoint_success(tmp_path):
    """Return healthy when the database accepts a query."""
    database_path = tmp_path / "health_test.db"
    test_engine = create_engine(
        f"sqlite:///{database_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    test_session_factory = sessionmaker(bind=test_engine)

    def override_get_db():
        db = test_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    try:
        response = TestClient(app).get("/api/v1/health/database")

        assert response.status_code == 200
        assert response.json() == {
            "status": "healthy",
            "database": "connected",
        }
    finally:
        app.dependency_overrides.pop(get_db, None)
        test_engine.dispose()


def test_database_health_endpoint_failure():
    """Return 503 when the database query fails."""

    class BrokenSession:
        def execute(self, statement):
            raise SQLAlchemyError("Simulated database failure")

    def override_get_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = override_get_db

    try:
        response = TestClient(app).get("/api/v1/health/database")

        assert response.status_code == 503
        assert response.json()["detail"] == {
            "status": "unhealthy",
            "database": "unavailable",
        }
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_existing_service_health_endpoint():
    """Ensure the original service health endpoint still works."""
    response = TestClient(app).get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
