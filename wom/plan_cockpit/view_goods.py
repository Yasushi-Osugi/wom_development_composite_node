# -*- coding: utf-8 -*-
"""
段2「モノの動きが見える」の表（設計 段2 §2〜§5）。全体の「モノ」、供給の画面、需要の画面、固定した目盛を作る。
数字は goods.load の集計をそのまま使い、新しい計算規則は作らない。Tk を import しない（画面と道具が同じ表を使う）。

    derive(plan, g)            四半期ごとの合計（1 週あたりの需要と作れる量、稼働率、在庫）と、流れの期間の数字
    scales(plan, all_values, overheads)   全部の選択肢が収まる目盛（前提を変えても動かさない）
    overview_goods / supply / demand      画面ごとの表
    waterfall             資金の画面の、金額の流れ（売上から残る利益まで）

名前（製品・拠点・販路）は計画の表（plan.csv の sku_name:・name:）から引く。無ければ ID のまま。コードに書かない。
"""
from __future__ import annotations

from typing import Dict, List, Optional

import datetime as dt

BAL_TOL = 0.05          # 需要が作れる量を 5% 超えたら「足りない」（それ以下は「ほぼ釣り合う」）
BUSY = 0.9              # 負荷 90% 以上は「ほぼ手いっぱい」
FLAT = 0.05             # 頂点から 5% 以内は「横ばい」
PAD = 1.08              # 目盛の余白

END_NOTE = "計画の終わりの影響：最後の四半期は、計画の後の需要が無いので、生産と稼働率が低く出る（色を薄くした）"
UTIL_NOTE = "稼働率100%は「良い」ではなく「余裕が無い」とも読める。負荷と並べて見る（色で良し悪しを付けない）"
GP_NOTE_1 = "工場の粗利は、社内で決めた価格（振替価格）による。販路の粗利と足さない（同じ利益を二度数える）"
GP_NOTE_2 = ("今のモデルでは、振替価格と1個あたりの原価が一定。稼働率が下がっても、原価は上がらない。だから粗利率は時期で"
             "変わらない。稼働率の低下による損は、この画面では見えない")
LEFT_NOTE = ("販路の利益＝粗利−販売の費用（店・広告・運賃・倉庫）。増産の費用と間接部門の費用は引く前。"
             "販路の合計は、事業の利益（増産と間接部門の費用を引く前）と同じ")
END_NOTE_LOW = "計画の終わりの影響：最後の四半期は、計画の後の需要が無いので低く出る"
PROV = "（仮）"
NEXT_4P = "施策の内容は、次の段で作ります"
FAMILY_LABEL = {"sga_cost": "販売と管理", "marketing_cost": "広告と販促", "freight": "運賃と倉庫",
                "warehouse_cost": "運賃と倉庫", "tariff": "運賃と倉庫"}
WATERFALL_ORDER = ["販売と管理", "広告と販促", "運賃と倉庫", "その他の販売の費用"]


# ── 表示の形 ──────────────────────────────────────────────────────────
def n1(x: float) -> str:
    """1 週あたりの lot：整数に近ければ整数、そうでなければ小数 1 桁。"""
    return f"{int(round(x))}" if abs(x - round(x)) < 0.05 else f"{x:.1f}"


def week_month(w: str) -> str:
    d = dt.date.fromisocalendar(int(w[:4]), int(w[6:]), 1)
    return f"{d.year}年{d.month}月"


def oku_short(yen: float) -> str:
    x = yen / 1e8
    return f"{x:.2f}" if 0 < abs(x) < 0.1 else f"{x:.1f}"


def window_text(weeks: List[str]) -> str:
    if not weeks:
        return ""
    a, b = weeks[0], weeks[-1]
    if a[:4] == b[:4]:
        if a[6:] == "01" and int(b[6:]) >= 52:
            return f"{a[:4]}年"
        if a[6:] == "27" and int(b[6:]) >= 52:
            return f"{a[:4]}年後半"
        if a[6:] == "01" and b[6:] == "26":
            return f"{a[:4]}年前半"
    return f"{a}〜{b}"


def name_of(plan: dict, node: str) -> str:
    """計画の表の名前（name:・sku_name:）→ 計画の木の説明（sc_tree_master.csv の description）→ ID。"""
    return (plan["names"].get(node) or plan["sku_names"].get(node) or plan.get("_tree_names", {}).get(node)
            or node)


def _with_tree(plan: dict, g: dict) -> dict:
    return dict(plan, _tree_names=g.get("names") or {})


def _pct(x: Optional[float]) -> Optional[float]:
    return None if x is None else round(x * 100, 1)


def _ticks(buckets: List[dict]) -> List[list]:
    out = []
    for i, b in enumerate(buckets):
        if b["quarter"] == 0:
            out.append([i, b["label"]])
        elif b["quarter"] == 1 or i == 0:
            out.append([i, f"{b['year']}年"])
    return out


# ── 集計からの数字 ────────────────────────────────────────────────────
def derive(plan: dict, g: dict) -> dict:
    """Totals by quarter (per week), the flow window, the statuses (no new rules: sums and ratios only)."""
    P = g["products"]
    bk = g["buckets"]
    nb = len(bk)

    def tot(d):
        return [sum(d[p][i] for p in P) for i in range(nb)]

    n = [b["n"] for b in bk]
    dem, cap, made = tot(g["demand"]), tot(g["capacity"]), tot(g["made"])
    out = {"labels": [b["label"] for b in bk], "ticks": _ticks(bk), "end": nb - 1,
           "demand_pw": [dem[i] / n[i] for i in range(nb)], "cap_pw": [cap[i] / n[i] for i in range(nb)],
           "util": [(made[i] / cap[i] * 100 if cap[i] > 0 else None) for i in range(nb)],
           "util_p": {p: [(g["made"][p][i] / g["capacity"][p][i] * 100 if g["capacity"][p][i] > 0 else None)
                          for i in range(nb)] for p in P},
           "demand_pw_p": {p: [g["demand"][p][i] / n[i] for i in range(nb)] for p in P},
           "cap_pw_p": {p: [g["capacity"][p][i] / n[i] for i in range(nb)] for p in P},
           "inv": list(g["inventory_total_max_by_bucket"]), "inv_p": dict(g["inventory_max_by_bucket"]),
           "ship": dict(g["factory_ship"]), "ship_total": tot(g["factory_ship"]),
           "gp": dict(g["factory_gp"]), "gp_total": tot(g["factory_gp"])}
    f = g["flow"]
    fd = sum(f["demand_per_week"].values())
    fc = sum(f["capacity_per_week"].values())
    out["flow_demand"], out["flow_cap"] = fd, fc
    loads = [x for x in f["load"].values() if x is not None]
    if fc > 0 and fd > fc * (1 + BAL_TOL):
        status = "neck"
    elif loads and max(loads) >= BUSY:
        status = "busy"
    else:
        status = "spare"
    out["status"] = status
    out["short_pw"] = max(fd - fc, 0.0)
    # 需要の頂点
    pk = max(out["demand_pw"]) if nb else 0.0
    first = next((i for i, x in enumerate(out["demand_pw"]) if pk > 0 and x >= pk * (1 - FLAT / 2)), None)
    out["demand_peak"], out["demand_peak_i"] = pk, first
    out["demand_flat_after"] = bool(first is not None and all(abs(x - pk) <= pk * FLAT
                                                               for x in out["demand_pw"][first:]))
    # 需要が作れる量を超える最初の四半期（合計）
    out["over"] = [cap_pw > 0 and d > cap_pw * (1 + BAL_TOL) for d, cap_pw in zip(out["demand_pw"], out["cap_pw"])]
    out["first_over"] = next((i for i, x in enumerate(out["over"]) if x), None)
    short = [(p, s) for p, s in g["shortage"].items() if s["total"] > 0]
    out["first_short_week"] = min((s["first_week"] for _p, s in short), default="")
    return out


def demand_sentence(d: dict, g: dict) -> str:
    if d["demand_peak_i"] is None:
        return "計画の期間に需要が無い"
    b = g["buckets"][d["demand_peak_i"]]
    s = f"需要は{b['month']}に週{int(round(d['demand_peak']))} lotまで増え"
    return s + ("、その後は横ばい" if d["demand_flat_after"] else "る")


def supply_sentence(d: dict) -> str:
    if d["status"] == "neck":
        return f"工場がネック。毎週約{int(round(d['short_pw']))} lot足りない"
    if d["status"] == "busy":
        return "工場は、ほぼ手いっぱい"
    return "工場の能力に余裕がある"


def goods_sentence(d: dict, g: dict) -> str:
    """全体の「モノ」の題。"""
    if d["first_over"] is not None:
        return f"{g['buckets'][d['first_over']]['year']}年から作る量が足りず、在庫を食いつぶす"
    if d["status"] in ("neck", "busy"):
        return "需要と作る量が、ほぼ釣り合う"
    return "作る量に余裕がある"


# ── 目盛（全部の選択肢が収まる範囲に固定する） ──────────────────────────
def scales(plan: dict, goods_list: List[dict]) -> dict:
    from wom.plan_cockpit.view_quarters import rate_scale
    ds = [(g, derive(plan, g)) for g in goods_list if g and g.get("computed")]
    if not ds:
        return {}

    def mx(fn):
        return max([fn(g, d) for g, d in ds] + [1.0]) * PAD

    P = sorted({p for g, _d in ds for p in g["products"]})
    return {
        "pw": mx(lambda g, d: max(d["demand_pw"] + d["cap_pw"])),
        "inv": mx(lambda g, d: max(d["inv"])),
        "pw_p": mx(lambda g, d: max(max(d["demand_pw_p"][p] + d["cap_pw_p"][p]) for p in g["products"])),
        "inv_p": mx(lambda g, d: max(max(d["inv_p"][p]) for p in g["products"])),
        "ship": mx(lambda g, d: max(d["ship_total"])),
        "gp": mx(lambda g, d: max(d["gp_total"])) / 1e4,
        "ch_rev": mx(lambda g, d: max(sum(c["revenue_by_bucket"][i] for c in g["channels"])
                                      for i in range(len(g["buckets"])))) / 1e4,
        "ch_gp": mx(lambda g, d: max(sum(c["gp_by_bucket"][i] for c in g["channels"])
                                     for i in range(len(g["buckets"])))) / 1e4,
        "waterfall": mx(lambda g, d: g["revenue_external"]) / 1e8,
        "ch_rate": rate_scale([g for g, _d in ds]),
        "products": P,
    }


# ── 全体の「モノ」 ─────────────────────────────────────────────────────
def overview_goods(plan, g, d, base, sc) -> dict:
    """base: (g, d) of the first premise when it differs, else None."""
    if not g or not g.get("computed"):
        return {"computed": False, "title": "モノ：数字を出せません",
                "reasons": (g or {}).get("reasons") or ["計算結果が無い"]}
    out = {"computed": True, "title": "モノ：" + goods_sentence(d, g),
           "sub": "上は1週あたりの需要と、工場で作れる量。中は工場の稼働率。下は工場の在庫（四半期の最大、lot）",
           "labels": d["labels"], "ticks": d["ticks"], "end": d["end"],
           "demand_pw": [round(x, 3) for x in d["demand_pw"]], "cap_pw": [round(x, 3) for x in d["cap_pw"]],
           "over": d["over"], "util": [None if x is None else round(x, 1) for x in d["util"]],
           "inv": d["inv"], "ylim": {"pw": sc.get("pw", 1.0), "inv": sc.get("inv", 1.0), "util": 100.0 * PAD},
           "demand_label": f"需要 {n1(d['flow_demand'])}", "cap_label": f"作れる量 {n1(d['flow_cap'])}",
           "inv_label": f"工場の在庫　最大{int(round(g['inventory_max']['lots'])):,} lot",
           "notes": [UTIL_NOTE, END_NOTE], "baseline": None}
    if base is not None:
        bg, bd = base
        if bd["demand_pw"] != d["demand_pw"] or bd["inv"] != d["inv"] or bd["util"] != d["util"]:
            out["baseline"] = {"demand_pw": [round(x, 3) for x in bd["demand_pw"]], "inv": bd["inv"],
                               "util": [None if x is None else round(x, 1) for x in bd["util"]]}
            out["sub"] += "。点線は最初の前提"
    return out


# ── 供給 ──────────────────────────────────────────────────────────────
def supply(plan, g, d, base, sc, decisions) -> dict:
    out = {"decisions": [x for x in decisions if x["screen"] == "supply"]}
    if not g or not g.get("computed"):
        out.update(computed=False, headline="供給：数字を出せません",
                   reasons=(g or {}).get("reasons") or ["計算結果が無い"])
        return out
    plan = _with_tree(plan, g)
    P = g["products"]
    f = g["flow"]
    win = window_text(plan["flow_weeks"])
    sent = supply_sentence(d)
    ye = g["inventory_year_end"]
    y1 = plan["flow_weeks"][-1][:4]
    y0 = str(int(y1) - 1)
    dec = ye.get(y0) is not None and ye.get(y1) is not None and ye[y1] < ye[y0]
    if d["status"] == "neck":
        head = sent.replace("足りない", "足りず、在庫を食いつぶす") if dec else sent
    elif d["status"] == "busy":
        head = f"{sent}。工場の在庫は最大{int(round(g['inventory_max']['lots'])):,} lot"
    else:
        head = sent
    out.update(computed=True, headline=head, sub=f"モノの流れ。{win}の、1週あたりのlot")
    # 1. モノの流れ
    loads = []
    for p in P:
        x = f["load"][p]
        loads.append({"name": name_of(plan, p), "pct": None if x is None else round(x * 100),
                      "text": "未計算" if x is None else f"{round(x * 100)}%", "over": bool(x is not None and x > 1 + 1e-9)})
    status_text = {"neck": "ここがネック", "busy": "ほぼ手いっぱい", "spare": "余裕がある"}[d["status"]]
    inv_lines = [f"{y}年末　{int(round(ye[y])):,} lot" for y in (y0, y1) if y in ye]
    chg = ""
    if ye.get(y0) is not None and ye.get(y1) is not None:
        dv = int(round(ye[y1] - ye[y0]))
        chg = f"1年で{abs(dv):,} lot{'減る' if dv < 0 else '増える'}" if dv else "1年で変わらない"
    markets = []
    order = {k: i for i, k in enumerate(plan["names"])}
    for m in f["markets"]:
        cl = sorted(m["channels"], key=lambda c: order.get(c["node"], len(order)))
        chs = "・".join(f"{name_of(plan, c['node'])} {n1(c['per_week'])}" for c in cl)
        lts = sorted({c["lt"] for c in m["channels"]})
        lt = f"届くまで{m['lt']}週" + ("＋" + "・".join(f"{x}週" for x in lts) if lts and lts != [0] else "")
        markets.append({"name": name_of(plan, m["node"]), "per_week": n1(m["per_week"]), "lt": lt, "channels": chs})
    out["flow"] = {"material": "・".join(name_of(plan, x) for x in g["materials"]) or "原料",
                   "in_per_week": n1(f["made_per_week"]),
                   "factory": name_of(plan, g["factory"]), "status": status_text, "neck": d["status"] == "neck",
                   "loads": loads, "load_note": "設備の負荷（需要÷作れる量）。縦線が100%",
                   "inventory_title": "工場の在庫", "inventory_lines": inv_lines, "inventory_change": chg,
                   "out_per_week": n1(sum(m["per_week"] for m in f["markets"])), "markets": markets}
    # 2. 需給の釣り合い（製品ごと）
    bal = []
    for p in P:
        s = g["shortage"][p]
        if s["total"] > 0:
            st, alert = f"{week_month(s['first_week'])}から不足（合計{s['total']:,} lot）", True
        else:
            st, alert = "計画の期間は全部届く", False
        caps = []
        for i, x in enumerate(d["cap_pw_p"][p]):
            if i == d["end"] and len(d["cap_pw_p"][p]) > 1:
                continue
            v = n1(x)
            if not caps or caps[-1] != v:
                caps.append(v)
        item = {"name": name_of(plan, p), "status": st, "alert": alert,
                "demand_pw": [round(x, 3) for x in d["demand_pw_p"][p]],
                "cap_pw": [round(x, 3) for x in d["cap_pw_p"][p]], "inv": g["inventory_max_by_bucket"][p],
                "demand_label": f"需要 {n1(f['demand_per_week'][p])}", "cap_label": "作れる量 " + "→".join(dict.fromkeys([caps[0], caps[-1]])),
                "inv_label": f"在庫 最大{int(round(g['inventory_max_by_product'][p])):,} lot", "baseline": None}
        if base is not None:
            bg, bd = base
            if p in bd["demand_pw_p"] and (bd["demand_pw_p"][p] != d["demand_pw_p"][p]
                                            or bg["inventory_max_by_bucket"][p] != g["inventory_max_by_bucket"][p]):
                item["baseline"] = {"demand_pw": [round(x, 3) for x in bd["demand_pw_p"][p]],
                                    "inv": bg["inventory_max_by_bucket"][p]}
        bal.append(item)
    out["balance"] = {"title": "需給の釣り合い：どの製品が、いつ足りなくなるか",
                      "sub": "上は1週あたりの需要と、作れる量（黒い線）。赤は、作れる量を超えた分。下は工場の在庫（四半期の最大）"
                             + ("。点線は最初の前提" if any(b["baseline"] for b in bal) else ""),
                      "items": bal, "ticks": d["ticks"], "end": d["end"],
                      "ylim": {"pw": sc.get("pw_p", 1.0), "inv": sc.get("inv_p", 1.0)}}
    # 3. 工場の稼働率と出荷
    us = {"title": "工場の稼働率と出荷", "sub": "四半期ごと。棒は工場の出荷（lot、製品ごと）、線は稼働率（作った量÷作れる量）",
          "labels": d["labels"], "ticks": d["ticks"], "end": d["end"],
          "series": [{"name": name_of(plan, p), "ship": d["ship"][p],
                      "util": [None if x is None else round(x, 1) for x in d["util_p"][p]]} for p in P],
          "util_total": [None if x is None else round(x, 1) for x in d["util"]],
          "ylim": {"ship": sc.get("ship", 1.0), "util": 100.0 * PAD}, "notes": [UTIL_NOTE, END_NOTE], "baseline": None}
    if base is not None and (base[1]["util"] != d["util"] or base[1]["ship_total"] != d["ship_total"]):
        us["baseline"] = {"util_total": [None if x is None else round(x, 1) for x in base[1]["util"]],
                          "ship_total": base[1]["ship_total"]}
        us["sub"] += "。点線は最初の前提"
    out["util_ship"] = us
    # 4. 工場の出荷時点の粗利
    rates = []
    for p in P:
        r = sum(g["factory_revenue"][p])
        rates.append(f"{name_of(plan, p)} {sum(g['factory_gp'][p]) / r * 100:.1f}%" if r else f"{name_of(plan, p)} 未計算")
    total = sum(d["gp_total"])
    fg = {"title": "工場の出荷時点の粗利", "sub": "四半期ごと（万円、製品ごとの積み上げ）。社内の振替価格−工場の原価",
          "labels": d["labels"], "ticks": d["ticks"], "end": d["end"],
          "series": [{"name": name_of(plan, p), "gp": [round(x / 1e4, 3) for x in d["gp"][p]]} for p in P],
          "rates": "粗利率：" + "・".join(rates), "total": f"全期間 {total / 1e8:.2f}億円（{round(total):,}円）",
          "ylim": sc.get("gp", 1.0), "notes": [GP_NOTE_1, GP_NOTE_2, END_NOTE], "baseline": None}
    if base is not None and base[1]["gp_total"] != d["gp_total"]:
        fg["baseline"] = {"gp_total": [round(x / 1e4, 3) for x in base[1]["gp_total"]]}
        fg["sub"] += "。点線は最初の前提の合計"
    out["factory_gp"] = fg
    return out


# ── 資金：金額の流れ（売上から、会社全体に残る利益まで） ────────────────────────
WATERFALL_TITLE = "金額：売上は、どこへ流れて、いくら残るか（億円）"
# 資金の累計と残る利益が同じ画面に並ぶので、違いを書く（どの事業でも同じ意味。数字は入れない）
WATERFALL_NOTE = ("残る利益は、売上から費用を引いたもの。資金の累計は、期間中に入金と支払が済んだお金。"
                  "差は、期末に残る売掛金や在庫と、まだ払っていない買掛金など、お金の出入りがまだ済んでいない分です。")


def waterfall(plan, g, values, oh_total, prov, sc) -> dict:
    if not g or not g.get("computed"):
        return {"computed": False, "title": WATERFALL_TITLE, "reasons": (g or {}).get("reasons") or ["計算結果が無い"]}
    fam: Dict[str, float] = {}
    for k, v in g["expense_by_family"].items():
        lb = FAMILY_LABEL.get(k, "その他の販売の費用")
        fam[lb] = fam.get(lb, 0.0) + v
    rows = [{"label": "売上", "value": g["revenue_external"], "kind": "total"},
            {"label": "仕入と製造", "value": -g["cogs_group"], "kind": "cost"}]
    rows += [{"label": lb, "value": -fam[lb], "kind": "cost"} for lb in WATERFALL_ORDER if lb in fam]
    raise_name = "・".join(dict.fromkeys(r.get("display_name") or r["cost_item"] for r in plan["cost_rows"])) or "案の追加費用"
    rows.append({"label": raise_name, "value": -values["raise_cost"], "kind": "cost"})
    if oh_total is not None:
        rows.append({"label": "間接部門の人とAI" + ("（仮）" if prov else ""), "value": -oh_total, "kind": "overhead"})
    left = sum(r["value"] for r in rows)
    want = values["profit_before"] - (oh_total or 0.0)
    if abs(left - want) > 1.0:
        return {"computed": False, "title": WATERFALL_TITLE,
                "reasons": [f"金額の流れの合計 {left:,.0f} 円が、残る利益 {want:,.0f} 円と合わない"]}
    rows.append({"label": "残る利益" + ("（仮）" if prov else ""), "value": left, "kind": "total"})
    for r in rows:
        r["text"] = ("−" if r["value"] < 0 else "") + oku_short(abs(r["value"]))
        r["value"] = round(r["value"], 2)
    note = "" if oh_total is not None else "間接部門の費用は入れていない"
    return {"computed": True, "title": WATERFALL_TITLE, "rows": rows,
            "xmax": sc.get("waterfall", 1.0), "note": note, "notes": [WATERFALL_NOTE]}


# ── 需要（4P）：販路の数字 ─────────────────────────────────────────────
def channel_order(plan: dict, g: dict) -> List[dict]:
    order = {k: i for i, k in enumerate(plan["names"])}
    return sorted(g["channels"], key=lambda c: (order.get(c["node"], len(order)), g["channels"].index(c)))


def demand(plan, g, d, base, sc, decisions, values=None, oh=None, prov=False, base_values=None) -> dict:
    """values・oh・base_values（値, 間接部門の費用）は、市場の表（段4）に使う。"""
    from wom.plan_cockpit import view_quarters as VQ
    out = {"decisions": [x for x in decisions if x["screen"] == "demand"], "sub": "販路ごとの数字。" + NEXT_4P}
    if not g or not g.get("computed"):
        out.update(computed=False, headline="需要：数字を出せません", reasons=(g or {}).get("reasons") or ["計算結果が無い"])
        return out
    plan = _with_tree(plan, g)
    chs = channel_order(plan, g)
    names = [name_of(plan, c["node"]) for c in chs]
    a = max(chs, key=lambda c: c["gross_profit"])
    b = max(chs, key=lambda c: c["left"])
    if a["node"] != b["node"]:
        head = (f"粗利は{name_of(plan, a['node'])}が一番大きいが、販売の費用を引いた後は"
                f"{name_of(plan, b['node'])}が一番大きい")
    else:
        head = f"{name_of(plan, a['node'])}が、粗利でも、販売の費用を引いた後でも一番大きい"
    out.update(computed=True, headline=head)
    bch = {c["node"]: c for c in base[0]["channels"]} if base is not None else {}
    common = {"labels": d["labels"], "ticks": d["ticks"], "end": d["end"], "notes": [END_NOTE_LOW]}
    rv = dict(common, title="販路ごとの売上", sub="四半期ごと（万円、販路ごとの積み上げ）",
              series=[{"name": n, "values": [round(x / 1e4, 3) for x in c["revenue_by_bucket"]]} for n, c in zip(names, chs)],
              ylim=sc.get("ch_rev", 1.0), baseline=None)
    gp = dict(common, title="販路ごとの粗利", sub="四半期ごと（万円、販路ごとの積み上げ）。粗利＝外部への売上−グループの原価",
              series=[{"name": n, "values": [round(x / 1e4, 3) for x in c["gp_by_bucket"]]} for n, c in zip(names, chs)],
              ylim=sc.get("ch_gp", 1.0), baseline=None,
              rates="粗利率：" + "・".join(f"{n} {c['gross_profit'] / c['revenue'] * 100:.1f}%" if c["revenue"] else f"{n} 未計算"
                                          for n, c in zip(names, chs)))
    if base is not None:
        nb = len(d["labels"])
        tb = [sum(c["revenue_by_bucket"][i] for c in base[0]["channels"]) for i in range(nb)]
        tg = [sum(c["gp_by_bucket"][i] for c in base[0]["channels"]) for i in range(nb)]
        if tb != [sum(c["revenue_by_bucket"][i] for c in chs) for i in range(nb)]:
            rv["baseline"] = [round(x / 1e4, 3) for x in tb]
            rv["sub"] += "。点線は最初の前提の合計"
        if tg != [sum(c["gp_by_bucket"][i] for c in chs) for i in range(nb)]:
            gp["baseline"] = [round(x / 1e4, 3) for x in tg]
            gp["sub"] += "。点線は最初の前提の合計"
    out["revenue"], out["gross_profit"] = rv, gp
    # 段4：四半期の粗利率・四半期の表・市場の表
    out["gp_rate"] = VQ.gp_rate(names, chs, d, g, base, sc)
    out["quarters"] = VQ.channel_quarters(names, chs, d, g, base)
    out["markets"] = VQ.markets(plan, g, values or {}, oh, prov,
                                (base[0],) + tuple(base_values) if base is not None and base_values is not None else None)

    def yen(x):
        return f"{round(x):,}"

    def delta(x, bx):
        if bx is None or abs(x - bx) <= 0.5:
            return ""
        return f"{'+' if x > bx else '−'}{round(abs(x - bx) / 1e4):,}万円"

    rows = []
    for n, c in zip(names, chs):
        bc = bch.get(c["node"])
        rows.append({"name": n, "revenue": yen(c["revenue"]), "gross_profit": yen(c["gross_profit"]),
                     "rate": f"{c['gross_profit'] / c['revenue'] * 100:.1f}%" if c["revenue"] else "未計算",
                     "left": yen(c["left"]), "left_rank": 0,
                     "delta": {k: delta(c[k], bc[k] if bc else None) for k in ("revenue", "gross_profit", "left")}})
    for i, c in enumerate(sorted(range(len(chs)), key=lambda k: -chs[k]["left"])):
        rows[c]["left_rank"] = i + 1
    tot = {k: sum(c[k] for c in chs) for k in ("revenue", "gross_profit", "left")}
    btot = {k: sum(c[k] for c in base[0]["channels"]) for k in tot} if base is not None else {}
    total = {"name": "合計", "revenue": yen(tot["revenue"]), "gross_profit": yen(tot["gross_profit"]),
             "rate": f"{tot['gross_profit'] / tot['revenue'] * 100:.1f}%" if tot["revenue"] else "",
             "left": yen(tot["left"]), "delta": {k: delta(tot[k], btot.get(k)) for k in tot}}
    out["table"] = {"title": "販路ごとのまとめ（全期間、円）", "head": ["販路", "売上", "粗利", "粗利率", "販路の利益"],
                    "rows": rows, "total": total, "notes": [LEFT_NOTE],
                    "order_text": "販路の利益の大きい順：" + "・".join(names[k] for k in sorted(range(len(chs)),
                                                                                    key=lambda k: -chs[k]["left"]))}
    years = sorted({y for c in chs for y in c["revenue_by_year"]})
    out["years"] = {"title": "年ごとの売上（万円）", "head": ["販路"] + [f"{y}年" for y in years],
                    "rows": [[n] + [f"{round(c['revenue_by_year'].get(y, 0) / 1e4):,}" for y in years]
                             for n, c in zip(names, chs)]}
    return out
