# -*- coding: utf-8 -*-
"""
(1) イベント表の作成（設計書 §4.2・§4.6、現状調査 §8.4・§8.6、依頼書 §2.1 (1)）。

入力：1 つの案の Value Chain の出力フォルダ（vc_money_lines.csv.gz・vc_v3_weekly.csv）と、案の追加費用の行
（inputs/fixed_cost.csv の行の dict。cockpit の cases.read_fixed_cost の形）。

台帳の行の選び方（group の視点で 1 回だけ数える。現状調査 §8.4、K1）：
    revenue       kind=revenue・scope=external（basis=all）
    acquisition   kind=acquisition・basis に group・scope が management でない
    expense       kind=expense・basis に group
    cogs          kind=cogs・basis に group・scope が management でない（損益と在庫だけ。資金に入れない）
入れない行：cogs の v1・entity の行（同じ払い出しの別の視点）、management の行、observation_sale（グループの取引でない）。
法人間（intercompany）の行が範囲にあれば、決済の条件が無いので計算しない（理由を返す）。
額 0 の行は残す（F15）。範囲外（lot_id の販路が対象でない）の行は数えて要約に出す。

案の追加費用（依頼書 §2.1 (1)）：
    販促の費目コード（promo_add:<sku>:<region>:<start_week>）で region が対象の販路の行だけを取る。
    region が対象でない販促の行は「対象外」として一覧に出す。販促の形でない費目コードの行は、範囲を決められないので
    計算しない（理由を返す。無料として消さない）。
    発生（損益）：paid_start_week〜paid_end_week の各週に weekly_amount。支払（資金）：payment_week に総額を一度。
    payment_week が空・週額が未設定（空欄）・通貨が報告通貨でない行があれば、計算しない（理由を返す）。
"""
from __future__ import annotations

import json
import os
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from wom.finance import FinanceError, SCOPE_CHANNEL
from wom.finance.cash import EVENT_COLS
from wom.finance.weeks import is_week, week_label, week_ord, week_range

PAYMENT_WEEK_COL = "payment_week"
PROMO_PREFIX = "promo_add"            # wom.cockpit.cases.PROMO_COST_PREFIX（同じ形。cockpit を import しない）
FC_FAMILY = "additional_cost"
TOL = 0.5                             # yen (the reconciliation with V3, as tool 2)


def has_basis(basis, b: str) -> bool:
    s = str(basis)
    return s == "all" or b in s.split(",")


def lot_channel(lot_id: str) -> str:
    """The region (channel) of a lot_id {sku}:{region}:{week}:{seq} -- the same split as
    wom.model.lot_generator.LotIDGenerator.parse (not imported: this package does not import the engine)."""
    prefix, _seq = str(lot_id).rsplit(":", 1)
    sku_region, _week = prefix.rsplit(":", 1)
    return sku_region.split(":", 1)[1]


def parse_promo_item(item: str) -> Optional[tuple]:
    """(sku, region, start_week) of a promo cost code, else None (the rule of wom.cockpit.cases.parse_promo_cost_item)."""
    p = str(item or "").strip().split(":")
    if len(p) == 4 and p[0] == PROMO_PREFIX and all(p[1:]) and is_week(p[3]):
        return p[1], p[2], p[3]
    return None


# ── Value Chain ─────────────────────────────────────────────────────────
def read_vc(vc_dir: str) -> dict:
    need = ["vc_money_lines.csv.gz", "vc_v3_weekly.csv"]
    miss = [f for f in need if not os.path.exists(os.path.join(vc_dir, f))]
    if miss:
        raise FinanceError(f"{vc_dir}：Value Chain の出力 {miss} がありません（案を実行してから）")
    m = pd.read_csv(os.path.join(vc_dir, "vc_money_lines.csv.gz"), low_memory=False)
    v3 = pd.read_csv(os.path.join(vc_dir, "vc_v3_weekly.csv"))
    weeks = v3[["week_index", "week"]].drop_duplicates().sort_values("week_index")
    info = {"vc_dir": os.path.abspath(vc_dir), "horizon": (weeks.week.iloc[0], weeks.week.iloc[-1]),
            "horizon_start_index": int(weeks.week_index.iloc[0])}
    rp = v3[v3.in_report.astype(bool)] if "in_report" in v3 else v3
    info["report_start"] = rp.week.min()
    info["p0_report"] = float(rp.profit_r2_hq_wk.sum())
    ri = os.path.join(vc_dir, "vc_run_info.json")
    info["run_info"] = json.load(open(ri, encoding="utf-8")) if os.path.exists(ri) else {}
    return {"lines": m, "v3": v3, "info": info}


def classify(m: pd.DataFrame) -> pd.Series:
    """The event kind of each ledger line ('' = not an event: another view of the same amount, or not a transaction
    of the group)."""
    grp = m.basis.map(lambda b: has_basis(b, "group"))
    k = pd.Series("", index=m.index, dtype=object)
    k[(m.kind == "revenue") & (m.scope == "external")] = "revenue"
    k[(m.kind == "acquisition") & grp & (m.scope != "management")] = "acquisition"
    k[(m.kind == "expense") & grp] = "expense"
    k[(m.kind == "cogs") & grp & (m.scope != "management")] = "cogs"
    k[m.scope == "intercompany"] = "intercompany"
    return k


def company_report_check(vc: dict) -> dict:
    """T10 (a) for the whole company and the report period: the selection rule gives P0 of V3 (631,119,240 yen for the
    cosmetics case) -- the rule takes the profit side out correctly (not a proof of the cash weeks)."""
    m, info = vc["lines"], vc["info"]
    k = classify(m)
    rep = m.week >= info["report_start"]
    sel = lambda kind: float(m.loc[(k == kind) & rep, "amt_hq"].sum())
    p0 = sel("revenue") - sel("cogs") - sel("expense")
    return {"ok": abs(p0 - info["p0_report"]) <= TOL, "p0_from_lines": p0, "p0_v3": info["p0_report"],
            "revenue": sel("revenue"), "cogs_group": sel("cogs"), "expense": sel("expense"),
            "report_start": info["report_start"]}


def vc_events(vc: dict, case: str, scope: str = SCOPE_CHANNEL) -> Tuple[pd.DataFrame, dict, List[str]]:
    """(events, summary, reasons) of the ledger lines of one case within the scope channel."""
    m = vc["lines"].copy()
    m["channel"] = [lot_channel(x) for x in m.lot_id]
    m["ev_kind"] = classify(m)
    ins = m.channel == scope
    summ = {"scope": scope}
    out = m[~ins]
    summ["out_of_scope"] = (out.groupby(["channel", "kind"]).agg(n=("line_id", "size"), amount=("amt_hq", "sum"))
                            .reset_index().to_dict("records"))
    x = m[ins]
    notev = x[x.ev_kind == ""]
    summ["not_events"] = (notev.groupby(["kind", "scope", "basis", "family", "price_type"])
                          .agg(n=("line_id", "size"), amount=("amt_hq", "sum")).reset_index().to_dict("records"))
    reasons = []
    ic = x[x.ev_kind == "intercompany"]
    if len(ic):
        reasons.append(f"範囲（{scope}）に法人間の行が {len(ic)} 行あります（{ic.amt_hq.sum():,.0f} 円）。決済の条件が"
                       "データに無いので計算しない（設計書 K1）")
    e = x[x.ev_kind.isin(["revenue", "acquisition", "expense", "cogs"])]
    ev = pd.DataFrame({"case": case, "week_index": e.week_index.astype(int), "week": e.week, "kind": e.ev_kind,
                       "family": e.family, "amount_hq": e.amt_hq.astype(float), "lot_id": e.lot_id,
                       "line_id": e.line_id.astype(str), "src_id": e.src_id, "source": "vc", "channel": e.channel,
                       "scope": e.scope, "price_type": e.price_type, "basis": e.basis, "cost_item": ""})
    summ["events"] = (ev.groupby(["kind", "family", "scope", "price_type", "basis"])
                      .agg(n=("line_id", "size"), amount=("amount_hq", "sum")).reset_index().to_dict("records"))
    summ["zero_amount_lines"] = int((ev.amount_hq == 0).sum())
    return ev, summ, reasons


# ── 案の追加費用 ──────────────────────────────────────────────────────────
def fixed_cost_events(rows: List[dict], case: str, horizon_start: str, hq_currency: str,
                      scope: str = SCOPE_CHANNEL) -> Tuple[pd.DataFrame, List[dict], List[str]]:
    """(events, listing, reasons) of the case's additional cost rows. listing: one entry per row with its handling."""
    s0 = week_ord(horizon_start)
    evs, listing, reasons = [], [], []
    for r in rows or []:
        item = (r.get("cost_item") or "").strip()
        name = (r.get("display_name") or "").strip() or item
        a, b = (r.get("paid_start_week") or "").strip(), (r.get("paid_end_week") or "").strip()
        amt, cur = (r.get("weekly_amount") or "").strip(), (r.get("currency") or "").strip()
        pw = (r.get(PAYMENT_WEEK_COL) or "").strip()
        rec = {"cost_item": item, "name": name, "entity": (r.get("entity") or "").strip(), "accrual": f"{a}〜{b}",
               "weekly_amount": amt, "currency": cur, "payment_week": pw}
        pr = parse_promo_item(item)
        if pr is None:
            rec["handling"] = "範囲を決められない"
            reasons.append(f"追加費用 {name}：販促の費目コード（{PROMO_PREFIX}:製品:販路:開始週）でないので、対象の範囲（{scope}）"
                           "に属するかを決められない。計算しない（無料として消さない）")
            listing.append(rec)
            continue
        if pr[1] != scope:
            rec["handling"] = f"対象外（販路 {pr[1]}）"
            listing.append(rec)
            continue
        bad = []
        if amt == "":
            bad.append("週額が未設定（空欄）")
        if cur != hq_currency:
            bad.append(f"通貨 {cur} が報告通貨 {hq_currency} でない")
        if not (is_week(a) and is_week(b)) or (is_week(a) and is_week(b) and week_ord(b) < week_ord(a)):
            bad.append(f"発生の週 {a}〜{b} が読めない")
        if pw == "":
            bad.append("支払週（payment_week）が未設定")
        elif not is_week(pw):
            bad.append(f"支払週 {pw!r} が週のラベルでない")
        if bad:
            rec["handling"] = "計算しない：" + "・".join(bad)
            reasons.append(f"追加費用 {name}：" + "・".join(bad) + "。その案の資金は計算しない")
            listing.append(rec)
            continue
        weeks = week_range(a, b)
        w = float(amt)
        total = w * len(weeks)
        rec.update(handling="含む", accrual_weeks=len(weeks), total=total)
        listing.append(rec)
        for wk in weeks:
            evs.append({"case": case, "week_index": week_ord(wk) - s0, "week": wk, "kind": "fc_accrual",
                        "family": FC_FAMILY, "amount_hq": w, "lot_id": "", "line_id": item, "src_id": "",
                        "source": "fixed_cost", "channel": scope, "scope": "additional", "price_type": "promo_add",
                        "basis": "", "cost_item": item})
        evs.append({"case": case, "week_index": week_ord(pw) - s0, "week": pw, "kind": "fc_payment",
                    "family": FC_FAMILY, "amount_hq": total, "lot_id": "", "line_id": item, "src_id": "",
                    "source": "fixed_cost", "channel": scope, "scope": "additional", "price_type": "promo_add",
                    "basis": "", "cost_item": item})
    ev = pd.DataFrame(evs, columns=[c for c in EVENT_COLS if c != "event_id"])
    return ev, listing, reasons


def build(vc: dict, fc_rows: List[dict], case: str, hq_currency: str = "JPY",
          scope: str = SCOPE_CHANNEL) -> Tuple[pd.DataFrame, dict, List[str]]:
    """The event table of one case: ledger lines in the scope and the additional cost rows. Event ids are stable
    (the ledger lines in line_id order, then the cost rows in the file order)."""
    e1, summ, r1 = vc_events(vc, case, scope)
    e2, listing, r2 = fixed_cost_events(fc_rows, case, vc["info"]["horizon"][0], hq_currency, scope)
    e1 = e1.assign(_o=pd.to_numeric(e1.line_id, errors="coerce")).sort_values(["_o", "line_id"]).drop(columns="_o")
    ev = pd.concat([e1, e2], ignore_index=True) if len(e2) else e1.reset_index(drop=True)
    ev.insert(0, "event_id", [f"{case}:{i + 1:06d}" for i in range(len(ev))])
    ev = ev[EVENT_COLS]
    ev["week_index"] = ev.week_index.astype(int)
    summ["fixed_cost"] = listing
    summ["horizon"] = list(vc["info"]["horizon"])
    summ["report_start"] = vc["info"]["report_start"]
    summ["p0_report"] = vc["info"]["p0_report"]
    return ev, summ, r1 + r2


def scope_profit_check(vc: dict, ev: pd.DataFrame, scope: str = SCOPE_CHANNEL) -> dict:
    """T10 (a) for the scope, the whole plan period: the profit from the events (revenue − cogs − expense, ledger
    lines only) equals the same lines counted from the ledger by the V3 rule (external revenue, group cogs, all
    expense) -- an independent count from the raw lines."""
    m = vc["lines"]
    ins = np.array([lot_channel(x) == scope for x in m.lot_id])
    x = m[ins]
    rev = float(x.loc[(x.kind == "revenue") & (x.scope == "external"), "amt_hq"].sum())
    cg = float(x.loc[(x.kind == "cogs") & (x.basis == "group"), "amt_hq"].sum())
    exp = float(x.loc[x.kind == "expense", "amt_hq"].sum())
    v = ev[ev.source == "vc"]
    t = lambda k: float(v.loc[v.kind == k, "amount_hq"].sum())
    a, b = rev - cg - exp, t("revenue") - t("cogs") - t("expense")
    acq = t("acquisition")
    return {"ok": abs(a - b) <= TOL, "profit_ledger": a, "profit_events": b, "revenue": rev, "cogs_group": cg,
            "expense": exp, "acquisition_group": acq, "acquisition_minus_cogs": acq - t("cogs")}
