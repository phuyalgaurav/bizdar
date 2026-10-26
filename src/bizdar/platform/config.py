"""Validated shared configuration; secrets remain in the process environment."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from bizdar.contracts.common import Record, Revision
from bizdar.platform.resources import StoragePolicy

Positive = Annotated[int, Field(strict=True, gt=0)]


class ModelConfig(Record):
    id: Literal["IFM/K2-Type-0.9B"]
    revision: Revision
    base_url: str


class SearchConfig(Record):
    base_url: str
    format: Literal["json"]
    max_engines_per_query: Annotated[int, Field(strict=True, ge=1, le=3)]
    max_concurrent_queries: Annotated[int, Field(strict=True, ge=1, le=2)]
    accounting: Literal["conservative", "exact"]


class ResourceProfile(Record):
    initial_concurrency: Positive
    max_concurrency: Positive
    requests_per_day: Positive
    bytes_per_day: Positive
    html_per_day: Positive
    catalog_per_day: Positive
    search_calls_per_day: Positive
    browser_concurrency: Positive
    domain_stages: Annotated[list[Positive], Field(min_length=1)]

    @model_validator(mode="after")
    def check_bounds(self) -> ResourceProfile:
        if self.initial_concurrency > self.max_concurrency:
            raise ValueError("initial concurrency exceeds ceiling")
        if self.domain_stages != sorted(set(self.domain_stages)):
            raise ValueError("domain stages must be strictly increasing")
        if any(stage not in {8, 20, 50} for stage in self.domain_stages):
            raise ValueError("domain stages must use the supported 8, 20 or 50 page ceilings")
        if max(self.html_per_day, self.catalog_per_day) > self.requests_per_day:
            raise ValueError("response sublimit exceeds total request ceiling")
        return self


class RuntimeConfig(Record):
    schema_version: Literal["1.0"]
    profile: Literal["bootstrap", "deep"]
    data_directory: str
    model: ModelConfig
    search: SearchConfig
    profiles: dict[str, ResourceProfile]
    storage: StoragePolicy = Field(default_factory=StoragePolicy)

    @field_validator("data_directory")
    @classmethod
    def local_data_path(cls, value: str) -> str:
        path = Path(value)
        if path.is_absolute() or ".." in path.parts or value in ("", "."):
            raise ValueError("data_directory must be a nonempty path inside the checkout")
        return value

    @model_validator(mode="after")
    def check_services(self) -> RuntimeConfig:
        if self.profile not in self.profiles:
            raise ValueError("selected resource profile is missing")
        for endpoint in (self.model.base_url, self.search.base_url):
            url = urlsplit(endpoint)
            if url.port is not None and not 1 <= url.port <= 65535:
                raise ValueError("invalid service port")
            if (
                url.scheme not in ("http", "https")
                or url.hostname not in ("127.0.0.1", "::1", "localhost")
                or url.username
                or url.password
                or url.query
                or url.fragment
                or url.path not in ("", "/")
            ):
                raise ValueError("foundation service endpoints must be fixed local HTTP(S) origins")
        return self

    @property
    def limits(self) -> ResourceProfile:
        return self.profiles[self.profile]


def load_config(path: Path) -> RuntimeConfig:
    with path.open("rb") as stream:
        return RuntimeConfig.model_validate(tomllib.load(stream))
