"""Conversion job database model."""

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import uuid4

if TYPE_CHECKING:
    from app.models.file_asset import FileAsset

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ConversionJob(Base):
    """Represents one requested file conversion."""

    __tablename__ = "conversion_jobs"

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'processing', 'completed', 'failed', 'cancelled')",
            name="ck_conversion_jobs_status",
        ),
        CheckConstraint(
            "input_size_bytes >= 0",
            name="ck_conversion_jobs_input_size",
        ),
        CheckConstraint(
            "output_size_bytes IS NULL OR output_size_bytes >= 0",
            name="ck_conversion_jobs_output_size",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_conversion_jobs_attempt_count",
        ),
        Index(
            "ix_conversion_jobs_status_created_at",
            "status",
            "created_at",
        ),
        Index(
            "ix_conversion_jobs_status_lease",
            "status",
            "processing_lease_expires_at",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="queued"
    )
    source_format: Mapped[str] = mapped_column(String(32), nullable=False)
    target_format: Mapped[str] = mapped_column(String(32), nullable=False)
    input_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    output_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)

    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processing_lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processing_token: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    attempt_count: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    assets: Mapped[list["FileAsset"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
