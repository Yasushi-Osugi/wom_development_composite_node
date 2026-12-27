# -*- coding: utf-8 -*-
"""段 2 の試行：固定費と投資を入れる（依頼書 段 2）。

    python docs/development/WOM_FinancialLayer_Stage2_JudgmentTrial_appendix/stage2_run.py <作業> <出力のフォルダ>

<作業> は段 1 の試行を済ませた ws_100（C02・C03 に増産の確保費 週 46,000 円）。この道具は：
  1. 作業を <出力>/ws に写す（元の作業は触らない）
  2. 写しの C02・C03 に inputs/finance_commitments.csv（増産の確保費のやめる条件：止まるまで 4 週・戻らない金額
     100,000 円。金額と週は fixed_cost.csv のまま）を置き、C03 に例の投資と固定費（finance_investments.csv・
     固定費 1 行）を置いた写し C03 も別の出力で試す
  3. 置く前と後で、実行の hash（input_hashes）と比較の hash（fixed_cost_hash）が変わらないことを確かめる
  4. tools.finance_increment を回収 8 週の前提で実行する（気づくまで 8 週）
  5. B4：P0 に既にある費目（warehouse_cost）を固定費に入れると止まること
試行の値はすべて仮定（依頼書 段 2 の手計算の例を借りた）。
"""
import csv
import json
import os
import shutil
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, REPO)
from wom.cockpit import cases as C           # noqa: E402
from wom.finance import commitments as CM    # noqa: E402

SRC_WS, OUT = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
os.makedirs(OUT, exist_ok=True)
WS = os.path.join(OUT, "ws")
if os.path.exists(WS):
    shutil.rmtree(WS)
shutil.copytree(SRC_WS, WS)
SRC = "試行の仮定（依頼書 段 2 の例）"
TERMS = {"cost_item": "planned_output_raise", "kind": "追加費用", "start_week": "", "end_week": "", "weekly_amount": "",
         "currency": "", "stop_weeks": "4", "sunk_amount": "100000", "category": "", "nature": "仮定", "source": SRC,
         "note": "金額と週は fixed_cost.csv"}
FIXED = {"cost_item": "line_rent", "kind": "固定費", "start_week": "2028-W11", "end_week": "2029-W46",
         "weekly_amount": "5000", "currency": "JPY", "stop_weeks": "", "sunk_amount": "", "category": "not_in_p0",
         "nature": "仮定", "source": SRC, "note": "増産のラインの賃料（例）。止まるまでの週数・戻らない金額は未設定"}
INV = {"investment_id": "INV_LINE", "decide_week": "2028-W01", "payment_week": "2028-W05", "use_start_week": "2028-W11",
       "use_weeks": "88", "amount": "1040000", "residual": "0", "currency": "JPY", "nature": "仮定", "source": SRC,
       "note": "増産のライン設備（例）"}


def write(path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def hashes():
    return {c: {"input": C.input_hashes(WS, c), "fixed_cost": C.fixed_cost_hash(WS, c)} for c in ("C01", "C02", "C03")}


def params(path, extra=()):
    rows = [("opening_cash", "0"), ("min_cash", "0"), ("credit_line", "5000000")]
    rows += [(f"collect_lag:{ch}", "8") for ch in ("SG_Distributor", "SG_EC", "SG_Store", "TH_Distributor")]
    rows += [("pay_lag:purchase", "4")] + [(f"pay_lag:{f}", "0") for f in (
        "conversion_cost", "freight", "marketing_cost", "sga_cost", "tariff", "warehouse_cost", "planned_output_raise")]
    rows += list(extra)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["key", "value", "nature", "source", "reason"])
        for k, v in rows:
            w.writerow([k, v, "仮定", SRC, ""])
    return path


def tool(out, prm, cases="C02,C03"):
    r = subprocess.run([sys.executable, "-m", "tools.finance_increment", "--ws", WS, "--base", "C01", "--cases", cases,
                        "--params", prm, "--out", out, "--notice-weeks", "8", "--as-of", "2026-12-27"], cwd=REPO,
                       capture_output=True, text=True, encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return r.returncode, r.stdout + r.stderr


def inputs(cid):
    return os.path.join(C.case_dir(WS, cid), "inputs")


log = {}
before = hashes()
for cid in ("C02", "C03"):
    write(os.path.join(inputs(cid), CM.COMMIT_FILE), CM.COMMIT_COLS, [TERMS])
log["hashes_unchanged_after_terms"] = hashes() == before
p = params(os.path.join(OUT, "params_collect8.csv"))
log["terms"] = dict(zip(("rc", "out"), tool(os.path.join(OUT, "terms"), p)))
# 投資と固定費（C03 だけ）
write(os.path.join(inputs("C03"), CM.COMMIT_FILE), CM.COMMIT_COLS, [TERMS, FIXED])
write(os.path.join(inputs("C03"), CM.INVEST_FILE), CM.INVEST_COLS, [INV])
log["hashes_unchanged_after_investment"] = hashes() == before
p2 = params(os.path.join(OUT, "params_collect8_fixed.csv"), [("pay_lag:line_rent", "0")])
log["fixed_and_investment"] = dict(zip(("rc", "out"), tool(os.path.join(OUT, "fixed_and_investment"), p2, "C03")))
# B4：P0 に既にある費目
write(os.path.join(inputs("C03"), CM.COMMIT_FILE), CM.COMMIT_COLS, [TERMS, dict(FIXED, category="warehouse_cost")])
log["B4_double"] = dict(zip(("rc", "out"), tool(os.path.join(OUT, "b4_double"), p2, "C03")))
write(os.path.join(inputs("C03"), CM.COMMIT_FILE), CM.COMMIT_COLS, [TERMS, FIXED])
log["hashes_unchanged_at_end"] = hashes() == before
with open(os.path.join(OUT, "stage2_log.json"), "w", encoding="utf-8", newline="\n") as f:
    json.dump(log, f, ensure_ascii=False, indent=2)
    f.write("\n")
for k, v in log.items():
    print(f"== {k}: " + (str(v) if not isinstance(v, dict) else f"rc={v['rc']}\n{v['out']}"))
