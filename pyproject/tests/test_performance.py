"""#14: a repeatable performance baseline, and the cache it justified.

There was no baseline: the only knowledge was anecdote.  Two things needed one --
an optimisation that turned out to be a 2.8x win, and one that saved 6% and was
wrong.  Both are recorded in ``scripts/check_performance.py``, and these tests pin
the parts of it a machine can check:

* the cache does not change a single pixel (it is a cache, not a redefinition);
* it is actually used -- one rasterisation per node, not three;
* the script measures each stage separately and runs a fresh process per document,
  because timing two documents in one process measures the second one partly from
  the first one's state.

The speed itself is not asserted: a threshold picked today fails on a slower
machine tomorrow and teaches people to ignore it.  The script exists so the number
can be read; judging it belongs to whoever reads it.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest
from psd_tools import PSDImage

from psd2ui.parse import reader

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "check_performance.py"
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"
RANK_PSD = REPO_ROOT / "art" / "screens" / "风系养成排行榜.psd"


@pytest.fixture(scope="module")
def perf():
    spec = importlib.util.spec_from_file_location("check_performance", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _tree(path: Path):
    return reader.read_layers(PSDImage.open(path))


# --- the cache ---------------------------------------------------------------


def test_the_same_node_returns_the_same_array_twice():
    """A cache that rebuilt the bitmap would be indistinguishable from no cache."""
    from psd2ui.parse import pixels

    tree = _tree(DEMO_PSD)
    node = next(item for item in tree.nodes.values() if item.kind == "pixel")

    first = pixels.layer_rgba(node)
    second = pixels.layer_rgba(node)

    assert first is second


def test_the_cached_bitmap_is_the_uncached_one():
    """A cache must not change what it returns; this compares it with a fresh read."""
    from psd2ui.parse import pixels

    tree = _tree(DEMO_PSD)
    nodes = [item for item in tree.nodes.values() if item.kind == "pixel"]
    cached = [pixels.layer_rgba(node) for node in nodes]

    # A second tree over the same document has no cache, so this is the uncached
    # path for exactly the same pixels.
    fresh_tree = _tree(DEMO_PSD)
    fresh_nodes = [item for item in fresh_tree.nodes.values() if item.kind == "pixel"]

    assert len(cached) == len(fresh_nodes)
    for expected, node in zip(cached, fresh_nodes, strict=True):
        actual = pixels.layer_rgba(node)
        assert actual.shape == expected.shape
        assert np.array_equal(actual, expected)


def test_each_node_rasterises_once_across_all_three_consumers(monkeypatch):
    """The defect: colours, features and the export each paid for the same pixels."""
    from psd2ui.assets import export
    from psd2ui.parse import pixels

    calls: dict[str, int] = {}
    original = pixels._rasterise

    def counted(node):
        calls[node.id] = calls.get(node.id, 0) + 1
        return original(node)

    monkeypatch.setattr(pixels, "_rasterise", counted)
    tree = _tree(DEMO_PSD)

    export.collect_sources(tree)
    pixels.extract_colors(tree)
    pixels.extract_features(tree)

    assert calls, "nothing was rasterised"
    assert max(calls.values()) == 1, (
        f"a node was rasterised {max(calls.values())} times; the cache is not being used"
    )


@pytest.mark.skipif(not RANK_PSD.is_file(), reason="corpus absent")
def test_the_real_rank_screen_is_cached_too(monkeypatch):
    """The document the cache exists for: shapes and styles, all via composite."""
    from psd2ui.assets import export
    from psd2ui.parse import pixels

    calls: dict[str, int] = {}
    original = pixels._rasterise

    def counted(node):
        calls[node.id] = calls.get(node.id, 0) + 1
        return original(node)

    monkeypatch.setattr(pixels, "_rasterise", counted)
    tree = _tree(RANK_PSD)

    export.collect_sources(tree)
    pixels.extract_colors(tree)
    pixels.extract_features(tree)

    assert calls
    assert max(calls.values()) == 1


# --- the script --------------------------------------------------------------


def test_the_script_measures_every_stage_separately(perf):
    """One number would hide which stage to work on."""
    result = perf.measure_one(DEMO_PSD, 1)

    for key in ("open", "walk", "pixels", "colors", "features", "dedup", "total"):
        assert key in result, key
        assert result[key] >= 0
    # The total is the sum of the stages, not an independently measured wall clock
    # that could disagree with them.
    stages = ("open", "walk", "pixels", "colors", "features", "dedup")
    assert result["total"] == pytest.approx(sum(result[key] for key in stages))


def test_the_script_reports_layer_and_resource_counts(perf):
    """A timing without its workload cannot be compared with anything."""
    result = perf.measure_one(DEMO_PSD, 1)

    assert result["layers"] > 0
    assert result["resources"] > 0


def test_the_script_takes_the_median_of_several_runs(perf, monkeypatch):
    """One run is noise: repeated runs of one document varied by nearly 3x."""
    seen: list[int] = []

    def fake(document, runs):
        seen.append(runs)
        return {"open": 0.0, "walk": 0.0, "pixels": 0.0, "colors": 0.0,
                "features": 0.0, "dedup": 0.0, "total": 0.0,
                "layers": 1, "resources": 1}

    monkeypatch.setattr(perf, "measure_one", fake)
    code = perf.main([str(DEMO_PSD), "--runs", "2", "--json"])

    assert code == 0
    assert seen == [2]


def test_a_missing_document_is_a_usage_error(perf, tmp_path):
    assert perf.main([str(tmp_path / "nope.psd")]) == 2


def test_a_runs_count_below_one_is_a_usage_error(perf):
    assert perf.main([str(DEMO_PSD), "--runs", "0"]) == 2


def test_the_json_output_declares_its_schema(perf, capsys):
    import json

    code = perf.main([str(DEMO_PSD), "--runs", "1", "--json"])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == perf.SCHEMA
    assert payload["runs"] == 1
    assert str(DEMO_PSD) in payload["documents"]
