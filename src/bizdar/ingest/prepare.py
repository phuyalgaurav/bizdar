"""Construct full-source ingestion batches from verified acquisition snapshots."""

from dataclasses import dataclass
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import NAMESPACE_URL, UUID, uuid5

from bizdar.discovery.inspect import (
    PreviewResult,
    PreviewRun,
    SourcePolicy,
    SourceRule,
    _authorize,
    inspect_run,
)
from bizdar.discovery.preview import Preview, digest, strict_json
from bizdar.mapping.recipes import MappingRecipe, RowDisposition, map_document
from bizdar.platform.artifacts import ArtifactStore


@dataclass(frozen=True)
class Batch:
    entry: PreviewResult
    rule: SourceRule
    preview: Preview
    recipe: MappingRecipe
    rows: list[RowDisposition]
    source_id: UUID
    dataset_id: str


def source_identity(entry: PreviewResult) -> tuple[UUID, str]:
    candidate = entry.admission.candidate
    dataset_id = str(candidate.extensions["acquisition.dataset_id"])
    catalog = urlsplit(str(candidate.catalog_url))
    query = [
        (k, v)
        for k, v in parse_qsl(catalog.query, keep_blank_values=True)
        if k not in {"q", "rows", "start", "sort"}
    ]
    catalog_key = urlunsplit(
        (catalog.scheme, catalog.netloc, catalog.path, urlencode(sorted(query)), "")
    )
    return uuid5(
        NAMESPACE_URL, digest(["bizdar-source-dataset-v1", catalog_key, dataset_id])
    ), dataset_id


def prepare_batches(
    run_bytes: bytes, policy_bytes: bytes, store: ArtifactStore, *, now: datetime
) -> tuple[PreviewRun, list[Batch], dict]:
    inspected = inspect_run(run_bytes, policy_bytes, store, now=now)
    run = PreviewRun.model_validate(strict_json(run_bytes.decode()))
    policy = SourcePolicy.model_validate(strict_json(policy_bytes.decode()))
    by_id = {str(entry.admission.candidate.candidate_id): entry for entry in run.results}
    batches = []
    for result in inspected["results"]:
        if result["status"] not in {"preview_validated", "row_validation_failed"}:
            continue
        entry = by_id[result["candidate_id"]]
        rule = _authorize(entry, policy, store, now, run.evaluated_at)
        recipe = MappingRecipe.model_validate(result["mapping"]["recipe"])
        preview = Preview.model_validate(result["preview"])
        body = store.read(entry.capture.artifact.sha256, max_bytes=8 << 20)
        rows = map_document(
            body,
            fmt=entry.admission.format,
            recipe=recipe,
            legacy_encoding=rule.legacy_text_encoding,
        )
        source_id, dataset_id = source_identity(entry)
        batches.append(Batch(entry, rule, preview, recipe, rows, source_id, dataset_id))
    return run, batches, inspected


def business_id(source_id: UUID, external_id: str) -> UUID:
    # Source IDs alone are not globally unique. Keep independent publishers
    # separate until a later corroborated/reversible identity operation links them.
    return uuid5(source_id, "source-business-v1:" + external_id)
