"""Stage reports, manifest aggregation and run telemetry (design contract 6, REQ-7).

Design D-2 splits the two audiences: manifest.json is an *artifact* and must be
byte-identical for identical input, while run.json is telemetry and is allowed
to change every time.  Nothing volatile may leak into the manifest, so the only
writer of manifest.json is :func:`aggregate`.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from psd2ui import __version__
from psd2ui.ir import serialize

MANIFEST_NAME = "manifest.json"
RUN_NAME = "run.json"
STAGE_REPORT_NAME = "stage.json"
TOOL_NAME = "psd2ui"

#: The stage-specific inventory keys the manifest merges across stages.
INVENTORY_KEYS = ("missing_fonts", "degraded_nodes", "skipped_hidden")

_READ_CHUNK = 65536


def sha256_file(path: Path) -> str:
    """Content hash of *path*, used for every artifact reference."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(_READ_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def input_record(documents: Iterable[Mapping[str, Any]]) -> dict[str, str] | None:
    """The one ``{path, sha256}`` record every stage report carries.

    One document is itself.  A package authored as several files has no single
    path, so the record digests the set instead: what a reader needs is "these
    sources made this product", and the aggregate already refuses a run whose
    stages disagree about the record.  Recording only the first file would let a
    change to the second one leave a stale product looking current.
    """
    items = sorted(
        (
            {"path": str(document["source"]), "sha256": str(document["sha256"])}
            for document in documents
        ),
        key=lambda item: item["path"],
    )
    if not items:
        return None
    if len(items) == 1:
        return items[0]
    joined = "".join(f"{item['path']}\n{item['sha256']}\n" for item in items)
    return {
        "path": " + ".join(item["path"] for item in items),
        "sha256": hashlib.sha256(joined.encode("utf-8")).hexdigest(),
    }


def write_stage(out_dir: str | Path, stage: str, payload: Mapping[str, Any]) -> Path:
    """Write `<out_dir>/<stage>/stage.json`.

    *payload* carries the stage's status, the artifacts it produced (as paths
    relative to *out_dir*) and its inventory contributions.
    """
    out_dir = Path(out_dir)
    record: dict[str, Any] = {
        "stage": stage,
        "status": payload["status"],
        "artifacts": [
            {"path": path, "sha256": sha256_file(out_dir / path)}
            for path in sorted(payload.get("artifacts", ()))
        ],
    }
    if payload.get("input") is not None:
        record["input"] = payload["input"]
    for key in INVENTORY_KEYS:
        record[key] = payload.get(key, [])
    return serialize.dump_json(record, out_dir / stage / STAGE_REPORT_NAME)


def _stage_reports(out_dir: Path) -> list[Path]:
    return sorted(out_dir.glob(f"*/{STAGE_REPORT_NAME}"), key=str)


def _merge_missing_fonts(entries: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    merged = {entry["requested_font"]: entry for entry in entries}
    return [merged[name] for name in sorted(merged)]


def _merge_degraded_nodes(entries: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    merged = {(entry["node"], entry["name"]): entry for entry in entries}
    return [merged[key] for key in sorted(merged)]


def aggregate(out_dir: str | Path) -> Path:
    """Scan every stage report and write the single deterministic manifest.

    Artifact hashes are recomputed from the files on disk rather than trusted
    from the stage report, so the manifest always describes the bytes that are
    actually present.
    """
    out_dir = Path(out_dir)
    stages: dict[str, str] = {}
    artifacts: dict[str, str] = {}
    inventory: dict[str, list[Any]] = {key: [] for key in INVENTORY_KEYS}
    inputs: list[dict[str, str]] = []

    for report_path in _stage_reports(out_dir):
        report = json.loads(report_path.read_text(encoding="utf-8"))
        stages[report["stage"]] = report["status"]
        for artifact in report["artifacts"]:
            artifacts[artifact["path"]] = sha256_file(out_dir / artifact["path"])
        for key in INVENTORY_KEYS:
            inventory[key].extend(report.get(key, []))
        if report.get("input") is not None:
            inputs.append(report["input"])

    distinct_inputs = {json.dumps(item, sort_keys=True) for item in inputs}
    if len(distinct_inputs) > 1:
        raise ValueError("stage reports disagree about the input document")

    payload = {
        "tool": {"name": TOOL_NAME, "version": __version__},
        "input": inputs[0] if inputs else None,
        "stages": {stage: stages[stage] for stage in sorted(stages)},
        "artifacts": [{"path": path, "sha256": artifacts[path]} for path in sorted(artifacts)],
        "missing_fonts": _merge_missing_fonts(inventory["missing_fonts"]),
        "degraded_nodes": _merge_degraded_nodes(inventory["degraded_nodes"]),
        "skipped_hidden": sorted(set(inventory["skipped_hidden"])),
    }
    return serialize.dump_json(payload, out_dir / MANIFEST_NAME)


def write_run(
    out_dir: str | Path,
    stage_durations: Mapping[str, float],
    *,
    run_id: str | None = None,
    started_at: str | None = None,
) -> Path:
    """Write the run telemetry, which is the one file allowed to vary."""
    telemetry = {
        "run_id": run_id or uuid.uuid4().hex,
        "started_at": started_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stage_durations": {
            stage: round(float(seconds), serialize.FLOAT_DIGITS)
            for stage, seconds in sorted(stage_durations.items())
        },
    }
    return serialize.dump_json(telemetry, Path(out_dir) / RUN_NAME)
