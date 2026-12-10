# -*- coding: utf-8 -*-
"""調査の確かめ：末端（leaf_out）の Forward 側 CO[w+1] の Lot_ID の集合 ＝ w 週末の「要求週 ≦ w で、w までに出荷されていない要求」の集合か。
trial.py と同じモデル（identity）で、全週・両販路を比べる。最後の週は CO[w+1] が無いので別に数える。"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import trial as T
from wom.model.plan_node import S, CO
t, b, f = T.build("identity")
n = len(T.WEEKS)
for leaf in [x for x in t.iter_all_nodes(T.SKU) if x.node_type == "leaf_out"]:
    ship = {}
    for w, lots in leaf._actual_ship.items():
        for l in lots:
            ship[l] = w
    req = {l: T.WEEKS.index(l.split(":")[2]) for w in range(n) for l in leaf.psi4supply[w][S]}
    bad = 0
    for w in range(n):
        outstanding = {l for l, r in req.items() if r <= w and not (l in ship and ship[l] <= w)}
        if w + 1 < n:
            co = set(leaf.psi4supply[w + 1][CO])
            if co != outstanding:
                bad += 1
                print("DIFF", leaf.node_id, T.WEEKS[w], sorted(co ^ outstanding))
        else:
            print(leaf.node_id, "最後の週末に残る要求", len(outstanding), sorted(outstanding), "（CO の行き先なし）")
    co_sum = sum(len(leaf.psi4supply[w][CO]) for w in range(n))
    unmet_lots = len([l for l in req if l not in ship])
    late_lots = len([l for l in req if l in ship and ship[l] > req[l]])
    print(leaf.node_id, "不一致の週", bad, "| CO の全週の和", co_sum, "| 届かなかった lot", unmet_lots, "| 遅れた lot", late_lots)
