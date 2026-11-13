"""Component-type to editor-element mapping (FRD REQ-3, design D-3).

The mapping *relationship* is fixed by the design; the concrete element names are
read from the schema module, so correcting a name never changes a downstream
judgement.  Keeping the two apart is what lets this module be asserted on its own.

Two annotations need a word of explanation, both driven by the evidence recorded
in the schema module:

* a component-tree image node becomes an image display object, not a graph.
  A graph is an editor-drawn vector shape and cannot carry the sliced bitmap the
  node owns; every editor-generated sample writes pictures as an image element
  with a src reference.
* a scrollview node carries the scroll overflow value on its component root,
  which is how the editor marks a scroll container.
"""

from __future__ import annotations

from dataclasses import dataclass

from psd2ui.generate.fgui import schema


@dataclass(frozen=True)
class EditorElement:
    """How one component-tree type is expressed in the editor project."""

    #: Stable element identifier, reported and asserted against by tests.
    element: str
    #: Value written to the component root's extension attribute, if any.
    extension: str | None = None
    #: Whether the component root carries the scroll overflow value.
    scroll: bool = False
    #: Display object tag written for the node itself, if it owns one.
    display: str | None = None
    #: Whether the node's own display object is written after its children.
    display_on_top: bool = False
    #: Whether the button extension is written in the checked mode.
    checkable: bool = False


#: The ten component-tree types from the classifier.
ELEMENTS: dict[str, EditorElement] = {
    "button": EditorElement(
        element="button", extension=schema.SCHEMA.extension_button_value
    ),
    "toggle": EditorElement(
        element="toggle_button",
        extension=schema.SCHEMA.extension_button_value,
        checkable=True,
    ),
    "checkbox": EditorElement(
        element="toggle_button",
        extension=schema.SCHEMA.extension_button_value,
        checkable=True,
    ),
    "slider": EditorElement(
        element="slider", extension=schema.SCHEMA.extension_slider_value
    ),
    "dropdown": EditorElement(
        element="dropdown", extension=schema.SCHEMA.extension_combobox_value
    ),
    "scrollview": EditorElement(element="scroll_container", scroll=True),
    # An input field is a text object; it is drawn on top of the group it belongs
    # to so the field is not hidden behind the plate that carries it.
    "input": EditorElement(
        element="input",
        display=schema.SCHEMA.display_text_tag,
        display_on_top=True,
    ),
    "label": EditorElement(element="text", display=schema.SCHEMA.display_text_tag),
    "image": EditorElement(element="image", display=schema.SCHEMA.display_image_tag),
    "container": EditorElement(element="container"),
    # A list is a scrolling container: the editor expresses "this component
    # scrolls" by the same overflow value a scrollview carries.  Its items are
    # ordinary children.
    #
    # The editor also has a `<list>` display object, and the recorded samples do
    # contain 25 of them (FairyGUI-Unity-Examples, e.g. assets/Basics/Demo_List
    # .xml).  Every one of those carries `defaultItem`, a `ui://` url of a
    # component that acts as the item template -- in the samples a button with a
    # child loader named `icon`, because that is what `<item icon="ui://..."/>`
    # overrides.  A design has no such template component, and synthesising one
    # would put an item template into the product that the artist never drew, so
    # this table does not pretend a group is a list element.  See
    # generate/fgui_ir/wire.py for the parts of the editor's list model that
    # *are* derivable (states, slots).
    "list": EditorElement(element="list", scroll=True),
    # A loader's placeholder is an ordinary child picture; the component itself
    # holds no display object of its own.
    "loader": EditorElement(element="loader"),
    # A frame animation is a display object that draws a `.jta` resource.  It is
    # written where the design puts it, like a picture: the editor has no
    # component of its own for it.
    "movie": EditorElement(element="movie", display=schema.SCHEMA.display_movie_tag),
}


#: Types that get a component description of their own.  Everything the editor
#: maps to a display object of its own (a picture or a text) is a *leaf*: it is
#: inlined into the description of its owning component instead (design D-6).
COMPONENT_ROOT_TYPES = frozenset(ELEMENTS) - {"image", "label", "movie"}


def is_component_root(node_type: str) -> bool:
    """Whether *node_type* gets its own component description (design contract 7)."""
    return node_type in COMPONENT_ROOT_TYPES


def editor_element(node_type: str) -> EditorElement:
    """Return the editor mapping for *node_type*.

    An unknown type raises instead of silently degrading to a generic container,
    which would drop the element semantics FRD AC-3 protects.
    """
    try:
        return ELEMENTS[node_type]
    except KeyError:
        raise KeyError("no FairyGUI element mapping for component type " + repr(node_type)) from None
