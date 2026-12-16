from datetime import UTC, datetime, timedelta
from pathlib import Path

from paperhawk.db.models import PrinterSnapshot
from paperhawk.snmp import snmprec
from paperhawk.snmp.snmprec import RecordedSource
from paperhawk.snmp.source import SnmpValue
from tests.test_printers import H, env  # noqa: F401

FIX = Path(__file__).parent / "fixtures"


def test_supply_alerts_parts_and_orders(env):  # noqa: F811
    client, _, sources = env
    pid = client.post(
        "/api/printers", json={"site_id": 1, "host": "192.0.2.10", "user_name": "Meldeamt"}, headers=H
    ).json()["id"]
    sources["192.0.2.50"] = lambda: RecordedSource.from_file(FIX / "hp-color-laserjet-mfp-m476dw.snmprec")
    client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.50"}, headers=H)

    rows = client.get("/api/supplies").json()
    assert [(r["description"], r["state"]) for r in rows] == [
        ("Yellow Toner", "empty"),
        ("Cyan Toner", "low"),
    ]
    assert rows[0]["location"] == "Teststadt, Rathaus" and rows[0]["user_name"] == "Meldeamt"
    assert rows[0]["part_number"] is None
    assert client.get("/api/supplies/summary").json() == {"alerts": 2, "open": 2, "empty": 1}

    # Schwelle 30 % -> HP Schwarz (27 %) erscheint, Bestellnummer automatisch aus der Bezeichnung
    values = client.get("/api/settings").json()["values"]
    client.put("/api/settings", json={**values, "low_supply_percent": 30}, headers=H)
    client.post("/api/printers/poll", headers=H)
    client.app.state.poller  # noqa: B018
    import asyncio

    asyncio.run(client.app.state.poller.poll_all())
    hp = [r for r in client.get("/api/supplies").json() if r["host"] == "192.0.2.50"]
    assert [(r["description"], r["part_number"], r["part_source"]) for r in hp] == [
        ("Black Cartridge HP CF380A", "CF380A", "auto")
    ]

    # eigene Bestellnummer je Modell
    model = "Synthetic Color Laser CL-1000"
    body = {"model": model, "supply": "Cyan Toner", "part_number": "TN-SYN-C", "notes": "Lieferant X"}
    assert client.put("/api/supplies/parts", json=body, headers=H).status_code == 204
    cyan = [r for r in client.get("/api/supplies").json() if r["description"] == "Cyan Toner"][0]
    assert (cyan["part_number"], cyan["part_source"], cyan["part_notes"]) == (
        "TN-SYN-C",
        "shared",
        "Lieferant X",
    )
    # eigene Angabe des Kunden geht der gemeinsamen Vorgabe vor
    own = {**body, "customer_id": 1, "part_number": "KUNDE-C", "notes": ""}
    assert client.put("/api/supplies/parts", json=own, headers=H).status_code == 204
    cyan = [r for r in client.get("/api/supplies").json() if r["description"] == "Cyan Toner"][0]
    assert (cyan["part_number"], cyan["part_source"]) == ("KUNDE-C", "customer")

    # als bestellt markieren -> Zusammenfassung; nach Wechsel (Cyan wieder voll) entfällt die Markierung
    r = client.post(
        "/api/supplies/orders",
        json={"printer_id": pid, "supply_index": cyan["index"], "note": "Auftrag 4711"},
        headers=H,
    )
    assert r.status_code == 204
    cyan = [r for r in client.get("/api/supplies").json() if r["description"] == "Cyan Toner"][0]
    assert cyan["order"]["ordered_by"] == "admin" and cyan["order"]["note"] == "Auftrag 4711"
    assert client.get("/api/supplies/summary").json()["open"] == 2  # Gelb, HP-Schwarz offen

    data = snmprec.load(FIX / "synthetic-color-laser.snmprec")
    data["1.3.6.1.2.1.43.11.1.1.9.1.2"] = SnmpValue(2, 2900)  # Cyan gewechselt
    sources["192.0.2.10"] = lambda: RecordedSource(data)
    client.post(f"/api/printers/{pid}/poll", headers=H)
    all_rows = client.get("/api/supplies", params={"all": True}).json()
    cyan = [r for r in all_rows if r["description"] == "Cyan Toner"][0]
    assert cyan["state"] == "ok" and cyan["order"] is None


def test_days_left_from_history(env):  # noqa: F811
    client, db, _ = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    now = datetime.now(UTC)
    with db.transaction() as s:
        for d in range(20, 0, -1):  # Cyan: 1 Prozentpunkt pro Tag
            s.add(
                PrinterSnapshot(
                    printer_id=pid,
                    taken_at=now - timedelta(days=d),
                    state="ok",
                    page_count=1,
                    supplies=[{"description": "Cyan Toner", "color": "cyan", "percent": 10 + d}],
                )
            )
    # berechnet wird beim Speichern eines Verlaufseintrags (hier: manuelle Abfrage)
    client.post(f"/api/printers/{pid}/poll", headers=H)
    cyan = [r for r in client.get("/api/supplies").json() if r["description"] == "Cyan Toner"][0]
    assert cyan["days_left"] == 10


def test_pages_report_groups_and_csv(env):  # noqa: F811
    client, db, _ = env
    client.post("/api/sites", json={"city": "Ahausen", "building": "Schule"}, headers=H)
    a = client.post(
        "/api/printers", json={"site_id": 1, "host": "192.0.2.10", "user_name": "Meldeamt"}, headers=H
    ).json()["id"]
    b = client.post("/api/printers", json={"site_id": 2, "host": "192.0.2.11"}, headers=H).json()["id"]
    now = datetime.now(UTC)
    with db.transaction() as s:
        s.query(PrinterSnapshot).delete()
        for days, total, mono, color in (
            (40, 900, 500, 400),
            (25, 1000, 550, 450),
            (5, 1300, 700, 600),
            (1, 1400, 760, 640),
        ):
            s.add(
                PrinterSnapshot(
                    printer_id=a,
                    taken_at=now - timedelta(days=days),
                    state="ok",
                    page_count=total,
                    page_count_mono=mono,
                    page_count_color=color,
                )
            )
        for days, total in ((31, 4000), (10, 4200), (2, 4500)):  # S/W-Drucker
            s.add(
                PrinterSnapshot(
                    printer_id=b, taken_at=now - timedelta(days=days), state="ok", page_count=total
                )
            )

    report = client.get("/api/reports/pages").json()  # letzte 30 Tage, Basis = Eintrag davor
    printers = {p["printer_id"]: p for p in report["printers"]}
    # Basis = letzter Stand vor dem Zeitraum (vor 40 Tagen: 900) -> 1400 - 900
    assert (printers[a]["total"], printers[a]["mono"], printers[a]["color"]) == (500, 260, 240)
    assert (printers[b]["total"], printers[b]["mono"], printers[b]["color"], printers[b]["split"]) == (
        500,
        500,
        0,
        "mono_device",
    )
    assert report["total"]["total"] == 1000
    assert report["total"]["color_share"] == 24.0

    by_site = client.get("/api/reports/pages", params={"group": "site"}).json()
    assert {g["label"]: g["total"] for g in by_site["groups"]} == {
        "Teststadt, Rathaus": 500,
        "Ahausen, Schule": 500,
    }
    by_user = client.get("/api/reports/pages", params={"group": "user"}).json()
    assert {g["label"] for g in by_user["groups"]} == {"Meldeamt", "ohne Nutzer"}

    csv = client.get("/api/reports/pages.csv").content.decode("utf-8")
    assert csv.startswith("﻿Zeitraum;")
    assert "Seiten;S/W;Farbe;ohne Aufteilung;Seiten/Tag;Zählerstand" in csv
    assert "Gesamt;;;;;;1000;760;240;0;;" in csv
    assert printers[a]["counter"] == 1400
