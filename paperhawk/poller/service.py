"""Zyklische Abfrage aller Drucker."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paperhawk.config import PollerConfig
from paperhawk.db import Database
from paperhawk.db.models import Printer, PrinterSnapshot, utcnow
from paperhawk.poller import wake
from paperhawk.profiles import ProbeResult, ProfileRegistry
from paperhawk.profiles.engine import probe
from paperhawk.snmp import SnmpCredentials, SnmpSource

log = logging.getLogger(__name__)

LOST_AFTER = 3  # so viele Abfragen ohne Antwort, dann unter neuer Adresse suchen (wie Ausfallmeldung)

# (Host, Zugangsdaten oder None = Standard, port=… optional) -> SNMP-Quelle
SourceFactory = Callable[..., SnmpSource]
# (Session, Drucker) -> (Zugang laut Regeln, weitere Zugänge zum Durchprobieren)
CredentialResolver = Callable[[Session, Printer], tuple[SnmpCredentials | None, list[SnmpCredentials]]]


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _text(value: Any, limit: int) -> str | None:
    if value is None or value == "":
        return None
    return str(value)[:limit]


def summarize(result: ProbeResult) -> dict[str, Any]:
    """Die Werte, die direkt in der Drucker-Tabelle landen (für Listen und Filter)."""
    if result.access_denied:
        state = "no_access"
    elif not result.reachable:
        # antwortet im Netz, aber (noch) nicht per SNMP: schläft – kein Ausfall
        state = "sleeping" if result.host_alive else "offline"
    elif result.profile_id is None:
        state = "unknown"
    else:
        state = result.value("overall_state", "unknown")
    page_count = result.value("page_count")
    # Ohne Kennung (sysObjectID/sysDescr) ist die Profilwahl nur der Rückfall -> nicht übernehmen
    identified = bool(result.sys_object_id or result.sys_descr)
    return {
        "reachable": result.reachable,
        "state": state,
        "profile_id": result.profile_id if identified else None,
        "model": _text(result.value("model") or result.value("printer_name"), 255),
        "serial": _text(result.value("serial"), 128),
        "mac": _text(result.value("mac"), 32),
        "firmware": _text(result.value("firmware") or result.value("software_version"), 128),
        "sys_name": _text(result.value("hostname"), 255),
        "sys_location": _text(result.value("sys_location"), 255),
        "page_count": page_count if isinstance(page_count, int) else None,
        "page_count_mono": _int(result.value("page_count_mono")),
        "page_count_color": _int(result.value("page_count_color")),
    }


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def supplies_snapshot(result: ProbeResult) -> list[dict[str, Any]]:
    return [
        {"description": row.get("description"), "color": row.get("color"), "percent": row.get("percent")}
        for row in result.tables.get("supplies", [])
    ]


class Poller:
    def __init__(
        self,
        db: Database,
        registry: Callable[[], ProfileRegistry],
        source_factory: SourceFactory,
        config: PollerConfig,
        credentials: CredentialResolver | None = None,
    ) -> None:
        self.db = db
        self.registry = registry
        self.source_factory = source_factory
        self.config = config
        self.credentials = credentials
        self.probe_options: dict = {}  # Laufzeit-Einstellungen für die Auswertung
        # Haken für Benachrichtigungen: (Session, Drucker, Ergebnis, erreichbar) -> Ereignisse
        self.after_store: Callable[[Session, Printer, dict, bool], list] | None = None
        self.after_commit: Callable[[], None] | None = None  # z. B. Versand anstoßen
        # Drucker gilt als verloren (3× keine Antwort): z. B. per Netzsuche unter neuer Adresse suchen
        self.on_lost: Callable[[int], None] | None = None
        self._locks: dict[int, asyncio.Lock] = {}
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._wake = asyncio.Event()
        self._manual = False
        self.wake_delay = wake.WAKE_DELAY
        self.knocker = wake.knock
        self.last_cycle_at: datetime | None = None
        self.last_cycle_seconds: float | None = None
        self.last_thinned_at: datetime | None = None  # Verlauf ausdünnen: höchstens alle 6 Stunden

    # ------------------------------------------------------------ einzelner Drucker
    async def poll_printer(self, printer_id: int, force_snapshot: bool = False) -> ProbeResult | None:
        """Fragt einen Drucker ab. `force_snapshot`: Verlaufseintrag auf jeden Fall speichern
        (manuelle Abfrage), sonst höchstens alle `history_minutes` bzw. bei Zustandswechsel."""
        lock = self._locks.setdefault(printer_id, asyncio.Lock())
        async with lock:
            info = await asyncio.to_thread(self._load, printer_id)
            if info is None:
                return None
            host, override, primary, fallbacks, port, options = info
            result = await self._probe(host, override, primary, port, options)
            if not result.reachable:
                # Neuer Drucker antwortet nicht: andere hinterlegte SNMP-Zugänge durchprobieren
                for candidate in fallbacks:
                    if candidate == primary:
                        continue
                    attempt = await self._probe(host, override, candidate, port, options)
                    if attempt.reachable:
                        attempt.errors.append(
                            f"Antwort erst mit einem anderen SNMP-Zugang ({_describe(candidate)}) – "
                            "Zugangsdaten-Regel für Standort/Modell prüfen."
                        )
                        result = attempt
                        break
            if self.config.wake_printers:
                result = await wake.wake_and_retry(
                    host,
                    result,
                    lambda: self._probe(host, override, primary, port, options),
                    self.wake_delay,
                    self.knocker,
                )
            await asyncio.to_thread(self._store, printer_id, result, force_snapshot)
            return result

    async def _probe(
        self,
        host: str,
        override: str | None,
        credentials: SnmpCredentials | None,
        port: int | None = None,
        options: dict | None = None,
    ) -> ProbeResult:
        # Port nur übergeben, wenn am Drucker eigener Port gesetzt ist (sonst Standard aus den Einstellungen)
        source = (
            self.source_factory(host, credentials, port=port)
            if port
            else self.source_factory(host, credentials)
        )
        try:
            return await probe(
                source, self.registry(), host, profile_id=override, options=options or self.probe_options
            )
        except Exception as exc:  # unerwartete Fehler dürfen den Poller nicht stoppen
            log.exception("Abfrage von %s fehlgeschlagen", host)
            return ProbeResult(host=host, reachable=False, errors=[f"Interner Fehler: {exc}"])
        finally:
            try:
                await source.close()
            except Exception:  # pragma: no cover
                pass

    def _load(self, printer_id: int):
        with self.db.session() as session:
            printer = session.get(Printer, printer_id)
            if printer is None:
                return None
            primary, fallbacks = None, []
            if self.credentials is not None:
                try:
                    primary, fallbacks = self.credentials(session, printer)
                except Exception:
                    log.exception("Zugangsdaten für %s nicht lesbar", printer.host)
            if printer.collector_id is not None:
                return None  # wird über den Sammler abgefragt
            if printer.last_success_at is not None or printer.snmp_override:
                fallbacks = []  # nur bei Druckern, die noch nie geantwortet haben
            return (
                printer.host,
                printer.profile_override,
                primary,
                fallbacks,
                printer.snmp_port,
                {**self.probe_options, "low_supply_percent": self._threshold(printer)},
            )

    def _threshold(self, printer: Printer) -> int:
        """Warnschwelle: am Drucker › beim Kunden › global (Einstellungen)."""
        if printer.low_supply_percent:
            return printer.low_supply_percent
        if printer.customer is not None and printer.customer.low_supply_percent:
            return printer.customer.low_supply_percent
        return int(self.probe_options.get("low_supply_percent", 15))

    def _store(self, printer_id: int, result: ProbeResult, force_snapshot: bool = False) -> None:
        now = utcnow()
        events: list = []
        lost = False
        with self.db.transaction() as session:
            printer = session.get(Printer, printer_id)
            if printer is None:  # in der Zwischenzeit gelöscht
                return
            summary = summarize(result)
            if summary["state"] == "sleeping" and not result.reachable and printer.last_success_at is None:
                # hat noch nie per SNMP geantwortet: kein Schlaf, sondern ein Einrichtungsproblem
                summary["state"] = "offline"
                result.errors.append(wake.NEVER_SNMP_HINT)
            state_changed = printer.state != summary["state"]
            printer.last_poll_at = now
            printer.reachable = summary["reachable"]
            printer.state = summary["state"]
            new_result = result.model_dump(mode="json")
            if not result.reachable and printer.last_result and printer.last_result.get("profile_id"):
                # letzte gute Werte (Füllstände, alle Werte) behalten, nur Status und Meldungen aktualisieren
                kept = dict(printer.last_result)
                for key in ("reachable", "access_denied", "errors", "duration_ms"):
                    kept[key] = new_result.get(key)
                new_result = kept
            previous_days = (printer.last_result or {}).get("supply_days")
            if previous_days is not None and "supply_days" not in new_result:
                new_result["supply_days"] = previous_days  # bis zur nächsten Berechnung behalten
            printer.last_result = new_result
            if result.reachable:
                from paperhawk.web.routes.supplies import clear_fulfilled_orders

                clear_fulfilled_orders(session, printer, new_result)
            if result.reachable:
                printer.last_success_at = now
                printer.consecutive_failures = 0
                # Stammdaten nur mit echten Werten überschreiben – ein gescheiterter Abfrageteil
                # darf z. B. das erkannte Profil (und damit den Hersteller) nicht löschen
                for key in ("profile_id", "model", "serial", "mac", "firmware", "sys_name", "sys_location"):
                    if summary[key] is not None:
                        setattr(printer, key, summary[key])
                if summary["page_count"] is not None:
                    printer.page_count = summary["page_count"]
            elif summary["state"] != "sleeping":
                printer.consecutive_failures += 1  # schlafende Drucker sind nicht ausgefallen
                lost = printer.consecutive_failures == LOST_AFTER and printer.last_success_at is not None

            last = session.scalar(
                select(PrinterSnapshot.taken_at)
                .where(PrinterSnapshot.printer_id == printer_id)
                .order_by(PrinterSnapshot.taken_at.desc())
                .limit(1)
            )
            due = last is None or now - _aware(last) >= timedelta(minutes=self.config.history_minutes)
            if (due or force_snapshot) and result.reachable:
                # Restlaufzeit je Verbrauchsmaterial: mit dem Verlaufseintrag (höchstens stündlich)
                # berechnen, nicht bei jedem Anzeigen (Lasttest: 2.000 Drucker)
                from paperhawk.web.routes.supplies import supply_days

                days = supply_days(session, printer_id, (new_result.get("tables") or {}).get("supplies"))
                printer.last_result = {
                    **new_result,
                    "supply_days": days,
                }  # neues Objekt: als geändert erkannt
            if due or state_changed or force_snapshot:
                session.add(
                    PrinterSnapshot(
                        printer_id=printer_id,
                        taken_at=now,
                        state=summary["state"],
                        page_count=summary["page_count"] if result.reachable else None,
                        page_count_mono=summary["page_count_mono"] if result.reachable else None,
                        page_count_color=summary["page_count_color"] if result.reachable else None,
                        supplies=supplies_snapshot(result) if result.reachable else None,
                    )
                )
            if self.after_store is not None:
                try:
                    with session.begin_nested():
                        events = self.after_store(session, printer, new_result, result.reachable) or []
                except Exception:  # Benachrichtigungen dürfen die Abfrage nie verhindern
                    log.exception("Benachrichtigungen für %s nicht auswertbar", printer.host)
        if events and self.after_commit is not None:
            self.after_commit()
        if lost and self.on_lost is not None:
            try:
                self.on_lost(printer_id)
            except Exception:  # darf die Abfrage nie stören
                log.exception("Suche nach verlorenem Drucker %s fehlgeschlagen", printer_id)

    # ------------------------------------------------------------ alle Drucker
    async def poll_all(self, force_snapshot: bool = False) -> int:
        ids = await asyncio.to_thread(self._enabled_ids)
        semaphore = asyncio.Semaphore(self.config.concurrency)

        async def one(printer_id: int) -> None:
            async with semaphore:
                try:
                    await self.poll_printer(printer_id, force_snapshot)
                except Exception:  # ein Drucker darf den Zyklus der anderen nicht abbrechen
                    log.exception("Abfrage von Drucker %s fehlgeschlagen", printer_id)

        started = asyncio.get_running_loop().time()
        await asyncio.gather(*(one(i) for i in ids))
        self.last_cycle_at = utcnow()
        self.last_cycle_seconds = round(asyncio.get_running_loop().time() - started, 2)
        await asyncio.to_thread(self._publish_cycle)
        if ids:
            log.info("%d Drucker abgefragt in %.1f s", len(ids), self.last_cycle_seconds)
        return len(ids)

    def _publish_cycle(self) -> None:
        """Letzten Zyklus für alle Server-Prozesse sichtbar machen (Systeminformationen)."""
        from paperhawk.web.cluster import set_status

        try:
            value = {"at": self.last_cycle_at.isoformat(), "seconds": self.last_cycle_seconds}
            set_status(self.db.engine, "poller", value)
        except Exception:  # pragma: no cover - nur Anzeige
            log.exception("Status des Abfragezyklus nicht gespeichert")

    async def thin_if_due(self) -> None:
        """Alte Verlaufseinträge ausdünnen (im Hintergrund, in kleinen Transaktionen)."""
        now = utcnow()
        if self.last_thinned_at and now - self.last_thinned_at < timedelta(hours=6):
            return
        self.last_thinned_at = now
        from paperhawk.history import thin_history

        try:
            await asyncio.to_thread(thin_history, self.db, self.config.history_detail_days)
        except Exception:  # darf die Abfrage nie stören
            log.exception("Verlauf ausdünnen fehlgeschlagen")

    def _enabled_ids(self) -> list[int]:
        with self.db.session() as session:
            # Drucker hinter einem Sammler fragt der Server nie selbst ab (evtl. überlappende Kundennetze)
            stmt = select(Printer.id).where(
                Printer.enabled.is_(True),
                Printer.collector_id.is_(None),
            )
            return list(session.scalars(stmt))

    # ------------------------------------------------------------ Hintergrundbetrieb
    async def _run(self) -> None:
        while not self._stop.is_set():
            manual, self._manual = self._manual, False
            try:
                await self.poll_all(force_snapshot=manual)
            except Exception:  # pragma: no cover - Sicherheitsnetz
                log.exception("Abfragezyklus fehlgeschlagen")
            await self.thin_if_due()
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self.config.interval_seconds)
            except TimeoutError:
                pass

    def start(self) -> None:
        if self._task is None:
            self._stop.clear()
            self._task = asyncio.create_task(self._run(), name="paperhawk-poller")

    def reconfigure(self, config: PollerConfig, probe_options: dict) -> None:
        """Neue Einstellungen übernehmen; das neue Intervall gilt ab sofort."""
        interval_changed = config.interval_seconds != self.config.interval_seconds
        self.config = config
        self.probe_options = probe_options
        if interval_changed:
            self._wake.set()

    def trigger(self) -> None:
        """Startet den nächsten Zyklus sofort (manuell ausgelöst -> Verlauf wird gespeichert)."""
        self._manual = True
        self._wake.set()

    async def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None


def _describe(credentials: SnmpCredentials) -> str:
    version = getattr(credentials, "version", "?")
    return f"SNMPv{version}" + (f", Benutzer {credentials.user}" if version == "3" else "")
