"""What one FairyGUI editor project is, after it has been read.

A plain data shape: no psd-tools objects, no XML nodes, no paths that only make
sense next to the file they came from.  The PSD writer and the report both work
from these records, so everything the editor said is preserved here even when a
later stage has no use for it yet -- a reader that keeps only what the first
consumer needs has to be reopened the moment a second consumer appears.

Two deliberate omissions, both structural rather than accidental:

* **no pixels.**  A resource record names the file that holds the picture; the
  writer loads it when it draws.  Carrying images here would make a project of
  235 components hold every bitmap in memory at once.
* **no resolved geometry.**  ``xy``/``size`` are recorded as the editor wrote
  them, and what they mean (a size may be absent for a text object that sizes
  itself) is the writer's judgement, made where the reader can still see the
  element.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Resource:
    """One entry of a package's resource table.

    ``kind`` is the editor's tag name (``image``, ``component``, ``font``,
    ``movieclip``, ``sound``, ``swf``), kept verbatim so an unknown kind is
    visible instead of collapsing into "other".
    """

    id: str
    name: str
    path: str
    kind: str
    exported: bool = False
    #: Nine-slice grid as the editor stores it (``x,y,width,height`` on the image).
    scale9grid: str | None = None
    scale: str | None = None
    #: Extra attributes the kind declares but no stage consumes yet.
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def file_name(self) -> str:
        """The file this resource lives in, relative to the package directory."""
        return self.path.lstrip("/") + self.name


@dataclass(frozen=True)
class Controller:
    """A controller and the page it selects, which is what a still PSD shows."""

    name: str
    pages: str
    selected: str | None = None

    @property
    def page_ids(self) -> list[str]:
        """Page ids in declaration order (``0,up,1,down`` -> ``["0", "1"]``)."""
        parts = [p for p in self.pages.split(",") if p != ""]
        return parts[0::2]

    @property
    def page_names(self) -> list[str]:
        parts = [p for p in self.pages.split(",") if p != ""]
        return parts[1::2]

    @property
    def selected_page(self) -> str | None:
        """The selected page id, defaulting to the first page as the editor does."""
        if self.selected is not None:
            return self.selected
        ids = self.page_ids
        return ids[0] if ids else None


@dataclass(frozen=True)
class Gear:
    """A ``gear*`` binding: which controller pages an element belongs to."""

    tag: str
    controller: str
    pages: str
    values: str | None = None
    default: str | None = None
    extra: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Item:
    """A list/combobox/transition item, kept verbatim as name/value pairs."""

    attrs: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class DisplayObject:
    """One child of a display list, containing its own children if it has any."""

    tag: str
    id: str
    name: str
    xy: tuple[int, int] | None = None
    size: tuple[int, int] | None = None
    src: str | None = None
    #: Raw attributes that are not structural, in the editor's own spelling.
    attrs: dict[str, str] = field(default_factory=dict)
    #: An instance-level override, e.g. ``<Button title="Popup Menu"/>`` inside a
    #: placed component.  It is how the editor stores the caption a *placement*
    #: shows, so dropping it would lose text the screen visibly renders.
    extension: Extension | None = None
    gears: tuple[Gear, ...] = ()
    relations: tuple[dict[str, str], ...] = ()
    items: tuple[Item, ...] = ()
    children: tuple[DisplayObject, ...] = ()


@dataclass(frozen=True)
class Extension:
    """The control extension on a component root (``<Button/>`` and friends)."""

    tag: str
    attrs: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Component:
    """One component description: the file ``<package>/<path>/<name>.xml``."""

    package: str
    name: str
    size: tuple[int, int]
    display: tuple[DisplayObject, ...] = ()
    controllers: tuple[Controller, ...] = ()
    extension: Extension | None = None
    transitions: tuple[dict[str, str], ...] = ()
    #: Component-root attributes the writer may need (``overflow``, ``mask``, ...).
    attrs: dict[str, str] = field(default_factory=dict)
    #: Component-root children that are neither display, controller nor extension.
    gears: tuple[Gear, ...] = ()
    relations: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True)
class Package:
    """One package directory: its resource table and its components."""

    id: str
    name: str
    #: Directory name under ``assets/`` -- the package id and the directory need
    #: not agree, so both are kept rather than one derived from the other.
    dir: str = ""
    resources: tuple[Resource, ...] = ()
    components: tuple[Component, ...] = ()
    attrs: dict[str, str] = field(default_factory=dict)
    publish: dict[str, str] = field(default_factory=dict)
    atlases: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True)
class Project:
    """A whole editor project: ``<root>.fairy`` plus the packages beside it."""

    id: str
    kind: str
    version: str
    root: str
    packages: tuple[Package, ...] = ()
    settings: dict[str, object] = field(default_factory=dict)

    def package(self, name: str) -> Package | None:
        """The package with that name, or None.

        A project holds one package per source document and per component group
        (docs/psd-spec.md §2.7), so a caller that means a particular one has to
        name it -- positional access silently picks whichever sorts first.
        """
        for package in self.packages:
            if package.name == name:
                return package
        return None

    def resource(self, package_id: str, resource_id: str) -> Resource | None:
        for package in self.packages:
            if package.id != package_id:
                continue
            for res in package.resources:
                if res.id == resource_id:
                    return res
        return None
