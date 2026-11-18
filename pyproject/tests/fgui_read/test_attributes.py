"""What the editor lets an element switch off, or carry as a look, and we ignore.

Two different things, and the report has to keep them apart:

* ``visible="false"`` is the editor saying the element is not on the page.  It
  was read and thrown away, so a hidden element came out on top of everything --
  a product that is wrong, not merely incomplete.
* ``color`` (a tint), ``grayed``, ``filter`` and ``aspect`` change how a picture
  looks and nothing here applies them.  Leaving them out is acceptable for now;
  leaving them out *silently* is not, so each one is counted.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from psd2ui.fgui_read import flatten, plan, read_project

RED = (255, 0, 0, 255)


def _project(root: Path, element: str) -> None:
    package = root / "assets" / "pkg"
    package.mkdir(parents=True)
    (root / "p.fairy").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<projectDescription id="12345678" type="Unity" version="3.0"/>',
        encoding="utf-8",
    )
    (package / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<packageDescription id="pkgpkpkp"><resources>'
        '<image id="rpic" name="red.png" path="/"/>'
        '<component id="rscreen" name="A.xml" path="/"/>'
        "</resources></packageDescription>",
        encoding="utf-8",
    )
    Image.new("RGBA", (10, 10), RED).save(package / "red.png")
    (package / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="100,100"><displayList>'
        f"{element}"
        "</displayList></component>",
        encoding="utf-8",
    )


def _plan(root: Path) -> tuple[plan.Plan, flatten.Findings]:
    reading = read_project(root)
    component = reading.project.packages[0].components[0]
    findings = flatten.Findings()
    return plan.build(reading, component, text_mode="layers", findings=findings), findings


def test_a_hidden_picture_is_written_hidden(tmp_path: Path) -> None:
    _project(
        tmp_path,
        '<image id="i" name="图" src="rpic" xy="0,0" size="10,10" visible="false"/>',
    )
    built, _ = _plan(tmp_path)
    drawn = built.layers[0]
    assert isinstance(drawn, plan.Picture)
    assert not drawn.visible


def test_a_hidden_text_is_written_hidden(tmp_path: Path) -> None:
    _project(
        tmp_path,
        '<text id="t" name="字" xy="0,0" size="50,20" fontSize="12" '
        'text="x" visible="false"/>',
    )
    built, _ = _plan(tmp_path)
    drawn = built.layers[0]
    assert isinstance(drawn, plan.TextLayer)
    assert not drawn.visible


def test_a_shown_element_stays_shown(tmp_path: Path) -> None:
    """The default must not flip: only ``visible="false"`` hides."""
    _project(tmp_path, '<image id="i" name="图" src="rpic" xy="0,0" size="10,10"/>')
    built, _ = _plan(tmp_path)
    assert built.layers[0].visible


def test_a_look_this_writer_does_not_apply_is_counted(tmp_path: Path) -> None:
    """``filter`` changes the art in a way nothing here reproduces.

    ``color``, ``grayed`` and ``aspect`` used to be counted alongside it, and are
    not any more: the plan multiplies a tint, desaturates a greyed picture, and
    fits an element that asks to keep its own ratio.
    """
    _project(
        tmp_path,
        '<image id="i" name="图" src="rpic" xy="0,0" size="10,10" '
        'color="#66ff00" grayed="true" filter="glow" aspect="true"/>',
    )
    _, findings = _plan(tmp_path)
    assert set(findings.unsupported_attribute) == {"filter"}


def test_an_aspect_a_shape_does_not_keep_is_counted(tmp_path: Path) -> None:
    """Only a picture's own art can keep its ratio; a drawn shape cannot."""
    _project(
        tmp_path,
        '<graph id="g" name="框" xy="0,0" size="50,50" type="rect" '
        'aspect="true" lineSize="2" lineColor="#ffffff"/>',
    )
    _, findings = _plan(tmp_path)
    assert "aspect" in findings.unsupported_attribute


def test_a_text_colour_is_not_mistaken_for_a_missing_look(tmp_path: Path) -> None:
    """``color`` on a text element *is* used -- it is the glyph colour."""
    _project(
        tmp_path,
        '<text id="t" name="字" xy="0,0" size="50,20" fontSize="12" '
        'text="x" color="#ff0000"/>',
    )
    _, findings = _plan(tmp_path)
    assert "color" not in findings.unsupported_attribute
