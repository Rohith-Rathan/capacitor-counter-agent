"""Shared calibration helpers on synthetic items (test inputs, not model output)."""
from calibration.common import rule_of_three_upper_bound, stratified_split


def items(n_boxes=20, per_box=3):
    return [(f"box{b:02d}", f"img{b:02d}_{i}.png", "clean" if b % 2 else "dense")
            for b in range(n_boxes) for i in range(per_box)]


def run(data, **kw):
    return stratified_split(data, stratum_of=lambda x: x[2], order_key=lambda x: x[1],
                            fraction=0.4, seed=7, **kw)


def test_grouped_split_never_separates_images_of_one_box():
    tuning, held = run(items(), group_of=lambda x: x[0])
    assert {x[0] for x in tuning}.isdisjoint({x[0] for x in held})
    assert len(tuning) + len(held) == 60 and held


def test_split_is_reproducible_regardless_of_input_order():
    data = items()
    a = run(data, group_of=lambda x: x[0])
    b = run(data[::-1], group_of=lambda x: x[0])
    assert a == b


def test_ungrouped_split_is_stratified_and_partitions_all_items():
    tuning, held = run(items())
    assert sorted(tuning + held) == sorted(items())
    assert {x[2] for x in held} == {"clean", "dense"}


def test_rule_of_three():
    assert rule_of_three_upper_bound(30) == 0.1
    assert rule_of_three_upper_bound(0) is None
