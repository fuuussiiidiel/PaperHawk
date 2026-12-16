"""Einstellungen in der Weboberfläche (ohne Neustart wirksam)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import delete
from sqlalchemy.orm import Session

from paperhawk import runtime
from paperhawk.db.models import AppSetting, User
from paperhawk.web.access import require_superadmin
from paperhawk.web.security import DB

router = APIRouter(prefix="/api/settings", tags=["Einstellungen"])


class SettingsOut(BaseModel):
    values: runtime.RuntimeSettings
    defaults: runtime.RuntimeSettings  # Startwerte aus config.yaml
    changed: list[str]  # in der Weboberfläche geänderte Werte


def apply_runtime(app, values: runtime.RuntimeSettings) -> None:
    app.state.runtime = app.state.runtime_holder["runtime"] = values
    app.state.poller.reconfigure(
        values.poller_config(app.state.settings.poller.enabled), values.probe_options()
    )


def _apply(request: Request, values: runtime.RuntimeSettings) -> None:
    apply_runtime(request.app, values)
    request.app.state.cluster.reload_settings()  # die übrigen Server-Prozesse ebenfalls


def _out(request: Request, db: Session) -> SettingsOut:
    settings = request.app.state.settings
    return SettingsOut(
        values=runtime.load(db, settings),
        defaults=runtime.defaults(settings),
        changed=sorted(runtime.stored(db)),
    )


@router.get("", response_model=SettingsOut)
def get_settings(request: Request, _: User = Depends(require_superadmin), db: Session = DB):
    return _out(request, db)


@router.put("", response_model=SettingsOut)
def put_settings(
    body: runtime.RuntimeSettings,
    request: Request,
    admin: User = Depends(require_superadmin),
    db: Session = DB,
):
    values = runtime.save(db, request.app.state.settings, body, admin.username)
    db.commit()  # erst speichern, dann die anderen Prozesse neu laden lassen
    _apply(request, values)
    return _out(request, db)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def reset_settings(request: Request, _: User = Depends(require_superadmin), db: Session = DB) -> Response:
    """Alle Änderungen verwerfen – es gelten wieder die Startwerte aus config.yaml."""
    db.execute(delete(AppSetting))
    db.commit()  # erst speichern, dann die anderen Prozesse neu laden lassen
    _apply(request, runtime.defaults(request.app.state.settings))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
