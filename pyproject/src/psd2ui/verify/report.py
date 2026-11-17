"""The end-to-end acceptance report (contract 3, T-03/T-04).

The report has the two items that survive with one target.  One is decided by
running the thing it describes: the FairyGUI package is assembled -- its entry
resolves and every component it names was written -- out of the semantic layer's
own record.  The other, opening the FairyGUI project, cannot be decided by any
script: the editor has no unattended mode.  It is therefore reported as manual
and stays pending until a human writes that confirmation into the closure
record the FairyGUI generator already keeps.  Nothing here reads an automatic
signal for it, because a green report nobody verified is worse than an orange
one that says so.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psd2ui.ir import serialize
from psd2ui.verify import assembly

REPORT_NAME = "acceptance.json"
REPORT_SCHEMA = "psd2ui.acceptance/2"

FGUI_STAGE = "06-fgui"
CLOSURE_NAME = "closure.json"

AUTOMATED = "automated"
MANUAL = "manual"

PASSED = "passed"
FAILED = "failed"
PENDING = "pending"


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


def verdict_status(verdict: Any) -> str:
    """The status a verdict carries, whether it is a bare status or a record.

    screen-assembly returns a record with its per-target backends; a bare status
    is what an item that has nothing more to say returns.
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
    fgui_project: str | Path,
    targets: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Decide every automated item that applies to this run.

    *targets* is the set of deliverables the run produced; an item that judges a
    target which was not built is not evaluated at all, because its product does
    not exist.  None means every item.  An item whose check raises is failed,
    not dropped.

    The screen-assembly item reports one record carrying each target's verdict.
    Nothing is decided for the manual item: it is absent from the result, which
    is how :func:`write_report` keeps it off the automated path entirely.
    """
    out = Path(out_dir)
    selected = tuple(targets) if targets is not None else None
    checks = {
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
    return serialize.dump_json({"schema": REPORT_SCHEMA, "items": items}, out / REPORT_NAME)
