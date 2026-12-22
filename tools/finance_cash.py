# -*- coding: utf-8 -*-
"""
tools/finance_cash.py — 財務層 第 1 段：案を重ねた資金の比較（道具）
====================================================================
依頼書 `requests/RequestLetter_WOM_FinancialLayer_Stage1_to_CodeKun.md` §2.2。計算は `wom/finance/`。

複数の案（最初が基準）に、(1) イベント表の作成（Value Chain 台帳＋案の追加費用）と (2) 決済と残高の計算を当て、
比較の出力を書く。範囲はタイ向け lot に対応付けた取引（第 1 段の決定 K1）。

案の指定（どちらか）：

  コックピットの作業から（前提は各案の inputs/finance_params.csv、--params で全案に上書き。済みでない案は計算しない）：
    python -m tools.finance_cash --ws output/cockpit_cases/<作業> --cases C01,C02,C03 [--out <フォルダ>]

  Value Chain の出力フォルダと追加費用の組から（前提は --params、通貨は --hq-currency で明示）：
    python -m tools.finance_cash --case 基準=output/rehearsal/vc_base \\
        --case 小規模=output/rehearsal/vc_small;<追加費用.csv> --params finance_params.csv --hq-currency JPY --out <フォルダ>

出力（--out。作業から実行したときの既定は <作業>/finance/<案>__<案>…）：
    fin_events.csv・fin_settlements.csv・fin_balance_weekly.csv・fin_summary.csv・fin_scope.csv・fin_checks.json・
    fin_cash_overlay.png

終了コード：0 ＝ 全案を計算し照合も通った、2 ＝ 計算できない案がある（理由は fin_summary.csv・標準出力）、
3 ＝ 照合が通らない（fin_checks.json）、1 ＝ 入力の誤り。同じ入力なら出力は同じ（再現性）。
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import pandas as pd                                       # noqa: E402

from wom.finance import FinanceError                      # noqa: E402
from wom.finance import overlay as O                       # noqa: E402
from wom.finance import params as P                        # noqa: E402


def _read_csv_rows(path: str):
    with open(path, "rb") as f:
        text = f.read().decode("utf-8-sig")
    return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(io.StringIO(text, newline=""))]


def cases_from_ws(ws: str, ids, params_file=None):
    """The cases of a cockpit workspace (the same inputs as the screen's cash section). A case that is not 済み is
    not computed (its reason is in the outputs)."""
    from wom.cockpit import compare_view_model as V
    cases = [V.cash_case(ws, cid) for cid in ids]
    hqs = {c["hq"] for c in cases if "hq" in c}
    if len(hqs) > 1:
        raise FinanceError(f"案の報告通貨が違います：{sorted(hqs)}")
    if params_file:
        prm = P.read_rows(params_file)
        for c in cases:
            if "params" in c:
                c["params"] = prm
    return cases, (hqs.pop() if hqs else "JPY")


def cases_from_args(specs, params_file):
    out = []
    prm = P.read_rows(params_file) if params_file else []
    for s in specs:
        name, sep, rest = s.partition("=")
        if not sep or not name.strip():
            raise FinanceError(f"--case {s!r} は 名前=VCの出力フォルダ[;追加費用.csv] の形にする")
        vc, _sep, fc = rest.partition(";")
        rows = _read_csv_rows(fc.strip()) if fc.strip() else []
        out.append({"case": name.strip(), "name": name.strip(), "vc_dir": vc.strip(), "fixed_cost": rows, "params": prm})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ws", help="コックピットの作業のフォルダ")
    ap.add_argument("--cases", help="作業の案の ID（カンマ区切り。最初が基準）")
    ap.add_argument("--case", action="append", default=[], help="名前=VCの出力フォルダ[;追加費用.csv]（繰り返す。最初が基準）")
    ap.add_argument("--params", help="前提の表 finance_params.csv（全案に使う）")
    ap.add_argument("--hq-currency", help="報告通貨（--case のとき必須。例 JPY）")
    ap.add_argument("--out", help="出力のフォルダ")
    a = ap.parse_args(argv)
    try:
        if a.ws:
            if a.case or not a.cases:
                raise FinanceError("--ws のときは --cases を使う（--case は使わない）")
            ids = [x.strip() for x in a.cases.split(",") if x.strip()]
            cases, hq = cases_from_ws(a.ws, ids, a.params)
            out = a.out or os.path.join(a.ws, "finance", "__".join(ids))
        else:
            if not a.case:
                raise FinanceError("案がありません（--ws と --cases、または --case を指定する）")
            if not a.hq_currency:
                raise FinanceError("--case のときは --hq-currency を指定する（黙った既定値は作らない）")
            if not a.out:
                raise FinanceError("--case のときは --out を指定する")
            cases, hq, out = cases_from_args(a.case, a.params), a.hq_currency.strip(), a.out
        res = O.compare(cases, hq)
        paths = O.write_outputs(res, out)
    except FinanceError as e:
        print(f"止めた：{e}", file=sys.stderr)
        return 1
    s = res["summary"]
    for _i, r in s.iterrows():
        if r["computed"]:
            print(f"{r['case']} {r['name']}：最大持出 {r['max_outflow']:,.0f} 円（{r['max_outflow_week'] or '—'}）・"
                  f"追加必要資金 {r['required_funding']:,.0f} 円・回復 {r['recovery_week']}・"
                  f"期末 {r['end_balance']:,.0f} 円（未決済 入金 {r['pending_in']:,.0f}・支払 {r['pending_out']:,.0f}）・"
                  f"総資金枠：{r['credit_judgement']}"
                  + ("" if pd.isna(r["credit_margin"]) else f"（余裕 {r['credit_margin']:,.0f} 円）"))
        else:
            print(f"{r['case']} {r['name']}：計算しない — {r['reasons']}")
    for x in res["overlay_reasons"]:
        print(f"重ねない：{x}")
    print(f"照合：{'通った' if res['checks']['ok'] else '通らない（fin_checks.json）'}")
    print(f"-> {out}")
    if not all(s.computed):
        return 2
    return 0 if res["checks"]["ok"] and not res["overlay_reasons"] else 3


if __name__ == "__main__":
    sys.exit(main())
