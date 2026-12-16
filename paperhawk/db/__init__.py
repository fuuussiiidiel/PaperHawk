"""Datenbank: PostgreSQL über SQLAlchemy; Schemaänderungen über Alembic-Migrationen."""

from paperhawk.db.base import Base, Database

__all__ = ["Base", "Database"]
