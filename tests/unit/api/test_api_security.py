import secrets

import pytest
from fastapi.testclient import TestClient

from bizdar.api.data import WorkbenchData
from bizdar.api.server import WorkbenchSettings, create_app


@pytest.fixture
def client(tmp_path):
    token = secrets.token_hex(32)
    app = create_app(WorkbenchSettings(WorkbenchData("not-a-dsn", "not-a-dsn", tmp_path), token))
    with TestClient(app, base_url="http://127.0.0.1") as test:
        yield test, token


def test_authentication_csrf_origin_host_and_logout(client):
    test, token = client
    assert test.get("/api/discovery").status_code == 401
    result = test.get("/api/session")
    assert result.status_code == 200 and "HttpOnly" in result.headers["set-cookie"]
    csrf = result.json()["csrf"]
    workspace = result.json()["workspace"]
    assert len(workspace) == 64 and token not in workspace
    assert test.get("/api/session").json()["workspace"] == workspace
    assert test.get("/api/session").json()["csrf"] == csrf
    assert test.post("/api/logout").status_code == 403
    assert (
        test.post(
            "/api/logout", headers={"Origin": "http://external.invalid", "X-CSRF-Token": csrf}
        ).status_code
        == 403
    )
    assert test.get("/", headers={"Host": "external.invalid"}).status_code == 400
    assert test.get("/api/session", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert (
        test.post(
            "/api/logout", headers={"Origin": "http://127.0.0.1", "X-CSRF-Token": csrf}
        ).status_code
        == 200
    )
    renewed = test.get("/api/session")
    assert renewed.status_code == 200
    assert renewed.json()["csrf"] != csrf
    assert renewed.json()["workspace"] == workspace


def test_local_session_reuses_cookie_and_renews_after_expiry(client, monkeypatch):
    from types import SimpleNamespace

    from bizdar.api import server

    now = [100.0]
    monkeypatch.setattr(server, "time", SimpleNamespace(monotonic=lambda: now[0]))
    test, _ = client
    first = test.get("/api/session").json()
    for _ in range(34):
        assert test.get("/api/session").json() == first
    now[0] += 8 * 3600 + 1
    renewed = test.get("/api/session").json()
    assert renewed["csrf"] != first["csrf"]
    assert renewed["workspace"] == first["workspace"]


def test_cross_site_cannot_bootstrap_local_session(client):
    test, _ = client
    for headers in (
        {"Origin": "http://external.invalid"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Host": "external.invalid"},
    ):
        result = test.get("/api/session", headers=headers)
        assert result.status_code in {400, 403}
        assert "set-cookie" not in result.headers
    assert not test.cookies


@pytest.mark.parametrize("value", ["incorrect", "\u00e9" * 32, "\U0001f431" * 16])
def test_invalid_unicode_credentials_return_unauthorized_not_server_error(client, value):
    test, _ = client
    assert test.post("/api/login", json={"token": value}).status_code == 401


def test_request_size_content_type_and_session_limits(client):
    test, token = client
    assert (
        test.post(
            "/api/login", content="token=" + token, headers={"Content-Type": "text/plain"}
        ).status_code
        == 415
    )
    assert (
        test.post(
            "/api/login", content="x" * 65537, headers={"Content-Type": "application/json"}
        ).status_code
        == 413
    )
    assert (
        test.post(
            "/api/login", content='{"token":', headers={"Content-Type": "application/json"}
        ).status_code
        == 422
    )
    # Reauthentication in one browser replaces its old session instead of leaking capacity.
    for _ in range(34):
        assert test.post("/api/login", json={"token": token}).status_code == 200


def test_server_does_not_leak_database_credentials_on_connection_failure(client):
    test, token = client
    result = test.get("/api/campaigns", headers={"Authorization": "Bearer " + token})
    assert result.status_code == 503
    assert "not-a-dsn" not in result.text


def test_rejections_remain_private_and_login_attempts_are_bounded(client):
    test, token = client
    for path, headers in (("/api/discovery", {}), ("/", {"Origin": "http://external.invalid"})):
        result = test.get(path, headers=headers)
        assert result.status_code in {401, 403}
        assert result.headers["cache-control"] == "no-store"
        assert result.headers["x-frame-options"] == "DENY"
    for _ in range(10):
        assert test.post("/api/login", json={"token": "incorrect"}).status_code == 401
    assert test.post("/api/login", json={"token": token}).status_code == 429


def test_daily_control_requires_auth_csrf_and_an_explicit_bounded_action(tmp_path):
    calls = []
    token = secrets.token_hex(32)
    app = create_app(
        WorkbenchSettings(
            WorkbenchData("not-a-dsn", "not-a-dsn", tmp_path),
            token,
            daily_control=lambda action: calls.append(action) or {"state": "starting"},
        )
    )
    with TestClient(app, base_url="http://127.0.0.1") as test:
        path = "/api/discovery/controller"
        assert test.post(path, json={"action": "start"}).status_code == 401
        csrf = test.get("/api/session").json()["csrf"]
        assert test.post(path, json={"action": "start"}).status_code == 403
        headers = {"X-CSRF-Token": csrf, "Origin": "http://127.0.0.1"}
        for value in ({"action": "restart"}, {"action": "start", "businesses": 500}):
            assert test.post(path, json=value, headers=headers).status_code == 422
        assert not calls
        for action in ("start", "stop"):
            assert test.post(path, json={"action": action}, headers=headers).status_code == 200
        assert calls == ["start", "stop"]


def test_unconfigured_daily_control_is_a_private_conflict(client):
    test, token = client
    csrf = test.post("/api/login", json={"token": token}).json()["csrf"]
    result = test.post(
        "/api/discovery/controller",
        json={"action": "start"},
        headers={"X-CSRF-Token": csrf, "Origin": "http://127.0.0.1"},
    )
    assert result.status_code == 409
    assert result.headers["cache-control"] == "no-store"
