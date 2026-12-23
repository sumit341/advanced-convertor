"""Health-check endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db

router = APIRouter(tags=["Health"])


@router.get("/health", summary="Service health check")
def health_check() -> dict[str, str]:
    """Return the current API process health."""
    return {
        "status": "healthy",
        "service": "advanced-converter-api",
        "version": "0.1.0",
    }


@router.get("/health/database", summary="Database health check")
def database_health_check(
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, str]:
    """Verify that the application database is accessible."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "unhealthy",
                "database": "unavailable",
            },
        ) from exc

    return {
        "status": "healthy",
        "database": "connected",
    }

