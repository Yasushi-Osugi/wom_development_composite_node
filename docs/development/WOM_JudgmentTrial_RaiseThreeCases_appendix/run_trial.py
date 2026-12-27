# -*- coding: utf-8 -*-
"""増産 3 案 × 需要の水準の試算（2026-12-27、Claude君）。既存の tools.cockpit_cases だけを使い、元のモデルは変えない。

    python docs/development/WOM_JudgmentTrial_RaiseThreeCases_appendix/run_trial.py <作業フォルダ（まだ無い場所）>

需要は製品×販路ごとに、累積を丸めて縮める（単位は lot）。結果は <作業フォルダ>/results.csv。
"""
import csv, json, os, shutil, subprocess, sys
import pandas as pd

S = "data/sample/cosmetics-sg-th-2027-2029"
W = sys.argv[1]
os.makedirs(W)                      # 既にあれば止まる


def cc(*a):
    r = subprocess.run([sys.executable, "-m", "tools.cockpit_cases", *a], capture_output=True, text=True, encoding="utf-8",
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    if r.returncode:
        sys.exit(r.stdout + r.stderr)
    return r.stdout


rows = []
for name, pct, policy in (("100", 100, ""), ("97", 97, ""), ("95", 95, ""), ("90", 90, ""), ("80", 80, ""),
                          ("100_tail", 100, "tail")):
    m, ws = os.path.join(W, "model_" + name), os.path.join(W, "ws_" + name)
    shutil.copytree(S, m)
    p = os.path.join(m, "demand_forecast.csv")
    d = pd.read_csv(p)
    if pct != 100:
        for _k, g in d.groupby(["sku_id", "region"], sort=False):
            c = (g.quantity.cumsum() * pct / 100 + 1e-9).round().astype(int)
            d.loc[g.index, "quantity"] = c.diff().fillna(c.iloc[0]).astype(int)
        d.to_csv(p, index=False)
    if policy:
        with open(os.path.join(m, "planning_config.csv"), "a", encoding="utf-8") as f:
            f.write(f"overflow_policy,{policy}\n")
    cc("new", "--ws", ws, "--model", m, "--max-age-weeks", "52", "--name", "増産しない")
    cap = ("set", "--ws", ws, "--case", "C01", "capacity", "--sku")
    cc(*cap, "COS_Serum", "--max-supply", "17", "--cap-soft", "14")
    cc(*cap, "COS_Cream", "--max-supply", "13", "--cap-soft", "11")
    for cid, nm, rng in (("C02", "全期間", ()), ("C03", "88週", ("--from-week", "2028-W11", "--to-week", "2029-W46"))):
        cc("copy", "--ws", ws, "--from", "C01", "--name", nm)
        cc("set", "--ws", ws, "--case", cid, "planned-output", "--sku", "COS_Cream", "--cap-soft", "12", *rng)
    cc("run", "--ws", ws, "--case", "C01", "C02", "C03")
    got = {r["id"]: r for r in csv.DictReader(cc("list", "--ws", ws).splitlines(), delimiter="\t")}
    base = int(got["C01"]["P0"].replace(",", ""))
    for cid in ("C01", "C02", "C03"):
        p0 = int(got[cid]["P0"].replace(",", ""))
        rows.append([name, int(d.quantity.sum()), cid, got[cid]["name"], got[cid]["deliveries"], p0, p0 - base])
with open(os.path.join(W, "results.csv"), "w", encoding="utf-8", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["demand_case", "demand_lots", "case", "case_name", "deliveries", "P0", "P0_diff_vs_no_raise"])
    w.writerows(rows)
print(open(os.path.join(W, "results.csv"), encoding="utf-8").read())
