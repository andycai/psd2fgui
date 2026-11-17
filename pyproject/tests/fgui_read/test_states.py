"""S4: component state layers and placement captions reach the PSD.

A FairyGUI component's states are not separate files: they are display objects
gated by a controller page.  The forward direction reads states back from layer
names ending in ``@up``/``@down``, so a restore that flattened them would produce
a PSD that rebuilds into a button with one state -- a silent loss of artwork.

The assertions below are about that round trip, plus the three other S4 facts:
a placement's caption, a component written as its own library file, and the
editor path producing real type layers.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from psd_tools import PSDImage
from psd_tools.api.layers import Layer

from psd2ui.fgui_read import model, plan, psd_write, read_project, text
from psd2ui.generate.fgui import schema

REPO_ROOT = Path(__file__).resolve().parents[3]
PRODUCT = REPO_ROOT / "fguiproject"


@pytest.fixture(scope="module")
def recorded():
    return read_project(schema.SAMPLE_PROJECT_ROOT)


def _walk(layers: object) -> Iterator[Layer]:
    for layer in layers:  # type: ignore[union-attr]
        yield layer
        if layer.is_group():
            yield from _walk(layer)


def _children(group: Layer) -> list[Layer]:
    """A group's members.

    ``psd-tools.api.layers.Layer`` does not declare iteration even though a Group
    implements it, so the narrowing lives here rather than at every call site.
    """
    return list(group)  # type: ignore[arg-type]


def _component(reading, package_name: str, name: str) -> model.Component:
    package = next(p for p in reading.project.packages if p.name == package_name)
    return next(c for c in package.components if c.name == name)


def test_a_state_gated_element_carries_its_state_in_the_name(recorded, tmp_path: Path) -> None:
    """Button9's up/down/over artwork is named for the page it belongs to."""
    button = _component(recorded, "Basics", "Button9.xml")
    built = plan.build(recorded, button, text_findings=text.TextFindings())
    names = [layer.name for layer in built.layers]
    assert any(name.endswith("@up") for name in names), names

    psd_write.write_component(recorded, button, tmp_path / "Button9.psd")
    written = [layer.name for layer in _walk(PSDImage.open(tmp_path / "Button9.psd"))]
    assert "Button9@up" in written
    assert any(name.endswith("@over") for name in written)


def test_a_component_keeps_its_artwork_inside_its_state_group(recorded, tmp_path: Path) -> None:
    """Each state group holds the artwork the editor shows on that page."""
    button = _component(recorded, "Basics", "Button9.xml")
    psd_write.write_component(recorded, button, tmp_path / "Button9.psd")
    document = PSDImage.open(tmp_path / "Button9.psd")
    groups = {layer.name: layer for layer in document if layer.is_group()}
    assert groups, "a component with states must be grouped by state"
    for name, group in groups.items():
        members = _children(group)
        assert members, f"{name} holds no artwork"
        assert all(not layer.visible for layer in members), (
            f"{name} is not the selected page"
        )


def test_a_placement_caption_becomes_text_in_the_product(recorded, tmp_path: Path) -> None:
    """``Demo_Popup`` places one button twice with two different captions."""
    popup = _component(recorded, "Basics", "Demo_Popup.xml")
    built = plan.build(
        recorded, popup, text_mode="layers", text_findings=text.TextFindings()
    )
    captions = [
        layer.style.text
        for group in built.layers
        if isinstance(group, plan.Group)
        for layer in group.children
        if isinstance(layer, plan.TextLayer)
    ]
    assert captions == ["Popup Menu", "Popup Any"]

    psd_write.write_screen(recorded, popup, tmp_path / "popup.psd")
    names = [layer.name for layer in _walk(PSDImage.open(tmp_path / "popup.psd"))]
    assert any("title" in name for name in names)


def test_a_graph_is_drawn_rather_than_dropped(recorded) -> None:
    """The editor's own shapes are rasterised, so a plate is not a hole."""
    popup = _component(recorded, "Basics", "Demo_Popup.xml")
    built = plan.build(recorded, popup, text_findings=text.TextFindings())
    pictures = [
        layer
        for group in built.layers
        if isinstance(group, plan.Group)
        for layer in group.children
        if isinstance(layer, plan.Picture)
    ]
    assert len(pictures) >= 6, "the button's three state plates per placement"
    assert built.undrawn == {}


def test_the_demo_screen_leaves_nothing_undrawn() -> None:
    """Text, shapes and pictures are all drawn by this slice.

    A list or a loader would still be reported; the demo screen has neither, so an
    empty undrawn set is the correct answer and any entry would be a regression.
    """
    reading = read_project(PRODUCT)
    package = reading.project.package("ugui-demo")
    assert package is not None
    screen = next(c for c in package.components if c.name == "ugui-demo.xml")
    built = plan.build(reading, screen, text_findings=text.TextFindings())
    assert built.undrawn == {}
    assert built.text_regions, "the screen has text layers"


def test_a_repeated_layer_name_is_kept_as_the_editor_wrote_it() -> None:
    """Two placements may share a name; the layer id is what tells them apart."""
    reading = read_project(PRODUCT)
    package = reading.project.package("ugui-demo")
    assert package is not None
    screen = next(c for c in package.components if c.name == "ugui-demo.xml")
    built = plan.build(reading, screen, text_findings=text.TextFindings())
    names = [layer.name for layer in built.layers]
    assert len(names) > len(set(names)), "the demo screen is known to repeat a name"
