"""Advanced Converter FastAPI application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes.conversions import router as conversions_router
from app.api.routes.health import router as health_router
from app.api.routes.jobs import router as jobs_router
from app.api.routes.pdf_tools import router as pdf_tools_router
from app.api.routes.uploads import router as uploads_router
from app.db.session import SessionLocal
from app.middleware.request_size import RequestBodyLimitMiddleware
from app.services.worker_lease import recover_expired_jobs


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Recover expired worker leases before accepting application traffic."""
    db = SessionLocal()

    try:
        recover_expired_jobs(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    yield


app = FastAPI(
    title="Advanced Converter API",
    description="Local-first universal file conversion platform.",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(RequestBodyLimitMiddleware)

app.include_router(health_router, prefix="/api/v1")
app.include_router(jobs_router, prefix="/api/v1")
app.include_router(uploads_router, prefix="/api/v1")
app.include_router(conversions_router, prefix="/api/v1")
app.include_router(pdf_tools_router, prefix="/api/v1")


@app.get("/", tags=["Root"])
def root() -> dict[str, str]:
    """Return basic API information."""
    return {
        "name": "Advanced Converter API",
        "status": "running",
        "docs": "/docs",
    }
