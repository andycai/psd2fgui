"""Advanced PSD features that the IR can only express as a bitmap (design D-4).

Some layers carry semantics the mode-agnostic IR deliberately does not model:
masks, clipping masks, smart objects, adjustment layers and fill layers.  Rather than
guessing at their structure, the traversal collapses the affected layer into a
single rasterised pixel node and records why, so the degradation shows up in
manifest.json instead of being silent.

This module owns the vocabulary, the rasterisation, and the report the manifest
aggregates; psd2ui.parse.reader asks it per layer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
from psd_tools.api.layers import AdjustmentLayer, FillLayer

if TYPE_CHECKING:  # pragma: no cover - import cycle guard
    from psd2ui.parse.reader import LayerTree

MASK = "mask"
CLIPPING_MASK = "clipping_mask"
SMART_OBJECT = "smart_object"
ADJUSTMENT_LAYER = "adjustment_layer"
FILL_LAYER = "fill_layer"

#: Layer kinds the IR can describe structurally; anything else is rasterised.
STRUCTURAL_KINDS = frozenset({"pixel", "type", "group"})


def detect(layer: Any) -> str | None:
    """Return why *layer* must be degraded to a bitmap, or None if it need not."""
    if layer.mask is not None:
        return MASK
    if getattr(layer, "clipping", False):
        return CLIPPING_MASK
    kind = layer.kind
    if kind == "smartobject":
        return SMART_OBJECT
    # Both branches below used to be one: `kind == "adjustment"`.  psd-tools
    # names a layer's kind after its subclass ("invert", "curves",
    # "solidcolorfill", ...), so that literal never matched and the branch was
    # dead from the day it was written.  Such a layer then fell through to the
    # pixel path and was read with `numpy()`, which for a layer that owns no
    # pixel channels returns None -- `None * 255` raises TypeError in the
    # sampling stage.  (Both cases were measured: a tagged fixture that still
    # carries its source pixels returns those stale pixels; stripping the
    # channels, which is what Photoshop writes, returns None.)
    # Capability, not a kind string, decides: these classes own no pixels of
    # their own.  Two reasons are reported rather than one so a reader can tell
    # which layer needs baking (an effect) from which needs flattening (a fill);
    # nothing consumes the difference yet, so that is the whole claim.
    #
    # The degraded bitmap is NOT a faithful picture of these layers, and the two
    # fail differently -- both measured:
    #   * an adjustment layer composites to a fully transparent canvas, because
    #     there is no backdrop for its effect to act on (alpha.max() == 0);
    #   * a fill layer composites to a flat, fully opaque canvas of its fill
    #     colour, because psd-tools synthesises the fill with shape=ones.
    # The degradation buys "does not crash and is recorded", not "looks right";
    # the report is the signal, and the real fix is to merge or bake the layer.
    if isinstance(layer, AdjustmentLayer):
        return ADJUSTMENT_LAYER
    if isinstance(layer, FillLayer):
        return FILL_LAYER
    return None


def pixel_bbox(layer: Any, canvas: tuple[int, int]) -> tuple[int, int, int, int]:
    """The rectangle the layer's rasterised bitmap actually covers.

    A degraded layer's bitmap comes from ``composite()``, whose viewport falls
    back to the whole document when the layer has no rectangle of its own -- and
    an adjustment layer has none, because it owns no pixels.  Reporting the raw
    ``layer.bbox`` there would describe a 0x0 area for a full-canvas picture, and
    the assets stage refuses exactly that mismatch.  Callers therefore ask this
    for the geometry of a degraded node.
    """
    left, top, right, bottom = layer.bbox
    if right > left and bottom > top:
        return (left, top, right, bottom)
    width, height = canvas
    return (0, 0, width, height)


def rasterize(layer: Any) -> np.ndarray:
    """Rasterise *layer* and its subtree through the composite interface.

    The composite extension is what makes this work for groups and for layers
    whose appearance only exists as an effect; it is therefore a hard
    dependency of the parser, not an optional extra.
    """
    # convert() rather than asarray(): a grayscale document composites to RGB
    # and every consumer of this bitmap expects an alpha channel.
    return np.asarray(layer.composite().convert("RGBA"), dtype=np.uint8)


def collect(
    tree: LayerTree,
) -> dict[str, list[dict[str, str]] | list[str]]:
    """The degraded-node and skipped-hidden reports, in document order.

    The two entries have different shapes on purpose: a degraded node carries why
    it was rasterised, a skipped hidden node is only its id.  The annotation says
    so instead of pretending one list type covers both.
    """
    return {
        "degraded_nodes": [
            {
                "node": node.id,
                "name": node.name,
                "reason": node.degraded["reason"],
                "source_kind": node.degraded["source_kind"],
            }
            for node in tree.nodes.values()
            if node.degraded is not None
        ],
        "skipped_hidden": list(tree.skipped_hidden),
    }
