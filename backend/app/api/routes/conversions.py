"""Conversion capability endpoints."""

from fastapi import APIRouter

from app.services.conversion_registry import registry

router = APIRouter(prefix="/conversions", tags=["Conversions"])


@router.get(
    "/capabilities",
    summary="List recognized formats and implemented conversion routes",
)
def conversion_capabilities() -> dict[str, object]:
    """Return the current conversion registry snapshot."""
    return registry.get_snapshot()
