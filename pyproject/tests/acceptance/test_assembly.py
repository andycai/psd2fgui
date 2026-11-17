"""The screen-assembly item: one entry, judged on the product itself (T-02, AC-9).

A green "every part imported" is not the same as "opening one thing shows the
whole interface": the first acceptance round passed while the products were
fifty disconnected fragments.  The backend is therefore judged on its own
product -- the component's display list -- so a failure names what a reader
would have opened.

The positive cases run against the committed product; the negative cases run
against a private copy that is damaged on purpose.  A check that cannot fail is
not a check.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from psd2ui.verify import assembly
from tests.e2e.conftest import REPO_ROOT

CANONICAL = REPO_ROOT / "artifacts" / "ugui-demo"
FGUI_PROJECT = REPO_ROOT / "fguiproject"
#: The canonical demo inlines every control into one display list, which is the
#: right shape for a screen that reuses nothing.  This product describes eleven
#: components as separate files, and is what a missing-file case needs.
COMPONENT_PRODUCT = REPO_ROOT / "artifacts" / "psd2fgui-test"
COMPONENT_PROJECT = REPO_ROOT / "artifacts" / "psd2fgui-test-fgui"


def _a_component_file(product: Path) -> Path:
    """One component file the screen names, read from the report rather than typed."""
    payload = json.loads((product / "06-fgui" / "report.json").read_text(encoding="utf-8"))
    screen = payload["screen"]["component"]
    for record in payload["components"]:
        if record["file"] != screen:
            return Path(record["file"])
    raise AssertionError("the sample product names no component file besides the screen")


def _check(root, *, fgui_project=None):
    return assembly.check_screen_assembly(
        out_dir=root / "artifacts",
        fgui_project=fgui_project if fgui_project is not None else root / "fguiproject",
    )


def _statuses(result):
    return {backend: entry["status"] for backend, entry in result.items()}


def test_the_canonical_product_is_assembled():
    result = assembly.check_screen_assembly(
        out_dir=CANONICAL,
        fgui_project=FGUI_PROJECT,
    )

    assert sorted(result) == ["fgui"]
    assert _statuses(result) == {"fgui": "passed"}
    assert result["fgui"]["entry"].endswith("assets/ugui-demo/ugui-demo.xml")
    for backend, entry in result.items():
        assert entry["detail"] == "", backend


def test_a_screen_component_that_is_not_where_the_report_says_fails_the_backend(
    products, tmp_path
):
    """The check must judge the product the report points at, not a guess."""
    tree = _copy(products, tmp_path)
    (tree / "artifacts" / "06-fgui" / "report.json").write_text(
        json.dumps(
            {
                "screen": {"component": "fguiproject/assets/ugui-demo/Gone.xml"},
                "components": [],
                "resources": [],
            }
        ),
        encoding="utf-8",
    )

    result = _check(tree)

    assert _statuses(result) == {"fgui": "failed"}
    assert "Gone.xml" in result["fgui"]["detail"]


def test_a_deleted_fgui_component_file_fails_the_backend(tmp_path):
    """The root display list still matches, but its component files are gone.

    Judged on a product whose screen really names component files: the canonical
    demo inlines every control into one display list, so no deletion there could
    ever make this item fail.
    """
    tree = tmp_path / "tree"
    shutil.copytree(COMPONENT_PRODUCT, tree / "artifacts")
    shutil.copytree(COMPONENT_PROJECT, tree / "fguiproject")
    gone = _a_component_file(tree / "artifacts")
    (tree / "fguiproject" / gone).unlink()

    result = _check(tree)

    assert _statuses(result) == {"fgui": "failed"}
    assert gone.name in result["fgui"]["detail"]


def test_a_fgui_report_without_a_screen_entry_is_isolated(products, tmp_path):
    tree = _copy(products, tmp_path)
    report = tree / "artifacts" / "06-fgui" / "report.json"
    payload = json.loads(report.read_text(encoding="utf-8"))
    payload.pop("screen")
    report.write_text(json.dumps(payload), encoding="utf-8")

    result = _check(tree)

    assert _statuses(result) == {"fgui": "failed"}
    assert "screen" in result["fgui"]["detail"]


# --- the private copy the negative cases damage -----------------------------


@pytest.fixture(scope="module")
def products(tmp_path_factory):
    """A private, complete copy of the canonical products to damage."""
    root = tmp_path_factory.mktemp("assembly-products")
    shutil.copytree(CANONICAL, root / "artifacts")
    shutil.copytree(FGUI_PROJECT, root / "fguiproject")
    return root


def _copy(products, tmp_path):
    tree = tmp_path / "tree"
    shutil.copytree(products, tree)
    return tree


# --- a cross-package instance names its target package -----------------------
#
# Measured by an acceptance reviewer on a Shop build that referenced a component
# of CommonButtons: the product was `ofgui validate`-clean while this item failed
# with "x9ru9k2i (no component record)".  The check looked the child's *instance*
# id up in a table of component *definitions*; a cross-package reference carries
# pkg + fileName because its description is not in this package at all.


def _cross_package_project(tmp_path):
    """A project where a screen references a component described elsewhere."""
    project = tmp_path / "fguiproject"
    (project / "assets" / "Shop").mkdir(parents=True)
    (project / "assets" / "Common").mkdir(parents=True)
    (project / "assets" / "Common" / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<packageDescription id="comm0001"><resources>'
        '<component id="btn00001" name="btn.xml" path="/components/" exported="true"/>'
        "</resources></packageDescription>\n",
        encoding="utf-8",
    )
    (project / "assets" / "Common" / "components").mkdir()
    (project / "assets" / "Common" / "components" / "btn.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<component size="10,10"><displayList/></component>\n',
        encoding="utf-8",
    )
    (project / "assets" / "Shop" / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<packageDescription id="shop0001"><resources>'
        '<component id="screen01" name="Screen.xml" path="/" exported="true"/>'
        "</resources></packageDescription>\n",
        encoding="utf-8",
    )
    (project / "assets" / "Shop" / "Screen.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<component size="100,100"><displayList>'
        '<component id="inst0001" name="btn" src="btn00001" '
        'fileName="components/btn.xml" pkg="comm0001" xy="0,0" size="10,10"/>'
        "</displayList></component>\n",
        encoding="utf-8",
    )
    return project


def _report_for(project):
    return {
        "engine": "uiir",
        "screen": {"component": "fguiproject/assets/Shop/Screen.xml"},
        "components": [
            {"node": "screen01", "file": "fguiproject/assets/Shop/Screen.xml"},
            {"node": "btn00001", "file": "fguiproject/assets/Common/components/btn.xml"},
        ],
        "resources": [],
    }


def test_a_cross_package_instance_is_resolved_through_its_package(tmp_path, monkeypatch):
    project = _cross_package_project(tmp_path)
    report = _report_for(project)
    monkeypatch.setattr(assembly, "_stage_report", lambda *a, **k: report)

    verdict = assembly.check_fgui(tmp_path / "out", project)

    assert verdict["status"] == "passed", verdict


# --- an IR-engine product names its components in two languages -------------
#
# The IR report carries `node` (the IR key, `e_48lliky2`) and `id` (the editor
# id, `48lliky2`) because they answer different questions: one follows a
# reference through the IR, the other opens a file in the package.  A displayList
# refers to its children with `src`, which is the editor id -- `48lliky2` for a
# component instance, and a *different* id for a smart object's placement
# (`834urxc7`), whose definition is still `u6x3ml1e`.
#
# Measured on art/screens/Main.psd: this item failed all twelve
# component children with "(no component record)" while every one of those files
# existed and `ofgui validate` reported the project VALID.  The earlier fixtures
# put the editor id in `node`, so the table and the lookup agreed and the check
# could not fail.


def _ir_engine_project(tmp_path):
    """A same-package product shaped the way the IR engine writes it."""
    project = tmp_path / "fguiproject"
    (project / "assets" / "Main" / "components").mkdir(parents=True)
    (project / "assets" / "Main" / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<packageDescription id="main0001"><resources>'
        '<component id="screen01" name="Screen.xml" path="/" exported="true"/>'
        '<component id="48lliky2" name="48lliky2.xml" path="/components/"/>'
        '<component id="u6x3ml1e" name="u6x3ml1e.xml" path="/components/"/>'
        "</resources></packageDescription>\n",
        encoding="utf-8",
    )
    for name in ("48lliky2", "u6x3ml1e"):
        (project / "assets" / "Main" / "components" / f"{name}.xml").write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<component size="10,10"><displayList/></component>\n',
            encoding="utf-8",
        )
    (project / "assets" / "Main" / "Screen.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<component size="100,100"><displayList>'
        '<component id="48lliky2" name="主按钮" src="48lliky2" xy="0,0" size="10,10"/>'
        '<component id="834urxc7" name="卡片源" src="u6x3ml1e" xy="0,20" size="10,10"/>'
        '<component id="7evx6zxt" name="卡片源2" src="u6x3ml1e" xy="0,40" size="10,10"/>'
        "</displayList></component>\n",
        encoding="utf-8",
    )
    return project


def _ir_engine_report():
    return {
        "engine": "uiir",
        "screen": {
            "id": "c_screen01",
            "package": "Main",
            "component": "assets/Main/Screen.xml",
        },
        "components": [
            {
                "node": "c_screen01",
                "id": "screen01",
                "file": "assets/Main/Screen.xml",
            },
            {
                "node": "e_48lliky2",
                "id": "48lliky2",
                "file": "assets/Main/components/48lliky2.xml",
            },
            {
                "node": "c_u6x3ml1e",
                "id": "u6x3ml1e",
                "file": "assets/Main/components/u6x3ml1e.xml",
            },
        ],
        "resources": [],
    }


def _stub_ir_engine(monkeypatch, report):
    monkeypatch.setattr(assembly, "_stage_report", lambda *a, **k: report)


def test_an_ir_engine_product_resolves_the_components_its_display_list_names(
    tmp_path, monkeypatch
):
    project = _ir_engine_project(tmp_path)
    _stub_ir_engine(monkeypatch, _ir_engine_report())

    verdict = assembly.check_fgui(tmp_path / "out", project)

    assert verdict["status"] == "passed", verdict


def test_an_ir_engine_product_with_a_missing_component_file_still_fails(tmp_path, monkeypatch):
    """Resolving through `src` must not turn the check into a rubber stamp."""
    project = _ir_engine_project(tmp_path)
    (project / "assets" / "Main" / "components" / "u6x3ml1e.xml").unlink()
    _stub_ir_engine(monkeypatch, _ir_engine_report())

    with pytest.raises(assembly.AssemblyError, match="not there"):
        assembly.check_fgui(tmp_path / "out", project)


def test_a_cross_package_instance_pointing_at_a_missing_file_fails(tmp_path, monkeypatch):
    project = _cross_package_project(tmp_path)
    (project / "assets" / "Common" / "components" / "btn.xml").unlink()
    report = _report_for(project)
    monkeypatch.setattr(assembly, "_stage_report", lambda *a, **k: report)

    with pytest.raises(assembly.AssemblyError, match="not there"):
        assembly.check_fgui(tmp_path / "out", project)
