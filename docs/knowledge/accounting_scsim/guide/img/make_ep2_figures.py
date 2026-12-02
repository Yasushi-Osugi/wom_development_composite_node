# -*- coding: utf-8 -*-
"""第 2 話の図を作る（matplotlib、オフライン）。数字は第 1 章の照合報告 §4・§5（照合済み）から。
python make_ep2_figures.py  ->  ep2_fig1_transfer_price.png, ep2_fig2_tariff.png
"""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager, ticker

HERE = os.path.dirname(os.path.abspath(__file__))
for name in ("Noto Sans CJK JP", "Yu Gothic", "Meiryo", "MS Gothic"):
    if any(name in f.name for f in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = name
        break
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
C1, C2, C3 = "#257de0", "#f47230", "#00b894"   # validated categorical slots 1-3


def _style(ax):
    ax.yaxis.grid(True, color=GRID, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color("#bbbbbb")
    ax.tick_params(length=0, colors=TEXT2)
    ax.yaxis.set_major_formatter(ticker.FuncFormatter(lambda v, p: f"{int(v):,}"))


def fig1():
    fig, ax = plt.subplots(figsize=(8, 4.6), dpi=150)
    groups = ["日本本社", "シンガポール販社", "グループ全体（連結）"]
    s5000 = [3020, 9973, 12993]
    s5500 = [3520, 9473, 12993]
    w = 0.36
    for k, (name, col, vals) in enumerate([("法人間の価格 5,000 円", C1, s5000), ("法人間の価格 5,500 円", C2, s5500)]):
        xs = [i + (k - 0.5) * (w + 0.02) for i in range(3)]
        ax.bar(xs, vals, width=w, color=col, label=name, zorder=2)
        for x, v in zip(xs, vals):
            ax.text(x, v + 200, f"{v:,}", ha="center", va="bottom", fontsize=9, color=TEXT)
    for i, t in enumerate(["＋500 円", "−500 円", "変わらない"]):
        ax.text(i, 14900, t, ha="center", va="bottom", fontsize=10, color=TEXT, fontweight="bold")
    ax.set_xticks(range(3))
    ax.set_xticklabels(groups, fontsize=10, color=TEXT)
    ax.set_ylabel("粗利益（1 個あたり、円）", fontsize=9, color=TEXT2)
    ax.set_ylim(0, 18500)
    _style(ax)
    ax.legend(frameon=False, fontsize=9, loc="upper center", ncol=2, bbox_to_anchor=(0.5, 1.02))
    ax.set_title("図 1　会社の間の値段を上げると：会社ごとの粗利益は動き、グループ全体は変わらない", loc="left", fontsize=11, color=TEXT, pad=12)
    fig.text(0.01, 0.01, "シンガポールの公式 EC で売れた箱（1 個あたり）。外への売上・数量・為替・外部の費用・税率は同じ。WOM の計算（照合済み）。架空のモデル。",
             fontsize=7.5, color=TEXT2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(os.path.join(HERE, "ep2_fig1_transfer_price.png"))
    plt.close(fig)


def fig2():
    fig, ax = plt.subplots(figsize=(8, 4.6), dpi=150)
    items = ["売上", "売上原価", "粗利益"]
    t0 = [172800, 49056, 123744]
    t30 = [172800, 85560, 87240]
    w = 0.36
    for k, (name, col, vals) in enumerate([("関税 0%", C1, t0), ("関税 30%", C2, t30)]):
        xs = [i + (k - 0.5) * (w + 0.02) for i in range(3)]
        ax.bar(xs, vals, width=w, color=col, label=name, zorder=2)
        for x, v in zip(xs, vals):
            ax.text(x, v + 2500, f"{v:,}", ha="center", va="bottom", fontsize=9, color=TEXT)
    ax.text(1, 104000, "関税 36,504 円が\n在庫の原価に入り、\n売れた週の売上原価に", ha="center", va="bottom", fontsize=9, color=TEXT)
    ax.set_xticks(range(3))
    ax.set_xticklabels(items, fontsize=10, color=TEXT)
    ax.set_ylabel("箱 1 つ（24 個）、円", fontsize=9, color=TEXT2)
    ax.set_ylim(0, 200000)
    _style(ax)
    ax.legend(frameon=False, fontsize=9, loc="upper right")
    ax.set_title("図 2　タイの代理店へ売る箱：関税 30% は売上原価を増やし、粗利益を減らす", loc="left", fontsize=11, color=TEXT, pad=12)
    fig.text(0.01, 0.01, "関税は課税価格 5,070 円（評価用の商品価額 5,000 円 ＋ 運賃 70 円）× 30% ＝ 1 個 1,521 円。\n売上は 1,600 バーツ × 24 個（1 バーツ 4.5 円）。WOM の計算（照合済み）。架空のモデル。",
             fontsize=7.5, color=TEXT2)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(os.path.join(HERE, "ep2_fig2_tariff.png"))
    plt.close(fig)


if __name__ == "__main__":
    fig1()
    fig2()
