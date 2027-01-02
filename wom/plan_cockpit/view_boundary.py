# -*- coding: utf-8 -*-
"""
資金の画面の下の「判断の境目」の表と文（第 2 段 A の設計 §7）。束（boundary.py）の値を並べるだけで、計画も財務も計算しない。
Tk を import しない（画面と道具が同じ表を使う）。

    read(plan)               束の定義と束を読む（読めない・古いときは、理由を持つ）
    build(plan, data, sel)   Q1（需要の境目）と Q2（始まりの週）の図・表・文。sel は 5 画面の共通の前提
    funding_detail(plan, data, key)   1 つの案の、必要資金の増分の内訳（表の links ＝ [行, 列, 案の鍵] のセルから開く）

決まり：有効な案の値だけを出す。割引率は、選んだものだけを図・表・文に使う（束に無い割引率は「未算定」。ほかの率を流用しない）。
「遅れて届いた 0」を、期末の未納と離して出さない（間に合わない要求が、遅れて届かずに未納で残ることがある）。
試していない週・需要の値は作らない。NPV の差が正でも「採る」とは書かない。条件の文は、案の名前からではなく、束の定義から作る。
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

from wom.plan_cockpit import PlanError
from wom.plan_cockpit import boundary as B
from wom.plan_cockpit import prep_view as PV
from wom.plan_cockpit import view_cash as VC
from wom.plan_cockpit import view_quarters as VQ

TITLE = "判断の境目"
LEAD = "前もって計算した案の束で、2つのことを見る。① 需要がどこまで減ると、増産が見合わなくなるか。② 増産の始まりを遅らせた案では、納品と資金がどう変わるか"
Q1_TITLE = "Q1　需要がどこまで減ると、増産が見合わなくなるか"
Q2_TITLE = "Q2　いつ始める案なら、納品が間に合うか（始まりの週を変えた案の比較）"
Q1S_TITLE = "短期の増産の案（週+{step}）の需要別の値"
Q2D_TITLE = "需要の水準ごとの、試した候補の中で期末の未納が解消する最も遅い始まり（入力+1・入力+2）"
DETAIL_TITLE = "増産による必要資金の増分の内訳"
NO_DETAIL = "この束には内訳が無い。束を作り直すと出る（python -m tools.decision_boundary build）"
UNKNOWN = "未算定"
NOT_USED = "出さない"
BAND_NOTE = "画面の上の赤い帯に出る「必要な資金が、使える枠を超える」は、5画面が表示している増産の案（{case}{cond}）についての知らせ。この欄の短期の案は、行ごとに枠の中か超えるかを書いている"


def read(plan: dict) -> dict:
    """{"defs", "bundle", "prep", "reasons"}. Never raises: without a usable bundle, the reasons say why (and how to make it)."""
    if not os.path.isfile(os.path.join(plan["folder"], B.DEFS)):
        return {"defs": None, "bundle": None, "cost_rows": [], "prep": None, "reasons": [f"この計画には、判断の境目の束の定義（{B.DEFS}）が無い"]}
    d = None
    try:
        d = B.read_defs(plan["folder"])
        return {"defs": d, "bundle": B.load(plan, d), "cost_rows": plan["cost_rows"],
                "prep": PV.read(plan["folder"]), "reasons": []}
    except (PlanError, OSError, ValueError, KeyError) as e:
        return {"defs": d, "bundle": None, "cost_rows": [], "prep": None, "reasons": [str(e)]}


# ── 表示の形 ──────────────────────────────────────────────────────────
def _gap(v: Optional[float], zero: float) -> str:
    """差（万円）。万円で 0 に丸まる差は、円で書く（符号を見せる）。"""
    if v is None:
        return UNKNOWN
    if abs(v) <= zero:
        return "0"
    n = round(v / 1e4)
    return VQ.signed(v, f"{abs(n):,}") if n else VQ.signed(v, f"{abs(v):,.0f}円")


def _yen(v: float) -> str:
    return f"{v:,.0f}円"


def _pick(plan: dict, sel: Dict[str, str], pid: str) -> Optional[dict]:
    p = next((x for x in plan["premises"] if x["id"] == pid), None)
    return next(o for o in p["options"] if o["id"] == sel[pid]) if p else None


def condition(d: dict, c: dict) -> str:
    """The condition of a candidate, from the definition (not from the name of the case)."""
    return f"{c['from']}〜{c['to']} に、入力の上限を週+{c['step']}"


def late_cell(s: dict) -> str:
    """遅れて届いた lot。期末の未納が残る案の 0 は、いつも「届いていないもの」と一緒に出す。"""
    return f"{s['late']:,}" + (f"\n（ほかに {s['undelivered']:,} は\n届かないまま）" if s["undelivered"] else "")


def _others(plan: dict, d: dict, v: dict) -> str:
    """ほかの製品の期末の未納と、基準より悪くなったか。"""
    out = []
    for sku, name in plan["sku_names"].items():
        if sku != d["raise_sku"]:
            n = sum(x["undelivered"] for k, x in v["deliveries"].items() if k.split(":")[0] == sku)
            bad = [x["key"] for x in v.get("others_worse") or [] if x["key"].split(":")[0] == sku]
            ch = "・".join(plan["names"].get(k.split(":")[1], k.split(":")[1]) for k in bad)
            out.append(f"{name} 未納{n:,}\n" + (f"基準より悪い：{ch}" if bad else "基準より悪くない"))
    return "\n".join(out) or "―"


class _View:
    """束と、選んだ前提。値は、有効な案のものだけを返す。"""

    def __init__(self, plan: dict, data: dict, sel: Dict[str, str]):
        self.plan, self.d, self.b, self.sel = plan, data["defs"], data["bundle"], sel
        self.zero, self.cost_rows = self.d["zero_yen"], data["cost_rows"]
        self.prep = data["prep"]
        self.rate = _pick(plan, sel, plan.get("discount_premise") or "")
        self.ai = _pick(plan, sel, plan.get("ai_premise") or "")
        self.demand = _pick(plan, sel, plan.get("results_premise") or "")
        lim = next((c["threshold"][len("premise:"):] for c in plan["conditions"] if c["value"] == "raise_required_funding"
                    and c["threshold"].startswith("premise:")), "")
        self.limit = _pick(plan, sel, lim)                 # 使える枠は、判断の条件が比べている前提（上の「増産のための資金枠」と同じ）
        self.pct = self.d["demand_options"].get(self.demand["id"]) if self.demand else None
        self.name = plan["sku_names"].get(self.d["raise_sku"], self.d["raise_sku"])

    def val(self, c: dict) -> Optional[dict]:
        r = self.b["cases"].get(c["key"])
        return None if r is None or self.b["invalid"].get(c["key"], ["無い"]) else r["values"]

    def npv(self, v: Optional[dict]) -> Optional[float]:
        """選んだ割引率の NPV の差。束の率が前提の率と違えば、使わない。"""
        x = (v or {}).get("npv", {}).get(self.rate["id"]) if self.rate else None
        return x["diff"] if x and abs(x["rate"] - self.rate["value"]) < 1e-12 else None

    def rate_text(self) -> str:
        return f"年{self.rate['label']}、仮" if self.rate else "割引率が無い"

    def fund(self, v: dict) -> str:
        need = v["funding_increment"]
        t = VQ.man(need)
        if self.limit and self.limit["value"] is not None:
            t += "\n枠を超える" if need > self.limit["value"] + 0.5 else "\n枠の中"
        return t

    def short_all(self, v: dict) -> str:
        x = v["funding_all"].get(self.ai["id"] if self.ai else "間接部門の前")
        return UNKNOWN if not x or x["shortfall"] is None else VQ.man(x["shortfall"])

    def on_screen(self, c: dict) -> bool:
        """5 画面の増産の案（計画の費用の表）と、同じ期間・同じ週額の案か。"""
        return any((r["paid_start_week"], r["paid_end_week"]) == (c["from"], c["to"])
                   and float(r["weekly_amount"] or "nan") == self.d["cost_per_week"][c["step"]]
                   for r in self.cost_rows if c["step"] and r["cost_item"] == self.d["cost_item"])

    def questions(self, q: str) -> List[dict]:
        return [c for c in self.d["cases"] if q in c["questions"]]


# ── Q1 ────────────────────────────────────────────────────────────────
def _q1(x: _View, con: dict) -> tuple:
    d = x.d
    raised = [c for c in x.questions("q1") if c["step"]]
    base = {c["pct"]: c for c in d["cases"] if c["id"] == B.BASE}
    raised.sort(key=lambda c: -c["pct"])
    c0 = raised[0]
    key = f"npv:{x.rate['id']}" if x.rate else ""
    cn = con["q1"].get(key) or {"state": "判断できない", "text": "判断できない（この割引率の値が、束に無い）", "intervals": [], "zeros": []}
    cp = con["q1"]["profit"]
    say = lambda r: ("符号が変わる区間は、需要 " if r["state"] == "境目あり" else "") + r["text"]
    vals = [x.val(c) for c in raised]
    npv, prof = [x.npv(v) for v in vals], [None if v is None else v["profit_diff"] for v in vals]
    every = [n["diff"] for c in raised for v in [x.val(c)] if v for n in v["npv"].values() if n["diff"] is not None] + [p for p in prof if p is not None]
    lo, hi = min([0.0] + every), max([0.0] + every)
    pad = (hi - lo or 1.0) * 0.18                          # 目盛は、どの割引率でも同じ
    pos = {c["pct"]: i for i, c in enumerate(raised)}
    chart = {"computed": True, "title": Q1_TITLE,
             "sub": f"NPV の差（{x.rate_text()}）：{say(cn)}\n費用を引いた利益の差：{say(cp)}",
             "labels": [f"{c['pct']}%" for c in raised], "npv": npv, "profit": prof, "ylim": [lo - pad, hi + pad],
             "npv_name": f"NPV の差（{x.rate_text()}）", "profit_name": "費用を引いた利益の差",
             "intervals": [[pos[i["high"]], pos[i["low"]]] for i in cn["intervals"]], "selected": pos.get(x.pct),
             "selected_label": "今の5画面の需要",
             "notes": [f"比べる案：{x.name}の{condition(d, c0)}に増やす案（{c0['weeks']}週）− 同じ需要の増産しない案。横は需要の水準（全部の製品と販路を一様に下げた仮定）",
                       "点は、計算した水準だけ。点の間は計算していないので、線で結ばない。境目は、2つの水準の間としか言えない"]}
    head = ["需要", "実際の需要の総量\n（lot）", f"{x.name}の期末の未納\n増産しない→する", "追加で届く\n（lot）", "利益の差\n（万円）",
            "必要資金（万円）\n増産しない案からの増分", f"事業全体の最大の不足\n（万円{'、' + x.ai['label'] if x.ai else ''}）",
            f"NPV の差\n（万円、{x.rate_text()}）"]
    rows = []
    for c, v in zip(raised, vals):
        bv, rec = x.val(base[c["pct"]]), x.b["cases"].get(c["key"])
        name = f"{c['pct']}%" + ("　← 今の5画面の需要" if c["pct"] == x.pct else "")
        if v is None or bv is None:
            rows.append([name] + [NOT_USED] * (len(head) - 1))
            continue
        rows.append([name, f"{rec['demand']['total']:,}", f"{bv['raise_sku']['undelivered']:,} → {v['raise_sku']['undelivered']:,}",
                     f"{v['delivered_diff']:+,}".replace("-", "−") if v["delivered_diff"] else "0", _gap(v["profit_diff"], x.zero),
                     x.fund(v), x.short_all(v), _gap(x.npv(v), x.zero)])
    if x.demand is None:
        now = []
    elif x.pct is None:
        now = [f"5画面の需要「{x.demand['label']}」が、束のどの水準に当たるかは、決めていない（{B.DEFS} の demand_option）"]
    elif x.pct not in pos:
        now = [f"5画面で選んでいる需要「{x.demand['label']}」（{x.pct}%）は、この束に無い。{raised[-1]['pct']}%より下は計算していないので、ここからは分からない"]
    else:
        now = []
    table = {"computed": True, "title": "", "sub": "需要の水準ごとの値", "head": head, "rows": rows,
             "notes": now + ["丸めのため、実際の総量の減り方は、名目の%と少し違う",
                             "必要資金の増分は、増産しない案と比べて増える分。事業全体の最大の不足は、全部の製品と販路、間接部門を合わせたもので、別の問いの答え"]}
    return chart, table


def _q1_short(x: _View, con: dict) -> Optional[dict]:
    """短期の増産の案（束の定義の q1_short）の、需要の水準ごとの表。図は作らない。"""
    d = x.d
    cs = x.questions("q1_short")
    if not cs:
        return None
    ids = {c["id"]: c for c in cs}                         # 需要のほかは、どの水準でも同じ条件
    by = {(c["pct"], c["id"]): c for c in d["cases"]}
    key = f"npv:{x.rate['id']}" if x.rate else ""

    def say(r):
        if r is None:
            return "判断できない（この割引率の値が、束に無い）"
        if r["state"] == "境目なし":
            return "試した需要の水準では、符号は変わらない" + r["text"][r["text"].rindex("（"):]
        return ("符号が変わる区間は、需要 " if r["state"] == "境目あり" else "") + r["text"]
    sub = [f"{i}　NPV の差（{x.rate_text()}）：{say(con['q1_short'][i].get(key))}　／　費用を引いた利益の差：{say(con['q1_short'][i]['profit'])}" for i in ids]
    head = ["需要"] + [h for i in ids for h in (f"{i}　{x.name}の期末の未納\n増産しない→する（lot）", f"{i}　利益の差\n（万円）",
                                              f"{i}　必要資金の増分\n（万円）", f"{i}　NPV の差\n（万円、{x.rate_text()}）")]
    rows, free, links = [], [], []
    for pct in sorted({c["pct"] for c in cs}, reverse=True):
        bv, row = x.val(by[pct, B.BASE]), [f"{pct}%" + ("　← 今の5画面の需要" if pct == x.pct else "")]
        for i in ids:
            v = x.val(by[pct, i]) if (pct, i) in by else None
            if v is not None and bv is not None:
                links.append([len(rows) + 1, len(row) + 2, by[pct, i]["key"]])
            row += [NOT_USED] * 4 if v is None or bv is None else [
                f"{bv['raise_sku']['undelivered']:,} → {v['raise_sku']['undelivered']:,}", _gap(v["profit_diff"], x.zero), x.fund(v), _gap(x.npv(v), x.zero)]
        rows.append(row)
        if bv is not None and not bv["raise_sku"]["undelivered"]:
            free.append(f"{pct}%")
    steps = sorted({c["step"] for c in ids.values()})
    notes = [f"比べる相手は、同じ需要の増産しない案。" + "、".join(f"{i} は {condition(d, c)}（{c['weeks']}週）" for i, c in ids.items())]
    if free:
        notes.append(f"需要{'・'.join(free)}では、増産しなくても{x.name}は期末までに全部届く。増産しても追加で届くものが無いので、利益の差には、増産の費用だけが残る")
    notes.append("NPV の差には、増産すると先に作っておく分が減り、仕入の支払が後ろへ動く効果も入る。そのため、利益の差が負でも正になることがある")
    notes += [f"入力+{s}の費用は 週{_yen(d['cost_per_week'][s])}（{d['cost_mark'].get(s, '仮定')}）。この額が変われば、符号が変わる区間も変わりうる" for s in steps]
    notes.append("需要は、全部の製品と販路を一様に下げた仮定。計算した水準だけで、間は計算していない")
    return {"computed": True, "title": Q1S_TITLE.format(step="・+".join(str(s) for s in steps)), "sub": "\n".join(sub), "head": head, "rows": rows,
            "links": links, "notes": notes}


# ── Q2 ────────────────────────────────────────────────────────────────
def _q2(x: _View, con: dict) -> dict:
    d, plan = x.d, x.plan
    cs = x.questions("q2")
    pct = cs[0]["pct"]
    cs = [c for c in cs if not c["step"]] + sorted((c for c in cs if c["step"]), key=lambda c: (c["step"], c["from"]))
    mark = lambda s: d["cost_mark"].get(s, "仮定")
    steps = sorted({c["step"] for c in cs if c["step"]})
    best = {n: {s: con["q2"][n][s] for s in steps} for n in ("期末までに解消", "期中の遅れも 0")}
    line = lambda n: "、".join(f"入力+{s}は {best[n][s]['week'] or B.NONE_FOUND}" for s in steps)
    sub = [f"① 期末までに未納が解消する、試した候補のうちの最も遅い始まり：{line('期末までに解消')}",
           f"② 期末の未納が無く、期中の遅れも0の、試した候補のうちの最も遅い始まり：{line('期中の遅れも 0')}",
           PV.answer(x.prep, best["期末までに解消"])]
    head = ["束の案", "始まり〜終わり", "確保する\n週数", PV.HEAD, "良品\n（週）", "費用の合計\n（万円）", f"{x.name}の期末の未納\n（届かないまま、lot）",
            f"遅れて届いた{x.name}\n（lot）", "最初に\n足りない週", "ほかの製品", "利益の差\n（万円）", "必要資金（万円）\n増産しない案からの増分",
            f"NPV の差\n（万円、{x.rate_text()}）"]
    rows, got, links = [], [], []
    for c in cs:
        v, rec = x.val(c), x.b["cases"].get(c["key"])
        name = "増産しない（基準）" if not c["step"] else f"{c['id']}　入力+{c['step']}" + ("\n5画面の増産の案と同じ条件" if x.on_screen(c) else "")
        span = f"{c['from']}〜{c['to']}" if c["step"] else "―"
        if v is None:
            rows.append([name, span, str(c["weeks"])] + [NOT_USED] * (len(head) - 3))
            continue
        s, cap = v["raise_sku"], rec["capacity"]
        got.append((c, s))
        good = "・".join(f"{g:g}" for g in (cap["good"] if c["step"] else cap["good_base"]))
        if "q2_demand" in c["questions"]:                  # 短期の案：必要資金のセルから、内訳を開く
            links.append([len(rows) + 1, len(head) - 2, c["key"]])
        cost = f"{v['cost'] / 1e4:,.1f}\n週{_yen(d['cost_per_week'][c['step']])}（{mark(c['step'])}）" if c["step"] else "0"
        rows.append([name, span, str(c["weeks"]), PV.cell(x.prep, c), good, cost, f"{s['undelivered']:,}", late_cell(s), s["first_unmet"] or "無い", _others(plan, d, v)]
                    + (["―"] * 3 if not c["step"] else [_gap(v["profit_diff"], x.zero), x.fund(v), _gap(x.npv(v), x.zero)]))
    left = [s for _c, s in got if s["undelivered"]]
    late = [s for _c, s in got if s["late"]]
    say = "「遅れて届いた」は、届いたものだけを数える。期末まで届かない要求は入らない。遅れ0は、問題なしという意味ではない"
    if left and not late:
        say += f"。この束では、遅れて届いた lot はどの案にも無い。間に合わない要求は、遅れて届くのではなく、期末まで未納のまま残っている（増産しない案も含めて{len(left)}案）"
    notes = list(d["cost_notes"]) + [f"この表は、需要{pct}%の比較" + (f"。今の5画面は需要「{x.demand['label']}」を表示しているが、この表の数字は変わらない" if x.demand and x.pct != pct else "")]
    for n, t in (("①", "期末までに解消"), ("②", "期中の遅れも 0")):
        if n == "②" and best["期末までに解消"] == best[t]:
            notes.append("② の候補は、① と同じ")
            continue
        notes += [f"{n} 入力+{s}：{best[t][s]['text']}" for s in steps]
    short = {s: [c["from"] for c in cs if c["step"] == s and "q1_short" in c["questions"]] or [w for w in [best["期末までに解消"][s]["week"]] if w]
             for s in steps}
    notes += PV.notes(x.prep, steps, short)
    notes += ["試していない週の結果は言えない。「始まりの週」は、確保する週数と費用も一緒に変わる（始まりの週だけの効果ではない）"]
    if d["end_note"]:
        notes.append(d["end_note"])
    notes.append("入力は、工場の能力の上限（投入）の増え方。良品の数は、歩留まりを引いた後")
    for s in steps:
        w = d["cost_per_week"][s]
        notes.append(f"入力+{s}の費用 週{_yen(w)}は{mark(s)}。この額が変われば、入力+{s}の費用・利益・資金・NPV も変わる")
    notes.append("増産の費用は、確保した週に、作った数によらずに出ると置いた")
    return {"computed": True, "title": Q2_TITLE, "sub": "\n".join(sub), "head": head, "rows": rows, "compact": True, "links": links, "note": say, "notes": notes}


def _q2_demand(x: _View, con: dict) -> Optional[dict]:
    """需要の水準ごとの、試した候補の中で期末の未納が解消する最も遅い始まり（束の定義の q2_demand）。"""
    d = x.d
    got = con["q2_demand"]
    if not got:
        return None
    base = {c["pct"]: c for c in d["cases"] if c["id"] == B.BASE}
    q2_pct = x.questions("q2")[0]["pct"]
    steps = sorted({c["step"] for c in x.questions("q2") if c["step"]} | {s for _p, s in got})
    rows, short, late = [], 0, 0

    def cell(pct, s, bv):
        r = got.get((pct, s))
        if r is None:
            if pct != q2_pct or s not in con["q2"]["期末までに解消"]:
                return f"この束では需要 {q2_pct}% だけ"
            r = B.start_at(d, lambda k: None if x.b["invalid"].get(k, ["無い"]) else x.b["cases"][k]["values"], pct, s, "q2")
        left = f"\n（{'・'.join(r['left_out'])} は、有効な値が無い）" if r["left_out"] else ""
        if not r["cands"]:
            return NOT_USED + left
        if not r["week"]:
            return f"{B.NONE_FOUND}\n試した候補では、どれも解消しない" + left
        t = f"{r['week']}（{'・'.join(r['ids'])}）\n"
        if r["all"]:
            return t + "試した候補ではすべて解消。これより後の限界は分からない"
        if r["next_fail"]:
            n = next(c for c in r["cands"] if c["from"] == r["next_fail"])
            return t + f"次に試した {r['next_fail']} は解消しない（期末の未納 {n['undelivered']:,} lot）" + left
        return t + "これより遅い始まりは試していない" + left
    for pct in sorted(base, reverse=True):
        bv = x.val(base[pct])
        name = f"{pct}%" + ("　← 今の5画面の需要" if pct == x.pct else "")
        if bv is None:
            rows.append([name] + [NOT_USED] * (len(steps) + 1))
            continue
        und = bv["raise_sku"]["undelivered"]
        none = f"増産しなくても、期末までに全部届く（{pct}%では、遅い始まりを探していない）"
        rows.append([name, f"{und:,}"] + [none if not und and (pct, s) not in got else cell(pct, s, bv) for s in steps])
    for (_p, _s), r in got.items():
        short += sum(1 for c in r["cands"] if c["undelivered"])
        late += sum(1 for c in r["cands"] if c["late"])
    note = "「期末の未納が解消する」は、計画の期末までに全部届くこと。期中に遅れて届いたかどうかは、別に見る"
    note += ("。この表の候補には、遅れて届いた lot は無い。間に合わない要求は、遅れて届くのではなく、期末まで未納のまま残っている" if short and not late
             else f"。遅れて届いた lot がある候補が {late} 案ある" if late else "。この表の候補には、遅れて届いた lot は無い")
    tried = list(dict.fromkeys(c["from"] for c in sorted((c for c in d["cases"] if "q2_demand" in c["questions"]), key=lambda c: B.week_ord(c["from"]))))
    return {"computed": True, "title": Q2D_TITLE, "sub": "", "head": ["需要", f"増産しないときの\n{x.name}の期末の未納（lot）"] + [f"入力+{s}" for s in steps],
            "rows": rows, "note": note,
            "notes": [f"入力+{'・+'.join(str(s) for s in sorted({s for _p, s in got}))} で試した始まりは {'・'.join(tried)}。間の週は試していないので、境目の週は言い切れない",
                      "ここの週は、納品だけを見た始まりの週。決めてよい期限ではない。利益・資金・NPV は、この表では見ていない",
                      "どの案も、計画の初めから増産を見込んで作り、需要の水準も初めから分かっていたと置いている。途中で決めたとき・途中で需要が変わったときの結果ではない",
                      "需要は、全部の製品と販路を一様に下げた仮定。計算した水準だけで、間は計算していない"]}


def funding_detail(plan: dict, data: Optional[dict], key: str) -> dict:
    """The breakdown of the required funding (increment) of one case, in the form of the cash screen. Missing ≠ 0."""
    b, d = (data or {}).get("bundle"), (data or {}).get("defs")
    c = next((c for c in d["cases"] if c["key"] == key), None) if d else None
    title = DETAIL_TITLE + (f"：需要{c['pct']}%・{c['id']}（{condition(d, c)}）" if c else "")
    no = lambda why: {"computed": False, "title": title, "sub": why, "reasons": [why], "head": [], "rows": [], "notes": []}
    if not b or c is None or key not in b["cases"] or b["invalid"].get(key, ["無い"]):
        return no("この案の値は、照合が通らないか、束が古いので出さない")
    fd = b["cases"][key]["values"].get("funding")
    if not fd:
        return no(NO_DETAIL)
    out = VC.funding(fd, title)
    return dict(out, notes=["比べる相手は、同じ需要の増産しない案。事業全体の必要資金（間接部門などを含む不足）ではない",
                            "どの行も、増分の累計の資金がいちばん低い同じ週の値。増産の費用は、初めの行の損益から引いてあるので、もう一度は引かない"]
                + out.get("notes", []))


def _band_note(x: _View, case: str) -> str:
    """赤い帯が、どの案についての知らせか。"""
    c = next((c for c in x.d["cases"] if x.on_screen(c)), None)
    return BAND_NOTE.format(case=case, cond=f"、{c['weeks']}週" if c else "")


# ── 全体 ──────────────────────────────────────────────────────────────
def _conditions(x: _View) -> str:
    vals = [f"{p['label']}＝{_pick(x.plan, x.sel, p['id'])['label']}" for p in x.plan["premises"] if p["role"] == "value"]
    return "NPV の差が正でも、それだけでは採れない。並べて見る条件：" + "／".join(
        vals + ["納期の条件は、この計画に入っていない（別に確かめる）"])


def build(plan: dict, data: Optional[dict], sel: Dict[str, str]) -> dict:
    """The tables and the texts of the section. data = read(plan) (None ＝ まだ読んでいない)."""
    out = {"computed": False, "title": TITLE, "lead": LEAD, "status": "", "reasons": [], "conditions": "", "q1": None, "q1_table": None,
           "q1_short": None, "q2": None, "q2_demand": None, "notes": []}
    if data is None:
        return dict(out, status="束が今の入力・コード・前提と合うかを、確かめています…")
    b, d = data["bundle"], data["defs"]
    if b is None:
        return dict(out, reasons=data["reasons"], status="数字を出せません：" + "／".join(data["reasons"]))
    x = _View(plan, data, sel)
    bad = {k: w for k, w in b["invalid"].items() if w}
    bad.update({c["key"]: ["束の表に無い"] for c in d["cases"] if c["key"] not in b["cases"]})
    raise_case = plan.get("plan_case") or plan["case"]
    where = f"束は {b['made'][:10]} に計算した {len(b['cases'])} 案。5画面が表示している案（{plan['base_case']}・{raise_case}）とは、別に作った案"
    if len(bad) >= len(b["cases"]):
        why = list(dict.fromkeys(y for w in bad.values() for y in w if not y.startswith("比べる")))
        return dict(out, reasons=why, status="数字を出せません：" + "／".join(why[:3])
                    + "。束を作り直す：python -m tools.decision_boundary build（コードや前提だけが変わったときは values）")
    con = B.conclusions(dict(b, invalid=dict(b["invalid"], **bad)), d)
    q1, q1t = _q1(x, con)
    out.update(computed=True, status=where + "\n" + _band_note(x, raise_case), conditions=_conditions(x), q1=q1, q1_table=q1t, q1_short=_q1_short(x, con), q2=_q2(x, con),
               q2_demand=_q2_demand(x, con))
    out["reasons"] = [f"{k}：{'／'.join(w)}" for k, w in bad.items()]
    out["notes"] = [f"「{NOT_USED}」の案は、照合が通らないか、束が古い。{r}" for r in out["reasons"]] + [
        "需要は、全部の製品と販路を一様に下げた仮定。販路ごとに違う下がり方は、見ていない",
        "需要の情報を待つことの価値は、金額にしていない", VQ.ROUND_NOTE]
    return out


def parts(plan: dict, data: Optional[dict], sel: Dict[str, str]) -> dict:
    """資金の画面の 6 つの節（view model の cash に足す）：見出し・Q1 の図・Q1 の表・短期の案の需要別の表・Q2 の表・需要別の最も遅い始まり。"""
    v = build(plan, data, sel)
    head = {"computed": v["computed"], "title": v["title"], "sub": v["status"] if not v["computed"] else v["lead"] + "\n" + v["status"],
            "note": v["conditions"], "notes": v["notes"], "head": [], "rows": []}
    return {"boundary": head, "boundary_q1": v["q1"], "boundary_q1t": v["q1_table"], "boundary_q1s": v["q1_short"], "boundary_q2": v["q2"],
            "boundary_q2d": v["q2_demand"]}


def report_lines(cash: dict) -> List[str]:
    """道具の文（画面と同じ表）。"""
    h = cash["boundary"]
    L = ["", f"■ {h['title']}"] + ["  " + x for x in h["sub"].split("\n")] + (["  " + h["note"]] if h["note"] else [])
    one = lambda t: t.replace("\n", " ")
    for t in (cash["boundary_q1"], cash["boundary_q1t"], cash["boundary_q1s"], cash["boundary_q2"], cash["boundary_q2d"]):
        if t is None:
            continue
        L += ["  " + t["title"]] if t["title"] else []
        L += ["    " + x for x in t["sub"].split("\n") if x]
        L += ["    " + "　".join(one(c) for c in r) for r in [t["head"]] + t["rows"]] if "rows" in t else []
        L += ["    " + t["note"]] if t.get("note") else []
        L += ["    ※ " + n for n in t["notes"]]
    return L + ["  ※ " + n for n in h["notes"]]
