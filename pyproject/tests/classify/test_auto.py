"""The structural-signature classifier (REQ-3, plan T-04)."""

from __future__ import annotations

import pytest

from psd2ui.classify import base, report
from psd2ui.classify.auto import DEGRADED_KIND_ONLY, AutoClassifier

#: The seven interactive components of the sample, named without any layer name.
EXPECTED = {
    "button": {"n000003", "n000006", "n000009"},
    "scrollview": {"n000012", "n000040"},
    "slider": {"n000017"},
    "toggle": {"n000028"},
    "checkbox": {"n000044"},
    "input": {"n000032"},
    "dropdown": {"n000036"},
}


def _classify(ir, options=None):
    return AutoClassifier().classify(ir, options or base.ClassifyOptions(mode="auto"))


def test_auto_mode_refuses_options_that_would_enable_name_hints(demo_ir):
    with pytest.raises(ValueError, match="never reads layer names"):
        _classify(demo_ir, base.ClassifyOptions(mode="auto", use_name_hints=True))


def test_auto_mode_only_ever_measures_blank_names(demo_ir, monkeypatch):
    seen: list[str] = []
    original = base.Ir.measure

    def spy(self, node_id):
        values = original(self, node_id)
        seen.append(values["name_hint"])
        return values

    monkeypatch.setattr(base.Ir, "measure", spy)

    _classify(demo_ir)

    assert seen
    assert set(seen) == {""}


def test_blank_names_deletes_every_name_from_the_input(demo_ir):
    blind = demo_ir.blank_names()

    assert demo_ir.names["n000006"] == "BlueBt.btn"
    assert blind.names == {}
    assert not hasattr(blind.nodes["n000006"], "name")
    assert blind.name_of("n000006") == ""
    assert blind.nodes["n000006"].kind == demo_ir.nodes["n000006"].kind
    # The tree itself is untouched: only the name data is gone.
    assert set(blind.nodes) == set(demo_ir.nodes)
    assert blind.nodes["n000006"].children == demo_ir.nodes["n000006"].children


def test_scrambling_layer_names_does_not_change_the_auto_tree(demo_ir):
    plain = report.tree_payload(_classify(demo_ir))
    scrambled = report.tree_payload(_classify(demo_ir.scrambled()))

    # The undecorated classifier tree still carries the raw layer name for
    # display purposes; a rename may touch only those annotation fields, never a
    # type, boundary or child list (design D-2/D-6, FRD AC-8).
    for payload in (plain, scrambled):
        for record in payload["nodes"].values():
            record.pop("name")
            record.pop("layer")
    assert scrambled == plain


def test_the_seven_interactive_components_are_recognised_without_names(demo_ir):
    verdicts = _classify(demo_ir).verdicts
    by_type: dict[str, set[str]] = {}
    for node_id, verdict in verdicts.items():
        by_type.setdefault(verdict.type, set()).add(node_id)

    for component_type, node_ids in EXPECTED.items():
        assert by_type.get(component_type, set()) == node_ids, component_type


def test_groups_with_no_recognisable_signature_are_listed_not_guessed(demo_ir):
    """A catch-all rule must never pass for a recognition (design D-4)."""
    tree = _classify(demo_ir)

    assert {verdict.node for verdict in tree.unknown()} == {"n000002", "n000048"}
    for verdict in tree.unknown():
        assert verdict.type == "container"
        assert verdict.guess == "container"
        assert verdict.rule == DEGRADED_KIND_ONLY
        assert verdict.candidates[0].rules == ("container.group",)


def test_a_node_matched_only_by_discriminating_rules_is_never_degraded(demo_ir):
    tree = _classify(demo_ir)

    for node_id, verdict in tree.verdicts.items():
        if not verdict.degraded:
            assert verdict.rule != DEGRADED_KIND_ONLY, node_id


def test_auto_evidence_never_cites_a_layer_name(demo_ir):
    payload = report.tree_payload(_classify(demo_ir))

    for node_id, record in payload["nodes"].items():
        features = {item["feature"] for item in record["evidence"]}
        assert "name_hint" not in features, node_id


def test_auto_evidence_cites_the_measured_values(demo_ir):
    verdict = _classify(demo_ir).verdicts["n000003"]

    assert verdict.rule == "button.control"
    assert verdict.confidence == 1.0
    assert {item.feature for item in verdict.evidence} == {
        "kind",
        "child_text_count",
        "child_image_count",
        "aspect_ratio",
    }
    assert verdict.candidates[0].as_record() == {
        "type": "button",
        "score": 1.0,
        "rules": ["button.control"],
    }


def test_auto_distinguishes_the_two_toggle_shaped_groups_by_geometry(demo_ir):
    verdicts = _classify(demo_ir).verdicts
    switch = demo_ir.measure("n000028")
    row = demo_ir.measure("n000044")

    assert verdicts["n000028"].type == "toggle"
    assert verdicts["n000044"].type == "checkbox"
    # Same child composition, different geometry: that is the only difference.
    assert switch["child_text_count"] == row["child_text_count"] == 1
    assert switch["child_image_count"] == row["child_image_count"] == 2
    assert switch["aspect_ratio"] < row["aspect_ratio"]


def test_auto_tree_mirrors_the_ir_structure(demo_ir):
    payload = report.tree_payload(_classify(demo_ir))

    assert payload["root"] == list(demo_ir.root)
    for node_id, record in payload["nodes"].items():
        assert record["children"] == list(demo_ir.nodes[node_id].children)
        assert record["bbox"] == list(demo_ir.nodes[node_id].bbox)


def test_auto_is_deterministic_across_runs(demo_ir):
    assert report.tree_payload(_classify(demo_ir)) == report.tree_payload(_classify(demo_ir))
