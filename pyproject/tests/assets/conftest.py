"""Shared fixtures for the assets test suite.

Every fixture is built from the real sample document, so the tests assert the
behaviour the pipeline actually has on the project's own data rather than on a
synthetic stand-in.  The slice and dedup records are the ones the dedup planner
produces for that document; no stage writes them any more, so the fixtures build
the plan directly and hand it to the same record writer.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from psd_tools import PSDImage

from psd2ui.parse import reader

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@pytest.fixture(scope="session")
def demo_psd() -> Iterator[PSDImage]:
    """Read-only view of the sample document."""
    yield PSDImage.open(DEMO_PSD)


@pytest.fixture(scope="session")
def demo_tree(demo_psd: PSDImage) -> reader.LayerTree:
    """The parsed layer tree of the sample document."""
    return reader.read_layers(demo_psd)


@pytest.fixture(scope="session")
def nodes(demo_tree: reader.LayerTree) -> dict[str, dict[str, Any]]:
    """Node records of the sample document, keyed by node id."""
    return {
        node_id: {"name": node.name, "bbox": list(node.bbox)}
        for node_id, node in demo_tree.nodes.items()
    }


def nodes_named(nodes: dict[str, dict[str, Any]], name: str) -> list[str]:
    """Every node id carrying *name*, in document order.

    Two layers of the sample share a name at different sizes, so callers that
    care about a specific one must disambiguate further.
    """
    found = [node_id for node_id, record in nodes.items() if record["name"] == name]
    if not found:
        raise KeyError(name)
    return found


def node_of_size(nodes: dict[str, dict[str, Any]], name: str, width: int, height: int) -> str:
    """The node called *name* whose bounding box is exactly *width* x *height*."""
    for node_id in nodes_named(nodes, name):
        left, top, right, bottom = nodes[node_id]["bbox"]
        if right - left == width and bottom - top == height:
            return node_id
    raise KeyError(f"{name} at {width}x{height}")


def bbox_size(bbox: list[int]) -> tuple[int, int]:
    """Width and height of a [left, top, right, bottom] box."""
    left, top, right, bottom = bbox
    return right - left, bottom - top


def run_assets_stage(out_dir: Path, **options: Any) -> Path:
    """Write the sample document's resources and records into *out_dir*.

    This is what the export does on a real run -- plan the pictures, write one
    PNG per identity, write the two records -- with the document read directly
    instead of through a stage artifact that no longer exists.
    """
    from psd2ui.assets import dedup, export, record

    out_dir.mkdir(parents=True, exist_ok=True)
    tree = reader.read_layers(PSDImage.open(DEMO_PSD))
    decision = dedup.plan(export.collect_sources(tree), **options)
    # Same rule as the production slice: a picture no resource claims any more
    # must not survive from an earlier run.
    images = out_dir / export.IMAGE_DIRNAME
    if images.is_dir():
        for stale in sorted(images.iterdir()):
            if stale.is_file():
                stale.unlink()
    export.write_resource_images(out_dir, decision.images)
    record.write_records(out_dir, decision)
    return out_dir


@pytest.fixture(scope="session")
def staged_demo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The directory holding the sample document's resources and records."""
    return run_assets_stage(tmp_path_factory.mktemp("assets-stage"))


@pytest.fixture(scope="session")
def slice_payload(staged_demo: Path) -> dict[str, Any]:
    return json.loads((staged_demo / "slice.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def dedup_payload(staged_demo: Path) -> dict[str, Any]:
    return json.loads((staged_demo / "dedup.json").read_text(encoding="utf-8"))


def usage_of(slice_payload: dict[str, Any], node_id: str) -> dict[str, Any]:
    """The usage record pointing at *node_id*."""
    for usage in slice_payload["usages"]:
        if usage["node"] == node_id:
            return usage
    raise KeyError(node_id)


def group_of(dedup_payload: dict[str, Any], resource_id: str) -> dict[str, Any]:
    """The dedup group describing *resource_id*."""
    for group in dedup_payload["groups"]:
        if group["resource"] == resource_id:
            return group
    raise KeyError(resource_id)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot_tree(root: Path) -> dict[str, str]:
    """Content hash of every file below *root*, keyed by relative path."""
    return {
        str(path.relative_to(root)): sha256_file(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def png_chunk_types(path: Path) -> list[str]:
    """The chunk type of every chunk in the PNG at *path*, in file order."""
    data = path.read_bytes()
    assert data.startswith(PNG_SIGNATURE), f"{path} is not a PNG"
    types: list[str] = []
    offset = len(PNG_SIGNATURE)
    while offset < len(data):
        length = int.from_bytes(data[offset : offset + 4], "big")
        types.append(data[offset + 4 : offset + 8].decode("ascii"))
        offset += 12 + length
    return types

@pytest.fixture(scope="session")
def sample_slices(demo_tree):
    """Nine-slice detection for every pixel node of the sample document."""
    from psd2ui.assets import export, nineslice

    return {
        node.id: nineslice.detect(export.layer_rgba(node))
        for node in demo_tree.nodes.values()
        if node.kind == "pixel"
    }
