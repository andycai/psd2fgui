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

from dataclasses import dataclass, field

from PIL import Image

from psd2ui.fgui_read import model, reader

#: Display tags that draw a picture from a package resource.
PICTURE_TAGS = frozenset({"image", "movieclip", "jta"})

#: Display tags this walk can place but no writer draws, with the reason recorded
#: once.  They are still walked so their count is reportable.  What *can* be
#: drawn belongs to :mod:`psd2ui.fgui_read.plan`, which is the module that knows
#: whether text is a picture or a type layer.
UNDRAWN_TAGS: dict[str, str] = {
    "list": "列表与 item 模板属于后续切片",
    "loader": "动态加载图属于后续切片",
}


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

    for name in ("rotation", "pivot", "skew", "anchor", "flip", "fillMethod"):
        if node.attrs.get(name) not in (None, "0", "false"):
            findings._bump(findings.unsupported_attribute, name)

    visible = _visible_on_selected_page(node, controllers, findings)
    override = (overrides or {}).get(node.name) if node.tag in ("text", "richtext") else None
    children: tuple[Placed, ...] = ()
    component: model.Component | None = None
    resource: model.Resource | None = None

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
    elif node.tag in PICTURE_TAGS:
        resource = _resolve_resource(node, home, findings)


    return Placed(
        node=node,
        rect=rect,
        package_id=package.id,
        resource=resource,
        component=component,
        visible=visible,
        clip=clip,
        override=override,
        children=children,
    )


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
    """Whether a gear keeps this element on the page the still image shows."""
    visible = True
    for gear in node.gears:
        if gear.tag not in ("gearDisplay", "gearDisplay2"):
            continue
        selected = controllers.get(gear.controller)
        if selected is None:
            continue
        pages = {page for page in gear.pages.split(",") if page}
        if pages and selected not in pages:
            visible = False
    if not visible:
        findings.hidden_by_gear += 1
    return visible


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
