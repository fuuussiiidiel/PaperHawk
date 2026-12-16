import asyncio

import pytest
from fastapi.testclient import TestClient

from paperhawk.config import load_settings
from paperhawk.db.models import Printer, PrinterSnapshot
from paperhawk.snmp.snmprec import RecordedSource
from paperhawk.snmp.source import SnmpTimeout
from paperhawk.web.app import create_app
from tests.conftest import new_database

H = {"X-PaperHawk-Request": "1"}


class _Offline:
    async def get(self, oids):
        raise SnmpTimeout("keine Antwort")

    async def walk(self, root):
        raise SnmpTimeout("keine Antwort")

    async def close(self):
        pass


@pytest.fixture
def env(tmp_path, monkeypatch, color_fixture, mono_fixture):
    monkeypatch.chdir(tmp_path)
    settings = load_settings(env={"PAPERHAWK_DATA_DIR": str(tmp_path / "data")})
    settings.poller.enabled = False
    sources = {
        "192.0.2.10": lambda: RecordedSource.from_file(color_fixture),
        "192.0.2.11": lambda: RecordedSource.from_file(mono_fixture),
    }

    def factory(host, credentials=None, port=None):
        factory.calls.append((host, credentials, port))
        return sources.get(host, _Offline)()

    factory.calls = []

    db = new_database()
    app = create_app(settings, db, source_factory=factory)
    app.state.test_factory = factory
    with TestClient(app) as client:
        client.post("/api/setup", json={"username": "admin", "password": "admin-kennwort"}, headers=H)
        client.post("/api/sites", json={"city": "Teststadt", "building": "Rathaus"}, headers=H)
        yield client, db, sources


def test_add_printer_polls_immediately(env):
    client, _, _ = env
    r = client.post(
        "/api/printers",
        json={"site_id": 1, "host": " 192.0.2.10 ", "floor": "EG", "room": "104", "user_name": "Bürgerbüro"},
        headers=H,
    )
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["host"] == "192.0.2.10"
    assert p["state"] == "warning"
    assert p["profile_id"] == "brother"
    assert p["profile_name"] == "Brother"
    assert p["serial"] == "SYNTH0001"
    assert p["firmware"] == "1.07"
    assert p["page_count"] == 123456
    assert p["display_name"] == "PRN-TEST-01"
    assert p["errors"] == ["Toner fast leer"]
    assert p["web_ui_url"] == "https://192.0.2.10/"  # Vorgabe: per HTTPS öffnen
    assert p["location"] == "Teststadt, Rathaus · EG · Raum 104"
    assert p["site"]["label"] == "Teststadt, Rathaus"
    assert p["user_name"] == "Bürgerbüro"
    assert p["snmp_access"]["source"] == "rule"  # globale Regel aus config.yaml
    assert p["snmp_access"]["label"] == "global"
    assert p["web_access"]["source"] == "none"
    supplies = {s["description"]: s for s in p["supplies"]}
    assert supplies["Cyan Toner"]["percent"] == 10
    assert supplies["Cyan Toner"]["color"] == "cyan"
    assert supplies["Yellow Toner"]["state"] == "empty"
    labels = {m["key"]: m["label"] for m in p["metrics"]}
    assert labels["serial"] == "Seriennummer"
    assert "overall_state" not in labels


def test_create_accepts_form_fields(env):
    """Regression: das Formular schickt alle Felder inkl. enabled mit."""
    client, _, _ = env
    body = {
        "site_id": 1,
        "host": "192.0.2.10",
        "name": "",
        "floor": "",
        "room": "",
        "notes": "",
        "enabled": True,
    }
    assert client.post("/api/printers", json=body, headers=H).status_code == 201


def test_duplicate_and_invalid_host(env):
    client, _, _ = env
    client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H)
    assert (
        client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).status_code == 409
    )
    assert (
        client.post("/api/printers", json={"site_id": 1, "host": "http://x/"}, headers=H).status_code == 422
    )
    assert (
        client.post(
            "/api/printers", json={"site_id": 1, "host": "drucker-eg.verwaltung.local"}, headers=H
        ).status_code
        == 201
    )


def test_offline_printer_keeps_master_data(env):
    client, db, sources = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    sources["192.0.2.10"] = _Offline
    r = client.post(f"/api/printers/{pid}/poll", headers=H).json()
    assert r["state"] == "offline"
    assert r["reachable"] is False
    assert r["serial"] == "SYNTH0001"  # Stammdaten bleiben erhalten
    assert r["page_count"] == 123456
    with db.session() as s:
        assert s.get(Printer, pid).consecutive_failures == 1


def test_list_update_delete(env):
    client, _, _ = env
    client.post("/api/sites", json={"city": "Ahausen", "building": "Schule"}, headers=H)  # id 2
    a = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()
    b = client.post("/api/printers", json={"site_id": 2, "host": "192.0.2.11"}, headers=H).json()
    assert b["profile_id"] == "generic-printer-mib"
    assert [p["id"] for p in client.get("/api/printers").json()] == [b["id"], a["id"]]  # nach Standort

    r = client.patch(f"/api/printers/{a['id']}", json={"name": "Farblaser Bürgerbüro"}, headers=H)
    assert r.json()["display_name"] == "Farblaser Bürgerbüro"
    r = client.patch(f"/api/printers/{b['id']}", json={"profile_override": "ricoh"}, headers=H)
    assert r.json()["profile_id"] == "ricoh"
    assert (
        client.patch(
            f"/api/printers/{b['id']}", json={"profile_override": "gibtsnicht"}, headers=H
        ).status_code
        == 422
    )
    r = client.patch(f"/api/printers/{b['id']}", json={"enabled": False}, headers=H)
    assert r.json()["state"] == "disabled"
    assert (
        client.patch(
            f"/api/printers/{a['id']}", json={"site_id": 1, "host": "192.0.2.11"}, headers=H
        ).status_code
        == 409
    )

    assert client.delete(f"/api/printers/{a['id']}", headers=H).status_code == 204
    assert client.get(f"/api/printers/{a['id']}").status_code == 404


def test_viewer_can_view_and_poll_but_not_manage(env):
    client, _, _ = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    client.post(
        "/api/users",
        json={"username": "leser", "password": "leser-kennwort", "all_customers": True},
        headers=H,
    )
    client.post("/api/auth/logout", headers=H)
    client.post("/api/auth/login", json={"username": "leser", "password": "leser-kennwort"}, headers=H)
    assert client.get("/api/printers").status_code == 200
    assert client.post(f"/api/printers/{pid}/poll", headers=H).status_code == 200
    assert (
        client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.11"}, headers=H).status_code == 403
    )
    assert client.patch(f"/api/printers/{pid}", json={"name": "x"}, headers=H).status_code == 403
    assert client.delete(f"/api/printers/{pid}", headers=H).status_code == 403


def test_not_logged_in(env):
    client, _, _ = env
    client.post("/api/auth/logout", headers=H)
    assert client.get("/api/printers").status_code == 401


def test_history_snapshots(env):
    client, db, sources = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    poller = client.app.state.poller
    asyncio.run(poller.poll_printer(pid))  # automatisch, gleicher Zustand, < 60 min -> kein Eintrag
    client.post(f"/api/printers/{pid}/poll", headers=H)  # manuell -> immer ein Eintrag
    sources["192.0.2.10"] = _Offline
    asyncio.run(poller.poll_printer(pid))  # automatisch, aber Zustandswechsel -> Eintrag
    with db.session() as s:
        snaps = s.query(PrinterSnapshot).filter_by(printer_id=pid).order_by(PrinterSnapshot.id).all()
        assert [x.state for x in snaps] == ["warning", "warning", "offline"]
        assert snaps[0].page_count == 123456
        assert snaps[0].supplies[1] == {"description": "Cyan Toner", "color": "cyan", "percent": 10}
        assert snaps[2].page_count is None


def test_poll_all_concurrently(env):
    client, _, _ = env
    for host in ("192.0.2.10", "192.0.2.11", "192.0.2.99"):
        client.post("/api/printers", json={"site_id": 1, "host": host}, headers=H)
    poller = client.app.state.poller
    count = asyncio.run(poller.poll_all())
    assert count == 3
    states = {p["host"]: p["state"] for p in client.get("/api/printers").json()}
    assert states == {"192.0.2.10": "warning", "192.0.2.11": "ok", "192.0.2.99": "offline"}
    assert client.get("/api/system").json()["last_cycle_at"] is not None


def test_timestamps_have_timezone(env):
    client, _, _ = env
    p = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()
    assert p["last_poll_at"].endswith(("Z", "+00:00"))
    assert client.get("/api/auth/me").json()["created_at"].endswith(("Z", "+00:00"))


def test_history_endpoint(env):
    client, db, _ = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    from datetime import UTC, datetime, timedelta

    # alte Einträge simulieren
    with db.transaction() as s:
        for days in (40, 10, 2):
            s.add(
                PrinterSnapshot(
                    printer_id=pid,
                    taken_at=datetime.now(UTC) - timedelta(days=days),
                    state="ok",
                    page_count=100000 - days,
                    supplies=[{"description": "Black Toner", "color": "black", "percent": 90 - days}],
                )
            )
    h = client.get(f"/api/printers/{pid}/history").json()  # Standard: 30 Tage
    assert h["total"] == 3  # 10 und 2 Tage alt + aktueller Eintrag
    assert [p["page_count"] for p in h["points"]][:2] == [99990, 99998]
    assert h["points"][0]["taken_at"].endswith(("Z", "+00:00"))
    start = (datetime.now(UTC) - timedelta(days=60)).isoformat()
    assert client.get(f"/api/printers/{pid}/history", params={"start": start}).json()["total"] == 4
    bad = {"start": datetime.now(UTC).isoformat(), "end": (datetime.now(UTC) - timedelta(days=1)).isoformat()}
    assert client.get(f"/api/printers/{pid}/history", params=bad).status_code == 422


class _Denied:
    async def get(self, oids):
        from paperhawk.snmp.source import SnmpAccessDenied

        raise SnmpAccessDenied("192.0.2.10: Kein Zugriff (authorizationError) – Kontextnamen prüfen")

    async def walk(self, root):
        return await self.get([root])

    async def close(self):
        pass


def test_access_denied_keeps_last_values(env):
    """Regression: abgelehnter SNMPv3-Zugriff zeigt 'Kein Zugriff' und behält die letzten Füllstände."""
    client, _, sources = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    sources["192.0.2.10"] = _Denied
    p = client.post(f"/api/printers/{pid}/poll", headers=H).json()
    assert p["state"] == "no_access"
    assert p["reachable"] is False
    assert any("Kontextnamen" in m for m in p["poll_messages"])
    assert {s["description"] for s in p["supplies"]} >= {"Black Toner", "Cyan Toner"}  # letzte Werte
    assert p["firmware"] == "1.07"
    # offline genauso: Werte bleiben
    sources["192.0.2.10"] = _Offline
    p = client.post(f"/api/printers/{pid}/poll", headers=H).json()
    assert p["state"] == "offline"
    assert len(p["supplies"]) == 6


def test_page_counters_color_mono(env, tmp_path):
    """Farbdrucker mit getrennten Zählern (HP-Aufzeichnung) vs. S/W-Drucker nur gesamt."""
    from pathlib import Path

    client, _, sources = env
    hp = Path(__file__).parent / "fixtures" / "hp-color-laserjet-mfp-m476dw.snmprec"
    sources["192.0.2.50"] = lambda: RecordedSource.from_file(hp)
    p = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.50"}, headers=H).json()
    assert (p["page_count"], p["page_count_mono"], p["page_count_color"]) == (4999, 2090, 2909)
    history = client.get(f"/api/printers/{p['id']}/history").json()["points"]
    assert (history[-1]["page_count_mono"], history[-1]["page_count_color"]) == (2090, 2909)

    mono = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.11"}, headers=H).json()
    assert mono["page_count"] == 4711
    assert mono["page_count_mono"] is None and mono["page_count_color"] is None


def test_web_ui_address_per_printer_and_default(env):
    client, _, _ = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]

    def url(**patch):
        if patch:
            r = client.patch(f"/api/printers/{pid}", json=patch, headers=H)
            assert r.status_code == 200, r.text
        return client.get(f"/api/printers/{pid}").json()

    assert url()["web_ui_url"] == "https://192.0.2.10/"  # automatisch: HTTPS
    assert url(web_ui_address="HTTP")["web_ui_url"] == "http://192.0.2.10/"
    out = url(web_ui_address="https://{host}:8443/hp/device/")
    assert out["web_ui_url"] == "https://192.0.2.10:8443/hp/device/"
    assert out["web_ui_address"] == "https://{host}:8443/hp/device/"
    assert (
        url(web_ui_address="192.0.2.10:8080")["web_ui_url"] == "https://192.0.2.10:8080"
    )  # ohne Schema: HTTPS
    assert (
        client.patch(f"/api/printers/{pid}", json={"web_ui_address": "ftp://x"}, headers=H).status_code == 422
    )
    assert url(web_ui_address=None)["web_ui_url"] == "https://192.0.2.10/"  # zurück auf automatisch
    # Vorgabe umstellen: automatisch -> wie im Profil (HTTP)
    values = client.get("/api/settings").json()["values"]
    assert (
        client.put("/api/settings", json={**values, "printer_web_https": False}, headers=H).status_code == 200
    )
    assert url()["web_ui_url"] == "http://192.0.2.10/"
    # Liste zeigt dieselbe Adresse
    assert client.get("/api/printers").json()[0]["web_ui_url"] == "http://192.0.2.10/"
