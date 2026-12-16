"""Kennwörter, Sitzungen, Anmeldeschutz und Rechteprüfung."""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from paperhawk.db.models import User, UserSession, utcnow

SESSION_COOKIE = "paperhawk_session"
CSRF_HEADER = "X-PaperHawk-Request"
MIN_PASSWORD_LENGTH = 10

_hasher = PasswordHasher()
# Vergleichs-Hash, damit unbekannte Benutzer genauso lange brauchen wie bekannte
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


# ------------------------------------------------------------------ Kennwörter
def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def check_password_policy(password: str, username: str | None = None) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Das Kennwort muss mindestens {MIN_PASSWORD_LENGTH} Zeichen lang sein.",
        )
    if username and password.lower() == username.lower():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Kennwort und Benutzername dürfen nicht gleich sein."
        )


# ------------------------------------------------------------------ Sitzungen
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(value: datetime) -> datetime:
    # Zeitpunkte ohne Zeitzone sind immer UTC
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def create_session(db: Session, user: User, request: Request, response: Response) -> None:
    settings = request.app.state.settings
    token = secrets.token_urlsafe(32)
    now = utcnow()
    db.add(
        UserSession(
            token_hash=_token_hash(token),
            user_id=user.id,
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(hours=settings.web.session_hours),
            ip_address=request.client.host if request.client else None,
            user_agent=(request.headers.get("user-agent") or "")[:255],
        )
    )
    user.last_login_at = now
    db.execute(delete(UserSession).where(UserSession.expires_at < now))
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.web.session_hours * 3600,
        httponly=True,
        samesite="lax",
        # über HTTPS immer „nur verschlüsselt senden“, über HTTP nur, wenn so eingestellt
        secure=settings.web.secure_cookies or request.url.scheme == "https",
        path="/",
    )


def end_session(db: Session, request: Request, response: Response) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))
    response.delete_cookie(SESSION_COOKIE, path="/")


def end_all_sessions(db: Session, user_id: int) -> None:
    db.execute(delete(UserSession).where(UserSession.user_id == user_id))


# ------------------------------------------------------------------ Abhängigkeiten
def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.db.session() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


# Datenbank-Sitzung je Anfrage; gespeichert wird, BEVOR die Antwort rausgeht (scope="function") –
# sonst sähe ein Client, der direkt weiterarbeitet, seine eigene Änderung unter Umständen noch nicht
DB = Depends(get_db, scope="function")


def current_user(request: Request, db: Session = DB) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Nicht angemeldet.")
    if not token:
        raise unauthorized
    session = db.scalar(select(UserSession).where(UserSession.token_hash == _token_hash(token)))
    now = utcnow()
    if session is None or _aware(session.expires_at) < now:
        raise unauthorized
    user = session.user
    if not user.is_active:
        raise unauthorized
    if (now - _aware(session.last_seen_at)).total_seconds() > 60:
        session.last_seen_at = now
        # sofort speichern: sonst hielte die Anfrage die Schreibsperre der Datenbank bis zu ihrem
        # Ende – bei einem langen Bericht für alle anderen (Lasttest: „database is locked“)
        db.commit()
    _enforce_two_factor(request, db, user)
    return user


# ohne eingerichtete 2FA erreichbar, wenn sie Pflicht ist: nur Einrichtung, Abmelden, eigenes Konto
_TWO_FACTOR_OPEN = ("/api/auth/me", "/api/auth/logout", "/api/auth/2fa", "/api/auth/password", "/api/system")


def _enforce_two_factor(request: Request, db: Session, user: User) -> None:
    from paperhawk.web.twofactor import mark_required

    mark_required(db, user)
    if user.two_factor_required and not user.two_factor:
        if not request.url.path.startswith(_TWO_FACTOR_OPEN):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Zwei-Faktor-Anmeldung ist Pflicht – bitte unter „Mein Konto“ einrichten.",
                headers={"X-PaperHawk-2FA": "setup-required"},
            )


def require_admin(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Dafür sind Administratorrechte nötig.")
    return user


# ------------------------------------------------------------------ Anmeldeschutz
