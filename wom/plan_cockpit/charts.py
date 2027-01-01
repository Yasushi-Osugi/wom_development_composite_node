# -*- coding: utf-8 -*-
"""
経営コックピットの図（matplotlib の Figure に描く。pyplot を使わない）。どれも view model の表を受け取って描くだけで、
計算しない。目盛は表の ylim（全部の選択肢が収まる範囲、設計 段2 §2 の 3）を使い、前提で動かさない。

    draw_cash_overview   全体の「お金」：累計の線、最初の前提の点線と差（黄色）
    draw_cash_full       資金の画面：全期間の線（間接部門の費用を入れる前と後）と、最初の前提
    draw_goods_overview  全体の「モノ」：1 週あたりの需要と作れる量／稼働率／工場の在庫（横軸をそろえた 3 段）
    draw_balance         供給：製品ごとの需給の釣り合い（上は需要と作れる量、下は在庫）
    draw_util_ship       供給：工場の稼働率と出荷
    draw_factory_gp      供給：工場の出荷時点の粗利
    draw_waterfall       資金：金額の流れ（売上から残る利益まで）
    draw_quantity        供給の数量編の 1 段（工場・工場の在庫・倉庫・販路のどれか。週ごと、横軸をそろえる。段3）
    draw_stack           需要：販路ごとの売上・粗利（四半期の積み上げ）
    draw_rate            需要：販路ごとの粗利率（四半期の線。段4）
    draw_boundary        資金：判断の境目の Q1（需要の水準ごとの差。計算した点だけ）

新しい図は、ここに関数を 1 つ足し、screen.py の節の表（CASH_SECTIONS・SUPPLY_SECTIONS・DEMAND_SECTIONS）に 1 行足す。

前提の切り替えを速くするための形（段3 の直し 3）：軸・目盛・凡例は、前提で変わらない。`_begin(fig, key, 作り方)` に、軸と
目盛を決めるもの（目盛の範囲・四半期・系列の名前など）を全部 key として渡すと、key が前と同じなら軸を残して中身だけを消す。
軸・目盛・凡例は、返り値の fresh が真のときだけ設定する。描き終えたら `_done(fig, key)`。棒は 1 本ずつの部品にせず、
まとめて 1 つの部品で描く（`_rects`）。
"""
from __future__ import annotations

from typing import List, Optional

from matplotlib.figure import Figure

TEAL = "#0e7c6b"
TEAL_L = "#a8d0c9"
RED = "#b3261e"
RED_L = "#d9796f"
BLUE = "#33539e"
GRAY = "#666666"
BASE = "#888888"
YELLOW = "#fde3a0"
COST = "#c98b80"
SERIES = ["#0e7c6b", "#33539e", "#d08c2f", "#7a5aa6", "#5f8f3a", "#a23b72", "#2f7fa3", "#8c6d46"]
END_ALPHA = 0.4


def _clean(ax, left=False):
    for s in ("top", "right") + (() if left else ("left",)):
        ax.spines[s].set_visible(False)
    ax.tick_params(length=0, labelsize=9)


def _xticks(ax, ticks: List[list], n: int, narrow: bool = False):
    if narrow:                       # 狭い図：隣り合う目盛の、前の方を省く（文字が重なる）
        ticks = [t for k, t in enumerate(ticks) if k + 1 >= len(ticks) or ticks[k + 1][0] - t[0] >= 2]
    ax.set_xticks([t[0] for t in ticks])
    ax.set_xticklabels([t[1] for t in ticks], fontsize=9)
    ax.set_xlim(-0.6, n - 0.4)


def _end(ax, end: Optional[int], label: bool = False):
    if end is None:
        return
    ax.axvspan(end - 0.5, end + 0.5, color="#eeeeee", zorder=0)
    if label:
        ax.text(end, 1.0, "計画の終わり\nの影響", transform=ax.get_xaxis_transform(), ha="center", va="top",
                fontsize=7, color=GRAY)


def _alpha(i: int, end: Optional[int]) -> float:
    return END_ALPHA if i == end else 1.0


def _begin(fig: Figure, key, make):
    """(軸の並び, 新しく作ったか)。軸と目盛を決める key が前と同じなら、軸を残して中身だけを消す。"""
    same = getattr(fig, "_frame_key", None) == key
    fig._frame_key = None                        # 描き終えるまで（途中で止まったら、次は作り直す）
    if not same:
        fig.clear()
        return make(), True
    for ax in fig.axes:
        for a in [*ax.lines, *ax.patches, *ax.collections, *ax.texts]:
            a.remove()
    return list(fig.axes), False


def _done(fig: Figure, key):
    fig._frame_key = key


def _one(fig: Figure):
    return lambda: [fig.add_subplot(111)]


def _key(name: str, *parts) -> str:
    return repr((name,) + parts)


def _rects(ax, values, bottom, **kw):
    """幅 0.72 の棒を、まとめて 1 つの部品で描く（目盛の範囲は、描く関数が決める）。"""
    from matplotlib.collections import PolyCollection
    b = [0.0] * len(values) if bottom is None else bottom
    ax.add_collection(PolyCollection(
        [[(i - 0.36, y), (i + 0.36, y), (i + 0.36, y + v), (i - 0.36, y + v)] for i, (v, y) in enumerate(zip(values, b))],
        **kw), autolim=False)


def _bars(ax, values, colors, end, bottom=None):
    """棒を 1 回で描く（計画の終わりの四半期は薄く）。colors は 1 色か、棒ごとの色。"""
    from matplotlib.colors import to_rgba
    n = len(values)
    cs = [colors] * n if isinstance(colors, str) else list(colors)
    _rects(ax, values, bottom, zorder=3, linewidths=0, facecolors=[to_rgba(c, _alpha(i, end)) for i, c in enumerate(cs)])


def _outline(ax, h):
    """最初の前提の点線の枠。点線は、まとめて描くと点の位置が少しずれるので、1 本ずつの部品にする。"""
    from matplotlib.patches import Rectangle
    for i, v in enumerate(h):
        ax.add_artist(Rectangle((i - 0.36, 0), 0.72, v, facecolor="none", edgecolor=BASE, linestyle=(0, (3, 2)),
                                linewidth=1.1, zorder=4))


def _numbers(ax, values, baseline=None):
    """棒の上の数字。点線の枠（最初の前提）が棒より高ければ、枠の上に離して置く（数字と枠を重ねない）。0 は書かない。"""
    for i, v in enumerate(values):
        if v:
            y = max(v, baseline[i]) if baseline is not None else v
            ax.annotate(f"{round(v):,}", (i, y), xytext=(0, 2), textcoords="offset points", ha="center",
                        va="bottom", fontsize=7, color=GRAY)


def _cap_step(ax, cap):
    xs, ys = [], []
    for i, c in enumerate(cap):
        xs += [i - 0.5, i + 0.5]
        ys += [c, c]
    ax.plot(xs, ys, color="#222222", linewidth=1.8, zorder=5)


def no_data(fig: Figure, text: str = "数字を出せません（理由は見出し）"):
    fig.clear()
    fig._frame_key = None
    ax = fig.add_subplot(111)
    ax.axis("off")
    ax.text(0.5, 0.5, text, ha="center", va="center", color=GRAY, wrap=True)


# ── お金 ──────────────────────────────────────────────────────────────
def _month_ticks(weeks: List[str], month_fn, only_jan=True):
    return [i for i, lab in enumerate(weeks) if month_fn(lab) != (month_fn(weeks[i - 1]) if i else "")
            and (i == 0 or month_fn(lab).endswith("年1月"))]


def draw_cash_overview(fig: Figure, ch: Optional[dict], month_fn):
    if not ch:
        return no_data(fig)
    key = _key("cash_overview", ch["weeks"], ch["ylim"]) if ch.get("ylim") else None   # 目盛が固定のときだけ、軸を残す
    (ax,), fresh = _begin(fig, key, _one(fig))
    w = ch["weeks"]
    x = list(range(len(w)))
    main = [v / 1e4 for v in ch["main"]]
    if ch.get("baseline") is not None:
        b = [v / 1e4 for v in ch["baseline"]]
        ax.fill_between(x, main, b, color=YELLOW, zorder=1)
        ax.plot(x, b, color=BASE, linestyle=(0, (3, 2)), linewidth=1.8, zorder=2)
    ax.plot(x, main, color=TEAL, linewidth=3, zorder=3)
    ax.axhline(0, color="#222", linewidth=0.9)
    if ch.get("ylim"):
        ax.set_ylim(*ch["ylim"])
    lo, hi = ax.get_ylim()
    if ch["min_week"] in w:
        i = w.index(ch["min_week"])
        ax.plot([i], [main[i]], "o", color=RED, markersize=7, zorder=5)
        ax.annotate(ch["min_label"], (i, main[i]), xytext=(0, -10), textcoords="offset points", ha="center",
                    va="top", color=RED, fontsize=12, fontweight="bold", zorder=6)   # 点の下に置く（線と重ねない）
    for k, m in enumerate(ch["milestones"]):
        i = w.index(m["week"])
        ax.axvline(i, color="#999999", linestyle=":", linewidth=1)
        ax.text(i + 1, hi - (hi - lo) * (0.04 + 0.09 * (k % 2)), m["label"], fontsize=9, va="top")
    if fresh:
        ticks = _month_ticks(w, month_fn)
        ax.set_xticks(ticks)
        ax.set_xticklabels([month_fn(w[i]) for i in ticks], fontsize=9)
        ax.set_yticks([0])
        ax.set_yticklabels(["0"], fontsize=9)
        _clean(ax)
        ax.set_xlim(-1, len(w) + 1)
        fig.subplots_adjust(left=0.05, right=0.98, top=0.97, bottom=0.10)
    _done(fig, key)


def draw_cash_full(fig: Figure, ch: Optional[dict], month_fn):
    if not ch:
        return no_data(fig)
    key = _key("cash_full", ch["weeks"], ch["ylim"]) if ch.get("ylim") else None
    (ax,), fresh = _begin(fig, key, _one(fig))
    w = ch["weeks"]
    x = list(range(len(w)))
    b = [v / 1e4 for v in ch["before"]]
    main = b
    ends = []
    if ch["after"] is not None:
        main = [v / 1e4 for v in ch["after"]]
        ax.plot(x, b, color="#aaaaaa", linewidth=1.4)
        ends.append([b[-1], ch["before_label"], "#555555", "normal"])
    if ch.get("baseline") is not None:
        bs = [v / 1e4 for v in ch["baseline"]]
        ax.fill_between(x, main, bs, color=YELLOW, zorder=1)
        ax.plot(x, bs, color=BASE, linestyle=(0, (3, 2)), linewidth=1.8, zorder=2)
    ax.plot(x, main, color=TEAL, linewidth=3, zorder=3)
    ends.insert(0, [main[-1], ch["after_label"] if ch["after"] is not None else ch["before_label"], TEAL, "bold"])
    if ch.get("ylim"):
        ax.set_ylim(*ch["ylim"])
    lo, hi = ax.get_ylim()
    span = hi - lo
    if len(ends) == 2 and abs(ends[0][0] - ends[1][0]) < span * 0.12:   # 2 つの線の終わりが近いとき、離す
        ends[1][0] = ends[0][0] + span * 0.12 * (1 if ends[1][0] >= ends[0][0] else -1)
    for yv, label, color, weight in ends:
        ax.annotate(label.replace("　", "\n", 1), (len(w) - 1, yv), xytext=(8, 0), textcoords="offset points",
                    color=color, fontsize=10, fontweight=weight, ha="left", va="center", annotation_clip=False)
    ax.axhline(0, color="#222", linewidth=0.9)
    if not fresh:
        return _done(fig, key)
    ax.set_xlim(-2, len(w) * 1.36)
    jan = [i for i in range(1, len(w)) if month_fn(w[i]).endswith("年1月") and month_fn(w[i]) != month_fn(w[i - 1])]
    ticks = sorted({0, len(w) - 1} | ({min(jan, key=lambda i: abs(i - len(w) / 2))} if jan else set()))
    ax.set_xticks(ticks)
    ax.set_xticklabels([month_fn(w[i]) for i in ticks], fontsize=9)
    ax.yaxis.set_major_formatter(lambda v, _p: "0" if abs(v) < 1 else f"{v / 1e4:g}億")
    _clean(ax)
    fig.subplots_adjust(left=0.06, right=0.98, top=0.97, bottom=0.12)
    _done(fig, key)


# ── モノ ──────────────────────────────────────────────────────────────
def draw_goods_overview(fig: Figure, gg: dict):
    if not gg or not gg.get("computed"):
        return no_data(fig, "モノの数字を出せません\n" + "／".join((gg or {}).get("reasons", [])))
    n = len(gg["labels"])
    end = gg["end"]
    key = _key("goods", n, gg["ticks"], gg["ylim"])

    def make():
        gs = fig.add_gridspec(3, 1, height_ratios=[3.2, 1.6, 2.4], hspace=0.38)
        return [fig.add_subplot(gs[i]) for i in range(3)]
    (a1, a2, a3), fresh = _begin(fig, key, make)
    base = gg.get("baseline")
    _bars(a1, gg["demand_pw"], [RED_L if o else TEAL_L for o in gg["over"]], end)
    if base:
        _outline(a1, base["demand_pw"])
    _cap_step(a1, gg["cap_pw"])
    a1.text(-0.4, gg["cap_pw"][0], gg["cap_label"], va="bottom", fontsize=9, fontweight="bold")
    a1.text(1.0, 1.0, gg["demand_label"], transform=a1.transAxes, ha="right", va="bottom", fontsize=9,
            fontweight="bold", color=RED if any(gg["over"]) else GRAY)
    _end(a1, end)
    # 稼働率（色で良し悪しを付けない）
    xs = [i for i, u in enumerate(gg["util"]) if u is not None]
    a2.plot([i for i in xs if i != end], [gg["util"][i] for i in xs if i != end], color="#444444", linewidth=2,
            marker="o", markersize=3, zorder=3)
    if end in xs and end - 1 in xs:
        a2.plot([end - 1, end], [gg["util"][end - 1], gg["util"][end]], color="#444444", alpha=END_ALPHA,
                linewidth=2, marker="o", markersize=3)
    if base:
        bx = [i for i, u in enumerate(base["util"]) if u is not None]
        a2.plot(bx, [base["util"][i] for i in bx], color=BASE, linestyle=(0, (3, 2)), linewidth=1.4, zorder=2)
    a2.axhline(100, color="#cccccc", linewidth=0.8)
    a2.text(0.0, 1.02, "工場の稼働率", transform=a2.transAxes, fontsize=9, fontweight="bold")
    _end(a2, end)
    _bars(a3, gg["inv"], BLUE, end)
    if base:
        _outline(a3, base["inv"])
    a3.text(0.0, 1.02, gg["inv_label"], transform=a3.transAxes, fontsize=9, fontweight="bold", color=BLUE)
    _end(a3, end, label=True)
    if not fresh:
        return _done(fig, key)
    a1.set_ylim(0, gg["ylim"]["pw"])
    a2.set_ylim(0, gg["ylim"]["util"])
    a2.set_yticks([0, 100])
    a2.set_yticklabels(["0", "100%"], fontsize=8)
    a3.set_ylim(0, gg["ylim"]["inv"])
    for ax in (a1, a2, a3):
        _clean(ax)
        _xticks(ax, gg["ticks"], n)
    for ax in (a1, a3):
        ax.set_yticks([])
    a1.set_xticklabels([])
    a2.set_xticklabels([])
    fig.subplots_adjust(left=0.06, right=0.98, top=0.93, bottom=0.08)
    _done(fig, key)


def draw_balance(fig: Figure, b: dict):
    items = b["items"]
    if not items:
        return no_data(fig)
    n = len(b["items"][0]["demand_pw"])
    end = b["end"]
    key = _key("balance", n, b["ticks"], b["ylim"], [it["name"] for it in items])

    def make():
        gs = fig.add_gridspec(2, len(items), height_ratios=[3, 2.2], hspace=0.45, wspace=0.12)
        return [fig.add_subplot(gs[i, k]) for k in range(len(items)) for i in (0, 1)]
    axes, fresh = _begin(fig, key, make)
    for k, it in enumerate(items):
        a1, a2 = axes[2 * k], axes[2 * k + 1]
        dc = list(zip(it["demand_pw"], it["cap_pw"]))
        _bars(a1, [min(dv, cv) for dv, cv in dc], TEAL_L, end)
        _bars(a1, [max(dv - cv, 0.0) if dv > cv + 1e-9 else 0.0 for dv, cv in dc], RED_L, end,
              bottom=[cv for _dv, cv in dc])
        if it.get("baseline"):
            _outline(a1, it["baseline"]["demand_pw"])
        _cap_step(a1, it["cap_pw"])
        a1.text(0.0, 1.03, it["status"], transform=a1.transAxes, fontsize=9, color=RED if it["alert"] else GRAY)
        a1.text(1.0, 1.03, it["demand_label"], transform=a1.transAxes, ha="right", fontsize=9, fontweight="bold",
                color=RED if it["alert"] else GRAY)
        a1.text(-0.4, it["cap_pw"][0], it["cap_label"], va="bottom", fontsize=8, fontweight="bold")
        _bars(a2, it["inv"], BLUE, end)
        if it.get("baseline"):
            _outline(a2, it["baseline"]["inv"])
        a2.text(0.0, 1.02, it["inv_label"], transform=a2.transAxes, fontsize=9, fontweight="bold", color=BLUE)
        for ax in (a1, a2):
            _end(ax, end)
        if not fresh:
            continue
        a1.set_ylim(0, b["ylim"]["pw"])
        a1.set_title(it["name"], loc="left", fontsize=11, fontweight="bold", pad=22)
        a2.set_ylim(0, b["ylim"]["inv"])
        for ax in (a1, a2):
            _clean(ax)
            ax.set_yticks([])
            _xticks(ax, b["ticks"], n, narrow=len(items) > 1)
        a1.set_xticklabels([])
    if fresh:
        fig.subplots_adjust(left=0.02, right=0.99, top=0.86, bottom=0.08)
    _done(fig, key)


def _legend(ax, names: List[str], colors: List[str]):
    from matplotlib.patches import Patch
    ax.legend([Patch(color=c) for c in colors], names, loc="upper left", fontsize=8, frameon=False,
              ncol=min(len(names), 4), bbox_to_anchor=(0, 1.16))


def draw_util_ship(fig: Figure, u: dict):
    n = len(u["labels"])
    end = u["end"]
    key = _key("util_ship", n, u["ticks"], u["ylim"], [s["name"] for s in u["series"]])

    def make():
        gs = fig.add_gridspec(2, 1, height_ratios=[1.6, 2.6], hspace=0.35)
        return [fig.add_subplot(gs[0]), fig.add_subplot(gs[1])]
    (a1, a2), fresh = _begin(fig, key, make)
    cols = SERIES[:len(u["series"])]
    for s, c in zip(u["series"], cols):
        xs = [i for i, v in enumerate(s["util"]) if v is not None]
        a1.plot(xs, [s["util"][i] for i in xs], color=c, linewidth=1.3, alpha=0.8)
    xs = [i for i, v in enumerate(u["util_total"]) if v is not None]
    a1.plot(xs, [u["util_total"][i] for i in xs], color="#222222", linewidth=2.2, marker="o", markersize=3)
    if u.get("baseline"):
        bx = [i for i, v in enumerate(u["baseline"]["util_total"]) if v is not None]
        a1.plot(bx, [u["baseline"]["util_total"][i] for i in bx], color=BASE, linestyle=(0, (3, 2)), linewidth=1.4)
    a1.axhline(100, color="#cccccc", linewidth=0.8)
    a1.text(0.0, 1.04, "稼働率（黒は合計）", transform=a1.transAxes, fontsize=9, fontweight="bold")
    bottom = [0.0] * n
    for s, c in zip(u["series"], cols):
        _bars(a2, s["ship"], c, end, bottom=bottom)
        bottom = [a + b for a, b in zip(bottom, s["ship"])]
    if u.get("baseline"):
        _outline(a2, u["baseline"]["ship_total"])
    _numbers(a2, bottom, u["baseline"]["ship_total"] if u.get("baseline") else None)
    for ax in (a1, a2):
        _end(ax, end)
    if not fresh:
        return _done(fig, key)
    a1.set_ylim(0, u["ylim"]["util"])
    a1.set_yticks([0, 100])
    a1.set_yticklabels(["0", "100%"], fontsize=8)
    a2.set_ylim(0, u["ylim"]["ship"])
    _legend(a2, [f"工場の出荷　{s['name']}" for s in u["series"]], cols)
    for ax in (a1, a2):
        _clean(ax)
        _xticks(ax, u["ticks"], n)
    a2.set_yticks([])
    a1.set_xticklabels([])
    fig.subplots_adjust(left=0.06, right=0.99, top=0.92, bottom=0.08)
    _done(fig, key)


def draw_factory_gp(fig: Figure, fg: dict):
    n = len(fg["labels"])
    key = _key("factory_gp", n, fg["ticks"], fg["ylim"], [s["name"] for s in fg["series"]])
    (ax,), fresh = _begin(fig, key, _one(fig))
    end = fg["end"]
    cols = SERIES[:len(fg["series"])]
    bottom = [0.0] * n
    for s, c in zip(fg["series"], cols):
        _bars(ax, s["gp"], c, end, bottom=bottom)
        bottom = [a + b for a, b in zip(bottom, s["gp"])]
    if fg.get("baseline"):
        _outline(ax, fg["baseline"]["gp_total"])
    _numbers(ax, bottom, fg["baseline"]["gp_total"] if fg.get("baseline") else None)
    _end(ax, end, label=True)
    if fresh:
        ax.set_ylim(0, fg["ylim"])
        _legend(ax, [s["name"] for s in fg["series"]], cols)
        _clean(ax)
        ax.set_yticks([])
        _xticks(ax, fg["ticks"], n)
        fig.subplots_adjust(left=0.02, right=0.99, top=0.86, bottom=0.12)
    _done(fig, key)


def draw_waterfall(fig: Figure, wf: dict):
    if not wf.get("computed"):
        return no_data(fig, "／".join(wf.get("reasons", [])))
    rows = wf["rows"]
    key = _key("waterfall", wf["xmax"], [r["label"] for r in rows])
    (ax,), fresh = _begin(fig, key, _one(fig))
    y = list(range(len(rows)))[::-1]
    run = 0.0
    for yy, r in zip(y, rows):
        v = r["value"] / 1e8
        if r["kind"] == "total":
            ax.barh(yy, v, color=TEAL, height=0.62)
            run = v
        else:
            ax.barh(yy, v, left=run, color=BLUE if r["kind"] == "overhead" else COST, height=0.62)
            run += v
    xmax = wf["xmax"]
    for yy, r in zip(y, rows):
        ax.text(xmax * 1.16, yy, r["text"], ha="right", va="center", fontsize=10,
                fontweight="bold" if r["kind"] == "total" else "normal")
    if not fresh:
        return _done(fig, key)
    ax.set_yticks(y)
    ax.set_yticklabels([r["label"] for r in rows], fontsize=10)
    for t in ax.get_yticklabels():
        if t.get_text() in (rows[0]["label"], rows[-1]["label"]):
            t.set_fontweight("bold")
    ax.set_xlim(0, xmax * 1.16)
    ax.set_xticks([])
    for s in ("top", "right", "bottom", "left"):
        ax.spines[s].set_visible(False)
    ax.tick_params(length=0)
    fig.subplots_adjust(left=0.26, right=0.98, top=0.98, bottom=0.03)
    _done(fig, key)


def draw_stack(fig: Figure, d: dict):
    n = len(d["labels"])
    key = _key("stack", n, d["ticks"], d["ylim"], [s["name"] for s in d["series"]])
    (ax,), fresh = _begin(fig, key, _one(fig))
    cols = SERIES[:len(d["series"])]
    bottom = [0.0] * n
    for s, c in zip(d["series"], cols):
        _bars(ax, s["values"], c, d.get("end"), bottom=bottom)
        bottom = [a + b for a, b in zip(bottom, s["values"])]
    if d.get("baseline") is not None:
        _outline(ax, d["baseline"])
    _numbers(ax, bottom, d.get("baseline"))
    _end(ax, d.get("end"))
    if fresh:
        ax.set_ylim(0, d["ylim"])
        _legend(ax, [s["name"] for s in d["series"]], cols)
        _clean(ax)
        ax.set_yticks([])
        _xticks(ax, d["ticks"], n)
        fig.subplots_adjust(left=0.02, right=0.99, top=0.86, bottom=0.12)
    _done(fig, key)


def draw_rate(fig: Figure, d: dict):
    """四半期の率の線。値の無い四半期（売上 0）では線を切る。重なる線が見えるように、先に描く線ほど太くする。"""
    n = len(d["labels"])
    names = [s["name"] for s in d["series"]]
    key = _key("rate", n, d["ticks"], d["ylim"], names)
    (ax,), fresh = _begin(fig, key, _one(fig))
    end = d["end"]
    nan = float("nan")
    cols = [SERIES[i % len(SERIES)] for i in range(len(names))]
    for k, b in enumerate(d.get("baseline") or []):
        ax.plot(range(n), [nan if v is None else v for v in b], color=BASE, linestyle=(0, (3, 2)), linewidth=1.2, zorder=2)
    for k, (s, c) in enumerate(zip(d["series"], cols)):
        ys = [nan if v is None else v for v in s["values"]]
        st = dict(color=c, linewidth=max(5.0 - 1.4 * k, 1.4), marker="o", markersize=max(7.0 - 1.4 * k, 3.0), zorder=3 + k)
        ax.plot(range(end), ys[:end], **st)
        ax.plot([end - 1, end], [ys[end - 1], ys[end]] if end else [nan, ys[end]], alpha=END_ALPHA, **st)
        got = [(i, v) for i, v in enumerate(s["values"]) if v is not None]
        if got:
            i, v = got[0]                                # 最初の値。すぐ上に別の線があれば、下に書く
            near = (d["ylim"][1] - d["ylim"][0]) * 0.15
            down = any(o is not s and o["values"][i] is not None and 0 < o["values"][i] - v < near for o in d["series"])
            ax.annotate(f"{v:.1f}%", (i, v), xytext=(0, -7 if down else 7), textcoords="offset points", ha="center",
                        va="top" if down else "bottom", fontsize=8, color=c, fontweight="bold")
    _end(ax, end)
    if fresh:
        from matplotlib.ticker import MaxNLocator
        ax.set_ylim(*d["ylim"])
        ax.yaxis.set_major_locator(MaxNLocator(4))
        ax.yaxis.set_major_formatter(lambda v, _p: f"{v:g}%")
        _legend(ax, names, cols)
        _clean(ax)
        ax.grid(axis="y", color="#e8e8e8", linewidth=0.7, zorder=0)
        _xticks(ax, d["ticks"], n)
        fig.subplots_adjust(left=0.06, right=0.99, top=0.86, bottom=0.12)
    _done(fig, key)


def draw_days(fig: Figure, d: dict):
    """四半期の日数の線（在庫・回収・支払は細く、CCC は太く）。1 年を超える日数は、図の上の端に数字で書く。"""
    n = len(d["labels"])
    names = [s["name"] for s in d["series"]]
    key = _key("days", n, d["ticks"], d["ylim"], names)
    (ax,), fresh = _begin(fig, key, _one(fig))
    end, nan = d["end"], float("nan")
    cols = [SERIES[1], SERIES[2], SERIES[3], TEAL]
    if d.get("baseline") is not None:
        ax.plot(range(n), [nan if v is None else v for v in d["baseline"]], color=BASE, linestyle=(0, (3, 2)), linewidth=1.4, zorder=2)
    for k, (s, c) in enumerate(zip(d["series"], cols)):
        ys = [nan if v is None else v for v in s["values"]]
        last = k == len(cols) - 1
        st = dict(color=c, linewidth=3.2 if last else 1.7, marker="o", markersize=5 if last else 3, zorder=5 if last else 3)
        ax.plot(range(end), ys[:end], **st)
        ax.plot([end - 1, end], [ys[end - 1], ys[end]] if end else [nan, ys[end]], alpha=END_ALPHA, **st)
        if last:
            for i, v in enumerate(s["values"]):
                if v is not None:
                    ax.annotate(f"{v:,.0f}".replace("-", "−"), (i, v), xytext=(0, 6), textcoords="offset points", ha="center",
                                va="bottom", fontsize=8, color=c, fontweight="bold")
    for o in d["over"]:
        ax.text(o["index"] - 0.45, 0.97, o["text"], transform=ax.get_xaxis_transform(), ha="left", va="top", fontsize=8, color=GRAY)
    ax.axhline(0, color="#222", linewidth=0.8, zorder=2)
    _end(ax, end)
    if fresh:
        from matplotlib.ticker import MaxNLocator
        ax.set_ylim(*d["ylim"])
        ax.yaxis.set_major_locator(MaxNLocator(5))
        ax.yaxis.set_major_formatter(lambda v, _p: f"{v:g}日".replace("-", "−"))
        _legend(ax, names, cols)
        _clean(ax)
        ax.grid(axis="y", color="#e8e8e8", linewidth=0.7, zorder=0)
        _xticks(ax, d["ticks"], n)
        fig.subplots_adjust(left=0.07, right=0.99, top=0.87, bottom=0.11)
    _done(fig, key)


def draw_pv(fig: Figure, d: dict):
    """四半期の出入りの現在価値（棒）と累計（線）。期間の後の決済は、色を分けて右に 1 本足し、線は点線で③につなぐ。"""
    n = len(d["values"])
    key = _key("pv", n, d["ticks"], d["ylim"])
    (ax,), fresh = _begin(fig, key, _one(fig))
    yen = lambda xs: [x / 1e4 for x in xs]
    vals = yen(d["values"])
    _bars(ax, vals, [TEAL_L if v >= 0 else COST for v in vals], d["end"])
    cum = yen(d["cum"])
    ax.axhline(0, color="#222", linewidth=0.8, zorder=4)
    ax.plot(range(n), cum, color=TEAL, linewidth=2.6, marker="o", markersize=4, zorder=5)
    ax.annotate(d["inside_label"], (n - 1, cum[-1]), xytext=(-8, 4), textcoords="offset points", ha="right", va="bottom",
                fontsize=9, fontweight="bold", color=TEAL)
    if d["after"] is not None:
        _rects(ax, [0.0] * n + yen([d["after"]]), None, zorder=3, linewidths=0, facecolors=BLUE)
        ax.plot([n - 1, n], [cum[-1], d["total"] / 1e4], color=BLUE, linewidth=2, linestyle=(0, (3, 2)), marker="o", markersize=4, zorder=5)
        ax.annotate(d["total_label"], (n, d["total"] / 1e4), xytext=(8, 0), textcoords="offset points", ha="left", va="center",
                    fontsize=9, fontweight="bold", color=BLUE)
        ax.text(n + 0.45, d["after"] / 2e4, "期間の後の決済", ha="left", va="center", fontsize=8, color=BLUE)
    _end(ax, d["end"])
    if fresh:
        from matplotlib.ticker import MaxNLocator
        ax.set_ylim(*yen(d["ylim"]))
        ax.yaxis.set_major_locator(MaxNLocator(5))
        ax.yaxis.set_major_formatter(lambda v, _p: "0" if abs(v) < 1 else f"{v / 1e4:g}億".replace("-", "−"))
        _clean(ax)
        ax.grid(axis="y", color="#e8e8e8", linewidth=0.7, zorder=0)
        _xticks(ax, d["ticks"], n)
        ax.set_xlim(-0.6, n + 3.0)
        fig.subplots_adjust(left=0.07, right=0.99, top=0.96, bottom=0.11)
    _done(fig, key)


def draw_boundary(fig: Figure, d: dict):
    """判断の境目 Q1：需要の水準ごとの差（点だけ。計算していない間を、線で結ばない）。0 の線と、符号が変わる区間。"""
    from matplotlib.ticker import MaxNLocator
    n = len(d["labels"])
    (ax,), _fresh = _begin(fig, _key("boundary", d["labels"], d["ylim"], d["intervals"], d["selected"]), _one(fig))
    lo, hi = d["ylim"][0] / 1e4, d["ylim"][1] / 1e4
    ax.axhline(0, color="#222", linewidth=1.2, zorder=2)
    for a, b in d["intervals"]:
        ax.axvspan(a, b, color=YELLOW, alpha=0.75, zorder=1, linewidth=0)
        ax.text((a + b) / 2, hi - (hi - lo) * 0.03, "この間で\n符号が変わる", ha="center", va="top", fontsize=9, fontweight="bold", color="#7a5a00", zorder=6)
    for name, vals, dx, mk, col in ((d["profit_name"], d["profit"], -0.07, "s", BLUE), (d["npv_name"], d["npv"], 0.07, "o", TEAL)):
        pts = [(i + dx, v / 1e4) for i, v in enumerate(vals) if v is not None]
        ax.plot([p[0] for p in pts], [p[1] for p in pts], linestyle="none", marker=mk, markersize=8, color=col, label=name, zorder=5)
        for x, y in pts:
            t = f"{round(y):+,}".replace("-", "−") if round(y) else "0" if y == 0 else ("+" if y > 0 else "−") + "1未満"
            ax.annotate(t, (x, y), xytext=(-9 if dx < 0 else 9, 0), textcoords="offset points", ha="right" if dx < 0 else "left",
                        va="center", fontsize=9, color=col, zorder=6)
    for i, (a, b) in enumerate(zip(d["npv"], d["profit"])):
        if a is None and b is None:
            ax.text(i, 0, "出さない", ha="center", va="bottom", fontsize=9, color=GRAY)
    if d["selected"] is not None:
        ax.text(d["selected"], lo, d["selected_label"], ha="center", va="bottom", fontsize=9, color=GRAY)
    ax.set_xlim(-0.6, n - 0.4)
    ax.set_ylim(lo, hi)
    ax.set_xticks(range(n))
    ax.set_xticklabels(d["labels"], fontsize=10)
    ax.yaxis.set_major_locator(MaxNLocator(5))
    ax.yaxis.set_major_formatter(lambda v, _p: f"{v:,.0f}万".replace("-", "−") if abs(v) > 1e-9 else "0")
    _clean(ax)
    ax.grid(axis="y", color="#e8e8e8", linewidth=0.7, zorder=0)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.17), ncol=2, fontsize=9, frameon=False)
    fig.subplots_adjust(left=0.06, right=0.99, top=0.87, bottom=0.10)
    _done(fig, None)


# ── 数量編（段3 §4.1） ─────────────────────────────────────────────────
PANEL_H = 140                                   # 1 段の高さ（px）
LINE_STYLE = {"capable": dict(color="#222222", linewidth=1.8), "request": dict(color="#e0a33a", linewidth=3.2),
              "ship": dict(color=BLUE, linewidth=1.3), "inv": dict(color="#7a5aa6", linewidth=1.5, linestyle=(0, (1, 1)))}
BAR_COLOR = {"bar": TEAL_L, "inv_bar": "#8fa3d1"}


def _runs(idx: List[int]) -> List[list]:
    out: List[list] = []
    for i in idx:
        if out and i == out[-1][1] + 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return out


def draw_quantity(fig: Figure, q: dict, p: dict):
    """数量編の 1 段。lot の目盛は 1 本。赤い週は、週末の未納がある週。段の左右の余白は同じ（週がそろう）。"""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch, StepPatch
    from matplotlib.ticker import MaxNLocator
    n = len(q["weeks"])
    frame = (n, tuple(tuple(t) for t in q["ticks"]), p.get("ylim"))
    if "reason" not in p and getattr(fig, "_quantity_frame", None) == frame:
        ax = fig.axes[0]                         # 軸と目盛は同じ：中身だけを描き直す（切り替えを速くする）
        for a in list(ax.lines) + list(ax.patches) + list(fig.texts) + list(fig.legends):
            a.remove()
    else:
        fig.clear()
        ax = fig.add_axes([0.045, 0.15, 0.945, 0.56])
        fig._quantity_frame = None
    fig.text(0.0, 0.97, ("▶ " if p.get("chosen") else "") + p["title"], fontsize=11, fontweight="bold", va="top",
             color=RED if p.get("chosen") else "black")
    if "reason" in p:
        fig.text(0.045, 0.5, p["reason"], fontsize=10, color=GRAY)
        ax.axis("off")
        return
    edges = [i - 0.5 for i in range(n + 1)]
    nan = float("nan")
    for a, b in _runs(p.get("red") or []):
        ax.axvspan(a - 0.5, b + 0.5, color="#f6cfca", linewidth=0, zorder=0)
    ax.add_artist(StepPatch(p["bars"]["values"], edges, fill=True, linewidth=0,   # ax.stairs は範囲の計算に時間がかかる
                            facecolor=BAR_COLOR[p["bars"]["style"]], zorder=2))
    hs, ls = [Patch(color=BAR_COLOR[p["bars"]["style"]])], [p["bars"]["label"]]
    lines = [(s, LINE_STYLE[s["style"]], {"capable": 5, "request": 3}.get(s["style"], 4)) for s in p["lines"]]
    if p.get("baseline"):
        lines.append((p["baseline"], dict(color="#555555", linewidth=1.3, linestyle=(0, (3, 2))), 6))
    for s, st, z in lines:
        ax.plot(range(n), [nan if x is None else x for x in s["values"]], zorder=z, drawstyle="steps-mid", **st)
        hs.append(Line2D([], [], **st))
        ls.append(s["label"])
    if p.get("red"):
        hs.append(Patch(color="#f6cfca"))
        ls.append("未納がある週")
    fig.legend(hs, ls, loc="upper right", bbox_to_anchor=(0.995, 1.0), ncol=len(hs), fontsize=8, frameon=False,
               handlelength=1.6, columnspacing=1.1, borderpad=0.2, borderaxespad=0)
    if p.get("mark") is not None:                # 地図で見ている週（接続デモ）
        ax.plot([p["mark"]] * 2, [0, p["ylim"]], color="#222222", linewidth=1.4, linestyle=(0, (5, 2)), zorder=8)
        x = (p["mark"] + 0.5) / n
        fig.text(0.045 + 0.945 * x, 0.70, " " + p["mark_label"] + " ", fontsize=8, fontweight="bold", color="#222222",
                 ha="left" if x < 0.85 else "right", va="top")
    if p.get("unmet"):
        fig.text(0.045, 0.725, p["unmet"], fontsize=8.5, color=RED, va="bottom")
    if fig._quantity_frame == frame:
        return
    fig._quantity_frame = frame
    ax.set_ylim(0, p["ylim"])
    ax.yaxis.set_major_locator(MaxNLocator(3, integer=True))
    _clean(ax)
    ax.tick_params(labelsize=8)
    ax.grid(axis="y", color="#e8e8e8", linewidth=0.7, zorder=1)
    ax.set_xticks([t[0] - 0.5 for t in q["ticks"]])
    ax.set_xticklabels([t[1] for t in q["ticks"]], fontsize=8, ha="left")
    ax.grid(axis="x", color="#dddddd", linewidth=0.7, zorder=1)
    ax.set_xlim(-0.5, n - 0.5)
