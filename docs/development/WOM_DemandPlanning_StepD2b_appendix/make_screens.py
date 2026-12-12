# -*- coding: utf-8 -*-
"""段 D2b の付録：比較画面の「結果の差から戻る」の写真と、画面の数字と CSV の見比べ表。

段 D1 の付録の作業（output/demand_stepD1/ws、案 C01〜C05）を output/demand_stepD2b/ws に写し、新しい道具 2 で
C02 → C03・C04 → C05・C01 → C02 を並べ直してから、画面を開く（段 D1 の作業は変えない）。

    python docs/development/WOM_DemandPlanning_StepD2b_appendix/make_screens.py

出力：この付録のフォルダの screens/*.png と screen_vs_csv.csv。
"""
import ctypes
import os
import shutil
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
from wom.cockpit import case_runner as R  # noqa: E402
from wom.cockpit import compare_view_model as V  # noqa: E402
from wom.cockpit import compare_screen as S  # noqa: E402

SRC = os.path.join(REPO, "output", "demand_stepD1", "ws")
WS = os.path.join(REPO, "output", "demand_stepD2b", "ws")
SHOTS = os.path.join(HERE, "screens")
PAIRS = [("C02", "C03"), ("C04", "C05"), ("C01", "C02")]
rows = []


def ensure_ws():
    if not os.path.exists(os.path.join(SRC, "compare", "C04__C05", "demand_attribution.csv")):
        subprocess.check_call([sys.executable, os.path.join(REPO, "docs", "development",
                                                            "WOM_DemandPlanning_StepD1_appendix", "make_example.py")])
    if os.path.exists(WS):
        shutil.rmtree(WS)
    shutil.copytree(SRC, WS)
    for b, a in PAIRS:
        R.compare_cases(WS, b, a)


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


def scroll_to(scr, widget, up=0):
    scr.master.update_idletasks()
    h = max(1, scr._assume_area.winfo_height())
    scr.assume_scroll.yview_moveto(max(0, widget.winfo_y() - up) / h)
    scr.master.update()


def check(pair, what, screen, csv):
    rows.append({"pair": pair, "what": what, "screen": screen, "csv": csv, "match": str(screen) == str(csv)})


def compare_tables(scr, base, alt, weeks):
    pair = f"{base}__{alt}"
    md = pd.read_csv(os.path.join(WS, "compare", pair, V.TRACE_FILE), dtype={"lot_id": str}, keep_default_na=False)
    t = scr.displayed_tables()
    tw = t["trace_weeks"]
    g = md.groupby("week")
    check(pair, "計上週の数", len(tw), md["week"].nunique())
    for (_i, r), (w, x) in zip(tw.iterrows(), g):
        check(pair, f"{w} P0 の差・Lot_ID の数・行数", f"{r['計上週']} {r['P0 の差（円）']} {r['Lot_ID の数']} {r['行数']}",
              f"{w} {x['p0_diff'].sum():+,.0f} {x['lot_id'].replace('', '(Lot_ID なし)').nunique()} {len(x)}")
    tot = dict(zip(t["trace_text"]["part"], t["trace_text"]["text"]))["total"]
    # 段 D3: the label of the total is V.TRACE_TOTAL_LABEL ("全計画期間の P0 差"; before D3 "P0 の差の合計")
    check(pair, V.TRACE_TOTAL_LABEL, tot.split("（")[0], f"{V.TRACE_TOTAL_LABEL} {md['p0_diff'].sum():+,.0f} 円")
    for w in weeks:
        scr.select_trace_week(w)
        lots = scr.displayed_tables()["trace_lots"]
        x = md[md["week"] == w].assign(_a=lambda d: d["p0_diff"].abs()).sort_values(
            ["_a", "lot_id", "item"], ascending=[False, True, True])
        check(pair, f"{w} の Lot_ID の行数", len(lots), len(x))
        for (_i, r), c in zip(lots.iterrows(), x.itertuples()):
            check(pair, f"{w} {c.lot_id} {c.item}",
                  f"{r['Lot_ID']} {r['製品']} {r['販路']} {r['要求週']} {r['費目']} {r['基準（円）']} {r['相手（円）']} "
                  f"{r['差（円）']}",
                  f"{c.lot_id or '(Lot_ID なし)'} {c.sku_id} {c.region} {c.request_week} {c.item} {c.p0_a:+,.0f} "
                  f"{c.p0_b:+,.0f} {c.p0_diff:+,.0f}")


def main():
    ensure_ws()
    os.makedirs(SHOTS, exist_ok=True)
    root = tk.Tk()
    root.geometry("1700x980+10+10")
    root.title("経営コックピット — 事業計画の比較（段 D2b の付録）")
    # (1) 設例 C02 → C03
    scr = S.CompareScreen(root, WS, "C02", "C03")
    scr.select("C03")
    scr.nb.select(scr.tab_assume)
    compare_tables(scr, "C02", "C03", ["2027-W09"])
    scr.select_trace_week("2027-W09")
    scroll_to(scr, scr._trace_title, up=4)
    shot(root, "d2b_store_1_w09_lots.png")
    iid = next(i for i, r in scr._trace_rows.items() if r[0] == "COS_Serum:SG_Store:2027-W14:00001")
    scr.trace_lots.selection_set(iid)
    scr.select_trace_lot(iid)
    root.update()
    scroll_to(scr, scr._assume_bar2)
    shot(root, "d2b_store_2_lot_to_demand_row.png")
    scroll_to(scr, scr._assume_cause_title, up=10)
    shot(root, "d2b_store_3_lot_to_causes.png")
    scroll_to(scr, scr.trace_lot_msg, up=4)
    shot(root, "d2b_store_4_lot_selected_link.png")
    scr.destroy()
    # (2) 販促と channel_shift C04 → C05、W30
    scr = S.CompareScreen(root, WS, "C04", "C05")
    scr.select("C05")
    scr.nb.select(scr.tab_assume)
    compare_tables(scr, "C04", "C05", ["2027-W25", "2027-W30"])
    scr.select_trace_week("2027-W30")
    iid = next(i for i, r in scr._trace_rows.items() if r[0] == "COS_Serum:SG_EC:2027-W30:00001")
    scr.trace_lots.selection_set(iid)
    scr.select_trace_lot(iid)
    root.update()
    scroll_to(scr, scr._trace_title, up=4)
    shot(root, "d2b_promo_shift_w30.png")
    scr.destroy()
    # (3) C01 → C02（片方だけ施策の記録。需要が同じで、P0 の明細に差が無い）
    scr = S.CompareScreen(root, WS, "C01", "C02")
    scr.select("C02")
    scr.nb.select(scr.tab_assume)
    w = scr.displayed_tables()["trace_weeks"]
    if len(w):
        scr.select_trace_week(w["計上週"].iloc[0])
        first = next(iter(scr._trace_rows))
        scr.trace_lots.selection_set(first)
        scr.select_trace_lot(first)
    root.update()
    scroll_to(scr, scr._trace_title, up=4)
    shot(root, "d2b_C01_C02_no_p0_difference.png")
    scr.destroy()
    root.destroy()
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(HERE, "screen_vs_csv.csv"), index=False, encoding="utf-8-sig")
    print(f"{len(df)} checks, {int(df['match'].sum())} match, {int((~df['match']).sum())} differ")
    if (~df["match"]).any():
        print(df[~df["match"]].to_string())


if __name__ == "__main__":
    main()
