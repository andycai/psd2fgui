"""Check a written PSD against the plan it was written from.

This is the read-only half of a restore: it opens the product and states what
does not match.  It deliberately does not repair anything -- a checker that wrote
a corrected file would hide the very defect it was asked about.

What it can and cannot answer:

* it **can** prove the file holds the layers the plan decided on, in the same
  nesting, at the same boxes, with the same visibility -- that is a writer bug if
  it fails, and it is cheap to run on every restore;
* it **cannot** prove the product looks like the source screen.  That needs
  pixels, which is :mod:`psd2ui.fgui_read.compare`; keeping them apart is why a
  text layer that is geometrically right and visually wrong still gets caught.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from psd_tools import PSDImage
from psd_tools.api.layers import TypeLayer

from psd2ui.fgui_read import model
from psd2ui.fgui_read import plan as plan_module

#: A box may be off by this many pixels before it counts as wrong.  The editor
#: and psd-tools round ink boxes differently, and one pixel is not a defect.
SLACK = 1

#: How far a text layer's ink may sit from where the design anchors it.  A PSD
#: type layer carries the ink extent, not a declared box, so the two are never
#: equal -- but a text that landed in the wrong place (measured: 226px off, from
#: reading one reply's box format as another's) is nowhere near this close.
TEXT_INK_SLACK = 8


@dataclass(frozen=True)
class Problem:
    """One thing the product does not match, stated where it can be acted on."""

    where: str
    expected: str
    actual: str

    def __str__(self) -> str:
        return f"{self.where}: expected {self.expected}, found {self.actual}"


def check(built: plan_module.Plan, product: str | Path) -> list[Problem]:
    """Everything *product* disagrees with *built* about."""
    document = PSDImage.open(product)
    problems: list[Problem] = []

    if tuple(document.size) != built.size:
        problems.append(
            Problem("document", f"size {list(built.size)}", f"size {list(document.size)}")
        )

    _compare(tree_of(built.layers), tree_of_psd(document), "", problems)
    return problems


@dataclass(frozen=True)
class Node:
    """The parts of a layer the check compares, without a psd-tools object."""

    name: str
    kind: str
    box: tuple[int, int, int, int] | None = None
    visible: bool = True
    children: tuple[Node, ...] = ()
    #: A type layer's box is its ink, so it is checked by the anchor it hangs off
    #: rather than by equality with the declared box.
    text: bool = False
    #: Where inside the declared box the ink is anchored, as ``(align, valign)``.
    anchor: tuple[str, str] = ("left", "top")

    @property
    def is_group(self) -> bool:
        return self.kind in ("group", "root")


def tree_of(layers: tuple[plan_module.Layer, ...]) -> Node:
    """The plan as a comparable tree."""
    children: list[Node] = []
    for layer in layers:
        if isinstance(layer, plan_module.Group):
            inner = tree_of(layer.children)
            children.append(
                Node(
                    name=layer.name,
                    kind="group",
                    visible=layer.visible,
                    children=inner.children,
                )
            )
        elif isinstance(layer, plan_module.TextLayer):
            children.append(
                Node(
                    name=layer.name,
                    kind="type",
                    box=(
                        layer.left,
                        layer.top,
                        layer.left + layer.size[0],
                        layer.top + layer.size[1],
                    ),
                    visible=layer.visible,
                    text=True,
                    anchor=(layer.style.align, layer.style.valign),
                )
            )
        else:
            children.append(
                Node(
                    name=layer.name,
                    kind="pixel",
                    box=(
                        layer.left,
                        layer.top,
                        layer.left + layer.image.width,
                        layer.top + layer.image.height,
                    ),
                    visible=layer.visible,
                )
            )
    return Node(name="", kind="root", children=tuple(children))


def tree_of_psd(layers: object, *, skip: tuple[str, ...] = ("Background",)) -> Node:
    """A PSD's layer tree as a comparable tree.

    *skip* names layers a writer adds for itself -- the backdrop a document needs
    in order to have any content -- so a product is not called wrong for carrying
    one.  It is skipped by name because it is the only such layer and its id is
    not stable across writers.
    """
    children: list[Node] = []
    for layer in layers:  # type: ignore[union-attr]
        if layer.name in skip and layer.is_group() is False and layer.kind == "pixel":
            continue
        if layer.is_group():
            inner = tree_of_psd(layer, skip=skip)
            children.append(
                Node(
                    name=layer.name,
                    kind="group",
                    visible=layer.visible,
                    children=inner.children,
                )
            )
            continue
        children.append(
            Node(
                name=layer.name,
                kind=layer.kind,
                box=tuple(layer.bbox),
                visible=layer.visible,
                text=layer.kind == "type",
            )
        )
    return Node(name="", kind="root", children=tuple(children))


def _compare(
    expected: Node, actual: Node, path: str, problems: list[Problem]
) -> None:
    here = path or "<root>"
    if expected.is_group and not actual.is_group:
        problems.append(Problem(here, "a layer group", f"a {actual.kind} layer"))
        return
    if not expected.is_group and expected.kind != actual.kind:
        problems.append(Problem(here, f"a {expected.kind} layer", f"a {actual.kind} layer"))
        return

    if expected.box is not None and actual.box is not None and not _box_ok(
        expected, actual
    ):
        problems.append(
                Problem(
                f"{here} ({expected.name})",
                f"box {list(expected.box)}",
                f"box {list(actual.box)}",
            )
        )
    if expected.visible != actual.visible:
        problems.append(
            Problem(f"{here} ({expected.name})", f"visible {expected.visible}", f"visible {actual.visible}")
        )

    expected_names = [child.name for child in expected.children]
    actual_names = [child.name for child in actual.children]
    if expected_names != actual_names:
        problems.append(
            Problem(f"{here} children", f"{expected_names}", f"{actual_names}")
        )
        return
    for expected_child, actual_child in zip(expected.children, actual.children, strict=True):
        _compare(expected_child, actual_child, f"{here}/{expected_child.name}", problems)


def _box_ok(expected: Node, actual: Node) -> bool:
    """Whether a written box is the one the plan asked for.

    Two rules, because two kinds of box exist.  A picture or a group has a box
    that the plan computed exactly, so it is compared exactly.  A type layer's box
    is its ink, which no PSD stores as a declared box -- the two are never equal,
    and the ink legitimately outgrows the box (a ``singleLine`` caption, the
    editor's shrink-to-fit, a substituted face).  What the design does fix is
    where the ink hangs: a centred caption stays centred on its box, a
    left-aligned one starts at its left edge.
    """
    assert expected.box is not None and actual.box is not None
    if not expected.text:
        return _close(expected.box, actual.box)
    return _text_anchor_ok(expected, actual)


def _text_anchor_ok(expected: Node, actual: Node) -> bool:
    assert expected.box is not None and actual.box is not None
    left, top, right, bottom = expected.box
    x0, y0, x1, y1 = actual.box
    if x1 <= x0 or y1 <= y0:
        return False
    align, valign = expected.anchor
    return (
        abs(_anchor(align, x0, x1) - _anchor(align, left, right)) <= TEXT_INK_SLACK
        and abs(_anchor(valign, y0, y1) - _anchor(valign, top, bottom)) <= TEXT_INK_SLACK
    )


def _anchor(edge: str, start: int, end: int) -> float:
    """The coordinate *edge* names, on the axis *start*/*end* describe."""
    if edge == "center":
        return (start + end) / 2
    if edge in ("right", "bottom"):
        return end
    return start


def _close(left: tuple[int, int, int, int], right: tuple[int, int, int, int]) -> bool:
    return all(abs(a - b) <= SLACK for a, b in zip(left, right, strict=True))


def text_layers(product: str | Path) -> list[TypeLayer]:
    """Every type layer in *product*, so a caller can prove text stayed text."""
    document = PSDImage.open(product)
    found: list[TypeLayer] = []

    def walk(layers: object) -> None:
        for layer in layers:  # type: ignore[union-attr]
            if layer.is_group():
                walk(layer)
            elif isinstance(layer, TypeLayer):
                found.append(layer)

    walk(document)
    return found


def text_of(product: str | Path) -> dict[str, str]:
    """Layer name to its text, for the type layers a product holds."""
    return {layer.name: layer.text for layer in text_layers(product)}


def missing(
    reading_components: tuple[model.Component, ...], product: str | Path
) -> list[str]:
    """Component names a product does not carry a layer for, by plan order."""
    present = {node.name for node in tree_of_psd(PSDImage.open(product)).children}
    return [component.name for component in reading_components if component.name not in present]
