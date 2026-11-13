"""Layer tree traversal and base attribute extraction (design contract 2, REQ-2).

The traversal answers only "what is here": hierarchy, geometry, visibility,
opacity and blend mode.  It deliberately produces no component-type judgement
(design D-1).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator

from psd2ui.parse import degrade

SCHEMA = "psd2ui.layers/1"

#: The source document is authored at 2x; the IR reports that factor verbatim.
CANVAS_SCALE = 2

_ID_FORMAT = "n{:06d}"


@dataclass
class LayerNode:
    """One node of the parsed tree, paired with the psd-tools layer it came from."""

    id: str
    layer: Any
    name: str
    kind: str
    parent: str | None
    #: Colour mode of the owning document, as psd-tools names it.  Pixel data
    #: arrives as the layer's own planes, so reading them needs the mode: four
    #: planes are RGBA in an RGB document and CMYK in a CMYK one.  Required, and
    #: deliberately without a default: a forgotten value would be read as RGB and
    #: silently mis-interpret every non-RGB document, which is the exact failure
    #: this field exists to prevent.
    color_mode: str
    children: list[str] = field(default_factory=list)
    degraded: dict[str, str] | None = None
    _bbox: tuple[int, int, int, int] | None = None
    #: The RGBA bitmap, computed at most once per node.  Three consumers read the
    #: same node's pixels -- the colour record, the feature record and the asset
    #: export -- and each used to pay for it separately.  Measured with
    #: scripts/check_performance.py on psd/风系养成排行榜.psd: 56.1s before, 19.7s
    #: after, because a vector shape or a styled layer rasterises through the
    #: composite, which is the most expensive path in the pipeline.
    _rgba: Any = field(default=None, repr=False, compare=False)

    @property
    def bbox(self) -> tuple[int, int, int, int]:
        """The rectangle the node's pixels cover.

        A degraded node's picture is a composite, whose extent need not be the
        layer's own record rectangle -- an adjustment layer has none at all, so
        its bitmap is the whole canvas.  Every consumer must read this property
        rather than ``layer.bbox``, otherwise the two disagree and the assets
        stage refuses the node it was just given.
        """
        return self._bbox if self._bbox is not None else tuple(self.layer.bbox)

    @bbox.setter
    def bbox(self, value: tuple[int, int, int, int]) -> None:
        self._bbox = value


@dataclass
class LayerTree:
    """The parsed layer tree plus the payload that gets serialised."""

    nodes: dict[str, LayerNode]
    root: list[str]
    canvas: dict[str, Any]
    skipped_hidden: list[str]
    payload: dict[str, Any] = field(default_factory=dict)

    def rebuild_payload(self) -> dict[str, Any]:
        """Regenerate the serialisable payload from the current node set."""
        self.payload = build_payload(self)
        return self.payload

    def by_name(self, name: str) -> LayerNode:
        """Return the first node with *name* in document order."""
        for node in self.nodes.values():
            if node.name == name:
                return node
        raise KeyError(name)

    def descendants_of(self, node_id: str) -> Iterator[LayerNode]:
        """Yield every node strictly below *node_id*, in document order."""
        queue = list(self.nodes[node_id].children)
        while queue:
            current = self.nodes[queue.pop(0)]
            yield current
            queue[0:0] = current.children


def _canvas(psd: Any) -> dict[str, Any]:
    width, height = psd.size
    return {
        "width": width,
        "height": height,
        "scale": CANVAS_SCALE,
        "color_mode": psd.color_mode.name,
        "depth": psd.depth,
    }


def _node_kind(layer: Any) -> str:
    """Layer kinds outside the structural set rasterise into plain pixels."""
    return layer.kind if layer.kind in degrade.STRUCTURAL_KINDS else "pixel"


def read_layers(psd: Any) -> LayerTree:
    """Walk *psd* and build the mode-agnostic layer tree."""
    nodes: dict[str, LayerNode] = {}
    root: list[str] = []
    skipped_hidden: list[str] = []

    def walk(layers: Iterator[Any], parent: str | None) -> None:
        for layer in layers:
            if not layer.visible:
                # A hidden layer contributes nothing to the visible tree; a
                # hidden group takes its whole subtree with it.
                skipped_hidden.append(layer.name)
                continue

            node_id = _ID_FORMAT.format(len(nodes))
            reason = degrade.detect(layer)
            node = LayerNode(
                id=node_id,
                layer=layer,
                name=layer.name,
                kind="pixel" if reason else _node_kind(layer),
                parent=parent,
                degraded={"reason": reason, "source_kind": layer.kind} if reason else None,
                color_mode=psd.color_mode.name,
            )
            if reason is not None:
                # The bitmap is a composite, so its rectangle -- not the layer's
                # own, which may be empty -- is what the node must report.
                node.bbox = degrade.pixel_bbox(layer, psd.size)
            nodes[node_id] = node
            if parent is None:
                root.append(node_id)
            else:
                nodes[parent].children.append(node_id)

            if reason is None and layer.is_group():
                walk(iter(layer), node_id)

    walk(iter(psd), None)

    tree = LayerTree(
        nodes=nodes,
        root=root,
        canvas=_canvas(psd),
        skipped_hidden=skipped_hidden,
    )
    tree.rebuild_payload()
    return tree


def build_payload(tree: LayerTree) -> dict[str, Any]:
    """Serialisable form of *tree* (design contract 2)."""
    return {
        "schema": SCHEMA,
        "canvas": tree.canvas,
        "root": list(tree.root),
        "nodes": {node_id: _node_payload(node) for node_id, node in tree.nodes.items()},
    }


def _node_payload(node: LayerNode) -> dict[str, Any]:
    record: dict[str, Any] = {
        "name": node.name,
        "kind": node.kind,
        "bbox": list(node.bbox),
        "visible": node.layer.visible,
        "opacity": node.layer.opacity,
        "blend_mode": node.layer.blend_mode.name.lower(),
        "parent": node.parent,
        "children": list(node.children),
    }
    if node.degraded is not None:
        record["degraded"] = dict(node.degraded)
    return record
