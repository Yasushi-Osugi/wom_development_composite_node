# -*- coding: utf-8 -*-
"""
資金の回転の日数（CCC）と、資金の出入りの現在価値（NPV）の計算（設計 段4 §5・§6）。画面の文は view_cash.py。

財務層（wom/finance）の計算の結果を、足して割り、割り引くだけ。財務層の計算はやり直さない。

    gather_flows(case)       1 つの案の、週の資金の出入りと、期間の後の予定の決済（決済の表と、投資の支払。一度ずつ）
    gather_cycle(case, vc)   在庫・売掛金・買掛金の週末の残高、売上・売上原価・取得、在庫の範囲の確かめ
    present_values(...)      ① 期間の中・② 期間の後・③ 合計（円、丸めない）
    cycle_days(...)          DIO・DSO・DPO・CCC（日）。出せないものは None と理由

決まり：基準日は計算の最初の週の始まり。決済は週末に置く（最初の週は 7 日後）。PV ＝ 出入り ÷ (1 ＋ r)^(日数 ÷ 365)。
DPO の分母は取得（仕入・加工・運賃・関税）。売上原価で代わりにしない。平均は四半期の週末の平均。0 で埋めない。
"""
from __future__ import annotations

import math
import os
from typing import Dict, List, Optional, Tuple

from wom.finance import cash as K
from wom.finance.weeks import week_ord

NO_TRADE = "対象の取引なし"
UNKNOWN = "未算定"
TOL = 1e-3
YEN = 1.0                     # 照合の許す差（円）
PARTS = (("dio", "inventory", "cogs", "売上原価"), ("dso", "receivable", "revenue", "売上"),
         ("dpo", "payable", "acquisition", "取得"))
PART_NAME = {"dio": "在庫日数", "dso": "回収日数", "dpo": "支払日数", "ccc": "CCC"}
INVENTORY_FILE = "vc_inventory_weekly.csv"
SEPARATE_FILES = ("finance_investments.csv", "finance_commitments.csv")


# ── 財務層の結果から取る ────────────────────────────────────────────────
def gather_flows(case: dict, inputs_dir: str = "") -> dict:
    """The dated cash of one case (increment.case_result). gaps: why the payments after the plan are not all known."""
    r = case["result"]
    w, st, m = r["weekly"], r["settlements"], r["metrics"]
    gaps: List[str] = []
    after = st[st.status.isin([K.ST_PENDING, K.ST_OPEN_AFTER])]
    pend = [{"week": k, "cash": float(v), "kind": "settlement"} for k, v in after.groupby("settle_week").cash.sum().items()]
    s_in, s_out = float(after.loc[after.cash > 0, "cash"].sum()), -float(after.loc[after.cash < 0, "cash"].sum())
    end = week_ord(m["eval_end"])
    inv = case.get("investments") or []
    late = [x for x in inv if week_ord(x["payment_week"]) > end and week_ord(x["decide_week"]) <= end]
    pend += [{"week": x["payment_week"], "cash": -float(x["amount_v"]), "kind": "investment"} for x in late]
    # 財務層の合計との照合（一度ずつ数えたか）
    if (abs(s_in - m["pending_in"]) > YEN or abs(s_out - m["pending_out"]) > YEN
            or abs(sum(x["amount_v"] for x in late) - case.get("investment_pending_out", 0.0)) > YEN):
        gaps.append("期間の後の決済の合計が、財務層の合計と合わない")
    both = {x["investment_id"] for x in inv} & (set(st.cost_item) - {""})
    if both:
        gaps.append(f"{'・'.join(sorted(both))} が、決済の表と投資の表の両方にある（二重に数えるおそれ）")
    if not inv and inputs_dir:                          # 案の作業に投資や固定費の表があるのに、計画の側で読んでいない
        got = [f for f in SEPARATE_FILES if os.path.exists(os.path.join(inputs_dir, f))]
        if got:
            gaps.append(f"案の作業に {'・'.join(got)} があるが、この計画では読んでいない")
    return {"weeks": w.week.tolist(), "cash_flow": [float(x) for x in w.cash_flow],
            "pending": sorted(pend, key=lambda x: (x["week"], x["kind"])),
            "pending_in": float(m["pending_in"]), "pending_out": float(m["pending_out"]),
            "investment_pending_out": float(case.get("investment_pending_out", 0.0)),
            "end_inventory": float(w.inventory.iloc[-1]), "end_fixed_asset": float(w.fixed_asset.iloc[-1]), "gaps": gaps}


FUNDING_KEYS = ("inventory", "receivable", "payable", "prepaid_expense", "accrued_expense", "fixed_asset")


def gather_funding(inc: dict, base: dict, case: dict) -> dict:
    """増産の必要資金の中身：財務層の増分（increment）の週の系列の、資金がいちばん苦しい週の値（円。計算し直さない）。
    opening は、計算の開始の時点の残高の増分（照合 A4 と同じもの）。"""
    w = inc["weekly"]
    i = int(w.cum_cf.to_numpy(dtype=float).argmin())
    ob = {k: float(case["result"]["opening"][k]) - float(base["result"]["opening"][k]) for k in FUNDING_KEYS}
    return {"week": str(w.week.iloc[i]), "cum_profit": float(w.cum_profit.iloc[i]), "cum_cf": float(w.cum_cf.iloc[i]),
            "balances": {k: float(w[k].iloc[i]) for k in FUNDING_KEYS}, "opening": ob,
            "required": float(inc["metrics"]["required_funding"]), "cost": float(inc["metrics"]["additional_cost_window"]),
            "cost_weeks": int((w.cost_accrual.abs() > TOL).sum())}


def funding_effects(fd: dict) -> dict:
    """gather_funding の残高を、資金への影響（円、＋は資金が残る向き）にして足す。{"start": 期首の差の戻し, "effects", "total"}。
    total は累積の資金と同じはず（照合 A4 と同じ式）。増産の費用は累積の損益に入っているので、ここでは引かない。"""
    sign = {"payable": 1, "accrued_expense": 1}        # 残高が増えると資金が残るもの。ほかは、増えた分だけ資金が出ている
    eff = {k: sign.get(k, -1) * v for k, v in fd["balances"].items()}
    start = -math.fsum(sign.get(k, -1) * v for k, v in fd["opening"].items())
    return {"start": start, "effects": eff, "total": math.fsum([fd["cum_profit"], start] + list(eff.values()))}


def inventory_scope(weekly, vc_dir: str) -> dict:
    """財務層の在庫（取得 − 売上原価）を、台帳の在庫の表（グループが持つ分、保管中と輸送中、原料と完成品）と週ごとに照らす。"""
    import pandas as pd
    path = os.path.join(vc_dir, INVENTORY_FILE)
    if not os.path.exists(path):
        return {"ok": False, "kinds": [], "reasons": [f"台帳の在庫の表（{INVENTORY_FILE}）が無く、在庫の範囲を確かめられない"]}
    d = pd.read_csv(path, usecols=["week", "location_kind", "item", "valued", "external", "lots", "group_hq"])
    own = d[d.external == 0]
    why = []
    n = int(((own.valued == 0) & (own.lots > 0)).sum())
    if n:
        why.append(f"額の付いていないグループの在庫が、台帳に {n} 行ある")
    got = own.groupby("week").group_hq.sum().reindex(weekly.week).fillna(0.0).to_numpy()
    gap = float(abs(got - weekly.inventory.to_numpy()).max())
    if gap > YEN:
        why.append(f"財務層の在庫と台帳の在庫が、週で最大 {gap:,.0f} 円違う")
    kinds = sorted({(i.split(":")[0], k) for i, k in zip(own["item"], own["location_kind"])})
    return {"ok": not why, "kinds": [list(x) for x in kinds], "reasons": why}


def gather_cycle(case: dict, vc_dir: str) -> dict:
    """The weekly balances and flows of one case for the CCC, and the check of the scope of the inventory."""
    w, ev = case["result"]["weekly"], case["events"]
    out = {"weeks": w.week.tolist()}
    for k in ("inventory", "receivable", "payable"):
        out[k] = [float(x) for x in w[k]]
    for k in ("revenue", "cogs", "acquisition"):
        s = ev[ev.kind == k].groupby("week").amount_hq.sum()
        out[k] = [float(s.get(x, 0.0)) for x in out["weeks"]]
    out["scope"] = inventory_scope(w, vc_dir)
    return out


# ── 現在価値 ───────────────────────────────────────────────────────────
def present_value(cash: float, days: float, rate: float) -> float:
    return cash / (1.0 + rate) ** (days / 365.0)


def present_values(flows: dict, rate: float, overhead: Optional[List[float]] = None) -> dict:
    """{"weekly": 週ごとの現在価値, "inside": ①, "after": ② か None, "total": ③ か None, "last_week"}（円、丸めない）。
    overhead: 間接部門の費用の週の支払（案と基準で同じものを引く）。期首の資金・資金枠は、入る所が無い。"""
    start = week_ord(flows["weeks"][0])
    oh = overhead if overhead is not None else [0.0] * len(flows["weeks"])
    weekly = [present_value(c - o, 7 * (i + 1), rate) for i, (c, o) in enumerate(zip(flows["cash_flow"], oh))]
    inside = math.fsum(weekly)
    out = {"weekly": weekly, "inside": inside, "after": None, "total": None,
           "last_week": max((x["week"] for x in flows["pending"]), key=week_ord, default="")}
    if not flows["gaps"]:
        out["after"] = math.fsum(present_value(x["cash"], 7 * (week_ord(x["week"]) - start + 1), rate)
                                 for x in flows["pending"])
        out["total"] = inside + out["after"]
    return out


# ── 回転の日数 ──────────────────────────────────────────────────────────
def days(stock: List[Optional[float]], flow: List[Optional[float]], n_days: int, flow_name: str
         ) -> Tuple[Optional[float], str]:
    """(日数, 理由)：週末の残高の平均 ÷ 期間の合計 × 日数。欠けた週・分母が 0 か負のときは None と理由。"""
    if not stock or len(stock) != len(flow) or any(x is None or math.isnan(x) for x in list(stock) + list(flow)):
        return None, f"{UNKNOWN}：欠けた週がある"
    den = math.fsum(flow)
    if abs(den) <= TOL:
        return None, NO_TRADE if max(abs(x) for x in stock) <= TOL else f"{UNKNOWN}：当期の{flow_name}が0"
    if den < 0:
        return None, f"{UNKNOWN}：当期の{flow_name}が負"
    return math.fsum(stock) / len(stock) / den * n_days, ""


def cycle_days(cycle: dict, weeks: List[str]) -> Dict[str, tuple]:
    """{"dio", "dso", "dpo", "ccc"}: (日数 か None, 理由) for the weeks of one quarter."""
    pos = {w: i for i, w in enumerate(cycle["weeks"])}
    get = lambda k: [cycle[k][pos[w]] if w in pos else None for w in weeks]
    out = {p: days(get(stock), get(flow), 7 * len(weeks), name) for p, stock, flow, name in PARTS}
    miss = [PART_NAME[p] for p, *_ in PARTS if out[p][0] is None]
    if miss:
        out["ccc"] = (None, f"{UNKNOWN}：{'・'.join(miss)}が出せない")
    elif not cycle["scope"]["ok"]:
        out["ccc"] = (None, f"{UNKNOWN}：対象の在庫の範囲が足りない")
    else:
        out["ccc"] = (out["dio"][0] + out["dso"][0] - out["dpo"][0], "")
    return out
