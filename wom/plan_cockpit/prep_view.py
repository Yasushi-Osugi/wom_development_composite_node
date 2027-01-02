# -*- coding: utf-8 -*-
"""
準備期間の仮定から逆算した参考日（「判断の境目」の Q2 の表示だけに使う）。prep_weeks.csv を読み、週を引き算して、文を作る。
束の指紋に入れない：この表を直しても、納品・利益・資金・NPV の数字は変わらない。

    read(folder)               {"steps": {入力の増え方: {低・中・高・年末年始の例の週数}}, "source": 文, "problem": 読めない理由}
    reference(prep, step, w)   w の週に生産を始めるときの参考日（週）。準備の期間が無ければ None

決まり：参考日 ＝ 生産を始める週 − 準備の期間（代表値）。無い・読めない期間を、0 週やほかの値で補わない（「未算定」と出す）。
参考日は、実行できる期限ではない。その日まで待って同じ利益・資金・NPV が得られるとは、確かめていない。
"""
from __future__ import annotations

import csv
import os
from typing import Dict, List, Optional

from wom.finance.weeks import week_label, week_ord

FILE = "prep_weeks.csv"
LEVELS = ("low", "mid", "high", "year_end")
UNKNOWN = "未算定"
HEAD = "逆算した\n参考日（仮）"
ANSWER = "準備期間の仮定から逆算した参考日"


def read(folder: str) -> dict:
    """Never raises: a missing or wrong table only makes the reference dates 未算定."""
    out = {"steps": {}, "source": "", "problem": ""}
    try:
        with open(os.path.join(folder, FILE), encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        steps: Dict[int, Dict[str, int]] = {}
        for i, r in enumerate(rows, 2):
            level, text = (r.get("level") or "").strip(), (r.get("weeks") or "").strip()
            if level == "source":
                out["source"] = (r.get("note") or "").strip()
                continue
            step = (r.get("input_step") or "").strip()
            if level not in LEVELS or not (step.isascii() and step.isdigit()) or not (text.isascii() and text.isdigit()):
                raise ValueError(f"{FILE} の {i} 行目：input_step・weeks は 0 以上の整数、level は {'・'.join(LEVELS)}（今：{step!r}、{level!r}、{text!r}）")
            if level in steps.setdefault(int(step), {}):
                raise ValueError(f"{FILE} の {i} 行目：入力+{step} の {level} が 2 回ある")
            steps[int(step)][level] = int(text)
        out["steps"] = steps
    except (OSError, ValueError, csv.Error) as e:
        out["problem"] = f"{FILE} が無い" if isinstance(e, FileNotFoundError) else str(e)
    return out


def back(week: str, n: int) -> str:
    return week_label(week_ord(week) - n)


def reference(prep: dict, step: int, week: str, level: str = "mid") -> Optional[str]:
    n = prep["steps"].get(step, {}).get(level)
    return None if n is None or not week else back(week, n)


def cell(prep: dict, c: dict) -> str:
    """Q2 の表の 1 欄。増産しない行は「―」。"""
    if not c["step"]:
        return "―"
    w = reference(prep, c["step"], c["from"])
    return f"{w}\nの週初" if w else UNKNOWN


def answer(prep: dict, best: Dict[int, dict]) -> str:
    """答えの文。best：入力の増え方ごとの、期末までに未納が解消する最も遅い始まり（{"week": 週か None}）。"""
    out = []
    for s, b in best.items():
        w = b["week"] and reference(prep, s, b["week"])
        out.append(f"入力+{s}は 該当する案が無い" if not b["week"] else
                   f"入力+{s}は {b['week']} に始めるなら {w} の週初" if w else f"入力+{s}は {UNKNOWN}（準備の期間が無い）")
    known = any(b["week"] and reference(prep, s, b["week"]) for s, b in best.items())
    return f"{ANSWER}：{'、'.join(out)}" + ("。実行できる期限かどうかは未確認" if known else "")


def notes(prep: dict, steps: List[int], starts: Dict[int, List[str]]) -> List[str]:
    """参考日の読み方。starts：年末年始の例に出す、入力の増え方ごとの始まりの週。"""
    if prep["problem"]:
        return [f"参考日は{UNKNOWN}：{prep['problem']}。準備の期間を 0 週とはみなさない"]
    have = [s for s in steps if "mid" in prep["steps"].get(s, {})]
    if not have:
        return [f"参考日は{UNKNOWN}：{FILE} に、代表値（mid）が無い。準備の期間を 0 週とはみなさない"]
    p = prep["steps"]
    out = ["参考日は、その週の週初（月曜）までに、準備に着手する決裁を終える意味。金曜の会議で決めるなら、前の週の会議に載せる"]
    rng = [f"+{s} が {'・'.join(str(p[s][k]) for k in LEVELS[:3])} 週" for s in have if all(k in p[s] for k in LEVELS[:3])]
    mids = [f"+{s} は {p[s]['mid']} 週" for s in have]
    out.append(f"準備の期間の代表値は、{'、'.join(mids)}"
               + (f"。低・中・高は、{'、'.join(rng)}" if rng else "") + (f"。{prep['source']}" if prep["source"] else ""))
    for s in have:
        late = p[s].get("year_end")
        if late is not None and late > p[s]["mid"] and starts.get(s):
            eg = "、".join(f"{w} に始めるなら {back(w, late)}" for w in starts[s])
            out.append(f"年末年始に {late - p[s]['mid']} 週の停止がかかる仮の例では、入力+{s}の参考日は {late - p[s]['mid']} 週早まる（{eg}）")
    out.append("この参考日まで待っても、表の利益・資金・NPV が得られるとは確かめていない。表の案は、計画の初めから増産を前提に、作り置きや仕入の支払が決まっている。"
               "参考日までに確定する発注・生産・支払を固定して、計算し直したものではない")
    out.append("これは準備に着手する決裁の参考日で、費用を伴う契約の決裁は別。材料・包材の調達の期間との照合は、済んでいない")
    return out
