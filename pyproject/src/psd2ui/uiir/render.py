"""Renderer wrapper and the two baseline comparisons (plan v2 §9.4, decision 2).

Two independent claims have to stay separate, because a single gate would mix
them and then either be red forever or lose all discriminating power:

* **baseline A** asks "did this change make an existing screen worse?" and
  compares the *same* backend against its own previous output.  It blocks.
* **baseline B** asks "how far apart are Photoshop and psd-tools?" and only
  ranks per-layer drift for a human.  It never blocks, because §1.3 measured
  that the backends are not equivalent (the styles listed in
  ``smartobjects.SUPPORTED_EFFECTS`` are the ones psd-tools paints; the rest are
  not painted at all).

A backend that cannot be used is reported, not silently substituted: without
Photoshop every render is a ``RENDER_FALLBACK`` that lists the styles that
renderer drops.
"""

from __future__ import annotations

import shutil
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from psd2ui.ir import serialize
from psd2ui.manifest import sha256_file
from psd2ui.uiir import diagnostics, fidelity, identity, smartobjects

PSD_TOOLS = "psd_tools"
PHOTOSHOP = "photoshop"

RENDER_SCHEMA = "psd2ui.render/1"
RENDER_NAME = "render.json"
LAYER_DIR = "layers"

#: Imported rather than redefined: one PNG compression level for the artifact
#: directory, so the layer pictures and the reference cannot drift apart.
PNG_COMPRESS_LEVEL = fidelity.PNG_COMPRESS_LEVEL
#: §9.4 baseline A: at most 0.1% of pixels may differ.
DEFAULT_TOLERANCE = 0.001

#: Patterns relative to the applications directory.  They keep the two-level
#: layout Photoshop uses, which a ``Path(...).name`` round-trip would flatten.
PHOTOSHOP_GLOBS = (
    "Adobe Photoshop*/Adobe Photoshop*.app",
    "Adobe Photoshop *.app",
)


@dataclass
class RenderedLayer:
    """One exported layer picture plus the reason it may not match Photoshop."""

    uid: str
    file: str
    sha256: str
    lost_styles: list[str] = field(default_factory=list)

    def payload(self) -> dict[str, Any]:
        record: dict[str, Any] = {"file": self.file, "sha256": self.sha256}
        if self.lost_styles:
            record["lost_styles"] = list(self.lost_styles)
        return record


@dataclass
class RenderResult:
    backend: str
    directory: Path
    layers: dict[str, RenderedLayer]
    #: The merged picture Photoshop stored, when the file has one.  ``None`` says
    #: the document was saved without a preview, so whole-screen truth is absent
    #: rather than guessed from the layer pictures.
    reference: fidelity.Reference | None = None

    def payload(self) -> dict[str, Any]:
        return {
            "schema": RENDER_SCHEMA,
            "backend": self.backend,
            "reference": None if self.reference is None else self.reference.payload(),
            "layers": {uid: layer.payload() for uid, layer in sorted(self.layers.items())},
        }


def photoshop_available() -> bool:
    """Whether a real Photoshop bundle is installed on this machine."""
    return any(
        candidate.is_dir()
        for pattern in PHOTOSHOP_GLOBS
        for candidate in Path("/Applications").glob(pattern)
    )


def _layer_png(node: Any, path: Path) -> None:
    """Rasterise one layer with psd-tools' composite interface, deterministically."""
    image = node.layer.composite()
    if image is None:
        image = node.layer.topil()
    if image is None:
        array = np.zeros((1, 1, 4), dtype=np.uint8)
    else:
        array = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    # Rebuild the image from the array: psd-tools attaches the document's ICC
    # profile to the layer picture, and that profile is read lazily, so saving
    # the converted image directly produces different bytes on the first run.
    Image.fromarray(array).save(path, format="PNG", compress_level=PNG_COMPRESS_LEVEL)


def render(
    document: Any,
    out_dir: str | Path,
    *,
    backend: str,
    diags: diagnostics.Diagnostics,
    tolerance: float = DEFAULT_TOLERANCE,
    picture: Any = None,
) -> RenderResult:
    """Export one PNG per kept layer and record every style the backend drops.

    ``picture`` is the already-decoded merged picture when the caller has it: the
    same decode served the availability check and the export, and doing it a third
    time cost a quarter of a comparison run.
    """
    directory = Path(out_dir)
    layer_dir = directory / LAYER_DIR
    if layer_dir.is_dir():
        try:
            shutil.rmtree(layer_dir)
        except OSError as error:
            raise ValueError(f"无法清理上一轮的图层图片：{layer_dir}（{error}）") from error
    layer_dir.mkdir(parents=True, exist_ok=True)

    actual = PSD_TOOLS
    if backend == PHOTOSHOP:
        # P0 has no Photoshop driver yet: every picture below comes from
        # psd-tools whatever was requested.  Recording "photoshop" because the
        # application happens to be installed would mislabel the pixels.
        # The list of dropped styles is derived, not written into the sentence: a
        # hardcoded "gradient overlays are not painted" contradicted the measured
        # whitelist as soon as that whitelist was corrected.
        reason = (
            "本机没有 Photoshop，已回退到 psd-tools；部分图层样式不会画出（见 lost_styles）"
            if not photoshop_available()
            else "P0 尚未实现 Photoshop 导出，已用 psd-tools 渲染；部分图层样式不会画出（见 lost_styles）"
        )
        diags.warning(
            "RENDER_FALLBACK",
            reason,
            document.doc_key,
            requested=backend,
            used=PSD_TOOLS,
            lost_styles=sorted(
                {
                    effect
                    for node in document.nodes.values()
                    for effect in node.effects
                    if effect not in smartobjects.SUPPORTED_EFFECTS
                }
            ),
        )

    kept = [
        node
        for node in document.nodes.values()
        if node.layer is not None and node.kind in {"pixel", "shape", "type", "smartobject"}
    ]
    # The same allocator as the IR: a bare item_id would let two layers share one
    # PNG name and silently overwrite each other's picture.
    names = identity.assign_item_ids("render", [node.uid for node in kept])

    layers: dict[str, RenderedLayer] = {}
    for node in kept:
        lost = [effect for effect in node.effects if effect not in smartobjects.SUPPORTED_EFFECTS]
        if lost:
            diags.warning(
                "RENDER_FALLBACK",
                "该图层的样式 psd-tools 不绘制：" + "、".join(lost),
                node.uid,
                lost_styles=lost,
            )
        name = f"layer_{names[node.uid]}.png"
        target = layer_dir / name
        _layer_png(node, target)
        layers[node.uid] = RenderedLayer(
            uid=node.uid,
            file=f"{LAYER_DIR}/{name}",
            sha256=file_hash(target),
            lost_styles=lost,
        )

    # A document without a psd-tools object has no merged picture either.  That is
    # the same fact `reference: null` already carries, so it is reported, not
    # raised.
    reference = fidelity.export_reference(document.psd, directory, picture=picture)
    if reference is None:
        # Silence here would make "this run has no whole-screen truth" visible only
        # to someone who opens render.json; a CI log would read as a clean run.
        cause = (
            "没有 psd-tools 文档对象"
            if document.psd is None
            else "没有合并预览图（Photoshop 存盘时未开启“最大兼容”）"
        )
        print(
            f"提示：{document.doc_key} {cause}，本轮没有整屏真值",
            file=sys.stderr,
        )
    result = RenderResult(
        backend=actual, directory=directory, layers=layers, reference=reference
    )
    serialize.dump_json(result.payload(), directory / RENDER_NAME)
    return result


def file_hash(path: Path) -> str:
    """Hash of the file bytes, named separately to keep call sites readable."""
    return sha256_file(path)


def _relative_to_current(base: Path, current: RenderResult) -> str:
    """The baseline location as recorded in a report, never as a bare absolute path."""
    try:
        return base.resolve().relative_to(current.directory.resolve().parent).as_posix()
    except ValueError:
        return base.name


def _diff_ratio(left: Path, right: Path) -> float:
    """Fraction of pixels whose RGBA differs at all, or 1.0 when sizes differ."""
    with Image.open(left) as a, Image.open(right) as b:
        first = np.asarray(a.convert("RGBA"), dtype=np.uint8)
        second = np.asarray(b.convert("RGBA"), dtype=np.uint8)
    if first.shape != second.shape:
        return 1.0
    return float(np.any(first != second, axis=2).mean())


def compare_same_backend(
    baseline: str | Path,
    current: RenderResult,
    *,
    tolerance: float = DEFAULT_TOLERANCE,
) -> dict[str, Any]:
    """Baseline A: the blocking regression gate (§9.4).

    Layers present on only one side are structural changes and fail outright;
    the report names every offending layer instead of only the worst one, so the
    person reading it does not have to bisect by hand.
    """
    base = Path(baseline)
    base_layers = {
        path.stem.removeprefix("layer_"): path for path in (base / LAYER_DIR).glob("layer_*.png")
    } if (base / LAYER_DIR).exists() else {}
    current_by_short = {
        path.stem.removeprefix("layer_"): (uid, layer)
        for uid, layer in current.layers.items()
        for path in [current.directory / layer.file]
    }
    missing = sorted(set(base_layers) - set(current_by_short))
    added = sorted(set(current_by_short) - set(base_layers))
    offenders: list[dict[str, Any]] = []
    for short in sorted(set(base_layers) & set(current_by_short)):
        uid, layer = current_by_short[short]
        current_file = current.directory / layer.file
        if not current_file.exists():
            # A recorded picture that is not on disk is a structural difference,
            # not a pixel difference: it must be reported under its own name.
            missing.append(short)
            continue
        ratio = _diff_ratio(base_layers[short], current_file)
        if ratio > tolerance:
            offenders.append({"uid": uid, "diff": round(ratio, 6)})
    missing.sort()
    offenders.sort(key=lambda item: (-item["diff"], item["uid"]))
    passed = not missing and not added and not offenders
    return {
        "schema": "psd2ui.baseline-a/1",
        "baseline": _relative_to_current(base, current),
        "backend": current.backend,
        "tolerance": tolerance,
        "passed": passed,
        "missing_layers": missing,
        "added_layers": added,
        "offenders": offenders,
        "checked": len(set(base_layers) & set(current_by_short)),
    }


def compare_backends(
    photoshop: str | Path, current: RenderResult
) -> dict[str, Any]:
    """Baseline B: a per-layer drift ranking, never a gate (§9.4)."""
    base = Path(photoshop)
    base_layers = {
        path.stem.removeprefix("layer_"): path for path in (base / LAYER_DIR).glob("layer_*.png")
    }
    current_by_short = {
        path.stem.removeprefix("layer_"): (uid, layer)
        for uid, layer in current.layers.items()
        for path in [current.directory / layer.file]
    }
    ranking: list[dict[str, Any]] = []
    for short in sorted(set(base_layers) & set(current_by_short)):
        uid, layer = current_by_short[short]
        ratio = _diff_ratio(base_layers[short], current.directory / layer.file)
        ranking.append({"uid": uid, "drift": round(ratio, 6)})
    ranking.sort(key=lambda item: (-item["drift"], item["uid"]))
    lost = sorted(
        {style for layer in current.layers.values() for style in layer.lost_styles}
    )
    return {
        "schema": "psd2ui.baseline-b/1",
        "photoshop": _relative_to_current(base, current),
        "backend": current.backend,
        "ranking": ranking,
        "lost_styles": lost,
        "unmatched": sorted(
            set(base_layers) ^ set(current_by_short)
        ),
    }


def compare_files(
    left: Iterable[Path], right: Iterable[Path]
) -> Mapping[str, float]:
    """Convenience helper for tests: pairwise diff ratios by file name."""
    left_by_name = {path.name: path for path in left}
    right_by_name = {path.name: path for path in right}
    return {
        name: _diff_ratio(left_by_name[name], right_by_name[name])
        for name in sorted(set(left_by_name) & set(right_by_name))
    }
