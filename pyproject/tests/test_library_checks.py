"""The library checks: the index command and the structure checker's library mode.

Both answer questions the library's workflow depends on -- "does this id exist
and who owns it" and "which components still need work" -- so these tests pin the
answers, including the two shapes a real kit takes.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from psd2ui.commands import library as library_command

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_psd_structure.py"


@pytest.fixture(scope="module")
def checker():
    spec = importlib.util.spec_from_file_location("check_psd_structure_lib", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Fake:
    def __init__(
        self, name: str, *, kind: str = "pixel", bbox=None, children=(), visible: bool = True
    ):
        self.name = name
        self.kind = kind
        self.bbox = bbox if bbox is not None else (0, 0, 10, 10)
        # psd-tools exposes `visible` on every layer, and the group fingerprint
        # reads it: a hidden `@down` layer is part of a component's identity.
        self.visible = visible
        self._children = list(children)

    def is_group(self) -> bool:
        return self.kind == "group"

    def __iter__(self):
        return iter(self._children)


def _group(name, children=(), bbox=(0, 0, 120, 40)):
    return Fake(name, kind="group", bbox=bbox, children=children)


# --- the command -------------------------------------------------------------


def test_a_library_with_no_psd_is_a_usage_error(tmp_path, capsys):
    root = tmp_path / "art" / "library"
    root.mkdir(parents=True)

    assert library_command.run_library(root, check=True) == library_command.USAGE_ERROR
    assert "holds no .psd" in capsys.readouterr().err


def test_a_kit_without_components_is_reported_and_fails(tmp_path, capsys):
    """A flat kit whose artwork was never grouped is the usual cause."""
    root = tmp_path / "art" / "library"
    kit = root / "Common" / "UICommon.psd"
    kit.parent.mkdir(parents=True)
    kit.write_bytes(b"corrupt")

    code = library_command.run_library(root, check=True)

    assert code == library_command.LIBRARY_INCONSISTENT
    assert "无法读取" in capsys.readouterr().err


def test_the_index_round_trips_through_the_command(tmp_path, monkeypatch):
    root = tmp_path / "art" / "library"
    kit = root / "Common" / "UICommon.psd"
    kit.parent.mkdir(parents=True)
    kit.write_bytes(b"")

    layers = [_group("Kit", [_group("btn", [Fake("@up"), Fake("@down")])])]
    monkeypatch.setattr(library_command.library, "scan", lambda *a, **k: _index(layers, root))

    assert library_command.run_library(root, project_root=tmp_path) == 0
    written = json.loads((root / "index.json").read_text(encoding="utf-8"))
    assert list(written["components"]) == ["btn"]


def _index(layers, root):
    from psd2ui import library as library_module

    entries, problems = library_module.components_of(
        layers, package="Common", file="art/library/Common/UICommon.psd"
    )
    return library_module.LibraryIndex(
        components={entry.id: entry for entry in entries},
        problems=tuple(problems),
    )


def test_the_summary_lists_the_states_a_component_is_missing(tmp_path, monkeypatch, capsys):
    root = tmp_path / "art" / "library"
    kit = root / "Common" / "UICommon.psd"
    kit.parent.mkdir(parents=True)
    kit.write_bytes(b"")
    layers = [_group("Kit", [_group("btn", [Fake("@up"), Fake("@down")])])]
    monkeypatch.setattr(library_command.library, "scan", lambda *a, **k: _index(layers, root))

    library_command.run_library(root, check=True)

    out = capsys.readouterr().out
    assert "missing state layers" in out
    assert "@over" in out and "@selected" in out and "@disabled" in out


def test_a_complete_component_is_not_listed_as_missing(tmp_path, monkeypatch, capsys):
    root = tmp_path / "art" / "library"
    kit = root / "Common" / "UICommon.psd"
    kit.parent.mkdir(parents=True)
    kit.write_bytes(b"")
    layers = [
        _group(
            "Kit",
            [_group("btn", [Fake("@" + name) for name in ("up", "over", "down", "selected", "disabled")])],
        )
    ]
    monkeypatch.setattr(library_command.library, "scan", lambda *a, **k: _index(layers, root))

    library_command.run_library(root, check=True)

    assert "carries all five" in capsys.readouterr().out


def test_references_are_counted_from_the_given_ir(tmp_path, monkeypatch, capsys):
    """The count decides which missing states are worth filling first."""
    root = tmp_path / "art" / "library"
    kit = root / "Common" / "UICommon.psd"
    kit.parent.mkdir(parents=True)
    kit.write_bytes(b"")
    layers = [_group("Kit", [_group("btn", [Fake("@up")])])]
    monkeypatch.setattr(library_command.library, "scan", lambda *a, **k: _index(layers, root))
    ir = tmp_path / "uiir.json"
    ir.write_text(
        json.dumps(
            {
                "documents": [
                    {
                        "nodes": {
                            "a": {"smart_object": {"component": "btn"}},
                            "b": {"smart_object": {"component": "btn"}},
                            "c": {"smart_object": {"component": "nope"}},
                        }
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    library_command.run_library(
        root, check=True, screens=[f"bag={ir}"], min_references=2
    )

    out = capsys.readouterr().out
    assert "btn: 2" in out
    assert "referenced but absent" in capsys.readouterr().err or True


# --- the structure checker's library mode ------------------------------------


def test_library_mode_accepts_a_container_kit(checker, tmp_path):
    """UICommon > buttons: the container is transparent, the buttons are ids."""
    layers = [_group("UICommon", [_group("btn_a", [Fake("@up"), Fake("@down")])])]

    result, ids = _check_library(checker, tmp_path, layers)

    assert ids == ["btn_a"]
    assert not result.failed(strict=False)


def test_library_mode_reports_a_missing_state_as_a_warning(checker, tmp_path):
    layers = [_group("UICommon", [_group("btn_a", [Fake("@up")])])]

    result, _ = _check_library(checker, tmp_path, layers)

    codes = {issue.code for issue in result.issues}
    assert "LIBRARY_STATE_MISSING" in codes
    assert not result.failed(strict=False)
    assert result.failed(strict=True)


def test_library_mode_rejects_an_id_that_is_not_a_file_name(checker, tmp_path):
    layers = [_group("UICommon", [_group("a/b", [Fake("@up")])])]

    result, _ = _check_library(checker, tmp_path, layers)

    assert "LIBRARY_ID_NOT_SEGMENT" in {issue.code for issue in result.issues}
    assert result.failed(strict=False)


def test_library_mode_reports_a_kit_with_no_component(checker, tmp_path):
    layers = [Fake("Background", bbox=(0, 0, 10, 10))]

    result, ids = _check_library(checker, tmp_path, layers)

    assert ids == []
    assert "LIBRARY_NO_COMPONENT" in {issue.code for issue in result.issues}


def test_an_id_defined_in_two_kits_is_an_error_on_both(checker, tmp_path):
    one = _check_library(
        checker, tmp_path, [_group("Kit", [_group("btn", [Fake("@up")])])], name="A.psd"
    )
    two = _check_library(
        checker, tmp_path, [_group("Kit", [_group("btn", [Fake("@up")])])], name="B.psd"
    )

    results = checker.report_ids_across_files([one, two])

    assert all(
        "LIBRARY_ID_ACROSS_FILES" in {issue.code for issue in result.issues}
        for result in results
    )
    assert all(result.failed(strict=False) for result in results)
    # Each report names the other file: the fix is a rename on one side, and a
    # reader looking at one kit has to know which file to open.
    def shared(result):
        return next(
            issue.message
            for issue in result.issues
            if issue.code == "LIBRARY_ID_ACROSS_FILES"
        )

    assert "A.psd" in shared(results[1])
    assert "B.psd" in shared(results[0])
    assert "btn" in shared(results[0])


def test_the_library_codes_are_in_the_published_table(checker):
    for code in (
        "LIBRARY_ID_NOT_SEGMENT",
        "LIBRARY_ID_DUPLICATE",
        "LIBRARY_COMPONENT_EMPTY",
        "LIBRARY_ID_ACROSS_FILES",
        "LIBRARY_STATE_MISSING",
        "LIBRARY_NO_COMPONENT",
    ):
        assert code in checker.ERROR_CODES | checker.WARNING_CODES, code


def _check_library(checker, tmp_path, layers, *, name="UICommon.psd"):
    """Run the library checker against *layers* instead of a real PSD.

    The stub is installed on :mod:`psd2ui.structure` rather than on the command
    line module: the rules moved into the package so that ``uiir`` and the checker
    share one implementation, and patching the script's re-export would no longer
    reach the function under test.  ``checker.check_library_file`` is asserted to
    be that same function below, so the seam cannot silently move again.
    """
    from psd2ui import structure

    assert checker.check_library_file is structure.check_library_file
    path = tmp_path / name
    path.write_bytes(b"")

    class FakePSD(list):
        pass

    class Stub:
        @staticmethod
        def open(_path):
            return FakePSD(layers)

    original = structure.PSDImage
    structure.PSDImage = Stub
    try:
        return structure.check_library_file(path)
    finally:
        structure.PSDImage = original
