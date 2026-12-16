"""Protokoll des Servers (je Prozess): Meldungen von PaperHawk selbst in `docker compose logs`."""

from __future__ import annotations

import logging


def configure_server_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("alembic").setLevel(logging.WARNING)
    # die Zustandsprüfung von Docker (alle 30 s) nicht ins Protokoll schreiben
    logging.getLogger("uvicorn.access").addFilter(lambda record: "/api/health" not in record.getMessage())
