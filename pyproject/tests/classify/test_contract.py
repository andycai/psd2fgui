"""Classifier contract and the unified component tree (design contract 1/2).

Both classifiers must answer with the same shape, so the three downstream
generators never learn that a *mode* exists (design D-1).  The tree they feed
downstream is a single-rooted tree that carries a display name per node
(design D-5/D-6), which is what the golden criterion later pins.
"""

from __future__ import annotations

import pytest

from psd2ui.classify import base, report
from psd2ui.classify.auto import AutoClassifier
from psd2ui.classify.suffix import SuffixClassifier
from tests.classify.conftest import build_ir, demo_ir, derived_tree

EXPECTED_TYPES = (
    "button",
    "checkbox",
    "container",
    "dropdown",
    "image",
    "input",
    "label",
    "scrollview",
    "slider",
    "toggle",
)

#: Node ids of the sample document that carry interaction semantics.
INTERACTION_NODES = {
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

NODE_KEYS = {"type", "confidence", "evidence", "degraded", "bbox", "children", "name", "layer", "derived"}


def _classify(ir, kind):
    classifier = SuffixClassifier() if kind == "suffix" else AutoClassifier()
    options = base.ClassifyOptions(mode=kind, use_name_hints=kind == "suffix")
    return classifier.classify(ir, options)


def _payload(ir, kind):
    return report.tree_payload(derived_tree(ir, kind))


def _broken(tree, **overrides):
    return base.ComponentTree(
        mode=tree.mode,
        canvas=tree.canvas,
        nodes=overrides.get("nodes", tree.nodes),
        root=overrides.get("root", tree.root),
        threshold=tree.threshold,
        verdicts=tree.verdicts,
        derived_ids=tree.derived_ids,
    )


def test_classify_options_defaults_never_read_names():
    options = base.ClassifyOptions(mode="auto")

    assert options.use_name_hints is False
    assert options.confidence_threshold is None
    assert options.mode == "auto"


def test_both_classifiers_emit_the_same_schema(demo_ir):
    suffix = _payload(demo_ir, "suffix")
    auto = _payload(demo_ir, "auto")

    assert suffix["schema"] == auto["schema"] == base.COMPONENT_TREE_SCHEMA
    assert base.COMPONENT_TREE_SCHEMA == "psd2ui.component-tree/3"
    assert set(suffix) == set(auto) == {"schema", "mode", "canvas", "nodes", "root"}
    assert suffix["canvas"] == auto["canvas"] == {"width": 750, "height": 1334, "scale": 2}
    assert sorted(suffix["nodes"]) == sorted(auto["nodes"])
    for node_id, record in suffix["nodes"].items():
        assert set(record) == set(auto["nodes"][node_id]), node_id


def test_every_node_has_the_contract_two_key_set_in_both_modes(demo_ir):
    for mode in ("suffix", "auto"):
        payload = _payload(demo_ir, mode)
        assert len(payload["nodes"]) == 51
        for node_id, record in payload["nodes"].items():
            assert set(record) == NODE_KEYS, (mode, node_id)
        # The tree shape must not depend on whether a node was degraded.
        for node_id, record in payload["nodes"].items():
            assert isinstance(record["degraded"], bool), (mode, node_id)


def test_every_node_uses_one_of_the_ten_component_types(demo_ir):
    for mode in ("suffix", "auto"):
        payload = _payload(demo_ir, mode)
        for node_id, record in payload["nodes"].items():
            assert record["type"] in EXPECTED_TYPES, node_id


def test_node_order_is_the_derived_root_then_the_ir_depth_first_order(demo_ir):
    for mode in ("suffix", "auto"):
        tree = derived_tree(demo_ir, mode)
        base.validate_tree(
            tree, demo_ir.order(), set(demo_ir.nodes), derived=tree.derived_ids
        )
        assert list(tree.root) == ["screen"]
        assert tree.order() == ["screen", *demo_ir.order()]


def test_validate_tree_rejects_a_reordered_tree(demo_ir):
    tree = derived_tree(demo_ir, "auto")
    order = demo_ir.order()
    children = list(tree.nodes["screen"]["children"])
    children[0], children[1] = children[1], children[0]
    nodes = dict(tree.nodes)
    nodes["screen"] = dict(nodes["screen"], children=children)
    broken = _broken(tree, nodes=nodes)

    with pytest.raises(ValueError, match="depth-first"):
        base.validate_tree(broken, order, set(demo_ir.nodes), derived=tree.derived_ids)


def test_validate_tree_rejects_a_tree_that_dropped_an_ir_node(demo_ir):
    tree = derived_tree(demo_ir, "auto")
    nodes = {key: value for key, value in tree.nodes.items() if key != "n000007"}
    nodes["n000006"] = dict(nodes["n000006"], children=["n000008"])
    broken = _broken(tree, nodes=nodes)

    with pytest.raises(ValueError, match="does not cover the IR"):
        base.validate_tree(broken, demo_ir.order(), set(demo_ir.nodes), derived=tree.derived_ids)


def test_validate_tree_rejects_a_node_unreachable_from_root(demo_ir):
    tree = derived_tree(demo_ir, "auto")
    nodes = dict(tree.nodes)
    children = [node_id for node_id in nodes["screen"]["children"] if node_id != "n000000"]
    nodes["screen"] = dict(nodes["screen"], children=children)
    nodes["n000000"] = dict(nodes["n000000"], children=[])
    broken = _broken(tree, nodes=nodes)

    with pytest.raises(ValueError, match="not reachable from root"):
        base.validate_tree(broken, demo_ir.order(), set(demo_ir.nodes), derived=tree.derived_ids)


def test_validate_tree_rejects_an_unknown_type(demo_ir):
    tree = derived_tree(demo_ir, "auto")
    nodes = dict(tree.nodes)
    nodes["n000000"] = dict(nodes["n000000"], type="progress")
    broken = _broken(tree, nodes=nodes)

    with pytest.raises(ValueError, match="component type"):
        base.validate_tree(broken, demo_ir.order(), set(demo_ir.nodes), derived=tree.derived_ids)


def test_validate_tree_rejects_a_duplicate_display_name(demo_ir):
    tree = derived_tree(demo_ir, "auto")
    nodes = dict(tree.nodes)
    nodes["n000001"] = dict(nodes["n000001"], name=nodes["n000000"]["name"])
    broken = _broken(tree, nodes=nodes)

    with pytest.raises(ValueError, match="duplicate display name"):
        base.validate_tree(broken, demo_ir.order(), set(demo_ir.nodes), derived=tree.derived_ids)


def test_validate_tree_rejects_an_empty_display_name(demo_ir):
    tree = derived_tree(demo_ir, "auto")
    nodes = dict(tree.nodes)
    nodes["n000001"] = dict(nodes["n000001"], name="")
    broken = _broken(tree, nodes=nodes)

    with pytest.raises(ValueError, match="n000001: name"):
        base.validate_tree(broken, demo_ir.order(), set(demo_ir.nodes), derived=tree.derived_ids)


def test_validate_tree_requires_exactly_one_root(demo_ir):
    tree = derived_tree(demo_ir, "auto")
    broken = _broken(tree, root=[])

    with pytest.raises(ValueError, match="exactly one root"):
        base.validate_tree(broken, demo_ir.order(), set(demo_ir.nodes), derived=tree.derived_ids)


def test_validate_tree_requires_the_derived_root_to_be_a_container(demo_ir):
    tree = derived_tree(demo_ir, "auto")
    nodes = dict(tree.nodes)
    nodes["screen"] = dict(nodes["screen"], type="image")
    broken = _broken(tree, nodes=nodes)

    with pytest.raises(ValueError, match="screen"):
        base.validate_tree(broken, demo_ir.order(), set(demo_ir.nodes), derived=tree.derived_ids)


def test_evidence_is_never_empty_and_names_a_declared_feature(demo_ir):
    for mode in ("suffix", "auto"):
        payload = _payload(demo_ir, mode)
        for node_id, record in payload["nodes"].items():
            assert record["evidence"], node_id
            for item in record["evidence"]:
                assert item["feature"] in base.DECISION_FEATURES, (node_id, item)
                assert set(item) == {"feature", "value", "weight"}


def test_tree_mirrors_the_ir_structure_exactly(demo_ir):
    payload = _payload(demo_ir, "auto")

    assert payload["root"] == ["screen"]
    assert payload["nodes"]["screen"]["children"] == list(demo_ir.root)
    for node_id, record in payload["nodes"].items():
        if node_id == "screen":
            continue
        node = demo_ir.nodes[node_id]
        assert record["children"] == list(node.children)
        assert record["bbox"] == list(node.bbox)
        assert record["layer"] == demo_ir.name_of(node_id)
        assert record["derived"] is False


def test_the_derived_root_is_flagged_and_named(demo_ir):
    payload = _payload(demo_ir, "auto")
    root = payload["nodes"]["screen"]

    assert root["derived"] is True
    assert root["layer"] == ""
    assert root["name"] == "Screen"
    assert root["bbox"] == [0, 0, 750, 1334]


def test_build_tree_can_still_omit_the_derivation(demo_ir):
    tree = _classify(demo_ir, "auto")

    assert list(tree.root) == list(demo_ir.root)
    assert "screen" not in tree.nodes
    assert tree.derived_ids == ()
    assert len(tree.nodes) == 50


def test_interaction_nodes_agree_between_the_classifiers(demo_ir):
    suffix = _payload(demo_ir, "suffix")["nodes"]
    auto = _payload(demo_ir, "auto")["nodes"]

    for node_id, expected in INTERACTION_NODES.items():
        assert suffix[node_id]["type"] == expected, node_id
        assert auto[node_id]["type"] == expected, node_id


def test_ir_can_be_loaded_from_the_parse_stage(demo_out):
    ir = base.load_ir(demo_out)

    assert (ir.canvas["width"], ir.canvas["height"], ir.canvas["scale"]) == (750, 1334, 2)
    assert report.tree_payload(_classify(ir, "auto"))["canvas"] == {
        "width": 750,
        "height": 1334,
        "scale": 2,
    }
    assert len(ir.nodes) == 50
    assert ir.root[0] == "n000000"
    assert ir.features["n000006"]["aspect_ratio"] == pytest.approx(3.549)


def test_load_ir_reports_a_missing_parse_stage(tmp_path):
    with pytest.raises(FileNotFoundError, match="01-parse"):
        base.load_ir(tmp_path)


def test_measure_exposes_the_documented_structural_signature(demo_ir):
    measured = demo_ir.measure("n000006")
    documented = {
        "aspect_ratio",
        "fill_ratio",
        "corner_radius",
        "border_widths",
        "row_constancy",
        "column_constancy",
        "child_text_count",
        "child_image_count",
        "fill_vs_parent_delta",
    }

    assert documented <= set(measured)
    assert measured["child_text_count"] == 1
    assert measured["child_image_count"] == 1
    assert measured["aspect_ratio"] == pytest.approx(3.549)


def test_measure_only_reads_the_node_and_its_parent_tree(demo_ir):
    measured = demo_ir.measure("n000007")

    assert measured["kind"] == "pixel"
    assert measured["border_widths"] == {"bottom": 1, "left": 1, "right": 1, "top": 1}
    assert measured["border_width"] == 1
    assert measured["area_ratio"] == pytest.approx(181 * 51 / (750 * 1334))
    # No ancestor of this layer carries colours of its own, so the delta is undefined.
    assert measured["fill_vs_parent_delta"] is None


def test_the_parent_index_is_derived_from_the_tree(demo_ir):
    assert demo_ir.parents["n000008"] == "n000006"
    assert demo_ir.parents["n000006"] == "n000002"
    assert "n000000" not in demo_ir.parents


def test_fill_vs_parent_delta_compares_against_the_nearest_coloured_ancestor():
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={
            "n0": dict(name="base", kind="pixel", bbox=(0, 0, 50, 50), children=["n1"]),
            "n1": dict(name="kid", kind="pixel", bbox=(0, 0, 10, 10), children=[]),
        },
        root=["n0"],
        colors={"n0": {"color": "#000000"}, "n1": {"color": "#808080"}},
    )

    assert ir.measure("n1")["fill_vs_parent_delta"] == pytest.approx(128 / 255, abs=1e-4)
    assert ir.measure("n0")["fill_vs_parent_delta"] is None


def test_fill_vs_parent_delta_walks_past_uncoloured_ancestors():
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={
            "n0": dict(name="base", kind="pixel", bbox=(0, 0, 50, 50), children=["n1"]),
            "n1": dict(name="group", kind="group", bbox=(0, 0, 40, 40), children=["n2"]),
            "n2": dict(name="leaf", kind="pixel", bbox=(0, 0, 10, 10), children=[]),
        },
        root=["n0"],
        colors={"n0": {"color": "#FFFFFF"}, "n2": {"color": "#000000"}},
    )

    assert ir.measure("n2")["fill_vs_parent_delta"] == 1.0


def test_build_ir_helper_is_available_for_synthetic_nodes():
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={
            "n0": dict(name="a", kind="pixel", bbox=(0, 0, 10, 10), children=[]),
        },
        root=["n0"],
    )

    assert ir.measure("n0")["kind"] == "pixel"
