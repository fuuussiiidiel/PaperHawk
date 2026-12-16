"""Benachrichtigungen: Smarthost (Oberadmin), Empfänger (global/Kunde/Drucker), Protokoll."""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paperhawk.db.models import Customer, NotificationEvent, NotificationRecipient, Printer, User
from paperhawk.notifications.kinds import DEFAULT_EVENTS, KINDS, NOT_FOR_PRINTER
from paperhawk.notifications.mailer import (
    EMAIL_PATTERN,
    MailConfig,
    MailItem,
    build_message,
    describe_error,
    load_mail,
    password_of,
    save_mail,
)
from paperhawk.web.access import Access, admin_access, get_access, require_superadmin
from paperhawk.web.schemas import Utc
from paperhawk.web.security import DB

router = APIRouter(prefix="/api/notifications", tags=["Benachrichtigungen"])

Scope = Literal["global", "customer", "printer"]


# ---------------------------------------------------------------- Schemas
class MailIn(BaseModel):
    enabled: bool = False
    host: str = Field("", max_length=255)
    port: int = Field(587, ge=1, le=65535)
    security: Literal["starttls", "ssl", "none"] = "starttls"
    username: str = Field("", max_length=255)
    password: str | None = Field(None, max_length=255)  # leer = bisheriges behalten
    clear_password: bool = False
    from_address: str = Field("", max_length=255)
    from_name: str = Field("PaperHawk", max_length=128)
    verify_tls: bool = True
    base_url: str = Field("", max_length=255)

    _s = field_validator("host", "username", "from_address", "from_name", "base_url", mode="before")(
        lambda v: v.strip() if isinstance(v, str) else v
    )


class MailOut(BaseModel):
    enabled: bool
    host: str
    port: int
    security: str
    username: str
    has_password: bool
    from_address: str
    from_name: str
    verify_tls: bool
    base_url: str
    ready: bool


class TestIn(BaseModel):
    to: str = Field(max_length=255, pattern=EMAIL_PATTERN)


class RecipientIn(BaseModel):
    scope: Scope
    customer_id: int | None = None
    printer_id: int | None = None
    email: str = Field(max_length=255, pattern=EMAIL_PATTERN)
    name: str = Field("", max_length=128)
    events: list[str] = Field(default_factory=list, max_length=20)
    enabled: bool = True

    _s = field_validator("email", "name", mode="before")(lambda v: v.strip() if isinstance(v, str) else v)


class RecipientOut(BaseModel):
    id: int
    scope: Scope
    customer_id: int | None
    customer_name: str | None
    printer_id: int | None
    printer_name: str | None
    email: str
    name: str
    events: list[str]
    enabled: bool
    editable: bool


class DeliveryOut(BaseModel):
    email: str
    status: str
    attempts: int
    sent_at: Utc | None
    error: str


class EventOut(BaseModel):
    id: int
    created_at: Utc
    kind: str
    title: str
    detail: str
    customer_id: int | None
    customer_name: str | None
    printer_id: int | None
    printer_label: str
    deliveries: list[DeliveryOut]


# ---------------------------------------------------------------- Ereignisarten
@router.get("/kinds")
def list_kinds(_: Access = Depends(get_access)) -> dict:
    return {
        "kinds": [{"id": k, "label": v, "printer": k not in NOT_FOR_PRINTER} for k, v in KINDS.items()],
        "defaults": DEFAULT_EVENTS,
    }


# ---------------------------------------------------------------- Smarthost
def _mail_out(config: MailConfig) -> MailOut:
    data = config.model_dump(exclude={"password_enc"})
    return MailOut(**data, has_password=bool(config.password_enc), ready=config.ready)


@router.get("/mail", response_model=MailOut)
def get_mail(_: User = Depends(require_superadmin), db: Session = DB):
    return _mail_out(load_mail(db))


@router.get("/status")
def mail_status(request: Request, _: Access = Depends(admin_access), db: Session = DB) -> dict:
    """Für alle Administratoren: ist der Versand eingerichtet?"""
    notifier = request.app.state.notifier
    from paperhawk.web.cluster import get_status

    status = get_status(db.get_bind(), "notifier") or {}  # vom leitenden Prozess
    return {"ready": load_mail(db).ready, "last_error": status.get("last_error", notifier.last_error)}


@router.put("/mail", response_model=MailOut)
def put_mail(body: MailIn, request: Request, user: User = Depends(require_superadmin), db: Session = DB):
    if body.enabled and (not body.host or not body.from_address):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Für den Versand sind Smarthost und Absender nötig."
        )
    if body.from_address and "@" not in body.from_address:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Absender ist keine E-Mail-Adresse.")
    if body.base_url and not body.base_url.startswith(("http://", "https://")):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Adresse der Weboberfläche muss mit http(s):// beginnen."
        )
    current = load_mail(db)
    data = body.model_dump(exclude={"password", "clear_password"})
    config = MailConfig(**data, password_enc=current.password_enc)
    if body.clear_password:
        config.password_enc = None
    elif body.password:
        config.password_enc = request.app.state.secrets.encrypt({"password": body.password})
    save_mail(db, config, user.username)
    return _mail_out(config)


@router.post("/mail/test")
async def test_mail(body: TestIn, request: Request, _: User = Depends(require_superadmin)) -> dict:
    """Testmail mit den gespeicherten Einstellungen – liefert die Fehlerursache im Klartext."""
    with request.app.state.db.session() as session:
        config = load_mail(session)
    if not config.host or not config.from_address:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Erst Smarthost und Absender speichern.")
    password = password_of(config, request.app.state.secrets)
    item = MailItem(
        title="Testnachricht",
        detail="Der E-Mail-Versand über den Smarthost funktioniert.",
        printer="PaperHawk",
        customer="",
        kind="test",
        link=config.base_url or None,
        when="jetzt",
    )
    message = build_message(config, body.to, [item])
    try:
        await asyncio.to_thread(request.app.state.notifier.sender, config, password, [message])
    except Exception as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, describe_error(exc)) from exc
    return {"detail": f"Testmail an {body.to} versendet."}


# ---------------------------------------------------------------- Empfänger
def _scope(r: NotificationRecipient) -> Scope:
    return "printer" if r.printer_id else "customer" if r.customer_id else "global"


def _visible(access: Access, r: NotificationRecipient) -> bool:
    if r.customer_id is None:
        return access.is_superadmin  # globale Empfänger (Adressen des Betreibers) nur für Oberadmins
    return access.sees(r.customer_id)


def _out(db: Session, r: NotificationRecipient, access: Access) -> RecipientOut:
    customer = db.get(Customer, r.customer_id) if r.customer_id else None
    printer = db.get(Printer, r.printer_id) if r.printer_id else None
    return RecipientOut(
        id=r.id,
        scope=_scope(r),
        customer_id=r.customer_id,
        customer_name=customer.name if customer else None,
        printer_id=r.printer_id,
        printer_name=(printer.name or printer.sys_name or printer.model or printer.host) if printer else None,
        email=r.email,
        name=r.name,
        events=[e for e in (r.events or []) if e in KINDS],
        enabled=r.enabled,
        editable=access.can_edit(r.customer_id),
    )


def _apply(db: Session, access: Access, r: NotificationRecipient, body: RecipientIn, user: User) -> None:
    unknown = [e for e in body.events if e not in KINDS]
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unbekannte Ereignisart: {unknown[0]}")
    if body.scope == "printer":
        body.events = [e for e in body.events if e not in NOT_FOR_PRINTER]  # betrifft keinen Drucker
    if not body.events:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Bitte mindestens ein Ereignis wählen.")
    customer_id = printer_id = None
    if body.scope == "customer":
        if body.customer_id is None or db.get(Customer, body.customer_id) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Bitte einen Kunden wählen.")
        customer_id = body.customer_id
    elif body.scope == "printer":
        printer = db.get(Printer, body.printer_id) if body.printer_id else None
        if printer is None or not access.sees(printer.customer_id):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Bitte einen Drucker wählen.")
        customer_id, printer_id = printer.customer_id, printer.id
    access.require_edit(customer_id, "Kunde")
    duplicate = db.scalar(
        select(NotificationRecipient).where(
            func.lower(NotificationRecipient.email) == body.email.lower(),
            NotificationRecipient.customer_id.is_(None)
            if customer_id is None
            else NotificationRecipient.customer_id == customer_id,
            NotificationRecipient.printer_id.is_(None)
            if printer_id is None
            else NotificationRecipient.printer_id == printer_id,
        )
    )
    if duplicate is not None and duplicate.id != r.id:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{body.email} ist hier bereits eingetragen.")
    r.customer_id, r.printer_id = customer_id, printer_id
    r.email, r.name, r.events, r.enabled = (
        body.email,
        body.name,
        list(dict.fromkeys(body.events)),
        body.enabled,
    )
    r.updated_by = user.username


def _get(db: Session, recipient_id: int, access: Access) -> NotificationRecipient:
    r = db.get(NotificationRecipient, recipient_id)
    if r is None or not _visible(access, r):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Empfänger nicht gefunden.")
    return r


@router.get("/recipients", response_model=list[RecipientOut])
def list_recipients(printer_id: int | None = None, access: Access = Depends(admin_access), db: Session = DB):
    stmt = select(NotificationRecipient)
    if printer_id is not None:
        stmt = stmt.where(NotificationRecipient.printer_id == printer_id)
    rows = [r for r in db.scalars(stmt) if _visible(access, r)]
    if access.selected is not None:  # Kundenauswahl der Oberfläche: global + dieser Kunde
        rows = [r for r in rows if r.customer_id in (None, access.selected)]
    out = [_out(db, r, access) for r in rows]
    order = {"global": 0, "customer": 1, "printer": 2}
    return sorted(
        out, key=lambda r: (order[r.scope], r.customer_name or "", r.printer_name or "", r.email.lower())
    )


@router.post("/recipients", response_model=RecipientOut, status_code=status.HTTP_201_CREATED)
def create_recipient(body: RecipientIn, access: Access = Depends(admin_access), db: Session = DB):
    r = NotificationRecipient()
    _apply(db, access, r, body, access.user)
    db.add(r)
    db.flush()
    return _out(db, r, access)


@router.put("/recipients/{recipient_id}", response_model=RecipientOut)
def update_recipient(
    recipient_id: int,
    body: RecipientIn,
    access: Access = Depends(admin_access),
    db: Session = DB,
):
    r = _get(db, recipient_id, access)
    access.require_edit(r.customer_id, "Empfänger")
    _apply(db, access, r, body, access.user)
    db.flush()
    return _out(db, r, access)


@router.delete("/recipients/{recipient_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_recipient(recipient_id: int, access: Access = Depends(admin_access), db: Session = DB) -> Response:
    r = _get(db, recipient_id, access)
    access.require_edit(r.customer_id, "Empfänger")
    db.delete(r)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- Protokoll
@router.get("/events", response_model=list[EventOut])
def list_events(
    limit: int = 100,
    printer_id: int | None = None,
    access: Access = Depends(admin_access),
    db: Session = DB,
):
    stmt = (
        select(NotificationEvent)
        .where(access.filter(NotificationEvent.customer_id))
        .order_by(NotificationEvent.created_at.desc(), NotificationEvent.id.desc())
        .limit(max(1, min(limit, 500)))
    )
    if printer_id is not None:
        stmt = stmt.where(NotificationEvent.printer_id == printer_id)
    customers = {c.id: c.name for c in db.scalars(select(Customer))}
    show_addresses = access.is_superadmin
    out = []
    for e in db.scalars(stmt):
        deliveries = [
            DeliveryOut(
                email=d.email,
                status=d.status,
                attempts=d.attempts,
                sent_at=d.sent_at,
                error=d.error,
            )
            for d in e.deliveries
        ]
        if not show_addresses:
            # Kundenadmins sehen nur Adressen ihrer eigenen Empfänger, nicht die globalen des Betreibers
            own = {
                r.email.lower()
                for r in db.scalars(
                    select(NotificationRecipient).where(NotificationRecipient.customer_id == e.customer_id)
                )
            }
            deliveries = [
                d if d.email.lower() in own else d.model_copy(update={"email": "(Betreiber)"})
                for d in deliveries
            ]
        out.append(
            EventOut(
                id=e.id,
                created_at=e.created_at,
                kind=e.kind,
                title=e.title,
                detail=e.detail,
                customer_id=e.customer_id,
                customer_name=customers.get(e.customer_id or 0),
                printer_id=e.printer_id,
                printer_label=e.printer_label,
                deliveries=deliveries,
            )
        )
    return out


@router.post("/dispatch", status_code=status.HTTP_202_ACCEPTED)
def dispatch_now(request: Request, _: User = Depends(require_superadmin)) -> dict:
    request.app.state.cluster.wake_notifier()
    return {"detail": "Versand angestoßen."}
