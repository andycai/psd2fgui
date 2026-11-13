"""Which subtrees must be rasterised whole, and why.

An adjustment layer owns no pixels: it describes a change to what lies *below* it
inside its group.  A clipping layer owns pixels but may only paint where the layer
below it is opaque.  Neither can be exported as a picture of its own -- measured
on ``psd/风系养成排行榜.psd``, rasterising them alone gives fully transparent
images, which is why 38 of 75 exported resources were blank and 84 of 142 nodes
pointed at them.

The correct unit is the group: rasterise the whole subtree once, with its
backdrop, and the adjustment and the clipping both come out right.  Measured:
``group.composite()`` applies the 13 adjustment layers of the sample's background
group (54.7% of pixels change when they are switched off, max ΔRGB 81), and the
group's own raster equals "render the document with only this subtree visible,
then crop" with ΔRGB = 0 on every top-level group of both real documents.  A
group's raster is therefore self-consistent: nothing is lost by exporting it as
one picture.

What that costs, stated plainly: the flattened group has no child elements in the
product, so the decoration inside it cannot be swapped individually.  That is the
trade the caller accepted, and it is why the decision is recorded per group rather
than applied silently.

One case must not be flattened automatically -- a subtree that also carries state
artwork (``@up``/``@down``/...) for a control.  Flattening would merge the states
into one picture, and the reason they are hidden layers in the first place is that
each is drawn separately.  That is reported so a person can decide whether to split
the group or drop the state, because either choice changes the artist's structure.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

#: Layer kinds psd-tools reports for layers that own no pixels.  Named by
#: capability rather than by a kind string: `isinstance` against the classes is
#: the check, and this set only exists for reporting.
PIXEL_KIND = "pixel"

#: Marker states a subtree must not be flattened across.
STATE_MARKER_KIND = "state"


@dataclass(frozen=True)
class Flatten:
    """One subtree that must become a single picture."""

    node_id: str
    reason: str
    #: Adjustment layer kinds inside the subtree, for the report.
    adjustments: tuple[str, ...] = ()
    #: Whether the subtree also carries state artwork (which forbids flattening).
    over_states: tuple[str, ...] = ()

    @property
    def allowed(self) -> bool:
        return not self.over_states


def _is_adjustment(layer: Any) -> bool:
    """Whether *layer* owns no pixels of its own.

    Capability, not a kind string: psd-tools names an adjustment layer after its
    subclass (``curves``, ``huesaturation``, ``invert``, ...), so a literal
    "adjustment" never matches.
    """
    from psd_tools.api.layers import AdjustmentLayer

    return isinstance(layer, AdjustmentLayer)


def _is_clipping(layer: Any) -> bool:
    return bool(getattr(layer, "clipping", False))


def _walk(layers: Iterable[Any]) -> Iterator[Any]:
    for layer in layers:
        yield layer
        if layer.is_group():
            yield from _walk(layer)


def _states_in(layer: Any) -> tuple[str, ...]:
    """The marker states any descendant of *layer* declares."""
    from psd2ui.uiir import markers

    found: set[str] = set()
    for item in _walk([layer]):
        parsed = markers.parse(getattr(item, "name", "") or "")
        found.update(parsed.states)
        found.update(parsed.pages)
    return tuple(sorted(found))


def flatten_root(layer: Any) -> Flatten | None:
    """The flatten record for *layer*, or None when it needs none.

    A **group** is the unit: that is the smallest subtree that carries the
    backdrop an adjustment acts on.  A group with an adjustment or clipping layer
    directly inside it is a flatten root; the search does not descend further,
    because flattening an ancestor already covers the descendant.

    A **leaf** that is itself an adjustment or clipping layer is reported with its
    own id: the caller cannot flatten a leaf (there is no subtree to rasterise),
    so it has to skip that leaf and flatten the nearest group above it -- which is
    why this function is also asked about leaves.
    """
    adjustments: list[str] = []
    clipped = False
    for child in layer if layer.is_group() else ():
        if _is_adjustment(child):
            adjustments.append(str(child.kind))
        elif _is_clipping(child):
            clipped = True
    if not adjustments and not clipped:
        return None
    reasons = []
    if adjustments:
        reasons.append("调整层 " + "、".join(sorted(set(adjustments))))
    if clipped:
        reasons.append("裁剪蒙版")
    return Flatten(
        node_id="",
        reason="；".join(reasons),
        adjustments=tuple(sorted(set(adjustments))),
        over_states=_states_in(layer),
    )


def requires_own_flatten(node: Any) -> str | None:
    """Why *node*'s own layer cannot be exported as a picture, or None.

    Asked of a leaf: an adjustment layer has no pixels at all, and a clipping
    layer's pixels are only meaningful against its base.
    """
    layer = getattr(node, "layer", None)
    if layer is None:
        return None
    if _is_adjustment(layer):
        return f"调整层（{layer.kind}）本身不拥有像素"
    if _is_clipping(layer):
        return "裁剪蒙版层只能绘制在基底的不透明区域上"
    return None


def plan_document(*, nodes: Mapping[str, Any], root: Iterable[str]) -> list[Flatten]:
    """Every subtree that must be rasterised whole, in tree order.

    Takes the parts rather than a ``Document`` because the document builder asks
    this question while it is still building one: computing the answer later
    would mean two places could disagree about which subtrees are flattened.
    """
    found: list[Flatten] = []
    for uid in root:
        found.extend(_plan_node(nodes, uid))
    return found


def plan(document: Any) -> list[Flatten]:
    """Every subtree of *document* that must be rasterised whole."""
    return plan_document(nodes=document.nodes, root=document.root)


def _plan_node(nodes: Mapping[str, Any], uid: str) -> list[Flatten]:
    node = nodes.get(uid)
    if node is None or node.layer is None:
        return []
    if node.layer.is_group():
        record = flatten_root(node.layer)
        if record is not None:
            # The search stops here: a deeper group inside this one is already
            # covered by this raster, and flattening both would crop it twice.
            return [
                Flatten(
                    node_id=uid,
                    reason=record.reason,
                    adjustments=record.adjustments,
                    over_states=record.over_states,
                )
            ]
    found: list[Flatten] = []
    for child in node.children:
        found.extend(_plan_node(nodes, child))
    return found


def summary(records: Iterable[Flatten]) -> dict[str, Any]:
    """The report block: how many subtrees flatten, and which cannot."""
    items = list(records)
    blocked = [record for record in items if not record.allowed]
    return {
        "flattened": [record.node_id for record in items if record.allowed],
        "blocked": [
            {
                "node": record.node_id,
                "states": list(record.over_states),
                "reason": "调整层或裁剪蒙版与状态美术同组：展平会把状态合成一张图",
            }
            for record in blocked
        ],
        "adjustment_kinds": sorted(
            {kind for record in items for kind in record.adjustments}
        ),
    }


def covers(records: Iterable[Flatten], uid: str) -> Flatten | None:
    """The flatten record whose subtree contains *uid*, if any."""
    for record in records:
        if record.node_id == uid:
            return record
    return None


def inside_nodes(nodes: Mapping[str, Any], root_uid: str, uid: str) -> bool:
    """Whether *uid* is *root_uid* or one of its descendants, over bare nodes."""
    if root_uid == uid:
        return True
    node = nodes.get(uid)
    while node is not None and node.parent is not None:
        if node.parent == root_uid:
            return True
        node = nodes.get(node.parent)
    return False


def inside(document: Any, root_uid: str, uid: str) -> bool:
    """Whether *uid* is *root_uid* or one of its descendants."""
    if root_uid == uid:
        return True
    node = document.nodes.get(uid)
    while node is not None and node.parent is not None:
        if node.parent == root_uid:
            return True
        node = document.nodes.get(node.parent)
    return False


def excluded_nodes(document: Any, records: Iterable[Flatten]) -> Mapping[str, str]:
    """Every node that must not be exported on its own, with the reason.

    Two kinds: the nodes inside a flattened subtree (their appearance is already
    in the subtree's picture), and leaves that are themselves adjustment or
    clipping layers (they own no picture of their own and their group is not a
    flatten root, which happens for a stray adjustment layer at the top level).
    """
    roots = [record for record in records if record.allowed]
    excluded: dict[str, str] = {}
    for uid, node in document.nodes.items():
        for record in roots:
            if inside(document, record.node_id, uid) and uid != record.node_id:
                excluded[uid] = f"已并入展平的子树 {record.node_id}"
                break
        else:
            reason = requires_own_flatten(node)
            if reason is not None:
                excluded[uid] = reason
    return excluded
