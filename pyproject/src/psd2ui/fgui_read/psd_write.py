"""Write a layer plan to a PSD with psd-tools.

The plan decides *what* is in the file (:mod:`psd2ui.fgui_read.plan`); this
module only decides how to express it in a PSD, and it is one of two writers --
the other drives PhotoCraft for real type layers.  Keeping them separate is what
lets the file's structure be tested once instead of twice.

Two measured facts fix the emission order:

* psd-tools appends, so writing the plan in its own bottom-first order reproduces
  the display list's stacking without a reverse step;
* ``create_group`` consumes the layers it is given and leaves them in place, so a
  group can be formed as soon as its members exist -- the siblings written after
  it still land above it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from psd_tools import PSDImage
from psd_tools.api.layers import Layer

from psd2ui.fgui_read import model, reader
from psd2ui.fgui_read import plan as plan_module

#: The backdrop the document is created with.  Layers keep their own
#: transparency; the flattened preview needs a colour behind it, and white is
#: what a designer's mock-up opens on.
BACKDROP = (255, 255, 255)


class WritingError(Exception):
    """The screen cannot be written for a stated reason."""


@dataclass
class WriteReport:
    """What was written, and what was left out and why."""

    screen: str
    size: tuple[int, int]
    layers: int = 0
    groups: int = 0
    #: Layers written but hidden because another controller page is selected.
    hidden: int = 0
    #: Resources whose file is missing or unreadable, by resource id.
    unreadable: dict[str, int] = field(default_factory=dict)
    #: Which states the plan named, counted per state.
    states: dict[str, int] = field(default_factory=dict)

    def report(self) -> dict[str, object]:
        return {
            "screen": self.screen,
            "size": list(self.size),
            "layers": self.layers,
            "groups": self.groups,
            "hidden": self.hidden,
            "unreadable": dict(sorted(self.unreadable.items())),
            "states": dict(sorted(self.states.items())),
        }


def write_screen(
    reading: reader.Reading,
    component: model.Component,
    out: str | Path,
) -> WriteReport:
    """Write *component* (a screen) to *out* and return what was written."""
    from psd2ui.fgui_read import text as text_module

    findings = text_module.TextFindings()
    built = plan_module.build(reading, component, text_findings=findings)
    return write_plan(built, out, screen=component.name)


def write_plan(
    built: plan_module.Plan,
    out: str | Path,
    *,
    screen: str,
    layers: tuple[plan_module.Layer, ...] | None = None,
) -> WriteReport:
    """Write an already-built plan.

    Separate from the two entry points above because a caller may hold a plan it
    wants written as-is -- the check tests do exactly that, and so will a command
    that decides on the grouping itself.  *layers* overrides the plan's own
    top-level layers, which is how a component is written grouped by state.
    """
    document = PSDImage.new("RGB", built.size, color=BACKDROP, depth=8)
    report = WriteReport(
        screen=screen,
        size=built.size,
        states=dict(built.states),
    )
    _emit(document, built.layers if layers is None else layers, report)
    _save(document, out)
    return report


def write_component(
    reading: reader.Reading,
    component: model.Component,
    out: str | Path,
) -> WriteReport:
    """Write one library component: its artwork grouped by controller page.

    A component is the unit a screen links to, and the forward direction reads a
    component's states from layers marked ``@up``/``@down``/``@over``/``@selected``.
    Exporting the artwork flat would lose the states, so each page that any
    artwork belongs to becomes a top-level group named for that state.
    """
    from psd2ui.fgui_read import text as text_module

    findings = text_module.TextFindings()
    built = plan_module.build(reading, component, text_findings=findings)
    grouped = by_state(built, base=component.name.removesuffix(".xml"))
    return write_plan(built, out, screen=component.name, layers=grouped)


def by_state(
    built: plan_module.Plan, *, base: str
) -> tuple[plan_module.Layer, ...]:
    """The plan's layers, with the staterful ones collected per state.

    Layers that carry a state keep their place when the component has exactly one
    state; otherwise they are lifted into one group per state, which is the shape
    the forward direction's library exporter expects.  Stateless layers stay at
    the top level so a component without states is unchanged by this step.
    """
    states: dict[str, list[plan_module.Layer]] = {}
    rest: list[plan_module.Layer] = []
    for layer in built.layers:
        state = _state_of_name(layer.name)
        if state is None:
            rest.append(layer)
            continue
        states.setdefault(state, []).append(_without_state(layer))
    if len(states) < 2:
        return tuple(rest + [layer for group in states.values() for layer in group])
    groups: list[plan_module.Layer] = [
        plan_module.Group(name=f"{base}@{state}", children=tuple(layers))
        for state, layers in sorted(states.items())
    ]
    return tuple(rest + groups)


def _state_of_name(name: str) -> str | None:
    tail = name.rsplit("@", 1)
    if len(tail) != 2:
        return None
    state = plan_module.PAGE_NAME_STATES.get(tail[1].lower())
    return state


def _without_state(layer: plan_module.Layer) -> plan_module.Layer:
    name = layer.name.rsplit("@", 1)[0]
    if isinstance(layer, plan_module.Group):
        return plan_module.Group(
            name=name,
            children=layer.children,
            visible=layer.visible,
            opacity=layer.opacity,
        )
    if isinstance(layer, plan_module.TextLayer):
        return plan_module.TextLayer(
            name=name,
            style=layer.style,
            size=layer.size,
            left=layer.left,
            top=layer.top,
            visible=layer.visible,
            opacity=layer.opacity,
        )
    return plan_module.Picture(
        name=name,
        image=layer.image,
        left=layer.left,
        top=layer.top,
        visible=layer.visible,
        opacity=layer.opacity,
    )





def _emit(
    document: PSDImage,
    layers: tuple[plan_module.Layer, ...],
    report: WriteReport,
) -> None:
    for layer in layers:
        if isinstance(layer, plan_module.Group):
            before = len(list(document))
            _emit(document, layer.children, report)
            members = list(document)[before:]
            if members:
                group = document.create_group(members, name=layer.name)
                _state(group, layer, report)
                report.groups += 1
            continue
        if isinstance(layer, plan_module.Picture):
            written = document.create_pixel_layer(
                layer.image,
                name=layer.name,
                top=layer.top,
                left=layer.left,
            )
        else:
            # psd-tools cannot create a type layer (measured: create_pixel_layer
            # and create_group exist, nothing for text), so the raster text path
            # is what this writer can carry.  The plan only hands it a TextLayer
            # when the caller asked for the editor path.
            raise WritingError(
                "psd-tools cannot write a type layer; use the PhotoCraft writer"
            )
        report.layers += 1
        _state(written, layer, report)


def _state(layer: Layer, source: plan_module.Layer, report: WriteReport) -> None:
    # ``create_pixel_layer``/``create_group`` put the name only in the legacy
    # Pascal field, and a reader decodes that field as macroman -- measured: a
    # product of 卡底/卡标题 opened as ``['Âç°Â∫ï', 'Âç°Ê†áÈ¢ò']``.  The property
    # setter is what also writes the ``luni`` tagged block, and it leaves the
    # Pascal field alone for a name macroman can carry.
    layer.name = source.name
    layer.visible = source.visible
    if not source.visible:
        report.hidden += 1
    if source.opacity != 255:
        layer.opacity = source.opacity


def _save(document: PSDImage, out: str | Path) -> None:
    target = Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Unicode on purpose.  psd-tools defaults to macroman for the legacy layer
    # names, which cannot encode the Chinese names this project's documents use
    # -- measured: saving psd/new/风系养成排行榜.psd raised UnicodeEncodeError on
    # "背景".  For ASCII names the two encodings write the same bytes, so a
    # product of an ASCII-named document is unchanged.
    document.save(target, encoding="utf-8")
