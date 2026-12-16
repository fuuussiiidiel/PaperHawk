"""Druckersuche: Netzbereich per SNMP abfragen, Drucker erkennen, Funde abgleichen.

- nur lesend (SNMP GET), gedrosselt (begrenzte Gleichzeitigkeit, kurzer Timeout)
- probiert nur die gemeinsamen SNMP-Zugänge und die des eigenen Kunden
- Drucker = hrDeviceType „printer“ oder Printer-MIB-Werte (Seriennummer, Seitenzähler)
- Details (Hersteller, Modell, Seriennummer, MAC, Firmware) über dieselbe Profil-Erkennung
  wie die normale Abfrage
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from paperhawk.credentials import snmp_candidates, vendor_of
from paperhawk.db.models import DiscoveryFinding, DiscoveryRange, Printer, utcnow
from paperhawk.discovery.networks import RangeError, targets
from paperhawk.profiles.engine import probe
from paperhawk.snmp.source import SnmpError
from paperhawk.web.cluster import delete_status, set_status  # noqa: E402

log = logging.getLogger(__name__)

CONCURRENCY = 32
SCHEDULE_CHECK_SECONDS = 300

OID_SYS_DESCR = "1.3.6.1.2.1.1.1.0"
OID_SYS_OBJECT_ID = "1.3.6.1.2.1.1.2.0"
OID_HR_DEVICE_TYPE = "1.3.6.1.2.1.25.3.2.1.2.1"
OID_PRT_SERIAL = "1.3.6.1.2.1.43.5.1.1.17.1"
OID_PRT_LIFE_COUNT = "1.3.6.1.2.1.43.10.2.1.4.1.1"
HR_DEVICE_PRINTER = "1.3.6.1.2.1.25.3.1.5"
IDENTIFY_OIDS = [OID_SYS_DESCR, OID_SYS_OBJECT_ID, OID_HR_DEVICE_TYPE, OID_PRT_SERIAL, OID_PRT_LIFE_COUNT]


@dataclass
class Progress:
    range_id: int
    total: int
    done: int = 0
    responded: int = 0
    printers: int = 0
    started: float = field(default_factory=time.monotonic)


def _aware(value: datetime | None) -> datetime | None:
    return value if value is None or value.tzinfo else value.replace(tzinfo=UTC)


def is_printer(values: dict[str, Any]) -> bool:
    device_type = values.get(OID_HR_DEVICE_TYPE)
    if device_type is not None and str(device_type.value).rstrip(".") == HR_DEVICE_PRINTER:
        return True
    return any(values.get(oid) is not None for oid in (OID_PRT_SERIAL, OID_PRT_LIFE_COUNT))


async def check_host(
    host: str,
    candidates,
    quick_factory,
    full_factory,
    registry,
    probe_options: dict,
    progress: Progress | None = None,
) -> dict[str, Any] | None:
    """Fragt eine Adresse ab. Drucker -> Fund (dict), sonst None. Wird auch vom Sammler genutzt.

    `candidates`: Liste (SNMP-Zugang, Beschreibung) – nur die erlaubten Zugänge des Kunden.
    """
    for credentials, summary in candidates:
        source = quick_factory(host, credentials)
        try:
            values = await source.get(IDENTIFY_OIDS)
        except SnmpError:
            continue  # keine Antwort bzw. Zugang abgelehnt -> nächster Zugang
        except Exception:  # pragma: no cover - einzelne Adresse darf die Suche nicht stoppen
            log.debug("Abfrage von %s fehlgeschlagen", host, exc_info=True)
            continue
        finally:
            try:
                await source.close()
            except Exception:  # pragma: no cover
                pass
        if not any(v is not None for v in values.values()):
            continue
        if progress is not None:
            progress.responded += 1
        if not is_printer(values):
            return None  # antwortet, ist aber kein Drucker (Switch, Server …)
        return await identify(host, credentials, summary, full_factory, registry, probe_options)
    return None


async def identify(
    host: str, credentials, summary: str, factory, registry, probe_options: dict
) -> dict[str, Any]:
    source = factory(host, credentials)
    try:
        result = await probe(source, registry, host, options=probe_options)
    finally:
        try:
            await source.close()
        except Exception:  # pragma: no cover
            pass
    profile = registry.get(result.profile_id) if result.profile_id else None
    vendor_id = vendor_of(registry, result.profile_id)
    vendor = registry.get(vendor_id) if vendor_id else None

    def text(key: str, limit: int) -> str | None:
        value = result.value(key)
        return str(value)[:limit] if value not in (None, "") else None

    return {
        "host": host,
        "profile_id": profile.id if profile and (result.sys_object_id or result.sys_descr) else None,
        "vendor": vendor.name if vendor else None,
        "model": text("model", 255) or text("printer_name", 255),
        "serial": text("serial", 128),
        "mac": text("mac", 32),
        "firmware": text("firmware", 128) or text("software_version", 128),
        "sys_name": text("hostname", 255),
        "sys_location": text("sys_location", 255),
        "snmp_summary": summary[:255],
    }


PROGRESS_SECONDS = 2
PROGRESS_STALE_SECONDS = 60  # kein Lebenszeichen mehr (Prozess beendet) -> gilt nicht mehr als laufend


def progress_of(engine, range_id: int) -> dict | None:
    """Fortschritt einer laufenden Suche (aus irgendeinem Server-Prozess) oder None."""
    from sqlalchemy import select as _select

    from paperhawk.db.models import ClusterStatus

    with engine.connect() as conn:
        row = conn.execute(
            _select(ClusterStatus.value, ClusterStatus.updated_at).where(
                ClusterStatus.key == f"discovery:{range_id}"
            )
        ).first()
    if row is None or utcnow() - _aware(row.updated_at) > timedelta(seconds=PROGRESS_STALE_SECONDS):
        return None
    return row.value


class DiscoveryService:
    def __init__(self, state, source_factory) -> None:
        try:
            self._loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:  # außerhalb der Ereignisschleife erzeugt (Tests)
            self._loop = None
        self.state = state  # app.state: db, registry, secrets, settings, poller
        self.source_factory = source_factory  # schnelle Abfrage (kurzer Timeout, keine Wiederholung)
        self.running: dict[int, Progress] = {}
        self._tasks: set[asyncio.Task] = set()
        self._loop_task: asyncio.Task | None = None

    # ------------------------------------------------------------ starten
    def is_running(self, range_id: int) -> bool:
        """Läuft die Suche – in diesem oder einem anderen Server-Prozess?"""
        return range_id in self.running or progress_of(self.state.db.engine, range_id) is not None

    def trigger(self, range_id: int) -> bool:
        """Startet die Suche im Hintergrund. False, wenn sie bereits läuft."""
        if self.is_running(range_id):
            return False
        self.running[range_id] = Progress(range_id, total=0)
        task = asyncio.get_running_loop().create_task(self.run(range_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return True

    async def run(self, range_id: int) -> dict[str, Any] | None:
        progress = self.running.setdefault(range_id, Progress(range_id, total=0))
        # Fortschritt für alle Server-Prozesse sichtbar (die Seite fragt evtl. einen anderen ab)
        ticker = asyncio.get_running_loop().create_task(self._publish_progress(progress))
        try:
            return await self._run(range_id, progress)
        except Exception as exc:  # pragma: no cover - Sicherheitsnetz
            log.exception("Suche in Bereich %s fehlgeschlagen", range_id)
            await asyncio.to_thread(self.finish, range_id, progress, {"error": str(exc)})
            return None
        finally:
            ticker.cancel()
            self.running.pop(range_id, None)
            await asyncio.to_thread(delete_status, self.state.db.engine, f"discovery:{range_id}")

    async def _publish_progress(self, progress: Progress) -> None:
        engine = self.state.db.engine
        while True:
            value = {
                "total": progress.total,
                "done": progress.done,
                "responded": progress.responded,
                "printers": progress.printers,
            }
            await asyncio.to_thread(set_status, engine, f"discovery:{progress.range_id}", value)
            await asyncio.sleep(PROGRESS_SECONDS)

    def _prepare(self, range_id: int):
        with self.state.db.session() as session:
            rng = session.get(DiscoveryRange, range_id)
            if rng is None:
                return None
            hosts = targets(rng.network, rng.exclude)
            candidates = snmp_candidates(session, self.state.secrets, self.state.settings, rng.customer_id)
            return rng.customer_id, hosts, [(c.credentials(), c.summary()) for c in candidates]

    async def _run(self, range_id: int, progress: Progress) -> dict[str, Any] | None:
        try:
            prepared = await asyncio.to_thread(self._prepare, range_id)
        except RangeError as exc:
            await asyncio.to_thread(self.finish, range_id, progress, {"error": str(exc)})
            return None
        if prepared is None:
            return None
        customer_id, hosts, candidates = prepared
        progress.total = len(hosts)
        semaphore = asyncio.Semaphore(CONCURRENCY)
        found: list[dict[str, Any]] = []

        async def one(host: str) -> None:
            async with semaphore:
                try:
                    result = await self._check(host, candidates, progress)
                finally:
                    progress.done += 1
                if result:
                    progress.printers += 1
                    found.append(result)

        await asyncio.gather(*(one(h) for h in hosts))
        stats = await asyncio.to_thread(self.store, range_id, customer_id, found)
        for printer_id in stats.pop("moved_ids", []):
            await self.state.poller.poll_printer(printer_id)  # gleich unter der neuen Adresse abfragen
        summary = {
            "scanned": progress.total,
            "responded": progress.responded,
            "printers": progress.printers,
            "duration_s": round(time.monotonic() - progress.started, 1),
            **stats,
        }
        await asyncio.to_thread(self.finish, range_id, progress, summary)
        return summary

    async def _check(self, host: str, candidates, progress: Progress) -> dict[str, Any] | None:
        poller = self.state.poller
        return await check_host(
            host,
            candidates,
            self.source_factory,
            poller.source_factory,
            self.state.registry,
            poller.probe_options,
            progress,
        )

    # ------------------------------------------------------------ speichern
    def store(self, range_id: int, customer_id: int, found: list[dict[str, Any]]) -> dict[str, int]:
        """Funde speichern und abgleichen. Ein bekannter Drucker, der unter seiner alten Adresse
        nicht mehr antwortet, hier aber mit gleicher Seriennummer bzw. MAC auftaucht (neue Adresse
        per DHCP), bekommt die neue Adresse – und wird sofort wieder abgefragt."""
        now = utcnow()
        new = known = 0
        moved: list[int] = []
        with self.state.db.transaction() as session:
            rng = session.get(DiscoveryRange, range_id)
            path = rng.collector_id if rng is not None else None
            printers = list(session.scalars(select(Printer).where(Printer.customer_id == customer_id)))
            by_host = {p.host.lower(): p for p in printers}
            by_serial = {p.serial.lower(): p for p in printers if p.serial}
            by_mac = {p.mac.lower(): p for p in printers if p.mac}
            existing = {
                f.host: f
                for f in session.scalars(
                    select(DiscoveryFinding).where(DiscoveryFinding.customer_id == customer_id)
                )
            }
            for data in found:
                finding = existing.get(data["host"])
                if finding is None:
                    finding = DiscoveryFinding(customer_id=customer_id, host=data["host"], first_seen=now)
                    session.add(finding)
                for key, value in data.items():
                    if key != "host" and value is not None:
                        setattr(finding, key, value)
                finding.range_id = range_id
                finding.last_seen = now
                match = (
                    by_host.get(data["host"].lower())
                    or (by_serial.get(data["serial"].lower()) if data.get("serial") else None)
                    or (by_mac.get(data["mac"].lower()) if data.get("mac") else None)
                )
                if match is not None and match.host.lower() != data["host"].lower():
                    if self._move(session, match, data, path, by_host, moved):
                        by_host.pop(match.host.lower(), None)
                if match is not None:
                    finding.status, finding.printer_id = "known", match.id
                    known += 1
                elif finding.status != "ignored":
                    if finding.status in ("known", "adopted"):  # Drucker wurde inzwischen entfernt
                        finding.printer_id = None
                    finding.status = "new"
                    new += 1
        stats: dict[str, Any] = {"new": new, "known": known}
        if moved:
            stats["moved"] = len(moved)
            stats["moved_ids"] = moved  # nur für den Aufrufer (sofort neu abfragen), nicht speichern
        return stats

    def _move(
        self, session, printer: Printer, data: dict[str, Any], path: int | None, by_host: dict, moved: list
    ) -> bool:
        """Neue Adresse übernehmen – nur wenn sicher: gleicher Abfrageweg, alte Adresse antwortet
        nicht mehr, neue Adresse ist frei (sonst könnte es ein zweiter Netzanschluss sein)."""
        old, new_host = printer.host, data["host"]
        if printer.collector_id != path or new_host.lower() in by_host:
            return False
        if printer.reachable and printer.consecutive_failures == 0:
            return False  # alte Adresse antwortet noch (z. B. WLAN + LAN) – nichts ändern
        printer.host = new_host
        by_host[new_host.lower()] = printer
        moved.append(printer.id)
        how = "Seriennummer" if data.get("serial") and data["serial"] == printer.serial else "MAC-Adresse"
        log.info("Drucker %s: neue Adresse %s (vorher %s, erkannt an %s)", printer.id, new_host, old, how)
        from paperhawk.notifications.engine import Condition, create_event

        create_event(
            session,
            printer,
            Condition(
                "offline",
                "Drucker unter neuer Adresse wiedergefunden",
                f"Adresse geändert von {old} auf {new_host} (erkannt an der {how}).",
            ),
        )
        if printer.collector_id is not None:
            from paperhawk.collector.server import request_poll

            request_poll(session, printer)  # Sammler fragt sofort unter der neuen Adresse ab
        return True

    def ranges_for_lost(self, printer_id: int) -> list[int]:
        """Netzbereiche, in denen ein nicht mehr erreichbarer Drucker neu gesucht werden kann."""
        with self.state.db.transaction() as session:
            printer = session.get(Printer, printer_id)
            if printer is None or not (printer.serial or printer.mac):
                return []
            out = []
            for rng in session.scalars(
                select(DiscoveryRange).where(
                    DiscoveryRange.customer_id == printer.customer_id, DiscoveryRange.enabled.is_(True)
                )
            ):
                if rng.collector_id != printer.collector_id:
                    continue
                try:
                    if printer.host not in targets(rng.network, rng.exclude):
                        continue
                except RangeError:
                    continue
                last = _aware(rng.last_run_at)
                if last is not None and utcnow() - last < timedelta(hours=1):
                    continue  # höchstens stündlich neu suchen
                if rng.collector_id is not None:
                    from paperhawk.collector.server import request_scan

                    request_scan(session, rng)
                else:
                    out.append(rng.id)
            return out

    def search_lost(self, printer_id: int) -> None:
        """Thread-sicher aus dem Poller: Suche in den passenden Bereichen anstoßen."""
        loop = self._loop
        range_ids = self.ranges_for_lost(printer_id)
        if loop is not None and range_ids:
            for range_id in range_ids:
                loop.call_soon_threadsafe(self.trigger, range_id)

    def finish(self, range_id: int, progress: Progress | None, summary: dict[str, Any]) -> None:
        with self.state.db.transaction() as session:
            rng = session.get(DiscoveryRange, range_id)
            if rng is not None:
                rng.last_run_at = utcnow()
                rng.last_result = summary

    # ------------------------------------------------------------ Zeitplan
    def due_ranges(self) -> list[int]:
        now = utcnow()
        with self.state.db.session() as session:
            out = []
            ranges = select(DiscoveryRange).where(
                DiscoveryRange.enabled.is_(True), DiscoveryRange.collector_id.is_(None)
            )
            for rng in session.scalars(ranges):
                if rng.interval_hours <= 0:
                    continue
                last = _aware(rng.last_run_at)
                if last is None or now - last >= timedelta(hours=rng.interval_hours):
                    out.append(rng.id)
            return out

    async def _schedule(self) -> None:
        await asyncio.sleep(60)  # nach dem Start erst die normale Abfrage laufen lassen
        while True:
            try:
                for range_id in await asyncio.to_thread(self.due_ranges):
                    if not self.is_running(range_id):
                        await self.run(range_id)  # nacheinander – schont Netz und Drucker
            except Exception:  # pragma: no cover
                log.exception("Zeitplan der Druckersuche fehlgeschlagen")
            await asyncio.sleep(SCHEDULE_CHECK_SECONDS)

    def start(self) -> None:
        if self._loop_task is None:
            self._loop_task = asyncio.create_task(self._schedule(), name="paperhawk-discovery")

    async def stop(self) -> None:
        for task in [self._loop_task, *self._tasks]:
            if task is not None:
                task.cancel()
        for task in [self._loop_task, *self._tasks]:
            if task is not None:
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        self._loop_task = None
