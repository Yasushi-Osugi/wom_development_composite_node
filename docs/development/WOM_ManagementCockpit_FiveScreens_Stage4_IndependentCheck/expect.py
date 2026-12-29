# -*- coding: utf-8 -*-
"""段4 の CCC と NPV の期待値を、Code君の出力を見る前に、設計の式から別に計算する（設計担当、2026-12-29）。

元の系列（週の資金・残高・イベント・決済）は財務層（wom/finance.increment.case_result）と間接部門の費用
（wom/plan_cockpit/overhead.compute）から読む。ここで別に書いたのは、四半期の切り方・CCC の式・現在価値の式・
①〜④のまとめだけ。財務層の系列そのものの正しさは、ここでは確かめていない。

    python -m docs.development.WOM_ManagementCockpit_FiveScreens_Stage4_IndependentCheck.expect
"""
import csv
import os
import sys

import numpy as np

sys.path.insert(0, os.getcwd())
from wom.finance import increment as I                      # noqa: E402
from wom.finance import cash as K                           # noqa: E402
from wom.finance.weeks import week_ord                      # noqa: E402
from wom.plan_cockpit import plan as PL                     # noqa: E402
from wom.plan_cockpit import overhead as OH                 # noqa: E402
from wom.cockpit import compare_view_model as V             # noqa: E402

OUT = os.path.dirname(os.path.abspath(__file__))
plan = PL.read_plan("data/plans/cosmetics-sg-th")


def quarter_of(w):
    y, n = int(w[:4]), int(w[6:])
    if w < "2027-W01" and y == 2026:
        return "2026"
    q = min(4, (n - 1) // 13 + 1)
    return f"{str(y)[2:]}Q{q}"


def case(ws, cid, rows):
    c = V.cash_case(ws, cid)
    fc = rows if rows is not None else c["fixed_cost"]
    r = I.case_result(cid, c["vc_dir"], fc, plan["finance_params_rows"], c["hq"], c["name"])
    assert r["computed"], r["reasons"]
    return r


def pv(cash, days, rate):
    return float(np.sum(np.asarray(cash, float) / (1.0 + rate) ** (np.asarray(days, float) / 365.0)))


rows_ccc, rows_npv = [], []
for opt, ws in (("expected", "output/judgment_trial/ws_100"), ("minus20", "output/judgment_trial/ws_80")):
    res = {cid: case(ws, cid, rows) for cid, rows in (("C03", plan["cost_rows"]), ("C01", None))}
    # ---- CCC（案 C03）
    r = res["C03"]
    w = r["result"]["weekly"]
    weeks = w.week.tolist()
    qs = [quarter_of(x) for x in weeks]
    ev = r["events"]
    eq = {}
    s, e = week_ord(weeks[0]), week_ord(weeks[-1])
    for wk, kind, amt in zip(ev.week, ev.kind, ev.amount_hq):
        o = week_ord(wk)
        if s <= o <= e:
            eq.setdefault((quarter_of(wk), kind), 0.0)
            eq[(quarter_of(wk), kind)] += float(amt)
    for q in dict.fromkeys(qs):
        m = [i for i, x in enumerate(qs) if x == q]
        D = 7 * len(m)
        inv, ar, ap = (float(np.mean(w[c].to_numpy()[m])) for c in ("inventory", "receivable", "payable"))
        cogs, rev, acq = (eq.get((q, k), 0.0) for k in ("cogs", "revenue", "acquisition"))
        dio = inv / cogs * D if cogs > 0 else None
        dso = ar / rev * D if rev > 0 else None
        dpo = ap / acq * D if acq > 0 else None
        ccc = dio + dso - dpo if None not in (dio, dso, dpo) else None
        rows_ccc.append([opt, q, len(m), D, round(inv), round(ar), round(ap), round(cogs), round(rev), round(acq),
                         *(None if x is None else round(x, 2) for x in (dio, dso, dpo, ccc)),
                         round(float(w.inventory.iloc[m[-1]])), round(float(w.receivable.iloc[m[-1]])),
                         round(float(w.payable.iloc[m[-1]]))])
    # ---- NPV（案と基準、AI の比率 ramp）
    for rate in (0.0, 0.05, 0.08, 0.12):
        vals = {}
        for cid, r in res.items():
            w = r["result"]["weekly"]
            weeks = w.week.tolist()
            oh = OH.compute(plan["overhead_rows"], "ramp", weeks)
            assert oh["computed"], oh["reasons"]
            k = np.arange(len(weeks))
            cf_in = w.cash_flow.to_numpy(float) - np.asarray(oh["weekly"], float)
            if "investment_payment" in w.columns:
                pass                                   # 投資の支払は cash_flow に入っている（_add_investments）
            p1 = pv(cf_in, 7 * (k + 1), rate)
            st = r["result"]["settlements"]
            pend = st[st.status.isin([K.ST_PENDING, K.ST_OPEN_AFTER])]
            s0 = week_ord(weeks[0])
            days = [7 * (week_ord(x) - s0 + 1) for x in pend.settle_week]
            p2 = pv(pend.cash.to_numpy(float), days, rate) - r["investment_pending_out"] * 0.0  # 投資の後の支払は無い前提を下で確かめる
            assert r["investment_pending_out"] == 0.0, r["investment_pending_out"]
            last = max(pend.settle_week, key=week_ord) if len(pend) else ""
            vals[cid] = (p1, p2, p1 + p2, float(w.inventory.iloc[-1]), last,
                         float(w.cum_cf.iloc[-1]) - float(np.sum(oh["weekly"])),
                         r["result"]["metrics"]["pending_in"] - r["result"]["metrics"]["pending_out"])
        for cid in ("C03", "C01"):
            v = vals[cid]
            rows_npv.append([opt, rate, cid, *(round(x) for x in v[:4]), v[4], round(v[5]), round(v[6])])
        d = [vals["C03"][i] - vals["C01"][i] for i in range(3)]
        rows_npv.append([opt, rate, "差", *(round(x) for x in d), "", "", "", ""])

with open(os.path.join(OUT, "expected_ccc.csv"), "w", encoding="utf-8", newline="") as f:
    wr = csv.writer(f, lineterminator="\n")
    wr.writerow(["demand", "quarter", "weeks", "days", "avg_inventory", "avg_receivable", "avg_payable", "cogs",
                 "revenue", "acquisition", "DIO", "DSO", "DPO", "CCC", "end_inventory", "end_receivable",
                 "end_payable"])
    wr.writerows(rows_ccc)
with open(os.path.join(OUT, "expected_npv.csv"), "w", encoding="utf-8", newline="") as f:
    wr = csv.writer(f, lineterminator="\n")
    wr.writerow(["demand", "rate", "case", "pv_in_period", "pv_after", "npv", "end_inventory", "last_settle_week",
                 "check_r0_in_period", "check_r0_after"])
    wr.writerows(rows_npv)
print("written")
