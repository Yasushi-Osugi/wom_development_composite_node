# -*- coding: utf-8 -*-
"""
地図と経営コックピットの接続デモ（設計 接続デモ v0.2 §3）。起動は

    python -m main --demo-map --plan <計画のフォルダ>

計算済みの 2 つの案（基準の案・増産の案）の計画の結果を、地図で週ごとに再生し、5 画面（screen.PlanCockpit）と行き来する。
2 つの画面は、同じ文脈（Context：需要などの前提・表示中の案・製品・選んだ拠点か区間・週）を使う。文脈を持つのはこの画面で、
5 画面で前提か製品を変えたら、ここも変わる。表示中の案は、この画面の切り替えでだけ変わる。

読み込みは裏で 1 回（需要の選択肢ごとに、地図の表と、2 つの案の 5 画面の値）。照合（map_data.check_*）が全部通った選択肢だけ、
地図に数字を出す。通らなければ、数字を出さずに理由を出す。読み込みには世代があり、古い読み込みの結果は捨てる。
地図は wom/gui/worldmap_panel.WorldMapPanel（MapOptions で見た目を渡す）を、本図と小窓に 1 つずつ使う。

見方は 2 つ：事業の地図（製品 × 販路のマトリクス。matrix_grid・view_matrix）と、世界地図。同じ文脈を使い、今の見方だけを描く。
起点のマスは（ctx.product, ctx.channel）で、地図で調べている所（ctx.selected）とは別。工場や倉庫や区間を選んでも変わらず、
地図で別の販路を選ぶか、製品を替えると変わる。
"""
from __future__ import annotations

import os
import queue
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from tkinter import filedialog
from typing import Dict, List, Optional

import numpy as np

from wom.gui.worldmap_panel import MapOptions, WorldMapPanel
from wom.plan_cockpit import PlanError
from wom.plan_cockpit import map_data as MD
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import psi as PS
from wom.plan_cockpit import results as RS
from wom.plan_cockpit import view_map as VMAP
from wom.plan_cockpit import view_matrix as VX
from wom.plan_cockpit.matrix_grid import Legend, MatrixGrid
from wom.plan_cockpit.screen import BLUE, FONT, GRAY, GREEN, LIGHT, RED, TEAL, YELLOW, PlanCockpit, f
from wom.plan_cockpit.view_map import BASE, CASE
from wom.worldmap_ne.data import NEMap

SPEED_MS = 700                                   # 再生の 1 週
INSET_SIZES = {0: (400, 270), 1: (330, 190)}     # 小窓の大きさ（計画の表の順）
SIDE_W = 372
MATRIX, MAP = "matrix", "map"                    # 見方：事業の地図、世界地図
SYNC_MS = 250                                    # 5 画面が開いているとき、文脈の変化を送るまでの間


def _rgb(h: str) -> np.ndarray:
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (1, 3, 5)])


MAP_THEME = {"dark": "#ffffff", "mid": "#ffffff", "light": LIGHT, "text": "#222222", "accent": GREEN, "band": "#222222",
             "dim": GRAY, "ui_font": FONT, "map_font": ["Yu Gothic", "Meiryo", "MS Gothic", "DejaVu Sans"],
             "map_text": "#222222", "ocean": "#f3f8f8", "land": "#dfe5e1", "coast": "#a9b8b3", "border": "#bfc7c3",
             "flow_out": _rgb(TEAL), "flow_in": _rgb(BLUE), "alert": RED, "label_size": 8.5}
NODE_COLOURS = {"leaf_in": BLUE, "mom": GREEN, "dad": "#6b7280", "leaf_out": "#c58b1b"}


@dataclass
class Context:
    """地図と 5 画面が、いっしょに使うもの。"""
    sel: Dict[str, str]                          # 前提の選択（需要を含む）
    focus: str                                   # 表示中の案：BASE か CASE
    product: str
    selected: Optional[tuple]                    # ("node", 拠点) / ("edge", (出る, 着く)) / None
    week: int
    channel: str = ""                            # 起点のマスの販路（製品は product）


def load_option(plan: dict, option: str, label: str, generation: int, cancel=None, loader=None) -> dict:
    """{"cases", "values", "problems"} of one results option. The numbers of the map may be shown only when problems is empty."""
    ws = plan["results"][option]["path"]
    out = {"cases": {}, "values": {}, "problems": []}
    plans = {CASE: plan, BASE: PL.base_view(plan)}
    with ThreadPoolExecutor(2) as pool:
        jobs = {k: pool.submit(loader or RS.load, p, option, label, cancel) for k, p in plans.items()}
        for k, p in plans.items():
            try:
                out["cases"][k] = MD.load_case(ws, p["case"], generation)
                out["problems"] += MD.check_totals(out["cases"][k])
            except MD.MapDataError as e:
                out["problems"].append(str(e))
        for k, j in jobs.items():
            v = out["values"][k] = j.result()
            if not v["computed"]:
                out["problems"] += [x for x in v["reasons"] if x not in out["problems"]]
            elif k in out["cases"]:
                out["problems"] += MD.check_psi(out["cases"][k], v["psi"])
    if len(out["cases"]) == 2 and out["cases"][BASE].weeks != out["cases"][CASE].weeks:
        out["problems"].append("2つの案の週がそろわない")
    return out


class WeekAxis(tk.Canvas):
    """週の軸：年と四半期の目盛、見どころの印（押すとその週へ）、今の週。押すか引くと、週が変わる。"""
    H, PAD = 64, 26

    def __init__(self, parent, on_week, on_mark):
        super().__init__(parent, height=self.H, bg="white", highlightthickness=0, cursor="hand2")
        self.weeks: List[str] = []
        self.marks: List[dict] = []
        self.week, self.on_week, self.on_mark = 0, on_week, on_mark
        self._hot: List[tuple] = []
        self.bind("<Configure>", lambda _e: self.draw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", lambda e: e.y > 24 and self._to(e.x))

    def set(self, weeks, marks):
        self.weeks, self.marks = weeks, [dict(m, i=weeks.index(m["week"])) for m in marks if m["week"] in weeks]
        self.draw()

    def x(self, i: float) -> float:
        return self.PAD + i * (max(self.winfo_width(), 200) - 2 * self.PAD) / max(len(self.weeks) - 1, 1)

    def _to(self, x):
        if self.weeks:
            i = round((x - self.PAD) / max(self.x(1) - self.x(0), 1e-6))
            self.on_week(max(0, min(int(i), len(self.weeks) - 1)))

    def _press(self, e):
        for x0, x1, m in self._hot:
            if e.y <= 24 and x0 <= e.x <= x1:
                self.on_mark(m)
                return
        self._to(e.x)

    def draw(self):
        self.delete("all")
        self._hot = []
        if not self.weeks:
            return
        y = 38
        self.create_line(self.x(0), y, self.x(len(self.weeks) - 1), y, fill="#9aa8a4", width=3)
        for i, w in enumerate(self.weeks):
            if w.endswith(("-W01", "-W14", "-W27", "-W40")):
                big = w.endswith("-W01")
                self.create_line(self.x(i), y - 4, self.x(i), y + (10 if big else 5), fill="#9aa8a4")
                if big:
                    self.create_text(self.x(i) + 3, y + 14, text=f"{w[:4]}年", anchor="w", font=f(9), fill=GRAY)
        ids = [self.create_text(0, 10, text=f"{m['label']} {m['week']}", anchor="w", font=f(9, True), fill=GREEN)
               for m in self.marks]
        wide = [self.bbox(t)[2] - self.bbox(t)[0] for t in ids]
        lefts, limit = [], self.winfo_width() - 2      # 印の名前は、右から順に、重ならない所に置く
        for m, wd in zip(reversed(self.marks), reversed(wide)):
            lefts.insert(0, min(self.x(m["i"]) - wd / 2, limit - wd))
            limit = lefts[0] - 14
        for m, t, wd, left in zip(self.marks, ids, wide, lefts):
            x, end = self.x(m["i"]), left + wd
            self.move(t, left, 0)
            self.create_line(min(max(x, left), end), 19, x, y - 6, fill=GREEN)
            self.create_polygon(x - 6, y - 10, x + 6, y - 10, x, y - 1, fill=YELLOW, outline=GREEN)
            self._hot.append((left - 4, end + 4, m))
        self.cur = self.create_oval(0, 0, 0, 0, fill=GREEN, outline="white", width=2)
        self.show(self.week)

    def show(self, i: int):
        self.week = i
        if self.weeks:
            x = self.x(i)
            self.coords(self.cur, x - 8, 30, x + 8, 46)


class MapDemo(tk.Frame):
    def __init__(self, master, plan_dir: str, loader=None, load: bool = True):
        super().__init__(master, bg="white")
        self.master = master
        self.plan = PL.read_plan(plan_dir)
        self.plans = {CASE: self.plan, BASE: PL.base_view(self.plan)}
        m = self.plan["map"]
        products = list(self.plan["sku_names"])
        self.ctx = Context(PL.default_selection(self.plan), BASE, m["product"] or (products[0] if products else ""), None, 0)
        self.axes = VX.read_axes(self.plan)            # 行と列。計画の表だけから決まり、この後は変わらない
        self.ctx.channel = self.axes.columns[0].channel if self.axes.columns else ""
        self.view = self.plan["matrix"]["start"]
        self.data: Dict[str, dict] = {}                # 需要の選択肢 -> load_option の結果
        self._loader = loader
        self._gen, self._cancel = 0, threading.Event()
        self._boundary: Optional[dict] = None          # 判断の境目の束（5 画面が読んだもの。開き直したときに使い回す）
        self._playing, self._after, self._sync = False, None, None
        self._shown_key, self._placed = None, False
        self.cockpit: Optional[PlanCockpit] = None
        self.cockpit_win: Optional[tk.Toplevel] = None
        self.evidence_win: Optional[tk.Toplevel] = None
        self._evidence_of = ""
        self.load_seconds: Dict[str, float] = {}
        self.last_switch_seconds: Optional[float] = None
        self._build()
        self.show_view(self.view)
        self.status.config(text=self.plan["matrix"]["start_problem"])
        if load:
            self.reload()

    # ── 枠 ────────────────────────────────────────────────────────────
    def _build(self):
        self.pack(fill="both", expand=True)
        head = tk.Frame(self, bg=GREEN)
        head.pack(fill="x")
        tk.Label(head, text=self.plan["title"], font=f(17, True), fg="white", bg=GREEN).pack(side="left", padx=(24, 14),
                                                                                              pady=8)
        tk.Label(head, text=VMAP.PLAYBACK, font=f(11, True), fg="#222", bg=YELLOW, padx=10, pady=3).pack(side="left")
        self.status = tk.Label(head, text="", font=f(9), fg="white", bg=GREEN, anchor="e")
        self.status.pack(side="right", padx=24)
        bar = tk.Frame(self, bg=LIGHT)
        bar.pack(fill="x")
        self.btns: Dict[str, Dict[str, tk.Label]] = {}
        p = next((x for x in self.plan["premises"] if x["id"] == self.plan["results_premise"]), None)
        if p:
            self._buttons(bar, "option", p["label"], [(o["id"], o["label"]) for o in p["options"]], self.set_option)
        names = self.plan["map"]["case_names"]
        self._buttons(bar, "focus", "表示中の案（計算済みの2つの案）",
                      [(BASE, f"基準の案：{names.get(self.plan['base_case'], self.plan['base_case'])}"),
                       (CASE, f"増産の案：{names.get(self.plan['case'], self.plan['case'])}")], self.set_focus)
        self._buttons(bar, "product", "製品", list(self.plan["sku_names"].items()), self.set_product)
        self._buttons(bar, "view", "見方", [(MATRIX, "事業の地図"), (MAP, "世界地図")], self.show_view)
        g = tk.Frame(bar, bg=LIGHT)
        g.pack(side="right", padx=24, pady=6)
        tk.Label(g, text="週", font=f(9, True), bg=LIGHT).pack(anchor="w")
        self.week_lbl = tk.Label(g, text="―", font=f(14, True), bg=LIGHT, fg=GREEN, width=20, anchor="w")
        self.week_lbl.pack(anchor="w")
        # 説明の 1 行（閉じても操作できる）
        self.say = tk.Frame(self, bg="white")
        self.say.pack(fill="x", padx=24, pady=(6, 2))
        self.say_btn = tk.Button(self.say, text="説明を閉じる", font=f(9), relief="flat", bg="white", fg=GRAY, cursor="hand2",
                                 command=self.toggle_explain)
        self.say_btn.pack(side="right", anchor="n")
        self.question = tk.Label(self.say, text="", font=f(10), fg=GRAY, bg="white", anchor="w", justify="left",
                                 wraplength=1260)
        self.explain = tk.Label(self.say, text="", font=f(11, True), bg="white", anchor="w", justify="left",
                                wraplength=1260, height=2)
        self.question.pack(fill="x")
        self.explain.pack(fill="x")
        # 週の軸（下）
        low = self.low = tk.Frame(self, bg="white")
        low.pack(side="bottom", fill="x", padx=(24, 12), pady=(2, 6))
        self.play_btn = tk.Button(low, text="▶ 再生", font=f(11, True), fg="white", bg=GREEN, relief="flat", width=7,
                                  command=self.toggle_play)
        self.play_btn.pack(side="left", padx=(0, 6))
        for t, d in (("◀", -1), ("▶", 1)):
            tk.Button(low, text=t, font=f(10), fg=GREEN, bg="white", relief="solid", bd=1, width=3,
                      command=lambda d=d: self.step(d)).pack(side="left", padx=1)
        self.axis = WeekAxis(low, self._user_week, self.go_mark)
        self.axis.pack(side="left", fill="x", expand=True, padx=(8, 0))
        body = tk.Frame(self, bg="white")
        body.pack(fill="both", expand=True, padx=(24, 12))
        side = tk.Frame(body, bg="white", width=SIDE_W)
        side.pack(side="right", fill="y", padx=(12, 0))
        side.pack_propagate(False)
        self._build_side(side)
        self.mapbox = tk.Frame(body, bg="white", highlightbackground="#c9d3d0", highlightthickness=1)
        self.mapbox.pack(side="left", fill="both", expand=True)
        self._build_maps()
        self.reason = tk.Label(self.mapbox, text="", font=f(12), bg="white", fg="#222", justify="left", wraplength=820,
                               padx=30, pady=24)
        self._build_matrix(body)
        self._paint_buttons()

    def _buttons(self, bar, key, label, options, command):
        g = tk.Frame(bar, bg=LIGHT)
        g.pack(side="left", padx=(24, 0), pady=6)
        tk.Label(g, text=label, font=f(9, True), bg=LIGHT).pack(anchor="w")
        row = tk.Frame(g, bg=GREEN, padx=1, pady=1)
        row.pack(anchor="w")
        self.btns[key] = {}
        for oid, text in options:
            b = tk.Label(row, text=text, font=f(10), padx=10, pady=4, cursor="hand2")
            b.pack(side="left", padx=(0, 1))
            b.bind("<Button-1>", lambda _e, o=oid: command(o))
            self.btns[key][oid] = b

    def _build_side(self, side):
        tk.Frame(side, bg="#222", height=3).pack(fill="x")
        self.sel_title = tk.Label(side, text="", font=f(13, True), bg="white", anchor="w", justify="left",
                                  wraplength=SIDE_W - 8)
        self.sel_title.pack(fill="x", pady=(6, 0))
        self.sel_sub = tk.Label(side, text="", font=f(9), fg=GRAY, bg="white", anchor="w")
        self.sel_sub.pack(fill="x")
        self.tbl = tk.Frame(side, bg="white")
        self.tbl.pack(fill="x", pady=(4, 0))
        self.tbl.grid_columnconfigure(0, weight=1)
        self.cells: List[List[tk.Label]] = []
        self.sel_notes = tk.Label(side, text="", font=f(9), fg=GRAY, bg="white", anchor="w", justify="left",
                                  wraplength=SIDE_W - 8)
        self.sel_notes.pack(fill="x", pady=(6, 0))
        self.legend = tk.Label(side, text="", font=f(9), fg="#444", bg="white", anchor="w", justify="left",
                               wraplength=SIDE_W - 8)
        nxt = tk.Frame(side, bg="white")
        nxt.pack(side="bottom", fill="x", pady=(0, 2))
        self.legend.pack(side="bottom", fill="x", pady=(0, 6))
        self.next_btns: Dict[str, tk.Button] = {}
        for k, t, cmd in (("supply", "この製品の供給を見る（5画面の供給）", lambda: self.open_cockpit("supply")),
                          ("cash", "この計画の資金を見る（5画面の資金）", lambda: self.open_cockpit("cash")),
                          ("evidence", "入力の根拠を見る", self.open_evidence)):
            b = tk.Button(nxt, text=t, font=f(10, True), fg=GREEN, bg="white", relief="solid", bd=1, pady=4, command=cmd,
                          state="disabled")
            b.pack(fill="x", pady=2)
            self.next_btns[k] = b
        self.legend.config(text="線：緑は製品、青は原料。太さは出荷の量\n丸：青は原料、緑は工場、灰は倉庫とDC、黄は販路。"
                                "大きさは週末の在庫の量\n赤い丸：週末の未納の量\n太さと大きさの基準は、2つの案で同じ")

    def _build_matrix(self, body):
        """事業の地図：世界地図の上に重ねる（世界地図の大きさは変えない）。"""
        self.mx = tk.Frame(body, bg="white")
        side = tk.Frame(self.mx, bg="white", width=SIDE_W)
        side.pack(side="right", fill="y", padx=(12, 0))
        side.pack_propagate(False)
        left = tk.Frame(self.mx, bg="white", highlightbackground="#c9d3d0", highlightthickness=1)
        left.pack(side="left", fill="both", expand=True)
        two = tk.Frame(left, bg="white")               # 上の 1 行：選んだ週末と、計画の最後の週末
        two.pack(fill="x", padx=12, pady=(6, 0))
        self.mx_now, self.mx_end = (tk.Label(two, text="", font=f(14, True), bg="white", fg=GREEN, anchor="w") for _ in range(2))
        self.mx_now.pack(side="left")
        self.mx_end.pack(side="left", padx=(36, 0))
        two = tk.Frame(left, bg="white")               # 次の 1 行：色の数と、色が見ている期間
        two.pack(fill="x", padx=12, pady=(0, 4))
        self.mx_head, self.mx_span = (tk.Label(two, text="", font=f(10, b), bg="white", fg=c, anchor="w", justify="left")
                                      for b, c in ((True, "#222"), (False, GRAY)))
        self.mx_head.pack(side="left")
        self.mx_span.pack(side="left", padx=(16, 0))
        Legend(left, self.plan["matrix"]["lookahead"]).pack(side="bottom", fill="x", padx=12, pady=(4, 6))
        self.grid_ = MatrixGrid(left, self.plan, self.axes, self.pick_cell)
        self.grid_.pack(fill="both", expand=True, padx=12)
        tk.Frame(side, bg="#222", height=3).pack(fill="x")
        lab = lambda size, bold=False, fg="#222": tk.Label(side, text="", font=f(size, bold), fg=fg, bg="white", anchor="w",
                                                           justify="left", wraplength=SIDE_W - 8)
        self.mx_title, self.mx_sub, self.mx_state = lab(13, True), lab(9, fg=GRAY), lab(10, True)
        self.mx_title.pack(fill="x", pady=(6, 0))
        self.mx_sub.pack(fill="x")
        self.mx_state.pack(fill="x", pady=(6, 0))
        self.mx_tbl = tk.Frame(side, bg="white")
        self.mx_tbl.pack(fill="x", pady=(6, 0))
        self.mx_tbl.grid_columnconfigure(0, weight=1)
        self.mx_cells: List[List[tk.Label]] = []
        self.mx_notes = lab(9, fg=GRAY)
        self.mx_notes.pack(fill="x", pady=(6, 0))
        self.mx_next = tk.Frame(side, bg="white")
        self.mx_btns: Dict[str, tk.Button] = {}
        for k, t, cmd in (("map", "このマスの地図を見る", self.open_map),
                          ("supply", "この製品の供給を見る（5画面の供給）", self.open_cell_supply)):
            b = tk.Button(self.mx_next, text=t, font=f(10, True), fg="white" if k == "map" else GREEN,
                          bg=GREEN if k == "map" else "white", relief="solid", bd=1, pady=4, command=cmd)
            b.pack(fill="x", pady=2)
            self.mx_btns[k] = b
        self.matrix: Optional[VX.Matrix] = None

    def _build_maps(self):
        m = self.plan["map"]
        names = {n["node_id"]: VMAP.name(self.plan, n["node_id"]) for n in self.plan["nodes"]}
        names.update({"inset:" + x["id"]: x["name"] for x in m["insets"]})
        self.nemap = NEMap()
        common = dict(bare=True, theme=MAP_THEME, node_colours=NODE_COLOURS, names=names, hide_supply_point=True,
                      number=self._number, on_pick=self._picked, nemap=self.nemap)
        self.inside: Dict[str, List[str]] = {}         # 小窓 -> その範囲の拠点（地図を読んでから決まる）
        self.main_opt = MapOptions(places={"inset:" + x["id"]: x["box"] for x in m["insets"]}, **common)
        self.main = WorldMapPanel(self.mapbox, self.main_opt)
        self.main.pack(fill="both", expand=True)
        self.insets: List[tuple] = []
        for i, x in enumerate(m["insets"]):
            w, h = INSET_SIZES.get(i, INSET_SIZES[1])
            fr = tk.Frame(self.mapbox, bg=GREEN, width=w, height=h, padx=1, pady=1)
            fr.pack_propagate(False)
            tk.Label(fr, text=f"{x['name']}（拡大）", font=f(9, True), bg=GREEN, fg="white", anchor="w", padx=6).pack(fill="x")
            pn = WorldMapPanel(fr, MapOptions(fixed_box=x["box"], **common))
            pn.pack(fill="both", expand=True)
            self.insets.append((x, fr, pn))

    def panels(self) -> List[WorldMapPanel]:
        return [self.main] + [pn for _x, _f, pn in self.insets]

    def _place_insets(self):
        """拠点と線に重ならない角を、地図の上の位置から選ぶ。"""
        self.update_idletasks()
        W, H = self.main.winfo_width(), self.main.winfo_height()
        tr = self.main.ax.transData
        seg = [np.linspace(tr.transform(a), tr.transform(b), 60) for a, b in self.main._segs]
        pts = np.concatenate(seg) if seg else np.zeros((0, 2))
        free = {"se": (1, 0), "nw": (0, 1), "sw": (0, 0), "ne": (1, 1)}
        for x, fr, _pn in self.insets:
            w, h = int(fr.cget("width")), int(fr.cget("height"))

            def hits(c):
                rx, ry = free[c]
                x0, y0 = rx * (W - w), ry * (H - h)
                return int(((pts[:, 0] >= x0) & (pts[:, 0] <= x0 + w) & (pts[:, 1] >= y0) & (pts[:, 1] <= y0 + h)).sum())
            c = min(free, key=hits)
            rx, ry = free.pop(c)
            fr.place(relx=rx, rely=1 - ry, anchor=c, x=-8 if rx else 8, y=8 if ry else -8)
            fr.lift()
            _pn.update_idletasks()
            _pn.go("Nodes")                            # 大きさが決まってから、範囲を合わせる
        self._placed = True

    # ── 読み込み ──────────────────────────────────────────────────────
    def reload(self):
        """全部を読み直す（前の読み込みが途中なら、止めて捨てる）。読み終わるまで、数字は出さない。"""
        self._cancel.set()
        self._gen += 1
        self._boundary = None
        gen, cancel, q = self._gen, threading.Event(), queue.Queue()
        self._cancel, self.data, self.load_seconds = cancel, {}, {}
        self.pause()
        self._show()
        opts = list(self.plan["results"])
        first = RS.option_of(self.plan, self.ctx.sel)
        opts.sort(key=lambda o: o != first)
        labels = {k: b.cget("text") for k, b in self.btns.get("option", {}).items()}

        def work():
            t0 = time.perf_counter()
            for i, o in enumerate(opts):
                q.put(("say", f"読み込みと照合：{labels.get(o, '')}（{i + 1}/{len(opts)}）"))
                try:
                    d = load_option(self.plan, o, labels.get(o, ""), gen, cancel, self._loader)
                except PS.PsiCancelled:
                    return
                except Exception as e:                 # 読み込みの外の誤りも、数字を出さずに理由を出す
                    d = {"cases": {}, "values": {}, "problems": [f"読み込めなかった：{type(e).__name__} {e}"]}
                q.put(("data", (o, d, time.perf_counter() - t0)))
            q.put(("say", ""))
        threading.Thread(target=work, daemon=True).start()
        self.after(80, self._poll, gen, q)

    def _poll(self, gen, q):
        if gen != self._gen:
            return
        while not q.empty():
            k, x = q.get()
            if k == "say":
                self.status.config(text=x)
            else:
                self.data[x[0]], self.load_seconds[x[0]] = x[1], x[2]
                self._show()
        if len(self.data) < len(self.plan["results"]):
            self.after(80, self._poll, gen, q)
        else:
            self.status.config(text=self.plan["matrix"]["start_problem"])

    def loaded(self) -> bool:
        return len(self.data) == len(self.plan["results"])

    def destroy(self):
        self._cancel.set()
        self._gen += 1
        self.pause()
        if self._sync:
            self.after_cancel(self._sync)
            self._sync = None
        super().destroy()

    # ── 今の文脈 ──────────────────────────────────────────────────────
    @property
    def option(self) -> str:
        return RS.option_of(self.plan, self.ctx.sel)

    def now(self) -> Optional[dict]:
        """The data of the selected premise when its numbers may be shown, else None."""
        d = self.data.get(self.option)
        return d if d and not d["problems"] else None

    def case(self):
        return self.now()["cases"][self.ctx.focus]

    def _number(self, nid: str, w: int):
        d = self.now()
        if d is None:
            return "", False
        mc = d["cases"][self.ctx.focus]
        if nid.startswith("inset:"):
            return VMAP.group_number(mc, self.ctx.product, self.inside.get(nid[6:], []), w)
        return VMAP.node_number(mc, self.ctx.product, nid, w)

    # ── 操作 ──────────────────────────────────────────────────────────
    def set_option(self, option: str):
        if self.plan["results_premise"]:
            self.set_premises(dict(self.ctx.sel, **{self.plan["results_premise"]: option}))

    def set_premises(self, sel: Dict[str, str], from_cockpit: bool = False):
        self.ctx.sel = PL.check_selection(self.plan, sel)
        self._show(sync=not from_cockpit)

    def set_focus(self, focus: str):
        self.ctx.focus = focus
        self._show()

    def set_product(self, product: str, from_cockpit: bool = False):
        self.ctx.product = product
        self._show(sync=not from_cockpit)

    def select(self, what: Optional[tuple]):
        self.ctx.selected = what
        if what and what[0] == "node" and what[1] in {c.channel for c in self.axes.columns}:
            self.ctx.channel = what[1]                 # 販路だけが、起点のマスを変える
        if self.view == MAP:
            for pn in self.panels():
                pn.select(what)
        self._texts()
        self._later_sync()

    def _picked(self, what):
        if what is not None:                           # 何も無い所を押しても、選んだ所は残す
            self.select(what)
        else:
            self.select(self.ctx.selected)

    def _user_week(self, i: int):
        self.pause()
        if self.loaded():
            self.status.config(text="")
        self.set_week(i)

    def step(self, d: int):
        if self.now():
            self._user_week(max(0, min(self.ctx.week + d, len(self.case().weeks) - 1)))

    def go_mark(self, mark: dict):
        self._user_week(mark["i"])
        self.status.config(text=mark["note"])

    def set_week(self, i: int):
        if not self.now():
            return
        self.ctx.week = i
        if self.view == MAP:
            for pn in self.panels():
                pn.set_week(i)
        self.axis.show(i)
        self._texts()
        if not self._playing:
            self._later_sync()

    # ── 事業の地図 ─────────────────────────────────────────────────────
    def show_view(self, view: str):
        """事業の地図か世界地図へ。案・週・前提・製品・起点のマスは、そのまま。"""
        self.pause()
        self.view = view
        if view == MATRIX:
            self.mx.place(x=0, y=0, relwidth=1, relheight=1)
            self.mx.lift()
        else:
            self.mx.place_forget()
        self._show()

    def pick_cell(self, product: str, channel: str):
        """マスを押した：起点のマスにし、地図で見る所もその販路にする。"""
        self.pause()
        self.ctx.product, self.ctx.channel, self.ctx.selected = product, channel, ("node", channel)
        self._show()

    def _cell_ready(self) -> bool:
        c = self.matrix.cells.get((self.ctx.product, self.ctx.channel)) if self.matrix else None
        return self.now() is not None and c is not None and c.lots is not None

    def open_map(self):
        if self._cell_ready():
            self.ctx.selected = ("node", self.ctx.channel)
            self.show_view(MAP)

    def open_cell_supply(self):
        if self._cell_ready() and self.loaded():
            self.pause()
            self.ctx.selected = ("node", self.ctx.channel)
            self.open_cockpit("supply")

    def _draw_matrix(self):
        """今の文脈のマス・上の 1 行・横の欄。数を出せないときは、前の数を残さず理由だけ。"""
        c, plan, d = self.ctx, self.plan, self.now()
        if d is not None:
            m = VX.build(plan, self.axes, d["cases"], c.focus, c.week)
        else:
            bad = self.data.get(self.option)
            own = VX.problems(plan, self.axes)
            m = VX.unshown(self.axes, own + (["計算結果を読み込み、5画面の数字と照らしている"] if bad is None else bad["problems"]),
                           waiting=bad is None and not own)
        self.matrix = m
        self.mx_head.config(text=m.headline if self.axes.columns else "事業の地図を出せない")
        for lb, t in ((self.mx_now, m.now_text), (self.mx_end, m.end_text), (self.mx_span, m.span_text)):
            lb.config(text=t)
        self.grid_.show(m, (c.product, c.channel))
        k = m.cells.get((c.product, c.channel))
        self.mx_title.config(text=VX.title(plan, c.product, c.channel) if k else "")
        self.mx_sub.config(text=VMAP.week_text(d["cases"][c.focus].weeks[c.week]) if d is not None and not m.reasons else "")
        red = k is not None and k.state == VX.RED
        rows, notes, units = [], [], 1.0
        if m.reasons:
            say = "数字を出さない理由" if m.headline[:len(VX.WAITING)] != VX.WAITING else VX.WAITING
            notes = m.reasons[:8]
        else:
            say = f"{VX.SIGNS[k.state]} {k.say}"
            rows, units = VX.side_rows(d["cases"], c.product, c.channel, c.week), d["cases"][c.focus].units_per_lot
            notes = [k.reason] + (["未納：その週末までに求められて、まだ届いていない量"] if rows and not red else [])
        self.mx_state.config(text=say, fg=RED if red else "#222")
        self.mx_notes.config(text="\n".join("・" + x for x in notes))
        self._fill(self.mx_tbl, self.mx_cells, rows, units)
        if not rows:
            self.mx_tbl.config(height=1)               # 行が無くなっても、枠は前の高さのまま残るので
        if self._cell_ready():                         # モデルに無い組・未算定からは、進む操作を出さない
            self.mx_btns["supply"].config(state="normal" if self.loaded() else "disabled")
            if not self.mx_next.winfo_manager():
                self.mx_next.pack(side="bottom", fill="x", pady=(0, 2))
        else:
            self.mx_next.pack_forget()

    def toggle_play(self):
        if self._playing:
            self.pause()
        elif self.now():
            self._playing = True
            self.play_btn.config(text="■ 停止")
            self._tick()

    def pause(self):
        was, self._playing = self._playing, False
        if self._after:
            self.after_cancel(self._after)
            self._after = None
        if self.winfo_exists():
            self.play_btn.config(text="▶ 再生")
            if was:
                self._later_sync()

    def _tick(self):
        self._after = None
        if not self._playing or not self.now():
            return
        if self.ctx.week >= len(self.case().weeks) - 1:
            self.pause()
            return
        self.set_week(self.ctx.week + 1)
        self._after = self.after(SPEED_MS, self._tick)

    def toggle_explain(self):
        shut = self.explain.winfo_manager() != ""
        for w in (self.question, self.explain):
            w.pack_forget() if shut else w.pack(fill="x")
        self.say_btn.config(text="説明を出す" if shut else "説明を閉じる")

    # ── 描く ──────────────────────────────────────────────────────────
    def _paint_buttons(self):
        on = {"option": self.option, "focus": self.ctx.focus, "product": self.ctx.product, "view": self.view}
        for k, bs in self.btns.items():
            for o, b in bs.items():
                b.config(bg=GREEN if o == on[k] else "white", fg="white" if o == on[k] else GREEN)

    def _show(self, sync: bool = True):
        """文脈か読み込みが変わった後に、全部を描き直す。数字を出せないときは、前の数字を消して理由を出す。"""
        t = time.perf_counter()
        self._paint_buttons()
        d = self.now()
        if self.evidence_win is not None and (d is None or self._evidence_of != self.option):
            self.evidence_win.destroy()                # 前の前提の根拠を残さない
            self.evidence_win = None
        if d is None:
            self.pause()
            bad = self.data.get(self.option)
            for pn in self.panels():
                pn.set_current_plan("")
                pn.clear_flows()
            for _x, fr, _p in self.insets:
                fr.place_forget()
            self._shown_key, self._placed = None, False
            self.axis.set([], [])
            self.reason.config(text="計算結果を読み込み、5画面の数字と照らしています…\n照合が全部通ってから、地図に数字を出します" if bad is None else
                               "照合が通らないので、数字を出しません\n\n" + "\n".join("・" + x for x in bad["problems"][:8]))
            self.reason.place(relx=0.5, rely=0.5, anchor="center")
            self.reason.lift()
            self._texts()
        else:
            self.reason.place_forget()
            self._set_axis(d["cases"][self.ctx.focus])
            if self.view == MAP:                       # 見えていない地図は、開いたときに描く
                self._show_maps(d)
            self._texts()
        if self.view == MATRIX:
            self.grid_.reveal(self.ctx.product, self.ctx.channel)
        self._enable()
        self.last_switch_seconds = time.perf_counter() - t
        if sync:
            self._later_sync()

    def _set_axis(self, mc):
        if self.axis.weeks != mc.weeks:
            self.axis.set(mc.weeks, self.plan["map"]["marks"])
            if self.ctx.week == 0 and self.axis.marks:
                self.ctx.week = self.axis.marks[0]["i"]
        self.ctx.week = min(self.ctx.week, len(mc.weeks) - 1)
        self.axis.show(self.ctx.week)

    def _show_maps(self, d):
        mc = d["cases"][self.ctx.focus]
        p = self.ctx.product
        key = (mc.flows.plan_id, p)
        if key != self._shown_key:
            sc = VMAP.scales(d["cases"], p)
            first = self.main.layout is None
            for pn in self.panels():
                pn._scales = sc
                pn._week = self.ctx.week
                if pn.layout is None or pn.model_dir != os.path.abspath(mc.model_dir):
                    pn.flows = None
                    pn._sku_var.set(p)
                    if first and pn is self.main:
                        self._inside(mc)
                    pn.load_default(os.path.join(mc.model_dir, "node_master.csv"))
                pn._sku_var.set(p)
                pn.set_current_plan(mc.flows.plan_id)
                pn.set_flows(mc.flows.plan_id, mc.flows, week=self.ctx.week)
            self._shown_key = key
        if not self._placed:
            self._place_insets()
        for pn in self.panels():
            pn.select(self.ctx.selected)
            if pn._week != self.ctx.week:              # 事業の地図で週を動かした後
                pn.set_week(self.ctx.week)

    def _inside(self, mc):
        """小窓の範囲に入る拠点（本図では、名前と数字を場所の 1 つの名前にまとめる）。"""
        from wom.worldmap_ne.flows import MapLayout
        nodes = MapLayout.load(mc.model_dir).nodes
        for x in self.plan["map"]["insets"]:
            lon0, lat0, lon1, lat1 = x["box"]
            self.inside[x["id"]] = [n for n, nd in nodes.items() if lon0 <= nd.lon <= lon1 and lat0 <= nd.lat <= lat1]
            self.main_opt.hidden_text.update(self.inside[x["id"]])

    def _enable(self):
        ok = self.now() is not None
        self.next_btns["evidence"].config(state="normal" if ok else "disabled")
        for k in ("supply", "cash"):                   # 5 画面は、全部の需要を読んでから（前提の切り替えのため）
            self.next_btns[k].config(state="normal" if ok and self.loaded() else "disabled")

    def _texts(self):
        d, c, plan = self.now(), self.ctx, self.plan
        if self.view == MATRIX:
            self._draw_matrix()
            if d is not None:                          # 横の欄は、世界地図を開いたときに作り直す
                w = d["cases"][c.focus].weeks[c.week]
                self.week_lbl.config(text=VMAP.week_text(w))
                self.question.config(text="どの製品が、どの販路に届かないか（行と列の位置は、週や案を変えても変わらない）")
                self.explain.config(text=VMAP.explain(plan, d["cases"], c.focus, c.product, None, c.week))
                return
        if d is None:
            self.week_lbl.config(text="―")
            self.question.config(text="")
            self.explain.config(text="")
            self.sel_title.config(text="")
            self.sel_sub.config(text="")
            self.sel_notes.config(text="")
            self._table([], 1.0)
            return
        cs, mc = d["cases"], d["cases"][c.focus]
        w = mc.weeks[c.week]
        self.week_lbl.config(text=VMAP.week_text(w))
        first = c.product == plan["map"]["product"]
        self.question.config(text=f"問い：{plan['map']['question']}" if plan["map"]["question"] and first else
                             f"見ているもの：{VMAP.product_name(plan, c.product)}の、2つの案の計画の結果")
        self.explain.config(text=VMAP.explain(plan, cs, c.focus, c.product, c.selected, c.week))
        self.sel_title.config(text=VMAP.selected_name(plan, c.selected))
        self.sel_sub.config(text=f"{VMAP.product_name(plan, c.product)}　{VMAP.week_text(w)}" if c.selected else "")
        self.sel_notes.config(text="\n".join("・" + x for x in VMAP.selected_notes(plan, mc, c.product, c.selected)))
        self._table(VMAP.table(cs, c.product, c.selected, c.week), mc.units_per_lot)

    def _table(self, rows, units):
        self._fill(self.tbl, self.cells, rows, units)

    def _fill(self, tbl, cells, rows, units):
        """2 つの案の表。数は lot と個、文字（週のラベルなど）はそのまま。"""
        plan, foc = self.plan, self.ctx.focus
        names = plan["map"]["case_names"]
        lines = [("lot（個）", names.get(plan["base_case"], plan["base_case"]), names.get(plan["case"], plan["case"]), "差")]
        for t, b, c in rows:
            if isinstance(b, str):
                lines.append((t, b, c, ""))
                continue
            lines.append((t,) + tuple(f"{x:,}\n({int(round(x * units)):,})" for x in (b, c)) + (f"{c - b:+,}" if c != b else "0",))
        if not rows:
            lines = []
        while len(cells) > len(lines):
            for lb in cells.pop():
                lb.destroy()
        while len(cells) < len(lines):
            r = len(cells)
            row = [tk.Label(tbl, bg="white", justify="left" if j == 0 else "right", anchor="w" if j == 0 else "e",
                            wraplength=132 if j == 0 else 78, padx=4, pady=2) for j in range(4)]
            for j, lb in enumerate(row):
                lb.grid(row=r, column=j, sticky="nsew", pady=(0, 1))
            cells.append(row)
        for i, (line, row) in enumerate(zip(lines, cells)):
            red = i > 0 and "未納" in line[0]
            for j, (t, lb) in enumerate(zip(line, row)):
                here = j == (1 if foc == BASE else 2)
                lb.config(text=t, font=f(9 if i == 0 or j == 0 else 10, i == 0 or here), bg=LIGHT if here else "white",
                          fg=RED if red and j in (1, 2) and not t.startswith(("0", "なし")) else "#222" if i or here else GRAY)

    # ── 5 画面との往復 ─────────────────────────────────────────────────
    def _view(self) -> dict:
        f_ = self.ctx.focus
        vals = {k: {o: d["values"][k] for o, d in self.data.items()} for k in (BASE, CASE)}
        if not hasattr(self, "_vals") or self._vals[0] != self._gen:
            self._vals = (self._gen, vals, {f"{k}:{o}": v for k, x in vals.items() for o, v in x.items()})
        _g, vals, both = self._vals
        return {"plan": self.plans[f_], "values": vals[f_], "sel": self.ctx.sel, "scale_values": both,
                "judged": (self.plan, vals[CASE]) if f_ == BASE else None}

    def link_text(self, screen: str, sel: Dict[str, str]) -> str:
        """5 画面の上の帯。需要の条件は、5 画面が今選んでいる前提 sel から（その画面の数字と、いつも同じ条件になる）。"""
        c, plan = self.ctx, self.plan
        names, pid = plan["map"]["case_names"], self.plans[c.focus]["case"]
        w = self.axis.weeks[c.week] if self.axis.weeks else ""
        prem = next((o["label"] for p in plan["premises"] if p["id"] == plan["results_premise"] for o in p["options"]
                     if o["id"] == RS.option_of(plan, sel)), "")
        s = (f"表示中の案：{'基準の案' if c.focus == BASE else '増産の案'}（{names.get(pid, pid)}）　需要：{prem}　"
             f"製品：{VMAP.product_name(plan, c.product)}　選んだ所：{VMAP.selected_name(plan, c.selected)}　週：{VMAP.week_text(w) if w else '―'}")
        if not self.loaded():
            s += "　【地図は読み込み中】"
        elif self.now() is None:
            s += "　【地図は、この需要の数字を出していない（照合が通らない）】"
        if screen == "cash":
            s += "\n事業全体の資金（製品や販路ごとの資金ではない）"
        elif screen != "supply":
            s += "\nこの画面の数字は、製品や週で絞っていない"
        return s

    def open_cockpit(self, screen: str):
        if not (self.now() and self.loaded()):
            return
        self.pause()
        if self.cockpit is None:
            top = self.cockpit_win = tk.Toplevel(self)
            top.title("経営コックピット — 画面は5つ、計画は1つ（地図のデモから）")
            top.geometry(self.winfo_toplevel().geometry())
            top.protocol("WM_DELETE_WINDOW", self.close_cockpit)
            self.cockpit = PlanCockpit(top, self.plan["folder"], link={
                "text": self.link_text, "back": self.back, "view": self._view(),
                "premise": lambda sel: self.set_premises(sel, from_cockpit=True),
                "product": lambda p: self.set_product(p, from_cockpit=True),
                "boundary": lambda b: setattr(self, "_boundary", b)}, values={k: None for k in self.plan["results"]},
                boundary=self._boundary)
        self.cockpit_win.deiconify()
        self._push()
        self.cockpit.show(screen)
        self.cockpit_win.lift()
        self.cockpit_win.focus_force()
        if screen == "supply":
            self.cockpit.show_chosen()

    def _later_sync(self):
        """5 画面が開いているとき、少し後に同じ文脈へそろえる（続けて動かす間は、最後の 1 回だけ）。"""
        if self.cockpit is None:
            return
        if self._sync:
            self.after_cancel(self._sync)
        self._sync = self.after(SYNC_MS, self._push)

    def _push(self):
        if self._sync:
            self.after_cancel(self._sync)
            self._sync = None
        if self.cockpit is None:
            return
        if not (self.now() and self.loaded()):         # 数字を出せない前提・読み直しの途中：前の数字を残さない
            self.close_cockpit()
            return
        c = self.ctx
        w = self.axis.weeks[c.week]
        self.cockpit.set_view(self._view(), c.product, w, VMAP.week_text(w),
                              c.selected[1] if c.selected and c.selected[0] == "node" else None)

    def back(self):
        """地図に戻る：文脈（案・製品・所・週）は、この画面が持っているので、そのまま。"""
        top = self.winfo_toplevel()
        top.deiconify()
        top.lift()
        top.focus_force()

    def close_cockpit(self):
        if self.cockpit_win is not None:
            self.cockpit_win.destroy()
        self.cockpit = self.cockpit_win = None

    # ── 入力の根拠 ──────────────────────────────────────────────────────
    def open_evidence(self):
        d = self.now()
        if d is None:
            return
        if self.evidence_win is not None:
            self.evidence_win.destroy()
        self._evidence_of = self.option
        top = self.evidence_win = tk.Toplevel(self, bg="white")
        top.title("入力の根拠（読むだけ）")
        top.geometry("900x560")
        tk.Label(top, text="この差の出発点になっている入力", font=f(15, True), bg="white", anchor="w").pack(
            fill="x", padx=24, pady=(16, 4))
        for h, lines in VMAP.evidence(self.plan, d["cases"], self.plan["results"][self.option]["workspace"]):
            tk.Frame(top, bg="#222", height=2).pack(fill="x", padx=24, pady=(8, 4))
            tk.Label(top, text=h, font=f(11, True), bg="white", anchor="w").pack(fill="x", padx=24)
            for x in lines:
                tk.Label(top, text="・" + x, font=f(10), bg="white", anchor="w", justify="left", wraplength=840).pack(
                    fill="x", padx=24, pady=(2, 0))
        tk.Button(top, text="地図に戻る", font=f(10, True), fg="white", bg=GREEN, relief="flat", padx=14, pady=5,
                  command=lambda: (top.destroy(), self.back())).pack(anchor="w", padx=24, pady=16)


def launch(plan_dir: Optional[str] = None) -> None:
    """Entry point of `python -m main --demo-map --plan <計画のフォルダ>`."""
    root = tk.Tk()
    root.title("地図と経営コックピット — 計画の結果の再生")
    root.geometry("1440x900")
    if not plan_dir:
        plan_dir = filedialog.askdirectory(title="計画のフォルダ（data/plans/<計画>）を選ぶ") or ""
    try:
        MapDemo(root, plan_dir)
    except PlanError as e:
        root.withdraw()
        from tkinter import messagebox
        messagebox.showerror("計画のフォルダを読めない", str(e))
        root.destroy()
        return
    root.mainloop()
