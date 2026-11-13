"""Orchestration of the fgui stage and its generation report (T-08).

Reads the classifier component tree and the asset slice record, writes the
FairyGUI project, and lands the report the design asks for.  Only
type / children / bbox and the resource records are consumed: the classifier's
evidence and confidence values are deliberately not read, so the artifacts are
identical whichever classifier mode produced the tree.
"""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping, Sequence

from psd2ui import manifest
from psd2ui.generate.fgui import (
    elements,
    package,
    project as project_module,
    schema,
    states as states_module,
)
from psd2ui.ir import canvas, serialize

STAGE = "06-fgui"
REPORT_SCHEMA = "psd2ui.fgui-report/1"
CLOSURE_SCHEMA = "psd2ui.fgui-closure/1"
REPORT_NAME = "report.json"
CLOSURE_NAME = "closure.json"

#: The border insets of a nine-slice resource, in the order slice.json uses.
NINE_SLICE_ORDER = ("left", "bottom", "right", "top")

TREE_STAGE = "02-classify"
SLICE_STAGE = "03-assets"
PARSE_STAGE = "01-parse"
TREE_NAME = "component-tree.json"
SLICE_NAME = "slice.json"
TEXT_NAME = "text.json"

_FALLBACK_WARNING = "font-fallback"
_NO_RESOURCE_WARNING = "image-without-resource"
_MISSING_SCREEN_WARNING = "missing-screen-component"

_CLOSURE_NOTES = (
    "FairyGUI Editor cannot be driven unattended, so schema closure is a human "
    "step: build the sample package with pyproject/scripts/fgui_minimal_closure.py, "
    "open the "
    "project it prints in the editor, confirm that no parse failure or missing "
    "resource is reported, then set verified to true and record what was observed. "
    "False means the closure has not been confirmed yet."
)


def sample_path(project: project_module.Project) -> str:
    """Where the minimal closure package lives inside *project* (FRD AC-6)."""
    return "/".join(
        (
            project.location,
            schema.SCHEMA.assets_dirname,
            package.SAMPLE_PACKAGE_NAME,
        )
    )

def load_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def stage_document(out_dir: str | Path, stage: str, name: str) -> Any:
    return load_json(Path(out_dir) / stage / name)


def stage_input(out_dir: str | Path) -> Mapping[str, Any] | None:
    """Carry the source document forward so the manifest stays consistent."""
    report = Path(out_dir) / PARSE_STAGE / manifest.STAGE_REPORT_NAME
    if not report.is_file():
        return None
    return load_json(report).get("input")


def own_text_record(
    node_id: str, nodes: Mapping[str, Any], texts: Mapping[str, Any]
) -> Mapping[str, Any] | None:
    """The text layer that describes *node_id*, searching its subtree.

    A text-input node owns no text layer of its own; its field takes the style of
    the first label inside it.
    """
    if node_id in texts:
        return texts[node_id]
    queue = list(nodes[node_id].get("children", ()))
    while queue:
        candidate = queue.pop(0)
        if candidate in texts:
            return texts[candidate]
        queue.extend(nodes[candidate].get("children", ()))
    return None


def owner_of(
    node_id: str, types: Mapping[str, str], parents: Mapping[str, str | None]
) -> str:
    """The component root a node belongs to: its nearest component-root ancestor.

    The walk starts at the node itself so a component root owns itself, and
    follows *parents* upwards.  A tree whose branch reaches the top without a
    component root is not a tree this stage can describe, so it raises instead
    of quietly claiming the node has no owner (design contract 7).
    """
    current: str | None = node_id
    while current is not None:
        if elements.is_component_root(types[current]):
            return current
        current = parents.get(current)
    raise ValueError(
        "node " + repr(node_id) + " has no component root above it: the tree has no root"
    )


def parent_map(nodes: Mapping[str, Any]) -> dict[str, str | None]:
    """The parent of every node; roots map to None."""
    parents: dict[str, str | None] = {node_id: None for node_id in nodes}
    for parent_id, node in nodes.items():
        for child_id in node.get("children", ()):
            parents[child_id] = parent_id
    return parents


def preorder(nodes: Mapping[str, Any], roots: Mapping[str, Any] | Sequence[str]) -> list[str]:
    """The nodes in depth-first tree order, roots first.

    Used to give inlined display objects a stable z-order: a parent leaf must be
    written before the leaves nested below it.  Nodes the roots cannot reach are
    appended in tree order so a malformed tree still yields a total order.
    """
    order: list[str] = []
    seen: set[str] = set()
    stack = list(reversed(list(roots)))
    while stack:
        node_id = stack.pop()
        if node_id in seen or node_id not in nodes:
            continue
        seen.add(node_id)
        order.append(node_id)
        stack.extend(reversed(list(nodes[node_id].get("children", ()))))
    for node_id in nodes:
        if node_id not in seen:
            order.append(node_id)
            seen.add(node_id)
    return order


def component_specs(tree: Mapping[str, Any]) -> list[package.ComponentSpec]:
    """One description skeleton per component root (design D-6).

    A leaf owns no description, so it gets no spec: it is inlined into its
    owner's description instead.  The display and warning passes read the tree
    directly, so they still see the leaves the specs leave out.
    """
    nodes = tree["nodes"]
    roots = set(tree["root"])
    # The entry point is the first root: its description is the package's Screen.
    entry = next(iter(tree["root"]), None)
    specs: list[package.ComponentSpec] = []
    for node_id, node in nodes.items():
        if not elements.is_component_root(node["type"]):
            continue
        left, top, right, bottom = node["bbox"]
        children = []
        for child_id in node.get("children", ()):
            child = nodes[child_id]
            child_bbox = child["bbox"]
            children.append(
                package.ChildInstance(
                    node_id=child_id,
                    name=child.get("name", child_id),
                    xy=(child_bbox[0] - left, child_bbox[1] - top),
                    size=(child_bbox[2] - child_bbox[0], child_bbox[3] - child_bbox[1]),
                )
            )
        specs.append(
            package.ComponentSpec(
                node_id=node_id,
                node_type=node["type"],
                size=(right - left, bottom - top),
                children=tuple(children),
                exported=node_id in roots,
                at_root=node_id == entry,
                name=node.get("name", node_id),
            )
        )
    return specs


def _border_insets(value: object) -> tuple[int, int, int, int] | None:
    """A nine-slice border from the slice record, or None when it is not one."""
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    left, bottom, right, top = (int(item) for item in value)
    return (left, bottom, right, top)


def resource_specs(slice_record: Mapping[str, Any]) -> list[package.ResourceSpec]:
    specs = []
    for resource_id, record in slice_record["resources"].items():
        border = record.get("border")
        specs.append(
            package.ResourceSpec(
                resource_id=resource_id,
                size=(int(record["size"][0]), int(record["size"][1])),
                # A nine-slice border is exactly four insets.  Writing a shorter
                # or longer tuple would emit a scale9grid the editor reads as a
                # different rectangle -- a stretched picture, not an error -- so
                # the arity is checked here, once, where the resource is built.
                border=_border_insets(border),
            )
        )
    return specs


def owner_offset(
    node_id: str,
    nodes: Mapping[str, Any],
    types: Mapping[str, str],
    parents: Mapping[str, str | None],
) -> tuple[int, int]:
    """Where a node's display object sits inside its owning component.

    The offset is bbox(node) - bbox(owner) with owner the nearest component-root
    ancestor, not the direct parent, so nesting several inlined levels cannot
    accumulate a wrong shift (design D-6).  A component root is its own owner and
    sits at the origin.  A branch the tree gives no owner is not a tree this
    stage can describe, so the error propagates from owner_of exactly as the
    granularity contract states, before anything is written.
    """
    owner = owner_of(node_id, types, parents)
    if owner == node_id:
        return (0, 0)
    bbox = nodes[node_id]["bbox"]
    owner_bbox = nodes[owner]["bbox"]
    return (bbox[0] - owner_bbox[0], bbox[1] - owner_bbox[1])


def display_elements(
    tree: Mapping[str, Any],
    slice_record: Mapping[str, Any],
    texts: Mapping[str, Any],
) -> dict[str, Any]:
    """The display object each node owns, or None when it only groups children.

    Reads the tree rather than the specs, because the display objects a leaf
    needs are exactly what the specs leave out.  Text and image objects are
    positioned relative to their owning component; only a component root's own
    display object (an input field) uses its own origin.
    """
    nodes = tree["nodes"]
    types = {node_id: node["type"] for node_id, node in nodes.items()}
    parents = parent_map(nodes)
    usage = {entry["node"]: entry["resource"] for entry in slice_record["usages"]}
    elements_by_node: dict[str, Any] = {}
    for node_id, node in nodes.items():
        mapping = elements.editor_element(node["type"])
        if mapping.display is None:
            elements_by_node[node_id] = None
            continue
        left, top, right, bottom = node["bbox"]
        size = (right - left, bottom - top)
        xy = owner_offset(node_id, nodes, types, parents)
        name = node.get("name", node_id)
        if mapping.display == schema.SCHEMA.display_image_tag:
            # An image node without a sliced bitmap has nothing to draw; the
            # degradation is reported through collect_warnings rather than
            # aborting the whole run for one missing picture.
            resource_id = usage.get(node_id)
            elements_by_node[node_id] = (
                None
                if resource_id is None
                else package.image_display(node_id, name, xy, size, resource_id)
            )
        else:
            elements_by_node[node_id] = package.text_display(
                node_id,
                name,
                xy,
                size,
                own_text_record(node_id, nodes, texts),
                is_input=node["type"] == "input",
            )
    return elements_by_node


def attach_inline(
    specs: Sequence[package.ComponentSpec],
    tree: Mapping[str, Any],
    displays: Mapping[str, Any],
) -> list[package.ComponentSpec]:
    """Give every component root the leaves it owns as inline display objects.

    Runs after display_elements, whose already-built element is what makes a
    leaf drawable.  Ownership follows the tree, not the direct parent (design
    contract 7).  A leaf with no display object (a picture with no sliced
    bitmap) is left out; collect_warnings reports it.
    """
    nodes = tree["nodes"]
    types = {node_id: node["type"] for node_id, node in nodes.items()}
    parents = parent_map(nodes)
    inline_by_owner: dict[str, list[package.InlineDisplay]] = {}
    for node_id in preorder(nodes, tree.get("root", ())):
        node = nodes[node_id]
        if elements.is_component_root(node["type"]):
            continue
        element = displays.get(node_id)
        if element is None:
            continue
        owner = owner_of(node_id, types, parents)
        if node["bbox"] == nodes[owner]["bbox"]:
            # An artwork that covers its component is a background: the editor
            # does not stretch it on its own, so the description has to say the
            # width and height follow.  A leaf with insets keeps them.
            element.append(package.relation_element())
        inline_by_owner.setdefault(owner, []).append(
            package.InlineDisplay(node_id=node_id, element=element)
        )
    return [
        replace(spec, inline=tuple(inline_by_owner.get(spec.node_id, ()))) for spec in specs
    ]

#: The state-to-page rule is shared with the IR generator: two copies would let a
#: button built by one of them show the wrong picture in a state.
_STATE_PAGES = states_module.STATE_PAGES
_gear_pages = states_module.gear_pages


def wire_button_states(
    specs: Sequence[package.ComponentSpec],
    tree: Mapping[str, Any],
) -> list[package.ComponentSpec]:
    """Give button-family components their state controller and display gears.

    A leaf whose name carries ``@state`` markers is the artwork for exactly
    those controller pages, so it is shown through a gearDisplay rather than
    drawn unconditionally.  The controller itself is only added when the
    component actually owns state art; a stateless button keeps the plain
    description it had before.
    """
    nodes = tree["nodes"]
    wired: list[package.ComponentSpec] = []
    for spec in specs:
        mapping = elements.editor_element(spec.node_type)
        if mapping.extension != schema.SCHEMA.extension_button_value:
            wired.append(spec)
            continue
        states_by_node = {
            inline.node_id: tuple(nodes[inline.node_id].get("states", ()))
            for inline in spec.inline
            if nodes[inline.node_id].get("states")
        }
        present = {
            state
            for states in states_by_node.values()
            for state in states
            if state in _STATE_PAGES
        }
        if not present:
            wired.append(spec)
            continue
        inline_by_id = {inline.node_id: inline for inline in spec.inline}
        for node_id, own_states in states_by_node.items():
            pages = _gear_pages(own_states, present)
            if pages is not None:
                inline_by_id[node_id].element.append(package.gear_display_element(pages))
        wired.append(
            # The page list is the state rule's, not the schema's: the rule owns
            # the state-to-page mapping the pages have to agree with.
            replace(spec, controller_pages=states_module.BUTTON_PAGES)
        )
    return wired


def wire_button_slots(
    specs: Sequence[package.ComponentSpec],
    tree: Mapping[str, Any],
    package_id: str,
) -> list[package.ComponentSpec]:
    """Lift a button's title and icon slots onto its instance attributes.

    The ``#slot=title`` text child becomes the editor's ``title`` child object
    -- renamed, its text carried by the instance instead -- and the
    ``#slot=icon`` picture child becomes the ``icon`` loader whose package
    reference rides the instance the same way.  That split (child object
    without content, value on the instance) is the final shape of the official
    psd2fgui and of the editor's own samples.  A slot outside a button, or a
    picture without a resource, is left exactly as it was.
    """
    nodes = tree["nodes"]
    wired: list[package.ComponentSpec] = []
    for spec in specs:
        mapping = elements.editor_element(spec.node_type)
        if mapping.extension != schema.SCHEMA.extension_button_value:
            wired.append(spec)
            continue
        inline_by_id = {inline.node_id: inline for inline in spec.inline}
        title: str | None = None
        icon: str | None = None
        for node_id, node in nodes.items():
            slot = node.get("slot")
            if node_id not in inline_by_id or slot is None:
                continue
            element = inline_by_id[node_id].element
            if slot == schema.SCHEMA.display_title_name_value and (
                element.tag == schema.SCHEMA.display_text_tag
            ):
                title = element.get(schema.SCHEMA.text_value_attr, "")
                element.set(schema.SCHEMA.display_name_attr, schema.SCHEMA.display_title_name_value)
                del element.attrib[schema.SCHEMA.text_value_attr]
            elif slot == schema.SCHEMA.display_icon_name_value and (
                element.tag == schema.SCHEMA.display_image_tag
            ):
                resource_id = element.get(schema.SCHEMA.display_src_attr)
                if resource_id is None:
                    continue
                element.tag = schema.SCHEMA.display_loader_tag
                element.set(
                    schema.SCHEMA.display_name_attr, schema.SCHEMA.display_icon_name_value
                )
                del element.attrib[schema.SCHEMA.display_src_attr]
                icon = schema.SCHEMA.loader_url_scheme_value + package_id + resource_id
        wired.append(
            replace(
                spec,
                instance_title=title,
                instance_icon=icon,
                instance_checked=mapping.checkable,
            )
        )
    return wired


def collect_warnings(
    tree: Mapping[str, Any],
    slice_record: Mapping[str, Any],
    texts: Mapping[str, Any],
) -> list[dict[str, str]]:
    """Generation-time notices: substitutions made upstream, and gaps here.

    Reads the tree, not the specs, so an image leaf the granularity rule inlines
    is still checked for its bitmap.
    """
    warnings: list[dict[str, str]] = []
    for node_id in sorted(texts):
        record = texts[node_id]
        if record.get("font_source") == "fallback":
            warnings.append(
                {
                    "code": _FALLBACK_WARNING,
                    "detail": (
                        node_id
                        + ": requested "
                        + repr(record.get("requested_font"))
                        + ", used "
                        + repr(record.get("font"))
                    ),
                }
            )
    used = {entry["node"] for entry in slice_record["usages"]}
    for node_id, node in tree["nodes"].items():
        if node["type"] == "image" and node_id not in used:
            warnings.append(
                {
                    "code": _NO_RESOURCE_WARNING,
                    "detail": (
                        node_id
                        + ": no sliced bitmap in 03-assets, written without a display object"
                    ),
                }
            )
    return warnings


def closure_path(out_dir: str | Path) -> Path:
    return Path(out_dir) / STAGE / CLOSURE_NAME


def ensure_closure(out_dir: str | Path, project: project_module.Project) -> Path:
    """Create the closure record when absent, and never overwrite a human's one."""
    path = closure_path(out_dir)
    if path.is_file():
        return path
    return serialize.dump_json(
        {
            "schema": CLOSURE_SCHEMA,
            "verified": False,
            "editor_version": schema.EDITOR_VERSION,
            "sample_path": sample_path(project),
            "notes": _CLOSURE_NOTES,
        },
        path,
    )


def closure_verified(out_dir: str | Path) -> bool:
    """Whether a human has confirmed the sample project in the editor."""
    path = closure_path(out_dir)
    if not path.is_file():
        return False
    return bool(load_json(path).get("verified"))


def screen_block(
    tree: Mapping[str, Any],
    specs: Sequence[package.ComponentSpec],
    project: project_module.Project,
    package_dir: Path,
) -> tuple[dict[str, Any], dict[str, str] | None]:
    """The report's screen block, plus a warning when the entry is missing.

    The children are the ids of the main component's displayList items in order,
    which is the tree root's direct children that produced an item (design
    contract 2, AC-10).  A child that produced no item (a picture with no sliced
    bitmap) is omitted here exactly as it is omitted from the displayList, and
    collect_warnings reports it as image-without-resource, so the block never
    claims an object the editor cannot draw.  When the root has no component
    description the block still names the expected path and a warning records
    the gap, rather than pretending the component exists.
    """
    roots = list(tree.get("root", ()))
    nodes = tree.get("nodes", {})
    by_id = {spec.node_id: spec for spec in specs}
    root_id = roots[0] if roots else ""
    spec = by_id.get(root_id)
    if spec is None or not elements.is_component_root(spec.node_type):
        node = nodes.get(root_id, {})
        name = node.get("name", root_id)
        return (
            {
                "id": root_id,
                "name": name,
                "component": project.relative(
                    package_dir / (name + package.COMPONENT_SUFFIX)
                ),
                "children": [],
            },
            {
                "code": _MISSING_SCREEN_WARNING,
                "detail": (
                    repr(root_id)
                    + ": the component-tree root has no component description, expected "
                    + name
                    + package.COMPONENT_SUFFIX
                ),
            },
        )
    inline_ids = {item.node_id for item in spec.inline}
    children_ids = []
    for child in spec.children:
        child_node = nodes.get(child.node_id, {})
        if elements.is_component_root(child_node.get("type", "")) or child.node_id in inline_ids:
            children_ids.append(child.node_id)
    return (
        {
            "id": spec.node_id,
            "name": spec.name,
            "component": project.relative(
                package_dir / (spec.name + package.COMPONENT_SUFFIX)
            ),
            "children": children_ids,
        },
        None,
    )


def build_report(out_dir: str | Path, project: project_module.Project) -> dict[str, Any]:
    """Produce the generation report and write the project it describes."""
    tree = stage_document(out_dir, TREE_STAGE, TREE_NAME)
    slice_record = stage_document(out_dir, SLICE_STAGE, SLICE_NAME)
    texts = stage_document(out_dir, PARSE_STAGE, TEXT_NAME)["layers"]

    specs = component_specs(tree)
    resources = resource_specs(slice_record)
    displays = display_elements(tree, slice_record, texts)
    specs = attach_inline(specs, tree, displays)
    specs = wire_button_states(specs, tree)
    specs = wire_button_slots(
        specs,
        tree,
        project_module.identifier(project.package_name, project_module.PACKAGE_ID_LENGTH),
    )

    source_dir = Path(out_dir) / SLICE_STAGE
    images = {
        resource_id: (source_dir / record["file"]).read_bytes()
        for resource_id, record in slice_record["resources"].items()
    }
    package_dir = project.package_dir(project.package_name)
    package.write_package(
        package_dir, project.package_name, specs, resources, images, displays
    )
    components = []
    for spec in sorted(specs, key=lambda item: item.node_id):
        mapping = elements.editor_element(spec.node_type)
        components.append(
            {
                "node": spec.node_id,
                "type": spec.node_type,
                "element": mapping.element,
                "extension": mapping.extension,
                "file": project.relative(
                    package.component_file(package_dir, spec.name, at_root=spec.at_root)
                ),
            }
        )

    screen, screen_warning = screen_block(tree, specs, project, package_dir)
    warnings = collect_warnings(tree, slice_record, texts)
    if screen_warning is not None:
        warnings.append(screen_warning)

    report = {
        "schema": REPORT_SCHEMA,
        "project": project.description_location,
        "package": project.package_name,
        "design_size": list(project.design_size),
        "nine_slice_order": list(NINE_SLICE_ORDER),
        "components": components,
        "screen": screen,
        "resources": [
            {
                "resource": resource.resource_id,
                "file": project.relative(package_dir / package.IMAGES_DIR / resource.file_name),
                "nine_slice": list(resource.border) if resource.border else None,
            }
            for resource in sorted(resources, key=lambda item: item.resource_id)
        ],
        "schema_evidence": {
            "source": "editor-type-definitions+editor-generated-project",
            "path": Path(schema.EDITOR_TYPE_DEFINITIONS.path).name,
            "closure_verified": closure_verified(out_dir),
            "editor_version": schema.EDITOR_VERSION,
            "sources": schema.evidence_records(),
        },
        "warnings": warnings,
    }
    serialize.dump_json(report, Path(out_dir) / STAGE / REPORT_NAME)
    return report


def generate(
    out_dir: str | Path,
    project_dir: str | Path,
    *,
    design_size: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """Run the fgui stage into *out_dir* and return the generation report.

    *design_size* defaults to the canvas the component tree states, so a screen
    authored at 720x1440 lands in a 720x1440 project instead of one shaped by a
    generator constant.  An explicit value still wins: a document whose canvas
    is not the design size has to be able to say so.
    """
    started = time.perf_counter()
    document = stage_input(out_dir)
    name = project_module.document_name(document)
    if design_size is None:
        design_size = canvas.design_resolution(stage_document(out_dir, TREE_STAGE, TREE_NAME))
    project = project_module.ensure_project(project_dir, name, design_size)

    ensure_closure(out_dir, project)
    report = build_report(out_dir, project)

    manifest.write_stage(
        out_dir,
        STAGE,
        {
            "status": "ok",
            "artifacts": [STAGE + "/" + REPORT_NAME, STAGE + "/" + CLOSURE_NAME],
            "input": document,
        },
    )
    manifest.aggregate(out_dir)
    manifest.write_run(out_dir, {STAGE: time.perf_counter() - started})
    return report
