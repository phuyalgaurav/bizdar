from test_api_security import client as client

from tests.support.paths import ROOT


def test_direct_routes_assets_and_captured_content_policy(client):
    test, _ = client
    for path in (
        "/",
        "/leads/00000000-0000-4000-8000-000000000006",
        "/static/app.js",
        "/static/app.css",
    ):
        result = test.get(path)
        assert result.status_code == 200
        assert result.headers["cache-control"] == "no-store"
        assert "script-src 'self'" in result.headers["content-security-policy"]
    assert "innerHTML" not in (ROOT / "src/bizdar/api/assets/app.js").read_text()
