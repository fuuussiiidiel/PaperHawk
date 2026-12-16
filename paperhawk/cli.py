"""Kommandozeile: paperhawk probe | walk | profiles …"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from paperhawk import __version__
from paperhawk.config import Settings, load_settings
from paperhawk.plugins import available_plugins
from paperhawk.profiles import ProbeResult, ProfileRegistry, parse_profile
from paperhawk.profiles.engine import identify, probe
from paperhawk.snmp import SnmpError, SnmpSource, snmprec
from paperhawk.snmp.anonymize import anonymize
from paperhawk.snmp.client import PysnmpClient

app = typer.Typer(
    help="PaperHawk – herstellerübergreifendes Drucker-Monitoring per SNMP (nur lesend).",
    no_args_is_help=True,
    add_completion=False,
)
profiles_app = typer.Typer(help="Profile anzeigen und prüfen.", no_args_is_help=True)
app.add_typer(profiles_app, name="profiles")
users_app = typer.Typer(help="Benutzer der Weboberfläche verwalten (Notfallzugang).", no_args_is_help=True)
app.add_typer(users_app, name="users")
collector_app = typer.Typer(help="Sammler im Kundennetz (z. B. Raspberry Pi).", no_args_is_help=True)
app.add_typer(collector_app, name="collector")

console = Console(emoji=False)  # sonst werden z. B. „:CD:“ in Fingerabdrücken zu Emojis

ConfigOpt = Annotated[Path | None, typer.Option("--config", help="Pfad zur config.yaml")]
CommunityOpt = Annotated[str | None, typer.Option("--community", "-c", help="SNMP-Community (v2c)")]
PortOpt = Annotated[int | None, typer.Option("--port", help="SNMP-Port")]
TimeoutOpt = Annotated[float | None, typer.Option("--timeout", "-t", help="Timeout je Anfrage in Sekunden")]
RetriesOpt = Annotated[int | None, typer.Option("--retries", "-r", help="Wiederholungen")]

STATE_STYLE = {"ok": "green", "warning": "yellow", "error": "red", "unknown": "grey50"}
STATE_TEXT = {"ok": "OK", "warning": "Warnung", "error": "Fehler", "unknown": "unbekannt"}
SUPPLY_STATE_TEXT = {
    "ok": "",
    "low": "niedrig",
    "empty": "leer",
    "some_remaining": "noch etwas vorhanden",
    "unknown": "unbekannt",
}
COLOR_STYLE = {
    "black": "white",
    "cyan": "cyan",
    "magenta": "magenta",
    "yellow": "yellow",
}


# ------------------------------------------------------------------ Hilfsfunktionen
def _settings(config: Path | None) -> Settings:
    try:
        return load_settings(config)
    except (OSError, ValueError) as exc:
        console.print(f"[red]Konfiguration fehlerhaft:[/red] {exc}")
        raise typer.Exit(2) from exc


def _registry(settings: Settings, show_errors: bool = True) -> ProfileRegistry:
    registry = ProfileRegistry.load(
        settings.builtin_profiles_dir,
        settings.profiles.custom_dir,
        known_plugins=available_plugins().keys(),
    )
    if show_errors:
        for error in registry.errors:
            console.print(f"[yellow]Profil übersprungen:[/yellow] {error}")
    return registry


def _client(
    settings: Settings, host: str, community: str | None, port, timeout, retries, v3: dict | None = None
) -> PysnmpClient:
    try:
        credentials = settings.snmp.credentials(community)
        if v3:
            from pydantic import SecretStr

            from paperhawk.snmp.credentials import SnmpV3

            credentials = SnmpV3(
                user=v3["user"],
                auth_protocol=v3["auth_protocol"],
                auth_password=SecretStr(v3["auth_password"]) if v3["auth_password"] else None,
                priv_protocol=v3["priv_protocol"],
                priv_password=SecretStr(v3["priv_password"]) if v3["priv_password"] else None,
                context=v3["context"] or "",
            )
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(2) from exc
    return PysnmpClient(host, credentials, settings.snmp.options(port=port, timeout=timeout, retries=retries))


V3UserOpt = Annotated[
    str | None,
    typer.Option("--v3-user", help="SNMPv3 statt Community: Benutzer (Kennwörter werden abgefragt)"),
]
AuthProtoOpt = Annotated[str, typer.Option("--auth-protocol", help="SNMPv3: SHA (=SHA-1), SHA256, … , MD5")]
PrivProtoOpt = Annotated[str, typer.Option("--priv-protocol", help="SNMPv3: AES (=AES-128), AES256, … , DES")]
ContextOpt = Annotated[
    str, typer.Option("--context", help="SNMPv3: Kontextname, z. B. Jetdirect (Standard: leer)")
]


def _v3_from_options(user: str | None, auth_protocol: str, priv_protocol: str, context: str) -> dict | None:
    if not user:
        return None
    auth = typer.prompt("Auth-Kennwort (leer = ohne)", default="", hide_input=True, show_default=False)
    priv = (
        typer.prompt("Priv-Kennwort (leer = ohne)", default="", hide_input=True, show_default=False)
        if auth
        else ""
    )
    return {
        "user": user,
        "auth_protocol": auth_protocol.upper(),
        "auth_password": auth,
        "priv_protocol": priv_protocol.upper(),
        "priv_password": priv,
        "context": context,
    }


def _format_value(value: Any, unit: str | None = None) -> str:
    if value is None:
        return "–"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else "keine"
    if isinstance(value, dict):
        return ", ".join(f"{k}: {v}" for k, v in value.items())
    if unit == "s" and isinstance(value, (int, float)):
        seconds = int(value)
        days, rest = divmod(seconds, 86400)
        hours, rest = divmod(rest, 3600)
        return f"{days} T {hours:02d}:{rest // 60:02d} h"
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}".replace(",", ".") + (f" {unit}" if unit else "")
    return f"{value}" + (f" {unit}" if unit else "")


def _bar(percent: int | None, state: str, width: int = 20) -> Text:
    if percent is None:
        return Text(SUPPLY_STATE_TEXT.get(state, "unbekannt"), style="grey50")
    filled = round(percent / 100 * width)
    style = {"ok": "green", "low": "yellow", "empty": "red"}.get(state, "white")
    text = Text("█" * filled, style=style)
    text.append("░" * (width - filled), style="grey30")
    text.append(f" {percent:>3} %", style=style)
    return text


def print_result(result: ProbeResult) -> None:
    state = result.value("overall_state", "unknown") if result.reachable else "error"
    title = Text(f"{result.host}  ", style="bold")
    title.append(
        STATE_TEXT.get(state, state) if result.reachable else "nicht erreichbar",
        style=f"bold {STATE_STYLE.get(state, 'white')}",
    )
    info = Table.grid(padding=(0, 2))
    info.add_column(style="grey62")
    info.add_column()
    info.add_row("Profil", f"{result.profile_name or '–'} ({' → '.join(result.profile_chain) or '–'})")
    info.add_row("sysObjectID", result.sys_object_id or "–")
    if result.web_ui_url:
        info.add_row("Weboberfläche", result.web_ui_url)
    info.add_row("Abfragedauer", f"{result.duration_ms} ms")
    console.print(Panel(info, title=title, title_align="left", border_style=STATE_STYLE.get(state, "white")))

    if result.metrics:
        metrics = Table(title="Werte", title_justify="left", show_header=True, header_style="bold")
        metrics.add_column("Wert")
        metrics.add_column("Inhalt", overflow="fold")
        for name, metric in result.metrics.items():
            if name == "overall_state":
                continue
            if metric.error:
                metrics.add_row(metric.label, Text(f"Fehler: {metric.error}", style="red"))
            else:
                style = "grey50" if metric.value is None else ""
                if name == "error_state" and metric.value:
                    style = "yellow"
                metrics.add_row(metric.label, Text(_format_value(metric.value, metric.unit), style=style))
        console.print(metrics)

    supplies = result.tables.get("supplies")
    if supplies:
        table = Table(title="Verbrauchsmaterial", title_justify="left", header_style="bold")
        table.add_column("Bezeichnung")
        table.add_column("Art")
        table.add_column("Farbe")
        table.add_column("Füllstand")
        for row in supplies:
            color = row.get("color") or ""
            table.add_row(
                str(row.get("description") or "–"),
                str(row.get("type") or "–"),
                Text(color, style=COLOR_STYLE.get(color.lower(), "")),
                _bar(row.get("percent"), row.get("state", "unknown")),
            )
        console.print(table)

    for name, rows in result.tables.items():
        if name in ("supplies", "colorants") or not rows:
            continue
        table = Table(title=result.table_labels.get(name, name), title_justify="left", header_style="bold")
        columns = [c for c in rows[0] if not c.endswith("_raw")]
        for column in columns:
            table.add_column(column)
        for row in rows:
            table.add_row(*(_format_value(row.get(c)) for c in columns))
        console.print(table)

    for error in result.errors:
        console.print(f"[yellow]Hinweis:[/yellow] {error}")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "geraet"


# ------------------------------------------------------------------ Befehle
@app.command("probe")
def probe_cmd(
    host: Annotated[str, typer.Argument(help="IP-Adresse oder Hostname des Druckers")],
    profile: Annotated[str | None, typer.Option("--profile", "-p", help="Profil erzwingen (id)")] = None,
    from_file: Annotated[
        Path | None, typer.Option("--from-file", "-f", help="Aufzeichnung (.snmprec) statt Gerät abfragen")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Ausgabe als JSON")] = False,
    community: CommunityOpt = None,
    port: PortOpt = None,
    timeout: TimeoutOpt = None,
    retries: RetriesOpt = None,
    v3_user: V3UserOpt = None,
    auth_protocol: AuthProtoOpt = "SHA",
    priv_protocol: PrivProtoOpt = "AES",
    context: ContextOpt = "",
    config: ConfigOpt = None,
) -> None:
    """Fragt einen einzelnen Drucker ab und zeigt alle Werte übersichtlich an."""
    settings = _settings(config)
    registry = _registry(settings, show_errors=not as_json)
    v3 = _v3_from_options(v3_user, auth_protocol, priv_protocol, context)

    async def run() -> ProbeResult:
        source: SnmpSource
        if from_file:
            source = snmprec.RecordedSource.from_file(from_file)
        else:
            source = _client(settings, host, community, port, timeout, retries, v3)
        try:
            return await probe(source, registry, host, profile_id=profile)
        finally:
            await source.close()

    result = asyncio.run(run())
    if as_json:
        print(json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False))
    else:
        print_result(result)
    if not result.reachable:
        raise typer.Exit(1)


@app.command("walk")
def walk_cmd(
    host: Annotated[str, typer.Argument(help="IP-Adresse oder Hostname des Druckers")],
    output: Annotated[Path | None, typer.Option("--output", "-o", help="Zieldatei (.snmprec)")] = None,
    root: Annotated[
        list[str] | None, typer.Option("--root", help="Teilbaum (mehrfach möglich), Standard: alles")
    ] = None,
    anonymize_data: Annotated[
        bool, typer.Option("--anonymize/--no-anonymize", help="Hostname, Seriennummern, MAC/IP ersetzen")
    ] = True,
    community: CommunityOpt = None,
    port: PortOpt = None,
    timeout: TimeoutOpt = None,
    retries: RetriesOpt = None,
    v3_user: V3UserOpt = None,
    auth_protocol: AuthProtoOpt = "SHA",
    priv_protocol: PrivProtoOpt = "AES",
    context: ContextOpt = "",
    config: ConfigOpt = None,
) -> None:
    """Zeichnet alle SNMP-Werte eines Druckers auf (für Profilentwicklung und Test-Fixtures)."""
    settings = _settings(config)
    roots = root or ["1.3.6.1"]
    v3 = _v3_from_options(v3_user, auth_protocol, priv_protocol, context)

    async def run() -> tuple[dict, str | None, str | None]:
        client = _client(settings, host, community, port, timeout, retries, v3)
        try:
            sys_object_id, sys_descr = await identify(client)
            data: dict = {}
            with console.status("Lese Werte …") as status:
                for r in roots:
                    status.update(f"Lese {r} …")
                    data.update(await client.walk(r))
            return data, sys_object_id, sys_descr
        finally:
            await client.close()

    try:
        data, sys_object_id, sys_descr = asyncio.run(run())
    except SnmpError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc

    if anonymize_data:
        data = anonymize(data, host=host)
        # Dateiname und Kopfzeile nur aus den anonymisierten Daten bilden
        anon_descr = data.get("1.3.6.1.2.1.1.1.0")
        sys_descr = (
            anon_descr.value.decode("utf-8", "replace")
            if anon_descr and isinstance(anon_descr.value, bytes)
            else None
        )
    model_value = data.get("1.3.6.1.2.1.25.3.2.1.3.1")
    model = (
        model_value.value.decode("utf-8", "replace")
        if model_value and isinstance(model_value.value, bytes)
        else None
    )
    if output is None:
        settings.recordings_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        name = _slug(model or sys_descr or "geraet")
        if not anonymize_data:
            name = f"{_slug(host)}-{name}"
        output = settings.recordings_dir / f"{name}-{stamp}.snmprec"
    output.parent.mkdir(parents=True, exist_ok=True)
    header = [
        f"PaperHawk {__version__} – SNMP-Aufzeichnung vom {datetime.now():%Y-%m-%d %H:%M}",
        f"sysObjectID: {sys_object_id}",
        f"Modell: {model or '-'}",
        "anonymisiert: " + ("ja – trotzdem vor dem Einchecken prüfen!" if anonymize_data else "NEIN"),
    ]
    snmprec.dump(data, output, header=header)
    console.print(f"[green]{len(data)} Werte gespeichert:[/green] {output}")
    if not anonymize_data:
        console.print("[yellow]Achtung: nicht anonymisiert – so nicht ins Repository übernehmen![/yellow]")


@profiles_app.command("list")
def profiles_list(config: ConfigOpt = None) -> None:
    """Listet alle geladenen Profile und fehlerhafte Profile."""
    settings = _settings(config)
    registry = _registry(settings, show_errors=False)
    table = Table(header_style="bold")
    for column in ("id", "Name", "erbt von", "Priorität", "Erkennung", "Herkunft", "aktiv"):
        table.add_column(column)
    for profile in sorted(registry.profiles.values(), key=lambda p: (len(p.chain), p.id)):
        det = profile.detect
        detect_text = "–"
        if det:
            parts = list(det.sysObjectID_prefix) + [f'"{w}"' for w in det.sysDescr_contains]
            detect_text = "Rückfall" if det.fallback and not parts else ", ".join(parts)
        table.add_row(
            profile.id,
            profile.name,
            profile.chain[1] if len(profile.chain) > 1 else "–",
            str(profile.priority),
            detect_text,
            profile.origin,
            "ja" if profile.enabled else "nein",
        )
    console.print(table)
    console.print(f"Mitgeliefert: {settings.builtin_profiles_dir}")
    console.print(f"Eigene:       {settings.profiles.custom_dir}")
    for error in registry.errors:
        console.print(f"[red]Fehlerhaft:[/red] {error}")
    if registry.errors:
        raise typer.Exit(1)


@profiles_app.command("check")
def profiles_check(
    files: Annotated[list[Path], typer.Argument(help="Profildatei(en) zum Prüfen")],
    config: ConfigOpt = None,
) -> None:
    """Prüft Profildateien gegen das Schema und die vorhandenen Basisprofile."""
    settings = _settings(config)
    registry = _registry(settings, show_errors=False)
    plugins = available_plugins()
    failed = False
    for file in files:
        try:
            spec = parse_profile(file.read_text(encoding="utf-8"), str(file))
        except (OSError, ValueError) as exc:
            console.print(f"[red]✗ {file}:[/red] {exc}")
            failed = True
            continue
        problems = []
        if spec.extends and spec.extends not in registry.profiles and spec.extends != spec.id:
            problems.append(f"Basisprofil '{spec.extends}' nicht vorhanden")
        problems += [f"Plugin '{p}' unbekannt" for p in spec.plugins if p not in plugins]
        if problems:
            console.print(f"[red]✗ {file}:[/red] " + "; ".join(problems))
            failed = True
        else:
            console.print(f"[green]✓ {file}[/green] ({spec.id}: {spec.name})")
    if failed:
        raise typer.Exit(1)


@profiles_app.command("show")
def profiles_show(
    profile_id: Annotated[str, typer.Argument(help="Profil-id")],
    config: ConfigOpt = None,
) -> None:
    """Zeigt ein Profil mit aufgelöster Vererbung."""
    import yaml

    settings = _settings(config)
    registry = _registry(settings)
    profile = registry.get(profile_id)
    if profile is None:
        console.print(f"[red]Profil '{profile_id}' nicht gefunden[/red]")
        raise typer.Exit(1)
    data = profile.model_dump(mode="json", exclude_none=True)
    console.print(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))


@app.command("serve")
def serve_cmd(
    host: Annotated[str | None, typer.Option("--host", help="Adresse (Standard aus config.yaml)")] = None,
    port: Annotated[int | None, typer.Option("--port", help="Port (Standard 8089)")] = None,
    config: ConfigOpt = None,
) -> None:
    """Startet Weboberfläche und REST-API."""
    import os

    import uvicorn

    from paperhawk.logsetup import configure_server_logging

    configure_server_logging()
    if config:  # die Server-Prozesse lesen die Konfiguration selbst
        os.environ["PAPERHAWK_CONFIG"] = str(Path(config).resolve())
    settings = _settings(config)
    workers = settings.web.worker_count()
    typer.echo(f"PaperHawk startet mit {workers} Server-Prozess(en)")
    # mehrere Prozesse nutzen alle Prozessorkerne; Hintergrunddienste laufen nur in einem
    # (paperhawk/web/cluster.py), HTTPS teilen sich alle (SO_REUSEPORT)
    uvicorn.run(
        "paperhawk.web.app:server_app",
        factory=True,
        workers=workers,
        host=host or settings.web.host,
        port=port or settings.web.port,
        proxy_headers=True,
        log_level="info",
    )


def _db(settings: Settings):
    from paperhawk.db import Database

    db = Database.for_settings(settings)
    db.migrate(backup_dir=Path(settings.data_dir).parent / "backups")
    return db


def _local(value) -> str:
    """UTC-Zeitpunkt aus der Datenbank in Ortszeit anzeigen."""
    from datetime import UTC

    if value is None:
        return "–"
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return f"{value.astimezone():%d.%m.%Y %H:%M}"


@users_app.command("list")
def users_list(config: ConfigOpt = None) -> None:
    """Listet alle Benutzer."""
    from sqlalchemy import select

    from paperhawk.db.models import User

    db = _db(_settings(config))
    table = Table(header_style="bold")
    for column in ("Benutzer", "Name", "Rolle", "aktiv", "letzte Anmeldung"):
        table.add_column(column)
    with db.session() as session:
        for user in session.scalars(select(User).order_by(User.username)):
            table.add_row(
                user.username,
                user.display_name,
                user.role,
                "ja" if user.is_active else "nein",
                _local(user.last_login_at),
            )
    console.print(table)


@users_app.command("reset-2fa")
def users_reset_two_factor(
    username: Annotated[str, typer.Argument(help="Benutzername")],
    config: ConfigOpt = None,
) -> None:
    """Notfall: Zwei-Faktor-Anmeldung eines Benutzers zurücksetzen (z. B. Handy verloren)."""
    from sqlalchemy import select

    from paperhawk.db.models import User
    from paperhawk.web.security import end_all_sessions
    from paperhawk.web.twofactor import disable

    db = _db(_settings(config))
    with db.transaction() as session:
        user = session.scalar(select(User).where(User.username == username.strip().lower()))
        if user is None:
            console.print(f"[red]Benutzer '{username}' nicht gefunden.[/red]")
            raise typer.Exit(1)
        disable(user)
        end_all_sessions(session, user.id)
    console.print(
        f"[green]Zwei-Faktor-Anmeldung von '{username}' zurückgesetzt.[/green] Bei Pflicht wird sie "
        "bei der nächsten Anmeldung neu eingerichtet."
    )


@users_app.command("reset-password")
def users_reset_password(
    username: Annotated[str, typer.Argument(help="Benutzername")],
    make_admin: Annotated[bool, typer.Option("--admin", help="zusätzlich Oberadmin + aktiv setzen")] = False,
    config: ConfigOpt = None,
) -> None:
    """Setzt das Kennwort eines Benutzers neu (z. B. wenn der Admin sein Kennwort vergessen hat)."""
    from sqlalchemy import select

    from paperhawk.db.models import Role, User
    from paperhawk.web.security import MIN_PASSWORD_LENGTH, end_all_sessions, hash_password

    db = _db(_settings(config))
    password = typer.prompt("Neues Kennwort", hide_input=True, confirmation_prompt="Wiederholen")
    if len(password) < MIN_PASSWORD_LENGTH:
        console.print(f"[red]Mindestens {MIN_PASSWORD_LENGTH} Zeichen.[/red]")
        raise typer.Exit(1)
    with db.transaction() as session:
        user = session.scalar(select(User).where(User.username == username.lower()))
        if user is None:
            user = User(username=username.lower(), display_name=username, role=Role.SUPERADMIN)
            session.add(user)
            console.print(f"Benutzer '{username}' wird neu angelegt.")
        user.password_hash = hash_password(password)
        if make_admin:
            user.role = Role.SUPERADMIN
            user.is_active = True
        session.flush()
        end_all_sessions(session, user.id)
    console.print(f"[green]Kennwort für '{username}' gesetzt.[/green]")


@app.command("http-allow")
def http_allow(config: ConfigOpt = None) -> None:
    """Notfall: Umleitung auf HTTPS und HSTS ausschalten – die Weboberfläche ist danach wieder über
    http://<server>:8089 erreichbar (z. B. bei einem Zertifikatsproblem)."""
    from sqlalchemy import text

    from paperhawk.pki.service import load_tls, save_tls
    from paperhawk.web.cluster import CHANNEL

    db = _db(_settings(config))
    with db.transaction() as session:
        tls = load_tls(session)
        save_tls(session, tls.model_copy(update={"redirect_http": False, "hsts": False}), "Kommandozeile")
        # laufende Server-Prozesse übernehmen es sofort
        session.execute(text("SELECT pg_notify(:c, 'tls:cli')"), {"c": CHANNEL})
    console.print(
        "[green]Umleitung auf HTTPS und HSTS ausgeschaltet.[/green] Browser, die HSTS schon kennen, "
        "rufen die Seite trotzdem bis zum Ablauf per HTTPS auf – dort ggf. den Verlauf/die "
        "Website-Daten für diesen Server löschen."
    )


@app.command("version")
def version_cmd() -> None:
    """Zeigt die Version."""
    console.print(f"PaperHawk {__version__}")


# ---------------------------------------------------------------- Sammler
CollectorDir = Annotated[
    Path,
    typer.Option(
        "--dir", envvar="PAPERHAWK_COLLECTOR_DIR", help="Ordner für Schlüssel und Profile des Sammlers"
    ),
]


@collector_app.command("enroll")
def collector_enroll(
    server: Annotated[
        str,
        typer.Option("--server", help="Adresse des PaperHawk-Servers, z. B. https://paperhawk.example.org"),
    ],
    code: Annotated[str, typer.Option("--code", help="Kopplungscode aus PaperHawk (System → Sammler)")],
    ca_file: Annotated[
        Path | None, typer.Option("--ca-file", help="eigene Zertifizierungsstelle (PEM) für den Server")
    ] = None,
    ca_fingerprint: Annotated[
        str | None,
        typer.Option(
            "--ca-fingerprint", help="SHA-256-Fingerabdruck der PaperHawk-CA (aus System → Sammler)"
        ),
    ] = None,
    allow_http: Annotated[
        bool, typer.Option("--allow-http", help="unverschlüsselt erlauben – nur für Tests im eigenen Netz")
    ] = False,
    directory: CollectorDir = Path("/var/lib/paperhawk-collector"),
) -> None:
    """Sammler einmalig mit dem Server koppeln (Einmal-Code gegen dauerhaften Schlüssel)."""
    from paperhawk.collector.client import (
        CollectorError,
        check_server_url,
        enroll,
        fetch_pinned_ca,
        make_http,
    )

    try:
        url = check_server_url(server, allow_http)
        if ca_fingerprint and url.startswith("https://"):
            ca_file = Path(fetch_pinned_ca(url, ca_fingerprint, directory))
            console.print("[green]CA-Zertifikat geprüft[/green] – Fingerabdruck stimmt.")
        with make_http(url, str(ca_file) if ca_file else None) as http:
            # dabei entsteht der Schlüssel des Client-Zertifikats (mTLS) – er verlässt den Sammler nie
            state = enroll(http, code, str(ca_file) if ca_file else None, url, directory)
        path = state.save(directory)
    except (CollectorError, OSError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    console.print(
        f"[green]Gekoppelt:[/green] „{state.name}“ für {state.customer} – Schlüssel in {path} (Rechte 600)"
    )
    if Path("/.dockerenv").exists():  # im Container: Dauerbetrieb über docker compose
        console.print("Jetzt starten mit: [bold]docker compose up -d[/bold]")
    else:
        console.print("Jetzt starten mit: [bold]paperhawk collector run[/bold]")


@collector_app.command("run")
def collector_run(directory: CollectorDir = Path("/var/lib/paperhawk-collector")) -> None:
    """Dauerbetrieb: Auftrag holen, Drucker abfragen, Netze durchsuchen, Ergebnisse liefern."""
    import asyncio

    from paperhawk.collector.agent import Agent, Reconnect
    from paperhawk.collector.client import (
        CollectorError,
        CollectorState,
        Revoked,
        ServerClient,
        client_cert_files,
        make_http,
        try_server,
    )

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("paperhawk.collector")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # nicht jede Minute zwei Zeilen

    async def main() -> None:
        while True:
            try:
                state = CollectorState.load(directory)  # bei jedem Neustart frisch (evtl. neu gekoppelt)
            except CollectorError as exc:
                log.error("%s", exc)
                await asyncio.sleep(300)
                continue
            log.info("Sammler „%s“ (%s) → %s", state.name, state.customer, state.server)
            with make_http(state.server, state.ca_file, cert=client_cert_files(directory)) as http:
                client = ServerClient(http, state.token, server_url=state.server)
                agent = Agent(
                    client,
                    directory,
                    ca_file=Path(state.ca_file) if state.ca_file else None,
                    server=state.server,
                    server_check=lambda url, s=state: try_server(s, url, directory),
                    long_poll=True,
                    manage_cert=True,
                )
                try:
                    await agent.run_forever()
                except Reconnect:
                    if agent.moved_to:  # neue Server-Adresse geprüft -> dauerhaft merken
                        state.server = agent.moved_to
                        state.save(directory)
                    continue  # Verbindung neu aufbauen (neue CA-Liste bzw. Adresse)
                except Revoked as exc:
                    # nicht sofort neu starten (kein Dauerfeuer) – auf neue Kopplung warten
                    log.error("Vom Server abgewiesen (%s) – nächster Versuch in 10 Minuten.", exc)
                    await asyncio.sleep(600)

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass


@collector_app.command("status")
def collector_status(directory: CollectorDir = Path("/var/lib/paperhawk-collector")) -> None:
    """Verbindung prüfen und Auftrag anzeigen (ohne abzufragen)."""
    from paperhawk.collector.client import (
        CollectorError,
        CollectorState,
        ServerClient,
        client_cert_files,
        make_http,
    )

    try:
        state = CollectorState.load(directory)
        with make_http(state.server, state.ca_file, cert=client_cert_files(directory)) as http:
            cfg = ServerClient(http, state.token).config()
    except (CollectorError, OSError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    console.print(f"[green]Verbunden[/green] mit {state.server} (PaperHawk {cfg['server_version']})")
    console.print(f"Sammler „{state.name}“ für {state.customer}")
    console.print(
        f"{len(cfg['printers'])} Drucker, Abfrage alle {cfg['poll_interval_seconds'] // 60} Minuten"
    )
