"""Benutzerverwaltung.

Oberadmins verwalten alle Benutzer. Administratoren eines Kunden verwalten die Benutzer
ihrer Kunden (Rollen Administrator/Betrachter, nur Kunden, die sie selbst verwalten).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paperhawk.db.models import Customer, Role, User
from paperhawk.web.access import Access, admin_access
from paperhawk.web.schemas import UserCreate, UserOut, UserUpdate
from paperhawk.web.security import (
    DB,
    check_password_policy,
    end_all_sessions,
    hash_password,
)

router = APIRouter(prefix="/api/users", tags=["Benutzer"])


def manageable(access: Access, target: User) -> bool:
    """Darf der Angemeldete diesen Benutzer verwalten?"""
    if access.is_superadmin:
        return True
    if target.is_superadmin:
        return False
    if access.allowed is None:  # Administrator für alle Kunden
        return True
    ids = {c.id for c in target.customers}
    return not target.all_customers and bool(ids) and ids <= access.allowed


def _get(db: Session, user_id: int, access: Access) -> User:
    user = db.get(User, user_id)
    if user is None or not (manageable(access, user) or user.id == access.user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Benutzer nicht gefunden.")
    return user


def _other_active_superadmins(db: Session, user_id: int) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(User)
            .where(User.role == Role.SUPERADMIN, User.is_active.is_(True), User.id != user_id)
        )
        or 0
    )


def _apply_scope(
    db: Session, access: Access, user: User, role: Role, all_customers: bool, customer_ids: list[int]
) -> None:
    """Rolle und Kundenzuordnung prüfen und setzen."""
    if role == Role.SUPERADMIN:
        if not access.is_superadmin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Oberadmins kann nur ein Oberadmin anlegen.")
        user.role, user.all_customers, user.customers = role, False, []
        return
    if all_customers and access.allowed is not None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "„Alle Kunden“ kann nur vergeben, wer selbst alle Kunden sieht."
        )
    customers = (
        list(db.scalars(select(Customer).where(Customer.id.in_(set(customer_ids))))) if customer_ids else []
    )
    if len(customers) != len(set(customer_ids)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Kunde nicht gefunden.")
    if any(not access.can_edit(c.id) for c in customers):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Nur eigene Kunden können zugeordnet werden.")
    if not all_customers and not customers:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Bitte mindestens einen Kunden zuordnen (oder „alle Kunden“).",
        )
    user.role, user.all_customers = role, all_customers
    user.customers = [] if all_customers else customers


@router.get("", response_model=list[UserOut])
def list_users(access: Access = Depends(admin_access), db: Session = DB) -> list[User]:
    from paperhawk.web.twofactor import mark_required

    users = db.scalars(select(User).order_by(User.username))
    return [mark_required(db, u) for u in users if u.id == access.user.id or manageable(access, u)]


@router.post("/{user_id}/2fa/reset", response_model=UserOut)
def reset_two_factor(user_id: int, access: Access = Depends(admin_access), db: Session = DB) -> User:
    """Zwei-Faktor zurücksetzen (z. B. Handy verloren) – nur Oberadmin. Beendet alle Sitzungen."""
    from paperhawk.web.security import end_all_sessions
    from paperhawk.web.twofactor import disable, mark_required

    if not access.is_superadmin:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Nur Oberadmins dürfen die Zwei-Faktor-Anmeldung zurücksetzen."
        )
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Benutzer nicht gefunden.")
    disable(user)
    end_all_sessions(db, user.id)
    db.flush()
    return mark_required(db, user)


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, access: Access = Depends(admin_access), db: Session = DB) -> User:
    if db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Der Benutzername '{body.username}' ist bereits vergeben."
        )
    check_password_policy(body.password, body.username)
    user = User(
        username=body.username,
        display_name=body.display_name or body.username,
        email=body.email,
        password_hash=hash_password(body.password),
    )
    _apply_scope(db, access, user, body.role, body.all_customers, body.customer_ids)
    db.add(user)
    db.flush()
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int, body: UserUpdate, access: Access = Depends(admin_access), db: Session = DB
) -> User:
    user = _get(db, user_id, access)
    is_self = user.id == access.user.id
    fields = body.model_dump(exclude_unset=True)
    scope_change = any(k in fields for k in ("role", "all_customers", "customer_ids"))
    if is_self and (scope_change or body.is_active is False):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Eigene Rolle, Kundenzuordnung und Aktivierung kann nur ein anderer Administrator ändern.",
        )
    if not is_self and not manageable(access, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Diesen Benutzer dürfen Sie nicht verwalten.")
    losing_super = user.is_superadmin and (
        (body.role is not None and body.role != Role.SUPERADMIN) or body.is_active is False
    )
    if losing_super and _other_active_superadmins(db, user.id) == 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Es muss mindestens ein aktiver Oberadmin bleiben.")
    if scope_change:
        _apply_scope(
            db,
            access,
            user,
            body.role or Role(user.role),
            body.all_customers if body.all_customers is not None else user.all_customers,
            body.customer_ids if body.customer_ids is not None else [c.id for c in user.customers],
        )
    if "display_name" in fields and body.display_name is not None:
        user.display_name = body.display_name or user.username
    if "email" in fields:
        user.email = body.email
    if body.is_active is not None:
        user.is_active = body.is_active
        if not body.is_active:
            end_all_sessions(db, user.id)
    if body.password:
        check_password_policy(body.password, user.username)
        user.password_hash = hash_password(body.password)
        if not is_self:
            end_all_sessions(db, user.id)
    db.flush()
    return user


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(user_id: int, access: Access = Depends(admin_access), db: Session = DB) -> Response:
    user = _get(db, user_id, access)
    if user.id == access.user.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Sie können sich nicht selbst löschen.")
    if not manageable(access, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Diesen Benutzer dürfen Sie nicht verwalten.")
    if user.is_superadmin and _other_active_superadmins(db, user.id) == 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Es muss mindestens ein aktiver Oberadmin bleiben.")
    db.delete(user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
