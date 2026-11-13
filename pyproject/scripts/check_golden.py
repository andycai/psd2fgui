#!/usr/bin/env python3
"""Run the golden criterion: annotated naming versus scrambled naming (AC-3).

Usage:
    uv run --project pyproject python pyproject/scripts/check_golden.py <output-dir>

<output-dir> must already hold the 01-parse stage.  The script classifies it
twice into throwaway directories -- once with --mode suffix on the original
names, once with --mode auto --scramble-names -- and compares the two
component trees on type, children and bbox, node by node.  Evidence and
confidence are expected to differ and are never compared.  The display-name
fields name, layer and derived are excluded too: the two modes necessarily
produce different names, so comparing them would fail the criterion by
construction (design contract 6).

Exit codes: 0 when the trees agree, 1 when they differ, 2 on a usage problem.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

from psd2ui.classify import base, report
from psd2ui.commands.classify import run_classify

#: The fields contract 6 pins.  evidence and confidence are deliberately absent,
#: as are name, layer and derived: they are annotation, not decisions.
COMPARED_FIELDS = ("type", "children", "bbox")

BASELINE_MODE = "suffix"
CANDIDATE_MODE = "auto"


def compare_trees(baseline: Mapping[str, Any], candidate: Mapping[str, Any]) -> list[str]:
    """Return the differences between two component trees, in node order."""
    problems: list[str] = []
    baseline_nodes = baseline["nodes"]
    candidate_nodes = candidate["nodes"]
    for node_id in sorted(set(baseline_nodes) | set(candidate_nodes)):
        if node_id not in baseline_nodes:
            problems.append(f"{node_id}: only in the automatic tree")
            continue
        if node_id not in candidate_nodes:
            problems.append(f"{node_id}: missing from the automatic tree")
            continue
        for field in COMPARED_FIELDS:
            left = baseline_nodes[node_id][field]
            right = candidate_nodes[node_id][field]
            if left != right:
                problems.append(f"{node_id}: {field} differs: {left!r} != {right!r}")
    if list(baseline.get("root", ())) != list(candidate.get("root", ())):
        problems.append(
            f"root differs: {list(baseline.get('root', ()))!r} != "
            f"{list(candidate.get('root', ()))!r}"
        )
    return problems


def run_mode(reference: Path, destination: Path, *, mode: str, scramble_names: bool) -> Path:
    """Classify the reference IR again into *destination*; return the tree path."""
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copytree(reference / base.PARSE_STAGE, destination / base.PARSE_STAGE)
    exit_code = run_classify(destination, mode=mode, scramble_names=scramble_names)
    if exit_code != 0:
        raise SystemExit(
            f"golden check: classify --mode {mode} failed with exit code {exit_code}"
        )
    return destination / base.STAGE / report.TREE_NAME


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "out_dir",
        metavar="output-dir",
        help=f"directory holding {base.PARSE_STAGE}",
    )
    args = parser.parse_args(argv)

    reference = Path(args.out_dir).resolve()
    if not (reference / base.PARSE_STAGE).is_dir():
        print(
            f"golden check: {reference} has no {base.PARSE_STAGE}; run the parse stage first",
            file=sys.stderr,
        )
        return 2

    with tempfile.TemporaryDirectory(prefix="psd2ui-golden-") as temporary:
        root = Path(temporary)
        baseline_path = run_mode(
            reference, root / BASELINE_MODE, mode=BASELINE_MODE, scramble_names=False
        )
        candidate_path = run_mode(
            reference, root / CANDIDATE_MODE, mode=CANDIDATE_MODE, scramble_names=True
        )
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        candidate = json.loads(candidate_path.read_text(encoding="utf-8"))

    problems = compare_trees(baseline, candidate)
    if problems:
        print(f"golden check: 不一致 ({len(problems)} problem(s))", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    print(
        "golden check: 一致 "
        f"({len(baseline['nodes'])} nodes identical on {'/'.join(COMPARED_FIELDS)})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
