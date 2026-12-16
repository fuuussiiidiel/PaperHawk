"""Ausgangsstand (PostgreSQL): Schema entspricht dem Modell in paperhawk/db/models.py

Neue Datenbanken legt PaperHawk direkt aus dem Modell an und markiert sie mit diesem Stand
(paperhawk/db/migrate.py: create_schema). Alle späteren Schemaänderungen kommen als neue
Migrationen hinzu (python -m paperhawk.db.revision "Beschreibung").

Revision ID: 0025
Revises: –
"""

from collections.abc import Sequence

revision: str = "0025"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    raise NotImplementedError("Ausgangsstand – davor gibt es nichts.")
