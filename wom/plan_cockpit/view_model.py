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

from wom.plan_cockpit import overhead as OH
from wom.plan_cockpit import plan as PL

REVIEW = "見直す"
NOT_COMPUTED = "未計算"
UNSET = "未設定"
PROV = "（仮）"
NEXT_STAGE = "この図は、次の段で作ります"
TOL = 0.5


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
    return PL.PLACEHOLDER.sub(lambda m: vals.get(m.group(1), {}).get("text", UNSET), text or "")


def _lookup(name: str, vals: dict):
    if name in vals:
        return vals[name]
    if name.startswith("undelivered_sku:"):
        return {"kind": "lot", "value": None, "text": NOT_COMPUTED}
    return None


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
                    "reasons": reasons, "note": fill(d["note"], vals), "action": d["action"],
                    "not_judged": unknown.get(d["id"], [])})
    return out


# ── 組み立て ──────────────────────────────────────────────────────────
def build(plan: dict, values: Optional[dict], selection: Dict[str, str]) -> dict:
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

    decisions = evaluate(plan, vals)
    vm = {"plan": _plan_part(plan), "selection": sel, "premises": _premise_part(plan, sel),
          "computed": ok, "reasons": [] if ok else list((values or {}).get("reasons") or ["計算結果が無い"]),
          "how_to_make": "" if ok else (values or {}).get("how_to_make", ""),
          "values": {k: {"value": _jsonable(v["value"]), "text": v["text"]} for k, v in sorted(vals.items())},
          "decisions": decisions}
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

    head_suffix = "" if (oh is None or oh_ok) else "（間接部門の費用は未設定のため入れていない）"
    head = headline((after or (cf["before"] if cf else None)) if ok else None, prov, head_suffix if ok else "")
    if not ok:
        head = "数字を出せません：" + "／".join(vm["reasons"])
    vm["headline"] = head
    vm["overview"] = _overview(plan, values, cf, after, oh, vals, decisions, head, prov, ok)
    vm["cash"] = _cash(plan, cf, after, oh, vals, decisions, head, prov, ok)
    for s in ("people", "demand", "supply"):
        vm[s] = {"title": PL.SCREENS[s], "figure": NEXT_STAGE, "decisions": [d for d in decisions if d["screen"] == s]}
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
            "decisions": [{k: d[k] for k in ("id", "screen", "kind", "question", "owner", "state", "note", "action")}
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


def _overview(plan, values, cf, after, oh, vals, decisions, head, prov, ok) -> dict:
    oh_ok = bool(oh and oh["computed"])
    out = {"headline": head, "chart_note": "入金と支払の累計（万円）。灰色の点線は、本社などの間接部門の費用を入れる前"}
    if ok:
        w = cf["weeks"]
        end = plan["overview_chart_end"] or w[-1]
        n = (w.index(end) + 1) if end in w else len(w)
        ch = {"weeks": w[:n], "before": _series(cf["before"]["series"], n),
              "after": _series(after["series"], n) if after is not None and oh is not None and oh_ok else None,
              "milestones": [m for m in plan["milestones"] if m["week"] in w[:n]]}
        t = after or cf["before"]
        ch["min_week"] = t["week"] if t["week"] in w[:n] else ""
        ch["min_label"] = f"−{man(t['shortfall'])}" if t["week"] else ""
        ch["recovery_week"] = t["recovery"] or ""
        out["chart"] = ch
    else:
        out["chart"] = None
    # 4 つの数字
    k = []
    span = span_text(plan["period_start"], plan["period_end"])
    k.append({"label": "売上", "value": oku(values["revenue"]) if ok else NOT_COMPUTED, "note": f"{span}の合計" if ok else "",
              "alert": False})
    if not ok:
        rp_note = ""
    elif oh is None:
        rp_note = "増産の費用の後"
    elif oh_ok:
        rp_note = f"人とAIの費用{oku(oh['total'])}{PROV if prov else ''}を引いた後"
    else:
        rp_note = "間接部門の費用が未設定"
    k.append({"label": "残る利益", "value": (oku(vals["remaining_profit"]["value"]) + (PROV if prov else ""))
              if vals["remaining_profit"]["value"] is not None else vals["remaining_profit"]["text"],
              "note": rp_note, "alert": False})
    if ok:
        pct = values["delivered"] / values["demand"] * 100 if values["demand"] else 0.0
        short = [f"{plan['sku_names'].get(s, s)}{n:,} lot" for s, n in values["undelivered_by_sku"].items() if n > 0]
        k.append({"label": "納品", "value": f"{int(pct)}%", "note": ("・".join(short) + "が届かない") if short
                  else "計画の期間は全部届く", "alert": bool(short)})
    else:
        k.append({"label": "納品", "value": NOT_COMPUTED, "note": "", "alert": False})
    if oh is None:
        k.append({"label": "間接部門の人", "value": "計画に無い", "note": "", "alert": False})
    elif oh_ok:
        ys = oh["years"]
        k.append({"label": "間接部門の人", "value": f"{num_text(ys[-1]['humans'])}人" + (PROV if prov else ""),
                  "note": f"{ys[-1]['year']}年。{ys[0]['year']}年は{num_text(ys[0]['humans'])}人",
                  "alert": False})
    else:
        k.append({"label": "間接部門の人", "value": UNSET, "note": "間接部門の表に未設定の値がある", "alert": False})
    out["kpis"] = k
    # 4 つの計画の、いちばん大事なこと
    cards = []
    t = (after or cf["before"]) if ok else None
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
    for sc in ("demand", "supply"):
        cards.append(dict(_counts(decisions, sc), screen=sc, title=PL.SCREENS[sc], sentence=NEXT_STAGE))
    out["cards"] = cards
    return out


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


def _footer(plan, values, oh, ok) -> List[str]:
    out = []
    if plan["footer"]:
        out.append(plan["footer"])
    if ok:
        out.append(f"計算結果：{values['workspace']}（案 {plan['case']} {values['case_name']}・基準 "
                   f"{plan['base_case']} {values['base_name']}）。増産の費用は計画の cost.csv の行を、どの需要にも使う。")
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
def text_report(vm: dict) -> str:
    L = []
    p = vm["plan"]
    L.append(f"{p['title']}　{p['subtitle']}　{p['period']}")
    L.append("前提：" + "　".join(f"{x['label']}＝" + next(o["label"] for o in x["options"] if o["id"] == x["selected"])
                                for x in vm["premises"]))
    L.append("タブ：" + "　".join(t["text"] for t in vm["tabs"]) + (f"　［{vm['review_badge']}］" if vm["review_total"]
                                                                   else ""))
    if vm["band"]:
        L.append("■ " + vm["band"])
    L.append("")
    L.append("■ 全体　" + vm["overview"]["headline"])
    if not vm["computed"]:
        L += ["  理由：" + x for x in vm["reasons"]]
        if vm["how_to_make"]:
            L.append("  直し方：" + vm["how_to_make"])
    for k in vm["overview"]["kpis"]:
        L.append(f"  {k['label']}：{k['value']}" + (f"（{k['note']}）" if k["note"] else ""))
    for c in vm["overview"]["cards"]:
        L.append(f"  [{c['title']}] {c['sentence']}　{c['text']}" + (f"　{c['review_text']}" if c["review_text"] else ""))
    L.append("")
    L.append("■ 資金　" + vm["cash"]["headline"])
    ch = vm["cash"].get("chart")
    if ch:
        L.append("  " + ch["before_label"] + (f"　／　{ch['after_label']}" if ch["after_label"] else ""))
    bd = vm["cash"].get("breakdown")
    if bd:
        L.append(f"  {bd['title']}：{bd['sub']}")
        for r in bd["rows"]:
            L.append(f"    {r['label']}　{r['value']}")
    for s in ("cash", "people", "demand", "supply"):
        L.append("")
        L.append(f"■ {PL.SCREENS[s]}　この計画を支える判断" + ("" if s == "cash" else f"（{NEXT_STAGE}）"))
        for d in vm["decisions"]:
            if d["screen"] != s:
                continue
            L.append(f"  [{d['state']}] {d['id']} {d['kind']}　{d['question']}（決める人：{d['owner']}）")
            for r in d["reasons"]:
                L.append(f"      理由：{r}")
            if d["note"]:
                L.append(f"      {d['note']}")
    if vm.get("overhead_reasons"):
        L.append("")
        L.append("■ 間接部門の費用：未設定")
        L += ["  " + x for x in vm["overhead_reasons"]]
    L.append("")
    L += ["※ " + x for x in vm["footer"]]
    return "\n".join(L) + "\n"
