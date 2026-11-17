"""FairyGUI generation driven by the UI IR (plan v2 §8.5, P1).

This package reads the UI IR and writes a FairyGUI project.  The element table,
the description writers and the serialiser it shares with the rest of
:mod:`psd2ui.generate` describe the editor's format, not a second pipeline.

The IR is the only input because it carries what a multi-screen production
needs: stable ids, screens and packages.  A component tree could not express a
screen that reuses a library across documents.
"""
