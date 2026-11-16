"""T-08: orchestration, the report and the CLI wiring (FRD REQ-8, AC-8)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from psd2ui import manifest
from psd2ui.cli import build_parser
from psd2ui.commands import fgui
from psd2ui.generate.fgui import schema

from tests.fgui.conftest import component_root_ids

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_cli_registers_the_fgui_subcommand_without_touching_the_framework() -> None:
    parser = build_parser()
    subparsers = parser._subparsers
    assert subparsers is not None
    action = next(
        item for item in subparsers._group_actions if hasattr(item, "choices")
    )
    assert "fgui" in (action.choices or ())


def test_out_and_project_are_required() -> None:
    parser = build_parser()
    try:
        parser.parse_args(["fgui", "--out", "x"])
    except SystemExit as error:
        assert error.code != 0
    else:
        raise AssertionError("--project must be required")


def test_report_declares_its_schema_and_targets(generated) -> None:
    report = generated["report"]
    assert report["schema"] == fgui.REPORT_SCHEMA
    assert report["project"] == "fguiproject/game.fairy"
    assert report["package"] == "ugui-demo"


def test_report_covers_every_artifact(generated, component_tree, slice_record) -> None:
    report = generated["report"]
    assert len(report["components"]) == len(component_root_ids(component_tree))
    assert len(report["resources"]) == len(slice_record["resources"])
    for entry in report["components"]:
        assert (generated["project"] / entry["file"]).is_file(), entry
    for entry in report["resources"]:
        assert (generated["project"] / entry["file"]).is_file(), entry


def test_report_lists_only_component_root_descriptions(generated, component_tree) -> None:
    """Leaves are inlined, so they own no description to report (AC-11)."""
    reported = {entry["node"] for entry in generated["report"]["components"]}
    assert reported == component_root_ids(component_tree)


def test_report_screen_block_names_the_main_component(generated, component_tree) -> None:
    root_id = component_tree["root"][0]
    screen = generated["report"]["screen"]
    assert screen["id"] == root_id
    assert screen["name"] == component_tree["nodes"][root_id]["name"]
    # The Screen component sits at the package root, not in components/.
    assert screen["component"] == f"assets/ugui-demo/{screen['name']}.xml"
    assert (generated["project"] / screen["component"]).is_file()


def test_report_screen_children_are_the_top_level_nodes(generated, component_tree) -> None:
    root_id = component_tree["root"][0]
    assert generated["report"]["screen"]["children"] == list(
        component_tree["nodes"][root_id]["children"]
    )


def test_schema_evidence_is_present_and_matches_the_schema_module(generated) -> None:
    from psd2ui.generate.fgui import schema

    evidence = generated["report"]["schema_evidence"]
    assert evidence, "schema_evidence must not be empty"
    assert evidence["source"]
    assert evidence["path"] == Path(schema.EDITOR_TYPE_DEFINITIONS.path).name
    assert isinstance(evidence["closure_verified"], bool)
    recorded = {item["id"] for item in evidence["sources"]}
    assert recorded == {item.id for item in schema.EVIDENCE}
    for item in evidence["sources"]:
        assert len(item["sha256"]) == 64


def test_closure_verified_mirrors_the_closure_record(generated) -> None:
    for path in (generated["out"] / "06-fgui" / "closure.json",
                 generated["project"] / "assets" / "ugui-demo" / "package.xml"):
        assert path.is_file()
    from psd2ui.generate.fgui import generator

    closure = json.loads(
        (generated["out"] / "06-fgui" / "closure.json").read_text(encoding="utf-8")
    )
    assert set(closure) >= {"verified", "editor_version", "sample_path", "notes"}
    assert closure["verified"] == generator.closure_verified(generated["out"])


def test_closure_sample_path_points_at_the_sample_package(generated) -> None:
    closure = json.loads(
        (generated["out"] / "06-fgui" / "closure.json").read_text(encoding="utf-8")
    )
    assert closure["sample_path"] == "fguiproject/assets/minimal"
    assert closure["editor_version"] == schema.EDITOR_VERSION
    assert closure["notes"]


def test_warnings_are_a_list_of_coded_entries(generated) -> None:
    warnings = generated["report"]["warnings"]
    assert isinstance(warnings, list)
    for entry in warnings:
        assert set(entry) == {"code", "detail"}
        assert entry["code"] and entry["detail"]


def test_font_fallbacks_from_the_parse_stage_are_reported(generated) -> None:
    """The sample substitutes fonts upstream; the report must not hide it."""
    codes = {entry["code"] for entry in generated["report"]["warnings"]}
    assert "font-fallback" in codes


def test_an_existing_closure_record_is_never_overwritten(generated, upstream) -> None:
    """A human's verified conclusion must survive a regeneration (AC-7)."""
    from psd2ui.commands.fgui import run_fgui

    closure = upstream / "06-fgui" / "closure.json"
    sentinel = json.dumps(
        {"schema": "psd2ui.fgui-closure/1", "verified": True, "observed": "human note"},
        indent=2,
        sort_keys=True,
    ) + "\n"
    closure.write_text(sentinel, encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(generated["project"].parent)
        assert run_fgui(upstream, "fguiproject", engine="legacy") == 0
    assert closure.read_text(encoding="utf-8") == sentinel


def test_stage_report_is_written_and_aggregated(generated) -> None:
    stage = json.loads(
        (generated["out"] / "06-fgui" / "stage.json").read_text(encoding="utf-8")
    )
    assert stage["stage"] == "06-fgui"
    assert stage["status"] == "ok"
    paths = {item["path"] for item in stage["artifacts"]}
    assert paths == {"06-fgui/report.json", "06-fgui/closure.json"}
    for item in stage["artifacts"]:
        assert item["sha256"] == manifest.sha256_file(generated["out"] / item["path"])


def test_input_is_carried_forward_from_the_parse_stage(generated) -> None:
    stage = json.loads(
        (generated["out"] / "06-fgui" / "stage.json").read_text(encoding="utf-8")
    )
    parse = json.loads(
        (generated["out"] / "01-parse" / "stage.json").read_text(encoding="utf-8")
    )
    assert stage["input"] == parse["input"]


# --- one project, many documents -------------------------------------------
#
# Design D-2 is "one project holding one package per source document".  The stage
# named the project description after whichever document ran, so building a
# second document into the same directory produced a second `.fairy` beside the
# first -- and only one of them can be the project a reader opens.


def _two_document_project(tmp_path):
    """Run the stage for two documents that share one project directory."""
    from psd2ui.commands.fgui import run_fgui

    projects = []
    for package, name in (("demo", "demo"), ("window", "WindowBag")):
        out = tmp_path / package / "out"
        for stage in ("01-parse", "02-classify", "03-assets"):
            (out / stage).parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(REPO_ROOT / "artifacts" / "ugui-demo" / stage, out / stage)
        # The stage reads the source document from the parse report, so the
        # package name follows the document it claims to have parsed.  Every
        # stage report has to agree about that input, or the manifest refuses to
        # aggregate them -- which is what keeps a half-replayed run from looking
        # like a build of one document.
        source = {"path": f"psd/{name}.psd", "sha256": "0" * 64}
        for stage in ("01-parse", "02-classify", "03-assets"):
            stage_report = out / stage / "stage.json"
            payload = json.loads(stage_report.read_text(encoding="utf-8"))
            payload["input"] = source
            stage_report.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.MonkeyPatch.context() as patch:
            patch.chdir(tmp_path)
            assert run_fgui(out, "shared", engine="legacy") == 0
        projects.append(out)
    return tmp_path / "shared", projects


def test_two_documents_share_one_project_description(tmp_path):
    project, _ = _two_document_project(tmp_path)

    descriptions = sorted(path.name for path in project.glob("*.fairy"))
    assert descriptions == ["game.fairy"], descriptions
    assert (project / "assets" / "demo" / "package.xml").is_file()
    assert (project / "assets" / "WindowBag" / "package.xml").is_file()


def test_the_second_document_does_not_replace_the_first_package(tmp_path):
    project, _ = _two_document_project(tmp_path)

    packages = sorted(path.name for path in (project / "assets").iterdir() if path.is_dir())
    assert packages == ["WindowBag", "demo"]
