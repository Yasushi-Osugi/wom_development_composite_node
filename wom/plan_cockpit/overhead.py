# -*- coding: utf-8 -*-
"""
間接部門の費用（設計 §5）。AI の比率は、人数ではなく仕事の量で数える（仕事の量 ＝ 人が全部やれば何人分か）。

    人の人数 ＝ 仕事の量 ×（1 − AI の比率）＋ 仕事の量 × AI の比率 × 確認の割合
    年の費用 ＝ 人の人数 × 人の年の費用 ＋ 仕事の量 × AI の比率 × AI の 1 人分の年の費用
    週の費用 ＝ 年の費用 ÷ 52（その週の ISO の年の比率を使う）。発生と支払は同じ週

overhead.csv の行（kind）：
    workload           name＝部門、value＝仕事の量（人分）。期間中は変わらない
    human_annual_cost  人の年の費用（円）
    ai_annual_cost     AI の 1 人分の仕事の年の費用（円）
    review_share       AI の仕事を人が確認する割合（0〜1）
    ai_ratio           name＝前提の選択肢、year＝年、value＝比率（0〜1）
nature は 観測・推計・仮定。観測でない値を 1 つでも使えば、その費用は「仮」。

値が空欄の行・計画の期間の年の比率が無い行は「未設定」：計算しない（0 円として計算しない）。理由を返す。
"""
from __future__ import annotations

from typing import Dict, List

import numpy as np

NATURES = ("観測", "推計", "仮定")
SINGLE = {"human_annual_cost": "人の年の費用", "ai_annual_cost": "AI の 1 人分の年の費用",
          "review_share": "AI の仕事を人が確認する割合"}
KINDS = ("workload", "ai_ratio") + tuple(SINGLE)
WEEKS_PER_YEAR = 52


def _num(v: str):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def compute(rows: List[dict], option: str, weeks: List[str]) -> dict:
    """The overhead cost of the AI-ratio option over the weeks (ISO labels). Never raises for a reason of the data:
    {"computed", "reasons", "weekly"(np.ndarray), "total", "years"[…], "provisional", "params"}."""
    out = {"computed": False, "reasons": [], "option": option, "provisional": False}
    reasons = out["reasons"]
    used = []
    work = []
    single: Dict[str, float] = {}
    ratio: Dict[int, float] = {}
    for i, r in enumerate(rows):
        k = r.get("kind", "")
        where = f"overhead.csv の {i + 2} 行目"
        if k not in KINDS:
            reasons.append(f"{where}：kind {k!r} を知らない（{list(KINDS)}）")
            continue
        if r.get("nature", "") not in NATURES:
            reasons.append(f"{where}：nature {r.get('nature', '')!r} は {list(NATURES)} のどれか")
        if k == "ai_ratio" and r.get("name") != option:
            continue
        v = r.get("value", "")
        label = (f"{r.get('name')} の仕事の量" if k == "workload" else
                 f"AI の比率（{r.get('name')}・{r.get('year')} 年）" if k == "ai_ratio" else SINGLE[k])
        if v == "":
            reasons.append(f"{label}が未設定（{where}が空欄）")
            continue
        x = _num(v)
        if x is None or x < 0 or (k in ("review_share", "ai_ratio") and x > 1):
            reasons.append(f"{label} {v!r} が読めない（{where}。0 以上の数、割合は 0〜1）")
            continue
        used.append(r)
        if k == "workload":
            work.append((r.get("name", ""), x))
        elif k == "ai_ratio":
            try:
                y = int(r.get("year", ""))
            except ValueError:
                reasons.append(f"{where}：year {r.get('year')!r} が年でない")
                continue
            if y in ratio:
                reasons.append(f"AI の比率（{option}・{y} 年）が 2 行ある")
            ratio[y] = x
        else:
            if k in single:
                reasons.append(f"{SINGLE[k]}が 2 行ある")
            single[k] = x
    if not work:
        reasons.append("仕事の量（workload）の行が無い")
    for k, label in SINGLE.items():
        if k not in single and not any(label in x for x in reasons):
            reasons.append(f"{label}が未設定（行が無い）")
    years = sorted({int(w[:4]) for w in weeks})
    miss = [y for y in years if y not in ratio]
    if miss and not any("AI の比率" in x for x in reasons):
        reasons.append(f"AI の比率（{option}）の {', '.join(str(y) for y in miss)} 年が未設定")
    out["provisional"] = any(r.get("nature") != "観測" for r in used)
    if reasons:
        return out
    W = sum(x for _, x in work)
    hc, ac, rs = single["human_annual_cost"], single["ai_annual_cost"], single["review_share"]
    ys = []
    annual = {}
    for y in years:
        a = ratio[y]
        humans = W * (1 - a) + W * a * rs
        ai_work = W * a
        annual[y] = humans * hc + ai_work * ac
        n = sum(1 for w in weeks if int(w[:4]) == y)
        ys.append({"year": y, "ratio": a, "humans": humans, "ai_work": ai_work, "annual_cost": annual[y],
                   "weeks": n, "cost_in_period": annual[y] * n / WEEKS_PER_YEAR})
    weekly = np.array([annual[int(w[:4])] / WEEKS_PER_YEAR for w in weeks], dtype=float)
    out.update(computed=True, weekly=weekly, total=float(weekly.sum()), years=ys,
               params={"workload": W, "departments": work, "human_annual_cost": hc, "ai_annual_cost": ac,
                       "review_share": rs})
    return out
