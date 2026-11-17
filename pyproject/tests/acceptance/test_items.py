"""The automated items must decide from real evidence, not from their own shape (T-04).

Each check is run twice: once on the committed artifacts, where it must pass, and
once on a deliberately damaged copy, where it must fail.  A check that cannot
fail is not a check, and these are what keep the automated verdicts in
acceptance.json meaningful.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from psd2ui.verify import assembly, report
from tests.e2e.conftest import REPO_ROOT

CANONICAL = REPO_ROOT / "artifacts" / "ugui-demo"
#: The canonical product inlines every control into one display list, so it can
#: never name a missing component file.  This one describes eleven components as
#: separate files, which is the shape a screen that reuses a library has.
COMPONENT_PRODUCT = REPO_ROOT / "artifacts" / "psd2fgui-test"
COMPONENT_PROJECT = REPO_ROOT / "artifacts" / "psd2fgui-test-fgui"


def _a_component_file(product: Path) -> Path:
    """One component file the screen names, read from the report rather than typed.

    Component file names follow the component's display name, so a rename in the
    design renames them too.  Reading the name from the report keeps this test
    about the check and not about today's vocabulary.
    """
    payload = json.loads((product / "06-fgui" / "report.json").read_text(encoding="utf-8"))
    screen = payload["screen"]["component"]
    for record in payload["components"]:
        if record["file"] != screen:
            return Path(record["file"])
    raise AssertionError("the sample product names no component file besides the screen")


@pytest.fixture(scope="module")
def artifacts(tmp_path_factory):
    """A private copy of the committed artifacts, so damage stays local."""
    root = tmp_path_factory.mktemp("acceptance") / "artifacts"
    shutil.copytree(CANONICAL, root)
    return root


def test_screen_assembly_holds_for_the_committed_product(artifacts):
    verdicts = assembly.check_screen_assembly(artifacts, REPO_ROOT / "fguiproject")

    assert verdicts["fgui"]["status"] == "passed"


def test_screen_assembly_notices_a_component_file_that_is_missing(tmp_path):
    """The screen's display list must name files that the project really has."""
    damaged = tmp_path / "damaged"
    shutil.copytree(COMPONENT_PRODUCT, damaged)
    project = tmp_path / "project"
    shutil.copytree(COMPONENT_PROJECT, project)
    gone = _a_component_file(damaged)
    (project / gone).unlink()

    verdicts = assembly.check_screen_assembly(damaged, project)

    assert verdicts["fgui"]["status"] == "failed"
    assert gone.name in verdicts["fgui"]["detail"]


def test_screen_assembly_notices_a_report_that_is_not_json(artifacts, tmp_path):
    damaged = tmp_path / "damaged"
    shutil.copytree(artifacts, damaged)
    (damaged / "06-fgui" / "report.json").write_text("not json", encoding="utf-8")

    verdicts = assembly.check_screen_assembly(damaged, REPO_ROOT / "fguiproject")

    assert verdicts["fgui"]["status"] == "failed"
    assert "not readable JSON" in verdicts["fgui"]["detail"]


def test_the_manual_item_has_no_automatic_check_to_run():
    # evaluate() decides the automated items only; fgui-open never appears in its
    # result, so no automated signal can reach it.
    assert [item.id for item in report.ITEMS if item.method == report.MANUAL] == ["fgui-open"]


def test_evaluate_reports_a_failure_rather_than_raising(tmp_path, artifacts, capsys):
    # The FairyGUI project does not exist, so the assembly check cannot pass: the
    # failure has to come back as a verdict instead of an exception, and the
    # manual item must not appear among the results at all.
    verdicts = report.evaluate(
        out_dir=artifacts,
        fgui_project=tmp_path / "no-such-fgui-project",
    )

    verdict = verdicts["screen-assembly"]
    assert verdict["status"] == report.FAILED
    assert [backend["status"] for backend in verdict["backends"]] == [report.FAILED]
    assert "fgui-open" not in verdicts


def test_evaluate_decides_the_assembly_item_for_an_empty_product(
    tmp_path, artifacts, capsys
):
    # The project does not exist here, so the item has to fail rather than raise;
    # screen-assembly still reports its backend.
    verdicts = report.evaluate(
        out_dir=artifacts,
        fgui_project=tmp_path / "no-such-fgui-project",
    )

    verdict = verdicts["screen-assembly"]
    assert verdict["status"] == report.FAILED
    assert [backend["backend"] for backend in verdict["backends"]] == ["fgui"]
    assert all(backend["status"] == report.FAILED for backend in verdict["backends"])


def test_screen_assembly_keeps_its_backends_when_the_check_cannot_run(
    tmp_path, artifacts, capsys, monkeypatch
):
    # Contract 3 fixes the backends array as part of this item's shape, so even a
    # wholesale failure must report its entry rather than drop it.
    from psd2ui.verify import assembly as assembly_module

    def explode(*args, **kwargs):
        raise RuntimeError("the component tree vanished")

    monkeypatch.setattr(assembly_module, "check_screen_assembly", explode)
    verdicts = report.evaluate(out_dir=artifacts, fgui_project=tmp_path)

    record = verdicts["screen-assembly"]
    assert record["status"] == report.FAILED
    assert [backend["backend"] for backend in record["backends"]] == ["fgui"]
    assert all("vanished" in backend["detail"] for backend in record["backends"])
