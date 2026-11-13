"""The four variants driven through the whole pipeline (T-05, contract 4).

These are the generalization tests: the sample design is one document, and these
experiments ask whether the pipeline depends on things it should not.  Each
variant drives a complete build -- every stage, the one target -- and each one
carries its own assertion about what the transform was supposed to prove, so a
variant that merely runs without failing does not count as passing.
"""

from __future__ import annotations

import json
from collections import Counter

import pytest

from psd2ui.verify import variants
from tests.e2e.conftest import DEMO_PSD, REPO_ROOT

pytestmark = pytest.mark.slow  # four variants, four complete builds

CANONICAL = REPO_ROOT / "artifacts" / "ugui-demo"

#: Contract 4 lists four variants and every one of them drives a whole build.
FULL_CHAIN = variants.VARIANT_NAMES

@pytest.fixture(scope="module")
def variant_runs(tmp_path_factory):
    """Every variant, built once for the whole module."""
    root = tmp_path_factory.mktemp("variant-runs")
    return {run.name: run for run in variants.run_all(DEMO_PSD, root)}


@pytest.mark.parametrize("name", FULL_CHAIN)
def test_the_variant_ends_successfully_and_produces_its_target(variant_runs, name):
    run = variant_runs[name]
    products = run.products()

    assert sorted(products) == ["fgui"]
    for target, paths in products.items():
        assert paths, f"{name}: no {target} product"


@pytest.mark.parametrize("name", FULL_CHAIN)
def test_every_stage_of_the_variant_run_reports_ok(variant_runs, name):
    assert variant_runs[name].manifest()["stages"] == {
        "01-parse": "ok",
        "02-classify": "ok",
        "03-assets": "ok",
        "06-fgui": "ok",
    }


def test_each_variant_writes_its_own_directory_below_the_shared_root(variant_runs):
    roots = {run.out_dir for run in variant_runs.values()}

    assert len(roots) == len(variant_runs)
    for name, run in variant_runs.items():
        assert run.out_dir.name == name
        assert run.out_dir.is_dir()


def test_the_runs_cover_every_variant_the_contract_names(variant_runs):
    assert sorted(variant_runs) == sorted(variants.VARIANT_NAMES)
    assert variants.VARIANT_NAMES == (
        "scramble-names",
        "hide-layers",
        "inject-duplicates",
        "swap-fonts",
    )


def test_no_variant_touched_the_canonical_artifacts(variant_runs):
    canonical = json.loads((CANONICAL / "manifest.json").read_text(encoding="utf-8"))

    assert canonical["stages"] == {
        "01-parse": "ok",
        "02-classify": "ok",
        "03-assets": "ok",
        "06-fgui": "ok",
    }


# --- the assertion each variant exists for ----------------------------------


def test_scrambled_names_produce_the_same_component_tree_as_the_baseline(variant_runs):
    """Automatic classification must not read layer names at all."""
    baseline = json.loads(
        (CANONICAL / "02-classify" / "component-tree.json").read_text(encoding="utf-8")
    )

    run = variant_runs["scramble-names"]

    assert variants.tree_differences(baseline, run.component_tree) == []


def test_the_scrambled_run_really_lost_its_names(variant_runs):
    """Otherwise the comparison above would prove nothing."""
    run = variant_runs["scramble-names"]
    layers = json.loads((run.out_dir / "01-parse" / "layers.json").read_text(encoding="utf-8"))
    names = {node["name"] for node in layers["nodes"].values()}

    assert "BgColor.fillcolor" not in names
    assert not any("." in name for name in names)


def _layer_names(out_dir):
    """How many layers carry each name in a run's own parse output."""
    layers = json.loads((out_dir / "01-parse" / "layers.json").read_text(encoding="utf-8"))
    return Counter(node["name"] for node in layers["nodes"].values())


def test_hidden_layers_are_dropped_and_recorded(variant_runs):
    """Visibility handling leaves a trace rather than silently shrinking the tree.

    Counts are compared per name rather than per node: the sample repeats layer
    names, and a dropped subtree is recorded once per name, so a node count would
    compare two different things.
    """
    run = variant_runs["hide-layers"]
    recorded = run.manifest()["skipped_hidden"]

    baseline = _layer_names(CANONICAL)
    variant = _layer_names(run.out_dir)
    vanished = baseline - variant

    assert sum(variant.values()) < sum(baseline.values()), "the tree did not shrink"
    assert vanished, "no layer actually disappeared"
    assert recorded, "the drop was not recorded"
    # Nothing vanished unrecorded, and nothing was recorded that never existed.
    assert set(vanished) <= set(recorded)
    assert set(recorded) <= set(baseline)


def test_injected_duplicates_are_merged_by_the_asset_stage(variant_runs):
    """Two identical pictures must end up as one exported resource."""
    run = variant_runs["inject-duplicates"]
    dedup = run.dedup

    merged = [group for group in dedup["groups"] if len(group["members"]) > 1]
    assert merged
    # "merged" counts absorbed copies -- a group of three accounts for two -- not
    # merging groups.  Reading it the other way happens to agree on the sample,
    # where every merging group holds exactly two members.
    absorbed = sum(len(group["members"]) - 1 for group in dedup["groups"])
    assert dedup["stats"]["merged"] == absorbed
    assert dedup["stats"]["resources_exported"] < dedup["stats"]["nodes_considered"]


def test_the_injected_run_really_carries_duplicates(variant_runs):
    """Otherwise the merge above would be a property of the sample, not the variant."""
    run = variant_runs["inject-duplicates"]
    provenance = json.loads(
        (run.out_dir / "01-parse" / "stage.json").read_text(encoding="utf-8")
    )
    duplicates = provenance["duplicate_sources"]

    assert duplicates
    assert "inject-duplicates" in provenance["variants"]
    # Every clone names a source that is really in the tree.
    nodes = json.loads((run.out_dir / "01-parse" / "layers.json").read_text(encoding="utf-8"))
    assert set(duplicates) <= set(nodes["nodes"])
    assert set(duplicates.values()) <= set(nodes["nodes"])


def test_swapped_fonts_are_recorded_as_missing(variant_runs):
    run = variant_runs["swap-fonts"]

    assert run.manifest()["missing_fonts"]


def test_the_swapped_run_really_swapped_its_fonts(variant_runs):
    run = variant_runs["swap-fonts"]
    texts = json.loads((run.out_dir / "01-parse" / "text.json").read_text(encoding="utf-8"))
    baseline = json.loads(
        (CANONICAL / "01-parse" / "text.json").read_text(encoding="utf-8")
    )

    before = {node: record["font"] for node, record in baseline["layers"].items()}
    after = {node: record["font"] for node, record in texts["layers"].items()}

    assert set(after) == set(before)
    assert all(after[node] != before[node] for node in before if before[node])


# --- the driver itself ------------------------------------------------------


def test_the_variant_comparison_notices_a_difference():
    baseline = {"nodes": {"n000001": {"type": "button", "children": [], "bbox": [0, 0, 1, 1]}},
                "root": ["n000001"]}
    altered = {"nodes": {"n000001": {"type": "container", "children": [], "bbox": [0, 0, 1, 1]}},
               "root": ["n000001"]}

    assert variants.tree_differences(baseline, altered) == [
        "n000001: type differs: 'button' != 'container'"
    ]
    assert variants.tree_differences(baseline, baseline) == []


def test_a_variant_that_produces_no_target_is_reported(tmp_path):
    def build_without_products(psd_path, out_dir, **kwargs):
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "manifest.json").write_text('{"outputs": {}}', encoding="utf-8")

    with pytest.raises(ValueError, match="fgui"):
        variants.run_variant("swap-fonts", DEMO_PSD, tmp_path, build=build_without_products)
