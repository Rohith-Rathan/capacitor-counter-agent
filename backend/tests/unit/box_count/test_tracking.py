"""Box tracker: identity across frames, dropped frames, loss and sequential boxes (pure, no images)."""
from app.inspections.box_count.config import LiveLimits
from app.inspections.box_count.locate import BoxFind
from app.inspections.box_count.tracking import BoxTracker

LIVE = LiveLimits()


def find(x, y=500.0, complete=True) -> BoxFind:
    return BoxFind((x, y), 500.0, 250.0, (0.0, 1.0), complete)


def test_one_box_keeps_one_identity_while_it_moves():
    tr = BoxTracker(LIVE)
    ids = set()
    for i in range(20):
        seen, _ = tr.update([find(100 + 20 * i)], i / 15)
        ids |= {t.id for t in seen}
    assert ids == {1} and tr.tracks[0].hits == 20


def test_dropped_frames_are_bridged_by_the_velocity_prediction():
    tr = BoxTracker(LIVE)
    for i, t in enumerate([0.0, 1 / 15, 2 / 15, 3 / 15]):
        tr.update([find(100 + 300 * t)], t)  # 300 px/s
    seen, _ = tr.update([find(100 + 300 * 1.0)], 1.0)  # 12 frames later: 300 px away, far outside a static gate of 0.75 x 500?
    assert [t.id for t in seen] == [1]


def test_a_missed_detection_does_not_end_or_split_the_track():
    tr = BoxTracker(LIVE)
    for i in range(5):
        tr.update([find(100 + 20 * i)], i / 15)
    for i in range(5, 8):
        _, ended = tr.update([], i / 15)
        assert not ended
    seen, _ = tr.update([find(100 + 20 * 8)], 8 / 15)
    assert [t.id for t in seen] == [1] and seen[0].misses == 0


def test_a_track_ends_after_max_misses_and_a_later_box_is_a_new_identity():
    tr = BoxTracker(LIVE)
    tr.update([find(100)], 0.0)
    ended = []
    for i in range(1, LIVE.max_misses + 2):
        ended += tr.update([], i / 15)[1]
    assert [t.id for t in ended] == [1] and tr.tracks == []
    seen, _ = tr.update([find(100)], 2.0)
    assert [t.id for t in seen] == [2]


def test_two_boxes_in_view_are_two_tracks_that_never_swap():
    tr = BoxTracker(LIVE)
    for i in range(15):
        seen, _ = tr.update([find(100 + 20 * i), find(900 + 20 * i)], i / 15)
    by_id = {t.id: t.find.centre[0] for t in tr.tracks}
    assert set(by_id) == {1, 2} and by_id[1] < 500 < by_id[2]


def test_a_clipped_box_does_not_set_the_speed():
    tr = BoxTracker(LIVE)
    tr.update([find(50, complete=False)], 0.0)
    tr.update([find(90, complete=False)], 1 / 15)
    assert tr.tracks[0].velocity == (0.0, 0.0)
