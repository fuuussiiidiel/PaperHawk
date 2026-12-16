"""Zugangsdaten-Regeln (SNMP und Weboberfläche der Drucker). Geheimnisse verlassen die API nie."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from paperhawk.credentials import SnmpSecret, WebSecret, matching_rules, printer_vendor, scope_label
from paperhawk.db.models import CredentialKind, CredentialRule, Customer, Printer, Site, utcnow
from paperhawk.web.access import Access, admin_access
from paperhawk.web.schemas import CredentialIn, CredentialOut
from paperhawk.web.security import DB

router = APIRouter(prefix="/api/credentials", tags=["Zugangsdaten"])


def build_secret(kind: str, body_snmp: Any, body_web: Any, previous: dict | None) -> SnmpSecret | WebSecret:
    """Prüft und ergänzt die Eingabe; leere Kennwortfelder behalten den bisherigen Wert."""
    try:
        if kind == CredentialKind.SNMP:
            if body_snmp is None:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "SNMP-Angaben fehlen.")
            data = body_snmp.model_dump()
            if previous and previous.get("version") == data.get("version"):
                for key in ("community", "auth_password", "priv_password"):
                    if not data.get(key) and previous.get(key):
                        data[key] = previous[key]
            return SnmpSecret.model_validate(data)
        if body_web is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Angaben zur Weboberfläche fehlen.")
        secret = WebSecret.model_validate(body_web.model_dump()).merged(previous)
        if not secret.password:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Bitte ein Kennwort angeben.")
        return secret
    except ValidationError as exc:
        message = "; ".join(str(e["msg"]).removeprefix("Value error, ") for e in exc.errors())
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message) from exc


def _effective_counts(db: Session, request: Request, access: Access) -> dict[int, int]:
    """Für wie viele (sichtbare) Drucker ist welche Regel gerade die gültige?"""
    registry = request.app.state.registry
    rules_by_kind: dict[str, list[CredentialRule]] = {}
    for rule in db.scalars(select(CredentialRule)):
        rules_by_kind.setdefault(rule.kind, []).append(rule)
    counts: dict[int, int] = {}
    for printer in db.scalars(select(Printer).where(access.filter(Printer.customer_id))):
        vendor = printer_vendor(registry, printer)
        for kind, rules in rules_by_kind.items():
            if printer.snmp_override if kind == CredentialKind.SNMP else printer.web_override:
                continue
            hits = matching_rules(rules, printer.site_id, vendor, printer.model, printer.customer_id)
            if hits:
                counts[hits[0].id] = counts.get(hits[0].id, 0) + 1
    return counts


def to_out(
    rule: CredentialRule,
    request: Request,
    counts: dict[int, int] | None = None,
    access: Access | None = None,
) -> CredentialOut:
    out = CredentialOut(
        id=rule.id,
        kind=rule.kind,
        customer_id=rule.customer_id,
        customer_name=rule.customer.name if rule.customer else None,
        editable=access.can_edit(rule.customer_id) if access else True,
        site_id=rule.site_id,
        site_label=rule.site.label if rule.site else None,
        vendor=rule.vendor,
        model=rule.model,
        scope=scope_label(rule),
        summary=rule.summary,
        notes=rule.notes,
        updated_at=rule.updated_at,
        printers=(counts or {}).get(rule.id, 0),
    )
    data = request.app.state.secrets.decrypt(rule.secret) or {}
    if rule.kind == CredentialKind.SNMP:
        out.snmp_version = data.get("version")
        out.snmp_user = data.get("user")
        out.snmp_auth_protocol = data.get("auth_protocol")
        out.snmp_priv_protocol = data.get("priv_protocol")
        out.snmp_context = data.get("context")
    else:
        out.web_username = data.get("username")
    return out


def _get(db: Session, rule_id: int, access: Access) -> CredentialRule:
    rule = db.get(CredentialRule, rule_id)
    # gemeinsame Regeln sehen alle Administratoren (ohne Geheimnisse), bearbeiten nur Oberadmins
    if rule is None or (rule.customer_id is not None and not access.sees(rule.customer_id)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Zugangsdaten nicht gefunden.")
    return rule


def _check_scope(db: Session, body: CredentialIn, access: Access, own_id: int | None = None) -> int | None:
    """Prüft Geltungsbereich und Rechte; Rückgabe: Kunde der Regel (None = gemeinsam)."""
    customer_id = body.customer_id
    if body.site_id is not None:
        site = db.get(Site, body.site_id)
        if site is None or not access.sees(site.customer_id):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Standort nicht gefunden.")
        customer_id = site.customer_id
    elif customer_id is not None and (db.get(Customer, customer_id) is None or not access.sees(customer_id)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Kunde nicht gefunden.")
    access.require_edit(customer_id, "Kunde")
    # NULL-sicherer Eindeutigkeitstest (UNIQUE behandelt NULL-Werte als verschieden)
    for rule in db.scalars(select(CredentialRule).where(CredentialRule.kind == body.kind)):
        if (rule.customer_id, rule.site_id, rule.vendor, rule.model) == (
            customer_id,
            body.site_id,
            body.vendor,
            body.model,
        ) and rule.id != own_id:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Für diesen Geltungsbereich gibt es schon einen Eintrag ({scope_label(rule)}).",
            )
    return customer_id


@router.get("", response_model=list[CredentialOut])
def list_credentials(request: Request, access: Access = Depends(admin_access), db: Session = DB):
    counts = _effective_counts(db, request, access)
    stmt = select(CredentialRule).where(
        CredentialRule.customer_id.is_(None) | access.filter(CredentialRule.customer_id)
    )
    rules = sorted(
        db.scalars(stmt),
        key=lambda r: (
            r.kind,
            r.customer.name if r.customer else "",
            r.site.label if r.site else "",
            r.vendor or "",
            r.model or "",
        ),
    )
    return [to_out(r, request, counts, access) for r in rules]


@router.post("", response_model=CredentialOut, status_code=status.HTTP_201_CREATED)
def create_credential(
    body: CredentialIn,
    request: Request,
    access: Access = Depends(admin_access),
    db: Session = DB,
):
    secret = build_secret(body.kind, body.snmp, body.web, None)
    customer_id = _check_scope(db, body, access)
    rule = CredentialRule(
        kind=body.kind,
        customer_id=customer_id,
        site_id=body.site_id,
        vendor=body.vendor,
        model=body.model,
        secret=request.app.state.secrets.encrypt(secret.model_dump()),
        summary=secret.summary(),
        notes=body.notes,
    )
    db.add(rule)
    db.flush()
    db.refresh(rule)
    return to_out(rule, request, access=access)


@router.put("/{rule_id}", response_model=CredentialOut)
def update_credential(
    rule_id: int,
    body: CredentialIn,
    request: Request,
    access: Access = Depends(admin_access),
    db: Session = DB,
):
    rule = _get(db, rule_id, access)
    access.require_edit(rule.customer_id, "Zugangsdaten")
    if body.kind != rule.kind:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Die Art (SNMP/Web) lässt sich nicht ändern."
        )
    customer_id = _check_scope(db, body, access, rule.id)
    previous = request.app.state.secrets.decrypt(rule.secret)
    secret = build_secret(body.kind, body.snmp, body.web, previous)
    rule.customer_id = customer_id
    rule.site_id, rule.vendor, rule.model, rule.notes = body.site_id, body.vendor, body.model, body.notes
    rule.secret = request.app.state.secrets.encrypt(secret.model_dump())
    rule.summary = secret.summary()
    rule.updated_at = utcnow()
    db.flush()
    db.refresh(rule)
    return to_out(rule, request, access=access)


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_credential(rule_id: int, access: Access = Depends(admin_access), db: Session = DB) -> Response:
    rule = _get(db, rule_id, access)
    access.require_edit(rule.customer_id, "Zugangsdaten")
    db.delete(rule)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/options")
def scope_options(request: Request, access: Access = Depends(admin_access), db: Session = DB) -> dict:
    """Auswahllisten für den Geltungsbereich: Hersteller (Profile) und Modelle (aus dem Bestand)."""
    registry = request.app.state.registry
    vendors = sorted(
        ({"id": p.id, "name": p.name} for p in registry.profiles.values() if len(p.chain) == 2),
        key=lambda v: v["name"].lower(),
    )
    models: dict[str, str | None] = {}
    for printer in db.scalars(
        select(Printer).where(Printer.model.is_not(None), access.filter(Printer.customer_id))
    ):
        models.setdefault(printer.model, printer_vendor(registry, printer))
    return {
        "vendors": vendors,
        "models": [
            {"model": m, "vendor": v} for m, v in sorted(models.items(), key=lambda kv: kv[0].lower())
        ],
    }
