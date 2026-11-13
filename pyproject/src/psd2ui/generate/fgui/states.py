"""The state-to-controller-page rule, shared by both generators.

A button's artwork is not one picture: the PSD carries a picture per state, each
shown only while the button is in that state.  The editor expresses that with a
controller page set plus a ``gearDisplay`` per artwork, and the mapping from a
marker-language state to a page number is a fixed fact about the editor:

===========  =====
state        page
===========  =====
up           0
down         1
over         2
selected     3
disabled     4
===========  =====

``selected`` is the marker language's name for the editor's ``selectedOver`` page,
which is why the numbering is not the order the marker table lists.

The first four pages are what the recorded editor samples declare; page 4 is the
marker language's ``disabled`` state, which those samples never carry.  It is
still a page rather than nothing: an artwork for a state with no page gets no
``gearDisplay`` at all, so the editor draws it on every page -- measured, an
opaque ``@disabled`` plate covered the button in all four states.  A page nobody
switches to is invisible; an artwork nobody gates is always visible.

Two generators produce buttons -- the legacy one from the classifier's tree and
the IR one from ``uiir.json`` -- and a second copy of this rule would let a button
built by one of them show the wrong picture in a state.  The rule lives here and
both import it.

The fallback is part of the rule, not a convenience: a state with no artwork of
its own shows the ``up`` artwork, except a missing ``selected``, which shows the
``down`` artwork when one exists.  That is what the official psd2fgui does with a
PSD that carries only some of the four state pictures, and a button that computed
it differently would flicker to a blank plate when pressed.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

#: The marker-language state each controller page is the artwork for.
STATE_PAGES: dict[str, int] = {
    "up": 0,
    "down": 1,
    "over": 2,
    "selected": 3,
    "disabled": 4,
}

#: The pages of the button controller, as the editor writes them.  The first four
#: are the recorded sample's; ``4,disabled`` is the page this rule needs for the
#: marker language's fifth state (see the module docstring).
BUTTON_PAGES = "0,up,1,down,2,over,3,selectedOver,4,disabled"


def gear_pages(own_states: Iterable[str], present_states: Iterable[str]) -> str | None:
    """The controller pages an artwork shows on, or None when it is stateless."""
    present = set(present_states)
    pages = {STATE_PAGES[state] for state in own_states if state in STATE_PAGES}
    for missing in STATE_PAGES:
        if missing in present:
            continue
        target = "down" if missing == "selected" and "down" in present else "up"
        if target in own_states:
            pages.add(STATE_PAGES[missing])
    return ",".join(str(page) for page in sorted(pages)) or None


def states_present(states_by_artwork: Sequence[Sequence[str]]) -> set[str]:
    """The states any artwork of one component covers.

    A component's controller pages cover the union of its artworks' states: a
    page no artwork declares would show nothing when the button enters it.
    """
    return {
        state
        for states in states_by_artwork
        for state in states
        if state in STATE_PAGES
    }
