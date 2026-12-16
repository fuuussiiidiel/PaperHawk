"""Datenbankmodelle."""

from __future__ import annotations

from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from paperhawk.db.base import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Role(StrEnum):
    SUPERADMIN = "superadmin"  # Oberadmin: alle Kunden, gemeinsame Daten (Profile, Firmware, Einstellungen)
    ADMIN = "admin"  # verwaltet die ihm zugeordneten Kunden
    VIEWER = "viewer"  # darf die ihm zugeordneten Kunden nur ansehen


class AuthSource(StrEnum):
    LOCAL = "local"  # Kennwort in PaperHawk
    LDAP = "ldap"  # später: Anmeldung über Active Directory


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(128), default="")
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(String(16), default=Role.VIEWER)
    auth_source: Mapped[str] = mapped_column(String(16), default=AuthSource.LOCAL)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # alle Kunden (auch künftige) statt einzelner Zuordnungen; Oberadmins sehen immer alle
    all_customers: Mapped[bool] = mapped_column(Boolean, default=False)

    # Zwei-Faktor-Anmeldung (TOTP): Schlüssel verschlüsselt, Wiederherstellungscodes nur als Hash
    totp_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    totp_pending_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # Einrichtung läuft
    totp_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    totp_last_step: Mapped[int | None] = mapped_column(Integer, nullable=True)  # gegen Wiederverwendung
    recovery_codes: Mapped[list] = mapped_column(JSON, default=list)

    two_factor_required = False  # nicht gespeichert – wird je Anfrage ermittelt (Richtlinie)

    @property
    def two_factor(self) -> bool:
        return self.totp_enabled_at is not None

    sessions: Mapped[list[UserSession]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    customers: Mapped[list[Customer]] = relationship(secondary="user_customers", order_by="Customer.name")

    @property
    def is_superadmin(self) -> bool:
        return self.role == Role.SUPERADMIN

    @property
    def is_admin(self) -> bool:
        """Darf verwalten (eigene Kunden bzw. als Oberadmin alles)."""
        return self.role in (Role.ADMIN, Role.SUPERADMIN)

    @property
    def sees_all_customers(self) -> bool:
        return self.is_superadmin or self.all_customers

    @property
    def customer_ids(self) -> frozenset[int] | None:
        """Sichtbare Kunden (None = alle)."""
        return None if self.sees_all_customers else frozenset(c.id for c in self.customers)


class Customer(Base):
    """Kunde / Mandant (z. B. Tochterfirma). Darunter Standorte, darunter Drucker."""

    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    low_supply_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)  # leer = global
    # Netze, die Administratoren des Kunden über den Server abfragen bzw. durchsuchen dürfen
    # (Oberadmin legt fest). Leer = nur über Sammler. Für Oberadmins gilt keine Einschränkung.
    allowed_networks: Mapped[list] = mapped_column(JSON, default=list)
    require_2fa: Mapped[bool] = mapped_column(Boolean, default=False)  # Pflicht für Benutzer dieses Kunden
    security_policy_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "security_policies.id",
            ondelete="SET NULL",
            name="fk_customers_security_policy_id",
            use_alter=True,  # Kreis Kunde ↔ Richtlinie
        ),
        nullable=True,
    )


class UserCustomer(Base):
    """Zuordnung Benutzer ↔ Kunde."""

    __tablename__ = "user_customers"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True)


class UserSession(Base):
    """Angemeldete Sitzung. Im Cookie steht nur ein Zufallstoken, gespeichert wird dessen Hash."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)

    user: Mapped[User] = relationship(back_populates="sessions")


class Site(Base):
    """Standort = Ort + Gebäude (z. B. Musterstadt, Rathaus)."""

    __tablename__ = "sites"
    __table_args__ = (
        UniqueConstraint("customer_id", "city", "building", name="uq_sites_customer_city_building"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT", name="fk_sites_customer_id"), index=True
    )
    city: Mapped[str] = mapped_column(String(128))  # Ort
    building: Mapped[str] = mapped_column(String(128))  # Gebäude
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    security_policy_id: Mapped[int | None] = mapped_column(
        ForeignKey("security_policies.id", ondelete="SET NULL", name="fk_sites_security_policy_id"),
        nullable=True,
    )

    customer: Mapped[Customer] = relationship()

    @property
    def label(self) -> str:
        return f"{self.city}, {self.building}"


class CredentialKind(StrEnum):
    SNMP = "snmp"
    WEB = "web"  # Zugang zur Weboberfläche des Druckers


class CredentialRule(Base):
    """Zugangsdaten mit Geltungsbereich. Die spezifischste passende Regel gewinnt
    (Standort vor Modell vor Hersteller); Angaben am Drucker überschreiben alles."""

    __tablename__ = "credential_rules"
    __table_args__ = (
        UniqueConstraint(
            "kind", "customer_id", "site_id", "vendor", "model", name="uq_credential_rules_scope"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), index=True)
    # Kunde (ohne Standort = für alle Standorte des Kunden); leer + kein Standort = für alle Kunden
    customer_id: Mapped[int | None] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE", name="fk_credential_rules_customer_id"), nullable=True
    )
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), nullable=True)
    vendor: Mapped[str | None] = mapped_column(String(64), nullable=True)  # Herstellerprofil-id, z. B. "hp"
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)  # wie vom Drucker gemeldet
    secret: Mapped[str] = mapped_column(Text)  # verschlüsseltes JSON
    summary: Mapped[str] = mapped_column(String(255), default="")  # ohne Geheimnisse, für die Anzeige
    notes: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    site: Mapped[Site | None] = relationship()
    customer: Mapped[Customer | None] = relationship()


class Printer(Base):
    """Ein überwachter Drucker mit seinem zuletzt abgefragten Stand."""

    __tablename__ = "printers"
    # gleiche IP-Adresse bei verschiedenen Kunden möglich (getrennte Netze)
    __table_args__ = (UniqueConstraint("customer_id", "host", name="uq_printers_customer_host"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Kunde des Standorts (mitgeführt für schnelles Filtern)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT", name="fk_printers_customer_id"), index=True
    )
    host: Mapped[str] = mapped_column(String(255), index=True)  # IP oder DNS-Name
    # Abfrageweg: None = direkt vom Server, sonst über diesen Sammler im Kundennetz
    collector_id: Mapped[int | None] = mapped_column(
        ForeignKey("collectors.id", ondelete="SET NULL", name="fk_printers_collector_id"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), default="")  # eigener Anzeigename
    location: Mapped[str] = mapped_column(String(255), default="")  # veraltet (Freitext), siehe site/room
    site_id: Mapped[int | None] = mapped_column(
        ForeignKey("sites.id", ondelete="SET NULL"), nullable=True, index=True
    )
    floor: Mapped[str] = mapped_column(String(64), default="")  # Etage
    room: Mapped[str] = mapped_column(String(128), default="")  # Raum
    user_name: Mapped[str] = mapped_column(String(128), default="")  # Nutzer / Abteilung
    snmp_override: Mapped[str | None] = mapped_column(Text, nullable=True)  # verschlüsselt
    # leer = Standard aus den Einstellungen
    snmp_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    low_supply_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)  # leer = Kunde/global
    # Sicherheitsrichtlinie nur für diesen Drucker (sonst Standort, sonst global)
    security_policy_id: Mapped[int | None] = mapped_column(
        ForeignKey("security_policies.id", ondelete="SET NULL", name="fk_printers_security_policy_id"),
        nullable=True,
    )
    security_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    web_override: Mapped[str | None] = mapped_column(Text, nullable=True)  # verschlüsselt
    # Weboberfläche: None = automatisch, "https"/"http" oder eigene Adresse (z. B. https://{host}:8443/)
    web_ui_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    profile_override: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    # --- zuletzt abgefragter Stand (für schnelle Listen ohne JSON-Auswertung)
    last_poll_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reachable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    state: Mapped[str] = mapped_column(String(16), default="unknown")  # ok|warning|error|offline|unknown
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    profile_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    serial: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    mac: Mapped[str | None] = mapped_column(String(32), nullable=True)
    firmware: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sys_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sys_location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # vollständiges Abfrageergebnis

    site: Mapped[Site | None] = relationship()
    customer: Mapped[Customer] = relationship()
    collector: Mapped[Collector | None] = relationship()
    history: Mapped[list[PrinterSnapshot]] = relationship(
        back_populates="printer", cascade="all, delete-orphan", passive_deletes=True
    )


class PrinterSnapshot(Base):
    """Verlauf: in Abständen gespeicherter Stand (Seitenzähler, Füllstände, Zustand)."""

    __tablename__ = "printer_snapshots"
    # Verlauf je Drucker nach Zeit – ohne ihn müsste die Datenbank jeden Abruf neu sortieren
    __table_args__ = (Index("ix_printer_snapshots_printer_taken", "printer_id", "taken_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    printer_id: Mapped[int] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"), index=True)
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    state: Mapped[str] = mapped_column(String(16))
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_count_mono: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_count_color: Mapped[int | None] = mapped_column(Integer, nullable=True)
    supplies: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [{description, color, percent}]

    printer: Mapped[Printer] = relationship(back_populates="history")


class FirmwareTarget(Base):
    """Referenz-Firmware je Modell: die neueste Version, die dem Betreiber vorliegt."""

    __tablename__ = "firmware_targets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    model: Mapped[str] = mapped_column(String(255), unique=True, index=True)  # wie vom Drucker gemeldet
    vendor: Mapped[str] = mapped_column(String(128), default="")
    version: Mapped[str] = mapped_column(String(128))
    released_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    compare: Mapped[str] = mapped_column(String(16), default="natural")  # natural | exact
    notes: Mapped[str] = mapped_column(Text, default="")
    # optional abgelegte Firmware-Datei (z. B. Hersteller-Updater) unter data/firmware/<id>/
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str] = mapped_column(String(64), default="")


class AppSetting(Base):
    """In der Weboberfläche geänderte Einstellungen (überschreiben die Startwerte aus config.yaml)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str] = mapped_column(String(64), default="")


class SupplyPart(Base):
    """Bestellnummer je Kunde, Modell und Verbrauchsmaterial (überschreibt die automatisch erkannte).

    Kunden haben eigene Bestände/Lieferanten. Ohne Kunde = gemeinsame Vorgabe (Oberadmin), die
    gilt, wo ein Kunde nichts Eigenes hinterlegt hat.
    """

    __tablename__ = "supply_parts"
    __table_args__ = (
        UniqueConstraint("customer_id", "model", "supply", name="uq_supply_parts_customer_model_supply"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int | None] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE", name="fk_supply_parts_customer_id"),
        nullable=True,
        index=True,
    )
    model: Mapped[str] = mapped_column(String(255))
    supply: Mapped[str] = mapped_column(String(255))  # Bezeichnung laut Drucker
    part_number: Mapped[str] = mapped_column(String(128))
    notes: Mapped[str] = mapped_column(Text, default="")  # z. B. Lieferant, Preis
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str] = mapped_column(String(64), default="")


class SupplyOrder(Base):
    """'Bestellt'-Markierung für ein Verbrauchsmaterial; entfällt automatisch nach dem Wechsel."""

    __tablename__ = "supply_orders"
    __table_args__ = (UniqueConstraint("printer_id", "supply_index", name="uq_supply_orders_printer_supply"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    printer_id: Mapped[int] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"), index=True)
    supply_index: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(String(255), default="")
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ordered_by: Mapped[str] = mapped_column(String(64), default="")
    note: Mapped[str] = mapped_column(Text, default="")


class SecurityPolicy(Base):
    """Sicherheitsrichtlinie: Liste von Regeln (Prüfung + Parameter + Schweregrad)."""

    __tablename__ = "security_policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # leer = gemeinsame Richtlinie (pflegt der Oberadmin), sonst eigene Richtlinie eines Kunden
    customer_id: Mapped[int | None] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE", name="fk_security_policies_customer_id"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    rules: Mapped[list] = mapped_column(JSON, default=list)  # [{id, check, params, severity, label}]
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)  # globale Richtlinie
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str] = mapped_column(String(64), default="")


class SecurityResult(Base):
    """Letztes Prüfergebnis je Drucker und Regel."""

    __tablename__ = "security_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    printer_id: Mapped[int] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"), index=True)
    policy_id: Mapped[int | None] = mapped_column(
        ForeignKey("security_policies.id", ondelete="SET NULL"), nullable=True
    )
    rule_id: Mapped[str] = mapped_column(String(64))
    check: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))  # pass | fail | unknown
    detail: Mapped[str] = mapped_column(Text, default="")
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NotificationRecipient(Base):
    """E-Mail-Empfänger. Ebene: global (kein Kunde/Drucker), je Kunde oder je Drucker."""

    __tablename__ = "notification_recipients"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int | None] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE", name="fk_notification_recipients_customer_id"),
        nullable=True,
        index=True,
    )
    printer_id: Mapped[int | None] = mapped_column(
        ForeignKey("printers.id", ondelete="CASCADE", name="fk_notification_recipients_printer_id"),
        nullable=True,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(128), default="")
    events: Mapped[list] = mapped_column(JSON, default=list)  # Ereignisarten, siehe notifications/kinds.py
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_by: Mapped[str] = mapped_column(String(64), default="")


class NotificationState(Base):
    """Gerade bestehende Zustände je Drucker (z. B. „Cyan niedrig“) – gemeldet wird nur der Wechsel."""

    __tablename__ = "notification_states"
    __table_args__ = (UniqueConstraint("printer_id", "key", name="uq_notification_states_printer_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    printer_id: Mapped[int] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(255))
    since: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NotificationEvent(Base):
    """Ein gemeldetes Ereignis (Protokoll); die Zustellung je Empfänger steht in NotificationDelivery."""

    __tablename__ = "notification_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    customer_id: Mapped[int | None] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE", name="fk_notification_events_customer_id"),
        nullable=True,
        index=True,
    )
    printer_id: Mapped[int | None] = mapped_column(
        ForeignKey("printers.id", ondelete="SET NULL", name="fk_notification_events_printer_id"),
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(255))
    detail: Mapped[str] = mapped_column(Text, default="")
    printer_label: Mapped[str] = mapped_column(String(255), default="")  # bleibt, falls Drucker gelöscht

    deliveries: Mapped[list[NotificationDelivery]] = relationship(
        back_populates="event", cascade="all, delete-orphan", passive_deletes=True
    )


class NotificationDelivery(Base):
    """Zustellung eines Ereignisses an eine Adresse (gebündelt je Adresse versendet)."""

    __tablename__ = "notification_deliveries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("notification_events.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(255), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | sent | failed | skipped
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_try_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")

    event: Mapped[NotificationEvent] = relationship(back_populates="deliveries")


class DiscoveryRange(Base):
    """Netzbereich für die Druckersuche – gehört zu einem Kunden, Funde landen am Standort."""

    __tablename__ = "discovery_ranges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE", name="fk_discovery_ranges_customer_id"), index=True
    )
    site_id: Mapped[int | None] = mapped_column(
        ForeignKey("sites.id", ondelete="SET NULL", name="fk_discovery_ranges_site_id"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(128), default="")
    network: Mapped[str] = mapped_column(String(255))  # CIDR oder Von-Bis, mehrere durch Komma
    collector_id: Mapped[int | None] = mapped_column(  # None = Suche vom Server aus
        ForeignKey("collectors.id", ondelete="SET NULL", name="fk_discovery_ranges_collector_id"),
        nullable=True,
    )
    exclude: Mapped[str] = mapped_column(Text, default="")  # Adressen/Bereiche, die nie abgefragt werden
    interval_hours: Mapped[int] = mapped_column(Integer, default=0)  # 0 = nur manuell
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # Zusammenfassung des letzten Laufs

    site: Mapped[Site | None] = relationship()
    customer: Mapped[Customer] = relationship()


class DiscoveryFinding(Base):
    """Bei der Suche gefundenes Gerät."""

    __tablename__ = "discovery_findings"
    __table_args__ = (UniqueConstraint("customer_id", "host", name="uq_discovery_findings_customer_host"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE", name="fk_discovery_findings_customer_id"), index=True
    )
    range_id: Mapped[int | None] = mapped_column(
        ForeignKey("discovery_ranges.id", ondelete="SET NULL", name="fk_discovery_findings_range_id"),
        nullable=True,
    )
    host: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="new")  # new | known | ignored | adopted
    printer_id: Mapped[int | None] = mapped_column(
        ForeignKey("printers.id", ondelete="SET NULL", name="fk_discovery_findings_printer_id"), nullable=True
    )
    profile_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    vendor: Mapped[str | None] = mapped_column(String(128), nullable=True)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    serial: Mapped[str | None] = mapped_column(String(128), nullable=True)
    mac: Mapped[str | None] = mapped_column(String(32), nullable=True)
    firmware: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sys_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sys_location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    snmp_summary: Mapped[str] = mapped_column(String(255), default="")  # womit er geantwortet hat
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Collector(Base):
    """Sammler im Kundennetz (z. B. Raspberry Pi). Meldet sich nur ausgehend beim Server.

    Kopplung über einen Einmal-Code; danach eigener Schlüssel (nur als Hash gespeichert),
    jederzeit sperrbar. Gehört fest zu einem Kunden – Lieferungen für andere Kunden werden
    abgewiesen.
    """

    __tablename__ = "collectors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE", name="fk_collectors_customer_id"), index=True
    )
    site_id: Mapped[int | None] = mapped_column(
        ForeignKey("sites.id", ondelete="SET NULL", name="fk_collectors_site_id"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(128))
    notes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | active | revoked
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    pairing_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    pairing_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    enrolled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    ca_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )  # Prüfsumme der CA-Liste des Sammlers
    server_url: Mapped[str | None] = mapped_column(String(255), nullable=True)  # Adresse laut Sammler
    # Client-Zertifikat (mTLS): aktueller Fingerabdruck und der vorige (Übergang beim Erneuern)
    cert_fingerprint: Mapped[str | None] = mapped_column(String(128), nullable=True)
    cert_fingerprint_prev: Mapped[str | None] = mapped_column(String(128), nullable=True)
    offline_notified: Mapped[bool] = mapped_column(Boolean, default=False)  # Ausfall bereits gemeldet
    # Aktualisierung: gemeldeter Code-Stand, Update-Dienst vorhanden, angeforderter Stand, Ergebnis
    commit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    updater: Mapped[bool] = mapped_column(Boolean, default=False)
    update_target: Mapped[str | None] = mapped_column(String(40), nullable=True)
    update_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    update_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # vom Server angefordert: sofort abfragen bzw. suchen (Drucker- bzw. Bereichs-ids)
    poll_requests: Mapped[list] = mapped_column(JSON, default=list)
    scan_requests: Mapped[list] = mapped_column(JSON, default=list)
    security_requests: Mapped[list] = mapped_column(JSON, default=list)  # Sicherheitsprüfung (Drucker-ids)

    customer: Mapped[Customer] = relationship()
    site: Mapped[Site | None] = relationship()


class Certificate(Base):
    """Von der eigenen CA ausgestelltes Zertifikat – oder die CA selbst (kind="ca")."""

    __tablename__ = "certificates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)  # ca | server | custom | collector
    # active | superseded | revoked; bei der CA zusätzlich pending (neue CA, verteilt, signiert noch
    # nicht), previous (alte CA nach dem Umschalten, noch vertraut), retired, discarded
    status: Mapped[str] = mapped_column(String(16), default="active")
    common_name: Mapped[str] = mapped_column(String(255))
    sans: Mapped[list] = mapped_column(JSON, default=list)
    serial: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(128))
    not_before: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    not_after: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cert_pem: Mapped[str] = mapped_column(Text)
    # privater Schlüssel verschlüsselt (SecretBox) – nur für CA und Serverzertifikat gespeichert;
    # Schlüssel weiterer Zertifikate werden nur einmal beim Ausstellen ausgegeben
    key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    collector_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # kind=collector


# ---------------------------------------------------------------- Mehrere Server-Prozesse
# Zustand, den alle Prozesse des Servers teilen müssen (früher nur im Arbeitsspeicher).


class AuthChallenge(Base):
    """Zwischenschritt der Anmeldung (Kennwort richtig, Code aus der App fehlt noch)."""

    __tablename__ = "auth_challenges"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class RateLimit(Base):
    """Gleitendes Fenster je Schlüssel: Anmeldeversuche, Sammler-Anfragen, Zertifikate."""

    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    hits: Mapped[list] = mapped_column(JSON, default=list)  # Zeitpunkte (Unix-Sekunden)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class SnmpWalkJob(Base):
    """Auftrag „SNMP-Rohwerte auslesen“ (direkt oder über einen Sammler), einige Stunden aufbewahrt."""

    __tablename__ = "snmp_walk_jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    printer_id: Mapped[int] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"), index=True)
    collector_id: Mapped[int | None] = mapped_column(
        ForeignKey("collectors.id", ondelete="CASCADE"), nullable=True, index=True
    )
    host: Mapped[str] = mapped_column(String(255))
    root: Mapped[str] = mapped_column(String(255))
    requested_by: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|sent|running|done|error
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    lines: Mapped[str] = mapped_column(Text, default="")  # Werte im snmprec-Format
    count: Mapped[int] = mapped_column(Integer, default=0)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ClusterStatus(Base):
    """Laufzeitstatus der Hintergrunddienste (letzter Abfragezyklus, Fortschritt einer Suche …),
    geschrieben vom leitenden Prozess, gelesen von allen."""

    __tablename__ = "cluster_status"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
