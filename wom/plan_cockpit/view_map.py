# -*- coding: utf-8 -*-
"""
地図のデモに出す数・言葉・目盛（設計 接続デモ v0.2 §3・§5・§7）。map_data.MapCase を並べるだけで、Tk を import しない。
お金は出さない（お金は 5 画面だけ）。前提と製品を変えたら、全部の文をその前提と製品の数から作り直す。

    selected   ("node", 拠点) か ("edge", (出る拠点, 着く拠点)) か None
    cases      {"base": MapCase, "case": MapCase}（基準の案と、増産の案）
"""
from __future__ import annotations

import csv
import datetime as dt
import os
from typing import Dict, List, Optional, Tuple

import numpy as np

from wom.plan_cockpit import cost_ref as CR

BASE, CASE = "base", "case"
EXTERNAL = "external"
WORD_EXTERNAL = "代理店への納品（着いた週）"
WORD_SALES = "販売"
NOT_READ = "要求（S）と繰り越し（CO）は未取得（保存済みの表に無い。0 ではない）"
PLAYBACK = "架空のモデル／計画の結果の再生"
Row = Tuple[str, Optional[int], Optional[int]]


def month(w: str) -> str:
    d = dt.date.fromisocalendar(int(w[:4]), int(w[6:]), 1)
    return f"{d.year}年{d.month}月"


def week_text(w: str) -> str:
    return f"{w}（{month(w)}）"


def name(plan: dict, nid: str) -> str:
    return plan["map"]["names"].get(nid) or plan["names"].get(nid) or nid


def product_name(plan: dict, p: str) -> str:
    return plan["sku_names"].get(p, p)


def case_name(plan: dict, mc) -> str:
    return plan["map"]["case_names"].get(mc.case) or mc.name or mc.case


def channels(plan: dict, mc, product: str) -> List[str]:
    order = {n["node_id"]: n["order"] for n in plan["nodes"]}
    return sorted(mc.channels(product), key=lambda c: (order.get(c, 0), c))


def is_external(mc, nid: str) -> bool:
    return mc.channel_type.get(nid) == EXTERNAL


def market_word(mc, nid: str) -> str:
    return WORD_EXTERNAL if is_external(mc, nid) else WORD_SALES


def delivered(mc, product: str, nid: str) -> np.ndarray:
    """What the market's number is: 代理店は着いた lot、直営の販路は販売の lot。"""
    return (mc.receipt if is_external(mc, nid) else mc.sales)[(product, nid)]


def total_unmet(mc, product: str) -> np.ndarray:
    return sum(mc.unmet[(product, c)] for c in mc.channels(product))


# ── 横の欄 ────────────────────────────────────────────────────────────
def series(mc, product: str, selected) -> List[Tuple[str, np.ndarray]]:
    """The weekly figures of the selected place: [(言葉, 週の並び)]. Empty when the product does not pass there."""
    if selected is None:
        return []
    if selected[0] == "edge":
        k = (product, "->".join(selected[1]))
        if k not in mc.flows.edge_keys:
            return []
        j = mc.flows.edge_keys.index(k)
        return [("出荷", mc.flows.ship[:, j]), ("輸送中（週末）", mc.flows.transit[:, j])]
    nid = selected[1]
    k = (product, nid)
    if k not in mc.ship:
        return []
    kind = mc.kind[nid]
    if kind == "leaf_in":
        return [("出荷（工場へ）", mc.ship[k])]
    if kind == "mom":                                  # 5 画面の数量編と同じ読み元（段3 §3.4）
        sp = (product, mc.plant_sp[k])
        return [("生産（良品）", mc.receipt[sp]), ("出荷", mc.ship[sp]), ("在庫（週末）", mc.inventory[sp])]
    if kind == "leaf_out":
        out = [("求められた量", mc.demand[k]), (market_word(mc, nid), delivered(mc, product, nid))]
        if not is_external(mc, nid):
            out.append(("在庫（週末）", mc.inventory[k]))
        return out + [("その週末の未納", mc.unmet[k])]
    return [("入荷", mc.receipt[k]), ("出荷", mc.ship[k]), ("在庫（週末）", mc.inventory[k])]


def table(cases: Dict[str, object], product: str, selected, w: int) -> List[Row]:
    """[(言葉, 基準の案, 増産の案)] of the week, and 計画の終わりまでの未納 for a channel."""
    b, c = (series(cases[x], product, selected) for x in (BASE, CASE))
    out: List[Row] = [(t, int(x[w]), int(y[w])) for (t, x), (_t, y) in zip(b, c)]
    if out and selected[0] == "node" and cases[BASE].kind[selected[1]] == "leaf_out":
        u = [int(cases[x].unmet[(product, selected[1])][-1]) for x in (BASE, CASE)]
        out.append(("計画の終わりまでの未納", u[0], u[1]))
    return out


def lots_text(n: int, units: float) -> str:
    return f"{n:,} lot（{int(round(n * units)):,} 個）"


def selected_name(plan: dict, selected) -> str:
    if selected is None:
        return "選んでいない"
    return name(plan, selected[1]) if selected[0] == "node" else " → ".join(name(plan, x) for x in selected[1])


def selected_notes(plan: dict, mc, product: str, selected) -> List[str]:
    if selected is None:
        return ["地図か小窓の拠点・線を押すと、その週の数が出ます"]
    if not series(mc, product, selected):
        return [f"{product_name(plan, product)}は、ここを通らない"]
    out = []
    if selected[0] == "node":
        kind = mc.kind[selected[1]]
        if kind == "mom":
            out.append("在庫は、工場にある完成した良品（週末）。5 画面の数量編の「工場の在庫」と同じ数")
        elif kind == "leaf_out" and is_external(mc, selected[1]):
            out.append("代理店から先の販売と、代理店の在庫は、モデルの外")
        if kind == "leaf_out":
            out.append("未納：その週末までに求められて、まだ届いていない量")
    else:
        j = mc.flows.edge_keys.index((product, "->".join(selected[1])))
        out.append(f"運ぶ期間：{mc.flows.lt_master[mc.flows.edge_keys[j]]} 週。出荷は出た週、輸送中は週末に運んでいる途中の量")
    return out + [NOT_READ]


# ── 地図の上の数字と目盛 ────────────────────────────────────────────────
def node_number(mc, product: str, nid: str, w: int) -> Tuple[str, bool]:
    """(数字の文, 赤か) next to the name of a node."""
    k = (product, nid)
    if k not in mc.ship:
        return "", False
    kind = mc.kind[nid]
    if kind == "leaf_out":
        u = int(mc.unmet[k][w])
        s = f"{'納品' if is_external(mc, nid) else '販売'} {int(delivered(mc, product, nid)[w])}"
        return (f"{s}・未納 {u}", True) if u else (s, False)
    if kind == "leaf_in":
        return f"出荷 {int(mc.ship[k][w])}", False
    key = (product, mc.plant_sp[k]) if kind == "mom" else k
    return f"在庫 {int(mc.inventory[key][w])}", False


def group_number(mc, product: str, nodes: List[str], w: int) -> Tuple[str, bool]:
    """The number next to the place of an inset on the main map: the unmet lots of its channels."""
    u = sum(int(mc.unmet[(product, n)][w]) for n in nodes if (product, n) in mc.unmet)
    return (f"未納 {u}", True) if u else ("", False)


def scales(cases: Dict[str, object], product: str) -> Dict[str, int]:
    """The largest numbers of BOTH cases (線の太さ・丸の大きさ)：案を切り替えても、同じ数は同じ太さと大きさ。"""
    out = {"ship": 1, "transit": 1, "imax": 1, "umax": 1}
    for mc in cases.values():
        js = [j for j, (p, _e) in enumerate(mc.flows.edge_keys) if p == product]
        out["ship"] = max(out["ship"], int(mc.flows.ship[:, js].max()))
        out["transit"] = max(out["transit"], int(mc.flows.transit[:, js].max()))
        out["imax"] = max([out["imax"]] + [int(v.max()) for (p, _n), v in mc.inventory.items() if p == product])
        out["umax"] = max([out["umax"]] + [int(v.max()) for (p, _n), v in mc.unmet.items() if p == product])
    return out


# ── 説明の 1 行 ─────────────────────────────────────────────────────────
def explain(plan: dict, cases: Dict[str, object], focus: str, product: str, selected, w: int) -> str:
    """今の案・製品・所・週で言えることだけを、数から作る。"""
    mc, p = cases[focus], product_name(plan, product)
    weeks = mc.weeks
    if selected is not None and selected[0] == "node" and mc.kind.get(selected[1]) == "mom" and \
            (product, selected[1]) in mc.plant_sp:
        k = (product, mc.plant_sp[(product, selected[1])])
        d = cases[CASE].inventory[k] - cases[BASE].inventory[k]
        i = np.flatnonzero(d)
        if not len(i):
            return f"{p}の工場の在庫は、2つの案で同じ"
        j = int(np.argmax(np.abs(d)))
        less = int(total_unmet(cases[BASE], product)[-1] - total_unmet(cases[CASE], product)[-1])
        return (f"「{case_name(plan, cases[CASE])}」案では、{p}の工場の在庫が {week_text(weeks[i[0]])}から変わる"
                f"（差は最大 {abs(int(d[j])):,} lot、{weeks[j]}）。"
                + ("この作り置きが、後の納品を支える" if less > 0 else "この需要の前提では、計画の終わりまでの未納は変わらない"))
    u = total_unmet(mc, product)
    other = total_unmet(cases[BASE if focus == CASE else CASE], product)
    head = f"「{case_name(plan, mc)}」案｜{p}（全販路）："
    if not u.any():
        s = f"{head}計画の期間に、全部届く"
        if focus == CASE and other[-1]:
            s += f"（「{case_name(plan, cases[BASE])}」案の、計画の終わりまでの未納 {int(other[-1]):,} lot が無くなる）"
        elif not other.any():
            s += "（2つの案で同じ）"
        return s
    i = int(np.flatnonzero(u)[0])
    first = "・".join(name(plan, c) for c in channels(plan, mc, product) if mc.unmet[(product, c)][i])
    s = f"{head}{week_text(weeks[i])}に、{first}から未納が出始め、計画の終わりまでに {int(u[-1]):,} lot が届かない"
    if (u == other).all():
        s += "。2つの案で同じで、まだ解けていない問題"
    if u[w]:
        s += f"。{weeks[w]} の週末の未納は {int(u[w]):,} lot（" + "・".join(
            f"{name(plan, c)} {int(mc.unmet[(product, c)][w])}" for c in channels(plan, mc, product)) + "）"
    else:
        s += f"。{weeks[w]} の週末は、未納なし"
    return s


# ── 入力の根拠 ──────────────────────────────────────────────────────────
COLUMN_NAME = {"cap_soft": "普段作る量の上限（cap_soft、投入の lot）", "max_supply": "作れる量の上限（max_supply、投入の lot）"}


def _rows(path: str) -> List[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def input_diff(plan: dict, cases: Dict[str, object]) -> List[dict]:
    """The rows of the input files that differ between the two cases (the effective models): 基準の案 → 増産の案。"""
    a, b = cases[BASE].model_dir, cases[CASE].model_dir
    out = []
    for fn in sorted(set(os.listdir(a)) | set(os.listdir(b))):
        pa, pb = os.path.join(a, fn), os.path.join(b, fn)
        if not (os.path.isfile(pa) and os.path.isfile(pb)):
            out.append({"file": fn, "text": "片方の案にだけある"})
            continue
        with open(pa, "rb") as f, open(pb, "rb") as g:
            if f.read() == g.read():
                continue
        ra, rb = (_rows(p) if fn.endswith(".csv") else None for p in (pa, pb))
        if ra is None or len(ra) != len(rb) or (ra and list(ra[0]) != list(rb[0])):
            out.append({"file": fn, "text": "中身が違う（行の数か形が違うので、行ごとには比べない）"})
            continue
        groups: Dict[tuple, List[str]] = {}
        for x, y in zip(ra, rb):
            for c in x:
                if x[c] != y[c]:
                    who = tuple(y[k] for k in ("sku_id", "product_name", "node_name", "node_id", "region") if y.get(k))
                    groups.setdefault((who, c, x[c], y[c]), []).append(y.get("week", ""))
        for (who, c, v0, v1), wk in groups.items():
            span = f"、{min(wk)}〜{max(wk)}（{len(wk)} 週）" if all(wk) else f"、{len(wk)} 行"
            out.append({"file": fn, "text": "・".join(plan["sku_names"].get(z) or name(plan, z) for z in who)
                        + f"：{COLUMN_NAME.get(c, c)} {v0 or '空欄'} → {v1 or '空欄'}{span}"})
    return out


def evidence(plan: dict, cases: Dict[str, object], workspace: str) -> List[Tuple[str, List[str]]]:
    """[(見出し, 行)] of the window 「入力の根拠」。読むだけ。"""
    b, c = cases[BASE], cases[CASE]
    rel = f"{c.case}/{os.path.basename(c.model_dir)}"
    diff = [f"{rel}/{d['file']}　{d['text']}" for d in input_diff(plan, cases)] or ["2つの案の入力は同じ"]
    cost = []
    own = plan.get("cost_ref") == CR.REF_CASE                 # 費用の参照先（plan.csv の cost_ref）
    for r in (CR.read_cost(os.path.dirname(os.path.dirname(c.model_dir)), c.case)[0] or []) if own else plan["cost_rows"]:
        cost.append(f"{r.get('display_name') or r['cost_item']}：{r['paid_start_week']}〜{r['paid_end_week']}、"
                    f"週 {float(r['weekly_amount']):,.0f} {'円' if r['currency'] == 'JPY' else r['currency']}"
                    + (f"（{r['note']}）" if r.get("note") else ""))
    return [(f"生産などの設定の違い（{b.case}「{case_name(plan, b)}」→ {c.case}「{case_name(plan, c)}」）", diff),
            (f"増産の費用の仮定（{'案の作業の fixed_cost.csv' if own else '計画の cost.csv'}。増産しない案には当てない）", cost or ["費用の行は無い"]),
            ("計算結果の由来", [f"作業場 {workspace}。どちらの案も、済みで、入力は実行の後に変わっていない",
                         f"案の計算：{b.case} {b.source['finished']}、{c.case} {c.source['finished']}（コードの版 "
                         f"{c.source['code'][:7]}）"]),
            ("採る前に", ["需要の見込みと、費用の見積もりを確かめる。この画面は、入力を読むだけで変えない"])]
