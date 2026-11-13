"""Optional perceptual hashing (contract 3, plan T-07, REQ-3).

Similarity matching is off by default and is the only part of this stage that can
merge two resources that are not structurally equal.  It is therefore kept behind
an explicit switch, and every merge it causes is labelled `phash` so an auditor
can see that a similarity judgement, not a proof, put the two together.

The hash reads premultiplied RGBA.  A luminance-only hash would call a green panel
and a grey scrollbar identical, because their shape is the same and only their
colour differs -- which is exactly the merge AC-4 forbids.
"""

from __future__ import annotations

import numpy as np
from PIL import Image

#: A pair counts as similar once this share of hash bits agrees.
PHASH_DEFAULT_THRESHOLD = 0.98

#: The luminance grid the difference hash is evaluated on.
HASH_SIDE = 8

ALPHA_SCALE = 255.0

#: Bits per hexadecimal digit, used to turn a digest into a bit count.
BITS_PER_DIGIT = 4


def _signal(image: np.ndarray) -> np.ndarray:
    """Premultiplied RGBA as uint8, so colour and coverage both shape the hash.

    Premultiplying first keeps the hash stable when the colour behind a fully
    transparent pixel changes, and keeping the alpha channel last makes partial
    transparency part of the identity rather than invisible to it.
    """
    rgb = image[..., :3].astype(np.float64)
    alpha = image[..., 3].astype(np.float64)
    premultiplied = rgb * (alpha / ALPHA_SCALE)[..., None]
    return np.dstack([premultiplied, alpha]).astype(np.uint8)


def _row_hex(row: np.ndarray) -> str:
    """One difference row as two hexadecimal digits."""
    return f"{int(''.join('1' if bit else '0' for bit in row), 2):02x}"


def digest(image: np.ndarray) -> str:
    """A difference hash of *image*, independent of its exact size.

    The image is reduced to a 9x8 grid per channel and each sample is compared
    with its right neighbour, which captures gradient direction rather than
    absolute brightness.  Resizing first is what makes the hash size-independent.
    """
    signal = _signal(image)
    rows = []
    for channel in range(signal.shape[2]):
        plane = signal[..., channel]
        small = np.asarray(
            Image.fromarray(plane).resize((HASH_SIDE + 1, HASH_SIDE), Image.BILINEAR)
        )
        rows.append(small[:, 1:] > small[:, :-1])
    return "".join(_row_hex(row) for row in np.concatenate(rows, axis=0))


def _appearance_similarity(left: np.ndarray, right: np.ndarray) -> float:
    """How close two images are in absolute colour and coverage, from 0.0 to 1.0.

    A difference hash compares each sample with its neighbour, so it is invariant
    to any uniform rescaling of colour: a black plate and a grey plate of the same
    shape hash identically.  This term supplies the absolute comparison the hash
    cannot make, which is what keeps differently coloured assets apart.
    """
    size = (HASH_SIDE, HASH_SIDE)
    left_small = _resize(_signal(left), size)
    right_small = _resize(_signal(right), size)
    difference = np.abs(left_small.astype(np.float64) - right_small.astype(np.float64))
    return round(1.0 - float(difference.mean()) / ALPHA_SCALE, 4) + 0.0


def _resize(signal: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    """Every channel of *signal* resampled onto *size*."""
    return np.dstack(
        [np.asarray(Image.fromarray(signal[..., index]).resize(size, Image.BILINEAR))
         for index in range(signal.shape[2])]
    )


def similarity(left: np.ndarray, right: np.ndarray) -> float:
    """How alike two images are, from 0.0 to 1.0.

    Both the gradient structure and the absolute appearance have to agree, so the
    result is the weaker of the two.  Taking the weaker one keeps the threshold
    meaning "similar in every respect" instead of "similar in the one respect this
    hash happens to measure".
    """
    left_digest = digest(left)
    right_digest = digest(right)
    distance = sum(
        bin(int(a, 16) ^ int(b, 16)).count("1")
        for a, b in zip(left_digest, right_digest)
    )
    # The bit count comes from the digest itself, so changing the grid or the
    # channel count can never silently rescale the similarity.
    structural = 1.0 - distance / (len(left_digest) * BITS_PER_DIGIT)
    return round(min(structural, _appearance_similarity(left, right)), 4) + 0.0