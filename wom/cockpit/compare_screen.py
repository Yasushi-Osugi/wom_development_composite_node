# -*- coding: utf-8 -*-
"""
wom/cockpit/compare_screen.py — 事業計画の比較の 1 画面（Tk ＋ matplotlib）
==========================================================================
RequestLetter_Cockpit_Stage3_Step2 B・Step3、設計書 §1・§2。起動：`python -m main --cockpit-compare [--ws <作業>]`。

4 つの区画：① 案の表（基準 ◎ と相手 ○ を選ぶ・複製・実行・並べる）、② 選んだ案の入力（変えるボタン）、
③ 比較（要点・供給・工場・金額と境目・需要の仮定・資金）、④ 読むときの注意。資金の区画だけは 3 案まで重ねる
（◎・○ ＋ ① の「資金に重ねる ＋」で選んだ 1 案。計算は wom/finance、道具 tools/finance_cash.py と同じ出力）。数字は `compare_view_model.py` が作り、この画面は描くだけ。
操作は `case_actions.py` を通す（入力の検査、文で返す、裏の実行は 1 本ずつ）。書く操作・実行・並べるの後は
自動で開き直す。裏のスレッドからは Tk を触らない（`after()` で queue を読む）。

`wom.cockpit` の下に置くのは、パッケージの `__init__.py` が日本語フォントを設定するため。
matplotlib は Figure ＋ FigureCanvasTkAgg を直接使う（pyplot・`matplotlib.use` を使わない）。
"""
from __future__ import annotations

import gc
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.colors import ListedColormap
from matplotlib.figure import Figure
from matplotlib.patches import Patch

from wom.cockpit import case_actions as A
from wom.cockpit import cases as C
from wom.cockpit import compare_view_model as V
from wom.cockpit.wheel_guard import guard_combobox_wheel

TITLE = "どの製品を、どの市場に、いつ投入し、生産量をどう整えるか"
CAT_COLORS = ["#ffffff", "#9fd49f", "#f2d16b", "#f4a259", "#d9534f"]
CAT_LABELS = ["需要なし", "当週に全量", "遅配あり", "未配分あり（③）", "配分後の未充足あり（⑤）"]
COL_WIDTH = {"ID": 44, "案の名前": 150, "親": 44, "供給の方針": 200, "未配分": 360, "未充足（期末）": 360,
             "P0（円、報告期間）": 130, "状態": 110}
WIDE = {"鍵": 210, "費目": 170, "境目の置き方": 330, "評価": 90}
POLL_MS = 200


def O_TABLE_ROWS():
    """The rows of the cash comparison table (wom.finance.overlay.TABLE_ROWS)."""
    from wom.finance import overlay as O
    return O.TABLE_ROWS


class CompareScreen(ttk.Frame):
    def __init__(self, master, ws: Optional[str] = None, base: Optional[str] = None, alt: Optional[str] = None):
        super().__init__(master)
        guard_combobox_wheel(self)      # ホイールで選択欄の値を変えない（この画面と、ここから開く窓のすべて）
        self.master = master
        self.ws = ws
        self.base, self.alt = base, alt
        self.selected: Optional[str] = None
        self.cash_third: Optional[str] = None      # 財務層 第 1 段：資金の区画だけに重ねる 3 つ目の案（＋）
        self._cash_res = None
        self.cash_plotted: dict = {}
        self._cash_q: "queue.Queue" = queue.Queue()
        self._cash_job = None
        self.cmp = None
        self.worker = A.Worker()
        self._write_buttons: List[ttk.Button] = []
        self._build()
        if ws:
            self.open_workspace(ws)

    # ── layout ──────────────────────────────────────────────────────────
    def _build(self):
        self.pack(fill="both", expand=True)
        top = ttk.Frame(self)
        top.pack(fill="x", padx=6, pady=(6, 2))
        ttk.Label(top, text=TITLE, font=("Yu Gothic UI", 13, "bold")).pack(side="left")
        ttk.Button(top, text="開き直す", command=self.reopen).pack(side="right")
        ttk.Button(top, text="作業を開く…", command=self._choose).pack(side="right", padx=4)
        self.header = ttk.Label(self, text="", foreground="#444")
        self.header.pack(fill="x", padx=8)
        # status bar (bottom): progress of the background job and the message of the last operation
        sb = ttk.Frame(self)
        sb.pack(side="bottom", fill="x", padx=6, pady=(0, 4))
        self.progress = ttk.Label(sb, text="", foreground="#245")
        self.progress.pack(side="left")
        self.op_msg = ttk.Label(sb, text="", foreground="#245")
        self.op_msg.pack(side="left", padx=12)

        vp = ttk.PanedWindow(self, orient="vertical")
        vp.pack(fill="both", expand=True, padx=6, pady=4)
        # ① case table
        f1 = ttk.LabelFrame(vp, text="① 案の表（◎ 基準、○ 比べる相手）")
        b = ttk.Frame(f1)                      # the buttons first: the table shrinks, the buttons stay visible
        b.pack(side="bottom", fill="x")
        self.tree = ttk.Treeview(f1, show="headings", height=6, selectmode="browse")
        sx = ttk.Scrollbar(f1, orient="horizontal", command=self.tree.xview)
        self.tree.configure(xscrollcommand=sx.set)
        sx.pack(side="bottom", fill="x")
        self.red_note = ttk.Label(f1, text=self.RED_NOTE, foreground="#b22")
        self.red_note.pack(side="bottom", anchor="w", padx=2)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        ttk.Button(b, text="基準にする ◎", command=lambda: self._set_role("base")).pack(side="left", padx=2, pady=2)
        ttk.Button(b, text="比べる相手にする ○", command=lambda: self._set_role("alt")).pack(side="left", padx=2)
        ttk.Button(b, text="資金に重ねる ＋", command=self.do_cash_third).pack(side="left", padx=2)
        ttk.Separator(b, orient="vertical").pack(side="left", fill="y", padx=8)
        for text, cmd in (("複製…", self._dlg_copy), ("需要の最初の案を作る…", self._dlg_m01),   # 段 U1
                          ("方式の案内…", self._dlg_guide),                                   # 段 U3（何も書かない）
                          ("実行", self.do_run), ("並べる", self.do_compare)):
            w = ttk.Button(b, text=text, command=cmd)
            w.pack(side="left", padx=2)
            if cmd != self._dlg_guide:
                self._write_buttons.append(w)
        self.pair_label = ttk.Label(b, text="")
        self.pair_label.pack(side="left", padx=10)
        vp.add(f1, weight=2)

        hp = ttk.PanedWindow(vp, orient="horizontal")
        # ② inputs
        f2 = ttk.LabelFrame(hp, text="② 選んだ案の入力")
        bb = ttk.Frame(f2)
        bb.pack(side="bottom", fill="x")
        ttk.Label(bb, text="入力を変える（変えたら実行し直す）：").grid(row=0, column=0, columnspan=3, sticky="w")
        for i, (text, cmd) in enumerate((("需要の仮説…", self._dlg_hypothesis), ("生産量…", self._dlg_output),
                                         ("シフト…", self._dlg_shifts), ("供給の方針…", self._dlg_policy),
                                         ("費用の前提…", self._dlg_cost), ("増産の有償の週…", self._dlg_raise))):
            w = ttk.Button(bb, text=text, command=cmd)
            w.grid(row=1 + i // 3, column=i % 3, sticky="we", padx=1, pady=1)
            self._write_buttons.append(w)
        self._measure_buttons = []                                           # 段 D3: only for a measure-log case
        for j, (text, cmd, span) in enumerate((("開店週…", self._dlg_measure_launch, 1),
                                               ("施策の値…", self._dlg_measure_values, 1),
                                               ("販促を加える…", self._dlg_promo_add, 1),               # 段 D4
                                               ("この案では販促を実施しない…", self._dlg_promo_remove, 2))):
            w = ttk.Button(bb, text=text, command=cmd)
            w.grid(row=3 + j // 3, column=j % 3, columnspan=span, sticky="we", padx=1, pady=1)
            w.grid_remove()
            self._write_buttons.append(w)
            self._measure_buttons.append(w)
        self._method_button = ttk.Button(bb, text="需要の作り方の説明…", command=self._dlg_method_text)   # 段 U1
        self._method_button.grid(row=5, column=0, columnspan=3, sticky="we", padx=1, pady=1)
        self._method_button.grid_remove()
        self._write_buttons.append(self._method_button)
        # 財務層 第 1 段：資金の比較の入力（実行し直さない）
        for j, (text, cmd) in enumerate((("資金の前提…", self._dlg_cash_params), ("支払週…", self._dlg_payment_week))):
            w = ttk.Button(bb, text=text, command=cmd)
            w.grid(row=6, column=j, sticky="we", padx=1, pady=1)
            self._write_buttons.append(w)
        for c in range(3):
            bb.columnconfigure(c, weight=1)
        self.inputs = tk.Text(f2, width=46, wrap="word", font=("Yu Gothic UI", 9))
        self.inputs.pack(fill="both", expand=True)
        hp.add(f2, weight=2)
        # ③ comparison
        f3 = ttk.LabelFrame(hp, text="③ 基準 ◎ と相手 ○ の比較")
        self.cmp_msg = ttk.Label(f3, text="", foreground="#a33", justify="left")
        self.cmp_msg.bind("<Configure>", lambda e: self.cmp_msg.configure(wraplength=max(e.width - 8, 200)))
        self.cmp_msg.pack(fill="x")
        self.nb = ttk.Notebook(f3)
        self.nb.pack(fill="both", expand=True)
        # the tabs do not ask for the full width of their wide tables (they still fill the space they get),
        # so ② keeps a readable width
        self.tab_summary, self.tab_supply, self.tab_factory, self.tab_money = (
            ttk.Frame(self.nb, width=760, height=420) for _ in range(4))
        for tab in (self.tab_summary, self.tab_supply, self.tab_factory, self.tab_money):
            tab.pack_propagate(False)
        self.nb.add(self.tab_summary, text="要点")
        self.nb.add(self.tab_supply, text="供給：鍵 × 要求週")
        self.nb.add(self.tab_factory, text="工場：生産と計画値")
        self.nb.add(self.tab_money, text="金額と境目")
        self.tab_assume = ttk.Frame(self.nb, width=760, height=420)          # 段 D2: 需要の仮定（5 つ目）
        self.tab_assume.pack_propagate(False)
        self.nb.add(self.tab_assume, text="需要の仮定")
        self.tab_cash = ttk.Frame(self.nb, width=760, height=420)            # 財務層 第 1 段：資金（6 つ目）
        self.tab_cash.pack_propagate(False)
        self.nb.add(self.tab_cash, text="資金")
        self.nb.bind("<<NotebookTabChanged>>", lambda _e: self._on_tab_changed(), add="+")
        self.summary = tk.Text(self.tab_summary, wrap="word", font=("Yu Gothic UI", 10))
        self.summary.tag_configure("h", font=("Yu Gothic UI", 10, "bold"))
        self.summary.pack(fill="both", expand=True)
        self._build_supply_tab()
        self._build_factory_tab()
        self._build_money_tab()
        self._build_assume_tab()
        self._build_cash_tab()
        hp.add(f3, weight=5)
        vp.add(hp, weight=6)
        self._hp = hp
        # 控除後の依頼 A3: ② never gets narrower than V.MIN_INPUTS_WIDTH (③'s tables scroll sideways instead)
        hp.bind("<Configure>", lambda _e: self._keep_inputs_width(), add="+")
        hp.bind("<ButtonRelease-1>", lambda _e: self._keep_inputs_width(), add="+")
        # ④ notes
        f4 = ttk.LabelFrame(vp, text="④ 読むときの注意")
        self.notes = tk.Text(f4, height=6, wrap="word", font=("Yu Gothic UI", 9))
        self.notes.pack(fill="both", expand=True)
        vp.add(f4, weight=1)
        # 段 U3（N14）：画面の縦が小さくても ④ が ②・③ の下に隠れないよう、④ に最低の高さを残す（表示だけ）
        self._vp = vp
        vp.bind("<Configure>", lambda _e: self._keep_notes_visible(), add="+")
        self.master.protocol("WM_DELETE_WINDOW", self._on_close)

    NOTES_MIN_HEIGHT = 90
    RED_NOTE = ("赤い字の行：状態が「済み」でない案（未実行・入力が変わった・止まった など）。計画の結果がまだ無いか、今の入力の結果では"
                "ない。「実行」して「済み」になると黒い字になる")

    def _keep_notes_visible(self) -> None:
        vp = self._vp
        try:
            hgt = vp.winfo_height()
            pos = vp.sashpos(1)
        except tk.TclError:
            return
        if hgt > 3 * self.NOTES_MIN_HEIGHT and hgt - pos < self.NOTES_MIN_HEIGHT:
            vp.sashpos(1, hgt - self.NOTES_MIN_HEIGHT)

    def notes_height(self) -> int:
        """The height that ④ gets (for the tests)."""
        return self._vp.winfo_height() - self._vp.sashpos(1)

    def _table(self, parent, cols: List[str], height=6) -> ttk.Treeview:
        fr = ttk.Frame(parent)
        fr.pack(fill="x")
        t = ttk.Treeview(fr, columns=cols, show="headings", height=height)
        for c in cols:
            t.heading(c, text=c)
            t.column(c, width=WIDE.get(c, max(80, min(220, 12 * len(c)))), anchor="e" if c not in cols[:2] else "w",
                     stretch=False)
        sx = ttk.Scrollbar(fr, orient="horizontal", command=t.xview)
        t.configure(xscrollcommand=sx.set)
        t.pack(fill="x")
        sx.pack(fill="x")
        return t

    @staticmethod
    def _heads(t: ttk.Treeview, texts: Dict[str, str]) -> None:
        for col, text in texts.items():
            t.heading(col, text=text)
            t.column(col, width=max(t.column(col, "width"), 11 * len(text)))

    def _build_supply_tab(self):
        sc, area = self._scroll_area(self.tab_supply)          # 到達点 6: the totals table stays reachable
        self.supply_scroll = sc
        bar = ttk.Frame(area)
        bar.pack(fill="x")
        self.diff_label = ttk.Label(bar, text="差（相手 − 基準）", font=("Yu Gothic UI", 9, "bold"))
        self.diff_label.pack(side="left")
        self.supply_diff = self._table(area, ["鍵", "需要", "当週", "早出し", "遅配", "未配分", "配分後の未充足",
                                                         "最低ちょうどの週"], height=3)
        # 段 D2: from a row of the supply tables (a key) and a request week to the demand difference of the same key x week
        jb = ttk.Frame(area)
        jb.pack(fill="x", pady=(2, 2))
        self.jump_key_label = ttk.Label(jb, text="鍵：（上の表か下の合計の表で行を選ぶ）")
        self.jump_key_label.pack(side="left")
        ttk.Label(jb, text="  要求週:").pack(side="left")
        self.jump_week = ttk.Combobox(jb, state="readonly", width=10)
        self.jump_week.pack(side="left")
        self.jump_button = ttk.Button(jb, text="需要の仮定で見る", command=self.do_show_demand, state="disabled")
        self.jump_button.pack(side="left", padx=4)
        self.jump_msg = ttk.Label(jb, text="", foreground="#a33")
        self.jump_msg.pack(side="left", padx=4)
        self.supply_diff.bind("<<TreeviewSelect>>", lambda _e: self._on_supply_row(self.supply_diff))
        self._jump_key = None
        self._row_keys = {}
        bar2 = ttk.Frame(area)
        bar2.pack(fill="x")
        ttk.Label(bar2, text="SKU:").pack(side="left")
        self.supply_sku = ttk.Combobox(bar2, state="readonly", width=16)
        self.supply_sku.pack(side="left")
        self.supply_sku.bind("<<ComboboxSelected>>", lambda e: self._draw_supply())
        ttk.Label(bar2, text="  ● ＝ 最低供給量ちょうど（削って最低）  ○ ＝ 需要が最低供給量と同じ").pack(side="left")
        self.supply_fig = Figure(figsize=(9, 2.8), dpi=90)
        self.supply_canvas = FigureCanvasTkAgg(self.supply_fig, area)
        self.supply_canvas.get_tk_widget().configure(height=252)
        self.supply_canvas.get_tk_widget().pack(fill="x")
        self.supply_totals = self._table(area, ["案", "鍵", "需要", "供給の対象", "未配分（③）", "当週",
                                                           "早出し", "遅配", "配分後の未充足（⑤）", "②÷①（配分の規則）",
                                                           "④÷①（納品の結果）", "④÷②", "最低ちょうどの週",
                                                           "うち削って最低"], height=12)
        self.supply_totals.bind("<<TreeviewSelect>>", lambda _e: self._on_supply_row(self.supply_totals))

    def _build_factory_tab(self):
        bar = ttk.Frame(self.tab_factory)
        bar.pack(fill="x")
        ttk.Label(bar, text="工場（SKU）:").pack(side="left")
        self.factory_sku = ttk.Combobox(bar, state="readonly", width=30)
        self.factory_sku.pack(side="left")
        self.factory_sku.bind("<<ComboboxSelected>>", lambda e: self._draw_factory())
        self.factory_fig = Figure(figsize=(9, 2.8), dpi=90)
        self.factory_canvas = FigureCanvasTkAgg(self.factory_fig, self.tab_factory)
        self.factory_canvas.get_tk_widget().pack(fill="both", expand=True)
        self.factory_weeks = self._table(self.tab_factory, [
            "案", "SKU", "計画の上限（良品）", "ちょうど作った最初の週", "最後の週", "その間の週数", "うち報告期間", "うち助走",
            "ちょうど作った週", "報告期間で上限を下回った週", "全計画で上限を下回った週（作らない週を含む）"], height=4)
        self.factory_inv = self._table(self.tab_factory, ["SKU", "inv_b", "inv_a", "max_b", "max_a", "end_b", "end_a"],
                                       height=2)
        self.factory_age = self._table(self.tab_factory, ["案", "SKU", "納品", "年齢の最大（週）", "52 週超"], height=2)
        self._heads(self.factory_inv, {"inv_b": "在庫 lot・週 基準", "inv_a": "在庫 lot・週 相手", "max_b": "最大 基準",
                                       "max_a": "最大 相手", "end_b": "期末 基準", "end_a": "期末 相手"})

    @staticmethod
    def _scroll_area(tab):
        """A frame inside `tab` that scrolls up and down (控除後の依頼・到達点 6): a chart of a fixed height and the
        tables below it, so a short window squeezes nothing; each table still scrolls sideways.
        Returns (canvas, inner frame)."""
        sc = tk.Canvas(tab, highlightthickness=0)
        vs = ttk.Scrollbar(tab, orient="vertical", command=sc.yview)
        sc.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y")
        sc.pack(side="left", fill="both", expand=True)
        inner = ttk.Frame(sc)
        win = sc.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: sc.configure(scrollregion=sc.bbox("all")))
        sc.bind("<Configure>", lambda e: sc.itemconfigure(win, width=e.width))

        def wheel(e):
            sc.yview_scroll(int(-e.delta / 120), "units")
        sc.bind("<Enter>", lambda _e: sc.bind_all("<MouseWheel>", wheel))
        sc.bind("<Leave>", lambda _e: sc.unbind_all("<MouseWheel>"))
        return sc, inner

    def _build_money_tab(self):
        sc, low = self._scroll_area(self.tab_money)
        self.money_scroll = sc
        self.money_fig = Figure(figsize=(9, 2.0), dpi=90)
        self.money_canvas = FigureCanvasTkAgg(self.money_fig, low)
        self.money_canvas.get_tk_widget().configure(height=180)
        self.money_canvas.get_tk_widget().pack(fill="x")
        self.money_p0 = self._table(low, ["期間", "SKU", "p0_b", "p0_a", "差（相手 − 基準）"], height=4)
        self.money_fc = self._table(low, [
            "費目", "ΔP0", "ΔW", "境目（円／週）", "境目の置き方", "評価", "paid_b", "w_b", "at_b", "un_b", "paid_a", "w_a",
            "at_a", "un_a", "wa_b", "wa_a", "cost_b", "cost_a", "after_b", "after_a", "控除後の差"], height=4)
        self._heads(self.money_p0, {"p0_b": "P0 基準", "p0_a": "P0 相手"})
        self._heads(self.money_fc, self._fc_heads("基準", "相手"))
        # 保有費の依頼 A3: the holding cost sensitivity under the fixed cost table
        self.money_hold_title = ttk.Label(low, text="在庫の保有費（感度。年率は仮置き）", foreground="#335")
        self.money_hold_title.pack(anchor="w", padx=4)
        self.money_hold = self._table(low, [
            "年率", "費目", "境目 助走を含む（円／週）", "境目 報告期間だけ（円／週）", "差 計", "差 報告期間", "差 助走",
            "hb_r", "hb_w", "ha_r", "ha_w", "境目の読み方"], height=4)
        self._heads(self.money_hold, self._hold_heads("基準", "相手"))
        # 控除後の依頼 A3: the after-cost difference for the weekly amount placeholders (shown when the workspace
        # has inputs/raise_cost_scenarios.csv)
        self.money_ac_title = ttk.Label(low, text="", foreground="#335")
        self.money_ac_title.pack(anchor="w", padx=4)
        self.money_ac = self._table(low, [
            "シナリオ", "年率", "控除後の差（相手 − 基準）", "ac_b", "ac_a", "wa_b", "wa_a", "rc_b", "rc_a", "h_b", "h_a"],
            height=12)
        self._heads(self.money_ac, self._ac_heads("基準", "相手"))

    # ── 段 D2：需要の仮定 ────────────────────────────────────────────────
    def _build_assume_tab(self):
        sc, area = self._scroll_area(self.tab_assume)
        self.assume_scroll = sc
        self.assume_band = ttk.Label(area, text="", foreground="#9a4b00", font=("Yu Gothic UI", 9, "bold"), wraplength=740)
        self.assume_band.pack(fill="x", anchor="w")
        self.assume_reason = ttk.Label(area, text="", foreground="#a33", wraplength=740)
        self.assume_reason.pack(fill="x", anchor="w")
        self.assume_method = ttk.Label(area, text="", foreground="#1f4e79", wraplength=740, justify="left")   # 段 U2
        self.assume_method.pack(fill="x", anchor="w")
        bar = ttk.Frame(area)
        bar.pack(fill="x", pady=(4, 0))
        ttk.Label(bar, text="施策の記録の違い", font=("Yu Gothic UI", 9, "bold")).pack(side="left")
        self.assume_show_same = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="変えていない行も出す", variable=self.assume_show_same,
                        command=self._draw_assume_log).pack(side="left", padx=10)
        self.assume_log = self._table(area, ["施策", "種類", "製品", "販路", "変更", "列", "基準", "相手", "版（基準 → 相手）",
                                             "数量への影響"], height=6)
        self.assume_log.tag_configure("gray", foreground="#888888")
        self._widths(self.assume_log, {"施策": 110, "種類": 120, "製品": 90, "販路": 110, "変更": 70, "列": 90, "基準": 90,
                                       "相手": 90, "版（基準 → 相手）": 120, "数量への影響": 150})
        bar2 = ttk.Frame(area)
        bar2.pack(fill="x", pady=(6, 0))
        self._assume_area, self._assume_bar2 = area, bar2
        ttk.Label(bar2, text="需要の差（鍵 × 週）", font=("Yu Gothic UI", 9, "bold")).pack(side="left")
        ttk.Label(bar2, text="  SKU:").pack(side="left")
        self.assume_sku = ttk.Combobox(bar2, state="readonly", width=14)
        self.assume_sku.pack(side="left")
        ttk.Label(bar2, text=" 販路:").pack(side="left")
        self.assume_region = ttk.Combobox(bar2, state="readonly", width=16)
        self.assume_region.pack(side="left")
        for cb in (self.assume_sku, self.assume_region):
            cb.bind("<<ComboboxSelected>>", lambda _e: self._draw_assume_demand())
        self.assume_total = ttk.Label(bar2, text="")
        self.assume_total.pack(side="left", padx=10)
        self.assume_demand = self._table(area, ["鍵", "週", "基準", "相手", "差", "原因の行"], height=8)
        self.assume_demand.bind("<<TreeviewSelect>>", lambda _e: self._on_assume_row())
        self._widths(self.assume_demand, {"鍵": 220, "週": 80, "基準": 60, "相手": 60, "差": 60, "原因の行": 300})
        self._assume_cause_title = ttk.Label(area, text="選んだ行の原因", font=("Yu Gothic UI", 9, "bold"))
        self._assume_cause_title.pack(anchor="w", pady=(6, 0))
        self.assume_cause_msg = ttk.Label(area, text="需要の差の行を選ぶと、原因の施策の行が出る", foreground="#245",
                                          wraplength=740)
        self.assume_cause_msg.pack(fill="x", anchor="w")
        self.assume_cause = self._table(area, ["関係", "施策@版", "種類", "製品", "販路", "開始週", "終了週", "param_1",
                                               "param_2", "根拠の種類", "説明"], height=4)
        self._widths(self.assume_cause, {"関係": 190, "施策@版": 170, "種類": 110, "製品": 85, "販路": 95,
                                         "開始週": 150, "終了週": 150, "param_1": 60, "param_2": 60, "根拠の種類": 150,
                                         "説明": 320})
        self._build_trace(area)
        self.assume_start = ttk.Label(area, text="", wraplength=740)
        self.assume_start.pack(fill="x", anchor="w", pady=(6, 0))
        self.assume_early = ttk.Label(area, text="", foreground="#9a4b00", wraplength=740)
        self.assume_early.pack(fill="x", anchor="w")
        self.assume_notices = ttk.Label(area, text="", foreground="#9a4b00", wraplength=740)
        self.assume_notices.pack(fill="x", anchor="w")
        self._assume_rows = {}

    # ── 段 D2b：結果の差から戻る ─────────────────────────────────────────
    def _build_trace(self, area):
        self._trace_title = ttk.Label(area, text=V.TRACE_TITLE, font=("Yu Gothic UI", 9, "bold"))
        self._trace_title.pack(anchor="w", pady=(10, 0))
        ttk.Label(area, text=V.TRACE_HELP, foreground="#245", wraplength=740).pack(fill="x", anchor="w")
        self.trace_note = ttk.Label(area, text=f"注意：{V.TRACE_WEEK_NOTE}。{V.TRACE_SCOPE}", foreground="#9a4b00",
                                    wraplength=740)
        self.trace_note.pack(fill="x", anchor="w")
        self.trace_reason = ttk.Label(area, text="", foreground="#a33", wraplength=740)
        self.trace_reason.pack(fill="x", anchor="w")
        self.trace_total = ttk.Label(area, text="")
        self.trace_total.pack(fill="x", anchor="w")
        self.trace_weeks = self._table(area, ["計上週", "P0 の差（円）", "Lot_ID の数", "行数"], height=6)
        self._widths(self.trace_weeks, {"計上週": 100, "P0 の差（円）": 140, "Lot_ID の数": 90, "行数": 70})
        self.trace_weeks.bind("<<TreeviewSelect>>", lambda _e: self._on_trace_week())
        self.trace_lot_msg = ttk.Label(area, text="計上週を選ぶと、その週の Lot_ID が出る", foreground="#245", wraplength=740)
        self.trace_lot_msg.pack(fill="x", anchor="w", pady=(4, 0))
        self.trace_lots = self._table(area, ["Lot_ID", "製品", "販路", "要求週", "費目", "基準（円）", "相手（円）",
                                             "差（円）"], height=8)
        self._widths(self.trace_lots, {"Lot_ID": 260, "製品": 90, "販路": 100, "要求週": 80, "費目": 190,
                                       "基準（円）": 100, "相手（円）": 100, "差（円）": 100})
        self.trace_lots.bind("<<TreeviewSelect>>", lambda _e: self._on_trace_lot())
        self.trace_link_msg = ttk.Label(area, text="", foreground="#245", wraplength=740)
        self.trace_link_msg.pack(fill="x", anchor="w")
        # 段 D5：追加した販促の費用（販促ごとの評価）と控除後の差。Lot_ID には戻れない
        ttk.Label(area, text=V.PROMO_COST_TITLE, font=("Yu Gothic UI", 9, "bold")).pack(anchor="w", pady=(8, 0))
        self.promo_cost_tbl = self._table(area, ["案", "施策", "製品:販路", "販促の期間", "費用の評価", "費目コード",
                                                 "週額（円）", "有償の週（全体）"], height=4)
        self._widths(self.promo_cost_tbl, {"案": 50, "施策": 50, "製品:販路": 140, "販促の期間": 140, "費用の評価": 190,
                                           "費目コード": 250, "週額（円）": 80, "有償の週（全体）": 100})
        self.promo_cost_msg = ttk.Label(area, text="", foreground="#245", wraplength=740, justify="left")
        self.promo_cost_msg.pack(fill="x", anchor="w")
        self._trace_rows: Dict[str, tuple] = {}
        self._trace_week: Optional[str] = None
        self._trace_lot: Optional[str] = None

    def _trace(self) -> dict:
        return (self.cmp or {}).get("profit_trace") or {}

    def _clear_trace(self):
        for tv in (self.trace_weeks, self.trace_lots):
            tv.delete(*tv.get_children())
        for lb in (self.trace_reason, self.trace_total, self.trace_link_msg):
            lb.configure(text="")
        self.trace_lot_msg.configure(text="計上週を選ぶと、その週の Lot_ID が出る")
        self._trace_rows = {}
        self._trace_week = self._trace_lot = None
        self.promo_cost_tbl.delete(*self.promo_cost_tbl.get_children())
        self.promo_cost_msg.configure(text="")

    def _draw_promo_cost(self):
        """段 D5: the promotions of both cases with the state of their additional cost, and the after-cost lines."""
        pc = (self.cmp or {}).get("promo_cost") or {}
        for s in pc.get("states", []):
            self.promo_cost_tbl.insert("", "end", values=[
                s["case"], s["measure_id"], f"{s['sku_id']}:{s['region']}", f"{s['start_week']}〜{s['end_week']}",
                s["state_text"], s["cost_item"] or "—", V.fmt_yen(s["weekly_amount"]) if s["weekly_amount"] else "—",
                s["paid_weeks"] or "—"])
        lines = list(pc.get("lines", []))
        if not pc.get("available") and pc.get("reason"):
            lines.insert(0, pc["reason"])
        if not pc.get("states") and not lines:
            lines = ["この 2 案の施策の記録に、販促（promo_uplift）はない"]
        self.promo_cost_msg.configure(text="\n".join(lines))

    def _draw_trace(self):
        self._clear_trace()
        pt = self._trace()
        if not pt.get("available"):
            self.trace_reason.configure(text=(f"エラー：{pt['error']}" if pt.get("error") else pt.get("reason", "")))
            self._draw_promo_cost()
            return
        self._draw_promo_cost()                      # 段 D5: also without the Lot_ID table
        w = pt["weeks"]
        self.trace_total.configure(text=f"{V.TRACE_TOTAL_LABEL} {pt['total']:+,.0f} 円（相手 − 基準）、計上週 {len(w)}、"
                                        f"行 {len(pt['rows']):,}（全件は {V.TRACE_FILE}）")
        if w.empty:
            self.trace_lot_msg.configure(text=V.TRACE_NO_DIFF)
        for r in w.itertuples():
            self.trace_weeks.insert("", "end", iid=r.week, values=[r.week, f"{r.p0_diff:+,.0f}", r.lots, r.rows])

    def _on_trace_week(self):
        sel = self.trace_weeks.selection()
        if sel and sel[0] != self._trace_week:      # a selection event of the week already shown changes nothing
            self.select_trace_week(sel[0])

    def select_trace_week(self, week: str) -> dict:
        """Choose a booking week: its Lot_ID rows (largest difference first) appear below."""
        tv = self.trace_lots
        tv.delete(*tv.get_children())
        self._trace_rows = {}
        self._trace_week, self._trace_lot = week, None
        self.trace_link_msg.configure(text="")
        pt = self._trace()
        if not pt.get("available"):
            return {}
        if week in self.trace_weeks.get_children() and week not in self.trace_weeks.selection():
            self.trace_weeks.selection_set(week)
            self.trace_weeks.see(week)
        tl = V.trace_lots(pt, week)
        more = f"（差の大きい順に上位 {tl['shown']} 行を出す。全件は {V.TRACE_FILE}）" if tl["total"] > tl["shown"] else \
            "（差の大きい順）"
        self.trace_lot_msg.configure(text=f"{week} の Lot_ID：{tl['total']} 行{more}")
        for i, r in enumerate(tl["rows"].itertuples()):
            iid = f"t{i}"
            self._trace_rows[iid] = (r.lot_id, r.sku_id, r.region, r.request_week)
            tv.insert("", "end", iid=iid, values=[r.lot_id or "(Lot_ID なし)", r.sku_id, r.region, r.request_week,
                                                  r.item, f"{r.p0_a:+,.0f}", f"{r.p0_b:+,.0f}", f"{r.p0_diff:+,.0f}"])
        return tl

    def _on_trace_lot(self):
        sel = self.trace_lots.selection()
        if sel and sel[0] in self._trace_rows and sel[0] != self._trace_lot:
            self.select_trace_lot(sel[0])

    def select_trace_lot(self, iid: str) -> dict:
        """Choose one Lot_ID row: the demand difference of the same product x market x request week is selected in
        the table above and its causes are shown (or the reason it cannot be traced)."""
        lot, sku, region, rw = self._trace_rows[iid]
        self._trace_lot = iid
        if iid not in self.trace_lots.selection():
            self.trace_lots.selection_set(iid)
        lk = V.trace_link(self._assume(), lot, sku, region, rw)
        name = lot or "(Lot_ID なし)"
        if lk["kind"] == "found":
            self.assume_sku.set(sku)
            self.assume_region.set(region)
            self._draw_assume_demand()
            did = f"{sku}|{region}|{rw}"
            if did in self._assume_rows:
                self.assume_demand.selection_set(did)
                self.assume_demand.see(did)
            self._show_causes(sku, region, rw)
            key = V.key_text(self.cmp["supply"], sku, region)
            self.trace_link_msg.configure(text=f"{name} → {key} × {rw}：{lk['message']}（原因は上の「選んだ行の原因」）")
        else:
            self.assume_demand.selection_remove(*self.assume_demand.selection())
            self.assume_cause.delete(*self.assume_cause.get_children())
            self.assume_cause_msg.configure(text=f"{name}：{lk['message']}")
            self.trace_link_msg.configure(text=f"{name}：{lk['message']}")
        return lk

    @staticmethod
    def _widths(tv: ttk.Treeview, widths: Dict[str, int]) -> None:
        for col, w in widths.items():
            tv.column(col, width=w, anchor="w")

    @staticmethod
    def _next_iid(tv: ttk.Treeview) -> str:
        return f"r{len(tv.get_children())}"

    def _assume(self) -> dict:
        return (self.cmp or {}).get("assumption") or {}

    def _clear_assume(self):
        for tv in (self.assume_log, self.assume_demand, self.assume_cause):
            tv.delete(*tv.get_children())
        for lb in (self.assume_band, self.assume_reason, self.assume_total, self.assume_start, self.assume_early,
                   self.assume_notices, self.assume_method):
            lb.configure(text="")
        self.assume_cause_msg.configure(text="需要の差の行を選ぶと、原因の施策の行が出る")
        self._assume_rows = {}

    def _draw_assume(self):
        self._clear_assume()
        self._clear_trace()
        if not (self.cmp and self.cmp["available"]):
            self.assume_reason.configure(text=self.cmp_msg.cget("text"))
            return
        self._draw_trace()                           # 段 D2b: also when the demand difference tables are absent
        av = self._assume()
        if not av.get("available"):
            self.assume_reason.configure(text=(f"エラー：{av['error']}" if av.get("error") else av.get("reason", "")))
            return
        self.assume_band.configure(text=av["band"])
        self.assume_method.configure(text="\n".join(av.get("method_notes") or []))
        if not av["link"]["ok"]:
            self.assume_reason.configure(text=av["link"]["reason"])
        at = av["attribution"]
        skus = [""] + sorted(set(at["sku_id"]))
        regs = [""] + sorted(set(at["region"]))
        for cb, vals in ((self.assume_sku, skus), (self.assume_region, regs)):
            cb.configure(values=[v or "全部" for v in vals])
            if cb.get() not in cb.cget("values"):
                cb.set("全部")
        t = av["totals"]
        self.assume_total.configure(text=f"総 lot：基準 {t['base']:,} → 相手 {t['alt']:,}（{t['diff']:+,}）、需要の差の行 {len(at)}")
        st = av["start"]
        self.assume_start.configure(text=st["text"])
        self.assume_early.configure(text=f"注意：{st['note']}" if st["early"] else "")
        if av["notices"]:
            self.assume_notices.configure(text="注意：販促後の落ち込みの一部（またはすべて）が計画の期間外です（期間内の純増が"
                                               "大きく見えます）：" + "；".join(av["notices"])
                                               + f"（案 A ＝ 基準 {self.base}、案 B ＝ 相手 {self.alt}）")
        self._draw_assume_log()
        self._draw_assume_demand()

    def _draw_assume_log(self):
        tv = self.assume_log
        tv.delete(*tv.get_children())
        av = self._assume()
        if not av.get("available"):
            return
        for r in V.log_diff_rows(av, self.assume_show_same.get()):
            tv.insert("", "end", values=[r["measure_id"], r["measure_kind"], r["sku_id"], r["region"], r["change"],
                                         r["column"], r["value_a"], r["value_b"], r["version_text"], r["effect"]],
                      tags=("gray",) if r["gray"] else ())

    def _draw_assume_demand(self):
        tv = self.assume_demand
        tv.delete(*tv.get_children())
        self._assume_rows = {}
        av = self._assume()
        if not av.get("available"):
            return
        f = lambda cb: "" if cb.get() in ("", "全部") else cb.get()
        sv = self.cmp["supply"]
        for r in V.attribution_rows(av, f(self.assume_sku), f(self.assume_region)).itertuples():
            iid = f"{r.sku_id}|{r.region}|{r.week}"
            self._assume_rows[iid] = (r.sku_id, r.region, r.week)
            tv.insert("", "end", iid=iid, values=[V.key_text(sv, r.sku_id, r.region), r.week, f"{r.qty_a:,}",
                                                  f"{r.qty_b:,}", f"{r.diff:+,}", r.cause_rows])

    def _on_assume_row(self):
        sel = self.assume_demand.selection()
        if sel and sel[0] in self._assume_rows:
            self._show_causes(*self._assume_rows[sel[0]])

    def _show_causes(self, sku: str, region: str, week: str) -> dict:
        tv = self.assume_cause
        tv.delete(*tv.get_children())
        cr = V.cause_rows(self._assume(), sku, region, week)
        key = V.key_text(self.cmp["supply"], sku, region) if self.cmp else f"{sku}:{region}"
        self.assume_cause_msg.configure(text=f"{key} × {week}：{cr['message']}")
        for r in cr["rows"]:
            tv.insert("", "end", values=[r["role"], r["measure"], r["kind"], r["sku_id"], r["region"], r["start_week"],
                                         r["end_week"], r["param_1"], r["param_2"], r["evidence_class"], r["basis_note"]])
        return cr

    def _on_supply_row(self, tv: ttk.Treeview):
        sel = tv.selection()
        if not sel:
            return
        k = self._row_keys.get((str(tv), sel[0]))
        if k:
            self.select_supply_key(*k)

    def select_supply_key(self, sku: str, region: str, week: Optional[str] = None) -> None:
        """Choose a key (as a click on its row in the supply tables) and a request week (default: the first week
        whose supply differs). The button is enabled when the comparison has the demand difference tables and the
        names link."""
        self._jump_key = (sku, region)
        sv = self.cmp["supply"]
        self.jump_key_label.configure(text=f"鍵：{V.key_text(sv, sku, region)}")
        self.jump_week.configure(values=sv["weeks"])
        self.jump_week.set(week or V.first_supply_week(sv, self.base, self.alt, sku, region) or sv["weeks"][0])
        av = self._assume()
        if not av.get("available"):
            self.jump_button.configure(state="disabled")
            self.jump_msg.configure(text=av.get("error") or av.get("reason", ""))
        elif not av["link"]["ok"]:
            self.jump_button.configure(state="disabled")
            self.jump_msg.configure(text=av["link"]["reason"])
        else:
            self.jump_button.configure(state="normal")
            self.jump_msg.configure(text="")

    def do_show_demand(self) -> dict:
        """The button 需要の仮定で見る: go to the tab, select the demand difference row of the same key x request week
        and show its causes (or 'この週の需要は、両案で同じです')."""
        if not self._jump_key or str(self.jump_button.cget("state")) == "disabled":
            return {"found": False, "message": self.jump_msg.cget("text")}
        sku, region = self._jump_key
        week = self.jump_week.get()
        self.nb.select(self.tab_assume)
        self.assume_sku.set(sku)
        self.assume_region.set(region)
        self._draw_assume_demand()
        iid = f"{sku}|{region}|{week}"
        if iid in self._assume_rows:
            self.assume_demand.selection_set(iid)
            self.assume_demand.see(iid)
        else:
            self.assume_demand.selection_remove(*self.assume_demand.selection())
        cr = self._show_causes(sku, region, week)
        self.master.update_idletasks()               # show the demand table and the causes (the tab scrolls)
        h = max(1, self._assume_area.winfo_height())
        self.assume_scroll.yview_moveto(self._assume_bar2.winfo_y() / h)
        return cr

    # ── workspace ───────────────────────────────────────────────────────
    def _choose(self):
        d = filedialog.askdirectory(title="作業の置き場（output/cockpit_cases/<作業>）を選ぶ")
        if d:
            self.base = self.alt = None
            self.open_workspace(d)

    def open_workspace(self, ws: str):
        self.ws = ws
        self._guide = None                                   # 段 U3：案内の答えは作業ごと（作業に保存しない）
        self.reopen()

    def reopen(self):
        """Read the workspace again (nothing is cached across reopen)."""
        if not self.ws:
            return
        info = C.open_workspace(self.ws)
        self.header.configure(text=f"作業：{info['dir']}　元のモデル：{os.path.basename(info['source_model'])}（写し）"
                                   f"　報告期間：{info['report_period']['start']}〜{info['report_period']['end']}　通貨：JPY")
        self.table = V.case_table(self.ws)
        ids = [r["id"] for r in self.table["rows"]]
        if self.base not in ids:
            self.base = None
        if self.alt not in ids:
            self.alt = None
        if self.cash_third not in ids or self.cash_third in (self.base, self.alt):
            self.cash_third = None
        self._fill_case_table()
        if self.selected not in ids:
            self.selected = self.base or (ids[0] if ids else None)
        if self.selected:
            self.tree.selection_set(self.selected)
        self._show_inputs()
        self._show_comparison()

    def _fill_case_table(self):
        cols = ["role"] + self.table["columns"]
        self.tree.configure(columns=cols)
        for c in cols:
            self.tree.heading(c, text="" if c == "role" else c)
            w = 34 if c == "role" else COL_WIDTH.get(c, max(70, min(260, 13 * len(c))))
            self.tree.column(c, width=w, anchor="w", stretch=False)
        self.tree.delete(*self.tree.get_children())
        for r in self.table["rows"]:
            role = "◎" if r["id"] == self.base else ("○" if r["id"] == self.alt else
                                                     (V.CASH_THIRD_MARK if r["id"] == self.cash_third else ""))
            tag = "ok" if r["state"] == C.ST_DONE else "warn"
            self.tree.insert("", "end", iid=r["id"], values=[role] + r["cells"], tags=(tag,))
        self.tree.tag_configure("warn", foreground="#b22")
        self.pair_label.configure(text=f"基準 ◎ {self.base or '—'}　相手 ○ {self.alt or '—'}"
                                       + (f"　資金に重ねる ＋ {self.cash_third}" if self.cash_third else ""))

    def _on_select(self, _e=None):
        sel = self.tree.selection()
        if sel:
            self.selected = sel[0]
            self._show_inputs()

    def _set_role(self, role: str):
        if not self.selected:
            return
        if role == "base":
            self.base = self.selected
            if self.alt == self.base:
                self.alt = None
        else:
            self.alt = self.selected
            if self.base == self.alt:
                self.base = None
        if self.cash_third == self.selected:          # one case has one mark
            self.cash_third = None
        self._fill_case_table()
        self.tree.selection_set(self.selected)
        self._show_comparison()

    def select(self, cid: str) -> None:
        """Select a case (as a click on its row)."""
        self.selected = cid
        self.tree.selection_set(cid)
        self._show_inputs()

    # ── ② ─────────────────────────────────────────────────────────────
    def _show_inputs(self):
        t = self.inputs
        t.configure(state="normal")
        t.delete("1.0", "end")
        if not self.selected:
            t.configure(state="disabled")
            self._sync_measure_buttons(None)
            return
        d = V.case_inputs(self.ws, self.selected)
        self._inputs = d
        self._sync_measure_buttons(d.get("demand_source"))
        if d.get("demand_method"):
            self._method_button.grid()
        else:
            self._method_button.grid_remove()
        L = [f"{d['id']}　{d['name']}（親 {d['parent'] or '—'}）", f"状態：{d['state_display']}"]
        if d["state"] != C.ST_DONE and d["reason"]:
            L.append(f"理由：{d['reason']}")
        if d["run_message"]:
            L.append(f"道具の言葉：{V.message_gist(d['run_message'])}")
            L.append(f"ログ：{d['log_dir']}")
        method_lines = None
        if d.get("demand_method"):                                            # 段 U1
            L += ["", "■ 需要の作り方（方式）"]
            ml = V.demand_method_lines(d["demand_method"], d.get("method_base"), d.get("steady_base"))
            method_lines = (len(L) + 1, len(L) + len(ml))                     # Text lines (1-based) of the record
            L += ml
        L += ["", "■ 投入の表（需要の仮説）"]
        if d.get("demand_source") == C.SRC_MEASURE_LOG:
            L.append(f"  {d['demand_source_note']}")
        for r in d["entry_plan"]:
            L.append(f"  {r['sku_id']}:{r['region']}  投入 {r['launch_week']}  定常 {r['steady_lots_per_week']} lot／週"
                     f"（立ち上がり {r['ramp_weeks']} 週 × {r['ramp_ratio']}）")
            if r.get("basis_note"):
                L.append(f"      根拠：{r['basis_note']}")
            if r.get("promotion_note"):
                L.append(f"      販促：{r['promotion_note']}")
        L += ["", "■ 計画の生産量（工場 × SKU）"] + \
            [f"  {r['sku_id']} @ {r['node']}：{r['text']}" for r in d["capacity"]]
        L += ["", "■ 供給の方針"]
        p = d["policy"]
        L += ["  なし"] if not p else [f"  {p['short']}", f"  数量枠 {os.path.basename(p['allocation_file'] or '')}",
                                     f"  最低供給量 {os.path.basename(p['policy_file'] or '') or '—'}",
                                     f"  週の規則 {p['week_rule']}"]
        L += ["", "■ 費用の前提"]
        if not d["fixed_cost"]:
            L.append("  なし")
        for f in d["fixed_cost"]:
            L.append(f"  {f['label']}（{f['cost_item']}、{f['entity']}）：有償 {f['paid']}"
                     + ("（助走を含む）" if f["count_outside_report"] else "") + f"、週額 {f['weekly_amount']}"
                     + f"、支払週 {f.get('payment_week') or V.UNSET}")
        L += ["", "■ 資金の前提（資金の区画だけが読む）"]
        if not d.get("finance_params"):
            L.append("  なし（期首資金・最低維持資金は 0、総資金枠は未入力、ラグは未設定 → 資金は計算しない）")
        for r in d.get("finance_params") or []:
            from wom.finance.params import key_label
            L.append(f"  {key_label(r['key'])}：{r['value'] or '空欄'}（{r['nature']}）")
        L += ["", f"※ {d['note']}"]
        t.insert("1.0", "\n".join(L))
        if method_lines:
            # Japanese sentences have no space to break at but the indent: word wrapping would break the line
            # right after the indent (a blank-looking line). The business record wraps by character.
            t.tag_configure("wrap_char", wrap="char")
            t.tag_add("wrap_char", f"{method_lines[0]}.0", f"{method_lines[1]}.end")
        t.configure(state="disabled")

    # ── ③ ─────────────────────────────────────────────────────────────
    def _show_comparison(self):
        self.cmp = None
        self.master.after_idle(self._keep_inputs_width)
        for tv in (self.supply_diff, self.supply_totals, self.factory_weeks, self.factory_inv, self.factory_age,
                   self.money_p0, self.money_fc, self.money_hold, self.money_ac):
            tv.delete(*tv.get_children())
        self.money_hold_title.configure(text="在庫の保有費（感度。年率は仮置き）")
        self.money_ac_title.configure(text="")
        for fig in (self.supply_fig, self.factory_fig, self.money_fig):
            fig.clear()
        self._set_text(self.summary, "")
        msg = ""
        if not (self.base and self.alt):
            msg = "基準 ◎ と相手 ○ を選ぶと、比較を出す"
        else:
            self.cmp = V.comparison(self.ws, self.base, self.alt)
            if not self.cmp["available"]:
                msg = f"比較 {self.base} → {self.alt}：{self.cmp.get('label') or self.cmp['state']}。{self.cmp['reason']}（数字は出さない）"
            elif self.cmp["cost_stale"]:
                msg = f"比較 {self.base} → {self.alt}：{self.cmp['reason']}"
        self.cmp_msg.configure(text=msg)
        self._jump_key = None
        self._row_keys = {}
        self.jump_key_label.configure(text="鍵：（上の表か下の合計の表で行を選ぶ）")
        self.jump_button.configure(state="disabled")
        self.jump_msg.configure(text="")
        if self.cmp and self.cmp["available"]:
            self._heads_for_pair()
            skus = sorted({k[0] for k in self.cmp["supply"]["keys"]})
            facs = [c["label"] for c in self.cmp["factory"]["choices"]]
            for cb, vals in ((self.supply_sku, skus), (self.factory_sku, facs)):
                cb.configure(values=vals)
                if cb.get() not in vals:
                    cb.set(vals[0] if vals else "")
            self._draw_summary()
            self._draw_supply()
            self._draw_factory()
            self._draw_money()
        else:
            for cv in (self.supply_canvas, self.factory_canvas, self.money_canvas):
                cv.draw_idle()
        self._draw_assume()
        self._show_cash()
        self._show_notes()

    @staticmethod
    def _fc_heads(b: str, a: str) -> dict:
        return {"paid_b": f"有償の週 {b}", "w_b": f"W {b}", "at_b": f"上限で作った週 {b}", "un_b": f"使わなかった週 {b}",
                "paid_a": f"有償の週 {a}", "w_a": f"W {a}", "at_a": f"上限で作った週 {a}", "un_a": f"使わなかった週 {a}",
                "wa_b": f"週額 {b}", "wa_a": f"週額 {a}", "cost_b": f"費用 {b}", "cost_a": f"費用 {a}",
                "after_b": f"控除後 {b}（合計の行だけ）", "after_a": f"控除後 {a}（合計の行だけ）"}

    @staticmethod
    def _ac_heads(b: str, a: str) -> dict:
        return {"ac_b": f"控除後 {b}", "ac_a": f"控除後 {a}", "wa_b": f"週額 {b}", "wa_a": f"週額 {a}",
                "rc_b": f"確保費 {b}", "rc_a": f"確保費 {a}", "h_b": f"保有費 {b}", "h_a": f"保有費 {a}"}

    @staticmethod
    def _hold_heads(b: str, a: str) -> dict:
        return {"hb_r": f"保有費 {b} 報告期間", "hb_w": f"保有費 {b} 助走", "ha_r": f"保有費 {a} 報告期間",
                "ha_w": f"保有費 {a} 助走"}

    def _keep_inputs_width(self) -> None:
        try:
            if self._hp.winfo_width() > V.MIN_INPUTS_WIDTH + 200 and self._hp.sashpos(0) < V.MIN_INPUTS_WIDTH:
                self._hp.sashpos(0, V.MIN_INPUTS_WIDTH)
        except tk.TclError:
            pass

    def inputs_width(self) -> int:
        """The width of ② as drawn (for the checks)."""
        self.master.update_idletasks()
        return self._hp.sashpos(0)

    def _heads_for_pair(self):
        b, a = f"基準（{self.base}）", f"相手（{self.alt}）"
        self.diff_label.configure(text=f"差（相手 {self.alt} − 基準 {self.base}）。差のある鍵だけ")
        self._heads(self.factory_inv, {"inv_b": f"在庫 lot・週 {b}", "inv_a": f"在庫 lot・週 {a}", "max_b": f"最大 {b}",
                                       "max_a": f"最大 {a}", "end_b": f"期末 {b}", "end_a": f"期末 {a}"})
        self._heads(self.money_p0, {"p0_b": f"P0 {b}", "p0_a": f"P0 {a}"})
        self._heads(self.money_fc, self._fc_heads(b, a))
        self._heads(self.money_hold, self._hold_heads(b, a))
        self._heads(self.money_ac, self._ac_heads(b, a))

    @staticmethod
    def _set_text(t: tk.Text, text: str, paragraphs: Optional[list] = None):
        t.configure(state="normal")
        t.delete("1.0", "end")
        if paragraphs:
            for p in paragraphs:
                t.insert("end", f"■ {p['title']}\n", "h")
                t.insert("end", p["text"] + "\n\n")
        else:
            t.insert("1.0", text)
        t.configure(state="disabled")

    def _draw_summary(self):
        paras = self.cmp["summary"]
        head = [{"title": f"基準 ◎ {self.base} → 相手 ○ {self.alt}",
                 "text": "今の数字を文章に並べたもの（どちらの案が上かは書かない）"}]
        self._set_text(self.summary, "", head + paras)

    def _draw_supply(self):
        if not (self.cmp and self.cmp["available"]):
            return
        sv = self.cmp["supply"]
        tv = self.supply_diff
        tv.delete(*tv.get_children())
        sd = self.cmp["supply_diff"]
        self._row_keys = {}
        if sd.empty:
            tv.insert("", "end", values=["供給の差なし"] + [""] * 7)
        for r in sd.itertuples():
            iid = self._next_iid(tv)
            self._row_keys[(str(tv), iid)] = (r.sku_id, r.region)
            tv.insert("", "end", iid=iid, values=[V.key_text(sv, r.sku_id, r.region), f"{r.demand:+,}", f"{r.on_time:+,}", f"{r.early:+,}",
                                         f"{r.late:+,}", f"{r.unallocated:+,}", f"{r.backlog:+,}",
                                         f"{r.min_supply_exact_weeks:+,}"])
        sku = self.supply_sku.get()
        cells = sv["cells"]
        keys = [k for k in sv["keys"] if k[0] == sku]
        weeks = sv["weeks"]
        widx = {w: i for i, w in enumerate(weeks)}
        fig = self.supply_fig
        fig.clear()
        cmap = ListedColormap(CAT_COLORS)
        for j, (cid, side) in enumerate(((self.base, "base"), (self.alt, "alt"))):
            ax = fig.add_subplot(2, 1, j + 1)
            mat = np.zeros((len(keys), len(weeks)))
            sub = cells[(cells["case"] == cid) & (cells["sku_id"] == sku)]
            for r in sub.itertuples():
                i = keys.index((r.sku_id, r.region))
                cat = 0 if r.demand == 0 else 1
                if r.late:
                    cat = 2
                if r.unallocated:
                    cat = 3
                if r.backlog:
                    cat = 4
                mat[i, widx[r.request_week]] = cat
            ax.imshow(mat, aspect="auto", cmap=cmap, vmin=-0.5, vmax=4.5, interpolation="nearest")
            mk = sub[sub["min_supply_exact"]]
            for r in mk.itertuples():
                ax.plot(widx[r.request_week], keys.index((r.sku_id, r.region)), "o", ms=2.6,
                        mfc="#222" if r.cut_to_minimum else "none", mec="#222", mew=0.5)
            ax.set_yticks(range(len(keys)))
            ax.set_yticklabels([V.key_text(sv, *k).split(":", 1)[1] for k in keys], fontsize=7)
            step = max(1, len(weeks) // 12)
            ax.set_xticks(range(0, len(weeks), step))
            if j == 1:
                ax.set_xticklabels(weeks[::step], fontsize=6)
            else:
                ax.set_xticklabels([])
            ax.set_title(f"{'◎ 基準' if side == 'base' else '○ 相手'} {cid}（{sku}、要求週）", fontsize=8, loc="left")
        handles = [Patch(color=c, label=l) for c, l in zip(CAT_COLORS[1:], CAT_LABELS[1:])]
        fig.legend(handles=handles, loc="upper right", fontsize=7, ncol=4, frameon=False)
        fig.tight_layout(rect=(0, 0, 1, 0.92))
        self.supply_canvas.draw_idle()
        tv = self.supply_totals
        tv.delete(*tv.get_children())
        for r in sv["totals"].itertuples():
            iid = self._next_iid(tv)
            self._row_keys[(str(tv), iid)] = (r.sku_id, r.region)
            tv.insert("", "end", iid=iid, values=[f"{'基準' if r.side == 'base' else '相手'} {r.case}", V.key_text(sv, r.sku_id, r.region),
                                         r.demand, r.in_scope, r.unallocated if sv["allocation"] or r.unallocated else "—",
                                         r.on_time, r.early, r.late, r.backlog, V.fmt_pct(r.r21), V.fmt_pct(r.r41),
                                         V.fmt_pct(r.r42), r.min_supply_exact_weeks, r.cut_to_minimum_weeks])

    def _draw_factory(self):
        if not (self.cmp and self.cmp["available"]):
            return
        fv = self.cmp["factory"]
        ch = {c["label"]: c for c in fv["choices"]}.get(self.factory_sku.get(), {})
        sku, fac = ch.get("sku", self.factory_sku.get()), ch.get("factory")
        fw = fv["weekly"]
        if fac is not None and "factory" in fw.columns:
            fw = fw[fw["factory"] == fac]
        labels = fv["labels"]
        fig = self.factory_fig
        fig.clear()
        ax = fig.add_subplot(1, 1, 1)
        x = np.arange(len(labels))
        for k, (cid, color, off) in enumerate(((self.base, "#4c72b0", -0.2), (self.alt, "#dd8452", 0.2))):
            g = fw[(fw["case"] == cid) & (fw["product"] == sku)].sort_values("week_index")
            who = "◎ 基準" if k == 0 else "○ 相手"
            ax.bar(x + off, g["production_lots"], width=0.4, color=color, alpha=0.7, label=f"{who} {cid} 良品の生産")
            ax.step(x, pd.to_numeric(g["shippable_soft"], errors="coerce"), where="mid", color=color, lw=1.4,
                    label=f"{cid} 計画の上限（soft）")
            ax.step(x, pd.to_numeric(g["shippable_hard"], errors="coerce"), where="mid", color=color, lw=0.6,
                    alpha=0.35, ls="--", label=f"{cid} 物理の上限（hard、計画に使わない）")
        for w in fv["boundary_weeks"]:
            i = labels.index(w)
            ax.axvspan(i - 0.5, i + 0.5, color="#bbbbbb", alpha=0.35, lw=0)
        step = max(1, len(labels) // 14)
        ax.set_xticks(x[::step])
        ax.set_xticklabels(labels[::step], fontsize=6)
        ax.set_ylabel("lot／週", fontsize=8)
        src = "エンジンの値" if fv.get("capacity_from_engine") else "capacity_plan.csv の値（エンジンの値ではない）"
        ax.set_title(f"{self.factory_sku.get()}：工場の週別の良品の生産と計画の上限（{src}。灰色の帯 ＝ {V.EDGE_WEEKS_TEXT}）",
                     fontsize=8, loc="left")
        ax.legend(fontsize=6, ncol=3, loc="lower center")
        fig.tight_layout()
        self.factory_canvas.draw_idle()
        for tv in (self.factory_weeks, self.factory_inv, self.factory_age):
            tv.delete(*tv.get_children())
        pw = fv["planned_output_weeks"]
        if len(pw):
            sel = pw[(pw["product"] == sku) & ((pw["factory"] == fac) if fac is not None else True)]
            for r in sel.itertuples():
                who = "基準" if r.case == self.base else "相手"
                if getattr(r, "row", "全体") == "値ごと":
                    who = f"　うち {r.planned_first_week}〜{r.planned_last_week}（{r.planned_weeks} 週）"
                self.factory_weeks.insert("", "end", values=[
                    f"{who} {r.case}", r.product, r.shippable_soft_values, r.first_week_at_cap, r.last_week_at_cap,
                    r.span_weeks, r.span_weeks_in_report, r.span_weeks_outside_report, r.weeks_at_cap,
                    r.weeks_below_cap_in_report, r.weeks_below_cap])
        for r in fv["inventory_summary"].itertuples():
            if r.product == sku:
                self.factory_inv.insert("", "end", values=[r.product, f"{r.lot_weeks_base:,}", f"{r.lot_weeks_alt:,}",
                                                           r.max_base, r.max_alt, r.end_base, r.end_alt])
        for r in fv["age"].itertuples():
            if r.product == sku:
                who = "基準" if r.case == self.base else "相手"
                self.factory_age.insert("", "end", values=[f"{who} {r.case}", r.product, r.deliveries, r.fifo_age_max,
                                                           r.over_max_age])

    def _draw_money(self):
        mv = self.cmp["money"]
        fig = self.money_fig
        fig.clear()
        ax = fig.add_subplot(1, 1, 1)
        c = mv["cumulative_report"]
        x = np.arange(len(c))
        ax.plot(x, c["cum_base"] / 1e6, color="#4c72b0", label=f"◎ 基準 {self.base}")
        ax.plot(x, c["cum_alt"] / 1e6, color="#dd8452", label=f"○ 相手 {self.alt}")
        step = max(1, len(c) // 12)
        ax.set_xticks(x[::step])
        ax.set_xticklabels(list(c["week"])[::step], fontsize=6)
        ax.set_ylabel("百万円", fontsize=8)
        ax.set_title("報告期間の P0（固定費の前、消去後の連結）の累積", fontsize=8, loc="left")
        ax.legend(fontsize=7)
        fig.tight_layout()
        self.money_canvas.draw_idle()
        for period, df in (("報告期間", mv["report_by_product"]), ("全計画期間（参考）", mv["full_by_product"])):
            for r in df.itertuples():
                self.money_p0.insert("", "end", values=[period, "合計" if r.product == "*" else r.product,
                                                        V.fmt_yen(r.profit_r2_base), V.fmt_yen(r.profit_r2_alt),
                                                        V.fmt_yen(r.profit_r2_diff)])
        hv = mv["holding"]
        if hv["available"]:
            self.money_hold_title.configure(text=hv["title"] + (f"　{hv['valuation_status']}"
                                                                if hv["valuation_status"] != "評価済み" else ""))
            for r in hv["rows"]:
                fsv = lambda c: V.fmt_yen(r[c]) if r[c] != "" else ""
                self.money_hold.insert("", "end", values=[
                    r["rate_text"], r["label"], fsv("f_star_incl_warmup"), fsv("f_star_report_only"),
                    V.fmt_yen(r["dH_total"]), V.fmt_yen(r["dH_report"]), V.fmt_yen(r["dH_warmup"]),
                    V.fmt_yen(r["H_base_report"]), V.fmt_yen(r["H_base_warmup"]),
                    V.fmt_yen(r["H_alt_report"]), V.fmt_yen(r["H_alt_warmup"]), r["boundary_incl_warmup"]])
        else:
            self.money_hold_title.configure(text=f"在庫の保有費（感度。年率は仮置き）：{hv['reason']}")
        av = mv.get("after_cost") or {}
        if av.get("available"):
            self.money_ac_title.configure(text=av["title"] + f"　週額は{'・'.join(av['status'])}、採用額ではない")
            for r in av["rows"]:
                self.money_ac.insert("", "end", values=[
                    r["scenario"], r["holding_rate_text"], V.fmt_yen(r["diff"]), V.fmt_yen(r["P_after_base"]),
                    V.fmt_yen(r["P_after_alt"]), V.fmt_yen(r["weekly_amount_base"]), V.fmt_yen(r["weekly_amount_alt"]),
                    V.fmt_yen(r["raise_cost_base"]), V.fmt_yen(r["raise_cost_alt"]), V.fmt_yen(r["H_total_base"]),
                    V.fmt_yen(r["H_total_alt"])])
        elif av.get("shown"):
            self.money_ac_title.configure(text=f"{av['title']}：{av['reason']}")
        if mv["hidden"]:
            self.money_fc.insert("", "end", values=[f"費用の前提が変わった：{V.RECOMPARE}"] + [""] * 20)
            return
        if mv["no_fixed_cost_table"] and not mv["fixed_cost"]:
            self.money_fc.insert("", "end", values=["（費用の前提なし：採算の順位は保留）"] + [""] * 20)
        for r in mv["fixed_cost"]:
            fs = r.get("f_star_per_week", "")
            paid = lambda s: f"{r.get(f'paid_start_{s}', '')}〜{r.get(f'paid_end_{s}', '')}" if r.get(f"paid_start_{s}") else ""
            self.money_fc.insert("", "end", values=[
                r["label"], V.fmt_yen(r.get("delta_P0", "")), r.get("delta_W", ""), V.fmt_yen(fs) if fs != "" else "",
                r.get("boundary_assumption", ""), r.get("valuation_status", ""),
                paid("base"), r.get("W_base", ""), r.get("made_at_cap_base", ""), r.get("unused_base", ""),
                paid("alt"), r.get("W_alt", ""), r.get("made_at_cap_alt", ""), r.get("unused_alt", ""),
                r.get("weekly_amount_base", ""), r.get("weekly_amount_alt", ""),
                V.fmt_yen(r.get("cost_base", "")), V.fmt_yen(r.get("cost_alt", "")),
                V.fmt_yen(r.get("P_after_base", "")), V.fmt_yen(r.get("P_after_alt", "")),
                V.fmt_yen(r.get("delta_P_after", ""))], tags=("total",) if r.get("cost_item") == "合計" else ())
        self.money_fc.tag_configure("total", background="#eef3fb")

    # ── ④ ─────────────────────────────────────────────────────────────
    def _show_notes(self):
        self._set_text(self.notes, "\n".join("・" + n for n in V.notes(self.ws, self.base, self.alt, self.cmp))
                       if self.ws else "")

    # ── 財務層 第 1 段：資金 ───────────────────────────────────────────────
    CASH_DETAIL_COLS = ["種類", "費目", "取引の週", "件数", "最初の決済週", "最後の決済週", "資金"]

    def _build_cash_tab(self):
        sc, area = self._scroll_area(self.tab_cash)
        self.cash_scroll = sc
        bar = ttk.Frame(area)
        bar.pack(fill="x")
        self.cash_label = ttk.Label(bar, text="", foreground="#245", wraplength=620, justify="left")
        self.cash_label.pack(side="left", anchor="w")
        ttk.Button(bar, text="4 案以上を重ねる…", command=self._dlg_cash_many).pack(side="right", padx=2)
        self.cash_msg = ttk.Label(area, text="", foreground="#a33", wraplength=740, justify="left")
        self.cash_msg.pack(fill="x", anchor="w")
        self.cash_unconfirmed = tk.Label(area, text="", foreground="#8a4b00", background="#fff4d6", wraplength=740,
                                         justify="left", anchor="w")      # 直し その 1、F2（空のときは隠す）
        self.cash_fig = Figure(figsize=(9, 3.6), dpi=90)
        self.cash_canvas = FigureCanvasTkAgg(self.cash_fig, area)
        self.cash_canvas.get_tk_widget().configure(height=320)
        self.cash_canvas.get_tk_widget().pack(fill="x")
        ttk.Label(area, text="比較表（道具 tools/finance_cash.py の fin_summary.csv と同じ値）", foreground="#335").pack(
            anchor="w", padx=4)
        self.cash_table = self._table(area, ["指標"], height=len(O_TABLE_ROWS()) + 1)
        ttk.Label(area, text="谷の週（行を選ぶと、計算の開始からその週の週末までの決済の内訳を下に出す）",
                  foreground="#335").pack(anchor="w", padx=4)
        self.cash_trough = self._table(area, ["案", "谷", "週", "累積 CF", "残高"], height=6)
        self.cash_trough.column("谷", width=230)
        self.cash_trough.bind("<<TreeviewSelect>>", lambda _e: self._on_cash_trough())
        self.cash_detail_label = ttk.Label(area, text="", foreground="#245", wraplength=740, justify="left")
        self.cash_detail_label.pack(fill="x", anchor="w")
        self.cash_detail = self._table(area, self.CASH_DETAIL_COLS, height=10)
        self.cash_text = tk.Text(area, height=18, wrap="char", font=("Yu Gothic UI", 9))
        self.cash_text.pack(fill="x")

    def _cash_ids(self) -> List[str]:
        return [x for x in (self.base, self.alt, self.cash_third) if x]

    def _on_tab_changed(self):
        if self.nb.select() == str(self.tab_cash):
            self._show_cash()

    def _clear_cash(self, label: str = "", msg: str = ""):
        for tv in (self.cash_table, self.cash_trough, self.cash_detail):
            tv.delete(*tv.get_children())
        self.cash_fig.clear()
        self.cash_canvas.draw_idle()
        self.cash_label.configure(text=label)
        self.cash_msg.configure(text=msg)
        self.cash_detail_label.configure(text="")
        self.cash_unconfirmed.configure(text="")
        self.cash_unconfirmed.pack_forget()
        self._set_text(self.cash_text, "")

    def _show_cash(self):
        """Compute the cash section (in the background) when the tab is shown; a result for the same inputs is
        reused (nothing is computed when the tab is not shown)."""
        if not self.ws:
            return
        ids = self._cash_ids()
        if not self.base:
            self._cash_res = None
            self._clear_cash("基準 ◎ を選ぶと、資金を出す（○ と ＋ の案を重ねる）")
            return
        if self.nb.select() != str(self.tab_cash) and self._cash_job is None:
            if self._cash_res is None or self._cash_res.get("ids") != ids:
                self._clear_cash("（資金のタブを開くと計算する）")
            return
        key = V.cash_key(self.ws, ids)
        if self._cash_res is not None and self._cash_res.get("key") == key:
            self._draw_cash()
            return
        self.start_cash(ids)

    def start_cash(self, ids: List[str]) -> None:
        if self._cash_job is not None:
            self._cash_job["again"] = True
            return
        self._clear_cash(f"資金を計算している：{' ・ '.join(ids)}（数秒〜十数秒）")
        job = {"ids": list(ids), "again": False}
        self._cash_job = job
        ws = self.ws

        def target():
            try:
                res = V.cash_comparison(ws, ids)
                res["ids"] = list(ids)
                self._cash_q.put({"ok": True, "res": res})
            except Exception as e:      # noqa: BLE001 -- a message on the screen, not a crash
                self._cash_q.put({"ok": False, "message": f"{type(e).__name__}: {e}", "ids": list(ids)})
        threading.Thread(target=target, daemon=True).start()
        self.after(POLL_MS, self._poll_cash)

    def _poll_cash(self):
        try:
            e = self._cash_q.get_nowait()
        except queue.Empty:
            self.after(POLL_MS, self._poll_cash)
            return
        job, self._cash_job = self._cash_job, None
        if e["ok"]:
            self._cash_res = e["res"]
            self._draw_cash()
        else:
            self._cash_res = None
            self._clear_cash("", f"資金を計算できなかった：{e['message']}")
        if job and (job["again"] or job["ids"] != self._cash_ids()):
            self._show_cash()

    def wait_cash(self, timeout: float = 300.0) -> None:
        """For checks: let the cash calculation finish and the screen draw it."""
        import time
        t0 = time.time()
        while self._cash_job is not None and time.time() - t0 < timeout:
            self.update()
            time.sleep(0.1)
        self.update()

    def _draw_cash(self):
        from wom.finance import overlay as O
        res = self._cash_res
        self._clear_cash()
        ids = res["ids"]
        marks = {ids[0]: "◎"}
        if len(ids) > 1:
            marks[ids[1]] = "○"
        if len(ids) > 2:
            marks[ids[2]] = V.CASH_THIRD_MARK
        self.cash_label.configure(text="重ねた案：" + "　".join(f"{marks[c]} {c}" for c in ids)
                                       + f"\n出力（道具と同じファイル）：{res['dir']}")
        msgs = list(res["overlay_reasons"])
        msgs += [f"{r['case']}：計算しない — " + " / ".join(r["reasons"]) for r in res["results"] if not r["computed"]]
        if not res["checks"]["ok"] and not msgs:
            msgs.append("照合が通らない（fin_checks.json を見る）。数字をそのまま使わない")
        self.cash_msg.configure(text="\n".join(msgs))
        un = V.cash_unconfirmed(res)
        if un:
            self.cash_unconfirmed.configure(text="⚠ まだ確認していない値（既定）── ② の「資金の前提…」で入れると消える\n"
                                                 + "\n".join("・" + x for x in un))
            self.cash_unconfirmed.pack(fill="x", anchor="w", after=self.cash_msg, pady=2)
        names = {c: f"{marks[c]} {c} {next(r['name'] for r in res['results'] if r['case'] == c)}" for c in ids}
        self.cash_plotted = O.draw(self.cash_fig, res, legend_names=names)   # {case: (weeks, values)} as drawn
        self.cash_canvas.draw_idle()
        tb = V.cash_table(res)
        cols = list(tb.columns)
        tv = self.cash_table
        tv.configure(columns=cols)
        for i, c in enumerate(cols):
            tv.heading(c, text=c)
            tv.column(c, width=360 if i == 0 else 200, anchor="w" if i == 0 else "e", stretch=False)
        for row in tb.itertuples(index=False):
            tv.insert("", "end", values=list(row))
        self._cash_troughs = V.cash_troughs(res)
        for i, t in enumerate(self._cash_troughs):
            self.cash_trough.insert("", "end", iid=str(i), values=[
                f"{marks[t['case']]} {t['case']}", t["what"], t["week"], V.fmt_yen(t["cum_cf"]), V.fmt_yen(t["balance"])])
        self._set_text(self.cash_text, "\n".join(V.cash_notes(res)))

    def _on_cash_trough(self):
        sel = self.cash_trough.selection()
        if sel:
            t = self._cash_troughs[int(sel[0])]
            self.select_cash_trough(t["case"], t["week"])

    def select_cash_trough(self, case: str, week: str) -> dict:
        """The settlements of `case` up to `week` (the same as choosing its row in the trough table)."""
        d = V.cash_trough_detail(self._cash_res, case, week)
        tv = self.cash_detail
        tv.delete(*tv.get_children())
        for r in d["table"].itertuples(index=False):
            tv.insert("", "end", values=[r.種類, r.費目, r.取引の週, f"{r.件数:,}", r.最初の決済週, r.最後の決済週,
                                         V.fmt_yen(r.資金)])
        tv.insert("", "end", values=["計", "", "", f"{int(d['table'].件数.sum()):,}", "", "", V.fmt_yen(d["total"])])
        self.cash_detail_label.configure(text=(
            f"{case}：計算の開始から {week} の週末までの決済（lot {d['lots']:,}）。合計 {V.fmt_yen(d['total'])} 円 ＝ "
            f"その週の累積 CF {V.fmt_yen(d['cum_cf'])} 円" + ("" if d["ok"] else "　※ 一致しない（照合を見る）")))
        return d

    def do_cash_third(self) -> A.Result:
        """① 資金に重ねる ＋：the selected case is drawn in the cash section as the 3rd case (again: taken out)."""
        n = self._need_selected()
        if n:
            return n
        cid = self.selected
        if cid in (self.base, self.alt):
            return self._report(A.Result(False, f"{cid} は基準 ◎ か相手 ○ です。資金に重ねる ＋ には、それ以外の案を選ぶ"),
                                refresh=False)
        if self.cash_third == cid:
            self.cash_third = None
            msg = f"{cid} を資金の重ねから外した"
        else:
            self.cash_third = cid
            msg = f"{cid} を資金の区画に重ねる（＋）。他の区画は ◎ と ○ の 2 案のまま"
        self._fill_case_table()
        self.tree.selection_set(cid)
        self._show_cash()
        return self._report(A.Result(True, msg), refresh=False)

    def do_set_finance_params(self, values: dict, all_cases: bool = True) -> A.Result:
        """② 資金の前提：values {key: {value, nature, source, reason}}. The common premises always go to every case of
        the workspace (the cases drawn together need the same); the lags go to the selected case, or to every case."""
        n = self._need_selected()
        if n:
            return n
        common = {k for k, _l in A.FINANCE_COMMON}
        ids = [r["id"] for r in self.table["rows"]]
        cv = {k: v for k, v in values.items() if k in common}
        lv = {k: v for k, v in values.items() if k not in common}
        r = A.Result(True, "", {"changed": []})
        if cv:
            r = A.set_finance_params(self.ws, ids, cv)
        if r.ok and lv:
            r2 = A.set_finance_params(self.ws, ids if all_cases else [self.selected], lv)
            r = A.Result(r2.ok, " ／ ".join(x for x in (r.message, r2.message) if x), r2.data)
        return self._report(r)

    def do_set_payment_week(self, cost_item: str, week: str) -> A.Result:
        return self._need_selected() or self._report(A.set_payment_week(self.ws, self.selected, cost_item, week))

    def do_cash_many(self, ids: List[str]) -> A.Result:
        """4 案以上を重ねる：the tool's outputs (fin_cash_overlay.png and the tables) for the cases, written to the
        workspace's finance/ folder. The figure is shown in its own window."""
        if len(ids) < 1:
            return self._report(A.Result(False, "案を選ぶ（最初が基準）"), refresh=False)
        try:
            res = V.cash_comparison(self.ws, ids)
        except Exception as e:      # noqa: BLE001
            return self._report(A.Result(False, f"{type(e).__name__}: {e}"), refresh=False)
        png = os.path.join(res["dir"], "fin_cash_overlay.png")
        why = [f"{r['case']}：{' / '.join(r['reasons'])}" for r in res["results"] if not r["computed"]]
        return self._report(A.Result(True, f"{len(ids)} 案を重ねた図：{png}" + (f"（計算しない案：{'; '.join(why)}）"
                                                                               if why else ""),
                                     {"png": png, "res": res}), refresh=False)

    def _dlg_cash_many(self):
        if not self.ws:
            return
        d = self._dialog("4 案以上を重ねる（道具の図。最初に選んだ案が基準）")
        ttk.Label(d, text="重ねる案を選ぶ（上から順。済みの案だけ計算する）").grid(row=0, column=0, sticky="w", padx=6, pady=4)
        lb = tk.Listbox(d, selectmode="multiple", height=12, width=50, exportselection=False)
        rows = self.table["rows"]
        for r in rows:
            lb.insert("end", f"{r['id']}  {r['cells'][1] if len(r['cells']) > 1 else ''}  （{r['state']}）")
        for i, r in enumerate(rows):
            if r["id"] in self._cash_ids():
                lb.selection_set(i)
        lb.grid(row=1, column=0, padx=6)
        msg = ttk.Label(d, text="", foreground="#245", wraplength=420)
        msg.grid(row=3, column=0, sticky="w", padx=6)

        def ok():
            ids = [rows[i]["id"] for i in lb.curselection()]
            base = [x for x in ids if x == self.base]
            ids = base + [x for x in ids if x != self.base]
            r = self.do_cash_many(ids)
            msg.configure(text=r.message, foreground="#245" if r.ok else "#b22")
            if r.ok:
                self._show_png(r.data["png"])
        ttk.Button(d, text="重ねる", command=ok).grid(row=2, column=0, sticky="e", padx=6, pady=4)

    def _show_png(self, png: str):
        w = tk.Toplevel(self)
        w.title(os.path.basename(os.path.dirname(png)))
        img = tk.PhotoImage(file=png)
        lab = ttk.Label(w, image=img)
        lab.image = img
        lab.pack()
        ttk.Label(w, text=png, foreground="#245").pack(anchor="w")

    def _dlg_cash_params(self):
        if self._need_selected():
            return
        from wom.finance.params import key_label
        d = self._dialog(f"資金の前提（{self.selected}）：資金の区画だけが読む。実行し直さない")
        cur = {r["key"]: r for r in C.read_finance_params(self.ws, self.selected)}
        keys = [k for k, _l in A.FINANCE_COMMON]
        need = V.cash_needed_keys(self.ws, self.selected)
        keys += [k for k in need if k not in keys] + [k for k in cur if k not in keys and k not in need]
        ttk.Label(d, text="期首資金〜評価期間の終わりは、重ねる案で同じにするため、作業のすべての案に書く。"
                          "総資金枠は、この事業に使える、期首資金を含む総額（期首資金より小さいと判定しない）。"
                          "ラグは週数（0 週も仮定として 0 と書く。空欄は未設定 ＝ その案の資金は計算しない）。",
                  wraplength=640, foreground="#335").grid(row=0, column=0, columnspan=5, sticky="w", padx=6, pady=4)
        for j, h in enumerate(["項目", "値", "値の性質", "出典", "理由"]):
            ttk.Label(d, text=h).grid(row=1, column=j, sticky="w", padx=3)
        ents = {}
        for i, k in enumerate(keys, start=2):
            r = cur.get(k, {})
            ttk.Label(d, text=key_label(k) + ("" if k in cur else "（未入力）")).grid(row=i, column=0, sticky="w", padx=3)
            ev = ttk.Entry(d, width=14)
            ev.insert(0, r.get("value", ""))
            ev.grid(row=i, column=1, padx=2, pady=1)
            nv = ttk.Combobox(d, values=A.FINANCE_NATURES, width=6, state="readonly")
            nv.set(r.get("nature", ""))
            nv.grid(row=i, column=2, padx=2)
            sv = ttk.Entry(d, width=22)
            sv.insert(0, r.get("source", ""))
            sv.grid(row=i, column=3, padx=2)
            rv = ttk.Entry(d, width=30)
            rv.insert(0, r.get("reason", ""))
            rv.grid(row=i, column=4, padx=2)
            ents[k] = (ev, nv, sv, rv)
        allv = tk.BooleanVar(value=True)
        n = len(keys) + 2
        ttk.Checkbutton(d, text="ラグも作業のすべての案に書く", variable=allv).grid(row=n, column=0, columnspan=2, sticky="w",
                                                                         padx=3)
        msg = ttk.Label(d, text="", foreground="#b22", wraplength=640)
        msg.grid(row=n + 2, column=0, columnspan=5, sticky="w", padx=6)

        def ok():
            vals = {}
            for k, (ev, nv, sv, rv) in ents.items():
                v, nat = ev.get().strip(), nv.get().strip()
                if k not in cur and not v and not nat:
                    continue                     # left blank: stays 未入力
                if k in cur and not v and k != "credit_line" and not nat:
                    vals[k] = {"remove": True}
                    continue
                vals[k] = {"value": v, "nature": nat, "source": sv.get(), "reason": rv.get()}
            r = self.do_set_finance_params(vals, all_cases=allv.get())
            if r.ok:
                d.destroy()
            else:
                msg.configure(text=r.message)
        ttk.Button(d, text="書く", command=ok).grid(row=n + 1, column=4, sticky="e", padx=6, pady=4)

    def _dlg_payment_week(self):
        if self._need_selected():
            return
        rows = A.payment_week_rows(self.ws, self.selected)
        d = self._dialog(f"支払週（{self.selected}）：費用の行の総額を一度に払う週。空欄 ＝ 未設定（その案の資金は計算しない）")
        if not rows:
            ttk.Label(d, text="この案には費用の行がありません").grid(row=0, column=0, padx=8, pady=8)
            return
        for j, h in enumerate(["費目", "発生（損益）", "週額", "総額", "支払週"]):
            ttk.Label(d, text=h).grid(row=0, column=j, sticky="w", padx=3)
        ents = {}
        for i, r in enumerate(rows, start=1):
            ttk.Label(d, text=r["label"]).grid(row=i, column=0, sticky="w", padx=3)
            ttk.Label(d, text=f"{r['accrual']}（{r['weeks']} 週）").grid(row=i, column=1, sticky="w", padx=3)
            ttk.Label(d, text=f"{r['weekly_amount']} {r['currency']}").grid(row=i, column=2, sticky="e", padx=3)
            ttk.Label(d, text=V.fmt_yen(r["total"]) if r["total"] is not None else "—").grid(row=i, column=3,
                                                                                         sticky="e", padx=3)
            e = ttk.Entry(d, width=10)
            e.insert(0, r.get("payment_week", ""))
            e.grid(row=i, column=4, padx=3, pady=1)
            ents[r["cost_item"]] = (e, r.get("payment_week", ""))
        msg = ttk.Label(d, text="", foreground="#b22", wraplength=560)
        msg.grid(row=len(rows) + 2, column=0, columnspan=5, sticky="w", padx=6)

        def ok():
            for item, (e, before) in ents.items():
                if e.get().strip() != before:
                    r = self.do_set_payment_week(item, e.get())
                    if not r.ok:
                        msg.configure(text=r.message)
                        return
            d.destroy()
        ttk.Button(d, text="書く", command=ok).grid(row=len(rows) + 1, column=4, sticky="e", padx=6, pady=4)

    # ── 操作（ボタンとダイアログはこれを呼ぶ。テストもこれを呼ぶ） ─────────────────
    def _report(self, r: A.Result, refresh: bool = True) -> A.Result:
        self.op_msg.configure(text=r.message, foreground="#245" if r.ok else "#b22")
        if refresh and r.ok:
            self.reopen()
        return r

    def _need_selected(self) -> Optional[A.Result]:
        if not self.selected:
            return self._report(A.Result(False, "案が選ばれていない。① で案を選ぶ"), refresh=False)
        return None

    def do_copy(self, name: str) -> A.Result:
        n = self._need_selected()
        if n:
            return n
        r = A.copy(self.ws, self.selected, name)
        if r.ok:
            self.selected = r.data["id"]
        return self._report(r)

    def do_set_launch_week(self, sku: str, region: str, week: str) -> A.Result:
        return self._need_selected() or self._report(A.set_launch_week(self.ws, self.selected, sku, region, week))

    def do_preview_demand(self, sku: str, region: str, values: dict) -> A.Result:
        """到達点 5: the demand change before anything is written (shown in the dialog, not the message bar)."""
        n = self._need_selected()
        return n or A.preview_demand(self.ws, self.selected, sku, region, values)

    def do_set_demand_hypothesis(self, sku: str, region: str, values: dict) -> A.Result:
        return self._need_selected() or self._report(
            A.set_demand_hypothesis(self.ws, self.selected, sku, region, values))

    def do_set_planned_output(self, sku: str, node: Optional[str], value: str, from_week: str = "",
                              to_week: str = "") -> A.Result:
        return self._need_selected() or self._report(
            A.set_planned_output(self.ws, self.selected, sku, node, value, from_week, to_week))

    def do_set_shifts(self, sku: str, node: str, value: str, from_week: str = "", to_week: str = "") -> A.Result:
        return self._need_selected() or self._report(
            A.set_shifts(self.ws, self.selected, sku, node, value, from_week, to_week))

    def do_set_policy(self, **kw) -> A.Result:
        return self._need_selected() or self._report(A.set_policy(self.ws, self.selected, **kw))

    def do_set_fixed_cost(self, rows: List[dict]) -> A.Result:
        return self._need_selected() or self._report(A.set_fixed_cost(self.ws, self.selected, rows))

    def do_apply_raise_weeks(self, candidate: dict, entity: str, currency: str) -> A.Result:
        return self._need_selected() or self._report(
            A.apply_raise_weeks(self.ws, self.selected, candidate, entity, currency))

    def do_run(self) -> A.Result:
        n = self._need_selected()
        if n:
            return n
        gc.collect()   # Tk images no longer used are freed here, not later from the background thread
        r = self.worker.start_run(self.ws, self.selected)
        self._report(r, refresh=False)
        if r.ok:
            self._busy(True)
            self.after(POLL_MS, self._poll)
        return r

    def do_compare(self) -> A.Result:
        gc.collect()   # Tk images no longer used are freed here, not later from the background thread
        r = self.worker.start_compare(self.ws, self.base, self.alt)
        self._report(r, refresh=False)
        if r.ok:
            self._busy(True)
            self.after(POLL_MS, self._poll)
        return r

    def _busy(self, on: bool):
        for w in self._write_buttons:
            w.state(["disabled"] if on else ["!disabled"])

    def _poll(self):
        last = None
        for e in self.worker.poll():
            last = e
            if e["kind"] == "progress" and e.get("event") in ("start", "end"):
                self.progress.configure(text=f"{e['label'] if 'label' in e else ''}：{e.get('index')}/{e.get('total')} 段目"
                                             f"{'' if e['event'] == 'start' else ' 済み'}（{e.get('elapsed', 0):.0f} 秒）")
            elif e["kind"] == "start":
                self.progress.configure(text=e["message"])
            elif e["kind"] in ("done", "error"):
                self.progress.configure(text="")
                self._busy(False)
                self.reopen()
                if e["kind"] == "done" and e["job"] == "compare":
                    self.nb.select(self.tab_summary)
                self._report(A.Result(e["kind"] == "done", e["message"]), refresh=False)
        if self.worker.busy or (last and last["kind"] not in ("done", "error")) or not self.worker.q.empty():
            self.after(POLL_MS, self._poll)

    def wait_idle(self, timeout: float = 600.0) -> None:
        """For checks: let the background job finish and the screen read its events."""
        import time
        t0 = time.time()
        while (self.worker.busy or not self.worker.q.empty()) and time.time() - t0 < timeout:
            self.update()
            time.sleep(0.1)
        self._poll()
        self.update()

    def _on_close(self):
        if self.worker.busy:
            if not messagebox.askyesno("実行中", "案の実行（または比較）が動いています。閉じますか？\n"
                                       "閉じると、その案に「実行中」の記録が残ります（直し方は ④ に出ます）。"):
                return
        self.master.destroy()

    # ── ダイアログ ────────────────────────────────────────────────────
    def _dialog(self, title: str) -> tk.Toplevel:
        d = tk.Toplevel(self)
        d.title(title)
        d.transient(self.master)
        return d

    def _dlg_copy(self):
        if self._need_selected():
            return
        d = self._dialog(f"{self.selected} を複製する")
        ttk.Label(d, text="新しい案の名前").grid(row=0, column=0, padx=6, pady=6)
        e = ttk.Entry(d, width=30)
        e.grid(row=0, column=1, padx=6)
        ttk.Button(d, text="複製", command=lambda: (self.do_copy(e.get()).ok and d.destroy())).grid(row=1, column=1, pady=6)

    HYP_FIELDS = (("launch_week", "投入週（例 2028-W01）", 12), ("steady_lots_per_week", "定常の lot／週", 8),
                  ("ramp_weeks", "立ち上がりの週数", 8), ("ramp_ratio", "立ち上がりの倍率", 8),
                  ("basis_note", "根拠の文", 60), ("promotion_note", "販促のメモ", 60))
    HYP_KEY = {"launch_week": "launch_week", "steady_lots_per_week": "steady", "ramp_weeks": "ramp_weeks",
               "ramp_ratio": "ramp_ratio", "basis_note": "basis_note", "promotion_note": "promotion_note"}

    def _dlg_hypothesis(self):
        """到達点 5 B: the product x market table; choose a cell, change the hypothesis, see the demand change
        before writing (nothing is written until 変える)."""
        if self._need_selected():
            return
        try:
            if C.demand_source(self.ws, self.selected) == C.SRC_MEASURE_LOG:   # 段 D3
                return self._report(A.Result(False, A.MEASURE_ONLY), refresh=False)
        except C.CaseError as e:
            return self._report(A.Result(False, str(e)), refresh=False)
        m = V.entry_matrix(self.ws, self.selected)
        if not m["cells"]:
            return self._report(A.Result(False, "この案には投入の表（market_entry_plan.csv）が無い"), refresh=False)
        d = self._dialog(f"{self.selected}：需要の仮説を変える（製品 × 市場の表からセルを選ぶ）")
        tv = ttk.Treeview(d, columns=["product"] + m["markets"], show="headings", height=max(2, len(m["products"])),
                          selectmode="none")
        tv.heading("product", text="製品 ＼ 市場")
        tv.column("product", width=110, anchor="w")
        for mk in m["markets"]:
            tv.heading(mk, text=mk)
            tv.column(mk, width=170, anchor="w")
        for p in m["products"]:
            tv.insert("", "end", iid=p, values=[p] + [m["cells"].get((p, mk), {}).get("text", "—") for mk in m["markets"]])
        tv.grid(row=0, column=0, columnspan=3, padx=6, pady=6, sticky="we")
        sel = tk.StringVar(value="（セルを選ぶ）")
        ttk.Label(d, textvariable=sel).grid(row=1, column=0, columnspan=3, sticky="w", padx=6)
        ents = {}
        for i, (col, label, width) in enumerate(self.HYP_FIELDS):
            ttk.Label(d, text=label).grid(row=2 + i, column=0, sticky="w", padx=6, pady=2)
            e = ttk.Entry(d, width=width)
            e.grid(row=2 + i, column=1, columnspan=2, sticky="w", padx=6)
            ents[col] = e
        pv = tk.StringVar(value="")
        ttk.Label(d, textvariable=pv, wraplength=760, foreground="#1f4e79").grid(
            row=2 + len(self.HYP_FIELDS), column=0, columnspan=3, sticky="w", padx=6, pady=4)
        state = {"key": None}

        def choose(event):
            item, colid = tv.identify_row(event.y), tv.identify_column(event.x)
            ci = int(colid.replace("#", "") or 0) - 1
            if not item or ci < 1:
                return
            k = (item, m["markets"][ci - 1])
            if k not in m["cells"]:
                return
            state["key"] = k
            sel.set(f"選んだ鍵：{k[0]}:{k[1]}")
            for col, e in ents.items():
                e.delete(0, "end")
                e.insert(0, m["cells"][k].get(col, ""))
            pv.set("")
        tv.bind("<Button-1>", choose)
        self._hyp_dialog = {"dialog": d, "tree": tv, "entries": ents, "preview": pv, "state": state,
                            "matrix": m, "choose": choose}

        def values():
            k = state["key"]
            cur = m["cells"][k]
            return {self.HYP_KEY[c]: e.get().strip() for c, e in ents.items() if e.get().strip() != (cur.get(c) or "")}

        def preview():
            if not state["key"]:
                return pv.set("セルを選ぶ")
            r = self.do_preview_demand(*state["key"], values())
            pv.set(r.message)
            return r

        def ok():
            if not state["key"]:
                return self._report(A.Result(False, "製品 × 市場のセルを選ぶ"), refresh=False)
            if self.do_set_demand_hypothesis(*state["key"], values()).ok:
                d.destroy()
        self._hyp_dialog.update({"values": values, "preview_fn": preview, "ok": ok})
        for col in ("launch_week", "steady_lots_per_week", "ramp_weeks", "ramp_ratio"):   # the change as you type
            ents[col].bind("<KeyRelease>", lambda _e: preview() if state["key"] else None)
        b = ttk.Frame(d)
        b.grid(row=3 + len(self.HYP_FIELDS), column=0, columnspan=3, sticky="e", padx=6, pady=6)
        ttk.Button(b, text="需要の差を見る（書かない）", command=preview).pack(side="left", padx=4)
        ttk.Button(b, text="変える", command=ok).pack(side="left", padx=4)

    # ── 施策の記録の案（需要計画 段 D3） ─────────────────────────────────────────
    MEASURE_KIND_LABEL = {"channel_launch": "開店（販路の販売開始）", "launch_ramp": "立ち上がり",
                          "steady_level": "定常需要の変更", "channel_shift": "販路の移動",
                          "promo_uplift": "販促", "promo_rebound": "販促後の反動減"}
    MEASURE_MODE_TEXT = {"fixed": "変えない（行の追加・削除と同じく、この画面では変えない）", "unused": "この施策では使わない"}
    PREVIEW_AGAIN = "入力が変わりました。保存の前に、もう一度「需要の差を見る（書かない）」を押してください"

    def _sync_measure_buttons(self, source: Optional[str]) -> None:
        for w in self._measure_buttons:
            if source == C.SRC_MEASURE_LOG:
                w.grid()
            else:
                w.grid_remove()

    def do_preview_measure(self, changes: dict, linked: Optional[List[str]] = None) -> A.Result:
        """段 D3: the demand difference of a change of measure values, in a temporary copy (nothing of the case is
        written). Shown in the dialog, not the message bar."""
        n = self._need_selected()
        return n or A.preview_measure_change(self.ws, self.selected, changes, linked)

    def do_save_measure(self, changes: dict, token: Optional[str]) -> A.Result:
        return self._need_selected() or self._report(A.save_measure_change(self.ws, self.selected, changes, token))

    def _measure_dialog_tail(self, d, row: int, get_changes, handle: dict, preview_call=None, save_call=None):
        """The preview text, the two buttons, and the preview's validity (a new input makes it invalid).
        preview_call(changes, linked) / save_call(changes, token): default the D3 measure-value change."""
        preview_call = preview_call or self.do_preview_measure
        save_call = save_call or self.do_save_measure
        pv = tk.StringVar(value="")
        ttk.Label(d, textvariable=pv, wraplength=820, foreground="#1f4e79", justify="left").grid(
            row=row, column=0, columnspan=4, sticky="w", padx=6, pady=4)
        state = {"token": None}

        def invalidate(*_a):
            if state["token"]:
                state["token"] = None
                pv.set(self.PREVIEW_AGAIN)

        def preview():
            c = get_changes()
            if not c.ok:
                state["token"] = None
                pv.set(c.message)
                return c
            r = preview_call(c.data["changes"], c.data.get("linked"))
            state["token"] = r.data.get("token") if r.ok else None
            pv.set(r.message)
            return r

        def ok():
            c = get_changes()
            if not c.ok:
                pv.set(c.message)
                return self._report(c, refresh=False)
            r = save_call(c.data["changes"], state["token"])
            if r.ok:
                d.destroy()
            else:
                pv.set(r.message)
            return r
        b = ttk.Frame(d)
        b.grid(row=row + 1, column=0, columnspan=4, sticky="e", padx=6, pady=6)
        ttk.Button(b, text="需要の差を見る（書かない）", command=preview).pack(side="left", padx=4)
        ttk.Button(b, text="変える", command=ok).pack(side="left", padx=4)
        ttk.Button(b, text="取消", command=d.destroy).pack(side="left", padx=4)
        handle.update({"dialog": d, "preview": pv, "state": state, "preview_fn": preview, "ok": ok,
                       "invalidate": invalidate, "changes": get_changes})
        return invalidate

    def _dlg_measure_launch(self):
        """段 D3 「開店週…」: choose one or more products x markets; the open week of each (channel_launch and the
        launch_ramp of the same product x market) changes in one change with one version."""
        if self._need_selected():
            return
        lt = A.launch_targets(self.ws, self.selected)
        if not lt.ok:
            return self._report(lt, refresh=False)
        tg = lt.data["targets"]
        d = self._dialog(f"{self.selected}：開店週を変える（施策の記録）")
        ttk.Label(d, text="対象の製品 × 販路（複数選べる：Ctrl・Shift を押しながらクリック）").grid(
            row=0, column=0, columnspan=4, sticky="w", padx=6, pady=(6, 2))
        cols = ("sku", "region", "week", "version", "rows")
        tv = ttk.Treeview(d, columns=cols, show="headings", height=min(10, max(3, len(tg))), selectmode="extended")
        for c, t, w in zip(cols, ("製品", "販路", "今の開店週", "版", "変わる行"), (110, 130, 100, 50, 220)):
            tv.heading(c, text=t)
            tv.column(c, width=w, anchor="w")
        for t in tg:
            tv.insert("", "end", iid=f"{t['sku_id']}|{t['region']}",
                      values=[t["sku_id"], t["region"], t["week"], t["version"], "・".join(t["rows"])])
        tv.grid(row=1, column=0, columnspan=4, padx=6, pady=2, sticky="we")
        ttk.Label(d, text="新しい開店週（週。例 2027-W27）").grid(row=2, column=0, sticky="w", padx=6, pady=4)
        e = ttk.Entry(d, width=12)
        e.grid(row=2, column=1, sticky="w", padx=6)
        ttk.Label(d, text="開店（channel_launch）と立ち上がり（launch_ramp）の開始週が、同じ操作で変わります。"
                          "版は、保存したときに一度だけ上がります", foreground="#555").grid(
            row=3, column=0, columnspan=4, sticky="w", padx=6)

        def get_changes():
            return A.launch_week_changes(self.ws, self.selected, [tuple(i.split("|")) for i in tv.selection()], e.get())
        h = {"tree": tv, "entry": e}
        inv = self._measure_dialog_tail(d, 4, get_changes, h)
        tv.bind("<<TreeviewSelect>>", inv)
        e.bind("<KeyRelease>", inv)
        self._mlaunch_dialog = h

    def _measure_summary(self, r: dict) -> str:
        return "・".join(f"{f['label']} {f['value']}" + (f" {f['unit']}" if f["unit"] and f["unit"] != "販路名"
                                                         and f["col"] not in ("start_week", "end_week") else "")
                        for f in r["fields"] if f["mode"] != "unused" and f["value"] != "")

    def _dlg_measure_values(self):
        """段 D3 「施策の値…」: choose a measure row; its editable fields (meaning and unit) change; the rows that
        must change with it (launch_ramp, promo_rebound) change in the same operation."""
        if self._need_selected():
            return
        mr = A.measure_rows(self.ws, self.selected)
        if not mr.ok:
            return self._report(mr, refresh=False)
        rows = mr.data["rows"]
        d = self._dialog(f"{self.selected}：施策の値を変える（施策の記録）")
        cols = ("mid", "version", "kind", "sku", "region", "values")
        tv = ttk.Treeview(d, columns=cols, show="headings", height=min(12, max(4, len(rows))), selectmode="browse")
        for c, t, w in zip(cols, ("施策", "版", "種類", "製品", "販路", "値"), (100, 40, 170, 90, 120, 320)):
            tv.heading(c, text=t)
            tv.column(c, width=w, anchor="w")
        for r in rows:
            tv.insert("", "end", iid=r["measure_id"], values=[r["measure_id"], r["version"],
                      self.MEASURE_KIND_LABEL.get(r["kind"], r["kind"]), r["sku_id"], r["region"], self._measure_summary(r)])
        tv.grid(row=0, column=0, columnspan=4, padx=6, pady=6, sticky="we")
        area = ttk.Frame(d)
        area.grid(row=1, column=0, columnspan=4, sticky="we", padx=6)
        h = {"tree": tv, "entries": {}, "fixed": {}, "row": None}

        def build(_e=None):
            sel = tv.selection()
            if not sel or sel[0] == h["row"]:
                return
            for w in area.winfo_children():
                w.destroy()
            tv.see(sel[0])
            r = next(x for x in rows if x["measure_id"] == sel[0])
            h.update(row=r["measure_id"], entries={}, fixed={})
            info = (("種類", self.MEASURE_KIND_LABEL.get(r["kind"], r["kind"])), ("製品", r["sku_id"]), ("販路", r["region"]))
            for i, (lab, val) in enumerate(info):
                ttk.Label(area, text=lab).grid(row=i, column=0, sticky="w", pady=1)
                en = ttk.Entry(area, width=24)
                en.insert(0, val)
                en.state(["disabled"])
                en.grid(row=i, column=1, sticky="w", padx=6)
                h["fixed"][lab] = en
            for j, f in enumerate(r["fields"]):
                i = len(info) + j
                ttk.Label(area, text=f["label"] + (f"（{f['unit']}）" if f["unit"] else "")).grid(row=i, column=0, sticky="w", pady=1)
                en = ttk.Entry(area, width=14)
                en.insert(0, f["value"])
                en.grid(row=i, column=1, sticky="w", padx=6)
                if f["mode"] == "edit":
                    en.bind("<KeyRelease>", lambda _e: h["invalidate"]())
                else:
                    en.state(["disabled"])
                    ttk.Label(area, text=("連動：" + f["note"]) if f["mode"] == "linked" else self.MEASURE_MODE_TEXT.get(
                        f["mode"], ""), foreground="#777").grid(row=i, column=2, sticky="w")
                h["entries"][f["col"]] = (en, f)
            h["invalidate"]()

        def get_changes():
            if not h["row"]:
                return A.Result(False, "施策の行を選ぶ")
            vals = {c: en.get() for c, (en, f) in h["entries"].items() if f["mode"] == "edit"}
            return A.value_changes(self.ws, self.selected, h["row"], vals)
        self._measure_dialog_tail(d, 2, get_changes, h)
        tv.bind("<<TreeviewSelect>>", build)
        h["build"] = build
        self._mvalues_dialog = h

    M01_AGAIN = "入力が変わりました。保存の前に、もう一度「需要を確かめる（書かない）」を押してください"
    # 段 U4a（H3）：選んだ方式が計算に使わない欄（文字で示す。灰色は補助）
    UNUSED_TEXT = {"M01": "この方式では計算に使いません：下の行（M02 の欄）",
                   "M02": "この方式では計算に使いません：この行の「定常の週販」「値の性質（定常）」"}

    # ── 段 U1：需要の最初の案を作る（M01 定常週販型） ─────────────────────────────────
    def _dlg_m01(self, parent: Optional[str] = None):
        """段 U1 「需要の最初の案を作る…」: choose the parent (default the selected case) and the new name; see the
        parent's conditions before making it; enter every product x market's open week, steady weekly sales and ramp
        (M01) with the value's nature and the source kind; the business record; confirm without writing; save.
        段 U3: a pair's cells of the method it does not use cannot be typed (N9); each M02 row names its pair (N11);
        the dialog scrolls sideways too (N6); the method guide's state (when the case is made from the guide)."""
        ids = [r["id"] for r in self.table["rows"]] if self.ws else []
        if not ids:
            return self._report(A.Result(False, "作業を開いてから使う"), refresh=False)
        d = self._dialog("需要の最初の案を作る（M01 定常週販型／M02 来店・試用・購入型）")
        # 段 U2：組ごとに 2 行になり、画面の高さを超える。中身を上下に動かせる枠に入れ、ボタンの行は下に固定する
        # 段 U3（N6）：横にも動かせる（画面の幅が足りないとき、右の列〔範囲〕が見切れない）
        sc = tk.Canvas(d, highlightthickness=0)
        vs = ttk.Scrollbar(d, orient="vertical", command=sc.yview)
        hs = ttk.Scrollbar(d, orient="horizontal", command=sc.xview)
        sc.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        sc.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="we")
        d.rowconfigure(0, weight=1)
        d.columnconfigure(0, weight=1)
        body = ttk.Frame(sc)
        sc.create_window((0, 0), window=body, anchor="nw")
        max_h = max(300, d.winfo_screenheight() - 220)          # the title bar, the buttons and the taskbar
        max_w = max(600, d.winfo_screenwidth() - 80)

        def fit(_e=None):
            sc.configure(scrollregion=sc.bbox("all"), width=min(body.winfo_reqwidth(), max_w),
                         height=min(body.winfo_reqheight(), max_h))
        body.bind("<Configure>", fit)
        d.bind("<MouseWheel>", lambda e: sc.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        d.bind("<Shift-MouseWheel>", lambda e: sc.xview_scroll(-1 if e.delta > 0 else 1, "units"))
        top = ttk.Frame(body)
        top.grid(row=0, column=0, sticky="we", padx=6, pady=(6, 2))
        ttk.Label(top, text="複製元の案").pack(side="left")
        pc = ttk.Combobox(top, state="readonly", width=10, values=ids)
        pc.set(parent if parent in ids else self.selected if self.selected in ids else ids[0])
        pc.pack(side="left", padx=4)
        ttk.Label(top, text="新しい案の名前（必須）").pack(side="left", padx=(12, 0))
        ne = ttk.Entry(top, width=30)
        ne.pack(side="left", padx=4)
        ttk.Button(top, text="対象外の組を複製元のまま引き継ぐ…", command=lambda: self._dlg_carry(h)).pack(side="left", padx=(12, 0))
        carry_l = ttk.Label(top, text="", foreground="#1f4e79")
        carry_l.pack(side="left", padx=6)
        cf = ttk.LabelFrame(body, text="複製元の条件（作る前に確かめる。需要だけを作り直し、ほかは引き継ぐ）")
        cf.grid(row=1, column=0, sticky="we", padx=6, pady=2)
        cond = tk.Text(cf, height=11, width=120, wrap="word", font=("Yu Gothic UI", 9))
        cond.pack(fill="both", expand=True)
        msg = ttk.Label(body, text="", foreground="#b22", wraplength=900, justify="left")
        msg.grid(row=2, column=0, sticky="w", padx=6)
        tf = ttk.LabelFrame(body, text="製品 × 販路（需要計画の対象の全組に入れる。表示は製品・販路の順。組ごとに方式を選ぶ："
                                    "M01 は上の行、M02 は下の行に入れる。選んでいない方式の欄は入力できない）")
        tf.grid(row=4, column=0, sticky="we", padx=6, pady=2)              # 段 U3：案内の欄（行 3）を表の上に置く
        self._note_text(body, "\n".join([A.M01_STEADY_NOTE, A.M01_ROUND_NOTE, A.M01_RAMP_NOTE, A.EVIDENCE_NOTE, A.M02_NOTE])).grid(
            row=5, column=0, sticky="w", padx=6)
        mf = ttk.LabelFrame(body, text=f"事業の記録（方式：{C.M01_LABEL}・{C.M01_METHOD['version']}／{C.M02_LABEL}・"
                                    f"{C.M02_METHOD['version']}。組ごとに選ぶ）")
        mf.grid(row=6, column=0, sticky="we", padx=6, pady=2)
        gf = ttk.LabelFrame(body, text="方式の案内（段 U3。案内は方式を決めない。案内から入った案だけ、未選択の組と案内と違う選択"
                                    "を確かめる）")
        gf.grid(row=3, column=0, sticky="we", padx=6, pady=2)
        h = {"dialog": d, "parent": pc, "name": ne, "conditions": cond, "message": msg, "cells": {}, "method": {},
             "guide": None, "guide_frame": gf, "method_vars": {}, "carry_label": carry_l, "marks": {}, "carry_seen": None}
        for i, k in enumerate(C.METHOD_TEXT_COLS):
            ttk.Label(mf, text=C.METHOD_TEXT_LABELS[k] + "（必須）").grid(row=i, column=0, sticky="w", padx=4, pady=1)
            en = ttk.Entry(mf, width=110)
            en.grid(row=i, column=1, sticky="w", padx=4)
            en.bind("<KeyRelease>", lambda _e: h["invalidate"]())
            h["method"][k] = en
        evid_text = {k: f"{k}：{C.EVIDENCE_LABELS.get(k, k)}" for k in A.m01_evidence_choices()}   # code -> shown text
        evid = list(evid_text.values())
        evid_code = {v: k for k, v in evid_text.items()}
        only_m01 = ("steady", "steady_nature")                     # 段 U3（N9）：M01 だけが使う欄
        only_m02 = C.M02_ENTRY_COLS                                  # M02 だけが使う欄

        def lock(allc: dict, m: str, lab=None):
            """N9: the cells of the method the pair does not use are disabled (values kept, not sent). 段 U4a（H3）: and
            the pair says so in words (the grey of a disabled cell is only a help)."""
            if lab is not None:
                lab.configure(text=self.UNUSED_TEXT.get(m, ""))
            for c, w in allc.items():
                if c == "method":
                    continue
                off = (m == "M02" and c in only_m01) or (m == "M01" and c in only_m02)
                if isinstance(w, ttk.Combobox):
                    w.state(["disabled"] if off else ["!disabled", "readonly"])
                else:
                    w.state(["disabled"] if off else ["!disabled"])

        def choice(_e=None):
            h["invalidate"]()
            h["refresh_guide"]()

        def fill(_e=None):
            par = pc.get()
            f = A.m01_form(self.ws, par)
            cond.configure(state="normal")
            cond.delete("1.0", "end")
            cond.insert("1.0", "\n".join(f.data.get("conditions", [])))
            cond.configure(state="disabled")
            msg.configure(text="" if f.ok else f"この案は複製元にできません：{f.message}")
            for w in tf.winfo_children():
                w.destroy()
            h["cells"], h["m02_cells"], h["method_vars"], h["unused_labels"], h["marks"] = {}, {}, {}, {}, {}
            carry_l.configure(text="")
            first = [("key", "製品 × 販路", ""), ("method", "方式", "M01／M02")] + A.M01_FIELDS
            for j, (col, lab, unit) in enumerate(first):
                ttk.Label(tf, text=lab + (f"\n（{unit}）" if unit else ""), justify="center").grid(row=0, column=j, padx=2)
            for j, (col, lab, unit) in enumerate(A.M02_FIELDS, start=2):      # 段 U2：M02 の入力は各組の 2 行目
                ttk.Label(tf, text=lab + (f"\n（{unit}）" if unit else ""), justify="center",
                          foreground="#1f4e79").grid(row=1, column=j, padx=2)
            init = f.data.get("initial") or {}
            scope_text = {v: k for k, v in C.SCOPE_LABELS.items()}

            def put(w, v):
                if isinstance(w, ttk.Combobox):
                    w.set(v)
                else:
                    w.delete(0, "end")
                    w.insert(0, v)

            def shown(col, v):
                return C.SCOPE_LABELS.get(v, v) if col == "scope" else evid_text.get(v, v) if col == "evidence_class" else v

            def put_entry(k, e):
                """one pair's cells from an entry (every column; the method last: it locks the unused cells)"""
                cells = {**h["cells"][k], **h["m02_cells"][k]}
                for w in cells.values():
                    w.state(["!disabled"])
                for col, w in cells.items():
                    if col != "method":
                        put(w, shown(col, e.get(col, "")))
                h["method_vars"][k].set(e.get("method") or "M01")
            h["put_entry"], h["initial"] = put_entry, init
            for i, k in enumerate(f.data.get("targets", [])):
                r0 = 2 + 3 * i                                   # 段 U3（N11）：組ごとに 2 行＋区切りの線
                ttk.Label(tf, text=f"{k[0]}:{k[1]}", font=("Yu Gothic UI", 9, "bold")).grid(row=r0, column=0, sticky="w",
                                                                                         padx=2)
                ttk.Label(tf, text=f"　└ {k[0]}:{k[1]} の M02", foreground="#1f4e79").grid(row=r0 + 1, column=0,
                                                                                         sticky="w", padx=2)
                ttk.Separator(tf, orient="horizontal").grid(row=r0 + 2, column=0, columnspan=len(first) + 2, sticky="we",
                                                            pady=1)
                cells = {}
                spec = [(col, r0, j) for j, (col, _l, _u) in enumerate([("method", "", "")] + A.M01_FIELDS, start=1)]
                spec += [(col, r0 + 1, j) for j, (col, _l, _u) in enumerate(A.M02_FIELDS, start=2)]
                mv = tk.StringVar(value="")
                for col, row, j in spec:
                    if col in ("steady_nature", "ramp_nature", "evidence_class") + C.M02_NATURE_COLS + ("method",
                                                                                                      "scope"):
                        vals = (list(C.METHOD_CHOICES) if col == "method" else evid if col == "evidence_class"
                                else list(C.SCOPE_LABELS.values()) if col == "scope" else list(C.VALUE_NATURES))
                        w = ttk.Combobox(tf, state="readonly", values=vals,
                                         width=44 if col == "scope" else 6 if col == "method" else
                                         17 if col == "evidence_class" else 11,
                                         **({"textvariable": mv} if col == "method" else {}))
                        w.bind("<<ComboboxSelected>>", choice)
                    else:
                        w = ttk.Entry(tf, width=26 if col == "note" else 9)
                        w.bind("<KeyRelease>", lambda _e: h["invalidate"]())
                    w.grid(row=row, column=j, padx=2, pady=1, columnspan=4 if col == "scope" else 1, sticky="w")
                    cells[col] = w
                allc = dict(cells)
                # 段 U4a（H3）：使わない欄を文字で示す（組の上の行の、範囲の列の上の空き）
                unused = ttk.Label(tf, text="", foreground="#8a4b00", wraplength=360, justify="left")
                unused.grid(row=r0, column=len(first), columnspan=4, sticky="w", padx=2)
                mv.trace_add("write", lambda *_a, allc=allc, mv=mv, lab=unused: lock(allc, mv.get(), lab))
                e0 = init.get(k) or {}
                for col, w in cells.items():                     # the values first, then the method (it locks cells)
                    v = e0.get(col, "")
                    if col == "method" or not v:
                        continue
                    put(w, shown(col, v))
                put(cells["method"], e0.get("method") or "M01")
                lock(allc, mv.get(), unused)
                h.setdefault("unused_labels", {})[k] = unused
                # cells：M01 の列（U1 のまま）、m02_cells：方式と M02 の列（段 U2）
                h["m02_cells"][k] = {c: cells.pop(c) for c in ("method",) + C.M02_ENTRY_COLS}
                h["cells"][k] = cells
                h["method_vars"][k] = mv
            h["scope_code"] = scope_text
            h["form"] = f
            h["invalidate"]()
            h["refresh_guide"]()

        def rows():
            """The table's rows; the cells of the method a pair does not use are sent blank (段 U3, N9)."""
            st = h.get("scope_code") or {}

            def val(c, w):
                if w.instate(["disabled"]):
                    return ""
                v = w.get()
                return st.get(v, v) if c == "scope" else evid_code.get(v, v) if c == "evidence_class" else v
            return [{"sku_id": k[0], "region": k[1],
                     **{c: val(c, w) for c, w in {**cells, **h["m02_cells"].get(k, {})}.items()}}
                    for k, cells in h["cells"].items()]

        def method():
            return {k: w.get() for k, w in h["method"].items()}
        # 確かめの前に：未入力・直す欄の一覧と、根拠の一言の全文（入力のたびに書き直す。何も書かない）
        rf = ttk.LabelFrame(body, text="「需要を確かめる」の前に：未入力の欄・直す欄と、根拠の一言の全文（中は上下に動かせる）")
        rf.grid(row=7, column=0, sticky="we", padx=6, pady=2)
        ready = tk.Text(rf, height=8, width=150, wrap="char", font=("Yu Gothic UI", 9))
        rv = ttk.Scrollbar(rf, orient="vertical", command=ready.yview)
        ready.configure(yscrollcommand=rv.set, state="disabled")
        rv.pack(side="right", fill="y")
        ready.pack(fill="both", expand=True)
        pv = tk.StringVar(value="")
        ttk.Label(body, textvariable=pv, wraplength=900, foreground="#1f4e79", justify="left").grid(
            row=8, column=0, sticky="w", padx=6, pady=4)
        state = {"token": None}
        b = ttk.Frame(d)
        b.grid(row=2, column=0, columnspan=2, sticky="e", padx=6, pady=6)

        def invalidate(*_a):
            h.get("sync_confirms", lambda: None)()          # 段 U4a（H2）：理由の本文を変えたら、組ごとの確かめを外す
            if state["token"]:
                pv.set(self.M01_AGAIN)
            state["token"] = None
            save_b.state(["disabled"])
            check()

        def check():
            """the blanks, the values that cannot be used (marked in the table), the records still open"""
            order = (h.get("form") or {}) and h["form"].data.get("targets") or []
            r = A.m01_readiness(self.ws, pc.get(), order, ne.get(), rows(), method(), h["guide"], h.get("initial"))
            h["readiness"] = r
            ready.configure(state="normal")
            ready.delete("1.0", "end")
            ready.insert("1.0", A.readiness_text(r))
            ready.configure(state="disabled")
            n, m = len(r["missing"]) + len(r["records"]), len(r["errors"])
            count_l.configure(text=f"未入力・未確認 {n} 件、直す欄 {m} 件" if n or m else "未入力・直す欄なし",
                              foreground="#b22" if n or m else "#1f4e79")
            bad = {(x["key"], x["col"]): x["message"] for x in r["errors"]}
            for at in [a for a in h["marks"] if a not in bad]:
                h["marks"].pop(at).destroy()
            for (k, c), _why in bad.items():
                w = h["cells"].get(k, {}).get(c) or h["m02_cells"].get(k, {}).get(c)
                if w is not None and (k, c) not in h["marks"]:
                    mk = tk.Label(tf, text="⚠", foreground="white", background="#c22", font=("Yu Gothic UI", 8))
                    mk.place(in_=w, relx=1.0, rely=0.5, anchor="e")
                    h["marks"][(k, c)] = mk
            g = h["guide"]                                    # a carried pair was changed (or put back): draw its record
            if g is not None and g.get("carry"):
                from wom.cockpit import method_guide as G
                now = G.carry_state(g, self._m01_entries_now(h), h.get("initial") or {})
                if now != h["carry_seen"]:
                    h["carry_seen"] = now
                    self._draw_guide_state(h)

        def preview():
            r = self.do_preview_m01(pc.get(), ne.get(), rows(), method(), h["guide"])
            state["token"] = r.data.get("token") if r.ok else None
            save_b.state(["!disabled"] if r.ok else ["disabled"])
            pv.set(r.message)
            d.update_idletasks()
            fit()
            sc.yview_moveto(1.0)                              # show the confirmation (below the table)
            return r

        def save():
            r = self.do_save_m01(pc.get(), ne.get(), rows(), method(), state["token"], h["guide"])
            if r.ok:
                d.destroy()
            else:
                pv.set(r.message)
                state["token"] = None
                save_b.state(["disabled"])
            return r

        def drop_guide():
            h["guide"] = None
            choice()

        def refresh_guide():
            self._draw_guide_state(h)
        count_l = ttk.Label(b, text="")
        count_l.pack(side="left", padx=8)
        ttk.Button(b, text="需要を確かめる（書かない）", command=preview).pack(side="left", padx=4)
        save_b = ttk.Button(b, text="保存する（案を作る）", command=save)
        save_b.pack(side="left", padx=4)
        ttk.Button(b, text="取消", command=d.destroy).pack(side="left", padx=4)
        h.update({"invalidate": invalidate, "fill": fill, "preview_fn": preview, "save_fn": save, "rows": rows,
                  "method_values": method, "preview": pv, "state": state, "save_button": save_b,
                  "refresh_guide": refresh_guide, "drop_guide": drop_guide, "choice": choice,
                  "ready_text": ready, "count_label": count_l})
        pc.bind("<<ComboboxSelected>>", fill)
        ne.bind("<KeyRelease>", invalidate)
        fill()
        self._m01_dialog = h

    def _dlg_carry(self, h: dict) -> None:
        """「対象外の組を複製元のまま引き継ぐ…」: choose the pairs at once. Checked first: the pairs that the guide has no
        answer for (without the guide: none)."""
        from wom.cockpit import method_guide as G
        d = self._dialog("対象外の組を複製元のまま引き継ぐ")
        ttk.Label(d, text=f"チェックした組の方式と値を、複製元 {h['parent'].get()} と同じにする（入力済みの値は置き換わる）。\n"
                          f"方式の案内を使っているときは、組ごとの理由に「{G.TEXT['carry_reason']}」が入る（書き換えられる）。\n"
                          "今回の検討の対象の組は、チェックを外す。", justify="left").pack(anchor="w", padx=8, pady=6)
        g, pairs = h.get("guide"), h["form"].data.get("targets", [])
        blank = G.blank_answers()
        vs = {}
        for k in pairs:
            pk = G.pair_key(k)
            vs[k] = tk.BooleanVar(value=g is not None and (g["answers"].get(pk) or blank) == blank)
            ttk.Checkbutton(d, text=pk, variable=vs[k]).pack(anchor="w", padx=20)
        bar = ttk.Frame(d)
        bar.pack(fill="x", padx=8, pady=6)
        msg = ttk.Label(d, text="", foreground="#b22", wraplength=640, justify="left")
        msg.pack(anchor="w", padx=8, pady=(0, 6))

        def every(on: bool):
            for v in vs.values():
                v.set(on)

        def ok():
            r = self.carry_pairs(h, [k for k, v in vs.items() if v.get()])
            if r.ok:
                d.destroy()
            else:
                msg.configure(text=r.message)
            return r
        ttk.Button(bar, text="全部にチェック", command=lambda: every(True)).pack(side="left", padx=2)
        ttk.Button(bar, text="全部外す", command=lambda: every(False)).pack(side="left", padx=2)
        ttk.Button(bar, text="チェックした組を引き継ぐ", command=ok).pack(side="right", padx=2)
        ttk.Button(bar, text="取消", command=d.destroy).pack(side="right", padx=2)
        self._carry_dialog = {"dialog": d, "vars": vs, "ok": ok, "every": every}

    def carry_pairs(self, h: dict, pairs: List[tuple]) -> A.Result:
        """Put the parent's method and values in the rows of `pairs` and (with the guide) their reason. All or nothing."""
        from wom.cockpit import method_guide as G
        par, init = h["parent"].get(), h.get("initial") or {}
        if not pairs:
            return A.Result(False, "組が選ばれていません。直し方：引き継ぐ組にチェックする")
        if not init:
            return A.Result(False, f"複製元 {par} には、組ごとの方式と値の記録がありません（需要 CSV だけ、または「需要の最初の案を作る…」で"
                                   "作っていない案）。直し方：記録のある案を複製元に選ぶか、組ごとに入れる")
        stop = {k: v for k, v in C.carry_blocked(self.ws, par).items() if k in pairs}
        lack = [k for k in pairs if k not in init]
        if stop or lack:
            return A.Result(False, "引き継げない組があります：" + "、".join(
                [f"{G.pair_key(k)}（複製元の施策 {'・'.join(v)} は新しい案に写らないので、需要が同じにならない）" for k, v in stop.items()]
                + [f"{G.pair_key(k)}（複製元に記録が無い）" for k in lack]) + "。直し方：その組のチェックを外し、値を確かめて入れる")
        for k in pairs:
            h["put_entry"](k, init[k])
        g = h.get("guide")
        if g is not None:
            g["carry"] = sorted(set(g.get("carry") or []) | {G.pair_key(k) for k in pairs})
            for k in pairs:
                rec = g.setdefault("records", {}).setdefault(f"carry:{G.pair_key(k)}", {})
                if not str(rec.get("reason") or "").strip():
                    rec["reason"] = G.TEXT["carry_reason"]
            h["carry_seen"] = G.carry_state(g, self._m01_entries_now(h), init)
        h["choice"]()
        h["carry_label"].configure(text=f"{len(pairs)} 組を複製元 {par} のまま引き継いだ"
                                        + ("" if g is not None else "（案内を使っていないので、組ごとの理由の欄は無い）"))
        return A.Result(True, h["carry_label"].cget("text"))

    def do_preview_m01(self, parent: str, name: str, rows: List[dict], method: dict,
                       guide: Optional[dict] = None) -> A.Result:
        """段 U1: the new case made in a temporary workspace (nothing of the workspace is written)."""
        return A.preview_m01(self.ws, parent, name, rows, method, guide)

    def do_save_m01(self, parent: str, name: str, rows: List[dict], method: dict, token: Optional[str],
                    guide: Optional[dict] = None) -> A.Result:
        r = A.save_m01(self.ws, parent, name, rows, method, token, guide)
        if r.ok:
            self.selected = r.data["id"]
        return self._report(r)

    # ── 段 U3：方式の案内（何も書かない） ─────────────────────────────────────────────
    def _m01_entries_now(self, h: dict) -> Dict[tuple, dict]:
        e = A.m01_entries(h["rows"]())
        return e.data["entries"] if e.ok else {}

    def _draw_guide_state(self, h: dict) -> None:
        """The guide part of 「需要の最初の案を作る…」: not used / applied / unapplied (another parent, other pairs or a
        changed cpu_size), the unselected pairs, the differences from the guide with their record fields, the parent's
        differences to confirm."""
        from wom.cockpit import method_guide as G
        gf = h["guide_frame"]
        for w in gf.winfo_children():
            w.destroy()
        h["sync_confirms"] = lambda: None
        g = h.get("guide")
        bar = ttk.Frame(gf)
        bar.grid(row=0, column=0, sticky="w")
        ttk.Button(bar, text="方式の案内…", command=lambda: self._dlg_guide(h["parent"].get())).pack(side="left", padx=2)
        if g is None:
            ttk.Label(bar, text="使っていない（方式の案内で、候補・適用の理由・足りないデータ・対象外の理由を読める。案内を"
                                "使わない入口では、方式の空欄は M01 とみなす）", foreground="#555").pack(side="left", padx=6)
            h["guide_view"] = {"applied": False, "deviations": [], "notices": [], "unselected": []}
            return
        ttk.Button(bar, text="案内を外す", command=h["drop_guide"]).pack(side="left", padx=2)
        par = h["parent"].get()
        try:
            order = C.demand_key_order(self.ws, par)
        except C.CaseError:
            order = []
        cpu, _why = G.case_cpu_size(self.ws, par)
        na = G.applicability(g, par, order, cpu)
        view = {"applied": not na, "deviations": [], "notices": [], "unselected": [], "unapplied": na}
        h["guide_view"] = view
        if na:
            ttk.Label(gf, text=f"⚠ {G.TEXT['unapplied']}：{'／'.join(na)}。{G.TEXT['unapplied_fix']}", foreground="#b22",
                      wraplength=1100, justify="left").grid(row=1, column=0, sticky="w")
            return
        ttk.Label(bar, text=f"適用中（{g['version']}、複製元 {g['parent']}、{len(g['pairs'])} 組、cpu_size "
                            f"{g['cpu_size'] or 'なし'}）", foreground="#1f4e79").pack(side="left", padx=6)
        res = G.judge_guide(g)
        ent = self._m01_entries_now(h)
        view["unselected"] = sorted(G.pair_key(k) for k in order if not str((ent.get(k) or {}).get("method") or "").strip())
        row = 1
        if view["unselected"]:
            ttk.Label(gf, text=f"未選択の組（方式を選ぶまで確かめ・保存に進めない）：{'、'.join(view['unselected'])}",
                      foreground="#b22", wraplength=1100, justify="left").grid(row=row, column=0, sticky="w")
            row += 1
        init = h.get("initial") or {}
        devs = G.deviations(g, res, ent, init)
        view["deviations"] = devs
        same, changed = G.carry_state(g, ent, init)
        if changed:
            ttk.Label(gf, text=f"{G.TEXT['carry_changed']}：{'、'.join(changed)}", foreground="#8a4b00", wraplength=1100,
                      justify="left").grid(row=row, column=0, sticky="w")
            row += 1
        recs = g.setdefault("records", {})
        if devs:
            ttk.Label(gf, text="組ごとの記録：案内と違う選択・案内に答えていない組・複製元のまま引き継ぐ組（値の性質を変えるときは出所・算出方法・対象期間・変更理由。確かめる操作"
                               "だけで仮定値が観測値になることは無い。方式の理由を空欄にすると事業の記録の「選んだ理由」を記録する。そのときは、"
                               "その理由がこの組にも当てはまるかを組ごとに確かめる）：",
                      wraplength=1100, justify="left").grid(row=row, column=0, sticky="w")
            row += 1
            view["entries"] = {}
            for dv in devs:
                fr = ttk.Frame(gf)
                fr.grid(row=row, column=0, sticky="w", padx=12)
                row += 1
                ttk.Label(fr, text=G.deviation_label(dv)).pack(side="left")
                for f in dv["fields"]:
                    ttk.Label(fr, text=G.DEVIATION_FIELDS[f] if f in dv["required"] else G.TEXT["reason_or_confirm"]).pack(
                        side="left", padx=(8, 2))
                    sv = tk.StringVar(value=str((recs.get(dv["id"]) or {}).get(f) or ""))
                    en = ttk.Entry(fr, width=60 if dv["kind"] == "carry" else 26 if f == "reason" else 16, textvariable=sv)
                    en.pack(side="left")

                    def typed(*_a, did=dv["id"], f=f, sv=sv):
                        recs.setdefault(did, {})[f] = sv.get()
                        h["invalidate"]()
                    sv.trace_add("write", typed)
                    en._wom_var = sv                                  # keep the variable alive with the entry
                    view["entries"][(dv["id"], f)] = en
                if dv.get("confirm_common"):                # 段 U4a（H2）：共通の理由を代用するなら、組ごとに確かめる
                    cf = ttk.Frame(gf)
                    cf.grid(row=row, column=0, sticky="w", padx=28)
                    row += 1
                    common = h["method"]["reason"].get()
                    var = tk.BooleanVar(value=G.common_reason_confirmed(recs.get(dv["id"]), dv["pair"], dv["final"],
                                                                         common))

                    def confirmed(did=dv["id"], pair=dv["pair"], fm=dv["final"], var=var):
                        if var.get():
                            recs.setdefault(did, {})["confirmed"] = G.common_reason_binding(
                                pair, fm, h["method"]["reason"].get())
                        else:
                            recs.setdefault(did, {}).pop("confirmed", None)
                        h["invalidate"]()
                    cb = ttk.Checkbutton(cf, text=G.TEXT["confirm_common"], variable=var, command=confirmed)
                    cb.pack(side="left")
                    ttk.Label(cf, text="（" + G.TEXT["confirm_common_note"] + "）", foreground="#555").pack(side="left")
                    view.setdefault("confirms", {})[dv["id"]] = (var, cb, dv["pair"], dv["final"])

        def sync_confirms():
            """段 U4a（H2）: a confirmation that no longer matches the common reason's text is shown unchecked."""
            for did, (var, _cb, pair, fm) in (view.get("confirms") or {}).items():
                ok = G.common_reason_confirmed(recs.get(did), pair, fm, h["method"]["reason"].get())
                if bool(var.get()) != ok:
                    var.set(ok)
        h["sync_confirms"] = sync_confirms
        notices = G.parent_notices(g, res, init if order else {}, tuple(same))
        view["notices"] = notices
        if notices:
            ttk.Label(gf, text="複製元と案内の違い：" + "、".join(n["text"] for n in notices), wraplength=1100,
                      justify="left").grid(row=row, column=0, sticky="w")
            row += 1
            ack = tk.BooleanVar(value=bool(g.get("ack_parent")))

            def acked():
                g["ack_parent"] = bool(ack.get())
                h["invalidate"]()
            cb = ttk.Checkbutton(gf, text="複製元との違いを確かめた", variable=ack, command=acked)
            cb.grid(row=row, column=0, sticky="w", padx=12)
            view["ack"] = (ack, acked)

    def apply_guide(self, guide: dict) -> dict:
        """「この結果で、需要の最初の案を作る…へ進む」: open (or reuse) 「需要の最初の案を作る…」 for the guide's parent and
        put the guide's first values in the table (the method only for a pair with exactly one candidate -- the other
        pairs stay unselected; the scope from question 2; the values' natures for estimated / assumed answers). The
        typed values, open weeks and notes stay."""
        from wom.cockpit import method_guide as G
        h = getattr(self, "_m01_dialog", None)
        if not h or not h["dialog"].winfo_exists():
            self._dlg_m01(guide["parent"])
            h = self._m01_dialog
        elif h["parent"].get() != guide["parent"]:
            h["parent"].set(guide["parent"])
            h["fill"]()
        h["guide"] = guide
        res = G.judge_guide(guide)
        for k, mc in h["m02_cells"].items():
            iv = G.initial_values(res.get(G.pair_key(k)) or {"guide_method": "", "guide_scope": "", "guide_natures": {}})
            h["method_vars"][k].set(iv["method"])
            if iv["scope"]:
                mc["scope"].set(C.SCOPE_LABELS[iv["scope"]])
            for col in C.M02_NATURE_COLS:
                if col in iv:
                    mc[col].set(iv[col])
            if "steady_nature" in iv:
                h["cells"][k]["steady_nature"].set(iv["steady_nature"])
        h["choice"]()
        h["dialog"].lift()
        return h

    NOTE_CHARS = 100                                     # about how many Japanese characters one line of a note holds

    def _note_text(self, parent, text: str) -> tk.Text:
        """A read-only note that wraps by character (a Tk label wraps only at spaces, and Japanese text has few)."""
        lines = text.split("\n")
        t = tk.Text(parent, width=2 * self.NOTE_CHARS, wrap="char", font=("Yu Gothic UI", 9), foreground="#555",
                    relief="flat", borderwidth=0, highlightthickness=0, background=self.master.cget("background"),
                    height=sum(max(1, -(-len(s) // self.NOTE_CHARS)) for s in lines))
        t.insert("1.0", text)
        t.configure(state="disabled")
        return t

    def _dlg_guide(self, parent: Optional[str] = None):
        """段 U3 「方式の案内…」: the method cards (read only), the questions per product x channel (with 「全部の組に
        そろえる」), the results (candidates, the reasons, the missing data, the reasons a method does not apply, the
        notes; no score), and 「この結果で、需要の最初の案を作る…へ進む」. Writes nothing."""
        from wom.cockpit import method_guide as G
        ids = [r["id"] for r in self.table["rows"]] if self.ws else []
        if not ids:
            return self._report(A.Result(False, "作業を開いてから使う"), refresh=False)
        d = self._dialog(G.TEXT["title"])
        sc = tk.Canvas(d, highlightthickness=0)
        vs = ttk.Scrollbar(d, orient="vertical", command=sc.yview)
        hs = ttk.Scrollbar(d, orient="horizontal", command=sc.xview)
        sc.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        sc.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="we")
        d.rowconfigure(0, weight=1)
        d.columnconfigure(0, weight=1)
        body = ttk.Frame(sc)
        sc.create_window((0, 0), window=body, anchor="nw")
        max_h = max(300, d.winfo_screenheight() - 220)
        max_w = max(600, d.winfo_screenwidth() - 80)

        def fit(_e=None):
            sc.configure(scrollregion=sc.bbox("all"), width=min(body.winfo_reqwidth(), max_w),
                         height=min(body.winfo_reqheight(), max_h))
        body.bind("<Configure>", fit)
        d.bind("<MouseWheel>", lambda e: sc.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        d.bind("<Shift-MouseWheel>", lambda e: sc.xview_scroll(-1 if e.delta > 0 else 1, "units"))
        top = ttk.Frame(body)
        top.grid(row=0, column=0, sticky="we", padx=6, pady=(6, 2))
        ttk.Label(top, text="複製元の案（製品×販路と 1 lot の個数を読む）").pack(side="left")
        pc = ttk.Combobox(top, state="readonly", width=10, values=ids)
        pc.set(parent if parent in ids else self.selected if self.selected in ids else ids[0])
        pc.pack(side="left", padx=4)
        cpu_l = ttk.Label(top, text="", foreground="#1f4e79")
        cpu_l.pack(side="left", padx=8)
        self._note_text(body, G.TEXT["principle"]).grid(row=1, column=0, sticky="w", padx=6)
        cards = ttk.Frame(body)
        cards.grid(row=2, column=0, sticky="we", padx=6, pady=2)
        for j, card in enumerate(G.CARDS):
            lf = ttk.LabelFrame(cards, text=f"方式カード：{card['label']}（{'実装済み' if card['implemented'] else '未実装'}。"
                                            f"カードの中は上下に動かせる）")
            lf.grid(row=0, column=j, sticky="nsew", padx=2)
            # 段 U3（W1）：カードは低くして中を動かす（結果が問いの表のすぐ下に見えるように）
            t = tk.Text(lf, height=6, width=72, wrap="char", font=("Yu Gothic UI", 9))   # Japanese: wrap by character
            t.insert("1.0", "\n".join(s.strip() for s in G.card_lines(card)[1:]))
            t.configure(state="disabled")
            tv = ttk.Scrollbar(lf, orient="vertical", command=t.yview)
            t.configure(yscrollcommand=tv.set)
            tv.pack(side="right", fill="y")
            t.pack(side="left", fill="both", expand=True)
        qf = ttk.LabelFrame(body, text="問い（製品×販路ごと。答えは資料・仮定の準備状況。値の性質は案作成の画面で選ぶ）")
        qf.grid(row=3, column=0, sticky="we", padx=6, pady=2)
        self._note_text(body, "\n".join([G.TEXT["fit"], G.TEXT["rate"], G.TEXT["nature"]]
                                         + [f"・{x['short']}＝{x['label']}" for x in G.ITEMS])).grid(
            row=5, column=0, sticky="w", padx=6)
        # 段 U3（W1）：結果は問いの表のすぐ下（答えを変えると、その場で見える）。注意書きはその下
        rf = ttk.LabelFrame(body, text="結果（組ごと。答えを変えるとすぐ変わる。中は上下に動かせる。点数・順位は出さない。"
                                    "決めるのは利用者）")
        rf.grid(row=4, column=0, sticky="we", padx=6, pady=2)
        out = tk.Text(rf, height=10, width=150, wrap="char", font=("Yu Gothic UI", 9))
        ov = ttk.Scrollbar(rf, orient="vertical", command=out.yview)
        out.configure(yscrollcommand=ov.set)
        ov.pack(side="right", fill="y")
        out.pack(fill="both", expand=True)
        h = {"dialog": d, "parent": pc, "cells": {}, "result_text": out, "cpu_label": cpu_l}
        st_lab, st_code = [G.UNANSWERED] + [lab for _c, lab in G.STATES], {lab: c for c, lab in G.STATES}   # R7
        rt_lab, rt_code = [G.UNANSWERED] + [lab for _c, lab in G.ROUTES], {lab: c for c, lab in G.ROUTES}
        su_lab, su_code = [lab for _c, lab in G.STRUCTURES], {lab: c for c, lab in G.STRUCTURES}
        cols = [("steady", G.QUESTIONS["q1"] + "\n（M01）", st_lab, 18)] + \
               [(x["id"], f"{x['short']}\n（M02）", st_lab, 18) for x in G.ITEMS if x["method"] == "M02"] + \
               [("route", G.QUESTIONS["q2"], rt_lab, 40), ("structure", G.QUESTIONS["q3"], su_lab, 34)]

        def answers_of(cells: dict) -> dict:
            a = G.blank_answers()
            for c, w in cells.items():
                v = w.get()
                if c == "route":
                    a["route"] = rt_code.get(v, "")
                elif c == "structure":
                    a["structure"] = su_code.get(v, "")
                else:
                    a["data"][c] = st_code.get(v, "")
            return a

        def show_answers(cells: dict, a: dict) -> None:
            for c, w in cells.items():
                if c == "route":
                    w.set(G.ROUTE_LABELS.get(a.get("route", ""), G.UNANSWERED))
                elif c == "structure":
                    w.set(G.STRUCTURE_LABELS.get(a.get("structure", ""), ""))
                else:
                    w.set(G.STATE_LABELS.get((a.get("data") or {}).get(c, ""), G.UNANSWERED))

        def judge(_e=None):
            g = h["guide"]
            for pk, cells in h["cells"].items():
                g["answers"][pk] = answers_of(cells)
            self._guide = g
            res = G.judge_guide(g)
            h["results"] = res
            out.configure(state="normal")
            out.delete("1.0", "end")
            out.insert("1.0", "\n".join(s for pk in g["pairs"] for s in G.result_lines(pk, res[pk])))
            out.configure(state="disabled")
            return res

        def build(_e=None):
            keep = getattr(self, "_guide", None)
            r = A.guide_start(self.ws, pc.get(), keep)
            for w in qf.winfo_children():
                w.destroy()
            h["cells"] = {}
            if not r.ok:
                cpu_l.configure(text=r.message, foreground="#b22")
                h["guide"] = None
                return
            g = r.data["guide"]
            h["guide"] = g
            cpu_l.configure(text=(f"1 lot＝{g['cpu_size']} 個（cpu_size。案 {g['parent']} のモデルから読む。入力しない）"
                                  if g["cpu_size"] else f"cpu_size なし：M02 は止まる（{g['cpu_error']}）"),
                            foreground="#1f4e79" if g["cpu_size"] else "#b22")
            ttk.Label(qf, text="製品 × 販路").grid(row=0, column=0, padx=2)
            for j, (_c, lab, _v, _w) in enumerate(cols, start=1):
                ttk.Label(qf, text=lab, justify="center").grid(row=0, column=j, padx=2)
            # 段 U3（W2）：「全部の組にそろえる」はこの行の左端（右にはみ出さない）
            f0 = ttk.Frame(qf)
            f0.grid(row=1, column=0, sticky="w", padx=2)
            ttk.Label(f0, text="全部の組（そろえる元）", foreground="#1f4e79").pack(anchor="w")
            allc = {}
            for j, (c, _lab, vals, wd) in enumerate(cols, start=1):
                w = ttk.Combobox(qf, state="readonly", values=vals, width=wd)
                w.grid(row=1, column=j, padx=2, pady=1)
                allc[c] = w

            def align():
                a = answers_of(allc)
                for cells in h["cells"].values():
                    show_answers(cells, a)
                return judge()
            ttk.Button(f0, text="全部の組にそろえる ↓", command=align).pack(anchor="w", pady=(2, 0))
            ttk.Separator(qf, orient="horizontal").grid(row=2, column=0, columnspan=len(cols) + 1, sticky="we", pady=2)
            for i, pk in enumerate(g["pairs"], start=3):
                ttk.Label(qf, text=pk).grid(row=i, column=0, sticky="w", padx=2)
                cells = {}
                for j, (c, _lab, vals, wd) in enumerate(cols, start=1):
                    w = ttk.Combobox(qf, state="readonly", values=vals, width=wd)
                    w.grid(row=i, column=j, padx=2, pady=1)
                    w.bind("<<ComboboxSelected>>", judge)
                    cells[c] = w
                show_answers(cells, g["answers"][pk])
                h["cells"][pk] = cells
            rl = [lab for _c, lab in G.ROUTES]                 # C1-14：問 2 の選択肢の全文（欄の幅では切れる）
            leg = self._note_text(qf, "問 2 の選択肢の全文　" + "　".join(rl[:2]) + "\n　" + "　".join(rl[2:])
                                  + "　／　答えを戻すときは「" + G.UNANSWERED + "」を選ぶ")
            leg.grid(row=3 + len(g["pairs"]), column=0, columnspan=len(cols) + 1, sticky="w", padx=2, pady=(2, 0))
            h["route_legend"] = leg
            h.update({"all_cells": allc, "align": align})
            judge()

        def proceed():
            if not h.get("guide"):
                return None
            judge()
            g = h["guide"]
            d.destroy()
            return self.apply_guide(g)
        self._note_text(d, G.TEXT["proceed_note"]).grid(row=2, column=0, columnspan=2, sticky="w", padx=6, pady=(4, 0))
        b = ttk.Frame(d)
        b.grid(row=3, column=0, columnspan=2, sticky="e", padx=6, pady=6)
        ttk.Button(b, text=G.TEXT["proceed"], command=proceed).pack(side="left", padx=4)
        ttk.Button(b, text="閉じる（何も書かない）", command=d.destroy).pack(side="left", padx=4)
        h.update({"build": build, "judge": judge, "proceed": proceed, "answers_of": answers_of,
                  "show_answers": show_answers})
        pc.bind("<<ComboboxSelected>>", build)
        build()
        self._guide_dialog = h

    def _dlg_method_text(self):
        """段 U1 「需要の作り方の説明…」: change the business record's texts (not the method id or version). The run's
        inputs do not change (no run again)."""
        if self._need_selected():
            return
        dm = C.demand_method(self.ws, self.selected)
        if not dm:
            return self._report(A.Result(False, f"{self.selected} には需要の作り方の記録がありません"), refresh=False)
        d = self._dialog(f"{self.selected}：需要の作り方の説明を直す")
        ttk.Label(d, text=f"方式：{dm.get('label')}（{dm.get('method_id')}・{dm.get('version')}。変えられない）").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 2))
        ents = {}
        for i, k in enumerate(C.METHOD_TEXT_COLS, start=1):
            ttk.Label(d, text=C.METHOD_TEXT_LABELS[k]).grid(row=i, column=0, sticky="w", padx=6, pady=1)
            en = ttk.Entry(d, width=100)
            en.insert(0, dm.get(k, ""))
            en.grid(row=i, column=1, sticky="w", padx=6)
            ents[k] = en

        def ok():
            r = self._report(A.set_demand_method_text(self.ws, self.selected, {k: e.get() for k, e in ents.items()}))
            if r.ok:
                d.destroy()
            return r
        ttk.Button(d, text="直す（実行し直しは要らない）", command=ok).grid(row=4, column=1, sticky="e", padx=6, pady=6)
        self._method_dialog = {"dialog": d, "entries": ents, "ok": ok}

    # ── 段 D4：販促を加える・この案では実施しない ─────────────────────────────────
    def do_preview_promo(self, op: dict) -> A.Result:
        """段 D4: the demand difference of adding ({"add": rows}) or taking out ({"remove": ids}) promotion rows, in a
        temporary copy (nothing of the case is written). Shown in the dialog."""
        n = self._need_selected()
        return n or A.preview_measure_rows(self.ws, self.selected, op)

    def do_save_promo(self, op: dict, token: Optional[str], confirmed: bool = False) -> A.Result:
        """Save the addition or removal. A removal from a case that is run and used in a comparison needs
        confirmed=True (the dialog asks first: A.REMOVE_KEEP_ORIGINAL)."""
        n = self._need_selected()
        if n:
            return n
        if "remove" in op and not confirmed:
            w = A.remove_warning(self.ws, self.selected, self.base, self.alt)
            if w:
                return A.Result(False, w, {"needs_confirm": True})
        return self._report(A.save_measure_rows(self.ws, self.selected, op, token))

    def _dlg_promo_add(self):
        """段 D4 「販促を加える…」: one promotion (and its rebound) on a product x market of the case's log. The
        rebound's start is the week after the promotion's end (shown, not entered)."""
        if self._need_selected():
            return
        t = A.promo_targets(self.ws, self.selected)
        if not t.ok:
            return self._report(t, refresh=False)
        nx = A.next_promo_number(self.ws, self.selected)
        d = self._dialog(f"{self.selected}：販促を加える（施策の記録）")
        ttk.Label(d, text="対象の製品 × 販路（この案の記録にある組から選ぶ）").grid(row=0, column=0, sticky="w", padx=6, pady=(6, 2))
        cb = ttk.Combobox(d, state="readonly", width=34, values=[f"{a}:{b}" for a, b in t.data["targets"]])
        cb.grid(row=0, column=1, columnspan=2, sticky="w", padx=6)
        ents, h = {}, {}
        for i, (col, lab, unit) in enumerate(A.PROMO_FIELDS):
            ttk.Label(d, text=f"{lab}（{unit}）").grid(row=2 + i, column=0, sticky="w", padx=6, pady=1)
            en = ttk.Entry(d, width=40 if col == "note" else 12)
            en.grid(row=2 + i, column=1, columnspan=2, sticky="w", padx=6)
            ents[col] = en
        rb = tk.BooleanVar(value=False)
        ttk.Checkbutton(d, text="反動減も見込む", variable=rb).grid(row=1, column=0, sticky="w", padx=6, pady=(6, 1))
        ents["rebound_start"].state(["disabled"])
        num = (f"施策の番号：{nx.data['promo_id']}（反動減は {nx.data['rebound_id']}）。版 v1。根拠の種類は仮定（assumption）。"
               f"根拠の文が空なら「{A.PROMO_NOTE_DEFAULT}」") if nx.ok else nx.message
        ttk.Label(d, text=num, foreground="#555").grid(row=2 + len(A.PROMO_FIELDS), column=0, columnspan=3,
                                                         sticky="w", padx=6, pady=2)
        # 段 D5：追加費用（任意。既定は評価しない＝D4 と同じ）
        cf = ttk.LabelFrame(d, text="追加費用（任意）")
        cf.grid(row=3 + len(A.PROMO_FIELDS), column=0, columnspan=3, sticky="we", padx=6, pady=4)
        mode = tk.StringVar(value="none")
        for i, (m, lab) in enumerate(A.PROMO_COST_CHOICES):
            ttk.Radiobutton(cf, text=lab, value=m, variable=mode).grid(row=0, column=i, sticky="w", padx=4)
        ttk.Label(cf, text="週額（円以外は円に換算）").grid(row=1, column=0, sticky="w", padx=4, pady=2)
        amt = ttk.Entry(cf, width=12)
        amt.grid(row=1, column=1, sticky="w", padx=4)
        ttk.Label(cf, text="通貨（例 JPY・SGD）").grid(row=1, column=2, sticky="w", padx=4)
        cur = ttk.Entry(cf, width=8)
        cur.grid(row=1, column=3, sticky="w", padx=4)
        ttk.Label(cf, text=A.PROMO_COST_DEFINITION, foreground="#555", wraplength=760, justify="left").grid(
            row=2, column=0, columnspan=4, sticky="w", padx=4, pady=2)

        def sync(*_a):
            on = rb.get()
            for c in ("rebound_weeks", "rebound_rate"):
                ents[c].state(["!disabled"] if on else ["disabled"])
            e = ents["end_week"].get().strip()
            auto = A._next_week(e) if on and A._week_ok(e) else ""
            ents["rebound_start"].state(["!disabled"])
            ents["rebound_start"].delete(0, "end")
            ents["rebound_start"].insert(0, auto)
            ents["rebound_start"].state(["disabled"])
            h["invalidate"]()

        def get_changes():
            k = cb.get()
            if not k:
                return A.Result(False, "対象の製品 × 販路を選ぶ")
            sku, region = k.split(":", 1)
            vals = {c: ents[c].get() for c in ("start_week", "end_week", "ratio", "rebound_weeks", "rebound_rate", "note")}
            r = A.promo_add_rows(self.ws, self.selected, sku, region, vals, rb.get())
            if not r.ok:
                return r
            cs = A.promo_cost_spec(mode.get(), amt.get(), cur.get())
            if not cs.ok:
                return cs
            return A.Result(True, "", {"changes": {"add": r.data["rows"], "cost": cs.data["cost"]}})

        def cost_sync(*_a):
            on = mode.get() == "amount"
            for w in (amt, cur):
                w.state(["!disabled"] if on else ["disabled"])
            h["invalidate"]()
        h.update({"combo": cb, "entries": ents, "rebound": rb, "sync": sync, "cost_mode": mode, "cost_amount": amt,
                  "cost_currency": cur})
        h["invalidate"] = lambda: None
        inv = self._measure_dialog_tail(d, 4 + len(A.PROMO_FIELDS), get_changes, h,
                                        preview_call=lambda op, _l: self.do_preview_promo(op),
                                        save_call=lambda op, tok: self.do_save_promo(op, tok))
        h["invalidate"] = inv
        sync()
        cost_sync()
        mode.trace_add("write", cost_sync)
        for w in (amt, cur):
            w.bind("<KeyRelease>", inv)
        cb.bind("<<ComboboxSelected>>", inv)
        rb.trace_add("write", sync)
        for c, en in ents.items():
            en.bind("<KeyRelease>", sync if c == "end_week" else inv)
        self._promo_add_dialog = h

    def _dlg_promo_remove(self):
        """段 D4 「この案では販促を実施しない…」: choose one promotion; it goes out of the log with its rebound (the rows
        are listed before saving). Only promotions."""
        if self._need_selected():
            return
        pl = A.promo_list(self.ws, self.selected)
        if not pl.ok:
            return self._report(pl, refresh=False)
        promos = pl.data["promos"]
        if not promos:
            return self._report(A.Result(False, f"{self.selected} の施策の記録に販促（promo_uplift）がありません"),
                                refresh=False)
        d = self._dialog(f"{self.selected}：この案では販促を実施しない（施策の記録から外す）")
        ttk.Label(d, text="外す販促を 1 件選ぶ（対応する反動減も一緒に外れます）").grid(
            row=0, column=0, columnspan=4, sticky="w", padx=6, pady=(6, 2))
        cols = ("mid", "sku", "region", "period", "ratio", "rebound")
        tv = ttk.Treeview(d, columns=cols, show="headings", height=min(8, max(3, len(promos))), selectmode="browse")
        for c, t, w in zip(cols, ("施策", "製品", "販路", "期間", "倍率", "反動減"), (70, 100, 120, 170, 60, 200)):
            tv.heading(c, text=t)
            tv.column(c, width=w, anchor="w")
        for p in promos:
            tv.insert("", "end", iid=p["measure_id"], values=[p["measure_id"], p["sku_id"], p["region"],
                      f"{p['start_week']}〜{p['end_week']}", f"{p['ratio']} 倍", p["rebound_text"]])
        tv.grid(row=1, column=0, columnspan=4, padx=6, pady=2, sticky="we")
        ttk.Label(d, text=A.PROMO_ONLY, foreground="#555", wraplength=820, justify="left").grid(
            row=2, column=0, columnspan=4, sticky="w", padx=6)
        warn = A.remove_warning(self.ws, self.selected, self.base, self.alt)
        if warn:
            ttk.Label(d, text="⚠ " + warn, foreground="#b45309", wraplength=820, justify="left").grid(
                row=3, column=0, columnspan=4, sticky="w", padx=6, pady=2)
        h = {"tree": tv, "warning": warn}

        def get_changes():
            s = tv.selection()
            if not s:
                return A.Result(False, "外す販促を選ぶ")
            r = A.promo_remove_ids(self.ws, self.selected, s[0])
            return A.Result(True, "", {"changes": {"remove": r.data["ids"]}}) if r.ok else r

        def save(op, tok):
            r = self.do_save_promo(op, tok)
            if not r.ok and r.data.get("needs_confirm"):
                if messagebox.askokcancel("元の案を残す", r.message + "\n\nこのまま続けますか？", parent=d):
                    r = self.do_save_promo(op, tok, confirmed=True)
            return r
        inv = self._measure_dialog_tail(d, 4, get_changes, h, preview_call=lambda op, _l: self.do_preview_promo(op),
                                        save_call=save)
        tv.bind("<<TreeviewSelect>>", inv)
        self._promo_remove_dialog = h

    def _dlg_launch(self):
        if self._need_selected():
            return
        d = self._dialog(f"{self.selected}：投入週を変える")
        rows = self._inputs["entry_plan"]
        ttk.Label(d, text="鍵（製品:販売先）").grid(row=0, column=0, padx=6, pady=4)
        cb = ttk.Combobox(d, state="readonly", width=34, values=[f"{r['sku_id']}:{r['region']}" for r in rows])
        cb.grid(row=0, column=1, padx=6)
        ttk.Label(d, text="投入週（例 2027-W27）").grid(row=1, column=0, padx=6, pady=4)
        e = ttk.Entry(d, width=12)
        e.grid(row=1, column=1, sticky="w", padx=6)

        def fill(_e=None):
            r = rows[cb.current()]
            e.delete(0, "end")
            e.insert(0, r["launch_week"])
        cb.bind("<<ComboboxSelected>>", fill)

        def ok():
            if cb.current() < 0:
                return self._report(A.Result(False, "鍵を選ぶ"), refresh=False)
            r = rows[cb.current()]
            if self.do_set_launch_week(r["sku_id"], r["region"], e.get()).ok:
                d.destroy()
        ttk.Button(d, text="変える", command=ok).grid(row=2, column=1, pady=6, sticky="e")

    def _dlg_output(self):
        if self._need_selected():
            return
        d = self._dialog(f"{self.selected}：計画の生産量を変える")
        rows = self._inputs["capacity"]
        ttk.Label(d, text="工場 × SKU").grid(row=0, column=0, padx=6, pady=4)
        cb = ttk.Combobox(d, state="readonly", width=34,
                          values=[f"{r['sku_id']} @ {r['node']}（max_supply {r['max_supply']}）" for r in rows])
        cb.grid(row=0, column=1, padx=6)
        ttk.Label(d, text="cap_soft").grid(row=1, column=0, padx=6, pady=4)
        e = ttk.Entry(d, width=10)
        e.grid(row=1, column=1, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda _e: (e.delete(0, "end"), e.insert(0, rows[cb.current()]["cap_soft_main"])))
        fw_, tw_ = self._range_fields(d, 2)

        def ok():
            if cb.current() < 0:
                return self._report(A.Result(False, "工場 × SKU を選ぶ"), refresh=False)
            r = rows[cb.current()]
            if self.do_set_planned_output(r["sku_id"], r["node"], e.get(), fw_.get(), tw_.get()).ok:
                d.destroy()
        ttk.Button(d, text="変える", command=ok).grid(row=4, column=1, pady=6, sticky="e")

    def _range_fields(self, d, row: int):
        """始まり・終わり（両端を含む。両方空欄なら全週）。段 4 A5."""
        ttk.Label(d, text="始まりの週（空欄＝全週）").grid(row=row, column=0, padx=6, pady=2, sticky="w")
        a = ttk.Entry(d, width=10)
        a.grid(row=row, column=1, sticky="w", padx=6)
        ttk.Label(d, text="終わりの週（両端を含む）").grid(row=row + 1, column=0, padx=6, pady=2, sticky="w")
        b = ttk.Entry(d, width=10)
        b.grid(row=row + 1, column=1, sticky="w", padx=6)
        return a, b

    def _dlg_shifts(self):
        if self._need_selected():
            return
        if not self._inputs.get("has_calendar"):
            return self._report(A.Result(False, "このモデルには操業カレンダー（operating_calendar.csv）が無い。"
                                                "計画の生産量は「生産量…」で変える"), refresh=False)
        d = self._dialog(f"{self.selected}：シフトの数を変える（休業の週は変えない）")
        rows = [r for r in self._inputs["capacity"] if r.get("calendar")]
        ttk.Label(d, text="工場 × SKU").grid(row=0, column=0, padx=6, pady=4)
        cb = ttk.Combobox(d, state="readonly", width=40,
                          values=[f"{r['sku_id']} @ {r['node']}（今 {r['shifts']} シフト）" for r in rows])
        cb.grid(row=0, column=1, padx=6)
        ttk.Label(d, text=f"シフトの数（1〜{C.MAX_SHIFTS}）").grid(row=1, column=0, padx=6, pady=4)
        e = ttk.Entry(d, width=10)
        e.grid(row=1, column=1, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda _e: (e.delete(0, "end"), e.insert(0, rows[cb.current()]["shifts_main"])))
        fw_, tw_ = self._range_fields(d, 2)

        def ok():
            if cb.current() < 0:
                return self._report(A.Result(False, "工場 × SKU を選ぶ"), refresh=False)
            r = rows[cb.current()]
            if self.do_set_shifts(r["sku_id"], r["node"], e.get(), fw_.get(), tw_.get()).ok:
                d.destroy()
        ttk.Button(d, text="変える", command=ok).grid(row=4, column=1, pady=6, sticky="e")

    def _dlg_policy(self):
        if self._need_selected():
            return
        d = self._dialog(f"{self.selected}：供給の方針を変える")
        mode = tk.StringVar(value="files" if self._inputs["policy"] else "none")
        ttk.Radiobutton(d, text="なし", variable=mode, value="none").grid(row=0, column=0, sticky="w", padx=6)
        ttk.Radiobutton(d, text="ファイルで渡した方針", variable=mode, value="files").grid(row=0, column=1, sticky="w")
        ents = {}
        p = self._inputs["policy"] or {}
        case_dir = C.case_dir(self.ws, self.selected)
        for i, (k, label) in enumerate((("allocation_file", "数量枠"), ("policy_file", "最低供給量"),
                                        ("knowledge_file", "知識（任意）")), start=1):
            ttk.Label(d, text=label).grid(row=i, column=0, sticky="w", padx=6)
            e = ttk.Entry(d, width=52)
            if p.get(k):
                e.insert(0, os.path.join(case_dir, p[k]))
            e.grid(row=i, column=1, padx=4)
            ttk.Button(d, text="選ぶ…", command=lambda e=e: (e.delete(0, "end"), e.insert(0, filedialog.askopenfilename(
                filetypes=[("CSV / JSON", "*.csv *.json"), ("すべて", "*.*")])))).grid(row=i, column=2, padx=4)
            ents[k] = e
        ttk.Label(d, text="週の規則").grid(row=4, column=0, sticky="w", padx=6)
        rule = ttk.Combobox(d, state="readonly", width=30, values=list(V.WEEK_RULE_SHORT))
        rule.set(p.get("week_rule") or "trim_to_capacity_latest")
        rule.grid(row=4, column=1, sticky="w", padx=4)
        ttk.Label(d, text="未配分の扱いの注記（任意）").grid(row=5, column=0, sticky="w", padx=6)
        note = ttk.Entry(d, width=52)
        note.insert(0, p.get("unallocated_note") or "")
        note.grid(row=5, column=1, padx=4)

        def ok():
            if mode.get() == "none":
                r = self.do_set_policy(none=True)
            else:
                r = self.do_set_policy(allocation_file=ents["allocation_file"].get().strip(),
                                       policy_file=ents["policy_file"].get().strip(), week_rule=rule.get(),
                                       knowledge_file=ents["knowledge_file"].get().strip(),
                                       unallocated_note=note.get().strip())
            if r.ok:
                d.destroy()
        ttk.Button(d, text="変える", command=ok).grid(row=6, column=1, pady=6, sticky="e")

    def _dlg_cost(self):
        if self._need_selected():
            return
        d = self._dialog(f"{self.selected}：費用の前提を変える（週額が空欄 ＝ 未設定）")
        cols = ["cost_item", "display_name", "entity", "paid_start_week", "paid_end_week", "weekly_amount", "currency",
                "count_outside_report", "note"]
        heads = ["コード", "表示名", "法人", "有償の最初の週", "有償の最後の週", "週額", "通貨", "助走を含む", "備考"]
        rows = [{"cost_item": f["cost_item"], "display_name": f["display_name"], "entity": f["entity"],
                 "paid_start_week": f["paid_start_week"], "paid_end_week": f["paid_end_week"],
                 "weekly_amount": f["weekly_amount_raw"], "currency": f["currency"],
                 "count_outside_report": "1" if f["count_outside_report"] else "", "note": f["note"]}
                for f in self._inputs["fixed_cost"]]
        tv = ttk.Treeview(d, columns=cols, show="headings", height=5)
        for c, h in zip(cols, heads):
            tv.heading(c, text=h)
            tv.column(c, width=110 if c != "note" else 260)
        tv.grid(row=0, column=0, columnspan=4, padx=6, pady=6)
        form = ttk.Frame(d)
        form.grid(row=1, column=0, columnspan=4, sticky="w", padx=6)
        ents = {}
        for i, (c, h) in enumerate(zip(cols, heads)):
            ttk.Label(form, text=h).grid(row=i // 3, column=(i % 3) * 2, sticky="e", padx=3, pady=2)
            if c == "count_outside_report":
                v = tk.BooleanVar()
                w = ttk.Checkbutton(form, variable=v)
                w.var = v
            else:
                w = ttk.Entry(form, width=18 if c != "note" else 40)
            w.grid(row=i // 3, column=(i % 3) * 2 + 1, sticky="w", padx=3)
            ents[c] = w
        lk_msg = ttk.Label(d, text="", foreground="#9a4b00", wraplength=820, justify="left")
        lk_msg.grid(row=3, column=0, columnspan=4, sticky="w", padx=6)
        state = {"linked": ""}

        def linked(r) -> str:                       # 段 D5: the promotion the row is tied to ('' = not tied)
            return (C.promo_cost_tag(r.get("note", "")) or {}).get("measure", "") if C.is_promo_cost_row(r) else ""

        def shown(r):
            m = linked(r)
            return [V.linked_cost_label(m) if (c == "display_name" and m) else r[c] for c in cols]

        def refresh():
            tv.delete(*tv.get_children())
            for r in rows:
                tv.insert("", "end", values=shown(r))

        def lock(m: str):
            state["linked"] = m
            for c, w in ents.items():
                w.state(["disabled"] if (m and c != "weekly_amount") else ["!disabled"])
            lk_msg.configure(text=(f"{V.linked_cost_label(m)}：変えられるのは週額（変更・空欄＝未設定・0 円）と、行を除くこと"
                                   f"だけ。コード・有償の週は販促と連動（「施策の値…」）、通貨は報告通貨、助走は含まない"
                                   if m else ""))

        def pick(_e=None):
            s = tv.selection()
            if not s:
                return
            r = rows[tv.index(s[0])]
            lock("")
            for c in cols:
                if c == "count_outside_report":
                    ents[c].var.set(r[c] == "1")
                else:
                    ents[c].delete(0, "end")
                    ents[c].insert(0, r[c])
            lock(linked(r))
        tv.bind("<<TreeviewSelect>>", pick)

        def form_row():
            return {c: ("1" if ents[c].var.get() else "") if c == "count_outside_report" else ents[c].get().strip()
                    for c in cols}

        def add():
            if state["linked"]:
                lk_msg.configure(text="販促に結ばれた費用の行は、ここでは足せない（「販促を加える…」で結ぶ）")
                return
            rows.append(form_row())
            refresh()

        def update():
            s = tv.selection()
            if s:
                i = tv.index(s[0])
                if linked(rows[i]):
                    rows[i] = dict(rows[i], weekly_amount=ents["weekly_amount"].get().strip())
                else:
                    rows[i] = form_row()
                refresh()

        def remove():
            s = tv.selection()
            if s:
                rows.pop(tv.index(s[0]))
                lock("")
                refresh()

        def save():
            if self.do_set_fixed_cost(rows).ok:
                d.destroy()
        bf = ttk.Frame(d)
        bf.grid(row=2, column=0, columnspan=4, pady=6)
        for text, cmd in (("行を足す", add), ("選んだ行を直す", update), ("選んだ行を消す", remove), ("保存する", save)):
            ttk.Button(bf, text=text, command=cmd).pack(side="left", padx=4)
        refresh()
        self._cost_dialog = {"dialog": d, "tree": tv, "entries": ents, "rows": rows, "pick": pick, "add": add,
                             "update": update, "remove": remove, "save": save, "linked_msg": lk_msg, "state": state}

    def _dlg_raise(self):
        if self._need_selected():
            return
        cands = A.raise_week_candidates(self.ws, self.selected)
        d = self._dialog(f"{self.selected}：増産の有償の週を入れる（確かめてから「入れる」）")
        if not cands:
            ttk.Label(d, text="親の案より計画の生産量を上げた週が無く、この案を含む比較も無い。"
                              "生産量を上げるか、先に「並べる」で比べると候補に出る",
                      wraplength=420).pack(padx=10, pady=10)
            return
        lb = tk.Listbox(d, width=100, height=min(8, len(cands)))
        for c in cands:
            if c.get("kind") == "raised":
                act = ("工場が上限ちょうど作った週は比べると出る" if c["at_cap"] is None
                       else f"そのうち工場が上限ちょうど作った週 {c['at_cap']}")
                cl = f"、うち休業 {len(c['closed_inside'])} 週" if c.get("closed_inside") else ""
                lb.insert("end", f"親より上げた週　{c['sku']} @ {c['factory']}（{c['cap']}）：{c['first']}〜{c['last']}　"
                                 f"{c['span']} 週（報告期間 {c['in_report']}・外 {c['outside']}{cl}）、{act}")
                continue
            lb.insert("end", f"ちょうど作った週　{c['sku']} @ {c['factory']}（上限 {c['cap']}）：{c['first']}〜{c['last']}　"
                             f"{c['span']} 週（報告期間 {c['in_report']}・助走 {c['outside']}、途中で下回った週 {c['gaps']}）"
                             f"　比較 {c['compare']}")
        lb.pack(padx=6, pady=6)
        f = ttk.Frame(d)
        f.pack()
        ex = self._inputs["fixed_cost"]
        ttk.Label(f, text="法人").pack(side="left")
        ent = ttk.Entry(f, width=10)
        ent.insert(0, ex[0]["entity"] if ex else "")
        ent.pack(side="left", padx=4)
        ttk.Label(f, text="通貨").pack(side="left")
        cur = ttk.Entry(f, width=6)
        cur.insert(0, ex[0]["currency"] if ex else "")
        cur.pack(side="left", padx=4)

        def ok():
            s = lb.curselection()
            if not s:
                return self._report(A.Result(False, "候補を 1 つ選ぶ"), refresh=False)
            if self.do_apply_raise_weeks(cands[s[0]], ent.get().strip(), cur.get().strip()).ok:
                d.destroy()
        ttk.Button(d, text="入れる（週額は未設定のまま）", command=ok).pack(pady=6)

    # ── for checks (S2・S4) ─────────────────────────────────────────────
    def displayed_tables(self) -> Dict[str, pd.DataFrame]:
        """The tables as the widgets hold them (for the machine reconciliation with tool 2's outputs).
        Column names are the headings shown on the screen."""
        def tv(t):
            cols = list(t["columns"])
            heads = [t.heading(c, "text") or c for c in cols]
            return pd.DataFrame([t.item(i, "values") for i in t.get_children()], columns=heads)
        return {"cases": tv(self.tree), "supply_diff": tv(self.supply_diff), "supply_totals": tv(self.supply_totals),
                "factory_weeks": tv(self.factory_weeks), "factory_inventory": tv(self.factory_inv),
                "factory_age": tv(self.factory_age), "money_p0": tv(self.money_p0),
                "money_fixed_cost": tv(self.money_fc), "money_holding": tv(self.money_hold),
                "money_after_cost": tv(self.money_ac),
                "assume_log": tv(self.assume_log), "assume_demand": tv(self.assume_demand),
                "assume_cause": tv(self.assume_cause),
                "trace_weeks": tv(self.trace_weeks), "trace_lots": tv(self.trace_lots),
                "promo_cost": tv(self.promo_cost_tbl),
                "promo_cost_text": pd.DataFrame({"line": self.promo_cost_msg.cget("text").splitlines()}),
                "trace_text": pd.DataFrame({"part": ["note", "reason", "total", "lots", "link"],
                                            "text": [w.cget("text") for w in (
                                                self.trace_note, self.trace_reason, self.trace_total,
                                                self.trace_lot_msg, self.trace_link_msg)]}),
                "assume_text": pd.DataFrame({"part": ["band", "reason", "total", "cause", "start", "early", "notices",
                                                      "jump"],
                                             "text": [w.cget("text") for w in (
                                                 self.assume_band, self.assume_reason, self.assume_total,
                                                 self.assume_cause_msg, self.assume_start, self.assume_early,
                                                 self.assume_notices, self.jump_msg)]}),
                "cash_table": tv(self.cash_table), "cash_trough": tv(self.cash_trough),
                "cash_detail": tv(self.cash_detail),
                "cash_text": pd.DataFrame({"line": self.cash_text.get("1.0", "end").strip().splitlines()}),
                "cash_message": pd.DataFrame({"message": [self.cash_label.cget("text"), self.cash_msg.cget("text"),
                                                          self.cash_detail_label.cget("text")]}),
                "cash_unconfirmed": pd.DataFrame({"line": [x for x in self.cash_unconfirmed.cget("text").splitlines()
                                                           if x]}),
                "summary": pd.DataFrame({"line": self.summary.get("1.0", "end").strip().splitlines()}),
                "notes": pd.DataFrame({"note": self.notes.get("1.0", "end").strip().splitlines()}),
                "inputs": pd.DataFrame({"line": self.inputs.get("1.0", "end").strip().splitlines()}),
                "message": pd.DataFrame({"message": [self.cmp_msg.cget("text")]}),
                "operation": pd.DataFrame({"message": [self.op_msg.cget("text")]})}


def launch(ws: Optional[str] = None, base: Optional[str] = None, alt: Optional[str] = None) -> None:
    """Entry point of `python -m main --cockpit-compare`."""
    root = tk.Tk()
    root.title("経営コックピット — 事業計画の比較")
    root.geometry("1440x900")
    if not ws:
        ws = filedialog.askdirectory(title="作業の置き場（output/cockpit_cases/<作業>）を選ぶ") or None
    CompareScreen(root, ws, base, alt)
    root.mainloop()
