"""Stage reports, deterministic manifest aggregation and run telemetry (plan T-09).

The manifest is the artifact that AC-2 pins byte for byte, so it must contain
nothing volatile: no timestamps, no absolute paths, no run identity and no
durations.  Everything volatile lives in run.json instead (design D-2).
"""

from __future__ import annotations

import hashlib
import json

from psd2ui import __version__, manifest
from psd2ui.ir import serialize

VOLATILE_TOKENS = ("run_id", "started_at", "duration", "timestamp", "generated_at")


def _write(path, payload):
    serialize.dump_json(payload, path)


def _sha256(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixture(out_dir, order):
    """Two stages, written in the given order, with one artifact each."""
    stages = {
        "01-parse": {
            "status": "ok",
            "artifacts": ["01-parse/layers.json"],
            "input": {"path": "art/screens/ugui-demo.psd", "sha256": "0" * 64},
            "missing_fonts": [{"requested_font": "Myriad Pro", "fallback_font": "Helvetica Neue"}],
            "degraded_nodes": [],
            "skipped_hidden": [],
        },
        "02-classify": {
            "status": "ok",
            "artifacts": ["02-classify/components.json"],
            "missing_fonts": [],
            "degraded_nodes": [
                {"node": "n000007", "name": "Logo.img", "reason": "mask", "source_kind": "pixel"}
            ],
            "skipped_hidden": ["Draft"],
        },
    }
    _write(out_dir / "01-parse" / "layers.json", {"schema": "psd2ui.layers/1"})
    _write(out_dir / "02-classify" / "components.json", {"schema": "psd2ui.components/1"})
    for stage in order:
        manifest.write_stage(out_dir, stage, stages[stage])
    return out_dir


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def test_stage_report_records_the_relative_path_and_hash(tmp_path):
    _write(tmp_path / "01-parse" / "layers.json", {"schema": "psd2ui.layers/1"})

    manifest.write_stage(
        tmp_path,
        "01-parse",
        {"status": "ok", "artifacts": ["01-parse/layers.json"]},
    )

    stage = json.loads((tmp_path / "01-parse" / "stage.json").read_text(encoding="utf-8"))
    assert stage["stage"] == "01-parse"
    assert stage["status"] == "ok"
    assert stage["artifacts"] == [
        {
            "path": "01-parse/layers.json",
            "sha256": _sha256(tmp_path / "01-parse" / "layers.json"),
        }
    ]


def test_aggregate_merges_every_stage(tmp_path):
    _fixture(tmp_path, ["01-parse", "02-classify"])

    payload = json.loads(manifest.aggregate(tmp_path).read_text(encoding="utf-8"))

    assert payload["tool"] == {"name": "psd2ui", "version": __version__}
    assert payload["input"] == {"path": "art/screens/ugui-demo.psd", "sha256": "0" * 64}
    assert payload["stages"] == {"01-parse": "ok", "02-classify": "ok"}
    assert [artifact["path"] for artifact in payload["artifacts"]] == [
        "01-parse/layers.json",
        "02-classify/components.json",
    ]
    assert payload["degraded_nodes"] == [
        {"node": "n000007", "name": "Logo.img", "reason": "mask", "source_kind": "pixel"}
    ]
    assert payload["skipped_hidden"] == ["Draft"]
    assert payload["missing_fonts"] == [
        {"requested_font": "Myriad Pro", "fallback_font": "Helvetica Neue"}
    ]


def test_aggregate_does_not_list_stage_reports_as_artifacts(tmp_path):
    _fixture(tmp_path, ["01-parse", "02-classify"])

    payload = json.loads(manifest.aggregate(tmp_path).read_text(encoding="utf-8"))

    assert all(not artifact["path"].endswith("stage.json") for artifact in payload["artifacts"])


def test_aggregate_is_independent_of_stage_completion_order(tmp_path):
    first = _fixture(tmp_path / "a", ["01-parse", "02-classify"])
    second = _fixture(tmp_path / "b", ["02-classify", "01-parse"])

    assert manifest.aggregate(first).read_bytes() == manifest.aggregate(second).read_bytes()


def test_repeated_aggregation_is_byte_identical(tmp_path):
    out_dir = _fixture(tmp_path, ["01-parse", "02-classify"])
    path = manifest.aggregate(out_dir)
    first = path.read_bytes()

    manifest.aggregate(out_dir)

    assert path.read_bytes() == first


def test_manifest_carries_no_volatile_data(tmp_path):
    out_dir = _fixture(tmp_path, ["01-parse", "02-classify"])

    raw = manifest.aggregate(out_dir).read_text(encoding="utf-8")
    payload = json.loads(raw)

    assert str(tmp_path) not in raw
    for token in VOLATILE_TOKENS:
        assert token not in raw
    for value in _strings(payload):
        assert not value.startswith("/")


def test_run_telemetry_is_separate_and_volatile(tmp_path):
    _fixture(tmp_path, ["01-parse"])

    path = manifest.write_run(tmp_path, {"01-parse": 1.23456})
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert path.name == "run.json"
    assert payload["stage_durations"] == {"01-parse": 1.2346}
    assert payload["run_id"]
    assert "T" in payload["started_at"]


def test_run_telemetry_accepts_an_explicit_identity(tmp_path):
    payload = json.loads(
        manifest.write_run(
            tmp_path,
            {"01-parse": 0.0},
            run_id="fixed",
            started_at="2026-09-10T00:00:00+00:00",
        ).read_text(encoding="utf-8")
    )

    assert payload["run_id"] == "fixed"
    assert payload["started_at"] == "2026-09-10T00:00:00+00:00"
