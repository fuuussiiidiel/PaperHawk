"""Ersteinrichtung: legt beim allerersten Aufruf das erste Admin-Konto an."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paperhawk import __version__
from paperhawk.db.models import Role, User
from paperhawk.web.schemas import SetupRequest, SetupStatus, UserOut
from paperhawk.web.security import DB, check_password_policy, create_session, hash_password

router = APIRouter(prefix="/api/setup", tags=["Einrichtung"])


def needs_setup(db: Session) -> bool:
    return (db.scalar(select(func.count()).select_from(User)) or 0) == 0


@router.get("", response_model=SetupStatus)
def setup_status(db: Session = DB) -> SetupStatus:
    return SetupStatus(needs_setup=needs_setup(db), version=__version__)


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def run_setup(body: SetupRequest, request: Request, response: Response, db: Session = DB) -> User:
    if not needs_setup(db):
        raise HTTPException(status.HTTP_409_CONFLICT, "PaperHawk ist bereits eingerichtet.")
    check_password_policy(body.password, body.username)
    user = User(
        username=body.username,
        display_name=body.display_name or body.username,
        password_hash=hash_password(body.password),
        role=Role.SUPERADMIN,
    )
    db.add(user)
    db.flush()
    create_session(db, user, request, response)
    return user
