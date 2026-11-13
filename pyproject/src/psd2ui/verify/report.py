"""The end-to-end acceptance report (contract 3, T-03/T-04).

The report has exactly the five items that survive with one target.  Four of
them are decided by running the thing they describe -- the parse output against
the document, the assets record against itself, the two classify modes against
each other, the FairyGUI entry against its component files.  The fifth, opening
the FairyGUI project, cannot be decided by any script: the editor has no
unattended mode.  It is therefore reported as manual and stays pending until a
human writes that confirmation into the closure record the FairyGUI generator
already keeps.  Nothing here reads an automatic signal for it, because a green
report nobody verified is worse than an orange one that says so.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psd2ui.ir import serialize
from psd2ui.verify import assembly

REPORT_NAME = "acceptance.json"
REPORT_SCHEMA = "psd2ui.acceptance/2"

FGUI_STAGE = "06-fgui"
CLOSURE_NAME = "closure.json"

CLASSIFY_STAGE = "02-classify"
PARSE_STAGE = "01-parse"
ASSETS_STAGE = "03-assets"
TREE_NAME = "component-tree.json"

AUTOMATED = "automated"
MANUAL = "manual"

PASSED = "passed"
FAILED = "failed"
PENDING = "pending"

#: Written instead of the report when the items do not apply to the
#: products of this run.  A separate file rather than a status inside the report:
#: the two describe different things, and a reader who opens one must not be able
#: to mistake it for the other (design D-6).
NOT_APPLICABLE_NAME = "acceptance-not-applicable.json"
NOT_APPLICABLE_SCHEMA = "psd2ui.acceptance-not-applicable/1"
NOT_EVALUATED = "not-evaluated"

REPO_ROOT = Path(__file__).resolve().parents[4]

#: The checker that lives outside the package.  It is run rather than
#: reimplemented: it already owns the criterion it enforces.
# The checker lives in pyproject/ beside the package that drives it.
GOLDEN_CHECK = Path("pyproject") / "scripts" / "check_golden.py"

#: Generous, because the classify gate re-runs two classifications.
CHECK_TIMEOUT_SECONDS = 1800

#: Every artifact the parse stage must have written.
PARSE_FILES = ("layers.json", "text.json", "effects.json", "colors.json", "features.json")


@dataclass(frozen=True)
class Item:
    """One acceptance item: what it is called, who can decide it, and of what.

    *requires* names the targets whose products the item judges.  An empty tuple
    means the item judges artifacts every pipeline writes, so it applies to
    every run; anything else applies only when those targets were built.  A
    partial pipeline therefore reports fewer items rather than reporting the ones
    it never produced as passed -- or as pending, which would read as "not
    decided yet" for a product that does not exist.
    """

    id: str
    method: str
    requires: tuple[str, ...] = ()


ITEMS: tuple[Item, ...] = (
    Item("parse-fidelity", AUTOMATED),
    Item("dual-mode-consistency", AUTOMATED),
    Item("asset-dedup", AUTOMATED),
    Item("screen-assembly", AUTOMATED),
    Item("fgui-open", MANUAL, ("fgui",)),
)


def items_for(targets: Iterable[str] | None = None) -> tuple[Item, ...]:
    """The items that apply to a run of *targets*; None means every item."""
    if targets is None:
        return ITEMS
    selected = frozenset(targets)
    return tuple(item for item in ITEMS if set(item.requires) <= selected)


def editor_confirmed(closure_path: Path) -> bool:
    """Whether a human has confirmed that the FairyGUI project opens.

    Only a literal true counts.  A missing file, a malformed one, or a truthy
    substitute is not a human opening the editor and must not be read as one.
    """
    try:
        payload = json.loads(Path(closure_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(payload, Mapping) and payload.get("verified") is True


def _read(out_dir: Path, stage: str, name: str) -> Any:
    path = out_dir / stage / name
    if not path.is_file():
        raise ValueError(f"{stage}/{name} is missing from {out_dir}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        # A stage artifact this report cannot parse is a failed item with a
        # reason, not a traceback from the JSON decoder.
        raise ValueError(f"{stage}/{name} in {out_dir} is unreadable: {error}") from error


def visible_layers(document: Any) -> list[Any]:
    """The document's layers as the parser is contracted to keep them.

    A hidden layer contributes nothing, and a hidden group takes its whole
    subtree with it, so counting the raw descendants of the document would
    disagree with any document that hides one.
    """
    kept: list[Any] = []

    def walk(layers: Any) -> None:
        for layer in layers:
            if not layer.visible:
                continue
            kept.append(layer)
            if layer.is_group():
                walk(iter(layer))

    walk(iter(document))
    return kept


def check_parse_fidelity(out_dir: Path, psd_path: Path) -> None:
    """The parse output must describe the document it was made from.

    The document is the authority here: the layer inventory and the canvas come
    from the PSD itself rather than from a recorded snapshot, so a layer the
    parser drops or invents fails this item instead of matching a stale
    expectation.
    """
    from psd_tools import PSDImage

    from psd2ui.parse import degrade

    payloads = {name: _read(out_dir, PARSE_STAGE, name) for name in PARSE_FILES}
    for name, payload in payloads.items():
        if not isinstance(payload, Mapping) or not payload.get("schema"):
            raise ValueError(f"{PARSE_STAGE}/{name} carries no schema")

    document = PSDImage.open(psd_path)
    layers = payloads["layers.json"]
    nodes = layers["nodes"]
    texts = payloads["text.json"]["layers"]

    kept = visible_layers(document)
    # Names repeat in real documents, so the comparison is over the multiset.
    expected_names = sorted(layer.name for layer in kept)
    actual_names = sorted(node["name"] for node in nodes.values())
    if actual_names != expected_names:
        missing = sorted(set(expected_names) - set(actual_names))
        extra = sorted(set(actual_names) - set(expected_names))
        raise ValueError(
            f"the IR does not match the document: {len(actual_names)} nodes for "
            f"{len(expected_names)} visible layers (missing {missing}, unexpected {extra})"
        )

    # A layer the parser must rasterise is reported as a pixel node, so it is not
    # expected to carry a text record.
    expected_text = sum(
        1
        for layer in kept
        if layer.kind == "type" and degrade.detect(layer) is None
    )
    if len(texts) != expected_text:
        raise ValueError(
            f"the document has {expected_text} text layers, the IR has {len(texts)}"
        )
    canvas = layers["canvas"]
    if (canvas["width"], canvas["height"]) != (document.width, document.height):
        raise ValueError(
            f"the canvas is {canvas['width']}x{canvas['height']}, the document is "
            f"{document.width}x{document.height}"
        )
    text_nodes = {node_id for node_id, node in nodes.items() if node["kind"] == "type"}
    if set(texts) != text_nodes:
        raise ValueError("the text records do not cover the text layers of the document")


def check_dual_mode(out_dir: Path, repo_root: Path = REPO_ROOT) -> None:
    """Run the golden criterion: auto mode must not depend on layer naming."""
    _run(
        repo_root,
        [
            "uv",
            "run",
            "--project",
            str(repo_root / "pyproject"),
            "python",
            str(GOLDEN_CHECK),
            str(out_dir),
        ],
        "golden check",
    )


def check_asset_dedup(out_dir: Path) -> None:
    """The dedup record must actually merge, and the slice must reuse the merge."""
    dedup = _read(out_dir, ASSETS_STAGE, "dedup.json")
    groups = dedup["groups"]
    stats = dedup["stats"]
    if not groups:
        raise ValueError("the dedup record has no groups")

    resources = [group["resource"] for group in groups]
    if len(resources) != len(set(resources)):
        raise ValueError("one resource is claimed by more than one dedup group")
    merged = [group for group in groups if len(group["members"]) > 1]
    if not merged:
        raise ValueError("no two images were merged, so dedup never engaged")
    # `merged` counts the images that were absorbed, one per redundant copy: a
    # group of three members accounts for two.  Reading it as "how many groups
    # merged" would be right only while every group happens to hold exactly two.
    absorbed = sum(len(group["members"]) - 1 for group in groups)
    if stats["merged"] != absorbed:
        raise ValueError(
            f"the record claims {stats['merged']} merged images but its groups absorb "
            f"{absorbed}"
        )
    if stats["nodes_considered"] - stats["resources_exported"] != absorbed:
        raise ValueError(
            f"{stats['nodes_considered']} images were considered and "
            f"{stats['resources_exported']} exported, which accounts for "
            f"{stats['nodes_considered'] - stats['resources_exported']} merges, "
            f"but the groups absorb {absorbed}"
        )
    if stats["resources_exported"] != len(groups):
        raise ValueError(
            f"the record claims {stats['resources_exported']} resources but lists "
            f"{len(groups)}"
        )

    slice_record = _read(out_dir, ASSETS_STAGE, "slice.json")
    usages = slice_record["usages"]
    unknown = sorted({usage["resource"] for usage in usages} - set(resources))
    if unknown:
        raise ValueError(f"slice usages name resources with no record: {unknown}")
    if not any(
        sum(1 for usage in usages if usage["resource"] == resource) > 1
        for resource in {usage["resource"] for usage in usages}
    ):
        raise ValueError("no resource is shared by two usages, so nothing was deduplicated")
    if not any(usage["stretch_mode"] == "nine_slice" for usage in usages):
        raise ValueError("no usage is stretched as a nine-slice")
    if not any(record["border"] for record in slice_record["resources"].values()):
        raise ValueError("no resource carries nine-slice borders")


def _run(repo_root: Path, argv: Sequence[str], label: str) -> None:
    """Run a checker from the repository root and fail on a non-zero exit.

    The checker's own stderr is carried into the error.  Reporting only an exit
    code leaves the reader with "something failed" and no way to tell what, and
    the checkers already say exactly what they found -- a failed visibility check
    names the node whose slider-fill is missing.
    """
    # Output is captured rather than inherited so a failure can quote the
    # checker's own reason, then echoed so a passing run reads the same as before.
    completed = subprocess.run(
        list(argv),
        cwd=repo_root,
        check=False,
        timeout=CHECK_TIMEOUT_SECONDS,
        capture_output=True,
        text=True,
    )
    for stream in (completed.stdout, completed.stderr):
        if stream:
            print(stream, end="" if stream.endswith("\n") else "\n")
    if completed.returncode != 0:
        detail = " ".join(
            line.strip()
            for line in (completed.stderr or "").splitlines()
            if line.strip() and line.startswith("FAIL")
        ) or " ".join((completed.stderr or "").split())
        suffix = f": {detail}" if detail else ""
        raise ValueError(
            f"the {label} failed with exit code {completed.returncode}{suffix}"
        )


def verdict_status(verdict: Any) -> str:
    """The status a verdict carries, whether it is a bare status or a record.

    screen-assembly returns a record with its per-target backends; every other
    automated item returns the status on its own.
    """
    if isinstance(verdict, Mapping):
        return str(verdict.get("status", PENDING))
    return str(verdict)


def screen_assembly_failure(detail: str) -> dict[str, Any]:
    """The screen-assembly record when the check could not run at all.

    Contract 3 makes the backends array part of this item's shape, so even a
    wholesale failure keeps one entry per target rather than dropping the field.
    """
    return {
        "status": FAILED,
        "backends": [
            {"backend": backend, "status": FAILED, "entry": "", "detail": detail}
            for backend in assembly.BACKENDS
        ],
    }


def screen_assembly_verdict(
    backends: Mapping[str, Mapping[str, str]]
) -> dict[str, Any]:
    """Fold the per-target results into the one item FRD AC-3 names.

    The item passes only when every target does, but the targets' own verdicts
    stay in the record so a failure names the target it came from rather than
    collapsing into one unattributable "failed".
    """
    records: list[dict[str, Any]] = []
    for backend, result in backends.items():
        record: dict[str, Any] = {
            "backend": backend,
            "status": result["status"],
            "entry": result["entry"],
        }
        if result.get("detail"):
            record["detail"] = result["detail"]
        records.append(record)
    status = PASSED if all(record["status"] == PASSED for record in records) else FAILED
    return {"status": status, "backends": records}


def evaluate(
    *,
    out_dir: str | Path,
    psd_path: str | Path,
    fgui_project: str | Path,
    repo_root: Path = REPO_ROOT,
    targets: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Decide every automated item that applies to this run.

    *targets* is the set of deliverables the run produced; an item that judges a
    target which was not built is not evaluated at all, because its product does
    not exist.  None means every item.  An item whose check raises is failed,
    not dropped.

    The screen-assembly item reports one record carrying each target's verdict;
    the others report a bare status.  Nothing is decided for the manual item: it
    is absent from the result, which is how :func:`write_report` keeps it off the
    automated path entirely.
    """
    out = Path(out_dir)
    selected = tuple(targets) if targets is not None else None
    checks = {
        "parse-fidelity": lambda: check_parse_fidelity(out, Path(psd_path)),
        "dual-mode-consistency": lambda: check_dual_mode(out, repo_root),
        "asset-dedup": lambda: check_asset_dedup(out),
        "screen-assembly": lambda: assembly.check_screen_assembly(
            out,
            Path(fgui_project),
            targets=selected,
        ),
    }

    verdicts: dict[str, Any] = {}
    for item in items_for(selected):
        if item.method != AUTOMATED:
            continue
        try:
            outcome = checks[item.id]()
        except Exception as error:  # noqa: BLE001 - any failure is a failed item
            print(f"acceptance: {item.id} failed: {error}")
            verdicts[item.id] = (
                screen_assembly_failure(str(error))
                if item.id == "screen-assembly"
                else FAILED
            )
        else:
            verdicts[item.id] = (
                screen_assembly_verdict(outcome)
                if item.id == "screen-assembly"
                else PASSED
            )
    return verdicts


def write_report(
    out_dir: str | Path,
    verdicts: Mapping[str, Any],
    closure: Mapping[str, Any] | bool,
    *,
    targets: Iterable[str] | None = None,
) -> Path:
    """Write the report for this run's targets and return its path.

    *verdicts* carries the automated decisions and is never consulted for the
    manual item; *closure* is either the parsed FairyGUI closure record or a
    boolean saying whether a human confirmed it.  A verdict that carries its
    per-target backends is written out with them; every other item keeps the
    shape it has always had.

    *targets* narrows the item list to the deliverables this run produced: an
    item about a target that was not built describes a product nobody made, so
    it is omitted rather than reported pending.  None keeps the full report.
    """
    if isinstance(closure, bool):
        confirmed = closure
    else:
        confirmed = isinstance(closure, Mapping) and closure.get("verified") is True

    items: list[dict[str, Any]] = []
    for item in items_for(targets):
        verdict: Any = None
        if item.method == MANUAL:
            status = PASSED if confirmed else PENDING
        else:
            verdict = verdicts.get(item.id)
            status = PENDING if verdict is None else verdict_status(verdict)
        record: dict[str, Any] = {
            "id": item.id,
            "method": item.method,
            "status": status,
        }
        if isinstance(verdict, Mapping) and "backends" in verdict:
            record["backends"] = list(verdict["backends"])
        items.append(record)

    out = Path(out_dir)
    # A canonical run and a variant run describe the same directory, so the one
    # marker that does not belong to this run is removed rather than left behind
    # to be read as its verdict.
    (out / NOT_APPLICABLE_NAME).unlink(missing_ok=True)
    return serialize.dump_json({"schema": REPORT_SCHEMA, "items": items}, out / REPORT_NAME)


def not_applicable_reason(variant: str) -> str:
    """Why the canonical items cannot be decided from a variant product."""
    return (
        f"this run applied the variant {variant!r}, which deliberately departs "
        f"from the source document; the canonical items describe a canonical "
        f"product and cannot be decided from a variant one. The products of this "
        f"run were checked by the variant-specific assertions in tests/e2e/"
        f"test_variants.py instead, not by these items."
    )


def write_not_applicable(out_dir: str | Path, variant: str) -> Path:
    """Record that the canonical items were not evaluated, and why.

    Every item is listed with the status `not-evaluated`: neither omitted (which
    would let a reader assume the checks ran) nor marked passed (which would let
    a variant product pass for a canonical one).  Design D-6 requires both.
    """
    out = Path(out_dir)
    (out / REPORT_NAME).unlink(missing_ok=True)
    payload = {
        "schema": NOT_APPLICABLE_SCHEMA,
        "variant": variant,
        "reason": not_applicable_reason(variant),
        "items": [
            {"id": item.id, "method": item.method, "status": NOT_EVALUATED}
            for item in ITEMS
        ],
    }
    return serialize.dump_json(payload, out / NOT_APPLICABLE_NAME)
