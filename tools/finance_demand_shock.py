# -*- coding: utf-8 -*-
"""
tools/finance_demand_shock.py — 財務層 第 2 段 段 3：全部の案に、需要の下振れを当てる（設計書 §3.3）

    python -m tools.finance_demand_shock --ws <作業（案は済み）> --out <新しいフォルダ>
        [--base C01] [--rate 20] [--step 5] [--extra-levels 97]

- 水準：見込みどおり（元の作業の結果をそのまま使う）と、5% 刻みで 100−step … 100−rate（--step・--rate）。
  --extra-levels は表に足すだけの水準（挟み込みには使わない）。
- 水準ごとに <out>/ws_<水準> へ作業を写し（案の model/・inputs/・case.json。実行の結果は写さない）、需要だけを縮めて
  全部の案を実行し直す（tools.cockpit_cases run）。元の作業は変えない（前後の全ファイルの hash を shock_log.json に記録）。
- 出力（同じ入力ならバイト単位で同じ。時刻を書かない）：
    shock_levels.csv    水準 × 案：需要の合計・納品・P0（報告期間）・増産しない案との差・費用・得
    shock_brackets.csv  案ごとに、得が 0 以下になる水準を 5% 刻みで挟む。--rate の水準での失う額
    shock_log.json      元の作業の hash（前・後）、各水準の需要の合計、実行の出力
- 終了コード：0 ＝ 全部計算した、2 ＝ 計算できない値がある（表に理由）、1 ＝ 入力の誤り
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from wom.finance import FinanceError                     # noqa: E402
from wom.finance import shock as S                       # noqa: E402

BRACKET_COLS = ["case", "case_name", "gain_expected", "gain_at_rate", "loss_at_rate", "rate", "bracket",
                "bracket_upper", "bracket_lower"]


def levels_of(rate: int, step: int):
    if not (0 < step <= rate < 100) or rate % step:
        raise FinanceError(f"--rate {rate}・--step {step}：0 < step ≦ rate < 100、rate は step の倍数にする")
    return [100 - k for k in range(step, rate + 1, step)]


def run_level(src, out, base, pct):
    from wom.cockpit import cases as C
    ws = os.path.join(out, f"ws_{pct}")
    ids = C.case_ids(src)
    S.copy_workspace(src, ws, ids)
    lots = None
    for cid in ids:
        lots = S.shrink_demand(os.path.join(ws, cid, "model", S.DEMAND), pct)
    r = subprocess.run([sys.executable, "-m", "tools.cockpit_cases", "run", "--ws", ws, "--case", *ids], cwd=REPO,
                       capture_output=True, text=True, encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return ws, lots, {"rc": r.returncode, "out": (r.stdout + r.stderr)[-4000:]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ws", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--base", default="C01", help="増産しない案（差の基準）")
    ap.add_argument("--rate", type=int, default=20, help="下振れの率（%%）。既定 20（J4 の仮の値）")
    ap.add_argument("--step", type=int, default=5, help="挟み込みの刻み（%%）")
    ap.add_argument("--extra-levels", default="", help="表に足す水準（残す需要の %%、comma 区切り。例 97）")
    a = ap.parse_args(argv)
    try:
        from wom.cockpit import cases as C
        src, out = os.path.abspath(a.ws), os.path.abspath(a.out)
        steps = levels_of(a.rate, a.step)
        extra = [int(x) for x in a.extra_levels.split(",") if x.strip()]
        if any(not (0 < x < 100) for x in extra):
            raise FinanceError("--extra-levels は 1〜99")
        if os.path.exists(out) and os.listdir(out):
            raise FinanceError(f"{out} は空ではありません（新しい場所にする）")
        os.makedirs(out, exist_ok=True)
        before = S.tree_digest(src)
        rows = S.level_rows(src, "100", a.base, "元の作業")
        log = {"source": os.path.relpath(src, REPO).replace("\\", "/"), "base": a.base, "rate": a.rate,
               "step": a.step, "levels": {}}
        for pct in sorted(set(steps + extra), reverse=True):
            ws, lots, run = run_level(src, out, a.base, pct)
            log["levels"][str(pct)] = {"demand_lots": lots, "run": run}
            rows += S.level_rows(ws, str(pct), a.base, f"写し ws_{pct}")
        after = S.tree_digest(src)
        log["source_unchanged"] = before == after
        log["source_files"] = len(before)
    except FinanceError as e:
        print(f"止めた：{e}", file=sys.stderr)
        return 1
    S.write_csv(os.path.join(out, "shock_levels.csv"), rows, S.RESULT_COLS + ["reasons"])
    br = []
    names = {r["case"]: r["case_name"] for r in rows}
    for cid in [c for c in names if c != a.base]:
        b = S.bracket(rows, cid, [100] + steps)
        g = {r["level"]: r["gain"] for r in rows if r["case"] == cid}
        gr = g.get(str(100 - a.rate))
        br.append({"case": cid, "case_name": names[cid], "gain_expected": g.get("100"), "gain_at_rate": gr,
                   "loss_at_rate": None if gr is None else -gr, "rate": a.rate, "bracket": b["text"],
                   "bracket_upper": b["upper"], "bracket_lower": b["lower"]})
    S.write_csv(os.path.join(out, "shock_brackets.csv"), br, BRACKET_COLS)
    with open(os.path.join(out, "shock_log.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(log, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    for r in rows:
        print(f"{r['level']:>4} {r['case']} {r['case_name']}：需要 {r['demand_lots']} lot・P0 {r['P0']}・差 {r['P0_diff']}"
              f"・得 {r['gain']}" + (f"（{' / '.join(r['reasons'])}）" if r["reasons"] else ""))
    for b in br:
        print(f"{b['case']} {b['case_name']}：得が 0 以下になる水準 {b['bracket']}・{a.rate}% 減で失う額 {b['loss_at_rate']}")
    print(f"元の作業：{'変わっていない' if log['source_unchanged'] else '変わった'}（{log['source_files']} ファイル）")
    bad = any(r["gain"] is None for r in rows) or any(v["run"]["rc"] for v in log["levels"].values())
    return 2 if bad or not log["source_unchanged"] else 0


if __name__ == "__main__":
    sys.exit(main())
