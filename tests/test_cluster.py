"""Mehrere Server-Prozesse (uvicorn --workers) auf einer Datenbank – nachgestellt mit zwei
Anwendungen, die sich eine PostgreSQL-Datenbank teilen."""

import threading
import time

import pyotp
import pytest
from fastapi.testclient import TestClient

from paperhawk.collector.client import ServerClient, enroll
from paperhawk.config import load_settings
from paperhawk.db import Database
from paperhawk.web import cluster
from paperhawk.web.app import create_app
from tests.conftest import new_database
from tests.test_printers import H, _Offline


@pytest.fixture
def two(tmp_path, monkeypatch):
    """Zwei „Prozesse“ A und B mit gemeinsamer Datenbank und gemeinsamem data-Ordner."""
    monkeypatch.setattr(cluster, "LEADER_CHECK_SECONDS", 0.5)
    monkeypatch.chdir(tmp_path)
    settings = load_settings(env={"PAPERHAWK_DATA_DIR": str(tmp_path / "data")})
    settings.poller.enabled = False
    db_a = new_database()
    db_b = Database(db_a.url)

    def factory(host, credentials=None, port=None):
        return _Offline()

    app_a = create_app(settings, db_a, source_factory=factory)
    app_b = create_app(settings, db_b, source_factory=factory)
    with TestClient(app_a) as a:
        a.post("/api/setup", json={"username": "admin", "password": "admin-kennwort"}, headers=H)
        a.post("/api/sites", json={"city": "Teststadt", "building": "Rathaus"}, headers=H)
        with TestClient(app_b) as b:
            b.post("/api/auth/login", json={"username": "admin", "password": "admin-kennwort"}, headers=H)
            yield a, b
    db_b.engine.dispose()


def _wait(check, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.1)
    return False


def test_exactly_one_leader_and_takeover(tmp_path, monkeypatch):
    monkeypatch.setattr(cluster, "LEADER_CHECK_SECONDS", 0.5)
    monkeypatch.chdir(tmp_path)
    settings = load_settings(env={"PAPERHAWK_DATA_DIR": str(tmp_path / "data")})
    settings.poller.enabled = False
    db_a = new_database()
    db_b = Database(db_a.url)
    app_a, app_b = create_app(settings, db_a), create_app(settings, db_b)
    with TestClient(app_a):
        with TestClient(app_b):
            leaders = [app.state.leadership.is_leader for app in (app_a, app_b)]
            assert leaders == [True, False]  # der erste übernimmt, der zweite nicht
        # B beendet: A bleibt Leiter
        assert app_a.state.leadership.is_leader
    # A beendet -> ein neuer Prozess übernimmt
    app_c = create_app(settings, Database(db_a.url))
    with TestClient(app_c):
        assert app_c.state.leadership.is_leader
    db_b.engine.dispose()


def test_second_factor_at_other_process(two):
    a, b = two
    setup = a.post("/api/auth/2fa/setup", headers=H).json()
    totp = pyotp.TOTP(setup["secret"])
    a.post("/api/auth/2fa/activate", json={"code": totp.now()}, headers=H)
    fresh_a, fresh_b = TestClient(a.app), TestClient(b.app)
    step1 = fresh_a.post(
        "/api/auth/login", json={"username": "admin", "password": "admin-kennwort"}, headers=H
    ).json()
    code = totp.at(time.time() + 30)
    ok = fresh_b.post("/api/auth/login/2fa", json={"challenge": step1["challenge"], "code": code}, headers=H)
    assert ok.status_code == 200  # Kennwort bei A, Code bei B


def test_login_lock_is_shared(two):
    a, b = two
    for client in (a, b, a, b, a):  # 5 Fehlversuche, verteilt auf beide Prozesse
        client.post("/api/auth/login", json={"username": "admin", "password": "falsch"}, headers=H)
    r = b.post("/api/auth/login", json={"username": "admin", "password": "admin-kennwort"}, headers=H)
    assert r.status_code == 429  # gesperrt – auch beim anderen Prozess


def test_collector_waiting_at_b_is_woken_from_a(two, tmp_path):
    a, b = two
    col = a.post("/api/collectors", json={"customer_id": 1, "site_id": 1, "name": "Pi"}, headers=H).json()
    state = enroll(TestClient(b.app), col["code"], None, "http://testserver")
    pid = a.post(
        "/api/printers",
        json={"site_id": 1, "host": "192.168.178.20", "collector_id": col["collector"]["id"]},
        headers=H,
    ).json()["id"]
    sc = ServerClient(TestClient(b.app), state.token)
    sc.config()
    result: dict = {}

    def waiting():
        t = time.monotonic()
        result["cfg"] = sc.config(wait=20)  # wartet bei Prozess B
        result["seconds"] = time.monotonic() - t

    thread = threading.Thread(target=waiting)
    thread.start()
    time.sleep(0.8)
    a.post(f"/api/printers/{pid}/poll", headers=H)  # „Jetzt abfragen“ bei Prozess A
    thread.join(15)
    assert result["cfg"]["poll_now"] == [pid] and result["seconds"] < 6


def test_walk_job_visible_everywhere(two):
    a, b = two
    col = a.post("/api/collectors", json={"customer_id": 1, "site_id": 1, "name": "Pi"}, headers=H).json()
    pid = a.post(
        "/api/printers",
        json={"site_id": 1, "host": "192.168.178.20", "collector_id": col["collector"]["id"]},
        headers=H,
    ).json()["id"]
    job = a.post(f"/api/printers/{pid}/snmp-walk", json={"root": "1.3.6.1.2.1.1"}, headers=H).json()
    assert b.get(f"/api/snmp-walks/{job['id']}").json()["status"] == "pending"  # Auftrag bei A, Abfrage bei B
    walks = b.app.state.walks
    assert walks.for_collector(col["collector"]["id"], {pid}) == [
        {"id": job["id"], "printer_id": pid, "root": "1.3.6.1.2.1.1"}
    ]
    assert walks.deliver(col["collector"]["id"], job["id"], "1.3.6.1.2.1.1.5.0|4|PRN-1", None, 12)
    out = a.get(f"/api/snmp-walks/{job['id']}").json()
    assert out["status"] == "done" and out["values"][0][0] == "1.3.6.1.2.1.1.5.0"


def test_profiles_reload_reaches_other_process(two):
    a, b = two
    before = b.app.state.registry
    assert a.post("/api/profiles/reload", headers=H).status_code == 200
    assert _wait(lambda: b.app.state.registry is not before)  # B hat neu geladen


def test_settings_reach_other_process(two):
    a, b = two
    values = a.get("/api/settings").json()["values"]
    values["poll_interval_minutes"] = 17
    assert a.put("/api/settings", json=values, headers=H).status_code == 200
    assert _wait(lambda: b.app.state.runtime.poll_interval_minutes == 17)


def test_https_redirect_reaches_other_process(two):
    a, b = two
    r = a.put(
        "/api/pki/tls", json={"enabled": True, "hostnames": ["testserver"], "redirect_http": True}, headers=H
    )
    assert r.status_code == 200
    assert _wait(lambda: b.get("/dashboard", follow_redirects=False).status_code == 308)
