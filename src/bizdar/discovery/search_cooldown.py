"""Scheduling hints from actual Go host holds; never search results or permission to fetch."""

import hashlib
import threading
from datetime import UTC, datetime
from pathlib import Path

from bizdar.discovery.preview import canonical


class SearchCooldowns:
    """Bounded, process-local negative cache shared by research workers.

    Go remains authoritative on every dispatch. Retain only its explicit shared
    egress deferrals, scoped to the same state directory, origin and provider set.
    A process restart clears hints; reading them never extends a host deadline.
    """

    def __init__(self, limit=128):
        self._limit = limit
        self._deadlines = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(root, environment, request):
        state = Path(environment.get("BIZDAR_EGRESS_STATE_DIR") or "data/acquisition/egress")
        if not state.is_absolute():
            state = Path(root) / state
        return (str(state.resolve()), request["origin"], tuple(sorted(request["engines"])))

    def deferred(self, root, environment, request, *, now=None):
        now = now or datetime.now(UTC)
        key = self._key(root, environment, request)
        with self._lock:
            self._prune(now)
            until = self._deadlines.get(key)
        if until is None:
            return None
        # No input_ref, artifact, capture time or reservation from another query.
        return {
            "status": "deferred",
            "error_kind": "shared_egress_cooldown",
            "available_at": until.isoformat(),
            "deferred_by": "retained_host_cooldown",
        }

    def remember(self, root, environment, request, report, *, now=None):
        if (
            report.get("version") != "local-business-search-run-v1"
            or report.get("status") != "deferred"
            or report.get("error_kind") != "shared_egress_cooldown"
            or report.get("input_ref")
            != "urn:sha256:" + hashlib.sha256(canonical(request)).hexdigest()
        ):
            return
        try:
            until = datetime.fromisoformat(report["available_at"].replace("Z", "+00:00"))
        except (KeyError, AttributeError, TypeError, ValueError):
            return
        now = now or datetime.now(UTC)
        if until.tzinfo is None or until <= now:
            return
        key = self._key(root, environment, request)
        with self._lock:
            self._prune(now)
            # Concurrent reports may observe a later authoritative hold. Keep
            # the later actual deadline, never a newly calculated retry delay.
            self._deadlines[key] = max(until, self._deadlines.get(key, until))
            if len(self._deadlines) > self._limit:
                del self._deadlines[next(iter(self._deadlines))]

    def _prune(self, now):
        for key in [key for key, until in self._deadlines.items() if until <= now]:
            del self._deadlines[key]


SEARCH_COOLDOWNS = SearchCooldowns()
