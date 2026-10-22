"""Explicit operator workflow over stored records; never sends or fetches content."""

import hashlib
import ipaddress
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from pydantic import Field, model_validator

from bizdar.contracts.common import Country, Message, Money, Timestamp
from bizdar.contracts.intelligence import ServiceKind
from bizdar.platform.database import require_idle
from bizdar.platform.jobs import InputConflictError
from bizdar.platform.planning import CampaignCapacity, OfferEconomics

Channel = Literal["email", "phone", "website_form", "social", "in_person"]
Short = Annotated[str, Field(min_length=1, max_length=300)]
Evidence = Annotated[str, Field(min_length=1, max_length=4096)]


def domain_name(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("domain must be a string")
    result = value.rstrip(".").encode("idna").decode("ascii").lower()
    try:
        ipaddress.ip_address(result)
    except ValueError:
        pass
    else:
        raise ValueError("contact domains must be domain names, not IP addresses")
    if (
        len(result) > 253
        or "." not in result
        or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in result.split(".")
        )
    ):
        raise ValueError("invalid domain name")
    return result


class OfferInput(Message):
    id: UUID
    service: ServiceKind
    label: Short
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    quoted_amount: Money
    delivery_commitment: Evidence

    @model_validator(mode="after")
    def declared_economics(self):
        if "bizdar.offer_economics" in self.extensions:
            OfferEconomics.model_validate(self.extensions["bizdar.offer_economics"])
        return self


class CampaignInput(Message):
    id: UUID
    name: Short
    offer_id: UUID
    channel: Channel

    @model_validator(mode="after")
    def declared_capacity(self):
        if "bizdar.campaign_capacity" in self.extensions:
            self.extensions["bizdar.campaign_capacity"] = CampaignCapacity.model_validate(
                self.extensions["bizdar.campaign_capacity"]
            ).model_dump(mode="json")
        return self


class RouteInput(Message):
    id: UUID
    business_id: UUID
    channel: Channel
    target: Annotated[str, Field(min_length=1, max_length=2048)]
    target_domain: str | None = None
    official_domain: str
    recipient_type: Literal["corporate", "sole_trader", "individual", "unknown"]
    language: Annotated[str, Field(min_length=2, max_length=20)]
    source_record_id: UUID
    evidence_ref: Evidence
    verified_at: Timestamp
    valid_until: Timestamp

    @model_validator(mode="after")
    def canonical_route(self):
        if any(ord(character) < 32 or ord(character) == 127 for character in self.target):
            raise ValueError("contact targets cannot contain control characters")
        self.official_domain = domain_name(self.official_domain)
        if self.valid_until <= self.verified_at:
            raise ValueError("route expiry must follow verification")
        actual = None
        if self.channel == "email":
            if not re.fullmatch(r"[^\s@]+@[^\s@]+", self.target):
                raise ValueError("email must be an explicit address")
            local, host = self.target.rsplit("@", 1)
            actual = domain_name(host)
            self.target = local + "@" + actual  # Local part case is preserved.
        elif self.channel in {"website_form", "social"}:
            parsed = urlsplit(self.target)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.fragment
            ):
                raise ValueError("route URL must be an explicit credential-free HTTPS URL")
            actual = domain_name(parsed.hostname)
            if parsed.port not in (None, 443):
                raise ValueError("route URLs must use HTTPS port 443")
            self.target = urlunsplit(("https", actual, parsed.path or "/", parsed.query, ""))
        elif self.channel == "phone" and not re.fullmatch(r"\+[1-9][0-9]{6,14}", self.target):
            raise ValueError("phone route must use an explicit international number")
        if self.target_domain is not None and domain_name(self.target_domain) != actual:
            raise ValueError("target domain differs from canonical route")
        self.target_domain = actual
        self.language = self.language.lower()
        return self

    @property
    def contact_hash(self):
        return hashlib.sha256(self.target.encode()).hexdigest()


class PolicyInput(Message):
    id: UUID
    campaign_id: UUID
    country: Country
    sender_country: Country
    recipient_type: Literal["corporate", "sole_trader", "individual"]
    channel: Channel
    language: Annotated[str, Field(min_length=2, max_length=20)]
    basis: Annotated[str, Field(min_length=1, max_length=500)]
    rule_version: Annotated[str, Field(min_length=1, max_length=100)]
    evidence_ref: Evidence
    reviewed_at: Timestamp
    valid_until: Timestamp

    @model_validator(mode="after")
    def valid_interval(self):
        if self.valid_until <= self.reviewed_at:
            raise ValueError("policy expiry must follow review")
        self.language = self.language.lower()
        return self


class ReviewInput(Message):
    id: UUID
    business_id: UUID
    opportunity_id: UUID
    campaign_id: UUID
    route_id: UUID
    prediction_id: UUID
    evidence_ref: Evidence


class AttemptInput(Message):
    id: UUID
    review_id: UUID
    attempted_at: Timestamp
    evidence_ref: Evidence


class EligibilityError(ValueError):
    """An explicit current-state gate blocks an action; scores cannot override it."""


def record_workflow(conn: psycopg.Connection, request: Message, *, actor: str) -> UUID:
    require_idle(conn)
    if not isinstance(actor, str) or not 1 <= len(actor.strip()) <= 100:
        raise ValueError("workflow requires an operator identity")
    kinds = {
        OfferInput: "offer",
        CampaignInput: "campaign",
        RouteInput: "route",
        PolicyInput: "policy",
        ReviewInput: "review",
        AttemptInput: "attempt",
    }
    if type(request) not in kinds:
        raise ValueError("unknown workflow message")
    request = type(request).model_validate(request.model_dump(mode="json"))
    try:
        with conn.transaction():
            conn.execute("SET LOCAL lock_timeout='5s'")
            conn.execute("SET LOCAL statement_timeout='10s'")
            return conn.execute(
                "SELECT bizdar_workflow_record(%s,%s,%s) AS id",
                (kinds[type(request)], Jsonb(request.model_dump(mode="json")), actor),
            ).fetchone()["id"]
    except psycopg.DatabaseError as error:
        if error.sqlstate == "BZ001":
            raise InputConflictError("workflow ID reused with different inputs") from error
        if error.sqlstate == "BZ003":
            raise EligibilityError(
                "current eligibility or review does not permit this operation"
            ) from error
        if error.sqlstate in {"22023", "23514", "23503", "23502", "23505"}:
            raise ValueError(
                "workflow input violates ownership, time or uniqueness requirements"
            ) from error
        raise


def action_eligibility(conn: psycopg.Connection, request: ReviewInput) -> dict:
    require_idle(conn)
    result = conn.execute(
        "SELECT bizdar_action_eligibility(%s,%s,%s,%s,%s) AS result",
        (
            request.business_id,
            request.opportunity_id,
            request.campaign_id,
            request.route_id,
            request.prediction_id,
        ),
    ).fetchone()["result"]
    result["review_capacity"] = conn.execute(
        "SELECT bizdar_review_capacity(%s,%s) AS result", (request.campaign_id, request.business_id)
    ).fetchone()["result"]
    return result
