"""End-to-end wiring of the parse stage (design contract 1, plan T-11)."""

from __future__ import annotations

import hashlib
import json

import pytest

from psd2ui.parse import pipeline
from tests.parse.conftest import DEMO_PSD, open_demo_psd


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def stage_out(tmp_path_factory):
    out_dir = tmp_path_factory.mktemp("stage")
    assert pipeline.run_parse(DEMO_PSD, out_dir) == 0
    return out_dir


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_parse_writes_every_artifact(stage_out):
    for name in pipeline.ARTIFACTS:
        assert (stage_out / "01-parse" / name).is_file(), name

    assert (stage_out / "01-parse" / "stage.json").is_file()
    assert (stage_out / "manifest.json").is_file()
    assert (stage_out / "run.json").is_file()


def test_layers_artifact_covers_the_whole_document(stage_out):
    layers = _load(stage_out / "01-parse" / "layers.json")

    assert layers["schema"] == "psd2ui.layers/1"
    assert len(layers["nodes"]) == 50
    assert layers["nodes"]["n000000"]["bbox"] == [0, 0, 750, 1334]


def test_text_artifact_covers_every_text_layer(stage_out):
    text = _load(stage_out / "01-parse" / "text.json")

    assert text["schema"] == "psd2ui.text/1"
    assert len(text["layers"]) == 16
    fonts = {record["font_source"] for record in text["layers"].values()}
    assert fonts <= {"asset", "system", "fallback"}
    assert "system" in fonts


def test_effects_artifact_covers_every_styled_layer(stage_out):
    effects = _load(stage_out / "01-parse" / "effects.json")

    assert effects["schema"] == "psd2ui.effects/1"
    assert len(effects["layers"]) == 9


def test_colors_and_features_artifacts_are_present(stage_out):
    colors = _load(stage_out / "01-parse" / "colors.json")
    features = _load(stage_out / "01-parse" / "features.json")

    assert colors["schema"] == "psd2ui.colors/1"
    assert features["schema"] == "psd2ui.features/1"
    assert colors["layers"]
    assert len(features["layers"]) == 50


def test_manifest_records_the_input_and_the_tool(stage_out):
    manifest = _load(stage_out / "manifest.json")

    assert manifest["input"]["sha256"] == _sha256(DEMO_PSD)
    assert manifest["input"]["path"].endswith("art/screens/ugui-demo.psd")
    assert manifest["tool"]["name"] == "psd2ui"
    assert manifest["stages"] == {"01-parse": "ok"}
    assert len(manifest["artifacts"]) == len(pipeline.ARTIFACTS)


def test_manifest_records_the_missing_fonts_and_no_degradation(stage_out):
    manifest = _load(stage_out / "manifest.json")
    requested = {entry["requested_font"] for entry in manifest["missing_fonts"]}

    assert {"Myriad Pro", "Microsoft YaHei UI"} <= requested
    assert manifest["degraded_nodes"] == []
    assert manifest["skipped_hidden"] == []


def test_manifest_contains_no_absolute_path(stage_out):
    raw = (stage_out / "manifest.json").read_text(encoding="utf-8")

    assert str(stage_out) not in raw
    assert str(DEMO_PSD.parent) not in raw


def test_run_telemetry_records_the_stage_duration(stage_out):
    run = _load(stage_out / "run.json")

    assert run["run_id"]
    assert "01-parse" in run["stage_durations"]


def test_rerunning_overwrites_in_place(tmp_path):
    assert pipeline.run_parse(DEMO_PSD, tmp_path) == 0
    first = _load(tmp_path / "manifest.json")
    assert pipeline.run_parse(DEMO_PSD, tmp_path) == 0

    assert _load(tmp_path / "manifest.json") == first


def test_unknown_variant_is_reported_not_ignored(tmp_path):
    with pytest.raises(ValueError, match="no-such-variant"):
        pipeline.run_parse(DEMO_PSD, tmp_path, variant_spec="no-such-variant")


def test_variant_run_scrambles_names_and_leaves_the_psd_alone(tmp_path):
    psd = open_demo_psd()
    original_names = {layer.name for layer in psd.descendants()}
    before = _sha256(DEMO_PSD)

    assert pipeline.run_parse(DEMO_PSD, tmp_path, variant_spec="scramble-names") == 0

    layers = _load(tmp_path / "01-parse" / "layers.json")
    written = {node["name"] for node in layers["nodes"].values()}
    assert written.isdisjoint(original_names)
    assert _sha256(DEMO_PSD) == before


def test_missing_input_file_is_a_clean_failure(tmp_path, capsys):
    exit_code = pipeline.run_parse(tmp_path / "nope.psd", tmp_path / "out")

    assert exit_code != 0
    assert "no such PSD file" in capsys.readouterr().err
