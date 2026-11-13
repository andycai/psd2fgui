"""Representative colours and geometric features (design contract 5, REQ-5).

Layer pixels from psd-tools are float32 in 0..1, so they are scaled to 0..255
before anything is measured; skipping that step makes every layer look
transparent and empties the colour table.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from psd2ui.ir.serialize import FLOAT_DIGITS
from psd2ui.parse import degrade, effects
from psd2ui.parse.reader import LayerNode, LayerTree

COLORS_SCHEMA = "psd2ui.colors/1"
FEATURES_SCHEMA = "psd2ui.features/1"

#: A pixel counts as opaque once its alpha exceeds 0.8 of full scale.
OPAQUE_ALPHA = 204

#: Planes in the RGBA bitmaps this module hands out.
RGBA_PLANES = 4

#: Colour modes whose plane layout this module knows how to expand to RGBA.
RGB_MODE = "RGB"
GRAYSCALE_MODE = "GRAYSCALE"

#: Two colours are treated as the same border/interior shade within this delta.
COLOR_TOLERANCE = 8


def _transparent(node: LayerNode) -> np.ndarray:
    """An all-zero RGBA bitmap covering the node's box."""
    left, top, right, bottom = node.bbox
    return np.zeros(
        (max(bottom - top, 0), max(right - left, 0), RGBA_PLANES), dtype=np.uint8
    )


def _grey_to_rgba(grey: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    return np.dstack([grey, grey, grey, alpha])


def _expand_to_rgba(scaled: np.ndarray, node: LayerNode) -> np.ndarray:
    """Widen a layer's own planes to RGBA, using its document's colour mode.

    The mode, not the plane count, decides what the planes mean: a CMYK layer
    without a transparency channel is four planes, which is indistinguishable by
    shape from RGBA.  Reading it as RGBA would take K for alpha and silently
    shift every colour, so an unmodelled mode is refused instead.
    """
    planes = scaled.shape[2]
    color_mode = node.color_mode
    exists = np.full(scaled.shape[:2] + (1,), 255, dtype=np.uint8)
    if color_mode == GRAYSCALE_MODE:
        if planes == 1:
            return _grey_to_rgba(scaled[..., 0], exists[..., 0])
        if planes == 2:
            return _grey_to_rgba(scaled[..., 0], scaled[..., 1])
    elif color_mode == RGB_MODE:
        if planes == 3:
            # No transparency channel means the layer is opaque by definition;
            # that is why psd-tools leaves the plane out rather than zeroing it.
            return np.concatenate([scaled, exists], axis=2)
        if planes == RGBA_PLANES:
            return scaled
    # Name the node and the document, not just the numbers: the mode is a
    # property of the document, so a bare "4 planes" message leaves a reader
    # hunting through every layer of a 300-layer file for the culprit.
    raise ValueError(
        f"node {node.id} ({node.name!r}) has {planes} pixel planes, which cannot be "
        f"read as RGBA: the document's colour mode is {color_mode} and this module "
        f"models only {RGB_MODE} and {GRAYSCALE_MODE}"
    )


def layer_rgba(node: LayerNode) -> np.ndarray:
    """Return the node's pixels as uint8 RGBA, whatever psd-tools handed back.

    A degraded node has no pixels of its own -- that is exactly why it was
    degraded -- so its bitmap comes from the composite interface instead.

    For every other node this is the one boundary where foreign pixel data
    enters, so the RGBA contract is enforced here rather than assumed by each
    caller.  ``numpy()`` returns the layer's own plane set, not a fixed four:
    ``numpy_io.get_layer_data`` appends the transparency plane only when the
    layer has one, and returns None when no channel stores data.  Both shapes are
    what real documents produce -- a Photoshop Background layer has no
    transparency channel because it is opaque, and an empty layer stores no
    channel data at all -- and both used to abort the whole parse.
    """
    cached = getattr(node, "_rgba", None)
    if cached is not None:
        return cached
    result = _rasterise(node)
    node._rgba = result
    return result


def _rasterise(node: LayerNode) -> np.ndarray:
    """The node's bitmap, computed once (see :func:`layer_rgba`)."""
    if node.degraded is not None:
        return degrade.rasterize(node.layer)
    planes = node.layer.numpy()
    if planes is None or effects.painted(node.layer):
        # Two cases need the composite rather than the layer's own planes:
        #
        # * a layer with **no raster of its own** -- a vector shape stores its
        #   geometry, not pixels, so ``numpy()`` returns None.  Measured on
        #   psd/风系养成排行榜.psd: 32 of 38 shapes exported as fully transparent
        #   images, which is why the product showed nothing where the design has a
        #   plate or a bar.
        # * a layer carrying a style psd-tools **does** paint -- a Stroke or a
        #   GradientOverlay lives in the composite, not in the layer's own planes.
        #   Measured: the stroke widens the opaque area from 7690 to 17497 px.
        #
        # The composite is anchored at the layer's own box (measured: 141 layers,
        # no mismatch), so it stands in for the planes directly.
        composed = _composite_rgba(node)
        if composed is not None and composed[..., 3].max() > 0:
            return composed
        if planes is None:
            # Nothing to draw after all, so nothing is drawn.  Its box is still
            # reported, which is what the assets stage checks the bitmap against.
            return _transparent(node)
    scaled = np.clip(np.rint(planes * 255.0), 0, 255).astype(np.uint8)
    return _expand_to_rgba(scaled, node)


def _composite_rgba(node: LayerNode) -> np.ndarray | None:
    """The layer rendered with its painted styles, or None when it cannot be used.

    The result must be the layer's own box: every consumer checks the bitmap
    against that box, and a picture that does not line up is worse than a missing
    style.  Measured on the real corpus (141 shape and pixel layers), the composite
    is always exactly the box -- so the guard is a fallback, not the normal path.
    """
    try:
        image = node.layer.composite(force=True)
    except Exception:  # noqa: BLE001 - psd-tools raises several unrelated types
        return None
    if image is None:
        return None
    rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    left, top, right, bottom = node.bbox
    if rgba.shape[:2] == (max(bottom - top, 0), max(right - left, 0)):
        return rgba
    return None


def _opaque_mask(rgba: np.ndarray) -> np.ndarray:
    return rgba[..., 3] > OPAQUE_ALPHA


def _hex_color(channels: Any) -> str:
    return "#" + "".join(f"{int(channel):02X}" for channel in channels)


def extract_colors(tree: LayerTree) -> dict[str, dict[str, Any]]:
    """Median colour of each pixel layer's opaque pixels, keyed by node id."""
    records: dict[str, dict[str, Any]] = {}
    for node in tree.nodes.values():
        if node.kind != "pixel":
            continue
        rgba = layer_rgba(node)
        mask = _opaque_mask(rgba)
        sample = int(mask.sum())
        if sample == 0:
            continue
        records[node.id] = {
            "color": _hex_color(np.rint(np.median(rgba[..., :3][mask], axis=0))),
            "alpha": int(np.median(rgba[..., 3][mask])),
            "pixels": sample,
        }
    return records


def _corner_radius(mask: np.ndarray) -> int:
    """Estimate the top-left corner radius in pixels.

    Walks down from the top while the first opaque pixel of the row is still
    inset from the left edge; the number of such rows is the radius.
    """
    radius = 0
    for row in range(min(mask.shape)):
        columns = np.flatnonzero(mask[row])
        if columns.size == 0 or columns[0] == 0:
            break
        radius = row + 1
    return radius


def _uniform(value: float) -> float:
    """Round to the precision the writer uses, so memory matches the artifact."""
    return round(float(value), FLOAT_DIGITS)


def _constancy(mask: np.ndarray, axis: int) -> float | None:
    """Fraction of lines that are either fully opaque or fully empty.

    A box with no lines has no fraction to report; ``None`` says that, where a
    0.0 or 1.0 would each claim something about lines that do not exist.
    """
    uniform = np.all(mask, axis=axis) | ~np.any(mask, axis=axis)
    if uniform.size == 0:
        return None
    return _uniform(uniform.mean())


def _interior_color(rgba: np.ndarray, mask: np.ndarray) -> np.ndarray | None:
    rows = np.flatnonzero(mask.any(axis=1))
    columns = np.flatnonzero(mask.any(axis=0))
    if rows.size == 0 or columns.size == 0:
        return None
    row_margin = max(1, int((rows[-1] - rows[0] + 1) * 0.25))
    column_margin = max(1, int((columns[-1] - columns[0] + 1) * 0.25))
    inner = np.zeros_like(mask)
    inner[
        rows[0] + row_margin : rows[-1] - row_margin + 1,
        columns[0] + column_margin : columns[-1] - column_margin + 1,
    ] = True
    inner &= mask
    if not inner.any():
        return None
    return np.rint(np.median(rgba[..., :3][inner], axis=0))


def _edge_width(line: np.ndarray, opaque: np.ndarray, interior: np.ndarray, limit: int) -> int:
    """Thickness of the shade at the start of *line* before it reaches the interior."""
    width = 0
    for index in range(min(limit, line.shape[0])):
        if not opaque[index]:
            break
        if np.all(
            np.abs(line[index][:3].astype(int) - interior.astype(int)) <= COLOR_TOLERANCE
        ):
            break
        width += 1
    return width


def _border_widths(rgba: np.ndarray, mask: np.ndarray) -> dict[str, int]:
    zero = {"left": 0, "top": 0, "right": 0, "bottom": 0}
    interior = _interior_color(rgba, mask)
    if interior is None:
        return zero
    rows = np.flatnonzero(mask.any(axis=1))
    columns = np.flatnonzero(mask.any(axis=0))
    if rows.size == 0 or columns.size == 0:
        return zero
    top, bottom = int(rows[0]), int(rows[-1])
    left, right = int(columns[0]), int(columns[-1])
    column = (left + right) // 2
    row = (top + bottom) // 2
    horizontal = slice(left, right + 1)
    vertical = slice(top, bottom + 1)
    column_limit = (right - left + 1) // 2
    row_limit = (bottom - top + 1) // 2
    return {
        "left": _edge_width(
            rgba[row, horizontal], mask[row, horizontal], interior, column_limit
        ),
        "right": _edge_width(
            rgba[row, horizontal][::-1], mask[row, horizontal][::-1], interior, column_limit
        ),
        "top": _edge_width(
            rgba[vertical, column], mask[vertical, column], interior, row_limit
        ),
        "bottom": _edge_width(
            rgba[vertical, column][::-1], mask[vertical, column][::-1], interior, row_limit
        ),
    }


def _pixel_features(rgba: np.ndarray, mask: np.ndarray) -> dict[str, Any]:
    height, width = mask.shape
    opaque = int(mask.sum())
    area = height * width
    return {
        # A zero-area box has no pixels, so coverage is undefined rather than
        # zero -- the same answer ``_aspect_ratio`` and ``_constancy`` give for
        # that shape.  A non-zero box that draws nothing is a different case and
        # does answer 0.0, because there the fraction is genuinely measured.
        "fill_ratio": _uniform(opaque / area) if area else None,
        "corner_radius": _corner_radius(mask),
        "border_widths": _border_widths(rgba, mask),
        "row_constancy": _constancy(mask, 1),
        "column_constancy": _constancy(mask, 0),
    }


def _aspect_ratio(bbox: Any) -> float | None:
    left, top, right, bottom = bbox
    height = bottom - top
    return None if height == 0 else _uniform((right - left) / height)


def extract_features(tree: LayerTree) -> dict[str, dict[str, Any]]:
    """Geometric features for every node, keyed by node id.

    Pixel-derived fields are None for nodes that carry no pixels of their own
    (text and group nodes); the tree-derived child counts are always present.
    """
    records: dict[str, dict[str, Any]] = {}
    for node in tree.nodes.values():
        record: dict[str, Any] = {
            "aspect_ratio": _aspect_ratio(node.bbox),
            "fill_ratio": None,
            "corner_radius": None,
            "border_widths": None,
            "row_constancy": None,
            "column_constancy": None,
            "child_text_count": 0,
            "child_image_count": 0,
        }
        if node.kind == "pixel":
            rgba = layer_rgba(node)
            record.update(_pixel_features(rgba, _opaque_mask(rgba)))
        for descendant in tree.descendants_of(node.id):
            if descendant.kind == "type":
                record["child_text_count"] += 1
            elif descendant.kind == "pixel":
                record["child_image_count"] += 1
        records[node.id] = record
    return records


def build_colors_payload(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Wrap colour records into the on-disk colors artifact."""
    return {"schema": COLORS_SCHEMA, "layers": records}


def build_features_payload(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Wrap feature records into the on-disk features artifact."""
    return {"schema": FEATURES_SCHEMA, "layers": records}
