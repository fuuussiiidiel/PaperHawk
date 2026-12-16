"""Drucker: Adresse der Weboberfläche wählbar (http/https/eigener Port)

Revision ID: 0027
Revises: 0026
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("printers", sa.Column("web_ui_address", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("printers", "web_ui_address")
