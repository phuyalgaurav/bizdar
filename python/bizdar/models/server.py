"""Private bounded typed-decision/schema endpoint. It never browses or loads on import."""

import json

from bizdar.contracts.intelligence import SchemaDecisionRequest
from bizdar.models.decisions import MODEL_ID, MODEL_REVISION, DecisionRequest
from bizdar.models.k2 import ContextLimitError, ModelBusyError
from bizdar.models.schema import decide_schema


def create_app(runtime):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import JSONResponse
    from pydantic import ValidationError
    from starlette.concurrency import run_in_threadpool
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    app = FastAPI(title="Bizdar K2 typed decisions", docs_url=None, redoc_url=None)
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
        return {
            "ready": True,
            "model_id": MODEL_ID,
            "model_revision": MODEL_REVISION,
            "device": runtime.device,
            "dtype": runtime.dtype,
            "max_tokens": runtime.max_tokens,
            "max_active_inference": 1,
        }

    @app.post("/v1/systemone")
    async def systemone(request: Request):
        try:
            decision = DecisionRequest.model_validate(await read(request))
        except ValidationError:
            raise HTTPException(422, "invalid bounded typed decision request") from None
        try:
            response = await run_in_threadpool(runtime.decide, decision)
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
            result = await run_in_threadpool(decide_schema, value, runtime)
            return result.model_dump(mode="json")
        except ValueError:
            raise HTTPException(422, "invalid semantic schema request") from None

    return app
