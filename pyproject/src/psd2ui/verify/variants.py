"""End-to-end drivers for the four IR-level variants (contract 4, T-05).

A variant is only worth having if it survives the whole pipeline, so each one here
drives a complete build rather than stopping at the stage it perturbs.  Every run
gets its own directory: a variant that overwrote the canonical artifacts would
make the next determinism check report a difference it caused itself.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from psd2ui import pipeline, variants

#: The four variants of contract 4, in the order the contract lists them.
VARIANT_NAMES: tuple[str, ...] = variants.VARIANT_NAMES

TREE_STAGE = "02-classify"
TREE_NAME = "component-tree.json"
DEDUP_STAGE = "03-assets"
DEDUP_NAME = "dedup.json"

#: The target every variant run has to produce.
TARGETS: tuple[str, ...] = ("fgui",)


@dataclass(frozen=True)
class VariantRun:
    """One variant driven through the whole pipeline."""

    name: str
    out_dir: Path
    fgui_project: Path

    def stage(self, stage: str, name: str) -> Any:
        path = self.out_dir / stage / name
        if not path.is_file():
            raise ValueError(f"{self.name}: {stage}/{name} is missing from {self.out_dir}")
        return json.loads(path.read_text(encoding="utf-8"))

    def manifest(self) -> Mapping[str, Any]:
        return json.loads((self.out_dir / "manifest.json").read_text(encoding="utf-8"))

    def products(self) -> Mapping[str, Sequence[str]]:
        """The products this run recorded, per target."""
        return self.manifest()["outputs"]

    @property
    def component_tree(self) -> Mapping[str, Any]:
        return self.stage(TREE_STAGE, TREE_NAME)

    @property
    def dedup(self) -> Mapping[str, Any]:
        return self.stage(DEDUP_STAGE, DEDUP_NAME)


def variant_dir(root: str | Path, name: str) -> Path:
    """The private output directory of one variant run."""
    return Path(root) / name


def run_variant(
    name: str,
    psd_path: str | Path,
    root: str | Path,
    *,
    mode: str = pipeline.DEFAULT_MODE,
    build: Any = pipeline.run_build,
) -> VariantRun:
    """Drive one variant through the whole pipeline and check its target.

    A run that produced no product for the target is reported here rather than
    left for a later assertion: the variant exists to exercise the whole chain.
    """
    out_dir = variant_dir(root, name)
    run = VariantRun(
        name=name,
        out_dir=out_dir,
        fgui_project=out_dir / "fguiproject",
    )
    build(
        psd_path,
        out_dir,
        mode=mode,
        variant=name,
        fgui_project=run.fgui_project,
        # A variant perturbs layer names, and only the classifier's tree can be
        # read after that: the semantic layer refuses a variant outright (see
        # pipeline._ir).  Pinned rather than inferred, so a document that happens
        # to sit under a package directory does not turn the harness red.
        fgui_engine="legacy",
    )
    missing = sorted(target for target in TARGETS if not run.products().get(target))
    if missing:
        raise ValueError(f"{name}: the run produced no product for {', '.join(missing)}")
    return run


def run_all(
    psd_path: str | Path,
    root: str | Path,
    *,
    mode: str = pipeline.DEFAULT_MODE,
    names: Sequence[str] = VARIANT_NAMES,
    build: Any = pipeline.run_build,
) -> list[VariantRun]:
    """Drive every named variant, each into its own directory below *root*."""
    return [run_variant(name, psd_path, root, mode=mode, build=build) for name in names]


def tree_differences(baseline: Mapping[str, Any], candidate: Mapping[str, Any]) -> list[str]:
    """Compare two component trees on the three fields contract 6 pins.

    Evidence and confidence are expected to differ between a named run and a
    scrambled one and are deliberately not compared; this mirrors the golden
    criterion so that the variant measures the same thing it does.
    """
    problems: list[str] = []
    for node_id in sorted(set(baseline["nodes"]) | set(candidate["nodes"])):
        if node_id not in baseline["nodes"]:
            problems.append(f"{node_id}: only in the variant tree")
            continue
        if node_id not in candidate["nodes"]:
            problems.append(f"{node_id}: missing from the variant tree")
            continue
        for field in ("type", "children", "bbox"):
            left = baseline["nodes"][node_id][field]
            right = candidate["nodes"][node_id][field]
            if left != right:
                problems.append(f"{node_id}: {field} differs: {left!r} != {right!r}")
    if list(baseline.get("root", ())) != list(candidate.get("root", ())):
        problems.append("root differs")
    return problems
