"""Zusammenarbeit mehrerer Server-Prozesse (uvicorn --workers) über PostgreSQL.

* **Bus** – Nachrichten an alle Prozesse über LISTEN/NOTIFY, z. B. „Sammler 3 wecken“,
  „Profile neu laden“, „Benachrichtigungen versenden“. Auch der sendende Prozess erhält sie.
* **Leitung** – genau ein Prozess betreibt die Hintergrunddienste (Abfragen, Benachrichtigungen,
  Sicherheitsprüfung, Netzsuche). Er hält dafür eine Sperre (pg_advisory_lock) auf einer eigenen
  Verbindung; bricht sie weg (Prozess beendet, Verbindung verloren), übernimmt ein anderer.
* **exclusive** – Startaufgaben (Migrationen, eigene CA …) nur in einem Prozess gleichzeitig.
* **Status** – Laufzeitstatus der Hintergrunddienste für alle Prozesse lesbar (cluster_status).
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import os
import threading
from collections import defaultdict
from collections.abc import Callable, Iterator
from typing import Any

import psycopg
from sqlalchemy import Engine, select, text
from sqlalchemy.engine import make_url

from paperhawk.db.models import ClusterStatus, utcnow

log = logging.getLogger(__name__)

CHANNEL = "paperhawk"
LEADER_LOCK = 74_202_600  # feste Nummern für pg_advisory_lock
LEADER_CHECK_SECONDS = 5


def _dsn(engine: Engine) -> str:
    """SQLAlchemy-Adresse -> libpq-Adresse für eine eigene psycopg-Verbindung."""
    url = make_url(engine.url.render_as_string(hide_password=False)).set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


def _key(name: str) -> int:
    """Stabile Sperrnummer aus einem Namen."""
    import zlib

    return 74_202_000_000 + zlib.crc32(name.encode())


@contextlib.contextmanager
def exclusive(engine: Engine, name: str) -> Iterator[None]:
    """Nur ein Prozess gleichzeitig (z. B. Migration, CA anlegen) – die anderen warten."""
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _key(name)})
        conn.commit()
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _key(name)})
            conn.commit()


# ---------------------------------------------------------------- Status
def set_status(engine: Engine, key: str, value: dict) -> None:
    from sqlalchemy.dialects.postgresql import insert

    stmt = insert(ClusterStatus).values(key=key, value=value, updated_at=utcnow())
    stmt = stmt.on_conflict_do_update(index_elements=["key"], set_={"value": value, "updated_at": utcnow()})
    with engine.begin() as conn:
        conn.execute(stmt)


def get_status(engine: Engine, key: str) -> dict | None:
    with engine.connect() as conn:
        return conn.execute(select(ClusterStatus.value).where(ClusterStatus.key == key)).scalar()


def delete_status(engine: Engine, key: str) -> None:
    from sqlalchemy import delete

    with engine.begin() as conn:
        conn.execute(delete(ClusterStatus).where(ClusterStatus.key == key))


# ---------------------------------------------------------------- Bus
class Bus:
    """Nachrichten an alle Server-Prozesse. `on(event, handler)` – handler(arg: str) läuft in der
    Ereignisschleife des Prozesses (darf auch eine Coroutine sein)."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._handlers: dict[str, list[Callable[[str], Any]]] = defaultdict(list)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()

    def on(self, event: str, handler: Callable[[str], Any]) -> None:
        self._handlers[event].append(handler)

    def publish(self, event: str, arg: object = "") -> None:
        """Thread-sicher; kommt bei allen Prozessen an (auch bei diesem)."""
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT pg_notify(:c, :p)"), {"c": CHANNEL, "p": f"{event}:{arg}"})
                conn.commit()
        except Exception:  # Nachricht ist nie wichtiger als die eigentliche Aufgabe
            log.exception("Nachricht %s an die anderen Prozesse fehlgeschlagen", event)

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop.clear()
        self._thread = threading.Thread(target=self._listen, name="paperhawk-bus", daemon=True)
        self._thread.start()
        self._ready.wait(10)  # erst weiter, wenn LISTEN aktiv ist (sonst gehen frühe Nachrichten verloren)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(5)

    def _listen(self) -> None:
        while not self._stop.is_set():
            try:
                with psycopg.connect(_dsn(self.engine), autocommit=True) as conn:
                    conn.execute(f"LISTEN {CHANNEL}")
                    self._ready.set()
                    while not self._stop.is_set():
                        for note in conn.notifies(timeout=0.2):
                            self._dispatch(note.payload)
            except Exception:
                if self._stop.is_set():
                    return
                log.exception("Verbindung für Nachrichten zwischen den Prozessen verloren – neuer Versuch")
                self._stop.wait(2)

    def _dispatch(self, payload: str) -> None:
        event, _, arg = payload.partition(":")
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        for handler in self._handlers.get(event, []):
            loop.call_soon_threadsafe(self._run, handler, arg)

    @staticmethod
    def _run(handler: Callable[[str], Any], arg: str) -> None:
        try:
            result = handler(arg)
            if inspect.isawaitable(result):
                asyncio.ensure_future(result)
        except Exception:
            log.exception("Nachricht konnte nicht verarbeitet werden")


# ---------------------------------------------------------------- Leitung
class Leadership:
    """Genau ein Prozess betreibt die Hintergrunddienste."""

    def __init__(self, engine: Engine, gain: Callable[[], Any], lose: Callable[[], Any]) -> None:
        self.engine = engine
        self._gain, self._lose = gain, lose
        self._conn: psycopg.Connection | None = None
        self._task: asyncio.Task | None = None
        self.is_leader = False

    async def start(self) -> None:
        await self._try()  # sofort versuchen – der erste Prozess startet die Dienste ohne Verzögerung
        self._task = asyncio.get_running_loop().create_task(self._run(), name="paperhawk-leitung")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
        if self.is_leader:
            await self._step_down()

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(LEADER_CHECK_SECONDS)
            if self.is_leader:
                if not await asyncio.to_thread(self._alive):
                    log.warning("Sperre der Leitung verloren – Hintergrunddienste werden angehalten")
                    await self._step_down()
            else:
                await self._try()

    async def _try(self) -> None:
        got = await asyncio.to_thread(self._acquire)
        if got:
            self.is_leader = True
            log.info("Dieser Prozess (%d) übernimmt die Hintergrunddienste", os.getpid())
            result = self._gain()
            if inspect.isawaitable(result):
                await result

    async def _step_down(self) -> None:
        self.is_leader = False
        result = self._lose()
        if inspect.isawaitable(result):
            await result
        await asyncio.to_thread(self._close)

    def _acquire(self) -> bool:
        try:
            if self._conn is None or self._conn.closed:
                self._conn = psycopg.connect(_dsn(self.engine), autocommit=True)
            row = self._conn.execute("SELECT pg_try_advisory_lock(%s)", (LEADER_LOCK,)).fetchone()
            return bool(row and row[0])
        except Exception:
            log.exception("Leitung konnte nicht geprüft werden")
            self._close()
            return False

    def _alive(self) -> bool:
        try:
            assert self._conn is not None
            self._conn.execute("SELECT 1")
            return True
        except Exception:
            return False

    def _close(self) -> None:
        if self._conn is not None:
            with contextlib.suppress(Exception):
                self._conn.close()
        self._conn = None


class ClusterActions:
    """Aufträge an alle Server-Prozesse – die Routen müssen nicht wissen, welcher Prozess leitet."""

    def __init__(self, bus: Bus) -> None:
        import secrets

        self.bus = bus
        self.origin = secrets.token_hex(6)  # Kennung dieses Prozesses (dieser Anwendung)

    def wake_notifier(self) -> None:
        self.bus.publish("notifier")

    def trigger_poller(self) -> None:
        self.bus.publish("poller")

    def trigger_scanner(self) -> None:
        self.bus.publish("scanner")

    # neu laden: der auslösende Prozess hat es schon getan (seine Kennung wird mitgeschickt)
    def reload_registry(self) -> None:
        self.bus.publish("registry", self.origin)

    def reload_settings(self) -> None:
        self.bus.publish("settings", self.origin)

    def apply_tls(self) -> None:
        self.bus.publish("tls", self.origin)

    def from_other(self, arg: str) -> bool:
        return arg != self.origin
