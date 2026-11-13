#!/usr/bin/env python3
"""Measure how long each pipeline stage takes, so "it is slow" becomes a number.

There was no baseline at all: the only performance knowledge was anecdote ("assets
takes about 30 seconds").  Without a repeatable measurement an optimisation cannot
be judged -- and two candidates were rejected on evidence once this existed (see
the notes below), which is exactly what a baseline is for.

What it measures, per document: opening and walking the PSD, rasterising the
pixels, the dedup decision, and the IR asset slice.  Each is timed separately
because they scale differently: walking is proportional to layer count, and
rasterising is proportional to pixel area times how many layers need a composite
(a vector shape or a styled layer cannot be read from its own planes).

Rules it follows, each because measurement taught it:

* **median of several runs, not one.**  Repeated runs of the same document on the
  same machine varied between 19s and 56s depending on what the OS had cached.
  A single number would have hidden that, and any optimisation judged against a
  single number would have been judged against noise.
* **a fresh process per document.**  psd-tools caches decoded image data on the
  document object, so timing two documents in one process measures the second one
  partly from the first one's state.
* **no thresholds and no exit code for slowness.**  This is a baseline, not a
  gate: a threshold picked today would fail on a slower machine tomorrow and teach
  people to ignore it.  The caller compares whatever numbers they care about.

Two optimisations were measured.  One was kept, one rejected -- and the kept one
was nearly missed, which is itself the argument for this script existing:

* **kept: caching each node's RGBA bitmap.**  Every pixel layer's pixels were
  rasterised three times -- once for the colour record, once for the feature
  record, once for the asset export.  On psd/风系养成排行榜.psd that made 363
  rasterisations for 141 nodes.  Since a vector shape or a styled layer rasterises
  through the composite, those duplicates were multiplying the most expensive path:
  the document went from **56.1s to 19.8s** and psd/副本入口1.psd from **71.3s to
  24.3s** (measured with this script, same machine).

  An earlier attempt at this was read as "no gain" because it compared a run that
  timed only the asset export against a run that timed all three consumers.  The
  numbers were from different workloads.  That is the failure this script prevents
  by measuring every stage separately and always the same way.

  The cost is memory: the cache holds 146 MB of bitmaps for the largest document
  and peak RSS reaches 595 MB / 1.44 GB for the two real screens.

* **rejected: ``composite(apply_icc=False)``.**  It saves about 6% and is wrong:
  against each document's own merged picture it moves mean |ΔRGB| from 1.4-1.9 to
  39.4, with 70-77% of pixels off by more than 32.  The ICC conversion is what makes
  the render match the design, so the seconds are not for sale.

Usage (from the repository root)::

    uv run --project pyproject python scripts/check_performance.py
    uv run --project pyproject python scripts/check_performance.py --runs 5 --json
    uv run --project pyproject python scripts/check_performance.py art/screens/ugui-demo.psd

Exit codes: 0 the measurement ran, 1 a document failed, 2 a usage problem.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DOG = Path("pyproject")

SCHEMA = "psd2ui.performance/1"

#: The default corpus: the real documents under art/screens/, in a stable order.  A single
#: sample would measure one shape of document (50 layers, no vector shapes) and
#: generalise wrongly: the two slowest documents here are 2-3x the layer count and
#: carry the composites that dominate.
DEFAULT_CORPUS = ("art/screens/ugui-demo.psd",)

#: Per-document measurement, run in its own interpreter.
_CHILD = r'''
import json, sys, time
from pathlib import Path

psd_path, project_root = sys.argv[1], Path(sys.argv[2])

def timed(fn):
    started = time.perf_counter()
    value = fn()
    return value, time.perf_counter() - started

from psd_tools import PSDImage
from psd2ui.parse import reader, pixels
from psd2ui.assets import dedup, export

psd, t_open = timed(lambda: PSDImage.open(psd_path))
tree, t_walk = timed(lambda: reader.read_layers(psd))
sources, t_pixels = timed(lambda: export.collect_sources(tree))
_colors, t_colors = timed(lambda: pixels.extract_colors(tree))
_features, t_features = timed(lambda: pixels.extract_features(tree))
plan, t_dedup = timed(lambda: dedup.plan(sources))

print(json.dumps({
  "layers": len(tree.nodes),
  "resources": len(plan.resources),
  "open": t_open,
  "walk": t_walk,
  "pixels": t_pixels,
  "colors": t_colors,
  "features": t_features,
  "dedup": t_dedup,
  "total": t_open + t_walk + t_pixels + t_colors + t_features + t_dedup,
}))
'''


def measure_one(path: Path, runs: int) -> dict:
    """Median of *runs* in fresh processes, because a single run is noise."""
    samples: list[dict] = []
    for _ in range(runs):
        completed = subprocess.run(
            [
                "uv",
                "run",
                "--project",
                str(DOG),
                "python",
                "-c",
                _CHILD,
                str(path),
                str(REPO_ROOT),
            ],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
        )
        if completed.returncode != 0:
            raise ValueError(
                f"{path}: measurement failed: {(completed.stderr or '').strip()[-300:]}"
            )
        try:
            samples.append(json.loads(completed.stdout))
        except ValueError as error:
            # The child is a program this script wrote, so a non-JSON line means it
            # printed a warning or died after the check above.  Quote it instead of
            # leaving a decoder traceback.
            raise ValueError(
                f"{path}: measurement printed something that is not JSON "
                f"({error}): {(completed.stdout or '').strip()[:200]}"
            ) from error
    keys = samples[0].keys()
    return {
        key: statistics.median(sample[key] for sample in samples) for key in keys
    }


def _row(path: Path, result: dict) -> str:
    return (
        f"{path.name[:26]:28} {result['layers']:5.0f} {result['resources']:5.0f} "
        f"{result['walk']:7.2f} {result['pixels']:8.2f} {result['colors']:7.2f} "
        f"{result['features']:8.2f} {result['dedup']:6.2f} {result['total']:7.2f}"
    )


def _header() -> str:
    return (
        f"{'document':28} {'layer':>5} {'resc':>5} {'walk':>7} {'pixels':>8} "
        f"{'colors':>7} {'features':>8} {'dedup':>6} {'total':>7}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_performance.py",
        description="Measure per-stage pipeline timings, median of several runs.",
    )
    parser.add_argument("psd_paths", nargs="*", metavar="psd-path")
    parser.add_argument(
        "--runs", type=int, default=3, metavar="n", help="runs per document (default 3)"
    )
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument(
        "--all", action="store_true", help="measure every document under art/screens/"
    )
    args = parser.parse_args(argv)

    if args.runs < 1:
        print("check_performance.py: --runs must be at least 1", file=sys.stderr)
        return 2

    if args.psd_paths:
        documents = [Path(item) for item in args.psd_paths]
    elif args.all:
        documents = sorted(Path("art/screens").glob("*.psd"))
    else:
        documents = [Path(item) for item in DEFAULT_CORPUS]
    missing = [item for item in documents if not item.is_file()]
    if missing:
        print(
            "check_performance.py: no such document: " + ", ".join(str(item) for item in missing),
            file=sys.stderr,
        )
        return 2

    results: dict[str, dict] = {}
    if not args.json:
        print(_header())
    for document in documents:
        try:
            result = measure_one(document, args.runs)
        except ValueError as error:
            print(f"check_performance.py: {error}", file=sys.stderr)
            return 1
        results[str(document)] = result
        if not args.json:
            print(_row(document, result))

    if args.json:
        print(
            json.dumps(
                {
                    "schema": SCHEMA,
                    "runs": args.runs,
                    "documents": results,
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
