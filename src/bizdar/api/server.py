"""Authenticated private workbench. No discovery/model service starts on import."""

import asyncio
import hashlib
import hmac
import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from bizdar.api.data import WorkbenchData
from bizdar.contracts.api import CostEvent, SalesEvent, SuppressionCommand
from bizdar.contracts.common import Record
from bizdar.platform.exports import preview_export, reviewed_csv
from bizdar.platform.jobs import InputConflictError
from bizdar.platform.sales import record_cost_event, record_sales_event
from bizdar.platform.suppressions import suppress
from bizdar.platform.workflow import (
    AttemptInput,
    CampaignInput,
    EligibilityError,
    OfferInput,
    PolicyInput,
    ReviewInput,
    RouteInput,
    action_eligibility,
    record_workflow,
)

ASSETS = Path(__file__).with_name("assets")


def _same(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


@dataclass(frozen=True)
class WorkbenchSettings:
    data: WorkbenchData
    token: str = field(repr=False)
    actor: str = "local_operator"
    daily_control: Callable[[str], dict] | None = field(default=None, repr=False)

    def __post_init__(self):
        if len(self.token) < 32 or not 1 <= len(self.actor.strip()) <= 100:
            raise ValueError("workbench requires a private token and explicit operator identity")


class Login(Record):
    token: Annotated[str, Field(min_length=1, max_length=256)]


class ControllerCommand(Record):
    action: Literal["start", "stop"]


class ExportRequest(Record):
    run_id: UUID
    review_ids: Annotated[list[UUID], Field(min_length=1, max_length=200)]


class DownloadRequest(ExportRequest):
    export_id: UUID
    expected_fingerprint: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


def create_app(settings: WorkbenchSettings):
    # Bind pending requests to the configured database and fixed audit identity,
    # without disclosing credentials. Token/config rotation deliberately holds
    # an old pending request for reconciliation in its original workspace.
    workspace = hmac.new(
        settings.token.encode(),
        (settings.actor + "\0" + settings.data.reader_dsn).encode(),
        hashlib.sha256,
    ).hexdigest()
    app = FastAPI(title="Bizdar private workbench", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "::1"])
    sessions = {}
    login_failures = deque(maxlen=10)
    capacity = asyncio.Semaphore(8)

    def response(value, status=200):
        return JSONResponse(
            jsonable_encoder(value, custom_encoder={Decimal: str}), status_code=status
        )

    def secure(result):
        result.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": (
                    "default-src 'self'; script-src 'self'; style-src 'self'; "
                    "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
                    "base-uri 'none'; form-action 'self'"
                ),
            }
        )
        return result

    @app.middleware("http")
    async def private_boundary(request, call_next):
        origin = request.headers.get("origin")
        expected = str(request.base_url).rstrip("/")
        if origin and origin != expected or request.headers.get("sec-fetch-site") == "cross-site":
            return secure(response({"detail": "Cross-origin access is disabled"}, 403))
        bootstrap = request.method == "GET" and request.url.path == "/api/session"
        if request.url.path.startswith("/api/") and request.url.path != "/api/login":
            bearer = request.headers.get("authorization", "")
            token = bearer.removeprefix("Bearer ") if bearer.startswith("Bearer ") else ""
            api_authenticated = bool(token) and _same(token, settings.token)
            session_id = request.cookies.get("bizdar_session", "")
            session = sessions.get(session_id)
            if session and session["expires"] <= time.monotonic():
                sessions.pop(session_id, None)
                session = None
            if not api_authenticated and session is None and not bootstrap:
                return secure(response({"detail": "Refresh the local session"}, 401))
            if request.method not in {"GET", "HEAD"} and not api_authenticated:
                if not origin or not _same(
                    request.headers.get("x-csrf-token", ""), session["csrf"]
                ):
                    return secure(
                        response({"detail": "A current same-origin session is required"}, 403)
                    )
            request.state.csrf = session["csrf"] if session else None
        async with capacity:
            result = await call_next(request)
        return secure(result)

    async def read(request, model):
        if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
            raise HTTPException(415, "application/json required")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 65536:
                raise HTTPException(413, "Request exceeds 64 KiB")
            body.extend(chunk)
        try:
            return model.model_validate_json(body)
        except (ValueError, RecursionError):
            raise HTTPException(422, "Invalid bounded request") from None

    async def invoke(function, *args, **kwargs):
        try:
            return await run_in_threadpool(function, *args, **kwargs)
        except EligibilityError:
            raise HTTPException(
                409, "Current eligibility or reviewed content changed. Refresh and review again."
            ) from None
        except InputConflictError:
            raise HTTPException(
                409, "This request ID was already used with different inputs."
            ) from None
        except LookupError:
            raise HTTPException(404, "Stored record is unavailable") from None
        except (ValueError, ValidationError):
            raise HTTPException(422, "Invalid record, ownership, time or evidence") from None
        except (psycopg.Error, OSError):
            raise HTTPException(503, "Stored data is temporarily unavailable") from None

    def new_session(request):
        now = time.monotonic()
        for identifier in list(sessions):
            if sessions[identifier]["expires"] <= now:
                sessions.pop(identifier)
        sessions.pop(request.cookies.get("bizdar_session", ""), None)
        if len(sessions) >= 32:
            raise HTTPException(503, "Too many active sessions")
        identifier, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        sessions[identifier] = {"csrf": csrf, "expires": now + 8 * 3600}
        result = response({"csrf": csrf, "actor": settings.actor, "workspace": workspace})
        result.set_cookie(
            "bizdar_session",
            identifier,
            httponly=True,
            samesite="strict",
            max_age=8 * 3600,
            path="/",
        )
        return result

    @app.post("/api/login")
    async def login(request: Request):
        # Compatibility for existing scripted clients; the local UI needs no login.
        now = time.monotonic()
        while login_failures and login_failures[0] < now - 60:
            login_failures.popleft()
        if len(login_failures) >= 10:
            raise HTTPException(429, "Too many login attempts. Retry in one minute.")
        body = await read(request, Login)
        if not _same(body.token, settings.token):
            login_failures.append(now)
            raise HTTPException(401, "Private workbench token is incorrect")
        return new_session(request)

    @app.get("/api/session")
    async def session(request: Request):
        if request.state.csrf is None:
            return new_session(request)
        return {"csrf": request.state.csrf, "actor": settings.actor, "workspace": workspace}

    @app.post("/api/logout")
    async def logout(request: Request):
        sessions.pop(request.cookies.get("bizdar_session", ""), None)
        result = response({"signed_out": True})
        result.delete_cookie("bizdar_session", path="/")
        return result

    @app.get("/api/discovery")
    async def discovery():
        return response(await invoke(settings.data.discovery))

    @app.post("/api/discovery/controller")
    async def control_discovery(command: ControllerCommand):
        if settings.daily_control is None:
            raise HTTPException(409, "Research control is not configured for this workspace")
        try:
            return response(await invoke(settings.daily_control, command.action))
        except (OSError, ValueError, RuntimeError):
            raise HTTPException(
                409,
                "Research control is unavailable; inspect Operations and the private runtime",
            ) from None

    @app.get("/api/campaigns")
    async def campaigns():
        return response(await invoke(settings.data.campaigns))

    @app.get("/api/offers")
    async def offers():
        return response(await invoke(settings.data.offers))

    @app.get("/api/campaigns/{campaign_id}/report")
    async def campaign_report(campaign_id: UUID):
        return response(await invoke(settings.data.campaign_report, campaign_id))

    @app.get("/api/ranks/{run_id}")
    async def leads(
        run_id: UUID,
        after: int = Query(0, ge=0),
        limit: int = Query(25, ge=1, le=100),
        country: str | None = Query(None, pattern="^[A-Z]{2}$"),
        service: str | None = Query(None, max_length=100),
    ):
        return response(
            await invoke(
                settings.data.leads,
                run_id,
                after=after,
                limit=limit,
                country=country,
                service=service,
            )
        )

    @app.get("/api/leads/{business_id}")
    async def lead(business_id: UUID, campaign_id: UUID, run_id: UUID | None = None):
        return response(await invoke(settings.data.lead, business_id, campaign_id, run_id))

    @app.get("/api/predictions/{prediction_id}")
    async def prediction(prediction_id: UUID):
        return response(await invoke(settings.data.prediction, prediction_id))

    @app.get("/api/artifacts/{artifact_id}")
    async def artifact(artifact_id: UUID):
        return response(await invoke(settings.data.artifact, artifact_id))

    @app.get("/api/monitor")
    async def monitor():
        return response(await invoke(settings.data.monitor))

    @app.get("/api/ledger/{kind}/{event_id}")
    async def ledger_record(kind: str, event_id: UUID):
        return response(await invoke(settings.data.ledger_record, kind, event_id))

    def operation(function, *args, **kwargs):
        with settings.data.connection(write=True) as conn:
            return function(conn, *args, **kwargs)

    models = {
        "offer": OfferInput,
        "campaign": CampaignInput,
        "route": RouteInput,
        "policy": PolicyInput,
        "review": ReviewInput,
        "attempt": AttemptInput,
    }

    @app.post("/api/workflow/{kind}")
    async def workflow(kind: str, request: Request):
        if kind not in models:
            raise HTTPException(404, "Workflow operation unavailable")
        body = await read(request, models[kind])
        identifier = await invoke(operation, record_workflow, body, actor=settings.actor)
        return response({"id": identifier})

    @app.post("/api/eligibility")
    async def eligibility(request: Request):
        body = await read(request, ReviewInput)
        return response(await invoke(operation, action_eligibility, body))

    @app.post("/api/suppressions")
    async def suppression(request: Request):
        body = await read(request, SuppressionCommand)
        return response({"id": await invoke(operation, suppress, body, actor=settings.actor)})

    @app.post("/api/sales-events")
    async def sales(request: Request):
        body = await read(request, SalesEvent)
        return response(
            {"id": await invoke(operation, record_sales_event, body, actor=settings.actor)}
        )

    @app.post("/api/cost-events")
    async def costs(request: Request):
        body = await read(request, CostEvent)
        return response(
            {"id": await invoke(operation, record_cost_event, body, actor=settings.actor)}
        )

    @app.post("/api/exports/preview")
    async def preview(request: Request):
        body = await read(request, ExportRequest)
        return response(await invoke(operation, preview_export, body.run_id, body.review_ids))

    @app.post("/api/exports/download")
    async def download(request: Request):
        body = await read(request, DownloadRequest)
        content = await invoke(operation, reviewed_csv, **body.model_dump(), actor=settings.actor)
        return Response(
            content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="bizdar-reviewed-leads.csv"'},
        )

    app.mount("/static", StaticFiles(directory=ASSETS, check_dir=False), name="static")

    @app.get("/")
    @app.get("/leads/{business_id}")
    async def index():
        return FileResponse(ASSETS / "index.html", media_type="text/html")

    return app
