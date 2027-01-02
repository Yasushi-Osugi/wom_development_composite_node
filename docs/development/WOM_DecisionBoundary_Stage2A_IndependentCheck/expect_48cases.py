# -*- coding: utf-8 -*-
"""第 2 段 A の束の期待値を、Code君の束の値（bundle.csv・報告 §7）を開く前に、設計担当が別に計算する（2027-01-01）。
元の系列は財務層（increment.case_result / increment）と間接部門の費用（overhead.compute）から読む。
ここで別に書いたのは、案の対応・NPV の式・納品と遅れの数え方・まとめだけ。"""
import csv, os, sys, gzip
import numpy as np
import pandas as pd
sys.path.insert(0, os.getcwd())
from wom.finance import increment as I
from wom.finance import cash as K
from wom.finance.weeks import week_ord
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import overhead as OH
from wom.cockpit import compare_view_model as V
from wom.cockpit import cases as C

OUT = os.path.dirname(os.path.abspath(__file__))
plan = PL.read_plan("data/plans/cosmetics-sg-th")
B = "output/decision_boundary"
cases = list(csv.DictReader(open("data/plans/cosmetics-sg-th/boundary_cases.csv", encoding="utf-8")))
# 4 回目は、足した 16 案（E1・E6・E2・E3 の需要 99〜96%）と、その基準案だけを計算する
NEW = [c for c in cases if c["id"] in ("E1", "E6", "E2", "E3") and c["demand_pct"] in ("99", "98", "97", "96")]
cases = NEW + [c for c in cases if c["id"] == "base" and c["demand_pct"] in ("99", "98", "97", "96")]
import json
ids = json.load(open(os.path.join(B, "case_ids.json"), encoding="utf-8"))["ids"]

def res(ws, cid):
    c = V.cash_case(ws, cid)
    r = I.case_result(cid, c["vc_dir"], c["fixed_cost"], plan["finance_params_rows"], c["hq"], c["name"])
    assert r["computed"], r["reasons"]
    return r, c

def pv(cash, days, r):
    return float(np.sum(np.asarray(cash, float) / (1 + r) ** (np.asarray(days, float) / 365.0)))

def npv(r, rate):
    w = r["result"]["weekly"]; weeks = w.week.tolist()
    oh = OH.compute(plan["overhead_rows"], "ramp", weeks); assert oh["computed"]
    k = np.arange(len(weeks))
    p1 = pv(w.cash_flow.to_numpy(float) - np.asarray(oh["weekly"], float), 7 * (k + 1), rate)
    st = r["result"]["settlements"]; pend = st[st.status.isin([K.ST_PENDING, K.ST_OPEN_AFTER])]
    s0 = week_ord(weeks[0])
    p2 = pv(pend.cash.to_numpy(float), [7 * (week_ord(x) - s0 + 1) for x in pend.settle_week], rate)
    assert r["investment_pending_out"] == 0.0
    return p1 + p2

def goods(ws, cid):
    s = (C.read_case(ws, cid).get("run") or {}).get("summary") or {}
    dem, dlv = s.get("demand_by_sku", {}), s.get("deliveries_by_sku", {})
    sh = pd.read_csv(os.path.join(C.case_dir(ws, cid), "run", "vc", "vc_shipments.csv.gz"))
    cons = sh[sh["kind"] == "consumer_sale"]
    late = 0
    for lot, shipw in zip(cons.lot_id, cons.ship_week):
        sku, _leaf, req = lot.split(":")[0], lot.split(":")[1], lot.split(":")[2]
        if sku == "COS_Cream" and week_ord(shipw) > week_ord(req):
            late += 1
    return {k: int(dem.get(k, 0)) - int(dlv.get(k, 0)) for k in dem}, int(dlv.get("COS_Serum", 0)), late

rows = []
cache = {}
for c in cases:
    key = f'{c["demand_pct"]}:{c["id"]}'
    dws, cid = ids[key]
    ws = os.path.join(B, dws)
    r, cc = res(ws, cid); cache[key] = (ws, cid, r)
for c in cases:
    key = f'{c["demand_pct"]}:{c["id"]}'
    if c["id"] == "base": continue
    ws, cid, r = cache[key]
    bws, bcid, br = cache[f'{c["demand_pct"]}:base']
    und, serum_dlv, late = goods(ws, cid)
    inc = I.increment(br, r)
    row = dict(demand=c["demand_pct"], id=c["id"], case=cid, cream_end_unmet=und.get("COS_Cream"), serum_end_unmet=und.get("COS_Serum"),
               serum_delivered=serum_dlv, cream_late_lots=late,
               raise_cost=round(r["additional_cost_window"]),
               profit_diff=round((r["operating_profit_window"]) - (br["operating_profit_window"])),
               required_funding=round(inc["metrics"]["required_funding"]) if inc["computed"] else None,
               inc_checks_ok=inc["checks"]["ok"] if inc["computed"] else None)
    for rate in (0.0, 0.05, 0.08, 0.12):
        row[f"npv_diff_{int(rate*100)}"] = round(npv(r, rate) - npv(br, rate))
    rows.append(row)
with open(os.path.join(OUT, "expected_bundle_48cases_new16.csv"), "w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n"); w.writeheader(); w.writerows(rows)
print("written", len(rows))
