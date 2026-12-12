# -*- coding: utf-8 -*-
"""問い 2.3：売上比の費用（vc_sales_cost_rule.csv）が、販促で需要が増えた週にどう変わるか。
probe.py の後に実行する。C04 と、C04 + P01（D4 の例 A の行）を新しく作って実行し、販促の週（2027-W30〜W33）の
COS_Serum の費用の行（kind=expense, scope=selling）を、ノード × 費目で合計する。結果：ad_cost_by_node.csv。"""
import csv, gzip, os, sys
from collections import defaultdict
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, REPO)
from wom.cockpit import cases as C, case_runner as R
WS = os.path.join(REPO, "output", "demand_stepD5_survey", "ws")
row = {"measure_id": "P01", "version": "v1", "p_type": "promotion", "measure_kind": "promo_uplift",
       "sku_id": "COS_Serum", "region": "SG_Store", "start_week": "2027-W30", "end_week": "2027-W33",
       "param_1": "1.5", "param_2": "", "evidence_class": "assumption", "basis_note": "画面から加えた仮定"}
cid = C.copy_case(WS, "C04", "広告費の確認（C04 + P01）")
C.add_measure_rows(WS, cid, [row])
print(cid, R.run_case(WS, cid)["state"])
agg = defaultdict(float)
for c in ("C04", cid):
    with gzip.open(os.path.join(C.case_dir(WS, c), "run", "vc", "vc_money_lines.csv.gz"), "rt", encoding="utf-8") as f:
        for l in csv.DictReader(f):
            if l["product"] == "COS_Serum" and l["kind"] == "expense" and l["scope"] == "selling" \
                    and "2027-W30" <= l["week"] <= "2027-W33":
                agg[(c, l["node"], l["family"], l["price_type"])] += float(l["amt_hq"] or 0)
keys = sorted({k[1:] for k in agg})
with open(os.path.join(HERE, "ad_cost_by_node.csv"), "w", encoding="utf-8", newline="") as f:
    w = csv.writer(f)
    w.writerow(["node", "family", "cost_item", "C04_JPY", "C04_plus_P01_JPY", "diff_JPY"])
    for k in keys:
        a, b = agg[("C04",) + k], agg[(cid,) + k]
        w.writerow(list(k) + [round(a), round(b), round(b - a)])
        print(k, round(a), round(b), round(b - a))
