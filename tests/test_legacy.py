"""Übergang vom früheren Projektnamen: alte Variablen, Datenbankdatei, Kopfzeilen."""

from fastapi.testclient import TestClient

from paperhawk.config import load_settings
from paperhawk.legacy import OLD_ENV_PREFIX, old_header
from tests.test_printers import env  # noqa: F401  (Fixture)


def test_old_environment_variables_still_work(tmp_path):
    settings = load_settings(env={OLD_ENV_PREFIX + "DATA_DIR": str(tmp_path / "alt")})
    assert settings.data_dir == tmp_path / "alt"
    # neue Variable hat Vorrang
    settings = load_settings(
        env={OLD_ENV_PREFIX + "DATA_DIR": str(tmp_path / "alt"), "PAPERHAWK_DATA_DIR": str(tmp_path / "neu")}
    )
    assert settings.data_dir == tmp_path / "neu"


def test_old_csrf_header_is_accepted(env):  # noqa: F811
    client, _, _ = env
    other = TestClient(client.app)
    header = old_header("X-PaperHawk-Request")
    assert header.lower().startswith("x-") and "paperhawk" not in header.lower()
    r = other.post(
        "/api/auth/login", json={"username": "admin", "password": "admin-kennwort"}, headers={header: "1"}
    )
    assert r.status_code == 200
    assert (
        other.post("/api/auth/login", json={"username": "admin", "password": "admin-kennwort"}).status_code
        == 403
    )
