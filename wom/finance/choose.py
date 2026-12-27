# -*- coding: utf-8 -*-
"""
財務層 第 2 段 段 4：カードを当てて、案を選ぶ（依頼書 段 4、設計書 §3.4・§4）。

選ぶだけ。発注・契約・入力の書き換えはしない。「増産しない」（基準の案）も必ず候補に入る。

カードの順（設計 §3.4）：
  J2  条件（資金枠・守る納品）を満たさない案を外す
  J4  下振れで失う額（増産しない案との差）を出し、規則 1 を当てる
  J1  残った案を、固定費込みの営業利益（増産しない案との差 ＝ 得）で並べる
  J3  規則 2 で「差が小さい」（見積もりの幅の中で 1 位が入れ替わる）なら、最後まで続けた固定的な費用が少ない案、次に
      止まるまでの週数が短い案
  J5  必要な値・実行・照合のどれかが欠ければ、選ばずに「人に戻す」

規則 1・2 は仮（大杉さんが仮に採用、2026-12-27。設計 §4。上から J6・J7）。設定（RULES_FILE の形）として分け、出力に
「仮の規則」と書く。

ここは事実の表（facts）だけを受け取る純粋な関数 `choose`。事実の作り方（資金・P0・費用の計算）は
tools/finance_choose.py。

facts：
  {"base": "C01",
   "estimates": ["中・割増0%", "中・割増15%"],      # 見積もりの幅（同じ水準の割増 0%・15%）
   "credit_capacity": 5000000.0 | None,             # 追加で使える額（総資金枠 − 期首資金）。None ＝ 未入力
   "min_delivered": {"COS_Cream": 1700} ,           # 守る納品（無ければ {}）
   "shock": {"rate": 20, "computed": True, "reasons": []},
   "cases": [{"case", "name",
              "deliveries": {sku: lots},
              "stop_weeks": int | None,            # 止まるまでの週数（None ＝ 未設定。増産しない案は 0）
              "reasons": [...],                     # 値が欠ける理由（あれば人に戻す）
              "est": {est: {"gain", "loss", "F", "continuing_cost", "raise_weekly", "raise_weeks", "gain_before_raise",
                            "gain_before_raise_shock"}}}]}
"""
from __future__ import annotations

import csv
import io
import os
from typing import Dict, List, Optional

from wom.finance import FinanceError

TOL = 0.5
RULES_FILE = "choose_rules.csv"
RULE_COLS = ["key", "value", "status", "note"]
RULE_KEYS = {"rule1_loss_le_gain": "失う額が得より大きい案は、選ばない（下振れで失う額 ≦ 見込みどおりの得）",
             "rule2_tie_by_estimate_range": "見積もりの幅で 1 位が入れ替わるなら、引き分け（J3 で選ぶ）"}
RULE_STATUSES = ("仮", "採用")
RETURN = "人に戻す"


# ── 規則の設定 ──────────────────────────────────────────────────────────
def read_rules(path: str) -> dict:
    """{"rule1": bool, "rule2": bool, "status": {key: 仮|採用}, "table": rows}. Both keys must be present."""
    if not os.path.exists(path):
        raise FinanceError(f"規則の設定 {path} がありません（規則 1・2 を on/off で書く）")
    with open(path, "rb") as f:
        rd = csv.DictReader(io.StringIO(f.read().decode("utf-8-sig"), newline=""))
        rows = [{k: (r.get(k) or "").strip() for k in RULE_COLS} for r in rd]
    got = {r["key"]: r for r in rows}
    out = {"status": {}, "table": rows}
    for k, name in zip(RULE_KEYS, ("rule1", "rule2")):
        if k not in got:
            raise FinanceError(f"{path}：{k} の行がありません")
        v = got[k]["value"]
        if v not in ("on", "off"):
            raise FinanceError(f"{path}：{k} の値 {v!r} は on か off")
        if got[k]["status"] not in RULE_STATUSES:
            raise FinanceError(f"{path}：{k} の status {got[k]['status']!r} は {RULE_STATUSES} のどれか")
        out[name] = v == "on"
        out["status"][k] = got[k]["status"]
    extra = sorted(set(got) - set(RULE_KEYS))
    if extra:
        raise FinanceError(f"{path}：知らない規則 {extra}（使えるのは {list(RULE_KEYS)}）")
    return out


def _yen(v) -> str:
    if v is None:
        return "—"
    return f"{(0.0 if abs(v) < 0.5 else v):,.0f} 円"


def rules_on_loss(v: dict) -> bool:
    """Rule 1 fails in this estimate (the loss in the downside is larger than the expected gain)."""
    return v["loss"] > v["gain"] + TOL


# ── 選ぶ ────────────────────────────────────────────────────────────────
def choose(facts: dict, rules: dict) -> dict:
    """{"decision": case | RETURN, "chosen", "dropped": [{case, name, reasons}], "cards": [...], "missing": [...],
        "ranking": {est: [case, ...]}, "boundaries": [...], "first_break": {...} | None, "review": [...],
        "rules": [...], "log": [...]}"""
    base = facts["base"]
    ests = list(facts.get("estimates") or [])
    cases = {c["case"]: c for c in facts["cases"]}
    out = {"base": base, "decision": RETURN, "chosen": None, "dropped": [], "cards": [], "missing": [],
           "ranking": {}, "boundaries": [], "first_break": None, "review": [], "log": [],
           "rules": [f"{RULE_KEYS[k]}：{'使う' if rules[n] else '使わない'}（{rules['status'][k]}の規則）"
                     for k, n in zip(RULE_KEYS, ("rule1", "rule2"))]}
    card = lambda c: out["cards"].append(c) if c not in out["cards"] else None   # noqa: E731

    # J5：必要な値
    card("J5")
    miss = []
    if base not in cases:
        miss.append(f"増産しない案 {base} が候補にない")
    if not ests:
        miss.append("費用の見積もり（その水準の割増 0%・15% の週額）が無い")
    if facts.get("credit_capacity") is None:
        miss.append("資金枠（総資金枠）が未入力")
    sh = facts.get("shock") or {}
    if not sh.get("computed"):
        miss.append(f"下振れ（{sh.get('rate', '?')}% 減）の実行が無い・済んでいない" +
                    (f"：{' / '.join(sh.get('reasons') or [])}" if sh.get("reasons") else ""))
    for c in facts["cases"]:
        miss += [f"{c['case']}：{x}" for x in c.get("reasons") or []]
        for e in ests:
            v = (c.get("est") or {}).get(e)
            if v is None:
                miss.append(f"{c['case']}：見積もり {e} の値が無い")
                continue
            for k in ("gain", "loss", "F", "continuing_cost"):
                if v.get(k) is None:
                    miss.append(f"{c['case']}：見積もり {e} の {k} が出せない")
    if miss:
        out["missing"] = miss
        out["log"].append("J5：必要な値が欠ける → 選ばない")
        return out

    alive = list(cases)
    reasons: Dict[str, List[str]] = {k: [] for k in cases}
    cap = facts["credit_capacity"]
    # J2：条件
    card("J2")
    for k, c in cases.items():
        for e in ests:
            F = c["est"][e]["F"]
            if F > cap + TOL:
                reasons[k].append(f"J2 資金枠を超える（{e}：追加必要資金 {_yen(F)} ＞ 追加で使える額 {_yen(cap)}）")
        for sku, need in sorted((facts.get("min_delivered") or {}).items()):
            got = (c.get("deliveries") or {}).get(sku, 0)
            if got < need:
                reasons[k].append(f"J2 守る納品に届かない（{sku}：{got} lot ＜ {need} lot）")
    # J4：下振れで失う額、規則 1
    card("J4")
    if rules["rule1"]:
        card("J6")
        for k, c in cases.items():
            if k == base:
                continue
            bad = [e for e in ests if c["est"][e]["loss"] > c["est"][e]["gain"] + TOL]
            for e in bad:
                v = c["est"][e]
                reasons[k].append(f"J4・規則 1 失う額が得より大きい（{e}：{sh.get('rate')}% 減で失う {_yen(v['loss'])} ＞ "
                                  f"見込みどおりの得 {_yen(v['gain'])}）")
    for k in list(alive):
        if reasons[k]:
            alive.remove(k)
            out["dropped"].append({"case": k, "name": cases[k]["name"], "reasons": reasons[k]})
    if not alive:
        out["log"].append("条件を満たす案が無い（増産しない案も外れた）→ 選ばない")
        out["missing"].append("条件を満たす案が無い（増産しない案も条件を外れた）")
        return out
    if base not in alive:
        out["log"].append("増産しない案が条件を外れた")
    # J1：並べる
    card("J1")
    firsts = set()
    for e in ests:
        order = sorted(alive, key=lambda k: (-cases[k]["est"][e]["gain"], k))
        out["ranking"][e] = [{"case": k, "gain": cases[k]["est"][e]["gain"]} for k in order]
        top = cases[order[0]]["est"][e]["gain"]
        firsts |= {k for k in order if abs(cases[k]["est"][e]["gain"] - top) <= TOL}
    if len(firsts) == 1:
        chosen = next(iter(firsts))
        out["log"].append(f"J1：どの見積もりでも 1 位は {chosen}")
    elif not rules["rule2"]:
        out["missing"].append(f"見積もりの幅で 1 位が入れ替わる（{sorted(firsts)}）が、規則 2 を使わない設定")
        out["log"].append("J1：1 位が決まらない → 選ばない")
        return out
    else:
        card("J7")
        card("J3")
        cc = {k: max(cases[k]["est"][e]["continuing_cost"] for e in ests) for k in firsts}
        lo = min(cc.values())
        tie = sorted(k for k in firsts if cc[k] <= lo + TOL)
        out["log"].append(f"規則 2：見積もりの幅で 1 位が入れ替わる（{sorted(firsts)}）→ 引き分け。J3：最後まで続けた固定的な費用 "
                          + "・".join(f"{k} {_yen(cc[k])}" for k in sorted(firsts)))
        if len(tie) > 1:
            sw = {k: cases[k].get("stop_weeks") for k in tie}
            if any(v is None for v in sw.values()):
                out["missing"].append("J3：費用が同じで、止まるまでの週数が未設定の案がある（" +
                                      "・".join(k for k, v in sw.items() if v is None) + "）")
                return out
            m = min(sw.values())
            tie = [k for k in tie if sw[k] == m]
            out["log"].append("J3：止まるまでの週数 " + "・".join(f"{k} {sw[k]} 週" for k in sorted(sw)))
            if len(tie) > 1:
                out["missing"].append(f"J3 でも決まらない（{tie}）")
                return out
        chosen = tie[0]
        for k in sorted(firsts - {chosen}):
            out["dropped"].append({"case": k, "name": cases[k]["name"],
                                   "reasons": [f"規則 2・J3 引き分けで、最後まで続けた固定的な費用（または止まるまでの週数）が多い"]})
    out["decision"] = chosen
    out["chosen"] = {"case": chosen, "name": cases[chosen]["name"],
                     "gain": {e: cases[chosen]["est"][e]["gain"] for e in ests},
                     "loss": {e: cases[chosen]["est"][e]["loss"] for e in ests}}
    for k in sorted(set(alive) - firsts):
        out["dropped"].append({"case": k, "name": cases[k]["name"], "reasons": ["J1 固定費込みの営業利益で 1 位でない"]})
    _boundaries(out, facts, cases, chosen, ests)
    return out


def _boundaries(out: dict, facts: dict, cases: dict, chosen: str, ests: List[str]) -> None:
    """最初に崩れる前提と境目、見直す条件。相対の余裕（どれだけ動けば結論が変わるか ÷ 今の値）が最も小さいものを
    「最初に崩れる前提」とする（Code君が J5 で決めた）。"""
    base, cap = facts["base"], facts["credit_capacity"]
    b = []
    c = cases[chosen]
    if chosen != base:
        br = facts.get("bracket", {}).get(chosen)
        if br:
            b.append({"premise": "需要", "text": f"得が 0 以下になる需要の水準：{br['text']}",
                      "margin": (100 - br["lower"]) / 100 if br.get("lower") else None,
                      "review": f"需要が見込みより {100 - br['lower']}% 以上減る見込みになったら（{br['text']}）"
                      if br.get("lower") else "需要の境目は下振れの範囲の外"})
        for e in ests:
            v = c["est"][e]
            if v.get("raise_weeks"):
                w0 = v["gain_before_raise"] / v["raise_weeks"]
                w1 = (v["gain_before_raise"] + v["gain_before_raise_shock"]) / (2 * v["raise_weeks"])
                b.append({"premise": f"確保費の週額（{e}）",
                          "text": f"今 {_yen(v['raise_weekly'])}／週。得が 0 になる週額 {_yen(w0)}、規則 1 を外れる週額 {_yen(w1)}",
                          "margin": (min(w0, w1) - v["raise_weekly"]) / v["raise_weekly"] if v["raise_weekly"] else None,
                          "review": f"確保費の週額が {_yen(min(w0, w1))} を超える見積もりになったら"})
        F = max(c["est"][e]["F"] for e in ests)
        b.append({"premise": "資金枠（P09）", "text": f"追加必要資金 最大 {_yen(F)}・追加で使える額 {_yen(cap)}・余裕 {_yen(cap - F)}",
                  "margin": (cap - F) / cap if cap else None,
                  "review": f"追加で使える額が {_yen(F)} を下回る、または回収が延びて P09 が「枠を超える」になったら"})
    else:
        # 増産しない案を選んだ：外した増産の案ごとに、今は満たしていない条件だけを並べる（その案が戻るには全部が要る）。
        # 「最初に崩れる前提」は、戻るのに要る動き（相対）の最大が最も小さい案
        per_case = []
        for d in out["dropped"]:
            k = d["case"]
            if k == base or k not in cases:
                continue
            items = []
            F = max(cases[k]["est"][e]["F"] for e in ests)
            if F > cap + TOL:
                items.append({"premise": f"{k} の資金枠", "text": f"追加必要資金 最大 {_yen(F)}・追加で使える額 {_yen(cap)}",
                              "margin": (F - cap) / cap if cap else None,
                              "review": f"追加で使える額が {_yen(F)} 以上になったら（{k} が条件 J2 を満たす）"})
            fail = []
            for e in (ests if any("規則 1" in r for r in d["reasons"]) else []):
                v = cases[k]["est"][e]
                if rules_on_loss(v) and v.get("raise_weeks") and v["raise_weekly"]:
                    w1 = (v["gain_before_raise"] + v["gain_before_raise_shock"]) / (2 * v["raise_weeks"])
                    fail.append((e, v["raise_weekly"], w1))
            if fail:
                e, now, w1 = max(fail, key=lambda t: (t[1] - t[2]) / t[1])
                items.append({"premise": f"{k} の確保費の週額",
                              "text": f"{e}：今 {_yen(now)}／週。規則 1 を満たす週額は {_yen(max(w1, 0))} 以下",
                              "margin": (now - w1) / now,
                              "review": f"{k} の確保費の週額が {_yen(max(w1, 0))} 以下の見積もりになったら（規則 1）"})
            if items:
                per_case.append((k, items))
                b += items
        if per_case:
            ms = [(k, max(x["margin"] for x in it if x["margin"] is not None), it) for k, it in per_case
                  if any(x["margin"] is not None for x in it)]
            if ms:
                k, m, it = min(ms, key=lambda t: t[1])
                out["first_break"] = {"premise": f"{k} が戻る条件", "text": "、".join(x["text"] for x in it),
                                      "margin": m}
        out["boundaries"] = b
        out["review"] = list(dict.fromkeys(x["review"] for x in b))
        return
    out["boundaries"] = b
    ms = [x for x in b if x.get("margin") is not None]
    if ms:
        f = min(ms, key=lambda x: x["margin"])
        out["first_break"] = {"premise": f["premise"], "text": f["text"], "margin": f["margin"]}
    seen = []
    for x in b:
        if x["review"] not in seen:
            seen.append(x["review"])
    out["review"] = seen


def report_text(out: dict) -> str:
    L = []
    L.append("仮の規則で選んだ結果（試行）。選ぶだけで、発注・契約・入力の書き換えはしない")
    for r in out["rules"]:
        L.append(f"  規則：{r}")
    if out["decision"] == RETURN:
        L.append(f"■ 結論：{RETURN}")
        for m in out["missing"]:
            L.append(f"  足りない：{m}")
    else:
        ch = out["chosen"]
        L.append(f"■ 結論：{ch['case']} {ch['name']} を選ぶ")
        for e in ch["gain"]:
            L.append(f"  {e}：得 {_yen(ch['gain'][e])}・下振れで失う {_yen(ch['loss'][e])}")
    L.append("■ 外した案")
    for d in out["dropped"]:
        L.append(f"  {d['case']} {d['name']}：" + " / ".join(d["reasons"]))
    if not out["dropped"]:
        L.append("  なし")
    L.append("■ 使ったカード：" + "・".join(out["cards"]))
    for x in out["log"]:
        L.append(f"  {x}")
    if out["ranking"]:
        L.append("■ 並び（固定費込みの営業利益、増産しない案との差）")
        for e, rk in out["ranking"].items():
            L.append(f"  {e}：" + " ＞ ".join(f"{r['case']} {_yen(r['gain'])}" for r in rk))
    if out["first_break"]:
        fb = out["first_break"]
        L.append(f"■ 最初に崩れる前提：{fb['premise']}（{fb['text']}）")
    if out["boundaries"]:
        L.append("■ 前提と境目")
        for x in out["boundaries"]:
            L.append(f"  {x['premise']}：{x['text']}")
    if out["review"]:
        L.append("■ 見直す条件")
        for x in out["review"]:
            L.append(f"  {x}")
    return "\n".join(L) + "\n"
