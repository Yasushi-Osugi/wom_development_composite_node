# -*- coding: utf-8 -*-
"""段 D4 の付録：画面の操作（のメソッド）だけで例 A・B・C を通し、写真と、画面の数字と CSV の見比べ表を作る。

段 D1 の付録の作業（output/demand_stepD1/ws、案 C01〜C05）を output/demand_stepD4/ws に写す（段 D1 の作業は変えない）。
写しに、C05 に反動減の行（R02）を足した案 C06 を置く（段 D3 の付録と同じ記録。例 B の照合の相手）。

    python docs/development/WOM_DemandPlanning_StepD4_appendix/make_screens.py

例 A：C04 を選ぶ → 複製（X 直営店の販促 ＝ C07）→「販促を加える…」で COS_Serum:SG_Store、2027-W30〜W33、1.5 倍 →
      「需要の差を見る（書かない）」→「変える」→「実行」→ C04 を基準・C07 を相手 →「並べる」→「需要の仮定」→
      「結果の差から戻る」。比べる相手：C04→C05 の結果（バイト）。
例 B：C04 を複製（C08）→ 反動減も見込む（2 週・0.2）で加える → 需要が C06 とバイトで同じ（実行はしない）。
例 C：C07 で「この案では販促を実施しない…」→ P01 を選ぶ → 確かめる → 外す（案内に「続ける」）→ 実行 → 並べる。
      需要が C04 とバイトで同じ、比べた結果の差が 0。

写真を撮るとき、マウスは動かさず、キーの入力の先（フォーカス）も取らない（Owner が PC を使っていてもよいように）。
出力：この付録のフォルダの screens/*.png と screen_vs_csv.csv（c06_measure_log.csv は C06 に置いた記録）。
"""
import csv
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import tkinter as tk
from tkinter import messagebox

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
WS = os.path.join(REPO, "output", "demand_stepD4", "ws")
SHOTS = os.path.join(HERE, "screens")
REBOUND = {"measure_id": "R02", "version": "v1", "p_type": "promotion", "measure_kind": "promo_rebound",
           "sku_id": "COS_Serum", "region": "SG_Store", "start_week": "2027-W34", "end_week": "", "param_1": "2",
           "param_2": "0.2", "evidence_class": "assumption", "basis_note": "教育用の仮定（販促後の落ち込み）"}
PROMO = {"start_week": "2027-W30", "end_week": "2027-W33", "ratio": "1.5"}
RESULT_FILES = ("money_by_week_sku.csv", V.TRACE_FILE, "demand_attribution.csv")
rows = []


def check(what, screen, csv_value):
    rows.append({"what": what, "screen": screen, "csv": csv_value, "match": str(screen) == str(csv_value)})


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def tree_sha(ws, cid):
    d = C.case_dir(ws, cid)
    out = {}
    for root, _ds, fs in os.walk(d):
        for f in sorted(fs):
            p = os.path.join(root, f)
            out[os.path.relpath(p, d)] = sha(p)
    return hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()


def ensure_ws():
    if not os.path.exists(os.path.join(SRC, "compare", "C04__C05", "demand_attribution.csv")):
        subprocess.check_call([sys.executable, os.path.join(REPO, "docs", "development",
                                                            "WOM_DemandPlanning_StepD1_appendix", "make_example.py")])
    if os.path.exists(WS):
        shutil.rmtree(WS)
    shutil.copytree(SRC, WS)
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


def compare_on_screen(scr, base, alt):
    scr.select(base)
    scr._set_role("base")
    scr.select(alt)
    scr._set_role("alt")
    assert scr.do_compare().ok
    scr.wait_idle(1800)


def main():
    c6 = ensure_ws()
    os.makedirs(SHOTS, exist_ok=True)
    root = tk.Tk()
    root.geometry("1700x980+10+10")
    root.title("経営コックピット — 事業計画の比較（段 D4 の付録）")
    scr = S.CompareScreen(root, WS)
    root.update()
    c4_before = tree_sha(WS, "C04")
    # ── 例 A：販促を加える ──
    scr.select("C04")
    assert scr.do_copy("X 直営店の販促").ok
    x = scr.selected
    root.update()
    shot(root, "d4_1_promo_buttons.png")
    check("ボタン：施策の記録の案に出るもの", "・".join(w.cget("text") for w in scr._measure_buttons if w.grid_info()),
          "開店週…・施策の値…・販促を加える…・この案では販促を実施しない…")
    scr._dlg_promo_add()
    h = scr._promo_add_dialog
    h["combo"].set("COS_Serum:SG_Store")
    for c, v in PROMO.items():
        h["entries"][c].insert(0, v)
    root.update()
    h["dialog"].geometry("+60+60")
    before = tree_sha(WS, x)
    r = h["preview_fn"]()
    root.update()
    shot(root, "d4_2_add_dialog_preview.png", h["dialog"])
    pv = r.data["preview"]
    check("例 A 書かない確認：総 lot の差", pv["total_diff"], 4)
    check("例 A 書かない確認：製品 × 販路の差", "、".join(f"{k['sku_id']}:{k['region']} {k['diff']}" for k in pv["keys"]),
          "COS_Serum:SG_EC -4、COS_Serum:SG_Store 8")
    check("例 A 書かない確認：加わる行", pv["lines"],
          ["P01,v1,promotion,promo_uplift,COS_Serum,SG_Store,2027-W30,2027-W33,1.5,,assumption,画面から加えた仮定"])
    check("例 A 書かない確認の後：案のファイル全体の hash", tree_sha(WS, x), before)
    assert h["ok"]().ok
    root.update()
    check(f"例 A 保存の後：{x} と C05 の需要（バイト）", sha(os.path.join(WS, x, "model", C.DEMAND)),
          sha(os.path.join(WS, "C05", "model", C.DEMAND)))
    ch = C.read_case(WS, x)["changes"][-1]
    check("例 A 変更履歴：種類・行・総 lot", (ch["what"], [r["measure_id"] for r in ch["rows"]], ch["total_lots"]),
          ("measure_add", ["P01"], 3787))
    check("例 A 変更履歴：記録の sha256", ch["sha256"], sha(os.path.join(WS, x, "model", C.MEASURE_LOG)))
    check("例 A：元の案 C04 のファイル全体の hash", tree_sha(WS, "C04"), c4_before)
    assert scr.do_run().ok
    scr.wait_idle(1800)
    check("例 A 実行の後：案の状態", C.status(WS, x)["state"], C.ST_DONE)
    compare_on_screen(scr, "C04", x)
    shutil.copytree(os.path.join(WS, "compare", f"C04__{x}"), os.path.join(WS, "compare", f"C04__{x}_exampleA"))
    for f in RESULT_FILES:
        pa, pr = (os.path.join(WS, "compare", p, f) for p in (f"C04__{x}", "C04__C05"))
        if f == "demand_attribution.csv":     # the screen numbers the new promotion P01; the D1 example used P02
            ta = open(pa, encoding="utf-8").read()
            tr = open(pr, encoding="utf-8").read()
            check(f"例 A 比較の結果：C04→{x} と C04→C05 の {f}（バイト。施策の番号だけ違う）", ta == tr, False)
            check(f"例 A 比較の結果：C04→{x} と C04→C05 の {f}（P01 を P02 と読めば同じ文）",
                  ta.replace("P01", "P02") == tr, True)
        else:
            check(f"例 A 比較の結果：C04→{x} と C04→C05 の {f}（バイト）", sha(pa), sha(pr))
    scr.nb.select(scr.tab_assume)
    root.update()
    t = scr.displayed_tables()
    lg = t["assume_log"]
    check("例 A 需要の仮定：施策の記録の違いの行数", len(lg), 1)
    dm = t["assume_demand"]
    att = pd.read_csv(os.path.join(WS, "compare", f"C04__{x}", "demand_attribution.csv"), dtype=str,
                      keep_default_na=False)
    check("例 A 需要の仮定：需要の差の行（週・基準・相手・差・原因）",
          [(r["週"], int(r["基準"]), int(r["相手"]), int(r["差"]), r["原因の行"]) for _i, r in dm.iterrows()],
          [(r.week, int(r.qty_a), int(r.qty_b), int(r.diff), r.cause_rows) for r in att.itertuples()])
    check("例 A 需要の仮定：原因の行（画面）", sorted(set(dm["原因の行"])), ["P01"])
    check("例 A 需要の仮定：原因の文（CSV）が P01 の追加", all(n.startswith("P01 を追加") for n in att["cause_note"]), True)
    scr.assume_scroll.yview_moveto(0)
    root.update()
    shot(root, "d4_3_assumption_added.png")
    md = pd.read_csv(os.path.join(WS, "compare", f"C04__{x}", V.TRACE_FILE), dtype={"lot_id": str},
                     keep_default_na=False)
    tot = dict(zip(t["trace_text"]["part"], t["trace_text"]["text"]))["total"]
    check("例 A 結果の差から戻る：合計", tot.split("（")[0], f"{V.TRACE_TOTAL_LABEL} {md['p0_diff'].sum():+,.0f} 円")
    lot = next((l for l in md["lot_id"] if l.startswith("COS_Serum:SG_Store:2027-W3")), None)
    if lot:
        wk = md.loc[md["lot_id"] == lot, "week"].iloc[0]
        scr.select_trace_week(wk)
        iid = next(i for i, r in scr._trace_rows.items() if r[0] == lot)
        scr.trace_lots.selection_set(iid)
        lk = scr.select_trace_lot(iid)
        root.update()
        check(f"例 A 結果の差から戻る：{lot} から需要の行", lk["kind"], "found")
        cz = scr.displayed_tables()["assume_cause"]
        check("例 A 結果の差から戻る：原因の行に P01", any("P01" in v for v in cz["施策@版"]), True)
        scroll_to(scr, scr._trace_title, up=4)
        shot(root, "d4_4_trace_added_promo.png")
    notes = "\n".join(scr.displayed_tables()["notes"]["note"])
    for n in V.EVALUATION_NOTES:
        check(f"④ 読むときの注意：{n[:14]}…", n in notes, True)
    # ── 例 B：反動減つきで加える（実行しない） ──
    scr.select("C04")
    assert scr.do_copy("Y 販促＋反動減").ok
    y = scr.selected
    scr._dlg_promo_add()
    h = scr._promo_add_dialog
    h["combo"].set("COS_Serum:SG_Store")
    h["rebound"].set(True)
    for c, v in {**PROMO, "rebound_weeks": "2", "rebound_rate": "0.2"}.items():
        h["entries"][c].insert(0, v)
    h["sync"]()
    root.update()
    check("例 B 反動減の開始週（自動・入力できない）",
          (h["entries"]["rebound_start"].get(), h["entries"]["rebound_start"].instate(["disabled"])), ("2027-W34", True))
    h["preview_fn"]()
    root.update()
    h["dialog"].geometry("+60+60")
    shot(root, "d4_5_add_with_rebound.png", h["dialog"])
    assert h["ok"]().ok
    check(f"例 B 保存の後：{y} と C06 の需要（バイト）", sha(os.path.join(WS, y, "model", C.DEMAND)),
          sha(os.path.join(WS, c6, "model", C.DEMAND)))
    # ── 例 C：X で販促を実施しない ──
    scr.select(x)
    root.update()
    scr._dlg_promo_remove()
    h = scr._promo_remove_dialog
    h["tree"].selection_set("P01")
    root.update()
    h["dialog"].geometry("+60+60")
    before = tree_sha(WS, x)
    r = h["preview_fn"]()
    root.update()
    shot(root, "d4_6_remove_dialog_preview.png", h["dialog"])
    check("例 C 書かない確認：外れる行", r.data["preview"]["lines"],
          ["P01,v1,promotion,promo_uplift,COS_Serum,SG_Store,2027-W30,2027-W33,1.5,,assumption,画面から加えた仮定"])
    check("例 C 書かない確認：総 lot の差", r.data["preview"]["total_diff"], -4)
    check("例 C 書かない確認の後：案のファイル全体の hash", tree_sha(WS, x), before)
    check("例 C 元の案を残す案内（比べた・実行済みの案）", h["warning"], A.REMOVE_KEEP_ORIGINAL)
    asked = []
    orig = messagebox.askokcancel
    messagebox.askokcancel = lambda *a, **k: (asked.append(a[1]), True)[1]   # 「続ける」を押した場合
    try:
        assert h["ok"]().ok
    finally:
        messagebox.askokcancel = orig
    check("例 C 保存の前に案内を出した", len(asked) == 1 and A.REMOVE_KEEP_ORIGINAL in asked[0], True)
    check(f"例 C 保存の後：{x} と C04 の需要（バイト）", sha(os.path.join(WS, x, "model", C.DEMAND)),
          sha(os.path.join(WS, "C04", "model", C.DEMAND)))
    ch = C.read_case(WS, x)["changes"][-1]
    check("例 C 変更履歴：種類・外した行の全文", (ch["what"], [",".join(r.values()) for r in ch["rows"]]),
          ("measure_remove",
           ["P01,v1,promotion,promo_uplift,COS_Serum,SG_Store,2027-W30,2027-W33,1.5,,assumption,画面から加えた仮定"]))
    assert scr.do_run().ok
    scr.wait_idle(1800)
    compare_on_screen(scr, "C04", x)
    att = pd.read_csv(os.path.join(WS, "compare", f"C04__{x}", "demand_attribution.csv"), dtype=str,
                      keep_default_na=False)
    md = pd.read_csv(os.path.join(WS, "compare", f"C04__{x}", V.TRACE_FILE), dtype={"lot_id": str},
                     keep_default_na=False)
    check("例 C 比較：需要の差の行数", len(att), 0)
    check("例 C 比較：P0 差の合計", float(md["p0_diff"].sum()) if len(md) else 0.0, 0.0)
    scr.nb.select(scr.tab_assume)
    root.update()
    scr.assume_scroll.yview_moveto(0)
    root.update()
    shot(root, "d4_7_after_remove_compare.png")
    scr.destroy()
    root.destroy()
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(HERE, "screen_vs_csv.csv"), index=False, encoding="utf-8-sig")
    print(f"{len(df)} checks, {int(df['match'].sum())} match, {int((~df['match']).sum())} differ")
    if (~df["match"]).any():
        print(df[~df["match"]].to_string())


if __name__ == "__main__":
    main()
