"""Vorführsystem für Screenshots: 5 Beispielkunden, simulierte Drucker, 30 Tage Verlauf.

PAPERHAWK_DATABASE_URL=postgresql+psycopg://… python showcase.py seed <datenordner>   – neu aufbauen
PAPERHAWK_DATABASE_URL=postgresql+psycopg://… python showcase.py serve <datenordner>  – Server auf :8090
Achtung: `seed` leert die angegebene Datenbank vollständig.
Alle Daten sind erfunden (Dokumentations-IP-Bereiche 192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24).
"""

import os
import random
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from paperhawk.config import load_settings
from paperhawk.db import Database
from paperhawk.snmp import snmprec
from paperhawk.snmp.snmprec import RecordedSource
from paperhawk.snmp.source import SnmpTimeout
from paperhawk.snmp.source import SnmpValue as V
from paperhawk.web.app import create_app

FIX = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
COLOR = snmprec.load(FIX / "synthetic-color-laser.snmprec")
MONO = snmprec.load(FIX / "synthetic-mono.snmprec")
HP = snmprec.load(FIX / "hp-color-laserjet-mfp-m476dw.snmprec")
H = {"X-PaperHawk-Request": "1"}


def S(text):
    return V(4, text.encode())


def hp_text(text):
    return V(4, b"\x01\x15" + text.encode())


def mac(n):
    return V(4, bytes([0x02, 0x00, 0x5E, 0x10, n // 256, n % 256]))


ERR_NONE, ERR_JAM = b"\x00", b"\x04"  # hrPrinterDetectedErrorState: Papierstau


def common(d, name, serial, n, location, error=ERR_NONE):
    d["1.3.6.1.2.1.1.5.0"] = S(name)
    d["1.3.6.1.2.1.1.6.0"] = S(location)
    d["1.3.6.1.2.1.43.5.1.1.17.1"] = S(serial)
    d["1.3.6.1.2.1.2.2.1.6.2"] = mac(n)
    d["1.3.6.1.2.1.25.3.2.1.5.1"] = V(2, 3 if error != ERR_NONE else 2)
    d["1.3.6.1.2.1.25.3.5.1.1.1"] = V(2, 5 if error != ERR_NONE else 3)
    d["1.3.6.1.2.1.25.3.5.1.2.1"] = V(4, error)


def hp_m476(name, serial, n, location, levels, mono, color, fw="20230115", error=ERR_NONE):
    d = dict(HP)
    common(d, name, serial, n, location, error)
    d["1.3.6.1.2.1.1.1.0"] = S(f"HP ETHERNET MULTI-ENVIRONMENT,SN:{serial},PID:HP Color LaserJet MFP M476dw")
    for i, pct in enumerate(levels, start=1):
        d[f"1.3.6.1.2.1.43.11.1.1.9.1.{i}"] = V(2, pct)
    d["1.3.6.1.2.1.43.10.2.1.4.1.1"] = V(65, mono + color)
    d["1.3.6.1.4.1.11.2.3.9.4.2.1.4.1.2.6.0"] = V(2, mono)
    d["1.3.6.1.4.1.11.2.3.9.4.2.1.4.1.2.7.0"] = V(2, color)
    d["1.3.6.1.4.1.11.2.3.9.4.2.1.1.20.7.1.0"] = hp_text(fw)
    d["1.3.6.1.4.1.11.2.3.9.4.2.1.1.3.1.0"] = hp_text(serial)
    return d


def brother_color(name, serial, n, location, levels, total, fw="1.07", drum=82, error=ERR_NONE):
    d = {k: v for k, v in COLOR.items()}
    common(d, name, serial, n, location, error)
    d["1.3.6.1.2.1.1.1.0"] = S(f"Brother NC-8300h, Firmware Ver.{fw}  ,MID 8CE-K11,FID 2")
    d["1.3.6.1.2.1.25.3.2.1.3.1"] = S("Brother HL-L8360CDW series")
    d["1.3.6.1.2.1.47.1.1.1.1.9.2"] = S(fw)
    for i, pct in enumerate(levels, start=1):
        d[f"1.3.6.1.2.1.43.11.1.1.8.1.{i}"] = V(2, 100)
        d[f"1.3.6.1.2.1.43.11.1.1.9.1.{i}"] = V(2, pct)
    d["1.3.6.1.2.1.43.11.1.1.9.1.5"] = V(2, drum * 500)
    d["1.3.6.1.2.1.43.11.1.1.9.1.6"] = V(2, -3)
    d["1.3.6.1.2.1.43.10.2.1.4.1.1"] = V(65, total)
    return d


def mono_device(name, serial, n, location, sys_oid, descr, model, toner, pct, total, fw, error=ERR_NONE):
    d = dict(MONO)
    common(d, name, serial, n, location, error)
    d["1.3.6.1.2.1.1.1.0"] = S(descr)
    d["1.3.6.1.2.1.1.2.0"] = V(6, sys_oid)
    d["1.3.6.1.2.1.25.3.2.1.3.1"] = S(model)
    d["1.3.6.1.2.1.43.11.1.1.6.1.1"] = S(toner)
    d["1.3.6.1.2.1.43.11.1.1.9.1.1"] = V(2, pct)
    d["1.3.6.1.2.1.43.10.2.1.4.1.1"] = V(65, total)
    d["1.3.6.1.2.1.47.1.1.1.1.9.1"] = S(fw)
    return d


def ricoh(name, serial, n, location, pct, total, fw="1.05", error=ERR_NONE):
    return mono_device(name, serial, n, location, "1.3.6.1.4.1.367.1.1",
                       f"RICOH IM 430 {fw} / RICOH Network Printer C model", "RICOH IM 430",
                       "Black Toner", pct, total, fw, error)


def brother_mono(name, serial, n, location, pct, total, fw="1.52"):
    return mono_device(name, serial, n, location, "1.3.6.1.4.1.2435.2.3.9.1",
                       f"Brother NC-9300h, Firmware Ver.{fw}", "Brother MFC-L5750DW series",
                       "Black Toner Cartridge", pct, total, fw)


def epson(name, serial, n, location, pct, total, fw="1.11"):
    return mono_device(name, serial, n, location, "1.3.6.1.4.1.1248.1.2.2.1",
                       "EPSON Built-in 11b/g/n Print Server", "EPSON WF-C5790 Series",
                       "Black Ink Cartridge", pct, total, fw)


# ---------------------------------------------------------------- Bestand
# (Kunde, Ort, Gebäude, Host, Name, Etage, Raum, Nutzer, Quelle, Tagesseiten, Verlauf)
CUSTOMERS = [
    "Samtgemeinde Testhausen",
    "Grundschule Musterstadt",
    "Grundschule Musterdorf",
    "Kindergarten Spaßdorf",
    "Kindergarten Allesbunt",
]
PRINTERS = [
    # Samtgemeinde Testhausen
    ("Samtgemeinde Testhausen", "Testhausen", "Rathaus", "192.0.2.11", "Bürgerbüro Farbe", "EG", "004", "Bürgerbüro",
     hp_m476("RH-BUERGERBUERO", "CNB7K2A0Q1", 11, "Rathaus EG", (34, 62, 58, 71), 18240, 9131), 110),
    ("Samtgemeinde Testhausen", "Testhausen", "Rathaus", "192.0.2.12", "Kämmerei", "1. OG", "112", "Kämmerei",
     ricoh("RNP-KAEMMEREI", "3109R820117", 12, "Rathaus 1. OG", 7, 241883), 420),
    ("Samtgemeinde Testhausen", "Testhausen", "Rathaus", "192.0.2.13", "Bauamt Kopierer", "2. OG", "204", "Bauamt",
     ricoh("RNP-BAUAMT", "3109R820452", 13, "Rathaus 2. OG", 64, 198442, error=ERR_JAM), 260),
    ("Samtgemeinde Testhausen", "Testhausen", "Rathaus", "192.0.2.14", "Personalamt", "1. OG", "118", "Personal",
     hp_m476("RH-PERSONAL", "CNB7K2A0Q7", 14, "Rathaus 1. OG", (12, 44, 39, 51), 9122, 3410, fw="20210408"), 60),
    ("Samtgemeinde Testhausen", "Testhausen", "Bauhof", "192.0.2.21", "Bauhof Werkstatt", "EG", "Meisterbüro", "Bauhof",
     brother_mono("BRN-BAUHOF", "E78123F4N101", 21, "Bauhof", 55, 31220), 45),
    ("Samtgemeinde Testhausen", "Testhausen", "Feuerwehrhaus", "192.0.2.31", "Feuerwehr Einsatzleitung", "OG", "Funkraum", "Ortsfeuerwehr",
     None, 15),  # offline
    # Grundschule Musterstadt
    ("Grundschule Musterstadt", "Musterstadt", "Hauptgebäude", "198.51.100.11", "Sekretariat", "EG", "Sekretariat", "Schulleitung",
     brother_color("BRN-GS-SEKRETARIAT", "E77215M9N211", 31, "Sekretariat", (41, 9, 63, 58), 64410), 90),
    ("Grundschule Musterstadt", "Musterstadt", "Hauptgebäude", "198.51.100.12", "Lehrerzimmer", "1. OG", "Lehrerzimmer", "Kollegium",
     ricoh("RNP-GS-LEHRER", "3109R821004", 32, "Lehrerzimmer", 23, 154230, fw="1.03"), 380),
    ("Grundschule Musterstadt", "Musterstadt", "Neubau", "198.51.100.21", "Computerraum", "EG", "N 03", "Klassen 3/4",
     brother_mono("BRN-GS-PCRAUM", "E78123F4N315", 33, "Computerraum", 18, 22870), 70),
    # Grundschule Musterdorf
    ("Grundschule Musterdorf", "Musterdorf", "Schule", "198.51.100.111", "Verwaltung", "EG", "Büro", "Schulleitung",
     hp_m476("GS-MD-VERWALTUNG", "CNB7K2A1B2", 41, "Verwaltung", (4, 51, 47, 66), 12801, 7740, fw="20210408"), 70),
    ("Grundschule Musterdorf", "Musterdorf", "Schule", "198.51.100.112", "Lehrerzimmer", "EG", "Lehrerzimmer", "Kollegium",
     brother_color("BRN-GS-MD-LEHRER", "E77215M9N388", 42, "Lehrerzimmer", (68, 74, 81, 77), 38900, fw="1.05"), 120),
    # Kindergarten Spaßdorf
    ("Kindergarten Spaßdorf", "Spaßdorf", "Kita Sonnenschein", "203.0.113.11", "Kita-Büro", "EG", "Leitung", "Kita-Leitung",
     epson("EPSON-KITA-SD", "X5JH012345", 51, "Büro", 8, 14320), 35),
    ("Kindergarten Spaßdorf", "Spaßdorf", "Kita Sonnenschein", "203.0.113.12", "Gruppenraum Farbe", "EG", "Gruppe Igel", "Erzieherinnen",
     hp_m476("KITA-SD-IGEL", "CNB7K2A2C3", 52, "Gruppenraum", (72, 15, 21, 6), 3120, 6890), 40),
    # Kindergarten Allesbunt
    ("Kindergarten Allesbunt", "Testhausen", "Kita Allesbunt", "203.0.113.111", "Büro", "EG", "Leitung", "Kita-Leitung",
     brother_color("BRN-ALLESBUNT", "E77215M9N455", 61, "Büro", (52, 47, 35, 44), 21450), 50),
    ("Kindergarten Allesbunt", "Testhausen", "Kita Allesbunt", "203.0.113.112", "Personalraum", "OG", "Personal", "Team",
     brother_mono("BRN-ALLESBUNT-OG", "E78123F4N422", 62, "Personalraum", 91, 8120), 20),
]

SOURCES = {p[3]: p[8] for p in PRINTERS if p[8] is not None}
# im Netz vorhanden, aber noch nicht erfasst – für die Netzsuche
SOURCES.update(
    {
        "192.0.2.15": hp_m476("NPI-SITZUNGSSAAL", "CNB7K2A0R4", 15, "Sitzungssaal", (81, 77, 69, 74), 2210, 1980),
        "192.0.2.16": ricoh("RNP-STANDESAMT", "3109R820877", 16, "Standesamt", 52, 61204),
        "198.51.100.25": brother_mono("BRN-GS-BUECHEREI", "E78123F4N501", 35, "Bücherei", 66, 5120),
    }
)
RANGES = [
    ("Samtgemeinde Testhausen", ("Testhausen", "Rathaus"), "Rathaus Verwaltungsnetz", "192.0.2.0/26", "192.0.2.1", 24),
    ("Grundschule Musterstadt", ("Musterstadt", "Hauptgebäude"), "Schulnetz", "198.51.100.0/26", "", 168),
]


class Offline:
    async def get(self, oids):
        raise SnmpTimeout("keine Antwort")

    async def walk(self, root):
        raise SnmpTimeout("keine Antwort")

    async def close(self):
        pass


def factory(host, credentials=None, port=None):
    return RecordedSource(SOURCES[host]) if host in SOURCES else Offline()


def database() -> Database:
    url = os.environ.get("PAPERHAWK_DATABASE_URL")
    if not url:
        sys.exit("PAPERHAWK_DATABASE_URL fehlt (PostgreSQL-Datenbank für das Vorführsystem).")
    return Database(url)


def reset_database() -> None:
    """Vorführdatenbank leeren (alle Tabellen löschen)."""
    from sqlalchemy import text

    db = database()
    with db.engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    db.engine.dispose()


def make_app(data: Path, poller: bool, serve_tls: bool = False):
    settings = load_settings(env={"PAPERHAWK_DATA_DIR": str(data)})
    settings.poller.enabled = poller
    settings.poller.interval_seconds = 3600
    return create_app(settings, database(), source_factory=factory, serve_tls=serve_tls)


# ---------------------------------------------------------------- Aufbau
def seed(data: Path) -> None:
    from fastapi.testclient import TestClient

    shutil.rmtree(data, ignore_errors=True)
    reset_database()
    data.mkdir(parents=True)
    app = make_app(data, poller=False)
    with TestClient(app) as c:
        def ok(r, code=(200, 201, 204)):
            assert r.status_code in code, (r.status_code, r.text)
            return r.json() if r.status_code != 204 else None

        ok(c.post("/api/setup", json={"username": "sebastian", "display_name": "Sebastian Stangneth",
                                       "password": "vorfuehrung-2026"}, headers=H))
        ok(c.put("/api/settings", json={**c.get("/api/settings").json()["values"], "security_scan_hours": 0,
                                        "poll_interval_minutes": 60}, headers=H))
        first = c.get("/api/customers").json()[0]
        cust = {CUSTOMERS[0]: ok(c.patch(f"/api/customers/{first['id']}", json={"name": CUSTOMERS[0], "notes": "Träger, IT-Abteilung"}, headers=H))["id"]}
        notes = {"Grundschule Musterstadt": "Schulträger: Samtgemeinde", "Grundschule Musterdorf": "Schulträger: Samtgemeinde",
                 "Kindergarten Spaßdorf": "Kita Sonnenschein", "Kindergarten Allesbunt": "freier Träger"}
        for name in CUSTOMERS[1:]:
            cust[name] = ok(c.post("/api/customers", json={"name": name, "notes": notes[name]}, headers=H))["id"]

        sites, printers = {}, {}
        for (cname, city, building, host, pname, floor, room, user, _src, _daily) in PRINTERS:
            key = (cname, city, building)
            if key not in sites:
                sites[key] = ok(c.post("/api/sites", json={"customer_id": cust[cname], "city": city, "building": building}, headers=H))["id"]
            p = ok(c.post("/api/printers", json={"site_id": sites[key], "host": host, "name": pname, "floor": floor,
                                                  "room": room, "user_name": user}, headers=H))
            printers[host] = p["id"]

        # Zugangsdaten: gemeinsam + je Kunde
        ok(c.post("/api/credentials", json={"kind": "snmp", "vendor": "hp", "notes": "HP Jetdirect, Kontext Jetdirect",
            "snmp": {"version": "3", "user": "monitor", "auth_protocol": "SHA", "auth_password": "beispiel-auth-1",
                     "priv_protocol": "AES", "priv_password": "beispiel-priv-1", "context": "Jetdirect"}}, headers=H))
        ok(c.post("/api/credentials", json={"kind": "snmp", "customer_id": cust["Grundschule Musterstadt"],
            "notes": "Schulnetz", "snmp": {"version": "2c", "community": "schulnetz-ro"}}, headers=H))
        ok(c.post("/api/credentials", json={"kind": "web", "vendor": "brother", "notes": "für Firmware-Updates",
            "web": {"username": "admin", "password": "beispiel-web-1"}}, headers=H))

        # Firmware-Referenzen
        for model, vendor, version, note in [
            ("HP Color LaserJet MFP M476dw", "HP", "20230115", "Update per HP-Updater (.exe)"),
            ("Brother HL-L8360CDW series", "Brother", "1.07", ""),
            ("RICOH IM 430", "Ricoh", "1.05", "über Ricoh Remote"),
            ("Brother MFC-L5750DW series", "Brother", "1.52", ""),
        ]:
            ok(c.put("/api/firmware/targets", json={"model": model, "vendor": vendor, "version": version,
                                                     "released_on": None, "compare": "natural", "notes": note}, headers=H))

        # Bestellnummern: gemeinsam + je Kunde verschieden
        part = lambda cid, model, supply, number, note="": ok(c.put("/api/supplies/parts", json={  # noqa: E731
            "customer_id": cid, "model": model, "supply": supply, "part_number": number, "notes": note}, headers=H))
        part(None, "RICOH IM 430", "Black Toner", "418478", "Ricoh Original")
        part(None, "Brother MFC-L5750DW series", "Black Toner Cartridge", "TN-3480")
        for cname, suffix, note in [("Grundschule Musterstadt", "", "Rahmenvertrag Schulen"),
                                    ("Grundschule Musterdorf", "", "Rahmenvertrag Schulen"),
                                    ("Kindergarten Allesbunt", "", "Bürohandel Meyer")]:
            for supply, num in [("Black Toner", "TN-423BK"), ("Cyan Toner", "TN-423C"),
                                ("Magenta Toner", "TN-423M"), ("Yellow Toner", "TN-423Y")]:
                part(cust[cname], "Brother HL-L8360CDW series", supply, num + suffix, note)
        part(cust["Grundschule Musterstadt"], "RICOH IM 430", "Black Toner", "418478-S", "über Schulträger")
        part(cust["Kindergarten Spaßdorf"], "EPSON WF-C5790 Series", "Black Ink Cartridge", "T9451 XL", "Online-Shop")

        # Bestellungen
        rows = c.get("/api/supplies").json()
        for r in rows:
            if (r["host"], r["description"]) in {("192.0.2.12", "Black Toner"), ("198.51.100.11", "Cyan Toner"),
                                                 ("203.0.113.12", "Yellow Cartridge HP CF382A")}:
                ok(c.post("/api/supplies/orders", json={"printer_id": r["printer_id"], "supply_index": r["index"],
                                                         "note": "Bestellung 2026-118"}, headers=H))

        # Sicherheitsrichtlinien
        basis = ok(c.post("/api/security/policies/template", headers=H))
        ok(c.put("/api/security/default", json={"policy_id": basis["id"]}, headers=H))
        streng = ok(c.post("/api/security/policies", json={"customer_id": cust["Grundschule Musterstadt"], "name": "Schulnetz",
            "description": "Zusätzlich: kein ungeschützter RAW-Druck",
            "rules": [{"check": r["check"], "params": r["params"], "severity": r["severity"]} for r in basis["rules"]]
                     + [{"check": "port_closed", "params": {"port": 9100, "service": "RAW-Druck"}, "severity": "medium"}]}, headers=H))
        ok(c.put("/api/security/assign", json={"target": "customer", "id": cust["Grundschule Musterstadt"], "policy_id": streng["id"]}, headers=H))

        # Netzsuche
        import asyncio

        for cname, (city, building), rname, network, exclude, interval in RANGES:
            rng = ok(c.post("/api/discovery/ranges", json={"customer_id": cust[cname],
                "site_id": sites[(cname, city, building)], "name": rname, "network": network,
                "exclude": exclude, "interval_hours": interval}, headers=H))
            asyncio.run(app.state.discovery.run(rng["id"]))

        # Benutzer
        for username, display, role, cnames, all_c in [
            ("it.samtgemeinde", "Martina Müller", "admin", [], True),
            ("schule.musterstadt", "Frank Schulz", "admin", ["Grundschule Musterstadt"], False),
            ("schule.musterdorf", "Petra Lehmann", "viewer", ["Grundschule Musterdorf"], False),
            ("kita.spassdorf", "Jana Becker", "viewer", ["Kindergarten Spaßdorf"], False),
            ("kita.allesbunt", "Tim Wagner", "admin", ["Kindergarten Allesbunt"], False),
        ]:
            ok(c.post("/api/users", json={"username": username, "display_name": display, "role": role,
                "email": f"{username}@example.org", "all_customers": all_c,
                "customer_ids": [cust[n] for n in cnames], "password": "vorfuehrung-2026"}, headers=H))

    history(data, printers)
    print("fertig:", data)


def history(data: Path, printers: dict[str, int]) -> None:
    """30 Tage Verlauf: Zähler steigen, Füllstände sinken (mit Patronenwechseln), Sicherheitsergebnisse."""
    from sqlalchemy import select

    from paperhawk.db.models import Printer, PrinterSnapshot, SecurityResult
    from paperhawk.security.scanner import effective_policy

    rnd = random.Random(2026)
    db = database()
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    daily = {p[3]: p[9] for p in PRINTERS}
    with db.transaction() as s:
        for host, pid in printers.items():
            printer = s.get(Printer, pid)
            last = printer.last_result or {}
            supplies = (last.get("tables") or {}).get("supplies") or []
            metrics = last.get("metrics") or {}
            total = printer.page_count or 0
            mono_now = (metrics.get("page_count_mono") or {}).get("value")
            color_now = (metrics.get("page_count_color") or {}).get("value")
            share = (color_now / (mono_now + color_now)) if mono_now and color_now else None
            steps = 30 * 12  # alle 2 Stunden
            pages_per_step = [max(0, int(rnd.gauss(daily[host] / 12, daily[host] / 30))) if (i % 84) < 60 else 0
                              for i in range(steps)]  # Wochenende ruhiger
            used = sum(pages_per_step)
            counter = max(total - used, 0)
            # Verbrauch je Patrone: pro Seite ~0.02–0.05 %, Wechsel wenn unter 2 %
            rates = {sup.get("description"): rnd.uniform(0.012, 0.03) for sup in supplies}
            levels = {}
            for sup in supplies:
                pct = sup.get("percent")
                if isinstance(pct, int):
                    start = pct + used * rates[sup["description"]] * (0.55 if sup.get("color") not in (None, "black") else 1)
                    levels[sup["description"]] = start
            for i in range(steps):
                t = now - timedelta(hours=2 * (steps - i))
                counter += pages_per_step[i]
                snap_supplies = []
                for sup in supplies:
                    d = sup.get("description")
                    if d in levels:
                        factor = 0.55 if sup.get("color") not in (None, "black") else 1
                        levels[d] -= pages_per_step[i] * rates[d] * factor
                        if levels[d] > 100:
                            shown = 100
                        else:
                            shown = max(0, round(levels[d]))
                        snap_supplies.append({"description": d, "color": sup.get("color"), "percent": shown})
                    else:
                        snap_supplies.append({"description": d, "color": sup.get("color"), "percent": sup.get("percent")})
                # Patronenwechsel simulieren: Werte über 100 werden auf einen frischen Wechsel abgebildet
                for sd in snap_supplies:
                    if isinstance(sd["percent"], (int, float)) and levels.get(sd["description"], 0) > 100:
                        over = levels[sd["description"]] - 100
                        sd["percent"] = max(0, min(100, round(100 - (over % 100) * 0 + 0)))
                mono = color = None
                if share is not None:
                    color = round(counter * share)
                    mono = counter - color
                s.add(PrinterSnapshot(printer_id=pid, taken_at=t, state="ok" if printer.state != "offline" else "offline",
                                      page_count=counter if printer.state != "offline" else None,
                                      page_count_mono=mono, page_count_color=color,
                                      supplies=snap_supplies if printer.state != "offline" else None))
        s.flush()

        # Sicherheitsergebnisse
        checked = now - timedelta(hours=3)
        for host, pid in printers.items():
            printer = s.get(Printer, pid)
            eff = effective_policy(s, printer)
            if not eff.policy or printer.state == "offline":
                continue
            printer.security_checked_at = checked
            vendor = (printer.model or "").split()[0]
            for rule in eff.policy.rules:
                status, detail = "pass", ""
                chk, port = rule["check"], rule["params"].get("port")
                if chk == "http_to_https":
                    bad = vendor in ("RICOH", "EPSON") or host.endswith(".112")
                    status, detail = ("fail", "Weboberfläche per HTTP ohne Umleitung erreichbar (Status 200)") if bad else ("pass", "HTTP leitet auf HTTPS um (301)")
                elif chk == "tls_legacy_disabled":
                    bad = vendor == "HP" and printer.firmware == "20210408"
                    status, detail = ("fail", "Verbindung mit TLSv1.1 möglich") if bad else ("pass", "TLS 1.0/1.1 werden abgelehnt")
                elif chk == "port_closed":
                    bad = (port == 21 and vendor == "RICOH") or (port == 9100 and host == "198.51.100.21")
                    status, detail = ("fail", f"{rule['params'].get('service') or 'Port'} (Port {port}) ist erreichbar") if bad else ("pass", f"Port {port} ist nicht erreichbar")
                elif chk == "port_open":
                    status, detail = "pass", f"HTTPS (Port {port}) ist erreichbar"
                elif chk == "snmp_community_rejected":
                    bad = host == "203.0.113.11"
                    status, detail = ("fail", "Drucker antwortet auf „public“") if bad else ("pass", "keine Antwort auf SNMP v1/v2c mit „public“")
                elif chk == "firmware_current":
                    targets = {"HP Color LaserJet MFP M476dw": "20230115", "Brother HL-L8360CDW series": "1.07",
                               "RICOH IM 430": "1.05", "Brother MFC-L5750DW series": "1.52"}
                    target = targets.get(printer.model or "")
                    if target is None:
                        status, detail = "unknown", "keine Referenzversion hinterlegt"
                    elif printer.firmware == target:
                        status, detail = "pass", f"Firmware {printer.firmware} ist aktuell"
                    else:
                        status, detail = "fail", f"Firmware {printer.firmware}, neueste {target}"
                s.add(SecurityResult(printer_id=pid, policy_id=eff.policy.id, rule_id=rule["id"], check=chk,
                                     status=status, detail=detail, checked_at=checked))


def serve(data: Path) -> None:
    import uvicorn

    uvicorn.run(make_app(data, poller=True, serve_tls=True), host="127.0.0.1", port=8090, log_level="warning")


if __name__ == "__main__":
    {"seed": seed, "serve": serve}[sys.argv[1]](Path(sys.argv[2]))
