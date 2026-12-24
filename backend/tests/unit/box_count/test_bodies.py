"""bodies.py: box selection, box filter, dedupe, wire/shape exclusion, score split (synthetic masks)."""
import pytest

from app.inspections.box_count.bodies import build_bodies, select_box
from tests.unit.box_count.helpers import (
    box_inst,
    disc,
    inst,
    make_thresholds,
    plus,
    rect,
    region,
)

T = make_thresholds()


def by_status(bodies):
    out = {"counted": [], "ambiguous": [], "excluded": []}
    for b in bodies:
        out[b.status].append(b)
    return out


# ---- select_box ------------------------------------------------------------------------------
def test_best_scoring_box_above_minimum_is_selected():
    low, high = box_inst(rect(20, 20, 180, 180), 0.6), box_inst(rect(10, 10, 190, 190), 0.9)
    box = select_box([low, high, inst(disc(50, 50, 8), 0.99)], T)
    assert box is not None and box.score == pytest.approx(0.9)


def test_box_below_minimum_score_is_not_a_box():
    assert select_box([box_inst(score=0.45)], T) is None


def test_no_box_instance_and_body_only_input_gives_none():
    assert select_box([], T) is None
    assert select_box([inst(disc(50, 50, 8), 0.99)], T) is None


def test_box_touching_the_frame_border_is_flagged_by_margin():
    inset = select_box([box_inst(rect(10, 10, 190, 190))], T)
    within_margin = select_box([box_inst(rect(2, 10, 190, 190))], T)  # edge_margin_px = 3
    at_edge = select_box([box_inst(rect(0, 0, 200, 200))], T)
    assert not inset.touches_border
    assert within_margin.touches_border and at_edge.touches_border


# ---- keep only bodies inside the box ---------------------------------------------------------
def test_body_inside_box_is_counted():
    [b] = build_bodies([inst(disc(60, 60, 8), 0.9)], region(), T)
    assert b.status == "counted" and b.exclude_reason is None
    assert b.area_px == int(disc(60, 60, 8).sum())


def test_body_whose_centroid_is_outside_the_box_is_excluded_not_dropped():
    [b] = build_bodies([inst(disc(100, 5, 8), 0.9)], region(), T)  # box starts at y=10
    assert b.status == "excluded" and b.exclude_reason == "outside_box"


def test_body_straddling_the_box_edge_is_kept_if_its_centroid_is_inside():
    [b] = build_bodies([inst(rect(5, 50, 25, 70), 0.9)], region(), T)  # centroid x=15 > 10
    assert b.status == "counted"


def test_packing_box_instances_are_never_bodies():
    assert build_bodies([box_inst()], region(), T) == []


def test_no_instances_no_bodies():
    assert build_bodies([], region(), T) == []


# ---- mask-level de-duplication ---------------------------------------------------------------
def test_near_identical_masks_count_once_keeping_the_higher_score():
    a, b = inst(disc(60, 60, 8), 0.95), inst(disc(61, 60, 8), 0.7)
    got = by_status(build_bodies([b, a], region(), T))  # input order must not matter
    assert len(got["counted"]) == 1 and got["counted"][0].instance.score == pytest.approx(0.95)
    assert [x.exclude_reason for x in got["excluded"]] == ["duplicate"]


def test_adjacent_but_distinct_bodies_are_both_counted():
    got = by_status(build_bodies([inst(disc(60, 60, 8)), inst(disc(78, 60, 8))], region(), T))
    assert len(got["counted"]) == 2 and not got["excluded"]


def test_bounding_boxes_that_overlap_while_masks_do_not_are_not_duplicates():
    a, b = inst(disc(50, 50, 8), 0.9), inst(disc(62, 62, 8), 0.9)  # boxes overlap, discs 17px apart
    assert not (a.mask & b.mask).any()
    got = by_status(build_bodies([a, b], region(), T))
    assert len(got["counted"]) == 2 and not got["excluded"]


def test_ambiguous_detection_of_an_already_counted_body_is_a_duplicate_not_ambiguity():
    strong, weak = inst(disc(60, 60, 8), 0.95), inst(disc(60, 61, 8), 0.4)
    got = by_status(build_bodies([strong, weak], region(), T))
    assert len(got["counted"]) == 1 and not got["ambiguous"]


# ---- wire exclusion by shape (the model should not produce wires; this is the safety net) -----
def test_thin_elongated_mask_is_excluded_as_wire_like():
    [b] = build_bodies([inst(rect(40, 100, 110, 103), 0.9)], region(), T)  # 70 x 3
    assert b.status == "excluded" and b.exclude_reason == "wire_like"
    assert b.aspect_ratio > T.wire_filter.wire_max_aspect_ratio


def test_low_solidity_tangle_is_excluded_as_wire_like_even_with_a_square_extent():
    [b] = build_bodies([inst(plus(100, 100, 30), 0.9)], region(), T)
    assert b.status == "excluded" and b.exclude_reason == "wire_like"
    assert b.solidity < T.wire_filter.wire_min_solidity


def test_tiny_mask_is_excluded_as_too_small():
    [b] = build_bodies([inst(disc(60, 60, 3), 0.9)], region(), T)  # ~29 px vs 0.2% of box area
    assert b.status == "excluded" and b.exclude_reason == "too_small"


@pytest.mark.parametrize("mask", [disc(60, 60, 8), rect(50, 50, 66, 74)])  # round and 16x24 body
def test_body_shaped_masks_are_kept(mask):
    [b] = build_bodies([inst(mask, 0.9)], region(), T)
    assert b.status == "counted"
    assert b.aspect_ratio <= T.wire_filter.wire_max_aspect_ratio and b.solidity >= 0.9


def test_wire_limits_come_from_thresholds_not_constants():
    strict = make_thresholds(wire_filter={"wire_max_aspect_ratio": 1.2})
    [b] = build_bodies([inst(rect(50, 50, 66, 74), 0.9)], region(), strict)  # aspect 1.5
    assert b.exclude_reason == "wire_like"


# ---- score split: counted / ambiguous / dropped ----------------------------------------------
def test_scores_split_into_counted_ambiguous_and_dropped():
    inputs = [inst(disc(40, 40, 8), 0.95), inst(disc(80, 40, 8), 0.45), inst(disc(120, 40, 8), 0.2)]
    got = by_status(build_bodies(inputs, region(), T))
    assert len(got["counted"]) == 1 and len(got["ambiguous"]) == 1
    assert len(got["counted"]) + len(got["ambiguous"]) + len(got["excluded"]) == 2  # 0.2 is dropped


def test_accept_threshold_is_inclusive_and_floor_is_inclusive():
    got = by_status(build_bodies([inst(disc(40, 40, 8), 0.6), inst(disc(80, 40, 8), 0.3)], region(), T))
    assert len(got["counted"]) == 1 and len(got["ambiguous"]) == 1


# ---- border contact is measured against the frame --------------------------------------------
def test_body_near_the_frame_border_is_marked_touching_it():
    wide_box = region(rect(0, 0, 200, 200))
    near, far = build_bodies([inst(disc(8, 100, 6), 0.9), inst(disc(100, 100, 6), 0.9)], wide_box, T)
    assert (near.touches_border, far.touches_border) == (True, False)  # x0 = 2 <= margin 3
