# -*- coding: utf-8 -*-
"""
財務層 第 2 段 段 1：増産の費用を資金に入れる ── 範囲「案の増分（グループの外部取引）」
（依頼書 `requests/RequestLetter_WOM_FinancialLayer_Stage2_JudgmentTrial_to_CodeKun.md` 段 1、
設計書 `requests/WOM_FinancialLayer_Stage2_and_JudgmentTrial_Design_v0.1.md` §3.1・§5）。

案と基準（増産しない案）のそれぞれで、全販路の外部売上・グループの取得・費用の決済を作り、差を取る。
法人間の取引はグループ内で消えるので入れない（数えて一覧に出す）。第 1 段の範囲（タイ向け）は変えない。

台帳の行の選び方は第 1 段と同じ（events.classify）。範囲だけが違う：販路を限らない。

案の追加費用（inputs/fixed_cost.csv の行）は、費目コードによらず全部を入れる（グループの外部の支払）：
    支払週（payment_week）がある行   第 1 段と同じ形（発生は週ごと、支払は支払週に総額を一度）
    支払週が無い行                   発生した週ごとに、その週 ＋ 支払ラグに払う（増産の確保費の形）。
                                     支払ラグは前提 pay_lag:<費目コード>（例 pay_lag:planned_output_raise）。
                                     未設定なら計算しない（cash.missing_lags が理由を出す。0 を黙って入れない）
    週額が空欄・通貨が報告通貨でない・週が読めない行は、計算しない（理由を返す。無料として消さない）

決済と残高は cash.compute をそのまま使う（同じ規則）。増分は、週ごとの系列の差（案 − 基準）。
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from wom.finance import FinanceError
from wom.finance import cash as K
from wom.finance import commitments as CM
from wom.finance import events as E
from wom.finance import params as P
from wom.finance.weeks import is_week, week_ord, week_range

SCOPE_NAME = "増産による資金の増減（グループの外部取引）"
SCOPE_KEY = "group_external_increment"
NOTE_SCOPE = ("案と基準（増産しない案）の差。全販路の外部売上・グループの取得・費用の決済だけ。法人間の取引はグループ内で消える"
              "ので入れない。各法人の資金、全社の資金不足とは別")
NOTE_BASIS = ("週末残高に基づく、資金調達前の簡易・税引前の試算。固定費・投資は、案の inputs/ の finance_commitments.csv・"
              "finance_investments.csv にある分だけ入る")
SERIES = ["cash_flow", "cum_cf", "profit", "cum_profit", "inventory", "receivable", "payable", "accrued_expense",
          "prepaid_expense", "investment_payment", "depreciation", "fixed_asset"]
TOL = 0.5                                   # yen


# ── 1 つの案：イベント表（全販路） ─────────────────────────────────────────
def group_events(vc: dict, case: str, fc_rows: List[dict], hq_currency: str,
                 commit_rows: Optional[List[dict]] = None) -> Tuple[pd.DataFrame, dict, List[str]]:
    """(events, summary, reasons) of one case in the group scope (every channel). commit_rows: the rows of
    finance_commitments.csv (段 2); the fixed costs among them become expense events. Raises FinanceError for a
    commitment that cannot be read."""
    m = vc["lines"].copy()
    m["channel"] = [E.lot_channel(x) for x in m.lot_id]
    m["ev_kind"] = E.classify(m)
    summ = {"scope": SCOPE_KEY}
    ic = m[m.ev_kind == "intercompany"]
    summ["intercompany_excluded"] = {"n": int(len(ic)), "amount": float(ic.amt_hq.sum())}
    notev = m[m.ev_kind == ""]
    summ["not_events"] = (notev.groupby(["kind", "scope", "basis", "family", "price_type"])
                          .agg(n=("line_id", "size"), amount=("amt_hq", "sum")).reset_index().to_dict("records"))
    e = m[m.ev_kind.isin(["revenue", "acquisition", "expense", "cogs"])]
    ev = pd.DataFrame({"case": case, "week_index": e.week_index.astype(int), "week": e.week, "kind": e.ev_kind,
                       "family": e.family, "amount_hq": e.amt_hq.astype(float), "lot_id": e.lot_id,
                       "line_id": e.line_id.astype(str), "src_id": e.src_id, "source": "vc", "channel": e.channel,
                       "scope": e.scope, "price_type": e.price_type, "basis": e.basis, "cost_item": ""})
    ev = ev.assign(_o=pd.to_numeric(ev.line_id, errors="coerce")).sort_values(["_o", "line_id"]).drop(columns="_o")
    summ["events"] = (ev.groupby(["kind", "family", "scope", "price_type", "basis"])
                      .agg(n=("line_id", "size"), amount=("amount_hq", "sum")).reset_index().to_dict("records"))
    fam = set(ev.family.astype(str))
    e2, listing, reasons = cost_events(fc_rows, case, vc["info"]["horizon"][0], hq_currency, fam)
    # 段 2：費用の約束（P0 に既にある費目 ＝ 台帳の費用の行の費目）
    p0_fam = set(ev.loc[ev.kind == "expense", "family"].astype(str))
    cm = CM.check_commitments(commit_rows or [], fc_rows, hq_currency, p0_fam)
    summ["commitments"] = cm
    e3 = CM.fixed_cost_events(cm, case, vc["info"]["horizon"][0])
    if len(e3) and (set(e3.family) & fam):
        raise FinanceError(f"固定費の費目コード {sorted(set(e3.family) & fam)} が台帳の費目と同じ名前（支払ラグの前提が混ざる）")
    e2 = pd.concat([x for x in (e2, e3) if len(x)], ignore_index=True) if (len(e2) or len(e3)) else e2
    out = pd.concat([ev, e2], ignore_index=True) if len(e2) else ev.reset_index(drop=True)
    out.insert(0, "event_id", [f"{case}:{i + 1:06d}" for i in range(len(out))])
    out = out[K.EVENT_COLS]
    out["week_index"] = out.week_index.astype(int)
    summ["fixed_cost"] = listing
    summ["horizon"] = list(vc["info"]["horizon"])
    return out, summ, reasons


def cost_events(rows: List[dict], case: str, horizon_start: str, hq_currency: str,
                ledger_families=()) -> Tuple[pd.DataFrame, List[dict], List[str]]:
    """(events, listing, reasons) of the case's additional cost rows in the group scope (every row)."""
    s0 = week_ord(horizon_start)
    evs, listing, reasons = [], [], []
    for r in rows or []:
        item = (r.get("cost_item") or "").strip()
        name = (r.get("display_name") or "").strip() or item
        a, b = (r.get("paid_start_week") or "").strip(), (r.get("paid_end_week") or "").strip()
        amt, cur = (r.get("weekly_amount") or "").strip(), (r.get("currency") or "").strip()
        pw = (r.get(E.PAYMENT_WEEK_COL) or "").strip()
        rec = {"cost_item": item, "name": name, "entity": (r.get("entity") or "").strip(), "accrual": f"{a}〜{b}",
               "weekly_amount": amt, "currency": cur, "payment_week": pw,
               "payment": "支払週に総額" if pw else f"発生の週 ＋ 支払ラグ（pay_lag:{item}）"}
        bad = []
        if not item:
            bad.append("費目コードが空")
        if amt == "":
            bad.append("週額が未設定（空欄）")
        if cur != hq_currency:
            bad.append(f"通貨 {cur} が報告通貨 {hq_currency} でない")
        if not (is_week(a) and is_week(b)) or (is_week(a) and is_week(b) and week_ord(b) < week_ord(a)):
            bad.append(f"発生の週 {a}〜{b} が読めない")
        if pw and not is_week(pw):
            bad.append(f"支払週 {pw!r} が週のラベルでない")
        if not pw and item in ledger_families:
            bad.append(f"費目コード {item} が台帳の費目と同じ名前（支払ラグの前提が混ざる）")
        if bad:
            rec["handling"] = "計算しない：" + "・".join(bad)
            reasons.append(f"追加費用 {name}：" + "・".join(bad) + "。その案の資金は計算しない")
            listing.append(rec)
            continue
        weeks = week_range(a, b)
        w = float(amt)
        rec.update(handling="含む", accrual_weeks=len(weeks), total=w * len(weeks))
        listing.append(rec)
        base = {"case": case, "family": item if not pw else E.FC_FAMILY, "lot_id": "", "src_id": "",
                "source": "fixed_cost", "channel": "", "scope": "additional", "price_type": "additional_cost",
                "basis": "", "cost_item": item}
        if pw:                                   # 第 1 段と同じ形
            for wk in weeks:
                evs.append(dict(base, week_index=week_ord(wk) - s0, week=wk, kind="fc_accrual", amount_hq=w,
                                line_id=item))
            evs.append(dict(base, week_index=week_ord(pw) - s0, week=pw, kind="fc_payment", amount_hq=w * len(weeks),
                            line_id=item))
        else:                                    # 週ごとの発生を、支払ラグの後に払う（費用と同じ扱い）
            for wk in weeks:
                evs.append(dict(base, week_index=week_ord(wk) - s0, week=wk, kind="expense", amount_hq=w,
                                line_id=f"{item}:{wk}"))
    ev = pd.DataFrame(evs, columns=[c for c in K.EVENT_COLS if c != "event_id"])
    return ev, listing, reasons


# ── 1 つの案：決済と残高 ────────────────────────────────────────────────
def window_p0(vc: dict, a: str, b: str) -> float:
    """P0 of V3 (profit_r2_hq_wk) summed over the weeks a .. b (the evaluation window, warm-up included)."""
    v3 = vc["v3"]
    o = np.array([week_ord(w) for w in v3.week])
    return float(v3.loc[(o >= week_ord(a)) & (o <= week_ord(b)), "profit_r2_hq_wk"].sum())


def case_result(name: str, vc_dir: str, fc_rows: List[dict], params_rows: List[dict], hq_currency: str = "JPY",
                label: str = "", vc: Optional[dict] = None, commit_rows: Optional[List[dict]] = None,
                invest_rows: Optional[List[dict]] = None, notice_weeks: Optional[int] = None) -> dict:
    """The group-scope events and cash of one case. Never raises for a reason of the data.
    commit_rows / invest_rows: the rows of finance_commitments.csv / finance_investments.csv (段 2, optional);
    notice_weeks: 気づくまでの週数 for the stop cost of the commitments (None = not shown)."""
    out = {"case": name, "name": label or name, "vc_dir": os.path.abspath(vc_dir), "computed": False, "reasons": []}
    try:
        vc = vc or E.read_vc(vc_dir)
        ev, summ, reasons = group_events(vc, name, fc_rows, hq_currency, commit_rows)
        p = P.resolve(params_rows, vc["info"]["horizon"])
        inv = CM.check_investments(invest_rows or [], hq_currency)
    except FinanceError as e:
        out["reasons"] = [str(e)]
        return out
    out.update(events=ev, summary=summ, params=p, vc_info=vc["info"], investments=inv)
    out["commitment_table"] = CM.commitment_table(summ["commitments"], notice_weeks)
    out["p0_window"] = window_p0(vc, p.calc_start, p.eval_end)
    r = K.compute(ev, p, name, reasons + CM.investment_unset(inv))
    out["result"] = r
    out["computed"] = r["computed"]
    out["reasons"] = r["reasons"]
    if not r["computed"]:
        return out
    s, e = week_ord(p.calc_start), week_ord(p.eval_end)
    _add_investments(r, inv, s, e - s + 1)
    eo = np.array([week_ord(w) for w in ev.week])
    inw = ev[(eo >= s) & (eo <= e)]
    vcw = inw[inw.source == "vc"]
    t = lambda k: float(vcw.loc[vcw.kind == k, "amount_hq"].sum())
    out["profit_ledger_window"] = t("revenue") - t("cogs") - t("expense")
    fc = inw[inw.source == "fixed_cost"]
    out["additional_cost_window"] = float(fc.loc[fc.kind.isin(["expense", "fc_accrual"]), "amount_hq"].sum())
    out["fixed_cost_window"] = float(inw.loc[inw.source == "commitment", "amount_hq"].sum())
    out["depreciation_window"] = float(r["weekly"].depreciation.sum())
    out["operating_profit_window"] = (out["p0_window"] - out["additional_cost_window"] - out["fixed_cost_window"]
                                      - out["depreciation_window"])
    out["investment_pending_out"] = float(sum(x["amount_v"] for x in inv if week_ord(x["payment_week"]) > e
                                              and week_ord(x["decide_week"]) <= e))
    out["unrecovered"] = CM.unrecovered(inv, p.eval_end)
    out["p0_matches_ledger"] = abs(out["profit_ledger_window"] - out["p0_window"]) <= TOL
    if not out["p0_matches_ledger"]:
        out["reasons"] = [f"台帳の行（全販路・評価期間）の損益 {out['profit_ledger_window']:,.0f} 円が V3 の P0 "
                          f"{out['p0_window']:,.0f} 円と合わない（行の選び方を確かめる）"]
        out["computed"] = False
    return out


def _add_investments(r: dict, inv: List[dict], lo: int, n: int) -> None:
    """Put the investments into the weekly table of cash.compute: the payment into the cash, the depreciation into the
    profit, the fixed asset into the reconciliation (累積の損益 − 累積の資金 ＝ 運転資金の変化 ＋ 固定資産の変化)."""
    w = r["weekly"]
    iw, asset0 = CM.investment_weekly(inv, lo, n)
    for c in iw.columns:
        w[c] = iw[c].to_numpy()
    w["cash_flow"] = w.cash_flow - w.investment_payment
    w["cum_cf"] = np.cumsum(w.cash_flow.to_numpy())
    w["balance"] = r["metrics"]["opening_cash"] + w.cum_cf
    w["profit"] = w.profit - w.depreciation
    w["cum_profit"] = np.cumsum(w.profit.to_numpy())
    ob = r["opening"]
    wc0 = ob["inventory"] + ob["receivable"] - ob["payable"] + ob["prepaid_expense"] - ob["accrued_expense"]
    wc = (w.inventory + w.receivable - w.payable + w.prepaid_expense - w.accrued_expense).to_numpy()
    w["check_diff"] = (w.cum_profit - w.cum_cf).to_numpy() - (wc - wc0) - (w.fixed_asset.to_numpy() - asset0)
    r["opening"]["fixed_asset"] = asset0


def cost_weekly(r: dict) -> pd.DataFrame:
    """Accrual and payment per week of the case's additional costs (fixed_cost.csv) and fixed costs (commitments)."""
    weeks = r["result"]["weekly"].week.tolist()
    ev = r["events"]
    st = r["result"]["settlements"]
    out = {"week": weeks}
    for src, col in (("fixed_cost", "cost"), ("commitment", "fixed_cost")):
        f = ev[ev.source == src]
        acc = f[f.kind.isin(["expense", "fc_accrual"])].groupby("week").amount_hq.sum()
        pay = st[st.source == src].groupby("settle_week").amount_hq.sum()
        out[f"{col}_accrual"] = [float(acc.get(w, 0.0)) for w in weeks]
        out[f"{col}_payment"] = [float(pay.get(w, 0.0)) for w in weeks]
    return pd.DataFrame(out)


# ── 増分：案 − 基準 ─────────────────────────────────────────────────────
COST_COLS = ["cost_accrual", "cost_payment", "fixed_cost_accrual", "fixed_cost_payment"]


def increment(base: dict, alt: dict) -> dict:
    """The weekly increment (alt − base) of two computed cases with the same premises, its indicators and checks.
    {"computed", "reasons", "weekly", "metrics", "checks"}."""
    out = {"case": alt["case"], "base": base["case"], "name": alt["name"], "computed": False, "reasons": []}
    for r in (base, alt):
        if not r["computed"]:
            out["reasons"] += [f"{r['case']}：" + x for x in r["reasons"]] or [f"{r['case']}：計算できない"]
    if out["reasons"]:
        return out
    pb, pa = base["params"], alt["params"]
    if pb.common() != pa.common():
        out["reasons"].append("基準と案で共通の前提（期首資金・最低維持資金・総資金枠・計算の開始週・評価期間の終わり）が違う")
        return out
    wb, wa = base["result"]["weekly"], alt["result"]["weekly"]
    if wb.week.tolist() != wa.week.tolist():
        out["reasons"].append("基準と案で週がそろわない")
        return out
    w = pd.DataFrame({"case": alt["case"], "base": base["case"], "week": wa.week})
    for c in SERIES:
        w[c] = wa[c].to_numpy(dtype=float) - wb[c].to_numpy(dtype=float)
    cb, ca = cost_weekly(base), cost_weekly(alt)
    for c in COST_COLS:
        w[c] = ca[c].to_numpy() - cb[c].to_numpy()
    w["balance"] = pa.opening_cash + w.cum_cf
    # A4：累積の損益 − 累積の資金 ＝ 在庫 ＋ 売掛 − 買掛 ＋ 前払 − 未払 ＋ 固定資産 の、開始時点からの変化（増分どうし）
    keys = ("inventory", "receivable", "payable", "prepaid_expense", "accrued_expense", "fixed_asset")
    ob = {k: alt["result"]["opening"][k] - base["result"]["opening"][k] for k in keys}
    wc0 = (ob["inventory"] + ob["receivable"] - ob["payable"] + ob["prepaid_expense"] - ob["accrued_expense"]
           + ob["fixed_asset"])
    wc = (w.inventory + w.receivable - w.payable + w.prepaid_expense - w.accrued_expense + w.fixed_asset).to_numpy()
    w["check_diff"] = (w.cum_profit - w.cum_cf).to_numpy() - (wc - wc0)
    m = metrics(w, base, alt, pa)
    out.update(computed=True, weekly=w, metrics=m, checks=checks(w, base, alt, m))
    return out


def metrics(w: pd.DataFrame, base: dict, alt: dict, p: P.Params) -> dict:
    weeks = w.week.tolist()
    cum = w.cum_cf.to_numpy()
    B = w.balance.to_numpy()
    i = int(np.argmin(cum))
    out = {"calc_start": p.calc_start, "eval_end": p.eval_end, "opening_cash": p.opening_cash, "min_cash": p.min_cash,
           "credit_line": p.credit_line}
    out["cum_cf_min"] = float(cum[i])
    out["max_outflow"] = float(max(0.0, -cum[i]))
    out["max_outflow_week"] = weeks[i] if cum[i] < -K.TOL else ""
    j = int(np.argmin(B))
    out["min_balance"], out["min_balance_week"] = float(B[j]), weeks[j]
    F = max(0.0, p.min_cash - min(p.opening_cash, float(B[j])))
    out["required_funding"] = F
    below = B < p.min_cash - K.TOL
    if not below.any():
        out["recovery_week"] = "下回らない"
    else:
        last = int(np.flatnonzero(below)[-1])
        out["recovery_week"] = weeks[last + 1] if last + 1 < len(weeks) else "評価期間内に回復しない"
    out["end_cum_cf"] = float(cum[-1])
    ma, mb = alt["result"]["metrics"], base["result"]["metrics"]
    out["pending_in"] = ma["pending_in"] - mb["pending_in"]
    out["pending_out"] = (ma["pending_out"] + alt["investment_pending_out"]) - (mb["pending_out"]
                                                                                 + base["investment_pending_out"])
    out["cum_cf_after_all_settled"] = out["end_cum_cf"] + out["pending_in"] - out["pending_out"]
    cap = out["additional_capacity"] = P.additional_capacity(p)
    if cap is None:
        out["credit_margin"], out["credit_judgement"] = None, "総資金枠が未入力（不足額だけを示す）"
    elif cap < -K.TOL:
        out["credit_margin"], out["credit_judgement"] = None, "判定しない：総資金枠が期首資金より小さい"
    else:
        out["credit_margin"] = cap - F
        out["credit_judgement"] = "枠内" if F <= cap + K.TOL else "枠を超える"
    out["incremental_profit"] = float(w.profit.sum())
    out["delta_p0_window"] = alt["p0_window"] - base["p0_window"]
    for k in ("additional_cost_window", "fixed_cost_window", "depreciation_window", "operating_profit_window"):
        out[k] = alt[k] - base[k]
    out["delta_delivered_lots"] = ma["delivered_lots"] - mb["delivered_lots"]
    return out


def checks(w: pd.DataFrame, base: dict, alt: dict, m: dict) -> dict:
    out = {}
    d3 = m["incremental_profit"] - (m["delta_p0_window"] - m["additional_cost_window"] - m["fixed_cost_window"]
                                    - m["depreciation_window"])
    out["A3_profit_equals_dP0_minus_cost"] = {
        "ok": abs(d3) <= TOL, "detail": {"incremental_profit": m["incremental_profit"], "delta_p0": m["delta_p0_window"],
                                          "additional_cost": m["additional_cost_window"],
                                          "fixed_cost": m["fixed_cost_window"], "depreciation": m["depreciation_window"],
                                          "diff": d3, "window": [m["calc_start"], m["eval_end"]]}}
    mx = float(np.abs(w.check_diff).max()) if len(w) else 0.0
    out["A4_profit_minus_cash_equals_balances"] = {"ok": mx <= TOL, "detail": {"max_abs_diff": mx, "weeks": int(len(w))}}
    ic = {r["case"]: r["summary"]["intercompany_excluded"] for r in (base, alt)}
    leak = int(sum((r["events"].scope == "intercompany").sum() for r in (base, alt)))
    out["no_intercompany_in_increment"] = {"ok": leak == 0, "detail": {"intercompany_events": leak,
                                                                       "excluded_lines_by_case": ic}}
    for r in (base, alt):
        c = r["result"]["checks"]
        rec = float(np.abs(r["result"]["weekly"].check_diff).max())
        out[f"cash_checks_{r['case']}"] = {"ok": all(v["ok"] for v in c.values()) and rec <= TOL,
                                           "detail": dict({k: v["ok"] for k, v in c.items()},
                                                          reconciliation_with_fixed_asset_max_abs_diff=rec)}
    out["ok"] = all(v["ok"] for v in out.values() if isinstance(v, dict))
    return out


# ── 前提 P09 の行（設計 §5） ─────────────────────────────────────────────
P09 = "P09"
P09_STATES = ("枠内", "枠を超える")


def p09_line(inc: dict) -> Optional[str]:
    """The one line of evidence for P09 (None when there is no judgement)."""
    if not inc.get("computed"):
        return None
    m = inc["metrics"]
    if m["credit_judgement"] not in P09_STATES:
        return None
    return (f"P09 増産の費用と入金のずれは、資金枠に収まるか：{m['credit_judgement']}（{inc['case']} − {inc['base']}、"
            f"追加必要資金 F {m['required_funding']:,.0f} 円、追加で使える額 {m['additional_capacity']:,.0f} 円、"
            f"評価 {m['calc_start']}〜{m['eval_end']}）")
