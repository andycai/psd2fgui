"""Screen-root derivation: turn the parsed forest into one rooted tree.

The parse stage describes sixteen sibling layers, so the component tree would
otherwise be a forest and each generator would pick its own "screen".  This
module derives the single root that covers the whole canvas; the parsed
top-level nodes become its direct children (design D-5, contract 7).
"""

from __future__ import annotations

from psd2ui.classify.base import Evidence, Ir, IrNode, Verdict

SCREEN_ID_BASE = "screen"
SCREEN_KIND = "canvas"
SCREEN_RULE = "screen-root"


def screen_id(ir: Ir) -> str:
    """The first screen/screen_2/... id the IR does not already use.

    A parsed node may legitimately be called "screen"; deriving an id that
    collides with one would make the tree ambiguous.
    """
    node_id = SCREEN_ID_BASE
    suffix = 2
    while node_id in ir.nodes:
        node_id = f"{SCREEN_ID_BASE}_{suffix}"
        suffix += 1
    return node_id


def derive_screen_node(ir: Ir, node_id: str) -> IrNode:
    """The container covering the whole canvas, parented to the parsed roots.

    It copies ir.root and touches no parsed node, so every original layer keeps
    its absolute bbox and parent (FRD AC-9).
    """
    return IrNode(
        id=node_id,
        kind=SCREEN_KIND,
        bbox=(0, 0, int(ir.canvas["width"]), int(ir.canvas["height"])),
        visible=True,
        opacity=255,
        children=tuple(ir.root),
    )


def screen_verdict(node_id: str) -> Verdict:
    """The fixed verdict for the derived root.

    The root is a derived container, not a classification result, so its
    evidence cites the canvas kind and it never reaches the unknown list
    (design contract 7).
    """
    return Verdict(
        node=node_id,
        type="container",
        confidence=1.0,
        evidence=(Evidence("kind", SCREEN_KIND, 1.0),),
        rule=SCREEN_RULE,
    )
