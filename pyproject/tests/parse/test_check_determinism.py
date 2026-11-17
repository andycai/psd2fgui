"""Stage discovery, comparison scoping and argument derivation of the check.

These cover the cross-stage semantics: which nodes get re-run, which files get
compared and which extra arguments a node needs must all follow from what is
present in the output directory and in the reports, not from a hardcoded list of
the stages that existed when the script was written.

The pipeline has two nodes and only one of them writes a numbered directory, so
the directories below are deliberately generic: what is under test is the
derivation, not today's node names.
"""

from __future__ import annotations

import importlib.util
import json

import pytest

from tests.parse.conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "pyproject" / "scripts" / "check_determinism.py"
DOCUMENT = "art/screens/ugui-demo.psd"


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("check_determinism_scoping", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stage(root, name, *files):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    for file_name in files or ("payload.json",):
        (directory / file_name).write_text("{}", encoding="utf-8")
    return directory


def _report_stage(root, name, report):
    """A stage directory carrying its own report, as the pipeline writes it."""
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "report.json").write_text(json.dumps(report), encoding="utf-8")
    return directory


def _semantic(check):
    """The semantic node as discovery describes it (it writes into the root)."""
    return check.Stage(check.IR_STAGE, None)


def _as_stage(check, directory):
    return check.Stage(directory.name, directory)


def _output(root, stages=("01-parse", "02-classify", "03-assets")):
    for name in stages:
        _stage(root, name)
    (root / "manifest.json").write_text('{"stages": {}}', encoding="utf-8")
    (root / "run.json").write_text('{"run_id": "x"}', encoding="utf-8")
    return root


def _full_output(root, *, semantic=True):
    """An output with numbered stages, the semantic record and the generated stage."""
    _output(root)
    _report_stage(root, "06-fgui", {"project": "fguiproject/game.fairy"})
    if semantic:
        (root / "uiir.json").write_text("{}", encoding="utf-8")
    return root


def _arguments_for(check, stage, scratch):
    argv = check.rerun_plan([stage], DOCUMENT, scratch.parent, scratch)[0]
    return argv[argv.index("--out") + 2 :]


@pytest.mark.parametrize(
    ("directory", "subcommand"),
    [
        ("01-parse", "parse"),
        ("02-classify", "classify"),
        ("03-assets", "assets"),
        ("06-fgui", "fgui"),
        ("07-foo-bar", "foo-bar"),
    ],
)
def test_stage_directory_maps_to_its_subcommand(check, directory, subcommand):
    assert check.stage_command(directory) == subcommand


def test_the_semantic_node_is_named_for_its_command(check):
    # The node is called ``ir`` and the command that runs it is ``uiir``; the
    # ordinal-stripping rule cannot produce that, so the table says it.
    assert check.stage_command(check.IR_STAGE) == "uiir"


def test_stage_directories_are_ordinal_prefixed_only(check, tmp_path):
    _output(tmp_path)
    (tmp_path / "fguiproject").mkdir()
    (tmp_path / "not-a-stage").mkdir()

    names = [path.name for path in check.stage_directories(tmp_path)]

    assert names == ["01-parse", "02-classify", "03-assets"]


def test_the_semantic_node_is_replayed_first_when_its_record_is_present(check, tmp_path):
    _full_output(tmp_path)

    stages = check.stages_to_rerun(tmp_path, quick=False)

    assert [stage.name for stage in stages] == [
        check.IR_STAGE,
        "01-parse",
        "02-classify",
        "03-assets",
        "06-fgui",
    ]


def test_an_output_without_the_semantic_record_does_not_replay_it(check, tmp_path):
    _full_output(tmp_path, semantic=False)

    stages = check.stages_to_rerun(tmp_path, quick=False)

    assert [stage.name for stage in stages] == [
        "01-parse",
        "02-classify",
        "03-assets",
        "06-fgui",
    ]


def test_quick_mode_reruns_only_the_first_stage(check, tmp_path):
    _full_output(tmp_path)

    stages = check.stages_to_rerun(tmp_path, quick=True)

    assert [stage.name for stage in stages] == [check.IR_STAGE]


def test_default_comparison_covers_every_stage_and_the_manifest(check, tmp_path):
    _output(tmp_path)

    compared = check.comparable_files(tmp_path, quick=False)

    assert "manifest.json" in compared
    assert "01-parse/payload.json" in compared
    assert "02-classify/payload.json" in compared
    assert "03-assets/payload.json" in compared


def test_the_semantic_nodes_own_files_are_compared(check, tmp_path):
    _full_output(tmp_path)
    (tmp_path / check.ASSET_DIRECTORY).mkdir()
    (tmp_path / check.ASSET_DIRECTORY / "r1234567.png").write_bytes(b"x")
    (tmp_path / "spec.json").write_text("{}", encoding="utf-8")

    compared = check.comparable_files(tmp_path, quick=True)

    assert "uiir.json" in compared
    assert "spec.json" in compared
    assert f"{check.ASSET_DIRECTORY}/r1234567.png" in compared
    # Files other nodes own are not the semantic node's business, even though
    # they sit in the same directory.
    assert "manifest.json" not in compared
    assert "06-fgui/report.json" not in compared


def test_quick_comparison_omits_the_manifest_and_later_stages(check, tmp_path):
    _output(tmp_path)

    compared = check.comparable_files(tmp_path, quick=True)

    # manifest.json aggregates every stage, so it cannot be compared against a
    # re-run of the first node alone.
    assert "manifest.json" not in compared
    assert "01-parse/payload.json" in compared
    assert "02-classify/payload.json" not in compared
    assert "03-assets/payload.json" not in compared


def test_run_telemetry_is_never_compared(check, tmp_path):
    _output(tmp_path)

    for quick in (True, False):
        assert not any(
            name.endswith("run.json")
            for name in check.comparable_files(tmp_path, quick=quick)
        )


def test_the_closure_a_person_wrote_is_never_compared(check, tmp_path):
    # `06-fgui/closure.json` records a human opening the product. A replay
    # cannot produce it, and comparing it would report a difference the replay
    # did not cause.
    _report_stage(tmp_path, "06-fgui", {"project": "fguiproject/game.fairy"})
    (tmp_path / "06-fgui" / check.CLOSURE_NAME).write_text("{}", encoding="utf-8")

    for quick in (True, False):
        compared = check.comparable_files(tmp_path, quick=quick)
        assert not any(name.endswith(check.CLOSURE_NAME) for name in compared)


def test_quick_comparison_reports_agreement_across_differing_other_stages(check, tmp_path):
    reference = _output(tmp_path / "reference")
    candidate = _output(tmp_path / "candidate", stages=("01-parse",))
    # The reference has two stages the candidate never ran, and its manifest
    # describes all of them; neither may count against a --quick comparison.
    (reference / "02-classify" / "payload.json").write_text('{"different": 1}', encoding="utf-8")
    (reference / "manifest.json").write_text('{"stages": {"01-parse": "ok"}}', encoding="utf-8")

    assert check.compare(reference, candidate, quick=True) == []
    assert check.compare(reference, candidate, quick=False) != []


def test_only_the_ingesting_node_receives_the_document(check, tmp_path):
    _full_output(tmp_path)
    stages = check.stages_to_rerun(tmp_path, quick=False)

    plan = check.rerun_plan(stages, DOCUMENT, tmp_path / "candidate", tmp_path / "scratch")

    assert [argv[5] for argv in plan] == ["uiir", "parse", "classify", "assets", "fgui"]
    assert DOCUMENT in plan[0]
    assert all(DOCUMENT not in argv for argv in plan[1:])
    for argv in plan:
        assert argv[argv.index("--out") + 1] == str(tmp_path / "candidate")


def test_quick_plan_still_passes_the_document(check, tmp_path):
    # The first node is the one that opens the PSD, so a one-node replay still
    # has everything it needs.
    _full_output(tmp_path)

    plan = check.rerun_plan(
        check.stages_to_rerun(tmp_path, quick=True),
        DOCUMENT,
        tmp_path / "candidate",
        tmp_path / "scratch",
    )

    assert plan[0][5] == "uiir"
    assert DOCUMENT in plan[0]


def test_the_semantic_node_is_replayed_with_the_assets_it_wrote(check, tmp_path):
    # `--assets` is not recorded in any report; whether the node was asked to
    # write pictures is a directory that is either there or not.
    _full_output(tmp_path)
    (tmp_path / check.ASSET_DIRECTORY).mkdir()

    plan = check.rerun_plan(
        check.stages_to_rerun(tmp_path, quick=True),
        DOCUMENT,
        tmp_path / "candidate",
        tmp_path / "scratch",
    )

    assert "--assets" in plan[0]


def test_an_output_without_pictures_does_not_ask_for_them(check, tmp_path):
    _full_output(tmp_path)

    plan = check.rerun_plan(
        check.stages_to_rerun(tmp_path, quick=True),
        DOCUMENT,
        tmp_path / "candidate",
        tmp_path / "scratch",
    )

    assert "--assets" not in plan[0]


def test_a_stage_that_cannot_be_re_run_is_reported_not_compared(check, tmp_path):
    # A stage whose subcommand does not exist must stop the check: comparing
    # what did run would report agreement for a tree that cannot be verified.
    submitted = _stage(tmp_path, "09-no-such-stage")

    failed = check.rerun(
        [_as_stage(check, submitted)],
        DOCUMENT,
        tmp_path / "candidate",
        tmp_path / "scratch",
    )

    assert failed is not None
    assert failed.startswith("09-no-such-stage (exit ")


def test_manifest_is_the_only_aggregate_and_is_compared_in_default_mode(check, tmp_path):
    _output(tmp_path)
    payload = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))

    assert payload["stages"] == {}
    assert "manifest.json" in check.comparable_files(tmp_path, quick=False)


# --- extra arguments the target stage requires -------------------------------


def test_a_stage_that_needs_only_out_needs_no_report(check, tmp_path):
    _full_output(tmp_path)

    assert _arguments_for(check, _semantic(check), tmp_path / "scratch") == []


def test_fgui_takes_the_project_directory_holding_its_description_file(check, tmp_path):
    stage = _report_stage(tmp_path, "06-fgui", {"project": "fguiproject/game.fairy"})

    # The report names the project *description file*; the generator is pointed
    # at the directory that holds it.
    assert _arguments_for(check, _as_stage(check, stage), tmp_path / "scratch") == [
        "--project",
        "fguiproject",
    ]


def test_extra_arguments_reach_the_replay_command_line(check, tmp_path):
    _full_output(tmp_path)

    plan = check.rerun_plan(
        check.stages_to_rerun(tmp_path, quick=False),
        DOCUMENT,
        tmp_path / "candidate",
        tmp_path / "scratch",
    )

    by_subcommand = {argv[5]: argv for argv in plan}
    assert by_command_project(by_subcommand["fgui"]) == "fguiproject"


def by_command_project(argv):
    # The replay command line also carries uv's own --project flag (before the
    # subcommand at index 5), so search from the subcommand onward.
    return argv[argv.index("--project", 5) + 1]


def test_a_missing_report_stops_the_check(check, tmp_path):
    stage_name = "06-fgui"
    stage = _as_stage(check, _stage(tmp_path, stage_name))

    with pytest.raises(check.StageArgumentError) as excinfo:
        check.stage_arguments(stage, tmp_path / "scratch")

    assert excinfo.value.stage == stage_name
    assert "report.json is missing" in excinfo.value.reason


def test_a_missing_project_field_stops_the_check(check, tmp_path):
    stage_name = "06-fgui"
    stage = _as_stage(check, _report_stage(tmp_path, stage_name, {"schema": "psd2ui.report/1"}))

    with pytest.raises(check.StageArgumentError) as excinfo:
        check.stage_arguments(stage, tmp_path / "scratch")

    assert excinfo.value.stage == stage_name
    assert "'project'" in excinfo.value.reason


@pytest.mark.parametrize("project", ["", None, 42])
def test_an_unusable_project_value_stops_the_check(check, tmp_path, project):
    stage = _as_stage(check, _report_stage(tmp_path, "06-fgui", {"project": project}))

    with pytest.raises(check.StageArgumentError):
        check.stage_arguments(stage, tmp_path / "scratch")


@pytest.mark.parametrize("project", ["/tmp/outside", "../../outside"])
def test_an_unsafe_project_path_stops_the_check(check, tmp_path, project):
    stage = _as_stage(check, _report_stage(tmp_path, "06-fgui", {"project": project}))

    with pytest.raises(check.StageArgumentError, match="not relative"):
        check.stage_arguments(stage, tmp_path / "scratch")


def test_a_corrupt_report_stops_the_check(check, tmp_path):
    stage = _stage(tmp_path, "06-fgui")
    (stage / "report.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(check.StageArgumentError) as excinfo:
        check.stage_arguments(_as_stage(check, stage), tmp_path / "scratch")

    assert "cannot be read" in excinfo.value.reason
