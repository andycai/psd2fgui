"""Shared fixtures for the FairyGUI slice tests.

The upstream stages are consumed read-only, so the fixture links them into a
throw-away output directory instead of copying the committed artifacts.  The
project itself is written next to that temporary root through a relative
`--project` value, which is what the real command line uses too.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_DIR = REPO_ROOT / "artifacts" / "ugui-demo"

UPSTREAM_STAGES = ("01-parse", "02-classify", "03-assets")

PROJECT_DIRNAME = "fguiproject"


@pytest.fixture(scope="session")
def upstream(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An output directory that exposes the committed upstream stages."""
    out = tmp_path_factory.mktemp("out")
    for stage in UPSTREAM_STAGES:
        (out / stage).symlink_to(DEMO_DIR / stage, target_is_directory=True)
    return out


@pytest.fixture(scope="session")
def component_tree() -> dict:
    return json.loads((DEMO_DIR / "02-classify" / "component-tree.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def slice_record() -> dict:
    return json.loads((DEMO_DIR / "03-assets" / "slice.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def generated(tmp_path_factory: pytest.TempPathFactory, upstream: Path) -> dict:
    """Run the fgui stage once against the committed upstream artifacts."""
    from psd2ui.commands.fgui import run_fgui

    base = tmp_path_factory.getbasetemp()
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(base)
        # This suite pins the classifier-driven generator; the sample lives
        # under `art/screens/`, so auto would route it to the IR engine.
        assert run_fgui(upstream, PROJECT_DIRNAME, engine="legacy") == 0
    project = base / PROJECT_DIRNAME
    report = json.loads((upstream / "06-fgui" / "report.json").read_text(encoding="utf-8"))
    return {"out": upstream, "project": project, "report": report}


def component_root_ids(component_tree: dict) -> set[str]:
    """The nodes that own a component description (design D-6)."""
    from psd2ui.generate.fgui import elements

    return {
        node_id
        for node_id, node in component_tree["nodes"].items()
        if elements.is_component_root(node["type"])
    }


def component_file(project: Path, package: str, component_tree: dict, node_id: str) -> Path:
    """The description file of a component root, named by its display name."""
    name = component_tree["nodes"][node_id]["name"]
    directory = project / "assets" / package
    # The interface's Screen component sits at the package root; every other
    # description goes to components/.
    return (directory if name == "Screen" else directory / "components") / f"{name}.xml"


def read_component(project: Path, package: str, component_tree: dict, node_id: str) -> ET.Element:
    """Parse the generated description of one component root."""
    return ET.fromstring(component_file(project, package, component_tree, node_id).read_text(encoding="utf-8"))


def display_objects(root: ET.Element) -> list[ET.Element]:
    display = root.find("displayList")
    assert display is not None, "component has no displayList"
    return list(display)


def inlined_displays(project: Path, package: str, component_tree: dict) -> dict[str, list[ET.Element]]:
    """Every inlined display object, grouped by node id.

    Component instances are references to another description, not display
    objects of their own; a component's own display object (an input field) is
    its id-named root display and is not an inlined leaf either.  Both are
    skipped.  Grouping instead of keying by id lets a test prove a leaf is
    inlined exactly once.
    """
    found: dict[str, list[ET.Element]] = {}
    for node_id in component_root_ids(component_tree):
        for item in display_objects(read_component(project, package, component_tree, node_id)):
            if item.tag == "component" or item.get("id") == node_id:
                continue
            found.setdefault(item.get("id"), []).append(item)
    return found
