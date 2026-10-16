"""Shared scalar definitions. Network access is never performed during validation."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, JsonValue


def as_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


Timestamp = Annotated[AwareDatetime, AfterValidator(as_utc)]
Sha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
Country = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
ArtifactPath = Annotated[str, Field(pattern=r"^sha256/[a-f0-9]{2}/[a-f0-9]{64}$", max_length=74)]
PayloadRef = Annotated[str, Field(pattern=r"^(urn:sha256:[a-f0-9]{64}|record:[a-f0-9-]{36})$")]
Money = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,11})(\.[0-9]{1,6})?$")]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Message(Record):
    schema_version: Literal["1.0"]
    extensions: dict[str, JsonValue] = Field(default_factory=dict)
