"""Mandantentrennung: welche Kunden ein Benutzer sehen bzw. verwalten darf.

- Oberadmin: alle Kunden und die gemeinsamen Daten (Profile, Firmware-Katalog, Einstellungen,
  gemeinsame Zugangsdaten und Richtlinien).
- Administrator: verwaltet die ihm zugeordneten Kunden (oder alle, wenn „alle Kunden“).
- Betrachter: sieht die ihm zugeordneten Kunden.

Die Oberfläche kann zusätzlich einen Kunden auswählen (Kopfzeile `X-PaperHawk-Customer` oder
Parameter `customer`); das schränkt Listen weiter ein, erweitert aber nie die Rechte.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import ColumnElement, false, true

from paperhawk.db.models import User
from paperhawk.web.security import current_user

CUSTOMER_HEADER = "X-PaperHawk-Customer"


def require_allowed_network(access, customer, addresses) -> None:
    """Mandantentrennung bei Abfragen über den Server: Administratoren eines Kunden nur in den
    freigegebenen Netzen ihres Kunden (sonst könnten sie mit gemeinsamen Zugangsdaten fremde
    Netze abfragen). Oberadmins sind nicht eingeschränkt."""
    from fastapi import HTTPException, status

    from paperhawk.discovery.networks import RangeError, check_allowed

    if access.is_superadmin:
        return
    try:
        check_allowed(addresses, list(customer.allowed_networks or []))
    except RangeError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc


@dataclass(frozen=True)
class Access:
    user: User
    allowed: frozenset[int] | None  # None = alle Kunden
    selected: int | None = None  # in der Oberfläche gewählter Kunde

    @property
    def is_superadmin(self) -> bool:
        return self.user.is_superadmin

    @property
    def is_admin(self) -> bool:
        return self.user.is_admin

    @property
    def ids(self) -> frozenset[int] | None:
        """Für Listen: sichtbare Kunden unter Berücksichtigung der Auswahl (None = alle)."""
        if self.selected is None:
            return self.allowed
        if self.allowed is None or self.selected in self.allowed:
            return frozenset({self.selected})
        return frozenset()

    def sees(self, customer_id: int | None) -> bool:
        if customer_id is None:
            return self.allowed is None
        return self.allowed is None or customer_id in self.allowed

    def can_edit(self, customer_id: int | None) -> bool:
        """Kundendaten bearbeiten. customer_id None = gemeinsame Daten -> nur Oberadmin."""
        if customer_id is None:
            return self.is_superadmin
        return self.is_admin and self.sees(customer_id)

    def filter(self, column: ColumnElement) -> ColumnElement[bool]:
        """WHERE-Bedingung für eine customer_id-Spalte (Listen)."""
        ids = self.ids
        if ids is None:
            return true()
        return column.in_(ids) if ids else false()

    def require_view(self, customer_id: int | None, what: str = "Eintrag") -> None:
        if not self.sees(customer_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{what} nicht gefunden.")

    def require_edit(self, customer_id: int | None, what: str = "Eintrag") -> None:
        if customer_id is not None:  # gemeinsame Daten sieht jeder – bearbeiten nur der Oberadmin
            self.require_view(customer_id, what)
        if not self.can_edit(customer_id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Dafür sind Oberadmin-Rechte nötig."
                if customer_id is None
                else "Dafür sind Administratorrechte für diesen Kunden nötig.",
            )

    def editable_ids(self) -> frozenset[int] | None:
        return self.allowed if self.is_admin else frozenset()


def _selected(request: Request) -> int | None:
    raw = request.headers.get(CUSTOMER_HEADER) or request.query_params.get("customer") or ""
    return int(raw) if raw.isdigit() else None


def get_access(request: Request, user: User = Depends(current_user)) -> Access:
    return Access(user=user, allowed=user.customer_ids, selected=_selected(request))


def admin_access(access: Access = Depends(get_access)) -> Access:
    if not access.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Dafür sind Administratorrechte nötig.")
    return access


def require_superadmin(user: User = Depends(current_user)) -> User:
    if not user.is_superadmin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Dafür sind Oberadmin-Rechte nötig.")
    return user
