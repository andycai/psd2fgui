"""Degradation of advanced PSD features and hidden-layer handling (plan T-08).

The sample document contains none of the advanced features, so the
degraded path is exercised with in-memory fixtures: psd-tools lets the clipping
flag and the visibility flag be flipped on a real document, and the mask
property is substituted for the duration of a test.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from psd_tools.api.layers import Layer

from psd2ui.parse import degrade, reader
from tests.parse.conftest import open_demo_psd

TOTAL_NODES = 50


def _stub(**overrides):
    attributes = {"mask": None, "clipping": False, "kind": "pixel"}
    attributes.update(overrides)
    return SimpleNamespace(**attributes)


def test_detect_names_each_advanced_feature():
    assert degrade.detect(_stub(mask=object())) == degrade.MASK
    assert degrade.detect(_stub(clipping=True)) == degrade.CLIPPING_MASK
    assert degrade.detect(_stub(kind="smartobject")) == degrade.SMART_OBJECT


def test_a_stub_cannot_stand_in_for_an_adjustment_layer():
    """The old test asserted `kind="adjustment"` and so agreed with the bug.

    psd-tools reports the subclass name instead, so the stub documented an
    assumption that never held; the real-layer case lives in
    `test_a_real_adjustment_layer_is_detected`.
    """
    assert degrade.detect(_stub(kind="adjustment")) is None


def test_detect_leaves_plain_layers_alone():
    assert degrade.detect(_stub()) is None
    assert degrade.detect(_stub(kind="type")) is None
    assert degrade.detect(_stub(kind="group")) is None


def test_rasterize_returns_an_rgba_bitmap_of_the_subtree():
    psd = open_demo_psd()
    group = next(layer for layer in psd.descendants() if layer.name == "Toggle.tg")

    bitmap = degrade.rasterize(group)

    assert bitmap.dtype == np.uint8
    assert bitmap.shape == (76, 243, 4)
    assert bitmap[..., 3].max() > 0


def test_clean_document_reports_no_degradation(demo_psd):
    collected = degrade.collect(reader.read_layers(demo_psd))

    assert collected["degraded_nodes"] == []
    assert collected["skipped_hidden"] == []


def test_hidden_layer_is_skipped_and_recorded():
    psd = open_demo_psd()
    target = next(layer for layer in psd.descendants() if layer.name == "CircleFilled.filled")
    target.visible = False

    tree = reader.read_layers(psd)

    assert len(tree.nodes) == TOTAL_NODES - 1
    assert all(node.name != "CircleFilled.filled" for node in tree.nodes.values())
    assert degrade.collect(tree)["skipped_hidden"] == ["CircleFilled.filled"]


def test_hidden_group_takes_its_subtree_with_it():
    psd = open_demo_psd()
    next(layer for layer in psd.descendants() if layer.name == "Toggle.tg").visible = False

    tree = reader.read_layers(psd)

    assert len(tree.nodes) == TOTAL_NODES - 4
    assert tree.skipped_hidden == ["Toggle.tg"]
    labels = [node.name for node in tree.nodes.values() if node.name == "ToggleLabel.label"]
    assert len(labels) == 1


def test_clipping_layer_is_degraded_with_its_reason():
    psd = open_demo_psd()
    next(layer for layer in psd.descendants() if layer.name == "Mark.img.mark").clipping = True

    tree = reader.read_layers(psd)
    node = tree.by_name("Mark.img.mark")

    assert node.kind == "pixel"
    assert node.degraded == {"reason": degrade.CLIPPING_MASK, "source_kind": "pixel"}
    assert degrade.collect(tree)["degraded_nodes"] == [
        {
            "node": node.id,
            "name": "Mark.img.mark",
            "reason": degrade.CLIPPING_MASK,
            "source_kind": "pixel",
        }
    ]


def test_masked_layer_is_degraded(monkeypatch):
    psd = open_demo_psd()
    monkeypatch.setattr(
        Layer,
        "mask",
        property(lambda self: object() if self.name == "Logo.img" else None),
    )

    tree = reader.read_layers(psd)
    node = tree.by_name("Logo.img")

    assert node.degraded is not None
    assert node.degraded["reason"] == degrade.MASK
    assert degrade.collect(tree)["degraded_nodes"][0]["name"] == "Logo.img"


def test_degraded_group_becomes_one_bitmap_node(monkeypatch):
    psd = open_demo_psd()
    monkeypatch.setattr(
        Layer,
        "mask",
        property(lambda self: object() if self.name == "Toggle.tg" else None),
    )

    tree = reader.read_layers(psd)
    node = tree.by_name("Toggle.tg")

    assert node.kind == "pixel"
    assert node.children == []
    # The subtree collapsed into the bitmap: nothing claims the group as parent
    # and ToggleBg.bg survives only inside DropdownItem.tg.
    assert all(other.parent != node.id for other in tree.nodes.values())
    assert len([other for other in tree.nodes.values() if other.name == "ToggleBg.bg"]) == 1


def _tagged_layer(tmp_path, class_name, *, filename):
    """A genuine psd-tools layer of the named subclass, written and reopened.

    ``psd-tools`` cannot construct an adjustment or fill record, but it can tag
    an existing layer, and on reopen the reader builds the registered subclass
    from that tag -- which is what a Photoshop document yields.  A stub with
    ``kind="adjustment"`` is exactly what the broken predicate assumed, so it
    could never catch this class of defect.
    """
    from PIL import Image
    from psd_tools import PSDImage
    from psd_tools.api.adjustments import TYPES
    from psd_tools.api.layers import PixelLayer
    from psd_tools.constants import Tag

    target = tmp_path / filename
    psd = PSDImage.frompil(Image.new("RGBA", (8, 8), (0, 0, 0, 0)))
    layer = PixelLayer.frompil(Image.new("RGBA", (8, 8), (255, 0, 0, 255)), psd, "tagged")
    layer.tagged_blocks.set_data(Tag.LAYER_ID, 7)
    layer.tagged_blocks.set_data(
        next(key for key, cls in TYPES.items() if cls.__name__ == class_name)
    )
    _give_fill_a_colour(layer, cls_name=class_name)
    psd.save(target)
    reopened = PSDImage.open(target)
    return reopened, next(iter(reopened.descendants()))


def _give_fill_a_colour(layer, *, cls_name: str) -> None:
    """Give a solid-colour fill its colour, which Photoshop always writes.

    A fill tagged without a colour descriptor makes psd-tools' compositor raise
    ``Could not find a color descriptor``, so a fixture that skips this models a
    file Photoshop cannot produce.
    """
    if cls_name != "SolidColorFill":
        return
    from psd_tools.constants import Tag
    from psd_tools.psd.descriptor import Descriptor, Double
    from psd_tools.terminology import Key, Klass

    descriptor = layer.tagged_blocks.get_data(Tag.SOLID_COLOR_SHEET_SETTING)
    colour = Descriptor(classID=Klass.RGBColor)
    colour[Key.Red] = Double(1.0)
    colour[Key.Green] = Double(0.0)
    colour[Key.Blue] = Double(0.0)
    descriptor[Key.Color] = colour
    layer.tagged_blocks.set_data(Tag.SOLID_COLOR_SHEET_SETTING, descriptor)


@pytest.mark.parametrize("class_name", ["Invert", "Posterize", "Threshold", "Exposure"])
def test_a_real_adjustment_layer_is_detected(tmp_path, class_name):
    """The predicate is a type test, so every registered subclass must match.

    Parameterised over more than one class on purpose: a hand-written list
    (`kind in {"invert", "curves"}`) would pass a single-subclass test.
    """
    from psd_tools.api.layers import AdjustmentLayer

    _, layer = _tagged_layer(tmp_path, class_name, filename=f"{class_name}.psd")
    assert isinstance(layer, AdjustmentLayer), "the fixture must really be one"
    assert layer.kind != "adjustment", "the fixture would not exercise the defect"
    assert degrade.detect(layer) == degrade.ADJUSTMENT_LAYER


@pytest.mark.parametrize("class_name", ["SolidColorFill", "GradientFill", "PatternFill"])
def test_a_real_fill_layer_is_detected(tmp_path, class_name):
    """``FillLayer`` is the same defect one sibling over.

    A fill layer owns no pixel channels either, so `numpy()` is None and the
    sampling stage would raise instead of reporting anything.
    """
    from psd_tools.api.layers import FillLayer

    _, layer = _tagged_layer(tmp_path, class_name, filename=f"{class_name}.psd")
    assert isinstance(layer, FillLayer)
    assert degrade.detect(layer) == degrade.FILL_LAYER


def _photoshop_shaped_layer(tmp_path, class_name, *, filename):
    """A layer shaped the way Photoshop actually writes one.

    The ``_tagged_layer`` fixture keeps the layer's own rectangle and channels,
    which hides a real mismatch: such a layer's bitmap is a composite whose
    viewport falls back to the whole document, while its record rectangle is
    empty.  Clearing the rectangle and the channels is what makes the two
    disagree, and that is the shape a real document has.
    """
    psd, layer = _tagged_layer(tmp_path, class_name, filename=filename)
    layer._record.top = layer._record.left = 0
    layer._record.bottom = layer._record.right = 0
    for channel in layer._channels:
        if hasattr(channel, "data"):
            channel.data = b""
    layer._bbox = None
    return psd, layer


def test_an_adjustment_layer_reports_the_area_its_bitmap_covers(tmp_path):
    """The node's bbox must describe the pixels, or the assets stage refuses them.

    An adjustment layer has no rectangle of its own (``FillLayer`` overrides
    ``bbox``, an adjustment layer does not), while its degraded picture is a
    composite that falls back to the whole document.  Reporting the empty
    rectangle made the export stage fail its own size check right after the
    parse stage had been fixed -- the crash moved instead of disappearing.
    """
    psd, layer = _photoshop_shaped_layer(
        tmp_path, "Invert", filename="ps-Invert.psd"
    )
    assert layer.bbox == (0, 0, 0, 0), "the fixture must have no rectangle of its own"
    tree = reader.read_layers(psd)

    node = next(iter(tree.nodes.values()))
    assert node.degraded is not None
    assert node.degraded["reason"] == degrade.ADJUSTMENT_LAYER
    assert tree.payload["nodes"][node.id]["bbox"] == [0, 0, *psd.size]
    assert degrade.rasterize(layer).shape[:2] == (psd.size[1], psd.size[0])


@pytest.mark.parametrize(
    ("class_name", "reason"),
    [("Invert", degrade.ADJUSTMENT_LAYER), ("SolidColorFill", degrade.FILL_LAYER)],
)
def test_an_unsupported_layer_is_recorded_instead_of_become_a_picture(
    tmp_path, class_name, reason
):
    """Silence is the bug: the manifest has to say what happened to the layer."""
    psd, layer = _tagged_layer(tmp_path, class_name, filename=f"{class_name}.psd")
    tree = reader.read_layers(psd)

    node = next(iter(tree.nodes.values()))
    assert node.degraded == {"reason": reason, "source_kind": layer.kind}
    assert degrade.collect(tree)["degraded_nodes"] == [
        {
            "node": node.id,
            "name": layer.name,
            "reason": reason,
            "source_kind": layer.kind,
        }
    ]


def test_the_two_reasons_differ_in_what_the_bitmap_looks_like(tmp_path):
    """The report's wording depends on this, so pin it rather than describe it.

    An adjustment layer has no backdrop for its effect, so its degraded bitmap is
    fully transparent; a fill layer is synthesised with ``shape=ones``, so its
    bitmap is a flat opaque colour.  Both are "recorded, not right" -- but a note
    that claimed "fully transparent" for both would be false for half of them,
    which is exactly the kind of sentence that goes stale unnoticed.
    """
    psd, adjustment = _photoshop_shaped_layer(
        tmp_path, "Invert", filename="adj-alpha.psd"
    )
    adjustment_bitmap = degrade.rasterize(adjustment)
    assert adjustment_bitmap[..., 3].max() == 0, "an adjustment layer has no backdrop"

    psd, fill = _photoshop_shaped_layer(
        tmp_path, "SolidColorFill", filename="fill-alpha.psd"
    )
    fill_bitmap = degrade.rasterize(fill)
    assert fill_bitmap[..., 3].min() == 255, "psd-tools synthesises a fill with shape=ones"
    assert len({tuple(pixel) for pixel in fill_bitmap[..., :3].reshape(-1, 3)}) == 1, (
        "a solid-colour fill has exactly one colour"
    )
