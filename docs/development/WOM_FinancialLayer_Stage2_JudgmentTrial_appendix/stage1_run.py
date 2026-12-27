# -*- coding: utf-8 -*-
"""段 1 の試行：増産の費用を資金に入れる（依頼書 段 1、受入 A1〜A6 のうち実データで確かめる分）。

    python docs/development/WOM_FinancialLayer_Stage2_JudgmentTrial_appendix/stage1_run.py <作業> <出力のフォルダ>

<作業> は run_trial.py（WOM_JudgmentTrial_RaiseThreeCases_appendix）が作った ws_100（C01 増産しない・C02 全期間・
C03 88 週、済み）。この道具は：
  1. C02・C03 に増産の確保費の行を置く（中・割増 15%、週 46,000 円、支払週なし。実行の hash は変わらない）
  2. 前提を回収 4・8・12 週の 3 通り書く（試行の仮定。仕入の支払 4 週、その他 0 週、期首資金 0、最低維持資金 0、
     総資金枠 5,000,000 円）
  3. tools.finance_increment を 3 通り実行する（P09 は見せるだけ）
  4. A5：増産の確保費の支払ラグを外した前提で、計算しないこと
  5. A6：判断の表の写し（<出力>/decisions_*）で、資金枠を必要な額の 1 円下・同額にして P09 を書き、
     tools.decision_network_check が N11 を「見直す」に出すか／出さないかを見る（正本は触らない）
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

WS, OUT = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
os.makedirs(OUT, exist_ok=True)
RAISE = {"C02": ("2026-W37", "2029-W52", "1"), "C03": ("2028-W11", "2029-W46", "")}
NOTE = "中・割増 15%（週 46,000 円）。仮置き（GPT-MC 見積もり v0.1）。段 1 の試行"
SRC = "試行の仮定（依頼書 段 1）"
# A6 の日付：N11 は 2026-12-27 に見直し済み（reviews.csv）。点検は「見直しの後に前提が変わった」ときだけ「見直す」に出すので、
# 試験の行はその翌日に置く（同じ日の行は、見直しの前か後かを決められない）
A6_DAY = "2026-12-28"


def set_raise():
    for cid, (a, b, outside) in RAISE.items():
        rows = [r for r in C.read_fixed_cost(WS, cid) if r["cost_item"] != "planned_output_raise"]
        rows.append({"cost_item": "planned_output_raise", "entity": "E_JP", "paid_start_week": a, "paid_end_week": b,
                     "weekly_amount": "46000", "currency": "JPY", "note": NOTE, "count_outside_report": outside,
                     "display_name": "増産の確保費"})
        C.set_fixed_cost(WS, cid, rows=rows)


def params(path, collect, credit="5000000", raise_lag=True):
    rows = [("opening_cash", "0", "期首資金 0（累積 CF で見る）"), ("min_cash", "0", ""),
            ("credit_line", credit, "財務層の演技で置いた額を借りた仮定。増産のために決めた額ではない")]
    for ch in ("SG_Distributor", "SG_EC", "SG_Store", "TH_Distributor"):
        rows.append((f"collect_lag:{ch}", str(collect), "全販路の回収"))
    rows.append(("pay_lag:purchase", "4", "仕入の支払"))
    for fam in ("conversion_cost", "freight", "marketing_cost", "sga_cost", "tariff", "warehouse_cost"):
        rows.append((f"pay_lag:{fam}", "0", "その他"))
    if raise_lag:
        rows.append(("pay_lag:planned_output_raise", "0", "その他（増産の確保費。Code君が J5 で決めた）"))
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["key", "value", "nature", "source", "reason"])
        for k, v, why in rows:
            w.writerow([k, v, "仮定", SRC, why])
    return path


def tool(*args):
    r = subprocess.run([sys.executable, "-m", "tools.finance_increment", *args], cwd=REPO, capture_output=True,
                       text=True, encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return r.returncode, r.stdout + r.stderr


def check_net(folder):
    r = subprocess.run([sys.executable, "-m", "tools.decision_network_check", "--folder", folder, "--as-of",
                        A6_DAY], cwd=REPO, capture_output=True, text=True, encoding="utf-8",
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return r.returncode, r.stdout


def n11_review(text):
    sec = text.split("■ 見直す", 1)[1].split("■", 1)[0]
    return "N11" in sec and "［L17］" in sec          # L17：N11 → P09（枠内）


log = {}
set_raise()
for lag in (4, 8, 12):
    p = params(os.path.join(OUT, f"params_collect{lag}.csv"), lag)
    rc, txt = tool("--ws", WS, "--base", "C01", "--cases", "C02,C03", "--params", p, "--out",
                   os.path.join(OUT, f"collect{lag}"), "--p09-case", "C03", "--as-of", "2026-12-27")
    log[f"collect{lag}"] = {"rc": rc, "out": txt}
# A5
p = params(os.path.join(OUT, "params_no_raise_lag.csv"), 8, raise_lag=False)
rc, txt = tool("--ws", WS, "--base", "C01", "--cases", "C03", "--params", p, "--out", os.path.join(OUT, "a5_no_lag"))
log["A5"] = {"rc": rc, "out": txt}
# A6
with open(os.path.join(OUT, "collect8", "inc_summary.csv"), encoding="utf-8") as f:
    F = {r["case"]: float(r["required_funding"]) for r in csv.DictReader(f)}["C03"]
for tag, credit in (("minus1", int(round(F)) - 1), ("equal", int(round(F)))):
    d = os.path.join(OUT, f"decisions_{tag}")
    if os.path.exists(d):
        shutil.rmtree(d)
    shutil.copytree(os.path.join(REPO, "docs", "decisions"), d)
    p = params(os.path.join(OUT, f"params_credit_{tag}.csv"), 8, credit=str(credit))
    rc, txt = tool("--ws", WS, "--base", "C01", "--cases", "C03", "--params", p, "--out",
                   os.path.join(OUT, f"a6_{tag}"), "--write", "--decisions", d, "--as-of", A6_DAY)
    rc2, net = check_net(d)
    log[f"A6_{tag}"] = {"credit_line": credit, "required_funding": F, "rc": rc, "out": txt, "net_rc": rc2,
                        "N11_review": n11_review(net), "net": net}
with open(os.path.join(OUT, "stage1_log.json"), "w", encoding="utf-8", newline="\n") as f:
    json.dump(log, f, ensure_ascii=False, indent=2)
    f.write("\n")
for k, v in log.items():
    print(f"== {k} rc={v['rc']}" + (f" N11見直す={v['N11_review']} credit={v['credit_line']}" if "N11_review" in v else ""))
    print(v["out"])
