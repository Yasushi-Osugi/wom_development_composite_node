# -*- coding: utf-8 -*-
"""
モノの動きと、工場・販路の数字（設計 段2 §5）。計算結果の案 1 つから、読み込みのときに一度だけ集計する。
新しい計算規則は作らない。どれも今の出力（WOM の実行の結果）を数えるだけ。

    作れる量       run/capacity.csv の shippable_soft（良品の計画上の上限）
    作った量       出荷の表（vc_shipments）の purchase_in で、工場に着いた週の lot
    稼働率         作った量 ÷ 作れる量（100% を超えない。超えたら止める）
    負荷           需要 ÷ 作れる量（需要は model/demand_forecast.csv）
    工場の在庫     vc_inventory_weekly.csv の、工場にある完成品（finished）の週末の lot
    工場の出荷     出荷の表の outbound_move で、工場から出た lot（行き先は出荷判定の倉庫）
    販路の売上・粗利   お金の台帳（vc_money_lines）の外部への売上 revenue と、外部の原価 cogs（group）。週は台帳の週
    販路の利益         粗利 − 販売の費用（expense、group）。販路は Lot_ID の販路（LotIDGenerator.parse の region）
    工場の出荷時点の粗利   台帳の工場の management の revenue − cogs（社内の振替価格 − 工場の原価）

四半期（buckets）：ISO 週の 13 週ごと。W53 は第 4 四半期に入れる。計画の最初の年が W01 から始まらないときは、その年の
週を 1 つにまとめ、年だけを書く（例「2026」）。最後のまとまりは、計画の後の需要が無いので低く出る（end_effect）。

名前（製品・販路）はコードに書かない。木（model/sc_tree_master.csv）から、工場（mom）・原料（工場の子の leaf_in）・
出荷判定の倉庫（工場から出る先）・市場（倉庫の子の dad）・販路（市場の子の leaf_out）を読む。工場が 1 つでない木は、
集計しない（理由を返す）。返すのは JSON にできる値だけ。
"""
from __future__ import annotations

import datetime as dt
import os
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from wom.finance.weeks import week_ord

TOL = 1e-6


# ── 四半期 ────────────────────────────────────────────────────────────
def buckets(weeks: List[str]) -> List[dict]:
    """The quarters of the plan weeks (in order): {label, weeks}."""
    years: Dict[int, List[str]] = {}
    for w in weeks:
        years.setdefault(int(w[:4]), []).append(w)
    out = []
    first = True
    for y, ws in years.items():
        if first and int(ws[0][6:]) != 1:
            out.append({"label": f"{y}", "year": y, "quarter": 0, "weeks": ws})
        else:
            qs: Dict[int, List[str]] = {}
            for w in ws:
                qs.setdefault(min((int(w[6:]) - 1) // 13, 3) + 1, []).append(w)
            for q, qw in qs.items():
                out.append({"label": f"{y % 100:02d}Q{q}", "year": y, "quarter": q, "weeks": qw})
        first = False
    return out


def bucket_month(b: dict) -> str:
    d = dt.date.fromisocalendar(int(b["weeks"][0][:4]), int(b["weeks"][0][6:]), 1)
    return f"{d.year}年{d.month}月"


# ── 木 ────────────────────────────────────────────────────────────────
class GoodsError(Exception):
    pass


def _tree(model_dir: str) -> dict:
    sc = pd.read_csv(os.path.join(model_dir, "sc_tree_master.csv"), dtype=str).fillna("")
    for c in ("node_name", "parent_node", "product_name", "node_type", "lt_wks", "description"):
        if c not in sc.columns:
            raise GoodsError(f"sc_tree_master.csv に列 {c} が無い")
    moms = sorted(set(sc.loc[sc.node_type == "mom", "node_name"]))
    if len(moms) != 1:
        raise GoodsError(f"工場（node_type=mom）が {len(moms)} つある（段2 は工場が 1 つの計画だけを集計する）")
    factory = moms[0]
    products = list(dict.fromkeys(sc.loc[sc.node_name == factory, "product_name"]))
    mats = list(dict.fromkeys(sc.loc[(sc.parent_node == factory) & (sc.node_type == "leaf_in"), "node_name"]))
    desc = {}
    lt: Dict[str, int] = {}
    parent: Dict[str, str] = {}
    kind: Dict[str, str] = {}
    for r in sc.itertuples():
        desc.setdefault(r.node_name, r.description)
        kind.setdefault(r.node_name, r.node_type)
        if r.parent_node:
            parent.setdefault(r.node_name, r.parent_node)
        try:
            lt.setdefault(r.node_name, int(float(r.lt_wks)) if r.lt_wks else 0)
        except ValueError:
            lt.setdefault(r.node_name, 0)
    return {"factory": factory, "products": products, "materials": mats, "desc": desc, "lt": lt, "parent": parent,
            "kind": kind}


def _channel(lot_ids: pd.Series) -> pd.Series:
    """The sales channel (leaf_out) of each Lot_ID (LotIDGenerator.parse の region)."""
    from wom.model.lot_generator import LotIDGenerator
    u = {x: LotIDGenerator.parse(x)[1] for x in lot_ids.dropna().unique()}
    return lot_ids.map(u)


def _demand_week(lot_ids: pd.Series) -> pd.Series:
    from wom.model.lot_generator import LotIDGenerator
    u = {x: LotIDGenerator.parse(x)[2] for x in lot_ids.dropna().unique()}
    return lot_ids.map(u)


def _has_basis(s: pd.Series, token: str) -> pd.Series:
    return s.fillna("").map(lambda b: token in [t.strip() for t in b.split(",")])


def _f(x) -> float:
    return round(float(x), 6)


# ── 集計 ──────────────────────────────────────────────────────────────
def load(case_dir: str, weeks: List[str], flow_weeks: List[str], summary: Optional[dict] = None) -> dict:
    """The goods and channel figures of one executed case. Never raises for a reason of the data
    ({"computed": False, "reasons": [...]})."""
    try:
        return _load(case_dir, weeks, flow_weeks, summary or {})
    except (GoodsError, OSError, ValueError, KeyError) as e:
        return {"computed": False, "reasons": [f"モノの数字を集計できない：{e}"]}


def _load(case_dir: str, weeks: List[str], flow_weeks: List[str], summary: dict) -> dict:
    run, model = os.path.join(case_dir, "run"), os.path.join(case_dir, "model")
    vc = os.path.join(run, "vc")
    t = _tree(model)
    fac, prods = t["factory"], t["products"]
    wset = set(weeks)
    bks = buckets(weeks)
    w2b = {w: i for i, b in enumerate(bks) for w in b["weeks"]}
    nb = len(bks)

    cap = pd.read_csv(os.path.join(run, "capacity.csv"), usecols=["product", "factory", "week", "shippable_soft"])
    cap = cap[(cap.factory == fac) & cap.week.isin(wset)]
    dem = pd.read_csv(os.path.join(model, "demand_forecast.csv"), usecols=["sku_id", "region", "week", "quantity"])
    dem = dem[dem.week.isin(wset)]
    shp = pd.read_csv(os.path.join(vc, "vc_shipments.csv.gz"),
                      usecols=["product", "lot_id", "phys_from", "to", "kind", "ship_week", "arrival_week", "lots"])
    inv = pd.read_csv(os.path.join(vc, "vc_inventory_weekly.csv"),
                      usecols=["week", "location_kind", "location", "product", "item", "lots"])
    mon = pd.read_csv(os.path.join(vc, "vc_money_lines.csv.gz"),
                      usecols=["week", "product", "lot_id", "node", "kind", "scope", "basis", "family", "amt_hq"])
    if cap.empty:
        raise GoodsError(f"capacity.csv に工場 {fac} の行が無い")
    if cap.shippable_soft.isna().any():
        raise GoodsError("capacity.csv の shippable_soft に空欄がある（作れる量が未設定の週がある）")

    # 需要が、案の実行の記録（summary）と同じか（投入の表で需要を変えた案は、この表の需要を使えない）
    dem_sku = summary.get("demand_by_sku") or {}
    rp = summary.get("report_period") or []
    if dem_sku and len(rp) == 2:
        a, b = week_ord(rp[0]), week_ord(rp[1])
        dd = dem[dem.week.map(lambda w: a <= week_ord(w) <= b)].groupby("sku_id").quantity.sum()
        bad = {k: (int(dd.get(k, 0)), int(v)) for k, v in dem_sku.items() if int(dd.get(k, 0)) != int(v)}
        if bad:
            raise GoodsError(f"demand_forecast.csv の需要が、案の実行の記録と違う {bad}（需要の投入の表を使った案）")

    def per_bucket(df: pd.DataFrame, wcol: str, vcol: str, key: str) -> Dict[str, List[float]]:
        out = {p: [0.0] * nb for p in prods}
        d = df[df[wcol].isin(wset)]
        for (p, w), v in d.groupby([key, wcol])[vcol].sum().items():
            if p in out:
                out[p][w2b[w]] += float(v)
        return out

    capb = per_bucket(cap, "week", "shippable_soft", "product")
    demb = per_bucket(dem, "week", "quantity", "sku_id")
    pin = shp[(shp.kind == "purchase_in") & (shp.to == fac)]
    madeb = per_bucket(pin, "arrival_week", "lots", "product")
    obf = shp[(shp.kind == "outbound_move") & (shp.phys_from == fac)]
    shipb = per_bucket(obf, "ship_week", "lots", "product")
    # 作った量は、週ごとに作れる量を超えない（超えたら、数え方が違うので止める）
    made_w = pin.groupby(["product", "arrival_week"]).lots.sum()
    cap_w = cap.set_index(["product", "week"]).shippable_soft
    over = (made_w.reindex(cap_w.index).fillna(0) - cap_w)
    if (over > TOL).any():
        k = over[over > TOL].index[0]
        raise GoodsError(f"作った量が作れる量を超える週がある（{k[0]} {k[1]}）")

    # 工場の在庫（完成品、週末）
    fi = inv[(inv.location_kind == "node") & (inv.location == fac) & (inv.item == "finished") & inv.week.isin(wset)]
    inv_p = {p: [0.0] * len(weeks) for p in prods}
    widx = {w: i for i, w in enumerate(weeks)}
    for (p, w), v in fi.groupby(["product", "week"]).lots.sum().items():
        if p in inv_p:
            inv_p[p][widx[w]] = float(v)
    inv_t = [sum(inv_p[p][i] for p in prods) for i in range(len(weeks))]

    def bmax(series):
        out = [0.0] * nb
        for i, w in enumerate(weeks):
            out[w2b[w]] = max(out[w2b[w]], series[i])
        return out

    j = int(np.argmax(inv_t)) if inv_t else 0
    year_end = {}
    for i, w in enumerate(weeks):
        year_end[w[:4]] = inv_t[i]

    # 工場の出荷時点の粗利
    fm = mon[(mon.node == fac) & (mon.scope == "management") & mon.week.isin(wset)]
    gp_rev = per_bucket(fm[fm.kind == "revenue"], "week", "amt_hq", "product")
    gp_cogs = per_bucket(fm[fm.kind == "cogs"], "week", "amt_hq", "product")

    # 販路
    ext = mon[mon.week.isin(wset)].copy()
    rev = ext[(ext.kind == "revenue") & (ext.scope == "external")].copy()
    cogs = ext[(ext.kind == "cogs") & (ext.scope == "external") & _has_basis(ext.basis, "group")].copy()
    expn = ext[(ext.kind == "expense") & _has_basis(ext.basis, "group")].copy()
    for d in (rev, cogs, expn):
        if d.lot_id.isna().any():
            raise GoodsError(f"お金の台帳の {d.kind.iloc[0]} に Lot_ID の無い行がある（販路に分けられない）")
        d["ch"] = _channel(d.lot_id)
    leaves = [n for n, k in t["kind"].items() if k == "leaf_out"]
    chans = [c for c in leaves if c in set(rev.ch) | set(cogs.ch) | set(expn.ch)]
    unknown = (set(rev.ch) | set(cogs.ch) | set(expn.ch)) - set(leaves)
    if unknown:
        raise GoodsError(f"台帳の販路 {sorted(unknown)} が、木の販路（leaf_out）に無い")

    def ch_bucket(df):
        out = {c: [0.0] * nb for c in chans}
        for (c, w), v in df.groupby(["ch", "week"]).amt_hq.sum().items():
            out[c][w2b[w]] += float(v)
        return out

    ch_rev, ch_cogs = ch_bucket(rev), ch_bucket(cogs)
    ch_exp = expn.groupby("ch").amt_hq.sum()
    ch_expb = ch_bucket(expn)                       # 販売の費用も、台帳の週（認識の週）で四半期に分ける（段4）
    ch_year = {c: {} for c in chans}
    for (c, y), v in rev.assign(y=rev.week.str[:4]).groupby(["ch", "y"]).amt_hq.sum().items():
        ch_year[c][y] = _f(v)
    channels = []
    for c in chans:
        r, g = sum(ch_rev[c]), sum(ch_rev[c]) - sum(ch_cogs[c])
        channels.append({"node": c, "revenue": _f(r), "gross_profit": _f(g), "expense": _f(ch_exp.get(c, 0.0)),
                         "left": _f(g - ch_exp.get(c, 0.0)),
                         "revenue_by_bucket": [_f(x) for x in ch_rev[c]],
                         "gp_by_bucket": [_f(a - b) for a, b in zip(ch_rev[c], ch_cogs[c])],
                         "expense_by_bucket": [_f(x) for x in ch_expb[c]],
                         "revenue_by_year": ch_year[c]})
    expense_by_family = {k: _f(v) for k, v in expn.groupby("family").amt_hq.sum().items()}

    # 届かない量（需要の週ごと：需要 − その需要の Lot_ID が消費者へ売れた lot）
    cs = shp[shp.kind == "consumer_sale"].copy()
    cs["ch"] = _channel(cs.lot_id)
    cs["dw"] = _demand_week(cs.lot_id)
    got = cs.groupby(["product", "ch", "dw"]).lots.sum()
    dm = dem.groupby(["sku_id", "region", "week"]).quantity.sum()
    short = dm - got.reindex(dm.index).fillna(0)
    shortage = {}
    for p in prods:
        sp = short[(short.index.get_level_values(0) == p) & (short > TOL)]
        shortage[p] = {"total": int(round(float(sp.sum()))),
                       "first_week": min(sp.index.get_level_values(2)) if len(sp) else ""}

    # モノの流れ（flow_weeks の 1 週あたり）
    fset = set(flow_weeks)
    nf = max(len(flow_weeks), 1)
    wh = sorted(set(obf.to))
    if len(wh) > 1:
        raise GoodsError(f"工場から出る先が {len(wh)} つある（{wh}）。段2 は 1 つ（出荷判定の倉庫）だけを集計する")
    release = wh[0] if wh else ""
    markets = []
    for m in [n for n, p in t["parent"].items() if p == release and t["kind"].get(n) == "dad"]:
        mv = shp[(shp.kind == "outbound_move") & (shp.phys_from == release) & (shp.to == m) & shp.ship_week.isin(fset)]
        chl = []
        for c in [n for n, p in t["parent"].items() if p == m and t["kind"].get(n) == "leaf_out"]:
            cv = shp[(shp.kind == "outbound_move") & (shp.phys_from == m) & (shp.to == c) & shp.ship_week.isin(fset)]
            chl.append({"node": c, "per_week": _f(cv.lots.sum() / nf), "lt": t["lt"].get(c, 0)})
        markets.append({"node": m, "per_week": _f(mv.lots.sum() / nf), "lt": t["lt"].get(m, 0), "channels": chl})

    def fsum(df, wcol, vcol, key=None):
        d = df[df[wcol].isin(fset)]
        if key is None:
            return float(d[vcol].sum())
        return {p: float(d[d[key] == p][vcol].sum()) for p in prods}

    f_dem, f_cap = fsum(dem, "week", "quantity", "sku_id"), fsum(cap, "week", "shippable_soft", "product")
    flow = {"weeks": [flow_weeks[0], flow_weeks[-1]] if flow_weeks else [], "n_weeks": len(flow_weeks),
            "made_per_week": _f(fsum(pin, "arrival_week", "lots") / nf),
            "factory_out_per_week": _f(fsum(obf, "ship_week", "lots") / nf),
            "demand_per_week": {p: _f(f_dem[p] / nf) for p in prods},
            "capacity_per_week": {p: _f(f_cap[p] / nf) for p in prods},
            "load": {p: (_f(f_dem[p] / f_cap[p]) if f_cap[p] > 0 else None) for p in prods},
            "markets": markets}

    return {"computed": True, "reasons": [], "factory": fac, "materials": t["materials"], "release": release,
            "products": prods, "names": {k: v for k, v in t["desc"].items() if v},
            "buckets": [{"label": b["label"], "year": b["year"], "quarter": b["quarter"], "n": len(b["weeks"]),
                         "first_week": b["weeks"][0], "last_week": b["weeks"][-1], "month": bucket_month(b)}
                        for b in bks],
            "capacity": {p: [_f(x) for x in capb[p]] for p in prods},
            "demand": {p: [_f(x) for x in demb[p]] for p in prods},
            "made": {p: [_f(x) for x in madeb[p]] for p in prods},
            "factory_ship": {p: [_f(x) for x in shipb[p]] for p in prods},
            "factory_gp": {p: [_f(a - b) for a, b in zip(gp_rev[p], gp_cogs[p])] for p in prods},
            "factory_revenue": {p: [_f(x) for x in gp_rev[p]] for p in prods},
            "inventory_max_by_bucket": {p: [_f(x) for x in bmax(inv_p[p])] for p in prods},
            "inventory_total_max_by_bucket": [_f(x) for x in bmax(inv_t)],
            "inventory_max": {"lots": _f(inv_t[j]) if inv_t else 0.0, "week": weeks[j] if inv_t else ""},
            "inventory_max_by_product": {p: _f(max(inv_p[p]) if inv_p[p] else 0.0) for p in prods},
            "inventory_year_end": {y: _f(v) for y, v in year_end.items()},
            "shortage": shortage, "leaves": leaves, "channels": channels, "expense_by_family": expense_by_family,
            "revenue_external": _f(sum(c["revenue"] for c in channels)),
            "cogs_group": _f(sum(c["revenue"] - c["gross_profit"] for c in channels)),
            "p0_ledger": _f(sum(c["left"] for c in channels)), "flow": flow}


def utilization(made: List[float], cap: List[float]) -> List[Optional[float]]:
    """作った量 ÷ 作れる量 (None when there is no capacity)."""
    return [(m / c if c > 0 else None) for m, c in zip(made, cap)]
