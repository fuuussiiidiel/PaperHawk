"""Anmelden, Abmelden, eigenes Konto."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from paperhawk.db.models import AuthSource, User
from paperhawk.web.access import require_superadmin
from paperhawk.web.schemas import LoginRequest, PasswordChange, UserOut
from paperhawk.web.security import (
    DB,
    check_password_policy,
    create_session,
    current_user,
    end_all_sessions,
    end_session,
    hash_password,
    needs_rehash,
    verify_password,
)
from paperhawk.web.twofactor import (
    activate,
    disable,
    load_policy,
    mark_required,
    new_recovery_codes,
    save_policy,
    start_enrollment,
    verify,
)

router = APIRouter(prefix="/api/auth", tags=["Anmeldung"])

INVALID = "Benutzername oder Kennwort ist falsch."


@router.post("/login", response_model=None)
def login(body: LoginRequest, request: Request, response: Response, db: Session = DB):
    throttle = request.app.state.login_throttle
    ip = request.client.host if request.client else None
    username = body.username.strip().lower()
    wait = throttle.retry_after(username, ip)
    if wait:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Zu viele Fehlversuche. Bitte in {wait} Sekunden erneut versuchen.",
            headers={"Retry-After": str(wait)},
        )
    user = db.scalar(select(User).where(User.username == username))
    valid = verify_password(user.password_hash if user else None, body.password)
    if not user or not valid or not user.is_active or user.auth_source != AuthSource.LOCAL:
        throttle.failure(username, ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID)
    throttle.success(username)
    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    if user.two_factor:
        # Kennwort stimmt – Sitzung erst nach dem zweiten Faktor
        return {"two_factor": True, "challenge": request.app.state.two_factor.create(user.id)}
    create_session(db, user, request, response)
    return UserOut.model_validate(mark_required(db, user))


class SecondFactorIn(BaseModel):
    challenge: str = Field(min_length=10, max_length=100)
    code: str = Field(min_length=6, max_length=20)


@router.post("/login/2fa", response_model=UserOut)
def login_second_factor(body: SecondFactorIn, request: Request, response: Response, db: Session = DB) -> User:
    """Zweiter Schritt: Code aus der App oder ein Wiederherstellungscode."""
    challenges = request.app.state.two_factor
    throttle = request.app.state.login_throttle
    ip = request.client.host if request.client else None
    user_id = challenges.user_id(body.challenge)
    user = db.get(User, user_id) if user_id else None
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Anmeldung abgelaufen – bitte erneut anmelden.")
    wait = throttle.retry_after(user.username, ip)
    if wait:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Zu viele Fehlversuche – in {wait} s erneut.")
    how = verify(user, request.app.state.secrets, body.code)
    if how is None:
        challenges.failed(body.challenge)
        throttle.failure(user.username, ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Code ist falsch oder schon verwendet.")
    challenges.done(body.challenge)
    throttle.success(user.username)
    create_session(db, user, request, response)
    return mark_required(db, user)


# ---------------------------------------------------------------- Zwei-Faktor im eigenen Konto
class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class PasswordIn(BaseModel):
    password: str = Field(max_length=256)


@router.get("/2fa")
def two_factor_state(user: User = Depends(current_user)) -> dict:
    return {
        "enabled": user.two_factor,
        "required": user.two_factor_required,
        "recovery_left": len(user.recovery_codes or []),
        "pending": bool(user.totp_pending_enc),
    }


@router.post("/2fa/setup")
def two_factor_setup(request: Request, user: User = Depends(current_user)) -> dict:
    """Neuen Schlüssel erzeugen (gilt erst nach Bestätigung mit einem Code)."""
    if user.two_factor:
        raise HTTPException(status.HTTP_409_CONFLICT, "Zwei-Faktor-Anmeldung ist bereits eingerichtet.")
    e = start_enrollment(user, request.app.state.secrets)
    return {"secret": e.secret, "uri": e.uri, "qr_svg": e.qr_svg}


@router.post("/2fa/activate")
def two_factor_activate(body: CodeIn, request: Request, user: User = Depends(current_user)) -> dict:
    codes = activate(user, request.app.state.secrets, body.code)
    if codes is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Code passt nicht – Uhrzeit des Handys prüfen und erneut versuchen."
        )
    return {"recovery_codes": codes}


@router.post("/2fa/recovery-codes")
def two_factor_new_codes(body: CodeIn, request: Request, user: User = Depends(current_user)) -> dict:
    """Neue Wiederherstellungscodes (die alten werden ungültig) – nur mit gültigem Code."""
    if not user.two_factor or verify(user, request.app.state.secrets, body.code) != "totp":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Code aus der App ist falsch oder schon verwendet.")
    return {"recovery_codes": new_recovery_codes(user)}


@router.post("/2fa/disable", status_code=status.HTTP_204_NO_CONTENT)
def two_factor_disable(body: PasswordIn, user: User = Depends(current_user)) -> Response:
    if user.two_factor_required:
        raise HTTPException(status.HTTP_409_CONFLICT, "Zwei-Faktor-Anmeldung ist für dieses Konto Pflicht.")
    if not verify_password(user.password_hash, body.password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Das Kennwort ist falsch.")
    disable(user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- Pflicht (nur Oberadmin)
class PolicyIn(BaseModel):
    roles: list[str] = Field(default_factory=list, max_length=3)


@router.get("/2fa/policy")
def two_factor_policy(_: User = Depends(require_superadmin), db: Session = DB) -> dict:
    return {"roles": load_policy(db)}


@router.put("/2fa/policy")
def put_two_factor_policy(body: PolicyIn, user: User = Depends(require_superadmin), db: Session = DB) -> dict:
    allowed = {"superadmin", "admin", "viewer"}
    if set(body.roles) - allowed:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unbekannte Rolle.")
    save_policy(db, body.roles, user.username)
    return {"roles": load_policy(db)}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, db: Session = DB) -> Response:
    end_session(db, request, response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)) -> User:
    return user  # two_factor_required wurde bei der Anmeldeprüfung ermittelt


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: PasswordChange,
    request: Request,
    response: Response,
    user: User = Depends(current_user),
    db: Session = DB,
) -> Response:
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Das aktuelle Kennwort ist falsch.")
    check_password_policy(body.new_password, user.username)
    user.password_hash = hash_password(body.new_password)
    # alle anderen Sitzungen beenden, aktuelle neu anlegen
    end_all_sessions(db, user.id)
    create_session(db, user, request, response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
