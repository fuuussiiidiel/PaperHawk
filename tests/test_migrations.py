"""Schema: neue Datenbank aus dem Modell, Alembic-Stand, Sicherung vor Migrationen."""

from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from paperhawk.db.base import Base
from paperhawk.db.migrate import alembic_config, pending
from tests.conftest import new_database


def test_new_database_is_created_from_model_and_stamped():
    db = new_database()
    db.migrate()
    tables = set(inspect(db.engine).get_table_names())
    assert {"users", "printers", "printer_snapshots", "customers", "collectors"} <= tables
    with db.engine.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
        assert conn.execute(text("SELECT name FROM customers")).scalar() == "Standard-Kunde"
    head = ScriptDirectory.from_config(alembic_config(db.engine)).get_current_head()
    assert current == head and not pending(db.engine)
    db.migrate()  # mehrfach ausführbar, legt nichts doppelt an
    with db.engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM customers")).scalar() == 1


def test_model_and_database_match():
    """Keine Abweichung zwischen Modell und angelegter Datenbank (sonst fehlt eine Migration)."""
    db = new_database()
    db.migrate()
    with db.engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_every_migration_can_go_back_and_forth():
    """Jede Migration: vom aktuellen Stand eine zurück und wieder vor – danach muss die Datenbank
    exakt zum Modell passen (prüft upgrade() neuer Migrationen gegen das Modell)."""
    from alembic import command

    from paperhawk.db.migrate import alembic_config

    db = new_database()
    db.migrate()
    config = alembic_config(db.engine)
    script = ScriptDirectory.from_config(config)
    revisions = [r.revision for r in script.walk_revisions()]  # neueste zuerst
    for revision in revisions[:-1]:  # der Ausgangsstand hat keinen Vorgänger
        command.downgrade(config, "-1")
        command.upgrade(config, "head")
        with db.engine.connect() as conn:
            assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == [], revision
