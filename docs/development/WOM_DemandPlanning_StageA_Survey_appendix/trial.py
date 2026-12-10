# -*- coding: utf-8 -*-
"""
需要計画 段階 A の調査（RequestLetter_DemandPlanning_StageA_DemandFate_Survey §2）：小さな合成のモデルで、
末端の Forward 側 CO・Backward 側の前倒し・past_due・実出荷を、同じ Lot_ID で並べる。コード・サンプルは変えない。

    python output/demand_fate_survey/trial.py [--mode identity|legacy] [--out <フォルダ>]

モデル：製品 1（P1）・販路 2（EC・ST）・16 週（2027-W01〜W16）。build_demo_sc_tree の形
（leaf_in → Tier-1 → MOM ＝ 工場、供給点 → DC（EC・ST）→ 販路）。工場の能力 cap_hard 4／週。
DC_EC の能力 cap_hard 2／週（W11〜W13 だけ。Backward は DC の能力を見ないので、Forward で遅れが出る）。
DC_ST の能力 0（W15 だけ。最後の週の要求が計画の期間内に届かない例）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import pandas as pd

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, REPO)

from wom.model.plan_node import S, CO, I, P                     # noqa: E402
from wom.model.sc_tree import build_demo_sc_tree                 # noqa: E402
from wom.model.lot_generator import assign_demand_lots_from_dict  # noqa: E402
from wom.engine.backward_planner import BackwardPlanner          # noqa: E402
from wom.engine.plan_copy import copy_demand_to_supply           # noqa: E402
from wom.engine.forward_planner import ForwardPlanner            # noqa: E402

SKU = "P1"
WEEKS = [f"2027-W{i:02d}" for i in range(1, 17)]
DEMAND = {
    (SKU, "EC", "2027-W07"): 2,
    (SKU, "EC", "2027-W10"): 6,
    (SKU, "EC", "2027-W13"): 5,
    (SKU, "EC", "2027-W16"): 2,
    (SKU, "ST", "2027-W01"): 1,
    (SKU, "ST", "2027-W10"): 4,
    (SKU, "ST", "2027-W16"): 1,
}
MOM_CAP = 4
DC_EC_CAP = {10: 2, 11: 2, 12: 2}       # week index -> cap_hard (2027-W11..W13)
DC_ST_CAP = {14: 0}                     # 2027-W15: zero capacity (the last-week case)


def build(mode: str):
    sku_master = pd.DataFrame([{"sku_id": SKU, "sku_name": "P1", "region": r, "lead_time_wks": 1}
                               for r in ("EC", "ST")])
    t = build_demo_sc_tree(sku_master, WEEKS, lt_wks_ot=1, lt_wks_in=2)
    t.lot_flow_mode = mode
    mom = t.get_in_root(SKU)
    for w in range(len(WEEKS)):
        mom.set_capacity(w, cap_hard=MOM_CAP)
    dc_ec = next(n for n in t.iter_all_nodes(SKU) if n.node_id == f"OUT:DC:EC:{SKU}")
    for w, c in DC_EC_CAP.items():
        dc_ec.set_capacity(w, cap_hard=c)
    dc_st = next(n for n in t.iter_all_nodes(SKU) if n.node_id == f"OUT:DC:ST:{SKU}")
    for w, c in DC_ST_CAP.items():
        dc_st.set_capacity(w, cap_hard=c)
    assign_demand_lots_from_dict(t, DEMAND, cpu_size=1)
    bres = BackwardPlanner(t).run(SKU)            # default config: mom_constrained=True
    copy_demand_to_supply(t, SKU)
    fres = ForwardPlanner(t, lot_flow_mode=mode).run(SKU)
    return t, bres, fres


def where(node, bucket_getter, n):
    """{lot: [week_index, ...]} for one bucket of one node"""
    out = {}
    for w in range(n):
        for lot in bucket_getter(w):
            out.setdefault(lot, []).append(w)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="identity")
    ap.add_argument("--out", default=os.path.join(REPO, "output", "demand_fate_survey"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    t, bres, fres = build(a.mode)
    n = len(WEEKS)
    lab = lambda w: WEEKS[w] if w is not None and 0 <= w < n else ""
    nodes = {nd.node_id: nd for nd in t.iter_all_nodes(SKU)}
    mom = t.get_in_root(SKU)
    leaves = [nd for nd in nodes.values() if nd.node_type == "leaf_out"]
    past_due = {}
    for node_id, lot, w in bres.past_due_lots:
        past_due.setdefault(lot, []).append(f"{node_id}@{lab(w)}")
    # Backward at the factory: the week of S (production week) and the CO record (overflow weeks)
    mom_s = where(mom, lambda w: mom.psi4demand[w][S], n)
    mom_co = where(mom, lambda w: mom.psi4demand[w][CO], n)
    rows = []
    for leaf in leaves:
        reg = leaf.node_id.split(":")[2]
        s_w = where(leaf, lambda w: leaf.psi4supply[w][S], n)
        co_w = where(leaf, lambda w: leaf.psi4supply[w][CO], n)
        p_w = where(leaf, lambda w: leaf.psi4supply[w][P], n)
        i_w = where(leaf, lambda w: leaf.psi4supply[w][I], n)
        ship = {}
        for w, lots in (getattr(leaf, "_actual_ship", {}) or {}).items():
            for lot in lots:
                ship.setdefault(lot, []).append(w)
        bco = where(leaf, lambda w: leaf.psi4demand[w][CO], n)
        for lot in sorted(s_w):
            sku, region, req_week, seq = lot.split(":")
            req_i = WEEKS.index(req_week)
            sh = ship.get(lot, [])
            if not sh:
                res = "届かなかった（最後の週まで）"
            elif sh[0] == req_i:
                res = "当週"
            elif sh[0] > req_i:
                res = f"遅配 +{sh[0] - req_i} 週"
            else:
                res = f"前倒しの出荷 {sh[0] - req_i} 週"
            prod = mom_s.get(lot, [])
            rows.append({
                "lot_id": lot, "channel": reg, "request_week": req_week,
                "factory_S_week_backward": ",".join(lab(w) for w in prod),
                "factory_CO_weeks_backward": ",".join(lab(w) for w in mom_co.get(lot, [])),
                "past_due": ";".join(past_due.get(lot, [])),
                "leaf_S_week_forward": ",".join(lab(w) for w in s_w.get(lot, [])),
                "leaf_P_week_forward": ",".join(lab(w) for w in p_w.get(lot, [])),
                "leaf_I_weeks_forward": ",".join(lab(w) for w in i_w.get(lot, [])),
                "leaf_CO_weeks_forward": ",".join(lab(w) for w in co_w.get(lot, [])),
                "leaf_CO_backward": ",".join(lab(w) for w in bco.get(lot, [])),
                "ship_week": ",".join(lab(w) for w in sh),
                "result": res,
            })
    df = pd.DataFrame(rows).sort_values(["channel", "request_week", "lot_id"])
    df.to_csv(os.path.join(a.out, f"lot_trace_{a.mode}.csv"), index=False, encoding="utf-8-sig")
    # per leaf and week: S, CO, P, I counts, actual shipment, unmet-by-request-week
    wk = []
    for leaf in leaves:
        reg = leaf.node_id.split(":")[2]
        ship_w = getattr(leaf, "_actual_ship", {}) or {}
        for w in range(n):
            s_lots = leaf.psi4supply[w][S]
            sh = ship_w.get(w, [])
            on_time = sum(1 for x in sh if x.split(":")[2] == WEEKS[w])
            wk.append({"channel": reg, "week": WEEKS[w], "S": len(s_lots), "CO": len(leaf.psi4supply[w][CO]),
                       "P": len(leaf.psi4supply[w][P]), "I": len(leaf.psi4supply[w][I]),
                       "shipped": len(sh), "shipped_on_time": on_time,
                       "shipped_late": len(sh) - on_time,
                       "unmet_this_week_request": len(s_lots) - on_time,
                       "CO_next_week": len(leaf.psi4supply[w + 1][CO]) if w + 1 < n else None})
    wdf = pd.DataFrame(wk)
    wdf.to_csv(os.path.join(a.out, f"leaf_weekly_{a.mode}.csv"), index=False, encoding="utf-8-sig")
    info = {"mode": a.mode, "past_due": bres.past_due_lots, "cap_hard_deferred": fres.cap_hard_deferred
            if hasattr(fres, "cap_hard_deferred") else None,
            "cap_hard_unplaced": getattr(fres, "cap_hard_unplaced", None),
            "shortfalls": getattr(fres, "shortfalls", None)}
    json.dump(info, open(os.path.join(a.out, f"run_info_{a.mode}.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1, default=str)
    pd.set_option("display.width", 250)
    print(df.to_string(index=False))
    print(wdf.to_string(index=False))
    print(json.dumps({k: (v if not isinstance(v, list) else v[:20]) for k, v in info.items()}, default=str,
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
