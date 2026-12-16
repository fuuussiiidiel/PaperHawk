"""Sicherheitsprüfung: gültige Richtlinie je Drucker bestimmen, Regeln prüfen, Ergebnis speichern."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from paperhawk.collector.server import notify_after_commit
from paperhawk.db.models import (
    CredentialKind,
    FirmwareTarget,
    Printer,
    SecurityPolicy,
    SecurityResult,
    utcnow,
)
from paperhawk.firmware import firmware_status
from paperhawk.security.checks import REGISTRY, CheckContext, CheckResult, run_rules

log = logging.getLogger(__name__)


@dataclass
class EffectivePolicy:
    policy: SecurityPolicy | None
    source: str  # printer | site | customer | global | none


def effective_policy(
    session: Session, printer: Printer, policies: dict[int, SecurityPolicy] | None = None
) -> EffectivePolicy:
    """Richtlinie am Drucker › am Standort › beim Kunden › globale Richtlinie.

    `policies`: alle Richtlinien vorab geladen (Übersichten über viele Drucker) – dann ohne
    eigene Datenbankabfragen."""
    if policies is not None:
        for policy_id, source in (
            (printer.security_policy_id, "printer"),
            (printer.site.security_policy_id if printer.site else None, "site"),
            (printer.customer.security_policy_id if printer.customer else None, "customer"),
        ):
            if policy_id and policy_id in policies:
                return EffectivePolicy(policies[policy_id], source)
        default = next((p for p in policies.values() if p.is_default), None)
        return EffectivePolicy(default, "global" if default else "none")
    if printer.security_policy_id:
        policy = session.get(SecurityPolicy, printer.security_policy_id)
        if policy:
            return EffectivePolicy(policy, "printer")
    if printer.site is not None and printer.site.security_policy_id:
        policy = session.get(SecurityPolicy, printer.site.security_policy_id)
        if policy:
            return EffectivePolicy(policy, "site")
    if printer.customer is not None and printer.customer.security_policy_id:
        policy = session.get(SecurityPolicy, printer.customer.security_policy_id)
        if policy:
            return EffectivePolicy(policy, "customer")
    policy = session.scalar(select(SecurityPolicy).where(SecurityPolicy.is_default.is_(True)))
    return EffectivePolicy(policy, "global" if policy else "none")


def normalize_rules(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Regeln prüfen (Prüfart + Parameter) und mit stabiler id versehen. Wirft ValueError."""
    out = []
    for i, rule in enumerate(rules, start=1):
        check = REGISTRY.get(rule.get("check", ""))
        if check is None:
            raise ValueError(f"Regel {i}: unbekannte Prüfart „{rule.get('check')}“")
        try:
            params = check.params_model.model_validate(rule.get("params") or {})
        except ValidationError as exc:
            detail = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            raise ValueError(f"Regel {i} ({check.label}): {detail}") from exc
        severity = rule.get("severity", "medium")
        if severity not in ("high", "medium", "low"):
            raise ValueError(f"Regel {i}: Schweregrad muss high, medium oder low sein")
        out.append(
            {
                "id": rule.get("id") or uuid.uuid4().hex[:12],
                "check": check.id,
                "params": params.model_dump(),
                "severity": severity,
                "title": check.title(params),
            }
        )
    return out


def prepare(state: Any, session: Session, printer: Printer) -> tuple[CheckContext, list[dict], int | None]:
    """Prüfkontext (Adresse, Zeitlimit, Firmware-Stand, SNMP-Zugang) und Regeln eines Druckers."""
    from paperhawk.credentials import resolve

    eff = effective_policy(session, printer)
    target = session.scalar(select(FirmwareTarget).where(FirmwareTarget.model == (printer.model or "")))
    snmp = resolve(session, state.secrets, printer, CredentialKind.SNMP, state.registry, state.settings)
    runtime = state.runtime
    ctx = CheckContext(
        host=printer.host,
        timeout=float(getattr(runtime, "security_timeout", 3.0)),
        snmp_port=printer.snmp_port or runtime.snmp_port,
        firmware=printer.firmware,
        firmware_target=target.version if target else None,
        firmware_status=firmware_status(printer.firmware, target.version if target else None, target.compare)
        if target
        else "no_reference",
        snmp_summary=snmp.secret.summary() if snmp.secret else "",
    )
    rules = list(eff.policy.rules) if eff.policy else []
    return ctx, rules, eff.policy.id if eff.policy else None


NO_RULES_RECHECK = 300  # s – neue Richtlinien erreichen Sammler-Drucker spätestens nach 5 Minuten


class SecurityScanner:
    def __init__(self, state: Any) -> None:
        self.state = state  # app.state: db, registry, secrets, settings, runtime
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._stop = asyncio.Event()
        self.last_run_at: datetime | None = None
        self._lock = asyncio.Lock()
        # Haken für Benachrichtigungen: (Session, Drucker, Richtlinie, Ergebnisse) -> Ereignisse
        self.after_store = None
        self.after_commit = None
        self._no_rules: dict[int, float] = {}  # Drucker ohne Regeln: erst danach wieder prüfen

    # ------------------------------------------------------------ Kontext je Drucker
    def _prepare(self, printer_id: int) -> tuple[CheckContext, list[dict], int | None] | None:
        with self.state.db.session() as session:
            printer = session.get(Printer, printer_id)
            if printer is None or printer.collector_id is not None:
                return None  # über einen Sammler: prüft der Sammler vor Ort (siehe collector_job)
            return prepare(self.state, session, printer)

    async def scan_printer(self, printer_id: int) -> int:
        """Prüft einen Drucker gegen seine gültige Richtlinie. Rückgabe: Anzahl Regeln."""
        prepared = await asyncio.to_thread(self._prepare, printer_id)
        if prepared is None:
            return 0
        ctx, rules, policy_id = prepared
        results = await run_rules(ctx, rules)
        await asyncio.to_thread(self._store, printer_id, policy_id, results)
        return len(results)

    def _store(self, printer_id: int, policy_id: int | None, results: list[tuple[dict, CheckResult]]) -> None:
        now = utcnow()
        with self.state.db.transaction() as session:
            printer = session.get(Printer, printer_id)
            if printer is None:
                return
            session.execute(delete(SecurityResult).where(SecurityResult.printer_id == printer_id))
            for rule, result in results:
                session.add(
                    SecurityResult(
                        printer_id=printer_id,
                        policy_id=policy_id,
                        rule_id=rule.get("id", ""),
                        check=rule.get("check", ""),
                        status=result.status,
                        detail=result.detail,
                        checked_at=now,
                    )
                )
            printer.security_checked_at = now
            events = []
            if self.after_store is not None:
                try:
                    with session.begin_nested():
                        events = self.after_store(session, printer, policy_id, results) or []
                except Exception:  # Benachrichtigungen dürfen die Prüfung nie verhindern
                    log.exception("Benachrichtigungen für %s nicht auswertbar", printer.host)
        if events and self.after_commit is not None:
            self.after_commit()

    # ------------------------------------------------------------ über Sammler
    def request_via_collectors(self, printer_ids: list[int] | None = None) -> int:
        """Prüfung für Drucker hinter Sammlern anfordern (`None` = alle). Der Sammler holt den
        Auftrag sofort über die offene Anfrage (Long Polling) ab."""
        with self.state.db.transaction() as session:
            stmt = select(Printer).where(Printer.enabled.is_(True), Printer.collector_id.is_not(None))
            if printer_ids is not None:
                stmt = stmt.where(Printer.id.in_(printer_ids))
            count = 0
            for printer in session.scalars(stmt):
                collector = printer.collector
                if collector is None:
                    continue
                if printer.id not in (collector.security_requests or []):
                    collector.security_requests = [*(collector.security_requests or []), printer.id]
                notify_after_commit(session, collector.id)  # Sammler sofort wecken (Long Polling)
                count += 1
            return count

    def collector_jobs(self, session: Session, collector: Any, limit: int = 10) -> list[dict]:
        """Fällige Prüfungen für einen Sammler: angefordert oder älter als das Prüfintervall."""
        hours = int(getattr(self.state.runtime, "security_scan_hours", 24))
        requested = set(collector.security_requests or [])
        cutoff = utcnow() - timedelta(hours=hours)
        jobs = []
        printers = session.scalars(
            select(Printer).where(
                Printer.collector_id == collector.id,
                Printer.customer_id == collector.customer_id,
                Printer.enabled.is_(True),
            )
        )
        for printer in printers:
            checked = printer.security_checked_at
            checked = checked.replace(tzinfo=cutoff.tzinfo) if checked and not checked.tzinfo else checked
            due = printer.id in requested or (hours > 0 and (checked is None or checked <= cutoff))
            if not due:
                continue
            # Drucker ohne Richtlinie sind „immer fällig“ – nicht bei jedem Abruf neu auswerten
            if printer.id not in requested and self._no_rules.get(printer.id, 0) > time.monotonic():
                continue
            ctx, rules, policy_id = prepare(self.state, session, printer)
            if not rules:
                self._no_rules[printer.id] = time.monotonic() + NO_RULES_RECHECK
                continue
            jobs.append(
                {
                    "printer_id": printer.id,
                    "policy_id": policy_id,
                    "context": asdict(ctx),
                    "rules": rules,
                }
            )
            if len(jobs) >= limit:
                break  # Rest beim nächsten Abruf – der Sammler soll nicht minutenlang blockieren
        return jobs

    def store_from_collector(
        self, printer_id: int, collector_id: int, policy_id: int | None, outcome: dict[str, tuple[str, str]]
    ) -> bool:
        """Ergebnis eines Sammlers übernehmen. Regeln (Titel, Prüfart) kommen aus der aktuellen
        Richtlinie des Servers – vom Sammler werden nur Status und Text je Regel-id angenommen."""
        with self.state.db.session() as session:
            printer = session.get(Printer, printer_id)
            if printer is None:
                return False
            eff = effective_policy(session, printer)
            current = eff.policy.id if eff.policy else None
            rules = list(eff.policy.rules) if eff.policy else []
        if current != policy_id:
            return False  # Richtlinie inzwischen geändert – nächste Runde prüft neu
        results = [(rule, CheckResult(*outcome[rule["id"]])) for rule in rules if rule.get("id") in outcome]
        self._store(printer_id, policy_id, results)
        with self.state.db.transaction() as session:
            from paperhawk.db.models import Collector

            c = session.get(Collector, collector_id)
            if c is not None:
                c.security_requests = [i for i in (c.security_requests or []) if i != printer_id]
        return True

    async def scan_all(self) -> int:
        await asyncio.to_thread(self.request_via_collectors)
        async with self._lock:
            ids = await asyncio.to_thread(self._enabled_ids)
            semaphore = asyncio.Semaphore(5)  # Portprüfungen bewusst gedrosselt

            async def one(printer_id: int) -> None:
                async with semaphore:
                    await self.scan_printer(printer_id)

            await asyncio.gather(*(one(i) for i in ids))
            self.last_run_at = utcnow()
            from paperhawk.web.cluster import set_status

            await asyncio.to_thread(
                set_status, self.state.db.engine, "security", {"at": self.last_run_at.isoformat()}
            )
            return len(ids)

    def _enabled_ids(self) -> list[int]:
        with self.state.db.session() as session:
            # Drucker hinter einem Sammler fragt der Server nie selbst ab (evtl. überlappende Kundennetze)
            stmt = select(Printer.id).where(Printer.enabled.is_(True), Printer.collector_id.is_(None))
            return list(session.scalars(stmt))

    # ------------------------------------------------------------ Hintergrund
    async def _run(self) -> None:
        # nach dem Start erst die normale Abfrage laufen lassen (manuelles Auslösen geht sofort)
        manual = await self._wait(30)
        while not self._stop.is_set():
            hours = int(getattr(self.state.runtime, "security_scan_hours", 24))
            if hours > 0 or manual:
                try:
                    await self.scan_all()
                except Exception:  # pragma: no cover - Sicherheitsnetz
                    log.exception("Sicherheitsprüfung fehlgeschlagen")
            manual = await self._wait(max(hours, 1) * 3600)

    async def _wait(self, seconds: float) -> bool:
        """Wartet; True, wenn vorher manuell ausgelöst wurde."""
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except TimeoutError:
            return False
        self._wake.clear()
        return not self._stop.is_set()

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="paperhawk-security")

    def trigger(self) -> None:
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
