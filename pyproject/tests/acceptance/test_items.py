"""The automated items must decide from real evidence, not from their own shape (T-04).

Each check is run twice: once on the committed artifacts, where it must pass, and
once on a deliberately damaged copy, where it must fail.  A check that cannot
fail is not a check, and these are what keep the automated verdicts in
acceptance.json meaningful.
"""

from __future__ import annotations

import json
import shutil

import pytest

from psd2ui.verify import report
from tests.e2e.conftest import DEMO_PSD, REPO_ROOT

CANONICAL = REPO_ROOT / "artifacts" / "ugui-demo"


@pytest.fixture(scope="module")
def artifacts(tmp_path_factory):
    """A private copy of the committed artifacts, so damage stays local."""
    root = tmp_path_factory.mktemp("acceptance") / "artifacts"
    shutil.copytree(CANONICAL, root)
    return root


def _edit(root, stage, name, mutate):
    path = root / stage / name
    payload = json.loads(path.read_text(encoding="utf-8"))
    mutate(payload)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_parse_fidelity_holds_for_the_committed_parse_output(artifacts):
    report.check_parse_fidelity(artifacts, DEMO_PSD)


def test_parse_fidelity_notices_a_layer_the_parser_dropped(artifacts, tmp_path):
    damaged = tmp_path / "damaged"
    shutil.copytree(artifacts, damaged)
    _edit(damaged, "01-parse", "layers.json", lambda payload: payload["nodes"].pop("n000049"))

    with pytest.raises(ValueError, match="layers"):
        report.check_parse_fidelity(damaged, DEMO_PSD)


def test_parse_fidelity_notices_a_missing_text_layer(artifacts, tmp_path):
    damaged = tmp_path / "damaged"
    shutil.copytree(artifacts, damaged)
    _edit(damaged, "01-parse", "text.json", lambda payload: payload["layers"].pop("n000005"))

    with pytest.raises(ValueError, match="text layers"):
        report.check_parse_fidelity(damaged, DEMO_PSD)


def test_parse_fidelity_notices_a_stage_that_is_simply_absent(artifacts, tmp_path):
    damaged = tmp_path / "damaged"
    shutil.copytree(artifacts, damaged)
    shutil.rmtree(damaged / "01-parse")

    with pytest.raises(ValueError, match="01-parse"):
        report.check_parse_fidelity(damaged, DEMO_PSD)


def test_asset_dedup_holds_for_the_committed_asset_record(artifacts):
    report.check_asset_dedup(artifacts)


def test_asset_dedup_notices_a_record_that_never_merged(artifacts, tmp_path):
    damaged = tmp_path / "damaged"
    shutil.copytree(artifacts, damaged)

    def strip(payload):
        for index, group in enumerate(payload["groups"]):
            if len(group["members"]) > 1:
                group["members"] = group["members"][:1]
                payload["stats"]["merged"] -= 1

    _edit(damaged, "03-assets", "dedup.json", strip)

    with pytest.raises(ValueError, match="no two images were merged"):
        report.check_asset_dedup(damaged)


def test_asset_dedup_notices_a_count_that_disagrees_with_the_groups(artifacts, tmp_path):
    damaged = tmp_path / "damaged"
    shutil.copytree(artifacts, damaged)
    _edit(damaged, "03-assets", "dedup.json", lambda payload: payload["stats"].update(merged=99))

    with pytest.raises(ValueError, match="99"):
        report.check_asset_dedup(damaged)


def test_asset_dedup_counts_every_absorbed_copy_not_every_group(artifacts, tmp_path):
    """A group of three absorbs two images, and the record must say so.

    Reading `merged` as "how many groups merged" happens to agree with the sample
    only because every merging group there holds exactly two members.
    """
    damaged = tmp_path / "damaged"
    shutil.copytree(artifacts, damaged)

    def move_a_copy(payload):
        # Move one member from one merging group into another, so three images
        # are absorbed by a single group while the number of merging groups
        # drops to one.  Every resource survives, so the slice stays valid and
        # this tests the merge accounting alone.
        groups = payload["groups"]
        merging = [group for group in groups if len(group["members"]) > 1]
        host, donor = merging[0], merging[-1]
        moved = donor["members"].pop()
        host["members"] = sorted([*host["members"], moved])
        payload["stats"]["merged"] = sum(len(g["members"]) - 1 for g in groups)

    _edit(damaged, "03-assets", "dedup.json", move_a_copy)
    # One group now absorbs two images, the other none: the record is consistent
    # only when "merged" counts absorbed copies.
    report.check_asset_dedup(damaged)

    # The same record read as "one merge per group" is no longer consistent.
    _edit(
        damaged,
        "03-assets",
        "dedup.json",
        lambda payload: payload["stats"].update(
            merged=len([g for g in payload["groups"] if len(g["members"]) > 1])
        ),
    )
    with pytest.raises(ValueError, match="absorb"):
        report.check_asset_dedup(damaged)


def test_asset_dedup_notices_a_slice_pointing_at_nothing(artifacts, tmp_path):
    damaged = tmp_path / "damaged"
    shutil.copytree(artifacts, damaged)
    _edit(
        damaged,
        "03-assets",
        "slice.json",
        lambda payload: payload["usages"][0].update(resource="r999999"),
    )

    with pytest.raises(ValueError, match="r999999"):
        report.check_asset_dedup(damaged)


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
        psd_path=DEMO_PSD,
        fgui_project=tmp_path / "no-such-fgui-project",
    )

    assembly = verdicts["screen-assembly"]
    assert assembly["status"] == report.FAILED
    assert [backend["status"] for backend in assembly["backends"]] == [report.FAILED]
    assert verdicts["parse-fidelity"] == report.PASSED
    assert verdicts["asset-dedup"] == report.PASSED
    assert "fgui-open" not in verdicts


def test_evaluate_decides_the_assembly_item_for_an_empty_product(
    tmp_path, artifacts, capsys
):
    # The project does not exist here, so the item has to fail rather than raise;
    # screen-assembly still reports its backend.
    verdicts = report.evaluate(
        out_dir=artifacts,
        psd_path=DEMO_PSD,
        fgui_project=tmp_path / "no-such-fgui-project",
    )

    assembly = verdicts["screen-assembly"]
    assert assembly["status"] == report.FAILED
    assert [backend["backend"] for backend in assembly["backends"]] == ["fgui"]
    assert all(backend["status"] == report.FAILED for backend in assembly["backends"])


def test_screen_assembly_keeps_its_backends_when_the_check_cannot_run(
    tmp_path, artifacts, capsys, monkeypatch
):
    # Contract 3 fixes the backends array as part of this item's shape, so even a
    # wholesale failure must report its entry rather than drop it.
    from psd2ui.verify import assembly as assembly_module

    def explode(*args, **kwargs):
        raise RuntimeError("the component tree vanished")

    monkeypatch.setattr(assembly_module, "check_screen_assembly", explode)
    verdicts = report.evaluate(
        out_dir=artifacts,
        psd_path=DEMO_PSD,
        fgui_project=tmp_path,
    )

    record = verdicts["screen-assembly"]
    assert record["status"] == report.FAILED
    assert [backend["backend"] for backend in record["backends"]] == ["fgui"]
    assert all("vanished" in backend["detail"] for backend in record["backends"])
