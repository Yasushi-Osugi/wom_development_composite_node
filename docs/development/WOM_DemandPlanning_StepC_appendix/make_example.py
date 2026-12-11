# -*- coding: utf-8 -*-
"""段 C の報告書の例：設例（直営店の開店週 W14 → W27）と、美容液の EC → 直営店の移動（f 0.5）を、
道具（gen_demand_from_measure_log・compare_measure_logs）で作り、化粧品の写しを 2 案で計画して compare_scenarios と並べる。"""
import os, shutil, sys, json, subprocess
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, REPO); sys.path.insert(0, os.path.join(REPO, "tests"))
import test_demand_measure_log as B
import test_demand_step_c as T
O = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
def run(*a):
    r = subprocess.run([PY, "-X", "utf8", "-m", *a], cwd=REPO, capture_output=True, text=True, encoding="utf-8")
    print(r.stdout.strip()[-400:], r.stderr.strip()[-400:]); assert r.returncode == 0
model = os.path.join(O, "model"); os.makedirs(model); shutil.copy(os.path.join(B.COS, "sc_tree_master.csv"), model)
for name, rows in (("A", T.log_a()), ("B", T.log_b()), ("A_shift", T.log_a() + [T.shift_row()]),
                   ("B_shift", T.log_b() + [T.shift_row()])):
    d = os.path.join(O, name); os.makedirs(d)
    B.write_log(os.path.join(d, "plan_measure_log.csv"), rows)
    run("tools.gen_demand_from_measure_log", "--model-dir", model, "--plan-start", B.START, "--plan-end", B.END,
        "--log", os.path.join(d, "plan_measure_log.csv"), "--out", os.path.join(d, "demand_forecast.csv"))
for a, b, out in (("A", "B", "cmp_store"), ("A_shift", "B_shift", "cmp_store_shift")):
    run("tools.compare_measure_logs", "--log-a", f"{O}/{a}/plan_measure_log.csv", "--log-b", f"{O}/{b}/plan_measure_log.csv",
        "--trace-a", f"{O}/{a}/demand_measure_trace.json", "--trace-b", f"{O}/{b}/demand_measure_trace.json",
        "--out", f"{O}/{out}")
from wom.cockpit import cases as C
from wom.cockpit import case_runner as R
ws = os.path.join(O, "ws")
C.create_workspace(ws, B.COS, max_age_weeks=52)
C.copy_case(ws, "C01", "store_W27")
shutil.copyfile(f"{O}/A/demand_forecast.csv", f"{ws}/C01/model/demand_forecast.csv")
shutil.copyfile(f"{O}/B/demand_forecast.csv", f"{ws}/C02/model/demand_forecast.csv")
for cid in ("C01", "C02"):
    R.run_case(ws, cid); print(cid, C.status(ws, cid)["state"])
R.compare_cases(ws, "C01", "C02")
print("compare ->", f"{ws}/compare/C01__C02")
