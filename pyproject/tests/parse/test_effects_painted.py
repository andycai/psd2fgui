"""#11: layer styles and vector shapes, measured rather than assumed.

Two facts drove this slice, both measured on the real corpus:

* **psd-tools paints four styles and not the rest.**  Comparing each
  effect-bearing layer's own pixels with its composite: a painted style either
  widens the opaque area (Stroke: 7690 -> 17497 px) or replaces one flat colour
  with many (GradientOverlay: 1 -> 479).  DropShadow, InnerShadow, InnerGlow,
  OuterGlow and BevelEmboss leave both numbers unchanged, so they are not drawn at
  all rather than drawn imprecisely.
* **a vector shape stores geometry, not pixels.**  ``numpy()`` returns None for it,
  so 32 of 38 shapes in psd/风系养成排行榜.psd exported as fully transparent
  images -- the product showed nothing where the design has a plate or a bar.  The
  composite has the real pixels, styles included.

The tests read the real documents rather than building styled layers by hand:
``Stroke`` needs a descriptor and an image-resource block to construct, and a
hand-built stand-in would only prove that the stand-in behaves like the stand-in.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from psd2ui.parse import effects, pixels, reader

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"
RANK_PSD = REPO_ROOT / "art" / "screens" / "风系养成排行榜.psd"
if not RANK_PSD.is_file():
    pytest.skip("PSD corpus absent", allow_module_level=True)


def _tree(path: Path):
    from psd_tools import PSDImage

    return reader.read_layers(PSDImage.open(path))


def _styled_nodes(tree):
    return [
        node
        for node in tree.nodes.values()
        if effects.enabled(node.layer)
    ]


# --- the one statement of what psd-tools paints ------------------------------


def test_the_painted_set_is_the_measured_one():
    """Four styles: the three overlays and the stroke."""
    measured = {"Stroke", "ColorOverlay", "GradientOverlay", "PatternOverlay"}

    assert set(effects.PAINTED_BY_PSD_TOOLS) == measured


def test_the_uiir_renderer_reads_that_one_statement():
    """Two copies would let a style be called painted in one file and lost in the other."""
    from psd2ui.uiir import smartobjects

    assert smartobjects.SUPPORTED_EFFECTS is effects.PAINTED_BY_PSD_TOOLS


def test_painted_and_lost_partition_the_enabled_styles():
    tree = _tree(DEMO_PSD)

    styled = _styled_nodes(tree)

    assert styled, "the sample carries layer styles"
    for node in styled:
        names = set(effects.enabled(node.layer))
        assert set(effects.painted(node.layer)) | set(effects.lost(node.layer)) == names
        assert not (set(effects.painted(node.layer)) & set(effects.lost(node.layer)))


def test_the_sample_declares_both_a_painted_and_an_unpainted_style():
    """Otherwise neither branch below is exercised by the corpus."""
    tree = _tree(DEMO_PSD)
    painted = {name for node in _styled_nodes(tree) for name in effects.painted(node.layer)}
    lost = {name for node in _styled_nodes(tree) for name in effects.lost(node.layer)}

    assert "Stroke" in painted
    assert "DropShadow" in lost


# --- the pixel boundary ------------------------------------------------------


def test_a_painted_style_reaches_the_exported_picture():
    """The stroke lives in the composite, so the layer's own planes would drop it."""
    tree = _tree(DEMO_PSD)
    node = next(
        item
        for item in _styled_nodes(tree)
        if "Stroke" in effects.painted(item.layer) and item.layer.numpy() is not None
    )

    image = pixels.layer_rgba(node)

    own = node.layer.numpy()
    own_alpha = np.clip(np.rint(own[..., 3] * 255), 0, 255)
    assert (image[..., 3] > 8).sum() > (own_alpha > 8).sum(), (
        "a painted stroke widens the picture; equal counts mean it was dropped"
    )
    assert image.shape[:2] == (node.bbox[3] - node.bbox[1], node.bbox[2] - node.bbox[0])


def test_a_vector_shape_gets_a_picture_instead_of_nothing():
    """Measured before the fix: 32 of 38 shapes were exported fully transparent."""
    tree = _tree(RANK_PSD)
    shapes = [node for node in tree.nodes.values() if node.layer.kind == "shape"]

    assert shapes
    rendered = [node for node in shapes if pixels.layer_rgba(node)[..., 3].max() > 0]
    assert rendered, "no shape renders through its composite"

    # The remainder must be clipping layers: their appearance belongs to a base,
    # which the group-level bake covers.  Anything else would be a silent blank.
    blank = [node for node in shapes if pixels.layer_rgba(node)[..., 3].max() == 0]
    non_clipping = [node for node in blank if not getattr(node.layer, "clipping", False)]
    assert non_clipping == [], [node.name for node in non_clipping]


def _node_with(layer) -> reader.LayerNode:
    """A real tree node around a stub layer.

    The real class rather than a look-alike: ``_composite_rgba`` reads the node's
    box and its layer, and a duck-typed stand-in would prove only that the stand-in
    works.
    """
    return reader.LayerNode(
        id="n1",
        layer=layer,
        name="probe",
        kind="pixel",
        parent=None,
        color_mode="RGB",
    )


def test_a_layer_whose_composite_does_not_fit_its_box_is_not_used():
    """A misplaced picture is worse than a missing style."""

    def wrong_size(**_kwargs):
        return Image.new("RGBA", (50, 50), (1, 2, 3, 255))

    node = _node_with(type("L", (), {"composite": staticmethod(wrong_size), "bbox": (0, 0, 10, 10)})())

    assert pixels._composite_rgba(node) is None


def test_a_layer_whose_composite_raises_falls_back():
    def boom(**_kwargs):
        raise ValueError("psd-tools cannot render this")

    node = _node_with(type("L", (), {"composite": staticmethod(boom), "bbox": (0, 0, 10, 10)})())

    assert pixels._composite_rgba(node) is None


# --- the product says what it cannot draw ------------------------------------


def test_an_unpainted_style_is_reported_per_layer():
    from psd2ui.uiir import build

    result = build.build(DEMO_PSD, project_root=REPO_ROOT)
    reported = [item for item in result.diagnostics.items if item.code == "EFFECT_NOT_PAINTED"]

    assert reported, {item.code for item in result.diagnostics.items}
    styles = {style for item in reported for style in item.detail["styles"]}
    assert "DropShadow" in styles
    # Not blocking: the layer is exported and looks like itself minus the style.
    assert not any(item.blocking for item in reported)


def test_a_painted_style_is_not_reported_as_missing():
    from psd2ui.uiir import build

    result = build.build(DEMO_PSD, project_root=REPO_ROOT)
    styles = {
        style
        for item in result.diagnostics.items
        if item.code == "EFFECT_NOT_PAINTED"
        for style in item.detail["styles"]
    }

    assert styles
    assert not (styles & effects.PAINTED_BY_PSD_TOOLS)


# --- shapes in the generator ------------------------------------------------


def test_a_shape_with_a_sliced_picture_is_drawn_as_a_picture():
    """The editor has no vector element, but the design shows a picture."""
    from psd2ui.generate.fgui_ir import mapping

    record = {"kind": "shape", "uid": "u:1"}

    assert mapping.map_node(record, has_picture=True).type_name == "image"


def test_a_shape_without_a_picture_is_still_refused():
    """One that was not sliced has nothing to draw, and an empty container lies."""
    from psd2ui.generate.fgui_ir import mapping

    record = {"kind": "shape", "uid": "u:1"}

    mapped = mapping.map_node(record, has_picture=False)

    assert not mapped.ok
    assert "矢量形状" in (mapped.reason or "")


@pytest.mark.skipif(not RANK_PSD.is_file(), reason="corpus absent")
def test_the_real_rank_screen_now_has_no_unmappable_element(tmp_path):
    """It used to carry a `shape` gap; with pictures for shapes the gap closes."""
    from psd2ui.commands.uiir import run_uiir
    from psd2ui.generate.fgui_ir import generator

    out = tmp_path / "out"
    status = run_uiir(
        psd_path=RANK_PSD, out_dir=out, project_root=REPO_ROOT, assets=True
    )

    assert status == 0
    report = generator.generate(out, tmp_path / "fgui")

    assert report["gaps"] == []
