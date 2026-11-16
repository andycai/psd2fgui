"""The library: one PSD per module, one group per component.

A screen links a component, and Photoshop's link unit is a *file*, so every
component a screen may link has to exist as a file.  Those files are generated
from library PSDs (:mod:`psd2ui`'s exporter), never hand-maintained: the artist
edits one kit PSD per module and the component files are derived from it.

This module owns two things and nothing else:

* **What counts as a component here.**  One rule, stated once, so the exporter
  and every reader agree: a component is a *group or a smart object* at the
  **top level of a library document** (:func:`document_root`).  A smart object
  counts because a kit's component is routinely one: measured on this
  repository's ``art/library/通用按钮库.psd`` (six of six) and
  ``art/library/Shared.psb`` (one of one).  One wrapper group whose children are
  all groups is transparent, so a kit saved with a single enclosing group keeps
  listing its components rather than the wrapper.
* **What a component declares.**  States (``@up``/``@down``/...) and slots
  (``#slot=title``) are read from the component's contents: a group's children,
  or a smart object's *internal* document.  The distinction matters because a
  smart object has no children of its own; measured on ``art/library/Shared.psb``, whose
  ``Button`` keeps ``底图@up`` and ``#slot=title`` inside.
* **The index.**  Component id to package, file, states, slots and size, so a
  reader does not have to open every kit to answer "does this id exist, and which
  package owns it".  Refreshed by :func:`write`, read by :func:`load`.

A package is the document's *path* (see :mod:`psd2ui.uiir.roles`):
``art/library/Common/`` and ``art/library/Common.psd`` are both package
``Common``.  One file is one package, so the index never has to reconcile two
documents that both claim a name -- that is :func:`psd2ui.structure.check_file`'s
question, not the index's.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from psd2ui.ir import serialize
from psd2ui.uiir import markers, roles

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

_Item = TypeVar("_Item")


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
    #: SHA-256 of the component's *structure* (:func:`group_shape`).  A group copy
    #: whose artist retyped a caption or changed a colour keeps its structure but
    #: not its bytes, so the byte hash alone would never lead the build back to
    #: the kit -- and the difference could not be reported as what it is, a
    #: caption override or a diverged copy.  Empty for smart-object components,
    #: which do not need it: their bytes survive the copy.
    shape_hash: str = ""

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
        if self.shape_hash:
            record["shape_hash"] = self.shape_hash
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

    def by_shape(self) -> dict[str, list[ComponentEntry]]:
        """Components keyed by their structure, each key a list of candidates.

        The build reads a kit only when something in the screen points at it, so
        the index is what answers "this group has the structure of a kit
        component".  A list per key because two components can share a structure
        -- the same button in two colours -- and both their files have to be read
        before the build can say which one a copy is, or that it cannot tell.
        """
        table: dict[str, list[ComponentEntry]] = {}
        for key in sorted(self.components):
            entry = self.components[key]
            if entry.shape_hash:
                table.setdefault(entry.shape_hash, []).append(entry)
        return table

    def by_package(self) -> dict[str, list[str]]:
        grouped: dict[str, list[str]] = {}
        for entry in self.components.values():
            grouped.setdefault(entry.package, []).append(entry.id)
        return {name: sorted(ids) for name, ids in sorted(grouped.items())}


def container_children(
    roots: Sequence[_Item],
    *,
    is_component: Callable[[_Item], bool],
    children: Callable[[_Item], Sequence[_Item]],
) -> list[_Item] | None:
    """The children of a kit's transparent wrapper group, or None when flat.

    Two shapes are legal for the top level of a kit, and the difference is
    structural:

    * a **container** -- one top-level group whose children are themselves
      components (``UICommon > Common > buttons``).  The container is
      transparent; its children are the components.
    * a **flat** kit -- the top-level components are the components.  This covers
      a kit saved without a wrapper group, and a kit that holds one single
      component beside ordinary layers.

    Deciding by "exactly one top-level group" instead was wrong in a way a real
    kit showed: ``UICommon.psd`` holding one component group plus a Background
    pixel has exactly one group, so the component was taken for the root, its
    ``@up``/``@down`` layers were read as its children, and the kit indexed no
    components at all.  A container is therefore recognised by its *children*
    being components, not by being alone -- and "component" is the caller's
    predicate: a group, or a smart object, which is what
    ``art/library/通用按钮库.psd`` holds six of under its ``#lib`` wrapper.

    It takes the two accesses the rule needs rather than layers, because the
    index walks PSD layers while the exporter walks IR nodes: the same rule has
    to answer for both, or "component" means two things.
    """
    wrappers = [root for root in roots if is_component(root)]
    if len(wrappers) != 1:
        return None
    inside = list(children(wrappers[0]))
    # An empty group is not a container: `all()` is vacuously true for it, and a
    # container with no components would report "this kit exports nothing"
    # instead of naming the empty component it actually holds.
    if inside and all(is_component(child) for child in inside):
        return inside
    return None


def document_root(layers: Sequence[Layer]) -> tuple[Layer | None, Sequence[Layer]]:
    """The wrapper group of a kit and the children that are components.

    The package a kit file declares comes from its path (``library/<X>.psd`` or
    anything under ``library/<X>/``), so what is left to decide is which layers
    are the components; :func:`container_children` is that rule.
    """
    inside = container_children(
        layers,
        is_component=_is_component_candidate,
        children=list,
    )
    if inside is None:
        return None, list(layers)
    wrappers = [layer for layer in layers if _is_component_candidate(layer)]
    return wrappers[0], inside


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

    *container* is false when *layers* are already the component list rather
    than the document's top level: the caller has applied
    :func:`document_root` itself.  Components are groups or smart objects, since
    a kit's component is routinely the latter.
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

#: A copy whose content is the kit's, byte for byte.
COPY_IDENTICAL = "identical"

#: A copy whose content differs in captions only, so it stays a reference and the
#: captions travel as overrides.
COPY_TEXT = "text"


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


def _rows(layer: Layer, origin=None) -> list[tuple[str, bool, tuple[int, int, int, int], Layer]]:
    """A group's direct children as comparable rows: name, visibility, box, layer.

    The name has its marker tokens stripped (``底图@up`` is the artist's name plus
    our marker) and the box is *relative to the group* -- a copy lands anywhere on
    the canvas, so only the internal layout is identity.  Sorted, so a copy that
    arrives reordered is still the same component.

    An ``#override=<slot>`` child is left out.  It is an annotation on the
    *placement*, not part of the component: it says what this instance shows
    instead of the kit's own artwork.  Measured before this exclusion: adding one
    changed the copy's fingerprint, the copy stopped being recognised, and the
    override -- which only a reference can carry -- became unreachable from every
    direction at once.
    """
    base = origin if origin is not None else tuple(layer.bbox)[:2]
    rows = []
    for child in layer:
        parsed = markers.parse(str(getattr(child, "name", "") or ""))
        if parsed.has("override"):
            continue
        left, top = tuple(child.bbox)[:2]
        rows.append(
            (
                parsed.base,
                bool(child.visible),
                (left - base[0], top - base[1], child.bbox[2] - left, child.bbox[3] - top),
                child,
            )
        )
    return sorted(rows, key=lambda item: (item[0], item[2]))


def group_fingerprint(layer: Layer, *, depth: int = 0, origin=None) -> str:
    """SHA-256 of what a group *is*, for recognising a copy of it.

    A group copy cannot be bridged by uid, the way a smart object is: its uid is
    ``<doc>:layer:<lyid>`` and Photoshop assigns a fresh ``lyid`` on paste, so
    rewriting it would forge identity the document owns.  What does survive a
    cross-document copy is the content -- measured on a real Photoshop copy: the
    child layer names, their visibility, their boxes and their pixels all arrive
    unchanged.

    So the digest covers the direct children (:func:`_rows`), and a leaf also
    contributes its pixels: a nested group recurses.
    """
    from hashlib import sha256

    digest = sha256()
    digest.update(b"psd2ui.group/1")
    for name, visible, box, child in _rows(layer, origin):
        digest.update(f"{name}|{int(visible)}|{box}".encode())
        if child.is_group():
            if depth + 1 >= FINGERPRINT_DEPTH:
                digest.update(b"deep")
            else:
                digest.update(
                    group_fingerprint(child, depth=depth + 1, origin=tuple(child.bbox)[:2]).encode()
                )
            continue
        leaf = _leaf_digest(child)
        if leaf is None:
            digest.update(b"no-raster")
            continue
        digest.update(leaf)
    return digest.hexdigest()


def group_shape(layer: Layer, *, depth: int = 0, origin=None) -> str:
    """SHA-256 of a group's *structure*: what survives an artist rewriting text.

    A designer who duplicates a kit button and types a different caption made the
    same component with an override, not a new local group.  The pixel digest
    (:func:`group_fingerprint`) cannot see that, because the words are painted
    into the layer.  So this digest keeps what such a copy really shares -- names,
    visibility, boxes, the tree -- and reduces each leaf to its *kind*, with no
    pixel content at all.

    It therefore never claims two groups are the same component on its own: a
    shape hit still has to be confirmed by :func:`text_differences`, which says
    whether the remaining difference is a caption (the copy becomes an instance
    carrying it) or artwork (the copy stays local).
    """
    from hashlib import sha256

    digest = sha256()
    digest.update(b"psd2ui.group-shape/1")
    for name, visible, box, child in _rows(layer, origin):
        digest.update(f"{name}|{int(visible)}|{box}".encode())
        if child.is_group():
            if depth + 1 >= FINGERPRINT_DEPTH:
                digest.update(b"deep")
            else:
                digest.update(
                    group_shape(child, depth=depth + 1, origin=tuple(child.bbox)[:2]).encode()
                )
            continue
        digest.update(b"text" if _text_of(child) is not None else b"picture")
    return digest.hexdigest()


def _leaf_digest(layer: Layer) -> bytes | None:
    """SHA-256 of a leaf's visible pixels, or None when they cannot be read."""
    image = None
    with contextlib.suppress(Exception):
        image = layer.topil()
    if image is None:
        return None
    return hashlib.sha256(_opaque_bytes(image)).digest()


def _text_of(layer: Layer) -> Mapping[str, Any] | None:
    """The text record of a text layer, or None for any other layer."""
    if str(getattr(layer, "kind", "")) != "type":
        return None
    record = getattr(layer, "text", None)
    if not isinstance(record, Mapping):
        return None
    return record


def text_differences(copy: Layer, definition: Layer) -> dict[str, str] | None:
    """The captions *copy* shows instead of *definition*'s, keyed by slot.

    An override can only carry a caption, so this returns None as soon as a
    difference is anything else: a picture that differs, a box, a name, a text
    style.  The caller must then keep the copy as a local group -- drawing the
    kit's artwork over the artist's edit would be a wrong product, not a
    simplification.

    An empty dict means every leaf compares equal, which is what the caller sees
    when the two groups differ in something neither digest can read; it is not a
    licence to call them the same component.
    """
    mine = _rows(copy, None)
    theirs = _rows(definition, None)
    if len(mine) != len(theirs):
        return None
    changes: dict[str, str] = {}
    for (name, visible, box, child), other_row in zip(mine, theirs, strict=True):
        other_name, other_visible, other_box, other = other_row
        if (name, visible, box) != (other_name, other_visible, other_box):
            return None
        deeper = _row_difference(child, other)
        if deeper is None:
            return None
        changes.update(deeper)
    return changes


def _row_difference(child: Layer, other: Layer) -> dict[str, str] | None:
    """What *child* shows instead of *other*: a caption change, ``{}`` or None.

    ``{}`` means the two rows are the same; None means they differ in something
    an override cannot carry.
    """
    if child.is_group() or other.is_group():
        if not (child.is_group() and other.is_group()):
            return None
        return text_differences(child, other)
    here, there = _leaf_digest(child), _leaf_digest(other)
    if here is None or there is None:
        return None
    if here == there:
        return {}
    caption, original = _text_of(child), _text_of(other)
    if caption is None or original is None:
        return None
    if _style_of(caption) != _style_of(original):
        # The wording and its look are two different edits; only the wording is
        # expressible as an override.
        return None
    if caption.get("text") == original.get("text"):
        return None
    slot = markers.parse(str(getattr(child, "name", "") or "")).markers.get(SLOT_MARKER)
    if not slot:
        # Nothing to address the override to: a caption a generator cannot name
        # is a local group, however text-shaped the difference is.
        return None
    return {str(slot): str(caption.get("text", ""))}


def _style_of(record: Mapping[str, Any]) -> Mapping[str, Any]:
    """A text record without its wording: what makes the difference an art edit."""
    return {key: value for key, value in record.items() if key != "text"}


def declarations(layer: Layer) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The states and slots a component *declares*, read from its own children.

    A group declares through its children.  This is the same rule
    :func:`components_of` applies when it indexes a kit, exposed so the exporter
    can say what a copy of a definition offers without opening the kit again.
    """
    children = list(layer)
    return _states_of(children), _slots_of(children)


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
                shape_hash="" if object_form else group_shape(candidate),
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
    """Index every library package in every PSD under *root*.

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
        role = roles.role_of(shown)
        if role is None or role.kind != roles.LIBRARY:
            problems.append(
                f"{shown}: 不在 library/ 约定目录下；库文件的包由路径决定"
                "（`library/<包名>/` 或 `library/<包名>.psd`）"
            )
            continue
        entries, notes = components_of(layers, package=role.package, file=shown)
        problems.extend(notes)
        if not entries and not notes:
            problems.append(
                f"{shown}: 没有可导出的组件；组件是文件的顶层组或智能对象"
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
            shape_hash=str(value.get("shape_hash") or ""),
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
