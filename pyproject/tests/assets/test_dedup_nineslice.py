"""Stretch-aware merging and usage separation (design D-1/D-3/D-4, plan T-06, AC-4).

A merged resource keeps exactly one source image, and every node that references
it records its own target box. The merging decision must be reachable without
reading a single layer name, otherwise the automatic classification mode loses
it entirely.
"""

from __future__ import annotations

from pathlib import Path

from psd2ui.assets import dedup, export, nineslice
from psd2ui.parse import reader

from tests.assets.conftest import group_of, node_of_size, usage_of


def test_the_source_and_its_stretched_instance_become_one_resource(slice_payload, nodes):
    source = node_of_size(nodes, "VbarBG.sliced", 20, 20)
    stretched = node_of_size(nodes, "ref VbarBG.vbarbg", 20, 200)

    assert usage_of(slice_payload, source)["resource"] == usage_of(slice_payload, stretched)["resource"]


def test_the_merge_is_based_on_the_nine_slice_fingerprint(dedup_payload, slice_payload, nodes):
    source = node_of_size(nodes, "VbarBG.sliced", 20, 20)
    stretched = node_of_size(nodes, "ref VbarBG.vbarbg", 20, 200)
    group = group_of(dedup_payload, usage_of(slice_payload, source)["resource"])

    assert group["basis"] == "nine_slice_fingerprint"
    assert group["members"] == [stretched, source]
    assert group["evidence"]["border"] == [5, 5, 5, 5]


def test_the_merged_resource_exports_exactly_one_png_at_the_source_size(
    staged_demo: Path, slice_payload, nodes, dedup_payload
):
    source = node_of_size(nodes, "VbarBG.sliced", 20, 20)
    resource = usage_of(slice_payload, source)["resource"]
    record = slice_payload["resources"][resource]
    pngs = sorted(path.name for path in (staged_demo / export.IMAGE_DIRNAME).glob("*.png"))

    assert record["size"] == [20, 20]
    assert record["file"] == f"{export.IMAGE_DIRNAME}/{resource}.png"
    assert pngs.count(f"{resource}.png") == 1
    assert len(pngs) == dedup_payload["stats"]["resources_exported"]


def test_both_usages_record_their_own_target_box_and_stretch_mode(slice_payload, nodes):
    source = node_of_size(nodes, "VbarBG.sliced", 20, 20)
    stretched = node_of_size(nodes, "ref VbarBG.vbarbg", 20, 200)
    source_usage = usage_of(slice_payload, source)
    stretched_usage = usage_of(slice_payload, stretched)

    assert source_usage["target_bbox"] == nodes[source]["bbox"]
    assert stretched_usage["target_bbox"] == nodes[stretched]["bbox"]
    assert source_usage["stretch_mode"] == "nine_slice"
    assert stretched_usage["stretch_mode"] == "nine_slice"


def test_the_look_alike_instances_stay_separate_resources(slice_payload, nodes):
    source = usage_of(slice_payload, node_of_size(nodes, "VbarBG.sliced", 20, 20))["resource"]
    grey = usage_of(slice_payload, node_of_size(nodes, "ref VbarBG.vbarbg", 30, 341))["resource"]
    panel = usage_of(slice_payload, node_of_size(nodes, "Panel.bg", 450, 341))["resource"]

    assert len({source, grey, panel}) == 3


def test_the_30x341_instance_keeps_its_own_source_image(slice_payload, nodes):
    grey = node_of_size(nodes, "ref VbarBG.vbarbg", 30, 341)
    record = slice_payload["resources"][usage_of(slice_payload, grey)["resource"]]

    assert record["size"] == [30, 341]


def test_merging_never_consults_layer_names(demo_psd, nodes):
    """The automatic mode replaces every name, so the merges must survive that.

    This is the strongest evidence the slice can offer: AC-4 holds on the golden
    path and still holds once nothing is annotated.
    """
    source = node_of_size(nodes, "VbarBG.sliced", 20, 20)
    stretched = node_of_size(nodes, "ref VbarBG.vbarbg", 20, 200)
    tree = reader.read_layers(demo_psd)
    before = dedup.plan(export.collect_sources(tree))

    for index, node in enumerate(tree.nodes.values()):
        node.name = f"layer{index:04d}"
    after = dedup.plan(export.collect_sources(tree))

    assert [group.members for group in before.groups] == [group.members for group in after.groups]
    assert [group.basis for group in before.groups] == [group.basis for group in after.groups]
    assert {group.basis for group in after.groups} == {"pixel_identical", "nine_slice_fingerprint"}
    for label, result in (("annotated", before), ("automatic", after)):
        pair = [group for group in result.groups if group.members == (stretched, source)]
        assert len(pair) == 1, label
        assert pair[0].basis == "nine_slice_fingerprint", label


def test_a_pixel_identical_pair_is_merged_by_pixels_not_by_fingerprint(dedup_payload, slice_payload, nodes):
    first = node_of_size(nodes, "ButtonBule", 181, 51)
    group = group_of(dedup_payload, usage_of(slice_payload, first)["resource"])

    assert group["basis"] == "pixel_identical"


def _source(node: str, image) -> export.Source:
    """A synthetic source, so grouping can be exercised without the sample."""
    height, width = image.shape[:2]
    return export.Source(
        node=node,
        bbox=(0, 0, width, height),
        image=image,
        detection=nineslice.detect(image),
    )


def test_a_group_reports_its_weakest_link_not_its_latest_merge():
    """Three members: a source, its stretched twin, and a pixel-identical copy.

    The last merge is by pixel identity, but the group as a whole still rests on
    the fingerprint, so labelling it pixel-identical would overstate the proof.
    """
    from tests.assets.synthetic import rounded_rect

    source = rounded_rect(width=20, height=20, radius=5)
    sources = [
        _source("n000001", source),
        _source("n000002", dedup.stretch(source, height=40)),
        _source("n000003", source.copy()),
    ]

    result = dedup.plan(sources)

    assert len(result.resources) == 1
    assert result.groups[0].members == ("n000001", "n000002", "n000003")
    assert result.groups[0].basis == "nine_slice_fingerprint"
    assert result.groups[0].evidence["border"] == [5, 5, 5, 5]


def test_a_stretch_mode_never_contradicts_the_resource_it_points_at(slice_payload):
    for usage in slice_payload["usages"]:
        record = slice_payload["resources"][usage["resource"]]
        assert usage["stretch_mode"] == ("nine_slice" if record["stretchable"] else "simple")


def test_stretch_mode_follows_the_resource_across_a_similarity_merge():
    """The one path where a node's own verdict can differ from the source image's.

    A similarity merge can join a sliceable plate to a smaller dithered copy that
    is not sliceable. The smaller one becomes the exported source, so both usages
    have to describe that image rather than their own node.
    """
    from tests.assets.synthetic import dithered, rounded_rect

    big = rounded_rect(width=40, height=40, radius=5)
    # ``strength`` has to exceed the detector's tolerance, or the ripple is
    # absorbed and the small copy is slicable after all.  That costs similarity,
    # so the merge threshold comes down with it -- this test is about the
    # stretch mode following the exported source, not about where the cut-off is.
    small = dithered(rounded_rect(width=20, height=20, radius=5), strength=3)
    assert nineslice.detect(big).stretchable is True
    assert nineslice.detect(small).stretchable is False

    result = dedup.plan(
        [_source("n000001", big), _source("n000002", small)],
        enable_phash=True,
        phash_threshold=0.75,
    )

    assert len(result.resources) == 1
    assert result.groups[0].basis == "phash"
    # The id is derived from content, so the test reads it from the group rather
    # than spelling it: a literal would pin a hash and tell us nothing.
    record = result.resources[result.groups[0].resource]
    assert record.stretchable is False
    assert record.size == (20, 20)
    assert {usage.stretch_mode for usage in result.usages} == {"simple"}


def test_stretching_repeats_the_middle_band_without_touching_the_corners(demo_tree, nodes):
    source = demo_tree.nodes[node_of_size(nodes, "VbarBG.sliced", 20, 20)]
    image = export.layer_rgba(source)
    stretched = dedup.stretch(image, height=200)

    assert stretched.shape == (200, 20, 4)
    assert (stretched[:5] == image[:5]).all()
    assert (stretched[-5:] == image[-5:]).all()
    assert (stretched[5:195] == image[5]).all()
