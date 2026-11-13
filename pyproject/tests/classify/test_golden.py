"""The golden criterion: auto mode must reproduce the annotated tree (AC-3, plan T-07).

The experiment replaces every layer name with nonsense before the automatic
classifier runs; if the two trees still agree on type, children and bbox, then
no name leaked into the decision (design D-2).
"""

from __future__ import annotations

import copy
import importlib.util
import json

import pytest

from psd2ui.classify import base, report
from tests.classify.conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "pyproject" / "scripts" / "check_golden.py"


@pytest.fixture(scope="module")
def check_golden():
    spec = importlib.util.spec_from_file_location("check_golden", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def two_trees(check_golden, tmp_path_factory, demo_out):
    root = tmp_path_factory.mktemp("golden")
    baseline = check_golden.run_mode(
        demo_out, root / "suffix", mode="suffix", scramble_names=False
    )
    candidate = check_golden.run_mode(
        demo_out, root / "auto", mode="auto", scramble_names=True
    )
    return (
        json.loads(baseline.read_text(encoding="utf-8")),
        json.loads(candidate.read_text(encoding="utf-8")),
    )


def test_annotated_and_scrambled_trees_agree_on_type_children_and_bbox(
    check_golden, two_trees
):
    baseline, candidate = two_trees

    assert check_golden.compare_trees(baseline, candidate) == []


def test_the_two_runs_really_used_different_input(check_golden, two_trees):
    baseline, candidate = two_trees

    assert baseline["mode"] == "suffix"
    assert candidate["mode"] == "auto"
    baseline_evidence = {
        item["feature"] for record in baseline["nodes"].values() for item in record["evidence"]
    }
    candidate_evidence = {
        item["feature"] for record in candidate["nodes"].values() for item in record["evidence"]
    }
    assert "name_hint" in baseline_evidence
    assert "name_hint" not in candidate_evidence


def test_confidence_and_evidence_may_differ_without_failing_the_criterion(
    check_golden, two_trees
):
    baseline, candidate = two_trees
    altered = copy.deepcopy(candidate)
    for record in altered["nodes"].values():
        record["confidence"] = 0.0
        record["evidence"] = [{"feature": "kind", "value": "rewritten", "weight": 0.0}]

    assert altered["nodes"] != candidate["nodes"]
    assert check_golden.compare_trees(baseline, altered) == []
    assert check_golden.COMPARED_FIELDS == ("type", "children", "bbox")


def test_display_names_do_not_participate_in_the_criterion(check_golden, two_trees):
    """The two modes necessarily name nodes differently; the criterion ignores it."""
    baseline, candidate = two_trees

    assert baseline["nodes"]["n000006"]["name"] != candidate["nodes"]["n000006"]["name"]
    altered_baseline = copy.deepcopy(baseline)
    altered_candidate = copy.deepcopy(candidate)
    for payload in (altered_baseline, altered_candidate):
        for record in payload["nodes"].values():
            record["name"] = "constant"
            record["layer"] = ""
            record["derived"] = False

    assert check_golden.compare_trees(altered_baseline, altered_candidate) == []


def test_scrambling_really_destroys_the_naming_signal(check_golden, two_trees, demo_out, tmp_path):
    """The experiment has teeth: with names gone the naming classifier must fail.

    If the scramble left any usable name behind, the golden criterion would be
    meaningless -- this asserts the baseline verdict really came from the name.
    """
    baseline, _ = two_trees
    path = check_golden.run_mode(
        demo_out, tmp_path / "scrambled-suffix", mode="suffix", scramble_names=True
    )
    scrambled = json.loads(path.read_text(encoding="utf-8"))

    assert check_golden.compare_trees(baseline, scrambled)
    assert baseline["nodes"]["n000006"]["type"] == "button"
    assert scrambled["nodes"]["n000006"]["type"] == "container"
    for record in scrambled["nodes"].values():
        assert all(item["feature"] != "name_hint" for item in record["evidence"])


def test_the_automatic_tree_is_also_correct_not_merely_consistent(check_golden, two_trees):
    """Consistency alone could be satisfied by two equally wrong trees."""
    _, candidate = two_trees
    interactive = {
        node_id: record["type"]
        for node_id, record in candidate["nodes"].items()
        if record["type"] not in {"image", "label", "container"}
    }

    assert interactive == {
        "n000003": "button",
        "n000006": "button",
        "n000009": "button",
        "n000012": "scrollview",
        "n000017": "slider",
        "n000028": "toggle",
        "n000032": "input",
        "n000036": "dropdown",
        "n000040": "scrollview",
        "n000044": "checkbox",
    }


def test_the_script_returns_zero_for_the_sample(check_golden, demo_out):
    assert check_golden.main([str(demo_out)]) == 0


def test_the_script_reports_the_first_differing_node(check_golden, two_trees):
    baseline, candidate = two_trees
    tampered = copy.deepcopy(candidate)
    tampered["nodes"]["n000036"]["type"] = "container"

    problems = check_golden.compare_trees(baseline, tampered)

    assert problems
    assert problems[0] == "n000036: type differs: 'dropdown' != 'container'"


def test_the_comparison_reports_a_missing_node(check_golden, two_trees):
    baseline, candidate = two_trees
    tampered = copy.deepcopy(candidate)
    del tampered["nodes"]["n000007"]

    problems = check_golden.compare_trees(baseline, tampered)

    assert problems == ["n000007: missing from the automatic tree"]


def test_a_changed_root_is_a_difference(check_golden, two_trees):
    baseline, candidate = two_trees
    tampered = copy.deepcopy(candidate)
    tampered["root"] = []

    assert "root differs" in check_golden.compare_trees(baseline, tampered)[0]


def test_the_script_refuses_a_directory_without_the_parse_stage(check_golden, tmp_path):
    assert check_golden.main([str(tmp_path)]) == 2


def test_the_golden_trees_are_the_contract_two_payloads(check_golden, two_trees):
    baseline, candidate = two_trees

    for payload in (baseline, candidate):
        assert payload["schema"] == "psd2ui.component-tree/3"
        assert payload["canvas"] == {"width": 750, "height": 1334, "scale": 2}
        assert len(payload["nodes"]) == 51
        assert payload["root"] == ["screen"]
        assert payload["nodes"]["screen"]["derived"] is True
    assert sorted(baseline["nodes"]) == sorted(candidate["nodes"])


def test_the_sample_tree_has_no_degraded_nodes(check_golden, two_trees):
    baseline, _ = two_trees

    assert not any(record.get("degraded") for record in baseline["nodes"].values())


def test_the_report_names_are_the_contract_four_artifacts(check_golden):
    assert report.ARTIFACT_NAMES == (
        "component-tree.json",
        "unknown-components.json",
        "classification.json",
    )
