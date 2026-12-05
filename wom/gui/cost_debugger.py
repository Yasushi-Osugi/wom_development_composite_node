# -*- coding: utf-8 -*-
"""
Cost Debugger — 1 箱（1 Lot_ID）の物流・原価・法人別粗利益・連結粗利益をたどる
（RequestLetter_CostDebugger_Slice1_OneLot v0.2、設計 requests/WOM_CostDebugger_OneLot_Design_v0.1.md）

Value Chain の画面（valuechain_panel）が作った台帳の明細を、Lot_ID ごとに読むだけ。新しい計算はしない。

- `LotLines`：台帳づくりの sink。明細の行（`ledger.LINE_COLS` の順のタプル）を Lot_ID ごとに残す
- 表の中身は Tk に依らない関数（試験はこれに対して書く）：
    lot_units ・ lot_itinerary（①）・ cost_stack（②）・ lot_gross_profit（③）・
    lot_week_end_balances（④）・ lot_trial_pl（⑤）・ lot_customs（⑥）・ lot_lines_table（⑦）
- `CostDebuggerWindow`：それを並べるだけのウィンドウ

未評価（valued=0）の行は 0 円として足さない。合計に未評価の行が関わるときは「評価済み分の小計」と書き、
未評価の行の数を並べる（D8）。
"""
from __future__ import annotations

import copy
import math
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Optional

import pandas as pd

from wom.valuechain.ledger import LINE_COLS

SUBTOTAL = "評価済み分の小計"
UNSOLD = "外部に未販売"


# ── the lines kept from the ledger ─────────────────────────────────────────────
class LotLines:
    """The ledger's sink: every money line with a Lot_ID, indexed by Lot_ID (tuples in LINE_COLS order)."""

    _LOT = LINE_COLS.index("lot_id")

    def __init__(self):
        self._by_lot: Dict[str, list] = defaultdict(list)
        self.n_lines = 0

    def __call__(self, line) -> None:
        lot = line[self._LOT]
        if lot:
            self._by_lot[lot].append(line)
            self.n_lines += 1

    def __contains__(self, lot) -> bool:
        return lot in self._by_lot

    def __len__(self) -> int:
        return len(self._by_lot)

    def frame(self, lot: str) -> pd.DataFrame:
        """the lot's lines as a DataFrame (LINE_COLS); empty when the lot has no line"""
        return pd.DataFrame(self._by_lot.get(lot, []), columns=LINE_COLS)

    def frame_all(self) -> pd.DataFrame:
        """every kept line (all lots) as one DataFrame (LINE_COLS)"""
        return pd.DataFrame([t for rows in self._by_lot.values() for t in rows], columns=LINE_COLS)

    def keyed_all(self) -> pd.DataFrame:
        """frame_all() keyed for the A / B matching (made once; the lines never change after the ledger)"""
        k = getattr(self, "_keyed_all", None)
        if k is None:
            k = self._keyed_all = _keyed(self.frame_all())
        return k


# ── helpers ──────────────────────────────────────────────────────────────────
def _has_basis(b: pd.Series, k: str) -> pd.Series:
    return b.fillna("").astype(str).str.split(",").apply(lambda xs: k in xs or "all" in xs)


def _valued(df: pd.DataFrame) -> pd.Series:
    """valued = 1 and a known HQ amount (an unvalued amount is never added as 0)"""
    v = pd.to_numeric(df["valued"], errors="coerce").fillna(0).astype(int) == 1
    return v & pd.to_numeric(df["amt_hq"], errors="coerce").notna()


def _amt(df: pd.DataFrame) -> float:
    """the sum of the valued amounts"""
    if df is None or len(df) == 0:
        return 0.0
    return float(pd.to_numeric(df["amt_hq"], errors="coerce")[_valued(df)].sum())


def _n_unv(df: pd.DataFrame) -> int:
    return 0 if df is None or len(df) == 0 else int((~_valued(df)).sum())


def _norm(lines: pd.DataFrame, week_labels=None) -> pd.DataFrame:
    """a copy with week_index (from the labels when the column is missing) and line_id as numbers"""
    x = lines.copy()
    if "week_index" not in x.columns or x["week_index"].isna().all():
        if week_labels is not None:
            pos = {w: i for i, w in enumerate(week_labels)}
            x["week_index"] = x["week"].map(pos)
        else:     # ISO week labels sort in time order
            order = {w: i for i, w in enumerate(sorted(x["week"].dropna().unique()))}
            x["week_index"] = x["week"].map(order)
    x["week_index"] = pd.to_numeric(x["week_index"], errors="coerce")
    x["line_id"] = pd.to_numeric(x["line_id"], errors="coerce")
    x["amt_hq"] = pd.to_numeric(x["amt_hq"], errors="coerce")
    for c in ("kind", "scope", "basis", "entity", "family", "price_type", "note", "node", "counterparty"):
        if c in x.columns:
            x[c] = x[c].fillna("").astype(str)
    return x.sort_values(["week_index", "line_id"]).reset_index(drop=True)


def fmt_amount(x, per_unit: bool = False) -> str:
    """an amount for the screen. A box: integer yen ('49,728'). Per unit (R1): one decimal when there is
    a fraction, rounded half up ('57.5', '8,128.5'), else an integer ('3,020'). NaN / None: '—'."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    if not per_unit:
        return f"{float(x):,.0f}"
    d = Decimal(repr(float(x))).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if d == d.to_integral_value():
        return f"{int(d):,}"
    return f"{d:,.1f}"


def total_text(total: float, n_unvalued: int, fmt=None) -> str:
    """'49,728' or '評価済み分の小計 35,328（未評価 1 行）' — an unvalued line never makes a total final"""
    f = fmt or (lambda v: f"{v:,.0f}")
    if n_unvalued:
        return f"{SUBTOTAL} {f(total)}（未評価 {n_unvalued} 行）"
    return f(total)


def _ships(records, lot: str) -> pd.DataFrame:
    """the lot's shipment records (in the records' order: upstream first inside a week)"""
    rows = []
    for i, s in enumerate(records.shipments):
        if s.lot_id != lot:
            continue
        rows.append({"order": i, "ship_id": s.ship_id, "product": s.product, "node": s.node,
                     "kind": s.kind, "phys_from": s.phys_from, "to": s.to, "edge": s.edge,
                     "ship_week_index": int(s.week),
                     "arrival_week_index": None if s.arrival_week is None else int(s.arrival_week),
                     "arrival_in_horizon": bool(s.arrival_in_horizon), "units": float(s.units),
                     "item": s.item})
    cols = ["order", "ship_id", "product", "node", "kind", "phys_from", "to", "edge", "ship_week_index",
            "arrival_week_index", "arrival_in_horizon", "units", "item"]
    return pd.DataFrame(rows, columns=cols).sort_values(["ship_week_index", "order"]).reset_index(drop=True)


# ── title ─────────────────────────────────────────────────────────────────────
def lot_units(records, lot: str) -> dict:
    """{product, units, note}: the finished-goods quantity of the lot from its shipment records
    (item == finished). Different values on its shipments -> units None and a note (no per-unit view)."""
    s = _ships(records, lot)
    if s.empty:
        return {"product": "", "units": None, "note": "この Lot_ID の出荷の記録がありません"}
    fin = s[s["item"] == "finished"]
    vals = sorted(set(fin["units"].round(6)))
    prod = str(s["product"].iloc[0])
    if len(vals) == 1 and vals[0] > 0:
        u = vals[0]
        return {"product": prod, "units": int(u) if float(u).is_integer() else u, "note": ""}
    if not vals:
        return {"product": prod, "units": None, "note": "完成品の出荷の記録がありません（1 個あたりは出せません）"}
    return {"product": prod, "units": None,
            "note": f"完成品の数量が出荷ごとに違います（{', '.join(f'{v:g}' for v in vals)}）。1 個あたりは出しません"}


# ── ① itinerary ───────────────────────────────────────────────────────────────
def _entity(masters, node, product):
    if masters is None or not node:
        return ""
    if str(node).startswith("CONSUMER:"):
        return "消費者"
    try:
        return masters.entity_of(node, product).entity_id
    except Exception:
        return ""


def _is_group(masters, ent):
    if masters is None or ent not in getattr(masters, "entities", {}):
        return False
    e = masters.entities[ent]
    return bool(getattr(e, "consolidated", True)) and not str(ent).startswith("EXT")


def lot_itinerary(records, masters, lot: str) -> pd.DataFrame:
    """① one row per shipment record: stage, ship id, ship / arrival week, the shipping and the receiving
    entity. `owner_change` = 法人間 (between two group entities) / 外部へ (to outside the group) / "".
    The virtual hand-off to the supply point is kept, grey and marked 金額なし (`virtual` = True)."""
    s = _ships(records, lot)
    labels = records.week_labels
    nodes = getattr(records, "nodes", {}) or {}

    def ntype(prod, n):
        ni = nodes.get((prod, n))
        return getattr(ni, "node_type", "") if ni is not None else ""

    def lab(i):
        if i is None or (isinstance(i, float) and math.isnan(i)):
            return ""
        i = int(i)
        return labels[i] if 0 <= i < len(labels) else "計画の期間の後"
    rows = []
    for r in s.itertuples():
        f_ent = _entity(masters, r.phys_from, r.product)
        t_ent = _entity(masters, r.to, r.product)
        virtual = r.kind == "handoff_to_sp"
        change = ""
        if not virtual and f_ent and t_ent and f_ent != t_ent:
            if t_ent == "消費者":
                change = ""
            elif _is_group(masters, f_ent) and _is_group(masters, t_ent):
                change = "法人間"
            elif _is_group(masters, f_ent):
                change = "外部へ"
            else:
                change = "外部から"
        if r.kind == "purchase_in":
            stage = "原料の仕入"
        elif r.kind == "inbound_move":
            stage = "製造（工程の間）"
        elif virtual:
            stage = "製造の完了（仮想の受け渡し・金額なし）"
        elif r.kind == "consumer_sale":
            stage = "販売" if (masters is None or _is_group(masters, f_ent)) else "外部チャネルの販売（観測）"
        elif change == "法人間":
            stage = "法人間の出荷"
        elif ntype(r.product, r.to) == "leaf_out":
            stage = "DC → チャネル" + ("（外部へ卸売）" if change == "外部へ" else "")
        elif ntype(r.product, r.phys_from) == "mom" or r.node != r.phys_from:
            stage = "倉庫へ"
        else:
            stage = "拠点の間の移動"
        rows.append({"stage": stage, "ship_id": r.ship_id, "ship_week": lab(r.ship_week_index),
                     "arrival_week": lab(r.arrival_week_index) if r.kind != "consumer_sale" else "",
                     "from": r.phys_from, "to": r.to, "from_entity": f_ent, "to_entity": t_ent,
                     "owner_change": change, "virtual": virtual, "units": r.units})
    return pd.DataFrame(rows, columns=["stage", "ship_id", "ship_week", "arrival_week", "from", "to",
                                       "from_entity", "to_entity", "owner_change", "virtual", "units"])


# ── ② cost stack ──────────────────────────────────────────────────────────────
def cost_stack(lines: pd.DataFrame, basis: str = "group", entity: Optional[str] = None,
               show_zero: bool = False, week_labels=None):
    """② the acquisition lines whose basis includes `basis` (group / entity), in week order, of one entity
    when given. Rows of amount 0 are hidden unless show_zero; an unvalued row is never hidden.
    Returns (table, summary) with summary = {total, n_unvalued, text}."""
    x = _norm(lines, week_labels)
    a = x[(x["kind"] == "acquisition") & _has_basis(x["basis"], basis)]
    if entity:
        a = a[a["entity"] == entity]
    summary = {"total": _amt(a), "n_unvalued": _n_unv(a)}
    summary["text"] = total_text(summary["total"], summary["n_unvalued"])
    if not show_zero:
        a = a[~_valued(a) | (a["amt_hq"].abs() > 1e-9)]
    t = a[["line_id", "week", "entity", "node", "family", "price_type", "amount_orig", "currency_orig",
           "amt_hq", "valued", "note"]].copy()
    t["valued"] = _valued(a).astype(int).values
    return t.reset_index(drop=True), summary


# ── ③ gross profit ─────────────────────────────────────────────────────────────
def _entities_of(x: pd.DataFrame) -> List[str]:
    k = x[x["kind"].isin(["revenue", "cogs", "acquisition"]) & (x["scope"] != "management")]
    out = []
    for e in k["entity"]:
        if e and e not in out:
            out.append(e)
    return out


def _sold(x: pd.DataFrame) -> bool:
    return bool(((x["kind"] == "revenue") & (x["scope"] == "external")).any())


def lot_gross_profit(lines: pd.DataFrame, units=None, week_labels=None, unrealized=None) -> dict:
    """③ by entity: revenue (kind=revenue, scope intercompany / external), cost of sales (kind=cogs,
    basis entity, the same scopes), gross profit; group: external revenue, group-basis external cogs.
    management rows are not read. `units`: divide every amount (per unit; display only).
    `unrealized`: the last week-end unrealized profit of ④ (shown when the lot is not sold outside).
    Returns {rows: DataFrame, check: {status, text, ...}}."""
    x = _norm(lines, week_labels)
    d = float(units) if units else 1.0
    sc = x["scope"].isin(["intercompany", "external"])
    rows = []
    for e in _entities_of(x):
        rv = x[(x["kind"] == "revenue") & sc & (x["entity"] == e)]
        cg = x[(x["kind"] == "cogs") & sc & (x["basis"] == "entity") & (x["entity"] == e)]
        rows.append({"row": e, "kind": "entity", "revenue": _amt(rv) / d, "cogs": _amt(cg) / d,
                     "gross_profit": (_amt(rv) - _amt(cg)) / d, "n_unvalued": _n_unv(rv) + _n_unv(cg),
                     "n_revenue_lines": int(len(rv))})
    rv = x[(x["kind"] == "revenue") & (x["scope"] == "external")]
    cg = x[(x["kind"] == "cogs") & (x["scope"] == "external") & (x["basis"] == "group")]
    rows.append({"row": "連結", "kind": "group", "revenue": _amt(rv) / d, "cogs": _amt(cg) / d,
                 "gross_profit": (_amt(rv) - _amt(cg)) / d, "n_unvalued": _n_unv(rv) + _n_unv(cg),
                 "n_revenue_lines": int(len(rv))})
    t = pd.DataFrame(rows)
    # the check (§3.2): only when sold outside and no unvalued revenue / cost line
    k = x[x["kind"].isin(["revenue", "cogs", "acquisition"]) & (x["scope"] != "management")]
    n_unv = _n_unv(k)
    if n_unv:
        check = {"status": "unvalued", "n_unvalued": n_unv,
                 "text": f"未評価の行があるため、答え合わせはしません（未評価 {n_unv} 行）"}
    elif not _sold(x):
        check = {"status": "unsold", "unrealized": unrealized,
                 "text": f"{UNSOLD}：法人の粗利益の一部は、グループとしては未実現（在庫に残る）"
                         + (f"。最後の週末の未実現利益 {fmt_amount(unrealized / d, d != 1.0)}"
                            if unrealized is not None else "")}
    else:
        ent = t[t["kind"] == "entity"]
        s = float(ent["gross_profit"].sum())
        g = float(t[t["kind"] == "group"]["gross_profit"].iloc[0])
        f = lambda v: fmt_amount(v, d != 1.0)          # noqa: E731
        parts = " ＋ ".join(f(v) for v in ent["gross_profit"])
        ok = abs(s - g) < 0.5 / d
        check = {"status": "ok" if ok else "mismatch", "sum": s, "group": g,
                 "text": f"答え合わせ：{parts} ＝ {f(s)}" + ("" if ok else f"（連結 {f(g)} と一致しません）")}
    return {"rows": t, "check": check}


# ── ④ week-end balances ───────────────────────────────────────────────────────
def _sale_week(x: pd.DataFrame, ships: pd.DataFrame) -> Optional[int]:
    ext = x[(x["kind"] == "revenue") & (x["scope"] == "external")]
    if len(ext):
        return int(ext["week_index"].min())
    return None


def lot_positions(ships: pd.DataFrame, first: int, last: int) -> List[dict]:
    """the lot's place at each week-end (first..last): on the latest leg shipped by then — in transit
    when not yet arrived, else at the receiving node. The virtual hand-off and the consumer sale are
    not legs."""
    legs = ships[~ships["kind"].isin(["handoff_to_sp", "consumer_sale"])]
    out = []
    for w in range(first, last + 1):
        done = legs[legs["ship_week_index"] <= w]
        if done.empty:
            out.append({"week_index": w, "location_kind": "", "location": ""})
            continue
        r = done.iloc[-1]
        a = r["arrival_week_index"]
        if a is None or (isinstance(a, float) and math.isnan(a)) or w < a:
            out.append({"week_index": w, "location_kind": "transit", "location": r["edge"]})
        else:
            out.append({"week_index": w, "location_kind": "node", "location": r["to"]})
    return out


def lot_week_end_balances(lines: pd.DataFrame, records, lot: str) -> pd.DataFrame:
    """④ from the first shipment's week to the week before the external sale (not sold: to the last week
    of the plan, `records.week_labels`): place, owner, the owner's books (entity basis), the group's cost,
    unrealized (difference). Owner = the entity of the last intercompany purchase by that week-end, else
    the first acquiring entity (the chapter 1 reconciliation's rule). Unvalued lines are not added."""
    labels = records.week_labels
    x = _norm(lines, labels)
    s = _ships(records, lot)
    cols = ["week_index", "week", "location_kind", "location", "owner", "entity_hq", "group_hq",
            "unrealized_hq", "n_unvalued"]
    if s.empty or x.empty:
        return pd.DataFrame(columns=cols)
    first = int(s["ship_week_index"].min())
    sw = _sale_week(x, s)
    last = (sw - 1) if sw is not None else len(labels) - 1
    out = []
    for p in lot_positions(s, first, last):
        w = p["week_index"]
        acq = x[(x["kind"] == "acquisition") & (x["week_index"] <= w)]
        if acq.empty:
            continue
        icp = acq[acq["scope"] == "intercompany"]
        owner = icp["entity"].iloc[-1] if len(icp) else acq["entity"].iloc[0]
        ent = acq[_has_basis(acq["basis"], "entity") & (acq["entity"] == owner)]
        grp = acq[_has_basis(acq["basis"], "group")]
        e, g = _amt(ent), _amt(grp)
        out.append({"week_index": w, "week": labels[w] if w < len(labels) else "", **{k: p[k] for k in
                    ("location_kind", "location")}, "owner": owner, "entity_hq": e, "group_hq": g,
                    "unrealized_hq": e - g, "n_unvalued": _n_unv(ent) + _n_unv(grp)})
    return pd.DataFrame(out, columns=cols)


# ── ⑤ trial P&L ───────────────────────────────────────────────────────────────
def lot_trial_pl(lines: pd.DataFrame, week_labels=None) -> dict:
    """⑤ group: the sale week's trial P&L (external revenue − group cogs − that week's group-basis
    expenses) and the lot's life (all group-basis expenses, period costs included). Not sold outside:
    status 未完了 and only the costs so far (group inventory cost and expenses)."""
    x = _norm(lines, week_labels)
    exp = x[(x["kind"] == "expense") & _has_basis(x["basis"], "group")]
    acq = x[(x["kind"] == "acquisition") & _has_basis(x["basis"], "group")]
    if not _sold(x):
        n = _n_unv(exp) + _n_unv(acq)
        return {"status": "unsold", "text": f"未完了（{UNSOLD}）", "inventory_cost_group": _amt(acq),
                "expenses": _amt(exp), "costs_to_date": _amt(acq) + _amt(exp), "n_unvalued": n}
    rv = x[(x["kind"] == "revenue") & (x["scope"] == "external")]
    cg = x[(x["kind"] == "cogs") & (x["scope"] == "external") & (x["basis"] == "group")]
    w = int(rv["week_index"].min())
    rv_w, cg_w, ex_w = (d[d["week_index"] == w] for d in (rv, cg, exp))
    sale = _amt(rv_w) - _amt(cg_w) - _amt(ex_w)
    life = _amt(rv) - _amt(cg) - _amt(exp)
    return {"status": "sold", "sale_week": str(rv_w["week"].iloc[0]), "sale_week_pl": sale, "life_pl": life,
            "sale_week_expenses": _amt(ex_w), "expenses": _amt(exp),
            "n_unvalued_sale_week": _n_unv(rv_w) + _n_unv(cg_w) + _n_unv(ex_w),
            "n_unvalued": _n_unv(rv) + _n_unv(cg) + _n_unv(exp)}


# ── ⑥ customs value ───────────────────────────────────────────────────────────
CUSTOMS_SHOW = ["ship_id", "edge", "goods_value_basis", "goods_value", "freight_added", "insurance_added",
                "customs_value", "currency", "tariff_rate", "duty", "duty_week", "status"]


def lot_customs(customs_rows, lot: str) -> pd.DataFrame:
    """⑥ the lot's customs value records (empty: the section is not shown)"""
    rows = [r for r in (customs_rows or []) if r.get("lot_id") == lot]
    return pd.DataFrame(rows, columns=[c for c in CUSTOMS_SHOW])


# ── ⑦ lines ───────────────────────────────────────────────────────────────────
LINES_SHOW = ["line_id", "week", "kind", "scope", "basis", "family", "price_type", "entity", "counterparty",
              "node", "amount_orig", "currency_orig", "amt_hq", "valued", "note"]


def line_links(row) -> List[tuple]:
    """where one line is read in ② / ③: ("stack", "group") / ("stack", <entity>) /
    ("gp", <entity or 連結>, "revenue" | "cogs"). management rows feed nothing (they are only in ⑦)."""
    kind, scope, basis, ent = (str(row.get(k, "") or "") for k in ("kind", "scope", "basis", "entity"))
    bases = basis.split(",")
    out = []
    if scope == "management":
        return out
    if kind == "acquisition":
        # an acquisition is inventory cost: it reaches the cost of sales through the stock
        if "group" in bases or "all" in bases:
            out.append(("stack", "group"))
            out.append(("gp", "連結", "cogs_via_stock"))
        if "entity" in bases or "all" in bases:
            out.append(("stack", ent))
            out.append(("gp", ent, "cogs_via_stock"))
    if kind == "revenue" and scope in ("intercompany", "external"):
        out.append(("gp", ent, "revenue"))
        if scope == "external":
            out.append(("gp", "連結", "revenue"))
    if kind == "cogs" and scope in ("intercompany", "external"):
        if basis == "entity":
            out.append(("gp", ent, "cogs"))
        if basis == "group" and scope == "external":
            out.append(("gp", "連結", "cogs"))
    return out


def link_text(links) -> str:
    t = []
    for k in links:
        if k[0] == "stack":
            t.append(f"②{'連結' if k[1] == 'group' else k[1]}")
        else:
            t.append(f"③{k[1]} " + {"revenue": "売上", "cogs": "売上原価"}.get(k[2], "売上原価（在庫を経て）"))
    return "・".join(t)


def lot_lines_table(lines: pd.DataFrame, week_labels=None) -> pd.DataFrame:
    """⑦ all the lot's lines (main columns), with `valued` and where each line is read (`used_in`)"""
    x = _norm(lines, week_labels)
    t = x[[c for c in LINES_SHOW if c in x.columns]].copy()
    t["valued"] = _valued(x).astype(int).values
    t["used_in"] = [link_text(line_links(r)) for r in x.to_dict("records")]
    return t.reset_index(drop=True)


# ══ 段 2：条件を変えて、同じ箱を A 案・B 案で並べる（RequestLetter_CostDebugger_Slice2_Compare v0.2） ══
COND_PRICE = "price_rule"          # vc_price_rule.csv -> masters.price_rules[(edge, product, price_type)]
COND_TP = "transfer_price"         # ppc_transfer_price_rule.csv -> masters.transfer_price[(mom, product)]
COND_TARIFF = "tariff"             # ppc_tariff_rule.csv -> masters.tariff[(edge, product)]
PRICE_TYPE_LABEL = {"intercompany": "法人間の価格", "wholesale": "卸売の価格", "management": "管理上の価格"}
COND_LABEL = {COND_TP: "工場の移転価格", COND_TARIFF: "関税の税率"}
NO_CHANGE = "変えた値がありません"


def cond_label(kind: str, key: tuple) -> str:
    if kind == COND_PRICE:
        return PRICE_TYPE_LABEL.get(key[2], f"価格（{key[2]}）")
    return COND_LABEL[kind]


def _num_text(kind: str, v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    if kind == COND_TARIFF:
        return f"{float(v):g}（{float(v) * 100:g}%）"
    return f"{float(v):,.0f}" if float(v).is_integer() else f"{float(v):,}"


def lot_conditions(records, masters, lot: str) -> pd.DataFrame:
    """§0.1 the money conditions of the lot's shipment edges and product (only those keys):
    kind, key, label, value (current), currency, effective (where it acts), editable, reason.
    A price rule with different prices by week shows the range; changing it replaces every week's row."""
    s = _ships(records, lot)
    cols = ["kind", "key", "label", "target", "value", "value_text", "currency", "effective", "editable",
            "reason"]
    if s.empty:
        return pd.DataFrame(columns=cols)
    prod = str(s["product"].iloc[0])
    edges = []
    for e in s["edge"]:
        if e and e not in edges:
            edges.append(e)
    moms = []
    for n in s["phys_from"]:
        if (n, prod) in masters.transfer_price and n not in moms:
            moms.append(n)
    rows = []
    for (edge, p, ptype), prs in masters.price_rules.items():
        if p != prod or edge not in edges:
            continue
        vals = sorted({float(x[1]) for x in prs})
        ccy = prs[0][2]
        src, dst = edge.split("->", 1)
        se, de = _entity(masters, src, prod), _entity(masters, dst, prod)
        eff = (f"{edge} の売買の価格（{se} → {de} の販売価格）。{se} の売上・{de} の在庫の原価に入る"
               if ptype == "intercompany" else
               f"{edge} の外部への卸売の価格（{se} の売上）" if ptype == "wholesale" else f"{edge} の管理上の価格")
        rows.append({"kind": COND_PRICE, "key": (edge, p, ptype), "label": cond_label(COND_PRICE, (edge, p, ptype)),
                     "target": f"{edge}・{p}", "value": vals[0] if len(vals) == 1 else float("nan"),
                     "value_text": (_num_text(COND_PRICE, vals[0]) if len(vals) == 1 else
                                    f"週により違う（{vals[0]:,.0f}〜{vals[-1]:,.0f}）。変えると全部の週を置き換える"),
                     "currency": f"{ccy}／個", "effective": eff, "editable": True, "reason": ""})
    for mom in moms:
        tp = masters.transfer_price[(mom, prod)]
        cv = [e for e in edges if masters.customs_valuation.get((e, prod), {}).get("goods_value_basis")
              == "transfer_price"]
        eff = ("工場 → 倉庫の管理上の移動（V1 の見方の行）"
               + (f"と、{'・'.join(cv)} の課税価格の商品価額" if cv else "")
               + "。法人の損益・連結には、関税が 0 でなければ関税を通して効く")
        fixed = tp["method"] == "fixed"
        rows.append({"kind": COND_TP, "key": (mom, prod), "label": COND_LABEL[COND_TP], "target": f"{mom}・{prod}",
                     "value": tp["fixed_price"] if fixed else float("nan"),
                     "value_text": _num_text(COND_TP, tp["fixed_price"]) if fixed else f"method={tp['method']}",
                     "currency": f"{tp['currency']}／個", "effective": eff, "editable": fixed,
                     "reason": "" if fixed else f"method が fixed でないので変えられません（{tp['method']}）"})
    for edge in edges:
        t = masters.tariff.get((edge, prod))
        if t is None:
            continue
        rows.append({"kind": COND_TARIFF, "key": (edge, prod), "label": COND_LABEL[COND_TARIFF],
                     "target": f"{edge}・{prod}", "value": float(t["rate"]),
                     "value_text": _num_text(COND_TARIFF, t["rate"]), "currency": "0〜1",
                     "effective": f"{edge} で輸入するときの関税。在庫の原価に入り、売れた週の売上原価になる",
                     "editable": True, "reason": ""})
    return pd.DataFrame(rows, columns=cols)


def parse_condition_value(kind: str, text) -> tuple:
    """(value, error). Blank -> (None, ''): not changed. Not a number / a negative price / a tariff rate
    outside 0..1 -> (None, reason)."""
    t = "" if text is None else str(text).strip().replace(",", "")
    if t == "":
        return None, ""
    try:
        v = float(t)
    except ValueError:
        return None, "数ではありません"
    if math.isnan(v) or math.isinf(v):
        return None, "数ではありません"
    if kind == COND_TARIFF:
        if not (0.0 <= v <= 1.0):
            return None, "税率は 0〜1 で入れてください（例 0.3）"
    elif v < 0:
        return None, "負の価格は使えません"
    return v, ""


def collect_changes(conds: pd.DataFrame, texts: Dict[int, str]) -> tuple:
    """(changes, errors, message). `texts`: row position -> the entered text. A change = a value that is
    entered and differs from the current one. errors: row position -> reason (then nothing is computed)."""
    changes, errors = [], {}
    for i, r in enumerate(conds.to_dict("records")):
        txt = texts.get(i, "")
        v, err = parse_condition_value(r["kind"], txt)
        if err:
            errors[i] = err
            continue
        if v is None:
            continue
        if not r["editable"]:
            errors[i] = r["reason"]
            continue
        old = r["value"]
        if old is not None and not (isinstance(old, float) and math.isnan(old)) and abs(float(old) - v) < 1e-12:
            continue
        changes.append({"kind": r["kind"], "key": tuple(r["key"]), "old": old, "new": v,
                        "currency": r["currency"].replace("／個", "")})
    msg = "" if errors or changes else NO_CHANGE
    return changes, errors, msg


def change_text(c: dict) -> str:
    """'法人間の価格 WH_JP_Released->DC_SG・COS_Cream 5,000 → 5,500 JPY'"""
    k = c["key"]
    tgt = f"{k[0]}・{k[1]}"
    if c["kind"] == COND_TARIFF:
        return f"{cond_label(c['kind'], k)} {tgt} {_num_text(COND_TARIFF, c['old'])} → {_num_text(COND_TARIFF, c['new'])}"
    return f"{cond_label(c['kind'], k)} {tgt} {_num_text(c['kind'], c['old'])} → {_num_text(c['kind'], c['new'])} {c['currency']}"


def case_title(changes: List[dict]) -> str:
    return "A 案：今の台帳　／　B 案：" + "、".join(change_text(c) for c in changes)


def masters_with_changes(masters, changes: List[dict]):
    """a deep copy of the masters with the changed values (its price_log emptied); the original is not touched"""
    m = copy.deepcopy(masters)
    m.price_log.clear()
    for c in changes:
        k, v = tuple(c["key"]), float(c["new"])
        if c["kind"] == COND_PRICE:
            m.price_rules[k] = [(w, v, ccy) for (w, _p, ccy) in m.price_rules[k]]
        elif c["kind"] == COND_TP:
            tp = dict(m.transfer_price[k])
            if tp["method"] != "fixed":
                raise ValueError(f"transfer price {k}: method {tp['method']!r} is not fixed")
            tp["fixed_price"] = v
            m.transfer_price[k] = tp
        elif c["kind"] == COND_TARIFF:
            t = dict(m.tariff[k])
            t["rate"] = v
            m.tariff[k] = t
        else:
            raise ValueError(f"unknown condition {c['kind']!r}")
    return m


def build_case_b(res: dict, changes: List[dict], masters_b=None, fx_b=None) -> dict:
    """§0 B: the same records and FX table, its own masters / FX copies (their logs emptied, so the
    A logs never move), a new ledger with a LotLines sink and its views. No CSV is read or written.
    `masters_b` / `fx_b`: copies already made (the window makes them on the Tk thread)."""
    import time
    from wom.valuechain.ledger import Ledger
    from wom.valuechain.views import build_views, check_unrealized
    t0 = time.perf_counter()
    if masters_b is None:
        masters_b = masters_with_changes(res["masters"], changes)
    if fx_b is None:
        fx_b = copy.deepcopy(res["fx"])
        fx_b.log.clear()
    lines = LotLines()
    led = Ledger(res["records"], masters_b, fx_b, sink=lines).run()
    views = build_views(led, res["report_idx"])
    period = check_unrealized(led, views).get("period", {})
    return {"changes": list(changes), "title": case_title(changes), "masters": masters_b, "fx": fx_b,
            "ledger": led, "views": views, "lines": lines, "period": period, "plan_id": res["plan_id"],
            "seconds": time.perf_counter() - t0}


class CompareState:
    """Which B result may be shown (§0・S4). `begin` returns a token (plan ID, the A ledger, the version);
    `cancel` (元に戻す / the window closed) moves the version on. `accept` is True only when the token is
    still the current one and the plan / ledger on the screen are those of the token: a late result of an
    older plan, ledger or condition is thrown away."""

    def __init__(self, plan_id: str, res_ref):
        self.plan_id, self._res_id = plan_id, id(res_ref)
        self.version = 0
        self.running = False
        self.closed = False

    def begin(self) -> tuple:
        self.version += 1
        self.running = True
        return (self.plan_id, self._res_id, self.version)

    def cancel(self) -> None:
        self.version += 1
        self.running = False

    def close(self) -> None:
        self.closed = True
        self.cancel()

    def accept(self, token: tuple, current_plan_id: str, current_res) -> bool:
        ok = (not self.closed and token == (self.plan_id, self._res_id, self.version)
              and current_plan_id == self.plan_id and current_res is not None and id(current_res) == self._res_id)
        if token[2] == self.version:
            self.running = False
        return ok


# ── matching the A and B lines (§3.1) ─────────────────────────────────────────
KEY_COLS = ["lot_id", "src_id", "week", "entity", "node", "counterparty", "kind", "scope", "basis", "family",
            "price_type"]
NO_MATCH = "明細を一意に突き合わせられません"
UNV_DIFF = "—（未評価あり）"
TOL = 1e-6


class LineMatchError(ValueError):
    """the §3.1 key is not unique: the lines are not compared (never summed and compared)"""


def _keyed(lines: pd.DataFrame, side: str = "") -> pd.DataFrame:
    x = lines.copy()
    for c in LINE_COLS:              # a small frame (e.g. a reconciliation CSV) may lack some columns
        if c not in x.columns:
            x[c] = float("nan")
    for c in KEY_COLS:
        x[c] = x[c].astype(object).where(x[c].notna(), "").astype(str)
    dup = x.duplicated(KEY_COLS, keep=False)
    if dup.any():
        raise LineMatchError(f"{NO_MATCH}（{side} 案で、鍵が重複する行 {int(dup.sum())} 行）")
    x["amt_hq"] = pd.to_numeric(x["amt_hq"], errors="coerce")
    x["_v"] = _valued(x)
    return x


def key_duplicates(lines: pd.DataFrame) -> int:
    """the number of lines whose §3.1 key is not unique (0 = they can be matched)"""
    x = pd.DataFrame({c: (lines[c] if c in lines.columns else "") for c in KEY_COLS})
    for c in KEY_COLS:
        x[c] = x[c].fillna("").astype(str)
    return int(x.duplicated(KEY_COLS, keep=False).sum())


def _merge_ab(a: pd.DataFrame, b: pd.DataFrame, keyed: bool = False) -> pd.DataFrame:
    """outer merge on the key, with amt_a / amt_b / diff / status / changed"""
    ka, kb = (a, b) if keyed else (_keyed(a, "A"), _keyed(b, "B"))
    keep = [c for c in LINE_COLS if c not in KEY_COLS] + ["_v"]
    m = ka[KEY_COLS + keep].merge(kb[KEY_COLS + keep], on=KEY_COLS, how="outer", suffixes=("_a", "_b"),
                                  indicator=True)
    va = m["_v_a"].eq(True)
    vb = m["_v_b"].eq(True)
    aa, ab = m["amt_hq_a"], m["amt_hq_b"]
    both = m["_merge"] == "both"
    lo, ro = m["_merge"] == "left_only", m["_merge"] == "right_only"
    diff = pd.Series(float("nan"), index=m.index)
    diff[both & va & vb] = (ab - aa)[both & va & vb]
    diff[ro & vb] = ab[ro & vb]
    diff[lo & va] = -aa[lo & va]
    orig_differs = (m["amount_orig_a"].astype(str) != m["amount_orig_b"].astype(str))
    changed = (lo | ro | (both & va & vb & ((ab - aa).abs() > TOL)) | (both & (va != vb))
               | (both & ~va & ~vb & orig_differs))
    status = pd.Series("", index=m.index)
    status[both] = "差"
    status[lo] = "A だけ"
    status[ro] = "B だけ"
    unv = (both & ~(va & vb)) | (lo & ~va) | (ro & ~vb)
    m["amt_a"] = aa.where(va)
    m["amt_b"] = ab.where(vb)
    m["diff"] = diff
    m["unvalued"] = unv
    m["status"] = status
    m["changed"] = changed
    for c in ("week_index", "line_id", "note", "amount_orig", "currency_orig", "valued"):
        m[c] = m[f"{c}_b"].where(m[f"{c}_b"].notna(), m[f"{c}_a"])
    m["week_index"] = pd.to_numeric(m["week_index"], errors="coerce")
    m["feeds_pl"] = feeds_pl(m)
    return m


def feeds_pl(x: pd.DataFrame) -> pd.Series:
    """True for a line that enters an entity's or the group's P&L (§3.2): scope is not management, and
    the basis includes entity, group or all. A line of the V1 view only (basis v1, e.g. the V1 cost of
    sales at the transfer price) and a management line (even basis all) do not — the lines that
    `line_links` feeds into ② / ③."""
    b = x["basis"].fillna("").astype(str).str.split(",")
    has = b.apply(lambda xs: bool({"entity", "group", "all"} & set(xs)))
    return (x["scope"].fillna("").astype(str) != "management") & has


def diff_lines(lines_a: pd.DataFrame, lines_b: pd.DataFrame, week_labels=None) -> pd.DataFrame:
    """⑦' the lot's lines whose amount differs, or that are on one side only (matched by §3.1's key).
    Columns: week, kind, scope, basis, family, price_type, entity, counterparty, node, amt_a, amt_b, diff,
    diff_text ('—（未評価あり）' when an unvalued line is involved), status, used_in, line_id_a / _b, note.
    Raises LineMatchError when the key is not unique."""
    na, nb = _norm(lines_a, week_labels), _norm(lines_b, week_labels)
    m = _merge_ab(na, nb)
    d = m[m["changed"]].sort_values(["week_index", "line_id"]).reset_index(drop=True)
    d["diff_text"] = [UNV_DIFF if u else fmt_amount(v) for u, v in zip(d["unvalued"], d["diff"])]
    d["links"] = [line_links(r) for r in d.to_dict("records")]
    d["used_in"] = [link_text(k) for k in d["links"]]
    cols = ["week", "week_index", "kind", "scope", "basis", "family", "price_type", "entity", "counterparty",
            "node", "src_id", "amt_a", "amt_b", "diff", "diff_text", "unvalued", "status", "used_in", "links",
            "line_id_a", "line_id_b", "note"]
    return d[cols]


def _cell_diff(a, b, unv: bool):
    return float("nan") if unv else (b - a)


def compare_gross_profit(lines_a: pd.DataFrame, lines_b: pd.DataFrame, units=None, week_labels=None) -> dict:
    """③' by entity and group: revenue / cogs / gross profit of A, B and B − A (per unit when `units`).
    A difference involving an unvalued line is NaN (shown '—（未評価あり）'). The check of §3.2 of stage 1
    is applied to A and to B. Returns {rows, check_a, check_b}."""
    ga = lot_gross_profit(lines_a, units=units, week_labels=week_labels)
    gb = lot_gross_profit(lines_b, units=units, week_labels=week_labels)
    ta, tb = ga["rows"].set_index("row"), gb["rows"].set_index("row")
    order = list(ta.index) + [r for r in tb.index if r not in ta.index]
    order = [r for r in order if r != "連結"] + ["連結"]
    out = []
    for r in order:
        ra = ta.loc[r] if r in ta.index else None
        rb = tb.loc[r] if r in tb.index else None
        ua = int(ra["n_unvalued"]) if ra is not None else 0
        ub = int(rb["n_unvalued"]) if rb is not None else 0
        row = {"row": r, "kind": "group" if r == "連結" else "entity", "n_unvalued_a": ua, "n_unvalued_b": ub}
        for k in ("revenue", "cogs", "gross_profit"):
            a = float(ra[k]) if ra is not None else 0.0
            b = float(rb[k]) if rb is not None else 0.0
            row[f"{k}_a"], row[f"{k}_b"] = a, b
            row[f"{k}_d"] = _cell_diff(a, b, bool(ua or ub))
        out.append(row)
    return {"rows": pd.DataFrame(out), "check_a": ga["check"], "check_b": gb["check"]}


def compare_cost_stack(lines_a: pd.DataFrame, lines_b: pd.DataFrame, basis: str = "group",
                       entity: Optional[str] = None, show_zero: bool = False, week_labels=None):
    """②' the acquisition lines (basis, entity) of A and B matched by §3.1's key: amt_a, amt_b, diff, status.
    Rows of 0 on both sides are hidden unless show_zero; a line on one side only (e.g. a duty) is shown.
    Returns (table, summary{total_a, total_b, diff, n_unvalued_a, n_unvalued_b, text_a, text_b, text_d})."""
    na, nb = _norm(lines_a, week_labels), _norm(lines_b, week_labels)

    def pick(x):
        a = x[(x["kind"] == "acquisition") & _has_basis(x["basis"], basis)]
        return a[a["entity"] == entity] if entity else a
    pa, pb = pick(na), pick(nb)
    m = _merge_ab(pa, pb) if (len(pa) or len(pb)) else _merge_ab(na.iloc[0:0], nb.iloc[0:0])
    s = {"total_a": _amt(pa), "total_b": _amt(pb), "n_unvalued_a": _n_unv(pa), "n_unvalued_b": _n_unv(pb)}
    s["diff"] = float("nan") if (s["n_unvalued_a"] or s["n_unvalued_b"]) else s["total_b"] - s["total_a"]
    s["text_a"] = total_text(s["total_a"], s["n_unvalued_a"])
    s["text_b"] = total_text(s["total_b"], s["n_unvalued_b"])
    s["text_d"] = UNV_DIFF if math.isnan(s["diff"]) else fmt_amount(s["diff"])
    if not show_zero:
        zero = (~m["unvalued"]) & (m["amt_a"].fillna(0).abs() <= TOL) & (m["amt_b"].fillna(0).abs() <= TOL)
        m = m[~zero]
    m = m.sort_values(["week_index", "line_id"]).reset_index(drop=True)
    m["diff_text"] = [UNV_DIFF if u else fmt_amount(v) for u, v in zip(m["unvalued"], m["diff"])]
    cols = ["week", "week_index", "entity", "node", "family", "price_type", "src_id", "counterparty", "kind",
            "scope", "basis", "lot_id", "amt_a", "amt_b", "diff", "diff_text", "unvalued", "changed", "status",
            "note"]
    return m[cols], s


def compare_week_end(lines_a: pd.DataFrame, lines_b: pd.DataFrame, records, lot: str) -> pd.DataFrame:
    """④' by week: the owner's books, the group's cost and unrealized of A, B and B − A"""
    ba = lot_week_end_balances(lines_a, records, lot)
    bb = lot_week_end_balances(lines_b, records, lot)
    m = ba.merge(bb, on=["week_index", "week"], how="outer", suffixes=("_a", "_b")).sort_values("week_index")
    for k in ("entity_hq", "group_hq", "unrealized_hq"):
        unv = (m["n_unvalued_a"].fillna(0) > 0) | (m["n_unvalued_b"].fillna(0) > 0)
        m[f"{k}_d"] = (m[f"{k}_b"] - m[f"{k}_a"]).where(~unv)
    return m.reset_index(drop=True)


CUSTOMS_CMP = ["goods_value", "customs_value", "tariff_rate", "duty"]


def compare_customs(rows_a, rows_b, lot: str) -> pd.DataFrame:
    """⑥' the lot's customs value records of A and B (by shipment): goods value, customs value, rate, duty"""
    ca, cb = lot_customs(rows_a, lot), lot_customs(rows_b, lot)
    if ca.empty and cb.empty:
        return pd.DataFrame(columns=["ship_id", "edge", "goods_value_basis", "currency", "duty_week"]
                            + [f"{k}_{s}" for k in CUSTOMS_CMP for s in ("a", "b", "d")])
    keep = ["ship_id", "edge", "goods_value_basis", "currency", "duty_week"] + CUSTOMS_CMP
    m = ca[keep].merge(cb[keep], on="ship_id", how="outer", suffixes=("_a", "_b"))
    for c in ("edge", "goods_value_basis", "currency", "duty_week"):
        m[c] = m[f"{c}_b"].where(m[f"{c}_b"].notna(), m[f"{c}_a"])
    for k in CUSTOMS_CMP:
        m[f"{k}_a"] = pd.to_numeric(m[f"{k}_a"], errors="coerce")
        m[f"{k}_b"] = pd.to_numeric(m[f"{k}_b"], errors="coerce")
        m[f"{k}_d"] = m[f"{k}_b"] - m[f"{k}_a"]
    return m


MODEL_ROWS = [("消去後の利益（P0）", "profit_round2_hq"), ("消去前の利益", "profit_round1_hq"),
              ("期首の未実現利益", "unrealized_opening_hq")]


def compare_model(period_a: dict, period_b: dict) -> pd.DataFrame:
    """⑧ the whole model (report period, HQ currency): A, B, B − A"""
    rows = []
    for label, k in MODEL_ROWS:
        a, b = float(period_a.get(k, float("nan"))), float(period_b.get(k, float("nan")))
        rows.append({"row": label, "key": k, "a": a, "b": b, "d": b - a})
    return pd.DataFrame(rows)


# ── ⑨ the other lots (§3.2) ─────────────────────────────────────────────────────
AFFECT_PL = "損益に効く差"
AFFECT_CUSTOMS = "課税価格だけの差"
AFFECT_V1 = "V1 の見方だけの差"
AFFECT_KINDS = [AFFECT_PL, AFFECT_CUSTOMS, AFFECT_V1]
ALL_KINDS = "（すべて）"
AFFECT_SHOW = 300          # rows shown in ⑨ (the count is always shown in full)


def _lot_gp(x: pd.DataFrame):
    """per lot: the group gross profit; per (lot, entity): the entity gross profit (valued lines only)"""
    v = x[x["_v"]]
    ext_r = v[(v["kind"] == "revenue") & (v["scope"] == "external")].groupby("lot_id")["amt_hq"].sum()
    ext_c = v[(v["kind"] == "cogs") & (v["scope"] == "external") & (v["basis"] == "group")] \
        .groupby("lot_id")["amt_hq"].sum()
    grp = ext_r.sub(ext_c, fill_value=0.0)
    sc = v["scope"].isin(["intercompany", "external"])
    er = v[(v["kind"] == "revenue") & sc].groupby(["lot_id", "entity"])["amt_hq"].sum()
    ec = v[(v["kind"] == "cogs") & sc & (v["basis"] == "entity")].groupby(["lot_id", "entity"])["amt_hq"].sum()
    return grp, er.sub(ec, fill_value=0.0)


def _customs_frame(rows) -> pd.DataFrame:
    d = pd.DataFrame([r for r in (rows or []) if r.get("lot_id")])
    if d.empty:
        return pd.DataFrame(columns=["lot_id", "ship_id"] + CUSTOMS_CMP)
    for k in CUSTOMS_CMP:
        d[k] = pd.to_numeric(d[k], errors="coerce")
    return d[["lot_id", "ship_id"] + CUSTOMS_CMP]


def affected_lots(lines_a: "LotLines", lines_b: "LotLines", customs_a, customs_b) -> dict:
    """⑨ every lot whose lines or customs values differ between A and B, classified (§3.2):
    損益に効く差 (a changed line that enters an entity's or the group's P&L: `feeds_pl`), else
    課税価格だけの差 (a customs value record differs), else V1 の見方だけの差 (every changed line is
    scope=management or of the V1 view only). A lot with both a P&L and a
    customs difference is counted as P&L (its customs difference is in the columns).
    Returns {table, counts, total}. Raises LineMatchError when the key is not unique."""
    ka, kb = lines_a.keyed_all(), lines_b.keyed_all()
    m = _merge_ab(ka, kb, keyed=True)
    ch = m[m["changed"]]
    pl = ch[ch["feeds_pl"]].groupby("lot_id").size()
    mg = ch.groupby("lot_id").size()
    gpa, ena = _lot_gp(ka)
    gpb, enb = _lot_gp(kb)
    gpd = gpb.sub(gpa, fill_value=0.0)
    shift = enb.sub(ena, fill_value=0.0).abs().groupby(level=0).sum()
    unv_lots = set(ch[ch["unvalued"]]["lot_id"])
    ca, cb = _customs_frame(customs_a), _customs_frame(customs_b)
    cm = ca.merge(cb, on=["lot_id", "ship_id"], how="outer", suffixes=("_a", "_b"), indicator=True)
    cdiff = cm["_merge"] != "both"
    for k in CUSTOMS_CMP:
        a, b = cm[f"{k}_a"], cm[f"{k}_b"]
        cdiff |= ~(((a - b).abs() <= TOL) | (a.isna() & b.isna()))
    cm = cm[cdiff]
    cust = cm.groupby("lot_id").agg(goods_value_a=("goods_value_a", "sum"), goods_value_b=("goods_value_b", "sum"),
                                    customs_value_a=("customs_value_a", "sum"),
                                    customs_value_b=("customs_value_b", "sum"),
                                    duty_a=("duty_a", "sum"), duty_b=("duty_b", "sum"))
    lots = sorted(set(mg.index) | set(cust.index))
    rows = []
    for lot in lots:
        if lot in pl.index:
            kind = AFFECT_PL
        elif lot in cust.index:
            kind = AFFECT_CUSTOMS
        else:
            kind = AFFECT_V1
        c = cust.loc[lot] if lot in cust.index else None
        rows.append({"lot_id": lot, "kind": kind, "n_changed_lines": int(mg.get(lot, 0)),
                     "gp_group_d": float("nan") if lot in unv_lots else float(gpd.get(lot, 0.0)),
                     "gp_entity_shift": float(shift.get(lot, 0.0)),
                     "customs_diff": c is not None,
                     "goods_value_a": float(c["goods_value_a"]) if c is not None else float("nan"),
                     "goods_value_b": float(c["goods_value_b"]) if c is not None else float("nan"),
                     "customs_value_a": float(c["customs_value_a"]) if c is not None else float("nan"),
                     "customs_value_b": float(c["customs_value_b"]) if c is not None else float("nan"),
                     "duty_a": float(c["duty_a"]) if c is not None else float("nan"),
                     "duty_b": float(c["duty_b"]) if c is not None else float("nan"),
                     "unvalued": lot in unv_lots})
    t = pd.DataFrame(rows, columns=["lot_id", "kind", "n_changed_lines", "gp_group_d", "gp_entity_shift",
                                    "customs_diff", "goods_value_a", "goods_value_b", "customs_value_a",
                                    "customs_value_b", "duty_a", "duty_b", "unvalued"])
    t["customs_value_d"] = t["customs_value_b"] - t["customs_value_a"]
    order = {k: i for i, k in enumerate(AFFECT_KINDS)}
    t["_k"] = t["kind"].map(order)
    t["_s1"] = t["gp_group_d"].abs().fillna(0.0)
    t["_s2"] = t["gp_entity_shift"]
    t["_s3"] = t["customs_value_d"].abs().fillna(0.0)
    t.loc[t["kind"] == AFFECT_CUSTOMS, "_s1"] = t["_s3"]
    t.loc[t["kind"] == AFFECT_V1, "_s1"] = t["n_changed_lines"]
    t = t.sort_values(["_k", "_s1", "_s2", "lot_id"], ascending=[True, False, False, True])
    t = t.drop(columns=["_k", "_s1", "_s2", "_s3"]).reset_index(drop=True)
    counts = {k: int((t["kind"] == k).sum()) for k in AFFECT_KINDS}
    return {"table": t, "counts": counts, "total": int(len(t))}


def affected_filter(af: dict, kind: str) -> pd.DataFrame:
    """⑨ narrowed to one kind (ALL_KINDS: every kind), in the table's order"""
    t = af["table"]
    return t if kind == ALL_KINDS else t[t["kind"] == kind]


def compute_case_b(res: dict, changes: List[dict], masters_b=None, fx_b=None) -> dict:
    """what the window's thread does: build_case_b, then ⑨ (affected_lots) and the A period for ⑧.
    A key that is not unique stops only ⑨ (affected=None, affected_error = the message)."""
    import time
    from wom.valuechain.views import check_unrealized
    b = build_case_b(res, changes, masters_b, fx_b)
    t0 = time.perf_counter()
    try:
        b["affected"] = affected_lots(res["lines"], b["lines"], res["ledger"].customs_rows,
                                      b["ledger"].customs_rows)
    except LineMatchError as exc:
        b["affected"], b["affected_error"] = None, str(exc)
    b["seconds_affected"] = time.perf_counter() - t0
    b["period_a"] = check_unrealized(res["ledger"], res["views"]).get("period", {})
    return b


# ── the window ────────────────────────────────────────────────────────────────
HL_BG = "#5D4037"          # the highlight of ② / ③ and the selected row of every table (R3)
NOTICE_FG = "#FFD740"


def _fmt(x):
    return fmt_amount(x)


def _blank(v):
    return v is None or (isinstance(v, float) and math.isnan(v))


def _key_iid(r) -> str:
    return "k:" + "|".join(str(r[k]) for k in KEY_COLS if k != "lot_id")


class CostDebuggerWindow:
    """One lot of one ledger. Built from the functions above; nothing is computed here.
    `opener(lot, case_b)`: opens another lot's window through the Value Chain panel (registered there, so
    it closes with the others). `is_current()` -> (plan ID, ledger result) on the screen now: a late B
    result of another plan / ledger is thrown away. `case_b`: a B case already computed (opened from ⑨).
    `on_focus(window)`: told when the window gets the focus (the panel shows its notices in the front one)."""

    def __init__(self, parent, res: dict, lot: str, opener=None, is_current=None, case_b=None, on_focus=None):
        import tkinter as tk
        from tkinter import ttk
        from wom.gui.valuechain_panel import BG_DARK, BG_MID, FG_WHITE, FG_ACC
        self.tk, self.ttk = tk, ttk
        self._c = {"dark": BG_DARK, "mid": BG_MID, "white": FG_WHITE, "acc": FG_ACC}
        self.res, self.lot = res, lot
        self._opener, self._is_current = opener, is_current
        self.records, self.masters = res["records"], res["masters"]
        self.labels = self.records.week_labels
        self.lines = res["lines"].frame(lot)
        self.hq = self.masters.hq_currency
        self._state = CompareState(res["plan_id"], res)
        self._case_b: Optional[dict] = None
        self._cond_win = None
        self._last_texts: Dict[int, str] = {}       # the values entered last (filled in when reopened)
        self._btn_run_b = self._btn_undo = None
        self.top = top = tk.Toplevel(parent)
        top.title(f"Cost Debugger — {lot}　［計画 ID：{res['plan_id']}］")
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        self._W, self._H = min(1500, sw - 40), min(960, sh - 80)
        top.geometry(f"{self._W}x{self._H}+10+10")
        top.configure(bg=BG_DARK)
        if on_focus is not None:
            top.bind("<FocusIn>", lambda _e: on_focus(self), add="+")
        st = ttk.Style(top)
        st.map("CD.Treeview", background=[("selected", HL_BG)], foreground=[("selected", "#FFFFFF")])
        self._u = lot_units(self.records, lot)
        self._per_var = tk.StringVar(value="box")
        self._basis_var = tk.StringVar(value="連結")
        self._zero_var = tk.BooleanVar(value=False)
        self._sel_links: List[tuple] = []

        self._notice_var = tk.StringVar(value="")
        self._notice = tk.Label(top, textvariable=self._notice_var, bg="#4E342E", fg=NOTICE_FG, anchor="w",
                                font=("Segoe UI", 10, "bold"))
        head = tk.Frame(top, bg=BG_DARK)
        head.pack(fill="x", padx=8, pady=(6, 2))
        self._head = head
        u = self._u["units"]
        tk.Label(head, text=f"計画 ID：{res['plan_id']}　｜　Lot_ID：{lot}　｜　製品：{self._u['product']}"
                            f"　｜　個数：{u if u is not None else '—'}" + (f"　（{self._u['note']}）" if self._u['note'] else "")
                            + f"　｜　金額：{self.hq}",
                 bg=BG_DARK, fg="#FFD740", font=("Segoe UI", 9, "bold"), anchor="w").pack(side="left")
        # the controls on their own row (a long Lot_ID never pushes them out of the window)
        ctl = tk.Frame(top, bg=BG_DARK)
        ctl.pack(fill="x", padx=8, pady=(0, 2))
        self._btn_cmp = tk.Button(ctl, text="条件を変えて比べる", command=self._open_conditions, bg="#1565C0",
                                  fg=FG_WHITE, relief="flat", font=("Segoe UI", 9, "bold"))
        self._btn_cmp.pack(side="left", padx=(0, 10))
        for v, t in (("box", "箱 1 つ"), ("unit", "1 個あたり")):
            rb = tk.Radiobutton(ctl, text=t, value=v, variable=self._per_var, command=self._refresh_all_money,
                                bg=BG_DARK, fg=FG_WHITE, selectcolor=BG_MID, activebackground=BG_DARK,
                                font=("Segoe UI", 9))
            rb.pack(side="left")
            if v == "unit" and u is None:
                rb.configure(state="disabled")
        tk.Button(ctl, text="Lot_ID をコピー（LOVEM 用）", command=self._copy, bg=BG_MID, fg=FG_WHITE,
                  relief="flat", font=("Segoe UI", 8)).pack(side="left", padx=10)
        self._status_var = tk.StringVar(value="")
        tk.Label(ctl, textvariable=self._status_var, bg=BG_DARK, fg="#81D4FA", anchor="w",
                 font=("Segoe UI", 9, "bold")).pack(side="left", fill="x", padx=8)

        self._lf = lambda parent, text: tk.LabelFrame(parent, text=f"  {text}  ", bg=BG_MID, fg=FG_ACC,
                                                      font=("Segoe UI", 9, "bold"))
        self._nb = ttk.Notebook(top)
        self._nb.pack(fill="both", expand=True, padx=8, pady=4)
        tab_a = tk.Frame(self._nb, bg=BG_DARK)
        self._nb.add(tab_a, text="  1 箱（A 案：今の台帳）  ")
        self._tab_b = None
        pw = tk.PanedWindow(tab_a, orient="vertical", bg=BG_DARK, sashwidth=4)
        pw.pack(fill="both", expand=True)
        # ① itinerary (R2: the representative lot's 6 rows are all visible)
        f1 = self._lf(pw, "① 旅程（出荷の記録。★ は持ち主が変わる出荷、灰色は仮想の受け渡し＝金額なし）")
        pw.add(f1, height=222)
        self._t1 = self._tree(f1, [("stage", "段", 230), ("ship_week", "出る週", 80), ("arrival_week", "着く週", 80),
                                   ("from", "出した拠点", 130), ("to", "受けた拠点", 170),
                                   ("from_entity", "出した法人", 90), ("to_entity", "受けた法人", 120),
                                   ("owner_change", "持ち主", 70), ("ship_id", "出荷の識別子", 420)], height=7)
        # ② | ③④⑤⑥
        mid = tk.PanedWindow(pw, orient="horizontal", bg=BG_DARK, sashwidth=4)
        pw.add(mid, height=370)
        f2 = self._lf(mid, "② 原価の積み上がり（在庫の原価に入った取得の行、週の順）")
        mid.add(f2, width=760)
        bar = tk.Frame(f2, bg=BG_MID)
        bar.pack(fill="x")
        tk.Label(bar, text="基準:", bg=BG_MID, fg=FG_WHITE, font=("Segoe UI", 9)).pack(side="left")
        self._ents = [e for e in _entities_of(_norm(self.lines, self.labels))] if len(self.lines) else []
        cb = ttk.Combobox(bar, textvariable=self._basis_var, values=["連結"] + self._ents, width=14, state="readonly")
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda _e: self._fill_stack())
        tk.Checkbutton(bar, text="0 の行も出す", variable=self._zero_var, command=self._fill_stack, bg=BG_MID,
                       fg=FG_WHITE, selectcolor=BG_DARK, activebackground=BG_MID,
                       font=("Segoe UI", 9)).pack(side="left", padx=6)
        self._t2 = self._tree(f2, [("week", "週", 76), ("entity", "法人", 60), ("node", "ノード", 120),
                                   ("family", "費目", 110), ("price_type", "価格の種類", 120),
                                   ("orig", "現地通貨の金額", 110), ("amt", f"円（{self.hq}）", 90),
                                   ("note", "根拠の文", 300)], height=10)
        self._sum2 = tk.StringVar()
        tk.Label(f2, textvariable=self._sum2, bg=BG_MID, fg="#69F0AE", anchor="w",
                 font=("Segoe UI", 9, "bold")).pack(fill="x")
        right = tk.Frame(mid, bg=BG_DARK)
        mid.add(right)
        f3 = self._lf(right, "③ 粗利益（法人の帳簿／連結）")
        f3.pack(fill="x")
        self._t3 = self._tree(f3, [("row", "", 80), ("revenue", "売上", 110), ("cogs", "売上原価", 110),
                                   ("gp", "粗利益", 110), ("unv", "未評価", 60)], height=4)
        self._chk3 = tk.StringVar()
        tk.Label(f3, textvariable=self._chk3, bg=BG_MID, fg="#FFD740", anchor="w", justify="left",
                 wraplength=640, font=("Segoe UI", 9)).pack(fill="x")
        f4 = self._lf(right, "④ 週末の残高（法人の帳簿／グループ／未実現）")
        f4.pack(fill="x")
        self._t4 = self._tree(f4, [("week", "週", 76), ("where", "場所", 200), ("owner", "持ち主", 60),
                                   ("ent", "法人の帳簿", 95), ("grp", "グループ", 95), ("un", "未実現（差）", 95)],
                              height=6)
        f5 = self._lf(right, "⑤ 試算の損益（連結）")
        f5.pack(fill="x")
        self._txt5 = tk.StringVar()
        tk.Label(f5, textvariable=self._txt5, bg=BG_MID, fg=FG_WHITE, anchor="w", justify="left",
                 wraplength=640, font=("Segoe UI", 9)).pack(fill="x")
        self._cust = lot_customs(res["ledger"].customs_rows, lot)
        if len(self._cust):
            f6 = self._lf(right, "⑥ 課税価格")
            f6.pack(fill="x")
            self._t6 = self._tree(f6, [(c, c, 90) for c in CUSTOMS_SHOW if c != "ship_id"], height=2)
        # ⑦ lines (amounts are those of one box even in the per-unit view)
        f7 = self._lf(pw, "⑦ 明細（金額は箱 1 つ。行を選ぶと、②・③ の該当の行を強調。赤は未評価）")
        pw.add(f7, height=240)
        self._cols7 = [c for c in LINES_SHOW if c != "note"] + ["used_in", "note"]
        self._t7 = self._tree(f7, [(c, "読まれる所" if c == "used_in" else c, 80) for c in self._cols7], height=8)
        self._t7.column("note", width=300)
        self._t7.column("basis", width=110)
        self._sel7 = tk.StringVar(value="")
        tk.Label(f7, textvariable=self._sel7, bg=BG_MID, fg="#FFE082", anchor="w", justify="left",
                 wraplength=1400, font=("Segoe UI", 9)).pack(fill="x")
        self._t7.bind("<<TreeviewSelect>>", self._on_line)
        for t in (self._t2, self._t3, self._t7):
            t.tag_configure("hl", background=HL_BG)
            t.tag_configure("unv", foreground="#FF8A80")
        self._t1.tag_configure("virtual", foreground="#78909C")
        self._t1.tag_configure("change", foreground="#FFD740")
        self._fill_static()
        self._refresh_money()
        if case_b is not None:
            self._show_b(case_b)

    # ── widgets ──
    def _tree(self, parent, cols, height=6):
        ttk = self.ttk
        fr = self.tk.Frame(parent)
        fr.pack(fill="both", expand=True)
        tv = ttk.Treeview(fr, columns=[c for c, _, _ in cols], show="headings", height=height, style="CD.Treeview")
        for c, h, w in cols:
            tv.heading(c, text=h)
            tv.column(c, width=w, anchor="w" if w >= 120 or c in ("week", "row", "where") else "e", stretch=False)
        vsb = ttk.Scrollbar(fr, orient="vertical", command=tv.yview)
        hsb = ttk.Scrollbar(fr, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        hsb.pack(side="bottom", fill="x")
        vsb.pack(side="right", fill="y")
        tv.pack(side="left", fill="both", expand=True)
        return tv

    def _fit_column(self, tv, col, texts, minimum=80, maximum=900):
        """R4: a column as wide as its longest text (the full text of a selected row is also shown below)"""
        from tkinter import font as tkfont
        try:
            f = tkfont.nametofont("TkDefaultFont")
            w = max([f.measure(str(t)) for t in texts] + [minimum - 16]) + 16
        except Exception:
            w = minimum
        tv.column(col, width=max(minimum, min(maximum, w)))

    def _copy(self):
        self.top.clipboard_clear()
        self.top.clipboard_append(self.lot)

    def _div(self):
        u = self._u["units"]
        return float(u) if (self._per_var.get() == "unit" and u) else 1.0

    def _f(self, v):
        """an amount already divided by _div(): the per-unit format when the per-unit view is on (R1)"""
        return fmt_amount(v, self._div() != 1.0)

    def show_notice(self, text: str) -> None:
        """R6: a message at the top of the window (empty: hidden)"""
        self._notice_var.set(text)
        if text:
            self._notice.pack(fill="x", padx=8, pady=(4, 0), before=self._head)
        else:
            self._notice.pack_forget()

    # ── fill ──
    def _fill_static(self):
        it = lot_itinerary(self.records, self.masters, self.lot)
        for r in it.to_dict("records"):
            tag = "virtual" if r["virtual"] else ("change" if r["owner_change"] == "法人間" else "")
            self._t1.insert("", "end", values=[r["stage"], r["ship_week"], r["arrival_week"], r["from"], r["to"],
                                               r["from_entity"], r["to_entity"],
                                               ("★ " + r["owner_change"]) if r["owner_change"] == "法人間"
                                               else r["owner_change"],
                                               r["ship_id"]], tags=(tag,) if tag else ())
        lt = lot_lines_table(self.lines, self.labels)
        self._lines_tab = lt
        for i, r in enumerate(lt.to_dict("records")):
            vals = [("" if _blank(v) else (_fmt(v) if c == "amt_hq" else v))
                    for c, v in ((c, r.get(c)) for c in self._cols7)]
            self._t7.insert("", "end", iid=str(i), values=vals, tags=("unv",) if not r["valued"] else ())
        self._fit_column(self._t7, "used_in", ["読まれる所"] + (list(lt["used_in"]) if len(lt) else []))
        if len(self._cust):
            for r in self._cust.itertuples(index=False):
                self._t6.insert("", "end", values=[getattr(r, c) for c in CUSTOMS_SHOW if c != "ship_id"])

    def _refresh_all_money(self):
        self._refresh_money()
        if self._case_b is not None:
            self._fill_b_money()

    def _refresh_money(self):
        d = self._div()
        f = self._f
        self._fill_stack()
        bal = lot_week_end_balances(self.lines, self.records, self.lot)
        last_un = float(bal["unrealized_hq"].iloc[-1]) if len(bal) else None
        gp = lot_gross_profit(self.lines, units=d if d != 1.0 else None, week_labels=self.labels,
                              unrealized=last_un)
        self._t3.delete(*self._t3.get_children())
        for r in gp["rows"].itertuples():
            tag = ("unv",) if r.n_unvalued else ()
            pre = SUBTOTAL + " " if r.n_unvalued else ""
            self._t3.insert("", "end", iid=f"gp:{r.row}", values=[r.row, pre + f(r.revenue), pre + f(r.cogs),
                                                                  pre + f(r.gross_profit), r.n_unvalued or ""],
                            tags=tag)
        self._chk3.set(gp["check"]["text"])
        self._t4.delete(*self._t4.get_children())
        for r in bal.itertuples():
            where = r.location + ("（輸送中）" if r.location_kind == "transit" else "")
            pre = SUBTOTAL + " " if r.n_unvalued else ""
            self._t4.insert("", "end", values=[r.week, where, r.owner, pre + f(r.entity_hq / d),
                                               pre + f(r.group_hq / d), pre + f(r.unrealized_hq / d)])
        pl = lot_trial_pl(self.lines, self.labels)
        if pl["status"] == "unsold":
            self._txt5.set(f"{pl['text']}。それまでの費用の累計 "
                           f"{total_text(pl['costs_to_date'] / d, pl['n_unvalued'], f)}"
                           f"（グループの在庫原価 {f(pl['inventory_cost_group'] / d)}・費用 {f(pl['expenses'] / d)}）")
        else:
            self._txt5.set(f"販売の週（{pl['sale_week']}）の試算損益 "
                           f"{total_text(pl['sale_week_pl'] / d, pl['n_unvalued_sale_week'], f)}"
                           f"　｜　箱の一生の試算損益 {total_text(pl['life_pl'] / d, pl['n_unvalued'], f)}"
                           f"（期間費用を含む費用の合計 {f(pl['expenses'] / d)}）")
        self._apply_highlight()

    def _fill_stack(self):
        d = self._div()
        b = self._basis_var.get()
        basis, ent = ("group", None) if b == "連結" else ("entity", b)
        t, s = cost_stack(self.lines, basis, ent, show_zero=self._zero_var.get(), week_labels=self.labels)
        self._stack_key = "group" if ent is None else ent
        self._t2.delete(*self._t2.get_children())
        for r in t.itertuples():
            orig = r.amount_orig
            try:
                orig = f"{float(orig) / d:,.2f} {r.currency_orig}"
            except (TypeError, ValueError):
                orig = f"{orig} {r.currency_orig}"
            self._t2.insert("", "end", iid=f"l:{int(r.line_id)}",
                            values=[r.week, r.entity, r.node, r.family, r.price_type, orig,
                                    self._f(r.amt_hq / d) if r.valued else "未評価", r.note],
                            tags=("unv",) if not r.valued else ())
        self._sum2.set(f"計（{b}）：{total_text(s['total'] / d, s['n_unvalued'], self._f)}")
        self._apply_highlight()

    # ── highlight ──
    def _on_line(self, _e=None):
        sel = self._t7.selection()
        if not sel:
            self._sel_links, self._sel_line = [], None
            self._sel7.set("")
        else:
            r = self._lines_tab.iloc[int(sel[0])].to_dict()
            self._sel_links, self._sel_line = line_links(r), int(r["line_id"])
            self._sel7.set(f"選んだ行（line_id {int(r['line_id'])}）　読まれる所："
                           f"{r.get('used_in') or '（②・③ には入らない）'}　｜　{r.get('note') or ''}")
        self._apply_highlight()

    def _apply_highlight(self):
        links = getattr(self, "_sel_links", [])
        line = getattr(self, "_sel_line", None)
        for iid in self._t2.get_children():
            tags = [t for t in self._t2.item(iid, "tags") if t != "hl"]
            if line is not None and iid == f"l:{line}" and ("stack", self._stack_key) in links:
                tags.append("hl")
            self._t2.item(iid, tags=tags)
        rows = {k[1] for k in links if k[0] == "gp"}
        for iid in self._t3.get_children():
            tags = [t for t in self._t3.item(iid, "tags") if t != "hl"]
            if iid.split(":", 1)[1] in rows:
                tags.append("hl")
            self._t3.item(iid, tags=tags)

    # ── 段 2：条件を変える ──
    def _open_conditions(self):
        tk = self.tk
        c = self._c
        if self._cond_win is not None:
            try:
                if self._cond_win.winfo_exists():
                    self._cond_win.lift()
                    return
            except Exception:
                pass
        self._conds = lot_conditions(self.records, self.masters, self.lot)
        w = self._cond_win = tk.Toplevel(self.top)
        w.title(f"条件を変えて比べる — {self.lot}")
        w.configure(bg=c["dark"])
        tk.Label(w, text="この箱に効いている金額の条件（計画はそのまま、台帳だけを作り直します。値を入れた行だけを変えます）",
                 bg=c["dark"], fg=c["white"], font=("Segoe UI", 9, "bold"), anchor="w").grid(
            row=0, column=0, columnspan=7, sticky="w", padx=8, pady=(6, 4))
        for j, h in enumerate(("条件", "区間・ノード／製品", "今の値", "単位", "B 案の値", "", "この値が効く所")):
            tk.Label(w, text=h, bg=c["dark"], fg=c["acc"], font=("Segoe UI", 9, "bold")).grid(
                row=1, column=j, sticky="w", padx=4)
        self._cond_entries, self._cond_errs = {}, {}
        for i, r in enumerate(self._conds.to_dict("records")):
            rr = i + 2
            for j, (txt, fg, anchor) in enumerate(((r["label"], "#FFD740", "w"), (r["target"], c["white"], "w"),
                                                   (r["value_text"], c["white"], "e"),
                                                   (r["currency"], "#90A4AE", "w"))):
                tk.Label(w, text=txt, bg=c["dark"], fg=fg, font=("Segoe UI", 9)).grid(row=rr, column=j,
                                                                                    sticky=anchor, padx=4)
            e = tk.Entry(w, width=10, font=("Segoe UI", 9), bg="#ECEFF1", fg="#000000", relief="solid", bd=1)
            e.grid(row=rr, column=4, padx=4, pady=1)
            if self._last_texts.get(i):
                e.insert(0, self._last_texts[i])
            if not r["editable"]:
                e.configure(state="disabled")
            self._cond_entries[i] = e
            ev = tk.StringVar(value=r["reason"])
            self._cond_errs[i] = ev
            tk.Label(w, textvariable=ev, bg=c["dark"], fg="#FF8A80", font=("Segoe UI", 9)).grid(
                row=rr, column=5, sticky="w", padx=4)
            tk.Label(w, text=r["effective"], bg=c["dark"], fg="#B0BEC5", font=("Segoe UI", 8), wraplength=560,
                     justify="left").grid(row=rr, column=6, sticky="w", padx=4, pady=1)
        n = len(self._conds) + 2
        bar = tk.Frame(w, bg=c["dark"])
        bar.grid(row=n, column=0, columnspan=7, sticky="we", padx=8, pady=6)
        self._btn_run_b = tk.Button(bar, text="B 案を計算", command=self._run_b, bg="#1565C0", fg=c["white"],
                                    relief="flat", font=("Segoe UI", 9, "bold"))
        self._btn_run_b.pack(side="left")
        tk.Button(bar, text="閉じる", command=w.destroy, bg=c["mid"], fg=c["white"], relief="flat",
                  font=("Segoe UI", 9)).pack(side="left", padx=6)
        self._cond_msg = tk.StringVar(value="")
        tk.Label(bar, textvariable=self._cond_msg, bg=c["dark"], fg="#FFD740", font=("Segoe UI", 9)).pack(
            side="left", padx=8)
        if self._state.running:
            self._btn_run_b.configure(state="disabled")

    def _run_b(self):
        texts = {i: e.get() for i, e in self._cond_entries.items() if str(e.cget("state")) != "disabled"}
        self._last_texts = dict(texts)
        changes, errors, msg = collect_changes(self._conds, texts)
        for i, ev in self._cond_errs.items():
            ev.set(errors.get(i, self._conds.iloc[i]["reason"]))
        if errors:
            self._cond_msg.set("入力を直してください（理由は各行の横）")
            return
        if msg:
            self._cond_msg.set(msg)
            return
        self._cond_msg.set("")
        self.start_b(changes)

    def start_b(self, changes: List[dict]) -> tuple:
        """compute B in a thread (buttons off meanwhile); the result is shown only if still current"""
        import threading
        token = self._state.begin()
        masters_b = masters_with_changes(self.masters, changes)      # copies made on the Tk thread
        fx_b = copy.deepcopy(self.res["fx"])
        fx_b.log.clear()
        self._set_busy(True, "B 案の台帳を作成中…（計画はそのまま。台帳だけを作り直しています）")
        res = self.res
        box: dict = {}

        def work():                                  # no Tk call here: the Tk thread polls `box`
            try:
                box["result"] = (compute_case_b(res, changes, masters_b, fx_b), None)
            except Exception as exc:                 # shown, not swallowed
                import traceback
                box["result"] = (None, f"{exc}\n{traceback.format_exc()[-1200:]}")
        threading.Thread(target=work, daemon=True).start()
        self._poll_b(token, box)
        return token

    def _poll_b(self, token: tuple, box: dict):
        if "result" in box:
            self.receive_b(token, *box["result"])
            return
        if self.exists():                            # a closed window stops polling: the result is dropped
            self.top.after(150, lambda: self._poll_b(token, box))

    def receive_b(self, token: tuple, b: Optional[dict], err: Optional[str]) -> bool:
        """the B result back on the Tk thread: shown only when its plan, ledger and version are current"""
        plan, cur = self._is_current() if self._is_current else (self.res["plan_id"], self.res)
        if not self._state.accept(token, plan, cur):
            print(f"[CostDebugger] a late B result was dropped ({token})")
            if not self._state.running and self.exists():
                self._set_busy(False, "")
            return False
        self._set_busy(False, "")
        if err is not None:
            self._status_var.set(f"B 案を作れませんでした：{err.splitlines()[0]}")
            print(f"[CostDebugger] B failed:\n{err}")
            return False
        self._show_b(b)
        return True

    def _set_busy(self, busy: bool, text: str):
        if not self.exists():
            return
        st = "disabled" if busy else "normal"
        for btn in (self._btn_cmp, self._btn_run_b):
            if btn is not None:
                try:
                    btn.configure(state=st)
                except Exception:
                    pass
        self._status_var.set(text)

    def undo_b(self):
        """元に戻す: the B case is dropped (a B still being computed is dropped when it returns)"""
        self._state.cancel()
        self._case_b = None
        if self._tab_b is not None:
            try:
                self._nb.forget(self._tab_b)
                self._tab_b.destroy()
            except Exception:
                pass
            self._tab_b = None
        self._set_busy(False, "")

    # ── 段 2：比べる表示 ──
    def _show_b(self, b: dict):
        tk, ttk, c = self.tk, self.ttk, self._c
        if self._tab_b is not None:
            self._nb.forget(self._tab_b)
            self._tab_b.destroy()
        self._case_b = b
        self.lines_b = b["lines"].frame(self.lot)
        tab = self._tab_b = tk.Frame(self._nb, bg=c["dark"])
        self._nb.add(tab, text="  A・B の比較  ")
        top = tk.Frame(tab, bg=c["dark"])
        top.pack(fill="x", pady=(4, 2))
        tk.Label(top, text=b["title"], bg=c["dark"], fg="#FFD740", font=("Segoe UI", 10, "bold"), anchor="w",
                 justify="left", wraplength=1150).pack(side="left", padx=4)
        self._btn_undo = tk.Button(top, text="元に戻す", command=self.undo_b, bg="#B71C1C", fg=c["white"],
                                   relief="flat", font=("Segoe UI", 9, "bold"))
        self._btn_undo.pack(side="right", padx=4)
        tk.Label(top, text=f"B 案の台帳 {b.get('seconds', 0):.1f} 秒"
                           + (f"・ほかの箱 {b['seconds_affected']:.1f} 秒" if "seconds_affected" in b else ""),
                 bg=c["dark"], fg="#90A4AE", font=("Segoe UI", 8)).pack(side="right", padx=6)
        self._match_err = ""
        try:
            self._diff7 = diff_lines(self.lines, self.lines_b, self.labels)
        except LineMatchError as exc:
            self._diff7, self._match_err = None, str(exc)
        pw = tk.PanedWindow(tab, orient="vertical", bg=c["dark"], sashwidth=4)
        pw.pack(fill="both", expand=True)
        r1 = tk.PanedWindow(pw, orient="horizontal", bg=c["dark"], sashwidth=4)
        left = int(self._W * 0.6)
        right = max(300, self._W - left - 30)
        pw.add(r1, height=160)
        f3 = self._lf(r1, "③' 粗利益の比較（A・B・差 B − A）")
        self._fix_width(f3, left)
        r1.add(f3, width=left)
        self._b3 = self._tree(f3, [("row", "", 50), ("ra", "売上 A", 82), ("rb", "売上 B", 82), ("rd", "差", 72),
                                   ("ca", "売上原価 A", 82), ("cb", "売上原価 B", 82), ("cd", "差", 72),
                                   ("ga", "粗利益 A", 82), ("gb", "粗利益 B", 82), ("gd", "差", 72)], height=3)
        self._b3chk = tk.StringVar()
        tk.Label(f3, textvariable=self._b3chk, bg=c["mid"], fg="#FFD740", anchor="w", justify="left",
                 wraplength=860, font=("Segoe UI", 9)).pack(fill="x")
        f8 = self._lf(r1, "⑧ モデル全体（報告の期間）")
        self._fix_width(f8, right)
        r1.add(f8, minsize=200)
        self._b8 = self._tree(f8, [("row", "", 140), ("a", "A", 100), ("b", "B", 100), ("d", "差", 90)], height=3)
        md = compare_model(b.get("period_a", {}), b.get("period", {}))
        for r in md.itertuples():
            self._b8.insert("", "end", values=[r.row, _fmt(r.a), _fmt(r.b), _fmt(r.d)])
        cu = compare_customs(self.res["ledger"].customs_rows, b["ledger"].customs_rows, self.lot)
        if len(cu):
            f6 = self._lf(pw, "⑥' 課税価格の比較（箱 1 つ）")
            pw.add(f6, height=80)
            t6 = self._tree(f6, [("ship", "区間", 190), ("basis", "商品価額の根拠", 120), ("gva", "商品価額 A", 90),
                                 ("gvb", "B", 90), ("cva", "課税価格 A", 90), ("cvb", "B", 90),
                                 ("tra", "税率 A", 60), ("trb", "B", 60), ("dua", "関税 A", 80), ("dub", "B", 80),
                                 ("dud", "差", 80), ("wk", "関税の週", 80), ("ccy", "通貨", 50)], height=2)
            for r in cu.to_dict("records"):
                t6.insert("", "end", values=[r["edge"], r["goods_value_basis"], _fmt(r["goods_value_a"]),
                                             _fmt(r["goods_value_b"]), _fmt(r["customs_value_a"]),
                                             _fmt(r["customs_value_b"]), f"{r['tariff_rate_a']:g}",
                                             f"{r['tariff_rate_b']:g}", _fmt(r["duty_a"]), _fmt(r["duty_b"]),
                                             _fmt(r["duty_d"]), r["duty_week"], r["currency"]])
        r2 = tk.PanedWindow(pw, orient="horizontal", bg=c["dark"], sashwidth=4)
        pw.add(r2, height=200)
        f2 = self._lf(r2, "②' 原価の積み上がりの比較")
        self._fix_width(f2, left)
        r2.add(f2, width=left)
        bar = tk.Frame(f2, bg=c["mid"])
        bar.pack(fill="x")
        tk.Label(bar, text="基準:", bg=c["mid"], fg=c["white"], font=("Segoe UI", 9)).pack(side="left")
        self._bbasis = tk.StringVar(value="連結")
        ents = list(dict.fromkeys(self._ents + (_entities_of(_norm(self.lines_b, self.labels))
                                                if len(self.lines_b) else [])))
        cb = ttk.Combobox(bar, textvariable=self._bbasis, values=["連結"] + ents, width=14, state="readonly")
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda _e: self._fill_b_stack())
        self._b2 = self._tree(f2, [("week", "週", 76), ("entity", "法人", 50), ("node", "ノード", 110),
                                   ("family", "費目", 100), ("price_type", "価格の種類", 100), ("a", "A", 85),
                                   ("b", "B", 85), ("d", "差", 80), ("st", "", 55), ("note", "根拠の文", 300)],
                              height=6)
        self._b2sum = tk.StringVar()
        tk.Label(f2, textvariable=self._b2sum, bg=c["mid"], fg="#69F0AE", anchor="w",
                 font=("Segoe UI", 9, "bold")).pack(fill="x")
        f4 = self._lf(r2, "④' 週末の残高の比較（法人の帳簿／グループ／未実現）")
        self._fix_width(f4, right)
        r2.add(f4, minsize=200)
        self._b4 = self._tree(f4, [("week", "週", 76), ("own", "持ち主", 70), ("ea", "法人 A", 80),
                                   ("eb", "法人 B", 80), ("ga", "グループ A", 80), ("gb", "グループ B", 80),
                                   ("ua", "未実現 A", 80), ("ub", "未実現 B", 80), ("ud", "差", 75)], height=6)
        r3 = tk.PanedWindow(pw, orient="horizontal", bg=c["dark"], sashwidth=4)
        pw.add(r3, height=230)
        f7 = self._lf(r3, "⑦' 差のある明細（金額は箱 1 つ。行を選ぶと ②'・③' の該当を強調）")
        self._fix_width(f7, left)
        r3.add(f7, width=left)
        self._b7 = self._tree(f7, [("week", "週", 76), ("kind", "kind", 80), ("scope", "scope", 85),
                                   ("basis", "basis", 100), ("family", "family", 75), ("entity", "法人", 50),
                                   ("node", "ノード", 110), ("a", "A", 85), ("b", "B", 85), ("d", "差", 85),
                                   ("st", "", 55), ("used_in", "読まれる所", 200), ("note", "根拠の文", 300)],
                              height=7)
        self._b7sel = tk.StringVar(value=self._match_err)
        tk.Label(f7, textvariable=self._b7sel, bg=c["mid"], fg="#FFE082", anchor="w", justify="left",
                 wraplength=860, font=("Segoe UI", 9)).pack(fill="x")
        self._b7.bind("<<TreeviewSelect>>", self._on_b_line)
        if self._diff7 is not None:
            for i, r in enumerate(self._diff7.to_dict("records")):
                self._b7.insert("", "end", iid=str(i), values=[
                    r["week"], r["kind"], r["scope"], r["basis"], r["family"], r["entity"], r["node"],
                    _fmt(r["amt_a"]) if not _blank(r["amt_a"]) else ("—" if r["status"] == "B だけ" else "未評価"),
                    _fmt(r["amt_b"]) if not _blank(r["amt_b"]) else ("—" if r["status"] == "A だけ" else "未評価"),
                    r["diff_text"], r["status"], r["used_in"], r["note"]],
                    tags=("unv",) if r["unvalued"] else ())
            self._fit_column(self._b7, "used_in", ["読まれる所"] + list(self._diff7["used_in"]), minimum=120)
            if not len(self._diff7):
                self._b7sel.set("この箱の明細に差はありません")
        f9 = self._lf(r3, "⑨ 副作用（ほかの箱）")
        self._fix_width(f9, right)
        r3.add(f9, minsize=200)
        self._fill_b9_frame(f9, b)
        for t in (self._b2, self._b3, self._b7):
            t.tag_configure("hl", background=HL_BG)
            t.tag_configure("unv", foreground="#FF8A80")
        self._b_links, self._b_key = [], None
        self._fill_b_money()
        self._nb.select(tab)
        # the panes ask for their tables' full width; place the sashes once the tab is drawn
        self.top.after(200, lambda: self._place_sashes((r1, r2, r3), left))
        if self._cond_win is not None:               # the comparison is in front (reopen to change again)
            try:
                self._cond_win.destroy()
            except Exception:
                pass
            self._cond_win = None

    @staticmethod
    def _fix_width(frame, width):
        """the pane asks for this width, not its table's full width (the table scrolls)"""
        frame.configure(width=width, height=40)
        frame.pack_propagate(False)

    def _place_sashes(self, rows, left):
        try:
            self.top.update_idletasks()
        except Exception:
            return
        for r in rows:
            try:
                r.sash_place(0, left, 1)
            except Exception:
                pass

    def _fill_b9_frame(self, f9, b):
        tk, ttk, c = self.tk, self.ttk, self._c
        af = b.get("affected")
        bar = tk.Frame(f9, bg=c["mid"])
        bar.pack(fill="x")
        if af is None:
            tk.Label(bar, text=b.get("affected_error", NO_MATCH), bg=c["mid"], fg="#FF8A80",
                     font=("Segoe UI", 9)).pack(side="left")
            return
        cnt = af["counts"]
        tk.Label(bar, text=f"差のある Lot 合計 {af['total']:,}　（"
                           + "・".join(f"{k} {cnt[k]:,}" for k in AFFECT_KINDS) + "）",
                 bg=c["mid"], fg="#FFD740", font=("Segoe UI", 9, "bold")).pack(side="left")
        bar2 = tk.Frame(f9, bg=c["mid"])
        bar2.pack(fill="x")
        tk.Label(bar2, text="種類:", bg=c["mid"], fg=c["white"], font=("Segoe UI", 9)).pack(side="left")
        self._b9kind = tk.StringVar(value=ALL_KINDS)
        cb = ttk.Combobox(bar2, textvariable=self._b9kind, values=[ALL_KINDS] + AFFECT_KINDS, width=18,
                          state="readonly")
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda _e: self._fill_b9())
        tk.Button(bar2, text="選んだ Lot を開く（同じ A・B で）", command=self._open_b9, bg=c["dark"], fg="#69F0AE",
                  relief="flat", font=("Segoe UI", 8)).pack(side="left", padx=6)
        self._b9n = tk.StringVar()
        tk.Label(bar2, textvariable=self._b9n, bg=c["mid"], fg="#90A4AE", font=("Segoe UI", 8)).pack(side="left")
        self._b9 = self._tree(f9, [("lot", "Lot_ID", 270), ("kind", "種類", 110), ("gp", "連結の粗利益の差", 105),
                                   ("sh", "法人の粗利益の動き", 110), ("cv", "課税価格 A → B", 150),
                                   ("du", "関税 A → B", 120), ("n", "差の行", 50)], height=7)
        self._b9.bind("<Double-1>", lambda _e: self._open_b9())
        self._fill_b9()

    def _fill_b9(self):
        af = self._case_b.get("affected") if self._case_b else None
        if af is None:
            return
        t = affected_filter(af, self._b9kind.get())
        self._b9.delete(*self._b9.get_children())
        for r in t.head(AFFECT_SHOW).to_dict("records"):
            cv = f"{_fmt(r['customs_value_a'])} → {_fmt(r['customs_value_b'])}" if r["customs_diff"] else ""
            du = f"{_fmt(r['duty_a'])} → {_fmt(r['duty_b'])}" if r["customs_diff"] else ""
            self._b9.insert("", "end", iid=r["lot_id"], values=[
                r["lot_id"], r["kind"], UNV_DIFF if r["unvalued"] else _fmt(r["gp_group_d"]),
                _fmt(r["gp_entity_shift"]), cv, du, r["n_changed_lines"]])
        self._b9n.set(f"{len(t):,} 件" + (f"（上位 {AFFECT_SHOW} 件を表示）" if len(t) > AFFECT_SHOW else ""))

    def _open_b9(self):
        sel = self._b9.selection() if getattr(self, "_b9", None) is not None else ()
        if not sel or self._opener is None:
            return
        lot = sel[0]
        if lot == self.lot:
            self._nb.select(self._tab_b)
            return
        self._opener(lot, self._case_b)

    def _fill_b_money(self):
        if self._case_b is None or self._tab_b is None:
            return
        d = self._div()
        f = self._f
        g = compare_gross_profit(self.lines, self.lines_b, units=d if d != 1.0 else None, week_labels=self.labels)
        self._b3.delete(*self._b3.get_children())
        for r in g["rows"].to_dict("records"):
            unv = bool(r["n_unvalued_a"] or r["n_unvalued_b"])

            def dd(v, unv=unv):
                return UNV_DIFF if unv else f(v)
            self._b3.insert("", "end", iid=f"gp:{r['row']}", values=[
                r["row"], f(r["revenue_a"]), f(r["revenue_b"]), dd(r["revenue_d"]), f(r["cogs_a"]), f(r["cogs_b"]),
                dd(r["cogs_d"]), f(r["gross_profit_a"]), f(r["gross_profit_b"]), dd(r["gross_profit_d"])],
                tags=("unv",) if unv else ())
        self._b3chk.set(f"A：{g['check_a']['text']}　｜　B：{g['check_b']['text']}")
        self._b4.delete(*self._b4.get_children())
        w = compare_week_end(self.lines, self.lines_b, self.records, self.lot)
        for r in w.to_dict("records"):
            def q(v):
                return "—" if _blank(v) else f(v / d)
            own = r.get("owner_a") or ""
            if (r.get("owner_b") or "") != own:
                own = f"{own}／{r.get('owner_b') or ''}"
            self._b4.insert("", "end", values=[r["week"], own, q(r["entity_hq_a"]), q(r["entity_hq_b"]),
                                               q(r["group_hq_a"]), q(r["group_hq_b"]), q(r["unrealized_hq_a"]),
                                               q(r["unrealized_hq_b"]),
                                               UNV_DIFF if _blank(r["unrealized_hq_d"]) else q(r["unrealized_hq_d"])])
        self._fill_b_stack()

    def _fill_b_stack(self):
        if self._case_b is None or self._tab_b is None:
            return
        d = self._div()
        f = self._f
        b = self._bbasis.get()
        basis, ent = ("group", None) if b == "連結" else ("entity", b)
        self._bstack_key = "group" if ent is None else ent
        self._b2.delete(*self._b2.get_children())
        try:
            t, s = compare_cost_stack(self.lines, self.lines_b, basis, ent, week_labels=self.labels)
        except LineMatchError as exc:
            self._b2sum.set(str(exc))
            return
        for r in t.to_dict("records"):
            dtxt = r["diff_text"] if r["unvalued"] else ("" if _blank(r["diff"]) else f(r["diff"] / d))
            self._b2.insert("", "end", iid=_key_iid(r), values=[
                r["week"], r["entity"], r["node"], r["family"], r["price_type"],
                "—" if _blank(r["amt_a"]) else f(r["amt_a"] / d), "—" if _blank(r["amt_b"]) else f(r["amt_b"] / d),
                dtxt, r["status"] if r["changed"] else "", r["note"]], tags=("unv",) if r["unvalued"] else ())
        sd = s["text_d"] if _blank(s["diff"]) else f(s["diff"] / d)
        self._b2sum.set(f"計（{b}）　A {total_text(s['total_a'] / d, s['n_unvalued_a'], f)}"
                        f"　→　B {total_text(s['total_b'] / d, s['n_unvalued_b'], f)}　差 {sd}")
        self._apply_b_highlight()

    def _on_b_line(self, _e=None):
        sel = self._b7.selection()
        if not sel or self._diff7 is None:
            self._b_links, self._b_key = [], None
        else:
            r = self._diff7.iloc[int(sel[0])].to_dict()
            self._b_links, self._b_key = r["links"], _key_iid(r)
            self._b7sel.set(f"選んだ行　読まれる所：{r['used_in'] or '（②・③ には入らない＝法人・連結の損益に効かない）'}"
                            f"　｜　A {_fmt(r['amt_a'])} → B {_fmt(r['amt_b'])}（差 {r['diff_text']}）"
                            f"　｜　{r['note'] or ''}")
        self._apply_b_highlight()

    def _apply_b_highlight(self):
        links, key = getattr(self, "_b_links", []), getattr(self, "_b_key", None)
        for iid in self._b2.get_children():
            tags = [t for t in self._b2.item(iid, "tags") if t != "hl"]
            if key is not None and iid == key and ("stack", self._bstack_key) in links:
                tags.append("hl")
            self._b2.item(iid, tags=tags)
        rows = {k[1] for k in links if k[0] == "gp"}
        for iid in self._b3.get_children():
            tags = [t for t in self._b3.item(iid, "tags") if t != "hl"]
            if iid.split(":", 1)[1] in rows:
                tags.append("hl")
            self._b3.item(iid, tags=tags)

    # ── life ──
    def lift(self):
        self.top.deiconify()
        self.top.lift()
        self.top.focus_force()

    def exists(self) -> bool:
        if self._state.closed:
            return False
        try:
            return bool(self.top.winfo_exists())
        except Exception:
            return False

    def close(self):
        self._state.close()          # a B still being computed is dropped when it returns
        self._case_b = None
        try:
            self.top.destroy()
        except Exception:
            pass
