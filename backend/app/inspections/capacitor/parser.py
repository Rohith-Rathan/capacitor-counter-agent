"""Deterministic MFD parsing from OCR lines (research D5). No models, no LLM.

Only a number *attached to a capacitance unit* is a rating. Voltage, frequency, tolerance,
dates, standards numbers and reference numbers are never read as the rating.
"""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Sequence

from app.inspections.capacitor.models import MfdReading, OcrLine, ReadingKind

# After normalisation micro signs become 'U', so "µF" -> "UF".
_UNIT = r"(?:MFD|MF|UFD|UF)"
_UNIT_END = r"(?![A-Z])"
# A numeric token may contain letters OCR commonly confuses with digits (O->0, I/L->1).
_NUM = r"[0-9OIL][0-9OIL.,]*"

_COMPOUND = re.compile(
    rf"(?<![0-9A-Z.,])({_NUM})\s*(?:{_UNIT}\s*)?[+/]\s*({_NUM})\s*{_UNIT}{_UNIT_END}"
)
_SIMPLE = re.compile(rf"(?<![0-9A-Z.,])({_NUM})\s*{_UNIT}{_UNIT_END}")
_NUMBER_ONLY = re.compile(rf"^\s*({_NUM})\s*$")
_UNIT_ONLY = re.compile(rf"^\s*{_UNIT}\s*[.:]?\s*$")

_CONFUSIONS = str.maketrans({"O": "0", "I": "1", "L": "1", ",": "."})


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("µ", "U").replace("μ", "U")
    return text.upper()


def _to_decimal(token: str) -> Decimal | None:
    if not any(ch.isdigit() for ch in token):
        return None  # letters only (e.g. "OIL") can never be a value
    cleaned = token.translate(_CONFUSIONS).strip(".")
    if not cleaned or cleaned.count(".") > 1:
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    return value if value > 0 else None


def _spans_overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def _same_line_readings(line: OcrLine, candidate_index: int) -> list[MfdReading]:
    text = _normalise(line.text)
    readings: list[MfdReading] = []
    taken: list[tuple[int, int]] = []

    for m in _COMPOUND.finditer(text):
        first = _to_decimal(m.group(1))
        second = _to_decimal(m.group(2))
        if first is None or second is None:
            continue
        taken.append(m.span())
        readings.append(
            MfdReading(first, ReadingKind.COMPOUND, m.group(0), line.score, candidate_index,
                       line.rotation, _bbox_or_none(line))
        )

    for m in _SIMPLE.finditer(text):
        if any(_spans_overlap(m.span(), t) for t in taken):
            continue
        value = _to_decimal(m.group(1))
        if value is None:
            continue
        readings.append(
            MfdReading(value, ReadingKind.SIMPLE, m.group(0), line.score, candidate_index,
                       line.rotation, _bbox_or_none(line))
        )
    return readings


def _has_box(line: OcrLine) -> bool:
    x0, y0, x1, y1 = line.bbox
    return (x1 - x0) > 0 and (y1 - y0) > 0


def _bbox_or_none(line: OcrLine) -> tuple[float, float, float, float] | None:
    return line.bbox if _has_box(line) else None


def _union_bbox(a: OcrLine, b: OcrLine) -> tuple[float, float, float, float]:
    return (min(a.bbox[0], b.bbox[0]), min(a.bbox[1], b.bbox[1]),
            max(a.bbox[2], b.bbox[2]), max(a.bbox[3], b.bbox[3]))


def _gap_between(number: OcrLine, unit: OcrLine) -> float | None:
    """Distance if `unit` sits right of, or directly below, `number`; else None."""
    nx0, ny0, nx1, ny1 = number.bbox
    ux0, uy0, ux1, uy1 = unit.bbox
    height = max(ny1 - ny0, uy1 - uy0)
    n_cy, u_cy = (ny0 + ny1) / 2, (uy0 + uy1) / 2

    # same row, unit to the right
    if abs(n_cy - u_cy) <= 0.6 * height and 0 <= ux0 - nx1 <= 2.0 * height:
        return ux0 - nx1
    # stacked, unit below with horizontal overlap
    if 0 <= uy0 - ny1 <= 1.0 * height and min(nx1, ux1) - max(nx0, ux0) > 0:
        return uy0 - ny1
    return None


def _cross_line_readings(lines: Sequence[OcrLine], candidate_index: int) -> list[MfdReading]:
    numbers = [(i, l) for i, l in enumerate(lines) if _has_box(l) and _NUMBER_ONLY.match(_normalise(l.text))]
    units = [(i, l) for i, l in enumerate(lines) if _has_box(l) and _UNIT_ONLY.match(_normalise(l.text))]
    pairs: list[tuple[float, int, int]] = []
    for ni, n in numbers:
        for ui, u in units:
            gap = _gap_between(n, u)
            if gap is not None:
                pairs.append((gap, ni, ui))
    pairs.sort()

    used_n: set[int] = set()
    used_u: set[int] = set()
    readings: list[MfdReading] = []
    for _, ni, ui in pairs:
        if ni in used_n or ui in used_u:
            continue
        match = _NUMBER_ONLY.match(_normalise(lines[ni].text))
        value = _to_decimal(match.group(1)) if match else None
        if value is None:
            continue
        used_n.add(ni)
        used_u.add(ui)
        readings.append(
            MfdReading(
                value,
                ReadingKind.SIMPLE,
                f"{lines[ni].text} {lines[ui].text}",
                min(lines[ni].score, lines[ui].score),
                candidate_index,
                lines[ni].rotation,
                _union_bbox(lines[ni], lines[ui]),
            )
        )
    return readings


def parse_lines(lines: Sequence[OcrLine], candidate_index: int = 0) -> list[MfdReading]:
    """All MFD readings found in one OCR pass over one candidate."""
    readings: list[MfdReading] = []
    for line in lines:
        readings.extend(_same_line_readings(line, candidate_index))
    readings.extend(_cross_line_readings(lines, candidate_index))
    return readings
