"""Serverseitige Hilfen für Sammler: Schlüssel, Kopplungscodes, Status, Anforderungen."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy import event
from sqlalchemy.orm import Session

from paperhawk.db.models import Collector, DiscoveryRange, Printer, utcnow

PAIRING_MINUTES = 60
ONLINE_SECONDS = 180  # Sammler holt minütlich seinen Auftrag
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # ohne 0/O, 1/I


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def normalize_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch in CODE_ALPHABET)


def new_pairing_code(collector: Collector) -> tuple[str, datetime]:
    """Erzeugt einen Einmal-Code (z. B. K7QF-2MXR-9PLD) – macht einen bisherigen Schlüssel ungültig."""
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))
    expires = utcnow() + timedelta(minutes=PAIRING_MINUTES)
    collector.pairing_hash = hash_secret(raw)
    collector.pairing_expires_at = expires
    collector.token_hash = None
    collector.status = "pending"
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}", expires


def new_token() -> str:
    return "phc_" + secrets.token_urlsafe(32)


def _aware(value: datetime | None) -> datetime | None:
    return value if value is None or value.tzinfo else value.replace(tzinfo=UTC)


def is_online(collector: Collector | None) -> bool:
    if collector is None or collector.status != "active" or collector.last_seen_at is None:
        return False
    return (utcnow() - _aware(collector.last_seen_at)).total_seconds() <= ONLINE_SECONDS


def pairing_valid(collector: Collector) -> bool:
    expires = _aware(collector.pairing_expires_at)
    return collector.status == "pending" and expires is not None and expires > utcnow()


def request_poll(session: Session, printer: Printer) -> bool:
    """„Jetzt abfragen“ für einen Drucker hinter einem Sammler: beim nächsten Abruf erledigen."""
    collector = session.get(Collector, printer.collector_id) if printer.collector_id else None
    if collector is None or collector.status == "revoked":
        return False
    if printer.id not in (collector.poll_requests or []):
        collector.poll_requests = [*(collector.poll_requests or []), printer.id][-500:]
    notify_after_commit(session, collector.id)
    return True


def request_scan(session: Session, rng: DiscoveryRange) -> bool:
    collector = session.get(Collector, rng.collector_id) if rng.collector_id else None
    if collector is None or collector.status == "revoked":
        return False
    if rng.id not in (collector.scan_requests or []):
        collector.scan_requests = [*(collector.scan_requests or []), rng.id]
    notify_after_commit(session, collector.id)
    return True


# ---------------------------------------------------------------- globale Konfiguration
SETTINGS_KEY = "collectors"


def _settings(session) -> dict:
    from paperhawk.db.models import AppSetting

    row = session.get(AppSetting, SETTINGS_KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def _save(session, values: dict, user: str) -> None:
    from paperhawk.db.models import AppSetting, utcnow

    row = session.get(AppSetting, SETTINGS_KEY)
    if row is None:
        row = AppSetting(key=SETTINGS_KEY, value={})
        session.add(row)
    row.value, row.updated_by, row.updated_at = {**_settings(session), **values}, user, utcnow()


def load_server_url(session) -> str | None:
    """In PaperHawk festgelegte Adresse, unter der Sammler den Server erreichen (oder None)."""
    return _settings(session).get("server_url") or None


def save_server_url(session, url: str | None, user: str) -> None:
    _save(session, {"server_url": url}, user)


def load_require_mtls(session) -> bool:
    """Sammler nur mit Client-Zertifikat annehmen (auch nicht über einen Reverse-Proxy ohne mTLS)."""
    return bool(_settings(session).get("require_mtls"))


def save_require_mtls(session, value: bool, user: str) -> None:
    _save(session, {"require_mtls": bool(value)}, user)


def normalize_server_url(url: str) -> str:
    """https://name[:port] ohne Pfad. Wirft ValueError bei ungültigen Angaben."""
    from urllib.parse import urlsplit

    url = url.strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise ValueError("Die Adresse muss mit https:// beginnen.")
    if not parts.hostname or parts.path or parts.query or parts.fragment or parts.username:
        raise ValueError("Bitte nur https://name oder https://name:port angeben.")
    try:
        parts.port  # noqa: B018  (prüft den Port)
    except ValueError as exc:
        raise ValueError("Ungültiger Port.") from exc
    return url


# ---------------------------------------------------------------- Long Polling
class CollectorSignals:
    """Weckt wartende Auftragsabrufe von Sammlern, sobald etwas für sie anliegt.

    Je Sammler wartet höchstens eine Anfrage (eine neue beendet die alte), insgesamt höchstens
    `max_waiters` – damit offene Verbindungen den Server nicht belasten können."""

    def __init__(self, max_waiters: int = 1000) -> None:
        self.max_waiters = max_waiters
        self._waiters: dict[int, tuple[asyncio.AbstractEventLoop, asyncio.Event]] = {}
        self._pending: set[int] = set()
        self._lock = threading.Lock()
        self.bus = None  # mehrere Server-Prozesse: Nachricht an alle (paperhawk.web.cluster.Bus)

    def notify(self, collector_id: int) -> None:
        """Thread-sicher: weckt die wartende Anfrage – in welchem Server-Prozess sie auch wartet."""
        if self.bus is not None:
            self.bus.publish("collector", collector_id)  # kommt auch bei diesem Prozess an
            return
        self.wake_local(collector_id)

    def wake_local(self, collector_id: int) -> None:
        """Weckt die wartende Anfrage in diesem Prozess oder merkt sich den Auftrag für die nächste."""
        with self._lock:
            self._pending.add(collector_id)
            waiter = self._waiters.get(collector_id)
        if waiter is not None:
            loop, event = waiter
            loop.call_soon_threadsafe(event.set)

    def clear(self, collector_id: int) -> None:
        with self._lock:
            self._pending.discard(collector_id)

    async def wait(self, collector_id: int, timeout: float) -> bool:
        """True, wenn vor Ablauf von `timeout` etwas anlag."""
        loop = asyncio.get_running_loop()
        event = asyncio.Event()
        with self._lock:
            if collector_id in self._pending:
                return True
            old = self._waiters.get(collector_id)
            if old is None and len(self._waiters) >= self.max_waiters:
                return False  # zu viele wartende Verbindungen – sofort antworten
            self._waiters[collector_id] = (loop, event)
        if old is not None:
            old[0].call_soon_threadsafe(old[1].set)  # ältere Anfrage desselben Sammlers beenden
        try:
            await asyncio.wait_for(event.wait(), timeout)
            return True
        except TimeoutError:
            return False
        finally:
            with self._lock:
                if self._waiters.get(collector_id, (None, None))[1] is event:
                    del self._waiters[collector_id]

    @property
    def waiting(self) -> int:
        return len(self._waiters)


signals = CollectorSignals()


def notify_after_commit(session: Session, collector_id: int) -> None:
    """Sammler wecken, sobald die Änderung gespeichert ist (vorher sähe er sie noch nicht)."""
    session.info.setdefault("collector_notify", set()).add(collector_id)


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    for collector_id in session.info.pop("collector_notify", set()):
        signals.notify(collector_id)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop("collector_notify", None)


# ---------------------------------------------------------------- Aktualisierung
AUTO_UPDATE_HOURS = (2, 3)  # automatische Aktualisierung nachts zwischen 2 und 4 Uhr (Ortszeit)
UPDATE_RETRY_HOURS = 12


def load_auto_update(session) -> bool:
    return bool(_settings(session).get("auto_update"))


def save_auto_update(session, value: bool, user: str) -> None:
    _save(session, {"auto_update": bool(value)}, user)


def is_outdated(collector: Collector, server_commit: str | None) -> bool | None:
    """Läuft der Sammler auf einem anderen Stand als der Server? None = nicht feststellbar."""
    if collector.commit and server_commit:
        return collector.commit != server_commit
    from paperhawk import __version__

    if collector.version:
        return collector.version != __version__
    return None


def request_update(session: Session, collector: Collector, target: str) -> bool:
    """Aktualisierung auf genau diesen Stand anfordern (nur mit Update-Dienst auf dem Gerät)."""
    if collector.status != "active" or not collector.updater or not target:
        return False
    collector.update_target = target
    collector.update_requested_at = utcnow()
    notify_after_commit(session, collector.id)
    return True


def apply_update_report(collector: Collector, commit: str | None, updater: bool, result: dict | None) -> None:
    """Meldung des Sammlers übernehmen: Stand, Update-Dienst, Ergebnis der letzten Aktualisierung."""
    if commit:
        collector.commit = commit
    collector.updater = updater
    if result:
        collector.update_result = result
    target = collector.update_target
    if target and (
        collector.commit == target or (result and result.get("target") == target and not result.get("ok"))
    ):
        collector.update_target = None  # erledigt bzw. fehlgeschlagen (Ergebnis steht in update_result)


def auto_update(session: Session, server_commit: str | None, now=None) -> int:
    """Nachts veraltete Sammler mit Update-Dienst selbst aktualisieren (wenn eingeschaltet)."""
    if not server_commit or not load_auto_update(session):
        return 0
    from sqlalchemy import select

    now = now or datetime.now().astimezone()
    if now.hour not in AUTO_UPDATE_HOURS:
        return 0
    count = 0
    for c in session.scalars(
        select(Collector).where(Collector.status == "active", Collector.updater.is_(True))
    ):
        last = _aware(c.update_requested_at)
        if is_outdated(c, server_commit) and (
            last is None or utcnow() - last > timedelta(hours=UPDATE_RETRY_HOURS)
        ):
            count += request_update(session, c, server_commit)
    return count
