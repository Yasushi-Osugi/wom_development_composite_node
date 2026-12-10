# -*- coding: utf-8 -*-
"""調査の確かめ（実機・既存のサンプル）：計画を一時フォルダの写しで回し（wom.valuechain.run.plan_model）、末端の
Forward 側 CO[w+1] ＝ w 週末に残る要求（Lot_ID の要求週 ≦ w・未出荷）か、最後の週末に残る数、早い出荷の有無を数える。
    python output/demand_fate_survey/check_sample.py data/sample/soysauce-jpy-2027-alloc"""
import os, sys, tempfile, json
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, REPO)
from wom.valuechain.run import plan_model
from wom.model.plan_node import S, CO
model = sys.argv[1]
t, snap, plugins, mode = plan_model(os.path.join(REPO, model), tempfile.mkdtemp())
labels = t.week_labels if hasattr(t, "week_labels") else None
out = {"model": model, "plugins": plugins, "mode": mode, "leaves": []}
for prod in t.products:
    for leaf in [x for x in t.iter_all_nodes(prod) if x.node_type == "leaf_out"]:
        n = len(leaf.psi4supply)
        wl = leaf.week_labels
        ship = {}
        for w, lots in (getattr(leaf, "_actual_ship", {}) or {}).items():
            for l in lots:
                ship[l] = w
        req = {}
        for w in range(n):
            for l in leaf.psi4supply[w][S]:
                req[l] = w
        mism, early = 0, 0
        # outstanding by week, incremental
        for w in range(n - 1):
            out_w = {l for l, r in req.items() if r <= w and not (l in ship and ship[l] <= w)}
            if set(leaf.psi4supply[w + 1][CO]) != out_w:
                mism += 1
        lw_rem = len([l for l, r in req.items() if not (l in ship)])
        early = len([l for l in req if l in ship and ship[l] < req[l]])
        late = len([l for l in req if l in ship and ship[l] > req[l]])
        sw_mismatch = len([l for l, r in req.items() if wl[r] != l.split(":")[2]])
        out["leaves"].append({"product": prod, "leaf": leaf.node_name, "requests": len(req), "unshipped_end": lw_rem,
                              "late": late, "early": early, "CO_sum_weeks": sum(len(leaf.psi4supply[w][CO]) for w in range(n)),
                              "weeks_CO_ne_backlog": mism, "S_week_ne_lot_week": sw_mismatch,
                              "plan_mode": leaf.plan_mode, "is_decoupling": bool(leaf.is_decoupling)})
print(json.dumps(out, ensure_ascii=False, indent=1))
