# -*- coding: utf-8 -*-
"""第 1 話の図を作る（matplotlib、オフライン）。数字は第 1 章（照合済み）から。
python make_ep1_figures.py  ->  ep1_fig1_timeline.png, ep1_fig2_profit.png
"""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

HERE = os.path.dirname(os.path.abspath(__file__))
for name in ("Noto Sans CJK JP", "Yu Gothic", "Meiryo", "MS Gothic"):
    if any(name in f.name for f in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = name
        break
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
JP, SG, CONS = "#257de0", "#f47230", "#00b894"   # validated categorical slots 1-3


def fig1():
    fig, ax = plt.subplots(figsize=(10, 4.6), dpi=150)
    weeks = [25, 26, 27, 28, 29, 30]
    # row y positions
    y_loc, y_own, y_money = 2.0, 1.0, 0.0
    places = [(25, 26, "原料 → 工場（輸送）"), (26, 27, "工場 → 倉庫"), (27, 29, "倉庫 → シンガポール（船）"),
              (29, 30, "DC → 発送拠点"), (30, 31, "お客さんへ発送")]
    for a, b, t in places:
        ax.barh(y_loc, b - a - 0.06, left=a + 0.03, height=0.5, color="#efefef", edgecolor="none")
        ax.text((a + b) / 2, y_loc, t, ha="center", va="center", fontsize=9, color=TEXT)
    ax.barh(y_own, 2 - 0.06, left=25.03, height=0.5, color=JP)
    ax.barh(y_own, 4 - 0.06, left=27.03, height=0.5, color=SG)
    ax.text(26, y_own, "日本本社", ha="center", va="center", fontsize=10, color="white", fontweight="bold")
    ax.text(29, y_own, "シンガポール販社", ha="center", va="center", fontsize=10, color="white", fontweight="bold")
    ev = [(27.5, "第 27 週：日本本社が販社へ販売\n会社ごと：粗利益 3,020 円\n連結：内部の利益として消去（0 円）\n（倉庫の費用 30 円もこの週）"),
          (30.5, "第 30 週：お客さんへ発送（支配が移る）\n連結の売上 15,065 円\n連結の粗利益 12,993 円")]
    for x, t in ev:
        ax.plot([x], [y_money + 0.25], marker="o", markersize=9, color=TEXT, markeredgecolor="white", markeredgewidth=2)
        ax.text(x, y_money - 0.05, t, ha="center", va="top", fontsize=8.5, color=TEXT, linespacing=1.4)
    ax.set_yticks([y_loc, y_own, y_money + 0.25])
    ax.set_yticklabels(["物の場所", "持ち主", "お金のできごと"], fontsize=10, color=TEXT)
    ax.set_xticks([w + 0.5 for w in weeks])
    ax.set_xticklabels([f"第 {w} 週" for w in weeks], fontsize=9, color=TEXT2)
    ax.set_xlim(24.8, 31.2)
    ax.set_ylim(-1.35, 2.5)
    for w in range(25, 32):
        ax.axvline(w, color=GRID, linewidth=0.8, zorder=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    ax.set_title("図 1　クリーム 24 個入りの箱の 6 週間（2028 年）", loc="left", fontsize=12, color=TEXT, pad=12)
    fig.text(0.01, 0.01, "金額は 1 個あたり。架空のモデル（WOM の計算結果。数字は照合済み）。この例では、お客さんへの発送で支配が移る条件。",
             fontsize=7.5, color=TEXT2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(os.path.join(HERE, "ep1_fig1_timeline.png"))
    plt.close(fig)


def fig2():
    fig, ax = plt.subplots(figsize=(8, 4.6), dpi=150)
    groups = ["第 27 週\n日本本社 → 販社（グループの中）", "第 30 週\n販社 → お客さん（グループの外）"]
    series = [("日本本社", JP, [3020, 0]), ("シンガポール販社", SG, [0, 9973]), ("グループ全体（連結）", CONS, [0, 12993])]
    w = 0.24
    for k, (name, col, vals) in enumerate(series):
        xs = [i + (k - 1) * (w + 0.02) for i in range(2)]
        ax.bar(xs, vals, width=w, color=col, label=name, zorder=2)
        for x, v in zip(xs, vals):
            ax.text(x, v + 250, f"{v:,} 円", ha="center", va="bottom", fontsize=9, color=TEXT)
    ax.set_xticks(range(2))
    ax.set_xticklabels(groups, fontsize=9.5, color=TEXT)
    ax.set_ylabel("粗利益（1 個あたり、円）", fontsize=9, color=TEXT2)
    ax.set_ylim(0, 15000)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color("#bbbbbb")
    ax.tick_params(length=0, colors=TEXT2)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, p: f"{int(v):,}"))
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    ax.set_title("図 2　同じ箱の粗利益：会社ごとと、グループ全体", loc="left", fontsize=12, color=TEXT, pad=12)
    fig.text(0.01, 0.01, "通算すると 3,020 ＋ 9,973 ＝ 12,993 円で一致（それぞれの週の粗利益を、この箱について通算した照合）。架空のモデル。",
             fontsize=7.5, color=TEXT2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(os.path.join(HERE, "ep1_fig2_profit.png"))
    plt.close(fig)


if __name__ == "__main__":
    fig1()
    fig2()
