"""Bounded typed inference messages, independent of the heavyweight runtime."""

import math
import re
from typing import Annotated, Literal

from pydantic import Field, JsonValue, model_validator

from bizdar.contracts.common import Record, Revision

MODEL_ID = "IFM/K2-Type-0.9B"
MODEL_REVISION = "0648c43e30d20d85b621e3604c397f8af4d5b1de"


class DecisionQuestion(Record):
    type: Literal["choice", "noul", "score"]
    instructions: Annotated[str, Field(min_length=1, max_length=2000)]
    criteria: dict[str, str] | list[str] | None = None

    @model_validator(mode="after")
    def check_options(self):
        if self.type == "choice":
            if not isinstance(self.criteria, dict) or not 2 <= len(self.criteria) <= 16:
                raise ValueError("choice needs 2..16 named options")
        elif self.type == "score":
            if not isinstance(self.criteria, list) or not 2 <= len(self.criteria) <= 16:
                raise ValueError("score needs 2..16 ordered levels")
        elif self.criteria is not None and (
            not isinstance(self.criteria, dict) or set(self.criteria) != {"false", "true"}
        ):
            raise ValueError("noul criteria must define false and true")
        options = self.criteria or {}
        values = list(options.values()) if isinstance(options, dict) else options
        keys = list(options) if isinstance(options, dict) else values
        if any(not value or len(value) > 1000 for value in values):
            raise ValueError("option descriptions must contain 1..1000 characters")
        if any(not key or len(key) > 100 for key in keys) or len(set(keys)) != len(keys):
            raise ValueError("options must be unique, nonempty and bounded")
        return self

    def option_keys(self) -> list[str]:
        if self.type == "noul":
            return ["false", "true"]
        if self.type == "score":
            return [str(i) for i in range(len(self.criteria))]
        return list(self.criteria)


class DecisionRequest(Record):
    state: str | dict[str, JsonValue]
    questions: Annotated[dict[str, DecisionQuestion], Field(min_length=1, max_length=8)]

    @model_validator(mode="after")
    def bounded(self):
        import json

        if len(json.dumps(self.state, ensure_ascii=False)) > 16000:
            raise ValueError("state exceeds 16000 characters")
        if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", key) for key in self.questions):
            raise ValueError("invalid question ID")
        return self


class DecisionAnswer(Record):
    probabilities: dict[str, float]
    temperature_scaled_logits: list[float]
    selected: str
    chance_adjusted_confidence: Annotated[float, Field(ge=0, le=1)] | None = None
    expected_level: float | None = None

    @model_validator(mode="after")
    def distribution(self):
        values = list(self.probabilities.values())
        if not 2 <= len(values) <= 16 or self.selected not in self.probabilities:
            raise ValueError("missing selected option")
        if any(not math.isfinite(p) or not 0 <= p <= 1 for p in values):
            raise ValueError("invalid probability")
        if abs(sum(values) - 1) > 1e-5 or len(values) != len(self.temperature_scaled_logits):
            raise ValueError("invalid distribution dimensions or sum")
        if any(not math.isfinite(x) for x in self.temperature_scaled_logits):
            raise ValueError("nonfinite logit")
        maximum = max(self.temperature_scaled_logits)
        exponentials = [math.exp(value - maximum) for value in self.temperature_scaled_logits]
        denominator = sum(exponentials)
        if any(
            abs(p - value / denominator) > 1e-5
            for p, value in zip(values, exponentials, strict=True)
        ):
            raise ValueError("probabilities disagree with temperature-scaled logits")
        best = max(self.probabilities, key=self.probabilities.get)
        if best != self.selected:
            raise ValueError("selected option does not maximize probability")
        return self


class DecisionResponse(Record):
    model_id: Literal["IFM/K2-Type-0.9B"] = MODEL_ID
    model_revision: Revision = MODEL_REVISION
    answers: dict[str, DecisionAnswer]
    input_tokens: Annotated[int, Field(gt=0)]
    latency_ms: Annotated[float, Field(ge=0)]
    device: Literal["cpu", "mps", "cuda"]
    dtype: str


def validate_response(request: DecisionRequest, response: DecisionResponse) -> DecisionResponse:
    response = DecisionResponse.model_validate(response.model_dump(mode="json"))
    if response.model_revision != MODEL_REVISION or set(response.answers) != set(request.questions):
        raise ValueError("response revision/questions do not match the request")
    for key, question in request.questions.items():
        if list(response.answers[key].probabilities) != question.option_keys():
            raise ValueError("response options/order do not match the request")
    return response
