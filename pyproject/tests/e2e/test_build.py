"""The unified entry point and the clean-up command (T-07, T-08; contract 1).

Two things are at stake here.  A failure anywhere in the chain has to stop the run
and say which stage failed, because a silent partial build looks exactly like a
successful one.  And clean-up takes only paths the caller spells out: a wildcard
or a default would turn a convenience command into data loss.
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path

import pytest

from psd2ui import cli, pipeline
from psd2ui.verify import report
from tests.e2e.conftest import REPO_ROOT

#: The one command a user needs for a complete build.  README.md carries this
#: exact string; the documentation test below fails if the two ever drift.
BUILD_COMMAND = "uv run --project pyproject psd2ui build --src art/screens/ugui-demo.psd"

DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"


def _parse(argv):
    return cli.build_parser().parse_args(argv)


def _run(argv, capsys):
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# --- registration -----------------------------------------------------------


def test_the_build_and_clean_subcommands_are_registered():
    parser = cli.build_parser()
    subcommands = parser._subparsers._group_actions[0].choices

    assert "build" in subcommands
    assert "clean" in subcommands


def test_the_documented_build_command_is_what_the_parser_accepts():
    args = _parse(shlex.split(BUILD_COMMAND)[5:])

    assert args.command == "build"
    assert args.src == "art/screens/ugui-demo.psd"
    # No target names every target; no --out follows the convention.
    assert args.targets == []
    assert args.out is None
    assert args.mode == "auto"
    assert args.variant is None


def test_build_accepts_a_mode_and_a_variant():
    args = _parse(
        ["build", "--src", "art/screens/ugui-demo.psd", "--out", "o", "--mode", "suffix",
         "--variant", "hide-layers"]
    )

    assert args.mode == "suffix"
    assert args.variant == "hide-layers"


def test_an_unknown_mode_is_rejected():
    with pytest.raises(SystemExit):
        _parse(["build", "--src", "art/screens/ugui-demo.psd", "--mode", "guessed"])


# --- failure propagation (T-08) --------------------------------------------


def test_a_missing_document_stops_the_run_and_names_the_parse_stage(tmp_path, capsys):
    out = tmp_path / "artifacts"

    code, _, err = _run(
        ["build", "--src", str(tmp_path / "no-such.psd"), "--out", str(out)], capsys
    )

    assert code != 0
    assert "01-parse" in err
    assert not (out / "06-fgui").exists()


def test_an_unwritable_output_directory_names_the_stage_that_failed(tmp_path, capsys):
    blocked = tmp_path / "read-only"
    blocked.mkdir()
    blocked.chmod(0o500)
    try:
        code, _, err = _run(
            ["build", "--src", str(DEMO_PSD), "--out", str(blocked / "artifacts")], capsys
        )
    finally:
        blocked.chmod(0o700)

    assert code != 0
    assert "01-parse" in err


def test_a_stage_that_raises_is_reported_with_its_name():
    def explode(request):
        raise OSError("the disk went away")

    nodes = (pipeline.Node("assets", "03-assets", (), explode),)

    with pytest.raises(pipeline.NodeFailure) as excinfo:
        pipeline.run_build(DEMO_PSD, "/tmp/out", nodes=nodes)

    assert excinfo.value.stage == "03-assets"
    assert excinfo.value.node == "assets"
    assert "the disk went away" in str(excinfo.value)


def test_a_successful_build_exits_zero_and_writes_its_report(tmp_path, capsys, monkeypatch):
    out = tmp_path / "artifacts"

    def fake_run(request):
        (request.out / "fguiproject").mkdir(parents=True, exist_ok=True)
        return {"parse": "ok"}

    monkeypatch.setattr(pipeline, "run", fake_run)
    monkeypatch.setattr(
        report, "evaluate", lambda **kwargs: {"parse-fidelity": "passed"}
    )

    code, stdout, err = _run(["build", "--src", str(DEMO_PSD), "--out", str(out)], capsys)

    assert code == 0, err
    assert (out / "acceptance.json").is_file()


def test_a_failed_acceptance_item_makes_the_build_fail(tmp_path, capsys, monkeypatch):
    out = tmp_path / "artifacts"

    def fake_run(request):
        (request.out / "fguiproject").mkdir(parents=True, exist_ok=True)
        return {"parse": "ok"}

    monkeypatch.setattr(pipeline, "run", fake_run)
    monkeypatch.setattr(
        report,
        "evaluate",
        lambda **kwargs: {"parse-fidelity": "passed", "asset-dedup": "failed"},
    )

    code, _, err = _run(["build", "--src", str(DEMO_PSD), "--out", str(out)], capsys)

    assert code != 0
    assert "asset-dedup" in err
    # The report is still written: a failed check is recorded, not hidden.
    payload = json.loads((out / "acceptance.json").read_text(encoding="utf-8"))
    assert {item["id"]: item["status"] for item in payload["items"]}["asset-dedup"] == "failed"


def test_a_failed_assembly_item_makes_the_build_fail(tmp_path, capsys, monkeypatch):
    """The assembly item's failure is a build failure, and the detail survives."""
    out = tmp_path / "artifacts"

    monkeypatch.setattr(pipeline, "run", _six_green_nodes())
    monkeypatch.setattr(
        report,
        "evaluate",
        lambda **kwargs: {
            "parse-fidelity": "passed",
            "screen-assembly": {
                "status": "failed",
                "backends": [
                    {
                        "backend": "fgui",
                        "status": "failed",
                        "entry": "fguiproject/assets/ugui-demo/Screen.xml",
                        "detail": "the component's display list does not assemble every child",
                    },
                ],
            },
        },
    )

    code, _, err = _run(["build", "--src", str(DEMO_PSD), "--out", str(out)], capsys)

    assert code != 0
    assert "screen-assembly" in err
    payload = json.loads((out / "acceptance.json").read_text(encoding="utf-8"))
    statuses = {item["id"]: item["status"] for item in payload["items"]}
    assert statuses["screen-assembly"] == "failed"
    # The failing backend is still named in the written report.
    item = next(entry for entry in payload["items"] if entry["id"] == "screen-assembly")
    assert item["backends"][0]["detail"]


# --- D-6: the canonical items apply to canonical products only ---------------

#: The ids the canonical report covers, in contract order.
CANONICAL_IDS = (
    "parse-fidelity",
    "dual-mode-consistency",
    "asset-dedup",
    "screen-assembly",
    "fgui-open",
)


def _six_green_nodes(products=True):
    """A run whose every node succeeds, with the product present."""

    def fake_run(request):
        out = request.out
        if products:
            (out / "fguiproject").mkdir(parents=True, exist_ok=True)
        return {node: "ok" for node in pipeline.ORDER}

    return fake_run


def test_a_variant_build_succeeds_when_every_stage_succeeds(tmp_path, capsys, monkeypatch):
    """AC-4: a variant drives a complete build, so its exit code follows the stages.

    The canonical checks would fail on this output -- the products are not
    canonical by construction -- so reaching them at all is the defect.
    """
    out = tmp_path / "artifacts"
    monkeypatch.setattr(pipeline, "run", _six_green_nodes())

    def must_not_run(**kwargs):
        raise AssertionError("the canonical checks were evaluated for a variant run")

    monkeypatch.setattr(report, "evaluate", must_not_run)

    code, _, err = _run(
        ["build", "--src", str(DEMO_PSD), "--out", str(out), "--variant", "hide-layers"], capsys
    )

    assert code == 0, err


def test_a_variant_build_records_that_the_canonical_items_were_not_evaluated(
    tmp_path, capsys, monkeypatch
):
    """The marker has to be explicit and must never read as a pass."""
    out = tmp_path / "artifacts"
    monkeypatch.setattr(pipeline, "run", _six_green_nodes())

    code, _, err = _run(
        ["build", "--src", str(DEMO_PSD), "--out", str(out), "--variant", "inject-duplicates"], capsys
    )
    assert code == 0, err

    marker = json.loads((out / "acceptance-not-applicable.json").read_text(encoding="utf-8"))

    assert marker["schema"] == "psd2ui.acceptance-not-applicable/1"
    assert marker["variant"] == "inject-duplicates"
    assert marker["reason"]
    statuses = {item["id"]: item["status"] for item in marker["items"]}
    assert set(statuses) == set(CANONICAL_IDS)
    assert "passed" not in set(statuses.values())
    assert all(status == "not-evaluated" for status in statuses.values())
    # Nothing claims a verdict: a reader must not mistake this for a canonical run.
    assert not (out / "acceptance.json").exists()


def test_a_variant_build_replaces_a_stale_canonical_report(tmp_path, capsys, monkeypatch):
    """A leftover report from an earlier canonical run must not outlive it."""
    out = tmp_path / "artifacts"
    out.mkdir(parents=True)
    stale = json.dumps({"schema": "psd2ui.acceptance/1", "items": []})
    (out / "acceptance.json").write_text(stale, encoding="utf-8")
    monkeypatch.setattr(pipeline, "run", _six_green_nodes())

    code, _, err = _run(
        ["build", "--src", str(DEMO_PSD), "--out", str(out), "--variant", "swap-fonts"], capsys
    )

    assert code == 0, err
    assert not (out / "acceptance.json").exists()
    assert (out / "acceptance-not-applicable.json").is_file()


def test_a_canonical_build_replaces_a_stale_variant_marker(tmp_path, capsys, monkeypatch):
    """And the reverse: a marker must not outlive the canonical run that follows."""
    out = tmp_path / "artifacts"
    out.mkdir(parents=True)
    (out / "acceptance-not-applicable.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(pipeline, "run", _six_green_nodes())
    monkeypatch.setattr(report, "evaluate", lambda **kwargs: {"parse-fidelity": "passed"})

    code, _, err = _run(["build", "--src", str(DEMO_PSD), "--out", str(out)], capsys)

    assert code == 0, err
    assert (out / "acceptance.json").is_file()
    assert not (out / "acceptance-not-applicable.json").exists()


def test_a_variant_build_still_reports_a_stage_failure(tmp_path, capsys, monkeypatch):
    """Skipping the canonical checks is not skipping the stages."""

    def failing(request):
        raise pipeline.NodeFailure(pipeline.NODES["fgui"], 1)

    out = tmp_path / "artifacts"
    monkeypatch.setattr(pipeline, "run", failing)

    code, _, err = _run(
        ["build", "--src", str(DEMO_PSD), "--out", str(out), "--variant", "hide-layers"], capsys
    )

    assert code != 0
    assert "06-fgui" in err
    assert not (out / "acceptance-not-applicable.json").exists()


def test_the_report_covers_exactly_the_canonical_ids():
    assert tuple(item.id for item in report.ITEMS) == CANONICAL_IDS


def test_the_canonical_build_hands_the_evaluator_the_fgui_project(
    tmp_path, capsys, monkeypatch
):
    """screen-assembly judges FairyGUI from its project, so build must pass it."""
    out = tmp_path / "artifacts"
    captured = {}

    monkeypatch.setattr(pipeline, "run", _six_green_nodes())

    def fake_evaluate(**kwargs):
        captured.update(kwargs)
        return {"parse-fidelity": "passed"}

    monkeypatch.setattr(report, "evaluate", fake_evaluate)
    code, _, err = _run(["build", "--src", str(DEMO_PSD), "--out", str(out)], capsys)

    assert code == 0, err
    assert captured["fgui_project"] == pipeline.DEFAULT_FGUI_PROJECT


# --- target selection composes the pipeline --------------------------------


def test_the_command_accepts_one_comma_separated_target_list():
    from psd2ui.commands.build import parse_targets

    assert parse_targets(["fgui,fgui"]) == ("fgui",)
    assert parse_targets(["fgui", "fgui"]) == ("fgui",)
    assert parse_targets([]) == ()


def test_an_unknown_target_is_a_usage_error(capsys):
    code, _, err = _run(["build", "web", "--src", "art/screens/ugui-demo.psd"], capsys)

    assert code != 0
    assert "unknown target" in err


def test_the_target_runs_its_chain_and_the_manifest_says_so(tmp_path):
    """The point of the composition: only the nodes that produce the target run.

    Read from the aggregated manifest, because that is what a later stage and a
    human both consult; the absence of a stage directory for a node nobody
    selected is the second half of the same statement.
    """
    out = tmp_path / "artifacts"
    request = pipeline.context(
        DEMO_PSD,
        out=out,
        targets=("fgui",),
        fgui_project=tmp_path / "fgui",
    )

    pipeline.run(request)

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert list(manifest["stages"]) == ["01-parse", "02-classify", "03-assets", "06-fgui"]
    assert list(manifest["outputs"]) == ["fgui"]
    assert list(manifest["entries"]) == ["fgui"]
    assert (tmp_path / "fgui" / "assets" / "ugui-demo" / "Screen.xml").is_file()


def test_the_one_target_carries_every_item():
    """Nothing is left unjudged: the single target is the whole report's scope."""
    assert tuple(item.id for item in report.items_for(("fgui",))) == CANONICAL_IDS
    assert tuple(item.id for item in report.items_for()) == CANONICAL_IDS


def test_a_replayed_run_into_the_same_directory_keeps_one_scope(tmp_path):
    """`stages` and `outputs` must describe the same thing.

    They used to diverge: the inventory was scoped to the run while the stage
    status was scoped to the directory, so building one target after another into
    one directory produced a manifest listing five stages and one output
    (measured).  Both keys now answer "what does this directory hold", and the
    acceptance report stays the one that answers "what did this run check".
    """
    out = tmp_path / "artifacts"
    for _ in range(2):
        pipeline.run(
            pipeline.context(
                DEMO_PSD,
                out=out,
                targets=("fgui",),
                fgui_project=tmp_path / "fgui",
            )
        )

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert list(manifest["stages"]) == [
        "01-parse",
        "02-classify",
        "03-assets",
        "06-fgui",
    ]
    assert list(manifest["outputs"]) == ["fgui"]
    assert list(manifest["entries"]) == ["fgui"]


def test_the_semantic_layer_refuses_a_variant_run():
    """A variant transforms the parse node; the IR is a second walk without one.

    Reaching the IR anyway is how the FairyGUI product came to be generated from
    the untransformed document while every other artifact described the variant.
    Refusing names the way out instead of producing that mixture.
    """
    # --engine ir is the case where the layer is required: without it the gate
    # skips the node and nothing is produced from an untransformed document.
    request = pipeline.context(
        DEMO_PSD, targets=("fgui",), variant="hide-layers", fgui_engine="ir"
    )

    with pytest.raises(pipeline.NodeFailure) as excinfo:
        pipeline.run(request, nodes=(pipeline.NODES["ir"],))

    assert excinfo.value.node == "ir"
    assert "--variant" in str(excinfo.value)


# --- clean ------------------------------------------------------------------


def test_clean_without_products_deletes_nothing(tmp_path, capsys):
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "artifact.bin").write_bytes(b"precious")

    with pytest.raises(SystemExit) as excinfo:
        _run(["clean"], capsys)

    assert excinfo.value.code != 0
    assert (keep / "artifact.bin").read_bytes() == b"precious"


@pytest.mark.parametrize("wildcard", ["*", "html/*", "artifacts/**", "logs?"])
def test_clean_refuses_a_wildcard(tmp_path, wildcard, capsys):
    target = tmp_path / "products"
    target.mkdir()
    (target / "artifact.bin").write_bytes(b"precious")

    code = cli.main(["clean", "--products", str(target), wildcard])

    assert code != 0
    assert (target / "artifact.bin").read_bytes() == b"precious"


def test_clean_removes_exactly_the_directories_it_is_given(tmp_path, capsys):
    given = tmp_path / "given"
    other = tmp_path / "other"
    for directory in (given, other):
        directory.mkdir()
        (directory / "artifact.bin").write_bytes(b"stale")

    code = cli.main(["clean", "--products", str(given)])

    assert code == 0
    assert not given.exists()
    assert (other / "artifact.bin").read_bytes() == b"stale"


def test_clean_removes_the_contents_of_a_directory_it_keeps(tmp_path, capsys):
    out = tmp_path / "artifacts"
    (out / "01-parse").mkdir(parents=True)
    (out / "01-parse" / "layers.json").write_text("{}", encoding="utf-8")
    (out / "manifest.json").write_text("{}", encoding="utf-8")

    assert cli.main(["clean", "--products", str(out)]) == 0

    assert not out.exists()


def test_clean_tolerates_a_product_directory_that_never_existed(tmp_path, capsys):
    # The rebuild this command exists for starts from exactly that state.
    assert cli.main(["clean", "--products", str(tmp_path / "absent")]) == 0


def test_clean_refuses_the_repository_root(capsys):
    code = cli.main(["clean", "--products", str(REPO_ROOT)])

    assert code != 0
    assert (REPO_ROOT / "pyproject" / "pyproject.toml").is_file()


@pytest.mark.parametrize("dangerous", [".", "..", "", "/", str(REPO_ROOT / "..")])
def test_clean_refuses_any_path_that_contains_this_checkout(
    dangerous, capsys, monkeypatch
):
    # '.' , '..' and '' look harmless at the call site but resolve to this
    # checkout or to a directory holding it, and this command deletes outright.
    monkeypatch.chdir(REPO_ROOT)

    code = cli.main(["clean", "--products", dangerous])

    assert code != 0
    assert (REPO_ROOT / "pyproject" / "pyproject.toml").is_file()
    assert (REPO_ROOT / "pyproject" / "src" / "psd2ui" / "pipeline.py").is_file()
    assert "refusing" in capsys.readouterr().err


def test_clean_reports_what_it_removed(tmp_path, capsys):
    target = tmp_path / "products"
    target.mkdir()

    cli.main(["clean", "--products", str(target)])

    assert str(target) in capsys.readouterr().out


# --- documentation ----------------------------------------------------------


def test_the_readme_carries_the_command_this_suite_uses():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    assert BUILD_COMMAND in readme


def test_the_usage_guide_marks_the_fairygui_step_as_a_human_confirmation():
    """The manual item lives where every other parameter and verdict lives.

    It used to be asserted against README.md, which documented the items a
    second time; the guide is the single home for that list, so the assertion
    follows it.  A reader who only skims the landing page still learns that one
    item is manual, because the page names it and links here.
    """
    usage = (REPO_ROOT / "USAGE.md").read_text(encoding="utf-8")

    assert "fgui-open" in usage
    assert "manual" in usage


def test_the_readme_entry_paths_are_real_and_match_the_manifest():
    """AC-8/T-05: the documented entries must be the products that exist.

    The paths are read out of the manifest's own entries so the two cannot drift,
    then each is required to be on disk and to appear verbatim in the README.
    """
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    entries = json.loads(
        (REPO_ROOT / "artifacts" / "ugui-demo" / "manifest.json").read_text(encoding="utf-8")
    )["entries"]

    for target, entry in entries.items():
        assert (REPO_ROOT / entry["path"]).is_file(), target
        assert entry["path"] in readme, target
    assert "entries" in readme


# --- the two options that decide document identity ---------------------------
#
# ``--project-root`` is what every layer uid and every FGUI item id is derived
# from, and ``--library-index`` is what lets a screen resolve a copied component
# to the library package that owns it.  Both have to reach the ``ir`` node: a
# flag the CLI accepts but the run ignores is worse than no flag, because the
# caller believes the run was told something.


def test_the_build_parser_accepts_the_identity_options():
    args = _parse(
        shlex.split("build --src art/screens/ugui-demo.psd --project-root . --library-index art/library/index.json")
    )

    assert args.project_root == "."
    assert args.library_index == "art/library/index.json"


def test_the_build_parser_defaults_leave_identity_alone():
    args = _parse(shlex.split("build --src art/screens/ugui-demo.psd"))

    assert args.project_root == "."
    assert args.library_index is None


def test_the_context_carries_the_identity_options(tmp_path):
    run = pipeline.context(
        "art/screens/ugui-demo.psd", project_root=tmp_path, library_index=tmp_path / "index.json"
    )

    assert run.project_root == tmp_path
    assert run.library_index == tmp_path / "index.json"


def test_the_ir_node_hands_the_identity_options_to_the_semantic_layer(monkeypatch):
    seen = {}

    def fake_run_uiir(**kwargs):
        seen.update(kwargs)
        return 0

    from psd2ui.commands import uiir as uiir_command

    monkeypatch.setattr(uiir_command, "run_uiir", fake_run_uiir)
    run = pipeline.context(
        "art/screens/ugui-demo.psd", targets=("fgui",), fgui_engine="ir", project_root="/tmp/root",
        library_index="/tmp/root/art/library/index.json",
    )

    assert pipeline.NODES["ir"].run(run) == 0
    # The context normalizes both to Path: a string here would mean the run and
    # the CLI disagree about what a base is.
    assert seen["project_root"] == Path("/tmp/root")
    assert seen["library_index"] == Path("/tmp/root/art/library/index.json")


def test_the_package_question_is_asked_with_the_same_root(monkeypatch, tmp_path):
    """`declares_packages` reads the source PSD; a different root would answer
    about a different document than the one the semantic layer will read."""
    seen = {}

    class Built:
        documents: tuple[object, ...] = ()

    def fake_build(psd_path, *, project_root, **kwargs):
        seen["project_root"] = project_root
        seen["psd_path"] = psd_path
        return Built()

    from psd2ui.commands import fgui as fgui_command

    monkeypatch.setattr(fgui_command.ir_build, "build", fake_build)
    # The source has to exist: the question is answered by reading it, and a
    # missing file would fall through to the classifier's tree instead.
    source = tmp_path / "Shop.psd"
    source.write_bytes(b"8BPS")
    out = tmp_path / "out"
    (out / "01-parse").mkdir(parents=True)
    (out / "01-parse" / "stage.json").write_text(
        json.dumps({"input": {"path": str(source)}}), encoding="utf-8"
    )

    # No documents means no marker source, which is a definite "no" -- the
    # point of the test is the base this answer was asked against.
    assert fgui_command.declares_packages(str(out), project_root=tmp_path) is False
    assert seen["project_root"] == tmp_path
