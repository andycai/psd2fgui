"""FairyGUI generation driven by the UI IR (plan v2 §8.5, P1).

The legacy generator (:mod:`psd2ui.generate.fgui`) reads the classifier's
component tree; this package reads the UI IR.  They share the element table, the
description writers and the serialiser, and differ in what they are handed: the
IR carries stable ids, screens and packages, which is what a multi-screen
production needs and what a component tree cannot express.

Two generators exist at once on purpose, not by accident.  The legacy path is the
one the committed artifacts and the acceptance checks were built against, so
switching it off before the IR path has its own coverage would trade a known gap
for an unknown one.  ``psd2ui fgui --engine`` selects between them.
"""
