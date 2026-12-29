# -*- coding: utf-8 -*-
"""
段4「四半期で、販路・市場を見る」の表（設計 段4 §3・§4。需要の画面）。goods.load の集計・財務層の週の値・エンジンの PSI を、
四半期に足して割るだけ。新しい計算規則は作らない。Tk を import しない（画面と道具が同じ表を使う）。

    gp_rate          販路ごとの粗利率（四半期の線）
    channel_quarters 販路 × 四半期の表（見る値を選ぶ：売上・粗利・粗利率・販路の利益）
    markets          市場の表（見る期間を選ぶ：全期間・四半期）、共通・未配賦の費用、全体の残る利益

選ぶ表（choice table）の形：
    {"groups": [{"key", "label", "options": [{"id", "label"}], "default"}],   # ボタンの組
     "views": {"<選んだ id を | でつないだもの>": {"cells": [[見出し], [行], …], "bold": [太字の行], "end_col": 薄くする列}}}

決まり：率は、分子の合計 ÷ 分母の合計（率を平均しない）。率の差はポイント。売上が 0 の率は「—」（0% にしない）。
販売の費用は台帳の週（認識の週）で四半期に分ける。納品は販路の出荷の週。未納は四半期の最後の週末の残り（足さない）。
市場の利益の合計 − 共通の費用 ＝ 全体の残る利益。右辺は財務層の週の利益から別に作り、合わなければ表を出さない。
市場・地域は計画の表（markets.csv）だけから決める。表に無い販路は「地域未分類」に出す（落とさない）。
"""
from __future__ import annotations

from typing import Dict, List, Optional

from wom.plan_cockpit import view_goods as VG

NO_RATE = "—"
UNCLASSIFIED = "地域未分類"
MAX_QUARTERS = 14             # 四半期の表に一度に並べる列の数。超える計画は、表示する年を選ぶ
FLAT_PT = 1.0                 # 粗利率の動きがこれ未満なら「ほぼ変わらない」（ポイント）
LINE_TOL = 0.5                # 粗利率の図に最初の前提の点線を出す差（ポイント）。これ未満は線に隠れるので、表だけに出す
RATE_TOL = 0.05               # これ未満の率の差は出さない（小数 1 桁の表示で 0 になる）
MEASURES = [("revenue", "売上"), ("gp", "粗利"), ("rate", "粗利率"), ("left", "販路の利益")]
UNIT = {"revenue": "万円", "gp": "万円", "rate": "%", "left": "万円"}
STOCK_NOTE = "市場ごとの在庫とCCCは、共通の在庫を市場に割り振らないため、出していない"
MARKET_NOTES = [
    "売上は売上が立った週、納品は販路から出荷した週で数える。代理店への販売と、その先の販売の週は違うので、同じ四半期にそろうとは限らない。納品は計画の上の数量で、実績ではない",
    "未納は、その期間の最後の週末に、要求の週が来ていて、まだ届いていないlot。後で届いても、その時の値のまま。四半期の未納は足せない",
    STOCK_NOTE]
ROUND_NOTE = "数字は1つずつ万円に丸めているので、合計が1違うことがある"
END_COL_NOTE = "最後の四半期（灰色）は、計画の後の需要が無いので低く出る"


# ── 表示の形 ──────────────────────────────────────────────────────────
def signed(x: float, text: str) -> str:
    return ("−" if x < 0 else "+") + text


def man(x: float) -> str:
    v = round(x / 1e4)
    return f"−{-v:,}" if v < 0 else f"{v:,}"


def d_man(x: float, b: Optional[float]) -> str:
    """最初の前提との差（万円）。万円で 0 になる差は出さない。"""
    if b is None or round((x - b) / 1e4) == 0:
        return ""
    return signed(x - b, f"{abs(round((x - b) / 1e4)):,}")


def rate(gp: float, rev: float) -> Optional[float]:
    """粗利率（%）。売上が 0 なら無し（0% ではない）。"""
    return gp / rev * 100 if abs(rev) > 0.5 else None


def t_rate(r: Optional[float]) -> str:
    return NO_RATE if r is None else f"{r:.1f}%".replace("-", "−")


def d_rate(r: Optional[float], b: Optional[float], unit: str = "") -> str:
    if r is None or b is None or abs(r - b) < RATE_TOL:
        return ""
    return signed(r - b, f"{abs(r - b):.1f}{unit}")


def d_lot(x: Optional[int], b: Optional[int]) -> str:
    return "" if x is None or b is None or x == b else signed(x - b, f"{abs(x - b):,}")


def cell(text: str, delta: str) -> str:
    return text + (f"\n{delta}" if delta else "")


def length_text(buckets: List[dict]) -> str:
    """四半期の長さ：例「2026は17週（119日）、ほかは13週（91日）」。"""
    ns = [b["n"] for b in buckets]
    usual = max(sorted(set(ns)), key=ns.count)
    odd = [f"{b['label']}は{b['n']}週（{b['n'] * 7}日）" for b in buckets if b["n"] != usual]
    return "、".join(odd + [f"{'ほかは' if odd else 'どれも'}{usual}週（{usual * 7}日）"])


def quarter_note(buckets: List[dict]) -> str:
    return "四半期は、ISO週の13週ごと。暦の1〜3月などとは少し違う。" + length_text(buckets)


def _has_delta(views: dict) -> bool:
    return any("\n" in x for v in views.values() for row in v["cells"][1:] for x in row[1:])


# ── A 販路の四半期 ─────────────────────────────────────────────────────
def _measures(chs: List[dict]) -> dict:
    """{revenue, gp, left}: the bucket sums of the channels."""
    nb = len(chs[0]["revenue_by_bucket"]) if chs else 0
    s = lambda k: [sum(c[k][i] for c in chs) for i in range(nb)]
    rv, gp, ex = s("revenue_by_bucket"), s("gp_by_bucket"), s("expense_by_bucket")
    return {"revenue": rv, "gp": gp, "left": [a - b for a, b in zip(gp, ex)]}


def rate_scale(goods_list: List[dict]) -> List[float]:
    """粗利率の線の目盛（全部の選択肢が収まる。最低 10 ポイントの幅）。"""
    r = [x for g in goods_list if g and g.get("computed") for c in g["channels"]
         for x in map(rate, c["gp_by_bucket"], c["revenue_by_bucket"]) if x is not None]
    if not r:
        return [0.0, 100.0]
    lo, hi = min(r), max(r)
    pad = max((hi - lo) * 0.15, (10.0 - (hi - lo)) / 2, 1.0)
    return [round(lo - pad, 1), round(hi + pad, 1)]


def rate_sentence(names: List[str], rates: List[List[Optional[float]]], buckets: List[dict]) -> str:
    """どの販路の粗利率が、いつ変わるか（四半期から次の四半期への動きの、いちばん大きいもの）。"""
    parts, small = [], 0.0
    for n, rs in zip(names, rates):
        xs = [(i, r) for i, r in enumerate(rs) if r is not None]
        mv = [(b[1] - a[1], b[0]) for a, b in zip(xs, xs[1:])]
        spread = max((r for _i, r in xs), default=0) - min((r for _i, r in xs), default=0)
        big = max(mv, key=lambda m: abs(m[0]), default=(0.0, 0))
        if spread < FLAT_PT:
            small = max(small, spread)
        elif abs(big[0]) >= FLAT_PT:
            parts.append(f"{n}は{buckets[big[1]]['label']}に{abs(big[0]):.1f}ポイント{'上がる' if big[0] > 0 else '下がる'}")
        else:
            parts.append(f"{n}は少しずつ{'上がる' if xs[-1][1] > xs[0][1] else '下がる'}（幅{spread:.1f}ポイント）")
    if not parts:
        return f"粗利率は、どの販路も計画の期間中ほぼ変わらない（動きは最大{small:.1f}ポイント）"
    return "粗利率が変わる販路：" + "、".join(parts) + ("。ほかは、ほぼ変わらない" if len(parts) < len(names) else "")


def gp_rate(names, chs, d, g, base, sc) -> dict:
    rs = [[rate(a, b) for a, b in zip(c["gp_by_bucket"], c["revenue_by_bucket"])] for c in chs]
    r2 = lambda x: None if x is None else round(x, 3)
    out = {"title": "販路ごとの粗利率", "sub": "四半期ごと（%）。粗利の合計÷売上の合計。売上が0の四半期は、線を引かない。縦の目盛は0から始まらない",
           "labels": d["labels"], "ticks": d["ticks"], "end": d["end"], "ylim": sc.get("ch_rate") or [0.0, 100.0],
           "series": [{"name": n, "values": [r2(x) for x in r]} for n, r in zip(names, rs)], "baseline": None,
           "conclusion": rate_sentence(names, rs, g["buckets"])}
    if base is not None:
        bch = {c["node"]: c for c in base[0]["channels"]}
        bl = [[rate(a, b) for a, b in zip(bch[c["node"]]["gp_by_bucket"], bch[c["node"]]["revenue_by_bucket"])]
              if c["node"] in bch else [None] * len(r) for c, r in zip(chs, rs)]
        if any((x is None) != (y is None) or (x is not None and abs(x - y) >= LINE_TOL)
               for a, b in zip(rs, bl) for x, y in zip(a, b)):
            out["baseline"] = [[r2(x) for x in b] for b in bl]
            out["sub"] += "。点線は最初の前提"
    return out


def _periods(buckets: List[dict]) -> List[tuple]:
    """[(id, 見出し, 四半期の番号の並び)]：表示する年。列が収まる計画は「全部」だけ。"""
    n = len(buckets)
    if n <= MAX_QUARTERS:
        return [("all", "全部", list(range(n)))]
    ys = list(dict.fromkeys(b["year"] for b in buckets))
    return [(str(y), f"{y}年", [i for i, b in enumerate(buckets) if b["year"] == y]) for y in ys]


def channel_quarters(names, chs, d, g, base) -> dict:
    bk = g["buckets"]
    rows = [(n, _measures([c])) for n, c in zip(names, chs)] + [("合計", _measures(chs))]
    brow: List[Optional[dict]] = [None] * len(rows)
    if base is not None:
        by = {c["node"]: c for c in base[0]["channels"]}
        zero = [0.0] * len(bk)
        none = {"revenue_by_bucket": zero, "gp_by_bucket": zero, "expense_by_bucket": zero}
        brow = [_measures([by.get(c["node"], none)]) for c in chs] + [_measures(base[0]["channels"])]

    def value(m, k, idx):
        if m is None:
            return None
        if k == "rate":
            return rate(sum(m["gp"][i] for i in idx), sum(m["revenue"][i] for i in idx))
        return sum(m[k][i] for i in idx)

    def one(k, x, b):
        return cell(t_rate(x), d_rate(x, b)) if k == "rate" else cell(man(x), d_man(x, b))

    ps = _periods(bk)
    every = list(range(len(bk)))
    views = {}
    for k, _l in MEASURES:
        for pid, _pl, cols in ps:
            cells = [["販路"] + [f"{bk[i]['label']}\n{bk[i]['n']}週" for i in cols] + [f"全期間\n{sum(b['n'] for b in bk)}週"]]
            for (n, m), b in zip(rows, brow):
                cells.append([n] + [one(k, value(m, k, ix), value(b, k, ix)) for ix in [[i] for i in cols] + [every]])
            views["|".join([k] + ([pid] if len(ps) > 1 else []))] = {
                "cells": cells, "bold": [0, len(cells) - 1], "end_col": cols.index(d["end"]) + 1 if d["end"] in cols else None}
    groups = [{"key": "measure", "label": "見る値", "default": "revenue",
               "options": [{"id": k, "label": f"{lb}（{UNIT[k]}）"} for k, lb in MEASURES]}]
    if len(ps) > 1:
        groups.append({"key": "year", "label": "表示する年", "default": ps[0][0],
                       "options": [{"id": p, "label": lb} for p, lb, _c in ps]})
    sub = "販路の利益＝粗利−販売の費用（費用が立った週で四半期に分けた）"
    if _has_delta(views):
        sub += "。数字の下は、最初の前提との差（粗利率の差はポイント）"
    return {"title": "販路ごとの四半期", "sub": sub, "groups": groups, "views": views, "compact": True,
            "notes": [quarter_note(bk), END_COL_NOTE, ROUND_NOTE]}


# ── B 市場の表 ────────────────────────────────────────────────────────
def lots_by_bucket(psi: dict, buckets: List[dict]) -> Dict[str, dict]:
    """{channel: {"delivered": 四半期に販路から出荷した lot, "unmet": 四半期の最後の週末の未納}} (all products)."""
    pos = {w: i for i, w in enumerate(psi["weeks"])}
    span = [(pos[b["first_week"]], pos[b["last_week"]]) for b in buckets]
    out: Dict[str, dict] = {}
    for p, chans in psi["channels"].items():
        for c, x in chans.items():
            o = out.setdefault(c, {"delivered": [0] * len(span), "unmet": [0] * len(span)})
            ship = psi["series"][p][c]["ship"]
            for i, (a, z) in enumerate(span):
                o["delivered"][i] += sum(ship[a:z + 1])
                o["unmet"][i] += x["unmet"][z]
    return out


def _sum_weeks(series, weeks: List[str], buckets: List[dict]) -> List[float]:
    pos = {w: i for i, w in enumerate(weeks)}
    return [float(sum(series[pos[b["first_week"]]:pos[b["last_week"]] + 1])) for b in buckets]


def market_totals(plan: dict, g: dict, values: dict, oh: Optional[dict]) -> dict:
    """The markets, the common costs and the remaining profit, by bucket (one selection of the premises).
    {"reasons": [...]} when it cannot be made. oh: overhead.compute の結果（None = 計画に間接部門の費用が無い）。"""
    if not plan.get("markets"):
        return {"reasons": ["計画のフォルダに markets.csv（販路ごとの市場と地域の表）が無い"]}
    if values.get("profit_weekly") is None:
        return {"reasons": ["財務層の週ごとの利益が無い"]}
    bk = g["buckets"]
    nb = len(bk)
    leaves = list(g["leaves"])
    unknown = [r for r in plan["markets"] if r["channel"] not in leaves]
    if unknown:
        return {"reasons": [f"markets.csv の {r['row']} 行目：販路 {r['channel']!r} が、モデルに無い" for r in unknown]}
    by = {c["node"]: c for c in g["channels"]}
    psi = values.get("psi")
    lots = lots_by_bucket(psi, bk) if psi and psi.get("computed") else None
    zero = [0.0] * nb

    def item(nodes, **kw):
        m = _measures([by[n] for n in nodes if n in by]) if any(n in by for n in nodes) else \
            {"revenue": list(zero), "gp": list(zero), "left": list(zero)}
        for k in ("delivered", "unmet"):
            m[k] = None if lots is None else [sum(lots[n][k][i] for n in nodes if n in lots) for i in range(nb)]
        return dict(m, nodes=nodes, **kw)

    of: Dict[str, List[str]] = {}
    region: Dict[str, str] = {}
    for r in plan["markets"]:
        of.setdefault(r["market"], []).append(r["channel"])
        region[r["market"]] = r["region"]
    rows = []
    regions = list(dict.fromkeys(region.values()))
    for rg in regions:
        ms = [m for m in of if region[m] == rg]
        rows += [item(of[m], kind="market", id=m) for m in ms]
        if len(regions) > 1:
            rows.append(item([n for m in ms for n in of[m]], kind="region", id=rg))
    rest = [n for n in leaves if n not in {r["channel"] for r in plan["markets"]}]
    if rest:
        rows.append(item(rest, kind="unclassified", id=""))
    total = item(leaves, kind="total", id="")

    common = [{"kind": k, "values": _sum_weeks(v, values["weeks"], bk)} for k, v in values["common_weekly"].items()]
    common = [c for c in common if c["kind"] == "raise" or any(c["values"])]
    profit = _sum_weeks(values["profit_weekly"], values["weeks"], bk)
    unset = oh is not None and not oh["computed"]
    if oh is not None and not unset:
        o = _sum_weeks(oh["weekly"], values["weeks"], bk)
        common.append({"kind": "overhead", "values": o})
        profit = [a - b for a, b in zip(profit, o)]
    csum = [sum(c["values"][i] for c in common) for i in range(nb)]
    # 照合：市場の側（お金の台帳を販路に分けたもの）と、財務層の週の利益（別の道）
    gap = [total["left"][i] - csum[i] - profit[i] for i in range(nb)]
    parts = [sum(r["left"][i] for r in rows if r["kind"] != "region") - total["left"][i] for i in range(nb)]
    bad = [i for i in range(nb) if abs(gap[i]) > 1.0 or abs(parts[i]) > 1.0]
    if bad:
        i = bad[0]
        return {"reasons": [f"市場の利益の合計−共通の費用が、全体の残る利益と合わない（{bk[i]['label']}、差 {gap[i]:,.0f} 円）"]}
    return {"rows": rows, "total": total, "common": common, "common_total": csum, "profit": profit, "unset": unset}


def _raise_name(plan: dict) -> str:
    return "・".join(dict.fromkeys(r.get("display_name") or r["cost_item"] for r in plan["cost_rows"])) or "案の追加費用"


def markets(plan, g, values, oh, prov, base) -> dict:
    """base: (goods, values, oh) of the first premise when it differs, else None."""
    out = {"title": "市場の表：どの市場が、売上・利益・納品で、どう効いているか"}
    t = market_totals(plan, g, values, oh)
    if "reasons" in t:
        return dict(out, computed=False, reasons=t["reasons"], sub="／".join(t["reasons"]))
    bt = market_totals(plan, *base) if base is not None else None
    if bt is not None and ("reasons" in bt or bt["unset"] != t["unset"]):
        bt = None
    bk = g["buckets"]
    tag = VG.PROV if prov else ""
    cname = {"raise": _raise_name(plan), "fixed": "固定費", "depreciation": "償却", "overhead": "間接部門の人とAI" + tag}

    def label(r):
        if r["kind"] == "market":
            return VG.name_of(plan, r["id"])
        if r["kind"] == "region":
            return f"小計　{VG.name_of(plan, r['id'])}"
        return UNCLASSIFIED if r["kind"] == "unclassified" else "市場の合計"

    def line(r, b, ix):
        def s(x, k):
            return None if x is None or x[k] is None else sum(x[k][i] for i in ix)

        def last(x, k):
            return None if x is None or x[k] is None else x[k][ix[-1]]
        v = {k: s(r, k) for k in ("revenue", "gp", "left", "delivered")}
        bv = {k: s(b, k) for k in v}
        rt = rate(v["gp"], v["revenue"])
        brt = rate(bv["gp"], bv["revenue"]) if b is not None else None
        u, bu = last(r, "unmet"), last(b, "unmet")
        lot = lambda x, y: "未計算" if x is None else cell(f"{x:,}", d_lot(x, y))
        return [label(r), cell(man(v["revenue"]), d_man(v["revenue"], bv["revenue"])),
                cell(man(v["gp"]), d_man(v["gp"], bv["gp"])), cell(t_rate(rt), d_rate(rt, brt, "ポイント")),
                cell(man(v["left"]), d_man(v["left"], bv["left"])), lot(v["delivered"], bv["delivered"]), lot(u, bu)]

    def cost_line(name, x, b, ix):
        a = sum(x[i] for i in ix)
        return [name, "", "", "", cell(man(a), d_man(a, None if b is None else sum(b[i] for i in ix))), "", ""]   # 利益の欄だけ

    every = list(range(len(bk)))
    views = {}
    bcommon = {c["kind"]: c["values"] for c in bt["common"]} if bt else {}
    for pid, ix in [("all", every)] + [(b["label"], [i]) for i, b in enumerate(bk)]:
        cells = [["市場", "売上\n（万円）", "粗利\n（万円）", "粗利率", "市場の利益\n（共通費の前、万円）", "納品\n（lot）",
                  ("計画の終わりの" if pid == "all" else "四半期末の") + "\n未納（lot）"]]
        bold = [0]
        for j, r in enumerate(t["rows"] + [t["total"]]):
            if r["kind"] in ("region", "total"):
                bold.append(len(cells))
            cells.append(line(r, (bt["rows"] + [bt["total"]])[j] if bt else None, ix))
        cells.append(cost_line("共通・未配賦の費用（引く）", t["common_total"], bt["common_total"] if bt else None, ix))
        for c in t["common"]:
            cells.append(cost_line(f"　うち {cname[c['kind']]}", c["values"], bcommon.get(c["kind"]), ix))
        if t["unset"]:
            cells.append(["　うち 間接部門の人とAI", "", "", "", "未設定", "", ""])
        bold.append(len(cells))
        cells.append(cost_line("間接部門の費用を引く前の利益" if t["unset"] else "全体の残る利益" + tag, t["profit"],
                               bt["profit"] if bt else None, ix))
        views[pid] = {"cells": cells, "bold": bold, "end_col": None}
    sub = "市場の利益の合計−共通の費用＝全体の残る利益。間接部門の費用などは、どの市場にも割り振らない"
    if _has_delta(views):
        sub += "。数字の下は、最初の前提との差"
    return dict(out, computed=True, reasons=[], sub=sub, views=views,
                groups=[{"key": "period", "label": "期間", "default": "all",
                         "options": [{"id": "all", "label": "全期間"}] + [{"id": b["label"], "label": b["label"]} for b in bk]}],
                notes=MARKET_NOTES + [quarter_note(bk), VG.END_NOTE_LOW, ROUND_NOTE])


# ── 選ぶ表の、いま出す所（画面・道具・試験が同じものを使う） ─────────────────────
def pick(d: Optional[dict], chosen: Optional[Dict[str, str]] = None) -> tuple:
    """(選んだ id の並び, その表)。chosen に無い組・無い選択肢は、最初のもの。"""
    if not d or not d.get("views"):
        return [], None
    ids = []
    for gr in d["groups"]:
        x = (chosen or {}).get(gr["key"])
        ids.append(x if x in {o["id"] for o in gr["options"]} else gr["default"])
    return ids, d["views"]["|".join(ids)]


def _flat(x: str, head: bool) -> str:
    """表の 1 つの欄を 1 行に：2 行目は括弧に入れる（見出しの単位は、もともと括弧に入っている）。"""
    a, _n, b = x.strip().partition("\n")
    return a + (b if head and ("（" in b or a.endswith("の")) else f"（{b}）" if b else "")


def report_lines(d: Optional[dict]) -> List[str]:
    """道具の文：全部の選び方の表（数字の下の差は括弧で）。"""
    if not d:
        return []
    L = [f"  {d['title']}" + (f"（{d['sub']}）" if d.get("sub") else "")]
    if not d.get("views"):
        return L
    names = [{o["id"]: o["label"] for o in gr["options"]} for gr in d["groups"]]
    for key, v in d["views"].items():
        if names:
            L.append("    [" + "　".join(n[x] for n, x in zip(names, key.split("|"))) + "]")
        for i, row in enumerate(v["cells"]):
            only = not any(row[1:])                      # 見出しだけの行
            L.append("      " + (_flat(row[0], i == 0) if only else "　".join(_flat(x, i == 0) or "（空欄）" for x in row)))
    return L + ["    ※ " + x for x in d.get("notes", [])]
