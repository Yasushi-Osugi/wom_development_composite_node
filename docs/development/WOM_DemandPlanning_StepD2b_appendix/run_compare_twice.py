# -*- coding: utf-8 -*-
"""段 D2b 付録：道具 2 を、段 D1 の付録の作業の 2 組（C02→C03、C04→C05）で回し、出力のフォルダと時間を残す。

    python docs/development/WOM_DemandPlanning_StepD2b_appendix/run_compare_twice.py --tag before|after [--repeat 3]
    python docs/development/WOM_DemandPlanning_StepD2b_appendix/run_compare_twice.py --diff

--tag：output/demand_stepD2b/<tag>/<組>/ に出力を書き、時間（秒）を times_<tag>.csv に書く（付録のフォルダ）。
--diff：before と after のフォルダを比べ、ファイルごとにバイトで同じかを compare_bytes.csv に書く（付録のフォルダ）。
作業（output/demand_stepD1/ws）は読むだけ。案の写しの作り方は段 D1 の付録 make_example.py。
"""
import argparse
import csv
import filecmp
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, REPO)
WS = os.path.join(REPO, "output", "demand_stepD1", "ws")
OUT = os.path.join(REPO, "output", "demand_stepD2b")
PAIRS = [("C02", "C03"), ("C04", "C05")]


def _args(base, alt, out):
    from wom.cockpit import cases as C
    rb, ra = C.read_case(WS, base)["run"], C.read_case(WS, alt)["run"]
    bd, ad = C.case_dir(WS, base), C.case_dir(WS, alt)
    plan = os.path.join(WS, "compare", f"{base}__{alt}", "fixed_cost_plan.csv")
    return dict(base_run=os.path.join(bd, "run"), alt_run=os.path.join(ad, "run"),
                base_model=os.path.join(bd, rb["money_model"]), alt_model=os.path.join(ad, ra["money_model"]),
                out=out, fixed_cost_plan=plan if os.path.exists(plan) else None, base_name=base, alt_name=alt)


def run(tag, repeat):
    from tools import compare_scenarios as CS
    rows = []
    for base, alt in PAIRS:
        for i in range(repeat):
            out = os.path.join(OUT, tag, f"{base}__{alt}")
            t0 = time.perf_counter()
            CS.compare(**_args(base, alt, out))
            rows.append({"tag": tag, "pair": f"{base}__{alt}", "run": i + 1,
                         "seconds": round(time.perf_counter() - t0, 3)})
            print(rows[-1])
    with open(os.path.join(HERE, f"times_{tag}.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def diff():
    rows = []
    for base, alt in PAIRS:
        p = f"{base}__{alt}"
        b, a = os.path.join(OUT, "before", p), os.path.join(OUT, "after", p)
        for n in sorted(set(os.listdir(b)) | set(os.listdir(a))):
            fb, fa = os.path.join(b, n), os.path.join(a, n)
            st = ("same" if os.path.exists(fb) and os.path.exists(fa) and filecmp.cmp(fb, fa, shallow=False)
                  else "only_after" if not os.path.exists(fb) else "only_before" if not os.path.exists(fa) else "differ")
            rows.append({"pair": p, "file": n, "result": st})
    with open(os.path.join(HERE, "compare_bytes.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["pair", "file", "result"], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    from collections import Counter
    print(Counter((r["pair"], r["result"]) for r in rows))
    print([r for r in rows if r["result"] != "same"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--diff", action="store_true")
    a = ap.parse_args()
    diff() if a.diff else run(a.tag, a.repeat)
