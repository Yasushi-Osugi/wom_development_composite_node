# -*- coding: utf-8 -*-
"""
事業の地図（製品 × 販路のマトリクス。設計 事業の地図 第 1 段 v0.2 §3）に出す状態・数・言葉。Tk を import しない。

新しい計算はしない：地図のデモが読み込んだ map_data.MapCase の demand・unmet（製品 × 販路 × 週）を、マスに並べ直すだけ。

    read_axes(plan)      行（plan.csv の sku_name の順）と列（markets.csv の初出の地域 → 市場、その中は nodes.csv の order）。
                         計画の表だけから決まり、週・案・前提を変えても変わらない
    cell(...)            1 つのマスの、色の状態・言葉・数・理由・確かめた最後の週
    build(...)           全部のマスと、行の合計・市場と地域ごとの赤と黄の数・上の 1 行
    unshown(...)         数を出せないとき（読み込み中・照合が通らない・N が未設定）の同じ形。数は 1 つも持たない

モデルに無い組と未算定のマスは lots が None（0 ではない）。合計に入れず、組の数だけを別に数える。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from wom.plan_cockpit import view_map as VMAP
from wom.plan_cockpit.view_map import BASE, CASE

RED, YELLOW, GREEN, GRAY = "red", "yellow", "green", "gray"      # 判定できた色
END, ABSENT, UNSHOWN = "end", "absent", "unshown"                 # 模様：先を確かめられない・モデルに無い・未算定
WORDS = {RED: "未納あり", YELLOW: "この先に未納", GREEN: "未納なし", GRAY: "需要なし", END: "先を確かめられない",
         ABSENT: "モデルに無い", UNSHOWN: "未算定"}
SIGNS = {RED: "●", YELLOW: "▲", GREEN: "✓", GRAY: "○", END: "／", ABSENT: "／", UNSHOWN: "／"}
END_WORD, END_TEXT = "今週末の未納", "翌週から先は確かめられない"       # 斜線のマスの言葉。色は付けない（判定は変えない）
WAITING = "読み込み中"
NOTE = "数字は、その週末の未納 lot。色は、市場の魅力や実績の良し悪しを表さない"


@dataclass(frozen=True)
class Column:
    channel: str
    market: str
    region: str


@dataclass(frozen=True)
class Axes:
    products: Tuple[str, ...]
    columns: Tuple[Column, ...]

    def markets(self) -> List[Tuple[str, str]]:
        """[(地域, 市場)] in the order of the columns."""
        return list(dict.fromkeys((c.region, c.market) for c in self.columns))

    def regions(self) -> List[str]:
        return list(dict.fromkeys(c.region for c in self.columns))


@dataclass(frozen=True)
class Cell:
    state: str
    lots: Optional[int]                  # その週末の未納。モデルに無い・未算定は None
    small: str                           # 小さな文字
    reason: str                          # 色の理由
    seen_to: str = ""                    # 確かめた最後の週
    ahead: Optional[int] = None          # 黄：何週後に未納か
    word: str = ""
    short: str = ""                      # 小さな文字が、狭いマスに入らないときの短い言い方

    @property
    def number(self) -> str:
        return "—" if self.lots is None else f"{self.lots:,}"

    @property
    def say(self) -> str:
        """横の欄の 1 行。斜線（先を確かめられない）は、今週末の数と、どこまで確かめられたかを分けて書く。"""
        return f"{self.word} {self.number} lot（{self.small.replace(chr(10), '')}）" if self.state == END else self.word


@dataclass
class Matrix:
    axes: Axes
    cells: Dict[Tuple[str, str], Cell]
    row_total: Dict[str, Optional[int]] = field(default_factory=dict)
    market_text: Dict[Tuple[str, str], str] = field(default_factory=dict)
    region_text: Dict[str, str] = field(default_factory=dict)
    headline: str = ""
    reasons: List[str] = field(default_factory=list)       # 数を出せない理由（空なら数を出している）
    now_text: str = ""                                     # 全部の組の、選んだ週末の未納
    end_text: str = ""                                     # 全部の組の、計画の最後の週末の未納
    span_text: str = ""                                    # 色が見ている期間


def read_axes(plan: dict) -> Axes:
    order = {n["node_id"]: n["order"] for n in plan["nodes"]}
    regions = list(dict.fromkeys(r["region"] for r in plan["markets"]))
    markets = list(dict.fromkeys(r["market"] for r in plan["markets"]))
    rows = sorted(plan["markets"], key=lambda r: (regions.index(r["region"]), markets.index(r["market"]),
                                                  order.get(r["channel"], 0), r["channel"]))
    return Axes(tuple(plan["sku_names"]), tuple(Column(r["channel"], r["market"], r["region"]) for r in rows))


def problems(plan: dict, axes: Axes, cases: Optional[dict] = None) -> List[str]:
    """Why the matrix of this plan cannot be shown (the world map does not depend on these)."""
    out = [plan["matrix"]["problem"]] if plan["matrix"]["problem"] else []
    if not axes.products:
        out.append("plan.csv に製品（sku_name:）が無いので、行を決められない")
    if not axes.columns:
        out.append("markets.csv が無いので、列（地域 → 市場 → 販路）を決められない")
    if cases and not out:                              # 軸に無い組を黙って落とさない（合計が足りなくなる）
        have, prod = {c.channel for c in axes.columns}, set(axes.products)
        pairs = {k for mc in cases.values() for k in mc.unmet}
        for what, x in (("販路 {} が markets.csv に無い", {c for _p, c in pairs} - have),
                        ("製品 {} が plan.csv の sku_name に無い", {p for p, _c in pairs} - prod)):
            if x:
                out.append("計算結果の" + what.format("・".join(sorted(x))) + "ので、合計が全部にならない")
    return out


def cell(mc, product: str, channel: str, w: int, n: int) -> Cell:
    """設計 §3 の表。n は先を見る週数（matrix_lookahead_weeks）。"""
    k = (product, channel)
    if k not in mc.unmet or k not in mc.demand:
        why = "この製品とこの販路の組は、計画のモデルに無い（需要が 0 という意味ではない）"
        return Cell(ABSENT, None, "", why, word=WORDS[ABSENT])
    u, d, weeks = mc.unmet[k], mc.demand[k], mc.weeks
    last = len(weeks) - 1
    end = min(w + n, last)
    seen, b = weeks[end], int(u[w])
    if b > 0:
        s = "この週の需要は 0 だが、前からの未納が残っている" if not d[w] else "その週末までに求められて、まだ届いていない量がある"
        return Cell(RED, b, "週末の未納", s, seen, word=WORDS[RED])
    nxt = np.flatnonzero(u[w + 1:end + 1])
    if len(nxt):
        j = int(nxt[0]) + 1
        return Cell(YELLOW, 0, f"最初の未納は {weeks[w + j]}", f"この週末は未納なし。計画の上で、{j} 週後の {weeks[w + j]} に未納が出る",
                    seen, j, f"{j} 週後に未納")
    if w + n > last:
        if w == last:
            return Cell(END, 0, f"計画の終わりのため、\n{END_TEXT}", f"今週末（{seen}）に未納は無い。計画がこの週で終わるので、{END_TEXT}",
                        seen, word=END_WORD, short=END_TEXT)
        return Cell(END, 0, f"確かめられたのは {seen} まで",
                    f"今週末に未納は無い。計画は {seen} で終わるので、{n} 週先までは確かめられない。確かめられた {seen} までに未納は無い",
                    seen, word=END_WORD)
    if not d[w:end + 1].any():
        return Cell(GRAY, 0, f"{seen} まで需要なし", f"確かめた {seen} まで、計画の需要が無い（市場に需要が無いという意味ではない）", seen,
                    word=WORDS[GRAY])
    return Cell(GREEN, 0, f"{seen} まで未納なし", f"この週末も、{n} 週先の {seen} までも、計画の上で未納は無い", seen, word=WORDS[GREEN])


def _count(cells: List[Cell]) -> Dict[str, int]:
    return {s: sum(c.state == s for c in cells) for s in WORDS}


def _side_text(cells: List[Cell]) -> str:
    n = _count(cells)
    if n[ABSENT] + n[UNSHOWN] == len(cells):
        return "—"
    return f"赤 {n[RED]}・黄 {n[YELLOW]}"


def headline(cells: List[Cell], word: str = "") -> str:
    """「赤 6 組・黄 0 組・緑 2 組／未納の計 73 lot」。赤・黄・緑はいつも、ほかは有るときだけ数える。"""
    n = _count(cells)
    if n[UNSHOWN] == len(cells):
        return f"{word or WORDS[UNSHOWN]} {len(cells)} 組"
    s = f"赤 {n[RED]} 組・黄 {n[YELLOW]} 組・緑 {n[GREEN]} 組"
    s += "".join(f"・{t} {n[k]} 組" for k, t in ((GRAY, "灰（需要なし）"), (END, WORDS[END])) if n[k])
    s += f"／未納の計 {sum(c.lots for c in cells if c.lots is not None):,} lot"
    rest = [f"{WORDS[k]} {n[k]} 組" for k in (ABSENT, UNSHOWN) if n[k]]
    return s + (f"（ほかに、{'・'.join(rest)}。計に入れていない）" if rest else "")


def build(plan: dict, axes: Axes, cases: dict, focus: str, w: int) -> Matrix:
    bad = problems(plan, axes, cases)
    if bad:
        return unshown(axes, bad)
    mc, n = cases[focus], plan["matrix"]["lookahead"]
    cells = {(p, c.channel): cell(mc, p, c.channel, w, n) for p in axes.products for c in axes.columns}
    m = Matrix(axes, cells)
    for p in axes.products:
        got = [cells[(p, c.channel)].lots for c in axes.columns]
        got = [x for x in got if x is not None]
        m.row_total[p] = sum(got) if got else None
    of = lambda ok: [cells[(p, c.channel)] for p in axes.products for c in axes.columns if ok(c)]
    m.market_text = {(g, k): _side_text(of(lambda c: (c.region, c.market) == (g, k))) for g, k in axes.markets()}
    m.region_text = {g: _side_text(of(lambda c: c.region == g)) for g in axes.regions()}
    m.headline = headline(list(cells.values()))
    shown = [k for k, c in cells.items() if c.lots is not None]
    weeks, last = mc.weeks, len(mc.weeks) - 1
    m.now_text, m.end_text = (f"全 {len(shown)} 組｜{t} {weeks[i]}：{sum(int(mc.unmet[k][i]) for k in shown):,} lot"
                              for t, i in (("選んだ週末", w), ("計画の最後の週末", last)))
    m.span_text = "色が見ている期間：" + (f"{weeks[w]} だけ（計画の最後の週。先 {n} 週は無い）" if w == last else
                                  f"{weeks[w]}〜{weeks[min(w + n, last)]}（選んだ週と、先 {n} 週" +
                                  ("のうち計画の終わりまで）" if w + n > last else "）"))
    return m


def unshown(axes: Axes, reasons: List[str], waiting: bool = False) -> Matrix:
    """No number at all: every cell is 未算定 (or 読み込み中) with the reason."""
    word = WAITING if waiting else WORDS[UNSHOWN]
    c = Cell(UNSHOWN, None, "", "／".join(reasons), word=word)
    cells = {(p, x.channel): c for p in axes.products for x in axes.columns}
    return Matrix(axes, cells, {p: None for p in axes.products}, {k: "—" for k in axes.markets()},
                  {g: "—" for g in axes.regions()}, headline(list(cells.values()), word), list(reasons))


# ── 横の欄 ────────────────────────────────────────────────────────────
def first_unmet(mc, k: Tuple[str, str]) -> str:
    i = np.flatnonzero(mc.unmet[k])
    return mc.weeks[i[0]] if len(i) else "なし"


def side_rows(cases: dict, product: str, channel: str, w: int) -> List[Tuple[str, object, object]]:
    """[(言葉, 基準の案, 増産の案)]。数え方は、世界地図の横の欄（view_map.table）と同じ MapCase.unmet。"""
    k = (product, channel)
    if any(k not in cases[x].unmet for x in (BASE, CASE)):
        return []
    b, c = cases[BASE], cases[CASE]
    return [("その週末の未納", int(b.unmet[k][w]), int(c.unmet[k][w])),
            ("計画の最後の週末の未納", int(b.unmet[k][-1]), int(c.unmet[k][-1])),
            ("最初の未納の週", first_unmet(b, k), first_unmet(c, k))]


def legend(n: Optional[int]) -> List[Tuple[str, str]]:
    """[(状態, 言葉)] of the legend."""
    ahead = f"{n} 週" if n else "N 週（未設定）"
    return [(RED, "赤：その週末に未納あり"), (YELLOW, f"黄：先の {ahead}以内に、計画の上で未納が出る"),
            (GREEN, f"緑：今も先の {ahead}も、計画の上で未納なし"), (GRAY, "灰：確かめた期間の計画の需要なし"),
            (END, "斜線：先を確かめられない・モデルに無い・未算定")]


def title(plan: dict, product: str, channel: str) -> str:
    return f"{VMAP.product_name(plan, product)} × {VMAP.name(plan, channel)}"
