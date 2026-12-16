"""Zustand, den alle Server-Prozesse teilen: Anmeldesperre, Ratenbegrenzung, 2FA-Zwischenschritt.

Liegt in der Datenbank (früher im Arbeitsspeicher eines Prozesses) – sonst gälten Sperren nur je
Prozess, und ein 2FA-Code, der bei einem anderen Prozess ankommt als das Kennwort, würde abgelehnt.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from paperhawk.db import Database
from paperhawk.db.models import AuthChallenge, RateLimit, utcnow

CHALLENGE_SECONDS = 300
CHALLENGE_ATTEMPTS = 5


def _row(session, key: str) -> RateLimit:
    """Zeile anlegen (falls neu) und für diese Transaktion sperren – gleichzeitige Anfragen anderer
    Prozesse warten kurz, statt sich gegenseitig zu überschreiben."""
    session.execute(insert(RateLimit).values(key=key, hits=[], updated_at=utcnow()).on_conflict_do_nothing())
    return session.scalars(select(RateLimit).where(RateLimit.key == key).with_for_update()).one()


def _aware(value: datetime | None) -> datetime | None:
    return value if value is None or value.tzinfo else value.replace(tzinfo=UTC)


class LoginThrottle:
    """Sperrt nach mehreren Fehlversuchen kurzzeitig (je Benutzername und je IP-Adresse)."""

    def __init__(
        self, db: Database, max_failures: int = 5, window_seconds: int = 300, lock_seconds: int = 300
    ) -> None:
        self.db = db
        self.max_failures = max_failures
        self.window = window_seconds
        self.lock = lock_seconds

    @staticmethod
    def _keys(username: str, ip: str | None) -> list[str]:
        return [f"login:u:{username.lower()}", f"login:ip:{ip or '-'}"]

    def retry_after(self, username: str, ip: str | None) -> int:
        now = utcnow()
        with self.db.session() as session:
            until = session.scalars(
                select(RateLimit.locked_until).where(RateLimit.key.in_(self._keys(username, ip)))
            ).all()
        remaining = [(_aware(u) - now).total_seconds() for u in until if u is not None]
        longest = max(remaining, default=0)
        return int(longest) + 1 if longest > 0 else 0

    def failure(self, username: str, ip: str | None) -> None:
        now = time.time()
        with self.db.transaction() as session:
            for key in self._keys(username, ip):
                row = _row(session, key)
                hits = [t for t in row.hits or [] if now - t < self.window] + [now]
                limit = self.max_failures * (4 if key.startswith("login:ip:") else 1)
                if len(hits) >= limit:
                    row.locked_until = utcnow() + timedelta(seconds=self.lock)
                    hits = []
                row.hits, row.updated_at = hits, utcnow()

    def success(self, username: str) -> None:
        with self.db.transaction() as session:
            session.execute(delete(RateLimit).where(RateLimit.key == f"login:u:{username.lower()}"))

    def reset(self) -> None:
        """Alle Anmeldesperren aufheben (Tests, Notfall)."""
        with self.db.transaction() as session:
            session.execute(delete(RateLimit).where(RateLimit.key.like("login:%")))


class RateLimiter:
    """Gleitendes Fenster je Schlüssel (z. B. Sammler-id) – schützt vor fehlerhaften Sammlern."""

    def __init__(self, db: Database, name: str, limit: int, window_seconds: float) -> None:
        self.db, self.name = db, name
        self.limit, self.window = limit, window_seconds

    def allow(self, key: object) -> bool:
        now = time.time()
        with self.db.transaction() as session:
            row = _row(session, f"rate:{self.name}:{key}")
            hits = [t for t in row.hits or [] if now - t < self.window]
            allowed = len(hits) < self.limit
            if allowed:
                hits.append(now)
            row.hits, row.updated_at = hits, utcnow()
        return allowed


def cleanup(db: Database) -> None:
    """Abgelaufenes aufräumen (läuft beim leitenden Prozess regelmäßig)."""
    old = utcnow() - timedelta(days=1)
    with db.transaction() as session:
        session.execute(
            delete(RateLimit).where(
                RateLimit.updated_at < old,
                (RateLimit.locked_until.is_(None)) | (RateLimit.locked_until < utcnow()),
            )
        )
        session.execute(delete(AuthChallenge).where(AuthChallenge.expires_at < utcnow()))


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Challenges:
    """Zwischenschritt der Anmeldung: Kennwort war richtig, Code fehlt noch (5 Minuten, 5 Versuche)."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        with self.db.transaction() as session:
            session.execute(delete(AuthChallenge).where(AuthChallenge.expires_at < utcnow()))
            session.add(
                AuthChallenge(
                    token_hash=_hash(token),
                    user_id=user_id,
                    expires_at=utcnow() + timedelta(seconds=CHALLENGE_SECONDS),
                    attempts=0,
                )
            )
        return token

    def user_id(self, token: str) -> int | None:
        with self.db.transaction() as session:
            item = session.get(AuthChallenge, _hash(token))
            if item is None:
                return None
            if _aware(item.expires_at) < utcnow() or item.attempts >= CHALLENGE_ATTEMPTS:
                session.delete(item)
                return None
            return item.user_id

    def failed(self, token: str) -> None:
        with self.db.transaction() as session:
            item = session.get(AuthChallenge, _hash(token))
            if item is not None:
                item.attempts += 1

    def done(self, token: str) -> None:
        with self.db.transaction() as session:
            session.execute(delete(AuthChallenge).where(AuthChallenge.token_hash == _hash(token)))
