"""The five-item acceptance report (contract 3, T-03/T-04).

Two properties matter more than any individual verdict.  The report must cover
exactly the items FRD AC-3 names -- neither fewer nor more -- and the one item
that no script can decide must never be decided by a script: FairyGUI open is a
human step, so it stays pending until a human sets it in closure.json.
"""

from __future__ import annotations

import json

import pytest

from psd2ui.verify import report

ITEM_IDS = (
    "parse-fidelity",
    "dual-mode-consistency",
    "asset-dedup",
    "screen-assembly",
    "fgui-open",
)
AUTOMATED_IDS = ITEM_IDS[:-1]


def _payload(root):
    return json.loads((root / "acceptance.json").read_text(encoding="utf-8"))


def test_the_report_covers_exactly_the_items_frd_ac3_names(tmp_path):
    written = report.write_report(tmp_path, {}, {})

    payload = json.loads(written.read_text(encoding="utf-8"))

    assert payload["schema"] == "psd2ui.acceptance/2"
    assert tuple(item["id"] for item in payload["items"]) == ITEM_IDS


def test_every_item_carries_a_method_and_a_status(tmp_path):
    payload = json.loads(report.write_report(tmp_path, {}, {}).read_text(encoding="utf-8"))

    for item in payload["items"]:
        assert item["method"] in {"automated", "manual"}, item
        assert item["status"] in {"passed", "failed", "pending"}, item


def test_the_automated_items_precede_the_one_manual_item(tmp_path):
    payload = json.loads(report.write_report(tmp_path, {}, {}).read_text(encoding="utf-8"))
    methods = {item["id"]: item["method"] for item in payload["items"]}

    assert all(methods[item] == "automated" for item in AUTOMATED_IDS)
    assert methods["fgui-open"] == "manual"


def test_fgui_open_stays_pending_when_the_editor_has_not_been_confirmed(tmp_path):
    closure = {"schema": "psd2ui.fgui-closure/1", "verified": False}

    payload = json.loads(
        report.write_report(tmp_path, {item: "passed" for item in AUTOMATED_IDS}, closure)
        .read_text(encoding="utf-8")
    )

    item = next(entry for entry in payload["items"] if entry["id"] == "fgui-open")
    assert item["status"] == "pending"


def test_fgui_open_only_passes_on_an_explicit_human_confirmation(tmp_path):
    closure = {"schema": "psd2ui.fgui-closure/1", "verified": True}

    payload = json.loads(report.write_report(tmp_path, {}, closure).read_text(encoding="utf-8"))

    item = next(entry for entry in payload["items"] if entry["id"] == "fgui-open")
    assert item["status"] == "passed"


@pytest.mark.parametrize("closure", [{}, {"verified": "false"}, {"verified": 0}, {"verified": None}])
def test_only_a_literal_true_confirms_the_editor_step(tmp_path, closure):
    # A truthy-looking value is not a human confirmation.
    payload = json.loads(report.write_report(tmp_path, {}, closure).read_text(encoding="utf-8"))

    item = next(entry for entry in payload["items"] if entry["id"] == "fgui-open")
    assert item["status"] == "pending"


def test_an_automated_item_without_a_verdict_is_pending_not_passed(tmp_path):
    payload = json.loads(report.write_report(tmp_path, {}, {}).read_text(encoding="utf-8"))

    for item in payload["items"]:
        if item["id"] in AUTOMATED_IDS:
            assert item["status"] == "pending", item


def test_a_failed_automated_item_is_reported_as_failed(tmp_path):
    verdicts = {item: "passed" for item in AUTOMATED_IDS}
    verdicts["asset-dedup"] = "failed"

    payload = json.loads(report.write_report(tmp_path, verdicts, {}).read_text(encoding="utf-8"))

    item = next(entry for entry in payload["items"] if entry["id"] == "asset-dedup")
    assert item["status"] == "failed"


def test_the_report_is_written_where_the_contract_says_and_is_byte_stable(tmp_path):
    first = report.write_report(tmp_path, {}, {}).read_bytes()
    second = report.write_report(tmp_path, {}, {}).read_bytes()

    assert (tmp_path / "acceptance.json").is_file()
    assert first == second


def test_screen_assembly_carries_its_backend_when_it_fails(tmp_path):
    verdicts = {item: "passed" for item in AUTOMATED_IDS}
    verdicts["screen-assembly"] = {
        "status": "failed",
        "backends": [
            {
                "backend": "fgui",
                "status": "failed",
                "entry": "fguiproject/assets/ugui-demo/Screen.xml",
                "detail": "display list differs",
            },
        ],
    }

    payload = json.loads(report.write_report(tmp_path, verdicts, {}).read_text(encoding="utf-8"))

    item = next(entry for entry in payload["items"] if entry["id"] == "screen-assembly")
    assert item["status"] == "failed"
    assert [backend["backend"] for backend in item["backends"]] == ["fgui"]
    assert item["backends"][0]["detail"] == "display list differs"


def test_only_screen_assembly_carries_a_backends_array(tmp_path):
    verdicts = {item: "passed" for item in AUTOMATED_IDS}
    verdicts["screen-assembly"] = {
        "status": "passed",
        "backends": [
            {
                "backend": "fgui",
                "status": "passed",
                "entry": "fguiproject/assets/ugui-demo/Screen.xml",
            },
        ],
    }

    payload = json.loads(report.write_report(tmp_path, verdicts, {}).read_text(encoding="utf-8"))

    for item in payload["items"]:
        assert ("backends" in item) == (item["id"] == "screen-assembly"), item["id"]


def test_an_unavailable_screen_assembly_verdict_is_pending(tmp_path):
    payload = json.loads(report.write_report(tmp_path, {}, {}).read_text(encoding="utf-8"))

    item = next(entry for entry in payload["items"] if entry["id"] == "screen-assembly")
    assert item["status"] == "pending"
    assert "backends" not in item


def test_a_closure_file_that_is_not_an_object_is_not_a_confirmation(tmp_path):
    path = tmp_path / "closure.json"
    path.write_text("[1, 2]", encoding="utf-8")

    assert report.editor_confirmed(path) is False


def test_a_missing_closure_file_is_not_a_confirmation(tmp_path):
    assert report.editor_confirmed(tmp_path / "closure.json") is False
