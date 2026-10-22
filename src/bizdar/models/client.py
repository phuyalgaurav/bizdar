"""Bounded client for the fixed local K2 service; no redirects or proxy inheritance."""

import json
from urllib.parse import urlsplit

from bizdar.contracts.intelligence import SchemaDecisionRequest, SchemaDecisionResult
from bizdar.models.decisions import DecisionRequest, DecisionResponse, validate_response
from bizdar.models.k2 import ContextLimitError, ModelBusyError
from bizdar.models.schema import validate_schema_result


class LocalDecisionClient:
    def __init__(self, base_url: str, *, timeout: float = 30):
        url = urlsplit(base_url)
        if url.port is not None and not 1 <= url.port <= 65535:
            raise ValueError("invalid model service port")
        if (
            url.scheme not in {"http", "https"}
            or url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or url.path not in {"", "/"}
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise ValueError("model client requires a fixed local service origin")
        if not 0 < timeout <= 300:
            raise ValueError("invalid model request timeout")
        self.base_url, self.timeout = base_url.rstrip("/"), timeout

    def decide(self, request: DecisionRequest) -> DecisionResponse:
        result = DecisionResponse.model_validate(
            self._post("/v1/systemone", request.model_dump(mode="json"))
        )
        return validate_response(request, result)

    def decide_schema(self, request: SchemaDecisionRequest) -> SchemaDecisionResult:
        result = SchemaDecisionResult.model_validate(
            self._post("/v1/schema-decisions", request.model_dump(mode="json"))
        )
        return validate_schema_result(request, result)

    def _post(self, path: str, payload: dict) -> dict:
        import httpx

        try:
            with httpx.Client(
                timeout=self.timeout, trust_env=False, follow_redirects=False
            ) as client:
                with client.stream("POST", self.base_url + path, json=payload) as response:
                    if response.status_code == 413:
                        raise ContextLimitError("local K2 rejected the token budget")
                    if response.status_code == 429:
                        raise ModelBusyError("local K2 queue full or response deadline exceeded")
                    response.raise_for_status()
                    body = bytearray()
                    for block in response.iter_bytes():
                        if len(body) + len(block) > 256 * 1024:
                            raise ValueError("model response exceeds byte limit")
                        body.extend(block)
            return json.loads(body)
        except httpx.HTTPError as error:
            raise RuntimeError("local K2 service unavailable or rejected the request") from error
