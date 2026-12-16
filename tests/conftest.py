from pathlib import Path

import pytest

from paperhawk.plugins import available_plugins
from paperhawk.profiles import ProfileRegistry

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
BUILTIN_PROFILES = ROOT / "profiles"


@pytest.fixture
def builtin_registry() -> ProfileRegistry:
    return ProfileRegistry.load(BUILTIN_PROFILES, None, known_plugins=available_plugins().keys())


@pytest.fixture
def color_fixture() -> Path:
    return FIXTURES / "synthetic-color-laser.snmprec"


@pytest.fixture
def mono_fixture() -> Path:
    return FIXTURES / "synthetic-mono.snmprec"


@pytest.fixture(autouse=True)
def _no_real_knocking(monkeypatch):
    """Tests klopfen nie an echte Adressen an: Geräte ohne Antwort gelten als nicht vorhanden."""
    from paperhawk.poller import wake

    async def nobody_home(host: str) -> bool:
        return False

    monkeypatch.setattr(wake, "knock", nobody_home)
    monkeypatch.setattr(wake, "WAKE_DELAY", 0.0)


# ------------------------------------------------------------------ Datenbank (PostgreSQL)
# PAPERHAWK_TEST_DATABASE_URL=postgresql+psycopg://user:kennwort@localhost:5432/postgres
# Verbindung mit Rechten zum Anlegen von Datenbanken; jeder Test bekommt eine eigene, frische
# Datenbank, die danach wieder gelöscht wird.
import os  # noqa: E402
import uuid  # noqa: E402

TEST_DATABASE_URL = os.environ.get("PAPERHAWK_TEST_DATABASE_URL", "")
_created: list[tuple[str, object]] = []


def new_database():
    """Frische, leere PostgreSQL-Datenbank für einen Test."""
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url

    from paperhawk.db import Database

    name = f"t_{uuid.uuid4().hex[:12]}"
    admin = create_engine(TEST_DATABASE_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.exec_driver_sql(f'CREATE DATABASE "{name}"')
    admin.dispose()
    db = Database(make_url(TEST_DATABASE_URL).set(database=name).render_as_string(hide_password=False))
    _created.append((name, db))
    return db


@pytest.fixture(autouse=True)
def _drop_test_databases():
    yield
    if not _created:
        return
    from sqlalchemy import create_engine

    admin = create_engine(TEST_DATABASE_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        while _created:
            name, db = _created.pop()
            db.engine.dispose()
            conn.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    admin.dispose()


def pytest_configure(config):
    if not TEST_DATABASE_URL:
        raise pytest.UsageError(
            "PAPERHAWK_TEST_DATABASE_URL fehlt – Tests brauchen PostgreSQL, z. B.\n"
            "docker run -d --name paperhawk-test-db -e POSTGRES_PASSWORD=test -p 5432:5432 postgres:17\n"
            "PAPERHAWK_TEST_DATABASE_URL=postgresql+psycopg://postgres:test@localhost:5432/postgres pytest"
        )
