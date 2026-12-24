"""reliability.py: flags that make a count untrustworthy (synthetic masks and images)."""
import cv2
import numpy as np
import pytest

from app.inspections.box_count.reliability import assess
from tests.unit.box_count.helpers import (
    F,
    FRAME,
    body,
    disc,
    discs,
    make_thresholds,
    rect,
    region,
    sharp_rgb,
)

T = make_thresholds()
RGB = sharp_rgb()


def flags(bodies, box=None, rgb=RGB, thresholds=T, use_box=True):
    return assess(rgb, region() if (box is None and use_box) else box, bodies, thresholds).flags


# ---- a clean, well separated box raises nothing ---------------------------------------------
def test_clean_box_raises_no_flag():
    report = assess(RGB, region(), discs(10), T)
    assert report.flags == set() and report.overlapping_pairs == []


def test_reliable_empty_box_raises_no_flag():
    assert flags([]) == set()  # no bodies: nothing to be unreliable about


# ---- overlap / occlusion: measured on MASKS, intersection / smaller area ---------------------
A = rect(20, 20, 40, 40)  # 400 px


def test_overlap_just_under_the_limit_is_not_flagged():
    bodies = [body(A), body(rect(35, 20, 55, 40))]  # 5 columns shared -> 100 / 400 = 0.25 < 0.30
    assert F.OVERLAP_OCCLUSION not in flags(bodies)


def test_overlap_just_over_the_limit_is_flagged_and_reported():
    report = assess(RGB, region(), [body(A), body(rect(33, 20, 53, 40))], T)  # 7 columns -> 140/400 = 0.35
    assert F.OVERLAP_OCCLUSION in report.flags
    [(i, j, ratio)] = report.overlapping_pairs
    assert (i, j) == (0, 1) and ratio == pytest.approx(0.35)


def test_touching_bodies_without_shared_pixels_are_not_overlapping():
    assert flags([body(A), body(rect(40, 20, 60, 40))]) == set()


def test_a_body_hidden_inside_another_is_full_overlap():
    bodies = [body(disc(60, 60, 12)), body(disc(60, 60, 5))]  # ratio uses the SMALLER area -> 1.0
    assert F.OVERLAP_OCCLUSION in flags(bodies)


def test_overlap_limit_comes_from_thresholds():
    lenient = make_thresholds(reliability={"overlap_max_ratio": 0.5})
    assert F.OVERLAP_OCCLUSION not in flags([body(A), body(rect(33, 20, 53, 40))], thresholds=lenient)


def test_only_counted_bodies_are_overlap_checked():
    ambiguous = body(rect(25, 20, 45, 40), status="ambiguous", score=0.4)
    excluded = body(rect(25, 20, 45, 40), status="excluded", exclude_reason="duplicate")
    got = flags([body(A), ambiguous, excluded])
    assert F.OVERLAP_OCCLUSION not in got and F.AMBIGUOUS_DETECTIONS in got


# ---- frame-edge contact ----------------------------------------------------------------------
def test_box_touching_the_border_is_not_fully_visible():
    assert F.BOX_NOT_FULLY_VISIBLE in flags([], box=region(touches_border=True))
    assert F.BOX_NOT_FULLY_VISIBLE not in flags([], box=region(touches_border=False))


def test_counted_body_cut_off_by_the_frame_is_flagged():
    assert F.BODY_CUT_OFF in flags(discs(3) + [body(disc(100, 100, 8), touches_border=True)])


def test_only_counted_bodies_can_be_cut_off():
    other = [body(disc(100, 100, 8), "ambiguous", 0.4, touches_border=True),
             body(disc(140, 100, 8), "excluded", exclude_reason="wire_like", touches_border=True)]
    assert F.BODY_CUT_OFF not in flags(discs(3) + other)


def test_no_box_region_is_flagged_and_still_assessable():
    report = assess(RGB, None, discs(3), T)
    assert F.BOX_NOT_FOUND in report.flags


# ---- ambiguity ------------------------------------------------------------------------------
def test_ambiguous_detection_is_flagged_but_excluded_ones_are_not():
    assert F.AMBIGUOUS_DETECTIONS in flags(discs(3) + [body(disc(100, 100, 8), "ambiguous", 0.4)])
    assert F.AMBIGUOUS_DETECTIONS not in flags(
        discs(3) + [body(disc(100, 100, 8), "excluded", exclude_reason="wire_like")])


# ---- body size consistency (merged or partly hidden bodies) ----------------------------------
def test_large_outlier_among_enough_bodies_is_flagged():
    report = assess(RGB, region(), discs(6) + [body(disc(30, 100, 14))], T)  # area ratio ~3 > 1.6
    assert F.INCONSISTENT_BODY_SIZE in report.flags
    assert report.median_area == pytest.approx(disc(10, 10, 8, (20, 20)).sum())  # median ignores the outlier


def test_small_outlier_among_enough_bodies_is_flagged():
    assert F.INCONSISTENT_BODY_SIZE in flags(discs(6) + [body(disc(30, 100, 4))])  # area ratio ~0.25 < 0.5


def test_size_within_tolerance_is_not_flagged():
    assert F.INCONSISTENT_BODY_SIZE not in flags(discs(6) + [body(disc(30, 100, 9))])  # ratio ~1.27


def test_size_statistics_need_enough_bodies():
    assert F.INCONSISTENT_BODY_SIZE not in flags(discs(3) + [body(disc(30, 100, 14))])  # n = 4 < 5


# ---- resolution ------------------------------------------------------------------------------
def test_bodies_too_small_to_separate_are_low_resolution():
    report = assess(RGB, region(), discs(6, r=4), T)
    assert F.LOW_RESOLUTION in report.flags
    assert report.median_body_px == pytest.approx(np.sqrt(disc(10, 10, 4, (20, 20)).sum()))


def test_adequately_sized_bodies_are_not_low_resolution():
    assert F.LOW_RESOLUTION not in flags(discs(6, r=8))


# ---- image quality (measured inside the box once it is found) --------------------------------
def test_sharp_well_exposed_image_passes_quality():
    report = assess(RGB, region(), discs(3), T)
    assert F.IMAGE_QUALITY not in report.flags
    assert report.blur_score > T.quality.min_blur_score and report.saturated_fraction < 0.01


def test_blurred_image_is_an_image_quality_problem():
    blurred = cv2.GaussianBlur(RGB, (0, 0), 6)
    report = assess(blurred, region(), discs(3), T)
    assert F.IMAGE_QUALITY in report.flags and report.blur_score < T.quality.min_blur_score


def test_saturated_image_is_an_image_quality_problem():
    rgb = RGB.copy()
    rgb[np.random.default_rng(1).random(FRAME) < 0.3] = 255  # still sharp, but 30% blown out
    report = assess(rgb, region(), discs(3), T)
    assert F.IMAGE_QUALITY in report.flags
    assert 0.25 < report.saturated_fraction < 0.35


def test_quality_is_judged_inside_the_box_not_on_the_whole_frame():
    rgb = RGB.copy()  # sharp everywhere except inside the box
    rgb[10:190, 10:190] = cv2.GaussianBlur(RGB, (0, 0), 8)[10:190, 10:190]
    assert F.IMAGE_QUALITY in assess(rgb, region(), discs(3), T).flags


def test_quality_falls_back_to_the_whole_frame_without_a_box():
    flat = np.full((*FRAME, 3), 128, dtype=np.uint8)
    got = assess(flat, None, [], T).flags
    assert {F.BOX_NOT_FOUND, F.IMAGE_QUALITY} <= got
