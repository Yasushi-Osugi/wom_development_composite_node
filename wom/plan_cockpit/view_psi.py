# -*- coding: utf-8 -*-
"""
供給の画面の「数量編」の表（設計 段3 §3.3・§3.4・§4）。psi.PsiRun の表を、拠点の役割（nodes.csv）で並べるだけで、
計算規則は作らない。Tk を import しない（画面と道具が同じ表を使う）。

    text_values(plan, values)   文の中の値（demand_wk: など、§4.4）
    problem_text(text, vals)    判断の「なぜ問題か」の文
    quantity(plan, psi, ...)    製品ごとの結論の 1 文と、縦に並べる段（工場／工場の在庫／倉庫と DC／販路）
    scales(plan, psis)          段ごとの目盛（全部の選択肢と製品が収まる。前提と製品を変えても動かない）

工場の数字の読み元（FACTORY_SOURCE、§3.4）。show_as は表示のまとめ先で、列を足す意味ではない：
    生産（良品の完成）  製品に対応する Supply Point の P      要求      同じ Supply Point の S
    出荷                同じ Supply Point の実際の出荷        在庫      同じ Supply Point の I
    作れる量            capacity の、その工場・製品・週の shippable_soft（良品）
工場（mom）の P は原料の側の数なので、出さない。工場が 2 つ以上で 1 つの Supply Point に合流する製品は「未計算」。
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional

from wom.plan_cockpit import plan as PL
from wom.plan_cockpit.goods import buckets

FACTORY_SOURCE = {"production": "P", "request": "S", "ship": "ship", "inventory": "I"}   # どれも Supply Point の列
ROLE_LABEL = {"factory": "工場", "hub": "倉庫", "channel": "販路"}
PAD = 1.08
TITLE = "数量編：どの製品が、いつ、どこで足りないか（lot、週ごと）"
NOTES = ["要求は、下流が求めた量。出荷は、実際に出た量（計画の上の出荷で、実績ではない）。不足すると、この 2 つが違う",
         "作れる量は、良品の量（歩留まりを引いた後）",
         "工場の在庫は、完成した良品（Supply Point の週末の在庫）。工場を出た後、出荷の判定を待つ分は、倉庫の段に出す",
         "赤い週は、週末の未納（その週末までに求められて、まだ届いていない要求）がある週"]
BASE_NOTE = "灰色の点線は最初の前提（工場の生産・工場の在庫・販路の届かない量だけ。届かない量は、要求の週ごと）"


# ── 表示の形 ──────────────────────────────────────────────────────────
def num1(x: float) -> str:
    """小数 1 桁。小数が 0 なら省く。"""
    return f"{x:.1f}".removesuffix(".0")


def _month(w: str) -> str:
    d = dt.date.fromisocalendar(int(w[:4]), int(w[6:]), 1)
    return f"{d.year}年{d.month}月"


def _name(plan: dict, nid: str, names: Optional[dict] = None) -> str:
    return plan["names"].get(nid) or plan["sku_names"].get(nid) or (names or {}).get(nid) or nid


def _flow_index(plan: dict, weeks: List[str]) -> List[int]:
    f = set(plan["flow_weeks"])
    return [i for i, w in enumerate(weeks) if w in f]


def _mean(xs: List[Optional[float]], idx: List[int]) -> Optional[float]:
    v = [xs[i] for i in idx if i < len(xs)]
    return None if not v or any(x is None for x in v) else sum(v) / len(v)


def _requests(psi: dict, p: str) -> List[int]:
    """The market requests of a product per week (Σ S of its channels)."""
    ch = [psi["series"][p][c]["S"] for c in psi["channels"][p]]
    return [sum(x) for x in zip(*ch)] if ch else [0] * len(psi["weeks"])


def _one_factory(capable: Dict[str, dict], p: str) -> Optional[List[Optional[float]]]:
    """作れる量 of the only factory of a product; None with two or more (not split by a ratio)."""
    c = capable.get(p) or {}
    return next(iter(c.values())) if len(c) == 1 else None


def _first(xs) -> Optional[int]:
    return next((i for i, x in enumerate(xs) if x > 0), None)


def _first_unmet(psi: dict, p: str) -> str:
    f = [i for i in (_first(c["unmet"]) for c in psi["channels"][p].values()) if i is not None]
    return psi["weeks"][min(f)] if f else ""


# ── 文の中の値（§4.4） ─────────────────────────────────────────────────
def text_values(plan: dict, values: Optional[dict]) -> Dict[str, dict]:
    out: Dict[str, dict] = {}

    def lot(name, x):
        out[name] = {"kind": "lot", "value": x, "text": "未計算" if x is None else f"{num1(x)} lot"}
    if not values or not values.get("computed"):
        return out
    for p, n in (values.get("base_undelivered_by_sku") or {}).items():
        out[f"base_undelivered_sku:{p}"] = {"kind": "lot", "value": n, "text": f"{n:,} lot"}
    psi = values.get("psi")
    if not psi:
        return out
    idx = _flow_index(plan, psi["weeks"])
    for p in psi["products"]:
        lot(f"demand_wk:{p}", _mean(_requests(psi, p), idx))
        for pre, cap in (("capable_wk:", psi["capable"]), ("base_capable_wk:", values.get("base_capable") or {})):
            c = _one_factory(cap, p)
            lot(pre + p, None if c is None else _mean(c, idx))
        w = _first_unmet(psi, p)
        out[f"first_short_week:{p}"] = {"kind": "week", "value": w, "text": w or "無い"}
    return out


def problem_text(text: str, vals: Dict[str, dict], fill) -> str:
    """なぜ問題か。届かない週が無いとき、その週を書く文（「。」まで）は「計画の期間は全部届く」に替える。"""
    out = []
    for s in (text or "").split("。"):
        names = [m.group(1) for m in PL.PLACEHOLDER.finditer(s)]
        none = any(n.startswith("first_short_week:") and vals.get(n, {}).get("value") == "" for n in names)
        out.append("計画の期間は全部届く" if none else fill(s, vals))
    return "。".join(out)


# ── 段 ────────────────────────────────────────────────────────────────
def role_problems(plan: dict, psi: dict) -> List[str]:
    """Why the role table and the model do not fit (empty when they do)."""
    if not plan.get("nodes"):
        return ["計画のフォルダに nodes.csv（拠点の役割の表）が無い。node_id,role,show_as,order の表を置く"]
    table, model = {n["node_id"] for n in plan["nodes"]}, set(psi["kind"])
    out = []
    if model - table:
        out.append(f"モデルの拠点 {'・'.join(sorted(model - table))} が nodes.csv に無い（役割を書く。画面に出さないなら role を空にする）")
    if table - model:
        out.append(f"nodes.csv の拠点 {'・'.join(sorted(table - model))} がモデルに無い（行を消すか、名前を直す）")
    return out


def _line(label, values, style) -> dict:
    return {"label": label, "values": list(values), "style": style}


def panels(plan: dict, psi: dict, p: str, names: Optional[dict] = None) -> List[dict]:
    """The panels of one product, from the top: {key, title, bars, lines, red, unmet, base}. base: the series that is
    compared with the first premise ({label, values})."""
    ser, kind = psi["series"][p], psi["kind"]
    shown = [n for n in plan["nodes"] if n["role"] and n["node_id"] in ser]
    out = []
    keys = []
    for n in sorted(shown, key=lambda n: n["order"]):
        k = (n["role"], n["show_as"])
        if k not in keys:
            keys.append(k)
    for role, nid in keys:
        title = f"{ROLE_LABEL[role]}｜{_name(plan, nid, names)}"
        if role == "factory":
            group = [n["node_id"] for n in shown if n["role"] == role and n["show_as"] == nid]
            sps = [x for x in group if kind[x] == "supply_point"]
            moms = [x for x in ser if kind[x] == "mom"]
            if len(moms) != 1 or len(sps) != 1:
                why = (f"工場が {len(moms)} つあり、完成した量を工場ごとに分けられない" if len(moms) != 1 else
                       "nodes.csv で、この製品の Supply Point が工場にまとめられていない")
                out.append({"key": f"factory:{nid}", "title": title, "reason": f"未計算（{why}）"})
                continue
            s = {k: ser[sps[0]][b] for k, b in FACTORY_SOURCE.items()}
            cap = (psi["capable"].get(p) or {}).get(moms[0]) or [None] * len(psi["weeks"])
            out.append({"key": f"factory:{nid}", "title": title, "bars": _line("生産（良品）", s["production"], "bar"),
                        "lines": [_line("作れる量", cap, "capable"), _line("要求", s["request"], "request"),
                                  _line("出荷", s["ship"], "ship")],
                        "base": {"label": "生産（良品）", "values": s["production"]}})
            out.append({"key": f"factory_inv:{nid}", "title": f"工場の在庫｜{_name(plan, nid, names)}",
                        "bars": _line("在庫（週末）", s["inventory"], "inv_bar"), "lines": [],
                        "base": {"label": "在庫", "values": s["inventory"]}})
        elif role == "hub":
            s = ser[nid]
            out.append({"key": f"hub:{nid}", "title": title, "bars": _line("入荷", s["P"], "bar"),
                        "lines": [_line("出荷", s["ship"], "ship"), _line("在庫（週末）", s["I"], "inv")]})
        else:
            s, c = ser[nid], psi["channels"][p][nid]
            i = _first(c["unmet"])
            out.append({"key": f"channel:{nid}", "title": title, "bars": _line("仕入", s["P"], "bar"),
                        "lines": [_line("要求", s["S"], "request"), _line("出荷（販売）", s["ship"], "ship"),
                                  _line("在庫（週末）", s["I"], "inv")],
                        "red": [k for k, x in enumerate(c["unmet"]) if x > 0],
                        "unmet": "" if i is None else
                        f"{psi['weeks'][i]}から未納（週末の未納は最大{max(c['unmet']):,} lot、計画の期間に"
                        f"{c['backlog_end']:,} lotが届かない）",
                        "base": {"label": "届かない量", "values": c["undelivered"]}})
    return out


def _panel_max(x: dict) -> float:
    if "reason" in x:
        return 0.0
    ls = [x["bars"]] + x["lines"] + ([x["base"]] if x.get("base") else [])
    return max([v for s in ls for v in s["values"] if v is not None], default=0.0)


def scales(plan: dict, psis: List[Optional[dict]]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for psi in psis:
        if not psi or role_problems(plan, psi):
            continue
        for p in psi["products"]:
            for x in panels(plan, psi, p):
                out[x["key"]] = max(out.get(x["key"], 1.0), _panel_max(x) * PAD)
    return out


# ── 結論の 1 文 ───────────────────────────────────────────────────────
def conclusion(plan: dict, psi: dict, p: str, names: Optional[dict] = None) -> str:
    """能力を超えるか（要求と作れる量）と、届くか（要求の ID）を、分けて言う。超過は、しきい値で消さない。"""
    weeks, nm = psi["weeks"], _name(plan, p, names)
    unmet = _first_unmet(psi, p)
    cap = _one_factory(psi["capable"], p)
    if cap is None or any(c is None for c in cap):
        over, head = False, f"{nm}は、作れる量が未計算（工場が 1 つでないか、能力が未設定）"
    else:
        ex = [d - c for d, c in zip(_requests(psi, p), cap)]
        wk = [i for i, x in enumerate(ex) if x > 0]
        over = bool(wk)
        avg = _mean(ex, _flow_index(plan, weeks))
        if not over:
            head = f"{nm}は、需要が作れる量の中に収まる"
        elif avg is not None and avg > 0:
            head = f"{nm}は{_month(weeks[wk[0]])}から、需要が作れる量を週{num1(avg)} lot超える"
        else:
            head = (f"{nm}は、需要が作れる量にほぼ収まるが、{_month(weeks[wk[0]])}から{len(wk)}週だけ、"
                    f"最大{num1(max(ex))} lot超える")
    # 在庫で補ったと言うのは、工場に作り置きがあるときだけ（販路ごとに届くまでの週が違い、在庫なしで間に合うこともある）
    stock = any(max(s["I"], default=0) > 0 for nd, s in psi["series"][p].items() if psi["kind"][nd] == "supply_point")
    cover = "先に作った在庫で"
    if not unmet:
        return head + (f"。{cover}補い、計画の期間は全部届く" if over and stock else
                       "。工場の作り置きは使わずに、計画の期間は全部届く" if over else "。計画の期間は全部届く")
    where = "・".join(f"{_name(plan, c, names)}{x['backlog_end']:,}" for c, x in _channels(plan, psi, p)
                      if x["backlog_end"])
    n = sum(x["backlog_end"] for x in psi["channels"][p].values())
    tail = f"{unmet}（{_month(unmet)}）から"
    if n:
        tail += f"届かない要求が出て、計画の期間に{n:,} lotが届かない。届かないのは、{where} lot"
    else:
        tail += "遅れて届く要求があるが、計画の期間には全部届く"
    return head + (f"。{cover}補うが、" if over and stock else "。") + tail


def _channels(plan: dict, psi: dict, p: str) -> List[tuple]:
    order = {n["node_id"]: n["order"] for n in plan["nodes"]}
    return sorted(psi["channels"][p].items(), key=lambda kv: order.get(kv[0], 0))


def _quarter_note(weeks: List[str]) -> str:
    b = next((b for b in buckets(weeks) if b["quarter"] == 1), None)
    s = "四半期は ISO 週の 13 週ごとで、暦の月とは少し違う"
    if b:
        d = dt.date.fromisocalendar(int(b["weeks"][-1][:4]), int(b["weeks"][-1][6:]), 7)
        s += f"（例：{b['year']}年の第1四半期は {b['weeks'][-1]} の{d.month}月{d.day}日まで）"
    return s


def default_product(plan: dict, psi: dict, decisions: List[dict]) -> str:
    """最初に開く製品：供給の見直す判断の「なぜ問題か」に書かれた製品 → 届かない製品 → 表の最初。"""
    prods = psi["products"]
    raw = {d["id"]: d.get("problem", "") + d["note"] + d["question"] for d in plan["decisions"]}
    for d in decisions:
        if d["screen"] == "supply" and d["state"] == "見直す":
            hit = [p for p in prods if f":{p}}}" in raw.get(d["id"], "")]
            if hit:
                return hit[0]
    return next((p for p in prods if _first_unmet(psi, p)), prods[0])


def quantity(plan: dict, psi: Optional[dict], base: Optional[dict], ylim: Dict[str, float], decisions: List[dict],
             names: Optional[dict] = None) -> dict:
    """base: the PSI of the first premise when the selection differs from it, else None."""
    if not psi:
        return {"computed": False, "title": TITLE, "reasons": ["エンジンの PSI が読めていない"]}
    why = role_problems(plan, psi)
    if why:
        return {"computed": False, "title": TITLE, "reasons": why}
    weeks = psi["weeks"]
    items, differs = [], False
    for p in psi["products"]:
        ps = panels(plan, psi, p, names)
        bs = {x["key"]: x for x in panels(plan, base, p, names)} if base is not None and p in base["series"] \
            and base["weeks"] == weeks else {}
        for x in ps:
            x["ylim"] = round(max(ylim.get(x["key"], 1.0), 1.0), 6)
            cur, b = x.get("base"), bs.get(x["key"], {}).get("base")
            x["baseline"] = dict(b, label=f"最初の前提の{b['label']}") if cur and b and b["values"] != cur["values"] else None
            differs = differs or x["baseline"] is not None
        items.append({"id": p, "name": _name(plan, p, names), "conclusion": conclusion(plan, psi, p, names),
                      "panels": ps})
    bk = buckets(weeks)
    pos = {w: i for i, w in enumerate(weeks)}
    notes = ([BASE_NOTE] if differs else []) + NOTES
    if plan.get("quantity_note"):
        notes.append(plan["quantity_note"])
    notes.append(_quarter_note(weeks))
    return {"computed": True, "title": TITLE, "weeks": weeks, "ticks": [[pos[b["weeks"][0]], b["label"]] for b in bk],
            "default": default_product(plan, psi, decisions), "items": items, "notes": notes}


# ── 道具の文（四半期の表） ─────────────────────────────────────────────
def report_lines(q: dict) -> List[str]:
    L = ["  " + q["title"]]
    if not q["computed"]:
        return L + ["    理由：" + x for x in q["reasons"]]
    bk = buckets(q["weeks"])
    pos = {w: i for i, w in enumerate(q["weeks"])}

    def row(s, stock):
        out = []
        for b in bk:
            v = [s["values"][pos[w]] for w in b["weeks"]]
            out.append("―" if any(x is None for x in v) else f"{num1(v[-1] if stock else sum(v))}")
        return "　".join(out)
    for it in q["items"]:
        L.append(f"    [{it['name']}] {it['conclusion']}")
        L.append("      四半期（合計。在庫は期末）　" + "　".join(b["label"] for b in bk))
        for x in it["panels"]:
            if "reason" in x:
                L.append(f"      {x['title']}　{x['reason']}")
                continue
            for s in [x["bars"]] + x["lines"] + ([x["baseline"]] if x["baseline"] else []):
                L.append(f"      {x['title']}　{s['label']}　{row(s, '在庫' in s['label'])}")
            if x.get("unmet"):
                L.append(f"      {x['title']}　{x['unmet']}")
    return L + ["    ※ " + x for x in q["notes"]]
