"""Database engine and session management."""

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings


def create_database_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine with SQLite-safe defaults."""

    url = make_url(database_url or settings.database_url)
    connect_args: dict[str, object] = {}

    if url.get_backend_name() == "sqlite":
        connect_args["check_same_thread"] = False

        if url.database and url.database != ":memory:":
            database_path = Path(url.database).expanduser()
            database_path.resolve().parent.mkdir(
                parents=True,
                exist_ok=True,
            )

    database_engine = create_engine(
        url,
        connect_args=connect_args,
        pool_pre_ping=True,
    )

    if url.get_backend_name() == "sqlite":

        @event.listens_for(database_engine, "connect")
        def enable_sqlite_foreign_keys(
            dbapi_connection: object,
            _connection_record: object,
        ) -> None:
            """Enable SQLite foreign-key enforcement on each connection."""

            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()

    return database_engine


engine = create_database_engine()

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """Provide a database session and always close it."""

    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
