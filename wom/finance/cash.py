# -*- coding: utf-8 -*-
"""
(2) 決済と残高の計算（設計書 §4.1〜§4.3、§6）。入力はイベント表と前提（params.Params）だけ。

イベントの種類（kind）と、損益・資金への出方：

    revenue       売上（外部）      損益 +。売掛が立ち、週 ＋ 回収ラグ（販路＝channel ごと）に入金
    cogs          売上原価          損益 −。在庫が減る。資金には出さない
    acquisition   取得（仕入・加工・運賃・関税）  在庫が増える。週 ＋ 支払ラグ（family ごと）に支払。その間は買掛
    expense       費用（販売費など） 損益 −。週 ＋ 支払ラグ（family ごと）に支払。その間は未払費用
    fc_accrual    案の追加費用の発生  損益 −（その週の週額）。資金には出さない
    fc_payment    案の追加費用の支払  支払の週に総額（ラグなし：支払の週そのもの）。発生との差は前払費用／未払費用

決済の週がその種類のラグで決まらない（ラグが未設定）なら、計算しないで理由を返す（0 を黙って入れない）。

残高（週末）：在庫 ＝ 取得 − 売上原価、売掛 ＝ 売上 − 入金、買掛 ＝ 取得 − 取得の支払、未払費用 ＝ 費用 − 費用の支払
（＋ 追加費用の発生 − 支払 のうち正の分）、前払費用 ＝ 追加費用の支払 − 発生 のうち正の分（費目ごと）。
照合：各週で 累積の損益 − 累積の資金 ＝ （在庫 ＋ 売掛 − 買掛 ＋ 前払費用 − 未払費用）の開始時点からの変化。
"""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from wom.finance.params import Params, additional_capacity
from wom.finance.weeks import week_label, week_ord

EVENT_COLS = ["event_id", "case", "week_index", "week", "kind", "family", "amount_hq", "lot_id", "line_id", "src_id",
              "source", "channel", "scope", "price_type", "basis", "cost_item"]
KINDS = ("revenue", "cogs", "acquisition", "expense", "fc_accrual", "fc_payment")
CASH_KINDS = ("revenue", "acquisition", "expense", "fc_payment")
PL_KINDS = ("revenue", "cogs", "expense", "fc_accrual")
KIND_LABEL = {"revenue": "売上（入金）", "cogs": "売上原価", "acquisition": "取得（支払）", "expense": "費用（支払）",
              "fc_accrual": "追加費用の発生", "fc_payment": "追加費用の支払"}
TOL = 1e-6
ST_BEFORE = "開始前に決済済み"
ST_OPEN_IN = "期首の未決済（期間内に決済）"
ST_OPEN_AFTER = "期首の未決済（期間の後に決済）"
ST_IN = "期間内に決済"
ST_PENDING = "未決済予定（期間の後）"
ST_AFTER = "評価期間の後の取引"


def empty_events() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="float64" if c == "amount_hq" else ("int64" if c == "week_index"
                                                                                  else "object")) for c in EVENT_COLS})


def missing_lags(ev: pd.DataFrame, p: Params) -> List[str]:
    """The reasons why the cash cannot be computed for want of a lag (one line each)."""
    out = []
    for ch in sorted(set(ev.loc[ev.kind == "revenue", "channel"])):
        if ch not in p.collect_lag:
            out.append(f"回収ラグが未設定：販路 {ch}（前提 collect_lag:{ch}。0 週も仮定として書く）")
    for fam in sorted(set(ev.loc[ev.kind.isin(["acquisition", "expense"]), "family"])):
        if fam not in p.pay_lag:
            out.append(f"支払ラグが未設定：費目 {fam}（前提 pay_lag:{fam}。0 週も仮定として書く）")
    return out


def settle_rows(ev: pd.DataFrame, p: Params) -> pd.DataFrame:
    """One settlement row per cash event (revenue, acquisition, expense, fc_payment): the cash amount (+ in, − out)
    and the week it moves. Requires every lag (missing_lags empty)."""
    c = ev[ev.kind.isin(CASH_KINDS)].copy()
    lag = np.zeros(len(c), dtype=int)
    k = c.kind.to_numpy()
    rv = k == "revenue"
    lag[rv] = [p.collect_lag[x] for x in c.channel.to_numpy()[rv]]
    ae = np.isin(k, ["acquisition", "expense"])
    lag[ae] = [p.pay_lag[x] for x in c.family.to_numpy()[ae]]
    c["lag"] = lag
    c["event_ord"] = [week_ord(w) for w in c.week]
    c["settle_ord"] = c.event_ord + c.lag
    c["settle_week"] = [week_label(o) for o in c.settle_ord]
    # 追加費用の支払：義務が生じるのは最初の発生の週か支払の週の早い方（支払が評価期間の後でも、期間内に発生した
    # 費用なら「未決済予定」。開始前に払った前払なら「開始前に決済済み」）
    pay = k == "fc_payment"
    if pay.any():
        acc = ev[ev.kind == "fc_accrual"]
        first = {i: min(week_ord(w) for w in g.week) for i, g in acc.groupby("cost_item")}
        c.loc[pay, "event_ord"] = [min(o, first.get(i, o)) for o, i in zip(c.event_ord[pay], c.cost_item[pay])]
    c["cash"] = np.where(rv, c.amount_hq, -c.amount_hq)
    s, e = week_ord(p.calc_start), week_ord(p.eval_end)
    st = np.where(c.event_ord > e, ST_AFTER,
         np.where(c.event_ord < s, np.where(c.settle_ord < s, ST_BEFORE, np.where(c.settle_ord <= e, ST_OPEN_IN,
                                                                                    ST_OPEN_AFTER)),
                  np.where(c.settle_ord <= e, ST_IN, ST_PENDING)))
    c["status"] = st
    cols = ["case", "event_id", "kind", "family", "week", "settle_week", "lag", "amount_hq", "cash", "status",
            "lot_id", "line_id", "src_id", "cost_item", "source", "channel", "event_ord", "settle_ord"]
    return c[cols].reset_index(drop=True)


def _by_week(ords: np.ndarray, vals: np.ndarray, lo: int, n: int) -> np.ndarray:
    """Weekly sums over weeks lo .. lo+n-1; values before lo go to index 0 (they are cumulated from the start)."""
    out = np.zeros(n)
    if len(ords):
        idx = np.clip(ords - lo, 0, None)
        keep = idx < n
        np.add.at(out, idx[keep], vals[keep])
    return out


def balances(ev: pd.DataFrame, st: pd.DataFrame, lo: int, n: int) -> pd.DataFrame:
    """Week-end balances for weeks lo .. lo+n-1, cumulated over every event (also those before lo)."""
    eo = np.array([week_ord(w) for w in ev.week], dtype=int) if len(ev) else np.zeros(0, dtype=int)
    amt = ev.amount_hq.to_numpy(dtype=float)
    k = ev.kind.to_numpy()

    def flow(mask):
        return np.cumsum(_by_week(eo[mask], amt[mask], lo, n))

    def paid(kind):
        m = (st.kind == kind).to_numpy()
        return np.cumsum(_by_week(st.settle_ord.to_numpy()[m], st.amount_hq.to_numpy()[m], lo, n))

    inv = flow(k == "acquisition") - flow(k == "cogs")
    ar = flow(k == "revenue") - paid("revenue")
    ap = flow(k == "acquisition") - paid("acquisition")
    acc = flow(k == "expense") - paid("expense")
    # 追加費用：費目ごとに、支払の累計 − 発生の累計。正なら前払費用、負なら未払費用
    pre = np.zeros(n)
    accfc = np.zeros(n)
    fc = ev[ev.kind.isin(["fc_accrual", "fc_payment"])]
    for item, g in fc.groupby("cost_item"):
        go = np.array([week_ord(w) for w in g.week], dtype=int)
        ga = g.amount_hq.to_numpy(dtype=float)
        gk = g.kind.to_numpy()
        net = (np.cumsum(_by_week(go[gk == "fc_payment"], ga[gk == "fc_payment"], lo, n))
               - np.cumsum(_by_week(go[gk == "fc_accrual"], ga[gk == "fc_accrual"], lo, n)))
        pre += np.clip(net, 0, None)
        accfc += np.clip(-net, 0, None)
    return pd.DataFrame({"inventory": inv, "receivable": ar, "payable": ap, "accrued_expense": acc + accfc,
                         "prepaid_expense": pre})


def _first(mask: np.ndarray) -> Optional[int]:
    w = np.flatnonzero(mask)
    return int(w[0]) if len(w) else None


def compute(ev: pd.DataFrame, p: Params, case: str = "", fixed_reasons: Optional[List[str]] = None) -> dict:
    """The settlements, the weekly balances and the indicators of one case.
    Returns {"computed": bool, "reasons": [...], "settlements", "weekly", "metrics", "checks", "opening", "pending"}.
    With a reason (a missing lag, or fixed_reasons from the event table) nothing is computed."""
    reasons = list(fixed_reasons or []) + missing_lags(ev, p)
    if reasons:
        return {"computed": False, "reasons": reasons, "case": case}
    st = settle_rows(ev, p)
    s, e = week_ord(p.calc_start), week_ord(p.eval_end)
    n = e - s + 1
    weeks = [week_label(o) for o in range(s, e + 1)]
    # 開始時点の状態（開始週の前の週の週末）
    ob = balances(ev, st, s - 1, 1).iloc[0]
    bal = balances(ev, st, s, n)
    # 資金：期間内に決済された行（期首の未決済の決済を含む）
    inw = st[(st.settle_ord >= s) & (st.settle_ord <= e)]
    cf = _by_week(inw.settle_ord.to_numpy(), inw.cash.to_numpy(dtype=float), s, n)
    cum_cf = np.cumsum(cf)
    B = p.opening_cash + cum_cf
    # 損益：期間内の週の損益のイベント
    pl_ev = ev[ev.kind.isin(PL_KINDS)]
    po = np.array([week_ord(w) for w in pl_ev.week], dtype=int)
    sign = np.where(pl_ev.kind == "revenue", 1.0, -1.0)
    m = (po >= s) & (po <= e)
    pl = _by_week(po[m], (pl_ev.amount_hq.to_numpy(dtype=float) * sign)[m], s, n)
    cum_pl = np.cumsum(pl)
    wc = (bal.inventory + bal.receivable - bal.payable + bal.prepaid_expense - bal.accrued_expense).to_numpy()
    wc0 = float(ob.inventory + ob.receivable - ob.payable + ob.prepaid_expense - ob.accrued_expense)
    diff = (cum_pl - cum_cf) - (wc - wc0)
    weekly = pd.DataFrame({"case": case, "week": weeks, "cash_flow": cf, "cum_cf": cum_cf, "balance": B,
                           "profit": pl, "cum_profit": cum_pl})
    weekly = pd.concat([weekly, bal], axis=1)
    weekly["check_diff"] = diff
    metrics = indicators(weekly, ev, st, p)
    checks = run_checks(ev, st, weekly, p, ob, diff)
    opening = {k: float(ob[k]) for k in ob.index}
    opening["open_items"] = int(st.status.isin([ST_OPEN_IN, ST_OPEN_AFTER]).sum())
    opening["open_cash"] = float(st.loc[st.status.isin([ST_OPEN_IN, ST_OPEN_AFTER]), "cash"].sum())
    opening["events_before_start"] = int((np.array([week_ord(w) for w in ev.week]) < s).sum()) if len(ev) else 0
    return {"computed": True, "reasons": [], "case": case, "settlements": st, "weekly": weekly, "metrics": metrics,
            "checks": checks, "opening": opening}


def trough_from(weekly: pd.DataFrame, week: str) -> tuple:
    """The lowest week-end balance from `week` (inclusive) to the end, and its week."""
    w = weekly.week.tolist()
    B = weekly.balance.to_numpy()
    a = w.index(week)
    q = a + int(np.argmin(B[a:]))
    return float(B[q]), w[q]


def indicators(weekly: pd.DataFrame, ev: pd.DataFrame, st: pd.DataFrame, p: Params) -> dict:
    """The indicators of the design §4.1 (one case)."""
    w = weekly.week.tolist()
    B = weekly.balance.to_numpy()
    cum = weekly.cum_cf.to_numpy()
    out = {"calc_start": p.calc_start, "eval_end": p.eval_end, "opening_cash": p.opening_cash, "min_cash": p.min_cash,
           "credit_line": p.credit_line}
    i = int(np.argmin(cum))
    out["cum_cf_min"] = float(cum[i])
    out["max_outflow"] = float(max(0.0, -cum[i]))
    out["max_outflow_week"] = w[i] if cum[i] < -TOL else ""
    j = int(np.argmin(B))
    bmin = float(B[j])
    out["min_balance"], out["min_balance_week"] = bmin, w[j]
    # 最低残高が続く期間（谷の底）：最低値に初めて達した週から、続けて最低値にいる週まで
    k = j
    while k + 1 < len(B) and abs(B[k + 1] - bmin) <= TOL * max(1.0, abs(bmin)):
        k += 1
    out["trough_first_week"], out["trough_last_week"], out["trough_weeks"] = w[j], w[k], k - j + 1
    F = max(0.0, p.min_cash - min(p.opening_cash, bmin))
    out["required_funding"] = F
    below = B < p.min_cash - TOL
    out["below_weeks"] = int(below.sum())
    out["below_first_week"] = w[_first(below)] if below.any() else ""
    out["below_last_week"] = w[int(np.flatnonzero(below)[-1])] if below.any() else ""
    if not below.any():
        out["recovery_week"] = "下回らない"
    else:
        last = int(np.flatnonzero(below)[-1])
        out["recovery_week"] = w[last + 1] if last + 1 < len(w) else "評価期間内に回復しない"
    # この案の期間内の最初の追加費用の支払の週。販促などの支払の後の谷は、重ねた案に共通の週から測る
    # （直し その 1、F1。overlay.post_payment_troughs）
    pay = st[(st.kind == "fc_payment") & st.status.isin([ST_IN])]
    out["first_payment_week"] = w[w.index(min(pay.settle_week, key=week_ord))] if len(pay) else ""
    out["end_balance"] = float(B[-1])
    pend = st[st.status.isin([ST_PENDING, ST_OPEN_AFTER])]
    out["pending_in"] = 0.0 + float(pend.loc[pend.cash > 0, "cash"].sum())
    out["pending_out"] = 0.0 + abs(float(pend.loc[pend.cash < 0, "cash"].sum()))
    out["balance_after_all_settled"] = out["end_balance"] + out["pending_in"] - out["pending_out"]
    # 総資金枠 T は期首資金 B_open を含む（直し その 2）：追加で使える額 T − B_open を F と比べる。T と F を直接比べない
    cap = out["additional_capacity"] = additional_capacity(p)
    if cap is None:
        out["credit_margin"], out["credit_judgement"] = None, "総資金枠が未入力（不足額だけを示す）"
    elif cap < -TOL:
        out["credit_margin"], out["credit_judgement"] = None, "判定しない：総資金枠が期首資金より小さい"
    else:
        out["credit_margin"] = cap - F
        out["credit_judgement"] = "枠の内" if F <= cap + TOL else "枠を超える"
    # 損益（範囲内・評価期間）
    s, e = week_ord(p.calc_start), week_ord(p.eval_end)
    eo = np.array([week_ord(x) for x in ev.week], dtype=int) if len(ev) else np.zeros(0, dtype=int)
    inw = ev[(eo >= s) & (eo <= e)]

    def tot(kind):
        return float(inw.loc[inw.kind == kind, "amount_hq"].sum())
    rev, cogs = tot("revenue"), tot("cogs")
    out["revenue"], out["cogs"], out["expense"], out["additional_cost"] = rev, cogs, tot("expense"), tot("fc_accrual")
    out["gross_profit"] = rev - cogs
    out["gross_margin_pct"] = (rev - cogs) / rev * 100.0 if rev else None
    out["profit"] = rev - cogs - out["expense"] - out["additional_cost"]
    out["delivered_lots"] = int(inw.loc[inw.kind == "revenue", "lot_id"].nunique())
    return out


def run_checks(ev: pd.DataFrame, st: pd.DataFrame, weekly: pd.DataFrame, p: Params, ob, diff: np.ndarray) -> dict:
    """T10 (b)(c) and T11, separately. Each: {"ok": bool, "detail": ...}."""
    out = {}
    # T11 損益内の重複：同じ line_id（台帳の行）・同じ追加費用の発生週が二度ない
    vc = ev[ev.source == "vc"]
    dup_line = int(vc.line_id.duplicated().sum())
    fa = ev[ev.kind == "fc_accrual"]
    dup_acc = int(fa.duplicated(["cost_item", "week"]).sum())
    out["T11_profit_duplicates"] = {"ok": dup_line == 0 and dup_acc == 0,
                                    "detail": {"duplicate_line_id": dup_line, "duplicate_fc_accrual_week": dup_acc}}
    # T11 入出金内の重複：決済の行は現金のイベント 1 つに 1 行、追加費用の支払は費目ごとに 1 回
    dup_ev = int(st.event_id.duplicated().sum())
    dup_pay = int(st[st.kind == "fc_payment"].cost_item.duplicated().sum())
    dup_cash_line = int(st[st.source == "vc"].line_id.duplicated().sum())
    out["T11_cash_duplicates"] = {"ok": dup_ev == 0 and dup_pay == 0 and dup_cash_line == 0,
                                  "detail": {"duplicate_event": dup_ev, "duplicate_fc_payment": dup_pay,
                                             "duplicate_line_id": dup_cash_line}}
    # T10 (b) 対象取引の金額が、決済済みと未決済予定に漏れなく対応する（ラグで額が増減しない。cogs を資金に入れない）
    cash_ev = ev[ev.kind.isin(CASH_KINDS)]
    joined = cash_ev[["event_id", "amount_hq"]].merge(st[["event_id", "amount_hq"]], on="event_id", how="outer",
                                                      suffixes=("_ev", "_st"), indicator=True)
    by_status = st.groupby("status").amount_hq.sum().to_dict()
    non_cash_in_st = int(st.kind.isin(["cogs", "fc_accrual"]).sum())
    out["T10b_settlement_coverage"] = {
        "ok": bool((joined._merge == "both").all() and np.allclose(joined.amount_hq_ev, joined.amount_hq_st, atol=TOL)
                   and non_cash_in_st == 0
                   and abs(cash_ev.amount_hq.sum() - sum(by_status.values())) <= TOL * max(1, abs(cash_ev.amount_hq.sum()))),
        "detail": {"cash_events": int(len(cash_ev)), "settlement_rows": int(len(st)),
                   "unmatched": int((joined._merge != "both").sum()), "non_cash_rows_in_settlements": non_cash_in_st,
                   "amount_by_status": {k: float(v) for k, v in sorted(by_status.items())},
                   "cash_event_total": float(cash_ev.amount_hq.sum())}}
    # T10 (c) 各週：累積の損益 − 累積の資金 ＝ 運転資金の残高の変化（差 0）
    mx = float(np.max(np.abs(diff))) if len(diff) else 0.0
    out["T10c_profit_minus_cash_equals_balances"] = {"ok": mx <= 1e-4 * max(1.0, float(np.abs(weekly.cum_profit).max())),
                                                     "detail": {"max_abs_diff": mx, "weeks": int(len(diff))}}
    # T10 (c) の別計算：決済の行から直接数えた売掛・買掛・未払費用、lot の状態から数えた在庫が、流れの累計と一致する
    s = week_ord(p.calc_start)
    wk = np.array([week_ord(x) for x in weekly.week])
    ind = {"receivable": np.zeros(len(wk)), "payable": np.zeros(len(wk)), "accrued_vc": np.zeros(len(wk))}
    for name, kinds in (("receivable", ["revenue"]), ("payable", ["acquisition"]), ("accrued_vc", ["expense"])):
        g = st[st.kind.isin(kinds)]
        eo, so, a = g.event_ord.to_numpy(), g.settle_ord.to_numpy(), g.amount_hq.to_numpy(dtype=float)
        for i, t in enumerate(wk):
            ind[name][i] = a[(eo <= t) & (so > t)].sum()
    inv_ind, lot_note = _inventory_by_lot(ev, wk)
    fa_pay = ev[ev.kind.isin(["fc_accrual", "fc_payment"])]
    acc_fc = weekly.accrued_expense.to_numpy() - ind["accrued_vc"]
    ok_fc = bool((acc_fc >= -1e-4).all()) or len(fa_pay) == 0
    tolb = 1e-4 * max(1.0, float(np.abs(weekly[["receivable", "payable", "inventory"]].to_numpy()).max()))
    dif = {"receivable": float(np.abs(ind["receivable"] - weekly.receivable).max()),
           "payable": float(np.abs(ind["payable"] - weekly.payable).max())}
    if inv_ind is not None:
        dif["inventory"] = float(np.abs(inv_ind - weekly.inventory.to_numpy()).max())
    out["T10c_balances_recounted"] = {"ok": all(v <= tolb for v in dif.values()) and ok_fc
                                      and bool((weekly.inventory >= -tolb).all()),
                                      "detail": {"max_abs_diff": dif, "inventory_by_lot": lot_note,
                                                 "min_inventory": float(weekly.inventory.min())}}
    _ = (s, ob)
    return out


def _inventory_by_lot(ev: pd.DataFrame, wk: np.ndarray):
    """Inventory counted from the state of each lot: a lot is in inventory from its acquisitions until the week of
    its cost of sales, which must relieve exactly what was acquired. (None, reason) when the table is not by lot."""
    a = ev[ev.kind == "acquisition"]
    c = ev[ev.kind == "cogs"]
    if len(a) == 0 or (a.lot_id.fillna("") == "").any() or (c.lot_id.fillna("") == "").any():
        return None, "lot 単位でない（数えない）"
    ca = c.groupby("lot_id").amount_hq.sum()
    aa = a.groupby("lot_id").amount_hq.sum()
    cw = c.groupby("lot_id").week.agg(lambda x: sorted(set(x)))
    multi = int((cw.map(len) > 1).sum())
    part = ca.index[(ca - aa.reindex(ca.index).fillna(0)).abs() > TOL]
    if multi or len(part):
        return None, f"lot の払い出しが取得と一致しない（複数週 {multi} lot、額の不一致 {len(part)} lot）"
    sale = {k: week_ord(v[0]) for k, v in cw.items()}
    ao = np.array([week_ord(w) for w in a.week], dtype=int)
    so = np.array([sale.get(l, 10 ** 9) for l in a.lot_id], dtype=int)
    am = a.amount_hq.to_numpy(dtype=float)
    out = np.array([am[(ao <= t) & (so > t)].sum() for t in wk])
    unsold = int(len(set(aa.index) - set(ca.index)))
    return out, f"lot の状態から数えた（売れ残り {unsold} lot）"
