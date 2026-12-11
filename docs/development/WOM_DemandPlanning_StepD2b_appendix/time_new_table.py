# -*- coding: utf-8 -*-
"""段 D2b 付録：道具 2 の新しい表（money_diff_by_lot）だけを作る時間を測る（読み込みは除く）。結果は times_new_table.csv。

    python docs/development/WOM_DemandPlanning_StepD2b_appendix/time_new_table.py
"""
import csv
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from run_compare_twice import PAIRS, _args  # noqa: E402
from tools import compare_scenarios as CS  # noqa: E402

rows = []
for base, alt in PAIRS:
    a = _args(base, alt, "")
    rb, ra = CS.load_run(a["base_run"], a["base_model"]), CS.load_run(a["alt_run"], a["alt_model"])
    mb, ma = CS.money_by_week_sku(rb, base), CS.money_by_week_sku(ra, alt)
    msbs = CS.side_by_side(mb.drop(columns="case"), ma.drop(columns="case"),
                           ["week_index", "week", "product", "in_report"], CS.MONEY_COLS)
    for i in range(5):
        t0 = time.perf_counter()
        md = CS.money_diff_by_lot(rb, ra, msbs)
        rows.append({"pair": f"{base}__{alt}", "run": i + 1, "rows": len(md), "lines_base": len(rb["money"]),
                     "lines_alt": len(ra["money"]), "seconds": round(time.perf_counter() - t0, 3)})
        print(rows[-1])
with open(os.path.join(HERE, "times_new_table.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
