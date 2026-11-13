"""The layer plan: what a PSD for one screen or one component contains.

Two writers consume this plan -- one builds the file with psd-tools, one drives
the FairyGUI editor's sibling application PhotoCraft to get real type layers --
so the decision of *what* is in the file is made once, here.  A second copy of
it would let the two products disagree about a box, a name or a visibility, and
the disagreement would only show up as a visual difference nobody attributes to
the writer.

The plan is a flat sequence of operations in bottom-first order, which is the
order a display list is written in and the order both writers append in.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from PIL import Image

from psd2ui.fgui_read import flatten, graph, model, reader, text

#: Page id to the marker-language state it is the artwork for.  The first four
#: are the editor's own pages; ``4`` is the page this project adds for the marker
#: language's ``disabled`` state (see ``generate/fgui/states.py``).
PAGE_STATES: dict[str, str] = {
    "0": "up",
    "1": "down",
    "2": "over",
    "3": "selected",
    "4": "disabled",
}

#: Elements a plan cannot draw, with the reason recorded once.  Kept here rather
#: than in the walk because whether something is drawable depends on the writer:
#: text is a picture on one path and a type layer on the other, and a list is
#: undrawable on both.
UNDRAWN: dict[str, str] = {
    "list": "列表与 item 模板属于后续切片",
    "loader": "动态加载图属于后续切片",
}

#: Page *names* the editor uses, for a controller that names its pages instead of
#: numbering them.
PAGE_NAME_STATES: dict[str, str] = {
    "up": "up",
    "down": "down",
    "over": "over",
    "selectedover": "selected",
    "selected": "selected",
    "disabled": "disabled",
}


@dataclass(frozen=True)
class Picture:
    """One bitmap layer."""

    name: str
    image: Image.Image
    left: int
    top: int
    visible: bool = True
    opacity: int = 255


@dataclass(frozen=True)
class TextLayer:
    """One text layer: a type layer on the editor path, a picture otherwise."""

    name: str
    style: text.TextStyle
    size: tuple[int, int]
    left: int
    top: int
    visible: bool = True
    opacity: int = 255


@dataclass(frozen=True)
class Group:
    """One layer group, holding layers and groups in bottom-first order."""

    name: str
    children: tuple[Layer, ...] = ()
    visible: bool = True
    opacity: int = 255


Layer = Picture | TextLayer | Group


@dataclass
class Plan:
    """A whole document: its canvas and its top-level layers."""

    size: tuple[int, int]
    layers: tuple[Layer, ...] = ()
    #: Names the plan had to disambiguate, so a report can show why a layer is
    #: called ``VbarFill_vbar_2`` instead of the editor's own name.
    renamed: dict[str, int] = field(default_factory=dict)
    #: Elements whose artwork shows on one controller page only, counted by state.
    states: dict[str, int] = field(default_factory=dict)
    #: Elements that produced no layer, counted by reason.
    undrawn: dict[str, int] = field(default_factory=dict)
    #: Where those elements sit, so a pixel comparison can tell "an element this
    #: slice does not draw" from "a drawn element that came out wrong".
    undrawn_regions: list[flatten.Rect] = field(default_factory=list)
    #: Where the text sits.  Text is drawn, but from a substituted face whenever
    #: the design's font is absent, so a pixel comparison can never expect it to
    #: be equal -- it is masked and counted, not averaged into the total.
    text_regions: list[flatten.Rect] = field(default_factory=list)

    def report(self) -> dict[str, object]:
        return {
            "size": list(self.size),
            "layers": _count(self.layers),
            "renamed": dict(sorted(self.renamed.items())),
            "states": dict(sorted(self.states.items())),
            "undrawn": dict(sorted(self.undrawn.items())),
        }


def _count(layers: tuple[Layer, ...]) -> int:
    total = 0
    for layer in layers:
        total += 1
        if isinstance(layer, Group):
            total += _count(layer.children)
    return total


def build(
    reading: reader.Reading,
    component: model.Component,
    *,
    text_mode: str = "raster",
    text_findings: text.TextFindings | None = None,
    findings: flatten.Findings | None = None,
) -> Plan:
    """Resolve *component* into the layers its PSD will contain.

    *findings* lets the caller keep the walk's own report -- missing resources,
    unsupported attributes, elements a gear hid.  Passed in rather than returned
    because the plan is the thing a caller acts on, and a second return value
    would be ignored at most call sites.
    """
    walk = flatten.Findings() if findings is None else findings
    placed = flatten.flatten(reading, component, walk)
    names = _Namer()
    layers = _layers(reading, placed, text_mode, names, text_findings)
    return Plan(
        size=component.size,
        layers=layers,
        renamed=names.renamed,
        states=names.states,
        undrawn=names.undrawn_counts,
        undrawn_regions=names.undrawn_regions,
        text_regions=names.text_regions,
    )


def _layers(
    reading: reader.Reading,
    placed: tuple[flatten.Placed, ...],
    text_mode: str,
    names: _Namer,
    text_findings: text.TextFindings | None,
) -> tuple[Layer, ...]:
    out: list[Layer] = []
    for node in placed:
        layer = _layer(reading, node, text_mode, names, text_findings)
        if layer is not None:
            out.append(layer)
        elif not node.children and _unsupported(node):
            names.record_undrawn(node)
    return tuple(out)


def _layer(
    reading: reader.Reading,
    node: flatten.Placed,
    text_mode: str,
    names: _Namer,
    text_findings: text.TextFindings | None,
) -> Layer | None:
    name = names.take(node)
    opacity = _opacity(node.node.attrs.get("alpha"))

    if node.component is not None and node.children:
        children = _layers(reading, node.children, text_mode, names, text_findings)
        if not children:
            return None
        return Group(
            name=name, children=children, visible=node.visible, opacity=opacity
        )

    if node.tag in ("text", "richtext"):
        style = text.style_for(
            node.node,
            reading.project.settings,
            text_findings if text_findings is not None else text.TextFindings(),
            override=node.override,
        )
        if style is None:
            return None
        names.text_regions.append(node.rect)
        size = node.rect.width, node.rect.height
        if text_mode == "layers":
            return TextLayer(
                name=name,
                style=style,
                size=size,
                left=node.rect.x,
                top=node.rect.y,
                visible=node.visible,
                opacity=opacity,
            )
        drawn = text.render(style, size)
        return Picture(
            name=name,
            image=drawn,
            left=node.rect.x,
            top=node.rect.y,
            visible=node.visible,
            opacity=opacity,
        )

    if node.tag == "graph":
        return _graph(node, name, opacity)

    if node.resource is not None and node.tag in flatten.PICTURE_TAGS:
        picture = raster(reading, node)
        if picture is None:
            return None
        return Picture(
            name=name,
            image=picture.image,
            left=picture.left,
            top=picture.top,
            visible=node.visible,
            opacity=opacity,
        )

    if node.children:
        children = _layers(reading, node.children, text_mode, names, text_findings)
        if children:
            return Group(name=name, children=children, visible=node.visible, opacity=opacity)
    return None


def _unsupported(node: flatten.Placed) -> bool:
    """Whether a node that produced no layer is a gap rather than simply empty.

    An empty text object is empty in the editor too, so writing nothing is the
    faithful answer and reporting it would cry wolf; a list, a loader or a shape
    whose kind this writer does not know *is* a gap and is counted.
    """
    return node.tag not in ("text", "richtext", "image", "movieclip", "jta", "component")


def _graph(node: flatten.Placed, name: str, opacity: int) -> Layer | None:
    """Rasterise an editor-drawn shape, or report it as unsupported."""
    if node.rect.width <= 0 or node.rect.height <= 0:
        return None
    image = graph.render(node.node, (node.rect.width, node.rect.height))
    if image is None:
        return None
    return Picture(
        name=name,
        image=image,
        left=node.rect.x,
        top=node.rect.y,
        visible=node.visible,
        opacity=opacity,
    )


@dataclass(frozen=True)
class _Raster:
    image: Image.Image
    left: int
    top: int


def raster(reading: reader.Reading, node: flatten.Placed) -> _Raster | None:
    """The bitmap *node* draws, fitted to its rect and clipped."""
    resource = node.resource
    if resource is None or node.rect.width <= 0 or node.rect.height <= 0:
        return None
    package = _package(reading, node.package_id)
    try:
        path = reading.resource_file(package, resource)
        with Image.open(path) as opened:
            picture = opened.convert("RGBA")
    except (OSError, reader.ReadingError):
        return None
    drawn = _stretch(picture, resource, node.rect)
    return _clip(drawn, node)


def _stretch(
    picture: Image.Image, resource: model.Resource, rect: flatten.Rect
) -> _Raster:
    """Fit *picture* into *rect*, honouring the resource's nine-slice grid."""
    if (picture.width, picture.height) == (rect.width, rect.height):
        return _Raster(picture, rect.x, rect.y)

    grid = _nine_slice_grid(resource, picture)
    if grid is None:
        resized = picture.resize(
            (rect.width, rect.height), Image.Resampling.LANCZOS
        )
        return _Raster(resized, rect.x, rect.y)
    left, top, right, bottom = grid
    return _Raster(
        _nine_slice(picture, rect, left, top, right, bottom), rect.x, rect.y
    )


def _nine_slice_grid(
    resource: model.Resource, picture: Image.Image
) -> tuple[int, int, int, int] | None:
    """The nine-slice borders in source pixels, or ``None`` when unusable.

    The editor stores the grid as the *centre* box (``x,y,width,height``); the
    borders are what surrounds it.  A grid that does not fit inside the picture
    is refused rather than clamped: clamping would silently change how the art
    scales.
    """
    if resource.scale != "9grid" or not resource.scale9grid:
        return None
    parts = resource.scale9grid.split(",")
    if len(parts) != 4:
        return None
    try:
        x, y, width, height = (int(float(part)) for part in parts)
    except ValueError:
        return None
    if x <= 0 or y <= 0 or width <= 0 or height <= 0:
        return None
    right = picture.width - (x + width)
    bottom = picture.height - (y + height)
    if right <= 0 or bottom <= 0:
        return None
    return x, y, right, bottom


def _nine_slice(
    picture: Image.Image,
    rect: flatten.Rect,
    left: int,
    top: int,
    right: int,
    bottom: int,
) -> Image.Image:
    """Resample a nine-patch: corners exact, edges and centre stretched."""
    source_width, source_height = picture.size
    target_width, target_height = rect.width, rect.height
    xs_source = (0, left, source_width - right, source_width)
    ys_source = (0, top, source_height - bottom, source_height)
    xs_target = (0, left, target_width - right, target_width)
    ys_target = (0, top, target_height - bottom, target_height)

    canvas = Image.new("RGBA", (target_width, target_height), (0, 0, 0, 0))
    for column in range(3):
        for row in range(3):
            patch = picture.crop(
                (
                    xs_source[column],
                    ys_source[row],
                    xs_source[column + 1],
                    ys_source[row + 1],
                )
            )
            width = xs_target[column + 1] - xs_target[column]
            height = ys_target[row + 1] - ys_target[row]
            if width <= 0 or height <= 0:
                continue
            if patch.size != (width, height):
                patch = patch.resize((width, height), Image.Resampling.LANCZOS)
            canvas.paste(patch, (xs_target[column], ys_target[row]))
    return canvas


def _clip(drawn: _Raster, node: flatten.Placed) -> _Raster | None:
    """Cut *drawn* down to the clip an enclosing component imposes."""
    if node.clip is None:
        return drawn
    whole = flatten.Rect(drawn.left, drawn.top, drawn.image.width, drawn.image.height)
    inside = whole.intersect(node.clip)
    if inside is None:
        return None
    if inside == whole:
        return drawn
    box = (
        inside.x - drawn.left,
        inside.y - drawn.top,
        inside.right - drawn.left,
        inside.bottom - drawn.top,
    )
    return _Raster(drawn.image.crop(box), inside.x, inside.y)


def _opacity(value: str | None) -> int:
    if not value:
        return 255
    try:
        number = float(value)
    except ValueError:
        return 255
    return max(0, min(255, round(number * 255)))


def _package(reading: reader.Reading, package_id: str) -> model.Package:
    for package in reading.project.packages:
        if package.id == package_id:
            return package
    raise LookupError(f"no package with id {package_id!r}")


class _Namer:
    """Layer names: the editor's own, suffixed by state, made unique per group.

    Two things are done here rather than in a writer, because both products must
    agree on them:

    * a name that repeats inside one group gets a numeric suffix -- a PSD can hold
      duplicate layer names, but a designer cannot tell them apart, and the
      forward classifier cannot either;
    * an element that shows on a single controller page carries that state in its
      name (``bg@down``), which is the marker the forward direction reads.
    """

    def __init__(self) -> None:
        self.renamed: dict[str, int] = {}
        self.states: dict[str, int] = {}
        self.undrawn_counts: dict[str, int] = {}
        self.undrawn_regions: list[flatten.Rect] = []
        self.text_regions: list[flatten.Rect] = []
        self._seen: dict[str, int] = {}

    def take(self, node: flatten.Placed) -> str:
        base = node.node.name or node.node.id
        state = state_of(node.node)
        if state is not None:
            base = f"{base}@{state}"
            self.states[state] = self.states.get(state, 0) + 1
        return self._unique(base)

    def record_undrawn(self, node: flatten.Placed) -> None:
        """Record an element that produced no layer, with where it sits."""
        reason = UNDRAWN.get(node.tag)
        key = f"{node.tag}: {reason}" if reason else node.tag
        self.undrawn_counts[key] = self.undrawn_counts.get(key, 0) + 1
        self.undrawn_regions.append(node.rect)

    def _unique(self, name: str) -> str:
        count = self._seen.get(name, 0) + 1
        self._seen[name] = count
        if count == 1:
            return name
        renamed = f"{name}_{count}"
        self.renamed[renamed] = self.renamed.get(renamed, 0) + 1
        return renamed


def state_of(node: model.DisplayObject) -> str | None:
    """The single state *node*'s artwork belongs to, or ``None``.

    Only a gear that names pages decides this; an element with no gear is shown
    on every page and belongs to no state.
    """
    for gear in node.gears:
        if gear.tag not in ("gearDisplay", "gearDisplay2"):
            continue
        pages = [page for page in gear.pages.split(",") if page]
        if len(pages) != 1:
            continue
        page = pages[0]
        state = PAGE_STATES.get(page) or PAGE_NAME_STATES.get(page.lower())
        if state is not None:
            return state
        for name, mapped in PAGE_NAME_STATES.items():
            if page.lower().endswith(name):
                return mapped
    return None
