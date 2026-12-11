# -*- coding: utf-8 -*-
"""段 D1 の報告書の例：コマンド（tools.cockpit_cases）だけで、化粧品の写しに 5 つの案を作り、実行し、並べる。

    C01 元（需要 CSV だけ）
    C02 A：段 B の 16 行の記録に切り替え（需要は C01 とバイトで同じ）
    C03 B：A の直営店の 4 施策の start_week を 2027-W27（v2）           ← 受入 3
    C04 S：16 行 ＋ channel_shift（美容液、EC → 直営店、f 0.5）
    C05 S＋販促：S ＋ 直営店（美容液）の promo_uplift（W30〜W33・×1.5）  ← 受入 8

作業は output/demand_stepD1/ws（git の対象外）。比較の出力を、このフォルダの compare_* に写す。
実行：python docs/development/WOM_DemandPlanning_StepD1_appendix/make_example.py（計画を 15 回、10 分ほど）"""
import os
import shutil
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))
import test_demand_measure_log as B      # noqa: E402
import test_demand_step_c as SC          # noqa: E402
import test_demand_step_c2 as SC2        # noqa: E402

O = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(REPO, "output", "demand_stepD1")
WS = os.path.join(OUT, "ws")
if os.path.exists(OUT):
    shutil.rmtree(OUT)
os.makedirs(OUT)
logs = {"cos16": B.cosmetics_log_rows(),
        "shift": B.cosmetics_log_rows() + [SC.shift_row()],
        "shift_promo": B.cosmetics_log_rows() + [SC.shift_row()] + SC2.store_promo()}
for n, rows in logs.items():
    B.write_log(os.path.join(OUT, f"{n}.csv"), rows)

transcript = []


def cli(*a):
    cmd = [sys.executable, "-X", "utf8", "-m", "tools.cockpit_cases", *a]
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, encoding="utf-8")
    shown = " ".join(x.replace(REPO, "<repo>") for x in a)
    transcript.append(f"$ python -m tools.cockpit_cases {shown}\n{(r.stdout + r.stderr).strip()}\n[exit {r.returncode}]\n")
    print(transcript[-1])
    assert r.returncode == 0, r.stderr


cli("new", "--ws", WS, "--model", os.path.join(REPO, "data", "sample", "cosmetics-sg-th-2027-2029"),
    "--max-age-weeks", "52", "--name", "元（需要 CSV だけ）")
cli("copy", "--ws", WS, "--from", "C01", "--name", "A 記録")
cli("set", "--ws", WS, "--case", "C02", "measure-log", "--file", os.path.join(OUT, "cos16.csv"))
cli("copy", "--ws", WS, "--from", "C02", "--name", "B 直営店 W27")
ch = []
for m in ("M01_LAUNCH", "M01_RAMP", "M04_LAUNCH", "M04_RAMP"):
    ch += ["--change", f"{m}:start_week=2027-W27"]
cli("set", "--ws", WS, "--case", "C03", "measure-values", *ch)
cli("copy", "--ws", WS, "--from", "C02", "--name", "S 移動")
cli("set", "--ws", WS, "--case", "C04", "measure-log", "--file", os.path.join(OUT, "shift.csv"))
cli("copy", "--ws", WS, "--from", "C04", "--name", "S 移動＋直営店の販促")
cli("set", "--ws", WS, "--case", "C05", "measure-log", "--file", os.path.join(OUT, "shift_promo.csv"))
cli("run", "--ws", WS, "--case", "C01", "C02", "C03", "C04", "C05")
for base, alt in (("C02", "C03"), ("C04", "C05"), ("C01", "C02")):
    cli("compare", "--ws", WS, "--base", base, "--alt", alt)
cli("list", "--ws", WS)

for base, alt in (("C02", "C03"), ("C04", "C05"), ("C01", "C02")):
    src = os.path.join(WS, "compare", f"{base}__{alt}")
    dst = os.path.join(O, f"compare_{base}__{alt}")
    if os.path.exists(dst):
        shutil.rmtree(dst)
    os.makedirs(dst)
    for f in ("measure_log_diff.csv", "demand_attribution.csv", "compare.json"):
        if os.path.exists(os.path.join(src, f)):
            shutil.copyfile(os.path.join(src, f), os.path.join(dst, f))
with open(os.path.join(O, "transcript.txt"), "w", encoding="utf-8", newline="\n") as f:
    f.write("\n".join(t.replace(OUT, "<out>").replace(REPO, "<repo>") for t in transcript))
