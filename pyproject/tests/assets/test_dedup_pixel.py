"""Pixel-identical deduplication (design contract 3, plan T-02, AC-2).

The sample document carries a real duplicate pair: two layers whose pixels match
byte for byte at the same size. It must collapse to one resource with one PNG.
"""

from __future__ import annotations

from pathlib import Path

from psd2ui.assets import export

from tests.assets.conftest import group_of, node_of_size, usage_of


def test_the_sample_duplicate_pair_shares_one_resource(slice_payload, nodes):
    first = node_of_size(nodes, "ButtonBule", 181, 51)
    second = node_of_size(nodes, "ref ButtonBule", 181, 51)

    assert usage_of(slice_payload, first)["resource"] == usage_of(slice_payload, second)["resource"]


def test_the_duplicate_group_is_based_on_pixel_identity(dedup_payload, slice_payload, nodes):
    first = node_of_size(nodes, "ButtonBule", 181, 51)
    second = node_of_size(nodes, "ref ButtonBule", 181, 51)
    resource = usage_of(slice_payload, first)["resource"]
    group = group_of(dedup_payload, resource)

    assert group["basis"] == "pixel_identical"
    assert group["members"] == [first, second]


def test_the_duplicate_group_carries_auditable_evidence(dedup_payload, slice_payload, nodes):
    resource = usage_of(slice_payload, node_of_size(nodes, "ButtonBule", 181, 51))["resource"]
    evidence = group_of(dedup_payload, resource)["evidence"]

    assert len(evidence["content_sha256"]) == 64
    assert evidence["pixels"] == 181 * 51
    assert evidence["size"] == [181, 51]


def test_identical_layers_leave_exactly_one_png_on_disk(staged_demo: Path, slice_payload, nodes):
    resource = usage_of(slice_payload, node_of_size(nodes, "ButtonBule", 181, 51))["resource"]
    record = slice_payload["resources"][resource]
    pngs = sorted(path.name for path in (staged_demo / export.IMAGE_DIRNAME).glob("*.png"))

    assert (staged_demo / record["file"]).is_file()
    assert pngs.count(f"{resource}.png") == 1


def test_every_pixel_node_is_used_exactly_once(slice_payload, demo_tree):
    used = [usage["node"] for usage in slice_payload["usages"]]
    pixel_nodes = [node.id for node in demo_tree.nodes.values() if node.kind == "pixel"]

    assert used == pixel_nodes
