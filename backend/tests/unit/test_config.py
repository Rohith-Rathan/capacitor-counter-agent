import json
from decimal import Decimal

import pytest

from app.core.config import (
    ConfigError,
    format_decimal,
    load_settings,
    load_thresholds,
)

VALID = {
    "locator_min_confidence": 0.5,
    "ocr_min_confidence": 0.9,
    "near_miss_min_confidence": 0.95,
    "calibrated": False,
    "calibration": None,
}

CAL = {
    "date": "2026-12-22",
    "n_tuning": 70,
    "n_heldout": 30,
    "false_pass_heldout": 0,
    "sample_set_sha": "abc",
    "versions": {"paddleocr": "x"},
    "locator_mode": "ocr_only",
}


def write(tmp_path, **overrides):
    data = {**VALID, **overrides}
    p = tmp_path / "t.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def test_shipped_thresholds_are_uncalibrated_and_valid():
    from app.core.config import DEFAULT_THRESHOLDS_PATH

    t = load_thresholds(DEFAULT_THRESHOLDS_PATH)
    assert t.calibrated is False
    assert t.calibration is None


def test_defaults():
    s = load_settings({})
    assert s.expected_mfd == Decimal("2.25")
    assert s.locator_mode == "ocr_only"
    assert s.expected_label == "2.25 MFD"
    assert s.max_upload_bytes == 10 * 1024 * 1024


def test_env_override():
    s = load_settings({"CAP_EXPECTED_MFD": "3", "CAP_LOCATOR_MODE": "yolo", "CAP_MAX_UPLOAD_BYTES": "1000"})
    assert s.expected_mfd == Decimal("3")
    assert s.expected_label == "3 MFD"
    assert s.locator_mode == "yolo"
    assert s.max_upload_bytes == 1000


@pytest.mark.parametrize(
    "env",
    [
        {"CAP_EXPECTED_MFD": "abc"},
        {"CAP_EXPECTED_MFD": "0"},
        {"CAP_EXPECTED_MFD": "-1"},
        {"CAP_LOCATOR_MODE": "magic"},
        {"CAP_MAX_UPLOAD_BYTES": "x"},
        {"CAP_TIME_BUDGET_S": "0"},
    ],
)
def test_bad_settings_rejected(env):
    with pytest.raises(ConfigError):
        load_settings(env)


@pytest.mark.parametrize(
    "overrides",
    [
        {"locator_min_confidence": 0},
        {"locator_min_confidence": 1.5},
        {"ocr_min_confidence": 0},
        {"ocr_min_confidence": 0.9, "near_miss_min_confidence": 0.8},
        {"near_miss_min_confidence": 1.1},
        {"calibrated": True, "calibration": None},
        {"calibrated": True, "calibration": {**CAL, "false_pass_heldout": 1}},
    ],
)
def test_threshold_rules_rejected(tmp_path, overrides):
    with pytest.raises(ConfigError):
        load_thresholds(write(tmp_path, **overrides))


def test_calibrated_with_metadata_accepted(tmp_path):
    t = load_thresholds(write(tmp_path, calibrated=True, calibration=CAL))
    assert t.calibrated is True
    assert t.calibration.n_heldout == 30


def test_missing_and_malformed_files(tmp_path):
    with pytest.raises(ConfigError):
        load_thresholds(tmp_path / "nope.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_thresholds(bad)
    incomplete = tmp_path / "inc.json"
    incomplete.write_text(json.dumps({"locator_min_confidence": 0.5}), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_thresholds(incomplete)


def test_format_decimal():
    assert format_decimal(Decimal("2.250")) == "2.25"
    assert format_decimal(Decimal("3")) == "3"
    assert format_decimal(Decimal("30")) == "30"
