"""Confidence gating and the unknown-components list (REQ-5, plan T-05)."""

from __future__ import annotations

import json

from psd2ui.classify import base, report
from psd2ui.classify.auto import (
    DEGRADED_KIND_ONLY,
    DEGRADED_LOW_CONFIDENCE,
    DEGRADED_NO_MATCH,
    DEGRADED_TIE,
    AutoClassifier,
)
from psd2ui.classify.rules import load_rules
from tests.classify.conftest import build_ir, write_rules


def _classify(ir, path=None, **options):
    classifier = AutoClassifier(path=path) if path is not None else AutoClassifier()
    return classifier.classify(ir, base.ClassifyOptions(mode="auto", **options))


def test_a_node_below_the_threshold_drops_to_a_non_interactive_type(tmp_path, demo_ir):
    path = write_rules(tmp_path, confidence_threshold=0.9)

    verdict = _classify(demo_ir, path).verdicts["n000005"]

    # The label rule fires at 0.6, which no longer clears the floor.
    assert verdict.type == "container"
    assert verdict.type not in base.INTERACTIVE_TYPES
    assert verdict.degraded is True
    assert verdict.guess == "label"
    assert verdict.rule == DEGRADED_LOW_CONFIDENCE
    assert verdict.candidates[0].as_record() == {
        "type": "label",
        "score": 0.6,
        "rules": ["label.text"],
    }


def test_a_degraded_pixel_node_falls_back_to_an_image(tmp_path, demo_ir):
    path = write_rules(tmp_path, confidence_threshold=0.9)

    verdict = _classify(demo_ir, path).verdicts["n000007"]

    assert verdict.type == "image"
    assert verdict.degraded is True
    assert verdict.rule == DEGRADED_LOW_CONFIDENCE
    assert verdict.guess == "image"


def test_two_types_with_the_same_score_degrade_instead_of_guessing(tmp_path):
    path = write_rules(
        tmp_path,
        rules=[
            {
                "id": "a.group",
                "type": "button",
                "requires": [{"feature": "kind", "op": "==", "value": "group"}],
                "weight": 1.0,
                "veto": [],
            },
            {
                "id": "b.group",
                "type": "toggle",
                "requires": [{"feature": "kind", "op": "==", "value": "group"}],
                "weight": 1.0,
                "veto": [],
            },
        ],
    )
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={"n0": dict(name="", kind="group", bbox=(0, 0, 10, 10), children=[])},
        root=["n0"],
    )

    verdict = _classify(ir, path).verdicts["n0"]

    assert verdict.type == "container"
    assert verdict.degraded is True
    assert verdict.rule == DEGRADED_TIE
    assert [candidate.type for candidate in verdict.candidates] == ["button", "toggle"]
    assert verdict.unknown_record()["runner_up"] == {"type": "toggle", "confidence": 1.0}


def test_no_matching_rule_degrades_with_a_zero_confidence(tmp_path):
    path = write_rules(
        tmp_path,
        rules=[
            {
                "id": "never",
                "type": "button",
                "requires": [{"feature": "kind", "op": "==", "value": "path"}],
                "weight": 1.0,
                "veto": [],
            }
        ],
    )
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={"n0": dict(name="", kind="pixel", bbox=(0, 0, 10, 10), children=[])},
        root=["n0"],
    )

    verdict = _classify(ir, path).verdicts["n0"]

    assert verdict.type == "image"
    assert verdict.confidence == 0.0
    assert verdict.guess is None
    assert verdict.rule == DEGRADED_NO_MATCH
    assert [item.as_record() for item in verdict.evidence] == [
        {"feature": "kind", "value": "pixel", "weight": 0.0}
    ]


def test_geometry_between_two_windows_degrades_instead_of_guessing(tmp_path, demo_ir):
    """The slider and checkbox windows are disjoint; the band between degrades.

    A row geometry that no rule claims must be reported as undecided (design
    D-4) rather than silently promoted to whichever interactive type is nearest.
    """
    slider_aspect = demo_ir.measure("n000017")["aspect_ratio"]
    checkbox_aspect = demo_ir.measure("n000044")["aspect_ratio"]
    between = (checkbox_aspect + slider_aspect) / 2

    assert checkbox_aspect < between < slider_aspect
    rows = load_rules().rules_for("checkbox") + load_rules().rules_for("slider")
    aspect_windows = [
        predicate.value
        for rule in rows
        for predicate in rule.requires
        if predicate.feature == "aspect_ratio"
    ]
    assert all(
        not (window[0] <= between <= window[1]) for window in aspect_windows
    ), aspect_windows

    ir = build_ir(
        canvas={"width": 750, "height": 1334, "scale": 2},
        nodes={
            "n0": dict(name="", kind="group", bbox=(0, 0, 359, 50), children=["n1", "n2", "n3"]),
            "n1": dict(name="", kind="pixel", bbox=(0, 0, 10, 10), children=[]),
            "n2": dict(name="", kind="pixel", bbox=(0, 0, 10, 10), children=[]),
            "n3": dict(name="", kind="type", bbox=(0, 0, 10, 10), children=[]),
        },
        root=["n0"],
        features={
            "n0": {"child_text_count": 1, "child_image_count": 2, "area_ratio": 0.014},
        },
    )

    verdict = _classify(ir).verdicts["n0"]

    assert verdict.degraded is True
    assert verdict.type not in base.INTERACTIVE_TYPES
    assert verdict.rule == DEGRADED_KIND_ONLY


def test_the_threshold_option_overrides_the_rules_file(demo_ir):
    verdicts = _classify(demo_ir, confidence_threshold=0.9).verdicts

    assert verdicts["n000000"].degraded is True
    assert verdicts["n000006"].degraded is False


def test_the_margin_comes_from_the_rules_file(tmp_path, demo_ir):
    # 1.0 versus 0.6 is a 0.4 lead, which a 0.9 margin no longer accepts.
    path = write_rules(tmp_path, margin=0.9)

    verdict = _classify(demo_ir, path).verdicts["n000006"]

    assert verdict.degraded is True
    assert verdict.rule == DEGRADED_TIE
    assert verdict.type == "container"
    assert verdict.guess == "button"


def test_the_unknown_file_lists_every_degraded_node(tmp_path, demo_ir):
    path = write_rules(tmp_path, confidence_threshold=0.9)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    tree = _classify(demo_ir, path)

    report.write_outputs(out_dir, tree)

    payload = json.loads(
        (out_dir / base.STAGE / "unknown-components.json").read_text(encoding="utf-8")
    )
    assert payload["schema"] == base.UNKNOWN_SCHEMA
    assert payload["threshold"] == 0.9
    assert payload["entries"]
    for entry in payload["entries"]:
        assert set(entry) == {"node", "best_guess", "confidence", "runner_up", "degraded_to"}
        assert entry["degraded_to"] in base.FALLBACK_TYPES
        assert entry["confidence"] < payload["threshold"]
    assert {entry["node"] for entry in payload["entries"]} == {
        node_id for node_id, verdict in tree.verdicts.items() if verdict.degraded
    }
    assert [entry["node"] for entry in payload["entries"]] == [
        node_id for node_id in tree.order() if tree.verdicts[node_id].degraded
    ]


def test_a_clean_run_lists_the_nodes_no_rule_recognised(scratch_out):
    from psd2ui.commands.classify import run_classify

    assert run_classify(scratch_out, mode="auto") == 0

    payload = json.loads(
        (scratch_out / base.STAGE / "unknown-components.json").read_text(encoding="utf-8")
    )
    assert payload["threshold"] == 0.55
    assert [entry["node"] for entry in payload["entries"]] == ["n000002", "n000048"]
    for entry in payload["entries"]:
        assert entry["best_guess"] == "container"
        assert entry["degraded_to"] in base.FALLBACK_TYPES


def test_the_unknown_file_is_written_even_when_nothing_is_degraded(tmp_path):
    from psd2ui.classify import report

    # A pixel node is recognised by its own rule, so nothing is left undecided.
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={"n0": dict(name="", kind="pixel", bbox=(0, 0, 10, 10), children=[])},
        root=["n0"],
    )
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    report.write_outputs(out_dir, _classify(ir))

    payload = json.loads(
        (out_dir / base.STAGE / "unknown-components.json").read_text(encoding="utf-8")
    )
    assert payload["entries"] == []
