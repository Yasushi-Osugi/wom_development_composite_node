# -*- coding: utf-8 -*-
"""
tools/plan_cockpit.py — 経営コックピット「画面は 5 つ、計画は 1 つ」の道具（画面と同じ表を JSON と文で出す）
==============================================================================================================
設計 `requests/WOM_ManagementCockpit_FiveScreens_Design_v0.1.md` §3、依頼書 段 1。計算は wom/plan_cockpit/。

    python -m tools.plan_cockpit --plan data/plans/cosmetics-sg-th [--set demand=minus20 --set ai_ratio=none]
        [--out <フォルダ>]

--set は前提の選択（前提の名前＝選択肢の名前。書かない前提は、表の最初に選ぶもの）。出力（--out。既定は
output/plan_cockpit/<計画の名前>/<選択>）：view.json（画面に出す表の全部）・view.txt（同じ数字の文）。
画面（python -m main --cockpit-plan）と同じ前提なら、同じ数字と文になる。Tk を使わない（Linux でも動く）。
段2：結果の前提の全部の選択肢を読む（最初の前提との違いと、固定した目盛のため）。view.json の goods は、モノと販路の集計
（wom/plan_cockpit/goods.py、設計 段2 §5）。

終了コード：0 ＝ 数字を出した、2 ＝ 計算結果が無い・計算できない（理由と直し方を出す）、1 ＝ 入力の誤り、
3 ＝ 入力のファイルが実行の間に変わった。同じ入力なら出力はバイト単位で同じ。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from wom.plan_cockpit import PlanError                     # noqa: E402
from wom.plan_cockpit import plan as PL                    # noqa: E402
from wom.plan_cockpit import results as RS                 # noqa: E402
from wom.plan_cockpit import view_boundary as VB           # noqa: E402
from wom.plan_cockpit import view_model as VM              # noqa: E402


def parse_sets(items):
    out = {}
    for s in items or []:
        if "=" not in s:
            raise PlanError(f"--set {s!r} は 前提=選択肢 の形で書く")
        k, v = s.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def input_files(plan_dir: str):
    out = []
    for root, _d, files in os.walk(plan_dir):
        for f in sorted(files):
            out.append(os.path.join(root, f))
    return sorted(out)


def digest(paths):
    h = {}
    for p in paths:
        with open(p, "rb") as f:
            h[p] = hashlib.sha256(f.read()).hexdigest()
    return h


def to_json(vm: dict) -> str:
    return json.dumps(vm, ensure_ascii=False, sort_keys=True, indent=1) + "\n"


def run(plan_dir: str, sel: dict, out_dir: str = "") -> tuple:
    plan = PL.read_plan(plan_dir)
    sel = PL.check_selection(plan, sel)
    cache = RS.load_all(plan)                      # 最初の前提との違いと、固定した目盛に、全部の結果を使う（画面と同じ）
    values = RS.get(cache, plan, sel)
    vm = VM.build(plan, values, sel, cache, boundary=VB.read(plan))
    if not out_dir:
        tag = "__".join(f"{k}-{sel[k]}" for k in sorted(sel))
        out_dir = os.path.join(REPO, "output", "plan_cockpit", os.path.basename(plan["folder"]), tag)
    os.makedirs(out_dir, exist_ok=True)
    files = {"view.json": to_json(vm), "view.txt": VM.text_report(vm)}
    for n, body in files.items():
        with open(os.path.join(out_dir, n), "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
    return vm, out_dir


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.plan_cockpit", description=__doc__.split("\n")[1])
    ap.add_argument("--plan", required=True, help="計画のフォルダ（例 data/plans/cosmetics-sg-th）")
    ap.add_argument("--set", action="append", default=[], help="前提の選択 前提=選択肢（何回でも）")
    ap.add_argument("--out", default="", help="出力のフォルダ")
    a = ap.parse_args(argv)
    try:
        sel = parse_sets(a.set)
        files = input_files(os.path.abspath(a.plan)) if os.path.isdir(a.plan) else []
        before = digest(files)
        vm, out = run(a.plan, sel, a.out)
    except PlanError as e:
        print(f"止めました：{e}", file=sys.stderr)
        return 1
    sys.stdout.write(VM.text_report(vm))
    print(f"\n出力：{out}")
    if digest(files) != before:
        print("入力のファイルが実行の間に変わった", file=sys.stderr)
        return 3
    return 0 if vm["computed"] else 2


if __name__ == "__main__":
    sys.exit(main())
