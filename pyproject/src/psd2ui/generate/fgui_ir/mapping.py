"""IR element to editor-type mapping for the IR-driven FairyGUI generator.

The editor element table already exists (:mod:`psd2ui.generate.fgui.elements`)
and is asserted against the official editor samples, so this module does not
restate it: it maps the IR's own vocabulary -- a ``kind`` plus an optional
``role`` marker -- onto the classifier's type names, and then defers.  A second
element table would be a second thing to correct when the editor changes, and the
two would disagree silently.

The gaps are named rather than guessed.  The IR can describe a shape and a movie;
the element table has no entry for either, and inventing one here would produce
XML the editor does not understand.  A node with no mapping is therefore
reported, never dropped in silence -- a missing control in a finished product is
found by a player, not by a build.

A `#list` is not one of those gaps: it maps to the element table's `list` entry,
which the editor expresses as a scrolling component (that entry records why it is
not the editor's ``<list>`` element).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from psd2ui.generate.fgui import elements

#: The classifier type names the element table knows.  An IR node is mapped to
#: one of these, and the table decides everything else about it.
KNOWN_TYPES = frozenset(elements.ELEMENTS)

#: Role marker to classifier type.  A role is an explicit instruction from the
#: artist, so it wins over the structural kind.
ROLE_TYPES: Mapping[str, str] = {
    "btn": "button",
    "toggle": "toggle",
    "slider": "slider",
    "combo": "dropdown",
    "input": "input",
    "scroll": "scrollview",
    "list": "list",
    "loader": "loader",
    "movie": "movie",
}

#: IR kinds that map without a role.
KIND_TYPES: Mapping[str, str] = {
    "screen": "container",
    "group": "container",
    "image": "image",
    "text": "label",
    "component": "container",
}

#: IR kinds the element table cannot express yet, with the reason recorded.
#: Each is reported per node so the gap is visible in the report and countable.
UNMAPPED_KINDS: Mapping[str, str] = {
    "shape": "矢量形状还没有对应的编辑器元素（会画出编辑器不认识的东西）",
}

#: Roles the element table cannot express yet.  Empty: every role the marker
#: language can name now has an editor element (``movie`` drew a `.jta` that this
#: pipeline did not write until it did).
UNMAPPED_ROLES: Mapping[str, str] = {}


@dataclass(frozen=True)
class Mapped:
    """What one IR node becomes, or why it becomes nothing."""

    type_name: str | None
    reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.type_name is not None


def map_node(record: Mapping[str, Any], *, has_picture: bool = False) -> Mapped:
    """Map one IR element/component record to a classifier type name.

    Order matters: a role is an explicit instruction, so it is consulted first.
    ``shape`` needs *has_picture*: a vector layer that this run sliced is a
    picture and is drawn as one, while one that was not sliced is refused rather
    than written as an empty container.
    """
    if record.get("list_item") is True:
        # A list item template is a button: the editor's `<item title= icon=>`
        # overrides are matched against children named `title` and `icon`, and
        # only the button extension carries both.  Measured on the recorded
        # project: all 25 `<list>` elements name a template whose
        # `extention` is Button.
        return Mapped("button")
    kind = str(record.get("kind") or "")
    role = record.get("role")
    if isinstance(role, str) and role:
        if role in UNMAPPED_ROLES:
            return Mapped(None, f"role {role}: {UNMAPPED_ROLES[role]}")
        type_name = ROLE_TYPES.get(role)
        if type_name is None:
            return Mapped(None, f"role {role!r} 没有对应的编辑器元素")
        return Mapped(type_name)
    if kind in UNMAPPED_KINDS:
        # A vector shape has no editor element, but it does render to a picture --
        # measured: 29 of 38 shapes in psd/风系养成排行榜.psd produce one, and the
        # ones that do not are clipping layers whose appearance belongs to their
        # base.  The generator therefore passes `has_picture` for a shape it has a
        # sliced bitmap for, and draws the bitmap: that is what the design shows.
        if has_picture:
            return Mapped("image")
        return Mapped(None, f"kind {kind}: {UNMAPPED_KINDS[kind]}")
    if kind == "text" and record.get("text"):
        # A text record without type data cannot be drawn as text.
        return Mapped("label")
    type_name = KIND_TYPES.get(kind)
    if type_name is None:
        return Mapped(None, f"kind {kind!r} 没有对应的编辑器元素")
    return Mapped(type_name)


def is_component_root(record: Mapping[str, Any]) -> bool:
    """Whether an IR record gets a component description of its own.

    Two things qualify, for different reasons:

    * a **role marker** -- the artist asked for a control, and a control is a
      component because it owns artwork per state and slots per caption;
    * an **IR component** -- the screen root, any smart-object definition, and any
      group the IR marked as a component (``component: true``).  A library
      document's top-level group is one because of where it sits, not because of
      a marker; `#comp` used to say this and no longer exists.

    A plain group qualifies for neither.  That is deliberate and is the whole
    point of the zero-naming plan: without this rule every grouping layer would
    get a description of its own, which is how an interface ends up with one
    component per grouping layer.
    """
    if record.get("list_item") is True:
        # A `#item` template is described so the list that names it has
        # something to point at, whatever its kind says.
        return True
    mapped = map_node(record)
    if not mapped.ok:
        return False
    assert mapped.type_name is not None
    if not elements.is_component_root(mapped.type_name):
        # The editor has a display object for this type, so it is drawn inside
        # its owner instead of getting a description of its own (a picture, a
        # text run, a frame animation).
        return False
    return (
        str(record.get("kind") or "") == "screen"
        or bool(record.get("role"))
        or record.get("component") is True
    )
