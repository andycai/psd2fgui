"""S1: the reader loses nothing the recorded editor project contains.

The assertions are deliberately about *coverage* rather than about a handful of
spot values: a reader is correct when every element of a 235-file project is
either recorded in a field or counted in the ledger, so the strongest test here
compares the observed names against the declared vocabulary and demands the
difference be empty.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from psd2ui.fgui_read import ReadingError, parse_ui_url, read_project
from psd2ui.generate.fgui import schema

REPO_ROOT = Path(__file__).resolve().parents[3]
PRODUCT = REPO_ROOT / "fguiproject"


@pytest.fixture(scope="module")
def recorded():
    return read_project(schema.SAMPLE_PROJECT_ROOT)


def _component(reading, name: str):
    for package in reading.project.packages:
        for component in package.components:
            if component.name == name:
                return component
    raise AssertionError(f"no component named {name} in the recorded project")


def test_the_vocabulary_covers_the_recorded_project(recorded) -> None:
    """Every tag and attribute name the editor writes is declared.

    This is the guard that keeps :mod:`psd2ui.fgui_read.vocabulary` honest: the
    recorded project is editor output, so a name it contains and the vocabulary
    does not is either a newer editor or a wrong declaration.
    """
    assert recorded.ledger.unknown_tags == {}
    assert recorded.ledger.unknown_attrs == {}


def test_every_declared_component_is_read(recorded) -> None:
    declared = [
        resource
        for package in recorded.project.packages
        for resource in package.resources
        if resource.kind == "component"
    ]
    read = [c for package in recorded.project.packages for c in package.components]
    assert len(recorded.project.packages) == 30
    assert len(read) == len(declared) == 205
    assert all(component.size[0] > 0 and component.size[1] > 0 for component in read)


def test_a_dangling_source_is_reported_and_the_node_kept(recorded) -> None:
    """``assets/HitTest/component1.xml`` names a picture its package does not have.

    Measured: ``zis77`` occurs once in the whole recorded project and no
    ``package.xml`` declares it, so the sample itself is broken there.  The
    reader must say so rather than treat the picture as absent-by-design.
    """
    assert recorded.ledger.unresolved_src == {"zis77": 1}
    component = _component(recorded, "component1.xml")
    assert [node.src for node in component.display] == ["zis77"]


def test_a_placement_keeps_the_caption_it_overrides(recorded) -> None:
    """A placed button's title lives on the placement, not on the component.

    ``Demo_Popup.xml`` places one button component twice with different titles;
    that title is what the screen draws, so it has to survive the read.
    """
    popup = _component(recorded, "Demo_Popup.xml")
    titles = [
        node.extension.attrs.get("title") for node in popup.display if node.extension
    ]
    assert titles == ["Popup Menu", "Popup Any"]


def test_controllers_report_the_page_a_still_image_shows(recorded) -> None:
    button = _component(recorded, "Button9.xml")
    surface = button.controllers[0]
    assert surface.name == "button"
    assert surface.page_ids == ["0", "1", "2", "3"]
    assert surface.page_names == ["up", "down", "over", "selectedOver"]
    assert surface.selected_page == "1"
    assert button.extension is not None and button.extension.tag == "Button"


def test_gears_and_relations_are_carried_verbatim(recorded) -> None:
    button = _component(recorded, "Button9.xml")
    up = button.display[0]
    assert [gear.tag for gear in up.gears] == ["gearDisplay", "gearLook"]
    assert up.gears[0].pages == "0"
    assert up.relations[0]["sidePair"] == "width-width,height-height"


def test_ui_url_splits_at_the_package_id(recorded) -> None:
    known = {package.id for package in recorded.project.packages}
    assert parse_ui_url("ui://9leh0eyfkpev60", known) == ("9leh0eyf", "kpev60")
    assert parse_ui_url("ui://00000000kpev60", known) is None
    assert parse_ui_url("not-a-url", known) is None


def test_a_component_path_cannot_escape_its_package(tmp_path: Path) -> None:
    project = tmp_path / "project"
    package = project / "assets" / "demo"
    package.mkdir(parents=True)
    (project / "game.fairy").write_text('<projectDescription><resources/></projectDescription>')
    (package / "package.xml").write_text(
        '<packageDescription id="12345678"><resources>'
        '<component id="component" name="Screen.xml" path="../../"/>'
        '</resources></packageDescription>'
    )
    (project / "Screen.xml").write_text('<component size="1,1"/>')

    with pytest.raises(ReadingError, match="outside the package directory"):
        read_project(project)


def test_the_projects_own_product_reads_back() -> None:
    """The forward pipeline's own output round-trips through the reader.

    The screen's declaration order is what the forward generator wrote, so this
    is a cross-check of the two directions rather than a restatement of the
    reader's own parsing.  That order is also what makes the flat product
    readable: the semantic layer inlines every control into one display list, so
    a reader that reordered anything would still find the same set of names.
    """
    reading = read_project(PRODUCT)
    assert reading.ledger.clean()
    # The product holds one package per document and per component group, so the
    # demo screen is looked up inside its own package: several packages hold a
    # component of the same name, and one package may now hold several screens.
    demo = reading.project.package("ugui-demo")
    assert demo is not None
    screen = next(c for c in demo.components if c.name == "ugui-demo.xml")
    assert screen.size == (750, 1334)
    assert [node.name for node in screen.display] == [
        "img_bg_color_fillcolor",
        "img_circle_filled_filled",
        "img_button_black",
        "txt_tmpbutton",
        "img_button_bule",
        "txt_button_txt",
        "img_ref_button_bule",
        "txt_button_txt",
        "img_panel_bg",
        "img_ref_vbar_bg_vbarbg",
        "img_ref_vbar_fill_vbar",
        "txt_scroll_view_title",
        "img_slider_bg",
        "img_slider_fill_fill",
        "txt_slider_title_tmptxt",
        "txt_gradient_tmptxt",
        "txt_glow_tmptxt",
        "txt_bevel_tmptxt",
        "txt_inner_glow_tmptxt",
        "txt_shadow",
        "txt_outline",
        "img_logo_img",
        "img_toggle_bg_bg",
        "img_mark_img_mark",
        "txt_toggle_label_label",
        "img_input_bg",
        "txt_placeholder_tips",
        "txt_label_iptlb",
        "img_dropdown_bg_bg",
        "txt_dropdown_label_label",
        "img_arrow_img_dpdicon",
        "img_list_bg",
        "img_ref_vbar_bg_vbarbg",
        "img_vbar_fill_vbar",
        "img_toggle_bg_bg",
        "img_mark_img_mark",
        "txt_toggle_label_label",
        "img_vbar_bg_sliced",
    ]


def test_an_unknown_element_is_kept_and_counted(tmp_path: Path) -> None:
    """A newer editor's element must not vanish from the read."""
    package = tmp_path / "assets" / "pkg"
    package.mkdir(parents=True)
    (tmp_path / "p.fairy").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<projectDescription id="12345678" type="Unity" version="3.0"/>\n',
        encoding="utf-8",
    )
    (package / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<packageDescription id="pkgpkpkp"><resources>'
        '<component id="c1" name="A.xml" path="/"/>'
        "</resources>"
        '<publish name="p"/></packageDescription>\n',
        encoding="utf-8",
    )
    (package / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<component size="10,10"><displayList>'
        '<holo id="n0" name="n0" xy="1,2" glow="yes"/>'
        "</displayList></component>\n",
        encoding="utf-8",
    )

    reading = read_project(tmp_path)
    component = reading.project.packages[0].components[0]
    assert [node.tag for node in component.display] == ["holo"]
    assert reading.ledger.unknown_tags == {"holo": 1}
    # The attributes of an unknown tag are not itemised: the tag already says the
    # reader knows nothing about this element.
    assert reading.ledger.unknown_attrs == {}


def test_a_doctype_is_refused(tmp_path: Path) -> None:
    """Editor projects never declare entities, so one is refused rather than parsed."""
    package = tmp_path / "assets" / "pkg"
    package.mkdir(parents=True)
    (tmp_path / "p.fairy").write_text(
        '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e "boom">]>'
        '<projectDescription id="12345678" type="Unity" version="3.0"/>',
        encoding="utf-8",
    )
    with pytest.raises(ReadingError, match="DOCTYPE"):
        read_project(tmp_path)


def test_a_cross_package_placement_is_not_a_dangling_source(tmp_path: Path) -> None:
    """`src` + `pkg` names another package's component, and must resolve there.

    Measured on the committed product: with two cross-package references in
    ``Main/Screen.xml``, every one of them was counted as dangling while
    ``ofgui validate`` called the project VALID -- the reader only ever compared
    ``src`` against its own package's table.
    """
    (tmp_path / "p.fairy").write_text(
        '<?xml version="1.0"?><projectDescription id="11111111" type="Unity" version="3.0"/>',
        encoding="utf-8",
    )
    shop = tmp_path / "assets" / "Shop"
    kit = tmp_path / "assets" / "Kit"
    (shop / "components").mkdir(parents=True)
    (kit / "components").mkdir(parents=True)
    (kit / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<packageDescription id="22222222"><resources>'
        '<component id="btn01" name="btn01.xml" path="/components/" exported="true"/>'
        "</resources></packageDescription>",
        encoding="utf-8",
    )
    (kit / "components" / "btn01.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="10,10"><displayList/></component>',
        encoding="utf-8",
    )
    (shop / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<packageDescription id="11111111"><resources>'
        '<component id="screen1" name="Screen.xml" path="/" exported="true"/>'
        "</resources></packageDescription>",
        encoding="utf-8",
    )
    (shop / "Screen.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="100,100"><displayList>'
        '<component id="inst01" name="buy" src="btn01" pkg="22222222" '
        'fileName="components/btn01.xml" xy="0,0" size="10,10"/>'
        "</displayList></component>",
        encoding="utf-8",
    )

    reading = read_project(tmp_path)

    assert reading.ledger.unresolved_src == {}
    screen = next(
        component
        for package in reading.project.packages
        for component in package.components
        if component.name == "Screen.xml"
    )
    # The reference itself is kept as written: the writer needs both halves.
    assert [(node.src, node.attrs["pkg"]) for node in screen.display] == [
        ("btn01", "22222222")
    ]
