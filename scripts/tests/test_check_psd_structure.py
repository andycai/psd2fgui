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
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer
from pytest import mark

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


def valid_tree() -> dict:
    """A document with one interface package and one library package."""
    return group(
        "RootUI",
        group(
            "Modules",
            group("Shop", group("WndShop #screen", pixel("Bg"))),
        ),
        group("Common #lib", group("BtnPrimary")),
    )


def codes(result) -> set[str]:
    return {issue.code for issue in result.issues}


# --- package markers anywhere in the tree ------------------------------------


def test_valid_tree_has_no_findings(tmp_path: Path) -> None:
    result = check.check_file(make_psd(tmp_path / "ok.psd", valid_tree()))
    assert result.issues == []
    assert result.ok


def test_a_flat_document_is_a_package_too(tmp_path: Path) -> None:
    path = make_psd(
        tmp_path / "flat.psd",
        group("WndShop #screen", pixel("Bg")),
        group("Kit #lib", group("Btn")),
    )
    assert check.check_file(path).issues == []


def test_markers_may_sit_under_any_working_hierarchy(tmp_path: Path) -> None:
    path = make_psd(
        tmp_path / "deep.psd",
        group(
            "RootUI",
            group("Modules", group("Shop", group("WndShop #screen", pixel("Bg")))),
        ),
    )
    assert check.check_file(path).issues == []


@mark.parametrize("marker", ["#screen", "#lib"])
def test_a_marker_on_a_non_group_is_an_error(tmp_path: Path, marker: str) -> None:
    path = make_psd(tmp_path / "loose.psd", pixel(f"Loose {marker}"))
    result = check.check_file(path)
    assert codes(result) == {"LAYOUT_PACKAGE_MARKER_NOT_GROUP"}
    assert not result.ok


def test_an_empty_package_name_is_an_error(tmp_path: Path) -> None:
    path = make_psd(tmp_path / "empty-name.psd", group("#screen", pixel("Bg")))
    result = check.check_file(path)
    assert codes(result) == {"LAYOUT_PACKAGE_NAME_EMPTY"}
    assert not result.ok


def test_duplicate_package_names_are_reported(tmp_path: Path) -> None:
    path = make_psd(
        tmp_path / "dup.psd",
        group("WndShop #screen", pixel("Bg")),
        group("Common #lib", group("Btn")),
        group("WndShop #lib", group("Other")),
    )
    result = check.check_file(path)
    assert codes(result) == {"LAYOUT_PACKAGE_DUPLICATE"}
    assert not result.ok


def test_an_empty_package_is_a_warning(tmp_path: Path) -> None:
    path = make_psd(tmp_path / "empty.psd", group("WndShop #screen"))
    result = check.check_file(path)
    assert codes(result) == {"LAYOUT_PACKAGE_EMPTY"}
    assert result.ok


def test_screen_and_lib_on_one_group_is_an_error(tmp_path: Path) -> None:
    path = make_psd(tmp_path / "both.psd", group("Thing #screen #lib", pixel("Bg")))
    result = check.check_file(path)
    assert codes(result) == {"LAYOUT_PACKAGE_MARKER_CONFLICT"}
    assert not result.ok


def test_a_nested_package_marker_is_a_warning(tmp_path: Path) -> None:
    path = make_psd(
        tmp_path / "nested.psd",
        group("Outer #screen", group("Inner #lib", group("Btn"))),
    )
    result = check.check_file(path)
    assert codes(result) == {"LAYOUT_PACKAGE_NESTED"}
    assert result.ok


def test_a_marker_two_levels_inside_a_package_is_reported_too(tmp_path: Path) -> None:
    path = make_psd(
        tmp_path / "deep.psd",
        group("A #screen", group("B #lib", group("C #lib", group("Btn")))),
    )
    result = check.check_file(path)
    assert [issue.code for issue in result.issues] == [
        "LAYOUT_PACKAGE_NESTED",
        "LAYOUT_PACKAGE_NESTED",
    ]
    assert result.ok


def test_an_unmarked_document_is_a_warning(tmp_path: Path) -> None:
    path = make_psd(tmp_path / "plain.psd", group("GameUI", group("Shop", pixel("Bg"))))
    result = check.check_file(path)
    assert codes(result) == {"LAYOUT_NO_PACKAGE"}
    assert result.ok


def test_an_artboard_may_carry_the_screen_marker() -> None:
    tree = [
        check.Node(
            "WndShop #screen", "artboard", (check.Node("Bg", "pixel"),)
        )
    ]
    assert check.check_tree(tree) == []


# --- adapter, CLI and the spec code table ------------------------------------


def test_real_demo_psd_is_read_by_the_adapter() -> None:
    result = check.check_file(ROOT / "art" / "screens" / "ugui-demo.psd")
    assert codes(result) == {"LAYOUT_NO_PACKAGE"}
    assert result.ok


def test_unreadable_file_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "broken.psd"
    path.write_text("not a psd", encoding="utf-8")
    assert codes(check.check_file(path)) == {"PSD_UNREADABLE"}


def test_cli_json_directory_scan(tmp_path: Path, capsys) -> None:
    make_psd(tmp_path / "a.psd", valid_tree())
    make_psd(tmp_path / "b.psd", pixel("Loose #screen"))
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
        str(tmp_path / "a.psd"),
        str(tmp_path / "b.psd"),
    ]


def test_cli_missing_directory_is_a_usage_error(tmp_path: Path, capsys) -> None:
    assert check.main([str(tmp_path / "nope")]) == 2
    assert "不存在" in capsys.readouterr().err


def test_cli_empty_directory_is_a_usage_error(tmp_path: Path, capsys) -> None:
    assert check.main([str(tmp_path)]) == 2
    assert "没有找到" in capsys.readouterr().err


def test_explicit_vendor_named_directory_is_scanned(tmp_path: Path, capsys) -> None:
    make_psd(tmp_path / "venv" / "ok.psd", valid_tree())
    assert check.main([str(tmp_path / "venv"), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["files"] == 1


def test_psb_files_are_checked(tmp_path: Path) -> None:
    result = check.check_file(make_psd(tmp_path / "ok.psb", valid_tree()))
    assert result.issues == []


def test_directory_scan_skips_vendor_dirs_and_honours_no_recursive(
    tmp_path: Path, capsys
) -> None:
    make_psd(tmp_path / "ok.psd", valid_tree())
    make_psd(tmp_path / "sub" / "bad.psd", pixel("Loose #screen"))
    make_psd(tmp_path / ".venv" / "ignored.psd", pixel("Loose #screen"))

    assert check.main([str(tmp_path), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["files"] == 2
    assert payload["summary"]["passed"] == 1
    assert payload["summary"]["failed"] == 1

    assert check.main([str(tmp_path), "--no-recursive", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["files"] == 1
    assert payload["files"][0]["path"] == str(tmp_path / "ok.psd")


def test_cli_deduplicates_repeated_paths(tmp_path: Path, capsys) -> None:
    path = make_psd(tmp_path / "ok.psd", valid_tree())
    assert check.main([str(path), str(path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["files"] == 1


def test_cli_strict_json_marks_warning_file_not_ok(tmp_path: Path, capsys) -> None:
    path = make_psd(
        tmp_path / "warn.psd",
        group("GameUI", group("Modules", group("Shop", group("Wnd")))),
    )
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
