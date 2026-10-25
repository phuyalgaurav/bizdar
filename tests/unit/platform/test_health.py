import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from bizdar.platform import health
from bizdar.platform.config import load_config
from bizdar.platform.search_limits import PROFILE, PROFILE_LIMITS
from tests.support.paths import ROOT


@contextmanager
def server(routes):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            code, content_type, body, extra = routes.get(self.path, (404, "text/plain", b"", {}))
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            for name, value in extra.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=http.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{http.server_port}"
    finally:
        http.shutdown()
        http.server_close()
        worker.join()


def response(value):
    return (200, "application/json", json.dumps(value).encode(), {})


def test_readiness_cache_serializes_callers_and_does_not_run_search_or_inference(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    calls = []

    def probe(config, root, dsn):
        calls.append((root, dsn))
        return {"services_probed": True, "ready": False, "services": {}}

    monkeypatch.setattr(health, "probe_services", probe)
    monitor = health.CachedServiceProbe(load_config(ROOT / "config/runtime.toml"), ROOT, "private")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: monitor(), range(16)))
    assert len(calls) == 1 and all(result == results[0] for result in results)
    assert results[0]["ready"] is False and results[0]["cache_seconds"] == 30
    monitor._expires = 0
    monitor()
    assert len(calls) == 2


def test_real_http_probes_check_model_pin_private_search_and_engine_failures(monkeypatch):
    config = load_config(ROOT / "config/runtime.toml")
    routes = {
        "/health": response(
            {"ready": True, "model_id": config.model.id, "model_revision": config.model.revision}
        ),
        "/config": response(
            {
                "public_instance": False,
                "engines": [{"name": name, "enabled": True} for name in ("brave", "duckduckgo")],
            }
        ),
        "/bizdar/search-profile": response(PROFILE_LIMITS),
        (
            "/bizdar/search/v2?q=test&format=json&engines=brave%2Cduckduckgo&language=en&pageno=1"
        ): response(
            {
                "_bizdar_search_profile": PROFILE,
                "results": [{"title": "PRIVATE_CONTACT"}],
                "unresponsive_engines": [["brave", "SECRET_ERROR"]],
            }
        ),
    }
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setattr(health, "_database", lambda *args: {"ready": True})
    with server(routes) as origin:
        config.model.base_url = config.search.base_url = origin
        report = health.probe_services(config, ROOT, "secret")
        assert report["ready"] is True
        report = health.probe_services(config, ROOT, "secret", search_query="test")
        assert report["ready"] is False
        assert report["services"]["search"]["failed_engines"] == ["brave"]
        assert "PRIVATE_CONTACT" not in json.dumps(report)
        assert "SECRET_ERROR" not in json.dumps(report)
        routes["/bizdar/search-profile"] = response(dict(PROFILE_LIMITS, body_limit=8 << 20))
        assert health.probe_services(config, ROOT, "secret")["services"]["search"]["ready"] is False
        routes["/bizdar/search-profile"] = response(dict(PROFILE_LIMITS, engine_requests=True))
        assert health.probe_services(config, ROOT, "secret")["services"]["search"]["ready"] is False
        routes["/bizdar/search-profile"] = response(PROFILE_LIMITS)
        routes["/health"] = response(
            {"ready": True, "model_id": config.model.id, "model_revision": "wrong"}
        )
        assert health._model(config, 1)["ready"] is False
        routes["/config"] = response({"public_instance": True, "engines": []})
        assert health.probe_services(config, ROOT, "secret")["ready"] is False


@pytest.mark.parametrize(
    "route",
    [
        (302, "text/plain", b"", {"Location": "http://external.invalid/secret"}),
        (200, "text/html", b"<html>Fake ready</html>", {}),
        (200, "application/json", b"x" * (256 * 1024 + 1), {}),
        response([]),
    ],
)
def test_probes_reject_redirect_html_oversize_and_nonobject(route):
    with server({"/probe": route}) as origin, pytest.raises(ValueError):
        health._json(origin, "/probe", 1)


def test_probe_failure_never_leaks_exception_credentials(monkeypatch):
    config = load_config(ROOT / "config/runtime.toml")

    def fail(*args):
        raise RuntimeError("postgresql://user:SECRET_PASSWORD@localhost/test")

    monkeypatch.setattr(health, "_database", fail)
    monkeypatch.setattr(health, "_model", fail)
    monkeypatch.setattr(health, "_search", fail)
    result = health.probe_services(config, ROOT, "SECRET_DSN")
    assert not result["ready"]
    assert "SECRET" not in json.dumps(result)
    assert all(s["reason"] == "probe_failed" for s in result["services"].values())


@pytest.mark.parametrize("timeout,query", [(0, None), (31, None), (1, ""), (1, " " * 10)])
def test_probe_rejects_invalid_limits_before_requests(timeout, query):
    with pytest.raises(ValueError):
        health.probe_services(
            load_config(ROOT / "config/runtime.toml"),
            ROOT,
            None,
            timeout=timeout,
            search_query=query,
        )


def test_health_cli_redacts_credentials_in_invalid_configuration(tmp_path, monkeypatch):
    import sys

    from bizdar.platform.cli import main

    config = tmp_path / "invalid.toml"
    config.write_text(
        (ROOT / "config/runtime.toml")
        .read_text()
        .replace("http://127.0.0.1:8888", "http://user:SECRET_PASSWORD@127.0.0.1:8888")
    )
    monkeypatch.setenv("BIZDAR_CONFIG", str(config))
    monkeypatch.setattr(sys, "argv", ["bizdar", "--root", str(ROOT), "health"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert "Invalid runtime configuration" in str(exc.value)
    assert "SECRET_PASSWORD" not in str(exc.value)
