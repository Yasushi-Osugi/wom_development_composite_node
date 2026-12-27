# -*- coding: utf-8 -*-
"""
経営コックピット「画面は 5 つ、計画は 1 つ」の画面（設計 §6）。表を並べるだけで、計算しない（view_model.build の
結果をそのまま出す）。起動は `python -m main --cockpit-plan --plan <計画のフォルダ>`。

    上        題名と期間／見直す判断の件数／タブ（見直す件数）／共通の前提（ボタン）／見直しの知らせ（赤い帯）
    全体      資金の累計の線（最初の約 2 年）、4 つの数字、4 つの計画の一番大事なこと
    資金      全期間の資金の累計（間接部門の費用を入れる前と後）、不足の中身、この計画を支える判断
    人員とAI・需要・供給   この計画を支える判断の一覧だけ（図は次の段）

計算結果は起動の後に裏で 1 回だけ読む（results.load_all）。前提の切り替えは、読んだ結果から表を作り直すだけ。
「案を比べて、決める」は、今の比較の画面（wom/cockpit/compare_screen.py）を別の窓で開く。
matplotlib は Figure ＋ FigureCanvasTkAgg を直接使う（pyplot を使わない）。ネットワークに出ない。
"""
from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Dict, List, Optional

import wom.cockpit  # noqa: F401  (日本語のフォントの設定)
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from wom.plan_cockpit import PlanError
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import results as RS
from wom.plan_cockpit import view_model as VM

GREEN = "#0b4f46"
TEAL = "#0e7c6b"
LIGHT = "#e6f0ee"
RED = "#b3261e"
YELLOW = "#f9d25b"
GRAY = "#666666"
BLUE = "#33539e"
PINK = "#f8dcd9"
FONT = "Yu Gothic UI"
RIGHT_W = 480
STATE_STYLE = {"見直す": (RED, "white"), "決定": (GREEN, "white"), "条件待ち": (YELLOW, "#222"),
               "未検討": ("#e3e6e5", "#222"), "今は不要": ("#e3e6e5", "#222")}


def f(size: int, bold: bool = False):
    return (FONT, size, "bold") if bold else (FONT, size)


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
        self.compare_windows: List[tk.Toplevel] = []
        self._build()
        if len(self.cache) < len(self.plan["results"]):
            self._start_loading()
        else:
            self.render()

    # ── 読み込み ──────────────────────────────────────────────────────
    def _start_loading(self):
        self.status.config(text="計算結果を読み込んでいます…")

        def work():
            def prog(i, n, label):
                self._q.put(("progress", f"計算結果を読み込んでいます（{i + 1}/{n} {label}）"))
            try:
                for opt, v in RS.load_all(self.plan, prog).items() if self._loader is None else \
                        ((o, self._loader(self.plan, o, "")) for o in self.plan["results"]):
                    self._q.put(("value", (opt, v)))
            finally:
                self._q.put(("done", None))
        threading.Thread(target=work, daemon=True).start()
        self.after(100, self._poll)

    def _poll(self):
        done = False
        while not self._q.empty():
            k, x = self._q.get()
            if k == "progress":
                self.status.config(text=x)
            elif k == "value":
                self.cache[x[0]] = x[1]
            else:
                done = True
        if done:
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
        self.band = tk.Label(self, text="", font=f(11, True), bg=RED, fg="white", anchor="w", justify="left",
                             padx=28, pady=10)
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
        self._build_overview()
        self._build_cash()
        for s in ("people", "demand", "supply"):
            self._build_list_page(s)

    def _wheel(self, e):
        if self.canvas.winfo_exists():
            self.canvas.yview_scroll(int(-e.delta / 120), "units")

    def _page(self, s: str) -> tk.Frame:
        fr = tk.Frame(self.page, bg="white")
        self.pages[s] = fr
        return fr

    def _columns(self, fr: tk.Frame):
        cols = tk.Frame(fr, bg="white")
        cols.pack(fill="both", expand=True, padx=28, pady=(14, 0))
        cols.grid_columnconfigure(0, weight=1)
        cols.grid_columnconfigure(1, minsize=RIGHT_W)
        left = tk.Frame(cols, bg="white")
        left.grid(row=0, column=0, sticky="nsew")
        right = tk.Frame(cols, bg="white")
        right.grid(row=0, column=1, sticky="new", padx=(30, 0))
        return left, right

    @staticmethod
    def _fig_widget(canvas: FigureCanvasTkAgg, h: int):
        w = canvas.get_tk_widget()
        w.config(width=600, height=h)
        w.pack(fill="x")
        return w

    def _footer(self, fr: tk.Frame) -> tk.Label:
        tk.Frame(fr, bg="#dddddd", height=1).pack(fill="x", padx=28, pady=(18, 6))
        lb = tk.Label(fr, text="", font=f(9), fg=GRAY, bg="white", justify="left", anchor="w", wraplength=1340)
        lb.pack(fill="x", padx=28, pady=(0, 14))
        return lb

    def _build_overview(self):
        fr = self._page("overview")
        left, right = self._columns(fr)
        self.ov_head = tk.Label(left, text="", font=f(15, True), bg="white", anchor="w", justify="left",
                                wraplength=800)
        self.ov_head.pack(fill="x")
        self.ov_note = tk.Label(left, text="", font=f(9), fg=GRAY, bg="white", anchor="w")
        self.ov_note.pack(fill="x")
        self.ov_fig = Figure(figsize=(8.0, 3.4), dpi=100)
        self.ov_canvas = FigureCanvasTkAgg(self.ov_fig, left)
        self._fig_widget(self.ov_canvas, 330)
        tk.Frame(right, bg="#222", height=3).pack(fill="x", pady=(4, 10))
        grid = tk.Frame(right, bg="white")
        grid.pack(fill="x")
        self.kpi_lbls = []
        for i in range(4):
            c = tk.Frame(grid, bg="white")
            c.grid(row=i // 2, column=i % 2, sticky="nw", padx=(0, 30), pady=(0, 16))
            a = tk.Label(c, text="", font=f(10), bg="white", anchor="w")
            b = tk.Label(c, text="", font=f(18, True), bg="white", anchor="w")
            n = tk.Label(c, text="", font=f(9), fg=GRAY, bg="white", anchor="w", justify="left", wraplength=200)
            for w in (a, b, n):
                w.pack(anchor="w")
            self.kpi_lbls.append((a, b, n))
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
        self.cash_head.pack(fill="x")
        self.cash_sub = tk.Label(left, text="", font=f(9), fg=GRAY, bg="white", anchor="w")
        self.cash_sub.pack(fill="x")
        self.cash_fig = Figure(figsize=(8.0, 3.3), dpi=100)
        self.cash_canvas = FigureCanvasTkAgg(self.cash_fig, left)
        self._fig_widget(self.cash_canvas, 320)
        self.bd_title = tk.Label(left, text="", font=f(12, True), bg="white", anchor="w")
        self.bd_title.pack(fill="x", pady=(8, 0))
        self.bd_sub = tk.Label(left, text="", font=f(9), fg=GRAY, bg="white", anchor="w")
        self.bd_sub.pack(fill="x")
        self.bd_fig = Figure(figsize=(8.0, 1.5), dpi=100)
        self.bd_canvas = FigureCanvasTkAgg(self.bd_fig, left)
        self._fig_widget(self.bd_canvas, 140)
        self.cash_list = self._decision_box(right)
        self.cash_footer = self._footer(fr)

    def _build_list_page(self, s: str):
        fr = self._page(s)
        left, right = self._columns(fr)
        lb = tk.Label(left, text=PL.SCREENS[s], font=f(15, True), bg="white", anchor="w")
        lb.pack(fill="x")
        ph = tk.Label(left, text=VM.NEXT_STAGE, font=f(12), fg=GRAY, bg="#f4f4f4", height=10)
        ph.pack(fill="x", pady=(12, 0))
        setattr(self, f"{s}_placeholder", ph)
        setattr(self, f"{s}_list", self._decision_box(right))
        setattr(self, f"{s}_footer", self._footer(fr))

    def _decision_box(self, parent) -> tk.Frame:
        tk.Frame(parent, bg="#222", height=3).pack(fill="x", pady=(4, 0))
        tk.Label(parent, text="この計画を支える判断", font=f(13, True), bg="white", anchor="w").pack(fill="x",
                                                                                              pady=(8, 4))
        box = tk.Frame(parent, bg="white", width=520)
        box.pack(fill="x")
        return box

    # ── 操作 ──────────────────────────────────────────────────────────
    def show(self, s: str):
        self.screen = s
        for k, fr in self.pages.items():
            fr.pack_forget()
        self.pages[s].pack(fill="both", expand=True)
        self.canvas.yview_moveto(0)
        self._paint_tabs()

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
        self.vm = vm = VM.build(self.plan, values, self.sel)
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
        if vm["band"]:
            self.band.config(text=vm["band"], wraplength=max(600, self.winfo_width() - 80))
            self.band.pack(fill="x", before=self.status)
        else:
            self.band.config(text="")
            self.band.pack_forget()
        self._render_overview(vm)
        self._render_cash(vm)
        for s in ("people", "demand", "supply"):
            self._fill_decisions(getattr(self, f"{s}_list"), vm[s]["decisions"])
        foot = "\n".join(vm["footer"])
        for lb in (self.ov_footer, self.cash_footer, self.people_footer, self.demand_footer, self.supply_footer):
            lb.config(text=foot)
        self.show(self.screen)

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
        self.ov_note.config(text=o["chart_note"] if o["chart"] else "")
        for (a, b, n), k in zip(self.kpi_lbls, o["kpis"]):
            a.config(text=k["label"])
            b.config(text=k["value"])
            n.config(text=k["note"], fg=RED if k["alert"] else GRAY)
        for (t, s, n, r, b), c in zip(self.card_w, o["cards"]):
            t.config(text=c["title"])
            s.config(text=c["sentence"])
            n.config(text=c["text"])
            r.config(text=c["review_text"])
            b.config(command=lambda sc=c["screen"]: self.show(sc))
        self._draw_overview_chart(o["chart"])

    def _draw_overview_chart(self, ch):
        fig = self.ov_fig
        fig.clear()
        ax = fig.add_subplot(111)
        if not ch:
            ax.axis("off")
            ax.text(0.5, 0.5, "数字を出せません（理由は見出し）", ha="center", va="center", color=GRAY)
            self.ov_canvas.draw_idle()
            return
        w = ch["weeks"]
        x = list(range(len(w)))
        after = ch["after"]
        main = [v / 1e4 for v in (after if after is not None else ch["before"])]
        if after is not None:
            ax.plot(x, [v / 1e4 for v in ch["before"]], color="#888888", linestyle=(0, (3, 3)), linewidth=1.6)
        ax.plot(x, main, color=TEAL, linewidth=3)
        neg = [i for i, v in enumerate(main) if v < 0]
        if neg:
            ax.axvspan(neg[0], neg[-1] + 1, color=PINK, zorder=0)
        ax.axhline(0, color="#222", linewidth=0.9)
        if ch["min_week"] in w:
            i = w.index(ch["min_week"])
            ax.plot([i], [main[i]], "o", color=RED, markersize=8)
            ax.annotate(ch["min_label"], (i, main[i]), xytext=(-8, 0), textcoords="offset points", ha="right",
                        va="center", color=RED, fontsize=12, fontweight="bold")
        lo, hi = min(main + [0]), max(main + [0] + [v / 1e4 for v in ch["before"]])
        for k, m in enumerate(ch["milestones"]):
            i = w.index(m["week"])
            ax.axvline(i, color="#999999", linestyle=":", linewidth=1)
            ax.text(i + 1, hi - (hi - lo) * (0.06 + 0.1 * (k % 2)), m["label"], fontsize=9, va="top")
        ticks = [i for i, lab in enumerate(w) if VM.month(lab) != (VM.month(w[i - 1]) if i else "")
                 and (i == 0 or VM.month(lab).endswith("年1月"))]
        ax.set_xticks(ticks)
        ax.set_xticklabels([VM.month(w[i]) for i in ticks], fontsize=9)
        ax.set_yticks([0])
        ax.set_yticklabels(["0"], fontsize=9)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.set_xlim(-1, len(w) + 1)
        fig.subplots_adjust(left=0.05, right=0.98, top=0.97, bottom=0.12)
        self.ov_canvas.draw_idle()

    def _render_cash(self, vm):
        c = vm["cash"]
        self.cash_head.config(text=c["headline"])
        self.cash_sub.config(text=c["sub"] if c["chart"] else "")
        fig = self.cash_fig
        fig.clear()
        ax = fig.add_subplot(111)
        ch = c["chart"]
        if not ch:
            ax.axis("off")
            ax.text(0.5, 0.5, "数字を出せません（理由は見出し）", ha="center", va="center", color=GRAY)
        else:
            w = ch["weeks"]
            x = list(range(len(w)))
            b = [v / 1e4 for v in ch["before"]]
            if ch["after"] is not None:
                a = [v / 1e4 for v in ch["after"]]
                ax.plot(x, b, color="#888888", linestyle=(0, (3, 3)), linewidth=1.6)
                ax.plot(x, a, color=TEAL, linewidth=3)
                ends = [(a[-1], ch["after_label"], TEAL, "bold"), (b[-1], ch["before_label"], "#555555", "normal")]
            else:
                ax.plot(x, b, color=TEAL, linewidth=3)
                ends = [(b[-1], ch["before_label"], TEAL, "bold")]
            span = max(max(map(abs, b)), 1)
            if len(ends) == 2 and abs(ends[0][0] - ends[1][0]) < span * 0.2:   # 2 つの線の終わりが近いとき、離す
                ends[1] = (ends[0][0] + span * 0.2 * (1 if ends[1][0] >= ends[0][0] else -1),) + ends[1][1:]
            for yv, label, color, weight in ends:
                ax.annotate(label.replace("　", "\n", 1), (len(w) - 1, yv), xytext=(8, 0), textcoords="offset points", color=color,
                            fontsize=10, fontweight=weight, ha="left", va="center", annotation_clip=False)
            ax.set_xlim(-2, len(w) * 1.36)
            ax.axhline(0, color="#222", linewidth=0.9)
            jan = [i for i in range(1, len(w)) if VM.month(w[i]).endswith("年1月")
                   and VM.month(w[i]) != VM.month(w[i - 1])]
            ticks = sorted({0, len(w) - 1} | ({min(jan, key=lambda i: abs(i - len(w) / 2))} if jan else set()))
            ax.set_xticks(ticks)
            ax.set_xticklabels([VM.month(w[i]) for i in ticks], fontsize=9)
            ax.yaxis.set_major_formatter(lambda v, _p: "0" if abs(v) < 1 else f"{v / 1e4:g}億")
            ax.tick_params(axis="y", labelsize=9, length=0)
            for s in ("top", "right", "left"):
                ax.spines[s].set_visible(False)
            fig.subplots_adjust(left=0.06, right=0.98, top=0.97, bottom=0.12)
        self.cash_canvas.draw_idle()
        bd = c["breakdown"]
        self.bd_title.config(text=bd["title"] if bd else "")
        self.bd_sub.config(text=bd["sub"] if bd else "")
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
        self._fill_decisions(self.cash_list, c["decisions"])

    def _fill_decisions(self, box: tk.Frame, decisions: List[dict]):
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
        def items(box):
            return {i: [w.cget("text") for w in ws] for i, ws in box.items}
        dec = {}
        for s in ("cash", "people", "demand", "supply"):
            dec.update(items(getattr(self, f"{s}_list")))
        return {"badge": self.badge.cget("text"), "tabs": [self.tab_lbls[s].cget("text") for s in PL.TAB_ORDER],
                "band": self.band.cget("text"), "overview_headline": self.ov_head.cget("text"),
                "cash_headline": self.cash_head.cget("text"),
                "kpis": [(a.cget("text"), b.cget("text"), n.cget("text")) for a, b, n in self.kpi_lbls],
                "cards": [(t.cget("text"), s.cget("text"), n.cget("text"), r.cget("text"))
                          for t, s, n, r, _b in self.card_w],
                "breakdown": (self.bd_title.cget("text"), self.bd_sub.cget("text")),
                "decisions": dec, "footer": self.ov_footer.cget("text")}


def expected_snapshot(vm: dict) -> dict:
    """What the screen should show for a view model (the same strings)."""
    dec = {}
    for d in vm["decisions"]:
        dec[d["id"]] = [d["state"], f"{d['kind']}　{d['question']}"] + d["reasons"] + \
            ([d["note"]] if d["note"] else []) + [f"決める人：{d['owner']}"]
    o = vm["overview"]
    bd = vm["cash"]["breakdown"]
    return {"badge": vm["review_badge"] if vm["review_total"] else "", "tabs": [t["text"] for t in vm["tabs"]],
            "band": vm["band"], "overview_headline": o["headline"], "cash_headline": vm["cash"]["headline"],
            "kpis": [(k["label"], k["value"], k["note"]) for k in o["kpis"]],
            "cards": [(c["title"], c["sentence"], c["text"], c["review_text"]) for c in o["cards"]],
            "breakdown": (bd["title"], bd["sub"]) if bd else ("", ""), "decisions": dec,
            "footer": "\n".join(vm["footer"])}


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
