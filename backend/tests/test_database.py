"""Tests for database infrastructure."""

from pathlib import Path

from app.db.session import create_database_engine
from sqlalchemy import text


def test_database_engine_executes_sql(tmp_path: Path) -> None:
    """Verify that a temporary SQLite database accepts queries."""

    database_path = tmp_path / "test_database.db"
    test_engine = create_database_engine(
        f"sqlite:///{database_path.as_posix()}"
    )

    try:
        with test_engine.connect() as connection:
            result = connection.execute(text("SELECT 1")).scalar_one()

        assert result == 1
        assert database_path.exists()
    finally:
        test_engine.dispose()
