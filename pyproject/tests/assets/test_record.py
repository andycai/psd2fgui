"""Record writing and CLI wiring (design contracts 2/3/4, plan T-08, AC-7).

Every conclusion the stage reaches has to reach the disk in a fixed shape, and
every usage has to stay consistent with the layer it came from.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from PIL import Image

from psd2ui.assets import export

from tests.assets.conftest import REPO_ROOT


def test_the_stage_directory_holds_both_records_and_the_images(staged_demo: Path):
    assert (staged_demo / "slice.json").is_file()
    assert (staged_demo / "dedup.json").is_file()
    assert (staged_demo / "stage.json").is_file()
    assert (staged_demo / export.IMAGE_DIRNAME).is_dir()


def test_slice_json_declares_its_schema(slice_payload):
    assert slice_payload["schema"] == "psd2ui.slice/1"


def test_dedup_json_declares_its_schema(dedup_payload):
    assert dedup_payload["schema"] == "psd2ui.dedup/1"


def test_every_resource_record_has_the_contract_fields(slice_payload):
    for resource, record in slice_payload["resources"].items():
        assert record["file"] == f"{export.IMAGE_DIRNAME}/{resource}.png"
        assert len(record["size"]) == 2
        assert isinstance(record["stretchable"], bool)
        if record["stretchable"]:
            assert 0.0 <= record["confidence"] <= 1.0
            assert len(record["border"]) == 4
            assert all(isinstance(value, int) and value > 0 for value in record["border"])
        else:
            assert record["border"] is None
            # A refusal made before scoring must not read as a measured zero.
            assert record["confidence"] is None


def test_every_usage_matches_the_layer_it_came_from(slice_payload, nodes):
    for usage in slice_payload["usages"]:
        assert usage["target_bbox"] == nodes[usage["node"]]["bbox"]
        assert usage["resource"] in slice_payload["resources"]
        assert usage["stretch_mode"] in {"nine_slice", "simple"}


def test_stretch_mode_follows_the_resource(slice_payload):
    for usage in slice_payload["usages"]:
        record = slice_payload["resources"][usage["resource"]]
        expected = "nine_slice" if record["stretchable"] else "simple"
        assert usage["stretch_mode"] == expected


def test_usages_are_ordered_by_node(slice_payload):
    order = [usage["node"] for usage in slice_payload["usages"]]

    assert order == sorted(order)


def test_groups_are_ordered_by_resource(dedup_payload):
    order = [group["resource"] for group in dedup_payload["groups"]]

    assert order == sorted(order)


def test_every_group_names_a_known_resource_and_real_members(dedup_payload, slice_payload, nodes):
    for group in dedup_payload["groups"]:
        assert group["resource"] in slice_payload["resources"]
        assert group["members"] == sorted(group["members"])
        assert all(member in nodes for member in group["members"])
        assert group["basis"] in {"pixel_identical", "nine_slice_fingerprint", "phash"}
        assert group["evidence"]


def test_every_resource_is_described_by_exactly_one_group(dedup_payload, slice_payload):
    described = [group["resource"] for group in dedup_payload["groups"]]

    assert sorted(described) == sorted(slice_payload["resources"])


def test_stats_account_for_every_considered_node(dedup_payload, demo_tree):
    stats = dedup_payload["stats"]
    pixel_nodes = [node.id for node in demo_tree.nodes.values() if node.kind == "pixel"]

    assert stats["nodes_considered"] == len(pixel_nodes) == 22
    assert stats["resources_exported"] == 20
    assert stats["resources_exported"] < stats["nodes_considered"]
    assert stats["merged"] == stats["nodes_considered"] - stats["resources_exported"]


def test_every_resource_file_exists_with_the_declared_size(staged_demo: Path, slice_payload):
    for record in slice_payload["resources"].values():
        path = staged_demo / record["file"]
        assert path.is_file()
        with Image.open(path) as image:
            assert list(image.size) == record["size"]


def test_every_png_on_disk_is_claimed_by_a_resource(staged_demo: Path, slice_payload):
    claimed = {Path(record["file"]).name for record in slice_payload["resources"].values()}
    present = {path.name for path in (staged_demo / export.IMAGE_DIRNAME).glob("*.png")}

    assert present == claimed


def test_the_stage_report_lists_every_artifact(staged_demo: Path, slice_payload):
    report = json.loads((staged_demo / "stage.json").read_text(encoding="utf-8"))
    listed = {artifact["path"] for artifact in report["artifacts"]}

    assert report["stage"] == "03-assets"
    assert report["status"] == "ok"
    assert "03-assets/slice.json" in listed
    assert "03-assets/dedup.json" in listed
    for resource in slice_payload["resources"]:
        assert f"03-assets/{export.IMAGE_DIRNAME}/{resource}.png" in listed


def test_the_cli_exposes_the_assets_command():
    result = subprocess.run(
        ["uv", "run", "--project", str(REPO_ROOT / "pyproject"), "psd2ui", "assets", "--help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )

    assert "--out" in result.stdout
    assert "--enable-phash" in result.stdout
    assert "--phash-threshold" in result.stdout
