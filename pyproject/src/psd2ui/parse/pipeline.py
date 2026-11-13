"""End-to-end wiring of the parse stage (design contract 1 and 6, REQ-1/REQ-6).

The pipeline is the only place that knows the stage directory layout and the
order in which the extraction modules run.  Each module answers one question
about the document; this file writes their answers down.  The psd_tools import
resolves from the interpreter in pyproject/.venv (see pyrightconfig.json).
"""

from __future__ import annotations

import hashlib
import os
import sys
import time
from pathlib import Path
from typing import Any

from psd_tools import PSDImage

from psd2ui import manifest, variants
from psd2ui.ir import serialize
from psd2ui.parse import degrade, effects, fonts, pixels, text

STAGE = "01-parse"

ARTIFACTS = (
    "layers.json",
    "text.json",
    "effects.json",
    "colors.json",
    "features.json",
)

_HASH_CHUNK = 65536


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_HASH_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def portable_path(path: Path) -> str:
    """A relative path to the source document, for the stage reports.

    The manifest must never contain an absolute path (design D-3).  A document
    inside the working directory is therefore recorded relative to it; one
    outside it is recorded with the ``..`` segments that lead there, which is
    still not an absolute path and still resolves back.

    Recording only the file name instead was a defect, not a simplification: the
    assets stage resolves the recorded path against the working directory, so a
    document outside it could never be found again.  It went unnoticed because
    every test and every build ran from the repository root with the document
    inside it -- `psd2ui batch /some/design/dir` failed at 03-assets for every
    document (measured).
    """
    resolved = path.resolve()
    root = Path.cwd().resolve()
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError:
        return Path(os.path.relpath(resolved, root)).as_posix()


def _resolve_fonts(stage: variants.Stage, psd: Any) -> dict[str, fonts.FontResolution]:
    """Resolve every font the document asks for and annotate the text records."""
    requested = fonts.document_fonts(psd)
    for record in stage.text.values():
        resolution = fonts.resolve(record["font"])
        requested.setdefault(fonts.display_name(record["font"]), resolution)
        record["font"] = resolution.font
        record["font_source"] = resolution.source
        if resolution.requested is not None:
            record["requested_font"] = resolution.requested
    return requested


def _payloads(stage: variants.Stage) -> dict[str, dict[str, Any]]:
    return {
        "layers.json": stage.tree.payload,
        "text.json": text.build_payload(stage.text),
        "effects.json": effects.build_payload(stage.effects),
        "colors.json": pixels.build_colors_payload(stage.colors),
        "features.json": pixels.build_features_payload(stage.features),
    }


def run_parse(psd_path: str | Path, out_dir: str | Path, variant_spec: str | None = None) -> int:
    """Parse *psd_path* into *out_dir* and return a process exit code."""
    source = Path(psd_path)
    if not source.is_file():
        print(f"psd2ui parse: no such PSD file: {psd_path}", file=sys.stderr)
        return 1

    started = time.perf_counter()
    psd = PSDImage.open(source)
    stage = variants.Stage.from_psd(psd)
    applied_variants = variants.apply(variant_spec, stage)
    document_fonts = _resolve_fonts(stage, psd)

    out = Path(out_dir)
    stage_dir = out / STAGE
    for name, payload in _payloads(stage).items():
        serialize.dump_json(payload, stage_dir / name)

    manifest.write_stage(
        out,
        STAGE,
        {
            "status": "ok",
            "input": {"path": portable_path(source), "sha256": _sha256(source)},
            "artifacts": [f"{STAGE}/{name}" for name in ARTIFACTS],
            "missing_fonts": fonts.missing_fonts(document_fonts),
            **degrade.collect(stage.tree),
            # What was done to the IR on purpose.  Without it, every later
            # stage that re-reads the document reads an intended transform as
            # a stale artifact.
            "variants": sorted(applied_variants),
            "duplicate_sources": dict(sorted(stage.duplicate_sources.items())),
        },
    )
    manifest.aggregate(out)
    manifest.write_run(out, {STAGE: time.perf_counter() - started})
    return 0
