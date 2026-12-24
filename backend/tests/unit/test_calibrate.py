"""Calibration logic on SYNTHETIC score tables (test inputs, not model output)."""
from decimal import Decimal

import pytest

from app.core.config import Thresholds
from calibration.calibrate import Gates, Label, Sample, calibrate, evaluate, rule_of_three_upper_bound, split, sweep
from app.inspections.capacitor.models import Evidence, MfdReading, ReadingKind

EXPECTED = Decimal("2.25")
BASE = Thresholds(locator_min_confidence=0.5, ocr_min_confidence=0.9, near_miss_min_confidence=0.95)


def sample(name, truth, read_value, score, tags=("clean",)):
    readings = [] if read_value is None else [MfdReading(Decimal(read_value), ReadingKind.SIMPLE, f"{read_value} MFD", score)]
    ev = Evidence(candidates=[], readings=readings, locator_required=False, capacitor_verified=False, ocr_passes=1)
    return Sample(Label(name, None if truth is None else Decimal(truth), tuple(tags)), ev)


def dataset(n_pos=30, n_neg=30, bad_score=0.6):
    s = [sample(f"p{i}.png", "2.25", "2.25", 0.97 + (i % 3) / 1000) for i in range(n_pos)]
    # negatives: wrong values read with modest scores (should never PASS), plus unreadable ones
    s += [sample(f"n{i}.png", "3", "3", 0.92) for i in range(n_neg // 2)]
    s += [sample(f"u{i}.png", None, None, 0) for i in range(n_neg - n_neg // 2)]
    return s


def test_sweep_gives_zero_false_pass_and_full_recall_on_separable_data():
    chosen = sweep(dataset(), EXPECTED, BASE)
    m = evaluate(dataset(), EXPECTED, chosen)
    assert m["false_pass"] == 0 and m["pass_recall"] == 1.0


def test_sweep_prefers_zero_false_pass_over_recall():
    # A negative that is *read as 2.25* (a misread) with a high score forces thresholds above it,
    # sacrificing positives that score lower rather than allowing a false PASS.
    data = [sample(f"p{i}.png", "2.25", "2.25", 0.92) for i in range(5)]
    data += [sample("trap.png", "2.5", "2.25", 0.93)]  # truth 2.5 but misread as 2.25
    chosen = sweep(data, EXPECTED, BASE)
    assert chosen is not None
    m = evaluate(data, EXPECTED, chosen)
    assert m["false_pass"] == 0
    assert m["pass_on_positives"] == 0  # cannot separate them: refuses to pass any rather than risk it


def test_no_threshold_pair_when_a_negative_is_read_perfectly_as_expected():
    data = [sample("trap.png", "2.5", "2.25", 1.0)]
    assert sweep(data, EXPECTED, BASE) is None


def test_calibrated_true_when_all_gates_pass():
    rep = calibrate(dataset(), EXPECTED, BASE, Gates(min_negatives=30, min_positives=30))
    assert rep["calibrated"] is True and rep["reasons"] == []
    assert rep["heldout"]["false_pass"] == 0
    assert rep["false_pass_upper_95"] == pytest.approx(3 / rep["heldout"]["negatives"])
    assert rep["thresholds"] is not None


def test_refuses_calibrated_true_below_minimum_counts():
    rep = calibrate(dataset(n_pos=5, n_neg=4), EXPECTED, BASE, Gates())
    assert rep["calibrated"] is False and rep["thresholds"] is None
    assert any("insufficient negative" in r for r in rep["reasons"])
    assert any("insufficient positive" in r for r in rep["reasons"])


def test_single_sample_is_not_calibrated():
    rep = calibrate([sample("one.png", "2.25", "2.25", 0.99)], EXPECTED, BASE, Gates())
    assert rep["calibrated"] is False and rep["thresholds"] is None


def test_refuses_when_heldout_has_a_false_pass():
    # Two misreads of a 2.5 MFD part as 2.25: a weak one (0.80) and a strong one (0.999).
    # Pick a seed where the strong one is held out, so tuning never sees it and picks loose thresholds.
    data = dataset(n_pos=10, n_neg=10)
    weak = sample("t_weak.png", "2.5", "2.25", 0.80, tags=("trap",))
    strong = sample("t_strong.png", "2.5", "2.25", 0.999, tags=("trap",))
    data += [weak, strong]
    seed = next(sd for sd in range(200)
                if {s.label.file for s in split(data, EXPECTED, 0.4, sd)[1]} >= {"t_strong.png"}
                and "t_weak.png" not in {s.label.file for s in split(data, EXPECTED, 0.4, sd)[1]})
    rep = calibrate(data, EXPECTED, BASE, Gates(min_negatives=1, min_positives=1, seed=seed))
    assert rep["heldout"]["false_pass"] >= 1
    assert rep["calibrated"] is False and rep["thresholds"] is None
    assert any("held-out false PASS" in r for r in rep["reasons"])


def test_split_is_reproducible_and_order_independent():
    data = dataset()
    a_t, a_h = split(data, EXPECTED, 0.4, 99)
    b_t, b_h = split(list(reversed(data)), EXPECTED, 0.4, 99)
    assert [s.label.file for s in a_h] == [s.label.file for s in b_h]
    assert {s.label.file for s in a_t} == {s.label.file for s in b_t}
    assert not ({s.label.file for s in a_t} & {s.label.file for s in a_h})
    c_t, c_h = split(data, EXPECTED, 0.4, 100)
    assert [s.label.file for s in a_h] != [s.label.file for s in c_h]


def test_split_keeps_classes_and_tags_balanced():
    data = [sample(f"c{i}.png", "2.25", "2.25", 0.97, tags=("clean",)) for i in range(10)]
    data += [sample(f"b{i}.png", "2.25", "2.25", 0.97, tags=("blur",)) for i in range(10)]
    data += [sample(f"n{i}.png", "3", "3", 0.9, tags=("clean",)) for i in range(10)]
    _, held = split(data, EXPECTED, 0.4, 1)
    assert sum(s.label.file.startswith("c") for s in held) == 4
    assert sum(s.label.file.startswith("b") for s in held) == 4
    assert sum(s.label.file.startswith("n") for s in held) == 4


def test_rule_of_three():
    assert rule_of_three_upper_bound(30) == pytest.approx(0.1)
    assert rule_of_three_upper_bound(0) is None
