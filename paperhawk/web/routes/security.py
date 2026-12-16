"""Sicherheitsrichtlinien: verwalten, zuordnen (Drucker › Standort › Kunde › global), auswerten, prüfen.

Gemeinsame Richtlinien (ohne Kunde) pflegt der Oberadmin; alle Kunden können sie verwenden.
Administratoren eines Kunden können zusätzlich eigene Richtlinien für ihren Kunden anlegen.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from paperhawk.db.models import Customer, Printer, SecurityPolicy, SecurityResult, Site, User, utcnow
from paperhawk.security.checks import describe_checks
from paperhawk.security.scanner import effective_policy, normalize_rules
from paperhawk.security.templates import BASIS
from paperhawk.web.access import Access, admin_access, get_access, require_superadmin
from paperhawk.web.routes.printers import format_location
from paperhawk.web.schemas import Utc
from paperhawk.web.security import DB, current_user

router = APIRouter(prefix="/api/security", tags=["Sicherheit"])

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


class RuleIn(BaseModel):
    id: str | None = None
    check: str
    params: dict = Field(default_factory=dict)
    severity: Literal["high", "medium", "low"] = "medium"


class PolicyIn(BaseModel):
    customer_id: int | None = None  # leer = gemeinsame Richtlinie (Oberadmin)
    name: str = Field(min_length=1, max_length=128)
    description: str = Field("", max_length=2000)
    rules: list[RuleIn] = Field(default_factory=list, max_length=100)


class PolicyOut(BaseModel):
    id: int
    customer_id: int | None
    customer_name: str | None
    editable: bool
    name: str
    description: str
    rules: list[dict]
    is_default: bool
    customers: int  # Kunden mit dieser Richtlinie
    sites: int
    printers: int  # direkt zugeordnet
    effective: int  # gilt tatsächlich für so viele Drucker
    updated_at: Utc
    updated_by: str


class AssignIn(BaseModel):
    target: Literal["customer", "site", "printer"]
    id: int
    policy_id: int | None


class RuleResult(BaseModel):
    rule_id: str
    title: str
    check: str
    severity: str
    status: str  # pass | fail | unknown | pending (noch nicht geprüft)
    detail: str


class PrinterSecurity(BaseModel):
    printer_id: int
    name: str
    host: str
    location: str
    customer_id: int
    customer_name: str
    site_id: int | None
    policy_id: int | None
    policy_name: str | None
    source: str  # printer | site | customer | global | none
    checked_at: Utc | None
    results: list[RuleResult]
    passed: int
    failed: int
    unknown: int
    via_collector: bool = False  # prüft der Sammler vor Ort
    requested: bool = False  # Prüfung beim Sammler angefordert, Ergebnis folgt


class RuleSummary(BaseModel):
    policy_id: int
    policy_name: str
    rule_id: str
    title: str
    check: str
    severity: str
    passed: int
    failed: int
    unknown: int
    failing: list[int]  # Drucker-ids


class Overview(BaseModel):
    printers: list[PrinterSecurity]
    rules: list[RuleSummary]
    compliant: int
    violating: int
    unchecked: int
    without_policy: int
    score: float | None  # erfüllte Prüfungen in Prozent
    last_run_at: Utc | None


# ---------------------------------------------------------------- Hilfen
def _policy_out(
    db: Session, policy: SecurityPolicy, effective_counts: dict[int, int], access: Access
) -> PolicyOut:
    customer = db.get(Customer, policy.customer_id) if policy.customer_id else None
    return PolicyOut(
        id=policy.id,
        customer_id=policy.customer_id,
        customer_name=customer.name if customer else None,
        editable=access.can_edit(policy.customer_id),
        name=policy.name,
        description=policy.description,
        rules=policy.rules or [],
        is_default=policy.is_default,
        customers=db.scalar(
            select(func.count())
            .select_from(Customer)
            .where(Customer.security_policy_id == policy.id, access.filter(Customer.id))
        )
        or 0,
        sites=db.scalar(
            select(func.count())
            .select_from(Site)
            .where(Site.security_policy_id == policy.id, access.filter(Site.customer_id))
        )
        or 0,
        printers=db.scalar(
            select(func.count())
            .select_from(Printer)
            .where(Printer.security_policy_id == policy.id, access.filter(Printer.customer_id))
        )
        or 0,
        effective=effective_counts.get(policy.id, 0),
        updated_at=policy.updated_at,
        updated_by=policy.updated_by,
    )


def _effective_counts(db: Session, access: Access) -> dict[int, int]:
    counts: dict[int, int] = {}
    for printer in db.scalars(select(Printer).where(access.filter(Printer.customer_id))):
        eff = effective_policy(db, printer)
        if eff.policy:
            counts[eff.policy.id] = counts.get(eff.policy.id, 0) + 1
    return counts


def _get_policy(db: Session, policy_id: int, access: Access) -> SecurityPolicy:
    policy = db.get(SecurityPolicy, policy_id)
    if policy is None or (policy.customer_id is not None and not access.sees(policy.customer_id)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Richtlinie nicht gefunden.")
    return policy


def _apply_body(db: Session, policy: SecurityPolicy, body: PolicyIn, user: User) -> None:
    same_scope = (
        SecurityPolicy.customer_id.is_(None)
        if policy.customer_id is None
        else SecurityPolicy.customer_id == policy.customer_id
    )
    other = db.scalar(
        select(SecurityPolicy).where(func.lower(SecurityPolicy.name) == body.name.strip().lower(), same_scope)
    )
    if other and other.id != policy.id:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Es gibt bereits eine Richtlinie „{other.name}“.")
    try:
        rules = normalize_rules([r.model_dump() for r in body.rules])
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    policy.name, policy.description, policy.rules = body.name.strip(), body.description, rules
    policy.updated_by, policy.updated_at = user.username, utcnow()


def printer_security(
    db: Session,
    printer: Printer,
    policies: dict[int, SecurityPolicy] | None = None,
    results_of: dict[int, list[SecurityResult]] | None = None,
) -> PrinterSecurity:
    """`policies`/`results_of`: vorab geladen (Übersicht) – sonst je Drucker abgefragt."""
    eff = effective_policy(db, printer, policies)
    rows = (
        results_of.get(printer.id, [])
        if results_of is not None
        else db.scalars(select(SecurityResult).where(SecurityResult.printer_id == printer.id))
    )
    stored = {r.rule_id: r for r in rows}
    results = []
    for rule in (eff.policy.rules if eff.policy else []) or []:
        result = stored.get(rule["id"])
        results.append(
            RuleResult(
                rule_id=rule["id"],
                title=rule.get("title") or rule["check"],
                check=rule["check"],
                severity=rule.get("severity", "medium"),
                status=result.status
                if result and result.policy_id == (eff.policy.id if eff.policy else None)
                else "pending",
                detail=result.detail if result else "noch nicht geprüft",
            )
        )
    results.sort(
        key=lambda r: (
            {"fail": 0, "unknown": 1, "pending": 2, "pass": 3}[r.status],
            SEVERITY_ORDER[r.severity],
        )
    )
    return PrinterSecurity(
        printer_id=printer.id,
        name=printer.name or printer.sys_name or printer.model or printer.host,
        host=printer.host,
        location=format_location(printer),
        customer_id=printer.customer_id,
        customer_name=printer.customer.name if printer.customer else "",
        site_id=printer.site_id,
        policy_id=eff.policy.id if eff.policy else None,
        policy_name=eff.policy.name if eff.policy else None,
        source=eff.source,
        checked_at=printer.security_checked_at,
        results=results,
        passed=sum(r.status == "pass" for r in results),
        failed=sum(r.status == "fail" for r in results),
        unknown=sum(r.status in ("unknown", "pending") for r in results),
        via_collector=printer.collector_id is not None,
        requested=bool(printer.collector and printer.id in (printer.collector.security_requests or [])),
    )


# ---------------------------------------------------------------- Richtlinien
@router.get("/checks")
def list_checks(_: User = Depends(current_user)) -> list[dict]:
    return describe_checks()


def _visible_policies(access: Access):
    return select(SecurityPolicy).where(
        SecurityPolicy.customer_id.is_(None) | access.filter(SecurityPolicy.customer_id)
    )


@router.get("/policies", response_model=list[PolicyOut])
def list_policies(access: Access = Depends(get_access), db: Session = DB):
    counts = _effective_counts(db, access)
    policies = db.scalars(_visible_policies(access).order_by(SecurityPolicy.name))
    return sorted(
        (_policy_out(db, p, counts, access) for p in policies),
        key=lambda p: (p.customer_name is not None, (p.customer_name or "").lower(), p.name.lower()),
    )


def _new_policy_customer(db: Session, access: Access, customer_id: int | None) -> int | None:
    if customer_id is not None and db.get(Customer, customer_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Kunde nicht gefunden.")
    access.require_edit(customer_id, "Kunde")
    return customer_id


@router.post("/policies", response_model=PolicyOut, status_code=status.HTTP_201_CREATED)
def create_policy(body: PolicyIn, access: Access = Depends(admin_access), db: Session = DB):
    policy = SecurityPolicy(name=body.name, customer_id=_new_policy_customer(db, access, body.customer_id))
    _apply_body(db, policy, body, access.user)
    db.add(policy)
    db.flush()
    return _policy_out(db, policy, {}, access)


@router.post("/policies/template", response_model=PolicyOut, status_code=status.HTTP_201_CREATED)
def create_from_template(
    customer_id: int | None = None, access: Access = Depends(admin_access), db: Session = DB
):
    owner = _new_policy_customer(db, access, customer_id)
    scope = SecurityPolicy.customer_id.is_(None) if owner is None else SecurityPolicy.customer_id == owner
    name, n = BASIS["name"], 2
    while db.scalar(select(SecurityPolicy).where(SecurityPolicy.name == name, scope)):
        name, n = f"{BASIS['name']} ({n})", n + 1
    policy = SecurityPolicy(name=name, customer_id=owner)
    _apply_body(
        db,
        policy,
        PolicyIn(name=name, description=BASIS["description"], rules=BASIS["rules"]),
        access.user,
    )
    db.add(policy)
    db.flush()
    return _policy_out(db, policy, {}, access)


@router.put("/policies/{policy_id}", response_model=PolicyOut)
def save_policy(policy_id: int, body: PolicyIn, access: Access = Depends(admin_access), db: Session = DB):
    policy = _get_policy(db, policy_id, access)
    access.require_edit(policy.customer_id, "Richtlinie")
    _apply_body(db, policy, body, access.user)
    db.flush()
    return _policy_out(db, policy, _effective_counts(db, access), access)


@router.delete("/policies/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_policy(policy_id: int, access: Access = Depends(admin_access), db: Session = DB) -> Response:
    policy = _get_policy(db, policy_id, access)
    access.require_edit(policy.customer_id, "Richtlinie")
    db.delete(policy)  # Zuordnungen an Kunden/Standorten/Druckern werden geleert
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/default", status_code=status.HTTP_204_NO_CONTENT)
def set_default(
    body: dict,
    _: User = Depends(require_superadmin),
    access: Access = Depends(get_access),
    db: Session = DB,
) -> Response:
    """Globale Richtlinie festlegen ({"policy_id": id} oder null) – nur gemeinsame Richtlinien."""
    policy_id = body.get("policy_id")
    if policy_id is not None:
        policy = _get_policy(db, int(policy_id), access)
        if policy.customer_id is not None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Global gelten kann nur eine gemeinsame Richtlinie (ohne Kunde).",
            )
    db.execute(update(SecurityPolicy).values(is_default=False))
    if policy_id is not None:
        db.execute(update(SecurityPolicy).where(SecurityPolicy.id == int(policy_id)).values(is_default=True))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/assign", status_code=status.HTTP_204_NO_CONTENT)
def assign(body: AssignIn, access: Access = Depends(admin_access), db: Session = DB) -> Response:
    """Richtlinie einem Kunden, Standort oder Drucker zuordnen (null = von der nächsten Stufe übernehmen)."""
    model = {"customer": Customer, "site": Site, "printer": Printer}[body.target]
    target = db.get(model, body.id)
    owner = None
    if target is not None:
        owner = target.id if body.target == "customer" else target.customer_id
    if target is None or not access.sees(owner):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kunde, Standort bzw. Drucker nicht gefunden.")
    access.require_edit(owner)
    if body.policy_id is not None:
        policy = _get_policy(db, body.policy_id, access)
        if policy.customer_id not in (None, owner):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Die Richtlinie gehört zu einem anderen Kunden."
            )
    target.security_policy_id = body.policy_id
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- Auswertung & Prüfung
def _last_scan(request: Request):
    """Letzte Prüfung aller Drucker – vom leitenden Server-Prozess gespeichert."""
    from datetime import datetime

    from paperhawk.web.cluster import get_status

    status = get_status(request.app.state.db.engine, "security")
    return datetime.fromisoformat(status["at"]) if status else request.app.state.security.last_run_at


@router.get("/overview", response_model=Overview)
def overview(request: Request, access: Access = Depends(get_access), db: Session = DB):
    # alles in wenigen Abfragen statt zwei je Drucker (bei 2.000 Druckern über 4.000)
    visible = list(
        db.scalars(
            select(Printer)
            .where(Printer.enabled.is_(True), access.filter(Printer.customer_id))
            .options(
                selectinload(Printer.site), selectinload(Printer.customer), selectinload(Printer.collector)
            )
        )
    )
    policies = {p.id: p for p in db.scalars(select(SecurityPolicy))}
    results_of: dict[int, list[SecurityResult]] = defaultdict(list)
    for r in db.scalars(select(SecurityResult).where(SecurityResult.printer_id.in_([p.id for p in visible]))):
        results_of[r.printer_id].append(r)
    printers = [printer_security(db, p, policies, results_of) for p in visible]
    printers.sort(key=lambda p: (-p.failed, p.policy_name is None, p.name.lower()))
    summaries: dict[tuple[int, str], RuleSummary] = {}
    for p in printers:
        for r in p.results:
            key = (p.policy_id or 0, r.rule_id)
            s = summaries.setdefault(
                key,
                RuleSummary(
                    policy_id=p.policy_id or 0,
                    policy_name=p.policy_name or "",
                    rule_id=r.rule_id,
                    title=r.title,
                    check=r.check,
                    severity=r.severity,
                    passed=0,
                    failed=0,
                    unknown=0,
                    failing=[],
                ),
            )
            if r.status == "pass":
                s.passed += 1
            elif r.status == "fail":
                s.failed += 1
                s.failing.append(p.printer_id)
            else:
                s.unknown += 1
    checked = [p for p in printers if p.policy_id is not None and p.checked_at is not None]
    total_pass = sum(p.passed for p in checked)
    total_decided = sum(p.passed + p.failed for p in checked)
    return Overview(
        printers=printers,
        rules=sorted(summaries.values(), key=lambda s: (-s.failed, SEVERITY_ORDER[s.severity], s.title)),
        compliant=sum(1 for p in checked if p.failed == 0),
        violating=sum(1 for p in checked if p.failed > 0),
        unchecked=sum(1 for p in printers if p.policy_id is not None and p.checked_at is None),
        without_policy=sum(1 for p in printers if p.policy_id is None),
        score=round(total_pass / total_decided * 100, 1) if total_decided else None,
        last_run_at=_last_scan(request),
    )


def _visible_printer(db: Session, printer_id: int, access: Access) -> Printer:
    printer = db.get(Printer, printer_id)
    if printer is None or not access.sees(printer.customer_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Drucker nicht gefunden.")
    return printer


@router.get("/printers/{printer_id}", response_model=PrinterSecurity)
def get_printer_security(printer_id: int, access: Access = Depends(get_access), db: Session = DB):
    return printer_security(db, _visible_printer(db, printer_id, access))


@router.post("/scan/{printer_id}", response_model=PrinterSecurity)
async def scan_printer(printer_id: int, request: Request, access: Access = Depends(get_access)):
    with request.app.state.db.session() as session:
        via_collector = _visible_printer(session, printer_id, access).collector_id is not None
    scanner = request.app.state.security
    if via_collector:
        await asyncio.to_thread(scanner.request_via_collectors, [printer_id])  # Sammler holt es ab
    else:
        await scanner.scan_printer(printer_id)
    with request.app.state.db.session() as session:
        return printer_security(session, _visible_printer(session, printer_id, access))


_background: set[asyncio.Task] = set()


@router.post("/scan", status_code=status.HTTP_202_ACCEPTED)
async def scan_all(
    request: Request, access: Access = Depends(get_access), db: Session = DB
) -> dict[str, str]:
    scanner = request.app.state.security
    if access.ids is None:
        request.app.state.cluster.trigger_scanner()
        return {"detail": "Sicherheitsprüfung aller Drucker gestartet."}
    ids = list(
        db.scalars(select(Printer.id).where(Printer.enabled.is_(True), access.filter(Printer.customer_id)))
    )
    await asyncio.to_thread(scanner.request_via_collectors, ids)  # Drucker hinter Sammlern

    async def run() -> None:
        semaphore = asyncio.Semaphore(5)

        async def one(printer_id: int) -> None:
            async with semaphore:
                await scanner.scan_printer(printer_id)

        await asyncio.gather(*(one(i) for i in ids), return_exceptions=True)

    task = asyncio.get_running_loop().create_task(run())
    _background.add(task)
    task.add_done_callback(_background.discard)
    return {"detail": f"Sicherheitsprüfung von {len(ids)} Drucker(n) gestartet."}
