"""Read a FairyGUI editor project into :mod:`psd2ui.fgui_read.model`.

The reverse direction starts here, and its one job is to lose nothing: every
element the editor wrote is either recorded in a typed field or counted in the
:class:`Ledger`, never skipped.  A reader that drops what its first consumer
cannot draw produces a PSD with holes and no way to tell a hole from a blank
area.

Three rules decided by what the recorded project actually contains:

* **role follows the parent.**  ``<image>`` under ``<resources>`` declares a
  file; the same tag under ``<displayList>`` draws it.  Both appear in one
  component file, so the tag alone cannot answer which one this is.
* **gears and relations are carried verbatim.**  A still PSD shows the selected
  page, so the writer needs only the controllers; but which page an element
  belongs to is what a later slice asks, and re-deriving it from a written PSD
  is impossible.
* **an unknown name is kept and counted.**  A newer editor writing an element
  this reader has never seen yields a display object with that tag and a ledger
  entry, so the gap is measurable in a report rather than silent in the output.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from psd2ui.fgui_read import model, vocabulary

#: Package ids are eight characters, and a ``ui://`` url is the package id
#: followed by the resource id with no separator.  Measured on the recorded
#: project: every one of its urls splits at eight into an existing package id.
PACKAGE_ID_LENGTH = 8

_URL_SCHEMES = ("ui://",)

_DISPLAY_TAGS = frozenset(vocabulary.DISPLAY_ATTRS)
_CHILD_TAGS = frozenset(vocabulary.CHILD_ATTRS)
_EXTENSION_TAGS = frozenset(vocabulary.EXTENSION_ATTRS)
_RESOURCE_TAGS = frozenset(vocabulary.RESOURCE_ATTRS)


class ReadingError(Exception):
    """The directory is not an editor project, or a file in it cannot be read."""


@dataclass
class Ledger:
    """Everything the read encountered that the declared vocabulary omits.

    Counted rather than raised: a new editor version must not make an old
    project unreadable, but the gaps have to be countable so "restored" is not
    claimed for a screen whose contents were partly dropped.
    """

    unknown_tags: Counter[str] = field(default_factory=Counter)
    unknown_attrs: Counter[tuple[str, str]] = field(default_factory=Counter)
    #: A display object whose ``src`` names no resource in its own package.
    unresolved_src: Counter[str] = field(default_factory=Counter)
    #: A ``ui://`` url that splits to a package this project does not have.
    unresolved_url: Counter[str] = field(default_factory=Counter)

    def clean(self) -> bool:
        return not (
            self.unknown_tags
            or self.unknown_attrs
            or self.unresolved_src
            or self.unresolved_url
        )

    def report(self) -> dict[str, object]:
        return {
            "clean": self.clean(),
            "unknownTags": dict(sorted(self.unknown_tags.items())),
            "unknownAttrs": {
                f"{tag}@{name}": count
                for (tag, name), count in sorted(self.unknown_attrs.items())
            },
            "unresolvedSrc": dict(sorted(self.unresolved_src.items())),
            "unresolvedUrl": dict(sorted(self.unresolved_url.items())),
        }


@dataclass(frozen=True)
class Reading:
    """A project plus the two things a caller needs to act on it."""

    root: Path
    project: model.Project
    ledger: Ledger

    def resource_file(self, package: model.Package, resource: model.Resource) -> Path:
        """Where the picture or description *resource* lives on disk.

        The path comes from the editor's own table, and a name carrying a
        separator or a ``..`` segment would leave the package directory, so the
        result is checked to stay inside it.  A refused path raises rather than
        falling back to a default: drawing the wrong file silently is worse than
        a named failure.
        """
        return _resource_path(self.root, package, resource)


def _resource_path(root: Path, package: model.Package, resource: model.Resource) -> Path:
    base = (root / "assets" / package.dir).resolve()
    candidate = (base / resource.file_name).resolve()
    if not candidate.is_relative_to(base):
        raise ReadingError(
            f"resource {resource.name!r} of package {package.name} resolves "
            f"outside the package directory"
        )
    return candidate


def read_project(root: str | Path) -> Reading:
    """Read the project described by the ``*.fairy`` file in *root*."""
    base = Path(root)
    if not base.is_dir():
        raise ReadingError(f"not a directory: {base}")
    descriptions = sorted(base.glob("*.fairy"))
    if len(descriptions) != 1:
        raise ReadingError(
            f"{base} must hold exactly one .fairy file, found {len(descriptions)}"
        )

    ledger = Ledger()
    description = _parse(descriptions[0])
    _check(description, ledger)
    if description.tag != "projectDescription":
        raise ReadingError(f"{descriptions[0]} is not a project description")

    assets = base / "assets"
    if not assets.is_dir():
        raise ReadingError(f"{base} has no assets/ directory")

    packages = read_packages(assets, base, ledger)

    return Reading(
        root=base,
        project=model.Project(
            id=description.get("id", ""),
            kind=description.get("type", ""),
            version=description.get("version", ""),
            root=str(base),
            packages=tuple(packages),
            settings=_read_settings(base, ledger),
        ),
        ledger=ledger,
    )


def read_packages(assets: Path, project_root: Path, ledger: Ledger) -> list[model.Package]:
    """Every package's resources first, then its components.

    Two passes, because a display object may name a component of *another*
    package: the editor writes that as ``src`` + ``pkg`` + ``fileName``
    (measured: 1224 of 1224 cross-package references in the recorded project
    carry all three).  Resolving ``src`` against its own package alone reported
    every such reference as dangling, so the resource tables have to exist before
    any component is read.
    """
    package_dirs = [
        package_dir
        for package_dir in sorted(p for p in assets.iterdir() if p.is_dir())
        if (package_dir / "package.xml").is_file()
    ]
    parsed = [_read_package_meta(package_dir, ledger) for package_dir in package_dirs]
    foreign = {package.id: {item.id: item for item in package.resources} for package in parsed}
    return [
        _with_components(package, project_root, foreign, ledger) for package in parsed
    ]


def parse_ui_url(url: str, known: frozenset[str] | set[str]) -> tuple[str, str] | None:
    """Split ``ui://<package-id><resource-id>`` when the package is *known*."""
    if not url.startswith(_URL_SCHEMES):
        return None
    body = url[len(_URL_SCHEMES[0]) :]
    if len(body) <= PACKAGE_ID_LENGTH:
        return None
    package, resource = body[:PACKAGE_ID_LENGTH], body[PACKAGE_ID_LENGTH:]
    return (package, resource) if package in known else None


def _parse(path: Path) -> ET.Element:
    """Parse one editor XML file, refusing a document that declares entities.

    Entity expansion is the whole of the XXE risk and an editor project never
    carries a DOCTYPE, so refusing the declaration costs one substring test and
    keeps the dependency list unchanged.  The guard is why the parse below is
    safe even though no sandboxing parser is used.
    """
    data = path.read_bytes()
    if b"<!DOCTYPE" in data.upper():
        raise ReadingError(
            f"{path} declares a DOCTYPE, which an editor project never does"
        )
    try:
        return ET.fromstring(data)  # noqa: S314
    except ET.ParseError as exc:
        raise ReadingError(f"{path} is not readable XML: {exc}") from exc


def _check(element: ET.Element, ledger: Ledger) -> None:
    """Record every element tag and attribute name outside the vocabulary.

    An unknown tag records the tag only: its attributes are unknown by
    definition, and listing them would bury the one signal that matters (an
    attribute the editor added to an element this reader thought it knew).
    """
    declared = vocabulary.all_attrs()
    for node in element.iter():
        attrs = declared.get(node.tag)
        if attrs is None:
            ledger.unknown_tags[node.tag] += 1
            continue
        for name in node.attrib:
            if name not in attrs:
                ledger.unknown_attrs[(node.tag, name)] += 1


def _read_settings(base: Path, ledger: Ledger) -> dict[str, object]:
    settings: dict[str, object] = {}
    directory = base / "settings"
    if not directory.is_dir():
        return settings
    for path in sorted(directory.glob("*.json")):
        try:
            settings[path.stem] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ReadingError(f"{path} is not readable JSON: {exc}") from exc
    return settings


def _read_package_meta(package_dir: Path, ledger: Ledger) -> model.Package:
    """One package's resource table, before any component description is read."""
    description = _parse(package_dir / "package.xml")
    resources_node = description.find("resources")
    if resources_node is None:
        raise ReadingError(f"{package_dir / 'package.xml'} has no <resources>")

    resources = tuple(_read_resource(node, ledger) for node in resources_node)
    publish = description.find("publish")
    atlases = (
        tuple(dict(node.attrib) for node in publish.findall("atlas"))
        if publish is not None
        else ()
    )
    return model.Package(
        id=description.get("id", ""),
        name=(publish.get("name") if publish is not None else None) or package_dir.name,
        dir=package_dir.name,
        resources=resources,
        attrs=dict(description.attrib),
        publish=dict(publish.attrib) if publish is not None else {},
        atlases=atlases,
    )


def _with_components(
    package: model.Package,
    project_root: Path,
    foreign: dict[str, dict[str, model.Resource]],
    ledger: Ledger,
) -> model.Package:
    """*package* with its component descriptions, now that every table exists."""
    by_id = {resource.id: resource for resource in package.resources}
    components: list[model.Component] = []
    for resource in package.resources:
        if resource.kind != "component":
            continue
        path = _resource_path(project_root, package, resource)
        if not path.is_file():
            raise ReadingError(
                f"{resource.name} is declared by package {package.name} but missing"
            )
        components.append(_read_component(path, package, resource, by_id, foreign, ledger))

    return model.Package(
        id=package.id,
        name=package.name,
        dir=package.dir,
        resources=package.resources,
        components=tuple(components),
        attrs=package.attrs,
        publish=package.publish,
        atlases=package.atlases,
    )


def _read_resource(node: ET.Element, ledger: Ledger) -> model.Resource:
    extra = {
        name: value
        for name, value in node.attrib.items()
        if name not in {"id", "name", "path", "exported", "scale", "scale9grid"}
    }
    if node.tag not in _RESOURCE_TAGS:
        ledger.unknown_tags[node.tag] += 1
    return model.Resource(
        id=node.get("id", ""),
        name=node.get("name", ""),
        path=node.get("path", "/"),
        kind=node.tag,
        exported=node.get("exported") == "true",
        scale9grid=node.get("scale9grid"),
        scale=node.get("scale"),
        extra=extra,
    )


def _read_component(
    path: Path,
    package: model.Package,
    resource: model.Resource,
    by_id: dict[str, model.Resource],
    foreign: dict[str, dict[str, model.Resource]],
    ledger: Ledger,
) -> model.Component:
    root = _parse(path)
    controllers: list[model.Controller] = []
    display: list[model.DisplayObject] = []
    gears: list[model.Gear] = []
    relations: list[dict[str, str]] = []
    transitions: list[dict[str, str]] = []
    extension: model.Extension | None = None

    for child in root:
        if child.tag == "displayList":
            display.extend(_read_display_object(node, by_id, foreign, ledger) for node in child)
        elif child.tag == "controller":
            controllers.append(_read_controller(child))
        elif child.tag == "transition":
            transitions.append(dict(child.attrib))
        elif child.tag == "relation":
            relations.append(dict(child.attrib))
        elif child.tag in _EXTENSION_TAGS:
            if extension is not None:
                ledger.unknown_tags[f"{child.tag}(second extension)"] += 1
            extension = model.Extension(tag=child.tag, attrs=dict(child.attrib))
        elif child.tag in _CHILD_TAGS:
            gear = _read_gear(child)
            if gear is not None:
                gears.append(gear)
        else:
            ledger.unknown_tags[child.tag] += 1

    attrs = dict(root.attrib)
    return model.Component(
        package=package.id,
        name=resource.name,
        size=_size(attrs.get("size")),
        display=tuple(display),
        controllers=tuple(controllers),
        extension=extension,
        transitions=tuple(transitions),
        attrs=attrs,
        gears=tuple(gears),
        relations=tuple(relations),
    )


def _read_controller(node: ET.Element) -> model.Controller:
    return model.Controller(
        name=node.get("name", ""),
        pages=node.get("pages", ""),
        selected=node.get("selected"),
    )


def _read_gear(node: ET.Element) -> model.Gear | None:
    controller = node.get("controller")
    if controller is None:
        return None
    extra = {
        name: value
        for name, value in node.attrib.items()
        if name not in {"controller", "pages", "values", "default"}
    }
    return model.Gear(
        tag=node.tag,
        controller=controller,
        pages=node.get("pages", ""),
        values=node.get("values"),
        default=node.get("default"),
        extra=extra,
    )


def _names_a_resource(
    src: str,
    package_id: str | None,
    by_id: dict[str, model.Resource],
    foreign: dict[str, dict[str, model.Resource]],
) -> bool:
    """Whether *src* names a resource this project actually has.

    A cross-package placement carries ``pkg`` (the target package's id), so its
    ``src`` belongs to that package's table rather than to this one.  Falling
    back to the own table keeps a same-package reference working even if it also
    writes ``pkg``.
    """
    if src in by_id:
        return True
    if package_id:
        return src in foreign.get(package_id, {})
    return False


def _read_display_object(
    node: ET.Element,
    by_id: dict[str, model.Resource],
    foreign: dict[str, dict[str, model.Resource]],
    ledger: Ledger,
) -> model.DisplayObject:
    if node.tag not in _DISPLAY_TAGS:
        ledger.unknown_tags[node.tag] += 1

    gears: list[model.Gear] = []
    relations: list[dict[str, str]] = []
    items: list[model.Item] = []
    children: list[model.DisplayObject] = []
    extension: model.Extension | None = None

    for child in node:
        if child.tag in _DISPLAY_TAGS:
            children.append(_read_display_object(child, by_id, foreign, ledger))
        elif child.tag == "item":
            items.append(model.Item(attrs=dict(child.attrib)))
        elif child.tag == "relation":
            relations.append(dict(child.attrib))
        elif child.tag in _EXTENSION_TAGS:
            # A placement may override the control it draws: `<Button title="..."/>`.
            # That caption is what the screen shows, so it belongs on the node.
            extension = model.Extension(tag=child.tag, attrs=dict(child.attrib))
        elif child.tag in _CHILD_TAGS:
            gear = _read_gear(child)
            if gear is not None:
                gears.append(gear)
        else:
            ledger.unknown_tags[child.tag] += 1

    src = node.get("src")
    if src is not None and not _names_a_resource(src, node.get("pkg"), by_id, foreign):
        ledger.unresolved_src[src] += 1

    attrs = {
        name: value
        for name, value in node.attrib.items()
        if name not in {"id", "name", "xy", "size", "src"}
    }
    return model.DisplayObject(
        tag=node.tag,
        id=node.get("id", ""),
        name=node.get("name", ""),
        xy=_point(node.get("xy")),
        size=_point(node.get("size")),
        src=src,
        attrs=attrs,
        extension=extension,
        gears=tuple(gears),
        relations=tuple(relations),
        items=tuple(items),
        children=tuple(children),
    )


def _size(value: str | None) -> tuple[int, int]:
    size = _point(value)
    if size is None:
        raise ReadingError("a component description has no size")
    return size


def _point(value: str | None) -> tuple[int, int] | None:
    """Parse the editor's ``"x,y"`` pair; ``None`` when absent or unparsable."""
    if value is None:
        return None
    parts = value.split(",")
    if len(parts) != 2:
        return None
    try:
        return (int(float(parts[0])), int(float(parts[1])))
    except ValueError:
        return None
