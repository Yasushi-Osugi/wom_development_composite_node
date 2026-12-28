# -*- coding: utf-8 -*-
"""
経営コックピット「画面は 5 つ、計画は 1 つ」の画面（設計 §6、段2「モノの動きが見える」）。表を並べるだけで、計算しない
（view_model.build の結果をそのまま出す）。起動は `python -m main --cockpit-plan --plan <計画のフォルダ>`。

    上        題名と期間／見直す判断の件数／タブ（見直す件数）／共通の前提（ボタン）
              赤い帯（見直す判断を 1 件 1 行。左の問いを押すと、その画面へ移る。右が理由）
    全体      結論の 1 文／5 つの数字と、最初の前提との差／左に「お金」、右に「モノ」／4 つの計画のカード
    資金      全期間の資金の累計（間接部門の費用を入れる前と後）、不足の中身、この計画を支える判断
    人員とAI  この計画を支える判断の一覧（図は次の段）
    需要      販路ごとの売上・粗利（四半期）、販路ごとのまとめ（販路の利益まで）、年ごとの売上、判断
    供給      モノの流れ、需給の釣り合い、工場の稼働率と出荷、工場の出荷時点の粗利、金額の流れ、判断

図を足す・並べ替えるときは、charts.py に描く関数を足し、下の節の表（SUPPLY_SECTIONS・DEMAND_SECTIONS・
OVERVIEW_SECTIONS）の行を足すか並べ替える。節は「題・説明・図（か表）・補足・注意」の形を共通に持つ。

計算結果は起動の後に裏で 1 回だけ読む（results.load_all）。前提の切り替えは、読んだ結果から表を作り直し、見えている
画面の図だけを描き直す（ほかの画面の図は、開いたときに描く）。目盛は全部の選択肢が収まる範囲に固定している。
「案を比べて、決める」は、今の比較の画面（wom/cockpit/compare_screen.py）を別の窓で開く。ネットワークに出ない。
"""
from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Callable, Dict, List, Optional

import wom.cockpit  # noqa: F401  (日本語のフォントの設定)
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from wom.plan_cockpit import PlanError
from wom.plan_cockpit import charts as CH
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import results as RS
from wom.plan_cockpit import view_model as VM

GREEN = "#0b4f46"
TEAL = "#0e7c6b"
GOOD = "#1a7f5a"
LIGHT = "#e6f0ee"
RED = "#b3261e"
YELLOW = "#f9d25b"
GRAY = "#666666"
BLUE = "#33539e"
FONT = "Yu Gothic UI"
LATER_MS = 80                  # 窓の下に隠れている図を描くまでの間（ミリ秒）
RIGHT_W = 540                 # 右の判断の欄の幅（中身より広く固定する。中身で幅が動くと、左の図が描き直しになる）
STATE_STYLE = {"見直す": (RED, "white"), "決定": (GREEN, "white"), "条件待ち": (YELLOW, "#222"),
               "未検討": ("#e3e6e5", "#222"), "今は不要": ("#e3e6e5", "#222")}


def f(size: int, bold: bool = False):
    return (FONT, size, "bold") if bold else (FONT, size)


def _month(w):
    return VM.month(w)


# 節の表：(view model の鍵, 描く関数 か "table", 図の高さ px)。並べ替え・追加はここだけ。
OVERVIEW_SECTIONS = [("money", lambda fig, d: CH.draw_cash_overview(fig, d, _month), 330),
                     ("goods", CH.draw_goods_overview, 360)]
SUPPLY_SECTIONS = [("balance", CH.draw_balance, 330), ("util_ship", CH.draw_util_ship, 320),
                   ("factory_gp", CH.draw_factory_gp, 250), ("waterfall", CH.draw_waterfall, 280)]
DEMAND_SECTIONS = [("revenue", CH.draw_stack, 260), ("gross_profit", CH.draw_stack, 260),
                   ("table", "table", 0), ("years", "table", 0)]


# ── 表（画面と試験が同じ文を使う） ─────────────────────────────────────
def table_cells(d: dict) -> List[List[str]]:
    """The cells of a table section (the head first)."""
    if "total" in d:                       # 販路ごとのまとめ
        out = [list(d["head"])]
        for r in d["rows"] + [d["total"]]:
            row = [r["name"]]
            for k in ("revenue", "gross_profit"):
                row.append(r[k] + (f"\n{r['delta'][k]}" if r["delta"][k] else ""))
            row.append(r["rate"])
            row.append(r["left"] + (f"\n{r['delta']['left']}" if r["delta"]["left"] else ""))
            out.append(row)
        return out
    return [list(d["head"])] + [list(r) for r in d["rows"]]


def section_texts(d: Optional[dict]) -> dict:
    """The texts of a section around its figure."""
    d = d or {}
    extra = [x for x in (d.get("rates"), d.get("total") if isinstance(d.get("total"), str) else None,
                         d.get("order_text"), d.get("note")) if x]
    return {"title": d.get("title", ""), "sub": d.get("sub", ""), "extra": "　".join(extra),
            "notes": "\n".join("※" + x for x in d.get("notes", []) or [])}


def flow_texts(fl: dict) -> List[str]:
    """モノの流れの文（画面に出す順）。"""
    out = ["原料", fl["material"], f"{fl['in_per_week']}\n→", f"{fl['factory']}　{fl['status']}"]
    for x in fl["loads"]:
        out += [x["name"], x["text"]]
    out.append(fl["load_note"])
    out += [fl["inventory_title"]] + fl["inventory_lines"] + [fl["inventory_change"]]
    out.append(f"{fl['out_per_week']}\n→")
    for m in fl["markets"]:
        out += [f"{m['name']}　{m['per_week']}　{m['lt']}", m["channels"]]
    return out


def kpi_note(k: dict) -> str:
    return k["delta"]["text"] if k.get("delta") else k["note"]


def kpi_color(k: dict) -> str:
    if k.get("delta"):
        return GOOD if k["delta"]["good"] else RED
    return RED if k["alert"] else GRAY


# ── 節 ────────────────────────────────────────────────────────────────
class Section:
    """題・説明・図（か表）・補足・注意。"""

    def __init__(self, parent, key: str, draw, height: int, rule: bool = True, width: float = 8.0,
                 wrap: int = 820):
        self.key, self.draw_fn, self.data, self.dirty = key, draw, None, False
        fr = tk.Frame(parent, bg="white")
        fr.pack(fill="x", pady=(10, 0))
        self.frame = fr
        if rule:
            tk.Frame(fr, bg="#222", height=3).pack(fill="x", pady=(0, 6))
        self.title = tk.Label(fr, text="", font=f(13, True), bg="white", anchor="w", justify="left", wraplength=wrap)
        self.title.pack(fill="x")
        self.sub = tk.Label(fr, text="", font=f(9), fg=GRAY, bg="white", anchor="w", justify="left", wraplength=wrap)
        self.sub.pack(fill="x")
        self.fig = self.canvas = self.table = None
        if draw == "table":
            self.table = tk.Frame(fr, bg="white")
            self.table.pack(fill="x", pady=(6, 0))
        else:
            self.fig = Figure(figsize=(width, height / 100), dpi=100)
            self.canvas = FigureCanvasTkAgg(self.fig, fr)
            w = self.canvas.get_tk_widget()
            w.config(width=600, height=height)
            w.pack(fill="x")
        self.extra = tk.Label(fr, text="", font=f(10, True), bg="white", anchor="w", justify="left", wraplength=wrap)
        self.extra.pack(fill="x")
        self.notes = tk.Label(fr, text="", font=f(9), fg="#555555", bg="white", anchor="w", justify="left",
                              wraplength=wrap)
        self.notes.pack(fill="x")

    def fill(self, d: Optional[dict]):
        if d == self.data and getattr(self, "_filled", False):
            return                                     # 同じ表：描き直さない
        self._filled = True
        self.data = d
        t = section_texts(d)
        self.title.config(text=t["title"])
        self.sub.config(text=t["sub"])
        self.extra.config(text=t["extra"])
        self.notes.config(text=t["notes"])
        if self.table is not None:
            self._fill_table(d)
        else:
            self.dirty = True

    def _fill_table(self, d):
        cells = table_cells(d) if d else []
        old = getattr(self, "cells", [])
        if old and [len(r) for r in old] == [len(r) for r in cells]:   # 同じ形：文だけ替える
            for row, txts in zip(old, cells):
                for lb, txt in zip(row, txts):
                    lb.config(text=txt)
            return
        for w in self.table.winfo_children():
            w.destroy()
        self.cells = []
        if not d:
            return
        for i, row in enumerate(cells):
            cl = []
            for j, txt in enumerate(row):
                bold = i == 0 or (i == len(cells) - 1 and "total" in d)
                lb = tk.Label(self.table, text=txt, font=f(10, bold), bg="#f3f5f4" if i == 0 else "white",
                              anchor="w" if j == 0 else "e", justify="right", padx=8, pady=2)
                lb.grid(row=i, column=j, sticky="ew")
                cl.append(lb)
            self.cells.append(cl)
        for j in range(len(self.cells[0])):
            self.table.grid_columnconfigure(j, weight=1)

    def draw(self):
        if self.fig is None or not self.dirty:
            return
        d = self.data
        if d is None or d.get("computed") is False and self.key != "goods":
            CH.no_data(self.fig, "／".join((d or {}).get("reasons", [])) or "数字を出せません")
        else:
            self.draw_fn(self.fig, d)
        self.canvas.draw_idle()
        self.dirty = False

    def texts(self) -> dict:
        out = {k: getattr(self, k).cget("text") for k in ("title", "sub", "extra", "notes")}
        if self.table is not None:
            out["cells"] = [[c.cget("text") for c in row] for row in getattr(self, "cells", [])]
        return out


class PlanCockpit(tk.Frame):
    def __init__(self, master, plan_dir: str, values: Optional[Dict[str, dict]] = None, loader=None):
        super().__init__(master, bg="white")
        self.master = master
        self.plan = PL.read_plan(plan_dir)
        self.sel = PL.default_selection(self.plan)
        self.screen = "overview"
        self.cache: Dict[str, dict] = dict(values or {})
        self._loader = loader
        self._q: "queue.Queue" = queue.Queue()
        self.vm: Optional[dict] = None
        self.last_switch_seconds: Optional[float] = None
        self.load_seconds: Optional[float] = None
        self.compare_windows: List[tk.Toplevel] = []
        self.sections: Dict[str, List[Section]] = {}
        self._stale: set = set()                      # 前提を変えた後、まだ作り直していない（隠れている）画面
        self._build()
        if len(self.cache) < len(self.plan["results"]):
            self._start_loading()
        else:
            self.render()

    # ── 読み込み ──────────────────────────────────────────────────────
    def _start_loading(self):
        self.status.config(text="計算結果を読み込んでいます…")
        t0 = time.perf_counter()

        def work():
            def prog(i, n, label):
                self._q.put(("progress", f"計算結果を読み込んでいます（{i + 1}/{n} {label}）"))
            try:
                for opt, v in RS.load_all(self.plan, prog).items() if self._loader is None else \
                        ((o, self._loader(self.plan, o, "")) for o in self.plan["results"]):
                    self._q.put(("value", (opt, v)))
            finally:
                self._q.put(("done", time.perf_counter() - t0))
        threading.Thread(target=work, daemon=True).start()
        self.after(100, self._poll)

    def _poll(self):
        done = None
        while not self._q.empty():
            k, x = self._q.get()
            if k == "progress":
                self.status.config(text=x)
            elif k == "value":
                self.cache[x[0]] = x[1]
            else:
                done = x
        if done is not None:
            self.load_seconds = done
            self.status.config(text="")
            self.render()
        else:
            self.after(100, self._poll)

    def loaded(self) -> bool:
        return len(self.cache) >= len(self.plan["results"])

    # ── 枠 ────────────────────────────────────────────────────────────
    def _build(self):
        self.pack(fill="both", expand=True)
        head = tk.Frame(self, bg=GREEN)
        head.pack(fill="x")
        top = tk.Frame(head, bg=GREEN)
        top.pack(fill="x", padx=28, pady=(14, 4))
        left = tk.Frame(top, bg=GREEN)
        left.pack(side="left")
        self.title_lbl = tk.Label(left, text=self.plan["title"], font=f(20, True), fg="white", bg=GREEN)
        self.title_lbl.pack(anchor="w")
        self.sub_lbl = tk.Label(left, text="", font=f(10), fg="white", bg=GREEN)
        self.sub_lbl.pack(anchor="w")
        self.badge = tk.Label(top, text="", font=f(12, True), bg=YELLOW, fg="#222", padx=14, pady=8)
        self.tabs_row = tk.Frame(head, bg=GREEN)
        self.tabs_row.pack(fill="x", padx=28)
        self.tab_lbls: Dict[str, tk.Label] = {}
        for s in PL.TAB_ORDER:
            lb = tk.Label(self.tabs_row, text=PL.SCREENS[s], font=f(11, True), padx=16, pady=8, cursor="hand2")
            lb.pack(side="left")
            lb.bind("<Button-1>", lambda _e, s=s: self.show(s))
            self.tab_lbls[s] = lb
        # 共通の前提
        bar = tk.Frame(self, bg=LIGHT)
        bar.pack(fill="x")
        inner = tk.Frame(bar, bg=LIGHT)
        inner.pack(fill="x", padx=28, pady=8)
        tk.Label(inner, text="全部の画面に\n共通の前提", font=f(10, True), bg=LIGHT, justify="left").pack(
            side="left", padx=(0, 24))
        self.opt_btns: Dict[str, Dict[str, tk.Label]] = {}
        for p in self.plan["premises"]:
            g = tk.Frame(inner, bg=LIGHT)
            g.pack(side="left", padx=(0, 22))
            tk.Label(g, text=p["label"], font=f(9, True), bg=LIGHT).pack(anchor="w")
            row = tk.Frame(g, bg=GREEN, padx=1, pady=1)
            row.pack(anchor="w")
            self.opt_btns[p["id"]] = {}
            for o in p["options"]:
                b = tk.Label(row, text=o["label"], font=f(10), padx=10, pady=5, cursor="hand2")
                b.pack(side="left", padx=(0, 1))
                b.bind("<Button-1>", lambda _e, k=p["id"], v=o["id"]: self.select(k, v))
                self.opt_btns[p["id"]][o["id"]] = b
        # 赤い帯（1 件 1 行）
        self.band = tk.Frame(self, bg=RED)
        self.band_title = tk.Label(self.band, text="", font=f(11, True), bg=RED, fg="white", anchor="w")
        self.band_title.pack(fill="x", padx=28, pady=(8, 2))
        self.band_rows = tk.Frame(self.band, bg=RED)
        self.band_rows.pack(fill="x", padx=28, pady=(0, 8))
        self.band_items: List[tuple] = []
        self.status = tk.Label(self, text="", font=f(10), fg=GRAY, bg="white", anchor="w", padx=28)
        self.status.pack(fill="x")
        # 縦に送る本体
        body = tk.Frame(self, bg="white")
        body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(body, bg="white", highlightthickness=0)
        sb = ttk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.page = tk.Frame(self.canvas, bg="white")
        self._win = self.canvas.create_window(0, 0, window=self.page, anchor="nw")
        self.page.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self.canvas.bind_all("<MouseWheel>", self._wheel)
        self.pages: Dict[str, tk.Frame] = {}
        self.footers: List[tk.Label] = []
        self._build_overview()
        self._build_cash()
        self._build_people()
        self._build_supply()
        self._build_demand()

    def _wheel(self, e):
        if self.canvas.winfo_exists():
            self.canvas.yview_scroll(int(-e.delta / 120), "units")

    def _page(self, s: str) -> tk.Frame:
        fr = tk.Frame(self.page, bg="white")
        self.pages[s] = fr
        self.sections[s] = []
        return fr

    def _columns(self, fr: tk.Frame):
        cols = tk.Frame(fr, bg="white")
        cols.pack(fill="both", expand=True, padx=28, pady=(6, 0))
        cols.grid_columnconfigure(0, weight=1)
        cols.grid_columnconfigure(1, minsize=RIGHT_W)
        left = tk.Frame(cols, bg="white")
        left.grid(row=0, column=0, sticky="nsew")
        right = tk.Frame(cols, bg="white")
        right.grid(row=0, column=1, sticky="new", padx=(30, 0))
        return left, right

    def _footer(self, fr: tk.Frame) -> tk.Label:
        tk.Frame(fr, bg="#dddddd", height=1).pack(fill="x", padx=28, pady=(18, 6))
        lb = tk.Label(fr, text="", font=f(9), fg=GRAY, bg="white", justify="left", anchor="w", wraplength=1340)
        lb.pack(fill="x", padx=28, pady=(0, 14))
        self.footers.append(lb)
        return lb

    def _headline(self, fr: tk.Frame, sub: bool = True):
        h = tk.Label(fr, text="", font=f(15, True), bg="white", anchor="w", justify="left", wraplength=1300)
        h.pack(fill="x", padx=28, pady=(12, 0))
        s = None
        if sub:
            s = tk.Label(fr, text="", font=f(9), fg=GRAY, bg="white", anchor="w")
            s.pack(fill="x", padx=28)
        return h, s

    def _sections(self, s: str, parent, specs, width=8.0):
        for key, draw, h in specs:
            self.sections[s].append(Section(parent, key, draw, h, width=width))

    def _build_overview(self):
        fr = self._page("overview")
        self.ov_head, _ = self._headline(fr, sub=False)
        tk.Frame(fr, bg="#222", height=3).pack(fill="x", padx=28, pady=(8, 8))
        grid = tk.Frame(fr, bg="white")
        grid.pack(fill="x", padx=28)
        self.kpi_lbls = []
        for i in range(5):
            grid.grid_columnconfigure(i, weight=1, uniform="kpi")
            c = tk.Frame(grid, bg="white")
            c.grid(row=0, column=i, sticky="nw")
            a = tk.Label(c, text="", font=f(10), bg="white", anchor="w")
            b = tk.Label(c, text="", font=f(18, True), bg="white", anchor="w")
            n = tk.Label(c, text="", font=f(9, True), fg=GRAY, bg="white", anchor="w", justify="left", wraplength=240)
            for w in (a, b, n):
                w.pack(anchor="w")
            self.kpi_lbls.append((a, b, n))
        two = tk.Frame(fr, bg="white")
        two.pack(fill="x", padx=28, pady=(4, 0))
        two.grid_columnconfigure(0, weight=1, uniform="ov")
        two.grid_columnconfigure(1, weight=1, uniform="ov")
        for i, (key, draw, h) in enumerate(OVERVIEW_SECTIONS):
            col = tk.Frame(two, bg="white")
            col.grid(row=0, column=i, sticky="nsew", padx=(0, 24) if i == 0 else (0, 0))
            self.sections["overview"].append(Section(col, key, draw, h, rule=False, width=6.6, wrap=640))
        tk.Label(fr, text="4つの計画の、いちばん大事なこと", font=f(14, True), bg="white", anchor="w").pack(
            fill="x", padx=28, pady=(16, 6))
        cards = tk.Frame(fr, bg="white")
        cards.pack(fill="x", padx=28)
        self.card_w = []
        for i in range(4):
            c = tk.Frame(cards, bg="white")
            c.grid(row=0, column=i, sticky="nsew", padx=(0, 22))
            cards.grid_columnconfigure(i, weight=1, uniform="card")
            tk.Frame(c, bg="#222", height=3).pack(fill="x", pady=(0, 8))
            t = tk.Label(c, text="", font=f(10), bg="white", anchor="w")
            s = tk.Label(c, text="", font=f(12, True), bg="white", anchor="w", justify="left", wraplength=300)
            n = tk.Label(c, text="", font=f(9), fg=GRAY, bg="white", anchor="w")
            r = tk.Label(c, text="", font=f(9), fg=RED, bg="white", anchor="w")
            b = tk.Button(c, text="この画面を開く", font=f(10, True), fg=GREEN, bg="white", relief="solid", bd=1,
                          padx=10, pady=4)
            for w in (t, s, n, r):
                w.pack(fill="x")
            b.pack(anchor="w", pady=(8, 0))
            self.card_w.append((t, s, n, r, b))
        self.ov_footer = self._footer(fr)

    def _build_cash(self):
        fr = self._page("cash")
        left, right = self._columns(fr)
        self.cash_head = tk.Label(left, text="", font=f(15, True), bg="white", anchor="w", justify="left",
                                  wraplength=800)
        self.cash_head.pack(fill="x", pady=(6, 0))
        self.cash_sub = tk.Label(left, text="", font=f(9), fg=GRAY, bg="white", anchor="w")
        self.cash_sub.pack(fill="x")
        self.cash_fig = Figure(figsize=(8.0, 3.3), dpi=100)
        self.cash_canvas = FigureCanvasTkAgg(self.cash_fig, left)
        w = self.cash_canvas.get_tk_widget()
        w.config(width=600, height=320)
        w.pack(fill="x")
        self.bd_title = tk.Label(left, text="", font=f(12, True), bg="white", anchor="w")
        self.bd_title.pack(fill="x", pady=(8, 0))
        self.bd_sub = tk.Label(left, text="", font=f(9), fg=GRAY, bg="white", anchor="w")
        self.bd_sub.pack(fill="x")
        self.bd_fig = Figure(figsize=(8.0, 1.5), dpi=100)
        self.bd_canvas = FigureCanvasTkAgg(self.bd_fig, left)
        w = self.bd_canvas.get_tk_widget()
        w.config(width=600, height=140)
        w.pack(fill="x")
        self.cash_list = self._decision_box(right)
        self.cash_dirty = False
        self._footer(fr)

    def _build_people(self):
        fr = self._page("people")
        left, right = self._columns(fr)
        tk.Label(left, text=PL.SCREENS["people"], font=f(15, True), bg="white", anchor="w").pack(fill="x", pady=(6, 0))
        self.people_placeholder = tk.Label(left, text=VM.NEXT_STAGE, font=f(12), fg=GRAY, bg="#f4f4f4", height=10)
        self.people_placeholder.pack(fill="x", pady=(12, 0))
        self.people_list = self._decision_box(right)
        self._footer(fr)

    def _build_supply(self):
        fr = self._page("supply")
        self.sp_head, self.sp_sub = self._headline(fr)
        self.flow = tk.Frame(fr, bg="white")
        self.flow.pack(fill="x", padx=28, pady=(6, 0))
        self.flow_lbls: List[tk.Label] = []
        left, right = self._columns(fr)
        self._sections("supply", left, SUPPLY_SECTIONS)
        self.supply_list = self._decision_box(right, pad=10)
        self._footer(fr)

    def _build_demand(self):
        fr = self._page("demand")
        self.dm_head, self.dm_sub = self._headline(fr)
        left, right = self._columns(fr)
        self._sections("demand", left, DEMAND_SECTIONS)
        self.demand_list = self._decision_box(right, pad=10)
        self._footer(fr)

    def _decision_box(self, parent, pad: int = 4) -> tk.Frame:
        tk.Frame(parent, bg="#222", height=3).pack(fill="x", pady=(pad, 0))
        tk.Label(parent, text="この計画を支える判断", font=f(13, True), bg="white", anchor="w").pack(fill="x",
                                                                                              pady=(8, 4))
        box = tk.Frame(parent, bg="white", width=520)
        box.pack(fill="x")
        return box

    # ── 操作 ──────────────────────────────────────────────────────────
    def _render_page(self, s: str):
        self._stale.discard(s)
        vm = self.vm
        if vm is None:
            return
        if s == "cash":
            self._render_cash(vm)
        elif s == "people":
            self._fill_decisions(self.people_list, vm["people"]["decisions"])
        elif s == "supply":
            self._render_supply(vm)
        elif s == "demand":
            self._render_demand(vm)

    def show(self, s: str):
        if s in self._stale:
            self._render_page(s)
        moved = s != self.screen or not self.pages[s].winfo_manager()
        self.screen = s
        if moved:                                      # 同じ画面のままなら、詰め直さない（図の描き直しが 3 回になる）
            for k, fr in self.pages.items():
                fr.pack_forget()
            self.pages[s].pack(fill="both", expand=True)
            self.canvas.yview_moveto(0)
        self._draw_page(s)
        self._paint_tabs()

    def _draw_page(self, s: str):
        """見えている図を先に描き、窓の下に隠れている図は、少し後に描く（前提の切り替えを 1 秒以内にするため）。"""
        secs = [x for x in self.sections.get(s, []) if x.dirty]
        if secs:
            self.update_idletasks()
            top = self.canvas.canvasy(0)
            bottom = top + max(self.canvas.winfo_height(), 1)
            later = []
            for sec in secs:
                y = sec.frame.winfo_rooty() - self.page.winfo_rooty()
                (sec.draw() if y < bottom else later.append(sec))
            if later:
                self.after(LATER_MS, self._draw_later)
        if s == "cash" and self.cash_dirty and self.vm is not None:
            self._draw_cash(self.vm["cash"])
            self.cash_dirty = False

    def _draw_later(self):
        for sec in self.sections.get(self.screen, []):
            sec.draw()                                 # 描いたものは描かない（dirty だけ）

    def draw_all(self):
        """今の画面の図を、全部すぐに描く（試験と画像のため）。"""
        self._draw_later()
        self.update()

    def select(self, premise: str, option: str):
        """Change one premise (the plan does not change; the numbers and notices are rebuilt from the loaded results)."""
        if not self.loaded():
            return
        t = time.perf_counter()
        self.sel = dict(self.sel, **{premise: option})
        self.render()
        self.update_idletasks()
        self.last_switch_seconds = time.perf_counter() - t

    def open_compare(self):
        """「案を比べて、決める」：今の比較の画面を、選んでいる需要の作業・基準・案で開く。"""
        from wom.cockpit.compare_screen import CompareScreen
        v = RS.get(self.cache, self.plan, self.sel)
        ws = self.plan["results"][RS.option_of(self.plan, self.sel)]["path"]
        top = tk.Toplevel(self)
        top.title("経営コックピット — 事業計画の比較")
        top.geometry("1440x900")
        CompareScreen(top, ws if v else None, self.plan["base_case"], self.plan["case"])
        self.compare_windows.append(top)

    # ── 描く ──────────────────────────────────────────────────────────
    def render(self):
        values = RS.get(self.cache, self.plan, self.sel, loader=self._loader)
        self.vm = vm = VM.build(self.plan, values, self.sel, self.cache if self.loaded() else None)
        p = vm["plan"]
        self.sub_lbl.config(text=f"{p['subtitle']}　{p['period']}")
        if vm["review_total"]:
            self.badge.config(text=vm["review_badge"])
            self.badge.pack(side="right")
        else:
            self.badge.config(text="")
            self.badge.pack_forget()
        for pr in vm["premises"]:
            for oid, b in self.opt_btns[pr["id"]].items():
                on = oid == pr["selected"]
                b.config(bg=GREEN if on else "white", fg="white" if on else GREEN)
        self._render_band(vm)
        self._render_overview(vm)
        self._stale = {"cash", "people", "supply", "demand"}   # 隠れている画面は、開いたときに作り直す
        if self.screen in self._stale:
            self._render_page(self.screen)
        foot = "\n".join(vm["footer"])
        for lb in self.footers:
            lb.config(text=foot)
        self.show(self.screen)

    def _render_band(self, vm):
        if getattr(self, "_band_shown", None) == vm["band_items"]:
            return
        self._band_shown = [dict(b) for b in vm["band_items"]]
        for w in self.band_rows.winfo_children():
            w.destroy()
        self.band_items = []
        if not vm["band_items"]:
            self.band_title.config(text="")
            self.band.pack_forget()
            return
        self.band_title.config(text=vm["band_title"])
        for i, b in enumerate(vm["band_items"]):
            q = tk.Label(self.band_rows, text=b["question"], font=f(11, True), bg="white", fg=RED, padx=10, pady=3,
                         cursor="hand2", anchor="w")
            q.grid(row=i, column=0, sticky="w", pady=2)
            q.bind("<Button-1>", lambda _e, s=b["screen"]: self.show(s))
            r = tk.Label(self.band_rows, text=b["reason"], font=f(10), bg=RED, fg="white", anchor="w", justify="left",
                         wraplength=900)
            r.grid(row=i, column=1, sticky="w", padx=(14, 0))
            self.band_items.append((q, r, b["screen"]))
        self.band.pack(fill="x", before=self.status)

    def _paint_tabs(self):
        if not self.vm:
            return
        for t in self.vm["tabs"]:
            lb = self.tab_lbls[t["screen"]]
            on = t["screen"] == self.screen
            lb.config(text=t["text"], bg="white" if on else GREEN, fg=GREEN if on else "white")

    def _render_overview(self, vm):
        o = vm["overview"]
        self.ov_head.config(text=o["headline"])
        for (a, b, n), k in zip(self.kpi_lbls, o["kpis"]):
            a.config(text=k["label"])
            b.config(text=k["value"])
            n.config(text=kpi_note(k), fg=kpi_color(k))
        for (t, s, n, r, b), c in zip(self.card_w, o["cards"]):
            t.config(text=c["title"])
            s.config(text=c["sentence"])
            n.config(text=c["text"])
            r.config(text=c["review_text"])
            b.config(command=lambda sc=c["screen"]: self.show(sc))
        data = {"money": o["chart"], "goods": o["goods"]}
        for sec in self.sections["overview"]:
            sec.fill(data[sec.key])

    def _render_cash(self, vm):
        c = vm["cash"]
        self.cash_head.config(text=c["headline"])
        self.cash_sub.config(text=c["sub"] if c["chart"] else "")
        bd = c["breakdown"]
        self.bd_title.config(text=bd["title"] if bd else "")
        self.bd_sub.config(text=bd["sub"] if bd else "")
        self._fill_decisions(self.cash_list, c["decisions"])
        self.cash_dirty = True

    def _draw_cash(self, c):
        CH.draw_cash_full(self.cash_fig, c["chart"], _month)
        self.cash_canvas.draw_idle()
        bd = c["breakdown"]
        fig = self.bd_fig
        fig.clear()
        if bd and bd["rows"]:
            ax = fig.add_subplot(111)
            rows = bd["rows"]
            vals = [float(r["value"].replace(",", "")) for r in rows]
            col = {"ops": TEAL, "overhead": BLUE, "total": RED}
            y = list(range(len(rows)))[::-1]
            ax.barh(y, [max(v, 0) for v in vals], color=[col[r["kind"]] for r in rows], height=0.6)
            ax.set_yticks(y)
            ax.set_yticklabels([r["label"] for r in rows], fontsize=10)
            mx = max(vals + [1])
            for yy, r in zip(y, rows):
                ax.text(mx * 1.3, yy, r["value"], ha="right", va="center", fontsize=10, fontweight="bold")
            ax.set_xlim(0, mx * 1.3)
            ax.set_xticks([])
            for s in ("top", "right", "bottom", "left"):
                ax.spines[s].set_visible(False)
            ax.tick_params(length=0)
            fig.subplots_adjust(left=0.30, right=0.98, top=0.98, bottom=0.02)
        self.bd_canvas.draw_idle()

    def _render_supply(self, vm):
        sp = vm["supply"]
        self.sp_head.config(text=sp["headline"])
        self.sp_sub.config(text=sp.get("sub", "") if sp.get("computed") else "／".join(sp.get("reasons", [])))
        self._render_flow(sp.get("flow") if sp.get("computed") else None)
        for sec in self.sections["supply"]:
            sec.fill(sp.get(sec.key) if sp.get("computed") else None)
        self._fill_decisions(self.supply_list, sp["decisions"])

    def _render_flow(self, fl):
        if getattr(self, "_flow_shown", 0) == fl:
            return
        self._flow_shown = fl
        for w in self.flow.winfo_children():
            w.destroy()
        self.flow_lbls = []
        if not fl:
            return
        texts = iter(flow_texts(fl))

        def lab(parent, font, fg="#222", **kw):
            lb = tk.Label(parent, text=next(texts), font=font, fg=fg, bg="white", anchor="w", justify="left", **kw)
            self.flow_lbls.append(lb)
            return lb

        def box(color, width=2):
            b = tk.Frame(self.flow, bg="white", highlightbackground=color, highlightthickness=width, padx=12, pady=8)
            b.pack(side="left", fill="y", padx=(0, 0))
            return b

        b1 = box("#999999", 1)
        lab(b1, f(10, True)).pack(anchor="w")
        lab(b1, f(10), wraplength=150).pack(anchor="w")
        lab(self.flow, f(12, True), fg="#222").pack(side="left", padx=8)
        b2 = box(RED if fl["neck"] else "#444444", 3 if fl["neck"] else 2)
        lab(b2, f(10, True), fg=RED if fl["neck"] else "#222").pack(anchor="w")
        rows = tk.Frame(b2, bg="white")
        rows.pack(anchor="w", pady=(4, 0))
        for i, x in enumerate(fl["loads"]):
            lab(rows, f(10)).grid(row=i, column=0, sticky="w")
            cv = tk.Canvas(rows, width=180, height=14, bg="white", highlightthickness=0)
            cv.grid(row=i, column=1, padx=8)
            pct = x["pct"] or 0
            full = 150.0
            cv.create_rectangle(0, 2, 180, 12, fill="#e3e6e5", width=0)
            cv.create_rectangle(0, 2, 180 * min(pct, full) / full, 12, fill="#d9796f" if x["over"] else TEAL, width=0)
            cv.create_line(180 * 100 / full, 0, 180 * 100 / full, 14, fill="#222", width=2)
            lab(rows, f(10, True), fg=RED if x["over"] else "#222").grid(row=i, column=2, sticky="e")
        lab(b2, f(8), fg=GRAY).pack(anchor="w")
        tk.Frame(self.flow, bg="white", width=10).pack(side="left")
        b3 = box(BLUE, 1)
        lab(b3, f(10, True), fg=BLUE).pack(anchor="w")
        for _ in fl["inventory_lines"]:
            lab(b3, f(10), fg=BLUE).pack(anchor="w")
        lab(b3, f(10, True), fg=BLUE).pack(anchor="w")
        lab(self.flow, f(12, True)).pack(side="left", padx=8)
        mk = tk.Frame(self.flow, bg="white")
        mk.pack(side="left", fill="both", expand=True)
        for m in fl["markets"]:
            b = tk.Frame(mk, bg="white", highlightbackground="#999999", highlightthickness=1, padx=12, pady=6)
            b.pack(fill="x", pady=(0, 6))
            lab(b, f(10, True)).pack(anchor="w")
            lab(b, f(10), wraplength=360).pack(anchor="w")

    def _render_demand(self, vm):
        dm = vm["demand"]
        self.dm_head.config(text=dm["headline"])
        self.dm_sub.config(text=dm.get("sub", "") if dm.get("computed") else "／".join(dm.get("reasons", [])))
        for sec in self.sections["demand"]:
            sec.fill(dm.get(sec.key) if dm.get("computed") else None)
        self._fill_decisions(self.demand_list, dm["decisions"])

    def _fill_decisions(self, box: tk.Frame, decisions: List[dict]):
        if getattr(box, "shown", None) == decisions:
            return                                     # 同じ判断：作り直さない
        box.shown = [dict(d) for d in decisions]
        for ch in box.winfo_children():
            ch.destroy()
        box.items = []
        for d in decisions:
            row = tk.Frame(box, bg="white")
            row.pack(fill="x", pady=(10, 0))
            bg, fg = STATE_STYLE.get(d["state"], ("#e3e6e5", "#222"))
            chip = tk.Label(row, text=d["state"], font=f(9, True), bg=bg, fg=fg, width=8, pady=3)
            chip.pack(side="left", anchor="n")
            col = tk.Frame(row, bg="white")
            col.pack(side="left", fill="x", expand=True, padx=(12, 0))
            q = tk.Label(col, text=f"{d['kind']}　{d['question']}", font=f(11, True), bg="white", anchor="w",
                         justify="left", wraplength=390)
            q.pack(fill="x")
            labels = [chip, q]
            for r in d["reasons"]:
                lb = tk.Label(col, text=r, font=f(9), fg=RED, bg="white", anchor="w", justify="left", wraplength=390)
                lb.pack(fill="x")
                labels.append(lb)
            if d["note"]:
                lb = tk.Label(col, text=d["note"], font=f(9), fg="#444", bg="white", anchor="w", justify="left",
                              wraplength=390)
                lb.pack(fill="x")
                labels.append(lb)
            lb = tk.Label(col, text=f"決める人：{d['owner']}", font=f(9), fg="#444", bg="white", anchor="w")
            lb.pack(fill="x")
            labels.append(lb)
            if d["action"] == "compare":
                a = tk.Label(col, text="案を比べて、決める →", font=(FONT, 10, "bold underline"), fg=GREEN,
                             bg="white", anchor="w", cursor="hand2")
                a.pack(fill="x", pady=(6, 0))
                a.bind("<Button-1>", lambda _e: self.open_compare())
            tk.Frame(box, bg="#dddddd", height=1).pack(fill="x", pady=(10, 0))
            box.items.append((d["id"], labels))

    # ── 画面に出ている文（試験と報告のため） ─────────────────────────────────
    def snapshot(self) -> dict:
        for s in list(self._stale):                   # 隠れている画面も、今の前提で作ってから読む
            self._render_page(s)
        def items(box):
            return {i: [w.cget("text") for w in ws] for i, ws in box.items}
        dec = {}
        for s in ("cash", "people", "demand", "supply"):
            dec.update(items(getattr(self, f"{s}_list")))
        return {"badge": self.badge.cget("text"), "tabs": [self.tab_lbls[s].cget("text") for s in PL.TAB_ORDER],
                "band": self.band_title.cget("text"),
                "band_items": [[q.cget("text"), r.cget("text"), s] for q, r, s in self.band_items],
                "overview_headline": self.ov_head.cget("text"), "cash_headline": self.cash_head.cget("text"),
                "kpis": [(a.cget("text"), b.cget("text"), n.cget("text")) for a, b, n in self.kpi_lbls],
                "cards": [(t.cget("text"), s.cget("text"), n.cget("text"), r.cget("text"))
                          for t, s, n, r, _b in self.card_w],
                "breakdown": (self.bd_title.cget("text"), self.bd_sub.cget("text")),
                "supply_headline": self.sp_head.cget("text"), "supply_sub": self.sp_sub.cget("text"),
                "flow": [lb.cget("text") for lb in self.flow_lbls],
                "demand_headline": self.dm_head.cget("text"), "demand_sub": self.dm_sub.cget("text"),
                "sections": {s: [sec.texts() for sec in secs] for s, secs in self.sections.items()},
                "decisions": dec, "footer": self.footers[0].cget("text")}


def expected_snapshot(vm: dict) -> dict:
    """What the screen should show for a view model (the same strings)."""
    dec = {}
    for d in vm["decisions"]:
        dec[d["id"]] = [d["state"], f"{d['kind']}　{d['question']}"] + d["reasons"] + \
            ([d["note"]] if d["note"] else []) + [f"決める人：{d['owner']}"]
    o = vm["overview"]
    bd = vm["cash"]["breakdown"]
    sp, dm = vm["supply"], vm["demand"]

    def sec(data, table=False):
        t = section_texts(data)
        if table:
            t["cells"] = table_cells(data) if data else []
        return t

    secs = {"overview": [sec({"money": o["chart"], "goods": o["goods"]}[k]) for k, _d, _h in OVERVIEW_SECTIONS],
            "cash": [], "people": [],
            "supply": [sec(sp.get(k) if sp.get("computed") else None, d == "table") for k, d, _h in SUPPLY_SECTIONS],
            "demand": [sec(dm.get(k) if dm.get("computed") else None, d == "table") for k, d, _h in DEMAND_SECTIONS]}
    return {"badge": vm["review_badge"] if vm["review_total"] else "", "tabs": [t["text"] for t in vm["tabs"]],
            "band": vm["band_title"], "band_items": [[b["question"], b["reason"], b["screen"]] for b in vm["band_items"]],
            "overview_headline": o["headline"], "cash_headline": vm["cash"]["headline"],
            "kpis": [(k["label"], k["value"], kpi_note(k)) for k in o["kpis"]],
            "cards": [(c["title"], c["sentence"], c["text"], c["review_text"]) for c in o["cards"]],
            "breakdown": (bd["title"], bd["sub"]) if bd else ("", ""),
            "supply_headline": sp["headline"],
            "supply_sub": sp.get("sub", "") if sp.get("computed") else "／".join(sp.get("reasons", [])),
            "flow": flow_texts(sp["flow"]) if sp.get("computed") else [],
            "demand_headline": dm["headline"],
            "demand_sub": dm.get("sub", "") if dm.get("computed") else "／".join(dm.get("reasons", [])),
            "sections": secs, "decisions": dec, "footer": "\n".join(vm["footer"])}


def launch(plan_dir: Optional[str] = None) -> None:
    """Entry point of `python -m main --cockpit-plan --plan <計画のフォルダ>`."""
    root = tk.Tk()
    root.title("経営コックピット — 画面は5つ、計画は1つ")
    root.geometry("1440x900")
    if not plan_dir:
        plan_dir = filedialog.askdirectory(title="計画のフォルダ（data/plans/<計画>）を選ぶ") or ""
    try:
        PlanCockpit(root, plan_dir)
    except PlanError as e:
        root.withdraw()
        from tkinter import messagebox
        messagebox.showerror("計画のフォルダを読めない", str(e))
        root.destroy()
        return
    root.mainloop()
