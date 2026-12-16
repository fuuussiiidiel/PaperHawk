"""SNMP-Rohwerte: einen OID-Zweig eines Druckers einmalig (nur lesend) auslesen – für die Arbeit
an Profilen. Direkt erreichbare Drucker liest der Server, Drucker hinter einem Sammler der Sammler
mit seinem nächsten Abruf. Aufträge leben nur im Arbeitsspeicher (höchstens eine Stunde).
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from paperhawk.snmp.client import timeout_note, walk_partial
from paperhawk.snmp.oid import is_under, normalize_oid, oid_key
from paperhawk.snmp.snmprec import format_line, parse_line
from paperhawk.snmp.source import SnmpError, SnmpValue

log = logging.getLogger(__name__)

MAX_VALUES = 20_000  # mehr zeigt keine Tabelle sinnvoll an
WALK_TIMEOUT = 180.0
KEEP_SECONDS = 3600
_OID = re.compile(r"^1\.3\.6\.1(\.\d+)*$")

TYPE_NAMES = {
    SnmpValue.INTEGER: "Integer",
    SnmpValue.OCTET_STRING: "Text",
    SnmpValue.NULL: "Null",
    SnmpValue.OBJECT_IDENTIFIER: "OID",
    SnmpValue.IP_ADDRESS: "IP-Adresse",
    SnmpValue.COUNTER32: "Counter32",
    SnmpValue.GAUGE32: "Gauge32",
    SnmpValue.TIMETICKS: "TimeTicks",
    SnmpValue.OPAQUE: "Opaque",
    SnmpValue.COUNTER64: "Counter64",
}


def check_root(root: str) -> str:
    root = normalize_oid(root.strip())
    if not _OID.match(root):
        raise ValueError("Bitte eine numerische OID unterhalb von 1.3.6.1 angeben, z. B. 1.3.6.1.2.1.43.")
    return root


def display(value: SnmpValue) -> tuple[str, str]:
    """(Typ, Anzeige) – Texte lesbar, Bytefolgen als Hex."""
    kind = TYPE_NAMES.get(value.tag, str(value.tag))
    if isinstance(value.value, bytes):
        try:
            text = value.value.decode("utf-8")
            if all(ch.isprintable() or ch in "\t\r\n" for ch in text):
                return kind, text
        except UnicodeDecodeError:
            pass
        return f"{kind} (hex)", value.value.hex(" ")
    return kind, "" if value.value is None else str(value.value)


@dataclass
class WalkJob:
    id: str
    printer_id: int
    host: str
    root: str
    user: str
    collector_id: int | None
    status: str = "pending"  # pending | sent | running | done | error
    created: float = field(default_factory=time.time)
    finished: float | None = None
    error: str | None = None
    data: dict[str, SnmpValue] = field(default_factory=dict)
    truncated: bool = False
    duration_ms: int | None = None

    def finish(self, data: dict[str, SnmpValue], error: str | None, duration_ms: int | None) -> None:
        ordered = sorted(data, key=oid_key)
        self.truncated = len(ordered) > MAX_VALUES
        self.data = {oid: data[oid] for oid in ordered[:MAX_VALUES]}
        self.error, self.duration_ms = error, duration_ms
        self.status = "error" if error and not data else "done"
        self.finished = time.time()

    def out(self, with_values: bool = True) -> dict[str, Any]:
        result: dict[str, Any] = {
            "id": self.id,
            "printer_id": self.printer_id,
            "root": self.root,
            "status": self.status,
            "via_collector": self.collector_id is not None,
            "error": self.error,
            "count": len(self.data),
            "truncated": self.truncated,
            "duration_ms": self.duration_ms,
            "created_at": self.created,
        }
        if with_values:
            result["values"] = [[oid, *display(v)] for oid, v in self.data.items()]
        return result

    def snmprec(self) -> list[str]:
        return [format_line(oid, v) for oid, v in self.data.items()]


class WalkJobs:
    """Aufträge in der Datenbank – damit sieht jeder Server-Prozess sie (Auftrag in Prozess A,
    Abruf durch den Sammler bei Prozess B, Ergebnis bei Prozess C)."""

    def __init__(self, db) -> None:
        self.db = db
        self._tasks: set[asyncio.Task] = set()

    @staticmethod
    def _job(row) -> WalkJob:
        data: dict[str, SnmpValue] = {}
        for line in (row.lines or "").splitlines():
            try:
                parsed = parse_line(line)
            except (ValueError, IndexError):
                continue
            if parsed:
                data[parsed[0]] = parsed[1]
        created = row.created_at.timestamp() if row.created_at else time.time()
        job = WalkJob(row.id, row.printer_id, row.host, row.root, row.requested_by, row.collector_id)
        job.status, job.created, job.error = row.status, created, row.error
        job.finished = row.finished_at.timestamp() if row.finished_at else None
        job.data, job.truncated, job.duration_ms = data, row.truncated, row.duration_ms
        return job

    def _save(self, job: WalkJob) -> None:
        from datetime import UTC, datetime

        from paperhawk.db.models import SnmpWalkJob

        with self.db.transaction() as session:
            row = session.get(SnmpWalkJob, job.id)
            if row is None:
                return
            row.status, row.error = job.status, job.error
            row.lines = "\n".join(job.snmprec())
            row.count, row.truncated, row.duration_ms = len(job.data), job.truncated, job.duration_ms
            row.finished_at = datetime.fromtimestamp(job.finished, UTC) if job.finished else None

    def create(self, printer_id: int, host: str, root: str, user: str, collector_id: int | None) -> WalkJob:
        from datetime import timedelta

        from sqlalchemy import delete

        from paperhawk.db.models import SnmpWalkJob, utcnow

        job_id = secrets.token_hex(8)
        with self.db.transaction() as session:
            # alte Aufträge aufräumen (Rohwerte können groß sein)
            session.execute(
                delete(SnmpWalkJob).where(SnmpWalkJob.created_at < utcnow() - timedelta(seconds=KEEP_SECONDS))
            )
            session.add(
                SnmpWalkJob(
                    id=job_id,
                    printer_id=printer_id,
                    collector_id=collector_id,
                    host=host,
                    root=root,
                    requested_by=user,
                    status="pending",
                    lines="",
                    count=0,
                    truncated=False,
                )
            )
        return WalkJob(job_id, printer_id, host, root, user, collector_id)

    def get(self, job_id: str) -> WalkJob | None:
        from paperhawk.db.models import SnmpWalkJob

        with self.db.session() as session:
            row = session.get(SnmpWalkJob, job_id)
            return self._job(row) if row is not None else None

    def has_pending(self, collector_id: int) -> bool:
        from sqlalchemy import select

        from paperhawk.db.models import SnmpWalkJob

        with self.db.session() as session:
            return (
                session.scalar(
                    select(SnmpWalkJob.id)
                    .where(SnmpWalkJob.collector_id == collector_id, SnmpWalkJob.status == "pending")
                    .limit(1)
                )
                is not None
            )

    # ------------------------------------------------------------ direkt (Server)
    def run_direct(self, job: WalkJob, make_source) -> None:
        async def run() -> None:
            job.status = "running"
            await asyncio.to_thread(self._save, job)
            started = time.monotonic()
            source = make_source()
            try:
                data, complete = await walk_partial(source, job.root, WALK_TIMEOUT)
                job.finish(
                    data,
                    None if complete else timeout_note(len(data), WALK_TIMEOUT),
                    int((time.monotonic() - started) * 1000),
                )
            except SnmpError as exc:
                job.finish({}, str(exc), None)
            except Exception as exc:  # pragma: no cover - Sicherheitsnetz
                log.exception("SNMP-Rohwerte von %s", job.host)
                job.finish({}, f"Interner Fehler: {exc}", None)
            finally:
                try:
                    await source.close()
                except Exception:  # pragma: no cover
                    pass
            await asyncio.to_thread(self._save, job)

        task = asyncio.get_running_loop().create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ------------------------------------------------------------ über Sammler
    def for_collector(self, collector_id: int, printer_ids: set[int]) -> list[dict]:
        """Offene Aufträge für einen Sammler (werden dabei als „übergeben“ markiert)."""
        from sqlalchemy import select

        from paperhawk.db.models import SnmpWalkJob, utcnow

        jobs = []
        with self.db.transaction() as session:
            rows = session.scalars(
                select(SnmpWalkJob)
                .where(SnmpWalkJob.collector_id == collector_id, SnmpWalkJob.status == "pending")
                .with_for_update(skip_locked=True)  # zwei gleichzeitige Abrufe bekommen ihn nicht doppelt
            ).all()
            for row in rows:
                if row.printer_id not in printer_ids:
                    row.status, row.error = "error", "Drucker ist beim Sammler nicht aktiv (pausiert?)."
                    row.finished_at = utcnow()
                    continue
                row.status = "sent"
                jobs.append({"id": row.id, "printer_id": row.printer_id, "root": row.root})
        return jobs

    def deliver(
        self, collector_id: int, job_id: str, lines: str, error: str | None, duration_ms: int | None
    ) -> bool:
        job = self.get(job_id)
        if job is None or job.collector_id != collector_id or job.status not in ("sent", "pending"):
            return False
        data: dict[str, SnmpValue] = {}
        for line in lines.splitlines():
            try:
                parsed = parse_line(line)
            except (ValueError, IndexError):
                continue
            if parsed and is_under(parsed[0], job.root):
                data[parsed[0]] = parsed[1]
        job.finish(data, error, duration_ms)
        self._save(job)
        return True
