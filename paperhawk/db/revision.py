"""Hilfsskript für Entwickler: neue Migration aus den Modelländerungen erzeugen.

Braucht eine PostgreSQL-Datenbank auf dem Stand VOR der Modelländerung (z. B. die
Entwicklungsdatenbank, die schon vor der Änderung bestand) – eine neu angelegte Datenbank entsteht
aus dem aktuellen Modell und zeigt deshalb keinen Unterschied. Alternativ die Migration von Hand
schreiben; tests/test_migrations.py prüft jede Migration gegen das Modell (zurück und wieder vor).


PAPERHAWK_DATABASE_URL=postgresql+psycopg://… python -m paperhawk.db.revision "Drucker-Tabelle"
"""

from __future__ import annotations

import os
import sys

from alembic import command

from paperhawk.db.base import Database
from paperhawk.db.migrate import alembic_config


def main() -> None:
    url = os.environ.get("PAPERHAWK_DATABASE_URL")
    if not url:
        sys.exit("PAPERHAWK_DATABASE_URL fehlt (PostgreSQL-Datenbank auf dem aktuellen Stand).")
    message = " ".join(sys.argv[1:]) or "Änderung"
    db = Database(url)
    db.migrate()
    command.revision(alembic_config(db.engine), message=message, autogenerate=True)


if __name__ == "__main__":
    main()
