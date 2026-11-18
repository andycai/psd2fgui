"""Resolve a component description into placed nodes in screen coordinates.

The editor stores a tree of *placements*: a component instance names a component
description by ``src``, and that description has its own display list.  Drawing
the screen means walking through instances until only leaves remain, which is
what this module does -- and the walk is where three judgements live:

* **z-order.**  A display list is ordered bottom-first; the last child is drawn
  on top.  Measured with psd-tools: a layer created later sits above an earlier
  one, so writing in display order preserves the stacking.
* **whose page is selected.**  A ``gearDisplay`` says which controller pages an
  element belongs to; an element on another page is part of the file but is not
  visible on the page the still image shows.  Controllers live on the component
  that owns the element, so the walk carries the current component's controllers.
* **how big a placement is.**  A placement's ``size`` overrides the component's
  own size and stretches what it draws; absent, the component's size applies.

Nothing here loads pixels: a resolved leaf names the resource it draws, and the
writer loads it.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from PIL import Image

from psd2ui.fgui_read import model, reader

#: Display tags that draw a bitmap: the editor's own picture elements, plus a
#: loader, whose ``url`` names the resource it shows.
PICTURE_TAGS = frozenset({"image", "movieclip", "jta", "loader"})

#: The template objects an ``<item>`` fills in, by the names the editor gives
#: them: the row's picture and the words beside it.
ITEM_PICTURE = "icon"
ITEM_CAPTION = "title"

#: List layouts this walk lays out.  An absent ``layout`` is the editor's plain
#: column of items; ``pagination`` wraps by a page size the editor computes from
#: its scroll pane, so it stays undrawn.
LINEAR_LIST_LAYOUTS = frozenset({"column", "row"})

#: The layouts that wrap: items run along one axis and start a new line where the
#: list runs out of room, which is how the editor's own bag grids are built.
FLOW_LIST_LAYOUTS = frozenset({"flow_hz", "flow_vt"})

#: Attributes that change how an element is laid out and that no writer here
#: applies.  Counted rather than ignored: a product that drops a rotation without
#: saying so reads as a faithful restore of a shape in the wrong place.
#: Tags whose own artwork can be fitted inside its box keeping its ratio, which
#: is what ``aspect`` asks for.  Elsewhere it would mean scaling a whole subtree.
FITTED_TAGS = frozenset({"image", "movieclip", "jta", "loader"})

#: Tags whose own artwork can be turned about its pivot by the plan.  A rotation
#: on anything else -- a placed component, a text, an editor group -- would have
#: to turn a whole subtree, which no writer here does.
TURNED_TAGS = frozenset({"image", "movieclip", "jta", "loader", "graph"})

UNAPPLIED_ATTRIBUTES = (
    "skew",
    "anchor",
    "fillMethod",
    "filter",
)


class LayoutError(Exception):
    """A placement cannot be resolved into something drawable."""


@dataclass(frozen=True)
class Rect:
    """An axis-aligned box in screen pixels."""

    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height

    def intersect(self, other: Rect) -> Rect | None:
        """The overlap of two boxes, or ``None`` when they do not meet."""
        x = max(self.x, other.x)
        y = max(self.y, other.y)
        right = min(self.right, other.right)
        bottom = min(self.bottom, other.bottom)
        if right <= x or bottom <= y:
            return None
        return Rect(x, y, right - x, bottom - y)


@dataclass(frozen=True)
class Placed:
    """One node of the flattened screen."""

    node: model.DisplayObject
    rect: Rect
    #: The package the node's resource lives in; ``None`` for structural nodes.
    package_id: str = ""
    #: Resolved resource for a leaf that draws one.
    resource: model.Resource | None = None
    #: The component description a placement instantiates.
    component: model.Component | None = None
    #: False when a gear puts the node on a page other than the selected one.
    visible: bool = True
    #: Clip applied by an enclosing component that hides its overflow.
    clip: Rect | None = None
    #: Text a placing instance overrides on the node it draws.  A placed button
    #: carries its caption here (``<Button title="Popup Menu"/>``), and that
    #: caption is what the screen shows.
    override: str | None = None
    #: True when the source itself shows nothing here -- a loader with no url, a
    #: list with no items.  Such an element draws no layer and nothing is lost,
    #: which is a different report line from an element this walk cannot draw.
    placeholder: bool = False
    #: The element's turn in degrees, clockwise, and the point it turns about as
    #: a fraction of its size.  Both are drawn, not merely counted.
    rotation: float = 0.0
    pivot: tuple[float, float] = (0.0, 0.0)
    children: tuple[Placed, ...] = ()

    @property
    def tag(self) -> str:
        return self.node.tag


@dataclass
class Findings:
    """What the walk could not turn into a drawn layer, counted by reason."""

    undrawn: dict[str, int] = field(default_factory=dict)
    missing_resource: dict[str, int] = field(default_factory=dict)
    missing_component: dict[str, int] = field(default_factory=dict)
    unsupported_attribute: dict[str, int] = field(default_factory=dict)
    hidden_by_gear: int = 0
    #: Where the undrawn nodes sit, so a pixel comparison can tell "an element
    #: this slice does not draw" from "a drawn element that came out wrong".
    undrawn_regions: list[Rect] = field(default_factory=list)

    def _bump(self, table: dict[str, int], key: str) -> None:
        table[key] = table.get(key, 0) + 1

    def report(self) -> dict[str, object]:
        return {
            "undrawn": dict(sorted(self.undrawn.items())),
            "missingResource": dict(sorted(self.missing_resource.items())),
            "missingComponent": dict(sorted(self.missing_component.items())),
            "unsupportedAttribute": dict(sorted(self.unsupported_attribute.items())),
            "hiddenByGear": self.hidden_by_gear,
        }


def flatten(
    reading: reader.Reading,
    component: model.Component,
    findings: Findings,
) -> tuple[Placed, ...]:
    """Place *component*'s display list in its own screen coordinates."""
    package = _package_of(reading, component)
    return _place_list(
        reading,
        component.display,
        package,
        origin=(0, 0),
        scale=1.0,
        clip=None,
        findings=findings,
        controllers=_controller_map(component),
    )


def _package_of(reading: reader.Reading, component: model.Component) -> model.Package:
    for package in reading.project.packages:
        if package.id == component.package:
            return package
    raise LayoutError(f"component {component.name} claims package {component.package}")


def _controller_map(component: model.Component) -> dict[str, str]:
    """Controller name -> the page id this still image shows."""
    pages: dict[str, str] = {}
    for controller in component.controllers:
        selected = controller.selected_page
        if selected is not None:
            pages[controller.name] = selected
    return pages


def _place_list(
    reading: reader.Reading,
    nodes: tuple[model.DisplayObject, ...],
    package: model.Package,
    *,
    origin: tuple[float, float],
    scale: float,
    clip: Rect | None,
    findings: Findings,
    controllers: dict[str, str],
    overrides: dict[str, str] | None = None,
) -> tuple[Placed, ...]:
    placed: list[Placed] = []
    for node in nodes:
        placed.append(
            _place_node(
                reading,
                node,
                package,
                origin=origin,
                scale=scale,
                clip=clip,
                findings=findings,
                controllers=controllers,
                overrides=overrides,
            )
        )
    return tuple(placed)


def _place_node(
    reading: reader.Reading,
    node: model.DisplayObject,
    package: model.Package,
    *,
    origin: tuple[float, float],
    scale: float,
    clip: Rect | None,
    findings: Findings,
    controllers: dict[str, str],
    overrides: dict[str, str] | None = None,
) -> Placed:
    x = origin[0] + (node.xy[0] if node.xy else 0) * scale
    y = origin[1] + (node.xy[1] if node.xy else 0) * scale
    # A placement may name another package's resource; the size, the resource and
    # the component all have to be looked up where ``pkg`` says, not here.
    home = _home(reading, node, package)
    width, height = _node_size(reading, node, home, scale)
    rect = Rect(round(x), round(y), round(width), round(height))

    for name in UNAPPLIED_ATTRIBUTES:
        if node.attrs.get(name) not in (None, "0", "false"):
            findings._bump(findings.unsupported_attribute, name)
    if node.tag not in TURNED_TAGS and node.attrs.get("rotation") not in (None, "0"):
        findings._bump(findings.unsupported_attribute, "rotation")
    if node.tag not in FITTED_TAGS and node.attrs.get("aspect") not in (None, "false"):
        findings._bump(findings.unsupported_attribute, "aspect")

    visible = _visible_on_selected_page(node, controllers, findings)
    override = (overrides or {}).get(node.name) if node.tag in ("text", "richtext") else None
    children: tuple[Placed, ...] = ()
    component: model.Component | None = None
    resource: model.Resource | None = None
    owner_id = package.id
    placeholder = False

    if node.tag == "component":
        component = _resolve_component(node, home, findings)
        if component is not None:
            inner_clip = clip
            if component.attrs.get("overflow") in ("hidden", "scroll"):
                inner_clip = rect if clip is None else (clip.intersect(rect) or rect)
            children = _place_list(
                reading,
                component.display,
                _package_of(reading, component),
                origin=(rect.x, rect.y),
                scale=scale * _component_scale(node, component, findings),
                clip=inner_clip,
                findings=findings,
                controllers=_controller_map(component),
                overrides=_overrides(node),
            )
    elif node.tag == "loader":
        loading = _load(reading, node, home, rect, scale, clip, findings)
        owner_id = loading.package.id
        resource, component, children = loading.resource, loading.component, loading.children
        placeholder = loading.placeholder
    elif node.tag == "list":
        children = _place_items(reading, node, home, rect, scale, clip, findings)
        # A list with no items shows nothing; one whose items we failed to draw
        # is a gap.
        placeholder = not children and not node.items
    elif node.tag == "group":
        # An editor group is a box drawn around siblings; the members are their
        # own display objects and are placed here independently.
        placeholder = True
    elif node.tag in PICTURE_TAGS:
        resource = _resolve_resource(node, home, findings)

    return Placed(
        node=node,
        rect=rect,
        package_id=owner_id,
        resource=resource,
        component=component,
        visible=visible,
        clip=clip,
        override=override,
        placeholder=placeholder,
        rotation=_rotation(node),
        pivot=_pivot(node),
        children=children,
    )


def _rotation(node: model.DisplayObject) -> float:
    """The element's turn in degrees, clockwise, as the editor measures it."""
    value = node.attrs.get("rotation")
    try:
        return float(value) if value else 0.0
    except ValueError:
        return 0.0


def _pivot(node: model.DisplayObject) -> tuple[float, float]:
    """The point an element turns about, as a fraction of its size."""
    value = node.attrs.get("pivot")
    if not value:
        return (0.0, 0.0)
    try:
        x, y = (float(part) for part in value.split(","))
    except ValueError:
        return (0.0, 0.0)
    return (x, y)


#: Instance attributes that carry a caption into the component they place.
TEXT_OVERRIDES = ("title",)


def _overrides(node: model.DisplayObject) -> dict[str, str]:
    """The captions a placing instance imposes on its component's text objects.

    A button's caption is not part of the button: it is set by each placement,
    under the name ``title``.  Reading it here is what makes a placed button show
    the words the screen actually has.
    """
    extension = node.extension
    if extension is None:
        return {}
    return {
        name: value
        for name, value in extension.attrs.items()
        if name in TEXT_OVERRIDES and value
    }


def _node_size(
    reading: reader.Reading,
    node: model.DisplayObject,
    package: model.Package,
    scale: float,
) -> tuple[float, float]:
    """A placement's own size, else the size of what it draws, else zero."""
    if node.size is not None:
        return (node.size[0] * scale, node.size[1] * scale)
    if node.tag == "loader":
        found = _url_resource(reading, node.attrs.get("url"))
        if found is not None:
            template = _lookup_component(found[0], found[1].id)
            if template is not None:
                return (template.size[0] * scale, template.size[1] * scale)
            size = _picture_size(reading, *found)
            return ((size[0] * scale, size[1] * scale) if size else (0.0, 0.0))
        return (0.0, 0.0)
    if node.tag == "component":
        component = _lookup_component(package, node.src) if node.src else None
        if component is not None:
            return (component.size[0] * scale, component.size[1] * scale)
    resource = _lookup(package, node.src) if node.src else None
    if resource is not None:
        size = _picture_size(reading, package, resource)
        if size is not None:
            return (size[0] * scale, size[1] * scale)
    return (0.0, 0.0)


def _picture_size(
    reading: reader.Reading, package: model.Package, resource: model.Resource
) -> tuple[int, int] | None:
    """A picture's pixel size, read from its header without decoding it."""
    path = reading.resource_file(package, resource)
    try:
        with Image.open(path) as picture:
            return picture.size
    except OSError:
        return None


def _url_resource(
    reading: reader.Reading, url: str | None
) -> tuple[model.Package, model.Resource] | None:
    """The resource a ``ui://`` url names.

    Two forms exist and both are in use.  ``ui://<package id><resource id>``
    carries ids and is the usual one; ``ui://<package name>/<resource name>``
    carries names -- measured on the Plant project, 13 of them, and the component
    holding ``ui://Items/herotype1`` is placed 184 times, so reading only the id
    form reported a broken reference for every placement.
    """
    if not url:
        return None
    known = frozenset(package.id for package in reading.project.packages)
    split = reader.parse_ui_url(url, known)
    if split is not None:
        package_id, resource_id = split
        for package in reading.project.packages:
            if package.id == package_id:
                resource = _lookup(package, resource_id)
                return (package, resource) if resource is not None else None
        return None
    return _named_url_resource(reading, url)


def _named_url_resource(
    reading: reader.Reading, url: str
) -> tuple[model.Package, model.Resource] | None:
    """The package and resource a ``ui://<package name>/<resource name>`` url names."""
    body = url.split("://", 1)[-1]
    package_name, _, resource_name = body.partition("/")
    if not package_name or not resource_name:
        return None
    for package in reading.project.packages:
        if package_name not in (package.name, package.dir):
            continue
        for resource in package.resources:
            stem = resource.name.rsplit(".", 1)[0]
            if stem == resource_name:
                return (package, resource)
    return None


def _loader_picture(
    reading: reader.Reading, node: model.DisplayObject, findings: Findings
) -> tuple[model.Package, model.Resource] | None:
    """The picture a loader shows: the resource its ``url`` names.

    A loader with no url is filled at run time, so there is nothing to draw and
    nothing is missing -- it is a placeholder, and counted as one.  A url that
    names something this walk cannot draw at all (a font, say) is a different case
    and is counted as the gap it is.
    """
    url = node.attrs.get("url")
    if not url:
        # Nothing to draw and nothing lost: the plan counts it as a placeholder.
        return None
    found = _url_resource(reading, url)
    if found is None:
        findings._bump(findings.undrawn, f"loader: url 指不到资源 {url}")
        return None
    if found[1].kind not in ("image", "movieclip", "component"):
        findings._bump(findings.undrawn, f"loader: url 指向 {found[1].kind}")
        return None
    return found


@dataclass(frozen=True)
class _Loading:
    """What a loader holds: a picture, a component's layers, or nothing."""

    package: model.Package
    resource: model.Resource | None = None
    component: model.Component | None = None
    children: tuple[Placed, ...] = ()
    placeholder: bool = False


def _load(
    reading: reader.Reading,
    node: model.DisplayObject,
    package: model.Package,
    rect: Rect,
    scale: float,
    clip: Rect | None,
    findings: Findings,
) -> _Loading:
    """A loader as the thing it shows, placed at *rect*.

    A loader may hold an image or a whole component -- 87 of the Plant project's
    loaders name one -- so the component's display tree is placed the way a list
    places its template.  With no url there is nothing to show and nothing lost,
    which the plan counts as a placeholder rather than a gap.
    """
    found = _loader_picture(reading, node, findings)
    if found is None:
        return _Loading(package=package, placeholder=not node.attrs.get("url"))
    owner, resource = found
    template = _lookup_component(owner, resource.id)
    if template is None:
        return _Loading(package=owner, resource=resource)
    return _Loading(
        package=owner,
        resource=resource,
        component=template,
        children=_place_list(
            reading,
            template.display,
            owner,
            origin=(rect.x, rect.y),
            scale=scale,
            clip=clip,
            findings=findings,
            controllers=_controller_map(template),
        ),
    )


def _place_items(
    reading: reader.Reading,
    node: model.DisplayObject,
    package: model.Package,
    rect: Rect,
    scale: float,
    clip: Rect | None,
    findings: Findings,
) -> tuple[Placed, ...]:
    """One placed template per ``<item>``, stacked the way the list lays them out.

    A list draws the template ``defaultItem`` names once per item, with the
    item's own picture in the template's ``icon`` and its words in ``title`` --
    what the editor's item renderer does at run time, and therefore what a still
    image of the screen has to show to look like the game.
    """
    if not node.items:
        # An empty list shows nothing; the plan counts it as a placeholder.
        return ()
    found = _url_resource(reading, node.attrs.get("defaultItem"))
    if found is None:
        findings._bump(findings.undrawn, "list: 没有 defaultItem，不知道每行画什么")
        return ()
    template_package, resource = found
    template = _lookup_component(template_package, resource.id)
    if template is None:
        findings._bump(findings.missing_component, resource.id)
        return ()
    layout = node.attrs.get("layout") or "column"
    origins = _origins(node, template, layout, rect, len(node.items))
    if origins is None:
        findings._bump(findings.undrawn, f"list: layout={layout} 需要逐项排版")
        return ()
    inner = clip
    if node.attrs.get("overflow") in ("hidden", "scroll"):
        inner = rect if clip is None else (clip.intersect(rect) or rect)
    placed: list[Placed] = []
    for index, item in enumerate(node.items):
        origin = origins[index]
        display = _filled(
            template.display, item.attrs.get("icon"), item.attrs.get("title")
        )
        placed.append(
            Placed(
                node=model.DisplayObject(
                    tag="component", id=f"{node.id}item{index}", name=f"item{index + 1}"
                ),
                rect=Rect(
                    round(origin[0]),
                    round(origin[1]),
                    round(template.size[0] * scale),
                    round(template.size[1] * scale),
                ),
                package_id=template_package.id,
                component=template,
                clip=inner,
                children=_place_list(
                    reading,
                    display,
                    template_package,
                    origin=origin,
                    scale=scale,
                    clip=inner,
                    findings=findings,
                    controllers=_controller_map(template),
                ),
            )
        )
    return tuple(placed)


def _origins(
    node: model.DisplayObject,
    template: model.Component,
    layout: str,
    rect: Rect,
    count: int,
) -> list[tuple[float, float]] | None:
    """Where each item's top-left sits, in the component's own pixels.

    ``None`` when the layout is one this walk does not lay out; the caller counts
    that, so an unsupported list is stated rather than drawn in the wrong place.
    """
    if layout == "row":
        return [
            (rect.x + (_gap(node, "columnGap") + template.size[0]) * index, rect.y)
            for index in range(count)
        ]
    if layout == "column":
        return [
            (rect.x, rect.y + (_gap(node, "lineGap") + template.size[1]) * index)
            for index in range(count)
        ]
    if layout not in FLOW_LIST_LAYOUTS:
        return None
    left, top, right, _bottom = _margins(node)
    along_x = layout == "flow_hz"
    step_x = template.size[0] + _gap(node, "columnGap")
    step_y = template.size[1] + _gap(node, "lineGap")
    room = (rect.width - left - right) if along_x else rect.height
    per_line = _per_line(node, template, layout, room)
    origins: list[tuple[float, float]] = []
    for index in range(count):
        first, second = divmod(index, per_line)
        column, line = (second, first) if along_x else (first, second)
        origins.append((rect.x + left + step_x * column, rect.y + top + step_y * line))
    return origins


def _per_line(
    node: model.DisplayObject,
    template: model.Component,
    layout: str,
    room: float,
) -> int:
    """How many items fit on one line before the layout wraps.

    The editor lets a list declare the count; when it does not, the line holds as
    many items as the free space takes, the gap between them included.
    """
    declared = _gap(node, "lineItemCount")
    if declared >= 1:
        return int(declared)
    along_x = layout == "flow_hz"
    size = template.size[0] if along_x else template.size[1]
    gap = _gap(node, "columnGap") if along_x else _gap(node, "lineGap")
    if size <= 0:
        return 1
    return max(1, int((room + gap) // (size + gap)))


def _margins(node: model.DisplayObject) -> tuple[float, float, float, float]:
    """The list's inner margin as (left, top, right, bottom).

    The editor writes top,bottom,left,right -- the order FairyGUI's ``Margin``
    parses -- so it is reordered here once rather than at every use.
    """
    raw = node.attrs.get("margin")
    if not raw:
        return (0.0, 0.0, 0.0, 0.0)
    try:
        values = [float(part) for part in raw.split(",")]
    except ValueError:
        return (0.0, 0.0, 0.0, 0.0)
    values += [0.0] * (4 - len(values))
    top, bottom, left, right = values[:4]
    return (left, top, right, bottom)


def _gap(node: model.DisplayObject, name: str) -> float:
    try:
        return float(node.attrs.get(name, "0"))
    except ValueError:
        return 0.0


def _filled(
    display: tuple[model.DisplayObject, ...], icon: str | None, caption: str | None
) -> tuple[model.DisplayObject, ...]:
    """The template's display list with one item's picture and words filled in."""
    out: list[model.DisplayObject] = []
    for child in display:
        filled = child
        if icon and child.tag == "loader" and child.name == ITEM_PICTURE:
            filled = replace(filled, attrs={**child.attrs, "url": icon})
        elif (
            caption is not None
            and child.tag in ("text", "richtext")
            and child.name == ITEM_CAPTION
        ):
            filled = replace(filled, attrs={**child.attrs, "text": caption})
        if filled.children:
            filled = replace(
                filled, children=_filled(filled.children, icon, caption)
            )
        out.append(filled)
    return tuple(out)


def _component_scale(
    node: model.DisplayObject, component: model.Component, findings: Findings
) -> float:
    """How much a placement stretches the component it instantiates."""
    if node.size is None or component.size[0] == 0 or component.size[1] == 0:
        return 1.0
    by_width = node.size[0] / component.size[0]
    by_height = node.size[1] / component.size[1]
    if abs(by_width - by_height) > 0.01:
        # A non-uniform placement stretches one axis only; drawing it with a
        # single factor would be wrong either way, so the difference is counted
        # and the width ratio is used.
        findings._bump(
            findings.unsupported_attribute, "component:stretched-on-one-axis"
        )
    return by_width or by_height


def _visible_on_selected_page(
    node: model.DisplayObject, controllers: dict[str, str], findings: Findings
) -> bool:
    """Whether this element is on the page the still image shows.

    Two switches decide it, and both are the source saying "not here": the
    ``visible`` attribute the designer set, and a ``gearDisplay`` that puts the
    element on a page other than the selected one.
    """
    visible = node.attrs.get("visible") != "false"
    elsewhere = False
    for gear in node.gears:
        if gear.tag not in ("gearDisplay", "gearDisplay2"):
            continue
        selected = controllers.get(gear.controller)
        if selected is None:
            continue
        pages = {page for page in gear.pages.split(",") if page}
        if pages and selected not in pages:
            elsewhere = True
    if elsewhere:
        findings.hidden_by_gear += 1
    return visible and not elsewhere


def _lookup(package: model.Package, resource_id: str) -> model.Resource | None:
    for resource in package.resources:
        if resource.id == resource_id:
            return resource
    return None


def _home(
    reading: reader.Reading, node: model.DisplayObject, package: model.Package
) -> model.Package:
    """The package *node*'s ``src`` belongs to.

    A shared-library instance carries ``pkg`` -- the id of the package that owns
    what it names -- and the forward direction writes exactly that shape, so
    looking only in the placing package loses the whole subtree of a component
    used by more than one screen.  An unknown id falls back to the placing
    package so the miss is counted by id rather than raised.
    """
    target = node.attrs.get("pkg")
    if not target or target == package.id:
        return package
    for candidate in reading.project.packages:
        if candidate.id == target:
            return candidate
    return package


def _lookup_component(
    package: model.Package, resource_id: str
) -> model.Component | None:
    resource = _lookup(package, resource_id)
    if resource is None:
        return None
    for component in package.components:
        if component.name == resource.name:
            return component
    return None


def _resolve_resource(
    node: model.DisplayObject, package: model.Package, findings: Findings
) -> model.Resource | None:
    if node.src is None:
        return None
    resource = _lookup(package, node.src)
    if resource is None:
        findings._bump(findings.missing_resource, node.src)
    return resource


def _resolve_component(
    node: model.DisplayObject, package: model.Package, findings: Findings
) -> model.Component | None:
    if node.src is None:
        return None
    component = _lookup_component(package, node.src)
    if component is None:
        findings._bump(findings.missing_component, node.src)
    return component
