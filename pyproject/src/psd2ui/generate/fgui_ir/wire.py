"""Button states and slots on the IR path.

Two things a picture-only button lacks, both already declared by the IR and both
mechanically derivable from it:

* **State artwork.**  A PSD expresses a button's states as artwork layers named
  ``@up``/``@down``/``@over``/``@selected``, hidden or not.  The editor expresses
  the same thing with a controller page set plus a ``gearDisplay`` per artwork, so
  the right picture shows in the right state.  The page mapping is shared with the
  legacy generator (:mod:`psd2ui.generate.fgui.states`) rather than restated.
* **Slots.**  A ``#slot=title`` text child and a ``#slot=icon`` picture child are
  placeholders: the editor wants a ``title`` child object whose *text* lives on the
  instance, and an ``icon`` loader whose *url* does.  Lifting them onto the
  instance is what lets one button component serve every caption in the product.

A component with no ``@state`` artwork keeps the plain description it had: it is a
still picture, and inventing a controller for it would give the editor a button
that never changes appearance while claiming it could.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from psd2ui.generate.fgui import elements, package, schema
from psd2ui.generate.fgui import states as states_module
from psd2ui.generate.fgui_ir import generator as ir_generator


def _editor_id(key: str) -> str:
    """The editor id an IR key was written as."""
    return ir_generator._id(key)


def _by_editor_id(ir: Mapping[str, Any]) -> dict[str, str]:
    """Editor id to IR key, for the records this module looks up."""
    table: dict[str, str] = {}
    for name in ("components", "references", "elements"):
        for key in (ir.get(name) or {}):
            table[_editor_id(key)] = key
    return table


def wire_states(
    specs: Sequence[package.ComponentSpec], ir: Mapping[str, Any]
) -> tuple[list[package.ComponentSpec], list[dict[str, str]]]:
    """Give every button-family component its controller and artwork gears.

    Returns the specs and the notes this pass produced.  A note is produced when a
    button-family component has no state artwork at all: generating a controller
    for it would give the editor a button whose pages no artwork answers to, which
    reads as a button that cannot change appearance.

    The note says *no artwork carries a state*, not *states were declared and
    their artwork is missing*: nothing in the IR declares which states a component
    should have, so a state-less button is indistinguishable from a design that
    simply did not draw states, and the message must not accuse the generator of
    dropping something.
    """
    editor_id = _by_editor_id(ir)
    state_records: Mapping[str, Any] = ir.get("states") or {}
    notes: list[dict[str, str]] = []
    wired: list[package.ComponentSpec] = []

    for spec in specs:
        mapping = elements.editor_element(spec.node_type)
        if mapping.extension != schema.SCHEMA.extension_button_value:
            wired.append(spec)
            continue

        states_by_inline: dict[str, tuple[str, ...]] = {}
        for inline in spec.inline:
            key = editor_id.get(inline.node_id)
            record = state_records.get(key) if key else None
            if record and record.get("states"):
                states_by_inline[inline.node_id] = tuple(record["states"])
        present = states_module.states_present(list(states_by_inline.values()))
        if not present:
            notes.append(
                {
                    "node": spec.node_id,
                    "note": (
                        "没有任何状态美术（@up/@down/...），因此不生成控制器："
                        "生成了也没有美术响应那些页"
                    ),
                }
            )
            wired.append(spec)
            continue

        inline_by_id = {inline.node_id: inline for inline in spec.inline}
        for node_id, own_states in states_by_inline.items():
            pages = states_module.gear_pages(own_states, present)
            if pages is not None:
                inline_by_id[node_id].element.append(package.gear_display_element(pages))
        wired.append(
            replace(
                spec,
                controller_pages=states_module.BUTTON_PAGES,
            )
        )
    return wired, notes


def wire_slots(
    specs: Sequence[package.ComponentSpec], ir: Mapping[str, Any], package_id: str
) -> tuple[list[package.ComponentSpec], list[dict[str, str]]]:
    """Lift a button's title and icon slots onto its instance attributes.

    The split -- child object without content, value on the instance -- is the
    shape the editor's own samples use, and it is what makes one button component
    serve every caption.  Two cases cannot be lifted and are noted rather than
    silently passed over: a slot on a component that is not a button (the marker
    names a button's caption, so there is nowhere to put it), and an icon slot
    whose picture was not sliced.
    """
    editor_id = _by_editor_id(ir)
    notes: list[dict[str, str]] = []
    wired: list[package.ComponentSpec] = []

    for spec in specs:
        mapping = elements.editor_element(spec.node_type)
        if mapping.extension != schema.SCHEMA.extension_button_value:
            # A `#slot` inside a non-button component is an explicit instruction
            # with nowhere to land.  Reporting it keeps the marker visible
            # instead of leaving the artist to wonder why it did nothing.
            for inline in spec.inline:
                key = editor_id.get(inline.node_id)
                record = (ir.get("elements") or {}).get(key) if key else None
                slot = (record or {}).get("slot")
                if slot:
                    notes.append(
                        {
                            "node": inline.node_id,
                            "note": (
                                f"槽位 {slot} 所在组件不是按钮族，槽位无处安放，"
                                "已按原样保留"
                            ),
                        }
                    )
            wired.append(spec)
            continue
        inline_by_id = {inline.node_id: inline for inline in spec.inline}
        title: str | None = None
        icon: str | None = None
        for node_id in sorted(inline_by_id):
            key = editor_id.get(node_id)
            record = (ir.get("elements") or {}).get(key) if key else None
            slot = (record or {}).get("slot")
            if not slot:
                continue
            element = inline_by_id[node_id].element
            if slot == schema.SCHEMA.display_title_name_value and (
                element.tag == schema.SCHEMA.display_text_tag
            ):
                title = element.get(schema.SCHEMA.text_value_attr, "")
                element.set(
                    schema.SCHEMA.display_name_attr, schema.SCHEMA.display_title_name_value
                )
                element.attrib.pop(schema.SCHEMA.text_value_attr, None)
            elif slot == schema.SCHEMA.display_icon_name_value and (
                element.tag == schema.SCHEMA.display_image_tag
            ):
                resource_id = element.get(schema.SCHEMA.display_src_attr)
                if resource_id is None:
                    notes.append(
                        {"node": node_id, "note": "图标槽位没有切好的图，按原样保留"}
                    )
                    continue
                element.tag = schema.SCHEMA.display_loader_tag
                element.set(
                    schema.SCHEMA.display_name_attr, schema.SCHEMA.display_icon_name_value
                )
                element.attrib.pop(schema.SCHEMA.display_src_attr, None)
                icon = schema.SCHEMA.loader_url_scheme_value + package_id + resource_id
        wired.append(
            replace(
                spec,
                instance_title=title,
                instance_icon=icon,
                instance_checked=mapping.checkable,
            )
        )
    return _apply_overrides(wired, ir, package_id, notes), notes


def _apply_overrides(
    specs: Sequence[package.ComponentSpec],
    ir: Mapping[str, Any],
    package_id: str,
    notes: list[dict[str, str]],
) -> list[package.ComponentSpec]:
    """Put each placement's ``#override`` values on that placement (plan v2 §6.5).

    The IR records ``references[].overrides`` for the ``#override=title`` /
    ``#override=icon`` layers beside an instance, and a value belongs on the
    *placement*: the description is shared by every instance of the component, so
    a value stored there would show on all of them.  Measured before this existed:
    the IR carried the field and no generator read it, so a documented marker
    could not appear in any product -- and the copy that carried one was not even
    recognised as a copy, which is what kept the field empty in the first place.
    """
    editor_id = _by_editor_id(ir)
    references: Mapping[str, Any] = ir.get("references") or {}
    join = {
        str(usage["node"]): str(usage["resource"])
        for usage in (ir.get("assets") or {}).get("usages") or ()
    }
    result: list[package.ComponentSpec] = []
    by_id = {spec.node_id: spec for spec in specs}
    for spec in specs:
        if not spec.children:
            result.append(spec)
            continue
        children: list[package.ChildInstance] = []
        for child in spec.children:
            target = by_id.get(child.node_id)
            if target is not None and (
                elements.editor_element(target.node_type).extension
                != schema.SCHEMA.extension_button_value
            ):
                # A `title`/`icon` attribute exists only on the button extension,
                # so an override on a container has nowhere to land.  A target in
                # another package has no description here to ask; the marker is
                # the artist's explicit instruction and is written as asked.
                children.append(child)
                continue
            key = editor_id.get(child.display_id or child.node_id) or child.node_id
            values = (references.get(key) or {}).get("overrides") or {}
            if not isinstance(values, Mapping) or not values:
                children.append(child)
                continue
            updates: dict[str, Any] = {}
            title = values.get(schema.SCHEMA.display_title_name_value)
            if isinstance(title, str) and title:
                updates["title"] = title
            icon = values.get(schema.SCHEMA.display_icon_name_value)
            if isinstance(icon, Mapping):
                resource = join.get(str(icon.get("asset") or ""))
                if resource:
                    updates["icon"] = (
                        schema.SCHEMA.loader_url_scheme_value + package_id + resource
                    )
                else:
                    notes.append(
                        {
                            "node": child.display_id or child.node_id,
                            "note": (
                                "`#override=icon` 指向的图层没有切好的图，"
                                "该实例仍用组件自己的图标"
                            ),
                        }
                    )
            for name in sorted(values):
                if name in {
                    schema.SCHEMA.display_title_name_value,
                    schema.SCHEMA.display_icon_name_value,
                }:
                    continue
                # Only the button extension's two attributes exist to receive a
                # value.  Dropping the rest in silence would let the artist
                # believe a marker took effect -- the rule the marker table sets
                # for unknown codes applies to unknown slot names too.
                notes.append(
                    {
                        "node": child.display_id or child.node_id,
                        "note": (
                            f"`#override={name}` 没有落点：编辑器只在按钮的实例上"
                            "提供 title / icon 两个属性，该覆盖未写入"
                        ),
                    }
                )
            children.append(replace(child, **updates) if updates else child)
        result.append(replace(spec, children=tuple(children)))
    return result


def unfilled_slot_report(ir: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every instance whose component declares a slot it leaves empty.

    Recorded rather than raised: an empty slot shows the component's own artwork,
    which is a legitimate design -- but a reader needs the list, because those are
    the captions somebody still has to write.
    """
    return [
        {
            "node": key,
            "component": reference.get("component_id"),
            "unfilled": list(reference.get("unfilled_slots") or ()),
        }
        for key, reference in sorted((ir.get("references") or {}).items())
        if reference.get("unfilled_slots")
    ]
