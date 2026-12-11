# -*- coding: utf-8 -*-
"""段 C2 の報告書の例：化粧品の美容液 EC の販促（W20〜W23・×1.5、落ち込み 2 週・r 0.2）と、EC → 直営店の移動
（f 0.5）＋直営店の販促（W30〜W33・×1.5）、期間外の落ち込みの例を、道具で作って比べる。"""
import os, sys, subprocess
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, REPO); sys.path.insert(0, os.path.join(REPO, "tests"))
import test_demand_measure_log as B
import test_demand_step_c as C
import test_demand_step_c2 as C2
O = os.path.dirname(os.path.abspath(__file__))
model = os.path.join(O, "model"); os.makedirs(model)
import shutil; shutil.copy(os.path.join(B.COS, "sc_tree_master.csv"), model)
def run(*a):
    r = subprocess.run([sys.executable, "-X", "utf8", "-m", *a], cwd=REPO, capture_output=True, text=True, encoding="utf-8")
    print(r.stdout.strip()); assert r.returncode == 0, r.stderr
cases = {"A": B.cosmetics_log_rows(), "B_promo": B.cosmetics_log_rows() + C2.promo_ec(),
         "S": B.cosmetics_log_rows() + [C.shift_row()],
         "S_promo": B.cosmetics_log_rows() + [C.shift_row()] + C2.store_promo(),
         "B_last": B.cosmetics_log_rows() + [C2.P("P09", "2029-W51", "2029-W52", 1.5), C2.R("P09R", "2030-W01", 2, 0.2)]}
for n, rows in cases.items():
    d = os.path.join(O, n); os.makedirs(d)
    B.write_log(os.path.join(d, "plan_measure_log.csv"), rows)
    run("tools.gen_demand_from_measure_log", "--model-dir", model, "--plan-start", B.START, "--plan-end", B.END,
        "--log", os.path.join(d, "plan_measure_log.csv"), "--out", os.path.join(d, "demand_forecast.csv"))
for a, b in (("A", "B_promo"), ("S", "S_promo"), ("A", "B_last")):
    run("tools.compare_measure_logs", "--log-a", f"{O}/{a}/plan_measure_log.csv", "--log-b", f"{O}/{b}/plan_measure_log.csv",
        "--trace-a", f"{O}/{a}/demand_measure_trace.json", "--trace-b", f"{O}/{b}/demand_measure_trace.json",
        "--out", f"{O}/cmp_{a}_{b}")
