"""Systeminformationen für das Dashboard."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from paperhawk import __version__
from paperhawk.db.models import User
from paperhawk.pki.service import ensure_ca, rotation_state
from paperhawk.web.schemas import ProfileErrorOut, SystemInfo
from paperhawk.web.security import DB, current_user

router = APIRouter(prefix="/api/system", tags=["System"])


@router.get("", response_model=SystemInfo)
def system_info(request: Request, user: User = Depends(current_user), db: Session = DB) -> SystemInfo:
    registry = request.app.state.registry
    ca_days = rotation = None
    if user.is_superadmin:
        ca = ensure_ca(db, request.app.state.secrets)
        not_after = ca.not_after if ca.not_after.tzinfo else ca.not_after.replace(tzinfo=UTC)
        ca_days, rotation = (not_after - datetime.now(UTC)).days, rotation_state(db)
    return SystemInfo(
        ca_days_left=ca_days,
        ca_rotation=rotation,
        version=__version__,
        profiles=len(registry.profiles),
        profile_errors=[
            ProfileErrorOut(source=e.source, message=e.message, profile_id=e.profile_id)
            for e in registry.errors
        ],
        users=db.scalar(select(func.count()).select_from(User)) or 0,
        poll_interval_seconds=request.app.state.poller.config.interval_seconds,
        last_cycle_at=_last_cycle(request),
        database=_database_name(db),
    )


def _last_cycle(request: Request):
    """Letzter Abfragezyklus – vom leitenden Server-Prozess gespeichert."""
    from paperhawk.web.cluster import get_status

    status = get_status(request.app.state.db.engine, "poller")
    return datetime.fromisoformat(status["at"]) if status else request.app.state.poller.last_cycle_at


def _database_name(db: Session) -> str:
    version = db.execute(text("SHOW server_version")).scalar() or ""
    return f"PostgreSQL {str(version).split()[0]}".strip()
