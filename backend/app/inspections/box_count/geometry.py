"""Mask geometry shared by body filtering and reliability checks (pure numpy)."""
from __future__ import annotations

import numpy as np

Extent = tuple[int, int, int, int]  # x_min, y_min, x_max, y_max (inclusive pixel indices)


def extent(mask: np.ndarray) -> Extent | None:
    """Inclusive bounding extent of the True pixels, or None for an empty mask."""
    rows, cols = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    if rows.size == 0:
        return None
    return int(cols[0]), int(rows[0]), int(cols[-1]), int(rows[-1])


def touches_border(ext: Extent | None, shape: tuple[int, int], margin: int) -> bool:
    """True when the mask comes within `margin` pixels of the frame edge (frame = array shape)."""
    if ext is None:
        return False
    x0, y0, x1, y1 = ext
    return x0 <= margin or y0 <= margin or x1 >= shape[1] - 1 - margin or y1 >= shape[0] - 1 - margin


def intersection_and_union(a: np.ndarray, ea: Extent, b: np.ndarray, eb: Extent) -> tuple[int, int] | None:
    """(|A and B|, |A or B|) computed on the overlap of the two extents; None if the extents are disjoint.

    Cropping first keeps pairwise checks cheap for dozens of full-frame masks.
    """
    x0, y0 = max(ea[0], eb[0]), max(ea[1], eb[1])
    x1, y1 = min(ea[2], eb[2]), min(ea[3], eb[3])
    if x0 > x1 or y0 > y1:
        return None
    inter = int(np.count_nonzero(a[y0:y1 + 1, x0:x1 + 1] & b[y0:y1 + 1, x0:x1 + 1]))
    union = int(np.count_nonzero(a[ea[1]:ea[3] + 1, ea[0]:ea[2] + 1])
                + np.count_nonzero(b[eb[1]:eb[3] + 1, eb[0]:eb[2] + 1]) - inter)
    return inter, union
