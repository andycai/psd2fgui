"""Package description and component descriptions (design contracts 5 and 7).

A package is written from the specs it is handed (design D-2).  Only the nodes
the granularity rule calls component roots get a description file; a leaf (an
image or a label) is written as a display object inside the description of its
owning component, so the number of descriptions equals the number of component
roots (FRD AC-2, AC-11).

A component displayList therefore mixes two kinds of item, in tree order: a
component-root child becomes a component reference, and a leaf becomes the
image/text display object of the leaf itself.  File names use the tree's display
names while every id reference keeps the node id (design D-7, FRD AC-12).
"""

from __future__ import annotations

import re
import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from psd2ui.generate.fgui import elements, project as project_module, schema, xmlwrite

IMAGE_SUFFIX = ".png"
COMPONENT_SUFFIX = ".xml"

#: A package keeps its two kinds of file apart: descriptions under components/,
#: pictures under images/.  The editor reads the directory from each resource
#: path attribute, so the constants here and the attributes below are one
#: decision; the editor's own sample package (assets/Basics) is arranged the
#: same way.
COMPONENTS_DIR = "components"
IMAGES_DIR = "images"

#: Component names and resource ids become file names.  The classifier derives
#: display names from this alphabet, but a tree is an external input, so the
#: write boundary re-checks it rather than trusting the producer (defense in
#: depth against a name such as "../evil" escaping the package directory).
_SAFE_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")


def safe_segment(value: str, kind: str) -> str:
    """Return *value* when it is a safe single path segment, otherwise raise."""
    if not _SAFE_SEGMENT.fullmatch(value):
        raise ValueError(kind + " " + repr(value) + " is not a usable path segment")
    return value

#: Package name of the minimal project used for the editor closure check (AC-6).
SAMPLE_PACKAGE_NAME = "minimal"


@dataclass(frozen=True)
class ChildInstance:
    """A component-root child placed inside its parent component.

    *node_id* is the component being placed -- what ``src`` names.  *display_id*
    is the item id of this particular placement, which the editor requires to be
    unique inside one displayList; two instances of one component therefore
    differ here while sharing ``src``.  An empty *display_id* falls back to
    *node_id*, which is what a caller that places a component once can pass.

    *order* is the position in the owner's displayList.  It exists because the
    two lists below are collected separately -- component instances and inlined
    leaves -- and concatenating them would move every leaf behind every
    component: the background would end up on top of the screen it backs.
    """

    node_id: str
    name: str
    xy: tuple[int, int]
    size: tuple[int, int]
    display_id: str = ""
    order: int = 0
    #: The package that *describes* the component, when it is not this one.  The
    #: editor writes a reference as ``src`` + ``pkg`` + ``fileName``: measured on
    #: the editor's own project, 1224 references, all three present, ``pkg`` being
    #: the target's ``package.xml`` id and ``fileName`` its ``path + name``.
    pkg: str = ""
    file_name: str = ""
    #: What *this placement* shows instead of the component's own slots, from the
    #: `#override=title` / `#override=icon` layers beside it (plan v2 §6.5).  Kept
    #: on the placement rather than on the description: one description serves
    #: every instance of the component, so a value stored there would show on all
    #: of them.  None means "use the description's value".
    title: str | None = None
    icon: str | None = None
    #: The placement sits inside a hidden group, so the editor must hide it.  An
    #: instance owns a display object of its own, unlike a plain group's leaves,
    #: but the group that hid it does not, so the hiding has to be written here.
    hidden: bool = False
    #: The id of the advanced group this placement belongs to, or empty.  An
    #: advanced group owns no display object of its own: the editor links it to
    #: its members by id, and only the members carry the link.
    group: str = ""


@dataclass(frozen=True)
class InlineDisplay:
    """A leaf written as a display object inside its owner's displayList.

    The geometry and the display name live only on *element*: it is already
    positioned relative to the owning component and already named, so keeping a
    second copy here could only drift from what is written (design D-6).
    """

    node_id: str
    element: ET.Element
    order: int = 0


@dataclass(frozen=True)
class ComponentSpec:
    """One component root, ready to be written as a description."""

    node_id: str
    node_type: str
    size: tuple[int, int]
    children: tuple[ChildInstance, ...] = ()
    exported: bool = False
    #: True for a package's screen components: their descriptions live at the
    #: package root, not under ``components/``.  A flag rather than a name test,
    #: because a library package may well own a component that happens to be
    #: called after a screen -- and that one belongs under ``components/``.
    at_root: bool = False
    #: Display name from the component tree (design D-7).
    name: str = ""
    #: Leaves owned by this component, inlined into its displayList (design D-6).
    inline: tuple[InlineDisplay, ...] = ()
    #: The component's own display object, when the layer that declared it is
    #: itself the artwork -- an ``#input`` on a type layer is the field's text.
    #: Distinct from ``inline``: that one holds the *children*, this one is
    #: inserted by :func:`component_element` according to the element's rule
    #: (an input is drawn on top of the plate it belongs to).
    own_display: ET.Element | None = None
    #: Pages of the button-state controller, when the component owns state art.
    controller_pages: str | None = None
    #: Lifted instance attributes of a button: its title and icon URL.
    instance_title: str | None = None
    instance_icon: str | None = None
    #: Whether a checkable button starts out checked on its instances.
    instance_checked: bool = False


@dataclass(frozen=True)
class MovieClipSpec:
    """One frame-animation resource: a `.jta` file and its bytes.

    Separate from :class:`ResourceSpec` because the two are declared differently
    (``<movieclip>`` vs ``<image>``), live in different files, and carry
    different payloads -- a `.jta` already holds its own pictures, so it has no
    nine-slice border and no entry in the image map.
    """

    resource_id: str
    #: The file name the editor declares, suffix included (``x.jta``).
    file_name: str
    payload: bytes


@dataclass(frozen=True)
class ResourceSpec:
    """One image resource of the package, with its nine-slice border."""

    resource_id: str
    size: tuple[int, int]
    #: Border insets in slice.json order: left, bottom, right, top.
    border: tuple[int, int, int, int] | None = None

    @property
    def stretchable(self) -> bool:
        return self.border is not None

    @property
    def file_name(self) -> str:
        return self.resource_id + IMAGE_SUFFIX

    def scale9grid(self) -> str | None:
        """The editor rectangle for this border, or None when not stretchable.

        The editor stores a rectangle (x, y, width, height) whose origin is the
        top-left inset and whose size is the stretchable middle; the right and
        bottom insets are the remainder of the image (schema evidence
        editor-package-description).
        """
        if self.border is None:
            return None
        left, bottom, right, top = self.border
        width, height = self.size
        return f"{left},{top},{width - left - right},{height - top - bottom}"


def _size_text(size: tuple[int, int]) -> str:
    return f"{size[0]},{size[1]}"


def movie_display(
    node_id: str,
    name: str,
    xy: tuple[int, int],
    size: tuple[int, int],
    resource_id: str,
) -> ET.Element:
    """The display object for a frame animation, positioned relative to its owner.

    ``src`` names the `<movieclip>` resource of ``package.xml``, which is the
    ``.jta`` this run wrote; a `<jta>` element names nothing else.
    """
    return xmlwrite.element(
        schema.SCHEMA.display_movie_tag,
        [
            (schema.SCHEMA.display_id_attr, node_id),
            (schema.SCHEMA.display_name_attr, name),
            (schema.SCHEMA.display_src_attr, resource_id),
            (schema.SCHEMA.display_xy_attr, _size_text(xy)),
            (schema.SCHEMA.display_size_attr, _size_text(size)),
        ],
    )


def list_display(
    node_id: str,
    name: str,
    xy: tuple[int, int],
    size: tuple[int, int],
    default_item: str,
) -> ET.Element:
    """The `<list>` display object: a scrolling container with an item template.

    ``default_item`` is a ``ui://<package id><item id>`` URL.  The editor requires
    it on every list it writes (25 of 25 in the recorded project), and it is what
    each `<item>` inherits when it overrides nothing.
    """
    return xmlwrite.element(
        schema.SCHEMA.display_list_object_tag,
        [
            (schema.SCHEMA.display_id_attr, node_id),
            (schema.SCHEMA.display_name_attr, name),
            (schema.SCHEMA.display_xy_attr, _size_text(xy)),
            (schema.SCHEMA.display_size_attr, _size_text(size)),
            (
                schema.SCHEMA.component_overflow_attr,
                schema.SCHEMA.component_overflow_scroll_value,
            ),
            (schema.SCHEMA.display_list_default_item_attr, default_item),
        ],
    )


def list_item(
    *,
    icon: str | None = None,
    title: str | None = None,
) -> ET.Element:
    """One row of a `<list>`: which picture and caption it shows."""
    attributes: list[tuple[str, str]] = []
    if title is not None:
        attributes.append((schema.SCHEMA.display_list_item_title_attr, title))
    if icon is not None:
        attributes.append((schema.SCHEMA.display_list_item_icon_attr, icon))
    return xmlwrite.element(schema.SCHEMA.display_list_item_tag, attributes)


def image_display(
    node_id: str,
    name: str,
    xy: tuple[int, int],
    size: tuple[int, int],
    resource_id: str,
) -> ET.Element:
    """The display object for a bitmap node, positioned relative to its owner."""
    return xmlwrite.element(
        schema.SCHEMA.display_image_tag,
        [
            (schema.SCHEMA.display_id_attr, node_id),
            (schema.SCHEMA.display_name_attr, name),
            (schema.SCHEMA.display_src_attr, resource_id),
            (schema.SCHEMA.display_xy_attr, _size_text(xy)),
            (schema.SCHEMA.display_size_attr, _size_text(size)),
        ],
    )

def gear_display_element(pages: str) -> ET.Element:
    """The gear that shows an artwork only on the button controller's *pages*."""
    return xmlwrite.element(
        schema.SCHEMA.gear_display_tag,
        [
            (
                schema.SCHEMA.gear_display_controller_attr,
                schema.SCHEMA.controller_button_name_value,
            ),
            (schema.SCHEMA.gear_display_pages_attr, pages),
        ],
    )


def relation_element() -> ET.Element:
    """The relation that makes an artwork follow its component's size.

    ``target=""`` means the owning component itself; the pair says the width
    follows the width and the height the height, which is what the button
    sample writes for every artwork that covers the whole box.
    """
    return xmlwrite.element(
        schema.SCHEMA.relation_tag,
        [
            (schema.SCHEMA.relation_target_attr, schema.SCHEMA.relation_target_parent_value),
            (schema.SCHEMA.relation_side_pair_attr, schema.SCHEMA.relation_full_side_pair_value),
        ],
    )


def text_display(
    node_id: str,
    name: str,
    xy: tuple[int, int],
    size: tuple[int, int],
    record: Mapping[str, Any] | None,
    *,
    is_input: bool = False,
) -> ET.Element:
    """The display object for a text node; *record* is a parsed text layer."""
    attributes: list[tuple[str, str]] = [
        (schema.SCHEMA.display_id_attr, node_id),
        (schema.SCHEMA.display_name_attr, name),
        (schema.SCHEMA.display_xy_attr, _size_text(xy)),
        (schema.SCHEMA.display_size_attr, _size_text(size)),
    ]
    # An input field starts empty: the text of the label inside it is a separate
    # object of the tree and is written as its own inline display object, so
    # copying it here would draw the placeholder twice.
    content = "" if is_input else ("" if record is None else str(record.get("text", "")))
    if record is not None:
        attributes.append((schema.SCHEMA.text_font_attr, str(record["font"])))
        attributes.append(
            (schema.SCHEMA.text_font_size_attr, str(round(float(record["font_size"]))))
        )
        attributes.append((schema.SCHEMA.text_color_attr, str(record["fill_color"]).lower()))
        # The paragraph style and the layer opacity are how the document drew
        # the text; left is the editor default, so it is written only as
        # center/right, and a Photoshop justification has no editor value.
        if record.get("align") in (
            schema.SCHEMA.text_align_center_value,
            schema.SCHEMA.text_align_right_value,
        ):
            attributes.append((schema.SCHEMA.text_align_attr, str(record["align"])))
        attributes.append(
            (schema.SCHEMA.text_valign_attr, schema.SCHEMA.text_valign_middle_value)
        )
        opacity = record.get("opacity")
        if opacity is not None and int(opacity) < 255:
            attributes.append(
                (schema.SCHEMA.display_alpha_attr, f"{int(opacity) / 255:.2f}")
            )
    attributes.append((schema.SCHEMA.text_auto_size_attr, schema.SCHEMA.text_auto_size_none_value))
    if is_input or ("\n" not in content and "\r" not in content):
        attributes.append(
            (schema.SCHEMA.text_single_line_attr, schema.SCHEMA.text_single_line_true_value)
        )
    attributes.append((schema.SCHEMA.text_value_attr, content))
    if is_input:
        attributes.append((schema.SCHEMA.text_input_attr, schema.SCHEMA.resource_exported_value))
    return xmlwrite.element(schema.SCHEMA.display_text_tag, attributes)


def _extension_element(element: elements.EditorElement) -> ET.Element | None:
    if element.extension is None:
        return None
    if element.extension == schema.SCHEMA.extension_button_value:
        attributes = []
        if element.checkable:
            attributes.append(
                (
                    schema.SCHEMA.extension_button_mode_attr,
                    schema.SCHEMA.extension_button_mode_check_value,
                )
            )
        return xmlwrite.element(schema.SCHEMA.extension_button_tag, attributes)
    if element.extension == schema.SCHEMA.extension_slider_value:
        return xmlwrite.element(schema.SCHEMA.extension_slider_tag)
    if element.extension == schema.SCHEMA.extension_combobox_value:
        return xmlwrite.element(schema.SCHEMA.extension_combobox_tag)
    raise ValueError("no extension element declared for " + element.extension)


def component_element(
    spec: ComponentSpec,
    own_display: ET.Element | None,
    children: Iterable[ET.Element],
    mapping: elements.EditorElement,
) -> ET.Element:
    """Build one component description from its spec and its display objects."""
    attributes: list[tuple[str, str]] = [
        (schema.SCHEMA.component_size_attr, _size_text(spec.size))
    ]
    if mapping.extension is not None:
        attributes.append((schema.SCHEMA.component_extension_attr, mapping.extension))
    if mapping.scroll:
        attributes.append(
            (schema.SCHEMA.component_overflow_attr, schema.SCHEMA.component_overflow_scroll_value)
        )

    items = list(children)
    if own_display is not None:
        if mapping.display_on_top:
            items.append(own_display)
        else:
            items.insert(0, own_display)
    # A hidden artwork and a gated artwork are the same thing to the editor only
    # while the gear is absent: once a gearDisplay decides when a state layer
    # shows, a written `visible="false"` would hide it in its own state too.
    # Checked over the finished list, because own_display joins it above.
    for item in items:
        if any(child.tag == schema.SCHEMA.gear_display_tag for child in item):
            item.attrib.pop(schema.SCHEMA.display_visible_attr, None)

    body: list[ET.Element] = []
    if spec.controller_pages is not None:
        # The editor sample writes the controller before the displayList, so
        # the description it re-reads keeps that element order.
        body.append(
            xmlwrite.element(
                schema.SCHEMA.controller_tag,
                [
                    (
                        schema.SCHEMA.controller_name_attr,
                        schema.SCHEMA.controller_button_name_value,
                    ),
                    (schema.SCHEMA.controller_pages_attr, spec.controller_pages),
                ],
            )
        )
    body.append(xmlwrite.element(schema.SCHEMA.display_list_tag, [], items))

    extension = _extension_element(mapping)
    if extension is not None:
        body.append(extension)
    return xmlwrite.element(schema.SCHEMA.component_root_tag, attributes, body)


def group_element(
    node_id: str,
    name: str,
    xy: tuple[int, int],
    size: tuple[int, int],
) -> ET.Element:
    """An advanced group: the one group kind that survives publishing.

    It comes after the members it owns in the displayList, because it draws
    nothing -- its only job is to give one control (position, visibility) a
    handle on the block.  A group nested in another group names the outer one
    through the same ``group`` attribute every member uses, so the runtime
    chains the two: ``GObject.Setup_AfterAdd`` reads a group index for every
    display object and ``internalVisible`` walks the chain.  Measured: none of
    the recorded project's 27 groups is nested, so this shape is derived from
    the runtime rather than read off the editor.
    """
    attributes: list[tuple[str, str]] = [
        (schema.SCHEMA.display_id_attr, node_id),
        (schema.SCHEMA.display_name_attr, name),
        (schema.SCHEMA.display_xy_attr, _size_text(xy)),
        (schema.SCHEMA.display_size_attr, _size_text(size)),
        (schema.SCHEMA.display_group_advanced_attr, schema.SCHEMA.display_group_advanced_value),
    ]
    return xmlwrite.element(schema.SCHEMA.display_group_tag, attributes)


def child_instance_element(
    child: ChildInstance,
    child_spec: ComponentSpec | None = None,
) -> ET.Element:
    """A component-root child referenced from inside its parent component.

    The reference is by node id (src), which the rename to display names
    deliberately leaves untouched (design D-7).  A button child whose title
    and icon were lifted from its own description carries them here, on the
    instance, which is where the editor's samples and the official psd2fgui
    both put them.
    """
    attributes: list[tuple[str, str]] = [
        (schema.SCHEMA.display_id_attr, child.display_id or child.node_id),
        (schema.SCHEMA.display_name_attr, child.name),
        (schema.SCHEMA.display_src_attr, child.node_id),
    ]
    if child.file_name:
        # ``fileName`` and ``pkg`` are written together and only together: a
        # reference that names another package without its file is a reference
        # the editor cannot resolve, and one that names a file without a package
        # points at this package instead.
        attributes.append((schema.SCHEMA.display_file_name_attr, child.file_name))
        attributes.append((schema.SCHEMA.display_pkg_attr, child.pkg))
    attributes += [
        (schema.SCHEMA.display_xy_attr, _size_text(child.xy)),
        (schema.SCHEMA.display_size_attr, _size_text(child.size)),
    ]
    if child.hidden:
        # A plain group owns no display object, so hiding one of its instances can
        # only be written on the instance.
        attributes.append(
            (schema.SCHEMA.display_visible_attr, schema.SCHEMA.display_visible_false_value)
        )
    if child.group:
        # An advanced group is a sibling of its members, so the member is the only
        # place the link can be written.
        attributes.append((schema.SCHEMA.display_group_attr, child.group))
    lifted: list[ET.Element] = []
    # The placement's own override wins over the description's lifted value: that
    # is what makes one shared button component serve every caption in a product.
    title = child.title if child.title is not None else (
        child_spec.instance_title if child_spec is not None else None
    )
    icon = child.icon if child.icon is not None else (
        child_spec.instance_icon if child_spec is not None else None
    )
    if title or icon or (child_spec is not None and child_spec.instance_checked):
        props: list[tuple[str, str]] = []
        if title is not None:
            props.append((schema.SCHEMA.extension_button_title_attr, title))
        if icon is not None:
            props.append((schema.SCHEMA.extension_button_icon_attr, icon))
        if child_spec is not None and child_spec.instance_checked:
            # A checkable button starts out checked, the default the official
            # psd2fgui writes for its CheckButton instances -- on the instance,
            # which is the only place the pinned editor samples carry it.
            props.append(
                (
                    schema.SCHEMA.extension_button_checked_attr,
                    schema.SCHEMA.extension_button_checked_true_value,
                )
            )
        lifted.append(xmlwrite.element(schema.SCHEMA.extension_button_tag, props))
    return xmlwrite.element(schema.SCHEMA.display_component_tag, attributes, lifted)


def _package_element(
    package_name: str,
    components: Sequence[ComponentSpec],
    resources: Sequence[ResourceSpec],
    movieclips: Sequence[MovieClipSpec] = (),
) -> ET.Element:
    entries: list[ET.Element] = []
    for spec in sorted(components, key=lambda item: item.node_id):
        attributes = [
            (schema.SCHEMA.resource_id_attr, spec.node_id),
            (schema.SCHEMA.resource_name_attr, spec.name + COMPONENT_SUFFIX),
            # A package's screen components sit at the package root; every
            # other description goes to components/.  This is the only layout
            # difference between an interface package and a library package.
            (
                schema.SCHEMA.resource_path_attr,
                schema.SCHEMA.resource_path_value
                if spec.at_root
                else schema.SCHEMA.resource_path_components,
            ),
        ]
        if spec.exported:
            attributes.append(
                (schema.SCHEMA.resource_exported_attr, schema.SCHEMA.resource_exported_value)
            )
        entries.append(xmlwrite.element(schema.SCHEMA.package_component_tag, attributes))

    for resource in sorted(resources, key=lambda item: item.resource_id):
        attributes = [
            (schema.SCHEMA.resource_id_attr, resource.resource_id),
            (schema.SCHEMA.resource_name_attr, resource.file_name),
            (schema.SCHEMA.resource_path_attr, schema.SCHEMA.resource_path_images),
        ]
        grid = resource.scale9grid()
        if grid is not None:
            attributes.append(
                (schema.SCHEMA.package_image_scale_attr, schema.SCHEMA.package_image_scale_value)
            )
            attributes.append((schema.SCHEMA.package_image_scale9grid_attr, grid))
        entries.append(xmlwrite.element(schema.SCHEMA.package_image_tag, attributes))

    # A movieclip entry names the `.jta` file it lives in, suffix included --
    # measured: `<movieclip id="rpol3" name="quan.jta" path="/"/>`.
    for movie in sorted(movieclips, key=lambda item: item.resource_id):
        entries.append(
            xmlwrite.element(
                schema.SCHEMA.package_movieclip_tag,
                [
                    (schema.SCHEMA.resource_id_attr, movie.resource_id),
                    (schema.SCHEMA.resource_name_attr, movie.file_name),
                    (schema.SCHEMA.resource_path_attr, schema.SCHEMA.resource_path_images),
                ],
            )
        )

    publish = xmlwrite.element(
        schema.SCHEMA.package_publish_tag,
        [(schema.SCHEMA.package_publish_name_attr, package_name)],
    )
    return xmlwrite.element(
        schema.SCHEMA.package_root_tag,
        [(schema.SCHEMA.package_id_attr, project_module.identifier(package_name, project_module.PACKAGE_ID_LENGTH))],
        [xmlwrite.element(schema.SCHEMA.package_resources_tag, [], entries), publish],
    )


def component_file(package_dir: str | Path, name: str, *, at_root: bool = False) -> Path:
    """Where a description of *name* is written.

    A package's screen components sit at the package root; every other
    description goes to ``components/``.  One function so the writer and the
    report cannot disagree about a file's location.
    """
    target = Path(package_dir)
    if at_root:
        return target / (name + COMPONENT_SUFFIX)
    return target / COMPONENTS_DIR / (name + COMPONENT_SUFFIX)


def write_package(
    package_dir: str | Path,
    package_name: str,
    components: Sequence[ComponentSpec],
    resources: Sequence[ResourceSpec],
    images: Mapping[str, bytes],
    display_elements: Mapping[str, ET.Element | None],
    movieclips: Sequence[MovieClipSpec] = (),
) -> list[Path]:
    """Rewrite *package_dir* from scratch and return the files written.

    The directory is replaced rather than merged so that a description left over
    from an earlier run cannot survive as an artifact nobody claims.  Other
    packages of the same project are untouched (design contract 1).
    """
    target = Path(package_dir)
    if target.exists():
        shutil.rmtree(target)
    components_dir = target / COMPONENTS_DIR
    images_dir = target / IMAGES_DIR
    components_dir.mkdir(parents=True)
    images_dir.mkdir(parents=True)

    written: list[Path] = []
    roots = [spec for spec in components if elements.is_component_root(spec.node_type)]
    for spec in roots:
        safe_segment(spec.name, "component name")
    for resource in resources:
        safe_segment(resource.resource_id, "resource id")
    root_ids = {spec.node_id for spec in roots}
    spec_by_id = {spec.node_id: spec for spec in roots}
    for spec in sorted(roots, key=lambda item: item.node_id):
        mapping = elements.editor_element(spec.node_type)
        inline_by_id = {item.node_id: item for item in spec.inline}
        # A leaf and a component instance are two spellings of "one item in the
        # displayList", so they are collected together and put back in the order
        # the document had them.  ``sorted`` is stable: a caller that states no
        # order keeps the old children-then-leaves sequence.
        entries: list[tuple[int, ET.Element]] = []
        placed: set[str] = set()
        for child in spec.children:
            if child.node_id in root_ids:
                entries.append(
                    (child.order, child_instance_element(child, spec_by_id.get(child.node_id)))
                )
                placed.add(child.node_id)
                continue
            inline = inline_by_id.get(child.node_id)
            if inline is not None:
                entries.append((inline.order, inline.element))
                placed.add(child.node_id)
                continue
            if child.pkg:
                # A reference into another package is described *there*, which is
                # the whole point of pkg + fileName.  Requiring a local
                # description would make every cross-package instance an error.
                # No local spec: the description lives in the other package, so
                # there are no lifted attributes to copy onto this placement.
                entries.append((child.order, child_instance_element(child, None)))
                placed.add(child.node_id)
                continue
            if child.node_id not in root_ids:
                # Neither a description of this package nor an inlined leaf:
                # silently dropping it would look like a component that was
                # never drawn.  The generator reports this case as a gap; a
                # caller that builds a spec by hand gets the refusal.
                raise ValueError(
                    f"component {child.node_id!r} is not described by package "
                    f"{package_name!r} and has no inline display object"
                )
        # A leaf owned by this component whose direct parent is another leaf is
        # not one of its direct children; it still belongs in this displayList.
        for inline in spec.inline:
            if inline.node_id not in placed:
                entries.append((inline.order, inline.element))
        items = [element for _, element in sorted(entries, key=lambda item: item[0])]
        own = spec.own_display if spec.own_display is not None else display_elements.get(spec.node_id)
        root = component_element(spec, own, items, mapping)
        written.append(
            xmlwrite.write(root, component_file(target, spec.name, at_root=spec.at_root))
        )

    for resource in sorted(resources, key=lambda item: item.resource_id):
        image = images_dir / resource.file_name
        image.write_bytes(images[resource.resource_id])
        written.append(image)

    for movie in sorted(movieclips, key=lambda item: item.resource_id):
        animation = images_dir / movie.file_name
        animation.write_bytes(movie.payload)
        written.append(animation)

    written.append(
        xmlwrite.write(
            _package_element(package_name, roots, resources, movieclips),
            target / "package.xml",
        )
    )
    return written
