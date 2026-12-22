# -*- coding: utf-8 -*-
"""
前提の表（finance_params.csv）：列 key, value, nature, source, reason。

key：
    opening_cash        期首資金 B_open（円）。行が無ければ 0（設計書 §4.3 の既定。表示では「既定」）
    min_cash            最低維持資金 M（円）。行が無ければ 0（同上）
    credit_line         総資金枠 T（円）：この事業に使える、期首資金 B_open を含む総額（B_open は T の内数）。
                        空なら「足りる／足りない」を言わない。T < B_open なら計算はするが判定しない（直し その 2）
    calc_start_week     計算の開始週（K2）。行が無ければ Value Chain の計画期間の最初の週（既定）
    eval_end_week       評価期間の終わりの週。行が無ければ計画期間の最後の週（既定）
    collect_lag:<販路>   回収ラグ（週、0 以上の整数）。既定なし：未設定の販路があれば計算しない
    pay_lag:<費目>       支払ラグ（週、family ごと）。既定なし：未設定の費目があれば計算しない

nature（値の性質）：観測・推計・仮定 のどれか。0 週のラグも明示的に採用した仮定として書く。
"""
from __future__ import annotations

import csv
import io
import os
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Tuple

from wom.finance import FinanceError
from wom.finance.weeks import is_week, week_ord

PARAMS_FILE = "finance_params.csv"
COLS = ["key", "value", "nature", "source", "reason"]
NATURES = ("観測", "推計", "仮定")
DEFAULT_NATURE = "既定"
MONEY_KEYS = ("opening_cash", "min_cash", "credit_line")
WEEK_KEYS = ("calc_start_week", "eval_end_week")
COMMON_KEYS = MONEY_KEYS + WEEK_KEYS            # the same for every case drawn together (設計書 §4.5)
COLLECT, PAY = "collect_lag:", "pay_lag:"
LABEL = {"opening_cash": "期首資金", "min_cash": "最低維持資金", "credit_line": "総資金枠（期首資金を含む）",
         "calc_start_week": "計算の開始週", "eval_end_week": "評価期間の終わりの週"}


def additional_capacity(p: "Params") -> Optional[float]:
    """追加で使える額 ＝ T − B_open (None when 総資金枠 is not entered; negative when T < B_open)."""
    return None if p.credit_line is None else p.credit_line - p.opening_cash


def key_label(key: str) -> str:
    if key.startswith(COLLECT):
        return f"回収ラグ（{key[len(COLLECT):]}）"
    if key.startswith(PAY):
        return f"支払ラグ（{key[len(PAY):]}）"
    return LABEL.get(key, key)


def read_rows(path: str) -> List[dict]:
    """The rows of a premises file as text (an absent file = no rows)."""
    if not path or not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        text = f.read().decode("utf-8-sig")
    rd = csv.DictReader(io.StringIO(text, newline=""))
    miss = [c for c in ("key", "value") if c not in (rd.fieldnames or [])]
    if miss:
        raise FinanceError(f"{path}: 列 {miss} がありません（列は {COLS}）")
    return [{c: (r.get(c) or "").strip() for c in COLS} for r in rd]


def write_rows(path: str, rows: List[dict]) -> None:
    buf = io.StringIO(newline="")
    wr = csv.DictWriter(buf, fieldnames=COLS, lineterminator="\n")
    wr.writeheader()
    for r in rows:
        wr.writerow({c: (r.get(c) or "") for c in COLS})
    with open(path, "wb") as f:
        f.write(buf.getvalue().encode("utf-8"))


def check_row(r: dict, where: str = "") -> dict:
    """One row checked and normalized; raises FinanceError (what / where / how to fix)."""
    k, v, n = r.get("key", "").strip(), str(r.get("value", "")).strip(), r.get("nature", "").strip()
    at = f"{where}{key_label(k)}（{k}）" if k else where
    if not k:
        raise FinanceError(f"{where}key が空の行があります")
    if not (k in COMMON_KEYS or (k.startswith(COLLECT) and k[len(COLLECT):]) or (k.startswith(PAY) and k[len(PAY):])):
        raise FinanceError(f"{at}：知らない key です。使える key：{list(COMMON_KEYS)}、collect_lag:<販路>、pay_lag:<費目>")
    if n and n not in NATURES:
        raise FinanceError(f"{at}：値の性質 {n!r} は {list(NATURES)} のどれかにしてください")
    if k in MONEY_KEYS:
        if v == "":
            if k != "credit_line":
                raise FinanceError(f"{at}：値が空です（0 なら 0 と書く）")
        else:
            try:
                d = Decimal(v.replace(",", ""))
            except InvalidOperation:
                raise FinanceError(f"{at}：{v!r} は数ではありません")
            if d < 0 and k != "opening_cash":
                raise FinanceError(f"{at}：{v} は負です。0 以上にしてください")
            v = str(int(d)) if d == d.to_integral_value() else format(d.normalize(), "f")
    elif k in WEEK_KEYS:
        if not is_week(v):
            raise FinanceError(f"{at}：{v!r} は週のラベルではありません（例 2027-W01）")
    else:
        if v == "":
            raise FinanceError(f"{at}：ラグが空です（0 週も仮定として 0 と書く）")
        try:
            d = Decimal(v)
        except InvalidOperation:
            raise FinanceError(f"{at}：ラグ {v!r} は数ではありません")
        if d < 0 or d != d.to_integral_value():
            raise FinanceError(f"{at}：ラグ {v} は 0 以上の整数（週）にしてください")
        v = str(int(d))
    if not n:
        raise FinanceError(f"{at}：値の性質（観測・推計・仮定）が空です")
    return {"key": k, "value": v, "nature": n, "source": r.get("source", "").strip(),
            "reason": r.get("reason", "").strip()}


def check_rows(rows: List[dict], where: str = "") -> List[dict]:
    out, seen = [], set()
    for i, r in enumerate(rows, start=1):
        x = check_row(r, f"{where}{i} 行目 ")
        if x["key"] in seen:
            raise FinanceError(f"{where}key {x['key']} が 2 行あります")
        seen.add(x["key"])
        out.append(x)
    return out


@dataclass
class Params:
    opening_cash: float
    min_cash: float
    credit_line: Optional[float]
    calc_start: str
    eval_end: str
    collect_lag: Dict[str, int]
    pay_lag: Dict[str, int]
    table: List[dict] = field(default_factory=list)     # every premise as shown: key, label, value, nature, source, reason

    def common(self) -> Tuple:
        return (self.opening_cash, self.min_cash, self.credit_line, self.calc_start, self.eval_end)


def resolve(rows: List[dict], horizon: Tuple[str, str]) -> Params:
    """The premises with the defaults of the design §4.3 filled in (and marked 既定). Raises FinanceError."""
    rows = check_rows(rows)
    by = {r["key"]: r for r in rows}
    table = []

    def get(k, default, why):
        if k in by:
            r = dict(by[k])
        else:
            r = {"key": k, "value": default, "nature": DEFAULT_NATURE, "source": "設計書 §4.3" if k in MONEY_KEYS
                 else "Value Chain の計画期間", "reason": why}
        r["label"] = key_label(k)
        table.append(r)
        return r["value"]

    oc = float(get("opening_cash", "0", "行が無いので既定の 0"))
    mc = float(get("min_cash", "0", "行が無いので既定の 0"))
    cl = get("credit_line", "", "未入力：不足額だけを示し、足りる／足りないは言わない")
    st = get("calc_start_week", horizon[0], "行が無いので計画期間の最初の週（助走を含めて取引を追う）")
    en = get("eval_end_week", horizon[1], "行が無いので計画期間の最後の週")
    if week_ord(en) < week_ord(st):
        raise FinanceError(f"評価期間の終わり {en} が計算の開始 {st} より前です")
    cll = {k[len(COLLECT):]: int(r["value"]) for k, r in by.items() if k.startswith(COLLECT)}
    pl = {k[len(PAY):]: int(r["value"]) for k, r in by.items() if k.startswith(PAY)}
    for k in sorted(by):
        if k.startswith((COLLECT, PAY)):
            table.append(dict(by[k], label=key_label(k)))
    return Params(oc, mc, float(cl) if cl != "" else None, st, en, cll, pl, table)
