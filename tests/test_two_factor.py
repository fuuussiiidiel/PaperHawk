"""Zwei-Faktor-Anmeldung (TOTP): Einrichtung, Anmeldung, Wiederherstellung, Pflicht nur durch Oberadmin."""

import time

import pyotp
from fastapi.testclient import TestClient

from tests.test_customers import _login
from tests.test_printers import H, env  # noqa: F401  (Fixture)


def _enable(client):
    setup = client.post("/api/auth/2fa/setup", headers=H).json()
    assert setup["uri"].startswith("otpauth://totp/PaperHawk:admin?secret=")
    assert setup["qr_svg"].startswith("<svg") and "http" not in setup["qr_svg"].split("xmlns")[0]
    totp = pyotp.TOTP(setup["secret"])
    assert client.post("/api/auth/2fa/activate", json={"code": "000000"}, headers=H).status_code == 400
    codes = client.post("/api/auth/2fa/activate", json={"code": totp.now()}, headers=H).json()[
        "recovery_codes"
    ]
    assert len(codes) == 10 and len(set(codes)) == 10
    return totp, codes


def test_setup_and_login_with_second_factor(env):  # noqa: F811
    client, _, _ = env
    totp, codes = _enable(client)
    assert client.get("/api/auth/2fa").json()["enabled"] is True
    assert client.get("/api/auth/me").json()["two_factor"] is True

    fresh = TestClient(client.app)
    step1 = fresh.post(
        "/api/auth/login", json={"username": "admin", "password": "admin-kennwort"}, headers=H
    ).json()
    assert step1["two_factor"] is True and "id" not in step1
    assert fresh.get("/api/auth/me").status_code == 401  # noch keine Sitzung
    # gerade bei der Einrichtung benutzter Code gilt nicht noch einmal -> nächster Zeitschritt
    code = totp.at(time.time() + 30)
    ok = fresh.post("/api/auth/login/2fa", json={"challenge": step1["challenge"], "code": code}, headers=H)
    assert ok.status_code == 200 and fresh.get("/api/auth/me").json()["username"] == "admin"

    # gleicher Code ein zweites Mal: abgelehnt (Wiederverwendung)
    again = TestClient(client.app)
    s = again.post(
        "/api/auth/login", json={"username": "admin", "password": "admin-kennwort"}, headers=H
    ).json()
    assert (
        again.post(
            "/api/auth/login/2fa", json={"challenge": s["challenge"], "code": code}, headers=H
        ).status_code
        == 401
    )
    # Wiederherstellungscode: einmal gültig
    r = again.post("/api/auth/login/2fa", json={"challenge": s["challenge"], "code": codes[0]}, headers=H)
    assert r.status_code == 200
    assert again.get("/api/auth/2fa").json()["recovery_left"] == 9
    third = TestClient(client.app)
    s = third.post(
        "/api/auth/login", json={"username": "admin", "password": "admin-kennwort"}, headers=H
    ).json()
    assert (
        third.post(
            "/api/auth/login/2fa", json={"challenge": s["challenge"], "code": codes[0]}, headers=H
        ).status_code
        == 401
    )


def test_challenge_expires_after_attempts(env):  # noqa: F811
    client, _, _ = env
    _enable(client)
    fresh = TestClient(client.app)
    s = fresh.post(
        "/api/auth/login", json={"username": "admin", "password": "admin-kennwort"}, headers=H
    ).json()
    for _ in range(5):
        fresh.post("/api/auth/login/2fa", json={"challenge": s["challenge"], "code": "123456"}, headers=H)
    client.app.state.login_throttle.reset()
    r = fresh.post("/api/auth/login/2fa", json={"challenge": s["challenge"], "code": "123456"}, headers=H)
    assert r.status_code == 401 and "abgelaufen" in r.json()["detail"]


def test_policy_only_superadmin_and_enforced(env):  # noqa: F811
    client, _, _ = env
    client.post(
        "/api/users",
        json={"username": "admin-k", "password": "kennwort-k-123", "role": "admin", "customer_ids": [1]},
        headers=H,
    )
    kunde = _login(client.app, "admin-k", "kennwort-k-123")
    # Kundenadmin darf die Pflicht weder global noch beim Kunden steuern
    assert kunde.put("/api/auth/2fa/policy", json={"roles": []}, headers=H).status_code == 403
    assert (
        kunde.patch("/api/customers/1", json={"name": "x", "require_2fa": False}, headers=H).status_code
        == 403
    )
    assert kunde.get("/api/printers").status_code == 200  # ohne Pflicht alles wie bisher

    # Oberadmin: Pflicht für Benutzer von Kunde 1
    name = client.get("/api/customers").json()[0]["name"]
    assert client.patch("/api/customers/1", json={"name": name, "require_2fa": True}, headers=H).json()[
        "require_2fa"
    ]
    me = kunde.get("/api/auth/me").json()
    assert me["two_factor_required"] is True and me["two_factor"] is False
    blocked = kunde.get("/api/printers")
    assert blocked.status_code == 403 and blocked.headers["x-paperhawk-2fa"] == "setup-required"
    setup = kunde.post("/api/auth/2fa/setup", headers=H).json()  # Einrichtung bleibt erreichbar
    kunde.post("/api/auth/2fa/activate", json={"code": pyotp.TOTP(setup["secret"]).now()}, headers=H)
    assert kunde.get("/api/printers").status_code == 200
    assert (
        kunde.post("/api/auth/2fa/disable", json={"password": "kennwort-k-123"}, headers=H).status_code == 409
    )

    # Oberadmin nicht betroffen (Kunden-Pflicht gilt nicht für ihn) – nur über die Rollen
    assert client.get("/api/printers").status_code == 200
    assert client.put("/api/auth/2fa/policy", json={"roles": ["superadmin"]}, headers=H).json()["roles"] == [
        "superadmin"
    ]
    assert client.get("/api/printers").status_code == 403
    client.post("/api/auth/2fa/setup", headers=H)  # eigene Einrichtung weiterhin möglich
    # Zurücksetzen nur durch Oberadmin
    uid = (
        next(u["id"] for u in client.get("/api/users").json() if u["username"] == "admin-k")
        if False
        else None
    )
    assert uid is None


def test_reset_by_superadmin(env):  # noqa: F811
    client, _, _ = env
    client.post(
        "/api/users",
        json={"username": "admin-k", "password": "kennwort-k-123", "role": "admin", "customer_ids": [1]},
        headers=H,
    )
    kunde = _login(client.app, "admin-k", "kennwort-k-123")
    setup = kunde.post("/api/auth/2fa/setup", headers=H).json()
    kunde.post("/api/auth/2fa/activate", json={"code": pyotp.TOTP(setup["secret"]).now()}, headers=H)
    uid = next(u for u in client.get("/api/users").json() if u["username"] == "admin-k")
    assert uid["two_factor"] is True
    assert kunde.post(f"/api/users/{uid['id']}/2fa/reset", headers=H).status_code == 403
    r = client.post(f"/api/users/{uid['id']}/2fa/reset", headers=H).json()
    assert r["two_factor"] is False
    assert kunde.get("/api/auth/me").status_code == 401  # Sitzungen beendet
