# -*- coding: utf-8 -*-
"""
補足の調査（G09〜G14）。読み取りだけ。Value Chain の出力フォルダを読み、数を出す。

    python docs/development/WOM_FinancialLayer_AsIsInvestigation_appendix/supplement_probe.py output/financial_asis/cos_vc

出力：標準出力（報告書の補足の数）と、<出力フォルダ>/supplement/ の CSV（G09 の行の区分の一覧など）。
プロダクトコード・データは変えない。
"""
from __future__ import annotations

import os
import sys

import pandas as pd

LAGS = (4, 8, 12)


def has(basis: str, b: str) -> bool:
    return b in str(basis).split(",") or str(basis) == "all"


# G09: the cash class of each kind of line (the investigator's reading of the code; not a design decision)
def cash_class(r) -> tuple:
    k, sc, fam, pt, basis = r["kind"], r["scope"], r["family"], r["price_type"], r["basis"]
    if k == "observation_sale":
        return ("出さない（観測）", "代理店から消費者への販売。グループの取引ではない")
    if sc == "management":
        return ("出さない（非資金）", "法人内の管理価格・原価振替（V1 だけ）")
    if k == "cogs":
        if fam == "freight":
            return ("出さない（非資金）",
                    "CIF 運賃の払い出し。支払は同じ出荷の取得の行（acquisition・internal・freight）で一度だけ")
        return ("出さない（非資金）", "在庫原価の払い出し（売上の週）。支払は取得の行で数える")
    if sc == "intercompany":
        return ("法人間（単一法人なら資金、連結なら消去）", "日本本社 ⇄ シンガポール販社。決済の条件はデータに無い")
    if k == "revenue":
        return ("資金（入金）", "外部売上。起点＝外部への出荷の週")
    if k == "acquisition":
        if fam == "purchase":
            return ("資金（支払）", "外部からの仕入。起点＝原料が工場へ出荷される週")
        if fam == "conversion_cost":
            return ("資金（支払）※中身に非資金の可能性",
                    "工場・DC が lot を受け入れた週。工場の単価は『工場の間接費』を含む（償却の有無は不明）")
        if fam == "freight":
            return ("資金（支払）", "区間の出荷の週（CIF は売り手の出荷の週）")
        if fam == "tariff":
            return ("資金（支払）", "受入の週（課税価格の表の区間）または出荷の週。化粧品は全行 0")
    if k == "expense":
        if pt == "holding":
            return ("性質が未定（化粧品では行なし）", "年率 × 在庫原価。資本コスト相当なら非資金")
        if pt == "store_operating":
            return ("資金（支払）※週の扱いが近似", "売上の 35%（固定費の近似 M5）。売上の週")
        if pt == "hq_sga_allocation":
            return ("資金かどうか未確認", "『販社販管費』の売上比率の配賦。実際の支払の相手・週はデータに無い")
        if pt == "payment_platform_fee":
            return ("資金（支払）※入金と相殺の可能性", "売上の週。基盤が入金から差し引くなら回収の週")
        if pt == "distributor_mdf":
            return ("資金（支払）※入金と相殺の可能性", "卸売の週。代理店への支払か入金からの控除かはデータに無い")
        if pt == "warehouse_cost":
            return ("資金（支払）", "lot が判定済み倉庫に入った週に 1 回（保管の週数に比例しない）")
        return ("資金（支払）", "販売費。売上・出荷の週")
    return ("未分類", "")


def main(vc_dir: str) -> None:
    out = os.path.join(vc_dir, "supplement")
    os.makedirs(out, exist_ok=True)
    m = pd.read_csv(os.path.join(vc_dir, "vc_money_lines.csv.gz"))
    s = pd.read_csv(os.path.join(vc_dir, "vc_shipments.csv.gz"))
    v3 = pd.read_csv(os.path.join(vc_dir, "vc_v3_weekly.csv"))
    v2 = pd.read_csv(os.path.join(vc_dir, "vc_v2_weekly.csv"))
    inv = pd.read_csv(os.path.join(vc_dir, "vc_inventory_weekly.csv"))
    weeks = v3[["week_index", "week", "in_report"]].drop_duplicates().sort_values("week_index")
    rep0 = int(weeks[weeks.in_report].week_index.min())
    last = int(weeks.week_index.max())
    lab = dict(zip(weeks.week_index, weeks.week))
    m["report"] = m.week_index >= rep0
    print(f"report_start={lab[rep0]} (idx {rep0})  last={lab[last]} (idx {last})  weeks={last + 1}")

    # ── G09 ──
    keys = ["kind", "scope", "family", "price_type", "basis"]
    g = m.groupby(keys, dropna=False).agg(n=("line_id", "size"), amt_hq=("amt_hq", "sum"),
                                          entities=("entity", lambda x: ",".join(sorted(set(x))))).reset_index()
    cls = g.apply(cash_class, axis=1, result_type="expand")
    g["cash_class"], g["trigger_or_note"] = cls[0], cls[1]
    g.to_csv(os.path.join(out, "g09_line_classes.csv"), index=False, encoding="utf-8")
    pd.set_option("display.width", 260, "display.max_rows", 200, "display.max_colwidth", 70)
    print("\n== G09 line classes ==")
    print(g[keys + ["entities", "n", "amt_hq", "cash_class"]].to_string(index=False))

    # ── cash-candidate sets ──
    ext_rev = (m.kind == "revenue") & (m.scope == "external")
    grp_acq = (m.kind == "acquisition") & m.basis.map(lambda b: has(b, "group")) & (m.scope != "management")
    exp = (m.kind == "expense")
    ic = (m.scope == "intercompany") & m.kind.isin(["revenue", "acquisition"])
    grp_cash = ext_rev | grp_acq | exp

    # ── G10 ──
    print("\n== G10 entity totals, report period (HQ JPY; func currency in brackets) ==")
    rows = []
    for ent in ["E_JP", "E_SG"]:
        e = m[(m.entity == ent) & m.report]
        def t(mask):
            x = e[mask.loc[e.index]]
            return x.amt_hq.sum(), x.amt_func.sum()
        for name, mask in [("外部売上", ext_rev), ("法人間売上", (m.kind == "revenue") & (m.scope == "intercompany")),
                           ("外部仕入", (m.kind == "acquisition") & (m.scope == "external")),
                           ("法人間仕入", (m.kind == "acquisition") & (m.scope == "intercompany")),
                           ("加工・取扱", (m.kind == "acquisition") & (m.family == "conversion_cost")),
                           ("運賃・関税（取得）", (m.kind == "acquisition") & m.family.isin(["freight", "tariff"])),
                           ("費用（販売費・期間）", exp)]:
            hq, fn = t(mask)
            rows.append({"entity": ent, "item": name, "hq": hq, "func": fn})
    g10 = pd.DataFrame(rows)
    g10.to_csv(os.path.join(out, "g10_entity_totals.csv"), index=False, encoding="utf-8")
    print(g10.to_string(index=False))
    v2r = v2[v2.in_report].groupby("entity")[["revenue_hq_wk", "cogs_hq_wk", "expense_hq_wk", "profit_hq_wk"]].sum()
    print("V2 (report):\n", v2r.to_string())
    v3r = v3[v3.in_report]
    print("V3 report: ic_profit_hq", round(v3r.ic_profit_hq_wk.sum(), 2), " profit_hq(r1)", round(v3r.profit_hq_wk.sum(), 2),
          " profit_r2_hq", round(v3r.profit_r2_hq_wk.sum(), 2), " unrealized_change", round(v3r.unrealized_change_hq_wk.sum(), 2))
    ics = m[ic & m.report].groupby(["kind", "entity", "counterparty"]).agg(n=("line_id", "size"), hq=("amt_hq", "sum"),
                                                                       amt_func=("amt_func", "sum"), ccy=("currency_orig", "first"))
    print("intercompany (report):\n", ics.to_string())
    # Thailand lane only (E_JP, DC_TH / TH_Distributor)
    th = m[(m.lot_id.str.contains(":TH_Distributor:", na=False))]
    tht = th.groupby(["kind", "scope", "entity"]).amt_hq.sum()
    print("TH lots, all weeks, by kind/scope/entity:\n", tht.to_string())

    # ── G11 ──
    print("\n== G11 warm-up ==")
    w = m[~m.report]
    wc = w[grp_cash.loc[w.index]].groupby(["kind", "scope", "family", "price_type", "entity"]).amt_hq.sum()
    print("group-cash lines in warm-up:\n", wc.to_string())
    print("warm-up external revenue lines:", int((ext_rev & ~m.report).sum()),
          m[ext_rev & ~m.report].groupby(["week", "entity", "price_type"]).amt_hq.sum().to_dict())
    gi = inv[(inv.week_index == rep0 - 1)]
    print(f"inventory at end of {lab[rep0 - 1]}: lots", int(gi.lots.sum()), " group_hq", round(gi.group_hq.sum(), 2),
          " entity_hq", round(gi.entity_hq.sum(), 2))
    print(gi.groupby(["owner", "location_kind"])[["lots", "group_hq", "entity_hq"]].sum().to_string())
    acq_w = m[grp_acq & ~m.report].groupby("week_index").amt_hq.sum()
    for L in LAGS:
        cross = acq_w[acq_w.index > rep0 - 1 - L].sum()
        print(f"  warm-up group acquisitions in the last {L} weeks (paid in the report period if lag >= the gap): {cross:,.0f}")
    first_rep_rev = m[ext_rev & m.report].week_index.min()
    print("first external revenue week in the report period:", lab[int(first_rep_rev)])
    print("v3 first report row inv_group_hq:", v3[v3.week_index == rep0].inv_group_hq.iloc[0],
          " prev:", v3[v3.week_index == rep0 - 1].inv_group_hq.iloc[0])

    # ── G12 ──
    print("\n== G12 end of horizon ==")
    lw = m[m.week_index == last]
    print(f"lines in the last week {lab[last]}:\n", lw.groupby(["kind", "scope"]).amt_hq.agg(["size", "sum"]).to_string())
    for L in LAGS:
        r = m[ext_rev & (m.week_index > last - L)].amt_hq.sum()
        a = m[grp_acq & (m.week_index > last - L)].amt_hq.sum()
        x = m[exp & (m.week_index > last - L)].amt_hq.sum()
        print(f"  last {L} weeks: external revenue {r:,.0f}  group acquisitions {a:,.0f}  expenses {x:,.0f}")
    print("last external revenue week:", lab[int(m[ext_rev].week_index.max())],
          " last acquisition week:", lab[int(m[grp_acq].week_index.max())],
          " last external purchase week:", lab[int(m[(m.kind == 'acquisition') & (m.scope == 'external')].week_index.max())])
    print("shipments arrival_in_horizon by kind:\n", s.groupby(["kind", "arrival_in_horizon"]).size().to_string())
    li = inv[inv.week_index == last]
    print("inventory at the last week: lots", int(li.lots.sum()), " group_hq", li.group_hq.sum())
    print("v3 last unrealized_balance_hq_wk:", v3[v3.week_index == last].unrealized_balance_hq_wk.iloc[0])

    # ── G13: book weeks by expense item ──
    print("\n== G13 expense items (report) ==")
    print(m[exp & m.report].groupby(["price_type", "entity"]).amt_hq.agg(["size", "sum"]).to_string())

    # ── G14: event table feasibility ──
    print("\n== G14 ==")
    ev = m[grp_cash].copy()
    print("group-cash lines:", len(ev), " line_id unique:", m.line_id.is_unique)
    sh = s.set_index("ship_id")
    ev = ev.join(sh[["units", "lots", "ship_week_index", "arrival_week_index", "kind"]].rename(columns={"kind": "ship_kind"}),
                 on="src_id")
    print("lines without a shipment:", int(ev.units.isna().sum()), " lines with empty lot_id:", int(ev.lot_id.isna().sum()))
    per_src = ev.groupby("src_id").size()
    print("lines per shipment (group-cash): min", per_src.min(), " max", per_src.max(), " mean", round(per_src.mean(), 2))
    print("lines per (src_id, kind, family): max", ev.groupby(["src_id", "kind", "family", "price_type"]).size().max())
    wk_eq = (ev.week_index == ev.ship_week_index)
    wk_arr = (ev.week_index == ev.arrival_week_index)
    print("line week == ship week:", int(wk_eq.sum()), " == arrival week (not ship):", int((~wk_eq & wk_arr).sum()),
          " neither:", int((~wk_eq & ~wk_arr).sum()))
    print(ev[~wk_eq].groupby(["kind", "family", "ship_kind"]).size().to_string())
    zero = ev[ev.amt_hq == 0].groupby(["kind", "family", "price_type"]).size()
    print("zero-amount lines (tariff etc.):\n", zero.to_string())
    # reconciliation with V3
    rr = m[ext_rev & m.report].amt_hq.sum()
    print("ext revenue report: lines", round(rr, 2), " v3", round(v3r.external_revenue_hq_wk.sum(), 2))
    xr = m[exp & m.report].amt_hq.sum()
    print("expense report: lines", round(xr, 2), " v3", round(v3r.expense_hq_wk.sum(), 2))
    cg = m[(m.kind == "cogs") & (m.basis == "group") & m.report].amt_hq.sum()
    print("group cogs report: lines", round(cg, 2), " v3 r2", round(v3r.external_cogs_r2_hq_wk.sum(), 2))
    print("P0 from lines:", round(rr - cg - xr, 2), " v3 profit_r2", round(v3r.profit_r2_hq_wk.sum(), 2))
    ga = m[grp_acq].amt_hq.sum()
    gc = m[(m.kind == "cogs") & (m.basis == "group")].amt_hq.sum()
    print("full horizon: group acquisitions", round(ga, 2), " group cogs", round(gc, 2), " diff", round(ga - gc, 2))
    # cash proxy (lag 0): revenue - acquisitions - expenses over the full horizon
    cf = (m[ext_rev].amt_hq.sum() - ga - m[exp].amt_hq.sum())
    pl = (m[ext_rev].amt_hq.sum() - gc - m[exp].amt_hq.sum())
    print("full horizon lag-0 cash", round(cf, 2), " full horizon P&L (r2)", round(pl, 2))
    # lag-0 cumulative minimum, group view (illustration only)
    wk = ev.assign(sign=ev.kind.map({"revenue": 1}).fillna(-1)).assign(cf=lambda d: d.sign * d.amt_hq)
    cum = wk.groupby("week_index").cf.sum().reindex(range(last + 1), fill_value=0).cumsum()
    print("lag-0 cumulative cash (group, from plan start): min", round(cum.min(), 2), "at", lab[int(cum.idxmin())],
          " end", round(cum.iloc[-1], 2))
    print("lag-0 cumulative cash: value at end of warm-up", round(cum.loc[rep0 - 1], 2))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "output/financial_asis/cos_vc")
