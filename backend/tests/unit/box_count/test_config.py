"""Box-count settings and thresholds loading (rules from data-model.md BoxCountConfig / BoxThresholds)."""
import copy
import json
from pathlib import Path

import pytest

from app.core.config import ConfigError
from app.inspections.box_count.config import (
    BoxCountSettings,
    load_box_settings,
    load_box_thresholds,
    reported_calibrated,
)

VALID = {
    "detection": {"box_min_score": 0.5, "instance_accept_min_score": 0.6, "instance_ambiguous_floor": 0.3,
                  "dedupe_mask_iou": 0.7},
    "wire_filter": {"body_min_area_frac": 0.002, "wire_max_aspect_ratio": 4.0, "wire_min_solidity": 0.6},
    "reliability": {"overlap_max_ratio": 0.3, "area_low_factor": 0.5, "area_high_factor": 1.6,
                    "min_n_for_size_stats": 5, "edge_margin_px": 3, "min_body_px": 12},
    "quality": {"min_blur_score": 20.0, "max_saturated_fraction": 0.2},
    "calibrated": False,
    "calibration": None,
    "note": "test fixture",
}
CAL = {"date": "2026-12-22", "n_tuning": 40, "n_heldout": 30, "false_pass_heldout": 0, "split_hash": "abc123",
       "expected_quantity": 50, "setup_description": "overhead camera, open carton", "versions": {"python": "3.12"}}


def write(tmp_path: Path, data) -> Path:
    path = tmp_path / "t.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def changed(dotted: str, value="__delete__", base=VALID):
    data = copy.deepcopy(base)
    *parents, leaf = dotted.split(".")
    node = data
    for p in parents:
        node = node[p]
    if value == "__delete__":
        del node[leaf]
    else:
        node[leaf] = value
    return data


# ---- thresholds: valid and shipped -----------------------------------------------------------
def test_valid_thresholds_load_into_groups(tmp_path):
    t = load_box_thresholds(write(tmp_path, VALID))
    assert t.detection.instance_accept_min_score == 0.6 and t.wire_filter.wire_max_aspect_ratio == 4.0
    assert t.reliability.min_n_for_size_stats == 5 and t.quality.max_saturated_fraction == 0.2
    assert t.calibrated is False and t.calibration is None


def test_boundary_values_that_are_allowed(tmp_path):
    for path, value in [("detection.instance_accept_min_score", 1.0), ("detection.box_min_score", 1.0),
                        ("reliability.area_low_factor", 0.99), ("reliability.area_high_factor", 1.01)]:
        assert load_box_thresholds(write(tmp_path, changed(path, value)))


def test_shipped_file_loads_and_is_uncalibrated():
    t = load_box_thresholds()  # backend/config/box_count.thresholds.json
    assert t.calibrated is False and t.calibration is None
    assert t.note.strip(), "the shipped file must say its values are provisional"


@pytest.mark.parametrize("path, value", [
    ("detection.instance_ambiguous_floor", 0.6),  # == accept
    ("detection.instance_ambiguous_floor", 0.7),  # > accept
    ("detection.instance_ambiguous_floor", 0),
    ("detection.instance_ambiguous_floor", -0.1),
    ("detection.instance_accept_min_score", 1.2),
    ("detection.box_min_score", 0),
    ("detection.box_min_score", 1.5),
    ("detection.dedupe_mask_iou", 0),
    ("detection.dedupe_mask_iou", 1.5),
    ("wire_filter.wire_max_aspect_ratio", 0),
    ("wire_filter.wire_max_aspect_ratio", -1),
    ("wire_filter.body_min_area_frac", 0),
    ("wire_filter.wire_min_solidity", 0),
    ("wire_filter.wire_min_solidity", 1.5),
    ("reliability.overlap_max_ratio", 0),
    ("reliability.overlap_max_ratio", 1.5),
    ("reliability.area_low_factor", 1.0),  # must be < 1
    ("reliability.area_low_factor", 1.2),
    ("reliability.area_low_factor", 0),
    ("reliability.area_high_factor", 1.0),  # must be > 1
    ("reliability.area_high_factor", 0.9),
    ("reliability.min_n_for_size_stats", 1),
    ("reliability.edge_margin_px", -1),
    ("reliability.min_body_px", -1),
    ("quality.min_blur_score", -1),
    ("quality.max_saturated_fraction", 1.5),
    ("detection.box_min_score", "high"),  # not a number
])
def test_inconsistent_thresholds_are_rejected(tmp_path, path, value):
    with pytest.raises(ConfigError):
        load_box_thresholds(write(tmp_path, changed(path, value)))


@pytest.mark.parametrize("path", ["detection.box_min_score", "reliability.overlap_max_ratio",
                                  "quality.min_blur_score", "wire_filter", "detection"])
def test_missing_keys_or_groups_are_rejected(tmp_path, path):
    with pytest.raises(ConfigError):
        load_box_thresholds(write(tmp_path, changed(path)))


def test_missing_and_malformed_files_are_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load_box_thresholds(tmp_path / "nope.json")
    with pytest.raises(ConfigError):
        load_box_thresholds(write(tmp_path, "{not json"))


# ---- calibrated flag rules -------------------------------------------------------------------
def calibrated(**cal_overrides):
    data = changed("calibrated", True)
    data["calibration"] = {**CAL, **cal_overrides}
    return data


def test_calibrated_with_evidence_and_zero_false_pass_loads(tmp_path):
    t = load_box_thresholds(write(tmp_path, calibrated()))
    assert t.calibrated is True and t.calibration.expected_quantity == 50 and t.calibration.false_pass_heldout == 0


def test_calibrated_without_calibration_metadata_is_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load_box_thresholds(write(tmp_path, changed("calibrated", True)))


def test_calibrated_with_any_heldout_false_pass_is_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load_box_thresholds(write(tmp_path, calibrated(false_pass_heldout=1)))


def test_calibrated_with_incomplete_metadata_is_rejected(tmp_path):
    data = calibrated()
    del data["calibration"]["split_hash"]
    with pytest.raises(ConfigError):
        load_box_thresholds(write(tmp_path, data))


def test_calibrated_metadata_must_record_a_positive_quantity(tmp_path):
    with pytest.raises(ConfigError):
        load_box_thresholds(write(tmp_path, calibrated(expected_quantity=0)))


# ---- thresholds_calibrated as reported to the UI ---------------------------------------------
def test_reported_calibrated_requires_matching_expected_quantity(tmp_path):
    t = load_box_thresholds(write(tmp_path, calibrated(expected_quantity=50)))
    assert reported_calibrated(t, 50) is True
    assert reported_calibrated(t, 10) is False  # calibrated for another quantity


def test_reported_calibrated_is_false_when_not_calibrated(tmp_path):
    assert reported_calibrated(load_box_thresholds(write(tmp_path, VALID)), 50) is False


# ---- settings: BoxCountConfig ----------------------------------------------------------------
def test_settings_defaults():
    s = load_box_settings({})
    assert (s.expected_quantity, s.imgsz) == (50, 1280)
    assert (s.max_upload_bytes, s.max_pixels, s.min_short_side_px) == (10 * 1024 * 1024, 40_000_000, 64)
    assert s.allowed_formats == ("jpeg", "png", "webp")
    assert s.thresholds_path.name == "box_count.thresholds.json" and s.weights_path.name == "box_segmenter_v2.pt"


def test_settings_read_the_environment():
    s = load_box_settings({"BOX_EXPECTED_QUANTITY": "10", "BOX_IMGSZ": "960", "BOX_MAX_UPLOAD_BYTES": "5000000",
                           "BOX_MAX_PIXELS": "1000000", "BOX_MIN_SHORT_SIDE_PX": "100",
                           "BOX_THRESHOLDS_PATH": "x/t.json", "BOX_SEGMENTER_WEIGHTS": "x/w.pt"})
    assert (s.expected_quantity, s.imgsz, s.max_upload_bytes, s.max_pixels, s.min_short_side_px) == \
           (10, 960, 5_000_000, 1_000_000, 100)
    assert s.thresholds_path == Path("x/t.json") and s.weights_path == Path("x/w.pt")


@pytest.mark.parametrize("quantity", ["1", "50", "1000"])
def test_expected_quantity_accepts_the_allowed_range(quantity):
    assert load_box_settings({"BOX_EXPECTED_QUANTITY": quantity}).expected_quantity == int(quantity)


@pytest.mark.parametrize("quantity", ["0", "-5", "1001", "abc", "50.5", ""])
def test_expected_quantity_rejects_non_positive_non_integer_or_absurd_values(quantity):
    with pytest.raises(ConfigError):
        load_box_settings({"BOX_EXPECTED_QUANTITY": quantity})


def test_settings_reject_a_non_integer_quantity_passed_directly():
    with pytest.raises(ConfigError):
        BoxCountSettings(expected_quantity=50.5)


@pytest.mark.parametrize("env", [{"BOX_IMGSZ": "0"}, {"BOX_IMGSZ": "-1"}, {"BOX_MAX_UPLOAD_BYTES": "0"},
                                 {"BOX_MAX_PIXELS": "0"}, {"BOX_MIN_SHORT_SIDE_PX": "0"}])
def test_settings_reject_non_positive_limits(env):
    with pytest.raises(ConfigError):
        load_box_settings(env)


def test_settings_reject_empty_formats():
    with pytest.raises(ConfigError):
        BoxCountSettings(allowed_formats=())


def test_expected_label_is_what_the_card_shows():
    assert BoxCountSettings(expected_quantity=50).expected_label == "50 capacitors"
    assert BoxCountSettings(expected_quantity=1).expected_label == "1 capacitor"


# ---- cell limits (the 5 x 10 grid plan) ---------------------------------------------------------
def test_cell_group_is_optional_and_defaults_to_the_plan(tmp_path):
    cell = load_box_thresholds(write(tmp_path, VALID)).cell
    assert cell.diameter_range_mm == pytest.approx((25.2, 30.8)) and cell.max_shift_mm == pytest.approx(8.4)
    assert cell.min_radius_mm == pytest.approx(9.9, abs=0.01) and cell.cell_mm == 28.4
    assert (cell.shift_review_margin_mm, cell.diameter_review_margin_mm, cell.overlap_review_ratio) == (1.9, 1.0, 0.90)


def test_shipped_thresholds_carry_the_plan_values():
    cell = load_box_thresholds().cell
    assert (cell.cell_mm, cell.diameter_mm, cell.diameter_tol, cell.shift_frac, cell.occupancy_min) == (28.4, 28.0, 0.10, 0.30, 0.50)


def test_cell_values_can_be_overridden(tmp_path):
    data = {**VALID, "cell": {"diameter_tol": 0.05, "min_pitch_px": 60}}
    cell = load_box_thresholds(write(tmp_path, data)).cell
    assert cell.diameter_range_mm == pytest.approx((26.6, 29.4)) and cell.min_pitch_px == 60


@pytest.mark.parametrize("bad", [{"diameter_tol": 0}, {"diameter_tol": 1.5}, {"shift_frac": -0.1},
                                 {"occupancy_min": 0}, {"min_pitch_px": 2.5}, {"cell_mm": "28"},
                                 {"shift_review_margin_mm": 8.4}, {"diameter_review_margin_mm": 3.0},
                                 {"overlap_review_ratio": 1.5}, {"min_radius_px": 12}])
def test_invalid_cell_values_are_rejected(tmp_path, bad):
    with pytest.raises(ConfigError):
        load_box_thresholds(write(tmp_path, {**VALID, "cell": bad}))


def test_cell_group_must_be_an_object(tmp_path):
    with pytest.raises(ConfigError):
        load_box_thresholds(write(tmp_path, {**VALID, "cell": 3}))


# ---- live conveyor and temporal limits ----------------------------------------------------------
def test_live_and_temporal_groups_are_optional_and_the_shipped_file_matches_the_defaults(tmp_path):
    bare = load_box_thresholds(write(tmp_path, VALID))
    shipped = load_box_thresholds()
    assert bare.live == shipped.live and bare.temporal == shipped.temporal  # no duplicate or drifting defaults
    assert shipped.temporal.min_frames == 3 and shipped.live.canonical_pitch_px == 49


@pytest.mark.parametrize("group, bad", [
    ("live", {"canonical_pitch_px": 10}), ("live", {"inspect_every_n": 0}), ("live", {"gate_frac": 0}),
    ("live", {"aspect_min": 3.0, "aspect_max": 2.0}), ("live", {"locate_width": 480}),
    ("temporal", {"min_frames": 9, "max_frames": 8}), ("temporal", {"fail_min_frames": 9}),
    ("temporal", {"fail_frac": 0}), ("temporal", {"ok_frac": 1.2}), ("temporal", {"min_frame": 3}),
])
def test_invalid_live_or_temporal_values_are_rejected(tmp_path, group, bad):
    with pytest.raises(ConfigError):
        load_box_thresholds(write(tmp_path, {**VALID, group: bad}))


def test_live_values_can_be_overridden(tmp_path):
    t = load_box_thresholds(write(tmp_path, {**VALID, "live": {"inspect_every_n": 3}, "temporal": {"max_frames": 5}}))
    assert t.live.inspect_every_n == 3 and t.temporal.max_frames == 5 and t.temporal.min_frames == 3
