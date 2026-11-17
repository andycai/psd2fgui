"""Draw the editor's vector shapes, so a "graph" is not a hole in the product.

The editor draws rectangles, ellipses and polygons itself and stores only their
parameters; a PSD has no vector equivalent that a further conversion would read
back, so they are rasterised.  That is the same choice the forward direction
makes for a sliced shape, and it is what keeps a screen from losing the plates
behind its labels.

What is drawn, and what is deliberately not:

* ``rect`` with an optional corner radius, an ellipse (which the editor spells
  ``eclipse``, and both spellings are accepted), and a polygon given either
  explicit ``points`` or a regular ``sides``/``distances`` pair -- the editor
  writes the second as ``regular_polygon``;
* fill and stroke, each optional -- the editor marks "no fill" by omitting the
  colour rather than by a flag;
* **not** rotation, skew or a pivot offset.  Those change where the ink goes, and
  guessing them would put a shape in a plausible-looking wrong place.  A shape
  that carries one is reported by the caller and drawn unrotated.
"""

from __future__ import annotations

import math

from PIL import Image, ImageDraw

from psd2ui.fgui_read import model

#: The graph kinds the editor writes.  It spells the ellipse ``eclipse`` -- the
#: misspelling is what every project carries, and a renderer that only knew
#: ``ellipse`` dropped every rounded plate without a word.
KINDS = frozenset({"rect", "eclipse", "polygon", "regular_polygon"})

#: Attributes that move or reshape the ink in a way this renderer does not do.
UNSUPPORTED = ("rotation", "skew", "pivot", "anchor")


def render(node: model.DisplayObject, size: tuple[int, int]) -> Image.Image | None:
    """Draw *node* into a transparent image of *size*, or ``None`` if unknown."""
    width, height = size
    if width <= 0 or height <= 0:
        return None
    kind = node.attrs.get("type", "rect")
    if kind not in KINDS:
        return None

    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    stroke = _stroke(node)
    fill = _colour(node.attrs.get("fillColor"))

    outline = None
    if stroke is not None:
        outline = (stroke[0], max(1, round(stroke[1])))

    if kind == "rect":
        radius = _int(node.attrs.get("corner"), 0)
        box = _inset(box=(0, 0, width - 1, height - 1), width=outline[1] if outline else 0)
        draw.rounded_rectangle(
            box, radius=radius, fill=fill, outline=outline[0] if outline else None,
            width=outline[1] if outline else 0,
        )
    elif kind in ("eclipse", "ellipse"):
        box = _inset(box=(0, 0, width - 1, height - 1), width=outline[1] if outline else 0)
        draw.ellipse(
            box, fill=fill, outline=outline[0] if outline else None,
            width=outline[1] if outline else 0,
        )
    else:
        points = _points(node, width, height)
        if len(points) < 3:
            return None
        draw.polygon(
            points, fill=fill, outline=outline[0] if outline else None,
            width=outline[1] if outline else 0,
        )
    return image


def unsupported(node: model.DisplayObject) -> list[str]:
    """The attributes on *node* this renderer ignores."""
    return [
        name
        for name in UNSUPPORTED
        if node.attrs.get(name) not in (None, "", "0", "0,0", "false")
    ]


def _inset(box: tuple[int, int, int, int], width: int) -> tuple[int, int, int, int]:
    """Pull the shape inside the box so a stroke is not clipped by the edge."""
    if width <= 0:
        return box
    half = width / 2
    return (
        round(box[0] + half),
        round(box[1] + half),
        round(box[2] - half),
        round(box[3] - half),
    )


def _stroke(node: model.DisplayObject) -> tuple[tuple[int, int, int, int], float] | None:
    size = _int(node.attrs.get("lineSize"), 0)
    colour = _colour(node.attrs.get("lineColor"))
    if size <= 0 or colour is None:
        return None
    return colour, size


def _points(
    node: model.DisplayObject, width: int, height: int
) -> list[tuple[float, float]]:
    """A polygon's vertices, from explicit points or from a regular star."""
    raw = node.attrs.get("points")
    if raw:
        numbers = [_float(part, 0.0) for part in raw.split(",")]
        return [
            (numbers[index], numbers[index + 1])
            for index in range(0, len(numbers) - 1, 2)
        ]

    sides = _int(node.attrs.get("sides"), 0)
    if sides < 3:
        return []
    distances = [_float(part, 0.0) for part in (node.attrs.get("distances") or "").split(",")]
    centre = (width / 2, height / 2)
    radius_x = width / 2
    radius_y = height / 2
    start = math.radians(_float(node.attrs.get("startAngle"), 0.0) - 90)
    points: list[tuple[float, float]] = []
    for index in range(sides):
        angle = start + 2 * math.pi * index / sides
        # The editor stores one radius per vertex; a vertex without one uses the
        # box, which is what an ordinary polygon looks like.
        scale = distances[index] if index < len(distances) and distances[index] else 1.0
        points.append(
            (
                centre[0] + math.cos(angle) * radius_x * scale,
                centre[1] + math.sin(angle) * radius_y * scale,
            )
        )
    return points


def _colour(value: str | None) -> tuple[int, int, int, int] | None:
    if not value:
        return None
    text = value.strip().lstrip("#")
    if len(text) == 8:
        text = text[2:]
    if len(text) != 6:
        return None
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16), 255)
    except ValueError:
        return None


def _int(value: str | None, default: int) -> int:
    if not value:
        return default
    try:
        return int(round(float(value)))
    except ValueError:
        return default


def _float(value: str | None, default: float) -> float:
    if not value:
        return default
    try:
        return float(value)
    except ValueError:
        return default
