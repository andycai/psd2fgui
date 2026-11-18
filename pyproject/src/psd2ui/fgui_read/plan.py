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

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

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


class _Blank:
    """Marker for an element whose artwork the source itself leaves empty.

    It gets no layer, and it is counted as a placeholder rather than as a gap --
    the product matches the editor here, so calling it incomplete would make a
    faithful restore look broken.
    """


BLANK = _Blank()


@dataclass
class Plan:
    """A whole document: its canvas and its top-level layers."""

    size: tuple[int, int]
    layers: tuple[Layer, ...] = ()
    #: Elements whose artwork shows on one controller page only, counted by state.
    states: dict[str, int] = field(default_factory=dict)
    #: Elements that produced no layer, counted by reason.
    undrawn: dict[str, int] = field(default_factory=dict)
    #: Elements the source itself leaves empty, counted by display tag.  They
    #: produce no layer and lose nothing, so they are reported apart from the
    #: gaps instead of making a faithful restore look incomplete.
    placeholders: dict[str, int] = field(default_factory=dict)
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
            "states": dict(sorted(self.states.items())),
            "undrawn": dict(sorted(self.undrawn.items())),
            "placeholders": dict(sorted(self.placeholders.items())),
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
    faces = _faces(reading)
    layers = _layers(reading, placed, text_mode, names, text_findings, faces)
    return Plan(
        size=component.size,
        layers=layers,
        states=names.states,
        undrawn=names.undrawn_counts,
        placeholders=names.placeholder_counts,
        undrawn_regions=names.undrawn_regions,
        text_regions=names.text_regions,
    )


#: Suffixes of a font file the project can hand to the drawing libraries as-is.
FONT_SUFFIXES = (".ttf", ".otf", ".ttc")

#: Suffix of FairyGUI's own bitmap-font descriptor: one image per character.
BITMAP_SUFFIX = ".fnt"


def _faces(reading: reader.Reading) -> dict[str, Path | text.BitmapFace]:
    """The font faces the project ships, keyed by every url its text may use.

    A ``ui://`` font url names a resource, and in a real project that resource is
    usually a TTF under the package's own ``TTF`` folder; when it is a ``.fnt``
    descriptor the face is a table of glyph pictures instead.  Both url spellings
    the editor writes are keyed here so a text object resolves whichever one it
    carries.
    """
    faces: dict[str, Path | text.BitmapFace] = {}
    for package in reading.project.packages:
        for resource in package.resources:
            if resource.kind != "font":
                continue
            lower = resource.name.lower()
            path = reading.resource_file(package, resource)
            stem = resource.name.rsplit(".", 1)[0]
            face: Path | text.BitmapFace = path
            if lower.endswith(BITMAP_SUFFIX):
                parsed = _bitmap_face(reading, package, path, stem)
                if parsed is None:
                    continue
                face = parsed
            elif not lower.endswith(FONT_SUFFIXES):
                continue
            faces[f"ui://{package.id}{resource.id}"] = face
            faces[f"ui://{package.name}/{stem}"] = face
    return faces


def _bitmap_face(
    reading: reader.Reading,
    package: model.Package,
    descriptor: Path,
    name: str,
) -> text.BitmapFace | None:
    """The glyphs a ``.fnt`` descriptor names, resolved inside its own package.

    The descriptor lists one line per character with the id of an image resource
    (``char id=48 img=uo9eeuh``), so a face is only usable when those images come
    back from the same package table.
    """
    try:
        source = descriptor.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    images: dict[str, Path] = {}
    for line in source.splitlines():
        if not line.startswith("char"):
            continue
        for part in line.split():
            if not part.startswith("img="):
                continue
            identifier = part.split("=", 1)[1]
            resource = flatten._lookup(package, identifier)
            if resource is not None and identifier not in images:
                images[identifier] = reading.resource_file(package, resource)
    return text.parse_bitmap_font(source, images, name=name)


def _layers(
    reading: reader.Reading,
    placed: tuple[flatten.Placed, ...],
    text_mode: str,
    names: _Namer,
    text_findings: text.TextFindings | None,
    faces: Mapping[str, Path | text.BitmapFace],
) -> tuple[Layer, ...]:
    out: list[Layer] = []
    for node in placed:
        layer = _layer(reading, node, text_mode, names, text_findings, faces)
        if isinstance(layer, _Blank):
            names.record_placeholder(node)
        elif layer is not None:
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
    faces: Mapping[str, Path | text.BitmapFace],
) -> Layer | _Blank | None:
    name = names.take(node)
    opacity = _opacity(node.node.attrs.get("alpha"))

    if node.component is not None and node.children:
        children = _layers(reading, node.children, text_mode, names, text_findings, faces)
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
            faces=faces,
        )
        if style is None:
            return None
        if style.bitmap is not None and text_mode == "layers":
            # The type-layer path has no glyph pictures to place, so the reader
            # says what it drew instead of passing a substituted face off as the
            # design's own.
            key = style.font.requested
            if text_findings is not None:
                text_findings.bitmap_fonts[key] = (
                    text_findings.bitmap_fonts.get(key, 0) + 1
                )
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
            return BLANK if _unseen(node) else None
        return _picture(node, name, opacity, picture.image, picture.left, picture.top)

    if node.children:
        children = _layers(reading, node.children, text_mode, names, text_findings, faces)
        if children:
            return Group(name=name, children=children, visible=node.visible, opacity=opacity)
    return None


def _unsupported(node: flatten.Placed) -> bool:
    """Whether a node that produced no layer is a gap rather than simply empty.

    An empty text object is empty in the editor too, so writing nothing is the
    faithful answer and reporting it would cry wolf; a shape whose kind this
    writer does not know *is* a gap and is counted.  A node the walk marked a
    placeholder -- a loader with no url, an editor group -- produced no layer for
    the same faithful reason, and ``record_undrawn`` files it apart.
    """
    return node.tag not in ("text", "richtext", "image", "movieclip", "jta", "component")


def _graph(node: flatten.Placed, name: str, opacity: int) -> Layer | _Blank | None:
    """Rasterise an editor-drawn shape, or report it as unsupported."""
    if node.rect.width <= 0 or node.rect.height <= 0:
        return BLANK
    image = graph.render(node.node, (node.rect.width, node.rect.height))
    if image is None:
        return None
    return _picture(node, name, opacity, image, node.rect.x, node.rect.y)


def _unseen(node: flatten.Placed) -> bool:
    """Whether an enclosing clip hides *node* completely.

    A list scrolled past its last visible row still places every item, and a
    component with ``overflow="hidden"`` still holds what hangs outside it.
    Those elements exist and show nothing -- the same as in the editor, which
    clips them too -- so counting them as gaps overstates what is missing.
    """
    return node.clip is not None and node.rect.intersect(node.clip) is None


def _picture(
    node: flatten.Placed, name: str, opacity: int, image: Image.Image, left: int, top: int
) -> Picture | _Blank:
    """One bitmap layer, holding the ink of *image* and nothing else.

    A picture's declared rect may include a transparent margin, and PhotoCraft
    trims that margin when it rasterises a placed picture -- so a plan that kept
    it would make the two writers place the same ink at different coordinates.
    Deciding it here keeps them identical and lets ``check`` compare a box.
    """
    image = _flipped(node, _tinted(node, image))
    image, left, top = _turned(node, image, left, top)
    ink = image.getbbox()
    if ink is None:
        return BLANK
    return Picture(
        name=name,
        image=image if ink == (0, 0, image.width, image.height) else image.crop(ink),
        left=left + ink[0],
        top=top + ink[1],
        visible=node.visible,
        opacity=opacity,
    )


def _flipped(node: flatten.Placed, image: Image.Image) -> Image.Image:
    """The art mirrored, as ``flip`` asks: ``hz``, ``vt`` or ``both``."""
    flip = node.node.attrs.get("flip")
    if flip == "hz":
        return image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if flip == "vt":
        return image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    if flip == "both":
        return image.transpose(Image.Transpose.ROTATE_180)
    return image


def _turned(
    node: flatten.Placed, image: Image.Image, left: int, top: int
) -> tuple[Image.Image, int, int]:
    """*image* turned about the element's pivot, and where its box now sits.

    A rotated element keeps the rect the editor declares; the picture is what
    turns.  Baking the turn into the pixels keeps both writers identical, and the
    already-turned art needs no support from either one.
    """
    angle = node.rotation
    if not angle:
        return image, left, top
    turned = image.rotate(
        -angle, resample=Image.Resampling.BICUBIC, expand=True
    )
    # PIL turned the picture about its own centre and kept that centre in the
    # middle of the larger box; the element turns about its pivot instead, so the
    # pivot's new place in the box says how far the box has to move.
    pivot_x = image.width * node.pivot[0] - image.width / 2
    pivot_y = image.height * node.pivot[1] - image.height / 2
    radians = math.radians(angle)
    turned_x = pivot_x * math.cos(radians) - pivot_y * math.sin(radians)
    turned_y = pivot_x * math.sin(radians) + pivot_y * math.cos(radians)
    return (
        turned,
        round(left + image.width * node.pivot[0] - (turned.width / 2 + turned_x)),
        round(top + image.height * node.pivot[1] - (turned.height / 2 + turned_y)),
    )


def _scaled(factor: float) -> Callable[[float], float]:
    """A band lookup table entry that multiplies a channel by *factor*."""
    return lambda value: value * factor / 255


def _tinted(node: flatten.Placed, image: Image.Image) -> Image.Image:
    """The art as the editor shows it, with ``color`` and ``grayed`` applied.

    Both are multiply-style recolourings of the picture itself rather than a layer
    property: a greyed icon is desaturated at publish time, and a tinted frame is
    the same art in another rarity's colour.
    """
    attrs = node.node.attrs
    if attrs.get("grayed") == "true":
        grey = ImageOps.grayscale(image)
        image = Image.merge("RGBA", (grey, grey, grey, image.getchannel("A")))
    tint = graph._colour(attrs.get("color"))
    if tint is not None and tint != (255, 255, 255, 255):
        bands = image.split()
        tinted = [
            band.point(_scaled(factor))
            for band, factor in zip(bands[:3], tint[:3], strict=False)
        ]
        image = Image.merge("RGBA", (*tinted, bands[3]))
    return image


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
    drawn = _fitted(node, picture) or _stretch(picture, resource, node.rect)
    return _clip(drawn, node)


def _fitted(node: flatten.Placed, picture: Image.Image) -> _Raster | None:
    """*picture* inside the element's box keeping its own ratio, or ``None``.

    ``aspect="true"`` means the editor never stretches the art: it scales it down
    until it fits and aligns it inside the box, which is what a logo in a square
    button or a banner in a fixed frame relies on.
    """
    if node.node.attrs.get("aspect") != "true":
        return None
    rect = node.rect
    if rect.width <= 0 or rect.height <= 0:
        return None
    factor = min(rect.width / picture.width, rect.height / picture.height)
    size = (max(1, round(picture.width * factor)), max(1, round(picture.height * factor)))
    return _Raster(
        picture.resize(size, Image.Resampling.LANCZOS),
        rect.x + _aligned(node.node.attrs.get("align"), rect.width - size[0]),
        rect.y + _aligned(node.node.attrs.get("vAlign"), rect.height - size[1]),
    )


def _aligned(edge: str | None, gap: float) -> int:
    """How far inside a box of the given slack an aligned thing starts."""
    if edge in ("center", "middle"):
        return round(gap / 2)
    if edge in ("right", "bottom"):
        return round(gap)
    return 0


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
    """Layer names: the editor's own, suffixed by state.

    An element that shows on a single controller page carries that state in its
    name (``bg@down``), which is the marker the forward direction reads.

    Two layers may share a name.  Names are labels, not identities -- the layer id
    says which is which -- and renaming a repeat would make a round trip report a
    difference it created itself.
    """

    def __init__(self) -> None:
        self.states: dict[str, int] = {}
        self.undrawn_counts: dict[str, int] = {}
        self.placeholder_counts: dict[str, int] = {}
        self.undrawn_regions: list[flatten.Rect] = []
        self.text_regions: list[flatten.Rect] = []

    def take(self, node: flatten.Placed) -> str:
        base = node.node.name or node.node.id
        state = state_of(node.node)
        if state is not None:
            base = f"{base}@{state}"
            self.states[state] = self.states.get(state, 0) + 1
        return base

    def record_undrawn(self, node: flatten.Placed) -> None:
        """Record an element that produced no layer, with where it sits.

        The key is the display tag: *why* an element drew nothing -- a loader
        with no url, a list with no template -- is the walk's finding, recorded
        once there.  A second reason string here would be a copy that drifts.

        A placeholder is counted apart: the source shows nothing there either,
        so the product is faithful and only a real gap makes a run incomplete.
        """
        if node.placeholder:
            self.record_placeholder(node)
            return
        self.undrawn_counts[node.tag] = self.undrawn_counts.get(node.tag, 0) + 1
        self.undrawn_regions.append(node.rect)

    def record_placeholder(self, node: flatten.Placed) -> None:
        """Record an element the source itself leaves blank."""
        self.placeholder_counts[node.tag] = self.placeholder_counts.get(node.tag, 0) + 1

    def _unique(self, name: str) -> str:
        return name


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
