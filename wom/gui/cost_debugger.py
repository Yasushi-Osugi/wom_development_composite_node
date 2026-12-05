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

import math
from collections import defaultdict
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
                         + (f"。最後の週末の未実現利益 {unrealized / d:,.0f}" if unrealized is not None else "")}
    else:
        ent = t[t["kind"] == "entity"]
        s = float(ent["gross_profit"].sum())
        g = float(t[t["kind"] == "group"]["gross_profit"].iloc[0])
        parts = " ＋ ".join(f"{v:,.0f}" for v in ent["gross_profit"])
        ok = abs(s - g) < 0.5 / d
        check = {"status": "ok" if ok else "mismatch", "sum": s, "group": g,
                 "text": f"答え合わせ：{parts} ＝ {s:,.0f}" + ("" if ok else f"（連結 {g:,.0f} と一致しません）")}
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


# ── the window ────────────────────────────────────────────────────────────────
def _fmt(x):
    from wom.gui.valuechain_panel import _fmt as f
    return f(x)


class CostDebuggerWindow:
    """One lot of one ledger. Built from the functions above; nothing is computed here."""

    def __init__(self, parent, res: dict, lot: str):
        import tkinter as tk
        from tkinter import ttk
        from wom.gui.valuechain_panel import BG_DARK, BG_MID, FG_WHITE, FG_ACC
        self.tk, self.ttk = tk, ttk
        self.res, self.lot = res, lot
        self.records, self.masters = res["records"], res["masters"]
        self.labels = self.records.week_labels
        self.lines = res["lines"].frame(lot)
        self.hq = self.masters.hq_currency
        self.top = top = tk.Toplevel(parent)
        top.title(f"Cost Debugger — {lot}　［計画 ID：{res['plan_id']}］")
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        top.geometry(f"{min(1500, sw - 40)}x{min(940, sh - 90)}+10+10")
        top.configure(bg=BG_DARK)
        self._u = lot_units(self.records, lot)
        self._per_var = tk.StringVar(value="box")
        self._basis_var = tk.StringVar(value="連結")
        self._zero_var = tk.BooleanVar(value=False)
        self._sel_links: List[tuple] = []

        head = tk.Frame(top, bg=BG_DARK)
        head.pack(fill="x", padx=8, pady=(6, 2))
        u = self._u["units"]
        tk.Label(head, text=f"計画 ID：{res['plan_id']}　｜　Lot_ID：{lot}　｜　製品：{self._u['product']}"
                            f"　｜　個数：{u if u is not None else '—'}" + (f"　（{self._u['note']}）" if self._u['note'] else "")
                            + f"　｜　金額：{self.hq}",
                 bg=BG_DARK, fg="#FFD740", font=("Segoe UI", 9, "bold"), anchor="w").pack(side="left")
        tk.Button(head, text="Lot_ID をコピー（LOVEM 用）", command=self._copy, bg=BG_MID, fg=FG_WHITE,
                  relief="flat", font=("Segoe UI", 8)).pack(side="right", padx=4)
        for v, t in (("unit", "1 個あたり"), ("box", "箱 1 つ")):
            rb = tk.Radiobutton(head, text=t, value=v, variable=self._per_var, command=self._refresh_money,
                                bg=BG_DARK, fg=FG_WHITE, selectcolor=BG_MID, activebackground=BG_DARK,
                                font=("Segoe UI", 9))
            rb.pack(side="right")
            if v == "unit" and u is None:
                rb.configure(state="disabled")

        self._lf = lambda parent, text: tk.LabelFrame(parent, text=f"  {text}  ", bg=BG_MID, fg=FG_ACC,
                                                      font=("Segoe UI", 9, "bold"))
        pw = tk.PanedWindow(top, orient="vertical", bg=BG_DARK, sashwidth=4)
        pw.pack(fill="both", expand=True, padx=8, pady=4)
        # ① itinerary
        f1 = self._lf(pw, "① 旅程（出荷の記録。★ は持ち主が変わる出荷、灰色は仮想の受け渡し＝金額なし）")
        pw.add(f1, height=165)
        self._t1 = self._tree(f1, [("stage", "段", 230), ("ship_week", "出る週", 80), ("arrival_week", "着く週", 80),
                                   ("from", "出した拠点", 130), ("to", "受けた拠点", 170),
                                   ("from_entity", "出した法人", 90), ("to_entity", "受けた法人", 120),
                                   ("owner_change", "持ち主", 70), ("ship_id", "出荷の識別子", 420)], height=6)
        # ② | ③④⑤⑥
        mid = tk.PanedWindow(pw, orient="horizontal", bg=BG_DARK, sashwidth=4)
        pw.add(mid, height=380)
        f2 = self._lf(mid, "② 原価の積み上がり（在庫の原価に入った取得の行、週の順）")
        mid.add(f2, width=760)
        bar = tk.Frame(f2, bg=BG_MID)
        bar.pack(fill="x")
        tk.Label(bar, text="基準:", bg=BG_MID, fg=FG_WHITE, font=("Segoe UI", 9)).pack(side="left")
        ents = [e for e in _entities_of(_norm(self.lines, self.labels))] if len(self.lines) else []
        cb = ttk.Combobox(bar, textvariable=self._basis_var, values=["連結"] + ents, width=14, state="readonly")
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
        # ⑦ lines
        f7 = self._lf(pw, "⑦ 明細（行を選ぶと、②・③ の該当の行を強調。赤は未評価）")
        pw.add(f7, height=230)
        self._cols7 = [c for c in LINES_SHOW if c != "note"] + ["used_in", "note"]
        self._t7 = self._tree(f7, [(c, "読まれる所" if c == "used_in" else c, 80) for c in self._cols7], height=9)
        self._t7.column("used_in", width=330)
        self._t7.column("note", width=300)
        self._t7.column("basis", width=110)
        self._t7.bind("<<TreeviewSelect>>", self._on_line)
        for t in (self._t2, self._t3, self._t7):
            t.tag_configure("hl", background="#5D4037")
            t.tag_configure("unv", foreground="#FF8A80")
        self._t1.tag_configure("virtual", foreground="#78909C")
        self._t1.tag_configure("change", foreground="#FFD740")
        self._fill_static()
        self._refresh_money()

    # ── widgets ──
    def _tree(self, parent, cols, height=6):
        ttk = self.ttk
        fr = self.tk.Frame(parent)
        fr.pack(fill="both", expand=True)
        tv = ttk.Treeview(fr, columns=[c for c, _, _ in cols], show="headings", height=height)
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

    def _copy(self):
        self.top.clipboard_clear()
        self.top.clipboard_append(self.lot)

    def _div(self):
        u = self._u["units"]
        return float(u) if (self._per_var.get() == "unit" and u) else 1.0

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
            vals = [("" if v is None or (isinstance(v, float) and math.isnan(v)) else
                     (_fmt(v) if c == "amt_hq" else v)) for c, v in ((c, r.get(c)) for c in self._cols7)]
            self._t7.insert("", "end", iid=str(i), values=vals, tags=("unv",) if not r["valued"] else ())
        if len(self._cust):
            for r in self._cust.itertuples(index=False):
                self._t6.insert("", "end", values=[getattr(r, c) for c in CUSTOMS_SHOW if c != "ship_id"])

    def _refresh_money(self):
        d = self._div()
        self._fill_stack()
        bal = lot_week_end_balances(self.lines, self.records, self.lot)
        last_un = float(bal["unrealized_hq"].iloc[-1]) if len(bal) else None
        gp = lot_gross_profit(self.lines, units=d if d != 1.0 else None, week_labels=self.labels,
                              unrealized=last_un)
        self._t3.delete(*self._t3.get_children())
        for r in gp["rows"].itertuples():
            tag = ("unv",) if r.n_unvalued else ()
            pre = SUBTOTAL + " " if r.n_unvalued else ""
            self._t3.insert("", "end", iid=f"gp:{r.row}", values=[r.row, pre + _fmt(r.revenue), pre + _fmt(r.cogs),
                                                                  pre + _fmt(r.gross_profit), r.n_unvalued or ""],
                            tags=tag)
        self._chk3.set(gp["check"]["text"])
        self._t4.delete(*self._t4.get_children())
        for r in bal.itertuples():
            where = r.location + ("（輸送中）" if r.location_kind == "transit" else "")
            pre = SUBTOTAL + " " if r.n_unvalued else ""
            self._t4.insert("", "end", values=[r.week, where, r.owner, pre + _fmt(r.entity_hq / d),
                                               pre + _fmt(r.group_hq / d), pre + _fmt(r.unrealized_hq / d)])
        pl = lot_trial_pl(self.lines, self.labels)
        if pl["status"] == "unsold":
            self._txt5.set(f"{pl['text']}。それまでの費用の累計 "
                           f"{total_text(pl['costs_to_date'] / d, pl['n_unvalued'])}"
                           f"（グループの在庫原価 {_fmt(pl['inventory_cost_group'] / d)}・費用 {_fmt(pl['expenses'] / d)}）")
        else:
            self._txt5.set(f"販売の週（{pl['sale_week']}）の試算損益 "
                           f"{total_text(pl['sale_week_pl'] / d, pl['n_unvalued_sale_week'])}"
                           f"　｜　箱の一生の試算損益 {total_text(pl['life_pl'] / d, pl['n_unvalued'])}"
                           f"（期間費用を含む費用の合計 {_fmt(pl['expenses'] / d)}）")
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
                                    _fmt(r.amt_hq / d) if r.valued else "未評価", r.note],
                            tags=("unv",) if not r.valued else ())
        self._sum2.set(f"計（{b}）：{total_text(s['total'] / d, s['n_unvalued'])}")
        self._apply_highlight()

    # ── highlight ──
    def _on_line(self, _e=None):
        sel = self._t7.selection()
        if not sel:
            self._sel_links, self._sel_line = [], None
        else:
            r = self._lines_tab.iloc[int(sel[0])].to_dict()
            self._sel_links, self._sel_line = line_links(r), int(r["line_id"])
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

    # ── life ──
    def lift(self):
        self.top.deiconify()
        self.top.lift()
        self.top.focus_force()

    def exists(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except Exception:
            return False

    def close(self):
        try:
            self.top.destroy()
        except Exception:
            pass
