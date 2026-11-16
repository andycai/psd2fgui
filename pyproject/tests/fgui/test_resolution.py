"""T-05: the project design resolution (FRD REQ-5, AC-5)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from psd2ui.generate.fgui import schema

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_design_resolution_is_750_by_1334(generated) -> None:
    pairs = {
        "width": schema.SCHEMA.adaption_width_key,
        "height": schema.SCHEMA.adaption_height_key,
    }
    adaption = json.loads(
        (generated["project"] / "settings" / "Adaptation.json").read_text(encoding="utf-8")
    )
    assert adaption[pairs["width"]] == 750
    assert adaption[pairs["height"]] == 1334


def test_design_resolution_matches_the_component_tree_canvas(generated, component_tree) -> None:
    adaption = json.loads(
        (generated["project"] / "settings" / "Adaptation.json").read_text(encoding="utf-8")
    )
    canvas = component_tree["canvas"]
    assert [adaption[schema.SCHEMA.adaption_width_key], adaption[schema.SCHEMA.adaption_height_key]] == [
        canvas["width"],
        canvas["height"],
    ]


def test_design_size_is_reported(generated, component_tree) -> None:
    assert generated["report"]["design_size"] == [
        component_tree["canvas"]["width"],
        component_tree["canvas"]["height"],
    ]


def test_the_project_adapts_to_a_canvas_that_is_not_the_sample(tmp_path):
    """A 720x1440 screen must not land in a 750x1334 project.

    The stage used to default its design resolution to a constant pair, so a
    document authored at another canvas produced a project whose adaptation and
    whose root component disagreed: the root said size="720,1440" while the
    project scaled against 750x1334.
    """
    from psd2ui.commands.fgui import run_fgui

    out = tmp_path / "out"
    out.mkdir()
    # Copy, never symlink: writing through a symlinked stage would edit the
    # shared sample artifacts this suite reads from.
    for stage in ("01-parse", "02-classify", "03-assets"):
        shutil.copytree(REPO_ROOT / "artifacts" / "ugui-demo" / stage, out / stage)
    tree_path = out / "02-classify" / "component-tree.json"
    payload = json.loads(tree_path.read_text(encoding="utf-8"))
    payload["canvas"]["width"], payload["canvas"]["height"] = 720, 1440
    tree_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(tmp_path)
        assert run_fgui(out, "fguiproject", engine="legacy") == 0

    adaption = json.loads(
        (tmp_path / "fguiproject" / "settings" / "Adaptation.json").read_text(encoding="utf-8")
    )
    assert adaption[schema.SCHEMA.adaption_width_key] == 720
    assert adaption[schema.SCHEMA.adaption_height_key] == 1440
    report = json.loads((out / "06-fgui" / "report.json").read_text(encoding="utf-8"))
    assert report["design_size"] == [720, 1440]
