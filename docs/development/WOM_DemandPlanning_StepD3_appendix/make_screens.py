# -*- coding: utf-8 -*-
"""段 D3 の付録：画面の操作（のメソッド）だけで一往復を通し、写真と、画面の数字と CSV の見比べ表を作る。

段 D1 の付録の作業（output/demand_stepD1/ws、案 C01〜C05）を output/demand_stepD3/ws に写す（段 D1 の作業は変えない）。
写しに、C05 に反動減の行（R02、2027-W34 から 2 週・0.2）を足した案 C06 を置き（受入 10 の連動の写真のため）、
C02 → C03 を新しい道具 2 で並べ直してから、画面を開く。

    python docs/development/WOM_DemandPlanning_StepD3_appendix/make_screens.py

画面での操作：C02 を選ぶ → 複製（X 直営店 W27 ＝ C07）→「開店週…」で美容液・クリームの SG_Store を選び 2027-W27 →
「需要の差を見る（書かない）」→「変える」→「実行」→ C02 を基準・C07 を相手 →「並べる」→ 見出し「需要の仮定」→
「結果の差から戻る」で W09 → 美容液の Lot_ID。C06 では「施策の値…」で P02 の終了週を 2027-W34 にして確かめる（保存しない）。

出力：この付録のフォルダの screens/*.png と screen_vs_csv.csv（c06_measure_log.csv は C06 に置いた記録）。
"""
import csv
import ctypes
import hashlib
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
from wom.cockpit import case_actions as A  # noqa: E402
from wom.cockpit import case_runner as R  # noqa: E402
from wom.cockpit import cases as C  # noqa: E402
from wom.cockpit import compare_view_model as V  # noqa: E402
from wom.cockpit import compare_screen as S  # noqa: E402

SRC = os.path.join(REPO, "output", "demand_stepD1", "ws")
WS = os.path.join(REPO, "output", "demand_stepD3", "ws")
SHOTS = os.path.join(HERE, "screens")
TARGETS = ["COS_Serum|SG_Store", "COS_Cream|SG_Store"]
REBOUND = {"measure_id": "R02", "version": "v1", "p_type": "promotion", "measure_kind": "promo_rebound",
           "sku_id": "COS_Serum", "region": "SG_Store", "start_week": "2027-W34", "end_week": "", "param_1": "2",
           "param_2": "0.2", "evidence_class": "assumption", "basis_note": "教育用の仮定（販促後の落ち込み）"}
rows = []


def check(what, screen, csv_value):
    rows.append({"what": what, "screen": screen, "csv": csv_value, "match": str(screen) == str(csv_value)})


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def ensure_ws():
    if not os.path.exists(os.path.join(SRC, "compare", "C04__C05", "demand_attribution.csv")):
        subprocess.check_call([sys.executable, os.path.join(REPO, "docs", "development",
                                                            "WOM_DemandPlanning_StepD1_appendix", "make_example.py")])
    if os.path.exists(WS):
        shutil.rmtree(WS)
    shutil.copytree(SRC, WS)
    # C06: C05 with a rebound row after the store promotion (the linked change of 受入 10)
    c6 = C.copy_case(WS, "C05", "S＋販促＋反動減（付録）")
    _f, log_rows, _p = C.read_measure_log(WS, "C05")
    p = os.path.join(HERE, "c06_measure_log.csv")
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        w = csv.DictWriter(f, fieldnames=list(REBOUND), lineterminator="\n")
        w.writeheader()
        for r in log_rows:
            w.writerow({k: r.get(k, "") for k in REBOUND})
        w.writerow(REBOUND)
    C.set_measure_log(WS, c6, p)
    R.compare_cases(WS, "C02", "C03")
    return c6


def shot(root, name, win=None):
    """The window's own picture (PrintWindow): another window or a taskbar preview on the desktop cannot get into it.
    The mouse is not moved and the keyboard focus is not taken."""
    from PIL import Image
    win = win or root
    root.update()
    time.sleep(0.6)
    root.update()
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    hwnd = u.GetParent(win.winfo_id()) or win.winfo_id()
    w, h = win.winfo_width(), win.winfo_height()
    dc = u.GetDC(hwnd)
    mdc = g.CreateCompatibleDC(dc)
    bmp = g.CreateCompatibleBitmap(dc, w, h)
    g.SelectObject(mdc, bmp)
    u.PrintWindow(win.winfo_id(), mdc, 2)                    # PW_RENDERFULLCONTENT; the client area of the window
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetBitmapBits(bmp, len(buf), buf)
    Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).save(os.path.join(SHOTS, name))
    g.DeleteObject(bmp)
    g.DeleteDC(mdc)
    u.ReleaseDC(hwnd, dc)


def scroll_to(scr, widget, up=0):
    scr.master.update_idletasks()
    h = max(1, scr._assume_area.winfo_height())
    scr.assume_scroll.yview_moveto(max(0, widget.winfo_y() - up) / h)
    scr.master.update()


def main():
    c6 = ensure_ws()
    os.makedirs(SHOTS, exist_ok=True)
    root = tk.Tk()
    root.geometry("1700x980+10+10")
    root.title("経営コックピット — 事業計画の比較（段 D3 の付録）")
    scr = S.CompareScreen(root, WS)
    root.update()
    # (1) 複製と開店週
    scr.select("C02")
    assert scr.do_copy("X 直営店 W27").ok
    x = scr.selected
    root.update()
    shot(root, "d3_1_measure_buttons.png")
    scr._dlg_measure_launch()
    h = scr._mlaunch_dialog
    h["tree"].selection_set(TARGETS)
    h["entry"].insert(0, "2027-W27")
    root.update()
    h["dialog"].geometry("+60+60")
    shot(root, "d3_2_launch_dialog.png", h["dialog"])
    before = {f: sha(os.path.join(WS, x, "model", f)) for f in (C.MEASURE_LOG, C.DEMAND, C.MEASURE_TRACE)}
    case_before = sha(os.path.join(WS, x, C.CASE_FILE))
    r = h["preview_fn"]()
    root.update()
    shot(root, "d3_3_launch_preview.png", h["dialog"])
    pv = r.data["preview"]
    check("書かない確認：総 lot の差", pv["total_diff"], -91)
    check("書かない確認：製品 × 販路の差", "、".join(f"{k['sku_id']}:{k['region']} {k['diff']}" for k in pv["keys"]),
          "COS_Cream:SG_Store -39、COS_Serum:SG_Store -52")
    for f, hsh in before.items():
        check(f"書かない確認の後の hash：{f}", sha(os.path.join(WS, x, "model", f)), hsh)
    check("書かない確認の後の hash：case.json", sha(os.path.join(WS, x, C.CASE_FILE)), case_before)
    assert h["ok"]().ok
    root.update()
    for f in (C.DEMAND,):
        check(f"保存の後：{x} の {f} と C03 のバイト", sha(os.path.join(WS, x, "model", f)),
              sha(os.path.join(WS, "C03", "model", f)))
    _f, lrows, _p = C.read_measure_log(WS, x)
    check("保存の後：版が v2 の行", ",".join(sorted(r["measure_id"] for r in lrows if r["version"] == "v2")),
          "M01_LAUNCH,M01_RAMP,M04_LAUNCH,M04_RAMP")
    check("保存の後：案の状態", C.status(WS, x)["state"], C.ST_NOT_RUN)
    # (2) 実行と比較
    assert scr.do_run().ok
    scr.wait_idle(1800)
    check("実行の後：案の状態", C.status(WS, x)["state"], C.ST_DONE)
    scr.select("C02")
    scr._set_role("base")
    scr.select(x)
    scr._set_role("alt")
    assert scr.do_compare().ok
    scr.wait_idle(1800)
    for f in ("money_by_week_sku.csv", V.TRACE_FILE, "demand_attribution.csv", "measure_log_diff.csv"):
        pa, pr = (os.path.join(WS, "compare", p, f) for p in (f"C02__{x}", "C02__C03"))
        if os.path.exists(pr):
            check(f"比較の結果：C02→{x} と C02→C03 の {f}（バイト）", sha(pa), sha(pr))
    # (3) 需要の仮定と、結果の差から戻る
    scr.nb.select(scr.tab_assume)
    root.update()
    t = scr.displayed_tables()
    check("需要の仮定：施策の記録の違い（changed）", len(t["assume_log"]), 8)
    scr.assume_show_same.set(True)
    scr._draw_assume_log()
    check("需要の仮定：同じ行も出したときの行数", len(scr.displayed_tables()["assume_log"]), 20)
    scr.assume_show_same.set(False)
    scr._draw_assume_log()
    dm = t["assume_demand"]
    att = pd.read_csv(os.path.join(WS, "compare", f"C02__{x}", "demand_attribution.csv"), dtype=str,
                      keep_default_na=False)
    check("需要の仮定：需要の差の行数", len(dm), len(att))
    check("需要の仮定：需要の差の行（週・基準・相手・差・原因）",
          [(r["週"], int(r["基準"]), int(r["相手"]), int(r["差"]), r["原因の行"]) for _i, r in dm.iterrows()],
          [(r.week, int(r.qty_a), int(r.qty_b), int(r.diff), r.cause_rows) for r in att.itertuples()])
    scr.assume_scroll.yview_moveto(0)
    root.update()
    shot(root, "d3_4_assumption_tab.png")
    md = pd.read_csv(os.path.join(WS, "compare", f"C02__{x}", V.TRACE_FILE), dtype={"lot_id": str},
                     keep_default_na=False)
    tot = dict(zip(t["trace_text"]["part"], t["trace_text"]["text"]))["total"]
    check("結果の差から戻る：合計の見出しと値", tot.split("（")[0], f"{V.TRACE_TOTAL_LABEL} {md['p0_diff'].sum():+,.0f} 円")
    scr.select_trace_week("2027-W09")
    lots = scr.displayed_tables()["trace_lots"]
    check("結果の差から戻る：W09 の Lot_ID", sorted(lots["Lot_ID"]),
          sorted(md.loc[md["week"] == "2027-W09", "lot_id"]))
    iid = next(i for i, r in scr._trace_rows.items() if r[0] == "COS_Serum:SG_Store:2027-W14:00001")
    scr.trace_lots.selection_set(iid)
    lk = scr.select_trace_lot(iid)
    root.update()
    check("結果の差から戻る：Lot_ID から需要の行", lk["kind"], "found")
    cz = scr.displayed_tables()["assume_cause"]
    check("結果の差から戻る：原因の行", list(cz["施策@版"]), ["M01_LAUNCH@v1 → v2", "M01_RAMP@v1 → v2"])
    scroll_to(scr, scr._trace_title, up=4)
    shot(root, "d3_5_trace_w09.png")
    notes = "\n".join(scr.displayed_tables()["notes"]["note"])
    for n in V.EVALUATION_NOTES:
        check(f"④ 読むときの注意：{n[:12]}…", n in notes, True)
    # (4) 施策の値（C06：販促の終了週と反動減の連動、保存しない）
    scr.select(c6)
    root.update()
    shot(root, "d3_6_measure_case_inputs.png")
    scr._dlg_measure_values()
    hv = scr._mvalues_dialog
    hv["tree"].selection_set("P02")
    hv["build"]()
    e, _f = hv["entries"]["end_week"]
    e.delete(0, "end")
    e.insert(0, "2027-W34")
    log_before = sha(os.path.join(WS, c6, "model", C.MEASURE_LOG))
    r = hv["preview_fn"]()
    root.update()
    hv["dialog"].geometry("+60+60")
    shot(root, "d3_7_values_dialog_linked_preview.png", hv["dialog"])
    check("施策の値：連動して変わる行", [c["measure_id"] for c in r.data["preview"]["changes"] if c["linked"]], ["R02"])
    check("施策の値：書かない確認の後の hash", sha(os.path.join(WS, c6, "model", C.MEASURE_LOG)), log_before)
    hv["dialog"].destroy()
    scr.destroy()
    root.destroy()
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(HERE, "screen_vs_csv.csv"), index=False, encoding="utf-8-sig")
    print(f"{len(df)} checks, {int(df['match'].sum())} match, {int((~df['match']).sum())} differ")
    if (~df["match"]).any():
        print(df[~df["match"]].to_string())


if __name__ == "__main__":
    main()
