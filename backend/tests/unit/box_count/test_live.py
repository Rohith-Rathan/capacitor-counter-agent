"""Live conveyor pipeline on SYNTHETIC video (moving, rotated, sequential boxes). Proves tracking, evidence handling
and verdict rules end to end; says nothing about real camera frames, lighting or belt speed."""
import numpy as np
import pytest

from app.core.schemas import Status
from app.inspections.box_count.config import BoxCountSettings, load_box_thresholds
from app.inspections.box_count.engine_v1 import BoxCountEngine
from app.inspections.box_count.live import LiveInspector, live_layout
from tests.fakes import belt_video, box_scene_centred, on_belt

TH = load_box_thresholds(BoxCountSettings().thresholds_path)
FRAME = (720, 1280)


def inspector():
    return LiveInspector(BoxCountEngine(BoxCountSettings(), TH, layout=live_layout(TH)), TH)


def box(scene=None, x0=-100, speed=400.0, angle=6.0, scale=1.0, **kw):
    return dict(img=box_scene_centred(**(scene or {})), x0=x0, y=360, speed=speed, angle=angle, scale=scale, **kw)


def run(boxes, n, skip=(), blank=(), li=None):
    """All verdicts (in the order issued) after feeding the video, plus the per-frame reports."""
    li = li or inspector()
    verdicts, reports = [], []
    empty = on_belt(np.zeros((2, 2, 3), np.uint8), FRAME, (-9999, -9999))
    for i, (frame, t) in enumerate(belt_video(boxes, n, frame_hw=FRAME, skip=skip)):
        r = li.process(empty if i in blank else frame, t)
        verdicts += r.verdicts
        reports.append(r)
    return verdicts + li.flush(), reports


def test_a_clean_box_moving_across_the_frame_gets_one_pass():
    verdicts, reports = run([box()], 45)
    assert [(v.verdict.status, v.ended_by) for v in verdicts] == [(Status.PASS, "enough_frames")]
    assert verdicts[0].verdict.frames == TH.temporal.max_frames
    assert max(r.tracks for r in reports) == 1


def test_a_missing_capacitor_fails_the_box_and_names_the_cell():
    verdicts, _ = run([box({"missing": {(4, 2)}})], 45)
    assert [v.verdict.status for v in verdicts] == [Status.FAIL] and "r5c3" in verdicts[0].verdict.reason


def test_consecutive_boxes_get_separate_verdicts_and_never_share_evidence():
    """The second box (one capacitor missing) rides 330 px behind the first, so both are in view and tracked at once."""
    verdicts, reports = run([box(), box({"missing": {(0, 0)}}, x0=-430)], 60)
    assert max(r.tracks for r in reports) == 2
    assert [(v.track_id, v.verdict.status) for v in sorted(verdicts, key=lambda v: v.track_id)] == [(1, Status.PASS), (2, Status.FAIL)]
    assert "r1c1" in max(verdicts, key=lambda v: v.track_id).verdict.reason


def test_dropped_frames_and_a_blank_gap_do_not_split_or_spoil_the_track():
    verdicts, _ = run([box()], 50, skip={22, 23, 24, 30}, blank={26, 27})  # camera drops frames, detection fails twice
    assert [(v.track_id, v.verdict.status) for v in verdicts] == [(1, Status.PASS)]


def test_a_box_is_not_inspected_while_it_is_only_partly_in_view():
    _, reports = run([box()], 14)  # the tops are still crossing the left edge for the first ~0.6 s (9 frames)
    assert sum(r.inspected for r in reports[:9]) == 0


def test_a_box_that_leaves_before_enough_frames_is_uncertain_not_pass():
    verdicts, _ = run([box(x0=950, speed=800)], 30)  # fully in view for ~4 frames: 2 inspected, 3 are needed
    assert [(v.verdict.status, v.verdict.frames) for v in verdicts] == [(Status.UNCERTAIN, 2)]


def test_a_box_too_small_in_the_frame_is_never_judged():
    verdicts, _ = run([box(scale=0.7)], 45)  # 34 px pitch: below min_pitch_px, so no evidence at all
    assert [(v.verdict.status, v.verdict.frames) for v in verdicts] == [(Status.UNCERTAIN, 0)]
