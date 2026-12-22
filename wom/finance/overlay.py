# -*- coding: utf-8 -*-
"""
複数の案を重ねる（設計書 §4.5、依頼書 §2.2）：各案に (1) イベント表 → (2) 決済と残高 を当て、比較表・範囲の一覧・
照合・グラフを作る。画面（wom/cockpit）と道具（tools/finance_cash.py）が同じ関数を使う（同じ値・同じ規則）。

案は互いに排他的な選択肢なので、各案を同じ総資金枠（期首資金を含む）と比べる（枠を分けたり合算したりしない）。重ねる案の
共通の前提（期首資金・最低維持資金・総資金枠・計算の開始週・評価期間の終わり）が違えば、重ねずに理由を返す。
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from wom.finance import (ASSUMPTION_CONVERSION, FinanceError, NOT_INCLUDED, NOTE_BASIS, NOTE_FUND, NOTE_FX, NOTE_SCOPE,
                         SCOPE_CHANNEL, SCOPE_NAME)
from wom.finance import cash as K
from wom.finance import events as E
from wom.finance import params as P
from wom.finance.weeks import week_ord

OUT_FILES = ("fin_events.csv", "fin_settlements.csv", "fin_balance_weekly.csv", "fin_summary.csv", "fin_scope.csv",
             "fin_checks.json", "fin_cash_overlay.png")
FONT_FAMILY = ["Yu Gothic", "DejaVu Sans"]
COLORS = ["#5B6770", "#2A78D6", "#E07B39", "#2E8B57", "#8E44AD", "#B8860B", "#C0392B", "#16A085"]
SUMMARY_COLS = [
    "case", "name", "role", "computed", "reasons", "calc_start", "eval_end", "opening_cash", "min_cash", "credit_line",
    "lags", "max_outflow", "max_outflow_week", "cum_cf_min", "min_balance", "min_balance_week", "trough_first_week",
    "trough_last_week", "trough_weeks", "below_weeks", "below_first_week", "below_last_week", "recovery_week",
    "required_funding", "first_payment_week", "post_payment_from_week", "post_payment_trough",
    "post_payment_trough_week", "post_payment_reason", "end_balance",
    "pending_in", "pending_out", "balance_after_all_settled", "additional_capacity", "credit_margin", "credit_judgement", "delivered_lots",
    "delta_delivered_lots", "revenue", "cogs", "gross_profit", "gross_margin_pct", "expense", "additional_cost",
    "profit", "incremental_profit_scope", "p0_report", "delta_p0_report", "additional_cost_report",
    "incremental_profit_company"]
# the rows of the comparison table on the screen and their labels (the same values as fin_summary.csv)
TABLE_ROWS = [
    ("max_outflow", "最大持出額（円）"), ("max_outflow_week", "その週"),
    ("post_payment_from_week", "支払の後の谷の測り始め（重ねた案の最も早い支払週）"),
    ("post_payment_trough", "販促などの支払の後の谷（円）"), ("post_payment_trough_week", "その週"),
    ("recovery_week", "資金の回復週"), ("required_funding", "追加必要資金 F（円）"),
    ("min_balance", "最低残高（円）"), ("min_balance_week", "最低残高の週"),
    ("trough_weeks", "最低残高が続く週数"), ("below_weeks", "最低維持資金を下回る週数"),
    ("end_balance", "評価期間末の残高（円）"), ("pending_in", "未決済予定 入金（円）"),
    ("pending_out", "未決済予定 支払（円）"), ("balance_after_all_settled", "全決済後の残高（円）"),
    ("credit_line", "総資金枠（期首資金を含む、円）"), ("additional_capacity", "追加で使える額（総資金枠 − 期首資金、円）"),
    ("credit_margin", "余裕（追加で使える額 − F、円。負は不足）"), ("credit_judgement", "総資金枠の判定"),
    ("gross_margin_pct", "粗利率（%、範囲内）"), ("delivered_lots", "納品 lot 数（範囲内）"),
    ("delta_delivered_lots", "追加納品量（lot、基準との差）"),
    ("additional_cost", "案の追加費用（円、評価期間の発生）"),
    ("incremental_profit_scope", "追加費用を引いた後の増分利益（円、範囲内・基準との差）"),
    ("incremental_profit_company", "参考：全社 P0 の差 − 追加費用の差（円、報告期間）")]


def case_result(name: str, vc_dir: str, fc_rows: List[dict], params_rows: List[dict], hq_currency: str = "JPY",
                scope: str = SCOPE_CHANNEL, label: str = "", vc: Optional[dict] = None) -> dict:
    """(1) and (2) for one case. Never raises for a reason of the data: the reason is in "reasons"."""
    out = {"case": name, "name": label or name, "vc_dir": os.path.abspath(vc_dir), "computed": False, "reasons": []}
    try:
        vc = vc or E.read_vc(vc_dir)
        ev, summ, reasons = E.build(vc, fc_rows, name, hq_currency, scope)
        p = P.resolve(params_rows, vc["info"]["horizon"])
    except FinanceError as e:
        out["reasons"] = [str(e)]
        return out
    out.update(events=ev, summary=summ, params=p, vc_info=vc["info"])
    out["company_check"] = E.company_report_check(vc)
    out["scope_profit_check"] = E.scope_profit_check(vc, ev, scope)
    if not out["company_check"]["ok"]:
        reasons = reasons + [f"台帳の行の選び方が V3 と合わない（全社・報告期間の P0：行から "
                             f"{out['company_check']['p0_from_lines']:,.0f}、V3 {out['company_check']['p0_v3']:,.0f}）"]
    r = K.compute(ev, p, name, reasons)
    out["result"] = r
    out["computed"] = r["computed"]
    out["reasons"] = r["reasons"]
    if r["computed"]:
        s = week_ord(p.calc_start)
        rep = week_ord(vc["info"]["report_start"])
        fa = ev[ev.kind == "fc_accrual"]
        out["additional_cost_report"] = float(fa.loc[[week_ord(w) >= rep for w in fa.week], "amount_hq"].sum()) \
            if len(fa) else 0.0
        _ = s
    return out


def overlay_reasons(results: List[dict]) -> List[str]:
    """Why the computed cases cannot be drawn together (the same premises and calendar weeks, 設計書 §4.5)."""
    ok = [r for r in results if r["computed"]]
    out = []
    if len({r["params"].common() for r in ok}) > 1:
        rows = [f"{r['case']}：期首資金 {r['params'].opening_cash:,.0f}・最低維持資金 {r['params'].min_cash:,.0f}・総資金枠 "
                f"{'未入力' if r['params'].credit_line is None else format(r['params'].credit_line, ',.0f')}・"
                f"{r['params'].calc_start}〜{r['params'].eval_end}" for r in ok]
        out.append("重ねる案の共通の前提（期首資金・最低維持資金・総資金枠・計算の開始週・評価期間の終わり）が案で違う。"
                   "同じにしてから重ねる：" + " / ".join(rows))
    return out


def _lags_text(p: P.Params) -> str:
    a = [f"回収 {k} {v} 週" for k, v in sorted(p.collect_lag.items())]
    b = [f"支払 {k} {v} 週" for k, v in sorted(p.pay_lag.items())]
    return "、".join(a + b)


UNCONFIRMED = "まだ確認していない値（既定）"
NO_PAYMENT_REASON = "重ねた案に追加費用の支払が無い"


def post_payment_troughs(results: List[dict]) -> dict:
    """販促などの支払の後の谷（直し その 1、F1）：the lowest week-end balance of every computed case from one week common
    to the overlaid cases -- the earliest payment week of an additional cost among them (in the evaluation period).
    A case without an additional cost (the base) gets a value too. No payment in any case: none, with the reason."""
    ok = [r for r in results if r["computed"]]
    weeks = [r["result"]["metrics"]["first_payment_week"] for r in ok if r["result"]["metrics"]["first_payment_week"]]
    if not weeks:
        return {"from_week": "", "reason": NO_PAYMENT_REASON if ok else "", "cases": {}}
    a = min(weeks, key=week_ord)
    return {"from_week": a, "reason": "", "cases": {r["case"]: K.trough_from(r["result"]["weekly"], a) for r in ok}}


def summary_table(results: List[dict]) -> pd.DataFrame:
    """fin_summary.csv: one row per case; the first case is the base (◎)."""
    rows = []
    base = next((r for r in results[:1] if r["computed"]), None)
    pp = post_payment_troughs(results)
    for i, r in enumerate(results):
        row = {"case": r["case"], "name": r["name"], "role": "base" if i == 0 else f"case{i + 1}",
               "computed": bool(r["computed"]), "reasons": " / ".join(r["reasons"])}
        if r["computed"]:
            m = dict(r["result"]["metrics"])
            row.update(m)
            row["lags"] = _lags_text(r["params"])
            row["p0_report"] = r["vc_info"]["p0_report"]
            row["additional_cost_report"] = r["additional_cost_report"]
            row["post_payment_from_week"], row["post_payment_reason"] = pp["from_week"], pp["reason"]
            row["post_payment_trough"], row["post_payment_trough_week"] = pp["cases"].get(r["case"], (None, ""))
            if base is not None:
                bm = base["result"]["metrics"]
                row["delta_delivered_lots"] = m["delivered_lots"] - bm["delivered_lots"]
                row["incremental_profit_scope"] = m["profit"] - bm["profit"]
                row["delta_p0_report"] = row["p0_report"] - base["vc_info"]["p0_report"]
                row["incremental_profit_company"] = row["delta_p0_report"] - (
                    r["additional_cost_report"] - base["additional_cost_report"])
        rows.append(row)
    df = pd.DataFrame(rows)
    for c in SUMMARY_COLS:
        if c not in df:
            df[c] = None
    return df[SUMMARY_COLS]


def scope_table(results: List[dict]) -> pd.DataFrame:
    """fin_scope.csv: what is in and out, the premises with the nature of each value, the opening state, the pending
    items at the end, the notes."""
    rows = []

    def add(case, section, item, n=None, amount=None, value="", nature="", source="", reason=""):
        rows.append({"case": case, "section": section, "item": item, "n": n, "amount": amount, "value": value,
                     "nature": nature, "source": source, "reason": reason})
    for r in results:
        c = r["case"]
        add(c, "範囲", SCOPE_NAME, value=f"販路 {r.get('summary', {}).get('scope', SCOPE_CHANNEL)}・法人 日本本社（円換算）")
        if "params" in r:
            for t in r["params"].table:           # 直し その 1、F2：まだ確認していない値（既定）を先に一覧で
                if t["nature"] == P.DEFAULT_NATURE:
                    add(c, UNCONFIRMED, t["label"], value=t["value"], nature=t["nature"], source=t.get("source", ""),
                        reason="前提が入力されていない。資金の前提で値と性質（観測・推計・仮定）を入れると一覧から消える")
            for t in r["params"].table:
                add(c, "前提", t["label"], value=t["value"], nature=t["nature"], source=t.get("source", ""),
                    reason=t.get("reason", ""))
        if "summary" not in r:
            for x in r["reasons"]:
                add(c, "計算できない理由", x)
            continue
        s = r["summary"]
        for e in s["events"]:
            add(c, "含む行（イベント）", f"{e['kind']}・{e['family']}・{e['scope']}・{e['price_type']}・{e['basis']}",
                e["n"], e["amount"], reason="資金に出す" if e["kind"] != "cogs" else "損益と在庫だけ（資金に出さない）")
        for e in s["not_events"]:
            add(c, "含まない行（同じ範囲）", f"{e['kind']}・{e['scope']}・{e['basis']}・{e['family']}・{e['price_type']}",
                e["n"], e["amount"], reason=_why_not(e))
        oos = pd.DataFrame(s["out_of_scope"])
        if len(oos):
            for ch, g in oos.groupby("channel"):
                add(c, "対象外（範囲外の販路）", ch, int(g.n.sum()), None,
                    reason="lot_id の販路が対象でない。種類ごとの額：" +
                           "、".join(f"{k} {a:,.0f}" for k, a in zip(g.kind, g.amount)))
        for f in s["fixed_cost"]:
            add(c, "案の追加費用", f["name"], f.get("accrual_weeks"), f.get("total"),
                value=f"発生 {f['accrual']}・週額 {f['weekly_amount']} {f['currency']}・支払週 {f['payment_week'] or '未設定'}",
                reason=f["handling"])
        add(c, "仮定", "工場の加工費", reason=ASSUMPTION_CONVERSION)
        for x in r["reasons"]:
            add(c, "計算できない理由", x)
        if r["computed"]:
            o = r["result"]["opening"]
            none = all(abs(o[k]) < 1e-9 for k in ("inventory", "receivable", "payable", "accrued_expense",
                                                   "prepaid_expense")) and o["open_items"] == 0
            if none:
                add(c, "期首状態", f"{r['params'].calc_start} の開始時点", value="無し",
                    reason=f"開始前の取引 {o['events_before_start']} 件。未決済の売掛・買掛・在庫・前払・未払は無い")
            for k, lab in (("inventory", "在庫"), ("receivable", "売掛"), ("payable", "買掛"),
                           ("prepaid_expense", "前払費用"), ("accrued_expense", "未払費用")):
                if not none:
                    add(c, "期首状態", lab, None, o[k])
            if not none:
                add(c, "期首状態", "開始時点の未決済の予定", o["open_items"], o["open_cash"],
                    reason="開始後に決済される（資金に入る）。期間の後に決済されるものは未決済予定にも出る")
            m = r["result"]["metrics"]
            add(c, "期末", "評価期間末の残高", None, m["end_balance"])
            add(c, "期末", "未決済予定 入金", None, m["pending_in"])
            add(c, "期末", "未決済予定 支払", None, m["pending_out"])
            add(c, "期末", "全決済後の残高", None, m["balance_after_all_settled"])
            why = "" if m["credit_line"] is None else (f"総資金枠 {m['credit_line']:,.0f} − 期首資金 {m['opening_cash']:,.0f}")
            add(c, "総資金枠の判定", "追加で使える額", None, m["additional_capacity"], reason=why)
            add(c, "総資金枠の判定", "追加必要資金 F", None, m["required_funding"])
            add(c, "総資金枠の判定", "余裕（追加で使える額 − F。負は不足）", None, m["credit_margin"])
            add(c, "総資金枠の判定", "判定", value=m["credit_judgement"])
            st = r["result"]["settlements"]
            aft = st[st.status == K.ST_AFTER]
            ev = r["events"]
            e_end = week_ord(r["params"].eval_end)
            after_pl = ev[ev.kind.isin(["cogs", "fc_accrual"]).to_numpy() & np.array([week_ord(w) > e_end for w in ev.week], dtype=bool)]
            add(c, "期末", "評価期間の後の取引（評価に含めない）", int(len(aft) + len(after_pl)),
                float(aft.amount_hq.sum() + after_pl.amount_hq.sum()))
        for k, why in NOT_INCLUDED:
            add(c, "含まれない費目", k, reason=why)
        for t in (NOTE_BASIS, NOTE_SCOPE, NOTE_FUND, NOTE_FX):
            add(c, "注意書き", t)
    return pd.DataFrame(rows)


def _why_not(e: dict) -> str:
    if e["kind"] == "observation_sale":
        return "代理店から消費者への販売（観測）。グループの取引でない"
    if e["scope"] == "management":
        return "法人内の管理価格・原価振替（非資金）"
    if e["kind"] == "cogs":
        return "同じ払い出しの別の視点（v1・entity）。group の行だけ数える"
    return "資金・損益のどちらにも数えない"


def checks(results: List[dict], summary: pd.DataFrame) -> dict:
    """fin_checks.json: T10 (a)(b)(c), T11 per case; T12 for the overlay."""
    out = {"cases": {}, "overlay": {}}
    for r in results:
        d = {"computed": r["computed"], "reasons": r["reasons"]}
        if "company_check" in r:
            d["T10a_company_report_P0"] = r["company_check"]
            d["T10a_scope_profit"] = r["scope_profit_check"]
        if r["computed"]:
            d.update(r["result"]["checks"])
        out["cases"][r["case"]] = d
    ok = [r for r in results if r["computed"]]
    t12 = {"same_premises": not overlay_reasons(results),
           "same_weeks": len({tuple(r["result"]["weekly"].week) for r in ok}) <= 1}
    mins = {}
    for r in ok:
        w = r["result"]["weekly"]
        y = _plotted(r)
        i = int(np.argmin(y))
        srow = summary[summary.case == r["case"]].iloc[0]
        key = "cum_cf_min" if r["params"].opening_cash == 0 else "min_balance"
        mins[r["case"]] = {"graph_min": float(y[i]), "graph_week": w.week.iloc[i], "summary_min": float(srow[key]),
                           "summary_week": srow["max_outflow_week" if key == "cum_cf_min" and y[i] < 0
                                                else "min_balance_week"]}
    t12["graph_min_equals_summary"] = all(abs(v["graph_min"] - v["summary_min"]) <= 1e-6 and
                                          (v["graph_week"] == v["summary_week"] or v["graph_min"] >= 0)
                                          for v in mins.values())
    t12["minimum_by_case"] = mins
    # 同一の入力の案の曲線が一致する（同じ Value Chain の出力・追加費用・前提を 2 回並べたとき）
    seen = {}
    same = []
    for r in ok:
        key = _input_key(r)
        if key in seen:
            same.append({"cases": [seen[key]["case"], r["case"]],
                         "curves_equal": bool(np.array_equal(_plotted(seen[key]), _plotted(r)))})
        else:
            seen[key] = r
    t12["duplicated_inputs"] = same
    t12["ok"] = t12["same_premises"] and t12["same_weeks"] and t12["graph_min_equals_summary"] and \
        all(x["curves_equal"] for x in same)
    out["overlay"]["T12"] = t12
    allok = t12["ok"]
    for r in ok:
        c = out["cases"][r["case"]]
        allok = allok and c["T10a_company_report_P0"]["ok"] and c["T10a_scope_profit"]["ok"] and all(
            v["ok"] for k, v in c.items() if k.startswith(("T10b", "T10c", "T11")))
    out["ok"] = bool(allok)
    return out


def _input_key(r: dict) -> str:
    h = hashlib.sha256()
    h.update(pd.util.hash_pandas_object(r["events"].drop(columns=["event_id", "case"]), index=False).values.tobytes())
    h.update(json.dumps([r["params"].common(), sorted(r["params"].collect_lag.items()),
                         sorted(r["params"].pay_lag.items())], default=str).encode())
    return h.hexdigest()


BASES = ("cum_cf", "balance")


def plot_basis(p: P.Params) -> str:
    """What the graph shows: the cumulative cash flow when the opening cash is 0, else the balance (it included)."""
    return "cum_cf" if p.opening_cash == 0 else "balance"


def _plotted(r: dict, basis: Optional[str] = None) -> np.ndarray:
    return r["result"]["weekly"][basis or plot_basis(r["params"])].to_numpy()


def min_cash_level(p: P.Params, basis: str) -> float:
    """最低維持資金 M on the axis: M for the balance, M − B_open for the cumulative cash flow."""
    return p.min_cash - (p.opening_cash if basis == "cum_cf" else 0.0)


def fund_level(p: P.Params, basis: str) -> Optional[float]:
    """総資金枠 T on the axis (直し その 2)：M − T for the cumulative cash flow, M − (T − B_open) for the balance.
    None when T is not entered or is smaller than the opening cash (no judgement, so no line)."""
    cap = P.additional_capacity(p)
    if cap is None or cap < -K.TOL:
        return None
    return p.min_cash - (p.credit_line if basis == "cum_cf" else cap)


def fund_label(p: P.Params, basis: str) -> str:
    """The legend of the line: what it is and its formula (short lines, so that it stays left of the curves)."""
    f = "＝ 最低維持資金 − 総資金枠" if basis == "cum_cf" else "＝ 最低維持資金 −\n（総資金枠 − 期首資金）"
    return f"総資金枠 {p.credit_line / 1e4:,.0f} 万円（期首資金を含む）\nの下限 {fund_level(p, basis) / 1e4:,.0f} 万円\n{f}"


def compare(cases: List[dict], hq_currency: str = "JPY", scope: str = SCOPE_CHANNEL) -> dict:
    """cases: [{"case", "name", "vc_dir", "fixed_cost": [rows], "params": [rows]}], the first is the base."""
    if not cases:
        raise FinanceError("案がありません")
    return assemble([c["result"] if "result" in c else
                     case_result(c["case"], c["vc_dir"], c.get("fixed_cost") or [], c.get("params") or [], hq_currency,
                                 scope, c.get("name", "")) for c in cases])


def not_computed(case: str, name: str, reasons: List[str]) -> dict:
    """The result of a case that cannot be computed before reading its data (e.g. the case is not run)."""
    return {"case": case, "name": name or case, "computed": False, "reasons": list(reasons)}


def assemble(results: List[dict]) -> dict:
    """The comparison of results of case_result (or not_computed), the first is the base."""
    summary = summary_table(results)
    return {"results": results, "summary": summary, "scope": scope_table(results),
            "overlay_reasons": overlay_reasons(results), "checks": checks(results, summary),
            "cases": [r["case"] for r in results]}


# ── 出力 ───────────────────────────────────────────────────────────────
def _round(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    for c in d.columns:
        if d[c].dtype.kind == "f":
            d[c] = d[c].round(6)
    return d


def write_outputs(res: dict, out_dir: str) -> List[str]:
    os.makedirs(out_dir, exist_ok=True)
    ok = [r for r in res["results"] if "events" in r]
    paths = []

    def csv(name, df):
        p = os.path.join(out_dir, name)
        _round(df).to_csv(p, index=False, encoding="utf-8", lineterminator="\n")
        paths.append(p)
    csv("fin_events.csv", pd.concat([r["events"] for r in ok], ignore_index=True) if ok else K.empty_events())
    comp = [r for r in res["results"] if r["computed"]]
    st = pd.concat([r["result"]["settlements"].drop(columns=["event_ord", "settle_ord"]) for r in comp],
                   ignore_index=True) if comp else pd.DataFrame()
    csv("fin_settlements.csv", st)
    csv("fin_balance_weekly.csv", pd.concat([r["result"]["weekly"] for r in comp], ignore_index=True)
        if comp else pd.DataFrame())
    csv("fin_summary.csv", res["summary"])
    csv("fin_scope.csv", res["scope"])
    p = os.path.join(out_dir, "fin_checks.json")
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(dict(res["checks"], overlay_reasons=res["overlay_reasons"]), f, ensure_ascii=False, indent=2,
                  default=_json)
        f.write("\n")
    paths.append(p)
    import matplotlib
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    with matplotlib.rc_context({"font.family": FONT_FAMILY}):       # the same as wom/cockpit/__init__.py
        fig = Figure(figsize=(11, 6.2), dpi=110)
        FigureCanvasAgg(fig)
        draw(fig, res, footer=True)
        p = os.path.join(out_dir, "fin_cash_overlay.png")
        fig.savefig(p, metadata={"Software": None})
    paths.append(p)
    return paths


def _json(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return str(o)


def y_label(basis: str) -> str:
    return "累積 CF（万円）" if basis == "cum_cf" else "手元資金残高（期首資金を含む、万円）"


def case_color(case: str) -> str:
    """The colour of a case (直し その 1、F4)：fixed by the case id, the same in the compare screen, the window of 4 cases
    or more and the tool's PNG, whatever its role or place. Cnn → the n-th colour (C01 the first); another name → a
    colour from a stable hash of the name."""
    import re
    import zlib
    m = re.fullmatch(r"[A-Za-z]*0*(\d+)", str(case))
    i = (int(m.group(1)) - 1) if m and int(m.group(1)) > 0 else zlib.crc32(str(case).encode("utf-8"))
    return COLORS[i % len(COLORS)]


LEGEND_LOCS = ("upper left", "lower right", "lower left", "upper right", "center left", "center right",
               "upper center", "lower center")


def _box_hits(box, segs, hlines, pad=0.01) -> bool:
    """Does an axes-fraction box (x0, y0, x1, y1) touch a polyline (list of (x, y) arrays) or a horizontal line?"""
    x0, y0, x1, y1 = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
    for y in hlines:
        if y0 <= y <= y1:
            return True
    for xs, ys in segs:
        for k in range(len(xs) - 1):
            xa, xb, ya, yb = xs[k], xs[k + 1], ys[k], ys[k + 1]
            for t in np.linspace(0.0, 1.0, 9):
                x, y = xa + (xb - xa) * t, ya + (yb - ya) * t
                if x0 <= x <= x1 and y0 <= y <= y1:
                    return True
    return False


def place_min_notes(fig, az, handles, labels, segs, hlines):
    """The lowest values of the cases as a small table (a legend) in a corner of the zoomed axes that touches no curve,
    no 0 line, no credit line (直し その 1、F5); when every place inside touches something, outside on the right.
    segs: [(x data, y data)], hlines: [y data]. Returns the legend."""
    from matplotlib.backends.backend_agg import RendererAgg
    r = RendererAgg(fig.bbox.width, fig.bbox.height, fig.dpi)
    xl, yl = az.get_xlim(), az.get_ylim()
    fx = lambda v: (np.asarray(v, float) - xl[0]) / (xl[1] - xl[0])
    fy = lambda v: (np.asarray(v, float) - yl[0]) / (yl[1] - yl[0])
    fsegs = [(fx(x), fy(y)) for x, y in segs]
    fh = [float(fy(y)) for y in hlines]
    inv = az.transAxes.inverted()
    for loc in LEGEND_LOCS:
        leg = az.legend(handles, labels, loc=loc, fontsize=7.5, frameon=True, framealpha=1.0, edgecolor="#CCCCCC",
                        title="各案の最低（谷の付近）", title_fontsize=7.5)
        bb = leg.get_window_extent(renderer=r)
        (a0, b0), (a1, b1) = inv.transform([(bb.x0, bb.y0), (bb.x1, bb.y1)])
        if not _box_hits((a0, b0, a1, b1), fsegs, fh):
            leg.wom_loc = loc
            return leg
        leg.remove()
    leg = az.legend(handles, labels, loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=7.5, frameon=True,
                    framealpha=1.0, edgecolor="#CCCCCC", title="各案の最低（谷の付近）", title_fontsize=7.5)
    leg.wom_loc = "outside"
    return leg


def zoom_range(ok: List[dict], margin: int = 6, basis: Optional[str] = None) -> tuple:
    """The weeks around the valley (index range in the weekly table): from a few weeks before the first week below the
    minimum cash (or the lowest week) to a few weeks after the recovery, over every case."""
    lo, hi = None, None
    for r in ok:
        y = _plotted(r, basis)
        below = np.flatnonzero(y < min_cash_level(r["params"], basis or plot_basis(r["params"])) - 1e-6)
        j = int(np.argmin(y))
        a = int(below[0]) if len(below) else j
        b = int(below[-1]) + 1 if len(below) else j
        lo = a if lo is None else min(lo, a)
        hi = b if hi is None else max(hi, b)
    n = len(ok[0]["result"]["weekly"])
    return max(0, lo - margin), min(n - 1, hi + margin)


def draw(fig, res: dict, cases: Optional[List[str]] = None, footer: bool = False, legend_names: Optional[dict] = None,
         basis: Optional[str] = None):
    """The overlaid week-end cash of the computed cases on a matplotlib Figure (no pyplot): left, the whole period;
    right, the weeks around the valley (the same values, zoomed). One line per case, 総資金枠 as a horizontal
    line (fund_level: its place depends on what is drawn), the 0 line. basis: "cum_cf" / "balance"; None = the
    cumulative cash flow when the opening cash is 0, else the balance. Returns {case: (weeks, values)} -- the same values
    as fin_balance_weekly.csv."""
    from matplotlib.ticker import FuncFormatter
    fig.clear()
    rs = [r for r in res["results"] if (cases is None or r["case"] in cases)]
    ok = [r for r in rs if r["computed"]]
    why = res.get("overlay_reasons") or []
    lines = []
    for r in rs:
        if not r["computed"]:
            lines.append(f"{r['case']}：計算しない — " + " / ".join(r["reasons"]))
    if not ok or why:
        ax = fig.add_subplot(111)
        ax.axis("off")
        ax.text(0.01, 0.98, "\n".join(why + lines) or "計算できる案がありません", va="top", ha="left", fontsize=9,
                wrap=True, transform=ax.transAxes)
        return {}
    gs = fig.add_gridspec(1, 2, width_ratios=[1.0, 1.25], wspace=0.18)
    ax, az = fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1])
    p0 = ok[0]["params"]
    weeks = ok[0]["result"]["weekly"].week.tolist()
    basis = basis or plot_basis(p0)
    a, b = zoom_range(ok, basis=basis)
    m_level, t_level = min_cash_level(p0, basis), fund_level(p0, basis)
    plotted = {}
    mins, segs = [], []
    fmt = FuncFormatter(lambda v, _p: f"{v / 1e4:,.0f}")
    for i, r in enumerate(rs):
        if not r["computed"]:
            continue
        w = r["result"]["weekly"]
        y = _plotted(r, basis)
        x = np.arange(len(w))
        c = case_color(r["case"])
        nm = (legend_names or {}).get(r["case"], r["case"] if r["name"] in ("", r["case"]) else f"{r['case']} {r['name']}")
        ax.plot(x, y, lw=1.8, color=c, label=nm)
        az.plot(x[a:b + 1], y[a:b + 1], lw=2, color=c, marker="o", ms=2.5)
        j = int(np.argmin(y))
        ax.plot([j], [y[j]], "o", color=c, ms=4)
        mk, = az.plot([j], [y[j]], "o", color=c, ms=5)
        mins.append((mk, f"{r['case']}：{y[j] / 1e4:,.0f} 万円（{weeks[j]}）"))
        segs.append((x[a:b + 1], y[a:b + 1]))
        plotted[r["case"]] = (list(w.week), y)
    for k, axx in enumerate((ax, az)):
        axx.axhline(0, color="#999999", lw=0.8)
        if p0.min_cash:
            axx.axhline(m_level, color="#999999", lw=0.8, ls=":",
                        label=f"最低維持資金 {p0.min_cash / 1e4:,.0f} 万円" if k == 0 else None)
        if t_level is not None:
            axx.axhline(t_level, color="#B3261E", lw=1.2, ls="--", label=fund_label(p0, basis) if k == 0 else None)
        axx.yaxis.set_major_formatter(fmt)
        axx.grid(axis="y", color="#E5E5E5")
        for sp in ("top", "right"):
            axx.spines[sp].set_visible(False)
    step = max(1, len(weeks) // 10)
    ticks = [k for k in range(len(weeks)) if weeks[k].endswith("W01")] or list(range(0, len(weeks), step))
    ax.set_xticks(ticks, [weeks[k] for k in ticks], fontsize=7.5, rotation=30)
    zs = max(1, (b - a) // 8)
    zt = list(range(a, b + 1, zs))
    az.set_xticks(zt, [weeks[k] for k in zt], fontsize=7.5, rotation=30)
    ax.set_ylabel(y_label(basis))
    ax.set_title(f"全期間（週末、{p0.calc_start}〜{p0.eval_end}）", fontsize=9)
    az.set_title(f"谷の付近（{weeks[a]}〜{weeks[b]}、同じ値を拡大）", fontsize=9)
    ax.legend(frameon=False, fontsize=7.5, loc="upper left")
    fig.suptitle(SCOPE_NAME, fontsize=10)
    if footer:
        txt = [f"{r['case']}：{_lags_text(r['params'])}" for r in ok]
        txt.append(f"期首資金 {p0.opening_cash:,.0f} 円・最低維持資金 {p0.min_cash:,.0f} 円（値の性質は fin_scope.csv）。"
                   + NOTE_BASIS)
        txt.append(NOTE_FUND + ("。総資金枠が期首資金より小さいので、判定せず線も引かない"
                                if p0.credit_line is not None and t_level is None else ""))
        txt.append(NOTE_SCOPE + "。含まれない：" + "・".join(k for k, _w in NOT_INCLUDED))
        txt += lines
        fig.text(0.01, 0.01, "\n".join(txt), fontsize=7, va="bottom", ha="left", wrap=True)
        fig.subplots_adjust(bottom=0.14 + 0.028 * len(txt), top=0.9, left=0.07, right=0.98)
    else:
        fig.subplots_adjust(bottom=0.2, top=0.86, left=0.08, right=0.98)
    hl = [0.0] + ([m_level] if p0.min_cash else []) + ([t_level] if t_level is not None else [])
    leg = place_min_notes(fig, az, [m[0] for m in mins], [m[1] for m in mins], segs, hl)
    if leg.wom_loc == "outside":
        fig.subplots_adjust(right=0.84)
    return plotted
