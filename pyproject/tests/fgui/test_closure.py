"""T-07: the minimal project used to confirm the schema in the editor (AC-6, contract 3)."""

from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "fgui_minimal_closure.py"


def _run(target: Path) -> subprocess.CompletedProcess:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result


def _package_dir(target: Path) -> Path:
    return next(target.glob("assets/*"))


def test_script_builds_a_minimal_project(tmp_path: Path) -> None:
    target = tmp_path / "fgui-minimal"
    _run(target)

    assert len(list(target.glob("*.fairy"))) == 1
    assert len(list(target.glob("assets/*/package.xml"))) == 1
    assert len(list(target.glob("assets/*/images/*.png"))) == 1
    components = sorted(
        path.name for path in target.glob("assets/*/components/*.xml") if path.name != "package.xml"
    )
    assert components == ["Button.xml"]
    assert len(list(target.glob("assets/*/Screen.xml"))) == 1
    for path in target.rglob("*"):
        if path.is_file():
            assert path.stat().st_size > 0, path


def test_minimal_screen_is_the_single_exported_component(tmp_path: Path) -> None:
    target = tmp_path / "fgui-minimal"
    _run(target)
    package = ET.fromstring((_package_dir(target) / "package.xml").read_text(encoding="utf-8"))
    exported = [
        item
        for item in package.find("resources").findall("component")
        if item.get("exported") == "true"
    ]
    assert len(exported) == 1
    assert exported[0].get("id") == "screen"
    assert exported[0].get("name") == "Screen.xml"
    assert exported[0].get("path") == "/"


def test_minimal_screen_lists_an_inline_picture_and_a_button_reference(tmp_path: Path) -> None:
    target = tmp_path / "fgui-minimal"
    _run(target)
    screen = ET.fromstring((_package_dir(target) / "Screen.xml").read_text(encoding="utf-8"))
    items = list(screen.find("displayList"))
    assert [item.tag for item in items] == ["image", "component"]
    assert [item.get("id") for item in items] == ["n000001", "n000002"]
    assert items[0].get("src") == "r000001"
    assert items[1].get("src") == "n000002"


def test_minimal_project_files_are_named_in_the_output(tmp_path: Path) -> None:
    target = tmp_path / "fgui-minimal"
    result = _run(target)
    for path in target.rglob("*"):
        if path.is_file():
            assert str(path.resolve()) in result.stdout, path


def test_minimal_project_declares_the_design_resolution(tmp_path: Path) -> None:
    target = tmp_path / "fgui-minimal"
    _run(target)
    adaption = json.loads((target / "settings" / "Adaptation.json").read_text(encoding="utf-8"))
    assert (adaption["designResolutionX"], adaption["designResolutionY"]) == (750, 1334)


def test_minimal_button_component_uses_the_button_extension(tmp_path: Path) -> None:
    target = tmp_path / "fgui-minimal"
    _run(target)
    component = _package_dir(target) / "components" / "Button.xml"
    root = ET.fromstring(component.read_text(encoding="utf-8"))
    assert root.tag == "component"
    assert root.get("extention") == "Button"
    assert root.find("Button") is not None
    assert root.find("displayList").find("image") is not None


def test_sample_joins_an_existing_project_instead_of_adding_a_second_one(tmp_path: Path) -> None:
    """Design D-2 is one project holding many packages."""
    from psd2ui.generate.fgui import project as project_module

    target = tmp_path / "fguiproject"
    project_module.ensure_project(target, "demo")
    _run(target)

    descriptions = sorted(p.name for p in target.glob("*.fairy"))
    assert descriptions == ["game.fairy"]
    assert (target / "assets" / "minimal" / "package.xml").is_file()
    assert not (target / "assets" / "demo").exists()


def test_minimal_project_is_reproducible(tmp_path: Path) -> None:
    from psd2ui.manifest import sha256_file

    first = tmp_path / "a"
    second = tmp_path / "b"
    _run(first)
    _run(second)
    left = {str(p.relative_to(first)): sha256_file(p) for p in sorted(first.rglob("*")) if p.is_file()}
    right = {str(p.relative_to(second)): sha256_file(p) for p in sorted(second.rglob("*")) if p.is_file()}
    assert left == right
    assert left
