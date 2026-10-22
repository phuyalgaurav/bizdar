"""Private bounded typed-decision/schema endpoint. It never browses or loads on import."""

import json
import os
import time
from contextlib import asynccontextmanager

from bizdar.contracts.intelligence import SchemaDecisionRequest
from bizdar.models.decisions import MODEL_ID, MODEL_REVISION, DecisionRequest
from bizdar.models.k2 import ContextLimitError, ModelBusyError
from bizdar.models.scheduler import InferenceScheduler
from bizdar.models.schema import decide_schema


class _SchemaBackend:
    def __init__(self, scheduler):
        self.scheduler, self.deadline = scheduler, time.monotonic() + 20

    def decide(self, request):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ModelBusyError("schema request response deadline exceeded")
        return self.scheduler.decide(request, task_class="schema", timeout=remaining)


def create_app(runtime, *, queue_per_class: int = 4, decision_timeout: float = 10):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import JSONResponse
    from pydantic import ValidationError
    from starlette.concurrency import run_in_threadpool
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    @asynccontextmanager
    async def lifespan(app):
        app.state.scheduler = InferenceScheduler(
            runtime, per_class=queue_per_class, timeout=decision_timeout
        )
        try:
            yield
        finally:
            await run_in_threadpool(app.state.scheduler.close)

    app = FastAPI(
        title="Bizdar K2 typed decisions", docs_url=None, redoc_url=None, lifespan=lifespan
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "::1"])

    @app.middleware("http")
    async def private_origin(request, call_next):
        if request.headers.get("origin"):
            return JSONResponse(
                {"detail": "browser origins cannot call the internal model service"},
                status_code=403,
            )
        return await call_next(request)

    async def read(request):
        if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
            raise HTTPException(415, "application/json required")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 64 * 1024:
                raise HTTPException(413, "request exceeds 64 KiB")
            body.extend(chunk)
        try:
            return json.loads(body)
        except (ValueError, RecursionError):
            raise HTTPException(400, "invalid JSON") from None

    @app.get("/health")
    def health():
        queue = app.state.scheduler.snapshot()
        return {
            "ready": queue["worker_alive"] and not queue["closed"],
            "model_id": MODEL_ID,
            "model_revision": MODEL_REVISION,
            "device": runtime.device,
            "dtype": runtime.dtype,
            "max_tokens": runtime.max_tokens,
            "max_active_inference": 1,
            "inference_queue": queue,
            "process_id": os.getpid(),
            "runtime_instance": os.environ.get("BIZDAR_NATIVE_INSTANCE"),
        }

    @app.post("/v1/systemone")
    async def systemone(request: Request):
        try:
            decision = DecisionRequest.model_validate(await read(request))
        except ValidationError:
            raise HTTPException(422, "invalid bounded typed decision request") from None
        try:
            response = await run_in_threadpool(app.state.scheduler.decide, decision)
            return response.model_dump(mode="json")
        except ModelBusyError:
            raise HTTPException(429, "K2 busy", headers={"Retry-After": "1"}) from None
        except ContextLimitError:
            raise HTTPException(413, "state/options/questions exceed token budget") from None
        except RuntimeError:
            raise HTTPException(503, "K2 inference unavailable") from None
        except ValueError:
            raise HTTPException(502, "invalid K2 decision response") from None

    @app.post("/v1/schema-decisions")
    async def mapping(request: Request):
        try:
            value = SchemaDecisionRequest.model_validate(await read(request))
        except ValidationError:
            raise HTTPException(422, "invalid schema decision request") from None
        if len(value.columns) > 8:
            raise HTTPException(413, "chunk schema requests to at most eight columns")
        try:
            result = await run_in_threadpool(
                decide_schema, value, _SchemaBackend(app.state.scheduler)
            )
            return result.model_dump(mode="json")
        except ModelBusyError:
            raise HTTPException(
                429, "K2 queue busy or expired", headers={"Retry-After": "1"}
            ) from None
        except ValueError:
            raise HTTPException(422, "invalid semantic schema request") from None

    return app
