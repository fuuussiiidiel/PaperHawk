"""Alembic-Migrationen programmatisch ausführen (ohne alembic.ini).

Neue Datenbank: Schema direkt aus dem Modell, Stand „aktuell“ (`create_schema`).
Bestehende Datenbank: anstehende Migrationen ausführen, vorher Sicherung mit pg_dump.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


log = logging.getLogger(__name__)
KEEP_BACKUPS = 5


class MigrationError(RuntimeError):
    pass


def pending(engine: Engine) -> bool:
    """Gibt es noch nicht angewendete Migrationen?"""
    head = ScriptDirectory.from_config(alembic_config(engine)).get_current_head()
    with engine.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
    return current != head


def create_schema(conn, seed: bool) -> None:
    """Leere Datenbank: alle Tabellen aus dem Modell, Alembic-Stand „aktuell“ – in der
    Transaktion von `conn` (PostgreSQL kann Tabellen transaktional anlegen).
    `seed`: ersten Kunden für die Einrichtung anlegen."""
    from paperhawk.db import models
    from paperhawk.db.base import Base

    Base.metadata.create_all(conn)
    if seed:
        conn.execute(
            models.Customer.__table__.insert().values(name="Standard-Kunde", notes="", allowed_networks=[])
        )
    script = ScriptDirectory.from_config(alembic_config(conn.engine))
    MigrationContext.configure(conn).stamp(script, "head")


def backup_postgres(engine: Engine, backup_dir: Path) -> Path | None:
    """Sicherung vor Datenbank-Änderungen mit pg_dump (im Image enthalten). Ohne pg_dump: Hinweis."""
    import os
    import shutil
    import subprocess  # nosec B404 - fester Aufruf von pg_dump ohne Shell

    url = engine.url
    if url.get_backend_name() != "postgresql":
        return None
    tool = shutil.which("pg_dump")
    if tool is None:
        log.warning("pg_dump nicht gefunden – keine Sicherung vor dem Datenbank-Update")
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"paperhawk-vor-update-{datetime.now():%Y%m%d-%H%M%S}.dump"
    env = {**os.environ, "PGPASSWORD": url.password or ""}
    args = [tool, "-Fc", "-f", str(target), "-h", url.host or "localhost", "-p", str(url.port or 5432)]
    args += ["-U", url.username or "postgres", url.database or "paperhawk"]
    try:
        subprocess.run(args, env=env, check=True, timeout=3600, capture_output=True)  # nosec B603
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        detail = getattr(exc, "stderr", b"") or b""
        raise MigrationError(
            "Sicherung vor dem Datenbank-Update fehlgeschlagen – Update abgebrochen, nichts verändert: "
            + detail.decode("utf-8", "replace").strip()[:500]
        ) from exc
    for old in sorted(backup_dir.glob("paperhawk-vor-update-*.dump"))[:-KEEP_BACKUPS]:
        old.unlink(missing_ok=True)
    log.info("Datenbank vor dem Update gesichert: %s", target)
    return target


def alembic_config(engine: Engine) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option(
        "sqlalchemy.url", engine.url.render_as_string(hide_password=False).replace("%", "%%")
    )
    config.attributes["engine"] = engine
    return config


def upgrade(engine: Engine, revision: str = "head") -> None:
    config = alembic_config(engine)
    with engine.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
    if current is None and revision == "head":
        # neue Datenbank: Schema direkt aus dem Modell anlegen und als aktuell markieren
        with engine.begin() as conn:
            create_schema(conn, seed=True)
        return
    command.upgrade(config, revision)
