"""The renderer wrapper and the two baselines (plan v2 P0-5, decision 2)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from psd2ui.uiir import config, diagnostics, document, identity, render

from .conftest import REPO_ROOT


def read_demo():
    psd_path = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"
    from psd_tools import PSDImage

    psd = PSDImage.open(psd_path)
    diags = diagnostics.Diagnostics()
    doc = document.read_document(
        psd,
        path=psd_path,
        project_root=REPO_ROOT,
        diags=diags,
    )
    return doc, diags


def test_a_render_is_byte_identical_between_two_runs(tmp_path: Path) -> None:
    doc, _ = read_demo()
    first = render.render(doc, tmp_path / "a", backend="psd_tools", diags=diagnostics.Diagnostics())
    second = render.render(doc, tmp_path / "b", backend="psd_tools", diags=diagnostics.Diagnostics())
    assert (tmp_path / "a" / render.RENDER_NAME).read_bytes() == (
        tmp_path / "b" / render.RENDER_NAME
    ).read_bytes()
    for uid, layer in first.layers.items():
        assert (tmp_path / "a" / layer.file).read_bytes() == (
            tmp_path / "b" / second.layers[uid].file
        ).read_bytes()


def test_every_kept_pixel_layer_gets_one_picture(tmp_path: Path) -> None:
    doc, _ = read_demo()
    result = render.render(doc, tmp_path, backend="psd_tools", diags=diagnostics.Diagnostics())
    expected = {
        node.uid
        for node in doc.nodes.values()
        if node.kind in {"pixel", "shape", "type", "smartobject"}
    }
    assert set(result.layers) == expected
    for layer in result.layers.values():
        assert (tmp_path / layer.file).exists()


def test_a_missing_photoshop_falls_back_and_says_which_styles_are_lost(tmp_path: Path) -> None:
    doc, _ = read_demo()
    diags = diagnostics.Diagnostics()
    result = render.render(doc, tmp_path, backend="photoshop", diags=diags)
    assert result.backend == "psd_tools"
    fallback = [item for item in diags if item.code == "RENDER_FALLBACK"]
    assert fallback
    assert "DropShadow" in fallback[0].detail["lost_styles"]


def test_each_effect_layer_gets_its_own_fallback_warning(tmp_path: Path) -> None:
    doc, _ = read_demo()
    diags = diagnostics.Diagnostics()
    render.render(doc, tmp_path, backend="psd_tools", diags=diags)
    warned = {item.where for item in diags if item.code == "RENDER_FALLBACK"}
    shadow = next(node.uid for node in doc.nodes.values() if node.name == "Shadow")
    assert shadow in warned


def test_baseline_a_passes_against_itself(tmp_path: Path) -> None:
    doc, _ = read_demo()
    first = render.render(doc, tmp_path / "a", backend="psd_tools", diags=diagnostics.Diagnostics())
    second = render.render(doc, tmp_path / "b", backend="psd_tools", diags=diagnostics.Diagnostics())
    verdict = render.compare_same_backend(first.directory, second)
    assert verdict["passed"] is True
    assert verdict["offenders"] == []


def test_baseline_a_names_every_offending_layer(tmp_path: Path) -> None:
    doc, _ = read_demo()
    baseline = render.render(
        doc, tmp_path / "a", backend="psd_tools", diags=diagnostics.Diagnostics()
    )
    current = render.render(
        doc, tmp_path / "b", backend="psd_tools", diags=diagnostics.Diagnostics()
    )
    victim_uid, victim = sorted(current.layers.items())[0]
    path = current.directory / victim.file
    with Image.open(path) as image:
        array = np.asarray(image.convert("RGBA")).copy()
    array[:] = 255
    Image.fromarray(array, mode="RGBA").save(path, format="PNG", compress_level=9)

    verdict = render.compare_same_backend(baseline.directory, current)
    assert verdict["passed"] is False
    assert [item["uid"] for item in verdict["offenders"]] == [victim_uid]


def test_baseline_a_treats_a_missing_layer_as_structural(tmp_path: Path) -> None:
    doc, _ = read_demo()
    baseline = render.render(
        doc, tmp_path / "a", backend="psd_tools", diags=diagnostics.Diagnostics()
    )
    current = render.render(
        doc, tmp_path / "b", backend="psd_tools", diags=diagnostics.Diagnostics()
    )
    missing_uid, missing = sorted(current.layers.items())[0]
    (current.directory / missing.file).unlink()
    verdict = render.compare_same_backend(baseline.directory, current)
    assert verdict["passed"] is False
    assert verdict["missing_layers"] == [identity.item_id("render", missing_uid)]


def test_baseline_b_ranks_drift_and_never_blocks(tmp_path: Path) -> None:
    doc, _ = read_demo()
    photoshop = render.render(
        doc, tmp_path / "ps", backend="psd_tools", diags=diagnostics.Diagnostics()
    )
    current = render.render(
        doc, tmp_path / "ours", backend="psd_tools", diags=diagnostics.Diagnostics()
    )
    uid, layer = sorted(current.layers.items())[0]
    path = current.directory / layer.file
    with Image.open(path) as image:
        array = np.asarray(image.convert("RGBA")).copy()
    array[:] = 0
    Image.fromarray(array, mode="RGBA").save(path, format="PNG", compress_level=9)

    report = render.compare_backends(photoshop.directory, current)
    assert report["schema"] == "psd2ui.baseline-b/1"
    assert report["ranking"][0]["uid"] == uid
    assert report["ranking"][0]["drift"] > 0
    assert json.dumps(report)  # serialisable, report only


def test_the_project_config_has_no_library_root() -> None:
    settings = config.ProjectConfig(root=REPO_ROOT)
    assert "library_root" not in settings.payload()

def test_a_render_records_the_document_merged_picture(tmp_path: Path) -> None:
    """The merged picture costs nothing, so every render can carry it."""
    doc, _ = read_demo()
    result = render.render(doc, tmp_path, backend="psd_tools", diags=diagnostics.Diagnostics())
    assert result.reference is not None
    assert (tmp_path / "reference.png").exists()
    payload = json.loads((tmp_path / render.RENDER_NAME).read_text(encoding="utf-8"))
    assert payload["reference"]["source"] == "psd_preview"
    assert payload["reference"]["file"] == "reference.png"
    assert tuple(payload["reference"]["size"]) == doc.size

def test_a_document_saved_without_a_preview_records_no_reference(
    tmp_path: Path, monkeypatch
) -> None:
    """No stored merge means no whole-screen truth -- stated, not substituted."""
    doc, _ = read_demo()
    from psd_tools.constants import Resource

    doc.psd.image_resources.get_data(Resource.VERSION_INFO).has_composite = False
    result = render.render(doc, tmp_path, backend="psd_tools", diags=diagnostics.Diagnostics())
    assert result.reference is None
    assert not (tmp_path / "reference.png").exists()
    payload = json.loads((tmp_path / render.RENDER_NAME).read_text(encoding="utf-8"))
    assert payload["reference"] is None
    assert payload["layers"]

def test_a_style_psd_tools_does_paint_is_not_reported_as_lost(tmp_path: Path) -> None:
    """GradientOverlay is painted; reporting it as lost is a false warning.

    The list has to be measured, not guessed: `layer.numpy()` shows one flat
    colour for a gradient layer, so the painted version is only visible in
    `layer.composite()`.
    """
    import numpy as np

    from psd2ui.uiir import smartobjects

    doc, _ = read_demo()
    gradient = next(
        node
        for node in doc.nodes.values()
        if "GradientOverlay" in node.effects and node.visible and node.layer is not None
    )
    assert "GradientOverlay" in smartobjects.SUPPORTED_EFFECTS
    composed = np.asarray(gradient.layer.composite().convert("RGB"), dtype=np.uint8)
    alpha = np.asarray(gradient.layer.composite().convert("RGBA"))[..., 3] > 8
    assert alpha.any()
    assert composed[alpha].std(axis=0).max() > 4, "the gradient is painted, not flat"

    diags = diagnostics.Diagnostics()
    render.render(doc, tmp_path, backend="psd_tools", diags=diags)
    warned = {item.where for item in diags if item.code == "RENDER_FALLBACK"}
    assert gradient.uid not in warned
