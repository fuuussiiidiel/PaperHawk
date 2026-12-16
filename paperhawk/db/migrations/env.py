"""Alembic-Umgebung. Neue Migration erzeugen (im Repository-Ordner):

python -m paperhawk.db.revision "Beschreibung"
"""

from alembic import context

from paperhawk.db import models  # noqa: F401  (Modelle registrieren)
from paperhawk.db.base import Base

config = context.config
target_metadata = Base.metadata


def run_migrations() -> None:
    engine = config.attributes.get("engine")
    if engine is None:
        from sqlalchemy import create_engine

        engine = create_engine(config.get_main_option("sqlalchemy.url"))
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()


run_migrations()
