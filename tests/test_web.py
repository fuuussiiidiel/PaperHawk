import pytest
from fastapi.testclient import TestClient

from paperhawk.config import load_settings
from paperhawk.web.app import create_app
from tests.conftest import new_database

H = {"X-PaperHawk-Request": "1"}
ADMIN = {"username": "Admin", "display_name": "Chef", "password": "sehr-geheim-1"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = load_settings(env={"PAPERHAWK_DATA_DIR": str(tmp_path / "data")})
    app = create_app(settings, new_database())
    with TestClient(app) as c:
        yield c


@pytest.fixture
def admin(client):
    assert client.post("/api/setup", json=ADMIN, headers=H).status_code == 201
    return client


def _add_user(client, username="leser", role="viewer", password="leser-kennwort"):
    body = {"username": username, "role": role, "password": password, "customer_ids": [1]}
    r = client.post("/api/users", json=body, headers=H)
    assert r.status_code == 201, r.text
    return r.json()


def test_health_and_setup_flow(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/setup").json()["needs_setup"] is True
    assert client.get("/api/auth/me").status_code == 401
    r = client.post("/api/setup", json=ADMIN, headers=H)
    assert r.status_code == 201
    assert r.json()["username"] == "admin"  # klein geschrieben
    assert r.json()["role"] == "superadmin"  # erstes Konto = Oberadmin
    assert client.get("/api/auth/me").json()["display_name"] == "Chef"  # direkt angemeldet
    assert client.get("/api/setup").json()["needs_setup"] is False
    assert client.post("/api/setup", json=ADMIN, headers=H).status_code == 409


def test_setup_password_policy(client):
    r = client.post("/api/setup", json={**ADMIN, "password": "kurz"}, headers=H)
    assert r.status_code == 422
    assert "mindestens" in r.json()["detail"]


def test_csrf_header_required(client):
    assert client.post("/api/setup", json=ADMIN).status_code == 403
    r = client.post("/api/setup", json=ADMIN, headers={**H, "Origin": "http://boese.example"})
    assert r.status_code == 403


def test_login_logout(admin):
    admin.post("/api/auth/logout", headers=H)
    assert admin.get("/api/auth/me").status_code == 401
    assert (
        admin.post("/api/auth/login", json={"username": "admin", "password": "falsch"}, headers=H).status_code
        == 401
    )
    r = admin.post("/api/auth/login", json={"username": "ADMIN", "password": ADMIN["password"]}, headers=H)
    assert r.status_code == 200
    assert r.json()["last_login_at"] is not None
    cookie = admin.cookies.get("paperhawk_session")
    assert cookie
    assert admin.get("/api/auth/me").status_code == 200


def test_login_throttle(admin):
    admin.post("/api/auth/logout", headers=H)
    for _ in range(5):
        admin.post("/api/auth/login", json={"username": "admin", "password": "falsch"}, headers=H)
    r = admin.post("/api/auth/login", json={"username": "admin", "password": ADMIN["password"]}, headers=H)
    assert r.status_code == 429
    assert "Retry-After" in r.headers


def test_viewer_cannot_manage_users(admin):
    _add_user(admin)
    admin.post("/api/auth/logout", headers=H)
    r = admin.post("/api/auth/login", json={"username": "leser", "password": "leser-kennwort"}, headers=H)
    assert r.json()["role"] == "viewer"
    assert admin.get("/api/users").status_code == 403
    assert admin.get("/api/system").status_code == 200


def test_user_crud(admin):
    user = _add_user(admin, "Kollege")
    assert user["username"] == "kollege"
    assert (
        admin.post(
            "/api/users", json={"username": "kollege", "password": "x" * 12, "all_customers": True}, headers=H
        ).status_code
        == 409
    )
    users = admin.get("/api/users").json()
    assert [u["username"] for u in users] == ["admin", "kollege"]

    r = admin.patch(
        f"/api/users/{user['id']}", json={"role": "admin", "display_name": "K. Ollege"}, headers=H
    )
    assert r.json()["role"] == "admin"
    assert r.json()["display_name"] == "K. Ollege"
    r = admin.patch(f"/api/users/{user['id']}", json={"email": "name@verwaltung.local"}, headers=H)
    assert r.json()["email"] == "name@verwaltung.local"
    r = admin.patch(f"/api/users/{user['id']}", json={"email": "kein-email"}, headers=H)
    assert r.status_code == 422
    assert admin.delete(f"/api/users/{user['id']}", headers=H).status_code == 204
    assert admin.delete(f"/api/users/{user['id']}", headers=H).status_code == 404


def test_admin_protection(admin):
    me = admin.get("/api/auth/me").json()
    assert admin.patch(f"/api/users/{me['id']}", json={"role": "viewer"}, headers=H).status_code == 400
    assert admin.patch(f"/api/users/{me['id']}", json={"is_active": False}, headers=H).status_code == 400
    assert admin.delete(f"/api/users/{me['id']}", headers=H).status_code == 400
    # eigenen Namen ändern ist erlaubt
    assert admin.patch(f"/api/users/{me['id']}", json={"display_name": "Neu"}, headers=H).status_code == 200


def test_deactivated_user_loses_session(admin, tmp_path):
    user = _add_user(admin)
    other = TestClient(admin.app)
    other.post("/api/auth/login", json={"username": "leser", "password": "leser-kennwort"}, headers=H)
    assert other.get("/api/auth/me").status_code == 200
    admin.patch(f"/api/users/{user['id']}", json={"is_active": False}, headers=H)
    assert other.get("/api/auth/me").status_code == 401
    r = other.post("/api/auth/login", json={"username": "leser", "password": "leser-kennwort"}, headers=H)
    assert r.status_code == 401


def test_change_own_password(admin):
    bad = {"current_password": "falsch", "new_password": "neues-kennwort-1"}
    assert admin.post("/api/auth/password", json=bad, headers=H).status_code == 400
    good = {"current_password": ADMIN["password"], "new_password": "neues-kennwort-1"}
    assert admin.post("/api/auth/password", json=good, headers=H).status_code == 204
    assert admin.get("/api/auth/me").status_code == 200  # bleibt angemeldet
    admin.post("/api/auth/logout", headers=H)
    login = {"username": "admin", "password": "neues-kennwort-1"}
    assert admin.post("/api/auth/login", json=login, headers=H).status_code == 200


def test_system_info(admin):
    info = admin.get("/api/system").json()
    assert info["profiles"] >= 5
    assert info["profile_errors"] == []
    assert info["users"] == 1


def test_unknown_api_path(client):
    assert client.get("/api/gibtsnicht").status_code == 404
    assert client.get("/api/health").headers["x-frame-options"] == "DENY"
