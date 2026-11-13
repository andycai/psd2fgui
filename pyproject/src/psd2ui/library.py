"""The library: one PSD per module, one group per component.

A screen links a component, and Photoshop's link unit is a *file*, so every
component a screen may link has to exist as a file.  Those files are generated
from library PSDs (:mod:`psd2ui`'s exporter), never hand-maintained: the artist
edits one kit PSD per module and the component files are derived from it.

This module owns two things and nothing else:

* **What counts as a component here.**  One rule, stated once, so the exporter
  and every reader agree: a component is a *group or a smart object* that is a
  *direct child of the package group* (a ``#lib`` group).  A smart object counts
  because a kit's component is routinely one: measured on this repository's
  ``art/library/通用按钮库.psd`` (six of six) and ``art/library/Shared.psb`` (one of one).  A
  document that declares no ``#lib`` group is still checkable as a whole, and
  then a single wrapper group whose children are all groups is transparent --
  that is the one legacy shape kept, so an unmarked kit keeps listing
  ``btn_common_ck_1`` rather than ``UICommon``.
* **What a component declares.**  States (``@up``/``@down``/...) and slots
  (``#slot=title``) are read from the component's contents: a group's children,
  or a smart object's *internal* document.  The distinction matters because a
  smart object has no children of its own; measured on ``art/library/Shared.psb``, whose
  ``Button`` keeps ``底图@up`` and ``#slot=title`` inside.
* **The index.**  Component id to package, file, states, slots and size, so a
  reader does not have to open every kit to answer "does this id exist, and which
  package owns it".  Refreshed by :func:`write`, read by :func:`load`.

A package is a ``#lib`` group: ``Common #lib`` on a group makes everything
below it belong to package ``Common``, wherever the PSD file sits.  A PSD may
declare several library packages; the index walks each one.  Link targets may
live anywhere the project can read, so the index and a screen's link agree on
ownership through the marker rather than through a directory name.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from psd2ui.ir import serialize
from psd2ui.uiir import markers

SCHEMA = "psd2ui.library/1"
INDEX_NAME = "index.json"

#: A kit may be saved as either; Photoshop writes ``.psb`` for a document above
#: 30000 pixels on a side and artists do save kits that way (this repository's
#: ``art/library/Shared.psb`` is one), so refusing it would silently skip real kits.
KIT_SUFFIXES = (".psd", ".psb")

#: Marker that names the slot a layer fills on a component instance.
SLOT_MARKER = "slot"

#: The states a component of the button family is expected to carry.  Only used
#: to report a gap; a component with fewer is still usable.
BUTTON_STATES = ("up", "over", "down", "selected", "disabled")



#: Layers are psd-tools objects (``name``, ``kind``, ``bbox``, ``is_group()`` and
#: iteration over children).  They are annotated as ``Any`` rather than behind a
#: Protocol: psd-tools exposes those as read-only properties, which a Protocol
#: with mutable attributes cannot express, and the two lint rules covering
#: protocol method bodies here are mutually exclusive.
Layer = Any


@dataclass(frozen=True)
class ComponentEntry:
    """One component a screen may link."""

    id: str
    package: str
    file: str
    states: tuple[str, ...]
    slots: tuple[str, ...]
    size: tuple[int, int]
    #: The smart object that *defines* this component, inside its kit.  Empty for
    #: a component drawn as a group: a group has no object to point at.
    uid: str = ""
    #: SHA-256 of the object's payload.  This is what survives a copy, and a copy
    #: is how an artist puts one component into a screen -- Photoshop assigns the
    #: copy a *new* smart-object uuid (measured), so the uuid cannot bridge the
    #: two documents and the bytes can: measured byte-identical between a kit's
    #: object and its copy.
    content_hash: str = ""

    @property
    def bridged(self) -> bool:
        """Whether a copy of this component can be recognised as one."""
        return bool(self.content_hash)

    def payload(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "package": self.package,
            "file": self.file,
            "states": list(self.states),
            "slots": list(self.slots),
            "size": list(self.size),
        }
        # Written only when present: an index of group components keeps the shape
        # it had, so an older reader is not given a field it will ignore anyway.
        if self.uid:
            record["uid"] = self.uid
        if self.content_hash:
            record["content_hash"] = self.content_hash
        return record

    @property
    def missing_states(self) -> tuple[str, ...]:
        """Button states this component does not carry, in the documented order.

        A component that declares no ``@state`` layer at all is a still picture,
        not a broken button, so nothing is reported for it.
        """
        if not self.states:
            return ()
        return tuple(state for state in BUTTON_STATES if state not in self.states)


@dataclass(frozen=True)
class LibraryIndex:
    """Every component the library offers, plus what could not be indexed."""

    components: Mapping[str, ComponentEntry] = field(default_factory=dict)
    problems: tuple[str, ...] = ()

    def payload(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "components": {
                key: value.payload() for key, value in sorted(self.components.items())
            },
            "problems": list(self.problems),
        }

    def packages(self) -> tuple[str, ...]:
        return tuple(sorted({entry.package for entry in self.components.values()}))

    def by_content_hash(self) -> dict[str, ComponentEntry]:
        """Components keyed by the hash of the object that defines them.

        This is the table a screen resolves a *copied* component through.  A copy
        gets a new smart-object uuid (measured: Photoshop assigns one on
        cross-document copy) but keeps the payload bytes exactly, so the bytes are
        the only thing the two documents agree on.  Components drawn as groups
        have no payload and are absent here -- they are bridged by their file,
        which is the older path.
        """
        table: dict[str, ComponentEntry] = {}
        for key in sorted(self.components):
            entry = self.components[key]
            if entry.content_hash:
                table.setdefault(entry.content_hash, entry)
        return table

    def by_package(self) -> dict[str, list[str]]:
        grouped: dict[str, list[str]] = {}
        for entry in self.components.values():
            grouped.setdefault(entry.package, []).append(entry.id)
        return {name: sorted(ids) for name, ids in sorted(grouped.items())}


def _package_groups(
    layers: Sequence[Layer], *, inside: bool = False
) -> tuple[list[Layer], list[Layer]]:
    """The ``#lib`` packages in *layers*, and the markers that are inert.

    A package is any group carrying a package marker at any depth: the groups
    above it are working hierarchy.  A marked group is not searched further --
    its subtree belongs to it -- and a marker *inside* one is inert, the same
    rule the exporter applies, because two packages cannot own one subtree.
    Those inert markers are returned so the caller can say so instead of
    silently indexing less than the artist drew.  An interface package is not a
    finding here: this module indexes libraries, not screens.
    """
    found: list[Layer] = []
    inert: list[Layer] = []
    for layer in layers:
        if not layer.is_group():
            continue
        parsed = markers.parse(str(layer.name or ""))
        if not parsed.is_package_root:
            sub_found, sub_inert = _package_groups(list(layer), inside=inside)
            found.extend(sub_found)
            inert.extend(sub_inert)
            continue
        if inside:
            inert.append(layer)
        elif parsed.has("lib"):
            found.append(layer)
        sub_found, sub_inert = _package_groups(list(layer), inside=True)
        found.extend(sub_found)
        inert.extend(sub_inert)
    return found, inert


def lib_groups(layers: Sequence[Layer]) -> list[Layer]:
    """Every ``#lib`` package in *layers*, at any depth, in document order."""
    return _package_groups(layers)[0]


def document_root(layers: Sequence[Layer]) -> tuple[Layer | None, Sequence[Layer]]:
    """The wrapper group of a marker-less kit and the children that are components.

    Only used when a document declares no ``#lib`` group.  Inside a ``#lib``
    group the rule is the simple one (direct child layers are the components,
    group or smart object alike), because the marker already says where the
    package is.

    Two shapes are legal for a marker-less kit, and the difference is structural:

    * a **container** -- one top-level group whose children are themselves
      groups (``UICommon > Common > buttons``).  The container is transparent;
      its children are the components.
    * a **flat** kit -- the top-level groups are the components.  This covers a
      kit saved without a wrapper group, and a kit that holds one single
      component beside ordinary layers.

    Deciding by "exactly one top-level group" instead was wrong in a way a real
    kit showed: ``UICommon.psd`` holding one component group plus a Background
    pixel has exactly one group, so the component was taken for the root, its
    ``@up``/``@down`` layers were read as its children, and the kit indexed no
    components at all.  A container is therefore recognised by its *children*
    being groups, not by being alone.

    The rule lives here because the exporter and every reader must apply the same
    one, or "component" means two things.
    """
    containers = lib_groups(layers)
    if containers:
        return containers[0], list(containers[0])

    groups = [layer for layer in layers if layer.is_group()]
    if len(groups) == 1:
        root = groups[0]
        children = list(root)
        if all(child.is_group() for child in children):
            return root, children
    return None, list(layers)


def _is_component_candidate(layer: Layer) -> bool:
    """Whether *layer* can name a component: a group or a smart object.

    Measured (2026-11-08) on the kits in this repository: every component of
    ``art/library/通用按钮库.psd`` is a smart object, and the IR engine already
    produces six components from it.  A rule that accepted only groups indexed
    zero, so the index and the product disagreed about whether the kit had any
    component at all.
    """
    return layer.is_group() or str(getattr(layer, "kind", "")) == "smartobject"


def component_groups(layers: Sequence[Layer], *, container: bool = True) -> list[Layer]:
    """The layers that name a component, in document order.

    *container* is false when *layers* are the children of a ``#lib`` group: the
    marker already names the package, so its direct children are the components
    -- a group or a smart object, since a kit's component is routinely the latter
    -- and no wrapper is treated as transparent.
    """
    if container:
        _, children = document_root(layers)
    else:
        children = list(layers)
    return [
        layer
        for layer in children
        if _is_component_candidate(layer)
        and layer.name
        and not layer.name.startswith(".")
    ]


#: The two document signatures a smart object's contents can start with. Anything
#: else is a picture the artist embedded (measured: ``psd/new/按钮合集.psd`` embeds
#: PNGs named ``btn_common_10.png``), and a picture declares no states or slots.
_PSD_SIGNATURES = (b"8BPS", b"8BPB")


def _read_payload(layer: Layer) -> bytes | None:
    """The bytes a smart object holds, or None when they cannot be read."""
    so = getattr(layer, "smart_object", None)
    if so is None:
        return None
    try:
        with so.open() as handle:
            return handle.read()
    except Exception:  # noqa: BLE001 - an unreadable object is reported, not fatal
        return None


def _open_internal_layers(layer: Layer) -> Sequence[Layer] | None:
    """The layers inside a smart object, or None when it cannot be read.

    None rather than an exception: the component still has pixels (its own box),
    so it stays indexable; only what it declares is unknown, and the caller
    reports that instead of presenting it as a component that declares nothing.

    An object holding a *picture* returns no layers and no report: a PNG embedded
    as a smart object is a flattened component, and saying it could not be read
    would report a defect that is not there.
    """
    payload = _read_payload(layer)
    if payload is None:
        return None
    if payload[:4] not in _PSD_SIGNATURES:
        return ()
    try:
        import io

        from psd_tools import PSDImage

        return list(PSDImage.open(io.BytesIO(payload)))
    except Exception:  # noqa: BLE001 - an unreadable object is reported, not fatal
        return None


def payload_hash(layer: Layer) -> str:
    """SHA-256 of a smart object's payload, or ``""`` when it has none.

    This is the identity a *copy* keeps: the uuid is reassigned when Photoshop
    copies an object into another document (measured), so a screen's copy and the
    kit's original agree on the bytes and on nothing else.
    """
    payload = _read_payload(layer)
    if payload is None:
        return ""
    return hashlib.sha256(payload).hexdigest()


#: How deep a group fingerprint descends.  A component is meant to be a small
#: structure; a document-shaped subtree would cost more to hash than it is worth
#: as an identity, and a copy of one is not a thing art does.
FINGERPRINT_DEPTH = 6


def _opaque_bytes(image: Any) -> bytes:
    """The image's RGBA bytes with the colour under zero alpha flattened.

    Photoshop keeps whatever colour a pixel had before it became transparent --
    measured: the same layer reads ``(0, 0, 0, 0)`` in one document and
    ``(40, 80, 200, 0)`` in a copy of it.  Both are invisible, so treating them as
    different would make every copied group a different component.
    """
    import numpy as np

    values = np.asarray(image.convert("RGBA")).copy()
    values[values[..., 3] == 0] = 0
    return values.tobytes()


def group_fingerprint(layer: Layer, *, depth: int = 0, origin=None) -> str:
    """SHA-256 of what a group *is*, for recognising a copy of it.

    A group copy cannot be bridged by uid, the way a smart object is: its uid is
    ``<doc>:layer:<lyid>`` and Photoshop assigns a fresh ``lyid`` on paste, so
    rewriting it would forge identity the document owns.  What does survive a
    cross-document copy is the content -- measured on a real Photoshop copy: the
    child layer names, their visibility, their boxes and their pixels all arrive
    unchanged.

    So the digest covers the direct children, each contributing its name with the
    marker tokens stripped (``底图@up`` is the artist's name plus our marker), its
    visibility, its box *relative to the group* (a copy lands anywhere on the
    canvas; only the internal layout is identity) and a content digest: a nested
    group recurses, a leaf contributes its pixels.

    Children are sorted, so a copy that arrives reordered is still the same
    component.
    """
    from hashlib import sha256

    base = origin if origin is not None else tuple(layer.bbox)[:2]
    digest = sha256()
    digest.update(b"psd2ui.group/1")
    children = []
    for child in layer:
        parsed = markers.parse(str(getattr(child, "name", "") or ""))
        if parsed.has("override"):
            # An ``#override=<slot>`` layer is an annotation on the *placement*,
            # not part of the component: it says what this instance shows instead
            # of the kit's own artwork.  Measured before this exclusion: adding
            # one changed the copy's fingerprint, the copy stopped being
            # recognised, and the override -- which only a reference can carry --
            # became unreachable from every direction at once.
            continue
        name = parsed.base
        left, top = tuple(child.bbox)[:2]
        children.append(
            (
                name,
                bool(child.visible),
                (left - base[0], top - base[1], child.bbox[2] - left, child.bbox[3] - top),
                child,
            )
        )
    for name, visible, box, child in sorted(children, key=lambda item: (item[0], item[2])):
        digest.update(f"{name}|{int(visible)}|{box}".encode())
        if child.is_group():
            if depth + 1 >= FINGERPRINT_DEPTH:
                digest.update(b"deep")
            else:
                digest.update(
                    group_fingerprint(child, depth=depth + 1, origin=tuple(child.bbox)[:2]).encode()
                )
            continue
        image = None
        with contextlib.suppress(Exception):
            image = child.topil()
        if image is None:
            digest.update(b"no-raster")
            continue
        digest.update(sha256(_opaque_bytes(image)).digest())
    return digest.hexdigest()


def smart_object_uid(layer: Layer) -> str:
    """The ``so:<unique_id>`` a smart object points at, or ``""``."""
    so = getattr(layer, "smart_object", None)
    if so is None:
        return ""
    try:
        return f"so:{so.unique_id}"
    except Exception:  # noqa: BLE001 - a broken object has no identity to give
        return ""


def _inside_one_wrapper(layers: Sequence[Layer]) -> Sequence[Layer]:
    """The contents of an internal document, looking through Photoshop's wrapper.

    Photoshop stores a component placed as a smart object with the object's box
    as the document, so the internal document often holds one group named after
    the object -- measured on ``art/library/Shared.psb``, whose component's internals are
    a single ``Button`` group carrying ``底图@up`` and ``#slot=title``.  Looking
    at the document root only would therefore see no states at all.
    """
    if len(layers) == 1 and layers[0].is_group():
        return list(layers[0])
    return layers


def _declared_layers(
    candidate: Layer,
    internals: Any,
) -> tuple[Sequence[Layer], bool]:
    """The layers whose markers say what *candidate* declares, and readability.

    A group declares through its children; a smart object through its internal
    document.  The second return is False only for a smart object whose internal
    document could not be read.  The opener is called once: opening the embedded
    document twice per component would double the cost of indexing a kit.
    """
    if candidate.is_group():
        return list(candidate), True
    try:
        found = internals(candidate)
    except Exception:  # noqa: BLE001 - a reader may raise; that is "unreadable"
        return (), False
    return list(_inside_one_wrapper(found or ())), found is not None


def _states_of(layers: Sequence[Layer]) -> tuple[str, ...]:
    """The states a component carries, in the order the marker language uses.

    States come from ``@up``/``@down``/... on the component's own layers, and
    marker pages (``@page:name``) count too, because a page is the editor's own
    way of showing one piece of artwork per control state.
    """
    found: set[str] = set()
    for child in layers:
        parsed = markers.parse(str(child.name or ""))
        found.update(parsed.states)
        found.update(parsed.pages)
    known = [state for state in BUTTON_STATES if state in found]
    return tuple(known) + tuple(sorted(found - set(known)))


def _slots_of(layers: Sequence[Layer]) -> tuple[str, ...]:
    found: set[str] = set()
    for child in layers:
        value = markers.parse(str(child.name or "")).markers.get(SLOT_MARKER)
        if value:
            found.add(value)
    return tuple(sorted(found))


def _size_of(group: Layer) -> tuple[int, int]:
    left, top, right, bottom = group.bbox
    return (max(0, right - left), max(0, bottom - top))


def components_of(
    layers: Sequence[Layer],
    *,
    package: str,
    file: str,
    container: bool = True,
    internals: Any = None,
) -> tuple[list[ComponentEntry], list[str]]:
    """Index one document's components, reporting the ids it cannot accept.

    *internals* reads a smart object's internal document, returning ``None`` when
    it cannot be read.  Tests inject their own reader; the default uses psd-tools,
    which every other reader in this project already depends on.
    """
    opener = internals if internals is not None else _open_internal_layers
    found: list[ComponentEntry] = []
    problems: list[str] = []
    seen: set[str] = set()
    for candidate in component_groups(layers, container=container):
        # The id is the key a screen references, and a screen names the component
        # by its *file*, which the exporter writes without the marker tokens.  An
        # id left carrying `#comp` could therefore never be found by the reference
        # that names it: measured, `unfilled_slots` stayed empty for every screen
        # because the index and the screens disagreed about one id.
        name = markers.parse(str(candidate.name or "")).base or candidate.name
        if name in seen:
            problems.append(
                f"{file}: 组件 id 重复，只收第一个：{name}（id 是界面引用的键，必须唯一）"
            )
            continue
        size = _size_of(candidate)
        if size[0] <= 0 or size[1] <= 0:
            problems.append(f"{file}: 组件没有像素，无法导出：{name}")
            continue
        declared, readable = _declared_layers(candidate, opener)
        if not readable:
            problems.append(
                f"{file}: 组件 {name} 的智能对象内部文档无法读取；"
                "状态与槽位按未声明处理"
            )
        seen.add(name)
        object_form = not candidate.is_group()
        found.append(
            ComponentEntry(
                id=name,
                package=package,
                file=file,
                states=_states_of(declared),
                slots=_slots_of(declared),
                size=size,
                # Two bridges, because the two forms lose different things in a
                # copy: a smart object keeps its bytes and loses its uuid; a group
                # keeps its structure and loses its layer id.  Each hash covers
                # what the copy actually preserves.
                uid=smart_object_uid(candidate) if object_form else "",
                content_hash=(
                    payload_hash(candidate) if object_form else group_fingerprint(candidate)
                ),
            )
        )
    return found, problems


def library_psds(directory: Path) -> list[Path]:
    """Every kit under *directory*, in a stable order."""
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.rglob("*")
        if path.suffix.lower() in KIT_SUFFIXES and path.is_file()
    )


def scan(
    root: str | Path,
    *,
    project_root: str | Path | None = None,
    open_document: Any = None,
) -> LibraryIndex:
    """Index every ``#lib`` package in every PSD under *root*.

    *open_document* exists so a test can supply its own reader; the build uses
    psd-tools, which every other reader in this project already depends on.
    """
    directory = Path(root)
    project = Path(project_root) if project_root is not None else Path.cwd()
    opener = open_document if open_document is not None else _open_psd
    components: dict[str, ComponentEntry] = {}
    problems: list[str] = []
    for path in library_psds(directory):
        try:
            shown = path.resolve().relative_to(project.resolve()).as_posix()
        except ValueError:
            shown = path.name
        try:
            layers = list(opener(path))
        except Exception as error:  # noqa: BLE001 - a broken kit is reported, not fatal
            problems.append(f"{shown}: 无法读取（{type(error).__name__}）")
            continue
        groups, inert = _package_groups(layers)
        problems.extend(
            f"{shown}: `{layer.name}` 位于包内部，按普通组处理；标记不生效"
            for layer in inert
        )
        if not groups:
            problems.append(f"{shown}: 没有 #lib 组；库文件的包由 #lib 组声明")
            continue
        for package in groups:
            name = markers.parse(str(package.name or "")).base.strip()
            if not name:
                problems.append(f"{shown}: #lib 组去掉标记后没有名字")
                continue
            entries, notes = components_of(
                list(package), package=name, file=shown, container=False
            )
            problems.extend(notes)
            if not entries and not notes:
                problems.append(
                    f"{shown}: #lib {name} 没有可导出的组件；组件是 #lib 组的直接子节点（组或智能对象）"
                )
                continue
            for entry in entries:
                other = components.get(entry.id)
                if other is not None:
                    problems.append(
                        f"组件 id 跨库重复：{entry.id} 同时出现在 {other.file} 与 {entry.file}；"
                        "id 是界面引用的键，必须唯一"
                    )
                    continue
                components[entry.id] = entry
    return LibraryIndex(components=components, problems=tuple(problems))


def _open_psd(path: Path) -> Sequence[Layer]:
    from psd_tools import PSDImage

    document = PSDImage.open(path)
    return list(document)


def load(path: str | Path) -> LibraryIndex:
    """Read an index written by :func:`write`."""
    import json

    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"{path}: unreadable library index ({error})") from error
    if not isinstance(payload, Mapping) or payload.get("schema") != SCHEMA:
        raise ValueError(f"{path}: not a {SCHEMA} index")
    components = {
        key: ComponentEntry(
            id=key,
            package=value["package"],
            file=value["file"],
            states=tuple(value.get("states") or ()),
            slots=tuple(value.get("slots") or ()),
            size=(
                _index_integer(value["size"][0], "size width", path),
                _index_integer(value["size"][1], "size height", path),
            ),
            uid=str(value.get("uid") or ""),
            content_hash=str(value.get("content_hash") or ""),
        )
        for key, value in (payload.get("components") or {}).items()
    }
    return LibraryIndex(
        components=components,
        problems=tuple(payload.get("problems") or ()),
    )


def write(index: LibraryIndex, path: str | Path) -> Path:
    """Write the index deterministically (sorted keys, fixed floats, no clock)."""
    return serialize.dump_json(index.payload(), Path(path))


def component_id(source: str) -> str:
    """The component id a linked source names: its file name without extension.

    A screen links a file, and the file was written by the exporter as
    ``<id>.psd``, so the id is recoverable from the link target without opening
    it.  Both spellings an artist produces -- a bare file name from an embedded
    smart object, or a library-relative path from a linked one -- reduce to the
    same id, which is what makes the id the one thing screens and the index can
    agree on.
    """
    name = Path(source.replace("\\", "/")).name
    stem, _, _ = name.rpartition(".")
    return stem or name


#: An id becomes a file name (``<id>.psd``), so it has to be one visible path
#: segment: no separators, no parent reference, nothing that escapes the output
#: directory.  The exporter refuses the same shapes; stating it here lets the
#: structure checker report them before an export is attempted.
_ID_SEGMENT = re.compile(r"[^/\\\x00]+")


def is_segment_safe_id(component_id: str) -> bool:
    """Whether *component_id* can be used as a single file name."""
    return bool(component_id) and component_id not in {".", ".."} and bool(
        _ID_SEGMENT.fullmatch(component_id)
    )


def reference_counts(component_ids: Iterable[str]) -> dict[str, int]:
    """How many times each id appears, for the "≥2 screens" decision.

    Kept here rather than in a caller so the counting rule has one home: an id a
    screen links twice counts twice, because that is two places that would need
    updating by hand if the state work were skipped.
    """
    counts: dict[str, int] = {}
    for component_id in component_ids:
        counts[component_id] = counts.get(component_id, 0) + 1
    return counts


def _index_integer(value: Any, what: str, path: Any) -> int:
    """One integer out of a written index, or a refusal naming the field."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{path}: {what} is not a number: {value!r}")
    try:
        return int(value)
    except (ValueError, OverflowError) as error:
        raise ValueError(f"{path}: {what} is not a whole number: {value!r}") from error


def digest(path: Path) -> str:
    """Content hash of a file, for reporting rather than for identity."""
    hasher = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()
