# -*- coding: utf-8 -*-
"""段 U1 の付録：画面の操作（のメソッド）だけで、元の案 C01（需要 CSV だけ）から M01 の初期案を作り、写真と再現の記録を作る。

    python docs/development/WOM_DemandPlanning_StepU1_appendix/make_screens.py

作業：output/demand_stepU1/ws（このスクリプトだけが作る。あれば消して作り直す）。元のモデル（data/sample）は写すだけ。
1. ① の「需要の最初の案を作る…」を開く（複製元 C01、複製元の条件）→ 写真 u1_1
2. 8 組に、開店週・定常の週販・立ち上がり（13 週・0.5）・値の性質（仮定）・出典の種類（assumption）、事業の記録を入れて
   「需要を確かめる（書かない）」→ 写真 u1_2
3. 「保存する（案を作る）」→ C02。② の「需要の作り方（方式）」→ 写真 u1_3
4. C01 と C02 の需要 CSV をバイトで比べる → reproduce.json
写真を撮るとき、マウスは動かさず、キーの入力の先（フォーカス）も取らない。
"""
import csv
import ctypes
import hashlib
import io
import json
import os
import shutil
import sys
import time

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))
SHOTS = os.path.join(HERE, "screens")
WS = os.path.join(REPO, "output", "demand_stepU1", "ws")
COS = os.path.join(REPO, "data", "sample", "cosmetics-sg-th-2027-2029")

from wom.cockpit import cases as C                       # noqa: E402
from test_cockpit_m01_initial_case import METHOD, example_rows   # noqa: E402  (the test's values: one source)


def shot(root, name, win=None):
    """The window's own picture (PrintWindow): another window cannot get into it."""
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
    u.PrintWindow(win.winfo_id(), mdc, 2)
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetBitmapBits(bmp, len(buf), buf)
    Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).save(os.path.join(SHOTS, name))
    g.DeleteObject(bmp)
    g.DeleteDC(mdc)
    u.ReleaseDC(hwnd, dc)


def main():
    import tkinter as tk
    if os.path.exists(WS):
        shutil.rmtree(WS)
    os.makedirs(os.path.dirname(WS), exist_ok=True)
    C.create_workspace(WS, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    root = tk.Tk()
    root.geometry("1500x950+20+20")
    from wom.cockpit.compare_screen import CompareScreen
    scr = CompareScreen(root, WS)
    root.update()
    scr._dlg_m01()
    h = scr._m01_dialog
    d = h["dialog"]
    d.geometry("+40+40")
    shot(root, "u1_1_dialog_conditions.png", d)
    h["name"].insert(0, "A M01 初期案")
    for r in example_rows():
        for c, w in h["cells"][(r["sku_id"], r["region"])].items():
            w.set(r[c]) if hasattr(w, "current") else w.insert(0, r[c])
    for k, w in h["method"].items():
        w.insert(0, METHOD[k])
    pv = h["preview_fn"]()
    assert pv.ok, pv.message
    shot(root, "u1_2_dialog_confirmed.png", d)
    sv = h["save_fn"]()
    assert sv.ok, sv.message
    a = scr.selected
    root.update()
    shot(root, "u1_3_inputs_method.png")
    scr.destroy()
    root.destroy()
    o, n = (open(os.path.join(WS, c, "model", C.DEMAND), "rb").read() for c in ("C01", a))
    rows = list(csv.DictReader(io.StringIO(n.decode("utf-8"))))
    rec = {"workspace": os.path.relpath(WS, REPO), "base": "C01", "new": a, "same_bytes": o == n,
           "sha256_base": hashlib.sha256(o).hexdigest(), "sha256_new": hashlib.sha256(n).hexdigest(),
           "rows": len(rows), "lots": sum(int(r["quantity"]) for r in rows),
           "keys": len({(r["sku_id"], r["region"]) for r in rows}), "preview": pv.message, "save": sv.message,
           "measure_log_rows": len(C.read_measure_log(WS, a)[1]), "demand_method": C.demand_method(WS, a)}
    with open(os.path.join(HERE, "reproduce.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(json.dumps({k: rec[k] for k in ("new", "same_bytes", "sha256_new", "rows", "lots", "keys")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
