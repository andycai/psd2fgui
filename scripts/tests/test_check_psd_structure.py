"""Tests for scripts/check_psd_structure.py.

Run from the repository root:

    uv run --project pyproject pytest scripts/tests -q
"""

# pyright: reportMissingImports=false
# The LSP workspace does not load pyproject/.venv for root-level scripts;
# the tests run through `uv run --project pyproject`.
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from types import ModuleType

from PIL import Image
from psd2ui.uiir import roles
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_psd_structure.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_psd_structure", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check = _load_script()


def group(name: str, *children: dict) -> dict:
    return {"name": name, "children": children}


def pixel(name: str = "Pixel") -> dict:
    return {"name": name, "pixel": True}


def _add(parent, node: dict) -> None:
    if node.get("pixel"):
        PixelLayer.frompil(
            Image.new("RGB", (2, 2), (0, 0, 0)), parent, node["name"]
        )
        return
    created = Group.new(parent, node["name"])
    for child in node.get("children", ()):
        _add(created, child)


def make_psd(path: Path, *tree: dict) -> Path:
    """Write a real PSD whose layer tree is *tree*."""
    psd = PSDImage.new("RGB", (64, 64))
    for node in tree:
        _add(psd, node)
    path.parent.mkdir(parents=True, exist_ok=True)
    psd.save(path)
    return path


def codes(result) -> set[str]:
    return {issue.code for issue in result.issues}


# --- the path names the package ----------------------------------------------


def test_a_screen_document_has_no_findings(tmp_path: Path) -> None:
    path = make_psd(tmp_path / "screens" / "ok.psd", group("RootUI", pixel("Bg")))
    result = check.check_file(path)
    assert result.issues == []
    assert result.ok


def test_a_kit_is_checked_by_the_same_rule(tmp_path: Path) -> None:
    path = make_psd(
        tmp_path / "library" / "Common" / "Buttons.psd",
        group("BtnPrimary", pixel("plate")),
        group("ItemCard", pixel("plate")),
    )
    assert check.check_file(path).issues == []


def test_a_nested_directory_still_names_the_package(tmp_path: Path) -> None:
    path = make_psd(tmp_path / "screens" / "Shop" / "ShopMain.psd", pixel("Bg"))
    assert check.check_file(path).issues == []


def test_psb_files_are_checked(tmp_path: Path) -> None:
    path = make_psd(tmp_path / "screens" / "ok.psb", pixel("Bg"))
    assert check.check_file(path).issues == []


def test_a_document_outside_the_convention_is_an_error(tmp_path: Path) -> None:
    path = make_psd(tmp_path / "unsorted" / "Loose.psd", pixel("Bg"))
    result = check.check_file(path)
    assert codes(result) == {"LAYOUT_NO_PACKAGE"}
    assert not result.ok
    assert "screens/" in result.issues[0].message


def test_a_kit_with_nothing_to_export_is_a_warning(tmp_path: Path) -> None:
    path = make_psd(tmp_path / "library" / "Empty.psd", pixel("Bg"))
    result = check.check_file(path)
    assert codes(result) == {"LAYOUT_PACKAGE_EMPTY"}
    assert result.ok


def test_a_shape_that_used_to_mean_something_is_now_just_layers(tmp_path: Path) -> None:
    """A former marker no longer declares, nests or duplicates anything."""
    path = make_psd(
        tmp_path / "screens" / "ok.psd",
        group(
            "Outer #screen",
            group("Inner #lib", group("Btn #screen")),
            group("Thing #screen #lib", pixel("Bg")),
        ),
    )
    assert check.check_file(path).issues == []


def test_an_artboard_is_an_ordinary_group(tmp_path: Path) -> None:
    tree = [check.Node("WndShop", "artboard", (check.Node("Bg", "pixel"),))]
    assert check.check_tree(tree, role=roles.Role(roles.SCREEN, "WndShop")) == []


def test_check_tree_needs_a_role() -> None:
    tree = [check.Node("WndShop", "group", (check.Node("Bg", "pixel"),))]
    issues = check.check_tree(tree, role=None)
    assert [issue.code for issue in issues] == ["LAYOUT_NO_PACKAGE"]
    assert issues[0].severity == "error"


# --- adapter, CLI and the spec code table ------------------------------------


def test_real_demo_psd_is_read_by_the_adapter() -> None:
    result = check.check_file(ROOT / "art" / "screens" / "ugui-demo.psd")
    assert result.issues == []
    assert result.ok


def test_unreadable_file_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "screens" / "broken.psd"
    path.parent.mkdir(parents=True)
    path.write_text("not a psd", encoding="utf-8")
    assert codes(check.check_file(path)) == {"PSD_UNREADABLE"}


def test_cli_json_directory_scan(tmp_path: Path, capsys) -> None:
    make_psd(tmp_path / "screens" / "a.psd", group("RootUI", pixel("Bg")))
    make_psd(tmp_path / "unsorted" / "b.psd", pixel("Bg"))
    exit_code = check.main([str(tmp_path), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 1
    assert payload["summary"] == {
        "files": 2,
        "passed": 1,
        "failed": 1,
        "errors": 1,
        "warnings": 0,
    }
    assert payload["schema"] == "psd2ui.structure-check/1"
    assert payload["strict"] is False
    assert payload["files"][0]["status"] == "pass"
    assert payload["files"][0]["ok"] is True
    assert payload["files"][1]["status"] == "fail"
    assert payload["files"][1]["ok"] is False
    assert payload["files"][1]["issues"][0]["severity"] == "error"
    assert [item["path"] for item in payload["files"]] == [
        str(tmp_path / "screens" / "a.psd"),
        str(tmp_path / "unsorted" / "b.psd"),
    ]


def test_cli_missing_directory_is_a_usage_error(tmp_path: Path, capsys) -> None:
    assert check.main([str(tmp_path / "nope")]) == 2
    assert "不存在" in capsys.readouterr().err


def test_cli_empty_directory_is_a_usage_error(tmp_path: Path, capsys) -> None:
    assert check.main([str(tmp_path)]) == 2
    assert "没有找到" in capsys.readouterr().err


def test_explicit_vendor_named_directory_is_scanned(tmp_path: Path, capsys) -> None:
    make_psd(tmp_path / "venv" / "screens" / "ok.psd", pixel("Bg"))
    assert check.main([str(tmp_path / "venv"), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["files"] == 1


def test_directory_scan_skips_vendor_dirs_and_honours_no_recursive(
    tmp_path: Path, capsys
) -> None:
    make_psd(tmp_path / "screens" / "ok.psd", pixel("Bg"))
    make_psd(tmp_path / "screens" / "sub" / "nested.psd", pixel("Bg"))
    make_psd(tmp_path / "unsorted" / "bad.psd", pixel("Bg"))
    make_psd(tmp_path / ".venv" / "screens" / "ignored.psd", pixel("Bg"))

    assert check.main([str(tmp_path), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["files"] == 3
    assert payload["summary"]["passed"] == 2
    assert payload["summary"]["failed"] == 1

    assert check.main([str(tmp_path / "screens"), "--no-recursive", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["files"] == 1
    assert payload["files"][0]["path"] == str(tmp_path / "screens" / "ok.psd")


def test_cli_deduplicates_repeated_paths(tmp_path: Path, capsys) -> None:
    path = make_psd(tmp_path / "screens" / "ok.psd", pixel("Bg"))
    assert check.main([str(path), str(path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["files"] == 1


def test_cli_strict_json_marks_warning_file_not_ok(tmp_path: Path, capsys) -> None:
    path = make_psd(tmp_path / "library" / "warn.psd", pixel("Bg"))
    assert check.main([str(path), "--json", "--strict"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["strict"] is True
    assert payload["files"][0]["status"] == "warn"
    assert payload["files"][0]["ok"] is False
    assert payload["summary"] == {
        "files": 1,
        "passed": 0,
        "failed": 1,
        "errors": 0,
        "warnings": 1,
    }


def test_cli_list_codes(capsys) -> None:
    assert check.main(["--list-codes"]) == 0
    output = capsys.readouterr().out
    for code in check.ERROR_CODES | check.WARNING_CODES:
        assert code in output


def test_spec_code_table_matches_the_script() -> None:
    text = (ROOT / "docs" / "psd-spec.md").read_text(encoding="utf-8")
    section = text.split("### 7.4", 1)[1].split("## 8", 1)[0]
    documented: dict[str, str] = {}
    for line in section.splitlines():
        match = re.match(r"\|\s*`([A-Z0-9_]+)`\s*\|\s*(错误|警告)\s*\|", line)
        if match:
            documented[match.group(1)] = "警告" if match.group(2) == "警告" else "错误"
    assert {code for code, level in documented.items() if level == "错误"} == check.ERROR_CODES
    assert {code for code, level in documented.items() if level == "警告"} == check.WARNING_CODES
