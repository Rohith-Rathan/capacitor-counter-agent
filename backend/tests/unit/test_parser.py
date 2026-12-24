from decimal import Decimal

import pytest

from app.inspections.capacitor.models import OcrLine, ReadingKind
from app.inspections.capacitor.parser import parse_lines


def L(text, score=0.99, x=0, y=0, w=100, h=20):
    return OcrLine(text=text, score=score, polygon=((x, y), (x + w, y), (x + w, y + h), (x, y + h)))


def values(lines):
    return [(r.value, r.kind) for r in parse_lines(lines)]


@pytest.mark.parametrize(
    "text",
    ["2.25 MFD", "2.25MFD", "2.25uF", "2.25 µF", "2.25 μF", "2.25 UF", "2,25 MFD", "2.25 mfd", "2.250 MFD", "2.25MFD ±5%"],
)
def test_equivalent_notations_give_2_25(text):
    assert values([L(text)]) == [(Decimal("2.25"), ReadingKind.SIMPLE)]


def test_plus_minus_tolerance_on_same_line_is_not_compound():
    assert values([L("2.25 MFD +/- 5%")]) == [(Decimal("2.25"), ReadingKind.SIMPLE)]


def test_plus_minus_tolerance_on_next_line_is_ignored():
    assert values([L("2.25 MFD"), L("+/- 5%", y=22)]) == [(Decimal("2.25"), ReadingKind.SIMPLE)]


def test_unit_on_adjacent_box_same_row():
    r = parse_lines([L("2.25", 0.97, x=0, w=50), L("MFD", 0.93, x=60, w=50)])
    assert [x.value for x in r] == [Decimal("2.25")]
    assert r[0].score == pytest.approx(0.93)  # weakest of the two lines


def test_unit_on_line_below():
    r = parse_lines([L("2.25", x=0, y=0, w=60), L("MFD", x=0, y=24, w=60)])
    assert [x.value for x in r] == [Decimal("2.25")]


def test_number_far_from_unit_is_not_paired():
    assert parse_lines([L("2.25", x=0, y=0, w=50), L("MFD", x=800, y=600, w=50)]) == []


def test_number_next_to_voltage_unit_is_not_a_rating():
    assert parse_lines([L("440", x=0, w=40), L("VAC", x=45, w=40)]) == []


@pytest.mark.parametrize("text,expected", [("O.5 MFD", "0.5"), ("l.5 UF", "1.5"), ("1O MFD", "10"), ("225 MFD", "225"), ("3 MFD", "3")])
def test_numeric_confusions_and_plain_values(text, expected):
    assert values([L(text)]) == [(Decimal(expected), ReadingKind.SIMPLE)]


def test_letters_only_never_become_numbers():
    assert parse_lines([L("OIL MFD")]) == []


@pytest.mark.parametrize("text", ["30+5 MFD", "30/5 MFD", "30 + 5 UF", "30MFD+5MFD"])
def test_compound_ratings(text):
    r = parse_lines([L(text)])
    assert len(r) == 1 and r[0].kind == ReadingKind.COMPOUND


@pytest.mark.parametrize(
    "text",
    ["440 VAC", "50 Hz", "IS: 2993", "-25/85/21", "01.2027", "CML :6300102616", "IS:2993 P1:2024", "225", "", "   ", "AMCAP CAPACITORS", "AMIT CAPACITORS LIMITED.HYD", "SH-MPP"],
)
def test_non_rating_text_yields_nothing(text):
    assert parse_lines([L(text)]) == []


def test_empty_input():
    assert parse_lines([]) == []


def test_full_amcap_label_yields_exactly_the_rating():
    label = [
        L("AMCAP", x=0, y=0, w=80),
        L("2.25 MFD", 0.98, x=100, y=0, w=90),
        L("440", x=200, y=0, w=40),
        L("CAPACITORS", x=0, y=20, w=100),
        L("+/- 5%", x=100, y=24, w=60),
        L("VAC", x=200, y=22, w=40),
        L("IS:2993 P1:2024", x=200, y=44, w=100),
        L("IS: 2993", x=0, y=50, w=60),
        L("B", x=80, y=50, w=10),
        L("S0", x=100, y=50, w=20),
        L("SH-MPP", x=130, y=50, w=60),
        L("-25/85/21", x=0, y=72, w=70),
        L("50 Hz", x=90, y=72, w=40),
        L("01.2027", x=140, y=72, w=60),
        L("AMIT CAPACITORS LIMITED.HYD", x=0, y=94, w=200),
        L("CML :6300102616", x=210, y=94, w=100),
    ]
    assert values(label) == [(Decimal("2.25"), ReadingKind.SIMPLE)]


def test_two_distinct_values_are_both_returned():
    r = parse_lines([L("2.25 MFD"), L("3 MFD", y=40)])
    assert sorted(x.value for x in r) == [Decimal("2.25"), Decimal("3")]


def test_rotation_is_carried_through():
    line = OcrLine("2.25 MFD", 0.9, ((0, 0), (10, 0), (10, 5), (0, 5)), rotation=180)
    assert parse_lines([line])[0].rotation == 180
