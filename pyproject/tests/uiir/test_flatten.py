"""#10: adjustment layers and clipping masks, without asking the artist to bake.

An adjustment layer owns no pixels and a clipping layer's pixels only mean
something against their base, so neither can be exported as a picture of its own:
measured on ``psd/风系养成排行榜.psd``, rasterising them alone gave fully
transparent images -- 38 of 75 resources blank, 84 of 142 nodes pointing at them.

The unit that works is the group.  ``group.composite(force=True)`` applies the
adjustments (measured: switching 13 of them off changes 54.7% of the group's
pixels, max ΔRGB 81) and equals "render the document with only this subtree
visible, then crop" with ΔRGB = 0 on every top-level group of both real documents.

What these tests pin is the decision, not the pixels: which subtree is flattened,
which nodes stop being exported on their own, which cases are refused, and that no
blank picture reaches the package.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer

from psd2ui.uiir import assets, build, flatten

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"
ADJUSTMENT_PSD = REPO_ROOT / "art" / "screens" / "风系养成排行榜.psd"


def _solid(size, colour=(200, 30, 30, 255)) -> Image.Image:
    return Image.new("RGBA", size, colour)


def _make_adjustment(layer) -> None:
    """Turn *layer* into a real adjustment layer, the way psd-tools can.

    psd-tools cannot construct one -- its record needs data the writer does not
    produce -- but a tagged block on an existing layer makes the reader build an
    ``Invert`` instance, which is exactly what Photoshop writes.  Same technique
    as the ``adjustment_psd`` fixture, and the reason the check under test is an
    ``isinstance`` against the real class rather than a kind string.
    """
    from psd_tools.api.adjustments import TYPES

    key = next(name for name, cls in TYPES.items() if cls.__name__ == "Invert")
    layer._record.tagged_blocks.set_data(key)


def _without_merged_picture(psd) -> None:
    """Replace the stored merged picture with a flat one.

    Saving a document whose merged image is the original would composite layers
    psd-tools cannot draw, and the file would be saved with whatever it managed.
    """
    psd._record.image_data = PSDImage.frompil(
        Image.new("RGBA", psd.size, (0, 0, 0, 0))
    )._record.image_data


def _group_with_adjustment(tmp_path: Path, *, states: bool = False, hidden: bool = False) -> Path:
    """A screen whose decorated group carries an adjustment layer."""
    psd = PSDImage.frompil(_solid((120, 80), (0, 0, 0, 0)))
    root = Group.new(psd, "WindowDemo #screen")
    decorated = Group.new(root, "decor")
    PixelLayer.frompil(_solid((60, 40)), decorated, "@up" if states else "plate")
    layer = PixelLayer.frompil(_solid((8, 8)), decorated, "curve")
    _make_adjustment(layer)
    decorated.visible = not hidden
    _without_merged_picture(psd)
    path = tmp_path / "art" / "screens" / "WindowDemo.psd"
    path.parent.mkdir(parents=True, exist_ok=True)
    psd.save(path)
    return path


# --- the decision -----------------------------------------------------------


def test_a_group_holding_an_adjustment_layer_is_a_flatten_root(tmp_path):
    document = build.build(_group_with_adjustment(tmp_path), project_root=tmp_path).documents[0]

    records = flatten.plan(document)

    assert len(records) == 1
    record = records[0]
    assert record.allowed, record
    assert "调整层" in record.reason
    assert record.adjustments == ("invert",)


def test_a_group_without_adjustments_is_not_flattened():
    """The sample has none, so nothing is baked and its structure is preserved."""
    document = build.build(DEMO_PSD, project_root=REPO_ROOT).documents[0]

    assert flatten.plan(document) == []


def test_the_nodes_inside_a_flattened_subtree_stop_being_sources(tmp_path):
    document = build.build(_group_with_adjustment(tmp_path), project_root=tmp_path).documents[0]
    records = flatten.plan(document)

    excluded = flatten.excluded_nodes(document, records)

    record = records[0]
    interior = [
        uid
        for uid in document.nodes
        if flatten.inside(document, record.node_id, uid) and uid != record.node_id
    ]
    assert interior
    assert set(interior) <= set(excluded)
    assert record.node_id not in excluded, "the flattened root is still exported, as a picture"


def test_a_leaf_that_is_an_adjustment_layer_has_no_picture_of_its_own(tmp_path):
    document = build.build(_group_with_adjustment(tmp_path), project_root=tmp_path).documents[0]
    adjustment_nodes = [
        node
        for node in document.nodes.values()
        if getattr(node.layer, "kind", "") == "invert"
    ]

    assert adjustment_nodes
    for node in adjustment_nodes:
        assert flatten.requires_own_flatten(node) is not None


def test_a_clipping_layer_is_reported_as_unexportable_on_its_own():
    class FakeClip:
        kind = "pixel"
        clipping = True

    node = type("N", (), {"layer": FakeClip()})()

    assert flatten.requires_own_flatten(node) is not None


# --- the refusal ------------------------------------------------------------


def test_an_adjustment_layer_over_state_artwork_is_refused(tmp_path):
    """Flattening would merge the states; splitting changes the artist's tree."""
    result = build.build(_group_with_adjustment(tmp_path, states=True), project_root=tmp_path)
    codes = {item.code for item in result.diagnostics.items}

    assert "ADJUSTMENT_OVER_STATES" in codes, codes
    assert not result.ok


def test_an_adjustment_layer_with_no_group_above_it_is_still_an_error(tmp_path):
    """Its effect covers the whole package, so no subtree can capture it.

    A *temporary* layer outside every package is ignored at export and no longer
    reports anything.  The error is about the canvas rung, where there is no
    group above the layer at all: its effect covers the whole document.
    """
    psd = PSDImage.frompil(_solid((60, 40), (0, 0, 0, 0)))
    root = Group.new(psd, "WindowDemo")
    PixelLayer.frompil(_solid((30, 20)), root, "plate")
    loose = PixelLayer.frompil(_solid((8, 8)), psd, "curve")
    _make_adjustment(loose)
    _without_merged_picture(psd)
    path = tmp_path / "art" / "screens" / "Loose.psd"
    path.parent.mkdir(parents=True, exist_ok=True)
    psd.save(path)

    result = build.build(path, project_root=tmp_path)
    messages = [item for item in result.diagnostics.items if item.code == "EFFECT_UNSUPPORTED"]

    assert messages, {item.code for item in result.diagnostics.items}
    assert "没有可以整体烘焙的组" in messages[0].message


# --- the product ------------------------------------------------------------


def test_a_flattened_group_reaches_the_slice_as_one_picture(tmp_path):
    document = build.build(_group_with_adjustment(tmp_path), project_root=tmp_path).documents[0]

    payload = assets.slice_document(document, tmp_path / "run")

    root = flatten.plan(document)[0].node_id
    usage_nodes = {usage["node"] for usage in payload["usages"]}
    assert root in usage_nodes, "the flattened subtree must be one of the pictures"


def test_no_transparent_picture_reaches_the_package(tmp_path):
    """The defect this slice exists for: 38 of 75 resources were blank."""
    document = build.build(_group_with_adjustment(tmp_path), project_root=tmp_path).documents[0]

    payload = assets.slice_document(document, tmp_path / "run")

    for resource_id, record in payload["resources"].items():
        image = np.asarray(Image.open(tmp_path / "run" / record["file"]).convert("RGBA"))
        assert image[..., 3].max() > 0, f"{resource_id} is fully transparent"


def test_a_hidden_flatten_root_is_skipped_rather_than_written_blank(tmp_path):
    """A hidden group hides its own content, so its raster is empty by definition."""
    document = build.build(
        _group_with_adjustment(tmp_path, hidden=True), project_root=tmp_path
    ).documents[0]

    payload = assets.slice_document(document, tmp_path / "run")

    for resource_id, record in payload["resources"].items():
        image = np.asarray(Image.open(tmp_path / "run" / record["file"]).convert("RGBA"))
        assert image[..., 3].max() > 0, f"{resource_id} is a blank picture"


# --- the real corpus --------------------------------------------------------


@pytest.mark.slow
@pytest.mark.skipif(not ADJUSTMENT_PSD.is_file(), reason="the real corpus is absent")
def test_the_real_rank_screen_generates_without_blocking(tmp_path):
    """It used to exit 1 with 19 EFFECT_UNSUPPORTED errors and 38 blank pictures."""
    from psd2ui.commands.uiir import run_uiir

    out = tmp_path / "out"
    status = run_uiir(
        psd_path=ADJUSTMENT_PSD, out_dir=out, project_root=REPO_ROOT, assets=True
    )

    assert status == 0
    ir = json.loads((out / "uiir.json").read_text(encoding="utf-8"))
    blanks = 0
    for record in ir["assets"]["resources"].values():
        image = np.asarray(Image.open(out / record["file"]).convert("RGBA"))
        if image[..., 3].max() == 0:
            blanks += 1
    assert blanks == 0
    assert ir["flatten"]["flattened"], "the screen's adjusted groups must be recorded"
    assert ir["flatten"]["blocked"] == []
