# -*- coding: utf-8 -*-
"""段 3 の受入 C1〜C3 を確かめる（tools.finance_demand_shock の出力と、2026-12-27 の試算の results.csv）。

    python docs/development/WOM_FinancialLayer_Stage2_JudgmentTrial_appendix/stage3_check.py <段 3 の出力のフォルダ>
"""
import csv
import json
import os
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
OUT = os.path.abspath(sys.argv[1])
REF = os.path.join(REPO, "docs", "development", "WOM_JudgmentTrial_RaiseThreeCases_appendix", "results.csv")


def rows(p):
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


ref = {(r["demand_case"], r["case"]): r for r in rows(REF) if r["demand_case"] in ("100", "97", "95", "90", "80")}
got = {(r["level"], r["case"]): r for r in rows(os.path.join(OUT, "shock_levels.csv"))}
c1 = []
for k, r in sorted(ref.items()):
    g = got.get(k)
    ok = g is not None and int(float(g["P0"])) == int(r["P0"]) and g["deliveries"] == r["deliveries"] \
        and int(g["demand_lots"]) == int(r["demand_lots"])
    c1.append({"level": k[0], "case": k[1], "ok": ok, "P0_ref": r["P0"], "P0": g and g["P0"],
               "deliveries_ref": r["deliveries"], "deliveries": g and g["deliveries"]})
log = json.load(open(os.path.join(OUT, "shock_log.json"), encoding="utf-8"))
c2 = {lv: v["demand_lots"] for lv, v in log["levels"].items()}
neg = []
for lv in log["levels"]:
    for cid in ("C01", "C02", "C03"):
        with open(os.path.join(OUT, f"ws_{lv}", cid, "model", "demand_forecast.csv"), encoding="utf-8") as f:
            neg += [(lv, cid) for r in csv.DictReader(f) if int(r["quantity"]) < 0]
model = subprocess.run(["git", "status", "--porcelain", "--", "data/sample/cosmetics-sg-th-2027-2029"], cwd=REPO,
                       capture_output=True, text=True).stdout
res = {"C1_rows": len(c1), "C1_ok": all(x["ok"] for x in c1), "C1": c1,
       "C2_demand_lots": c2, "C2_negative": neg,
       "C3_source_workspace_unchanged": log["source_unchanged"], "C3_source_files": log["source_files"],
       "C3_original_model_unchanged_in_git": model.strip() == ""}
with open(os.path.join(OUT, "stage3_check.json"), "w", encoding="utf-8", newline="\n") as f:
    json.dump(res, f, ensure_ascii=False, indent=2)
    f.write("\n")
print(json.dumps({k: v for k, v in res.items() if k != "C1"}, ensure_ascii=False, indent=2))
for x in c1:
    print(("OK " if x["ok"] else "NG ") + f"{x['level']:>3} {x['case']} P0 {x['P0']} / {x['P0_ref']}  {x['deliveries']}")
