# -*- coding: utf-8 -*-
"""段 D2 の付録：比較画面の「需要の仮定」の写真と、画面の数字と CSV の見比べ表。

段 D1 の付録の作業（output/demand_stepD1/ws、案 C01〜C05）を使う。無ければ D1 の make_example.py で作る。
設例（C02 → C03）と、販促と channel_shift（C04 → C05）の 2 組を開き、代表の操作（供給の表の行 → 「需要の仮定で見る」）
を画面の関数で行い、写真を撮る。作業のフォルダは読むだけ（画面は書かない）。

    python docs/development/WOM_DemandPlanning_StepD2_appendix/make_screens.py

出力：この付録のフォルダの screens/*.png と screen_vs_csv.csv。
"""
import ctypes
import os
import subprocess
import sys
import time
import tkinter as tk

import pandas as pd

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, REPO)
os.chdir(REPO)
from wom.cockpit import compare_view_model as V  # noqa: E402
from wom.cockpit import compare_screen as S  # noqa: E402

WS = os.path.join(REPO, "output", "demand_stepD1", "ws")
SHOTS = os.path.join(HERE, "screens")
rows = []


def ensure_ws():
    if not os.path.exists(os.path.join(WS, "compare", "C04__C05", "demand_attribution.csv")):
        subprocess.check_call([sys.executable, os.path.join(REPO, "docs", "development",
                                                            "WOM_DemandPlanning_StepD1_appendix", "make_example.py")])


def shot(root, name):
    from PIL import ImageGrab
    root.attributes("-topmost", True)          # nothing else on the desktop may cover the window in the photo
    root.lift()
    root.focus_force()
    root.update()
    time.sleep(0.6)
    root.update()
    x, y = root.winfo_rootx(), root.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height())).save(os.path.join(SHOTS, name))


def check(pair, what, screen, csv):
    rows.append({"pair": pair, "what": what, "screen": screen, "csv": csv, "match": screen == csv})


def compare_tables(scr, base, alt):
    pair = f"{base}__{alt}"
    d = os.path.join(WS, "compare", pair)
    scr.assume_sku.set("全部")                 # the whole table (the jump filters it to one key)
    scr.assume_region.set("全部")
    scr._draw_assume_demand()
    t = scr.displayed_tables()
    at = pd.read_csv(os.path.join(d, "demand_attribution.csv"), dtype=str, keep_default_na=False)
    dm = t["assume_demand"]
    check(pair, "需要の差の行数", len(dm), len(at))
    for (_i, r), c in zip(dm.iterrows(), at.itertuples()):
        check(pair, f"{c.sku_id}:{c.region} {c.week} 基準・相手・差・原因",
              f"{r['週']} {int(r['基準'])} {int(r['相手'])} {int(r['差'])} {r['原因の行']}",
              f"{c.week} {int(c.qty_a)} {int(c.qty_b)} {int(c.diff)} {c.cause_rows}")
    at["diff"] = at["diff"].astype(int)
    tot = dict(zip(t["assume_text"]["part"], t["assume_text"]["text"]))["total"]
    rec = V.comparison(WS, base, alt)["record"]["measure_log_compare"]
    check(pair, "総 lot（基準 → 相手、差）", tot.split("、")[0],
          f"総 lot：基準 {rec['total_a']:,} → 相手 {rec['total_b']:,}（{rec['total_diff']:+,}）")
    check(pair, "需要の差の合計（CSV）", rec["total_diff"], int(at["diff"].sum()))
    ld = pd.read_csv(os.path.join(d, "measure_log_diff.csv"), dtype=str, keep_default_na=False)
    lg = t["assume_log"]
    shown = ld[ld["change"] != "same"]
    check(pair, "施策の記録の違いの行数（変えていない行を隠す）", len(lg), len(shown))
    for (_i, r), c in zip(lg.iterrows(), shown.itertuples()):
        eff = "あり" if c.affects_quantity == "1" else V.NO_QTY_EFFECT
        check(pair, f"{c.measure_id} {c.column or c.change}", f"{r['施策']} {r['変更']} {r['列']} {r['基準']} {r['相手']} "
              f"{r['数量への影響']}", f"{c.measure_id} {c.change} {c.column} {c.value_a} {c.value_b} {eff}")


def open_pair(root, base, alt):
    scr = S.CompareScreen(root, WS, base, alt)
    root.update()
    return scr


def main():
    ensure_ws()
    os.makedirs(SHOTS, exist_ok=True)
    root = tk.Tk()
    root.geometry("1700x980+10+10")
    root.title("経営コックピット — 事業計画の比較（段 D2 の付録）")
    # (1) 設例 C02 → C03
    scr = open_pair(root, "C02", "C03")
    scr.select("C03")
    scr.nb.select(scr.tab_assume)
    shot(root, "d2_store_0_assumption_top.png")
    scr.nb.select(scr.tab_supply)
    scr.supply_sku.set("COS_Serum")
    scr._draw_supply()
    iid = next(i for (tv, i), k in scr._row_keys.items() if tv == str(scr.supply_diff) and k == ("COS_Serum", "SG_Store"))
    scr.supply_diff.selection_set(iid)
    root.update()
    shot(root, "d2_store_1_supply_row_selected.png")
    scr.do_show_demand()
    shot(root, "d2_store_2_demand_assumption_W14.png")
    compare_tables(scr, "C02", "C03")
    scr.select_supply_key("COS_Serum", "SG_EC", "2027-W14")
    scr.do_show_demand()
    shot(root, "d2_store_3_same_demand_week.png")
    scr.destroy()
    # (2) 販促と channel_shift C04 → C05
    scr = open_pair(root, "C04", "C05")
    scr.select("C05")
    scr.select_supply_key("COS_Serum", "SG_EC", "2027-W30")
    scr.do_show_demand()
    shot(root, "d2_promo_shift_EC_W30.png")
    compare_tables(scr, "C04", "C05")
    scr.destroy()
    # (3) one side without a measure log
    scr = open_pair(root, "C01", "C02")
    scr.nb.select(scr.tab_assume)
    shot(root, "d2_one_side_without_log.png")
    scr.destroy()
    root.destroy()
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(HERE, "screen_vs_csv.csv"), index=False, encoding="utf-8-sig")
    print(f"{len(df)} checks, {int(df['match'].sum())} match, {int((~df['match']).sum())} differ")
    return 0 if df["match"].all() else 1


if __name__ == "__main__":
    sys.exit(main())
