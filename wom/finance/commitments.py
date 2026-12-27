# -*- coding: utf-8 -*-
"""
財務層 第 2 段 段 2：固定費と投資（依頼書 段 2、設計書 §3.2）。

固定費込みの営業利益 ＝ P0 − 案の追加費用 − まだ P0 に入っていない固定費 − 償却

入力（案のフォルダの inputs/。どちらも実行の hash・比較の hash に入らない。無ければ何もしない）：

  finance_commitments.csv   費用の約束。1 行 ＝ 1 つの費目（cost_item）
      列：cost_item, kind, start_week, end_week, weekly_amount, currency, stop_weeks, cancel_fee, category,
          nature, source, note
      kind = 追加費用   inputs/fixed_cost.csv の行（同じ cost_item）に、やめるときの条件だけを足す。金額・週は
                         fixed_cost.csv が持つので、この行の start_week・end_week・weekly_amount・currency は空にする
                         （同じ金額を 2 か所に持たない。書いてあれば止める）
      kind = 固定費     まだ P0 に入っていない固定費。金額と週はこの行が持つ（fixed_cost.csv に同じ費目があれば止める）
                         category：P0 との関係。台帳の費用の費目名（例 warehouse_cost）なら「P0 に既にある」ので
                         二重として止める。P0 に無いと確かめた費用は not_in_p0 と書く（空欄は止める）
      支払ラグ：前提 pay_lag:<cost_item>（第 1 段の前提の表。ラグは 1 か所）。未設定なら計算しない
      stop_weeks（やめると決めてから費用が止まるまでの週数）・cancel_fee（途中でやめたときだけ追加に払う金額。解約金など。既に払った金額は入れない）：
          空欄は「未設定」。0 としない（やめたときの費用を出さない）

  finance_investments.csv   投資。1 行 ＝ 1 件
      列：investment_id, decide_week, payment_week, use_start_week, use_weeks, amount, residual, currency,
          nature, source, note
      償却は、使用開始週から use_weeks 週で (amount − residual) を均等に割る。損益には償却、資金には支払額
      （支払週に一度）。固定資産の残高 ＝ 支払った額 − 償却の累計。residual が空欄なら「未設定」で計算しない

やめたときの費用 ＝ 週額 ×（気づくまでの週数 ＋ 止まるまでの週数）＋ 解約の追加払い。
上限は、最後まで続けた額（週額 × 残り週数）。最後まで続ければ解約の追加払いは無いので、上限に足さない
（GPT-MC君の独立確認 2026-12-27）。気づくまでの週数は入力。
"""
from __future__ import annotations

import csv
import io
import os
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from wom.finance import FinanceError
from wom.finance.params import NATURES
from wom.finance.weeks import is_week, week_label, week_ord, week_range

COMMIT_FILE = "finance_commitments.csv"
INVEST_FILE = "finance_investments.csv"
COMMIT_COLS = ["cost_item", "kind", "start_week", "end_week", "weekly_amount", "currency", "stop_weeks", "cancel_fee",
               "category", "nature", "source", "note"]
INVEST_COLS = ["investment_id", "decide_week", "payment_week", "use_start_week", "use_weeks", "amount", "residual",
               "currency", "nature", "source", "note"]
KIND_ADD, KIND_FIXED = "追加費用", "固定費"
NOT_IN_P0 = "not_in_p0"
UNSET = "未設定"


def _read(path: str, cols: List[str]) -> List[dict]:
    if not path or not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        text = f.read().decode("utf-8-sig")
    rd = csv.DictReader(io.StringIO(text, newline=""))
    miss = [c for c in cols if c not in (rd.fieldnames or [])]
    if miss:
        raise FinanceError(f"{path}：列 {miss} がありません（列は {cols}）")
    return [{c: (r.get(c) or "").strip() for c in cols} for r in rd]


def read_commitments(path: str) -> List[dict]:
    return _read(path, COMMIT_COLS)


def read_investments(path: str) -> List[dict]:
    return _read(path, INVEST_COLS)


def _num(v: str, what: str, *, integer=False, allow_blank=False) -> Optional[float]:
    if v == "":
        if allow_blank:
            return None
        raise FinanceError(f"{what} が空です")
    try:
        d = Decimal(v.replace(",", ""))
    except InvalidOperation:
        raise FinanceError(f"{what} {v!r} は数ではありません")
    if d < 0:
        raise FinanceError(f"{what} {v} は負です")
    if integer and d != d.to_integral_value():
        raise FinanceError(f"{what} {v} は整数（週）にしてください")
    return float(d)


def _week(v: str, what: str) -> str:
    if not is_week(v):
        raise FinanceError(f"{what} {v!r} は週のラベルではありません（例 2027-W01）")
    return v


# ── 費用の約束 ──────────────────────────────────────────────────────────
def check_commitments(rows: List[dict], fc_rows: List[dict], hq_currency: str,
                      p0_families) -> List[dict]:
    """The commitment rows checked against the case's additional cost rows (fixed_cost.csv) and the families of the
    ledger expense lines already in P0. Raises FinanceError (what / where / how to fix). Each returned row has
    weekly (float), start, end, stop_weeks / cancel fee (float or None = 未設定)."""
    fc = {(r.get("cost_item") or "").strip(): r for r in fc_rows or []}
    out, seen = [], set()
    for i, r in enumerate(rows, start=1):
        at = f"{COMMIT_FILE} {i} 行目（{r['cost_item'] or '費目なし'}）"
        item = r["cost_item"]
        if not item:
            raise FinanceError(f"{at}：cost_item が空です")
        if item in seen:
            raise FinanceError(f"{at}：cost_item {item} が 2 行あります")
        seen.add(item)
        if r["nature"] not in NATURES:
            raise FinanceError(f"{at}：値の性質 {r['nature']!r} は {list(NATURES)} のどれかにしてください")
        x = dict(r)
        x["stop_weeks_v"] = _num(r["stop_weeks"], f"{at}：stop_weeks", integer=True, allow_blank=True)
        x["cancel_fee_v"] = _num(r["cancel_fee"], f"{at}：cancel_fee", allow_blank=True)
        if r["kind"] == KIND_ADD:
            if item not in fc:
                raise FinanceError(f"{at}：kind={KIND_ADD} だが、案の追加費用（fixed_cost.csv）に {item} の行がない")
            dup = [c for c in ("start_week", "end_week", "weekly_amount", "currency") if r[c]]
            if dup:
                raise FinanceError(f"{at}：{dup} は fixed_cost.csv が持つ値です。同じ金額・週を 2 か所に持たない"
                                   "（この行では空にする）")
            f = fc[item]
            x.update(start=f["paid_start_week"], end=f["paid_end_week"], weekly=f["weekly_amount"],
                     currency=f["currency"])
        elif r["kind"] == KIND_FIXED:
            if item in fc:
                raise FinanceError(f"{at}：{item} は案の追加費用（fixed_cost.csv）にもある。同じ金額を 2 か所に持たない")
            cat = r["category"]
            if cat == "":
                raise FinanceError(f"{at}：category が空です。P0 に無いと確かめた費用は {NOT_IN_P0}、P0 に既にある費目なら"
                                   "その費目名を書く（0 や空で決めない）")
            if cat in p0_families or item in p0_families:
                raise FinanceError(f"{at}：費目 {cat if cat in p0_families else item} は P0 に既に入っている（台帳の"
                                   "費用の行がある）。固定費として入れると二重になる")
            if cat != NOT_IN_P0:
                raise FinanceError(f"{at}：category {cat!r} は台帳の費用の費目にない。P0 に無いなら {NOT_IN_P0} と書く")
            x.update(start=_week(r["start_week"], f"{at}：start_week"), end=_week(r["end_week"], f"{at}：end_week"),
                     weekly=r["weekly_amount"], currency=r["currency"])
            if week_ord(x["end"]) < week_ord(x["start"]):
                raise FinanceError(f"{at}：end_week が start_week より前です")
        else:
            raise FinanceError(f"{at}：kind {r['kind']!r} は {KIND_ADD} か {KIND_FIXED}")
        if x["weekly"] == "":
            raise FinanceError(f"{at}：週額が未設定（空欄）")
        if x["currency"] != hq_currency:
            raise FinanceError(f"{at}：通貨 {x['currency']} が報告通貨 {hq_currency} でない")
        x["weekly_v"] = _num(x["weekly"], f"{at}：週額")
        x["weeks_v"] = len(week_range(x["start"], x["end"]))
        out.append(x)
    return out


def fixed_cost_events(rows: List[dict], case: str, horizon_start: str) -> pd.DataFrame:
    """Expense events of the commitments of kind 固定費 (paid at week + pay_lag:<cost_item>, like the raise cost)."""
    from wom.finance.cash import EVENT_COLS
    s0 = week_ord(horizon_start)
    evs = []
    for x in rows:
        if x["kind"] != KIND_FIXED:
            continue
        for wk in week_range(x["start"], x["end"]):
            evs.append({"case": case, "week_index": week_ord(wk) - s0, "week": wk, "kind": "expense",
                        "family": x["cost_item"], "amount_hq": x["weekly_v"], "lot_id": "", "line_id": f"{x['cost_item']}:{wk}",
                        "src_id": "", "source": "commitment", "channel": "", "scope": "fixed", "price_type": "fixed_cost",
                        "basis": "", "cost_item": x["cost_item"]})
    return pd.DataFrame(evs, columns=[c for c in EVENT_COLS if c != "event_id"])


def stop_cost(weekly: float, notice_weeks: int, stop_weeks: Optional[float], fee: Optional[float],
              remaining_weeks: int) -> dict:
    """やめたときの費用 ＝ 週額 ×（気づくまで ＋ 止まるまで）＋ 解約の追加払い。上限は 週額 × 残り週数
    （最後まで続けた額で頭打ち。解約しないので追加払いは無い）。止まるまでの週数・解約の追加払いが未設定なら値を出さない（0 としない）。"""
    if stop_weeks is None or fee is None:
        miss = [n for n, v in (("止まるまでの週数", stop_weeks), ("解約の追加払い", fee)) if v is None]
        return {"value": None, "status": UNSET, "missing": miss}
    run, to_end = notice_weeks + int(stop_weeks), weekly * int(remaining_weeks)
    capped = run >= remaining_weeks or weekly * run + fee > to_end        # やめるより、最後まで続けるほうが安いか同じ
    return {"value": to_end if capped else weekly * run + fee, "status": "計算した", "missing": [],
            "weeks_paid": int(remaining_weeks) if capped else run, "capped": capped}


def commitment_table(rows: List[dict], notice_weeks: Optional[int]) -> pd.DataFrame:
    """One row per commitment: the weekly amount, the weeks, the amount to the end, the stop cost (or 未設定)."""
    out = []
    for x in rows:
        full = x["weekly_v"] * x["weeks_v"]
        r = {"cost_item": x["cost_item"], "kind": x["kind"], "start_week": x["start"], "end_week": x["end"],
             "weekly_amount": x["weekly_v"], "weeks": x["weeks_v"], "amount_to_end": full,
             "stop_weeks": UNSET if x["stop_weeks_v"] is None else int(x["stop_weeks_v"]),
             "cancel_fee": UNSET if x["cancel_fee_v"] is None else x["cancel_fee_v"], "notice_weeks": notice_weeks,
             "nature": x["nature"], "source": x["source"]}
        if notice_weeks is None:
            r.update(stop_cost=None, stop_cost_status="気づくまでの週数が未入力")
        else:
            s = stop_cost(x["weekly_v"], notice_weeks, x["stop_weeks_v"], x["cancel_fee_v"], x["weeks_v"])
            r.update(stop_cost=s["value"], stop_cost_status=s["status"] + (
                "（" + "・".join(s["missing"]) + "）" if s["missing"] else ("（最後まで続けた額で頭打ち）"
                                                                          if s.get("capped") else "")))
        out.append(r)
    return pd.DataFrame(out)


# ── 投資 ──────────────────────────────────────────────────────────────
def check_investments(rows: List[dict], hq_currency: str) -> List[dict]:
    out, seen = [], set()
    for i, r in enumerate(rows, start=1):
        at = f"{INVEST_FILE} {i} 行目（{r['investment_id'] or 'ID なし'}）"
        if not r["investment_id"]:
            raise FinanceError(f"{at}：investment_id が空です")
        if r["investment_id"] in seen:
            raise FinanceError(f"{at}：investment_id {r['investment_id']} が 2 行あります")
        seen.add(r["investment_id"])
        if r["nature"] not in NATURES:
            raise FinanceError(f"{at}：値の性質 {r['nature']!r} は {list(NATURES)} のどれかにしてください")
        if r["currency"] != hq_currency:
            raise FinanceError(f"{at}：通貨 {r['currency']} が報告通貨 {hq_currency} でない")
        x = dict(r)
        for c in ("decide_week", "payment_week", "use_start_week"):
            _week(r[c], f"{at}：{c}")
        if week_ord(r["payment_week"]) < week_ord(r["decide_week"]):
            raise FinanceError(f"{at}：payment_week が decide_week より前です")
        x["use_weeks_v"] = _num(r["use_weeks"], f"{at}：use_weeks", integer=True)
        if x["use_weeks_v"] <= 0:
            raise FinanceError(f"{at}：use_weeks は 1 以上")
        x["amount_v"] = _num(r["amount"], f"{at}：amount")
        x["residual_v"] = _num(r["residual"], f"{at}：residual", allow_blank=True)
        if x["residual_v"] is not None and x["residual_v"] > x["amount_v"]:
            raise FinanceError(f"{at}：residual が amount より大きい")
        out.append(x)
    return out


def investment_unset(rows: List[dict]) -> List[str]:
    return [f"投資 {x['investment_id']}：残存額が未設定（空欄）。償却を計算しない（0 としない）"
            for x in rows if x["residual_v"] is None]


def investment_weekly(rows: List[dict], lo: int, n: int) -> Tuple[pd.DataFrame, float]:
    """Per week lo .. lo+n-1: payment (cash out), depreciation (P&L), fixed asset at the week end; and the opening
    asset (payments and depreciation before lo). Requires every residual (investment_unset empty)."""
    pay = np.zeros(n)
    dep = np.zeros(n)
    pay0 = dep0 = 0.0
    for x in rows:
        po = week_ord(x["payment_week"])
        if po < lo:
            pay0 += x["amount_v"]
        elif po < lo + n:
            pay[po - lo] += x["amount_v"]
        per = (x["amount_v"] - x["residual_v"]) / x["use_weeks_v"]
        u = week_ord(x["use_start_week"])
        for k in range(int(x["use_weeks_v"])):
            o = u + k
            if o < lo:
                dep0 += per
            elif o < lo + n:
                dep[o - lo] += per
    asset0 = pay0 - dep0
    asset = asset0 + np.cumsum(pay) - np.cumsum(dep)
    return pd.DataFrame({"investment_payment": pay, "depreciation": dep, "fixed_asset": asset}), asset0


def unrecovered(rows: List[dict], week: str) -> List[dict]:
    """投資の未回収額 at the end of `week`: the committed amount (from the decision week) − the depreciation to date −
    the residual (別の行に出す。やめたときの費用には入れない)."""
    t = week_ord(week)
    out = []
    for x in rows:
        committed = x["amount_v"] if t >= week_ord(x["decide_week"]) else 0.0
        per = (x["amount_v"] - (x["residual_v"] or 0.0)) / x["use_weeks_v"]
        used = max(0, min(int(x["use_weeks_v"]), t - week_ord(x["use_start_week"]) + 1))
        out.append({"investment_id": x["investment_id"], "week": week, "committed": committed,
                    "depreciation_to_date": per * used if committed else 0.0,
                    "residual": x["residual_v"],
                    "unrecovered": (committed - per * used - (x["residual_v"] or 0.0)) if committed else 0.0})
    return out
