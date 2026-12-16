"""Smarthost-Einstellungen und E-Mail-Aufbau/-Versand.

Versand ausschließlich über den eingerichteten Smarthost (SMTP). Das Kennwort liegt
verschlüsselt in der Datenbank (SecretBox), die übrigen Angaben in app_settings.
"""

from __future__ import annotations

import html
import smtplib
import ssl
from dataclasses import dataclass
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from paperhawk.db.models import AppSetting, utcnow
from paperhawk.secrets import SecretBox

SETTING_KEY = "mail"
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class MailConfig(BaseModel):
    enabled: bool = False
    host: str = Field("", max_length=255)
    port: int = Field(587, ge=1, le=65535)
    security: Literal["starttls", "ssl", "none"] = "starttls"
    username: str = Field("", max_length=255)
    from_address: str = Field("", max_length=255)
    from_name: str = Field("PaperHawk", max_length=128)
    verify_tls: bool = True  # Zertifikat des Smarthosts prüfen (nur in Ausnahmefällen abschalten)
    base_url: str = Field("", max_length=255)  # Adresse der Weboberfläche für Links in Mails
    password_enc: str | None = None  # verschlüsselt, nie über die API ausgeben

    @property
    def ready(self) -> bool:
        return self.enabled and bool(self.host and self.from_address)


def load_mail(session: Session) -> MailConfig:
    row = session.get(AppSetting, SETTING_KEY)
    return MailConfig.model_validate(row.value) if row and isinstance(row.value, dict) else MailConfig()


def save_mail(session: Session, config: MailConfig, user: str) -> None:
    row = session.get(AppSetting, SETTING_KEY)
    if row is None:
        row = AppSetting(key=SETTING_KEY, value={})
        session.add(row)
    row.value = config.model_dump()
    row.updated_by = user
    row.updated_at = utcnow()


def password_of(config: MailConfig, box: SecretBox) -> str:
    data = box.decrypt(config.password_enc) if config.password_enc else None
    return (data or {}).get("password", "")


# ---------------------------------------------------------------- Inhalt
@dataclass
class MailItem:
    title: str
    detail: str
    printer: str  # Anzeigename + Ort
    customer: str
    kind: str
    link: str | None
    when: str


def _clean(text: str) -> str:
    """Keine Zeilenumbrüche in Kopfzeilen (Schutz vor Header-Injection)."""
    return " ".join(str(text).split())


def build_message(config: MailConfig, to: str, items: list[MailItem]) -> EmailMessage:
    msg = EmailMessage()
    sender_domain = config.from_address.rsplit("@", 1)[-1]
    msg["From"] = Address(display_name=_clean(config.from_name or "PaperHawk"), addr_spec=config.from_address)
    msg["To"] = to
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender_domain)
    msg["Auto-Submitted"] = "auto-generated"  # keine Abwesenheitsnotizen zurück
    customers = {i.customer for i in items if i.customer}
    if len(items) == 1:
        subject = f"PaperHawk: {items[0].title} – {items[0].printer}"
    else:
        subject = f"PaperHawk: {len(items)} Meldungen" + (
            f" – {next(iter(customers))}" if len(customers) == 1 else ""
        )
    msg["Subject"] = _clean(subject)[:200]

    lines = [
        "Hallo,",
        "",
        "PaperHawk meldet:" if len(items) == 1 else f"PaperHawk meldet {len(items)} Ereignisse:",
        "",
    ]
    for i in items:
        lines.append(f"• {i.title}")
        lines.append(f"  {i.printer}" + (f" ({i.customer})" if i.customer else ""))
        if i.detail:
            lines.append(f"  {i.detail}")
        if i.link:
            lines.append(f"  {i.link}")
        lines.append(f"  {i.when}")
        lines.append("")
    footer = (
        "Diese Nachricht wurde automatisch von PaperHawk versendet. Empfänger und Ereignisse "
        "lassen sich in PaperHawk unter Verwaltung → Benachrichtigungen einstellen."
    )
    lines += ["–", footer]
    msg.set_content("\n".join(lines))

    rows = []
    for i in items:
        printer = html.escape(i.printer)
        if i.link:
            printer = f'<a href="{html.escape(i.link, quote=True)}" style="color:#b45309">{printer}</a>'
        rows.append(
            "<tr>"
            f'<td style="padding:10px 12px;border-bottom:1px solid #eee;vertical-align:top">'
            f'<div style="font-weight:600">{html.escape(i.title)}</div>'
            f'<div style="color:#555">{printer}{" · " + html.escape(i.customer) if i.customer else ""}</div>'
            + (f'<div style="color:#555;margin-top:2px">{html.escape(i.detail)}</div>' if i.detail else "")
            + f'</td><td style="padding:10px 12px;border-bottom:1px solid #eee;color:#777;white-space:nowrap;'
            f'vertical-align:top">{html.escape(i.when)}</td></tr>'
        )
    wrapper = "font-family:system-ui,Segoe UI,Arial,sans-serif;font-size:14px;color:#222;max-width:640px"
    table = "border-collapse:collapse;width:100%;border:1px solid #eee"
    body = (
        f'<div style="{wrapper}">'
        '<div style="font-size:18px;font-weight:700;margin-bottom:12px">PaperHawk</div>'
        f'<table style="{table}">{"".join(rows)}</table>'
        f'<p style="color:#888;font-size:12px;margin-top:16px">{html.escape(footer)}</p></div>'
    )
    msg.add_alternative(body, subtype="html")
    return msg


# ---------------------------------------------------------------- Versand
def tls_context(config: MailConfig) -> ssl.SSLContext:
    context = ssl.create_default_context()
    if not config.verify_tls:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def send_messages(
    config: MailConfig, password: str, messages: list[EmailMessage], timeout: float = 20
) -> None:
    """Versendet über eine Verbindung. Wirft bei Fehlern (smtplib/OSError)."""
    if config.security == "ssl":
        server: smtplib.SMTP = smtplib.SMTP_SSL(
            config.host, config.port, timeout=timeout, context=tls_context(config)
        )
    else:
        server = smtplib.SMTP(config.host, config.port, timeout=timeout)
    try:
        server.ehlo()
        if config.security == "starttls":
            server.starttls(context=tls_context(config))
            server.ehlo()
        if config.username:
            server.login(config.username, password)
        for message in messages:
            server.send_message(message)
    finally:
        try:
            server.quit()
        except Exception:  # pragma: no cover
            server.close()


def describe_error(exc: Exception) -> str:
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "Anmeldung am Smarthost abgelehnt – Benutzer/Kennwort prüfen."
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "Empfängeradresse abgelehnt (Relay für diese Adresse erlaubt?)."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "Absenderadresse abgelehnt."
    if isinstance(exc, ssl.SSLCertVerificationError):
        return "Zertifikat des Smarthosts ungültig oder nicht vertrauenswürdig."
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return (
            "Der Smarthost hat die Verbindung getrennt – oft nach abgelehnter Anmeldung "
            "oder wenn er eine andere Verschlüsselung erwartet."
        )
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return "Der Smarthost unterstützt STARTTLS bzw. die Anmeldung nicht – Verschlüsselung prüfen."
    if isinstance(exc, TimeoutError | ConnectionRefusedError | OSError):
        return f"Smarthost nicht erreichbar ({exc.__class__.__name__}) – Adresse, Port und Firewall prüfen."
    return f"{exc.__class__.__name__}: {exc}"
