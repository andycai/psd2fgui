"""The zero-naming marker language (plan v2 §4.2).

Markers live at the *end* of a layer name and are the only syntax the pipeline
recognises.  They are written by the panel, never typed by an artist, so the
parser has to be forgiving in one direction and strict in the other:

* only the tail is scanned -- ``等级#1`` and ``icon@2x`` are ordinary names;
* only lower-case codes from the whitelist are markers -- ``#Btn`` is a name and
  ``#bnt`` is a *reported* typo, because a silently ignored marker makes the
  artist believe a button was declared when it was not.

The grammar as implemented (the plan's §4.2 grammar plus the two shapes the
implementation has to accept, marked "扩展"):

```ebnf
marker := "#" code [ "=" value ]
code   := 1*("a".."z")                ; 小写，且在闭集内（没有数字 code）
value  := 1*(ALPHA_DIGIT / "," / "_" / "-" / ".")
suffix := 1*(" " (marker / state / page))
state  := "@" ( "up"|"down"|"over"|"selected"|"disabled" )
page   := "@page:" 1*(ALPHA_DIGIT / "_")
ext    := name state                    ; 扩展：状态可紧贴名字（bg@down，§7.4 的写法）
ext    := name page                     ; 扩展：页名同样可紧贴（bg@page:pressed）
ext    := name marker                   ; 扩展：标记同样可紧贴（按钮#btn）
unknown := "#" 2*(ALPHA) [ "=" value ]  ; 疑似拼错的标记；纯数字/纯十六进制不算
```

``unknown`` 的判据是「看起来像一个标记而不是颜色或序号」：与某个 code 只差一次编辑
（换位算一次）或只差大小写的会被报出来，``#done``、``#1``、``#FF00AA`` 留在名字里且不报警告。
只按「以 # 开头」报警会让「等级#1」「tag#done」这类名字被反复误报，读者随后忽略整个码。
删除的 code 不报：``#grid``/``#9`` 已经没有效果，唯一能给的行动建议是删掉一个不起作用的
词，那只是噪音。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

SCHEMA = "psd2ui.markers/1"

#: Codes the parser accepts (§4.2 table).  The value says whether the code takes
#: an ``=`` value; a code that does not take one but carries one is not a marker.
#: ``#comp`` marks a *group* as a component of its own: structure the artist
#: builds once and places many times.  It says nothing about a smart object -- a
#: lone object's component comes from a role marker, from sharing its uid, or
#: from the library index (2.4.9), and restoring that reading would make one file
#: describe a component again.
MARKER_CODES: dict[str, bool] = {
    "screen": False,
    "lib": False,
    "comp": False,
    #: ``#group`` keeps the group in the product as an *advanced* group.  A plain
    #: group is editor-only structure and is written away (2.4.16), so this is the
    #: one marker that decides a grouping layer survives.
    "group": False,
    "item": False,
    "btn": False,
    "toggle": False,
    "list": False,
    "scroll": False,
    "input": False,
    "combo": False,
    "slider": False,
    "loader": False,
    "movie": False,
    "keep": False,
    "pin": True,
    "slot": True,
    "override": True,
}

#: Two markers of these families on one layer are a contradiction, not a draw.
#:
#: ``#comp`` is deliberately absent: it says "this group is an object of its own",
#: which a role marker already implies, so the two are redundant together rather
#: than contradictory -- the panel offers ``#comp`` beside the type codes, and a
#: component root may also be a button.
TYPE_FAMILY = frozenset(
    {
        "btn",
        "toggle",
        "list",
        "scroll",
        "input",
        "combo",
        "slider",
        "loader",
        "movie",
        # Not a type of its own -- an item template *is* a button -- but two of
        # these on one layer contradict each other the same way, and silently
        # ignoring the second would leave the artist believing it took effect.
        "item",
        # `#group` says this layer stays a group in the product, which contradicts
        # every marker that makes it a control or a component of its own.
        "group",
    }
)

STATES = frozenset({"up", "down", "over", "selected", "disabled"})

#: Retired codes and what replaced them.  A code listed here is *reported* when a
#: name still carries it, because the artist believed it did something.
#:
#: ``#grid``/``#9`` are not here on purpose: they were removed once nine-slice
#: detection stopped needing a marker (the border comes from the pixels now), so
#: a name still carrying one is correct as it stands and reporting it would ask
#: the artist to delete a token whose removal changes nothing.
#:
#: Empty today: ``#comp`` was here while a group's component-ness was decided by
#: document position alone, and it is a marker again (see :data:`MARKER_CODES`).
RETIRED_CODES: dict[str, str] = {}

_STATE_ORDER = ("up", "over", "down", "selected", "disabled")

_MARKER = re.compile(r"#([a-z0-9]+)(?:=([A-Za-z0-9,_\-.]+))?$")
_PAGE = re.compile(r"@page:([A-Za-z0-9_]+)$")
_STATE = re.compile(r"@([a-z]+)$")
_UNKNOWN = re.compile(r"#([A-Za-z0-9]+)(?:=[A-Za-z0-9,_\-.]+)?$")
_HEX = re.compile(r"[0-9A-Fa-f]{3,8}")
#: A state may be glued to the name (``bg@down``) or written as its own token;
#: §7.4 uses the glued form for button states.
_GLUED_STATE = re.compile(r"@(up|down|over|selected|disabled)$")
_GLUED_PAGE = re.compile(r"@page:([A-Za-z0-9_]+)$")
#: One edit -- a transposition counting once -- is what separates a typo from a
#: name.  Two edits is a word, and warning about words makes the code ignorable.
_MAX_TYPO_DISTANCE = 1
#: Shorter bodies are not compared at all: a one- or two-character token is two
#: edits away from being a different token, so ``tag#a``/``tag#in`` would be
#: reported for every short code in the whitelist.  Every real code is longer.
_MIN_TYPO_LENGTH = 3


@dataclass
class Parsed:
    """A layer name split into its human part, its states and its markers."""

    name: str
    base: str
    states: list[str] = field(default_factory=list)
    markers: dict[str, str] = field(default_factory=dict)
    pages: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)

    def has(self, code: str) -> bool:
        return code in self.markers

    def payload(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "base": self.base,
            "states": list(self.states),
            "markers": dict(self.markers),
            "pages": list(self.pages),
            "unknown": list(self.unknown),
            "duplicates": list(self.duplicates),
        }


_PIN_VALUE = re.compile(r"[01],[01],[01],[01]")
_VALUE_REQUIRED = {"slot", "override"}


def _edit_distance(left: str, right: str) -> int:
    """Optimal-string-alignment distance; a transposition costs one edit."""
    rows = [[0] * (len(right) + 1) for _ in range(len(left) + 1)]
    for i in range(len(left) + 1):
        rows[i][0] = i
    for j in range(len(right) + 1):
        rows[0][j] = j
    for i in range(1, len(left) + 1):
        for j in range(1, len(right) + 1):
            cost = 0 if left[i - 1] == right[j - 1] else 1
            rows[i][j] = min(
                rows[i - 1][j] + 1, rows[i][j - 1] + 1, rows[i - 1][j - 1] + cost
            )
            if i > 1 and j > 1 and left[i - 1] == right[j - 2] and left[i - 2] == right[j - 1]:
                rows[i][j] = min(rows[i][j], rows[i - 2][j - 2] + 1)
    return rows[len(left)][len(right)]


def _is_near_miss(body: str) -> bool:
    """Whether *body* is at most one edit away from a whitelisted code."""
    lowered = body.lower()
    if len(lowered) < _MIN_TYPO_LENGTH:
        return False
    return any(
        not code.isdigit() and _edit_distance(lowered, code) <= _MAX_TYPO_DISTANCE
        for code in MARKER_CODES
    )


def _looks_like_a_typo(token: str) -> bool:
    """Whether *token* is a mistyped marker rather than ``#1`` or ``#FF00AA``.

    A colour or an ordinal in a name is not evidence of a mistake, and reporting
    it would train the artist to ignore ``UNKNOWN_MARKER``.  Neither is a word
    that is not close to any code: only a near miss is reported.
    """
    match = _UNKNOWN.match(token)
    if match is None:
        return False
    body = match.group(1)
    if body in RETIRED_CODES:
        return True
    if body.isdigit() or _HEX.fullmatch(body):
        return False
    if not any(character.isalpha() for character in body):
        return False
    return _is_near_miss(body)


def _is_marker(token: str) -> bool:
    match = _MARKER.match(token)
    if match is None:
        return False
    code, value = match.group(1), match.group(2)
    if code not in MARKER_CODES:
        return False
    if code == "pin":
        return value is not None and _PIN_VALUE.fullmatch(value) is not None
    if code in _VALUE_REQUIRED:
        return bool(value)
    return value is None


def _glued_marker(token: str) -> int | None:
    """Index where a marker glued to the end of *token* starts, or None.

    The panel composes ``名字#btn`` without a separator, so the reader accepts
    it: requiring a space only makes the marker inert in exactly the place it is
    written.  No code is numeric, so there is nothing to disambiguate against an
    ordinal in a name.
    """
    index = token.rfind("#")
    if index <= 0:
        return None
    return index if _is_marker(token[index:]) else None


def _glued_typo(token: str) -> str | None:
    """The trailing ``#word`` when it is a mistyped marker glued to the name."""
    index = token.rfind("#")
    if index <= 0:
        return None
    suffix = token[index:]
    return suffix if _looks_like_a_typo(suffix) else None


def _state(token: str) -> str | None:
    match = _STATE.match(token)
    if match is None or match.group(1) not in STATES:
        return None
    return match.group(1)


def parse(name: str) -> Parsed:
    """Split *name* into its human part and its trailing markers."""
    parts = name.split(" ")
    tail: list[str] = []
    unknown: list[str] = []
    while parts:
        token = parts[-1]
        if _is_marker(token) or _PAGE.match(token) or _state(token):
            tail.insert(0, parts.pop())
            continue
        glued_state = _GLUED_STATE.search(token)
        if glued_state is not None:
            parts[-1] = token[: glued_state.start()]
            tail.insert(0, glued_state.group(0))
            continue
        glued_page = _GLUED_PAGE.search(token)
        if glued_page is not None:
            parts[-1] = token[: glued_page.start()]
            tail.insert(0, glued_page.group(0))
            continue
        cut = _glued_marker(token)
        if cut is not None:
            parts[-1] = token[:cut]
            tail.insert(0, token[cut:])
            continue
        glued_typo = _glued_typo(token)
        if glued_typo is not None:
            unknown.append(glued_typo)
            break
        if _looks_like_a_typo(token):
            # Kept inside the display name on purpose: a typo must remain
            # visible instead of being swallowed by the parser.
            unknown.append(token)
        break

    parsed = Parsed(name=name, base=" ".join(parts), unknown=unknown)
    for token in tail:
        _consume(parsed, token)
    parsed.states = sorted(parsed.states, key=_STATE_ORDER.index)
    return parsed


def _consume(parsed: Parsed, token: str) -> None:
    page = _PAGE.match(token)
    if page is not None:
        if page.group(1) not in parsed.pages:
            parsed.pages.append(page.group(1))
        return
    match = _MARKER.match(token)
    if match is not None:
        code, value = match.group(1), match.group(2)
        if code in parsed.markers:
            parsed.duplicates.append(code)
            return
        parsed.markers[code] = value or ""
        return
    state = _state(token)
    if state is not None and state not in parsed.states:
        parsed.states.append(state)


def type_family(parsed: Parsed) -> set[str]:
    """The type-family markers present on *parsed* (used for conflicts)."""
    return {code for code in parsed.markers if code in TYPE_FAMILY}


def conflicts(parsed: Parsed) -> bool:
    """True when *parsed* carries two contradictory type markers (§4.2)."""
    families = type_family(parsed)
    # #toggle is a button with a check state, so the pair is not a contradiction.
    if families == {"btn", "toggle"}:
        return False
    # `#comp` is deliberately outside TYPE_FAMILY -- it says nothing a role marker
    # contradicts -- but it and `#group` answer the same question oppositely: one
    # says this group is described on its own, the other says it stays a group in
    # the product.
    if "comp" in parsed.markers and "group" in parsed.markers:
        return True
    return len(families) > 1


def pin(parsed: Parsed) -> tuple[bool, bool, bool, bool] | None:
    """Decode ``#pin=l,t,r,b`` into four flags, or None when absent/invalid."""
    value = parsed.markers.get("pin")
    if not value:
        return None
    parts = value.split(",")
    if len(parts) != 4 or any(part not in {"0", "1"} for part in parts):
        return None
    return tuple(part == "1" for part in parts)  # type: ignore[return-value]


def build_payload(records: Mapping[str, Parsed]) -> dict[str, Any]:
    """Wrap parsed names into the on-disk markers artifact."""
    return {
        "schema": SCHEMA,
        "layers": {key: record.payload() for key, record in sorted(records.items())},
    }
