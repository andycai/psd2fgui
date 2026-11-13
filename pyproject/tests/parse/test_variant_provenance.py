"""Variant provenance recorded by the parse stage report (design D-5, contract 7).

A variant is a deliberate transform of the parsed IR, so the artifacts it
produces legitimately differ from the document they were parsed from.  The
stage report is the only place that says so: without it, every guard that
re-reads the source document has to guess whether it is looking at a stale
artifact or at an intentional experiment.
"""

from __future__ import annotations

import json

import pytest

from psd2ui.parse import pipeline
from tests.parse.conftest import DEMO_PSD, REPO_ROOT


def _report(out_dir):
    return json.loads((out_dir / "01-parse" / "stage.json").read_text(encoding="utf-8"))


def _nodes(out_dir):
    return json.loads((out_dir / "01-parse" / "layers.json").read_text(encoding="utf-8"))["nodes"]


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    out_dir = tmp_path_factory.mktemp("plain")
    assert pipeline.run_parse(DEMO_PSD, out_dir) == 0
    return out_dir


@pytest.fixture(scope="module")
def duplicated(tmp_path_factory):
    out_dir = tmp_path_factory.mktemp("duplicated")
    assert pipeline.run_parse(DEMO_PSD, out_dir, "inject-duplicates") == 0
    return out_dir


def test_a_run_without_variants_records_both_fields_empty(plain):
    report = _report(plain)

    assert report["variants"] == []
    assert report["duplicate_sources"] == {}


def test_applied_variants_are_recorded_sorted(tmp_path):
    assert pipeline.run_parse(DEMO_PSD, tmp_path, "swap-fonts,hide-layers") == 0

    assert _report(tmp_path)["variants"] == ["hide-layers", "swap-fonts"]


def test_inject_duplicates_records_a_source_for_every_clone(duplicated):
    report = _report(duplicated)

    assert report["variants"] == ["inject-duplicates"]
    nodes = _nodes(duplicated)
    sources = report["duplicate_sources"]
    assert sources
    for clone_id, source_id in sources.items():
        assert clone_id in nodes
        assert source_id in nodes
        # The recorded mapping has to be checkable against the IR itself.
        assert nodes[clone_id]["kind"] == nodes[source_id]["kind"]
        assert nodes[clone_id]["bbox"] == nodes[source_id]["bbox"]
        assert nodes[clone_id]["name"] == nodes[source_id]["name"]


def test_every_clone_of_the_tree_is_recorded(plain, duplicated):
    added = set(_nodes(duplicated)) - set(_nodes(plain))

    assert added
    assert added == set(_report(duplicated)["duplicate_sources"])


def test_a_variant_that_clones_nothing_records_no_source(tmp_path):
    assert pipeline.run_parse(DEMO_PSD, tmp_path, "hide-layers,swap-fonts") == 0

    report = _report(tmp_path)
    assert report["variants"] == ["hide-layers", "swap-fonts"]
    assert report["duplicate_sources"] == {}


def test_provenance_never_enters_the_node_records(duplicated):
    # The two fields are stage-report provenance, not part of the IR node
    # schema: classify validates that schema and the golden criteria pin it.
    for node in _nodes(duplicated).values():
        assert "variants" not in node
        assert "duplicate_sources" not in node


def test_variant_provenance_is_deterministic(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    for out_dir in (first, second):
        assert pipeline.run_parse(DEMO_PSD, out_dir, "inject-duplicates") == 0

    assert (first / "01-parse" / "stage.json").read_bytes() == (
        second / "01-parse" / "stage.json"
    ).read_bytes()


def test_both_structural_transforms_together_keep_the_provenance_consistent(tmp_path):
    # The two structural transforms are order sensitive; a clone can itself be
    # sampled for removal, and the record has to follow the surviving tree.
    assert pipeline.run_parse(DEMO_PSD, tmp_path, "inject-duplicates,hide-layers") == 0

    report = _report(tmp_path)
    nodes = _nodes(tmp_path)
    assert report["variants"] == ["hide-layers", "inject-duplicates"]
    assert set(report["duplicate_sources"]) <= set(nodes)
    assert set(report["duplicate_sources"].values()) <= set(nodes)


def test_provenance_stays_out_of_the_aggregate_manifest(duplicated):
    manifest = json.loads((duplicated / "manifest.json").read_text(encoding="utf-8"))

    assert "variants" not in manifest
    assert "duplicate_sources" not in manifest


def test_the_committed_report_carries_the_provenance_fields():
    # The committed demo artifacts are the canonical six-stage output, so a
    # stale stage.json there would be the exact condition this field fixes.
    committed = REPO_ROOT / "artifacts" / "ugui-demo"
    report = _report(committed)

    assert report["variants"] == []
    assert report["duplicate_sources"] == {}
