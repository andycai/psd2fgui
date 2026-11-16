"""T-09: repeated generation is byte-identical (FRD REQ-9, AC-9)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from psd2ui.commands.fgui import run_fgui

STAGE = "06-fgui"


def _fingerprints(root: Path) -> dict[str, str]:
    from psd2ui.manifest import sha256_file

    return {
        str(path.relative_to(root)): sha256_file(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, dict]:
    base = tmp_path_factory.mktemp("determinism")
    out = base / "out"
    out.mkdir()
    for stage in ("01-parse", "02-classify", "03-assets"):
        (out / stage).symlink_to(
            Path(__file__).resolve().parents[3] / "artifacts" / "ugui-demo" / stage,
            target_is_directory=True,
        )
    project = "fguiproject"
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(base)
        assert run_fgui(out, project, engine="legacy") == 0
        first_project = _fingerprints(base / project)
        first_stage = _fingerprints(out / STAGE)
        assert run_fgui(out, project, engine="legacy") == 0
    return base, {"project": first_project, "stage": first_stage}, {
        "project": _fingerprints(base / project),
        "stage": _fingerprints(out / STAGE),
    }


def test_project_output_is_byte_identical(two_runs) -> None:
    _, first, second = two_runs
    assert first["project"] == second["project"]
    assert first["project"], "the project must contain files"


def test_stage_output_is_byte_identical(two_runs) -> None:
    _, first, second = two_runs
    assert first["stage"] == second["stage"]
    assert set(first["stage"]) == {"report.json", "closure.json", "stage.json"}


def test_report_contains_no_volatile_fields(two_runs) -> None:
    base, _, _ = two_runs
    text = (base / "out" / STAGE / "report.json").read_text(encoding="utf-8")
    report = json.loads(text)
    assert "timestamp" not in report
    assert "generated_at" not in report


def test_report_evidence_paths_are_portable(two_runs) -> None:
    base, _, _ = two_runs
    report = json.loads(
        (base / "out" / STAGE / "report.json").read_text(encoding="utf-8")
    )
    paths = [report["schema_evidence"]["path"]]
    paths.extend(item["path"] for item in report["schema_evidence"]["sources"])
    assert all(not Path(path).is_absolute() for path in paths)
    assert len(paths) == len(set(paths))
