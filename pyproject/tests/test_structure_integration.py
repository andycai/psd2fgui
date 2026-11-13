"""#13: one layout verdict, not two.

The layout rules of `docs/psd-spec.md` §2.7 used to live only in the command-line
checker, so the same document could fail that check and pass `uiir --check` with
no way to reconcile the two.  Measured on `art/screens/ugui-demo.psd`: the checker reported two
errors while `uiir` passed.

The rules now live in :mod:`psd2ui.structure`, the command line imports them, and
`uiir` applies them to the document it has already parsed.  What these tests pin:

* the two callers cannot disagree, because there is one implementation;
* the verdict is always reported, and blocking only on request -- the committed
  sample is buildable by design and fails the layout rules, so making them block
  by default would fail the baseline for being what it is;
* the layout findings stay out of the pipeline's diagnostic code tables, which the
  spec keeps as separate closed sets.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer

from psd2ui import structure
from psd2ui.commands import uiir as uiir_command

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"
SCRIPT = REPO_ROOT / "scripts" / "check_psd_structure.py"


@pytest.fixture(scope="module")
def cli():
    spec = importlib.util.spec_from_file_location("check_psd_structure_one_copy", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _solid(size, colour=(200, 30, 30, 255)) -> Image.Image:
    return Image.new("RGBA", size, colour)


def _compliant_psd(tmp_path: Path) -> Path:
    """A document whose hierarchy the layout rules accept.

    GameUI > Common #lib > BtnPrimary: a working wrapper, one ``#lib`` group and
    one component group.  This is the shape §2.7 asks for, and the pipeline
    builds it as a single canvas screen.
    """
    psd = PSDImage.frompil(_solid((80, 60), (0, 0, 0, 0)))
    root = Group.new(psd, "GameUI")
    common = Group.new(root, "Common #lib")
    button = Group.new(common, "BtnPrimary")
    PixelLayer.frompil(_solid((20, 10)), button, "plate")
    path = tmp_path / "psd" / "GameUI.psd"
    path.parent.mkdir(parents=True, exist_ok=True)
    psd.save(path)
    return path


# --- one implementation -----------------------------------------------------


def test_the_command_line_uses_the_package_rules(cli):
    """The script must not carry its own copy of the rules."""
    assert cli.check_tree is structure.check_tree
    assert cli.node_from_layer is structure.node_from_layer
    assert cli.ERROR_CODES is structure.ERROR_CODES
    assert cli.WARNING_CODES is structure.WARNING_CODES


def test_the_command_line_and_the_package_reach_the_same_verdict(cli):
    """Same file, two entry points, one answer."""
    from_path = cli.check_file(DEMO_PSD)

    psd = PSDImage.open(DEMO_PSD)
    from_tree = structure.check_layers(psd, path=DEMO_PSD)

    assert [(i.code, i.where) for i in from_path.issues] == [
        (i.code, i.where) for i in from_tree.issues
    ]


def test_checking_an_open_document_does_not_reopen_it(cli, monkeypatch):
    """A caller that has parsed the file must not pay for a second parse."""
    psd = PSDImage.open(DEMO_PSD)

    def refuse(*args, **kwargs):
        raise AssertionError("the document was reopened")

    monkeypatch.setattr(structure, "PSDImage", type("X", (), {"open": staticmethod(refuse)}))
    result = structure.check_layers(psd, path=DEMO_PSD)

    assert result.warnings


# --- what the rules say -----------------------------------------------------


def test_a_compliant_hierarchy_has_no_findings(tmp_path):
    psd = PSDImage.open(_compliant_psd(tmp_path))

    result = structure.check_layers(psd)

    assert result.issues == [], [issue.message for issue in result.issues]
    assert result.status == "pass"


def test_two_top_level_packages_are_fine(tmp_path):
    """The layout is flat now: two marked groups are two packages."""
    psd = PSDImage.frompil(_solid((40, 30), (0, 0, 0, 0)))
    one = Group.new(psd, "One #screen")
    PixelLayer.frompil(_solid((5, 5)), one, "bg")
    two = Group.new(psd, "Two #lib")
    Group.new(two, "Btn")
    path = tmp_path / "psd" / "Two.psd"
    path.parent.mkdir(parents=True, exist_ok=True)
    psd.save(path)

    result = structure.check_file(path)

    assert result.issues == [], [issue.message for issue in result.issues]


# --- the command line -------------------------------------------------------


def _run_check(psd: Path, tmp_path: Path, **kwargs) -> int:
    return uiir_command.run_uiir(
        psd_path=psd, out_dir=None, project_root=tmp_path, check_only=True, **kwargs
    )


def test_uiir_reports_the_layout_findings_without_blocking(tmp_path, capfd):
    """The sample is buildable and fails the layout rules; that must be visible."""
    status = _run_check(DEMO_PSD, REPO_ROOT)

    assert status == 0
    err = capfd.readouterr().err
    assert "§2.7" in err
    assert "LAYOUT_NO_PACKAGE" in err
    assert "不阻断" in err


def test_strict_structure_makes_the_layout_findings_block(tmp_path, capfd):
    status = _run_check(DEMO_PSD, REPO_ROOT, strict_structure=True)

    assert status == 1
    assert "阻断" in capfd.readouterr().err


def test_a_compliant_document_reports_a_pass(tmp_path, capfd):
    psd = _compliant_psd(tmp_path)

    status = _run_check(psd, tmp_path, strict_structure=True)

    assert status == 0
    assert "通过" in capfd.readouterr().err


def test_the_layout_verdict_is_written_beside_the_ir(tmp_path):
    out = tmp_path / "out"
    uiir_command.run_uiir(
        psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, assets=True
    )

    payload = json.loads((out / uiir_command.LAYOUT_NAME).read_text(encoding="utf-8"))
    assert payload["schema"] == structure.SCHEMA
    assert payload["strict"] is False
    codes = {issue["code"] for issue in payload["files"][0]["issues"]}
    assert "LAYOUT_NO_PACKAGE" in codes
    assert payload["summary"]["warnings"] == len(codes)


def test_the_layout_report_is_deterministic(tmp_path):
    first = tmp_path / "a"
    second = tmp_path / "b"
    for out in (first, second):
        uiir_command.run_uiir(
            psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, assets=True
        )

    assert (first / uiir_command.LAYOUT_NAME).read_bytes() == (
        second / uiir_command.LAYOUT_NAME
    ).read_bytes()


# --- the two code tables stay apart -----------------------------------------


def test_the_layout_codes_are_not_pipeline_diagnostics():
    """§7.2/§7.3 and §7.4 are separate closed sets; mixing them loses meaning."""
    from psd2ui.uiir import diagnostics

    overlap = structure.ERROR_CODES | structure.WARNING_CODES
    assert not (overlap & diagnostics.ERROR_CODES)
    assert not (overlap & diagnostics.WARNING_CODES)
