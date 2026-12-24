"""Box selection and body filtering: pure functions over segmenter instances (geometry on masks).

Filter order for each capacitor_body instance (plan.md "Pipeline and data flow", step 5):
  below ambiguous floor -> dropped (not returned)
  centroid outside the box mask -> excluded `outside_box`
  mask IoU above `dedupe_mask_iou` with a higher-scored kept instance -> excluded `duplicate`
  smaller than `body_min_area_frac` of the box -> excluded `too_small`
  aspect ratio / solidity beyond the wire limits -> excluded `wire_like`
  score >= accept -> counted, otherwise -> ambiguous
Bodies are returned in input order. Bounding boxes are never used to decide overlap; masks are.
"""
from __future__ import annotations

import cv2
import numpy as np

from app.inspections.box_count.config import BoxThresholds
from app.inspections.box_count.geometry import Extent, extent, intersection_and_union, touches_border
from app.inspections.box_count.models import (
    CAPACITOR_BODY,
    PACKING_BOX,
    Body,
    BoxRegion,
    Instance,
)


def select_box(instances: list[Instance], thresholds: BoxThresholds) -> BoxRegion | None:
    """Best-scoring packing_box at or above box_min_score, or None."""
    candidates = [i for i in instances
                  if i.cls == PACKING_BOX and i.score >= thresholds.detection.box_min_score
                  and i.mask.any()]
    if not candidates:
        return None
    best = max(candidates, key=lambda i: i.score)
    margin = thresholds.reliability.edge_margin_px
    return BoxRegion(mask=best.mask, score=float(best.score),
                     touches_border=touches_border(extent(best.mask), best.mask.shape, margin))


def _shape_metrics(mask: np.ndarray, ext: Extent) -> tuple[float, float]:
    """(aspect_ratio, solidity). aspect = long / short side of the min-area rectangle;
    solidity = contour area / convex-hull area."""
    x0, y0, x1, y1 = ext
    crop = np.ascontiguousarray(mask[y0:y1 + 1, x0:x1 + 1]).astype(np.uint8)
    contours, _ = cv2.findContours(crop, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return 1.0, 0.0
    points = np.vstack(contours)
    (_, _), (w, h), _ = cv2.minAreaRect(points)
    aspect = max(w, h) / max(min(w, h), 1.0)
    hull_area = cv2.contourArea(cv2.convexHull(points))
    solidity = min(1.0, sum(cv2.contourArea(c) for c in contours) / hull_area) if hull_area > 0 else 0.0
    return float(aspect), float(solidity)


def build_bodies(instances: list[Instance], box: BoxRegion, thresholds: BoxThresholds) -> list[Body]:
    det, wire = thresholds.detection, thresholds.wire_filter
    margin = thresholds.reliability.edge_margin_px
    box_area = int(np.count_nonzero(box.mask))
    shape = box.mask.shape

    # (input index, instance, extent) for body instances at or above the ambiguous floor
    candidates = [(n, i, extent(i.mask)) for n, i in enumerate(instances)
                  if i.cls == CAPACITOR_BODY and i.score >= det.instance_ambiguous_floor]

    metrics: dict[int, tuple[float, float]] = {}

    def shape_of(n, inst, ext) -> tuple[float, float]:
        if n not in metrics:
            metrics[n] = _shape_metrics(inst.mask, ext)
        return metrics[n]

    def make(n, inst, ext, status, reason=None) -> Body:
        if ext is None:
            return Body(inst, 0, 1.0, 0.0, False, status, reason)
        aspect, solidity = shape_of(n, inst, ext)
        return Body(inst, int(np.count_nonzero(inst.mask)), aspect, solidity,
                    touches_border(ext, inst.mask.shape, margin), status, reason)

    reasons: dict[int, str] = {}
    alive: list[tuple[int, Instance, Extent]] = []
    for n, inst, ext in candidates:
        if ext is None:
            reasons[n] = "too_small"
            continue
        ys, xs = np.nonzero(inst.mask[ext[1]:ext[3] + 1, ext[0]:ext[2] + 1])
        cy, cx = int(ys.mean()) + ext[1], int(xs.mean()) + ext[0]
        if not (0 <= cy < shape[0] and 0 <= cx < shape[1] and box.mask[cy, cx]):
            reasons[n] = "outside_box"
        else:
            alive.append((n, inst, ext))

    kept: list[tuple[Instance, Extent]] = []
    survivors: list[tuple[int, Instance, Extent]] = []
    for n, inst, ext in sorted(alive, key=lambda c: (-c[1].score, c[0])):
        for other, other_ext in kept:
            both = intersection_and_union(inst.mask, ext, other.mask, other_ext)
            if both and both[1] > 0 and both[0] / both[1] > det.dedupe_mask_iou:
                reasons[n] = "duplicate"
                break
        else:
            kept.append((inst, ext))
            survivors.append((n, inst, ext))

    statuses: dict[int, str] = {}
    for n, inst, ext in survivors:
        aspect, solidity = shape_of(n, inst, ext)
        area = int(np.count_nonzero(inst.mask))
        if area < wire.body_min_area_frac * box_area:
            reasons[n] = "too_small"
        elif aspect > wire.wire_max_aspect_ratio or solidity < wire.wire_min_solidity:
            reasons[n] = "wire_like"
        else:
            statuses[n] = "counted" if inst.score >= det.instance_accept_min_score else "ambiguous"

    return [make(n, inst, ext, statuses.get(n, "excluded"), reasons.get(n)) for n, inst, ext in candidates]
