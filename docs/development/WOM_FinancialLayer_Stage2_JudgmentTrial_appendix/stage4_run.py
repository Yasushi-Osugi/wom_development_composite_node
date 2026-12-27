# -*- coding: utf-8 -*-
"""段 4 の試行：カードを当てて、案を選ぶ（依頼書 段 4、受入 D1〜D4・D7 を実データで）。

    python docs/development/WOM_FinancialLayer_Stage2_JudgmentTrial_appendix/stage4_run.py <試行のフォルダ>

<試行のフォルダ> は output/judgment_trial（ws_100 ＝ 見込みどおりの作業、stage3/ws_80 ＝ 2 割減の写し、
stage3/shock_levels.csv）。この道具は：
  1. 条件の表（保有費・償却・その他の固定費を 0 円と明示）と規則の設定（規則 1・2、仮）を <フォルダ>/stage4 に書く
  2. 低・中・高を別の手配として、tools.finance_choose を回収 8 週（試行の仮定）と 4 週の前提で実行する
     見積もりの幅 ＝ 同じ水準の割増 0%・15%（docs/development/WOM_Cockpit_AfterCost_ThreeCases_appendix/
     raise_cost_scenarios.csv、読むだけ）
  3. D4：資金枠・2 割減の実行・費用の見積もりを 1 つずつ消して、人に戻すこと
  4. D7：同じ入力で 2 回実行し、出力がバイト単位で同じこと（案の作業の hash は道具が前後で比べる）
"""
import csv
import filecmp
import json
import os
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
T = os.path.abspath(sys.argv[1])
OUT = os.path.join(T, "stage4")
os.makedirs(OUT, exist_ok=True)
WS, SHOCK = os.path.join(T, "ws_100"), os.path.join(T, "stage3", "ws_80")
LEVELS = os.path.join(T, "stage3", "shock_levels.csv")
COSTS = os.path.join(REPO, "docs", "development", "WOM_Cockpit_AfterCost_ThreeCases_appendix", "raise_cost_scenarios.csv")
SRC = "試行の仮定（依頼書 段 4）"


def write(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
    return path


def params(path, collect, credit="5000000"):
    rows = [("opening_cash", "0"), ("min_cash", "0")] + ([("credit_line", credit)] if credit is not None else [])
    rows += [(f"collect_lag:{ch}", str(collect)) for ch in ("SG_Distributor", "SG_EC", "SG_Store", "TH_Distributor")]
    rows += [("pay_lag:purchase", "4")] + [(f"pay_lag:{f}", "0") for f in (
        "conversion_cost", "freight", "marketing_cost", "sga_cost", "tariff", "warehouse_cost", "planned_output_raise")]
    return write(path, ["key", "value", "nature", "source", "reason"], [(k, v, "仮定", SRC, "") for k, v in rows])


cond = []
for cid in ("C01", "C02", "C03"):
    cond += [(f"holding_cost:{cid}", "0", "仮定", SRC, "検算：保有費 0 円を明示"),
             (f"other_fixed_cost:{cid}", "0", "仮定", SRC, "検算：その他の固定費 0 円を明示"),
             (f"depreciation:{cid}", "0", "仮定", SRC, "検算：償却 0 円を明示")]
COND = write(os.path.join(OUT, "conditions.csv"), ["key", "value", "nature", "source", "note"], cond)
RULES = write(os.path.join(OUT, "choose_rules.csv"), ["key", "value", "status", "note"],
              [("rule1_loss_le_gain", "on", "仮", "大杉さんが仮に採用（2026-12-27、J6）"),
               ("rule2_tie_by_estimate_range", "on", "仮", "大杉さんが仮に採用（2026-12-27、J7）")])


def choose(out, level, prm, shock=SHOCK, costs=COSTS):
    args = ["--ws", WS, "--shock-ws", shock, "--cases", "C02,C03", "--params", prm, "--costs", costs, "--level", level,
            "--conditions", COND, "--rules", RULES, "--levels", LEVELS, "--out", out]
    r = subprocess.run([sys.executable, "-m", "tools.finance_choose", *args], cwd=REPO, capture_output=True, text=True,
                       encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return {"rc": r.returncode, "out": r.stdout + r.stderr}


log = {}
for collect in (8, 4):
    prm = params(os.path.join(OUT, f"params_collect{collect}.csv"), collect)
    for level, tag in (("低", "low"), ("中", "mid"), ("高", "high")):
        log[f"collect{collect}_{tag}"] = choose(os.path.join(OUT, f"collect{collect}_{tag}"), level, prm)
# D4
p4 = params(os.path.join(OUT, "params_collect4.csv"), 4)
log["D4_no_credit"] = choose(os.path.join(OUT, "d4_no_credit"), "中",
                             params(os.path.join(OUT, "params_no_credit.csv"), 4, credit=None))
log["D4_no_shock"] = choose(os.path.join(OUT, "d4_no_shock"), "中", p4, shock=os.path.join(OUT, "no_such_ws"))
log["D4_no_cost"] = choose(os.path.join(OUT, "d4_no_cost"), "中", p4, costs=os.path.join(OUT, "no_such_costs.csv"))
# D7
log["D7_again"] = choose(os.path.join(OUT, "collect4_mid_again"), "中", p4)
a, b = os.path.join(OUT, "collect4_mid"), os.path.join(OUT, "collect4_mid_again")
names = sorted(os.listdir(a))
log["D7_byte_identical"] = sorted(os.listdir(b)) == names and all(
    filecmp.cmp(os.path.join(a, n), os.path.join(b, n), shallow=False) for n in names)
with open(os.path.join(OUT, "stage4_log.json"), "w", encoding="utf-8", newline="\n") as f:
    json.dump(log, f, ensure_ascii=False, indent=2)
    f.write("\n")
for k, v in log.items():
    print(f"=== {k}: " + (str(v) if not isinstance(v, dict) else f"rc={v['rc']}\n{v['out']}"))
