"""Read-only service probes, separate from configuration validation and model inference."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from bizdar.platform.config import RuntimeConfig
from bizdar.platform.database import connect
from bizdar.platform.search_limits import PROFILE, PROFILE_LIMITS


class CachedServiceProbe:
    """At most one fixed-origin readiness probe per 30 seconds; never runs search/inference."""

    def __init__(self, config: RuntimeConfig, root: Path, dsn: str):
        self.config, self.root, self.dsn = config, root, dsn
        self._lock = threading.Lock()
        self._expires = 0
        self._result = None

    def __call__(self):
        with self._lock:
            if time.monotonic() >= self._expires:
                checked_at = datetime.now(UTC).isoformat()
                self._result = {
                    **probe_services(self.config, self.root, self.dsn),
                    "checked_at": checked_at,
                    "cache_seconds": 30,
                }
                self._expires = time.monotonic() + 30
            return self._result


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("service redirects are not allowed")


def _json(origin: str, path: str, timeout: float) -> dict:
    # Local probes must not inherit HTTP_PROXY or follow redirects outside their fixed origin.
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    with opener.open(origin.rstrip("/") + path, timeout=timeout) as response:
        if response.headers.get_content_type() != "application/json":
            raise ValueError("service did not return JSON")
        body = response.read(256 * 1024 + 1)
    if len(body) > 256 * 1024:
        raise ValueError("health response exceeds limit")
    result = json.loads(body)
    if not isinstance(result, dict):
        raise ValueError("health response must be an object")
    return result


def _database(dsn: str | None, migrations: Path) -> dict:
    if not dsn:
        return {"ready": False, "reason": "database_url_missing"}
    with connect(dsn) as conn:
        conn.execute("SET statement_timeout = '3s'")
        conn.execute("SELECT 1")
        applied = {
            row["name"]: row["sha256"]
            for row in conn.execute("SELECT name, sha256 FROM bizdar_schema_migrations")
        }
        expected = {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in migrations.glob("*.sql")
        }
        ready = bool(expected) and applied == expected
        return {
            "ready": ready,
            "reason": "ready" if ready else "migration_mismatch",
            "migrations_applied": len(applied),
            "superuser": conn.execute(
                "SELECT rolsuper FROM pg_roles WHERE rolname = current_user"
            ).fetchone()["rolsuper"],
        }


def _search(config: RuntimeConfig, timeout: float, query: str | None) -> dict:
    value = _json(config.search.base_url, "/config", timeout)
    if value.get("public_instance") is not False:
        raise ValueError("search must declare a private instance")
    engines = value.get("engines")
    if not isinstance(engines, list) or not engines:
        raise ValueError("missing search engine configuration")
    names = [engine["name"] for engine in engines if engine.get("enabled") is True]
    if set(names) != {"brave", "duckduckgo"}:
        raise ValueError("unexpected search engine configuration")
    profile = _json(config.search.base_url, "/bizdar/search-profile", timeout)
    if profile != PROFILE_LIMITS or any(
        type(profile.get(key)) is not int
        for key in ("body_limit", "header_limit", "local_limit", "engine_requests")
    ):
        raise ValueError("bounded search profile is unavailable or differs")
    report = {
        "ready": True,
        "reason": "ready",
        "engines": names,
        "query_probed": False,
        "profile": PROFILE,
    }
    if query is not None:
        parameters = urlencode(
            {
                "q": query,
                "format": "json",
                "engines": ",".join(names),
                "language": "en",
                "pageno": "1",
            }
        )
        result = _json(config.search.base_url, "/bizdar/search/v2?" + parameters, timeout)
        if result.get("_bizdar_search_profile") != PROFILE:
            raise ValueError("bounded search result profile differs")
        results, failures = result.get("results"), result.get("unresponsive_engines")
        if not isinstance(results, list) or not isinstance(failures, list):
            raise ValueError("invalid JSON search response")
        # Return counts and known engine names only, never result/contact/error text.
        failed = sorted({item[0] for item in failures if item and item[0] in names})
        report.update(
            query_probed=True,
            result_count=len(results),
            failed_engines=failed,
            ready=bool(results) and not failures,
            reason="ready" if results and not failures else "search_degraded_or_empty",
        )
    return report


def _model(config: RuntimeConfig, timeout: float) -> dict:
    value = _json(config.model.base_url, "/health", timeout)
    ready = (
        value.get("ready") is True
        and value.get("model_id") == config.model.id
        and value.get("model_revision") == config.model.revision
    )
    return {
        "ready": ready,
        "reason": "ready" if ready else "model_unready_or_revision_mismatch",
        "inference_probed": False,
    }


def model_readiness(config: RuntimeConfig, *, timeout: float = 1) -> dict:
    """Bounded local readiness for admission; never consumes a score attempt."""
    try:
        return _model(config, timeout)
    except (OSError, ValueError):
        return {"ready": False, "reason": "model_unavailable", "inference_probed": False}


def probe_services(
    config: RuntimeConfig,
    root: Path,
    dsn: str | None,
    *,
    timeout: float = 3,
    search_query: str | None = None,
) -> dict:
    if not 0 < timeout <= 30:
        raise ValueError("probe timeout must be greater than zero and at most 30 seconds")
    if search_query is not None and not 1 <= len(search_query.strip()) <= 200:
        raise ValueError("commissioning search query must contain 1 to 200 characters")

    def checked(function, *args):
        start = time.monotonic()
        try:
            result = function(*args)
        except Exception:
            # Network/SQL exceptions may echo secrets or untrusted response bodies.
            result = {"ready": False, "reason": "probe_failed"}
        result["elapsed_ms"] = round((time.monotonic() - start) * 1000, 2)
        return result

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {
            "postgres": pool.submit(checked, _database, dsn, root / "db/migrations"),
            "search": pool.submit(checked, _search, config, timeout, search_query),
            "model": pool.submit(checked, _model, config, timeout),
        }
        services = {name: future.result() for name, future in futures.items()}
    return {
        "services_probed": True,
        "ready": all(s["ready"] for s in services.values()),
        "services": services,
    }
