"""The three-level determinism check: default, --quick and --full (T-06, D-4).

The check has to hold for a pipeline whose stages and products are discovered
rather than listed, so these cover the derived scoping: which extra product
directory a full run compares, how the replayed stage is located at all, and that
a difference in any of those files is reported by name rather than swallowed.
"""

from __future__ import annotations

import importlib.util
import json

import pytest

from tests.e2e.conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "pyproject" / "scripts" / "check_determinism.py"


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("check_determinism_full", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _page(root, name, body):
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def _report_stage(root, name, report):
    """A stage directory carrying the report the pipeline writes."""
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "report.json").write_text(json.dumps(report), encoding="utf-8")
    return directory


def _output(root, stages):
    for name in stages:
        _page(root / name, "payload.json", "{}")
    (root / "manifest.json").write_text('{"stages": {}}', encoding="utf-8")
    return root


# --- the product snapshot ---------------------------------------------------


def test_a_product_snapshot_covers_every_file_below_every_root(check, tmp_path):
    _page(tmp_path / "fguiproject" / "assets" / "ugui-demo", "Screen.xml", "a")
    _page(tmp_path / "fguiproject" / "assets" / "ugui-demo" / "components", "Buttons.xml", "b")
    _page(tmp_path / "fguiproject", "game.fairy", "c")

    snapshot = check.product_snapshot(tmp_path, ("fguiproject",))

    assert sorted(snapshot) == [
        "fguiproject/assets/ugui-demo/Screen.xml",
        "fguiproject/assets/ugui-demo/components/Buttons.xml",
        "fguiproject/game.fairy",
    ]


def test_a_missing_product_root_is_named_rather_than_ignored(check, tmp_path):
    _page(tmp_path / "fguiproject", "game.fairy", "a")

    with pytest.raises(check.ProductRootError) as excinfo:
        check.product_snapshot(tmp_path, ("fguiproject", "no-such-product"))

    assert "no-such-product" in str(excinfo.value)


def test_differences_report_added_removed_and_changed_files(check, tmp_path):
    before_root = tmp_path / "before"
    after_root = tmp_path / "after"
    for root in (before_root, after_root):
        _page(root / "fguiproject" / "assets", "Screen.xml", "same")
        _page(root / "fguiproject" / "assets", "Buttons.xml", "before")
        _page(root / "fguiproject" / "assets", "Extra.xml", "gone")
    _page(after_root / "fguiproject" / "assets", "Buttons.xml", "after")
    (after_root / "fguiproject" / "assets" / "Extra.xml").unlink()
    _page(after_root / "fguiproject" / "assets", "New.xml", "new")

    before = check.product_snapshot(before_root, ("fguiproject",))
    after = check.product_snapshot(after_root, ("fguiproject",))

    # Reported in file-name order, so the list is stable from run to run.
    assert check.product_differences(before, after) == [
        "content differs: fguiproject/assets/Buttons.xml",
        "absent from the re-run: fguiproject/assets/Extra.xml",
        "only in the re-run: fguiproject/assets/New.xml",
    ]


def test_identical_products_produce_no_difference(check, tmp_path):
    for name in ("before", "after"):
        _page(tmp_path / name / "fguiproject" / "assets", "Screen.xml", "x")

    before = check.product_snapshot(tmp_path / "before", ("fguiproject/assets",))
    after = check.product_snapshot(tmp_path / "after", ("fguiproject/assets",))

    assert check.product_differences(before, after) == []


# --- the command line -------------------------------------------------------


def test_the_full_flag_is_recognised_and_excludes_quick(check):
    parser = check.build_parser()

    assert parser.parse_args(["out", "--full"]).full is True
    assert parser.parse_args(["out"]).full is False
    with pytest.raises(SystemExit):
        parser.parse_args(["out", "--full", "--quick"])


# --- recording the replayed product inventory -------------------------------


def test_the_inventory_step_names_the_module_and_the_replayed_location(check, tmp_path):
    reference = _output(tmp_path, stages=("01-parse", "02-classify", "03-assets"))
    _report_stage(reference, "06-fgui", {"project": "fguiproject/game.fairy"})
    scratch = tmp_path / "scratch"

    argv = check.inventory_argv(tmp_path / "candidate", check.target_arguments(reference, scratch))

    assert argv[1:7] == [
        "run",
        "--project",
        str(REPO_ROOT / "pyproject"),
        "python",
        "-m",
        "psd2ui.pipeline",
    ]
    assert argv[7] == str(tmp_path / "candidate")
    # The FairyGUI project is reused where it lives -- it is a product directory
    # the replay does not redirect into scratch -- and the report is what says so.
    assert argv[8] == "fguiproject"


def test_a_stage_without_its_location_stops_the_check(check, tmp_path):
    reference = _output(tmp_path, stages=("01-parse",))
    # No 06-fgui report, so the inventory has no project to name.
    arguments = check.target_arguments(reference, tmp_path / "scratch")

    with pytest.raises(check.StageArgumentError) as excinfo:
        check.inventory_argv(tmp_path / "candidate", arguments)

    assert excinfo.value.stage == "fgui"


def test_the_manifest_entries_are_part_of_the_comparison(check, tmp_path):
    """The interface entries are aggregate data, so they must be compared too.

    They are read out of the stage reports rather than off the disk, which is
    what lets the replayed manifest match; a candidate that dropped them would
    otherwise compare equal on every stage directory.
    """
    reference = _output(tmp_path / "reference", stages=("01-parse",))
    candidate = _output(tmp_path / "candidate", stages=("01-parse",))
    (reference / "manifest.json").write_text(
        json.dumps(
            {
                "stages": {"01-parse": "ok"},
                "entries": {
                    "fgui": {"kind": "component", "path": "fguiproject/assets/ugui-demo/Screen.xml"}
                },
            }
        ),
        encoding="utf-8",
    )
    (candidate / "manifest.json").write_text(
        json.dumps({"stages": {"01-parse": "ok"}}), encoding="utf-8"
    )

    problems = check.compare(reference, candidate, quick=False)

    assert problems == ["content differs: manifest.json"]


def test_the_full_product_roots_are_the_one_the_design_names(check):
    assert dict(check.PRODUCT_ROOTS) == {"fgui": "fguiproject"}


def test_the_snapshot_roots_are_real_product_directories(check):
    assert set(check.SNAPSHOT_ROOTS) <= set(check.PRODUCT_ROOTS.values())
