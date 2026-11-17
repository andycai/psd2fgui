"""FGUI generation from the UI IR: one package per screen, more when a package has several.

This is the P1 path the zero-naming plan calls for.  It reads ``uiir.json`` --
identities, screens, packages, the tree -- together with the asset slice the same
run produced, and writes a FairyGUI package.  It deliberately shares the element
table (:mod:`psd2ui.generate.fgui.elements`), the description writers
(:mod:`psd2ui.generate.fgui.package`) and the serialiser with the rest of this
package tree: those describe the editor's own format and are already asserted
against editor samples, and a second copy would be a second thing to keep in step
with the editor.

What it does *not* do yet, and reports instead of pretending:

* `movie` (a frame animation needs a `.jta` resource this pipeline does not
  produce) and vector shapes that were not sliced into a picture -- the element
  table has no entry for either, so a node using one is reported with its reason;
* a `#list` group becomes a scrolling component with its items as static
  children, not an editor `<list>` element: the editor's list needs a
  ``defaultItem`` component (a button carrying an ``icon`` loader) that the
  design does not contain, and inventing one would give the artist an item
  template nobody drew;
* a component defined by a smart object gets a description sized from its first
  instance, because the IR does not describe the inside of a linked document.

What it *does* do, and the two modules that keep the rules in one place: button
state pages with their ``gearDisplay`` (:func:`psd2ui.generate.fgui_ir.wire.
wire_states`), ``#slot=title``/``#slot=icon`` lifted onto the instance
(:func:`~psd2ui.generate.fgui_ir.wire.wire_slots`), and ``#loader``/
``#scroll`` mapped through the shared element table.

Two structural rules come from the IR rather than being re-derived here:

* a node is a component root when the IR put it in ``components``; everything in
  ``elements`` is inlined into its owner.  Re-deriving that from the node type
  would be a second granularity rule that can disagree with the first.
* geometry is relative to the owning component root, not the direct parent, so
  nesting several inlined levels cannot accumulate a wrong offset.
"""

from __future__ import annotations

import json
import re
import shutil
import time
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from psd2ui import manifest
from psd2ui.generate.fgui import jta, package, schema
from psd2ui.generate.fgui import project as project_module
from psd2ui.generate.fgui_ir import mapping, naming, wire
from psd2ui.ir import serialize
from psd2ui.parse import fonts as font_engine

STAGE = "06-fgui"
REPORT_SCHEMA = "psd2ui.fgui-ir-report/1"
REPORT_NAME = "report.json"

IR_NAME = "uiir.json"

#: The stage directories inside a run that this generator reads.
ASSETS_DIRNAME = "psd2ui-assets"


#: What a component file name may contain: one visible segment of the alphabet
#: the recorded editor project uses.  A Chinese document name is a fine package
#: name and a fine display name, but it cannot be the file the editor loads.
_SAFE_FILE_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")


def _file_segment(key: str, display_name: str) -> str:
    """The name a component description is written as.

    The display name is preferred because a person reads the file list.  Naming
    now hands over an ASCII name, so the fallback is left for the one case that
    has no assigned name: a reference to a component this document does not
    describe, whose only name is the layer it was read from.  Which happened is
    recorded in the report, so a reader never has to guess why a file is called
    ``tg2r663i``.
    """
    if _SAFE_FILE_SEGMENT.fullmatch(display_name or ""):
        return display_name
    return _id(key)


def _named_ids(specs: Sequence[package.ComponentSpec]) -> list[tuple[str, str]]:
    """Every editor resource of one package, as ``(name, id)``.

    Inline leaves are included: on a screen they are the controls a caller
    reaches for, and they have no description file of their own to be discovered
    in.  An element without a ``name`` cannot be addressed at all, so it is not
    listed rather than listed under the empty string.
    """
    pairs = [(spec.name, spec.node_id) for spec in specs]
    for spec in specs:
        for inline in spec.inline:
            name = inline.element.get("name")
            if name:
                pairs.append((name, inline.node_id))
    return pairs


def _id(key: str) -> str:
    """The editor id for an IR key.

    IR keys are ``c_``/``e_``/``r_`` plus a base-36 digest.  The editor writes
    alphanumeric ids only -- no underscore appears in any id of the recorded
    sample -- so the prefix is dropped rather than kept and hoped for.
    """
    return key.split("_", 1)[1] if "_" in key else key


def _number(value: Any, what: str) -> int:
    """One integer out of the IR's JSON, or a refusal naming the field.

    The IR is read from disk, so its numbers are foreign input: a string or a
    null would otherwise surface as a bare ValueError from ``int()`` with no
    indication of which field of which record was wrong.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{what} is not a number: {value!r}")
    try:
        return int(value)
    except (ValueError, OverflowError) as error:
        raise ValueError(f"{what} is not a whole number: {value!r}") from error


def _border(value: Any) -> tuple[int, int, int, int] | None:
    """A nine-slice border as the four insets the package writer expects.

    Checked rather than coerced: a border of the wrong arity would be written as
    a scale9grid the editor reads differently, and the result is a stretched
    picture, not an error.
    """
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    left, bottom, right, top = (
        _number(item, "nine-slice border inset") for item in value
    )
    return (left, bottom, right, top)


def _size(bbox: Sequence[Any]) -> tuple[int, int]:
    left, top, right, bottom = (_number(value, "bbox entry") for value in bbox)
    return (max(0, right - left), max(0, bottom - top))


def _xy(bbox: Sequence[Any], owner: Sequence[Any]) -> tuple[int, int]:
    return (
        _number(bbox[0], "bbox x") - _number(owner[0], "owner x"),
        _number(bbox[1], "bbox y") - _number(owner[1], "owner y"),
    )


def _missing_fonts(ir: Mapping[str, Any]) -> list[dict[str, str]]:
    """Every font the document asks for that this machine did not have.

    The IR records the resolution per family on its asset block, because that
    answer is a property of the machine and belongs beside the fonts it resolved
    to.  The manifest merges this inventory from stage reports, so a build that
    used the IR engine has to state it here or the answer is lost.
    """
    fonts = (ir.get("assets") or {}).get("fonts") or {}
    return sorted(
        (
            {"requested_font": family, "fallback_font": str(record.get("font") or "")}
            for family, record in fonts.items()
            if isinstance(record, Mapping) and record.get("source") == "fallback"
        ),
        key=lambda entry: entry["requested_font"],
    )


def _stage_input(ir: Mapping[str, Any]) -> dict[str, Any] | None:
    """The source document as the other stages record it.

    Every stage report carries the same ``{path, sha256}`` record, and the
    aggregate refuses the run when they disagree.  This one is built from the
    IR's own document record so the IR engine's stage joins that set.
    """
    document = (ir.get("documents") or [None])[0]
    if not document:
        return None
    path = document.get("source")
    sha = document.get("sha256")
    if not isinstance(path, str) or not path:
        return None
    return {"path": path, "sha256": sha}


def load_run(out_dir: str | Path) -> Mapping[str, Any]:
    """The IR this run wrote, or a refusal naming what to run first."""
    path = Path(out_dir) / IR_NAME
    if not path.is_file():
        raise ValueError(
            f"{path} is missing; run `psd2ui uiir --assets` before generating"
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"{path} is unreadable: {error}") from error
    if not isinstance(payload, Mapping):
        raise ValueError(f"{path} is not a JSON object")
    # A document of nothing but type layers carries no pictures at all, and that
    # is a legitimate input -- refusing it made a whole class of documents
    # unexportable (measured: "carries no asset slice").  What has to hold is
    # that every resource a description *names* is on disk, which the caller
    # checks; "the run has no resources" is not the same claim.
    return payload


def node_names(ir: Mapping[str, Any]) -> dict[str, str]:
    """Display name per uid, from the documents' node records.

    The IR's element records carry the id but not the name: the name is a
    property of the layer, and repeating it on every reference would let two
    copies of one node disagree.
    """
    names: dict[str, str] = {}
    for document in ir.get("documents") or ():
        for uid, node in (document.get("nodes") or {}).items():
            name = node.get("name") or uid
            names[str(uid)] = str(name)
    return names


def resources_of(ir: Mapping[str, Any]) -> tuple[list[package.ResourceSpec], dict[str, bytes], dict[str, str]]:
    """The package's resources, their bytes, and the node-to-resource join.

    The bytes are read here rather than lazily so a picture the IR names but the
    run did not write fails before anything is emitted.
    """
    assets = ir.get("assets") or {}
    specs: list[package.ResourceSpec] = []
    images: dict[str, bytes] = {}
    for resource_id, record in sorted((assets.get("resources") or {}).items()):
        border = _border(record.get("border"))
        specs.append(
            package.ResourceSpec(
                resource_id=resource_id,
                size=(
                    _number(record["size"][0], "resource width"),
                    _number(record["size"][1], "resource height"),
                ),
                border=border,
            )
        )
        images[resource_id] = b""  # filled by the caller, which knows the run dir
    join = {
        str(usage["node"]): str(usage["resource"]) for usage in assets.get("usages") or ()
    }
    return specs, images, join


class _Index:
    """The IR tree, answered from by key.

    Children order is the IR's, which is document order; a displayList written in
    any other order would stack the picture differently from the design.
    """

    def __init__(self, ir: Mapping[str, Any]) -> None:
        self.ir = ir
        self.components: Mapping[str, Any] = ir.get("components") or {}
        self.elements: Mapping[str, Any] = ir.get("elements") or {}
        self.references: Mapping[str, Any] = ir.get("references") or {}
        self.screens: Mapping[str, Any] = ir.get("screens") or {}
        self.names = node_names(ir)
        # A smart object's identity is its uuid, but the name a person knows is
        # the *layer* the object was placed on.  Keeping that join here is what
        # lets a component defined by a smart object be named after its instance
        # instead of after its uuid.
        self.smart_names: dict[str, str] = {}
        self.screen_names: dict[str, str] = {}
        #: Readable name per key, filled per package by :meth:`assign_names`.
        self.named: dict[str, naming.Named] = {}
        #: Every name that had to be decided -- ambiguity or a clash.
        self.name_notes: list[dict[str, str]] = []
        for document in ir.get("documents") or ():
            for node in (document.get("nodes") or {}).values():
                smart = node.get("smart_object") or {}
                uid = str(smart.get("uid") or "")
                if uid and node.get("name"):
                    self.smart_names.setdefault(uid, str(node["name"]))
        for screen_name, screen in self.screens.items():
            self.screen_names.setdefault(str(screen.get("root") or ""), str(screen_name))

    def record(self, key: str) -> Mapping[str, Any] | None:
        for table in (self.components, self.references, self.elements):
            found = table.get(key)
            if found is not None:
                return found
        return None

    def component_roots(self) -> list[str]:
        """Every key that gets a description: IR components and marked controls.

        A ``#list`` group that names an item template is *not* one: the editor
        draws a list as a display object inside its owner, and the template is
        the thing that gets described (see :meth:`list_template`).
        """
        # Both tables are filtered, not just `elements`: which table a record
        # lands in depends on how the IR was assembled, and a list whose template
        # is described must not get a description of its own from either.
        roots = {
            key for key in self.components if self.list_template(key) is None
        }
        roots.update(
            key
            for key, record in self.elements.items()
            if mapping.is_component_root(record) and self.list_template(key) is None
        )
        return sorted(roots)

    def list_templates(self, key: str) -> list[str]:
        """Every ``#item`` child of a ``#list`` group, in document order."""
        record = self.record(key) or {}
        if str(record.get("role") or "") != "list":
            return []
        return [
            child
            for child in self.children(key)
            if (self.record(child) or {}).get("list_item") is True
        ]

    def list_template(self, key: str) -> str | None:
        """The ``#item`` child of a ``#list`` group, or None.

        Exactly one is required.  Two leave "which one does ``defaultItem`` name"
        to a draw, so neither is promised and :func:`component_specs` reports it.
        None is *not* a defect: a document that names no template keeps the
        scrolling component it had, which is the shape every document had before
        ``#item`` existed, and turning that into a warning would report a
        deliberate absence as a problem.
        """
        templates = self.list_templates(key)
        return templates[0] if len(templates) == 1 else None

    def children(self, key: str) -> list[str]:
        record = self.record(key)
        if record is None:
            return []
        return [str(child) for child in record.get("children") or ()]

    def name_of(self, key: str) -> str:
        """The readable name this key was given, or its layer name if none.

        Names are assigned per package by :meth:`assign_names`; a key outside
        that walk (a screen root, a record only the report reads) keeps its layer
        name, which is what every caller wanted before names were transliterated.
        """
        assigned = self.named.get(key)
        return assigned.name if assigned is not None else self.layer_name_of(key)

    def assign_names(self, package_name: str) -> None:
        """Name everything one package describes, in document order.

        Assignment order is the IR's own, so the same run always produces the
        same names and a conflict always resolves to the same node: a report
        that changes between two identical builds would make the whole
        determinism check meaningless.
        """
        registry = naming.Names()
        for key in self.component_roots():
            record = self.record(key) or {}
            owner = str(record.get("package") or "")
            if owner and owner != package_name:
                continue
            self._name_subtree(key, registry)

    def _name_subtree(self, key: str, registry: naming.Names) -> None:
        """Name *key* and, depth first, the placements under it."""
        if key in self.named:
            return
        record = self.record(key) or {}
        display = self.layer_name_of(key)
        # A placement is a label, not a resource: it takes no prefix.
        named = (
            registry.assign_instance(display, _id(key))
            if key in self.references
            else registry.assign(record, display, _id(key))
        )
        self.named[key] = named
        if named.code:
            self.name_notes.append(
                {"node": key, "name": named.name, "code": named.code, "detail": named.detail}
            )
        for child in self.children(key):
            self._name_subtree(child, registry)

    def layer_name_of(self, key: str) -> str:
        """The name the layer carries, before transliteration.

        Kept apart from :meth:`name_of` because two callers need the two halves:
        the report prints what the artist wrote, and a name derived from it is a
        translation, not a rename of the PSD.
        """
        uid = str((self.record(key) or {}).get("uid") or "")
        return (
            self._instance_layer_name(key)
            or self.names.get(uid)
            or self.smart_names.get(uid)
            or self._smart_name_of_component(key)
            # The screen root is not a layer, so it takes the screen's own name.
            or self.screen_names.get(key)
            or _id(key)
        )

    def _instance_layer_name(self, key: str) -> str:
        """The layer name of the placement this key is, or ``""``.

        An instance is a placement, not the component: the name a person knows is
        the layer this placement sits on.  The reference records that uid
        separately from the definition's, so two placements of one component keep
        their own names.
        """
        reference = self.references.get(key)
        if reference is None:
            return ""
        return self.names.get(str(reference.get("instance") or ""), "")

    def _smart_name_of_component(self, key: str) -> str:
        """The name of a placement of *key*, for a component with no layer of its own.

        A component defined by a smart object has no layer name; its instances do,
        and that is the name the artist recognises -- falling back to the uuid
        would put a sha-like string on the file.
        """
        for reference in sorted(self.references.values(), key=lambda item: str(item.get("uid"))):
            if str(reference.get("component") or "") != key:
                continue
            name = self.smart_names.get(str(reference.get("uid") or ""), "")
            if name:
                return name
        return ""


def screen_canvas(ir: Mapping[str, Any], index: _Index, root: str) -> tuple[int, int]:
    """The canvas a screen is authored at, from the most specific record present.

    Three candidates exist and only one is right: the root component's recorded
    size (measured from the document's screen), then the document's own size, and
    never ``config.design`` -- that is the project's declared target resolution
    (1920x1080 by default), not the size of this file.  Reading it produced a
    package whose every element was positioned against the wrong box.
    """
    root_record = index.record(root) or {}
    size = root_record.get("size")
    if isinstance(size, (list, tuple)) and len(size) == 2:
        return (_number(size[0], "screen width"), _number(size[1], "screen height"))
    document = (ir.get("documents") or [{}])[0]
    document_size = document.get("size")
    if isinstance(document_size, (list, tuple)) and len(document_size) == 2:
        return (
            _number(document_size[0], "document width"),
            _number(document_size[1], "document height"),
        )
    raise ValueError(
        "the IR records no canvas: neither the screen root nor the document "
        "carries a size, so nothing can be positioned"
    )


def owner_boxes(
    index: _Index, root: str, canvas_box: Sequence[int], roots: set[str]
) -> dict[str, Sequence[int]]:
    """The box each key is positioned against: its nearest component-root owner.

    A component root is its own owner, and the screen root is owned by the canvas,
    so the offsets are exactly the ones a nested displayList needs.
    """
    owner: dict[str, Sequence[int]] = {}

    def walk(key: str, current: Sequence[int]) -> None:
        owner[key] = current
        record = index.record(key) or {}
        bbox = record.get("bbox")
        next_owner = bbox if bbox and key in roots else current
        for child in index.children(key):
            walk(child, next_owner)

    walk(root, canvas_box)
    return owner


def _resolved_text(
    record: Any, fonts: Mapping[str, Mapping[str, Any]]
) -> Any:
    """The text record with the font the asset slice resolved.

    The IR keeps the family the PSD asked for; the slice records what this
    machine will actually use.  Writing the request would leave the editor
    looking for a font nobody has, and the substitution it then performs on the
    artist's machine is one nobody wrote down.
    """
    if not isinstance(record, Mapping) or not fonts:
        return record
    family = record.get("font")
    if not isinstance(family, str) or not family:
        return record
    # The slice keys families by display name; the text record keeps the
    # PostScript name ("SourceHanSansCN-Medium" vs "Source Han Sans CN").  Both
    # spellings have to reach the same entry or the substitution never applies.
    for candidate in (family, font_engine.display_name(family)):
        if candidate in fonts:
            resolved = dict(record)
            resolved["font"] = fonts[candidate]["font"]
            return resolved
    return record


def _display_for(
    index: _Index,
    key: str,
    *,
    join: Mapping[str, str],
    owner: Sequence[int],
    gaps: list[dict[str, str]],
    fonts: Mapping[str, Mapping[str, Any]],
    hidden: bool = False,
) -> ET.Element | None:
    """The display object an element owns, or None with the gap recorded."""
    record = index.record(key) or {}
    # A shape is only drawable when this run sliced it; the join is what knows.
    has_picture = str(record.get("uid") or "") in join
    mapped = mapping.map_node(record, has_picture=has_picture)
    if not mapped.ok:
        gaps.append({"node": key, "reason": mapped.reason or ""})
        return None
    assert mapped.type_name is not None
    element = mapping.elements.editor_element(mapped.type_name)
    if element.display is None:
        return None
    bbox = record.get("bbox")
    if not bbox:
        gaps.append({"node": key, "reason": "没有 bbox，无法定位"})
        return None
    xy = _xy(bbox, owner)
    size = _size(bbox)
    name = index.name_of(key)
    display_id = _id(key)
    if element.display == schema.SCHEMA.display_movie_tag:
        # The animation's pictures are not this element's: they are the frames
        # packed into the .jta that `generate` writes, and `src` names that file.
        display = package.movie_display(
            display_id, name, xy, size, movie_resource_id(key)
        )
    elif element.display == schema.SCHEMA.display_image_tag:
        resource = join.get(str(record.get("uid") or ""))
        if resource is None:
            gaps.append({"node": key, "reason": "没有切好的图（assets 里没有这个节点）"})
            return None
        display = package.image_display(display_id, name, xy, size, resource)
    else:
        display = package.text_display(
            display_id,
            name,
            xy,
            size,
            _resolved_text(record.get("text"), fonts),
            is_input=record.get("role") == "input",
        )
    if hidden or record.get("visible") is False:
        # A hidden layer (``#keep``, ``@page:x``) is content the artist kept in the
        # document and asked not to show.  Written visible, it covers whatever the
        # page puts next to it -- measured: the sample's 隐藏提示 and 页签 drew on
        # top of the screen.  The writer drops the attribute again when a
        # gearDisplay already gates the artwork, because a state layer's
        # visibility *is* the controller's job.  *hidden* extends that to this
        # layer's hidden ancestors: a group that owns no display object has no
        # other way to hide what it holds.
        display.set(schema.SCHEMA.display_visible_attr, schema.SCHEMA.display_visible_false_value)
    return display


def referenced_component_sizes(index: _Index) -> dict[str, tuple[int, int]]:
    """The size of a component that the IR records only through its instances.

    A component defined by a smart object carries no bbox of its own -- the IR is
    describing the *definition*, and the document's layers are instances of it.
    The first instance's box is the best evidence available, and it is what the
    artist sees; a component with no instance anywhere has no size and is
    reported instead of guessed.
    """
    sizes: dict[str, tuple[int, int]] = {}
    for reference in index.references.values():
        target = str(reference.get("component") or "")
        bbox = reference.get("bbox")
        if not target or not bbox or target in sizes:
            continue
        size = _size(bbox)
        if size[0] > 0 and size[1] > 0:
            sizes[target] = size
    return sizes


def component_specs(
    ir: Mapping[str, Any],
    *,
    join: Mapping[str, str],
    package_name: str,
    root_names: Mapping[str, str] | None = None,
    interface: bool = True,
    external_names: Mapping[tuple[str, str], str] | None = None,
    notes: list[dict[str, str]] | None = None,
) -> tuple[
    list[package.ComponentSpec],
    list[dict[str, str]],
    list[dict[str, str]],
    list[dict[str, str]],
]:
    """One package's component descriptions, inline leaves, gaps and renames.

    A package holds only the components the IR assigned to it: a screen package
    is the interfaces of one directory, a library package is the components of
    one group.  *root_names* is every screen component the package leads with --
    one per document -- keyed by its IR key, valued by the name it is written
    as; a caller that leaves it out gets the package's own screens.

    Four results rather than three because a component whose display name cannot
    be a file name is not a gap in the product -- it is still written -- but the
    substitution has to reach the report, or a reader is left wondering why a file
    is called after an item id.
    """
    index = _Index(ir)
    # Names first: every description, every placement and every file below reads
    # them, and naming one package at a time is what makes a clash a clash
    # (two packages may each hold a `btn_confirm`).
    index.assign_names(package_name)
    if notes is not None:
        # Collected through the caller because the report is one per run and
        # naming is one per package.
        notes.extend({**note, "package": package_name} for note in index.name_notes)
    if interface and root_names is None:
        root_names = _screen_roots(index, package_name)
    # Bound for both branches: a library package holds no screen, so nothing below
    # reads this, but an unbound name is how that invariant would be lost the day
    # the branches move.
    screens_in_package: Mapping[str, str] = root_names or {}
    roots = set(index.component_roots())
    # A screen package leads with one screen per document in its directory
    # (§2.7), so the canvas each screen is positioned against is per screen: one
    # walk from the first screen would place every later document's tree against
    # the wrong box.
    canvases: dict[str, tuple[int, int]] = {}
    owners: dict[str, Sequence[int]] = {}
    for root in screens_in_package:
        canvas = screen_canvas(ir, index, root)
        canvases[root] = canvas
        owners.update(owner_boxes(index, root, (0, 0, canvas[0], canvas[1]), roots))
    fonts: Mapping[str, Mapping[str, Any]] = ir["assets"].get("fonts") or {}
    instance_sizes = referenced_component_sizes(index)
    specs: list[package.ComponentSpec] = []
    gaps: list[dict[str, str]] = []
    skipped_components: list[dict[str, str]] = []
    renamed: list[dict[str, str]] = []
    # Two descriptions with one name would overwrite each other on disk without
    # any error; the editor would then list two resources pointing at one file.
    used_segments: set[str] = set()
    # The screens' names belong to their roots, not to whoever is described
    # first: a child that happens to be called ShopMain is renamed instead of
    # quietly taking the screen's file.
    used_segments.update(screens_in_package.values())

    for key in index.component_roots():
        record = index.record(key) or {}
        record_package = str(record.get("package") or "")
        if record_package and record_package != package_name:
            continue
        templates = index.list_templates(key)
        if len(templates) > 1:
            # `defaultItem` names one component; choosing between two is a draw.
            # The list keeps the scrolling component it has, and the ambiguity is
            # reported instead of resolved.
            gaps.append(
                {
                    "node": key,
                    "reason": (
                        "同一个列表下有 "
                        f"{len(templates)} 个 #item 模板，只有一个能当 defaultItem；"
                        "该列表按普通滚动组件导出"
                    ),
                }
            )
        mapped = mapping.map_node(record)
        if not mapped.ok:
            gaps.append({"node": key, "reason": mapped.reason or ""})
            continue
        assert mapped.type_name is not None
        bbox = record.get("bbox")
        canvas = canvases.get(key)
        if canvas is not None:
            size = (canvas[0], canvas[1])
        elif bbox:
            size = _size(bbox)
        elif record.get("size"):
            # A record that states its own size but no box.  The IR a build writes
            # never does this: a library group child and a smart object's
            # definition both carry a bbox, so the branch above wins.  It is kept
            # for a caller that assembles an IR by hand (several tests do), which
            # is also why the size is checked rather than assumed.
            recorded = record["size"]
            size = (
                _number(recorded[0], "component width"),
                _number(recorded[1], "component height"),
            )
        else:
            size = instance_sizes.get(key, (0, 0))
        if size[0] <= 0 or size[1] <= 0:
            skipped_components.append(
                {
                    "node": key,
                    "reason": "组件没有尺寸：IR 既没有记录它的 bbox，也没有任何实例",
                }
            )
            continue

        owner_box = bbox if bbox else (0, 0, *(canvas or (0, 0)))
        # A component that states its own origin positions its children against
        # it: a library package has no screen root to walk from, and a smart
        # object's definition is reached only through its instances, so the
        # screen walk does not visit it either.  Without this every child was
        # written at its absolute canvas position and the body looked displaced
        # (measured: a 256x83 button body drew its picture at xy="572,31").
        component_owners = (
            owner_boxes(index, key, bbox, roots) if bbox else owners
        )
        children: list[package.ChildInstance] = []
        inline: list[package.InlineDisplay] = []
        _place(
            index,
            index.children(key),
            roots=roots,
            owner_box=owner_box,
            join=join,
            owners=component_owners,
            package_name=package_name,
            fonts=fonts,
            children=children,
            inline=inline,
            gaps=gaps,
            external_names=external_names,
        )

        # The component root can itself be the artwork: an `#input` is one type
        # layer, and its children are none.  Without this the description was an
        # empty <displayList/>, and the field drew nothing at all.
        own_display: ET.Element | None = None
        if not children and not inline:
            uid = str(record.get("uid") or "")
            if record.get("text") or uid in join:
                own_display = _display_for(
                    index,
                    key,
                    join=join,
                    owner=owner_box,
                    gaps=gaps,
                    fonts=fonts,
                )

        display_name = index.name_of(key) or _id(key)
        # A screen component is called after its document: the package name is
        # the directory, so it cannot name two screens, and the file a caller
        # opens has to be the one the artists named it.  It is a name by
        # convention, not a fallback, so it is not reported as a rename.
        fixed_name = screens_in_package.get(key)
        file_segment = fixed_name or _file_segment(key, display_name)
        if fixed_name is None and file_segment in used_segments:
            collisions = _id(key)
            renamed.append(
                {
                    "node": key,
                    "display_name": display_name,
                    "file_name": collisions + package.COMPONENT_SUFFIX,
                    "reason": f"包内已有同名描述 {file_segment}.xml，改用 item id",
                }
            )
            file_segment = collisions
        used_segments.add(file_segment)
        if fixed_name is None and file_segment != display_name:
            renamed.append(
                {
                    "node": key,
                    "display_name": display_name,
                    "file_name": file_segment + package.COMPONENT_SUFFIX,
                    "reason": "显示名不能作为文件名（只接受单段 ASCII），改用 item id",
                }
            )
        specs.append(
            package.ComponentSpec(
                node_id=_id(key),
                node_type=mapped.type_name,
                size=size,
                children=tuple(children),
                # A library package exists to be referenced, so everything in
                # it is exported; a screen package exports the screens it leads
                # with -- one per document -- and nothing else.
                exported=(key in screens_in_package) if interface else True,
                at_root=key in screens_in_package,
                name=file_segment,
                inline=tuple(inline),
                own_display=own_display,
            )
        )
    return specs, gaps, skipped_components, renamed


def _external_file_name(segment: str) -> str:
    """The ``fileName`` a cross-package reference records: path + name.

    Measured on the editor's own project: ``fileName="Button/ToggleIconButton.xml"``
    for a component whose ``package.xml`` says ``path="/Button/"``.  The leading
    slash is not part of it, and the components directory is where every
    non-Screen description lives (``package.component_file``).
    """
    return f"{package.COMPONENTS_DIR}/{segment}{package.COMPONENT_SUFFIX}"


def _place(
    index: _Index,
    keys: Sequence[str],
    *,
    roots: set[str],
    owner_box: Sequence[int],
    join: Mapping[str, str],
    owners: Mapping[str, Sequence[int]],
    fonts: Mapping[str, Mapping[str, Any]],
    children: list[package.ChildInstance],
    inline: list[package.InlineDisplay],
    gaps: list[dict[str, str]],
    external_names: Mapping[tuple[str, str], str] | None = None,
    package_name: str = "",
    hidden: bool = False,
    group: str = "",
) -> None:
    """Place *keys* into their owner's displayList, descending into wrappers.

    A plain group owns no display object: it is structure the IR keeps so the tree
    can be read, and the editor expresses the same grouping by the component that
    contains the leaves.  Treating it as one item therefore loses everything
    inside it -- measured: the sample's 下拉选项 group made four nodes vanish from
    the package.  Descending instead keeps the leaves, positioned against the
    owning component, which is what the granularity rule says they belong to.

    A group the artist marked `#group` is the exception: the editor keeps that one
    in the product as an *advanced* group, which is the only way one handle can
    move or hide a whole block (docs/psd-spec.md 2.4.16).  Its members stay
    siblings and name it by id, so *group* is carried down into them.

    *hidden* carries the wrapper's visibility down: a group the artist hid hides
    everything inside it, and the text leaves inside an instance-carrying group
    would otherwise keep visible, so the hidden group would keep its captions.
    """
    for child in keys:
        record = index.record(child) or {}
        child_bbox = record.get("bbox")
        child_hidden = hidden or record.get("visible") is False
        template = index.list_template(child)
        if template is not None:
            element = _list_element(
                index,
                child,
                template=template,
                join=join,
                owner=owners.get(child, owner_box),
                package_name=package_name,
                gaps=gaps,
                hidden=child_hidden,
            )
            if element is not None:
                if group:
                    element.set(schema.SCHEMA.display_group_attr, group)
                inline.append(
                    package.InlineDisplay(
                        node_id=_id(child),
                        element=element,
                        order=len(children) + len(inline),
                    )
                )
            continue
        target = _instance_target(child, index, roots)
        if target is not None:
            target_record = index.record(target) or {}
            if not mapping.map_node(target_record).ok:
                # The target has no editor element (an unsupported role such as
                # #list).  component_specs already reported that as a gap for the
                # package that owns it; naming it as a child instance here would
                # ask the writer to place a description nobody wrote.
                continue
            target_package = str(target_record.get("package") or "")
            if package_name and target_package and target_package != package_name:
                # One package cannot *describe* another package's component, but
                # it can reference it, and now the syntax is evidence rather than
                # a guess: measured on the editor's own project, a cross-package
                # reference carries src (the target's item id), pkg (the target's
                # package id) and fileName (the target's path + name), 1224 of
                # 1224 with all three.
                if not child_bbox:
                    gaps.append({"node": child, "reason": "组件实例没有 bbox，无法定位"})
                    continue
                written = (external_names or {}).get((target_package, target))
                children.append(
                    package.ChildInstance(
                        node_id=_id(target),
                        name=index.name_of(child),
                        xy=_xy(child_bbox, owner_box),
                        size=_size(child_bbox),
                        display_id=_id(child),
                        order=len(children) + len(inline),
                        pkg=project_module.identifier(
                            target_package, project_module.PACKAGE_ID_LENGTH
                        ),
                        file_name=_external_file_name(
                            written or _file_segment(target, index.name_of(target))
                        ),
                        hidden=child_hidden,
                        group=group,
                    )
                )
                continue
            if not child_bbox:
                gaps.append({"node": child, "reason": "组件实例没有 bbox，无法定位"})
                continue
            children.append(
                package.ChildInstance(
                    node_id=_id(target),
                    name=index.name_of(child),
                    xy=_xy(child_bbox, owner_box),
                    size=_size(child_bbox),
                    display_id=_id(child),
                    order=len(children) + len(inline),
                    hidden=child_hidden,
                    group=group,
                )
            )
            continue
        mapped = mapping.map_node(record)
        if record.get("group") is True:
            # `#group`: the one group the product keeps.  Its members are placed
            # first and name it, then the group element itself follows them -- it
            # draws nothing, so its order only has to come after what it owns.
            if not child_bbox:
                gaps.append({"node": child, "reason": "#group 组没有 bbox，无法定位"})
                continue
            group_id = _id(child)
            _place(
                index,
                index.children(child),
                roots=roots,
                owner_box=owner_box,
                join=join,
                owners=owners,
                fonts=fonts,
                children=children,
                inline=inline,
                gaps=gaps,
                external_names=external_names,
                package_name=package_name,
                hidden=child_hidden,
                group=group_id,
            )
            element = package.group_element(
                group_id,
                index.name_of(child),
                _xy(child_bbox, owner_box),
                _size(child_bbox),
            )
            if group:
                # A group inside a group belongs to the outer one, the same way
                # any other member does.
                element.set(schema.SCHEMA.display_group_attr, group)
            inline.append(
                package.InlineDisplay(
                    node_id=group_id,
                    element=element,
                    order=len(children) + len(inline),
                )
            )
            continue
        if mapped.ok and mapping.elements.editor_element(mapped.type_name or "").display is None:
            # A wrapper: descend, positioning its children against the same owner.
            _place(
                index,
                index.children(child),
                roots=roots,
                owner_box=owner_box,
                join=join,
                owners=owners,
                fonts=fonts,
                children=children,
                inline=inline,
                gaps=gaps,
                external_names=external_names,
                package_name=package_name,
                hidden=child_hidden,
                group=group,
            )
            continue
        element = _display_for(
            index,
            child,
            join=join,
            owner=owners.get(child, (0, 0, 0, 0)),
            gaps=gaps,
            fonts=fonts,
            hidden=child_hidden,
        )
        if element is not None:
            if group:
                element.set(schema.SCHEMA.display_group_attr, group)
            inline.append(
                package.InlineDisplay(
                    node_id=_id(child),
                    element=element,
                    order=len(children) + len(inline),
                )
            )


def movie_resource_id(key: str) -> str:
    """The package resource id of the `.jta` a `#movie` node draws.

    One place derives it, so the `<jta>` display object and the `<movieclip>`
    resource description cannot name different files.
    """
    return _id(key)


def _list_element(
    index: _Index,
    key: str,
    *,
    template: str,
    join: Mapping[str, str],
    owner: Sequence[Any],
    package_name: str,
    gaps: list[dict[str, str]],
    hidden: bool = False,
) -> ET.Element | None:
    """The editor `<list>` a `#list` group with a `#item` template becomes.

    The template is described as a component of this package and named by
    `defaultItem`; each other direct child becomes one `<item>`, carrying its own
    picture as `icon` or its own text as `title` when the template declares that
    slot.  A child that offers neither becomes a bare `<item/>` -- the template as
    drawn -- rather than being dropped, because an item the artist drew going
    missing is the failure this whole mapping exists to avoid.
    """
    record = index.record(key) or {}
    bbox = record.get("bbox")
    if not bbox:
        gaps.append({"node": key, "reason": "列表没有 bbox，无法定位"})
        return None
    package_id = project_module.identifier(package_name, project_module.PACKAGE_ID_LENGTH)
    url_prefix = schema.SCHEMA.loader_url_scheme_value + package_id
    template_slots = {
        str((index.record(child) or {}).get("slot") or "")
        for child in index.children(template)
    }
    element = package.list_display(
        _id(key),
        index.name_of(key),
        _xy(bbox, owner),
        _size(bbox),
        url_prefix + _id(template),
    )
    if hidden:
        element.set(schema.SCHEMA.display_visible_attr, schema.SCHEMA.display_visible_false_value)
    for child in index.children(key):
        if child == template:
            continue
        child_record = index.record(child) or {}
        icon = None
        title = None
        resource = join.get(str(child_record.get("uid") or ""))
        if resource is not None and "icon" in template_slots:
            icon = url_prefix + resource
        text = child_record.get("text")
        if isinstance(text, Mapping) and text.get("text") and "title" in template_slots:
            title = str(text["text"])
        element.append(package.list_item(icon=icon, title=title))
    return element


def _instance_target(key: str, index: _Index, roots: set[str]) -> str | None:
    """The component key a child stands for, or None when it is a plain element.

    A reference is an instance of another component, so what the parent's
    displayList has to name is the *target* component, not the reference.  Naming
    the reference would write a component element pointing at a description that
    was never created.
    """
    if key in roots:
        return key
    reference = index.references.get(key)
    if reference is None:
        return None
    target = str(reference.get("component") or "")
    return target or None


def disambiguate_instance_names(
    specs: Sequence[package.ComponentSpec],
) -> tuple[tuple[package.ComponentSpec, ...], list[dict[str, str]]]:
    """Give every instance in one displayList a name no sibling shares.

    A component instance is addressed by name inside its owner's displayList, so
    two placements called the same thing cannot be told apart from code or from
    the editor's own tree.  A copied layer keeps its name, which makes this the
    ordinary case rather than an error: the second one gets a counted suffix and
    the substitution is reported, because a silent rename would leave the artist
    looking for a name they never typed.

    Applied per description rather than per document: the uniqueness the editor
    requires is per displayList, so two different components may each hold a
    child called the same thing.
    """
    renamed: list[dict[str, str]] = []
    result: list[package.ComponentSpec] = []
    for spec in specs:
        used: dict[str, int] = {}
        children: list[package.ChildInstance] = []
        changed = False
        for child in spec.children:
            base = child.name or _id(child.node_id)
            used[base] = used.get(base, 0) + 1
            if used[base] == 1:
                children.append(child)
                continue
            name = f"{base}{used[base]}"
            changed = True
            renamed.append(
                {
                    "node": child.display_id or child.node_id,
                    "from": base,
                    "to": name,
                    "reason": f"同一 displayList 内已有同名实例 {base}，改名为 {name}",
                }
            )
            children.append(replace(child, name=name))
        result.append(replace(spec, children=tuple(children)) if changed else spec)
    return tuple(result), renamed


def _remove_stale_packages(
    out: Path, current: Sequence[str], project: project_module.Project
) -> list[str]:
    """Delete packages this document contributed before and no longer does.

    Read from the previous run's report rather than from the project directory:
    a project holds packages of every document that ever generated into it, so
    "not in this run" alone would delete a sibling document's work.  The
    report is the record of what this document owned.
    """
    path = out / STAGE / REPORT_NAME
    if not path.is_file():
        return []
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(previous, Mapping):
        return []
    known = {
        str(entry.get("package"))
        for entry in previous.get("packages") or ()
        if isinstance(entry, Mapping) and entry.get("package")
    }
    stale = sorted(known - set(current))
    removed: list[str] = []
    for name in stale:
        if not name or name in current:
            continue
        target = project.package_dir(name)
        if target.is_dir():
            shutil.rmtree(target)
            removed.append(name)
    return removed


def _package_resources(specs: Sequence[package.ComponentSpec], package_id: str) -> set[str]:
    """The resource ids the package's own displayList names.

    A resource belongs in the package that draws it.  Copying the whole slice into
    every package would put the same picture in two atlases, which is the
    duplicate-pixel rule the spec forbids (§2.2, P4).

    Read from the display objects that are about to be written, not from the IR's
    node table: a node the element table refuses is in that table and not in the
    output, and a picture only a button's icon URL names is in the output and in
    no node record.  Measured on the whole-canvas demo document (now
    art/screens/Main.psd): the Common package
    shipped five pictures, two of which nothing drew.
    """
    used: set[str] = set()
    spec_by_id = {spec.node_id: spec for spec in specs}
    for spec in specs:
        elements = [inline.element for inline in spec.inline]
        if spec.own_display is not None:
            elements.append(spec.own_display)
        for element in elements:
            for item in element.iter():
                resource = item.get(schema.SCHEMA.display_src_attr)
                if resource:
                    used.add(resource)
        # An icon slot's picture is written on the *instance*, as a `ui://` URL:
        # the component's own loader has no `src`.  Only an instance this package
        # actually writes names the picture, so collect it where it is written.
        for child in spec.children:
            child_spec = spec_by_id.get(child.node_id)
            # An `#override=icon` supplies a different picture for this placement
            # and names it the same way, so it is collected from the same place.
            icon = child.icon or (
                child_spec.instance_icon if child_spec is not None else None
            )
            prefix = schema.SCHEMA.loader_url_scheme_value + package_id
            if icon and icon.startswith(prefix):
                used.add(icon[len(prefix) :])
        # A list row's picture is written on its `<item>` as an icon URL too, and
        # a row that names a picture the package does not carry draws nothing.
        # Measured before this was collected: `defaultItem` still resolved, so the
        # product looked assembled while every row was blank.
        prefix = schema.SCHEMA.loader_url_scheme_value + package_id
        for inline in spec.inline:
            for item in inline.element.iter():
                if item.tag != schema.SCHEMA.display_list_item_tag:
                    continue
                icon = item.get(schema.SCHEMA.display_list_item_icon_attr)
                if icon and icon.startswith(prefix):
                    used.add(icon[len(prefix) :])
    return used


def _screen_root(index: _Index, package_name: str) -> str | None:
    """The IR key of the interface a package leads with, if it is one."""
    for screen in index.screens.values():
        if str(screen.get("package") or "") == package_name:
            return str(screen.get("root") or "") or None
    return None


def _screen_roots(index: _Index, package_name: str) -> dict[str, str]:
    """Every interface a package leads with, keyed by its IR key.

    One package can hold several screens: a directory under ``screens/`` is one
    package and every PSD in it contributes the screen named after it
    (docs/psd-spec.md §2.7).  The value is the component's name -- the document's
    own name, never the package's, since the package is the directory.
    """
    found: dict[str, str] = {}
    for screen in index.screens.values():
        if str(screen.get("package") or "") != package_name:
            continue
        root = str(screen.get("root") or "")
        if not root:
            continue
        found[root] = str(screen.get("name") or "") or package_name
    return found


def _movie_clips(
    index: _Index,
    package_name: str,
    *,
    join: Mapping[str, str],
    images: Mapping[str, bytes],
    gaps: list[dict[str, str]],
) -> list[package.MovieClipSpec]:
    """The `.jta` files this package needs, one per `#movie` layer.

    A frame is one child layer, in document order; its picture is the texture and
    its box (relative to the movie) is where that frame draws.  Two children mean
    two frames -- there is no other timing information in a PSD, so inventing a
    duration would be inventing data the artist did not put there.
    """
    clips: list[package.MovieClipSpec] = []
    for key, record in sorted(index.elements.items()):
        if str(record.get("role") or "") != "movie":
            continue
        # A record that names no package is this package's business: an IR
        # assembled by hand (and several tests do) leaves the field out.
        recorded_package = str(record.get("package") or "")
        if recorded_package and recorded_package != package_name:
            continue
        bbox = record.get("bbox")
        if not bbox:
            gaps.append({"node": key, "reason": "序列帧没有 bbox，无法定位"})
            continue
        origin = (_number(bbox[0], "bbox x"), _number(bbox[1], "bbox y"))
        frames: list[jta.Frame] = []
        textures: list[bytes] = []
        for child in index.children(key):
            child_record = index.record(child) or {}
            resource = join.get(str(child_record.get("uid") or ""))
            child_bbox = child_record.get("bbox")
            if resource is None or not child_bbox or resource not in images:
                gaps.append(
                    {"node": child, "reason": "这一帧没有切好的图（assets 里没有它）"}
                )
                continue
            left, top = _number(child_bbox[0], "bbox x"), _number(child_bbox[1], "bbox y")
            frames.append(
                jta.Frame(
                    texture=len(textures),
                    rect=(
                        left - origin[0],
                        top - origin[1],
                        _size(child_bbox)[0],
                        _size(child_bbox)[1],
                    ),
                )
            )
            textures.append(images[resource])
        if not frames:
            gaps.append({"node": key, "reason": "序列帧没有任何带图的帧"})
            continue
        name = _file_segment(key, index.name_of(key))
        clips.append(
            package.MovieClipSpec(
                resource_id=movie_resource_id(key),
                file_name=name + ".jta",
                payload=jta.encode(
                    jta.Movie(size=_size(bbox), frames=tuple(frames), textures=tuple(textures))
                ),
            )
        )
    return clips


def generate(
    out_dir: str | Path,
    project_dir: str | Path,
    *,
    package_name: str | None = None,
    input_record: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Write every package the IR describes into one editor project.

    The IR already knows which packages exist (§2.7): one per directory under
    ``library/`` and ``screens/``, plus one per loose file.  Generating one
    package per scope is what makes that structure reachable in the editor -- a
    single package holding every screen would collapse the module boundaries the
    PSD states.

    *package_name* restricts the run to one package, for iterating on one screen.

    *input_record* is the ``{path, sha256}`` the other stage reports already
    carry.  The aggregate refuses a run whose stages disagree about the document,
    and the IR names the source as Photoshop stored it, so a caller inside the
    build pipeline passes the record it established rather than letting the
    stage re-derive a second spelling of the same file.
    """
    started = time.perf_counter()
    out = Path(out_dir)
    ir = load_run(out)
    index = _Index(ir)
    # Libraries first: a screen's instances reference library components, and a
    # reference records the target's *written* file name -- which only exists once
    # that package has been described.  ``kind`` is the IR's own word, so the
    # order follows the package graph rather than a guess from names.
    scopes = sorted(
        (ir.get("packages") or {}).items(),
        key=lambda item: (str(item[1].get("kind")) == "screen", item[0]),
    )
    if not scopes:
        raise ValueError("the IR describes no package; nothing to generate")
    if package_name is not None:
        scopes = [item for item in scopes if item[0] == package_name]
        if not scopes:
            raise ValueError(f"the IR describes no package named {package_name!r}")

    interface = next((name for name, rec in scopes if rec.get("kind") == "screen"), None)
    design = _design_size(ir, index, interface)
    project = project_module.ensure_project(
        project_dir, interface or scopes[0][0], design, package=interface
    )

    # A package this document used to contribute and no longer does has to go:
    # the PSD is the source of truth, and a leftover package keeps being loaded,
    # counted by `reverse` and shipped, with nothing to say where it came from.
    # Only packages the previous run of *this* report listed are removed, so
    # other documents' packages in the same project are untouched.
    removed_packages = _remove_stale_packages(out, [name for name, _ in scopes], project)

    warnings: list[dict[str, str]] = []
    shared = project_module.adaption_size(project.root)
    if shared is not None and shared != design:
        # The project keeps the resolution it was created with, so a second
        # document authored at another canvas exports into a project that scales
        # it differently.  Say so: silently rescaling the first document's
        # screens would be worse, and silently saying nothing would leave a
        # reader comparing a report to a project that disagree.
        warnings.append(
            {
                "kind": "project_resolution_differs",
                "detail": (
                    f"工程已按 {shared[0]}x{shared[1]} 适配，本文档画布是 "
                    f"{design[0]}x{design[1]}；共享工程的 Adaptation.json 不重写"
                ),
            }
        )

    resources, images, join = resources_of(ir)
    resources_by_id = {resource.resource_id: resource for resource in resources}
    source_dir = out / ASSETS_DIRNAME
    for resource_id, record in sorted(((ir.get("assets") or {}).get("resources") or {}).items()):
        path = source_dir / Path(record["file"]).name
        if not path.is_file():
            raise ValueError(f"{path} is missing; rerun `psd2ui uiir --assets`")
        images[resource_id] = path.read_bytes()

    report_packages: list[dict[str, Any]] = []
    files: list[str] = []
    gaps: list[dict[str, str]] = []
    skipped_components: list[dict[str, str]] = []
    renamed_components: list[dict[str, str]] = []
    instance_renames: list[dict[str, str]] = []
    state_notes: list[dict[str, str]] = []
    slot_notes: list[dict[str, str]] = []
    name_notes: list[dict[str, str]] = []
    components_report: list[dict[str, Any]] = []
    resources_report: list[dict[str, Any]] = []
    primary_screen: dict[str, Any] | None = None
    #: ``(package, component key) -> the file segment it was written as``, for the
    #: cross-package references later packages make.  Filled as each package is
    #: described, and read by the ones that follow it.
    external_names: dict[tuple[str, str], str] = {}

    for name, scope in scopes:
        root_names = _screen_roots(index, name)
        is_interface = bool(root_names)
        specs, package_gaps, skipped, renamed = component_specs(
            ir,
            join=join,
            package_name=name,
            root_names=root_names,
            interface=is_interface,
            external_names=external_names,
            notes=name_notes,
        )
        for spec in specs:
            external_names[(name, _key_of(index, spec.node_id))] = spec.name
        gaps.extend(package_gaps)
        skipped_components.extend(skipped)
        renamed_components.extend(renamed)
        if not specs:
            skipped_components.append(
                {
                    "node": name,
                    "reason": "包内没有任何可生成的组件（空界面包或空组件库包）",
                }
            )
            continue

        # States and slots are wired after the descriptions exist, because both
        # read the inline display objects the previous pass built.
        specs, package_states = wire.wire_states(specs, ir)
        specs, package_slots = wire.wire_slots(
            specs, ir, project_module.identifier(name, project_module.PACKAGE_ID_LENGTH)
        )
        state_notes.extend(package_states)
        slot_notes.extend(package_slots)

        specs, package_instance_renames = disambiguate_instance_names(specs)
        instance_renames.extend(package_instance_renames)

        package_id = project_module.identifier(name, project_module.PACKAGE_ID_LENGTH)
        used = _package_resources(specs, package_id)
        package_resources = [
            resources_by_id[resource_id]
            for resource_id in sorted(used)
            if resource_id in resources_by_id
        ]
        package_images = {item.resource_id: images[item.resource_id] for item in package_resources}
        displays = {
            inline.node_id: inline.element for spec in specs for inline in spec.inline
        }
        movieclips = _movie_clips(
            index, name, join=join, images=images, gaps=gaps
        )
        package_dir = project.package_dir(name)
        written = package.write_package(
            package_dir,
            name,
            specs,
            package_resources,
            package_images,
            displays,
            movieclips,
        )
        files.extend(project.relative(path) for path in written)
        # The ids the editor gives a resource are hashes; a caller that wants to
        # reference one by name reads the constants here instead of copying a
        # hash into code that a retyped layer name would then break.  Inline
        # leaves are listed too: on a screen they are the controls a caller
        # actually reaches for, and they have no description file of their own.
        ids_path = package_dir / f"{naming.class_name(name)}Ids.cs"
        ids_path.write_text(
            naming.csharp(name, sorted(_named_ids(specs))), encoding="utf-8"
        )
        files.append(project.relative(ids_path))

        # The report speaks both languages: a reader following a reference needs
        # the IR key, a reader opening the package needs the editor id.
        for spec in sorted(specs, key=lambda item: item.node_id):
            components_report.append(
                {
                    "package": name,
                    "node": _key_of(index, spec.node_id),
                    "id": spec.node_id,
                    "type": spec.node_type,
                    "size": list(spec.size),
                    "file": project.relative(
                        package.component_file(package_dir, spec.name, at_root=spec.at_root)
                    ),
                }
            )
        for resource in sorted(package_resources, key=lambda item: item.resource_id):
            resources_report.append(
                {
                    "package": name,
                    "resource": resource.resource_id,
                    "file": project.relative(
                        package_dir / package.IMAGES_DIR / resource.file_name
                    ),
                    "nine_slice": list(resource.border) if resource.border else None,
                }
            )
        for movie in sorted(movieclips, key=lambda item: item.resource_id):
            # Listed where the images are listed: the aggregate manifest hashes
            # what a stage reports, and a `.jta` nobody reports is a product no
            # determinism check covers.
            resources_report.append(
                {
                    "package": name,
                    "resource": movie.resource_id,
                    "file": project.relative(package_dir / package.IMAGES_DIR / movie.file_name),
                    "nine_slice": None,
                    "movie_clip": True,
                }
            )

        # One entry per screen: a package under ``screens/<directory>/`` holds an
        # interface per document, and a reader has to be able to open each of
        # them -- a report naming only the first would leave the rest unverified
        # by the assembly item.
        described = {_key_of(index, spec.node_id): spec.name for spec in specs}
        screen_entries = [
            {
                "id": key,
                "component": project.relative(
                    package.component_file(
                        package_dir, described.get(key, screen_name), at_root=True
                    )
                ),
            }
            for key, screen_name in root_names.items()
        ]
        screen_block: dict[str, Any] = {
            "kind": scope.get("kind"),
            "package": name,
            "module": scope.get("module"),
            "components": project.relative(package_dir / package.COMPONENTS_DIR),
            "images": project.relative(package_dir / package.IMAGES_DIR),
            "screens": screen_entries,
        }
        if screen_entries and primary_screen is None:
            # The run's entry: the first interface in package order.  Every screen
            # stays listed in its own package above.
            primary_screen = {
                "id": screen_entries[0]["id"],
                "package": name,
                "component": screen_entries[0]["component"],
            }
        report_packages.append(screen_block)

    if not report_packages:
        raise ValueError("no component description could be produced from the IR")

    report: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "project": project.description_location,
        "package": (primary_screen or report_packages[0])["package"],
        "packages": report_packages,
        "engine": "uiir",
        "design_size": list(design),
        "components": components_report,
        "resources": resources_report,
        # None, not an empty object: a library-only document legitimately has no
        # interface, and an empty mapping reads like a report that lost its
        # screen instead of stating that there is none.
        "screen": primary_screen,
        "gaps": gaps,
        "skipped_components": skipped_components,
        "renamed_components": renamed_components,
        "instance_renames": instance_renames,
        "removed_packages": removed_packages,
        "state_notes": state_notes,
        "slot_notes": slot_notes,
        # Naming decisions a reader would otherwise have to re-derive: a
        # multi-reading character, or two names that fold to one pinyin.
        "name_notes": name_notes,
        "unfilled_slots": wire.unfilled_slot_report(ir),
        "files": files,
        "fonts": dict(sorted(((ir.get("assets") or {}).get("fonts") or {}).items())),
        "warnings": warnings,
    }
    serialize.dump_json(report, out / STAGE / REPORT_NAME)
    manifest.write_stage(
        out,
        STAGE,
        {
            "status": "ok",
            "artifacts": [STAGE + "/" + REPORT_NAME],
            "input": input_record if input_record is not None else _stage_input(ir),
            "missing_fonts": _missing_fonts(ir),
        },
    )
    manifest.aggregate(out)
    manifest.write_run(out, {STAGE: time.perf_counter() - started})
    return report


def _design_size(
    ir: Mapping[str, Any], index: _Index, interface: str | None
) -> tuple[int, int]:
    """The resolution the editor project adapts to.

    The document canvas, not the project design target: a library-only file has
    no screen to read a size from, and the canvas is the box the art was drawn in
    either way.
    """
    if interface is not None:
        root_key = _screen_root(index, interface)
        if root_key is not None:
            return screen_canvas(ir, index, root_key)
    canvas = (ir.get("project") or {}).get("canvas")
    if isinstance(canvas, (list, tuple)) and len(canvas) == 2:
        return (_number(canvas[0], "canvas width"), _number(canvas[1], "canvas height"))
    raise ValueError("the IR records no canvas and no screen; nothing to position")


def _key_of(index: _Index, node_id: str) -> str:
    """The IR key an editor id came from, or the id itself when unknown."""
    for key in index.component_roots():
        if _id(key) == node_id:
            return key
    return node_id

