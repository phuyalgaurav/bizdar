"""Offline, reviewed K2 decision path on CPU/MPS/CUDA; no generative LM calls."""

import importlib.util
import json
import os
import threading
import time
from pathlib import Path

from bizdar.models.decisions import (
    DecisionAnswer,
    DecisionRequest,
    DecisionResponse,
    validate_response,
)
from bizdar.models.install import verify_model


class ModelBusyError(RuntimeError):
    pass


class ContextLimitError(ValueError):
    pass


def _module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class K2Runtime:
    def __init__(
        self, directory: Path, manifest: Path, *, device: str = "auto", max_tokens: int = 2048
    ):
        if not 512 <= max_tokens <= 2048:
            raise ValueError("max_tokens must be between 512 and 2048")
        verify_model(directory, manifest)
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ["TOKENIZERS_PARALLELISM"] = "false"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        os.environ["DO_NOT_TRACK"] = "1"
        import torch
        from safetensors.torch import load_file
        from transformers import AutoTokenizer

        if device == "auto":
            device = (
                "cuda"
                if torch.cuda.is_available()
                else ("mps" if torch.backends.mps.is_available() else "cpu")
            )
        if device not in {"cpu", "mps", "cuda"}:
            raise ValueError("unsupported device")
        if device == "mps" and not torch.backends.mps.is_available():
            raise ValueError("MPS is unavailable")
        if device == "cuda" and not torch.cuda.is_available():
            raise ValueError("CUDA is unavailable")
        torch.set_num_threads(min(8, os.cpu_count() or 1))
        directory = directory.resolve()
        encoding = _module(directory / "jev/encode.py", "bizdar_pinned_k2_encode")
        modeling = _module(directory / "jev/model.py", "bizdar_pinned_k2_model")
        self.tokenizer = AutoTokenizer.from_pretrained(
            directory, trust_remote_code=False, local_files_only=True
        )
        self.model = modeling.DecisionModel(str(directory), dtype=torch.float32, attn="sdpa")
        config = json.loads((directory / "decision_config.json").read_text())
        self.model.head.load_state_dict(load_file(directory / "pointer_head.safetensors"))
        self.model.temperature.fill_(config["temperature"])
        # The publisher's decision forward calls only lm.model, never lm.lm_head.
        # Keep the original checkpoint on disk but avoid moving unused generation weights.
        self.unused_lm_head_parameters = sum(p.numel() for p in self.model.lm.lm_head.parameters())
        self.model.lm.lm_head = None
        self.model.to(device).eval()
        self.device, self.dtype = device, "float32"
        self.max_tokens = max_tokens
        self.encoder = encoding.Encoder(self.tokenizer, max_tokens, max_tokens // 2)
        self.encoding = encoding
        self._lock = threading.Lock()

    def decide(self, request: DecisionRequest) -> DecisionResponse:
        request = DecisionRequest.model_validate(request.model_dump(mode="json"))
        if not self._lock.acquire(blocking=False):
            raise ModelBusyError("K2 already has an active inference")
        try:
            return self._decide(request)
        finally:
            self._lock.release()

    def _decide(self, request: DecisionRequest) -> DecisionResponse:
        import torch

        start = time.perf_counter()
        if len(self.encoder.text(self.encoding.render(request.state))) > self.encoder.max_state:
            raise ContextLimitError("state would be truncated; build a smaller evidence packet")
        record = {"state": request.state, "questions": {}}
        for key, question in request.questions.items():
            q = question.model_dump(exclude_none=True)
            q["label"] = next(iter(q["criteria"])) if question.type == "choice" else 0
            if question.type == "noul":
                q["label"] = False
            options, _ = self.encoding.options_and_target(q)
            if any(len(self.encoder.text(option)) > 128 for option in options):
                raise ContextLimitError("option would be truncated")
            record["questions"][key] = q
        encoded = self.encoder.encode(record)
        if encoded is None or encoded["qkeys"] != list(request.questions):
            raise ContextLimitError("not all questions fit the token budget")
        pad = self.tokenizer.pad_token_id
        if pad is None:
            pad = self.tokenizer.eos_token_id
        with torch.inference_mode():
            scores = self.model(self.encoding.collate([encoded], pad))
        if self.device == "mps":
            torch.mps.synchronize()
        elif self.device == "cuda":
            torch.cuda.synchronize()
        answers = {}
        for key, score in zip(encoded["qkeys"], scores, strict=True):
            question = request.questions[key]
            probabilities = torch.softmax(score.float(), -1).cpu().tolist()
            keys = question.option_keys()
            selected = max(range(len(keys)), key=probabilities.__getitem__)
            count = len(probabilities)
            answers[key] = DecisionAnswer(
                probabilities=dict(zip(keys, probabilities, strict=True)),
                temperature_scaled_logits=score.float().cpu().tolist(),
                selected=keys[selected],
                chance_adjusted_confidence=(max(probabilities) - 1 / count) / (1 - 1 / count)
                if question.type == "choice"
                else None,
                expected_level=sum(i * value for i, value in enumerate(probabilities))
                if question.type == "score"
                else None,
            )
        return validate_response(
            request,
            DecisionResponse(
                answers=answers,
                input_tokens=len(encoded["ids"]),
                latency_ms=(time.perf_counter() - start) * 1000,
                device=self.device,
                dtype=self.dtype,
            ),
        )
