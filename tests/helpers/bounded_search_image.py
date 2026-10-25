"""Run inside the candidate image. All provider responses are local fixtures."""

import asyncio
import gzip
import json
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from searx.bizdar_bounded import BODY_LIMIT, PROFILE, begin_engine, end_engine
from searx.network.client import new_client

counts = Counter()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_GET(self):
        counts[self.path] += 1
        if self.path == "/disconnect":
            self.close_connection = True
            return
        self.send_response(302 if self.path == "/redirect" else 200)
        if self.path == "/redirect":
            self.send_header("Location", "/small")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/headers":
            for i in range(100):
                self.send_header(f"X-Pad-{i}", "x" * 1024)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
            return
        if self.path == "/chunked":
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                for _ in range(BODY_LIMIT // 16384 + 2):
                    self.wfile.write(b"4000\r\n" + b"x" * 16384 + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        body = b"ok"
        if self.path == "/declared":
            self.send_header("Content-Length", str(BODY_LIMIT + 1))
            self.end_headers()
            self.close_connection = True
            return
        if self.path == "/gzip":
            body = gzip.compress(b"x" * (BODY_LIMIT + 1))
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, *_):
        # Clients deliberately abort oversized fixture responses.
        pass


server = QuietServer(("127.0.0.1", 0), Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
origin = f"http://127.0.0.1:{server.server_port}"


async def probe_transport():
    from searx.network.network import Network

    client = new_client(
        enable_http=True,
        verify=True,
        enable_http2=True,
        enable_http3=False,
        max_connections=2,
        proxies={},
        local_address=None,
        max_redirects=30,
        impersonate="none",
    )
    outcomes = {}
    try:
        small = await client.get(origin + "/small", timeout=3)
        assert small.status_code == 200 and small.content == b"ok"
        for path in ["declared", "chunked", "gzip", "headers"]:
            try:
                await client.get(origin + "/" + path, timeout=3)
            except Exception as error:
                code = getattr(error, "code", None)
                assert code in {23, 63} or "bounded search response" in str(error), (
                    path,
                    type(error).__name__,
                    code,
                )
                outcomes[path] = {
                    "rejected": True,
                    "error_type": type(error).__name__,
                    "code": code,
                }
            else:
                raise AssertionError(path + " exceeded its cap without rejection")
        before = counts["/small"]
        redirected = await client.get(origin + "/redirect", allow_redirects=True, timeout=3)
        assert redirected.status_code == 302 and counts["/small"] == before
        network = Network(enable_http=True)

        async def get_client(self, **_):
            return client

        original = Network.get_client
        Network.get_client = get_client
        try:
            for path in ["redirect", "disconnect"]:
                before = counts["/" + path]
                try:
                    await network.request("GET", origin + "/" + path, timeout=3)
                except Exception:
                    pass
                else:
                    raise AssertionError("network accepted " + path)
                assert counts["/" + path] == before + 1, (path, dict(counts))
        finally:
            Network.get_client = original
        return outcomes
    finally:
        await client.aclose()


try:
    outcomes = asyncio.run(probe_transport())
    import searx.engines
    import searx.network
    from searx.result_types import EngineResults
    from searx.webapp import app

    # The image must expose the guarded route and reject unsupported parameters
    # without making any external requests.
    with app.test_client() as client:
        before = dict(counts)
        profile = client.get("/bizdar/search-profile")
        assert profile.status_code == 200 and profile.json == {
            "profile": PROFILE,
            "body_limit": BODY_LIMIT,
            "header_limit": 64 << 10,
            "local_limit": 512 << 10,
            "engine_requests": 1,
        }
        assert dict(counts) == before
        bad = client.get("/bizdar/search/v2")
        assert bad.status_code == 400 and bad.json["error"] == "unsupported bounded search request"
    for name in ("brave", "duckduckgo"):
        engine = searx.engines.engines[name]
        searx.network.get_network(name).enable_http = True

        def fixture_request(query, params, selected=name):
            path = "/chunked" if selected == "duckduckgo" and "overflow" in query else "/small"
            params.update(url=origin + path, method="GET")

        def fixture_response(_):
            results = EngineResults()
            results.add(
                results.types.MainResult(
                    url="https://company.example/",
                    title="Synthetic company",
                    content="Fixture only",
                )
            )
            return results

        engine.request, engine.response = fixture_request, fixture_response
    params = {
        "q": "bounded small",
        "format": "json",
        "engines": "brave,duckduckgo",
        "language": "en",
        "pageno": "1",
    }
    with app.test_client() as client:
        complete = client.get("/bizdar/search/v2", query_string=params)
        assert complete.status_code == 200, complete.status_code
        assert complete.json["_bizdar_search_profile"] == PROFILE
        assert complete.headers["X-Bizdar-Search-Profile"] == PROFILE
        assert complete.json["results"] and complete.json["unresponsive_engines"] == [], (
            complete.json
        )
        partial = client.get("/bizdar/search/v2", query_string=dict(params, q="bounded overflow"))
        assert partial.status_code == 200
        assert partial.json["results"] and partial.json["unresponsive_engines"], partial.json
        assert any(row[0] == "duckduckgo" for row in partial.json["unresponsive_engines"])
    searx.network.set_context_network_name("brave")
    searx.network.get_context_network().enable_http = True
    before = counts["/small"]
    begin_engine()
    try:
        first = searx.network.get(origin + "/small", timeout=3)
        assert first.content == b"ok"
        try:
            searx.network.get(origin + "/small", timeout=3)
        except ValueError:
            pass
        else:
            raise AssertionError("second engine subrequest was dispatched")
    finally:
        end_engine()
    assert counts["/small"] == before + 1
    print(
        json.dumps(
            {
                "profile": PROFILE,
                "oversize_cases": outcomes,
                "redirects_followed": 0,
                "hidden_retry_dispatched": False,
                "second_engine_request_dispatched": False,
                "external_provider_calls": 0,
                "complete_route_validated": True,
                "oversized_engine_reported_unresponsive": True,
                "fixture_requests": dict(counts),
            }
        )
    )
finally:
    server.shutdown()
    server.server_close()
