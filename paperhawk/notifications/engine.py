"""Ereignisse erkennen und Empfängern zuordnen.

Gemeldet wird nur ein **Zustandswechsel**: Jeder bestehende Zustand (z. B. „Cyan niedrig“)
steht als Schlüssel in notification_states. Neu auftauchende Schlüssel erzeugen ein Ereignis,
verschwundene werden gelöscht (bei „nicht erreichbar“ mit Meldung „wieder erreichbar“).
Beim allerersten Durchlauf je Drucker und Kategorie wird nur der Ist-Zustand übernommen –
so gibt es nach dem Einschalten oder für neue Drucker keine Mailflut.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from paperhawk.db.models import (
    NotificationDelivery,
    NotificationEvent,
    NotificationRecipient,
    NotificationState,
    Printer,
    SupplyPart,
)
from paperhawk.notifications.mailer import load_mail
from paperhawk.plugins.printer_mib import is_receptacle
from paperhawk.supplies import extract_part_number

OFFLINE_AFTER = 3  # so viele fehlgeschlagene Abfragen in Folge, bevor „nicht erreichbar“ gemeldet wird
BASELINE = "__baseline__:"


@dataclass
class Condition:
    kind: str
    title: str
    detail: str = ""


def printer_label(printer: Printer) -> str:
    from paperhawk.web.routes.printers import format_location

    name = printer.name or printer.sys_name or printer.model or printer.host
    place = format_location(printer)
    return f"{name} ({place})" if place else name


def _part_number(session: Session, printer: Printer, description: str | None) -> str | None:
    for customer_id in (printer.customer_id, None):
        part = session.scalar(
            select(SupplyPart).where(
                SupplyPart.customer_id.is_(None)
                if customer_id is None
                else SupplyPart.customer_id == customer_id,
                SupplyPart.model == (printer.model or ""),
                SupplyPart.supply == (description or ""),
            )
        )
        if part:
            return part.part_number
    return extract_part_number(description)


# ---------------------------------------------------------------- Bedingungen
def poll_conditions(
    session: Session, printer: Printer, result: dict[str, Any], reachable: bool
) -> tuple[dict[str, Condition], tuple[str, ...]]:
    """Aktuelle Zustände nach einer Abfrage. Rückgabe: Zustände, ausgewertete Schlüssel-Präfixe."""
    conditions: dict[str, Condition] = {}
    if not reachable:
        # Energiesparmodus („sleeping“) ist kein Ausfall – keine Meldung
        if (
            printer.state != "sleeping"
            and printer.last_success_at is not None
            and printer.consecutive_failures >= OFFLINE_AFTER
        ):
            denied = bool(result.get("access_denied"))
            conditions["offline"] = Condition(
                "offline",
                "Drucker antwortet nicht (Zugang verweigert)" if denied else "Drucker nicht erreichbar",
                f"Seit {printer.consecutive_failures} Abfragen keine Antwort von {printer.host}.",
            )
        return conditions, ("offline",)

    for supply in (result.get("tables") or {}).get("supplies") or []:
        state = supply.get("state")
        description = supply.get("description") or "Verbrauchsmaterial"
        if state not in ("low", "empty"):
            continue
        part = _part_number(session, printer, supply.get("description"))
        pct = supply.get("percent")
        detail = f"Bestellnummer {part}" if part else ""
        receptacle = is_receptacle(supply)  # Resttonerbehälter: „voll“ statt „leer“
        if state == "empty":
            conditions[f"supply_empty:{description}"] = Condition(
                "supply_empty", f"{description} {'voll' if receptacle else 'leer'}", detail
            )
        else:
            level = f" ({pct} %)" if isinstance(pct, int) and not receptacle else ""
            conditions[f"supply_low:{description}"] = Condition(
                "supply_low", f"{description} {'fast voll' if receptacle else 'niedrig'}{level}", detail
            )

    if printer.state == "error":
        errors = ((result.get("metrics") or {}).get("error_state") or {}).get("value")
        errors = [str(e) for e in errors] if isinstance(errors, list) else []
        title = "Störung: " + (", ".join(errors) if errors else "Drucker meldet einen Fehler")
        conditions["error:" + "|".join(sorted(errors))] = Condition("error", title)

    from paperhawk.web.routes.firmware import printer_firmware, target_map

    target, status = printer_firmware(printer, target_map(session))
    if status == "outdated" and target:
        conditions[f"firmware:{target}"] = Condition(
            "firmware",
            "Firmware-Update verfügbar",
            f"Installiert {printer.firmware or 'unbekannt'}, neueste Version {target}.",
        )
    return conditions, ("supply_low:", "supply_empty:", "error:", "firmware:", "offline")


def security_conditions(
    policy_id: int | None, results: list[tuple[dict, Any]]
) -> tuple[dict[str, Condition], tuple[str, ...]]:
    conditions = {}
    for rule, result in results:
        if result.status == "fail":
            title = rule.get("title") or rule.get("check", "Regel")
            conditions[f"security:{policy_id}:{rule.get('id')}"] = Condition(
                "security", f"Sicherheitsverstoß: {title}", result.detail
            )
    return conditions, ("security:",)


# ---------------------------------------------------------------- Abgleich
def apply(
    session: Session,
    printer: Printer,
    conditions: dict[str, Condition],
    prefixes: tuple[str, ...],
    category: str,
) -> list[NotificationEvent]:
    """Gleicht Zustände ab und legt für neue Zustände Ereignisse an."""
    states = {
        s.key: s
        for s in session.scalars(select(NotificationState).where(NotificationState.printer_id == printer.id))
    }
    marker = BASELINE + category
    if marker not in states:
        # erster Durchlauf: Ist-Zustand merken, nichts melden
        for key in [marker, *conditions]:
            if key not in states:
                session.add(NotificationState(printer_id=printer.id, key=key))
        return []

    events = []
    for key, condition in conditions.items():
        if key not in states:
            session.add(NotificationState(printer_id=printer.id, key=key))
            events.append(create_event(session, printer, condition))
    for key, state in states.items():
        if key.startswith(BASELINE) or key in conditions or not key.startswith(prefixes):
            continue
        session.delete(state)
        if key == "offline":
            events.append(
                create_event(session, printer, Condition("offline", "Drucker wieder erreichbar", ""))
            )
    return events


def recipients_for(session: Session, printer: Printer, kind: str) -> list[str]:
    rows = session.scalars(
        select(NotificationRecipient).where(
            NotificationRecipient.enabled.is_(True),
            or_(
                (NotificationRecipient.customer_id.is_(None)) & (NotificationRecipient.printer_id.is_(None)),
                (NotificationRecipient.customer_id == printer.customer_id)
                & (NotificationRecipient.printer_id.is_(None)),
                NotificationRecipient.printer_id == printer.id,
            ),
        )
    )
    seen: dict[str, str] = {}
    for row in rows:
        if kind in (row.events or []):
            seen.setdefault(row.email.lower(), row.email)
    return sorted(seen.values(), key=str.lower)


def create_event(session: Session, printer: Printer, condition: Condition) -> NotificationEvent:
    event = NotificationEvent(
        customer_id=printer.customer_id,
        printer_id=printer.id,
        kind=condition.kind,
        title=condition.title[:255],
        detail=condition.detail,
        printer_label=printer_label(printer)[:255],
    )
    session.add(event)
    ready = load_mail(session).ready
    for email in recipients_for(session, printer, condition.kind):
        event.deliveries.append(
            NotificationDelivery(
                email=email,
                status="pending" if ready else "skipped",
                error="" if ready else "E-Mail-Versand nicht eingerichtet",
            )
        )
    return event


def forget_printer(session: Session, printer_id: int) -> None:
    session.execute(delete(NotificationState).where(NotificationState.printer_id == printer_id))


# ---------------------------------------------------------------- Sammler
COLLECTOR_OFFLINE_MINUTES = 10  # mit Long Polling meldet sich ein Sammler etwa alle 25 s


def collector_recipients(session: Session, customer_id: int, kind: str) -> list[str]:
    """Empfänger für alle Kunden und für den Kunden des Sammlers (nicht die an einzelnen Druckern)."""
    rows = session.scalars(
        select(NotificationRecipient).where(
            NotificationRecipient.enabled.is_(True),
            NotificationRecipient.printer_id.is_(None),
            or_(
                NotificationRecipient.customer_id.is_(None),
                NotificationRecipient.customer_id == customer_id,
            ),
        )
    )
    seen: dict[str, str] = {}
    for row in rows:
        if kind in (row.events or []):
            seen.setdefault(row.email.lower(), row.email)
    return sorted(seen.values(), key=str.lower)


def collector_event(session: Session, collector, title: str, detail: str = "") -> NotificationEvent:
    event = NotificationEvent(
        customer_id=collector.customer_id,
        printer_id=None,
        kind="collector_offline",
        title=title[:255],
        detail=detail,
        printer_label=f"Sammler „{collector.name}“"[:255],
    )
    session.add(event)
    ready = load_mail(session).ready
    for email in collector_recipients(session, collector.customer_id, "collector_offline"):
        event.deliveries.append(
            NotificationDelivery(
                email=email,
                status="pending" if ready else "skipped",
                error="" if ready else "E-Mail-Versand nicht eingerichtet",
            )
        )
    return event


def check_collectors(session: Session) -> int:
    """Sammler, die sich länger nicht gemeldet haben, einmalig als „nicht erreichbar“ melden."""
    from paperhawk.db.models import Collector, utcnow

    cutoff = utcnow() - timedelta(minutes=COLLECTOR_OFFLINE_MINUTES)
    count = 0
    for c in session.scalars(
        select(Collector).where(Collector.status == "active", Collector.offline_notified.is_(False))
    ):
        last = c.last_seen_at
        if last is None:
            continue
        last = last if last.tzinfo else last.replace(tzinfo=cutoff.tzinfo)
        if last <= cutoff:
            when = last.astimezone().strftime("%d.%m.%Y %H:%M")
            collector_event(
                session,
                c,
                "Sammler nicht erreichbar",
                f"Seit {when} keine Verbindung (zuletzt von {c.last_ip or 'unbekannt'}). Drucker dieses "
                "Sammlers werden so lange nicht abgefragt – Strom, Netzwerk und Internet beim Kunden prüfen.",
            )
            c.offline_notified = True
            count += 1
    return count


def collector_back(session: Session, collector) -> None:
    """Aufruf bei jeder Anmeldung eines Sammlers: nach einer Ausfallmeldung „wieder erreichbar“."""
    if collector.offline_notified:
        collector.offline_notified = False
        collector_event(session, collector, "Sammler wieder erreichbar")
