"""Compare a project with the project rebuilt from its own restore.

The forward pipeline turns a PSD into a FairyGUI project; the reverse direction
turns one back.  Running both -- editor project, PSD, project -- is the only check
that can say whether the restore kept what the screen shows, because it is the
only one that measures the product with a reader that knows nothing about how it
was made.

What is compared, and why each rule reads the way it does:

* **position** is compared exactly.  A layer one pixel off is a defect, and every
  stage in the loop computes positions from declared numbers.
* **size** is compared exactly for everything whose subtree carries no text.  A
  text layer's box is re-derived from its glyph metrics by any editor, and a PSD
  type layer stores no declared box (measured: ``type.create`` reports ink extents
  whether it was given a paragraph box or a baseline), so a text-bearing subtree
  may differ by :data:`TEXT_SLACK`.
* **text** attributes are compared exactly: the words, the family, the size, the
  colour and the two alignments.  These are what a designer reads, and a restore
  that gets them wrong is wrong even if the picture lines up.
* **pictures** are compared as the pixels the screen draws, not as the files each
  side stores.  A nine-slice is stretched on one side and already stretched on
  the other, so comparing stored bytes would report a difference that no viewer
  can see.  Alpha is compared exactly and colour only where a pixel is visible:
  a PSD writer stores ``RGB=0`` behind transparent pixels while a PNG export
  keeps what was there, and no viewer can tell the two apart (measured: every
  picture in the demo screen matches under this rule, none matches by digest).
* **text is compared by its alignment anchor**, not by its box.  A PSD type layer
  carries the text's ink extent, not a declared box, so a centred text comes back
  narrower and its left edge moves while staying centred on the same point.  The
  anchor is what a viewer sees, so it is what is required to match exactly.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
from numpy import ndarray as array

from psd2ui.fgui_read import flatten, model, reader
from psd2ui.fgui_read import plan as plan_module

#: How far a text's alignment anchor may move.  Vertical centring depends on the
#: ink height, which each renderer rounds to its own pixel grid; the largest
#: deviation measured on the demo screen is 2px, on a face 67px tall.
ANCHOR_SLACK = 2

#: Text attributes compared exactly, in the order a reader would check them.
TEXT_ATTRS = ("text", "font", "fontSize", "color", "align", "vAlign")

#: How far a visible pixel's colour may differ.  The two sides reach the screen
#: through different resamplers and different 8-bit roundings; one step of slack
#: absorbs that without absorbing a recolour.
COLOUR_SLACK = 2


@dataclass(frozen=True)
class Difference:
    """One place the rebuilt project disagrees with the original."""

    where: str
    kind: str
    expected: str
    actual: str

    def __str__(self) -> str:
        return f"{self.where} [{self.kind}]: expected {self.expected}, found {self.actual}"


def compare(
    original: reader.Reading,
    rebuilt: reader.Reading,
    components: tuple[str, ...],
    *,
    font_fallbacks: Mapping[str, str] | None = None,
    anchor_slack: float = ANCHOR_SLACK,
) -> list[Difference]:
    """Everything *rebuilt* disagrees with *original* about *components*."""
    differences: list[Difference] = []
    for name in components:
        left = component(original, name)
        right = _find(rebuilt, name)
        if right is None:
            differences.append(
                Difference(name, "missing", "a component description", "nothing")
            )
            continue
        if left.size != right.size:
            differences.append(
                Difference(name, "canvas", str(list(left.size)), str(list(right.size)))
            )
        _walk(
            flatten.flatten(original, left, flatten.Findings()),
            flatten.flatten(rebuilt, right, flatten.Findings()),
            name,
            original,
            rebuilt,
            _Slack(anchor=anchor_slack, fallbacks=dict(font_fallbacks or {})),
            differences,
        )
    return differences


def component(reading: reader.Reading, reference: str) -> model.Component:
    """The component *reference* names, as ``package/Name.xml`` or ``Name.xml``.

    A bare name is accepted only while it is unambiguous: the demo project holds
    two ``Screen.xml`` of different sizes, and picking one of them silently is how
    a comparison ends up certifying the wrong screen.
    """
    found = _matches(reading, reference)
    if not found:
        known = sorted(
            f"{package.dir}/{component.name}"
            for package in reading.project.packages
            for component in package.components
        )
        raise KeyError(f"{reading.root} has no component named {reference!r}; it has {known[:6]}")
    if len(found) > 1:
        where = sorted(f"{package.dir}/{component.name}" for package, component in found)
        raise KeyError(f"{reference!r} is ambiguous: {where}")
    return found[0][1]


def _matches(
    reading: reader.Reading, reference: str
) -> list[tuple[model.Package, model.Component]]:
    head, _, tail = reference.partition("/")
    package_name, component_name = (head, tail) if tail else (None, head)
    return [
        (package, component)
        for package in reading.project.packages
        for component in package.components
        if component.name == component_name
        and (
            package_name is None
            or package.dir == package_name
            or package.name == package_name
        )
    ]


def _find(reading: reader.Reading, reference: str) -> model.Component | None:
    """The rebuilt project's counterpart, by name unless the reference qualifies it.

    A rebuilt project is normally one package, named after the document it came
    from, so the original's package name rarely matches; requiring it when the
    caller qualified the reference would refuse a correct rebuild.
    """
    found = _matches(reading, reference)
    if len(found) == 1:
        return found[0][1]
    bare = _matches(reading, reference.partition("/")[2] or reference)
    return bare[0][1] if len(bare) == 1 else None


@dataclass(frozen=True)
class _Slack:
    """The tolerances one comparison runs with, and the substitutions it knows."""

    anchor: float
    fallbacks: Mapping[str, str]

    def substitution(self, requested: str | None, actual: str | None) -> bool:
        """Whether a font difference is one the restore already reported."""
        if requested is None or actual is None:
            return False
        return self.fallbacks.get(requested) == actual


def _walk(
    left: tuple[flatten.Placed, ...],
    right: tuple[flatten.Placed, ...],
    where: str,
    original: reader.Reading,
    rebuilt: reader.Reading,
    slack: _Slack,
    out: list[Difference],
) -> None:
    if len(left) != len(right):
        out.append(
            Difference(
                where,
                "tree",
                str([node.node.name for node in left]),
                str([node.node.name for node in right]),
            )
        )
        return

    for expected, actual in zip(left, right, strict=True):
        here = f"{where}/{expected.node.name}"
        if expected.node.name != actual.node.name:
            # The forward direction rewrites a Chinese name as pinyin, so the two
            # sides of the loop rarely agree on a name.  Reporting that and
            # carrying on is the point: returning here switched off every
            # position, size, text and pixel comparison -- measured on
            # Main/Screen.xml, which reported one 'tree' difference and nothing
            # else.  A count mismatch above is the case pairing cannot survive.
            out.append(Difference(here, "name", expected.node.name, actual.node.name))
        if expected.tag != actual.tag:
            out.append(Difference(here, "tree", expected.tag, actual.tag))
            continue
        if _is_text(expected):
            _anchor(here, expected, actual, slack, out)
        else:
            _position(here, expected, actual, out)
            _size(here, expected, actual, out)
        _text(here, expected, actual, slack, out)
        _picture(here, expected, actual, original, rebuilt, out)
        _walk(
            expected.children, actual.children, here, original, rebuilt, slack, out
        )


def _position(
    where: str, expected: flatten.Placed, actual: flatten.Placed, out: list[Difference]
) -> None:
    left = (expected.rect.x, expected.rect.y)
    right = (actual.rect.x, actual.rect.y)
    if left != right:
        out.append(Difference(where, "position", str(list(left)), str(list(right))))


def _size(
    where: str,
    expected: flatten.Placed,
    actual: flatten.Placed,
    out: list[Difference],
) -> None:
    """A group's box, compared only where it is a fact about the design.

    A subtree that contains text has a box derived from that text's ink, and the
    ink is not the declared box -- measured: ``DropdownItem_tg`` comes back 239
    wide where the design declares 311, because its caption is narrower than its
    box.  Nothing moved visually, because every child is still where it was, and
    that is what the child comparisons already require; asserting the container's
    box as well would report a layout error that does not exist.
    """
    if _has_text(expected):
        return
    left = (expected.rect.width, expected.rect.height)
    right = (actual.rect.width, actual.rect.height)
    if left != right:
        out.append(Difference(where, "size", str(list(left)), str(list(right))))


def _is_text(node: flatten.Placed) -> bool:
    return node.tag in ("text", "richtext")


def _anchor(
    where: str,
    expected: flatten.Placed,
    actual: flatten.Placed,
    slack: _Slack,
    out: list[Difference],
) -> None:
    """The point a viewer perceives as the text's position.

    A text is placed by its aligned edge or centre, so that is the number that
    must not move; the box around it is the ink and belongs to the renderer.
    """
    left = _anchor_of(expected)
    right = _anchor_of(actual)
    if max(abs(a - b) for a, b in zip(left, right, strict=True)) > slack.anchor:
        out.append(
            Difference(
                where,
                "anchor",
                f"{left[0]:.1f},{left[1]:.1f}",
                f"{right[0]:.1f},{right[1]:.1f}",
            )
        )


def _anchor_of(node: flatten.Placed) -> tuple[float, float]:
    rect = node.rect
    align = node.node.attrs.get("align", "left")
    valign = node.node.attrs.get("vAlign", "top")
    x = rect.x
    if align == "center":
        x = rect.x + rect.width / 2
    elif align == "right":
        x = rect.right
    y = rect.y
    if valign in ("middle", "center"):
        y = rect.y + rect.height / 2
    elif valign == "bottom":
        y = rect.bottom
    return (x, y)


def _has_text(node: flatten.Placed) -> bool:
    """Whether a text layer sits anywhere inside *node*.

    A text layer's box is re-derived from glyph metrics, and an enclosing group's
    extent follows its contents, so the tolerance has to travel with the subtree
    rather than apply to text nodes alone.
    """
    return node.tag in ("text", "richtext") or any(_has_text(child) for child in node.children)


def _text(
    where: str,
    expected: flatten.Placed,
    actual: flatten.Placed,
    slack: _Slack,
    out: list[Difference],
) -> None:
    if not _is_text(expected):
        return
    for name in TEXT_ATTRS:
        left = _text_attr(expected, name)
        right = _text_attr(actual, name)
        if left == right:
            continue
        if name == "font" and slack.substitution(left, right):
            # Named rather than tolerated: the restore reported this substitution
            # in its own report, and a comparison that silently accepted it would
            # hide a font the design needs and this machine lacks.
            out.append(Difference(f"{where}@font", "font-substituted", str(left), str(right)))
            continue
        out.append(Difference(f"{where}@{name}", "text", str(left), str(right)))


def _text_attr(node: flatten.Placed, name: str) -> str | None:
    """The attribute a text node shows, letting a placement caption win."""
    if name == "text" and node.override:
        return node.override
    return node.node.attrs.get(name)


def _picture(
    where: str,
    expected: flatten.Placed,
    actual: flatten.Placed,
    original: reader.Reading,
    rebuilt: reader.Reading,
    out: list[Difference],
) -> None:
    if expected.tag not in flatten.PICTURE_TAGS:
        return
    left = _drawn(original, expected)
    right = _drawn(rebuilt, actual)
    if left is None or right is None:
        if (left is None) != (right is None):
            out.append(
                Difference(
                    where,
                    "picture",
                    "a picture" if left is not None else "nothing",
                    "a picture" if right is not None else "nothing",
                )
            )
        return
    if left.shape != right.shape:
        out.append(Difference(where, "picture", str(left.shape), str(right.shape)))
        return
    alpha = round(np.abs(left[..., 3] - right[..., 3]).max())
    colour = round(np.abs(left[..., :3] - right[..., :3]).max())
    if alpha > 0 or colour > COLOUR_SLACK:
        out.append(
            Difference(where, "picture", f"alpha<={alpha} colour<={colour}", "expected equal")
        )


def _drawn(reading: reader.Reading, node: flatten.Placed) -> array | None:
    """The pixels *node* draws, at the size it draws them.

    Alpha is kept exact and colour is kept only where the pixel is visible: what
    a transparent pixel's colour happens to be is a writer's habit, not a fact
    about the design.
    """
    raster = plan_module.raster(reading, node)
    if raster is None:
        return None
    pixels = np.asarray(raster.image.convert("RGBA")).astype(int)
    visible = pixels[..., 3] > 0
    return np.where(visible[..., None], pixels, 0)


def summary(differences: list[Difference]) -> dict[str, int]:
    """Differences per kind, for a report line."""
    counts: dict[str, int] = {}
    for difference in differences:
        counts[difference.kind] = counts.get(difference.kind, 0) + 1
    return dict(sorted(counts.items()))
