# -*- coding: utf-8 -*-
"""
画面に出す表を作る（設計 §3・§6）。全部の数字と文をここで作る。Tk を import しない。画面と道具は同じ build を使う。

    build(plan, values, selection) → 1 つの dict（JSON にできる）
        plan       plan.read_plan の結果（計画は前提で変わらない）
        values     results.load の結果（選んだ結果の前提の 1 つ）
        selection  前提の選択 {premise: option}

決まり（設計 §2）：計画は 1 つ（案・費用の行・判断の表は前提で変わらない）。機械は案を選ばない（「見直す」と理由まで）。
無い数字は作らない（計算していないものは「未計算」、入力の無いものは「未設定」）。仮の値を使った数字には「（仮）」。
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional

import numpy as np

from wom.plan_cockpit import cost_ref as CR
from wom.plan_cockpit import overhead as OH
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import view_boundary as VB
from wom.plan_cockpit import view_cash as VC
from wom.plan_cockpit import view_goods as VG
from wom.plan_cockpit import view_psi as VP
from wom.plan_cockpit import view_quarters as VQ

REVIEW = "見直す"
NOT_COMPUTED = "未計算"
UNSET = "未設定"
PROV = "（仮）"
NEXT_STAGE = "この図は、次の段で作ります"
TOL = 0.5
JUDGEMENT_NOTE = "この欄は、増産の案の計画（状態・理由・文の中の数字も、増産の案の値）"


# ── 表示の形 ──────────────────────────────────────────────────────────
def man(yen: float) -> str:
    """万円 (integer, comma)."""
    return f"{round(yen / 1e4):,}"


def yen_text(yen: float) -> str:
    """1,000 万円以上は 10 万円に丸めて「約」、それ未満は万円に丸める。"""
    if abs(yen) >= 1e7 - 5e4:
        return f"約{round(yen / 1e5) * 10:,}万円"
    return f"{round(yen / 1e4):,}万円"


def oku(yen: float) -> str:
    return f"{yen / 1e8:.1f}億円"


def month(week: str) -> str:
    """The month of the Monday of an ISO week label: 2027年5月."""
    d = dt.date.fromisocalendar(int(week[:4]), int(week[6:]), 1)
    return f"{d.year}年{d.month}月"


def span_text(a: str, b: str) -> str:
    da = dt.date.fromisocalendar(int(a[:4]), int(a[6:]), 1)
    db = dt.date.fromisocalendar(int(b[:4]), int(b[6:]), 7)
    n = (db.year - da.year) * 12 + db.month - da.month + 1
    y, m = divmod(n, 12)
    return (f"{y}年" if y else "") + (f"{m}か月" if m else "")


def num_text(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".") if abs(x - round(x)) > 1e-9 else f"{int(round(x))}"


# ── 値 ────────────────────────────────────────────────────────────────
def _val(kind: str, v, text: str = "") -> dict:
    if v is None:
        return {"kind": kind, "value": None, "text": text or NOT_COMPUTED}
    if not text:
        text = yen_text(v) if kind == "yen" else f"{int(v):,} lot" if kind == "lot" else str(v)
    return {"kind": kind, "value": v, "text": text}


def cash_figures(values: dict, oh: Optional[dict]) -> dict:
    """Before / after the overhead: the cumulative cash, the deepest shortfall, the week it is back to 0."""
    weeks = values["weeks"]
    cum = values["cum_cf"]
    out = {"weeks": weeks, "before": _trough(weeks, cum)}
    out["before"]["series"] = cum
    if oh is not None and oh.get("computed"):
        ocum = np.cumsum(oh["weekly"])
        after = cum - ocum
        out["after"] = _trough(weeks, after)
        out["after"]["series"] = after
        out["overhead_cum"] = ocum
    return out


def _trough(weeks: List[str], c: np.ndarray) -> dict:
    j = int(np.argmin(c))
    sf = float(max(0.0, -c[j]))
    below = np.flatnonzero(c < -TOL)
    if not len(below):
        rec = None
    else:
        last = int(below[-1])
        rec = weeks[last + 1] if last + 1 < len(weeks) else ""
    return {"shortfall": sf, "week": weeks[j] if sf > TOL else "", "index": j, "recovery": rec, "end": float(c[-1])}


def headline(t: Optional[dict], prov: bool, suffix: str = "") -> str:
    if t is None:
        return "資金の数字を出せません（計算結果が無い）"
    if t["shortfall"] <= TOL:
        return "資金は計画の期間中、足りなくならない" + suffix
    s = f"資金は{month(t['week'])}に{yen_text(t['shortfall'])}{PROV if prov else ''}足りなくなり、"
    s += f"{month(t['recovery'])}に戻る" if t["recovery"] else "計画の期間中に戻らない"
    return s + suffix


# ── 条件 ──────────────────────────────────────────────────────────────
def _premises(plan: dict) -> Dict[str, dict]:
    return {p["id"]: p for p in plan["premises"]}


def fill(text: str, vals: dict) -> str:
    def one(m):
        k = m.group(1)
        return vals.get(k, {}).get("text") or (NOT_COMPUTED if k.startswith(tuple(PL.TEXT_PREFIXES)) else UNSET)
    return PL.PLACEHOLDER.sub(one, text or "")


def _lookup(name: str, vals: dict):
    if name in vals:
        return vals[name]
    if name.startswith("undelivered_sku:"):
        return {"kind": "lot", "value": None, "text": NOT_COMPUTED}
    return None


def problem_text(d: dict, vals: dict) -> str:
    """なぜ問題か。problem_ok_when の値が 0 か「無い」（空の週）なら problem_ok、それ以外（未計算も）は problem。"""
    v = (vals.get(d.get("problem_ok_when") or "") or {}).get("value")
    none = v is not None and (v == "" if isinstance(v, str) else abs(v) <= TOL)
    return fill(d["problem_ok"] if none else d.get("problem", ""), vals)


def evaluate(plan: dict, vals: dict) -> List[dict]:
    """Each decision with its state under the premises: the plan state, or the new state of the conditions that hold
    (見直す first, then the order of the rows), with every reason of that state."""
    by = {}
    unknown = {}
    for c in plan["conditions"]:
        v = _lookup(c["value"], vals)
        th = c["threshold"]
        if v is None or v["value"] is None:
            unknown.setdefault(c["decision_id"], []).append(f"{c['value']} が{(v or {}).get('text', NOT_COMPUTED)}")
            continue
        if v["kind"] == "premise":
            hit = (v["value"] == th) if c["op"] == "eq" else (v["value"] != th)
        else:
            if th.startswith("premise:"):
                t = vals[th]["number"]
            else:
                t = float(th)
            x = float(v["value"])
            hit = {"eq": abs(x - t) <= TOL, "ne": abs(x - t) > TOL, "gt": x > t + TOL, "ge": x >= t - TOL,
                   "lt": x < t - TOL, "le": x <= t + TOL}[c["op"]]
        if hit:
            by.setdefault(c["decision_id"], []).append((c["new_state"], fill(c["reason"], vals)))
    out = []
    for d in plan["decisions"]:
        hits = by.get(d["id"], [])
        if hits:
            states = [s for s, _ in hits]
            st = REVIEW if REVIEW in states else states[0]
            reasons = [r for s, r in hits if s == st]
        else:
            st, reasons = d["state"], []
        out.append({"id": d["id"], "screen": d["screen"], "kind": d["kind"], "question": fill(d["question"], vals),
                    "owner": d["owner"], "plan_state": d["state"], "state": st, "changed": bool(hits),
                    "problem": problem_text(d, vals),
                    "reasons": reasons, "note": fill(d["note"], vals), "action": d["action"],
                    "not_judged": unknown.get(d["id"], [])})
    return out


# ── 組み立て ──────────────────────────────────────────────────────────
def _core(plan: dict, values: Optional[dict], selection: Dict[str, str]) -> dict:
    """The numbers and the decisions of one selection (no text of the screens)."""
    sel = PL.check_selection(plan, selection)
    prem = _premises(plan)
    ok = bool(values and values.get("computed"))
    vals: Dict[str, dict] = {}
    for pid, p in prem.items():
        o = next(x for x in p["options"] if x["id"] == sel[pid])
        vals[f"premise:{pid}"] = {"kind": "premise", "value": o["id"], "text": o["label"],
                                  "number": o["value"]}
        if o["value"] is not None and o["value"] >= 1e4:
            vals[f"premise:{pid}"]["text"] = yen_text(o["value"])
    weeks = values["weeks"] if ok else []

    # 間接部門の費用
    if plan["ai_premise"]:
        oh = OH.compute(plan["overhead_rows"], sel[plan["ai_premise"]], weeks or _period_weeks(plan))
    else:
        oh = None
    oh_ok = bool(oh and oh["computed"])
    prov = bool(oh_ok and oh["provisional"])
    cf = cash_figures(values, oh) if ok else None
    after = cf.get("after") if cf else None
    if cf and oh is None:                                  # 間接部門の費用が計画に無い：入れる前の値がそのまま
        after = cf["before"]

    def money(name, v, unset=False):
        vals[name] = _val("yen", v, UNSET if (v is None and unset) else "")

    money("revenue", values["revenue"] if ok else None)
    money("profit_before", values["profit_before"] if ok else None)
    money("raise_cost", values["raise_cost"] if ok else None)
    money("raise_required_funding", values["raise_required_funding"] if ok else None)
    money("max_shortfall_before", cf["before"]["shortfall"] if ok else None)
    oh_total = oh["total"] if oh_ok else (0.0 if oh is None and ok else None)
    money("overhead_total", oh_total if oh is not None else None, unset=bool(oh) and not oh_ok)
    rp = (values["profit_before"] - oh_total) if ok and oh_total is not None else None
    money("remaining_profit", rp, unset=ok and oh_total is None)
    money("max_shortfall", after["shortfall"] if after else None, unset=ok and after is None)
    if prov:
        for k in ("remaining_profit", "max_shortfall", "overhead_total"):
            if vals[k]["value"] is not None:
                vals[k]["text"] += PROV
    for k in ("undelivered", "base_undelivered"):
        vals[k] = _val("lot", values[k] if ok else None)
    if ok:
        for s, n in values["undelivered_by_sku"].items():
            vals[f"undelivered_sku:{s}"] = _val("lot", n)
    vals.update(VP.text_values(plan, values))
    decisions = evaluate(plan, vals)
    g = (values or {}).get("goods") if ok else None
    g = g if g and g.get("computed") else (g or None)
    gd = VG.derive(plan, g) if g and g.get("computed") else None
    return {"sel": sel, "ok": ok, "vals": vals, "oh": oh, "oh_ok": oh_ok, "prov": prov, "cf": cf, "after": after,
            "oh_total": oh_total, "decisions": decisions, "goods": g, "gd": gd,
            "n_review": sum(1 for d in decisions if d["state"] == REVIEW)}


def _subject(plan: dict, d: dict) -> dict:
    """赤い帯の 1 件が、どの製品の話か（問いに名前があるか、数字が製品ごとの合計のもの）と、押した後の行き先。"""
    row = next(x for x in plan["decisions"] if x["id"] == d["id"])
    sums = row.get("problem", "") + (row.get("problem_ok_when") or "")
    by_sum = [s for s in plan["sku_names"] if f":{s}" in sums]
    names = [n for s, n in plan["sku_names"].items() if s in by_sum or n in d["question"]]
    return {"products": names, "subject": "・".join(names) + "（全販路）：" if by_sum and d["problem"] else "",
            "goto": f"→ {PL.SCREENS[d['screen']]}の画面の、{'・'.join(names) or d['kind']}の判断の欄へ"}


def _band_scope(plan: dict, items: List[dict]) -> str:
    if not items:
        return ""
    names = [n for n in plan["sku_names"].values() if any(n in b["products"] for b in items)]
    if any(not b["products"] for b in items):
        names.append("製品を問わない判断")
    return (f"事業全体の見直し｜増産の案（{plan.get('plan_case') or plan['case']}）｜{'・'.join(names)}"
            "　※選んでいる製品や販路では、絞っていない")


def _judge(c: dict, judged: Optional[tuple]) -> dict:
    if judged is not None:
        plan, cache = judged
        opt = c["sel"][plan["results_premise"]] if plan["results_premise"] else ""
        d = _core(plan, cache.get(opt), c["sel"])
        c.update(decisions=d["decisions"], n_review=d["n_review"], raise_vals=d["vals"], raise_values=cache.get(opt))
    return c


def _cash_series(plan: dict, values: dict, ai: Optional[str]) -> dict:
    oh = OH.compute(plan["overhead_rows"], ai, values["weeks"]) if ai is not None else None
    cf = cash_figures(values, oh)
    return {"before": cf["before"]["series"], "after": cf["after"]["series"] if "after" in cf else cf["before"]["series"]}


def scales(plan: dict, all_values: Dict[str, dict]) -> dict:
    """目盛を、全部の選択肢（結果の前提 × AI の比率）が収まる範囲に固定する（設計 段2 §2 の 3）。"""
    vs = [v for v in all_values.values() if v and v.get("computed")]
    out = VG.scales(plan, [v.get("goods") for v in vs])
    out["quantity"] = VP.scales(plan, [v.get("psi") for v in vs])
    if not vs:
        return out
    ais = [None]
    if plan["ai_premise"]:
        ais = [o["id"] for o in _premises(plan)[plan["ai_premise"]]["options"]]
    lo_o = hi_o = lo_c = hi_c = 0.0
    for v in vs:
        w = v["weeks"]
        end = plan["overview_chart_end"] or w[-1]
        n = (w.index(end) + 1) if end in w else len(w)
        for ai in ais:
            s = _cash_series(plan, v, ai)
            lo_o, hi_o = min(lo_o, float(s["after"][:n].min())), max(hi_o, float(s["after"][:n].max()))
            for k in ("before", "after"):
                lo_c, hi_c = min(lo_c, float(s[k].min())), max(hi_c, float(s[k].max()))
    pad = lambda lo, hi: [round((lo - (hi - lo) * 0.08) / 1e4, 1), round((hi + (hi - lo) * 0.08) / 1e4, 1)]
    out["cash_overview"] = pad(lo_o, hi_o)
    out["cash"] = pad(lo_c, hi_c)
    ohs = [OH.compute(plan["overhead_rows"], ai, vs[0]["weeks"]) if ai is not None else None for ai in ais]
    out.update(VC.scales(plan, vs, [[float(x) for x in o["weekly"]] if o and o["computed"] else None for o in ohs]))
    return out


def build(plan: dict, values: Optional[dict], selection: Dict[str, str],
          all_values: Optional[Dict[str, dict]] = None, judged: Optional[tuple] = None,
          scale_values: Optional[Dict[str, dict]] = None, boundary: Optional[dict] = None) -> dict:
    """The tables of the screens. all_values = {結果の前提の選択肢: 値}（全部を読んだとき）：最初の前提との違いと、
    固定した目盛に使う。無ければ、違いは出さず、目盛はこの値だけから作る。
    judged = (計画, {選択肢: 値})：基準の案を中心に見るとき（plan.base_view）の、判断の元。判断の表は増産の案の計画なので、
    状態も理由も、その計画の数字で決める（基準の案の数字に当てない）。scale_values：目盛をそろえる値（2 つの案の全部）。
    boundary：判断の境目の束（view_boundary.read。None ＝ まだ読んでいない）。"""
    c = _judge(_core(plan, values, selection), judged)
    sel, ok, vals, oh, oh_ok, prov = c["sel"], c["ok"], c["vals"], c["oh"], c["oh_ok"], c["prov"]
    cf, after, decisions = c["cf"], c["after"], c["decisions"]
    base_sel = PL.default_selection(plan)
    base = None
    rate_only = plan.get("discount_premise")        # 割引率だけの違いは、NPV のほかの数字を変えない（違いを出さない）
    if all_values is not None and any(sel[k] != base_sel[k] for k in sel if k != rate_only):
        bopt = base_sel[plan["results_premise"]] if plan["results_premise"] else ""
        if bopt in all_values:
            base = _judge(_core(plan, all_values[bopt], base_sel), judged)
    sc = scales(plan, scale_values or (all_values if all_values is not None else {"": values} if ok else {}))
    vm = {"plan": _plan_part(plan), "selection": sel, "premises": _premise_part(plan, sel),
          "first_premise": base_sel, "is_first_premise": sel == base_sel,
          "computed": ok, "reasons": [] if ok else list((values or {}).get("reasons") or ["計算結果が無い"]),
          "how_to_make": "" if ok else (values or {}).get("how_to_make", ""),
          "values": {k: {"value": _jsonable(v["value"]), "text": v["text"]} for k, v in sorted(vals.items())},
          "decisions": decisions, "scales": sc, "goods": c["goods"]}
    if oh is not None and not oh_ok:
        vm["overhead_reasons"] = oh["reasons"]
    # タブと知らせ
    tabs = []
    for s in PL.TAB_ORDER:
        n = sum(1 for d in decisions if d["screen"] == s and d["state"] == REVIEW)
        tabs.append({"screen": s, "label": PL.SCREENS[s], "review": n,
                     "text": PL.SCREENS[s] + (f"　{n}" if n else "")})
    vm["tabs"] = tabs
    rv = [d for d in decisions if d["state"] == REVIEW]
    vm["review_total"] = len(rv)
    vm["review_badge"] = f"見直す判断　{len(rv)}件"
    vm["band"] = ("前提が、計画と合わなくなりました。見直す判断：" + "／".join(d["question"] for d in rv)) if rv else ""
    vm["band_title"] = f"前提が、計画と合わなくなりました。見直す判断は、次の{len(rv)}件です" if rv else ""
    vm["judgement_note"] = JUDGEMENT_NOTE if judged else ""
    if judged and rv:
        vm["band_title"] = "増産の案の計画についての知らせ：" + vm["band_title"]
    vm["band_items"] = [{"id": d["id"], "screen": d["screen"], "question": d["question"],
                         "problem": d["problem"], "reason": "／".join(d["reasons"]), **_subject(plan, d)} for d in rv]
    vm["band_scope"] = _band_scope(plan, vm["band_items"])

    head_suffix = "" if (oh is None or oh_ok) else "（間接部門の費用は未設定のため入れていない）"
    head = headline((after or (cf["before"] if cf else None)) if ok else None, prov, head_suffix if ok else "")
    if not ok:
        head = "数字を出せません：" + "／".join(vm["reasons"])
    vm["headline"] = head
    g, gd = c["goods"], c["gd"]
    gbase = (base["goods"], base["gd"]) if base is not None and base["gd"] is not None and gd is not None else None
    vm["overview"] = _overview(plan, values, c, base, gbase, sc, head)
    vm["cash"] = _cash(plan, cf, after, oh, vals, decisions, head, prov, ok)
    _cash_extras(vm["cash"], plan, c, base, sc)
    vm["cash"]["waterfall"] = VG.waterfall(plan, g, values, c["oh_total"], prov, sc) if ok else None
    vm["cash"].update(ccc=None, ccc_table=None, npv=None, npv_chart=None)
    if ok:
        bv = all_values[base_sel[plan["results_premise"]] if plan["results_premise"] else ""] if base is not None else None
        vm["cash"]["ccc"], vm["cash"]["ccc_table"] = VC.ccc(values, bv, sc)
        vm["cash"]["npv"], vm["cash"]["npv_chart"] = VC.npv(plan, values, VC.discount(plan, sel), oh, sc)
    raised = c.get("raise_values") if judged else values
    vm["cash"]["items"] = _cash_items(plan, c.get("raise_vals", vals), raised if ok else None, VC.discount(plan, sel), oh, head)
    vm["cash"]["funding"] = VC.funding((raised or {}).get("raise_funding") if ok else None)
    vm["cash"].update(VB.parts(plan, boundary, sel))
    vm["people"] = {"title": PL.SCREENS["people"], "figure": NEXT_STAGE,
                    "decisions": [d for d in decisions if d["screen"] == "people"]}
    vm["supply"] = VG.supply(plan, g, gd, gbase, sc, decisions) if ok else \
        {"computed": False, "headline": "供給：数字を出せません", "reasons": vm["reasons"],
         "decisions": [d for d in decisions if d["screen"] == "supply"]}
    bpsi = None
    if base is not None:
        bpsi = all_values[base_sel[plan["results_premise"]] if plan["results_premise"] else ""].get("psi")
    vm["supply"]["quantity"] = VP.quantity(plan, values.get("psi"), bpsi, sc.get("quantity") or {}, decisions,
                                           (g or {}).get("names")) if ok else \
        {"computed": False, "title": VP.TITLE, "reasons": vm["reasons"]}
    bval = None
    if base is not None:
        bval = (all_values[base_sel[plan["results_premise"]] if plan["results_premise"] else ""], base["oh"])
    vm["demand"] = VG.demand(plan, g, gd, gbase, sc, decisions, values, oh, prov, bval) if ok else \
        {"computed": False, "headline": "需要：数字を出せません", "reasons": vm["reasons"], "sub": "",
         "decisions": [d for d in decisions if d["screen"] == "demand"]}
    vm["footer"] = _footer(plan, values, oh, ok)
    return vm


def _period_weeks(plan: dict) -> List[str]:
    from wom.finance.weeks import week_range
    return week_range(plan["period_start"], plan["period_end"])


def _jsonable(v):
    if isinstance(v, (np.floating, float)):
        return round(float(v), 6)
    if isinstance(v, np.integer):
        return int(v)
    return v


def _plan_part(plan: dict) -> dict:
    """What does not change with the premises (設計 §2 の 1・2)."""
    return {"title": plan["title"], "subtitle": plan["subtitle"],
            "period": f"{month(plan['period_start'])}〜{month(plan['period_end'])}",
            "period_weeks": [plan["period_start"], plan["period_end"]], "currency": plan["currency"],
            "case": plan["case"], "base_case": plan["base_case"], "cost_rows": plan["cost_rows"],
            "decisions": [{k: d[k] for k in ("id", "screen", "kind", "question", "owner", "state", "note", "action",
                                          "problem")}
                          for d in plan["decisions"]]}


def _premise_part(plan: dict, sel: dict) -> List[dict]:
    return [{"id": p["id"], "label": p["label"], "selected": sel[p["id"]],
             "options": [{"id": o["id"], "label": o["label"]} for o in p["options"]]} for p in plan["premises"]]


def _counts(decisions: List[dict], s: str) -> dict:
    ds = [d for d in decisions if d["screen"] == s]
    n_rev = sum(1 for d in ds if d["state"] == REVIEW)
    n_un = sum(1 for d in ds if d["state"] == "未検討")
    return {"n": len(ds), "review": n_rev, "unexamined": n_un,
            "text": f"判断{len(ds)}件のうち、未検討{n_un}件", "review_text": f"見直す{n_rev}件" if n_rev else ""}


def _series(c: np.ndarray, n: int) -> List[int]:
    return [int(round(float(x))) for x in c[:n]]


def delta_money(x: float) -> str:
    """差の金額（正の値）：1 億円以上は億円で小数 1 桁、1,000 万円以上は 10 万円に丸め、それ未満は万円。"""
    if x >= 1e8 - 5e6:
        return f"{x / 1e8:.1f}億円"
    if x >= 1e7 - 5e4:
        return f"{round(x / 1e5) * 10:,}万円"
    return f"{round(x / 1e4):,}万円"


def shortfall_text(x: float) -> str:
    return f"{round(x / 1e5) * 10:,}万円" if x >= 1e7 - 5e4 else f"{round(x / 1e4):,}万円"


MIN_DIFF = 5e3        # 5,000 円未満の差は「変わらない」（万円の表示で 0 になる）


def _num(c: Optional[dict], key: str):
    return None if c is None else c["vals"][key]["value"]


def _first_sentence(c: dict, t: dict) -> str:
    if t["shortfall"] <= TOL:
        cash = "資金は足りなくならず"
    elif t["recovery"]:
        cash = f"{month(t['recovery'])}まで資金を食い"
    else:
        cash = "計画の期間中、資金を食い続け"
    gd = c["gd"]
    if gd is None:
        goods = "モノの数字は出せない"
    elif gd["first_short_week"]:
        goods = f"{gd['first_short_week'][:4]}年から届かない製品が出る"
    else:
        goods = "計画の期間は全部届く"
    return f"この事業は、{cash}、{goods}"


def _diff_sentence(c: dict, base: dict) -> str:
    parts = []
    sf, bsf = _num(c, "max_shortfall"), _num(base, "max_shortfall")
    if sf is not None and bsf is not None and abs(bsf - sf) >= MIN_DIFF:
        d = bsf - sf
        parts.append((f"資金の不足は{delta_money(abs(d))}{'軽く' if d > 0 else '重く'}", "なり", "なる"))
    rp, brp = _num(c, "remaining_profit"), _num(base, "remaining_profit")
    if rp is not None and brp is not None and abs(rp - brp) >= MIN_DIFF:
        d = rp - brp
        parts.append((f"残る利益は{delta_money(abs(d))}", "増え" if d > 0 else "減り", "増える" if d > 0 else "減る"))
    if parts:
        body = "、".join(x[0] + (x[1] if i < len(parts) - 1 else x[2]) for i, x in enumerate(parts))
        return "最初の前提と比べると、" + body
    goods_changed = (c["gd"] is not None and base["gd"] is not None and
                     (c["goods"]["inventory_max"] != base["goods"]["inventory_max"]
                      or _num(c, "undelivered") != _num(base, "undelivered")))
    if goods_changed:
        return "最初の前提と比べると、お金の数字は変わらず、モノの数字が変わる"
    states = [d["state"] for d in c["decisions"]] != [d["state"] for d in base["decisions"]]
    return "最初の前提と比べて、お金とモノの数字は変わらない" + ("。変わるのは、見直す判断だけ" if states else "")


def _kpi(label, value, note="", alert=False, delta=None) -> dict:
    return {"label": label, "value": value, "note": note, "alert": alert, "delta": delta}


def _overview(plan, values, c, base, gbase, sc, head) -> dict:
    ok, vals, oh, oh_ok, prov = c["ok"], c["vals"], c["oh"], c["oh_ok"], c["prov"]
    cf, after, decisions = c["cf"], c["after"], c["decisions"]
    g, gd = c["goods"], c["gd"]
    t = (after or cf["before"]) if ok else None
    if not ok:
        hl = head
    elif base is None or not base["ok"]:
        hl = _first_sentence(c, t)
        if oh is not None and not oh_ok:
            hl += "（間接部門の費用は未設定のため入れていない）"
    else:
        hl = _diff_sentence(c, base)
    out = {"headline": hl}
    # お金
    if ok:
        w = cf["weeks"]
        end = plan["overview_chart_end"] or w[-1]
        n = (w.index(end) + 1) if end in w else len(w)
        main = after if after is not None and (oh is None or oh_ok) else cf["before"]
        ch = {"weeks": w[:n], "main": _series(main["series"], n), "baseline": None,
              "milestones": [m for m in plan["milestones"] if m["week"] in w[:n]], "ylim": sc.get("cash_overview")}
        ch["min_week"] = t["week"] if t["week"] in w[:n] else ""
        ch["min_label"] = f"−{man(t['shortfall'])}" if t["week"] else ""
        ch["recovery_week"] = t["recovery"] or ""
        if t["shortfall"] > TOL:
            ch["title"] = f"お金：{month(t['week'])}に{yen_text(t['shortfall'])}{PROV if prov else ''}足りない"
        else:
            ch["title"] = "お金：計画の期間中、足りなくならない"
        ch["sub"] = "入金と支払の累計（万円" + ("、間接部門の費用は仮" if prov else "") + "）"
        if base is not None and base["ok"]:
            bm = base["after"] if base["after"] is not None and (base["oh"] is None or base["oh_ok"]) \
                else base["cf"]["before"]
            bs = _series(bm["series"], n)
            if bs != ch["main"]:
                ch["baseline"] = bs
                ch["sub"] += "。灰色の点線は最初の前提、黄色はその差"
        out["chart"] = ch
    else:
        out["chart"] = None
    out["chart_note"] = out["chart"]["sub"] if out["chart"] else ""
    out["goods"] = VG.overview_goods(plan, g, gd, gbase, sc) if ok else \
        {"computed": False, "title": "モノ：数字を出せません", "reasons": ["計算結果が無い"]}
    # 5 つの数字
    k = []
    has_base = base is not None and base["ok"]
    sf = vals["max_shortfall"]["value"]
    if sf is None:
        k.append(_kpi("資金の不足（いちばん苦しい時）", vals["max_shortfall"]["text"]))
    else:
        dl = None
        bsf = _num(base, "max_shortfall") if has_base else None
        if bsf is not None and abs(bsf - sf) >= MIN_DIFF:
            dl = {"text": f"{delta_money(abs(bsf - sf))} {'軽い' if bsf > sf else '重い'}", "good": bsf > sf}
        if sf <= TOL:
            k.append(_kpi("資金の不足（いちばん苦しい時）", "無し", "計画の期間中、足りなくならない", delta=dl))
        else:
            k.append(_kpi("資金の不足（いちばん苦しい時）", shortfall_text(sf) + (PROV if prov else ""),
                          month(t["week"]), delta=dl))
    rp = vals["remaining_profit"]["value"]
    span = span_text(plan["period_start"], plan["period_end"])
    if rp is None:
        k.append(_kpi("残る利益", vals["remaining_profit"]["text"]))
    else:
        dl = None
        brp = _num(base, "remaining_profit") if has_base else None
        if brp is not None and abs(rp - brp) >= MIN_DIFF:
            dl = {"text": f"{delta_money(abs(rp - brp))} {'増える' if rp > brp else '減る'}", "good": rp > brp}
        k.append(_kpi("残る利益", oku(rp) + (PROV if prov else ""), f"{span}の合計", delta=dl))
    if ok:
        pct = values["delivered"] / values["demand"] * 100 if values["demand"] else 0.0
        short = [f"{plan['sku_names'].get(s, s)}{n:,} lot" for s, n in values["undelivered_by_sku"].items() if n > 0]
        dl = None
        if has_base:
            u, bu = values["undelivered"], _num(base, "undelivered")
            if u == 0 and bu:
                dl = {"text": f"{int(bu):,} lotの不足が、無くなる", "good": True}
            elif bu is not None and u != bu:
                dl = {"text": f"届かない量が{abs(u - int(bu)):,} lot{'増える' if u > bu else '減る'}", "good": u < bu}
        k.append(_kpi("納品", f"{int(pct)}%", ("・".join(short) + "が届かない") if short else "計画の期間は全部届く",
                      alert=bool(short), delta=dl))
    else:
        k.append(_kpi("納品", NOT_COMPUTED))
    if gd is not None:
        im = g["inventory_max"]
        dl = None
        if gbase is not None:
            d = int(round(im["lots"] - gbase[0]["inventory_max"]["lots"]))
            if d:
                dl = {"text": f"{abs(d):,} lot {'減る' if d < 0 else '増える'}", "good": d < 0}
        k.append(_kpi("工場の在庫（最大）", f"{int(round(im['lots'])):,} lot", month(im["week"]) if im["week"] else "",
                      delta=dl))
    else:
        k.append(_kpi("工場の在庫（最大）", NOT_COMPUTED, "／".join((g or {}).get("reasons") or [])))
    n_rev = c["n_review"]
    dl = None
    if base is not None and base["n_review"] != n_rev:
        dl = {"text": f"最初の前提では{base['n_review']}件", "good": n_rev < base["n_review"]}
    k.append(_kpi("見直す判断", f"{n_rev}件", "赤い帯に、理由" if n_rev else "無し", alert=bool(n_rev), delta=dl))
    out["kpis"] = k
    # 4 つの計画の、いちばん大事なこと
    cards = []
    if t is None:
        s = "数字を出せません"
    elif t["shortfall"] <= TOL:
        s = "計画の期間中、資金は足りなくならない"
    else:
        s = f"{month(t['week'])}に、{yen_text(t['shortfall'])}{PROV if prov else ''}足りない"
    cards.append(dict(_counts(decisions, "cash"), screen="cash", title=PL.SCREENS["cash"], sentence=s))
    if oh is None:
        s = "間接部門の費用は、この計画に無い"
    elif oh_ok:
        y = oh["years"][-1]
        if y["ai_work"] > 0:
            s = f"間接部門は、{y['year']}年に人{num_text(y['humans'])}人とAI {num_text(y['ai_work'])}人分になる"
        else:
            s = f"間接部門は、{y['year']}年も人{num_text(y['humans'])}人（AIを使わない）"
        s += PROV if prov else ""
    else:
        s = "間接部門の表に未設定の値がある"
    cards.append(dict(_counts(decisions, "people"), screen="people", title=PL.SCREENS["people"], sentence=s))
    cards.append(dict(_counts(decisions, "demand"), screen="demand", title=PL.SCREENS["demand"],
                      sentence=VG.demand_sentence(gd, g) if gd is not None else "数字を出せません"))
    cards.append(dict(_counts(decisions, "supply"), screen="supply", title=PL.SCREENS["supply"],
                      sentence=VG.supply_sentence(gd) if gd is not None else "数字を出せません"))
    out["cards"] = cards
    return out


def _cash_extras(cash: dict, plan, c, base, sc) -> None:
    """資金の画面の図に、固定した目盛と、最初の前提（違うときだけ）を足す。"""
    ch = cash.get("chart")
    if not ch:
        return
    ch["ylim"] = sc.get("cash")
    ch["baseline"] = None
    if base is not None and base["ok"]:
        bm = base["after"] if base["after"] is not None and (base["oh"] is None or base["oh_ok"]) \
            else base["cf"]["before"]
        bs = _series(bm["series"], len(ch["weeks"]))
        main = ch["after"] if ch["after"] is not None else ch["before"]
        if bs != main:
            ch["baseline"] = bs
            cash["sub"] += "。灰色の点線は最初の前提、黄色はその差"


def _cash(plan, cf, after, oh, vals, decisions, head, prov, ok) -> dict:
    oh_ok = bool(oh and oh["computed"])
    out = {"headline": head, "sub": "計画の全期間。入金と支払の累計（万円）",
           "decisions": [d for d in decisions if d["screen"] == "cash"]}
    if not ok:
        out.update(chart=None, breakdown=None)
        return out
    w = cf["weeks"]
    b = cf["before"]
    ch = {"weeks": w, "before": _series(b["series"], len(w)),
          "before_label": f"間接部門の費用を入れる前　{oku(b['end'])}" if oh is not None else f"累計　{oku(b['end'])}",
          "after": None, "after_label": ""}
    if oh_ok:
        a = cf["after"]
        ch.update(after=_series(a["series"], len(w)), after_label=f"入れた後　{oku(a['end'])}{PROV if prov else ''}")
    out["chart"] = ch
    t = after if (after is not None and (oh is None or oh_ok)) else b
    if t["shortfall"] <= TOL:
        out["breakdown"] = {"title": "不足の中身", "sub": "計画の期間中、資金は足りなくならない", "rows": []}
        return out
    j = t["index"]
    rows = [{"label": "作る在庫の支払など（計算）", "value": man(-b["series"][j]), "kind": "ops"}]
    if oh_ok:
        rows.append({"label": "間接部門の人とAI" + (PROV if prov else ""), "value": man(cf["overhead_cum"][j]),
                     "kind": "overhead"})
    rows.append({"label": "合わせた不足" + (PROV if prov and oh_ok else ""), "value": man(t["shortfall"]),
                 "kind": "total"})
    sub = f"いちばん苦しい週（{month(t['week'])}、{t['week']}）までの累計（万円）"
    if oh is not None and not oh_ok:
        sub += "。間接部門の費用は未設定のため入れていない"
    out["breakdown"] = {"title": "不足の中身", "sub": sub, "rows": rows}
    return out


def _cash_items(plan, vals: dict, raised: Optional[dict], rate: Optional[dict], oh, head: str) -> List[dict]:
    """資金の画面の上に並べる 3 つ：事業全体の資金・増産のための資金枠・増産の効果（NPV の差）。
    後の 2 つは、いつも増産の案（基準の案を中心に見るときも、増産の案の値 raised・vals）。"""
    seen_base = bool(plan.get("plan_case"))
    no_raise = (plan["map"]["case_names"].get(plan["base_case"]) or (raised or {}).get("base_name") or plan["base_case"]) + "案"
    limit = next((c["threshold"] for c in plan["conditions"] if c["value"] == "raise_required_funding"
                  and c["threshold"].startswith("premise:")), None)          # 使える枠は、判断の条件が比べている前提
    need = vals["raise_required_funding"]
    over = need["value"] - vals[limit]["number"] if limit and need["value"] is not None else None
    fd = (raised or {}).get("raise_funding")
    say = ["" if over is None else f"枠を{yen_text(over)}超える" if over > TOL else "枠に収まる",
           f"増産しない案と比べて資金がいちばん苦しくなる週{'（' + fd['week'] + '）' if fd else ''}までの累計"]
    gap = VC.npv_gap(raised, rate, oh)
    npv = VC.CV.UNKNOWN if gap is None else (VQ.signed(gap, f"{abs(round(gap / 1e4)):,}") if round(gap / 1e4) else "0") + "万円"
    return [{"id": "business", "label": f"事業全体の資金（{no_raise if seen_base else '増産の案'}）", "text": head,
             "note": "全部の製品と販路、間接部門を合わせた、入金と支払の累計", "link": ""},
            {"id": "fund", "label": "増産のための資金枠", "text": f"必要 {need['text']} ／ 使える枠 {vals[limit]['text'] if limit else UNSET}",
             "note": "。".join(x for x in say if x), "link": "必要資金の内訳"},
            {"id": "npv", "label": "増産の効果（NPV の差）", "text": f"増産の案 − {no_raise}　{npv}",
             "note": (f"年{rate['label']}、仮。" if rate else "") + "計画の後の予定の決済を含む。利益の差や、割り引かない資金の差ではない"
             + ("。下の表は基準の案だけの値（差の列は、増産の案に切り替えると出る）" if seen_base else ""), "link": "下の NPV の表へ"}]


def _footer(plan, values, oh, ok) -> List[str]:
    out = []
    if plan["footer"]:
        out.append(plan["footer"])
    if ok:
        out.append(f"計算結果：{values['workspace']}（基準の案 {plan['case']} {values['case_name']}）。計画の増産の費用は当てていない。"
                   if plan.get("plan_case") else
                   f"計算結果：{values['workspace']}（案 {plan['case']} {values['case_name']}・基準 "
                   f"{plan['base_case']} {values['base_name']}）。"
                   + ("増産の費用は、案の作業の fixed_cost.csv の行を使う。" if plan.get("cost_ref") == CR.REF_CASE else
                      "増産の費用は計画の cost.csv の行を、どの需要にも使う。"))
    if oh is not None and oh["computed"]:
        p = oh["params"]
        dep = "、".join(f"{n}{num_text(x)}" for n, x in p["departments"])
        line = (f"人とAIの費用{'は仮の数字' if oh['provisional'] else ''}：人は1人あたり年{man(p['human_annual_cost'])}万円、"
                f"AIは1人分の仕事あたり年{man(p['ai_annual_cost'])}万円、AIの仕事の{num_text(p['review_share'] * 100)}%"
                f"の時間を人が確認に使う。仕事の量は{num_text(p['workload'])}人分（{dep}）のまま変わらないと仮定。"
                "人の費用は比率どおりに減ると仮定している（減らなければ、AIの費用だけが増える）。")
        out.append(line)
    elif oh is not None:
        out.append("間接部門の費用：未設定（" + "／".join(oh["reasons"]) + "）。0 円としては計算していない。")
    return out


# ── 文（道具の出力・画面と同じ文） ───────────────────────────────────────
def _kpi_line(k: dict) -> str:
    note = k["delta"]["text"] if k.get("delta") else k["note"]
    return f"  {k['label']}：{k['value']}" + (f"（{note}）" if note else "")


def _decision_lines(vm: dict, s: str) -> List[str]:
    L = [f"  この計画を支える判断"]
    for d in vm["decisions"]:
        if d["screen"] != s:
            continue
        L.append(f"  [{d['state']}] {d['id']} {d['kind']}　{d['question']}（決める人：{d['owner']}）")
        if d["problem"]:
            L.append(f"      なぜ問題か：{d['problem']}")
        for r in d["reasons"]:
            L.append(f"      なぜ見直すか：{r}")
        if d["note"]:
            L.append(f"      {d['note']}")
    return L


def text_report(vm: dict) -> str:
    L = []
    p = vm["plan"]
    L.append(f"{p['title']}　{p['subtitle']}　{p['period']}")
    L.append("前提：" + "　".join(f"{x['label']}＝" + next(o["label"] for o in x["options"] if o["id"] == x["selected"])
                                for x in vm["premises"]) + ("" if vm.get("is_first_premise", True) else "（最初の前提と違う）"))
    L.append("タブ：" + "　".join(t["text"] for t in vm["tabs"]) + (f"　［{vm['review_badge']}］" if vm["review_total"]
                                                                   else ""))
    if vm["band_title"]:
        L.append("■ " + vm["band_title"])
        L.append("  " + vm["band_scope"])
        for b in vm["band_items"]:
            L.append(f"  {b['question']}（{PL.SCREENS[b['screen']]}）"
                     + (f"｜なぜ問題か：{b['problem']}" if b["problem"] else "") + f"｜なぜ見直すか：{b['reason']}")
    L.append("")
    o = vm["overview"]
    L.append("■ 全体　" + o["headline"])
    if not vm["computed"]:
        L += ["  理由：" + x for x in vm["reasons"]]
        if vm["how_to_make"]:
            L.append("  直し方：" + vm["how_to_make"])
    for k in o["kpis"]:
        L.append(_kpi_line(k))
    if o["chart"]:
        L.append(f"  {o['chart']['title']}（{o['chart']['sub']}）")
    gg = o["goods"]
    L.append(f"  {gg['title']}" + (f"（{gg['sub']}）" if gg.get("computed") else "：" + "／".join(gg.get("reasons", []))))
    if gg.get("computed"):
        L.append("    四半期　" + "　".join(gg["labels"]))
        L.append("    1週あたりの需要　" + "　".join(VG.n1(x) for x in gg["demand_pw"]))
        L.append("    作れる量　" + "　".join(VG.n1(x) for x in gg["cap_pw"]))
        L.append("    稼働率（%）　" + "　".join("―" if x is None else f"{x:.1f}" for x in gg["util"]))
        L.append("    工場の在庫（最大）　" + "　".join(f"{int(round(x))}" for x in gg["inv"]))
        L += ["    ※ " + x for x in gg["notes"]]
    for c in o["cards"]:
        L.append(f"  [{c['title']}] {c['sentence']}　{c['text']}" + (f"　{c['review_text']}" if c["review_text"] else ""))
    L.append("")
    L.append("■ 資金　" + vm["cash"]["headline"])
    for x in vm["cash"]["items"][1:]:
        L.append(f"  {x['label']}：{x['text']}（{x['note']}）")
    fd = vm["cash"]["funding"]
    L.append(f"  {fd['title']}（{fd['sub']}）")
    L += [f"    {a}　{b}" for a, b in fd["rows"]]
    ch = vm["cash"].get("chart")
    if ch:
        L.append("  " + ch["before_label"] + (f"　／　{ch['after_label']}" if ch["after_label"] else ""))
    bd = vm["cash"].get("breakdown")
    if bd:
        L.append(f"  {bd['title']}：{bd['sub']}")
        for r in bd["rows"]:
            L.append(f"    {r['label']}　{r['value']}")
    wf = vm["cash"]["waterfall"]
    if wf:
        L.append(f"  {wf['title']}")
        L += ["    " + "　".join(f"{r['label']} {r['text']}" for r in wf["rows"])] if wf["computed"] else \
            ["    " + x for x in wf["reasons"]]
        L += ["    ※ " + x for x in wf.get("notes", [])]
    if vm["cash"]["ccc"]:
        L += VC.report_lines(vm["cash"])
    L += VB.report_lines(vm["cash"])
    L += _decision_lines(vm, "cash")
    L.append("")
    L.append(f"■ 人員とAI　（{NEXT_STAGE}）")
    L += _decision_lines(vm, "people")
    L.append("")
    sp = vm["supply"]
    L.append("■ 供給　" + sp["headline"])
    L += VP.report_lines(sp["quantity"])
    if sp.get("computed"):
        f = sp["flow"]
        L.append(f"  {sp['sub']}")
        L.append(f"  {f['material']} → {f['in_per_week']} → {f['factory']}（{f['status']}）："
                 + "・".join(f"{x['name']} {x['text']}" for x in f["loads"]) + f"（{f['load_note']}）")
        L.append(f"  {f['inventory_title']}：" + "　".join(f["inventory_lines"]) + f"　{f['inventory_change']}")
        L.append(f"  → {f['out_per_week']} → " + "／".join(f"{m['name']} {m['per_week']}（{m['lt']}）{m['channels']}"
                                                         for m in f["markets"]))
        b = sp["balance"]
        L.append(f"  {b['title']}")
        for it in b["items"]:
            L.append(f"    {it['name']}：{it['status']}　{it['demand_label']}　{it['cap_label']}　{it['inv_label']}")
        u = sp["util_ship"]
        L.append(f"  {u['title']}（{u['sub']}）")
        L.append("    四半期　" + "　".join(u["labels"]))
        L.append("    稼働率（%、合計）　" + "　".join("―" if x is None else f"{x:.1f}" for x in u["util_total"]))
        for x in u["series"]:
            L.append(f"    工場の出荷（{x['name']}、lot）　" + "　".join(f"{int(round(v))}" for v in x["ship"]))
        fg = sp["factory_gp"]
        L.append(f"  {fg['title']}（{fg['sub']}）　{fg['rates']}　{fg['total']}")
        L.append("    粗利（万円）　" + "　".join(f"{round(sum(x['gp'][i] for x in fg['series'])):,}"
                                              for i in range(len(fg["labels"]))))
        L += ["    ※ " + x for x in fg["notes"]]
    else:
        L += ["  理由：" + x for x in sp.get("reasons", [])]
    L += _decision_lines(vm, "supply")
    L.append("")
    dm = vm["demand"]
    L.append("■ 需要（4P）　" + dm["headline"])
    if dm.get("sub"):
        L.append("  " + dm["sub"])
    if dm.get("computed"):
        L.append(f"  {dm['gross_profit']['rates']}")
        L.append(f"  {dm['gp_rate']['title']}：{dm['gp_rate']['conclusion']}")
        L += VQ.report_lines(dm["quarters"])
        t = dm["table"]
        L.append(f"  {t['title']}　" + "／".join(t["head"]))
        for r in t["rows"] + [t["total"]]:
            dl = "　".join(f"{k}{v}" for k, v in (("売上", r["delta"]["revenue"]), ("粗利", r["delta"]["gross_profit"]),
                                                    ("販路の利益", r["delta"]["left"])) if v)
            L.append(f"    {r['name']}　{r['revenue']}　{r['gross_profit']}　{r['rate']}　{r['left']}"
                     + (f"（最初の前提との差：{dl}）" if dl else ""))
        L.append(f"    {t['order_text']}")
        L += [f"    ※ {x}" for x in t["notes"]]
        y = dm["years"]
        L.append(f"  {y['title']}　" + "／".join(y["head"]))
        for r in y["rows"]:
            L.append("    " + "　".join(r))
        L += VQ.report_lines(dm["markets"])
    else:
        L += ["  理由：" + x for x in dm.get("reasons", [])]
    L += _decision_lines(vm, "demand")
    if vm.get("overhead_reasons"):
        L.append("")
        L.append("■ 間接部門の費用：未設定")
        L += ["  " + x for x in vm["overhead_reasons"]]
    L.append("")
    L += ["※ " + x for x in vm["footer"]]
    return "\n".join(L) + "\n"
