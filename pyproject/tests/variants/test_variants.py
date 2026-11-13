"""IR-level variant fixtures (design contract 7, plan T-10).

Variants exist so that "does classification depend on naming?" and "does it
de-duplicate images?" become exact experimental conditions.  They act on the
parsed IR only: the source PSD must come out of a variant run byte for byte
unchanged.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter

import pytest

from psd2ui import variants
from psd2ui.ir import serialize
from tests.variants.conftest import DEMO_PSD, open_demo_psd


@pytest.fixture
def stage(demo_psd):
    return variants.Stage.from_psd(demo_psd)


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_scramble_names_leaves_no_original_layer_name(stage):
    before = {node["name"] for node in stage.tree.payload["nodes"].values()}
    assert "BgColor.fillcolor" in before

    variants.apply("scramble-names", stage)

    after = {node["name"] for node in stage.tree.payload["nodes"].values()}
    # Every node got its own scrambled name, and none of the originals survive
    # (the sample does contain repeated names, so this is a set comparison).
    assert len(after) == len(stage.tree.payload["nodes"])
    assert after.isdisjoint(before)
    serialised = json.dumps(stage.tree.payload, ensure_ascii=False)
    for name in before:
        assert name not in serialised


def test_scramble_names_also_covers_skipped_hidden_layers():
    psd = open_demo_psd()
    next(layer for layer in psd.descendants() if layer.name == "Logo.img").visible = False
    stage = variants.Stage.from_psd(psd)
    assert stage.tree.skipped_hidden == ["Logo.img"]

    variants.apply("scramble-names", stage)

    assert stage.tree.skipped_hidden != ["Logo.img"]
    assert "Logo.img" not in json.dumps(stage.tree.skipped_hidden)


def test_scramble_names_mapping_is_stable(demo_psd):
    first = variants.Stage.from_psd(demo_psd)
    second = variants.Stage.from_psd(demo_psd)

    variants.apply("scramble-names", first)
    variants.apply("scramble-names", second)

    assert first.tree.payload == second.tree.payload
    assert serialize.dumps_json(first.tree.payload) == serialize.dumps_json(second.tree.payload)


def test_hide_layers_drops_the_subtree_and_records_it(stage):
    before = set(stage.tree.nodes)
    assert len(before) == 50

    variants.apply("hide-layers", stage)

    remaining = set(stage.tree.payload["nodes"])
    assert remaining < before
    assert len(stage.tree.skipped_hidden) == len(before - remaining)
    for node in stage.tree.payload["nodes"].values():
        assert set(node["children"]) <= remaining
        assert node["parent"] is None or node["parent"] in remaining
    assert set(stage.tree.payload["root"]) <= remaining


def test_hide_layers_drops_records_of_removed_nodes(stage):
    variants.apply("hide-layers", stage)

    for record_set in (stage.text, stage.effects, stage.colors, stage.features):
        assert set(record_set) <= set(stage.tree.payload["nodes"])


def test_inject_duplicates_adds_an_identical_sibling(stage):
    before = {node_id: dict(node) for node_id, node in stage.tree.payload["nodes"].items()}

    variants.apply("inject-duplicates", stage)

    tree_payload = stage.tree.payload
    payload = tree_payload["nodes"]
    added = sorted(set(payload) - set(before))
    assert added
    for clone_id in added:
        clone = payload[clone_id]
        source_id = next(
            (
                node_id
                for node_id, node in before.items()
                if node["name"] == clone["name"]
                and node["bbox"] == clone["bbox"]
                and node["kind"] == clone["kind"]
            ),
            None,
        )
        assert source_id is not None, f"{clone_id} does not copy an existing layer"
        siblings = (
            tree_payload["root"]
            if clone["parent"] is None
            else payload[clone["parent"]]["children"]
        )
        assert siblings.index(clone_id) == siblings.index(source_id) + 1
        if source_id in stage.colors:
            assert stage.colors[clone_id] == stage.colors[source_id]
        if source_id in stage.features:
            assert stage.features[clone_id] == stage.features[source_id]


def test_inject_duplicates_records_where_every_clone_came_from(stage):
    before = set(stage.tree.nodes)

    variants.apply("inject-duplicates", stage)

    added = set(stage.tree.nodes) - before
    sources = stage.duplicate_sources
    assert added
    assert set(sources) == added
    for clone_id, source_id in sources.items():
        assert source_id in before
        clone = stage.tree.payload["nodes"][clone_id]
        source = stage.tree.payload["nodes"][source_id]
        assert (clone["name"], clone["kind"], clone["bbox"]) == (
            source["name"],
            source["kind"],
            source["bbox"],
        )


def test_injecting_then_hiding_leaves_a_consistent_provenance(stage):
    # A clone may itself be sampled for removal, so any recorded source has to
    # be dropped with the node it describes.
    variants.apply("inject-duplicates,hide-layers", stage)

    nodes = set(stage.tree.payload["nodes"])
    assert set(stage.duplicate_sources) <= nodes
    assert set(stage.duplicate_sources.values()) <= nodes
    # Every surviving clone still copies a surviving node.
    for clone_id, source_id in stage.duplicate_sources.items():
        assert stage.tree.payload["nodes"][clone_id]["name"] == (
            stage.tree.payload["nodes"][source_id]["name"]
        )


def test_hiding_records_every_removed_node_exactly_once(stage):
    # Names repeat in real documents, so the skipped-hidden report is compared
    # as a multiset of names rather than as a set.
    before = dict(stage.tree.nodes)

    variants.apply("hide-layers", stage)

    removed = set(before) - set(stage.tree.nodes)
    assert Counter(stage.tree.skipped_hidden) == Counter(before[node_id].name for node_id in removed)


def test_transforms_that_clone_nothing_record_no_source(stage):
    variants.apply("scramble-names,hide-layers,swap-fonts", stage)

    assert stage.duplicate_sources == {}


def test_swap_fonts_changes_every_text_font(stage):
    before = {node_id: record["font"] for node_id, record in stage.text.items()}
    assert len(set(before.values())) > 1

    variants.apply("swap-fonts", stage)

    after = {node_id: record["font"] for node_id, record in stage.text.items()}
    assert set(after) == set(before)
    assert all(after[node_id] != before[node_id] for node_id in before)


def test_unknown_variant_is_rejected(stage):
    with pytest.raises(ValueError, match="no-such-variant"):
        variants.apply("scramble-names,no-such-variant", stage)
    # Nothing was applied.
    assert stage.tree.payload["nodes"]["n000000"]["name"] == "BgColor.fillcolor"


def test_combined_spec_applies_every_transform(stage):
    applied = variants.apply("scramble-names,hide-layers,inject-duplicates,swap-fonts", stage)

    assert applied == ["scramble-names", "hide-layers", "inject-duplicates", "swap-fonts"]
    assert len(stage.tree.nodes) != 50


def test_variant_run_never_writes_the_source_document():
    psd = open_demo_psd()
    before = _sha256(DEMO_PSD)

    stage = variants.Stage.from_psd(psd)
    variants.apply("scramble-names,hide-layers,inject-duplicates,swap-fonts", stage)
    serialize.dumps_json(stage.tree.payload)
    serialize.dumps_json(stage.text)

    assert _sha256(DEMO_PSD) == before
