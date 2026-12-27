# -*- coding: utf-8 -*-
"""
tools/finance_increment.py — 財務層 第 2 段 段 1：増産による資金の増減（グループの外部取引）
=============================================================================================
依頼書 `requests/RequestLetter_WOM_FinancialLayer_Stage2_JudgmentTrial_to_CodeKun.md` 段 1。計算は
`wom/finance/increment.py`。第 1 段の道具（tools/finance_cash.py、タイ向けの範囲）とは別の範囲。

    python -m tools.finance_increment --ws <作業> --base C01 --cases C02,C03 --params <finance_params.csv>
        [--out <フォルダ>] [--p09-case C03] [--write] [--decisions docs/decisions] [--as-of 2026-12-27]

基準（--base、増産しない案）と各案の差を、全販路の外部取引で週ごとに出す。前提（--params）は全案に同じものを使う。
増産の確保費のように支払週を持たない費用は、発生の週 ＋ 支払ラグ（前提 pay_lag:<費目コード>）に払う。

出力（--out。既定は <作業>/finance_increment/<基準>__<案>…）：
    inc_weekly.csv・inc_summary.csv・inc_scope.csv・inc_checks.json・inc_p09.txt（判定できたときだけ）、
    段 2：inc_commitments.csv（費用の約束ごとの、最後まで続けた額とやめたときの費用）・inc_investments.csv（投資の
    未回収額。評価期間の終わり）

段 2（固定費と投資）：案の inputs/finance_commitments.csv・finance_investments.csv を読む（wom/finance/commitments.py）。
固定費込みの営業利益 ＝ P0 − 案の追加費用 − まだ P0 に入っていない固定費 − 償却（inc_summary.csv の
operating_profit_window）。

前提 P09（増産の費用と入金のずれは、資金枠に収まるか）の行：既定は見せるだけ。--write で
<decisions>/premise_states.csv に 1 行を追記する（同じ行が既にあれば書かない）。出典は inc_p09.txt（リポジトリの中に
置くこと。外なら書かない）。

終了コード：0 ＝ 計算し照合も通った、2 ＝ 計算できない案がある、3 ＝ 照合が通らない、1 ＝ 入力の誤り。
同じ入力なら出力は同じ。
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import pandas as pd                                       # noqa: E402

from wom.finance import FinanceError                      # noqa: E402
from wom.finance import increment as I                     # noqa: E402
from wom.finance import params as P                        # noqa: E402

STATE_COLS = ["premise_id", "since", "state", "source", "quote"]
SUMMARY_COLS = ["case", "base", "name", "computed", "reasons", "calc_start", "eval_end", "opening_cash", "min_cash",
                "credit_line", "max_outflow", "max_outflow_week", "cum_cf_min", "min_balance", "min_balance_week",
                "recovery_week", "required_funding", "additional_capacity", "credit_margin", "credit_judgement",
                "end_cum_cf", "pending_in", "pending_out", "cum_cf_after_all_settled", "incremental_profit",
                "delta_p0_window", "additional_cost_window", "fixed_cost_window", "depreciation_window",
                "operating_profit_window", "delta_delivered_lots"]


def _round(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    for c in d.columns:
        if d[c].dtype.kind == "f":
            d[c] = d[c].round(6)
    return d


def load_cases(ws: str, ids, params_rows, notice_weeks=None):
    """The group-scope result of each case of a cockpit workspace (a case that is not 済み is not computed).
    段 2：案の inputs/finance_commitments.csv・finance_investments.csv があれば読む。"""
    from wom.cockpit import cases as C
    from wom.cockpit import compare_view_model as V
    from wom.finance import commitments as CM
    cases = [V.cash_case(ws, cid) for cid in ids]
    hqs = {c["hq"] for c in cases if "hq" in c}
    if len(hqs) > 1:
        raise FinanceError(f"案の報告通貨が違います：{sorted(hqs)}")
    out = []
    for c in cases:
        if "vc_dir" not in c:
            r = c["result"]
            out.append({"case": r["case"], "name": r["name"], "computed": False, "reasons": r["reasons"]})
            continue
        inp = os.path.join(C.case_dir(ws, c["case"]), "inputs")
        out.append(I.case_result(c["case"], c["vc_dir"], c["fixed_cost"], params_rows, c["hq"], c["name"],
                                 commit_rows=CM.read_commitments(os.path.join(inp, CM.COMMIT_FILE)),
                                 invest_rows=CM.read_investments(os.path.join(inp, CM.INVEST_FILE)),
                                 notice_weeks=notice_weeks))
    return out


def scope_rows(results, params_rows):
    rows = []

    def add(case, section, item, n=None, amount=None, value="", nature="", source="", reason=""):
        rows.append({"case": case, "section": section, "item": item, "n": n, "amount": amount, "value": value,
                     "nature": nature, "source": source, "reason": reason})
    for r in results:
        c = r["case"]
        add(c, "範囲", I.SCOPE_NAME, reason=I.NOTE_SCOPE)
        if "params" in r:
            for t in r["params"].table:
                add(c, "前提", t["label"], value=t["value"], nature=t["nature"], source=t.get("source", ""),
                    reason=t.get("reason", ""))
        if "summary" in r:
            s = r["summary"]
            for e in s["events"]:
                add(c, "含む行（イベント）", f"{e['kind']}・{e['family']}・{e['scope']}・{e['price_type']}・{e['basis']}",
                    e["n"], e["amount"])
            ic = s["intercompany_excluded"]
            add(c, "含まない行（法人間）", "法人間の取引", ic["n"], ic["amount"], reason="グループ内で消える")
            for e in s["not_events"]:
                add(c, "含まない行", f"{e['kind']}・{e['scope']}・{e['basis']}・{e['family']}・{e['price_type']}",
                    e["n"], e["amount"])
            for f in s["fixed_cost"]:
                add(c, "案の追加費用", f["name"], f.get("accrual_weeks"), f.get("total"),
                    value=f"発生 {f['accrual']}・週額 {f['weekly_amount']} {f['currency']}・支払 {f['payment']}",
                    reason=f["handling"])
            for x in s.get("commitments", []):
                add(c, "費用の約束（段 2）", x["cost_item"], x["weeks_v"], x["weekly_v"] * x["weeks_v"],
                    value=f"{x['kind']}・{x['start']}〜{x['end']}・週額 {x['weekly']}・止まるまで "
                          f"{x['stop_weeks'] or '未設定'} 週・戻らない金額 {x['sunk_amount'] or '未設定'}",
                    nature=x["nature"], source=x["source"],
                    reason="金額は fixed_cost.csv（やめる条件だけをここに）" if x["kind"] == "追加費用"
                    else "まだ P0 に入っていない固定費")
        for x in r.get("investments", []):
            add(c, "投資（段 2）", x["investment_id"], int(x["use_weeks_v"]), x["amount_v"],
                value=f"決める {x['decide_week']}・支払 {x['payment_week']}・使用開始 {x['use_start_week']}・"
                      f"{int(x['use_weeks_v'])} 週・残存 {x['residual'] or '未設定'}",
                nature=x["nature"], source=x["source"])
        for x in r["reasons"]:
            add(c, "計算できない理由", x)
        add(c, "注意書き", I.NOTE_BASIS)
    return pd.DataFrame(rows)


def p09_row(line: str, source_rel: str, as_of: str) -> dict:
    state = next(s for s in I.P09_STATES if f"：{s}（" in line)
    return {"premise_id": I.P09, "since": as_of, "state": state, "source": source_rel, "quote": line}


def append_state(folder: str, row: dict) -> bool:
    """Append one row to <folder>/premise_states.csv (False when the same row is already there)."""
    p = os.path.join(folder, "premise_states.csv")
    with open(p, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text, newline="")))
    if any(all(r.get(k, "") == row[k] for k in STATE_COLS) for r in rows):
        return False
    buf = io.StringIO(newline="")
    csv.DictWriter(buf, fieldnames=STATE_COLS, lineterminator="\n").writerow(row)
    add = buf.getvalue().encode("utf-8")
    with open(p, "ab") as f:
        if raw and not raw.endswith(b"\n"):
            f.write(b"\n")
        f.write(add)
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ws", required=True, help="コックピットの作業のフォルダ")
    ap.add_argument("--base", required=True, help="基準の案（増産しない案）の ID")
    ap.add_argument("--cases", required=True, help="比べる案の ID（カンマ区切り）")
    ap.add_argument("--params", required=True, help="前提の表 finance_params.csv（全案に使う）")
    ap.add_argument("--out", help="出力のフォルダ")
    ap.add_argument("--p09-case", help="前提 P09 の判定に使う案（案が 1 つなら省略可）")
    ap.add_argument("--notice-weeks", type=int, help="段 2：やめたときの費用の「気づくまでの週数」（省略なら出さない）")
    ap.add_argument("--write", action="store_true", help="P09 の行を premise_states.csv に追記する")
    ap.add_argument("--decisions", default=os.path.join(REPO, "docs", "decisions"), help="判断のつながりの表のフォルダ")
    ap.add_argument("--as-of", default=dt.date.today().isoformat(), help="P09 の行の日付（YYYY-MM-DD）")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        ids = [x.strip() for x in a.cases.split(",") if x.strip()]
        if not ids or a.base in ids:
            raise FinanceError("--cases に比べる案を入れる（基準は入れない）")
        params_rows = P.read_rows(a.params)
        if not params_rows:
            raise FinanceError(f"{a.params}：前提の表が無いか空です")
        P.check_rows(params_rows)
        dt.date.fromisoformat(a.as_of)
        res = load_cases(a.ws, [a.base] + ids, params_rows, a.notice_weeks)
    except (FinanceError, ValueError) as e:
        print(f"止めた：{e}", file=sys.stderr)
        return 1
    base, alts = res[0], res[1:]
    incs = [I.increment(base, r) for r in alts]
    out = a.out or os.path.join(a.ws, "finance_increment", "__".join([a.base] + ids))
    os.makedirs(out, exist_ok=True)
    weekly = [x["weekly"] for x in incs if x["computed"]]
    _round(pd.concat(weekly, ignore_index=True) if weekly else pd.DataFrame()).to_csv(
        os.path.join(out, "inc_weekly.csv"), index=False, encoding="utf-8", lineterminator="\n")
    srows = []
    for x in incs:
        row = {"case": x["case"], "base": x["base"], "name": x["name"], "computed": x["computed"],
               "reasons": " / ".join(x["reasons"])}
        if x["computed"]:
            row.update(x["metrics"])
        srows.append(row)
    sm = pd.DataFrame(srows)
    for c in SUMMARY_COLS:
        if c not in sm:
            sm[c] = None
    _round(sm[SUMMARY_COLS]).to_csv(os.path.join(out, "inc_summary.csv"), index=False, encoding="utf-8",
                                    lineterminator="\n")
    _round(scope_rows(res, params_rows)).to_csv(os.path.join(out, "inc_scope.csv"), index=False, encoding="utf-8",
                                                lineterminator="\n")
    cm = [r["commitment_table"].assign(case=r["case"]) for r in res if "commitment_table" in r
          and len(r["commitment_table"])]
    _round(pd.concat(cm, ignore_index=True) if cm else pd.DataFrame()).to_csv(
        os.path.join(out, "inc_commitments.csv"), index=False, encoding="utf-8", lineterminator="\n")
    iv = [dict(u, case=r["case"]) for r in res if r.get("computed") for u in r["unrecovered"]]
    _round(pd.DataFrame(iv)).to_csv(os.path.join(out, "inc_investments.csv"), index=False, encoding="utf-8",
                                    lineterminator="\n")
    ck = {x["case"]: (x["checks"] if x["computed"] else {"ok": False, "reasons": x["reasons"]}) for x in incs}
    allok = all(v["ok"] for v in ck.values())
    with open(os.path.join(out, "inc_checks.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"ok": allok, "cases": ck}, f, ensure_ascii=False, indent=2, default=float)
        f.write("\n")
    for x in incs:
        if x["computed"]:
            m = x["metrics"]
            print(f"{x['case']} − {x['base']}：最大持出 {m['max_outflow']:,.0f} 円（{m['max_outflow_week'] or '—'}）・"
                  f"追加必要資金 {m['required_funding']:,.0f} 円・総資金枠：{m['credit_judgement']}・"
                  f"増分の損益 {m['incremental_profit']:,.0f} 円（P0 の差 {m['delta_p0_window']:,.0f} − 費用 "
                  f"{m['additional_cost_window']:,.0f}" + "".join(
                      f" − {n} {m[k]:,.0f}" for k, n in (("fixed_cost_window", "固定費"),
                                                          ("depreciation_window", "償却")) if abs(m[k]) > 0.5)
                  + "）")
        else:
            print(f"{x['case']}：計算しない — {' / '.join(x['reasons'])}")
    # 前提 P09
    pick = a.p09_case or (ids[0] if len(ids) == 1 else None)
    p09_path = os.path.join(out, "inc_p09.txt")
    if os.path.exists(p09_path):
        os.remove(p09_path)
    if pick is None:
        print("P09：判定に使う案を --p09-case で指定する（案が 2 つ以上）")
    elif pick not in ids:
        print(f"止めた：--p09-case {pick} が --cases に無い", file=sys.stderr)
        return 1
    else:
        x = incs[ids.index(pick)]
        line = I.p09_line(x)
        if line is None:
            print("P09：判定できない（" + (" / ".join(x["reasons"]) if not x["computed"]
                                         else x["metrics"]["credit_judgement"]) + "）。行を作らない")
        else:
            with open(p09_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(line + "\n")
            rel = os.path.relpath(os.path.abspath(p09_path), REPO).replace(os.sep, "/")
            inside = not rel.startswith("..") and not os.path.isabs(rel)
            row = p09_row(line, rel if inside else os.path.abspath(p09_path), a.as_of)
            print("P09 の行：" + ",".join(row[k] for k in STATE_COLS))
            if a.write:
                if not inside:
                    print("止めた：出力のフォルダがリポジトリの外なので、出典にできない（--out をリポジトリの中にする）",
                          file=sys.stderr)
                    return 1
                done = append_state(a.decisions, row)
                print(f"→ {os.path.join(a.decisions, 'premise_states.csv')} に" + ("追記した" if done else
                                                                                   "同じ行があるので書かない"))
            else:
                print("（見せるだけ。--write で premise_states.csv に追記する）")
    print(f"照合：{'通った' if allok else '通らない（inc_checks.json）'}")
    print(f"-> {out}")
    if not all(x["computed"] for x in incs):
        return 2
    return 0 if allok else 3


if __name__ == "__main__":
    sys.exit(main())
