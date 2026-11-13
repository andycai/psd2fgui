"""End-to-end acceptance for the four AC-4 variants (design D-5, contract 7).

The variants are applied at parse time and must survive the whole pipeline.  Two
of them change the node set on purpose, which is what used to make 03-assets
refuse the run; this suite pins the fix from the outside, through the real CLI
entry points, and checks the dedup consequence of the clone variant.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from psd2ui.assets import dedup, export, record
from psd2ui.commands.assets import run_assets
from psd2ui.commands.classify import run_classify
from psd2ui.parse import pipeline

from tests.assets.conftest import DEMO_OUT, DEMO_PSD

VARIANTS = ("hide-layers", "inject-duplicates", "scramble-names", "swap-fonts")


def _variant_out(tmp_path: Path, spec: str) -> Path:
    """Run parse -> classify -> assets for *spec* and return the output root."""
    out = tmp_path / spec
    assert pipeline.run_parse(DEMO_PSD, out, variant_spec=spec) == 0
    assert run_classify(out_dir=out) == 0
    assert run_assets(out_dir=out) == 0
    return out


@pytest.fixture(scope="module")
def variant_outputs(tmp_path_factory) -> dict[str, Path]:
    """Every variant's full pipeline output, keyed by its spec."""
    root = tmp_path_factory.mktemp("variants")
    return {spec: _variant_out(root, spec) for spec in VARIANTS}


@pytest.mark.parametrize("spec", VARIANTS)
def test_every_variant_reaches_the_assets_stage(variant_outputs, spec):
    assert (variant_outputs[spec] / "03-assets" / "slice.json").is_file()


@pytest.mark.parametrize("spec", VARIANTS)
def test_every_variant_exports_at_least_one_resource(variant_outputs, spec):
    payload = json.loads((variant_outputs[spec] / "03-assets" / "slice.json").read_text("utf-8"))
    assert payload["resources"], spec


#: The two structural variants in one spec, in both orders.
COMBINATIONS = (
    "inject-duplicates,hide-layers",
    "hide-layers,inject-duplicates",
)


@pytest.mark.parametrize(
    "spec", COMBINATIONS, ids=[spec.replace(",", "_") for spec in COMBINATIONS]
)
def test_both_structural_variants_at_once_are_not_yet_supported(tmp_path, spec):
    """A cross-slice defect: the combination still produces an unusable IR.

    Two different mechanisms break it, whichever order the spec names.  Applied
    inject-then-hide, ``hide_layers`` prunes the clone map but keeps the clone in
    the tree, so a clone outlives the source it records.  Applied hide-then-
    inject, ``inject_duplicates`` numbers clones from the *reduced* tree, so a
    fresh clone id collides with a real document id.  Both live in 01-parse,
    which this stage may not touch, so it refuses them rather than exporting
    pictures that several mechanisms disagree about; this test is the tripwire
    for whoever fixes that slice, and must start failing then.
    """
    out = tmp_path / spec.replace(",", "_")
    assert pipeline.run_parse(DEMO_PSD, out, variant_spec=spec) == 0
    assert run_classify(out_dir=out) == 0
    with pytest.raises(ValueError):
        export.load_stage(out)


def test_hide_layers_exports_a_proper_subset_of_the_plain_run(variant_outputs):
    """The variant removes nodes, so it must lose usages and keep the rest."""
    plain = json.loads((DEMO_OUT / "03-assets" / "slice.json").read_text(encoding="utf-8"))
    variant = json.loads(
        (variant_outputs["hide-layers"] / "03-assets" / "slice.json").read_text(encoding="utf-8")
    )
    plain_nodes = {usage["node"] for usage in plain["usages"]}
    variant_nodes = {usage["node"] for usage in variant["usages"]}
    assert variant_nodes < plain_nodes


def test_inject_duplicates_merges_every_clone_into_its_source_resource(variant_outputs):
    """A clone carries the same pixels, so it must not become a second PNG."""
    out = variant_outputs["inject-duplicates"]
    report = json.loads((out / "01-parse" / "stage.json").read_text(encoding="utf-8"))
    slice_payload = json.loads((out / "03-assets" / "slice.json").read_text(encoding="utf-8"))
    dedup_payload = json.loads((out / "03-assets" / "dedup.json").read_text(encoding="utf-8"))
    assert report["duplicate_sources"], "the variant is expected to clone something here"

    usages = {usage["node"]: usage["resource"] for usage in slice_payload["usages"]}
    for clone_id, source_id in report["duplicate_sources"].items():
        assert usages[clone_id] == usages[source_id], clone_id
    groups = {group["resource"]: group for group in dedup_payload["groups"]}
    for clone_id, source_id in report["duplicate_sources"].items():
        group = groups[usages[clone_id]]
        assert {clone_id, source_id} <= set(group["members"])
        assert group["basis"] == dedup.PIXEL_BASIS


def test_a_clone_of_an_exported_image_never_adds_a_resource(tmp_path):
    """The pixel-level half of the same claim, proven without the PSD.

    Two sources sharing an image must land in one resource whichever one is
    scanned first, which is exactly what a duplicate layer produces.
    """
    staged = tmp_path / "stage"
    plain = export.load_stage(DEMO_OUT)
    original = plain[0]
    clone = export.Source(
        node="n000900",
        bbox=original.bbox,
        image=original.image,
        detection=original.detection,
    )
    plan = dedup.plan([original, clone])
    assert plan.stats == {"nodes_considered": 2, "resources_exported": 1, "merged": 1}
    assert len(plan.resources) == 1
    assert len(plan.images) == 1
    assert plan.usages[0].resource == plan.usages[1].resource
    assert record.build_slice_payload(plan)["usages"][1]["node"] == "n000900"

    written = record.write_records(staged, plan)
    assert written == ["slice.json", "dedup.json"]
    payload = json.loads((staged / "slice.json").read_text(encoding="utf-8"))
    assert set(payload["resources"]) == set(plan.resources)
