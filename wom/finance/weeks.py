# -*- coding: utf-8 -*-
"""ISO 週のラベル（2027-W01）と通し番号の変換。週の足し算はここだけで行う。"""
from __future__ import annotations

import datetime
import re

from wom.finance import FinanceError

_WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$")


def week_ord(label: str) -> int:
    """A serial number of the ISO week (consecutive weeks differ by 1)."""
    m = _WEEK_RE.match(str(label).strip())
    if not m:
        raise FinanceError(f"週 {label!r} は週のラベルではありません（例 2027-W01）")
    try:
        d = datetime.date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)
    except ValueError:
        raise FinanceError(f"週 {label!r} は存在しない週です")
    return (d.toordinal() - 1) // 7


def week_label(o: int) -> str:
    y, w, _d = datetime.date.fromordinal(int(o) * 7 + 1).isocalendar()
    return f"{y}-W{w:02d}"


def is_week(label) -> bool:
    try:
        week_ord(label)
    except FinanceError:
        return False
    return True


def week_range(a: str, b: str):
    return [week_label(o) for o in range(week_ord(a), week_ord(b) + 1)]
