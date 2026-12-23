"""Add worker lease recovery fields.

Revision ID: 9d4a7c2e6b11
Revises: 3b9fdde8e3a7
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9d4a7c2e6b11"
down_revision: str | Sequence[str] | None = "3b9fdde8e3a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add processing ownership and lease metadata."""

    with op.batch_alter_table("conversion_jobs") as batch_op:
        batch_op.add_column(
            sa.Column(
                "processing_started_at",
                sa.DateTime(timezone=True),
                nullable=True,
            )
        )
        batch_op.add_column(
            sa.Column(
                "processing_lease_expires_at",
                sa.DateTime(timezone=True),
                nullable=True,
            )
        )
        batch_op.add_column(
            sa.Column(
                "processing_token",
                sa.String(length=36),
                nullable=True,
            )
        )
        batch_op.add_column(
            sa.Column(
                "attempt_count",
                sa.BigInteger(),
                nullable=False,
                server_default="0",
            )
        )
        batch_op.create_check_constraint(
            "ck_conversion_jobs_attempt_count",
            "attempt_count >= 0",
        )
        batch_op.create_index(
            "ix_conversion_jobs_status_lease",
            ["status", "processing_lease_expires_at"],
            unique=False,
        )


def downgrade() -> None:
    """Remove worker lease metadata."""

    with op.batch_alter_table("conversion_jobs") as batch_op:
        batch_op.drop_index("ix_conversion_jobs_status_lease")
        batch_op.drop_constraint(
            "ck_conversion_jobs_attempt_count",
            type_="check",
        )
        batch_op.drop_column("attempt_count")
        batch_op.drop_column("processing_token")
        batch_op.drop_column("processing_lease_expires_at")
        batch_op.drop_column("processing_started_at")
