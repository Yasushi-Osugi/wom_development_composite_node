# -*- coding: utf-8 -*-
"""演技用：3 案（現状維持・小規模・拡大）のタイ向け lot の週末資金残高を重ねる（rehearsal_compare.py の後に実行）。"""
import numpy as np, pandas as pd, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = "output/rehearsal"
cur = np.load(f"{ROOT}/curves.npy")
wk = pd.read_csv(f"{ROOT}/weeks.csv", index_col=0).iloc[:, 0].to_dict()
inv = {v: k for k, v in wk.items()}
a, b = inv["2027-W40"], inv["2028-W40"]
x = np.arange(a, b + 1)
for f in ("Noto Sans CJK JP", "IPAexGothic", "Yu Gothic", "Meiryo", "MS Gothic"):
    if any(f in x.name for x in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = f
        break
fig, ax = plt.subplots(figsize=(10, 4.8), dpi=120)
spec = [(0, "現状維持（基準）", "#5B6770"), (1, "小規模案（50万円・4週・週+2 lot）", "#2A78D6"),
        (2, "拡大案（200万円・8週・週+3 lot）", "#E07B39")]
for i, name, c in spec:
    ax.plot(x, cur[i, a:b + 1] / 1e4, lw=2, color=c, label=name)
ax.axhline(-500, color="#B3261E", lw=1.2, ls="--", label="資金枠 −500 万円")
ax.axhline(0, color="#999999", lw=0.8)
ticks = [k for k in x if wk[k].endswith(("W01", "W13", "W27", "W40"))]
ax.set_xticks(ticks, [wk[k] for k in ticks])
ax.set_ylabel("週末の資金残高（万円）")
ax.set_title("タイ向け lot に対応付けた取引の資金収支（仕入支払 4 週後・回収 8 週後・期首資金 0、仮定）", fontsize=10)
ax.grid(axis="y", color="#E5E5E5")
for s in ("top", "right"):
    ax.spines[s].set_visible(False)
ax.legend(frameon=False, fontsize=9, loc="upper left")
fig.tight_layout()
fig.savefig("docs/design/drafts/WOM_FinancialLayer_Rehearsal_appendix/rehearsal_3cases_cash.png")
print("saved")
