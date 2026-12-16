"""Hintergrund-Versand der Benachrichtigungen.

Offene Zustellungen werden je Adresse zu **einer** Mail gebündelt. Bei Fehlern wird mit
wachsendem Abstand erneut versucht (2, 4, 8 … Minuten, höchstens 6 Versuche).
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from paperhawk.db.models import Customer, NotificationDelivery, NotificationEvent, utcnow
from paperhawk.notifications.mailer import (
    MailConfig,
    MailItem,
    build_message,
    describe_error,
    load_mail,
    password_of,
    send_messages,
)

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 6
KEEP_DAYS = 180
INTERVAL_SECONDS = 60

Sender = Callable[[MailConfig, str, list[EmailMessage]], None]


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _local(value: datetime) -> str:
    try:
        from zoneinfo import ZoneInfo

        value = _aware(value).astimezone(ZoneInfo("Europe/Berlin"))
        return value.strftime("%d.%m.%Y, %H:%M Uhr")
    except Exception:  # pragma: no cover - ohne Zeitzonendaten
        return _aware(value).strftime("%d.%m.%Y, %H:%M UTC")


class Notifier:
    def __init__(self, state, sender: Sender | None = None) -> None:
        self.state = state  # app.state: db, secrets
        self.sender: Sender = sender or send_messages
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self.last_run_at: datetime | None = None
        self.last_error: str | None = None
        self._published_error: str | None = None

    # ------------------------------------------------------------ Versand
    def dispatch(self) -> int:
        """Versendet fällige Zustellungen. Rückgabe: Anzahl versendeter Mails."""
        now = utcnow()
        with self.state.db.transaction() as session:
            config = load_mail(session)
            pending = list(
                session.scalars(
                    select(NotificationDelivery)
                    .where(NotificationDelivery.status == "pending")
                    .order_by(NotificationDelivery.id)
                    .limit(500)
                )
            )
            pending = [d for d in pending if _aware(d.next_try_at) <= now]
            if not pending:
                self._cleanup(session, now)
                return 0
            if not config.ready:
                for d in pending:
                    d.status, d.error = "skipped", "E-Mail-Versand nicht eingerichtet"
                return 0
            password = password_of(config, self.state.secrets)
            by_address: dict[str, list[NotificationDelivery]] = defaultdict(list)
            for d in pending:
                by_address[d.email.lower()].append(d)
            customers = {c.id: c.name for c in session.scalars(select(Customer))}
            sent = 0
            for deliveries in by_address.values():
                items = [self._item(config, d.event, customers) for d in deliveries]
                message = build_message(config, deliveries[0].email, items)
                try:
                    self.sender(config, password, [message])
                except Exception as exc:  # Fehler je Adresse, die übrigen weiter versuchen
                    text = describe_error(exc)
                    log.warning("Benachrichtigung an %s fehlgeschlagen: %s", deliveries[0].email, text)
                    self.last_error = text
                    for d in deliveries:
                        d.attempts += 1
                        d.error = text
                        if d.attempts >= MAX_ATTEMPTS:
                            d.status = "failed"
                        else:
                            d.next_try_at = now + timedelta(minutes=2**d.attempts)
                    continue
                sent += 1
                for d in deliveries:
                    d.status, d.sent_at, d.error = "sent", now, ""
            if sent:
                self.last_error = None
            self._cleanup(session, now)
        self.last_run_at = now
        if self.last_error != self._published_error:  # für alle Server-Prozesse sichtbar
            from paperhawk.web.cluster import set_status

            set_status(self.state.db.engine, "notifier", {"last_error": self.last_error})
            self._published_error = self.last_error
        return sent

    def _item(self, config: MailConfig, event: NotificationEvent, customers: dict[int, str]) -> MailItem:
        base = config.base_url.rstrip("/")
        return MailItem(
            title=event.title,
            detail=event.detail,
            printer=event.printer_label,
            customer=customers.get(event.customer_id or 0, ""),
            kind=event.kind,
            link=f"{base}/drucker/{event.printer_id}" if base and event.printer_id else None,
            when=_local(event.created_at),
        )

    def _cleanup(self, session: Session, now: datetime) -> None:
        # Vergleich in UTC ohne Zeitzonenangabe
        cutoff = (now - timedelta(days=KEEP_DAYS)).replace(tzinfo=None)
        session.execute(
            delete(NotificationEvent)
            .where(NotificationEvent.created_at < cutoff)
            .execution_options(synchronize_session=False)
        )

    # ------------------------------------------------------------ Hintergrund
    def check_collectors(self) -> int:
        """Ausgefallene Sammler melden (einmalig je Ausfall)."""
        from paperhawk.buildinfo import RUNNING
        from paperhawk.collector.server import auto_update
        from paperhawk.notifications.engine import check_collectors

        with self.state.db.transaction() as session:
            auto_update(session, RUNNING["commit"])  # nachts, wenn eingeschaltet
            return check_collectors(session)

    async def _run(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.check_collectors)
                await asyncio.to_thread(self.dispatch)
            except Exception:  # pragma: no cover - Sicherheitsnetz
                log.exception("Versand der Benachrichtigungen fehlgeschlagen")
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=INTERVAL_SECONDS)
            except TimeoutError:
                pass

    def start(self) -> None:
        if self._task is None:
            self._loop = asyncio.get_running_loop()
            self._task = asyncio.create_task(self._run(), name="paperhawk-notifier")

    def wake(self) -> None:
        """Sofort versenden – auch aus Threads (Poller, Sicherheitsprüfung) aufrufbar."""
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._wake.set)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
