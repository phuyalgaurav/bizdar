"""Limits for Bizdar's pinned, search-only SearXNG image.

The Go caller still reserves the full conservative allowance before dispatch.
No truncated provider response is handed to an engine parser.
"""

import io
import re

PROFILE = "bounded-search-response-v1"
BODY_LIMIT = 2 << 20
HEADER_LIMIT = 64 << 10
LOCAL_LIMIT = 512 << 10


class BoundedBuffer(io.BytesIO):
    limit = BODY_LIMIT

    def write(self, value):
        # curl_cffi's callback stores this exception and aborts the transfer.
        # Check before writing; no prefix becomes a successful engine response.
        if len(value) > self.limit - self.tell():
            raise ValueError("bounded search response exceeds its buffer allowance")
        return super().write(value)


class HeaderBuffer(BoundedBuffer):
    limit = HEADER_LIMIT


def curl_options(supplied):
    from curl_cffi import CurlOpt

    return {
        **(supplied or {}),
        CurlOpt.MAXFILESIZE_LARGE: BODY_LIMIT,
        CurlOpt.BUFFERSIZE: 16 << 10,
        CurlOpt.FOLLOWLOCATION: 0,
        CurlOpt.MAXREDIRS: 0,
        CurlOpt.FRESH_CONNECT: 1,
        CurlOpt.FORBID_REUSE: 1,
    }


def begin_engine():
    import searx.network

    if getattr(searx.network.THREADLOCAL, "bizdar_remaining", None) is not None:
        raise ValueError("nested bounded engine query")
    searx.network.THREADLOCAL.bizdar_remaining = 1


def end_engine():
    import searx.network

    searx.network.THREADLOCAL.bizdar_remaining = None


def consume_request():
    import searx.network

    remaining = getattr(searx.network.THREADLOCAL, "bizdar_remaining", None)
    if remaining != 1:
        raise ValueError("bounded engine query has no HTTP request allowance")
    searx.network.THREADLOCAL.bizdar_remaining = 0


def install(app, search):
    import curl_cffi
    import curl_cffi.requests.utils
    import searx.engines
    import searx.network
    import searx.network.client
    import searx.network.network
    from flask import jsonify, make_response, request

    version = re.search(r"libcurl/(\d+)\.(\d+)\.(\d+)", curl_cffi.__curl_version__)
    if version is None or tuple(map(int, version.groups())) < (8, 20, 0):
        raise RuntimeError("bounded search requires libcurl decompression size enforcement")
    modules = (curl_cffi.requests.utils, searx.network, searx.network.client, searx.network.network)
    if any(getattr(module, "BIZDAR_SEARCH_PROFILE", None) != PROFILE for module in modules):
        raise RuntimeError("bounded search transport patches are incomplete")

    @app.get("/bizdar/search-profile")
    def search_profile():
        return jsonify(
            profile=PROFILE,
            body_limit=BODY_LIMIT,
            header_limit=HEADER_LIMIT,
            local_limit=LOCAL_LIMIT,
            engine_requests=1,
        )

    @app.get("/bizdar/search/v2")
    def bounded_search():
        # A separate route makes an older image fail without upstream dispatch.
        expected = {"q", "format", "engines", "language", "pageno"}
        engines = request.args.get("engines", "").split(",")
        if (
            set(request.args) != expected
            or any(len(request.args.getlist(key)) != 1 for key in expected)
            or request.args.get("format") != "json"
            or request.args.get("language") != "en"
            or request.args.get("pageno") != "1"
            or not request.args.get("q", "").strip()
            or len(request.args["q"]) > 499
            or any(c in request.args["q"] for c in "\r\n\0")
            or not 1 <= len(engines) <= 2
            or len(set(engines)) != len(engines)
            or not set(engines) <= {"brave", "duckduckgo"}
            or not set(searx.engines.engines) <= {"brave", "duckduckgo"}
            or not set(engines) <= set(searx.engines.engines)
            or any(getattr(searx.engines.engines[name], "disabled", False) for name in engines)
        ):
            return jsonify(error="unsupported bounded search request"), 400
        result = make_response(search())
        if result.status_code != 200:
            return result
        data = result.get_json()
        if not isinstance(data, dict):
            return jsonify(error="bounded search response is not JSON"), 502
        data["_bizdar_search_profile"] = PROFILE
        result = jsonify(data)
        if len(result.get_data()) > LOCAL_LIMIT:
            return jsonify(error="bounded search JSON exceeds its allowance"), 413
        result.headers["X-Bizdar-Search-Profile"] = PROFILE
        return result
