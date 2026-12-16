"""Mehrere Server-Prozesse: geteilter Zustand (2FA-Zwischenschritt, Ratenbegrenzung,
SNMP-Rohwerte-Aufträge, Status der Hintergrunddienste)

Revision ID: 0026
Revises: 0025
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "auth_challenges",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
    )
    op.create_index("ix_auth_challenges_expires_at", "auth_challenges", ["expires_at"])
    op.create_table(
        "rate_limits",
        sa.Column("key", sa.String(200), primary_key=True),
        sa.Column("hits", sa.JSON(), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rate_limits_updated_at", "rate_limits", ["updated_at"])
    op.create_table(
        "snmp_walk_jobs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "printer_id", sa.Integer(), sa.ForeignKey("printers.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "collector_id", sa.Integer(), sa.ForeignKey("collectors.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("root", sa.String(255), nullable=False),
        sa.Column("requested_by", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("lines", sa.Text(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("truncated", sa.Boolean(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
    )
    op.create_index("ix_snmp_walk_jobs_printer_id", "snmp_walk_jobs", ["printer_id"])
    op.create_index("ix_snmp_walk_jobs_collector_id", "snmp_walk_jobs", ["collector_id"])
    op.create_index("ix_snmp_walk_jobs_created_at", "snmp_walk_jobs", ["created_at"])
    op.create_table(
        "cluster_status",
        sa.Column("key", sa.String(128), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    for table in ("cluster_status", "snmp_walk_jobs", "rate_limits", "auth_challenges"):
        op.drop_table(table)
