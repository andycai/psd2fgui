"""T-04: the description files must be serialised deterministically (design contract 4)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from psd2ui.generate.fgui import xmlwrite


def _sample() -> ET.Element:
    return xmlwrite.element(
        "component",
        [("size", "120,44"), ("extention", "Button")],
        [
            xmlwrite.element("displayList", [], [
                xmlwrite.element("image", [("id", "n0"), ("src", "r000003"), ("xy", "0,0")]),
            ]),
            xmlwrite.element("Button"),
        ],
    )


def test_written_bytes_are_identical_across_runs(tmp_path: Path) -> None:
    first = xmlwrite.write(_sample(), tmp_path / "a.xml").read_bytes()
    second = xmlwrite.write(_sample(), tmp_path / "b.xml").read_bytes()
    assert first == second


def test_attribute_order_follows_declaration_order(tmp_path: Path) -> None:
    text = xmlwrite.write(_sample(), tmp_path / "a.xml").read_text(encoding="utf-8")
    assert 'size="120,44" extention="Button"' in text


def test_indentation_is_two_spaces_utf8_and_newline_terminated(tmp_path: Path) -> None:
    raw = xmlwrite.write(_sample(), tmp_path / "a.xml").read_bytes()
    text = raw.decode("utf-8")
    assert text.startswith('<?xml version="1.0" encoding="utf-8"?>\n')
    assert text.endswith("\n")
    assert "\n  <displayList>" in text
    assert "\n    <image " in text
    assert b"\r" not in raw


def test_empty_elements_use_the_self_closing_form(tmp_path: Path) -> None:
    text = xmlwrite.write(_sample(), tmp_path / "a.xml").read_text(encoding="utf-8")
    assert "<Button/>" in text
    assert " />" not in text


def test_no_timestamp_random_identifier_or_absolute_path(tmp_path: Path) -> None:
    text = xmlwrite.write(_sample(), tmp_path / "a.xml").read_text(encoding="utf-8")
    assert str(tmp_path) not in text
    assert "time" not in text.lower()
    assert "uuid" not in text.lower()


def test_markup_characters_are_escaped(tmp_path: Path) -> None:
    root = xmlwrite.element("text", [("id", "n0"), ("text", 'a<b & c>"d"')])
    text = xmlwrite.write(root, tmp_path / "a.xml").read_text(encoding="utf-8")
    assert 'text="a&lt;b &amp; c&gt;&quot;d&quot;"' in text
    assert ET.fromstring(text).get("text") == 'a<b & c>"d"'


def test_line_breaks_survive_a_round_trip(tmp_path: Path) -> None:
    """A literal newline in an attribute is normalised to a space on re-read."""
    root = xmlwrite.element("text", [("id", "n0"), ("text", "first\nsecond\tthird")])
    text = xmlwrite.write(root, tmp_path / "a.xml").read_text(encoding="utf-8")
    assert "&#xA;" in text and "&#x9;" in text
    assert ET.fromstring(text).get("text") == "first\nsecond\tthird"


def test_the_result_is_well_formed_xml(tmp_path: Path) -> None:
    path = xmlwrite.write(_sample(), tmp_path / "a.xml")
    assert ET.parse(path).getroot().tag == "component"
