"""Optional perceptual-hash deduplication (design contract 3, plan T-07, REQ-3).

Similarity matching is off by default and must stay off: a false merge silently
deletes a distinct image. The tests pin the default, prove the switch works on a
constructed near-duplicate, and prove the sample gains no false merges when the
switch is on.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from psd2ui.assets import dedup, export, nineslice, phash

from tests.assets.conftest import node_of_size, run_assets_stage


def test_the_default_threshold_is_available_as_a_named_constant():
    assert phash.PHASH_DEFAULT_THRESHOLD == 0.98


def _parsed_assets_args(*argv: str):
    """The namespace the real CLI produces for `assets`, argparse defaults included."""
    from psd2ui import cli

    return cli.build_parser().parse_args(["assets", "--out", "out", *argv])


def test_the_command_line_switch_is_off_unless_it_is_asked_for():
    """REQ-3: similarity matching is opt-in at the CLI, not merely at the API.

    The stage fixtures call the function directly, so this is the only place the
    argparse default is actually pinned.
    """
    assert _parsed_assets_args().enable_phash is False
    assert _parsed_assets_args().phash_threshold == phash.PHASH_DEFAULT_THRESHOLD
    assert _parsed_assets_args("--enable-phash").enable_phash is True


def test_identical_images_have_a_similarity_of_one():
    image = np.full((20, 20, 4), 128, dtype=np.uint8)

    assert phash.similarity(image, image) == 1.0


def test_a_one_pixel_change_still_reads_as_highly_similar():
    image = np.zeros((64, 64, 4), dtype=np.uint8)
    image[..., 3] = 255
    nudged = image.copy()
    nudged[0, 0, 0] = 255

    assert phash.similarity(image, nudged) >= phash.PHASH_DEFAULT_THRESHOLD


def test_a_structurally_different_image_reads_as_dissimilar():
    left = np.zeros((64, 64, 4), dtype=np.uint8)
    left[:, :32, 3] = 255
    right = np.zeros((64, 64, 4), dtype=np.uint8)
    right[:, 32:, 3] = 255

    assert phash.similarity(left, right) < phash.PHASH_DEFAULT_THRESHOLD


def test_the_sample_gains_no_phash_group_without_the_switch(dedup_payload):
    assert all(group["basis"] != "phash" for group in dedup_payload["groups"])


def test_a_constructed_near_duplicate_is_merged_only_when_enabled(demo_tree, nodes):
    node = demo_tree.nodes[node_of_size(nodes, "Logo.img", 491, 82)]
    image = export.layer_rgba(node)
    nudged = image.copy()
    nudged[0, 0] = 255 - nudged[0, 0]
    sources = [
        export.Source(
            node="n000001",
            bbox=(0, 0, 491, 82),
            image=image,
            detection=nineslice.detect(image),
        ),
        export.Source(
            node="n000002",
            bbox=(0, 0, 491, 82),
            image=nudged,
            detection=nineslice.detect(nudged),
        ),
    ]

    off = dedup.plan(sources)
    on = dedup.plan(sources, enable_phash=True)

    assert len(off.resources) == 2
    assert len(on.resources) == 1
    assert on.groups[0].basis == "phash"


def test_enabling_phash_on_the_sample_does_not_merge_anything_new(tmp_path: Path):
    out = run_assets_stage(tmp_path / "with-phash", enable_phash=True)
    payload = json.loads((out / "dedup.json").read_text(encoding="utf-8"))

    assert payload["stats"]["resources_exported"] == 20
    assert all(group["basis"] != "phash" for group in payload["groups"])


def test_phash_never_folds_a_differently_coloured_asset_into_the_source(tmp_path: Path, nodes):
    """The AC-4 counterexample: the grey 30x341 and the green 450x341 stay apart.

    A gradient-only hash is invariant to a uniform rescaling of colour, so it
    reports the black 20x200 plate and the grey 30x341 plate as identical.  This
    asserts the switch does not act on that verdict at the default threshold.
    Lowering the threshold deliberately merges more, which is the operator's call.
    """
    out = run_assets_stage(tmp_path / "strict", enable_phash=True)
    payload = json.loads((out / "dedup.json").read_text(encoding="utf-8"))
    by_member = {
        member: group["members"] for group in payload["groups"] for member in group["members"]
    }
    source = node_of_size(nodes, "VbarBG.sliced", 20, 20)

    assert node_of_size(nodes, "ref VbarBG.vbarbg", 30, 341) not in by_member[source]
    assert node_of_size(nodes, "Panel.bg", 450, 341) not in by_member[source]


def test_a_grey_plate_is_not_called_similar_to_a_black_one(demo_tree, nodes):
    grey = demo_tree.nodes[node_of_size(nodes, "ref VbarBG.vbarbg", 30, 341)]
    black = demo_tree.nodes[node_of_size(nodes, "ref VbarBG.vbarbg", 20, 200)]

    assert phash.similarity(export.layer_rgba(grey), export.layer_rgba(black)) < 0.98


def test_stretch_mode_still_matches_the_resource_when_phash_is_enabled(tmp_path: Path):
    out = run_assets_stage(tmp_path / "invariant", enable_phash=True)
    payload = json.loads((out / "slice.json").read_text(encoding="utf-8"))

    for usage in payload["usages"]:
        record = payload["resources"][usage["resource"]]
        assert usage["stretch_mode"] == ("nine_slice" if record["stretchable"] else "simple")


def test_the_phash_digest_is_stable_for_the_same_pixels(demo_tree, nodes):
    node = demo_tree.nodes[node_of_size(nodes, "Logo.img", 491, 82)]
    image = export.layer_rgba(node)

    assert phash.digest(image) == phash.digest(image.copy())
    assert isinstance(phash.digest(image), str)
