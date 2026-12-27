# -*- coding: utf-8 -*-
"""計画の弱点を問う（設計 `requests/WOM_DecisionQuestions_Design_v0.1.md`）。

案は決めない。事実の表と人の答えから、次の 5 つを 1 枚にして出す：
  1 守れない（J2・J9）  2 警告（J6・J8・J7・J10・J11）  3 答えが割れる境目
  4 問い（5 つまで。J11 は未記入なら必ず入れる）  5 人の判断（人が書く欄。ここでは書かない）

事実の表（facts）は `choose.py` の事実の表に、次を足したもの：
  facts["unit"]   金額の単位の表示（例 "万円"、"円"）
  facts["weeks"]  評価期間の週数（得・失う額を数えた期間）
  case["gross_weekly"] = {"expected": 週の粗利の増加（見込みどおり）, "down": 同（下振れ）}
  case["life_weeks"]   設備を使う週数（償却の期間。投資の無い案は 0 か省略）
  est[e]["weekly_cost"]  週ごとの費用    est[e]["invest"]  最初に払う投資
  est[e]["unrecovered"]  評価期間の終わりで費用にし終えていない投資（照合に使う）
金額はすべて facts["unit"] の単位。人の答え（設計 §3）は別の CSV（`read_answers`）。
"""
from __future__ import annotations

import csv
import math
import os
from typing import Dict, List, Optional

from wom.finance import FinanceError

TOL = 1e-6
MAX_Q = 5

# 人が答える項目（設計 §3）。scope：plan＝計画全体、case＝案ごと（何もしない案は聞かない）、invest＝投資のある案
ITEMS = {
    "demand_outlook": {"label": "需要の見通し", "scope": "plan", "card": "J6",
                       "values": ("強い", "現状維持", "弱い"),
                       "q": "中長期の需要は、強いか、現状維持か、弱いか"},
    "duration": {"label": "続く長さ", "scope": "plan", "card": "J8",
                 "values": ("<週数>", "期限なし"),
                 "q": "この注文（問題）は、いつまで続くか"},
    "after_use": {"label": "終わった後の使い道", "scope": "invest", "card": "J8",
                  "values": ("ある（amount に週の粗利の見込み）", "ない"),
                  "q": "注文が終わった後、設備を埋める当てはあるか"},
    "brand_quality": {"label": "ブランドと品質", "scope": "case", "card": "J9",
                      "values": ("守れる", "守れない", "条件つき"),
                      "q": "この案で、ブランドと品質は守れるか"},
    "trial": {"label": "試してから広げられるか", "scope": "case", "card": "J10",
              "values": ("試す案", "一度に広げる案", "該当しない"),
              "q": "先に小さく確かめる方法はあるか"},
    "other_conditions": {"label": "金額に入っていない条件", "scope": "plan", "card": "J11",
                         "values": ("<文章>", "ない"),
                         "q": "表の数字に入っていない、大事な条件はあるか"},
}
ANSWER_COLS = ("item", "case", "value", "amount", "note")
# 「ない」の代わりに書かれやすい、意味の決まらない値（設計 §3：0 や「問題なし」とみなさない）
VAGUE = {"問題なし", "なし", "無し", "特になし", "特に無し", "0", "-", "—", "ー", "n/a", "na", "none", "ok", "大丈夫"}


# ---------------------------------------------------------------- 入力
def facts_from_blind(rows: List[dict], weeks: int, life_weeks: int, unit: str = "万円") -> dict:
    """`docs/development/WOM_JudgmentTrial_BlindCases/inputs.csv` の 1 問分（同じ sheet の行）から事実の表を作る。

    得 ＝ 粗利 − 費用、費用 ＝ 週ごとの費用 × 週数 ＋ 投資 × 週数 ÷ 設備を使う週数（run_blind_cases.py と同じ）。
    """
    if not rows:
        raise FinanceError("問題の行が無い")
    ests = {"低い見積もり": "low", "高い見積もり": "high"}
    cases = []
    for r in rows:
        n = lambda k: float(r[k])
        inv_any = max(n("invest_low"), n("invest_high")) > 0
        est = {}
        for name, e in ests.items():
            inv = n("invest_" + e)
            cost = n("weekly_" + e) * weeks + (inv * weeks / life_weeks if inv else 0.0)
            est[name] = {"gain": n("gross") - cost, "loss": -(n("gross_down") - cost), "F": n("fund_" + e),
                         "continuing_cost": cost, "weekly_cost": n("weekly_" + e), "invest": inv,
                         "unrecovered": inv * max(life_weeks - weeks, 0) / life_weeks if inv else 0.0}
        cases.append({"case": r["option"], "name": r["name"], "deliveries": {}, "reasons": [],
                      "stop_weeks": int(r["stop_weeks"]), "life_weeks": life_weeks if inv_any else 0,
                      "gross_weekly": {"expected": n("gross") / weeks, "down": n("gross_down") / weeks},
                      "est": est})
    return {"title": f"問題 {rows[0]['sheet']}", "unit": unit, "weeks": weeks, "base": "0",
            "estimates": list(ests), "credit_capacity": float(rows[0]["fund_limit"]), "min_delivered": {},
            "shock": {"rate": 20, "computed": True, "reasons": []}, "cases": cases}


def read_blind_csv(path: str, sheet: str) -> List[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["sheet"] == str(sheet)]
    if not rows:
        raise FinanceError(f"{path}：問題 {sheet} の行が無い")
    return rows


def _non_base(facts: dict) -> List[dict]:
    return [c for c in facts["cases"] if c["case"] != facts["base"]]


def _invest_cases(facts: dict) -> List[dict]:
    return [c for c in _non_base(facts) if any(v.get("invest", 0) > TOL for v in c["est"].values())]


def check_facts(facts: dict) -> None:
    """足りない事実・食い違う事実があれば止める（J5）。"""
    miss = []
    for k in ("unit", "weeks", "base", "estimates", "credit_capacity", "cases"):
        if facts.get(k) is None:
            miss.append(f"事実の表に {k} が無い")
    if miss:
        raise FinanceError("；".join(miss))
    sh = facts.get("shock") or {}
    if not sh.get("computed"):
        miss.append("下振れの計算が無い：" + "；".join(sh.get("reasons") or []))
    if facts["base"] not in {c["case"] for c in facts["cases"]}:
        miss.append(f"何もしない案 {facts['base']} が案の中に無い")
    for c in facts["cases"]:
        lab = f"案{c['case']}"
        miss += [f"{lab}：{r}" for r in (c.get("reasons") or [])]
        for e in facts["estimates"]:
            v = (c.get("est") or {}).get(e)
            if v is None:
                miss.append(f"{lab}：見積もり {e} が無い")
                continue
            for k in ("gain", "loss", "F"):
                if v.get(k) is None:
                    miss.append(f"{lab}：{e} の {k} が無い")
        if c in _invest_cases(facts):
            if not c.get("life_weeks"):
                miss.append(f"{lab}：投資があるのに、設備を使う週数（life_weeks）が無い")
            g = c.get("gross_weekly") or {}
            if g.get("expected") is None or g.get("down") is None:
                miss.append(f"{lab}：週の粗利の増加（gross_weekly）が無い")
            for e in facts["estimates"]:
                v = c["est"][e]
                if v.get("weekly_cost") is None:
                    miss.append(f"{lab}：{e} の週ごとの費用（weekly_cost）が無い")
                if v.get("invest", 0) > TOL and c.get("life_weeks"):
                    want = v["invest"] * max(c["life_weeks"] - facts["weeks"], 0) / c["life_weeks"]
                    got = v.get("unrecovered")
                    if got is not None and abs(got - want) > 0.5:
                        miss.append(f"{lab}：{e} の費用にし終えていない投資 {got:,.1f} が、投資 × 残りの週 ÷ 使う週数 "
                                    f"＝ {want:,.1f} と合わない")
    if miss:
        raise FinanceError("事実が足りない・合わない：" + "；".join(miss))


def read_answers(path: Optional[str], facts: dict) -> dict:
    """人の答え（CSV：item, case, value, amount, note）。ファイルが無い・空欄の行は「未設定」。

    知らない項目・知らない値・知らない案・同じ項目の重複は止める（0 や「問題なし」とみなさない）。
    """
    ans: Dict[str, object] = {"demand_outlook": None, "duration": None, "other_conditions": None,
                              "after_use": {}, "brand_quality": {}, "trial": {}}
    if not path:
        return ans
    if not os.path.exists(path):
        raise FinanceError(f"{path}：人の答えのファイルが無い（無しで出すなら --answers を省く）")
    with open(path, encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        cols = [c.strip() for c in (rd.fieldnames or [])]
        if "item" not in cols or "value" not in cols:
            raise FinanceError(f"{path}：列 item・value が要る（列は {', '.join(ANSWER_COLS)}）")
        extra = sorted(set(cols) - set(ANSWER_COLS))
        if extra:
            raise FinanceError(f"{path}：知らない列 {extra}（使える列 {list(ANSWER_COLS)}）")
        rows = list(rd)
    names = {c["case"] for c in facts["cases"]}
    inv = {c["case"] for c in _invest_cases(facts)}
    seen = set()
    for i, r in enumerate(rows, start=2):
        g = lambda k: (r.get(k) or "").strip()
        item, case, val, amt = g("item"), g("case"), g("value"), g("amount")
        where = f"{path} {i} 行目"
        if not item and not case and not val and not amt:
            continue
        if item not in ITEMS:
            raise FinanceError(f"{where}：知らない項目 {item!r}（使える項目 {list(ITEMS)}）")
        spec = ITEMS[item]
        key = (item, case)
        if key in seen:
            raise FinanceError(f"{where}：{spec['label']}（案 {case or '全体'}）が 2 回ある")
        seen.add(key)
        if spec["scope"] == "plan":
            if case:
                raise FinanceError(f"{where}：{spec['label']} は計画全体の項目。case は空欄にする")
        else:
            if case not in names:
                raise FinanceError(f"{where}：{spec['label']} の案 {case!r} が無い（案は {sorted(names)}）")
            if case == facts["base"]:
                raise FinanceError(f"{where}：案{case} は何もしない案。{spec['label']} は聞かない")
            if spec["scope"] == "invest" and case not in inv:
                raise FinanceError(f"{where}：案{case} は投資が無い。{spec['label']} は聞かない")
        if not val:
            if amt:
                raise FinanceError(f"{where}：value が空欄なのに amount がある")
            continue                                   # 空欄 ＝ 未設定（問いになる）
        bad = f"{where}：{spec['label']} の値 {val!r} は使えない（使える値 {list(spec['values'])}）"
        if item == "duration":
            if val == "期限なし":
                ans[item] = "期限なし"
            else:
                try:
                    w = int(val)
                except ValueError:
                    raise FinanceError(bad) from None
                if w <= 0:
                    raise FinanceError(bad)
                ans[item] = w
        elif item == "other_conditions":
            if val.lower() in VAGUE:
                raise FinanceError(bad + "。無いなら「ない」と書く")
            ans[item] = val
        elif item == "after_use":
            if val == "ない":
                if amt:
                    raise FinanceError(f"{where}：使い道が「ない」なのに amount がある")
                ans[item][case] = {"value": "ない"}
            elif val == "ある":
                try:
                    a = float(amt)
                except ValueError:
                    raise FinanceError(f"{where}：使い道が「ある」なら、amount に週の粗利の見込み（{facts['unit']}／週）を書く") from None
                if a < 0:
                    raise FinanceError(f"{where}：週の粗利の見込み {amt} が負")
                ans[item][case] = {"value": "ある", "amount": a}
            else:
                raise FinanceError(bad)
        else:
            if val not in spec["values"]:
                raise FinanceError(bad)
            if spec["scope"] == "plan":
                ans[item] = val
            else:
                ans[item][case] = val
    return ans


# ---------------------------------------------------------------- 計算
def _n(v: float, d: int = 0) -> str:
    v = 0.0 if abs(v) < 0.5 * 10 ** -d else v
    return f"{v:,.{d}f}"


def _rng(vals: List[float], d: int = 0) -> str:
    a = [_n(v, d) for v in vals]
    return a[0] if len(set(a)) == 1 else "〜".join(a)


def _lab(c: dict) -> str:
    return f"案{c['case']} {c['name']}"


def _down_name(rate) -> str:
    return "2 割減" if float(rate) == 20 else f"{float(rate):g}% 減"


def payback_weeks(invest: float, gross_weekly: float, weekly_cost: float) -> Optional[int]:
    """回収期間（週）＝ 投資 ÷（週の粗利の増加 − 週ごとの費用）、端数は切り上げ。差し引きが 0 以下なら None。"""
    net = gross_weekly - weekly_cost
    if net <= TOL:
        return None
    return int(math.ceil(invest / net - 1e-9))


def _top(cases: List[dict], val) -> List[str]:
    best = max(val(c) for c in cases)
    return [c["case"] for c in cases if abs(val(c) - best) <= 0.5]


def _first_change(cases: List[dict], e: str) -> Optional[dict]:
    """見込みどおり（t=0）と下振れ（t=1）を直線で結び、1 位が最初に変わる t を探す。"""
    g = {c["case"]: (c["est"][e]["gain"], -c["est"][e]["loss"]) for c in cases}
    at = lambda k, t: g[k][0] + t * (g[k][1] - g[k][0])
    top0 = _top(cases, lambda c: at(c["case"], 0.0))
    ts = []
    ks = list(g)
    for i in range(len(ks)):
        for j in range(i + 1, len(ks)):
            a, b = ks[i], ks[j]
            d0 = g[a][0] - g[b][0]
            d1 = g[a][1] - g[b][1]
            if (d0 > 0) != (d1 > 0) and d0 != d1:
                ts.append(d0 / (d0 - d1))
    pts = sorted(set(x for x in ts if 0 < x < 1))
    for i, t in enumerate(pts):
        mid = (t + (pts[i + 1] if i + 1 < len(pts) else 1.0)) / 2      # 次の交点との間で見る（交点の上は同点）
        after = _top(cases, lambda c: at(c["case"], mid))
        if after != top0:
            return {"t": t, "from": top0, "to": after}
    end = _top(cases, lambda c: at(c["case"], 1.0))
    if end != top0:                                                     # 下振れのちょうどで並ぶ
        return {"t": 1.0, "from": top0, "to": end}
    return None


def ask(facts: dict, answers: dict) -> dict:
    """事実と人の答えから、守れない・警告・境目・問い・人の判断の欄を作る。案は決めない。"""
    check_facts(facts)
    ests = list(facts["estimates"])
    unit = facts["unit"]
    down = _down_name(facts["shock"].get("rate", 20))
    cases = list(facts["cases"])
    by = {c["case"]: c for c in cases}
    nonbase = _non_base(facts)
    invest = _invest_cases(facts)
    cap = float(facts["credit_capacity"])
    dur = answers.get("duration")
    out = {"title": facts.get("title", ""), "unit": unit, "weeks": facts["weeks"], "estimates": ests, "down_name": down,
           "cannot_keep": [], "at_risk": [], "warnings": [], "boundaries": {}, "questions": [],
           "more_unset": [], "answers": answers,
           "human_decision": {"case": "", "reason": "", "change_conditions": ""},
           "cards_note": "判断カード J6〜J11 は仮。この出力は案を決めない。決めるのは人"}

    # ---- 1 守れない（J2・J9）
    out_cases = set()
    for c in nonbase:
        F = [c["est"][e]["F"] for e in ests]
        over = [e for e in ests if c["est"][e]["F"] > cap + TOL]
        if over and len(over) == len(ests):
            out["cannot_keep"].append({"case": c["case"], "card": "J2",
                                       "text": f"{_lab(c)}：途中で必要な資金 {_rng(F)}、使える資金 {_n(cap)}。"
                                               f"全部の見積もりで超える（最大 {_n(max(F) - cap)} 超える）"})
            out_cases.add(c["case"])
        elif over:
            out["at_risk"].append({"case": c["case"], "card": "J2",
                                   "text": f"{_lab(c)}：途中で必要な資金 {_rng(F)}、使える資金 {_n(cap)}。"
                                           f"{'・'.join(over)}だけ {_n(max(F) - cap)} 超える → 超える恐れ（外さない）"})
        for sku, need in sorted((facts.get("min_delivered") or {}).items()):
            got = (c.get("deliveries") or {}).get(sku, 0)
            if got < need:
                out["cannot_keep"].append({"case": c["case"], "card": "J2",
                                           "text": f"{_lab(c)}：守る納品 {sku} {need} に対し {got}"})
                out_cases.add(c["case"])
        if answers["brand_quality"].get(c["case"]) == "守れない":
            out["cannot_keep"].append({"case": c["case"], "card": "J9",
                                       "text": f"{_lab(c)}：ブランドと品質を守れない（人の答え）。得の大きさにかかわらず、ここに置く"})
            out_cases.add(c["case"])

    # ---- 2 警告
    W = out["warnings"]
    for c in nonbase:
        hit = [e for e in ests if c["est"][e]["loss"] > c["est"][e]["gain"] + TOL]
        if hit:
            loss = [c["est"][e]["loss"] for e in hit]
            gain = [c["est"][e]["gain"] for e in hit]
            where = "両方の見積もり" if len(hit) == len(ests) == 2 else ("全部の見積もり" if len(hit) == len(ests) else "・".join(hit) + "だけ")
            W.append({"card": "J6", "case": c["case"], "estimates": hit,
                      "text": f"{_lab(c)}：{where}で、{down}で失う {_rng(loss)} ＞ 見込みどおりの得 {_rng(gain)}"})
    for c in invest:
        lw = c["life_weeks"]
        pb = {s: [payback_weeks(c["est"][e]["invest"], c["gross_weekly"][s], c["est"][e]["weekly_cost"]) for e in ests]
              for s in ("expected", "down")}
        fmt = lambda xs: "回収できない" if all(x is None for x in xs) else \
            "〜".join("回収できない" if x is None else f"{x}" for x in xs) + ("" if all(x is None for x in xs) else " 週")
        lines = [f"{_lab(c)}：回収 {fmt(pb['expected'])}（見込み）、{fmt(pb['down'])}（{down}）"]
        warn = False
        if dur is None:
            lines.append("続く長さが未設定のため、比べられない")
        elif dur == "期限なし":
            lines.append("続く長さ：期限なし")
        else:
            for s, name in (("expected", "見込み"), ("down", down)):
                ex = [e for e, x in zip(ests, pb[s]) if x is None or x > dur]
                if ex:
                    warn = True
                    where = "" if len(ex) == len(ests) else "・".join(ex) + "で"
                    lines.append(f"{name}で、{where}続く長さ {dur} 週を超える")
                else:
                    lines.append(f"{name}では {dur} 週に収まる")
        use = answers["after_use"].get(c["case"])
        need_use = dur is None or (dur != "期限なし" and lw > dur)
        if use and use["value"] == "ある":
            need = [c["est"][e]["invest"] / lw + c["est"][e]["weekly_cost"] for e in ests]
            lines.append(f"終わった後の使い道：ある。必要な週の粗利 {_rng(need, 1)}、見込み {_n(use['amount'], 1)}（{unit}／週）")
            short = [e for e, x in zip(ests, need) if use["amount"] < x - TOL]
            if short:
                warn = True
                lines.append(f"見込みが必要な週の粗利を下回る：{'・'.join(short)}")
        elif dur not in (None, "期限なし") and lw > dur:
            unrec = [c["est"][e]["invest"] * (lw - dur) / lw for e in ests]
            warn = True
            lines.append(f"設備を使う週数 {lw} ＞ 続く長さ {dur}。{dur} 週で終えたとき、費用にし終えていない投資 {_rng(unrec)}。"
                         f"終わった後の使い道：{'ない' if use else '未設定'}")
        W.append({"card": "J8", "case": c["case"], "warn": warn, "payback": pb, "need_after_use": need_use,
                  "text": "。".join(lines)})
    alive = [c for c in cases if c["case"] not in out_cases]
    tops = {e: _top(alive, lambda c, e=e: c["est"][e]["gain"]) for e in ests}
    if len({tuple(v) for v in tops.values()}) > 1:
        W.append({"card": "J7", "text": "見積もりの幅で 1 位が入れ替わる："
                  + "、".join(f"{e} は {'・'.join('案' + k for k in tops[e])}" for e in ests)})
    other = answers.get("other_conditions")
    if other and other != "ない":
        W.append({"card": "J11", "text": f"金額に入っていない条件（人の答え）：{other}。表の数字には入っていない"})
    bq = {k: v for k, v in answers["brand_quality"].items() if v == "条件つき"}
    for k in sorted(bq):
        W.append({"card": "J9", "case": k, "text": f"{_lab(by[k])}：ブランドと品質は条件つき（人の答え）"})
    tr = answers["trial"]
    tries = sorted(k for k, v in tr.items() if v == "試す案")
    wides = sorted(k for k, v in tr.items() if v == "一度に広げる案")
    if tries and wides:
        W.append({"card": "J10", "text": f"試す案 {'・'.join('案' + k for k in tries)} と、一度に広げる案 "
                                        f"{'・'.join('案' + k for k in wides)} がある（人の答え）"})

    # ---- 3 答えが割れる境目（守れない案を除く。並びは事実として）
    B = out["boundaries"]
    for e in ests:
        exp = sorted(alive, key=lambda c: (-c["est"][e]["gain"], c["case"]))
        dn = sorted(alive, key=lambda c: (-(-c["est"][e]["loss"]), c["case"]))
        fc = _first_change(alive, e)
        B[e] = {"expected": [[c["case"], c["est"][e]["gain"]] for c in exp],
                "down": [[c["case"], -c["est"][e]["loss"]] for c in dn],
                "top_expected": tops[e], "top_down": _top(alive, lambda c, e=e: -c["est"][e]["loss"]),
                "first_change": None if fc is None else
                {"pct": round(fc["t"] * float(facts["shock"].get("rate", 20)), 1), "from": fc["from"], "to": fc["to"]}}
    split_demand = any(B[e]["top_expected"] != B[e]["top_down"] for e in ests)

    # ---- 4 問い
    unset = []                                    # (tier, order, item, cases)
    if answers["demand_outlook"] is None:
        unset.append((0 if (split_demand or any(w["card"] == "J6" for w in W)) else 1, 1, "demand_outlook", []))
    if dur is None:
        unset.append((0 if invest else 1, 0, "duration", []))
    for item, order in (("brand_quality", 2), ("trial", 4)):
        rest = [c["case"] for c in nonbase if c["case"] not in answers[item]]
        if rest:
            unset.append((0 if item == "brand_quality" else 1, order, item, rest))
    rest = [c["case"] for c in invest if c["case"] not in answers["after_use"]
            and (dur is None or (dur != "期限なし" and c["life_weeks"] > dur))]
    if rest:
        unset.append((0, 3, "after_use", rest))
    unset.sort(key=lambda x: (x[0], x[1]))
    j11 = answers.get("other_conditions") is None
    room = MAX_Q - (1 if j11 else 0)

    def q_of(tier, item, cs):
        spec = ITEMS[item]
        t = spec["q"]
        if cs:
            t += "：" + "、".join(_lab(by[k]) for k in cs)
        why = "答えで、候補が変わる" if tier == 0 else "答えで、見方が変わる"
        if item == "duration" and invest:
            why = "投資の回収期間（警告の J8）と比べる"
        if item == "after_use":
            why = "続く長さより、設備を使う週数が長い。使い道が無ければ、費用にし終えていない投資が残る"
        if item == "other_conditions":
            why = "機械は、表に無い条件に気づけない。無いなら「ない」と書く"
        return {"item": item, "card": spec["card"], "cases": cs, "text": t, "why": why}

    for tier, _o, item, cs in unset[:room]:
        out["questions"].append(q_of(tier, item, cs))
    for tier, _o, item, cs in unset[room:]:
        out["more_unset"].append({"item": item, "label": ITEMS[item]["label"], "cases": cs})
    if j11:
        out["questions"].append(q_of(0, "other_conditions", []))
    n_unset = len(unset) + (1 if j11 else 0)
    out["unset_count"] = n_unset
    out["status"] = "まだ決められない" if n_unset else "人が選べる状態"
    return out


# ---------------------------------------------------------------- 出力
def report_text(out: dict) -> str:
    u = out["unit"]
    L = [f"計画の弱点を問う ― {out['title']}（単位 {u}、評価 {out['weeks']} 週）",
         f"■ 見出し：{out['status']}" + (f"（未設定の項目 {out['unset_count']}）" if out["unset_count"] else ""),
         f"  {out['cards_note']}",
         "■ 1. 守れない"]
    L += [f"  [{x['card']}] {x['text']}" for x in out["cannot_keep"]]
    L += [f"  [{x['card']}] {x['text']}" for x in out["at_risk"]]
    if not out["cannot_keep"] and not out["at_risk"]:
        L.append("  なし")
    L.append("■ 2. 警告")
    L += [f"  [{w['card']}] {w['text']}" for w in out["warnings"]] or ["  なし"]
    L.append("■ 3. 答えが割れる境目（守れない案を除く。得の大きい順）")
    oa = out["answers"].get("demand_outlook")
    if oa:
        L.append(f"  需要の見通し（人の答え）：{oa}")
    dn = out["down_name"]
    f = lambda xs: "、".join(f"案{k} {_n(v)}" for k, v in xs)
    for e, b in out["boundaries"].items():
        L.append(f"  {e}")
        L.append(f"    見込みどおり：{f(b['expected'])}")
        L.append(f"    {dn}：{f(b['down'])}")
        fc = b["first_change"]
        if fc:
            L.append(f"    境目：需要が約 {fc['pct']:g}% 減ると、1 位が {'・'.join('案' + k for k in fc['from'])} → "
                     f"{'・'.join('案' + k for k in fc['to'])}（見込みどおりと{dn}を直線で結んだ目安）")
        else:
            L.append(f"    境目：{dn}まで、1 位は変わらない")
    L.append(f"■ 4. 問い（{len(out['questions'])}／最大 {MAX_Q}）")
    if out["questions"]:
        for i, q in enumerate(out["questions"], 1):
            L.append(f"  {i}. [{q['card']}] {q['text']}")
            L.append(f"     （{q['why']}）")
    else:
        L.append("  なし")
    if out["more_unset"]:
        L.append("  ほかに未設定：" + "、".join(x["label"] + (f"（{'・'.join('案' + k for k in x['cases'])}）" if x["cases"] else "")
                                          for x in out["more_unset"]))
    L += ["■ 5. 人の判断（人が書く。この出力は書かない）", "  人が決めた案：", "  理由：", "  答えが変わる条件：", ""]
    return "\n".join(L)
