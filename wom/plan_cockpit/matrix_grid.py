# -*- coding: utf-8 -*-
"""
事業の地図のマス目（設計 事業の地図 第 1 段 v0.2 §4・§8）。view_matrix.Matrix を、固定した行と列の見出しの中に描く。

見出しと枠は、大きさか送りが変わったときだけ描き直す。週・案・前提を変えたときは、マスの色と文字だけを書き換える。
行と列が多くて入らないときは、文字を縮めず、見出しを残したまま行と列を送る（下と右の送りの棒は、要るときだけ出る）。
"""
from __future__ import annotations

import tkinter as tk
from typing import Callable, Dict, List, Optional, Tuple

from wom.plan_cockpit import view_map as VMAP
from wom.plan_cockpit import view_matrix as VX
from wom.plan_cockpit.screen import GRAY, GREEN, LIGHT, f

FILL = {VX.RED: "#f9dcd8", VX.YELLOW: "#fdf0c4", VX.GREEN: "#e0f1e8", VX.GRAY: "#e9ebec", VX.END: "#ffffff",
        VX.ABSENT: "#f1f1f1", VX.UNSHOWN: "#ffffff"}
INK = {VX.RED: "#a3180f", VX.YELLOW: "#7a5200", VX.GREEN: "#1a6b4a", VX.GRAY: "#555555", VX.END: "#444444",
       VX.ABSENT: "#555555", VX.UNSHOWN: "#555555"}
HATCHED = (VX.END, VX.ABSENT, VX.UNSHOWN)
HATCH, LINE, STRONG = "#c4cbc9", "#c9d3d0", "#5d726c"
HEAD_W, TOTAL_W = 104, 86                                          # 行の見出しと、右端の合計の幅
REGION_H, MARKET_H, CHANNEL_H, COUNT_H = 26, 26, 44, 24
MIN_W, MAX_W, MIN_H, MAX_H = 130, 236, 92, 168                    # 1 つのマスの大きさ


class MatrixGrid(tk.Frame):
    def __init__(self, parent, plan: dict, axes: VX.Axes, on_cell: Callable[[str, str], None]):
        super().__init__(parent, bg="white")
        self.plan, self.axes, self.on_cell = plan, axes, on_cell
        self.matrix: Optional[VX.Matrix] = None
        self.selected: Tuple[str, str] = ("", "")
        self.c0 = self.r0 = 0                                      # 送り：最初に見える列と行
        self.size = (0, 0)                                         # 見える列と行の数
        self.items: Dict[Tuple[str, str], dict] = {}
        self.boxes: Dict[Tuple[str, str], Tuple[float, float, float, float]] = {}
        self.totals: Dict[str, int] = {}
        self.counts: Dict[object, int] = {}
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, bg="white", highlightthickness=0, width=200, height=200)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.xbar = tk.Scrollbar(self, orient="horizontal", command=lambda *a: self._scroll("c0", *a))
        self.ybar = tk.Scrollbar(self, orient="vertical", command=lambda *a: self._scroll("r0", *a))
        self.canvas.bind("<Configure>", lambda _e: self.layout())
        self.canvas.bind("<Button-1>", self._press)

    # ── 送り ──────────────────────────────────────────────────────────
    def _scroll(self, which: str, action: str, *args):
        n = len(self.axes.columns if which == "c0" else self.axes.products)
        i = round(float(args[0]) * n) if action == "moveto" else getattr(self, which) + int(args[0])
        self.goto(**{which: i})

    def goto(self, c0: Optional[int] = None, r0: Optional[int] = None):
        self.c0 = self.c0 if c0 is None else c0
        self.r0 = self.r0 if r0 is None else r0
        self.layout()

    def reveal(self, product: str, channel: str):
        """選んだマスが見える所まで送る。"""
        cols = [c.channel for c in self.axes.columns]
        if product not in self.axes.products or channel not in cols or not all(self.size):
            return
        i, j, (nc, nr) = cols.index(channel), self.axes.products.index(product), self.size
        c0 = min(max(self.c0, i - nc + 1), i)
        r0 = min(max(self.r0, j - nr + 1), j)
        if (c0, r0) != (self.c0, self.r0):
            self.goto(c0, r0)

    # ── 見出しと枠 ─────────────────────────────────────────────────────
    def layout(self):
        cv, ax = self.canvas, self.axes
        cv.delete("all")
        self.items, self.boxes, self.totals, self.counts = {}, {}, {}, {}
        W, H = cv.winfo_width(), cv.winfo_height()
        nC, nR = len(ax.columns), len(ax.products)
        if W < 50 or not nC or not nR:
            return
        regions = len(ax.regions()) > 1                             # 地域が 1 つなら、その数は上の 1 行と同じ
        top, foot = REGION_H + MARKET_H + CHANNEL_H, COUNT_H * (2 if regions else 1) + 4
        roomw, roomh = W - HEAD_W - TOTAL_W - 2, H - top - foot
        nc, nr = min(nC, max(1, int(roomw // MIN_W))), min(nR, max(1, int(roomh // MIN_H)))
        cw, ch = min(MAX_W, roomw / nc), min(MAX_H, max(MIN_H, roomh / nr))
        self.size = (nc, nr)
        self.c0, self.r0 = max(0, min(self.c0, nC - nc)), max(0, min(self.r0, nR - nr))
        for bar, first, seen, all_, place in ((self.xbar, self.c0, nc, nC, dict(row=1, column=0, sticky="ew")),
                                              (self.ybar, self.r0, nr, nR, dict(row=0, column=1, sticky="ns"))):
            if seen < all_:
                bar.grid(**place)
                bar.set(first / all_, (first + seen) / all_)
            else:
                bar.grid_forget()
        cols, rows = ax.columns[self.c0:self.c0 + nc], ax.products[self.r0:self.r0 + nr]
        x0, x1, y1 = HEAD_W, HEAD_W + cw * nc, top + ch * nr
        name = lambda k: self.plan["names"].get(k, k)
        mid = lambda a, b: (a + b) / 2
        # 列の見出し：地域 → 市場 → 販路。区切りの線は、地域の境を太く、市場の境を細く
        for y, h, key, bold, bg in ((0, REGION_H, lambda c: c.region, True, LIGHT),
                                    (REGION_H, MARKET_H, lambda c: (c.region, c.market), True, "#f3f8f7")):
            i = 0
            while i < nc:
                j = i
                while j < nc and key(cols[j]) == key(cols[i]):
                    j += 1
                a, b = x0 + i * cw, x0 + j * cw
                k = key(cols[i])
                cv.create_rectangle(a, y, b, y + h, fill=bg, outline=LINE)
                cv.create_text(mid(a, b), y + h / 2, text=name(k if isinstance(k, str) else k[1]), font=f(10, bold), width=b - a - 6,
                               fill=GREEN, tags="head")
                i = j
        for i, c in enumerate(cols):
            cv.create_text(x0 + (i + .5) * cw, REGION_H + MARKET_H + CHANNEL_H / 2, text=VMAP.name(self.plan, c.channel),
                           font=f(10, True), width=cw - 8, justify="center", tags="head")
        cv.create_text(8, top - CHANNEL_H / 2, text="製品 ＼ 販路", font=f(9), fill=GRAY, anchor="w")
        cv.create_text(x1 + TOTAL_W / 2, top - CHANNEL_H / 2, text="その週末の\n未納の計", font=f(9), fill=GRAY, justify="center")
        for r, p in enumerate(rows):
            y = top + r * ch
            cv.create_text(8, y + ch / 2, text=VMAP.product_name(self.plan, p), font=f(12, True), anchor="w", width=HEAD_W - 12,
                           tags="head")
            self.totals[p] = cv.create_text(x1 + TOTAL_W / 2, y + ch / 2, font=f(14, True), justify="center")
            for i, c in enumerate(cols):
                self._cell((p, c.channel), x0 + i * cw, y, x0 + (i + 1) * cw, y + ch)
        for r in range(nr + 1):
            cv.create_line(0, top + r * ch, x1 + TOTAL_W, top + r * ch, fill=LINE)
        # 列のまとまりの下：市場（地域が 2 つ以上なら地域も）の、赤と黄のマスの数
        spans = [(lambda c: (c.region, c.market), y1 + 2)] + ([(lambda c: c.region, y1 + 2 + COUNT_H)] if regions else [])
        for key, y in spans:
            i = 0
            while i < nc:
                j = i
                while j < nc and key(cols[j]) == key(cols[i]):
                    j += 1
                self.counts[key(cols[i])] = cv.create_text(x0 + mid(i, j) * cw, y + COUNT_H / 2, font=f(9, True), fill="#333")
                i = j
        for n, t in enumerate(("市場の赤・黄", "地域の赤・黄") if regions else ("市場の赤・黄",)):
            cv.create_text(8, y1 + 2 + COUNT_H * (n + .5), text=t, font=f(9), fill=GRAY, anchor="w")
        for i in range(nc + 1):
            a = cols[i - 1] if i else None
            b = cols[i] if i < nc else None
            if a is None or b is None or a.region != b.region:
                cv.create_line(x0 + i * cw, 0, x0 + i * cw, y1 + foot - 2, fill=STRONG, width=2, tags="region_line")
            elif a.market != b.market:
                cv.create_line(x0 + i * cw, REGION_H, x0 + i * cw, y1 + COUNT_H, fill=STRONG, tags="market_line")
        self.border = cv.create_rectangle(0, 0, 0, 0, outline=GREEN, width=4, state="hidden")
        self.paint()

    def _cell(self, k, x0, y0, x1, y1):
        cv = self.canvas
        a, b, c, d = x0 + 3, y0 + 3, x1 - 3, y1 - 3
        self.boxes[k] = (x0, y0, x1, y1)
        rect = cv.create_rectangle(a, b, c, d, outline=LINE)
        tag, h, s = f"hatch{len(self.items)}", d - b, a - (d - b) + 8                     # 斜線：左下から右上へ、マスの中だけ
        while s < c:
            p, q = max(s, a), min(s + h, c)
            if q > p:
                cv.create_line(p, d - (p - s), q, d - (q - s), fill=HATCH, tags=tag)
            s += 12
        x, w = (a + c) / 2, c - a - 6
        big = b + (d - b) * .48
        self.items[k] = {"rect": rect, "hatch": tag,
                         "word": cv.create_text(x, b + (d - b) * .17, font=f(10, True), width=w, justify="center"),
                         "num": cv.create_text(x, big, font=f(21, True)),
                         "small": cv.create_text(x, b + (d - b) * .83, font=f(9), width=w, justify="center"),
                         "mid": b + (d - b) * .83, "low": d - 2}

    # ── マスの色と文字 ──────────────────────────────────────────────────
    def show(self, matrix: VX.Matrix, selected: Tuple[str, str]):
        self.matrix, self.selected = matrix, selected
        self.paint()

    def paint(self):
        m, cv = self.matrix, self.canvas
        if m is None or not self.items:
            return
        for k, it in self.items.items():
            c = m.cells[k]
            ink = INK[c.state]
            cv.itemconfigure(it["rect"], fill=FILL[c.state])
            cv.itemconfigure(it["hatch"], state="normal" if c.state in HATCHED else "hidden")
            cv.itemconfigure(it["word"], text=f"{VX.SIGNS[c.state]} {c.word}", fill=ink)
            cv.itemconfigure(it["num"], text=c.number + (" lot" if c.lots is not None else ""), fill=ink if c.lots else "#444")
            cv.itemconfigure(it["small"], text=c.small, fill="#333")
            if c.short or it.get("moved"):
                self._fit_small(it, c)
        for p, t in self.totals.items():
            v = m.row_total[p]
            cv.itemconfigure(t, text="—" if v is None else f"{v:,} lot", fill=INK[VX.RED] if v else "#333")
        for k, t in self.counts.items():
            cv.itemconfigure(t, text=(m.region_text if isinstance(k, str) else m.market_text)[k])
        box = self.boxes.get(self.selected)
        if box:
            cv.coords(self.border, box[0] + 2, box[1] + 2, box[2] - 2, box[3] - 2)
        cv.itemconfigure(self.border, state="normal" if box else "hidden")

    def _fit_small(self, it: dict, c: VX.Cell):
        """長い小さな文字を、マスの下に収める。数字に重なるほど狭いマスでは、短い言い方にする。"""
        cv = self.canvas
        x = cv.coords(it["small"])[0]
        cv.coords(it["small"], x, it["mid"])
        it["moved"] = bool(c.short)
        for t in (c.small, c.short) if c.short else ():
            cv.itemconfigure(it["small"], text=t)
            _a, top, _b, low = cv.bbox(it["small"])
            up = max(0, low - it["low"])
            cv.coords(it["small"], x, it["mid"] - up)
            if top - up + 2 >= cv.bbox(it["num"])[3]:
                break

    def _press(self, e):
        for k, (x0, y0, x1, y1) in self.boxes.items():
            if x0 <= e.x < x1 and y0 <= e.y < y1:
                self.on_cell(*k)
                return

    # ── 試験が読むもの ──────────────────────────────────────────────────
    def texts(self) -> List[str]:
        """画面に見えている文字の全部。"""
        cv = self.canvas
        return [cv.itemcget(i, "text") for i in cv.find_all() if cv.type(i) == "text" and cv.itemcget(i, "state") != "hidden"]


class Legend(tk.Frame):
    """色・記号・言葉の意味と、数字の注。"""
    def __init__(self, parent, n: Optional[int]):
        super().__init__(parent, bg="white")
        for i, (state, text) in enumerate(VX.legend(n)):
            g = tk.Frame(self, bg="white")
            g.grid(row=i // 3, column=i % 3, sticky="w", padx=(0, 18), pady=1)
            c = tk.Canvas(g, width=26, height=18, bg=FILL[state], highlightthickness=1, highlightbackground=LINE)
            c.pack(side="left")
            if state in HATCHED:
                for x in range(-18, 30, 8):
                    c.create_line(x, 20, x + 20, 0, fill=HATCH)
            c.create_text(14, 10, text=VX.SIGNS[state], font=f(10, True), fill=INK[state])
            tk.Label(g, text=text, font=f(9), bg="white").pack(side="left", padx=(5, 0))
        tk.Label(self, text=VX.NOTE + (f"。先を見る {n} 週は、仮の値" if n else ""), font=f(9), fg=GRAY, bg="white").grid(
            row=9, column=0, columnspan=3, sticky="w")
