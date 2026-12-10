# -*- coding: utf-8 -*-
"""段階 A（案 X）の報告書の例：テストと同じ小さなモデル M1〜M3 を計画し、指定表ごとの区分・週の収支・台帳を CSV に書く。"""
import csv, os, sys
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, REPO); sys.path.insert(0, os.path.join(REPO, "tests"))
import test_demand_fate_ledger as T
from wom.demand_fate.ledger import LEDGER_COLS, LOT_COLS, WEEKLY_COLS
from wom.demand_fate.run import build
O = os.path.dirname(os.path.abspath(__file__))
d = {("P1", "EC", "2027-W07"): 2, ("P1", "EC", "2027-W10"): 6, ("P1", "EC", "2027-W13"): 5,
     ("P1", "EC", "2027-W16"): 2, ("P1", "ST", "2027-W01"): 1, ("P1", "ST", "2027-W10"): 4, ("P1", "ST", "2027-W16"): 1}
m1 = T._plan(T.W16, d, ("EC", "ST"), 4, {"EC": {10: 2, 11: 2, 12: 2}, "ST": {14: 0}})
m2 = T._plan(T.W16, {("P1", "EC", "2027-W10"): 10}, ("EC",), 20, {"EC": {8: 0, 9: 0, 10: 0}})
m3 = T._m3(16)
cases = {"M1_ECcarry1_STcarry": (m1, T.pol(EC=("carry", 1), ST=("carry", None))),
         "M1_EClose_STcarry": (m1, T.pol(EC=("lose", None), ST=("carry", None))),
         "M1_ECcarry2_STnorow": (m1, T.pol(EC=("carry", 2))),
         "M2_ECcarry2": (m2, T.pol(EC=("carry", 2))),
         "M3_EClose": (m3, T.pol(EC=("lose", None)))}
def w(p, cols, rows):
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        x = csv.DictWriter(f, fieldnames=cols); x.writeheader(); x.writerows(rows)
for name, ((t, pdue), pol) in cases.items():
    res = build(t, pol, 0, pdue, "identity")
    w(os.path.join(O, f"{name}_lots.csv"), LOT_COLS, res["lots"])
    w(os.path.join(O, f"{name}_weekly.csv"), WEEKLY_COLS, [r for r in res["weekly"] if r["new_requests"] or r["open_carried"] or r["open_undetermined"] or r["plan_shipped"]])
    w(os.path.join(O, f"{name}_ledger.csv"), LEDGER_COLS, res["ledger"])
    print(name, res["check"]["ok"], res["check"]["totals"])
