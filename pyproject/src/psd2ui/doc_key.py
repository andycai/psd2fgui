"""The name a document's products are filed under (design contractual: batch).

One build writes into a shared destination -- the FairyGUI project's package
folder -- so every document needs a name that is unique, stable and safe as a
single path segment.
Deriving it from the source path is what makes a batch run reproducible: the
same PSD keeps the same folder no matter what order the documents are built in.

Two considerations decide the shape:

* A batch may hold a thousand documents on a case-insensitive filesystem, so the
  name has to be safe as a directory -- no separators, no leading dot, no ``..``.
* The documents in this repository are named in Chinese.  Transliterating would
  invent a spelling and make two different documents collide after folding, so a
  name that is not already segment-safe is replaced by a content-free key that is
  at least unique and deterministic.  Renaming the PSD to an ASCII name is what
  turns the folder into something a person can read; the tool does not guess.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

#: What a directory name may be: one visible segment of unreserved characters.
_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")

#: Prefix of a derived key, so it cannot collide with a document literally named
#: ``doc``.
DERIVED_PREFIX = "doc-"

_DIGEST_LENGTH = 8


def is_segment_safe(stem: str) -> bool:
    """Whether *stem* can be used as a single directory name unchanged."""
    return bool(_SEGMENT.fullmatch(stem))


def derived_key(stem: str) -> str:
    """A deterministic ASCII key for a stem that is not segment-safe.

    Content-free on purpose: the key exists so the folder is unique, not so it
    means something.  A rename of the PSD changes it, which is correct -- the
    products are filed by document name and a rename is a new document until the
    manifest's hash-based rename detection says otherwise.
    """
    digest = hashlib.sha256(stem.encode("utf-8")).hexdigest()[:_DIGEST_LENGTH]
    return DERIVED_PREFIX + digest


def doc_key(psd_path: str | Path, *, project_root: str | Path | None = None) -> str:
    """The folder name a document's products are filed under.

    *project_root* is accepted so a caller can pass the same root the manifest
    uses for its document keys; the name itself only depends on the file stem,
    because that is what a folder can be named after.  The mapping from key to
    source path is recorded in the run report, so a derived key is never the only
    record of which document it belongs to.
    """
    stem = Path(psd_path).stem
    if not stem:
        raise ValueError(f"{psd_path!r} has no file name to file its products under")
    if is_segment_safe(stem):
        return stem
    return derived_key(stem)
