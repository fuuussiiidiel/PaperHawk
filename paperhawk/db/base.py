"""Verbindung und Sitzungen (PostgreSQL)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, inspect
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


class DatabaseNotConfigured(RuntimeError):
    pass


class Database:
    """Kapselt Engine und Session-Fabrik."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.engine: Engine = create_engine(
            url,
            # Zeitangaben immer in UTC (wie in der Anwendung)
            connect_args={"options": "-c timezone=UTC"},
            # Verbindungen vor Gebrauch prüfen (Datenbank-Container neu gestartet)
            # je Server-Prozess; PostgreSQL erlaubt im Container 200 Verbindungen
            pool_size=5,
            max_overflow=20,
            pool_pre_ping=True,
        )
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @classmethod
    def for_settings(cls, settings) -> Database:
        """Datenbank aus `database_url` (Docker: PAPERHAWK_DATABASE_URL aus .env)."""
        url = getattr(settings, "database_url", None)
        if not url:
            raise DatabaseNotConfigured(
                "Keine Datenbank eingestellt: PAPERHAWK_DATABASE_URL (bzw. database_url in config.yaml) "
                "fehlt, z. B. postgresql+psycopg://paperhawk:KENNWORT@db:5432/paperhawk. "
                "Im Docker-Betrieb setzt docker-compose.yml sie – bash app/deploy/setup.sh ausführen."
            )
        return cls(url)

    def session(self) -> Session:
        return self._sessions()

    @contextmanager
    def transaction(self) -> Iterator[Session]:
        with self._sessions() as session, session.begin():
            yield session

    def migrate(self, backup_dir: Path | None = None) -> None:
        """Bringt das Schema auf den neuesten Stand (wird beim Start automatisch ausgeführt).

        Mit `backup_dir`: vor anstehenden Migrationen die Datenbank sichern (pg_dump).
        """
        from paperhawk.db.migrate import backup_postgres, pending, upgrade

        if backup_dir is not None and pending(self.engine) and inspect(self.engine).get_table_names():
            backup_postgres(self.engine, backup_dir)
        upgrade(self.engine)
