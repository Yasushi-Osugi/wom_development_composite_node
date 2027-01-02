# -*- coding: utf-8 -*-
"""
経営コックピット「画面は 5 つ、計画は 1 つ」の画面（設計 §6、段2「モノの動きが見える」）。表を並べるだけで、計算しない
（view_model.build の結果をそのまま出す）。起動は `python -m main --cockpit-plan --plan <計画のフォルダ>`。

    上        題名と期間／見直す判断の件数／タブ（見直す件数）／共通の前提（ボタン）
              赤い帯（見直す判断を 1 件 1 行：問い｜なぜ問題か｜なぜ見直すか。問いを押すと、その画面へ移る）
    全体      結論の 1 文／5 つの数字と、最初の前提との差／左に「お金」、右に「モノ」／4 つの計画のカード
    資金      全期間の資金の累計（間接部門の費用を入れる前と後）、不足の中身、金額の流れ（売上から残る利益まで）、判断
    人員とAI  この計画を支える判断の一覧（図は次の段）
    需要      販路ごとの売上・粗利・粗利率（四半期）、四半期の表（見る値を選ぶ）、市場の表（期間を選ぶ。段4）、
              販路ごとのまとめ（販路の利益まで）、年ごとの売上、判断
    供給      数量編（製品ごとに、工場から販路までの週ごとの数量。段3）、モノの流れ、需給の釣り合い、工場の稼働率と出荷、工場の出荷時点の粗利、判断

図を足す・並べ替えるときは、charts.py に描く関数を足し、下の節の表（CASH_SECTIONS・SUPPLY_SECTIONS・
DEMAND_SECTIONS・OVERVIEW_SECTIONS）の行を足すか並べ替える。節は「題・説明・図（か表）・補足・注意」の形を共通に持つ。

計算結果は起動の後に裏で 1 回だけ読む（results.load_all。需要ごとに、計画も子プロセスで回す）。読み込みには世代があり、
古い読み込みの結果は捨てる。前提の切り替えは、読んだ結果から表を作り直し、見えている
画面の図だけを描き直す（ほかの画面は、文も図も、開いたときに作る）。文は変わったものだけを替え（_set）、図は軸を残して
中身だけを描き直す（charts._begin）。目盛は全部の選択肢が収まる範囲に固定している。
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
from wom.plan_cockpit import psi as PS
from wom.plan_cockpit import results as RS
from wom.plan_cockpit import view_boundary as VB
from wom.plan_cockpit import view_model as VM
from wom.plan_cockpit import view_quarters as VQ

GREEN = "#0b4f46"
TEAL = "#0e7c6b"
GOOD = "#1a7f5a"
LIGHT = "#e6f0ee"
RED = "#b3261e"
YELLOW = "#f9d25b"
GRAY = "#666666"
BLUE = "#33539e"
FONT = "Yu Gothic UI"
PROBLEM_HEAD, REASON_HEAD = "なぜ問題か：", "なぜ見直すか："
DECISION_STYLE = {"question": (11, True, "#000000"), "problem": (9, True, "#222"), "reason": (9, False, RED),
                  "note": (9, False, "#444"), "owner": (9, False, "#444")}
LATER_MS = 80                  # 窓の下に隠れている図を描くまでの間（ミリ秒）
RIGHT_W = 540                 # 右の判断の欄の幅（中身より広く固定する。中身で幅が動くと、左の図が描き直しになる）
BAND_HEAD = ("問い（押すと、判断の欄へ）", "なぜ問題か", "なぜ見直すか")
STATE_STYLE = {"見直す": (RED, "white"), "決定": (GREEN, "white"), "条件待ち": (YELLOW, "#222"),
               "未検討": ("#e3e6e5", "#222"), "今は不要": ("#e3e6e5", "#222")}


def f(size: int, bold: bool = False):
    return (FONT, size, "bold") if bold else (FONT, size)


def _month(w):
    return VM.month(w)


# 節の表：(view model の鍵, 描く関数 か "table" か "choice"（ボタンで選ぶ表）, 図の高さ px)。並べ替え・追加はここだけ。
OVERVIEW_SECTIONS = [("money", lambda fig, d: CH.draw_cash_overview(fig, d, _month), 330),
                     ("goods", CH.draw_goods_overview, 360)]
CASH_SECTIONS = [("waterfall", CH.draw_waterfall, 280),       # 資金の累計と不足の中身の下
                 ("ccc", CH.draw_days, 260), ("ccc_table", "choice", 0),
                 ("npv", "choice", 0), ("npv_chart", CH.draw_pv, 260)]
# 資金の画面の一番下「判断の境目」（窓の幅いっぱい。前もって計算した束を読むだけ）
BOUNDARY_SECTIONS = [("boundary", "table", 0), ("boundary_q1", CH.draw_boundary, 300), ("boundary_q1t", "table", 0),
                     ("boundary_q1s", "table", 0), ("boundary_q2", "table", 0), ("boundary_q2d", "table", 0)]
DETAIL = "内訳を見る"                          # 表のセルから開く内訳（表の links）
SUPPLY_SECTIONS = [("quantity", "quantity", 0),       # 先頭の数量編は、判断の一覧と並べて一番上に置く
                   ("balance", CH.draw_balance, 330), ("util_ship", CH.draw_util_ship, 320),
                   ("factory_gp", CH.draw_factory_gp, 250)]
DEMAND_SECTIONS = [("revenue", CH.draw_stack, 260), ("gross_profit", CH.draw_stack, 260),
                   ("gp_rate", CH.draw_rate, 230), ("quarters", "choice", 0), ("markets", "choice", 0),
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
    out = [list(d["head"])] + [list(r) for r in d["rows"]]
    for i, j, _key in d.get("links", []):
        out[i][j] += "\n" + DETAIL
    return out


def section_texts(d: Optional[dict]) -> dict:
    """The texts of a section around its figure."""
    d = d or {}
    extra = [x for x in (d.get("conclusion"), d.get("rates"), d.get("total") if isinstance(d.get("total"), str) else None,
                         d.get("order_text"), d.get("note")) if x]
    return {"title": d.get("title", ""), "sub": d.get("sub", ""), "extra": "　".join(extra),
            "notes": "\n".join("※" + x for x in d.get("notes", []) or [])}


def quantity_item(q: Optional[dict], product: Optional[str] = None) -> Optional[dict]:
    """数量編の、いま出す製品（選んでいなければ、最初に開く製品）。"""
    if not q or not q.get("computed"):
        return None
    by = {it["id"]: it for it in q["items"]}
    return by.get(product) or by[q["default"]]


def quantity_texts(q: Optional[dict], product: Optional[str] = None) -> dict:
    it = quantity_item(q, product)
    t = section_texts(q)
    t.update(sub=it["conclusion"].replace("。", "。\n") if it else "／".join((q or {}).get("reasons", [])), products=[x["name"] for x in q["items"]] if it else [],
             selected=it["name"] if it else "")
    return t


def flow_texts(fl: dict) -> List[str]:
    """モノの流れの文（画面に出す順）。"""
    out = [fl["material"] or "原料", f"{fl['in_per_week']}\n→", f"{fl['factory']}　{fl['status']}"]
    for x in fl["loads"]:
        out += [x["name"], x["text"]]
    out.append(fl["load_note"])
    out += [fl["inventory_title"]] + fl["inventory_lines"] + [fl["inventory_change"]]
    out.append(f"{fl['out_per_week']}\n→")
    for m in fl["markets"]:
        out += [f"{m['name']}　{m['per_week']}　{m['lt']}", m["channels"]]
    return out


def decision_labels(d: dict) -> List[tuple]:
    """判断の 1 件の文：[(種類, 文)]（画面に出す順）。"""
    return ([("state", d["state"]), ("question", f"{d['kind']}　{d['question']}")]
            + ([("problem", PROBLEM_HEAD + d["problem"])] if d["problem"] else [])
            + [("reason", REASON_HEAD + r) for r in d["reasons"]]
            + ([("note", d["note"])] if d["note"] else []) + [("owner", f"決める人：{d['owner']}")])


def band_texts(b: dict) -> List[str]:
    """赤い帯の 1 件の文：問いと行き先、なぜ問題か（どの製品の数字か）、なぜ見直すか。"""
    return [f"{b['question']}\n{b['goto']}", (b["subject"] + b["problem"]) if b["problem"] else "―", b["reason"]]


def kpi_note(k: dict) -> str:
    return k["delta"]["text"] if k.get("delta") else k["note"]


def kpi_color(k: dict) -> str:
    if k.get("delta"):
        return GOOD if k["delta"]["good"] else RED
    return RED if k["alert"] else GRAY


def _set(w, **kw) -> None:
    """部品の文や色を替える。前と同じ値なら触らない（触ると、同じ文でも画面全体の配置を計算し直す）。"""
    old = w.__dict__.setdefault("_shown_kw", {})
    new = {k: v for k, v in kw.items() if k not in old or old[k] != v}
    if new:
        w.config(**new)
        old.update(new)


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
        self.on_link = None                            # 表の links のセルを押したとき（鍵を渡す）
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
        _set(self.title, text=t["title"])
        _set(self.sub, text=t["sub"])
        _set(self.extra, text=t["extra"])
        _set(self.notes, text=t["notes"])
        if self.table is not None:
            self._fill_table(d)
        else:
            self.dirty = True

    def _fill_table(self, d):
        cells = table_cells(d) if d else []
        old, links = getattr(self, "cells", []), {(i, j): k for i, j, k in (d or {}).get("links", [])}
        if old and [len(r) for r in old] == [len(r) for r in cells] and links == self.links:   # 同じ形：文だけ替える
            for row, txts in zip(old, cells):
                for lb, txt in zip(row, txts):
                    _set(lb, text=txt)
            return
        for w in self.table.winfo_children():
            w.destroy()
        self.cells, self.links = [], links
        if not d:
            return
        for i, row in enumerate(cells):
            cl = []
            for j, txt in enumerate(row):
                bold = i == 0 or (i == len(cells) - 1 and "total" in d) or i == d.get("bold_row")
                lb = tk.Label(self.table, text=txt, font=f(9 if d.get("compact") else 10, bold), bg="#f3f5f4" if i == 0 else "white",
                              anchor="w" if j == 0 else "e", justify="left" if j == 0 else "right", padx=5 if d.get("compact") else 8, pady=2)
                lb.grid(row=i, column=j, sticky="nsew" if i == 0 else "ew")
                if (i, j) in links:
                    lb.config(fg=GREEN, cursor="hand2")
                    lb.bind("<Button-1>", lambda _e, k=links[i, j]: self.on_link and self.on_link(k))
                cl.append(lb)
            self.cells.append(cl)
        for j in range(len(self.cells[0])):
            self.table.grid_columnconfigure(j, weight=1)

    def units(self) -> list:
        """描く単位（数量編だけは、段ごと）。"""
        return [self]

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


def choice_texts(d: Optional[dict], chosen: Optional[Dict[str, str]] = None) -> dict:
    """The texts of a choice table (段4) for the chosen buttons."""
    ids, view = VQ.pick(d, chosen)
    t = section_texts(d)
    t.update(cells=[list(r) for r in view["cells"]] if view else [], selected=ids,
             buttons=[[o["label"] for o in gr["options"]] for gr in d["groups"]] if view else [])
    return t


class ChoiceTable(Section):
    """ボタンで見る所を選ぶ表（段4：販路の四半期・市場）。押すと、この表の文だけを替える。選びは前提を変えても残る。"""
    PER_ROW = 14                                       # ボタンを 1 行に並べる数

    def __init__(self, parent, key: str, height: int = 0, wrap: int = 820):
        super().__init__(parent, key, "table", height, wrap=wrap)
        self.chosen: Dict[str, str] = {}
        self.btns: Dict[str, Dict[str, tk.Label]] = {}
        self.bar = tk.Frame(self.frame, bg="white")
        self.bar.pack(fill="x", pady=(4, 0), before=self.table)

    def select(self, group: str, option: str):
        self.chosen[group] = option
        self._fill_table(self.data)

    def _buttons(self, d):
        groups = d["groups"] if d and d.get("views") else []
        shape = [(gr["key"], [(o["id"], o["label"]) for o in gr["options"]]) for gr in groups]
        if shape == getattr(self, "_shape", None):
            return
        self._shape = shape
        for w in self.bar.winfo_children():
            w.destroy()
        self.btns = {}
        for gr in groups:
            fr = tk.Frame(self.bar, bg="white")
            fr.pack(anchor="w", pady=(0, 4))
            tk.Label(fr, text=gr["label"], font=f(9, True), bg="white").grid(row=0, column=0, sticky="w", padx=(0, 8))
            many = len(gr["options"]) > 6
            self.btns[gr["key"]] = {}
            for i, o in enumerate(gr["options"]):
                b = tk.Label(fr, text=o["label"], font=f(9, True), padx=6 if many else 12, pady=3, cursor="hand2",
                             highlightbackground=GREEN, highlightthickness=1)
                b.grid(row=i // self.PER_ROW, column=1 + i % self.PER_ROW, padx=(0, 3), pady=(0, 2), sticky="ew")
                b.bind("<Button-1>", lambda _e, g=gr["key"], x=o["id"]: self.select(g, x))
                self.btns[gr["key"]][o["id"]] = b

    def _fill_table(self, d):
        self._buttons(d)
        ids, view = VQ.pick(d, self.chosen)
        for bs, x in zip(self.btns.values(), ids):
            for k, b in bs.items():
                _set(b, bg=GREEN if k == x else "white", fg="white" if k == x else GREEN)
        rows = view["cells"] if view else []
        old = getattr(self, "cells", [])
        if [len(r) for r in old] != [len(r) for r in rows]:
            for w in self.table.winfo_children():
                w.destroy()
            self.cells = old = []
            for i, row in enumerate(rows):
                old.append([])
                for j in range(len(row)):
                    lb = tk.Label(self.table, anchor="w" if j == 0 else "e", justify="left" if j == 0 else "right",
                                  padx=3 if d.get("compact") else 8, pady=2, bg="#f3f5f4" if i == 0 else "white")
                    lb.grid(row=i, column=j, sticky="nsew")
                    old[i].append(lb)
            for j in range(1, len(rows[0]) if rows else 0):
                self.table.grid_columnconfigure(j, weight=1)
        size = 9 if d and d.get("compact") else 10
        for i, (row, lbs) in enumerate(zip(rows, old)):
            for j, (txt, lb) in enumerate(zip(row, lbs)):
                _set(lb, text=txt, font=f(size, i in view["bold"] or j == view.get("bold_col")),
                     fg="#999999" if j == view["end_col"] else "#222")

    def texts(self) -> dict:
        out = super().texts()
        out["buttons"] = [[b.cget("text") for b in bs.values()] for bs in self.btns.values()]
        out["selected"] = [k for bs in self.btns.values() for k, b in bs.items() if b.cget("bg") == GREEN]
        return out


class _Panel:
    """数量編の 1 段の図（段ごとに別の図にして、見えている段から描く）。"""

    def __init__(self, parent):
        self.fig = Figure(figsize=(8.0, CH.PANEL_H / 100), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.fig, parent)
        self.frame = self.canvas.get_tk_widget()
        self.frame.config(width=600, height=CH.PANEL_H)
        self.data, self.dirty = None, False            # data：(節の表, 段の表)

    def fill(self, q: dict, panel: dict):
        if self.data is None or self.data[1] != panel or self.data[0]["ticks"] != q["ticks"]:
            self.data, self.dirty = (q, panel), True

    def draw(self):
        if self.dirty:
            CH.draw_quantity(self.fig, *self.data)
            self.canvas.draw_idle()
            self.dirty = False


class QuantitySection:
    """数量編（段3 §4.1）：製品のボタン、結論の文、縦に並ぶ段。製品を替えると、この節だけを描き直す。"""

    def __init__(self, parent, key: str, on_select, wrap: int = 820):
        self.key, self.data, self.on_select = key, None, on_select
        self.product: Optional[str] = None             # 押して選んだ製品（前提を変えても、そのまま）
        self.mark: Optional[tuple] = None              # (週, 週の文, 拠点)：地図で見ている週と拠点（接続デモ）。普段は無い
        self.btns: Dict[str, tk.Label] = {}
        self.panels: List[_Panel] = []
        self.shown: List[_Panel] = []
        fr = self.frame = tk.Frame(parent, bg="white")
        fr.pack(fill="x", pady=(10, 0))
        tk.Frame(fr, bg="#222", height=3).pack(fill="x", pady=(0, 6))
        head = tk.Frame(fr, bg="white")
        head.pack(fill="x")

        def lab(p, font, fg="#222", w=wrap):
            return tk.Label(p, text="", font=font, fg=fg, bg="white", anchor="w", justify="left", wraplength=w)
        self.title = lab(head, f(13, True), w=560)
        self.title.pack(side="left")
        self.row = tk.Frame(head, bg="white")
        self.row.pack(side="right")
        self.sub = lab(fr, f(11, True))
        self.sub.pack(fill="x", pady=(2, 4))
        self.box = tk.Frame(fr, bg="white")
        self.box.pack(fill="x")
        self.notes = lab(fr, f(9), "#555555")
        self.notes.pack(fill="x", pady=(4, 0))

    def units(self) -> list:
        return self.shown

    def fill(self, d: Optional[dict]):
        if d != self.data or not getattr(self, "_filled", False):
            self._filled, self.data = True, d
            self._show()

    def select(self, product: str):
        if product != (quantity_item(self.data, self.product) or {}).get("id"):
            self.product = product
            self._show()
            self.on_select()

    def _show(self):
        q = self.data
        it, t = quantity_item(q, self.product), quantity_texts(q, self.product)
        for k in ("title", "sub", "notes"):
            _set(getattr(self, k), text=t[k])
        items = q["items"] if it else []
        if list(self.btns) != [x["id"] for x in items]:
            for b in self.btns.values():
                b.destroy()
            self.btns = {}
            for x in items:
                b = tk.Label(self.row, text=x["name"], font=f(10, True), padx=14, pady=3, cursor="hand2",
                             highlightbackground=GREEN, highlightthickness=1)
                b.pack(side="left", padx=(6, 0))
                b.bind("<Button-1>", lambda _e, p=x["id"]: self.select(p))
                self.btns[x["id"]] = b
        for p, b in self.btns.items():
            on = p == it["id"]
            _set(b, bg=GREEN if on else "white", fg="white" if on else GREEN)
        rows = it["panels"] if it else []
        while len(self.panels) < len(rows):
            self.panels.append(_Panel(self.box))
        if len(self.shown) != len(rows):
            for x in self.shown:
                x.frame.pack_forget()
            self.shown = self.panels[:len(rows)]
            for x in self.shown:
                x.frame.pack(fill="x")
        for x, p in zip(self.shown, rows):
            if self.mark and self.mark[0] in q["weeks"]:
                p = dict(p, mark=q["weeks"].index(self.mark[0]), mark_label=self.mark[1],
                         chosen=p["key"].partition(":")[2] == self.mark[2])
            x.fill(q, p)

    def set_mark(self, product: str, week: str, label: str, node: Optional[str]):
        self.product, self.mark = product, (week, label, node)
        if self.data is not None:
            self._show()

    def chosen(self) -> Optional[tk.Widget]:
        """The frame of the first panel of the marked node."""
        return next((x.frame for x in self.shown if x.data and x.data[1].get("chosen")), None)

    def texts(self) -> dict:
        on = [b.cget("text") for b in self.btns.values() if b.cget("bg") == GREEN]
        return {"title": self.title.cget("text"), "sub": self.sub.cget("text"), "extra": "",
                "notes": self.notes.cget("text"), "products": [b.cget("text") for b in self.btns.values()],
                "selected": "".join(on)}


class PlanCockpit(tk.Frame):
    """link（地図のデモから開くとき。省けば今の画面）: {"text": (画面, 今の前提) -> 上の行の文, "back": 地図に戻る,
    "premise": 前提を変えた知らせ, "product": 製品を変えた知らせ, "boundary": 判断の境目の束を読み終えた知らせ（省ける）, "view": set_view に渡す dict}。"""

    def __init__(self, master, plan_dir: str, values: Optional[Dict[str, dict]] = None, loader=None,
                 link: Optional[dict] = None, boundary: Optional[dict] = None):
        super().__init__(master, bg="white")
        self.boundary = boundary                       # 判断の境目の束（view_boundary.read）。None ＝ まだ読んでいない
        self.boundary_seconds: Optional[float] = None
        self.master = master
        self.link = link
        self.plan = PL.read_plan(plan_dir)
        self.judged: Optional[tuple] = None            # 基準の案を中心に見るときの、判断の元（view_model.build）
        self.scale_values: Optional[dict] = None
        self.sel = PL.default_selection(self.plan)
        self.screen = "overview"
        self.cache: Dict[str, dict] = dict(values or {})
        self._loader = loader
        self._gen = 0                                  # 読み込みの世代（古い読み込みの結果を、新しい方に混ぜない）
        self._cancel = threading.Event()
        self.vm: Optional[dict] = None
        self.last_switch_seconds: Optional[float] = None
        self.load_seconds: Optional[float] = None
        self.compare_windows: List[tk.Toplevel] = []
        self.sections: Dict[str, list] = {}
        self._later: Optional[str] = None
        self._flow_data, self._flow_stale = None, False
        self._stale: set = set()                      # 前提を変えた後、まだ作り直していない（隠れている）画面
        if link:
            self._apply_view(link["view"])
        self._build()
        if len(self.cache) < len(self.plan["results"]):
            self._start_loading()
        else:
            self.render()
            if link and boundary is None:
                self._load_boundary()

    # ── 地図のデモとのつなぎ ─────────────────────────────────────────────
    def _apply_view(self, v: dict):
        self.plan, self.cache, self.sel = v["plan"], v["values"], dict(v["sel"])
        self.judged, self.scale_values = v["judged"], v["scale_values"]

    def set_view(self, v: dict, product: str, week: str, week_label: str, node: Optional[str]):
        """中心に見る案・前提・製品・週・拠点を、まとめて替える（値は読み込み済み）。"""
        t = time.perf_counter()
        same = v["plan"] is self.plan and v["sel"] == self.sel and self.vm is not None
        self._apply_view(v)
        self.quantity.set_mark(product, week, week_label, node)
        if same:
            self._draw_page(self.screen)
            self._say_link()
        else:
            self.render()
        self.last_switch_seconds = time.perf_counter() - t

    def show_chosen(self):
        """選んだ拠点の段が見えるように、供給の画面を送る。"""
        w = self.quantity.chosen()
        self.update_idletasks()
        if w is not None and self.screen == "supply":
            y = w.winfo_rooty() - self.page.winfo_rooty()
            if y + w.winfo_height() > self.canvas.winfo_height():
                self.canvas.yview_moveto(max(y - 40, 0) / max(self.page.winfo_height(), 1))
                self._draw_page("supply")

    def _say_link(self):
        """上の黄色い帯。需要の条件は、この画面が今選んでいるもの（地図の側の条件を待たない）。"""
        if self.link:
            _set(self.link_lbl, text=self.link["text"](self.screen, self.sel))

    # ── 読み込み ──────────────────────────────────────────────────────
    def _start_loading(self):
        self._say("計算結果を読み込んでいます…")
        t0 = time.perf_counter()
        self._cancel.set()                             # 前の読み込みを止める
        self._gen += 1
        gen, cancel, q = self._gen, threading.Event(), queue.Queue()
        self._cancel = cancel

        def work():
            def prog(i, n, label):
                q.put(("progress", f"計算結果を読み込み、計画を回して確かめています（{i + 1}/{n} {label}）"))
            try:
                for opt, v in RS.load_all(self.plan, prog, cancel).items() if self._loader is None else \
                        ((o, self._loader(self.plan, o, "")) for o in self.plan["results"]):
                    q.put(("value", (opt, v)))
            except PS.PsiCancelled:
                pass
            finally:
                q.put(("done", time.perf_counter() - t0))
        threading.Thread(target=work, daemon=True).start()
        self.after(100, self._poll, gen, q)

    def reload(self):
        """計算結果を読み直す（前の読み込みが途中なら、止めて捨てる）。"""
        self.cache, self.boundary = {}, None
        self._start_loading()

    def _load_boundary(self):
        """判断の境目の束を、別に読む（中身を全部確かめるので時間がかかる。ほかの画面は待たせない）。計画は回さない。"""
        plan, gen, q, t0 = PL.read_plan(self.plan["folder"]), self._gen, queue.Queue(), time.perf_counter()
        threading.Thread(target=lambda: q.put((VB.read(plan), time.perf_counter() - t0)), daemon=True).start()
        self.after(100, self._poll_boundary, gen, q)

    def _poll_boundary(self, gen: int, q: "queue.Queue"):
        if gen != self._gen:
            return
        if q.empty():
            self.after(100, self._poll_boundary, gen, q)
            return
        self.boundary, self.boundary_seconds = q.get()
        if self.link and self.link.get("boundary"):
            self.link["boundary"](self.boundary)       # 地図の側で持っておく（閉じて開き直しても、読み直さない）
        if self.vm is not None:
            self.vm["cash"].update(VB.parts(self.plan, self.boundary, self.sel))
            if "cash" not in self._stale:
                self._fill_boundary(self.vm["cash"])
                if self.screen == "cash":
                    self._draw_page("cash")

    def destroy(self):
        self._cancel.set()                             # 窓を閉じたら、回している計画を止める
        self._gen += 1
        super().destroy()

    def _poll(self, gen: int, q: "queue.Queue"):
        if gen != self._gen:
            return
        done = None
        while not q.empty():
            k, x = q.get()
            if k == "progress":
                self._say(x)
            elif k == "value":
                self.cache[x[0]] = x[1]
            else:
                done = x
        if done is not None:
            self.load_seconds = done
            self._say("")
            self.render()
            if self.boundary is None:
                self._load_boundary()
        else:
            self.after(100, self._poll, gen, q)

    def _say(self, text: str):
        self.status.config(text=text)
        if text:
            self.status.pack(fill="x", before=self.body)
        else:
            self.status.pack_forget()                  # 空の行を残さない（図の場所を広く使う）

    def loaded(self) -> bool:
        return len(self.cache) >= len(self.plan["results"])

    # ── 枠 ────────────────────────────────────────────────────────────
    def _build(self):
        self.pack(fill="both", expand=True)
        if self.link:
            row = tk.Frame(self, bg=YELLOW)
            row.pack(fill="x")
            b = tk.Button(row, text="← 地図に戻る", font=f(10, True), fg="white", bg=GREEN, relief="flat", padx=14, pady=4,
                          command=self.link["back"])
            b.pack(side="left", padx=(28, 14), pady=5)
            self.link_lbl = tk.Label(row, text="", font=f(10, True), bg=YELLOW, fg="#222", anchor="w", justify="left",
                                     wraplength=1220)
            self.link_lbl.pack(side="left", fill="x", expand=True)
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
        self.band_scope = tk.Label(self.band, text="", font=f(12, True), bg=RED, fg="white", anchor="w")
        self.band_scope.pack(fill="x", padx=28, pady=(8, 0))
        self.band_title.pack(fill="x", padx=28, pady=(0, 2))
        self.band_rows = tk.Frame(self.band, bg=RED)
        self.band_rows.pack(fill="x", padx=28, pady=(0, 8))
        self.band_items: List[tuple] = []
        self.status = tk.Label(self, text="", font=f(10), fg=GRAY, bg="white", anchor="w", padx=28)
        # 縦に送る本体
        body = self.body = tk.Frame(self, bg="white")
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
        self.winfo_toplevel().bind("<MouseWheel>", self._wheel, add="+")    # この窓だけ（ほかの窓のホイールで動かない）
        self.pages: Dict[str, tk.Frame] = {}
        self.footers: List[tk.Label] = []
        self.judge_lbls: List[tk.Label] = []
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

    def _sections(self, s: str, parent, specs, width=8.0, wrap=820):
        for key, draw, h in specs:
            self.sections[s].append(ChoiceTable(parent, key) if draw == "choice" else
                                    Section(parent, key, draw, h, width=width, wrap=wrap))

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
        # 上の 3 つ：事業全体の資金・増産のための資金枠・増産の効果（送らずに見える所に、別の項目として並べる）
        top = tk.Frame(fr, bg="white")
        top.pack(fill="x", padx=28, pady=(10, 0))
        self.cash_items: List[tuple] = []
        for j, cmd in enumerate((None, self.toggle_funding, self.go_npv)):
            g = tk.Frame(top, bg="white")
            g.grid(row=0, column=j, sticky="nsew", padx=(0 if j == 0 else 22, 0))
            top.grid_columnconfigure(j, weight=1, uniform="cash")
            tk.Frame(g, bg="#222", height=3).pack(fill="x", pady=(0, 4))
            lbs = [tk.Label(g, text="", font=f(*k), fg=c, bg="white", anchor="w", justify="left", wraplength=430)
                   for k, c in (((10, True), GREEN), ((13, True), "#222"), ((9,), GRAY))]
            lbs.append(tk.Label(g, text="", font=(FONT, 10, "bold underline"), fg=GREEN, bg="white", anchor="w", cursor="hand2"))
            for lb in lbs[:4 if cmd else 3]:
                lb.pack(fill="x")
            if cmd:
                lbs[3].bind("<Button-1>", lambda _e, c=cmd: c())
            self.cash_items.append(tuple(lbs))
        self.cash_head = self.cash_items[0][1]
        self.fund_box = tk.Frame(fr, bg=LIGHT, padx=14, pady=8)          # 押すと開く、必要資金の内訳
        self.funding = Section(self.fund_box, "funding", "table", 0, rule=False)
        self.cash_top = top
        self.to_boundary = tk.Label(fr, text="需要の減り方と始まりの週を変えた比較（この画面の下の「判断の境目」）を見る ↓", font=(FONT, 9, "bold underline"),
                                    fg=GREEN, bg="white", anchor="w", cursor="hand2")
        self.to_boundary.pack(fill="x", padx=28, pady=(4, 0))
        self.to_boundary.bind("<Button-1>", lambda _e: self.go_boundary())
        left, right = self._columns(fr)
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
        self._sections("cash", left, CASH_SECTIONS)
        self.cash_list = self._decision_box(right)
        self.cash_dirty = False
        wide = tk.Frame(fr, bg="white")
        wide.pack(fill="x", padx=28, pady=(14, 0))
        self._sections("cash", wide, BOUNDARY_SECTIONS, width=13.6, wrap=1340)
        for sec in self.sections["cash"]:
            if sec.key in ("boundary_q1", "boundary_q1s", "boundary_q2"):
                sec.sub.config(font=f(11, True), fg="#222")           # Q1・Q2 の答えの文
        self.bd_detail = {}                            # 表の鍵：(枠, 内訳の表)。開いている案は bd_open
        self.bd_open: Dict[str, str] = {}
        for sec in self.sections["cash"]:
            if sec.key in ("boundary_q1s", "boundary_q2"):
                box = tk.Frame(sec.frame, bg=LIGHT, padx=14, pady=8)
                self.bd_detail[sec.key] = (box, Section(box, "boundary_funding", "table", 0, rule=False))
                sec.on_link = lambda key, s=sec: self.toggle_detail(s, key)
        self._footer(fr)

    def toggle_detail(self, sec, key: str):
        """短期の案の、必要資金の増分の内訳を、その表の下に開く（同じ案をもう一度押すと閉じる）。"""
        if self.bd_open.get(sec.key) == key:
            self.bd_open.pop(sec.key)
        else:
            self.bd_open[sec.key] = key
        self._fill_detail(sec)

    def _fill_detail(self, sec):
        box, table = self.bd_detail[sec.key]
        key = self.bd_open.get(sec.key)
        if key is None:
            box.pack_forget()
            return
        table.fill(VB.funding_detail(self.plan, self.boundary, key))
        if not box.winfo_manager():
            box.pack(fill="x", pady=(6, 4), after=sec.table)

    def toggle_funding(self):
        if self.fund_box.winfo_manager():
            self.fund_box.pack_forget()
        else:
            self.fund_box.pack(fill="x", padx=28, pady=(8, 0), after=self.cash_top)
        self._say_items()

    def go_npv(self):
        self._scroll_to(next(x for x in self.sections["cash"] if x.key == "npv").frame)

    def go_boundary(self):
        """「判断の境目」へ送る。ほかの画面から押したときは、先に資金の画面へ移る（案・製品・前提の選択は変えない）。"""
        if self.screen != "cash":
            self.show("cash")
        self._scroll_to(next(x for x in self.sections["cash"] if x.key == "boundary").frame)

    def _say_items(self):
        for lbs, x in zip(self.cash_items, self.vm["cash"]["items"]):
            link = x["link"] + ("" if not x["link"] else "を閉じる" if x["id"] == "fund" and self.fund_box.winfo_manager() else
                                "を見る" if x["id"] == "fund" else " ↓")
            for lb, txt in zip(lbs, (x["label"], x["text"], x["note"], link)):
                _set(lb, text=txt)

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
        left, right = self._columns(fr)
        self.quantity = QuantitySection(left, SUPPLY_SECTIONS[0][0], self._draw_quantity, wrap=800)
        self.sections["supply"].append(self.quantity)
        self.flow = tk.Frame(fr, bg="white")
        self.flow.pack(fill="x", padx=28, pady=(18, 0))
        self.flow_lbls: List[tk.Label] = []
        below = tk.Frame(fr, bg="white")
        below.pack(fill="x", padx=28, pady=(6, 0))
        self._sections("supply", below, SUPPLY_SECTIONS[1:])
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
        if self.link:                                  # 基準の案を中心に見るとき：判断の表は増産の案の計画
            lb = tk.Label(parent, text="", font=f(9, True), bg="white", fg=RED, anchor="w", justify="left", wraplength=500)
            lb.pack(fill="x")
            self.judge_lbls.append(lb)
        box = tk.Frame(parent, bg="white", width=520)
        box.pack(fill="x")
        return box

    # ── 操作 ──────────────────────────────────────────────────────────
    def _render_page(self, s: str):
        self._stale.discard(s)
        vm = self.vm
        if vm is None:
            return
        if s == "overview":
            self._render_overview(vm)
        elif s == "cash":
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
            self._mark_decision(None)
        self._draw_page(s)
        self._paint_tabs()
        self._say_link()

    def go_decision(self, s: str, did: str):
        """赤い帯の問いを押した：その画面へ移り、その判断の欄を枠で囲んで、見える所まで送る。製品の選択は変えない。"""
        self.show(s)
        box = getattr(self, f"{s}_list")
        w = next((h for h, (i, _l) in zip(box.holders, box.items) if i == did), None)
        self._mark_decision(w)
        if w is not None:
            self._scroll_to(w)

    def _mark_decision(self, w: Optional[tk.Frame]):
        old, self._marked = getattr(self, "_marked", None), w
        for x, n in ((old, 0), (w, 3)):
            if x is not None and x.winfo_exists():
                x.config(highlightthickness=n, highlightbackground=RED)

    def _scroll_to(self, w: tk.Widget):
        """w の全体が見えていなければ、w が上に来るまで本体を送る。"""
        self.update_idletasks()
        y, top = w.winfo_rooty() - self.page.winfo_rooty(), self.canvas.canvasy(0)
        if y < top or y + w.winfo_height() > top + self.canvas.winfo_height():
            self.canvas.yview_moveto(max(y - 20, 0) / max(self.page.winfo_height(), 1))
            self._draw_page(self.screen)

    def _draw_page(self, s: str):
        """見えている図を先に描き、窓の下に隠れている図は、少し後に描く（前提の切り替えを 1 秒以内にするため）。"""
        secs = self._dirty(s)
        if secs:
            self.update_idletasks()
            top = self.canvas.canvasy(0)
            bottom = top + max(self.canvas.winfo_height(), 1)
            later = []
            for sec in secs:
                y = sec.frame.winfo_rooty() - self.page.winfo_rooty()
                seen = y < bottom and y + sec.frame.winfo_height() > top
                (sec.draw() if seen else later.append(sec))
            if later:
                self.after(LATER_MS, self._draw_later)
        if s == "supply" and self._flow_stale:
            self.after(LATER_MS, self._draw_later)
        if s == "cash" and self.cash_dirty and self.vm is not None:
            self._draw_cash(self.vm["cash"])
            self.cash_dirty = False

    def _dirty(self, s: str) -> list:
        return [u for x in self.sections.get(s, []) for u in x.units() if u.dirty]

    def _draw_quantity(self):
        """製品を替えたとき（ほかの節は変わらない）。"""
        self._draw_page("supply")
        if self.link:
            self.link["product"](self.quantity.product)
            self._say_link()                           # 地図の側の製品が替わった後の文にする

    def _draw_later(self):
        """隠れている図を 1 つずつ描く（間に、窓の操作を受け付ける）。"""
        if self._flow_stale:
            self._render_flow(self._flow_data)
        rest = self._dirty(self.screen)
        if rest:
            rest[0].draw()
        if len(rest) > 1 and self._later is None:
            self._later = self.after(1, self._draw_next)

    def _draw_next(self):
        self._later = None
        self._draw_later()

    def draw_all(self):
        """今の画面の図を、全部すぐに描く（試験と画像のため）。"""
        self._render_flow(self._flow_data)
        for u in self._dirty(self.screen):
            u.draw()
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
        if self.link:
            self.link["premise"](dict(self.sel))
            self._say_link()                           # 地図の側が、この前提の数字を出せるかも書く

    def open_compare(self):
        """「案を比べて、決める」：今の比較の画面を、選んでいる需要の作業・基準・案で開く。"""
        from wom.cockpit.compare_screen import CompareScreen
        v = RS.get(self.cache, self.plan, self.sel)
        ws = self.plan["results"][RS.option_of(self.plan, self.sel)]["path"]
        top = tk.Toplevel(self)
        top.title("経営コックピット — 事業計画の比較")
        top.geometry("1440x900")
        CompareScreen(top, ws if v else None, self.plan["base_case"], self.plan.get("plan_case") or self.plan["case"])
        self.compare_windows.append(top)

    # ── 描く ──────────────────────────────────────────────────────────
    def render(self):
        values = RS.get(self.cache, self.plan, self.sel, loader=self._loader)
        self.vm = vm = VM.build(self.plan, values, self.sel, self.cache if self.loaded() else None, judged=self.judged,
                                scale_values=self.scale_values, boundary=self.boundary)
        p = vm["plan"]
        _set(self.sub_lbl, text=f"{p['subtitle']}　{p['period']}")
        if vm["review_total"]:
            _set(self.badge, text=vm["review_badge"])
            self.badge.pack(side="right")
        else:
            _set(self.badge, text="")
            self.badge.pack_forget()
        for pr in vm["premises"]:
            for oid, b in self.opt_btns[pr["id"]].items():
                on = oid == pr["selected"]
                _set(b, bg=GREEN if on else "white", fg="white" if on else GREEN)
        for lb in self.judge_lbls:
            _set(lb, text=vm["judgement_note"])
        self._render_band(vm)
        self._stale = set(PL.TAB_ORDER)                # 隠れている画面は、開いたときに作り直す
        if self.screen in self._stale:
            self._render_page(self.screen)
        foot = "\n".join(vm["footer"])
        for lb in self.footers:
            _set(lb, text=foot)
        self.show(self.screen)

    def _render_band(self, vm):
        _set(self.band_scope, text=vm["band_scope"])
        if getattr(self, "_band_shown", None) == vm["band_items"]:
            _set(self.band_title, text=vm["band_title"])
            return
        self._band_shown = [dict(b) for b in vm["band_items"]]
        if not vm["band_items"]:
            for w in self.band_rows.winfo_children():
                w.destroy()
            self.band_items = []
            _set(self.band_title, text="")
            self.band.pack_forget()
            return
        _set(self.band_title, text=vm["band_title"])
        if not self.band_items:
            for j, x in enumerate(BAND_HEAD):
                tk.Label(self.band_rows, text=x, font=f(9), bg=RED, fg="#f6d9d6", anchor="w").grid(
                    row=0, column=j, sticky="w", padx=(0 if j == 0 else 14, 0))
        while len(self.band_items) > len(vm["band_items"]):       # 行の部品は使い回す（作り直すより速い）
            for w in self.band_items.pop()[:3]:
                w.destroy()
        for i in range(len(self.band_items) + 1, len(vm["band_items"]) + 1):
            q = tk.Label(self.band_rows, font=f(11, True), bg="white", fg=RED, padx=10, pady=3, cursor="hand2",
                         anchor="w", justify="left", wraplength=400)
            q.grid(row=i, column=0, sticky="w", pady=2)
            m = tk.Label(self.band_rows, font=f(10), bg=RED, fg="white", anchor="w", justify="left", wraplength=500)
            m.grid(row=i, column=1, sticky="w", padx=(14, 0))
            r = tk.Label(self.band_rows, font=f(10), bg=RED, fg="white", anchor="w", justify="left", wraplength=430)
            r.grid(row=i, column=2, sticky="w", padx=(14, 0))
            self.band_items.append((q, m, r, ""))
        for i, b in enumerate(vm["band_items"]):
            q, m, r, _s = self.band_items[i]
            for lb, txt in zip((q, m, r), band_texts(b)):
                _set(lb, text=txt)
            q.bind("<Button-1>", lambda _e, s=b["screen"], i=b["id"]: self.go_decision(s, i))
            self.band_items[i] = (q, m, r, b["screen"])
        if not self.band.winfo_manager():
            self.band.pack(fill="x", before=self.body)

    def _paint_tabs(self):
        if not self.vm:
            return
        for t in self.vm["tabs"]:
            lb = self.tab_lbls[t["screen"]]
            on = t["screen"] == self.screen
            _set(lb, text=t["text"], bg="white" if on else GREEN, fg=GREEN if on else "white")

    def _render_overview(self, vm):
        o = vm["overview"]
        _set(self.ov_head, text=o["headline"])
        for (a, b, n), k in zip(self.kpi_lbls, o["kpis"]):
            _set(a, text=k["label"])
            _set(b, text=k["value"])
            _set(n, text=kpi_note(k), fg=kpi_color(k))
        for (t, s, n, r, b), c in zip(self.card_w, o["cards"]):
            _set(t, text=c["title"])
            _set(s, text=c["sentence"])
            _set(n, text=c["text"])
            _set(r, text=c["review_text"])
            b.config(command=lambda sc=c["screen"]: self.show(sc))
        data = {"money": o["chart"], "goods": o["goods"]}
        for sec in self.sections["overview"]:
            sec.fill(data[sec.key])

    def _render_cash(self, vm):
        c = vm["cash"]
        self._say_items()
        self.funding.fill(c["funding"])
        _set(self.cash_sub, text=c["sub"] if c["chart"] else "")
        bd = c["breakdown"]
        _set(self.bd_title, text=bd["title"] if bd else "")
        _set(self.bd_sub, text=bd["sub"] if bd else "")
        for sec in self.sections["cash"][:len(CASH_SECTIONS)]:
            sec.fill(c[sec.key])
        self._fill_boundary(c)
        self._fill_decisions(self.cash_list, c["decisions"])
        self.cash_dirty = True

    def _fill_boundary(self, c):
        """判断の境目。数字を出せないとき（読み込み中・束が無い・古い）は、見出しと理由だけを出す。"""
        for sec in self.sections["cash"][len(CASH_SECTIONS):]:
            sec.fill(c[sec.key])
            if sec.key != "boundary":
                if c[sec.key] is None:
                    sec.frame.pack_forget()
                elif not sec.frame.winfo_manager():
                    sec.frame.pack(fill="x", pady=(10, 0))
            if sec.key in self.bd_detail:
                self._fill_detail(sec)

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
        _set(self.sp_head, text=sp["headline"])
        _set(self.sp_sub, text=sp.get("sub", "") if sp.get("computed") else "／".join(sp.get("reasons", [])))
        self._flow_data = sp.get("flow") if sp.get("computed") else None   # 段の下にあるので、図の後で作る
        self._flow_stale = True
        self.quantity.fill(sp["quantity"])
        for sec in self.sections["supply"][1:]:
            sec.fill(sp.get(sec.key) if sp.get("computed") else None)
        self._fill_decisions(self.supply_list, sp["decisions"])

    def _render_flow(self, fl):
        self._flow_stale = False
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
        lab(b1, f(10, True), wraplength=150).pack(anchor="w")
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
        _set(self.dm_head, text=dm["headline"])
        _set(self.dm_sub, text=dm.get("sub", "") if dm.get("computed") else "／".join(dm.get("reasons", [])))
        for sec in self.sections["demand"]:
            sec.fill(dm.get(sec.key) if dm.get("computed") else None)
        self._fill_decisions(self.demand_list, dm["decisions"])

    def _fill_decisions(self, box: tk.Frame, decisions: List[dict]):
        if getattr(box, "shown", None) == decisions:
            return                                     # 同じ判断：作り直さない
        box.shown = [dict(d) for d in decisions]
        specs = [decision_labels(d) for d in decisions]
        shape = [(d["id"], d["action"], [k for k, _t in sp]) for d, sp in zip(decisions, specs)]
        old = getattr(box, "shape", [])
        if [x[0] for x in old] != [x[0] for x in shape]:          # 判断の並びが違う：全部作り直す
            for ch in box.winfo_children():
                ch.destroy()
            box.items, box.holders, old = [], [], [None] * len(shape)
            for d in decisions:
                h = tk.Frame(box, bg="white")
                h.pack(fill="x")
                box.holders.append(h)
                box.items.append((d["id"], []))
        box.shape = shape
        for i, (d, sp) in enumerate(zip(decisions, specs)):
            if old[i] != shape[i]:                                # この判断だけ、行の数が変わった
                box.items[i] = (d["id"], self._decision_row(box.holders[i], d, sp))
            labels = box.items[i][1]
            for lb, (_k, txt) in zip(labels, sp):                 # 同じ形：文と色だけ替える
                _set(lb, text=txt)
            bg, fg = STATE_STYLE.get(d["state"], STATE_STYLE["未検討"])
            _set(labels[0], bg=bg, fg=fg)

    def _decision_row(self, holder: tk.Frame, d: dict, sp: List[tuple]) -> List[tk.Label]:
        """判断の 1 件の部品を作る（文は _fill_decisions が入れる）。"""
        for ch in holder.winfo_children():
            ch.destroy()
        row = tk.Frame(holder, bg="white")
        row.pack(fill="x", pady=(10, 0))
        chip = tk.Label(row, font=f(9, True), width=8, pady=3)
        chip.pack(side="left", anchor="n")
        col = tk.Frame(row, bg="white")
        col.pack(side="left", fill="x", expand=True, padx=(12, 0))
        labels = [chip]
        for kind, _txt in sp[1:]:
            size, bold, color = DECISION_STYLE[kind]
            lb = tk.Label(col, font=f(size, bold), fg=color, bg="white", anchor="w", justify="left", wraplength=390)
            lb.pack(fill="x")
            labels.append(lb)
        if d["action"] == "compare":
            a = tk.Label(col, text="案を比べて、決める →", font=(FONT, 10, "bold underline"), fg=GREEN,
                         bg="white", anchor="w", cursor="hand2")
            a.pack(fill="x", pady=(6, 0))
            a.bind("<Button-1>", lambda _e: self.open_compare())
            b = tk.Label(col, text="需要の減り方と始まりの週で比べる\n（資金の画面の「判断の境目」）→", font=(FONT, 10, "bold underline"), fg=GREEN,
                         bg="white", anchor="w", justify="left", cursor="hand2")
            b.pack(fill="x", pady=(4, 0))
            b.bind("<Button-1>", lambda _e: self.go_boundary())
            holder.to_boundary = b
        tk.Frame(holder, bg="#dddddd", height=1).pack(fill="x", pady=(10, 0))
        return labels

    # ── 画面に出ている文（試験と報告のため） ─────────────────────────────────
    def snapshot(self) -> dict:
        for s in list(self._stale):                   # 隠れている画面も、今の前提で作ってから読む
            self._render_page(s)
        self._render_flow(self._flow_data)
        def items(box):
            return {i: [w.cget("text") for w in ws] for i, ws in box.items}
        dec = {}
        for s in ("cash", "people", "demand", "supply"):
            dec.update(items(getattr(self, f"{s}_list")))
        return {"badge": self.badge.cget("text"), "tabs": [self.tab_lbls[s].cget("text") for s in PL.TAB_ORDER],
                "band": self.band_title.cget("text"),
                "band_scope": self.band_scope.cget("text"),
                "band_items": [[w.cget("text") for w in x[:3]] + [x[3]] for x in self.band_items],
                "cash_items": [[lb.cget("text") for lb in x[:3]] for x in self.cash_items], "funding": self.funding.texts(),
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


def expected_snapshot(vm: dict, product: Optional[str] = None, chosen: Optional[Dict[str, dict]] = None) -> dict:
    """What the screen should show for a view model (the same strings). chosen: {節の鍵: {ボタンの組: 選んだもの}}."""
    dec = {}
    for d in vm["decisions"]:
        dec[d["id"]] = [t for _k, t in decision_labels(d)]
    o = vm["overview"]
    bd = vm["cash"]["breakdown"]
    sp, dm = vm["supply"], vm["demand"]

    def sec(data, table=False):
        t = section_texts(data)
        if table:
            t["cells"] = table_cells(data) if data else []
        return t

    secs = {"overview": [sec({"money": o["chart"], "goods": o["goods"]}[k]) for k, _d, _h in OVERVIEW_SECTIONS],
            "cash": [choice_texts(vm["cash"][k], (chosen or {}).get(k)) if d == "choice" else sec(vm["cash"][k])
                     for k, d, _h in CASH_SECTIONS] + [sec(vm["cash"][k], d == "table") for k, d, _h in BOUNDARY_SECTIONS], "people": [],
            "supply": [quantity_texts(sp["quantity"], product)] +
            [sec(sp.get(k) if sp.get("computed") else None, d == "table") for k, d, _h in SUPPLY_SECTIONS[1:]],
            "demand": [choice_texts(dm.get(k) if dm.get("computed") else None, (chosen or {}).get(k)) if d == "choice" else
                       sec(dm.get(k) if dm.get("computed") else None, d == "table") for k, d, _h in DEMAND_SECTIONS]}
    return {"badge": vm["review_badge"] if vm["review_total"] else "", "tabs": [t["text"] for t in vm["tabs"]],
            "band": vm["band_title"], "band_scope": vm["band_scope"],
            "band_items": [band_texts(b) + [b["screen"]] for b in vm["band_items"]],
            "cash_items": [[x["label"], x["text"], x["note"]] for x in vm["cash"]["items"]],
            "funding": dict(section_texts(vm["cash"]["funding"]), cells=table_cells(vm["cash"]["funding"])),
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
