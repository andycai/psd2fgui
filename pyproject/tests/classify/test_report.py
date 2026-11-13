"""Classification reports and the classify subcommand (contract 4, plan T-05/T-06)."""

from __future__ import annotations

import json

import pytest

from psd2ui import cli, manifest
from psd2ui.classify import base, report
from psd2ui.commands.classify import run_classify

STAGE = base.STAGE

TREE_KEYS = {
    "type",
    "confidence",
    "evidence",
    "degraded",
    "bbox",
    "children",
    "name",
    "layer",
    "derived",
}


def _load(out_dir, name):
    return json.loads((out_dir / STAGE / name).read_text(encoding="utf-8"))


def test_both_modes_write_all_three_artifacts(scratch_out):
    assert run_classify(scratch_out, mode="suffix") == 0

    for name in report.ARTIFACT_NAMES:
        assert (scratch_out / STAGE / name).is_file(), name


def test_the_component_tree_follows_contract_two(scratch_out):
    run_classify(scratch_out, mode="suffix")

    payload = _load(scratch_out, report.TREE_NAME)

    assert payload["schema"] == "psd2ui.component-tree/3"
    assert payload["mode"] == "suffix"
    assert payload["canvas"] == {"width": 750, "height": 1334, "scale": 2}
    assert payload["root"] == ["screen"]
    assert len(payload["nodes"]) == 51
    for node_id, record in payload["nodes"].items():
        assert set(record) == TREE_KEYS, node_id
        assert record["evidence"], node_id
        assert record["type"] in base.COMPONENT_TYPES, node_id
        assert record["name"], node_id
    assert len({record["name"] for record in payload["nodes"].values()}) == 51


def test_the_tree_maps_id_to_display_name_and_layer(scratch_out):
    run_classify(scratch_out, mode="suffix")

    nodes = _load(scratch_out, report.TREE_NAME)["nodes"]

    root = nodes["screen"]
    assert root["type"] == "container"
    assert root["evidence"] == [{"feature": "kind", "value": "canvas", "weight": 1.0}]
    assert root["bbox"] == [0, 0, 750, 1334]
    assert root["name"] == "Screen"
    assert root["layer"] == ""
    assert root["derived"] is True
    slider = nodes["n000017"]
    assert slider["layer"] == "Slider.sld"
    assert slider["name"] == "Slider_sld"
    assert slider["derived"] is False
    # Every parsed node keeps its own bbox and children.
    ir = base.load_ir(scratch_out)
    for node_id, node in ir.nodes.items():
        assert nodes[node_id]["bbox"] == list(node.bbox), node_id
        assert nodes[node_id]["children"] == list(node.children), node_id


def test_the_classification_report_records_rule_ids_and_every_candidate(scratch_out):
    run_classify(scratch_out, mode="auto")

    payload = _load(scratch_out, report.CLASSIFICATION_NAME)

    assert payload["schema"] == base.CLASSIFICATION_SCHEMA
    assert payload["mode"] == "auto"
    assert payload["threshold"] == 0.55
    assert len(payload["nodes"]) == 50
    # The derived screen root is not a verdict and must stay out (contract 4).
    assert "screen" not in payload["nodes"]
    button = payload["nodes"]["n000006"]
    assert button["type"] == "button"
    assert button["rule"] == "button.control"
    assert button["degraded"] is False
    # Every candidate score is kept, including the structural runner-up.
    assert button["candidates"] == [
        {"type": "button", "score": 1.0, "rules": ["button.control"]},
        {"type": "container", "score": 0.6, "rules": ["container.group"]},
    ]


def test_the_unknown_report_keeps_derived_nodes_out(scratch_out):
    run_classify(scratch_out, mode="auto")

    payload = _load(scratch_out, report.UNKNOWN_NAME)

    assert payload["schema"] == base.UNKNOWN_SCHEMA
    assert all(entry["node"] != "screen" for entry in payload["entries"])


def test_the_stage_report_lists_the_three_artifacts(scratch_out):
    run_classify(scratch_out, mode="auto")

    stage = json.loads((scratch_out / STAGE / manifest.STAGE_REPORT_NAME).read_text("utf-8"))

    assert stage["stage"] == STAGE
    assert stage["status"] == "ok"
    assert [artifact["path"] for artifact in stage["artifacts"]] == sorted(
        f"{STAGE}/{name}" for name in report.ARTIFACT_NAMES
    )
    # The manifest keeps exactly one input record, so classify must repeat it.
    assert stage["input"] == json.loads(
        (scratch_out / base.PARSE_STAGE / manifest.STAGE_REPORT_NAME).read_text("utf-8")
    )["input"]


def test_the_manifest_gains_the_classify_stage(scratch_out):
    run_classify(scratch_out, mode="auto")

    payload = json.loads((scratch_out / manifest.MANIFEST_NAME).read_text("utf-8"))

    assert payload["stages"] == {"01-parse": "ok", "02-classify": "ok"}
    assert f"{STAGE}/{report.TREE_NAME}" in [item["path"] for item in payload["artifacts"]]


def test_the_command_framework_registers_classify(scratch_out):
    exit_code = cli.main(["classify", "--out", str(scratch_out), "--mode", "auto"])

    assert exit_code == 0
    assert (scratch_out / STAGE / report.TREE_NAME).is_file()


def test_the_runner_rejects_an_unknown_mode(scratch_out):
    with pytest.raises(ValueError, match="unknown mode"):
        run_classify(scratch_out, mode="guess")


def test_the_command_reports_a_missing_parse_stage(tmp_path, capsys):
    exit_code = cli.main(["classify", "--out", str(tmp_path), "--mode", "auto"])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "psd2ui classify" in captured.err
    assert "01-parse" in captured.err


def test_repeated_runs_are_byte_identical(scratch_out, tmp_path):
    from tests.classify.conftest import seed_out_dir

    other = seed_out_dir(tmp_path / "second")
    run_classify(scratch_out, mode="auto")
    run_classify(other, mode="auto")

    for name in (*report.ARTIFACT_NAMES, manifest.STAGE_REPORT_NAME):
        assert (scratch_out / STAGE / name).read_bytes() == (other / STAGE / name).read_bytes()


def test_scrambled_names_only_change_the_display_names(scratch_out, tmp_path):
    from tests.classify.conftest import seed_out_dir

    other = seed_out_dir(tmp_path / "scrambled")
    run_classify(scratch_out, mode="auto")
    run_classify(other, mode="auto", scramble_names=True)

    # The decision artifacts are byte-identical: names never entered a verdict.
    for name in (report.CLASSIFICATION_NAME, report.UNKNOWN_NAME):
        assert (scratch_out / STAGE / name).read_bytes() == (other / STAGE / name).read_bytes()

    plain = _load(scratch_out, report.TREE_NAME)
    scrambled = _load(other, report.TREE_NAME)
    assert plain["nodes"] != scrambled["nodes"]
    # The name and layer fields are annotation (design D-2/D-6): scrub both and
    # the trees match exactly.
    for payload in (plain, scrambled):
        for record in payload["nodes"].values():
            record.pop("name")
            record.pop("layer")
    assert plain == scrambled
