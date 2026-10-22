"""Explicit synthetic hardware-correctness checks, never a domain accuracy benchmark."""

import hashlib
import importlib.metadata
import json
import platform
import statistics
from pathlib import Path

from bizdar.models.decisions import MODEL_ID, MODEL_REVISION, DecisionQuestion, DecisionRequest


def _delta(first, second):
    return max(
        abs(first.answers[key].probabilities[option] - second.answers[key].probabilities[option])
        for key in first.answers
        for option in first.answers[key].probabilities
    )


def benchmark(runtime, fixture_path: Path) -> dict:
    import torch

    cases = json.loads(fixture_path.read_text())
    if not cases or any(case.get("synthetic") is not True for case in cases):
        raise ValueError("hardware smoke benchmark only accepts explicitly synthetic cases")
    first_request = DecisionRequest.model_validate(cases[0]["request"])
    warmup = runtime.decide(first_request)
    outputs, timings, correct, total = [], [], 0, 0
    for case in cases:
        response = runtime.decide(DecisionRequest.model_validate(case["request"]))
        timings.append(response.latency_ms)
        for key, expected in case["expected"].items():
            total += 1
            correct += response.answers[key].selected == expected
        outputs.append(
            {
                "id": case["id"],
                "expected": case["expected"],
                "response": response.model_dump(mode="json"),
            }
        )
    original = runtime.decide(first_request)
    repeated = runtime.decide(first_request)
    augmented = first_request.model_copy(deep=True)
    augmented.questions["isolation_probe"] = DecisionQuestion(
        type="noul", instructions="This state contains a business-related statement."
    )
    additional = runtime.decide(augmented)
    isolation_delta = _delta(original, additional)
    parity, original_device = None, runtime.device
    if original_device in {"mps", "cuda"}:
        try:
            runtime.model.to("cpu")
            runtime.device = "cpu"
            cpu = runtime.decide(first_request)
            difference = _delta(original, cpu)
            parity = {
                "case_id": cases[0]["id"],
                "devices": [original_device, "cpu"],
                "max_absolute_probability_delta": difference,
                "tolerance": 0.001,
                "within_tolerance": difference <= 0.001,
                "same_selected_options": all(
                    original.answers[key].selected == cpu.answers[key].selected
                    for key in original.answers
                ),
                "cpu_response": cpu.model_dump(mode="json"),
            }
        finally:
            runtime.model.to(original_device)
            runtime.device = original_device
    sorted_times = sorted(timings)
    index95 = min(len(timings) - 1, int(0.95 * len(timings)))
    return {
        "model_id": MODEL_ID,
        "model_revision": MODEL_REVISION,
        "purpose": "synthetic typed-head and hardware smoke checks",
        "domain_accuracy_validated": False,
        "laya_superiority_validated": False,
        "fixture_sha256": hashlib.sha256(fixture_path.read_bytes()).hexdigest(),
        "hardware": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "implementation_sha256": {
            name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
            for name in ("k2.py", "decisions.py", "benchmark.py")
        },
        "versions": {
            name: importlib.metadata.version(name)
            for name in ("torch", "transformers", "safetensors")
        },
        "device": original_device,
        "dtype": runtime.dtype,
        "unused_generation_head_parameters_omitted": runtime.unused_lm_head_parameters,
        "max_tokens": runtime.max_tokens,
        "warmup_ms": warmup.latency_ms,
        "p50_ms": statistics.median(timings),
        "p95_ms": sorted_times[index95],
        "timed_requests": len(timings),
        "expected_choice_correct": correct,
        "expected_choice_total": total,
        "repetition_max_delta": _delta(original, repeated),
        "question_isolation_max_delta": isolation_delta,
        "question_isolation_tolerance": 0.0001,
        "question_isolation_passed": isolation_delta <= 0.0001,
        "device_parity": parity,
        "cases": outputs,
        "mps_allocated_bytes": torch.mps.current_allocated_memory()
        if original_device == "mps"
        else None,
    }
