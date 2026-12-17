# -*- coding: utf-8 -*-
"""段 U2 の付録：画面の操作（のメソッド）だけで、M01 の案から M02 の案を作り、写真と再現の記録を作る。

    python docs/development/WOM_DemandPlanning_StepU2_appendix/make_screens.py

作業：output/demand_stepU2/ws（このスクリプトだけが作る。あれば消して作り直す）。元のモデル（data/sample）は写すだけ。
1. 元の案 C01（需要 CSV だけ）から、U1 の M01 の案 A（C02）を作る（テストと同じ値）
2. 「需要の最初の案を作る…」を開き、複製元を A にする → 表の初期値が A の記録から入る → 写真 u2_1
3. 8 組すべてを M02 の等価の値（V＝200×定常の週販、試用実施率 0.2、試用後の購入率 0.5、購入 1 件の数量 1.2）にして
   「需要を確かめる（書かない）」→ 写真 u2_2。保存 → E（C03）。A と E の需要 CSV をバイトで比べる → reproduce.json
4. A から、SG_EC（COS_Serum）だけを M02（V 1200・試用実施率 0.10。A と同じ 3 lot）にした B（C04）を作り、
   B から試用実施率だけを 0.12 にした B2（C05）を作る。② の写真 u2_3（B2）
5. A から、SG_EC だけを M02（V 500 → 丸め前 2.5 lot → 3、相対差 20%）にした R（C06）を作る。確認の文の写真 u2_4、② の写真 u2_5
6. B と B2 を実行して並べ、「需要の仮定」のタブで SG_EC × 2027-W20 の原因の行 → 写真 u2_6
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
WS = os.path.join(REPO, "output", "demand_stepU2", "ws")
COS = os.path.join(REPO, "data", "sample", "cosmetics-sg-th-2027-2029")
EC = ("COS_Serum", "SG_EC")

from wom.cockpit import cases as C                                     # noqa: E402
from wom.cockpit import compare_view_model as V                        # noqa: E402
from test_cockpit_m01_initial_case import METHOD, example_rows        # noqa: E402  (the test's values: one source)
from test_cockpit_m02_initial_case import m02_example_rows             # noqa: E402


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


def put(w, v):
    if hasattr(w, "current"):
        w.set(v)
    else:
        w.delete(0, "end")
        w.insert(0, v)


def dialog(scr, parent, name, rows, root, shots=()):
    """Open the dialog, choose the parent, put the rows and the business record, check, save. shots: (after the
    parent is chosen, after the check) file names, or None."""
    scr._dlg_m01()
    h = scr._m01_dialog
    h["dialog"].geometry("+30+20")
    h["parent"].set(parent)
    h["fill"]()
    if shots and shots[0]:
        shot(root, shots[0], h["dialog"])
    put(h["name"], name)
    for r in rows:
        k = (r["sku_id"], r["region"])
        for c, w in {**h["cells"][k], **h["m02_cells"][k]}.items():
            if c not in r:                                 # keep the initial value (e.g. the method M01)
                continue
            v = r[c]
            put(w, C.SCOPE_LABELS.get(v, v) if c == "scope" else v)
    for k, w in h["method"].items():
        put(w, METHOD[k])
    pv = h["preview_fn"]()
    assert pv.ok, pv.message
    if shots and shots[1]:
        shot(root, shots[1], h["dialog"])
    sv = h["save_fn"]()
    assert sv.ok, sv.message
    root.update()
    return scr.selected, pv, sv


def main():
    import tkinter as tk
    if os.path.exists(WS):
        shutil.rmtree(WS)
    os.makedirs(os.path.dirname(WS), exist_ok=True)
    os.makedirs(SHOTS, exist_ok=True)
    C.create_workspace(WS, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    root = tk.Tk()
    root.geometry("1500x950+20+20")
    from wom.cockpit.compare_screen import CompareScreen
    scr = CompareScreen(root, WS)
    root.update()
    a, _pv, _sv = dialog(scr, "C01", "A M01", example_rows(), root)
    e, pv_e, sv_e = dialog(scr, a, "E M02 等価", m02_example_rows(), root,
                           ("u2_1_dialog_from_m01_case.png", "u2_2_dialog_m02_confirmed.png"))
    b, _pv, _sv = dialog(scr, a, "B SG_EC M02 試用 0.10", m02_example_rows(
        only={EC}, over={EC: {"visits_per_week": "1200", "trial_rate": "0.10"}}), root)
    b2, _pv, _sv = dialog(scr, b, "B2 試用 0.12", m02_example_rows(
        only={EC}, over={EC: {"visits_per_week": "1200", "trial_rate": "0.12"}}), root)
    shot(root, "u2_3_inputs_m02_method.png")
    r, pv_r, _sv = dialog(scr, a, "R SG_EC 丸め", m02_example_rows(
        only={EC}, over={EC: {"visits_per_week": "500", "scope": "all_via_trial"}}), root, (None, "u2_4_dialog_rounding.png"))
    shot(root, "u2_5_inputs_rounding.png")
    for c in (b, b2):
        scr.select(c)
        assert scr.do_run().ok
        scr.wait_idle()
        assert C.status(WS, c)["state"] == C.ST_DONE, c
    scr.select(b)
    scr._set_role("base")
    scr.select(b2)
    scr._set_role("alt")
    assert scr.do_compare().ok
    scr.wait_idle()
    root.update()
    scr.nb.select(scr.tab_assume)
    scr.assume_sku.set(EC[0])
    scr.assume_region.set(EC[1])
    scr._draw_assume_demand()
    cr = scr._show_causes(EC[0], EC[1], "2027-W20")
    shot(root, "u2_6_assumption_method_cause.png")
    scr.destroy()
    root.destroy()
    o, n = (open(os.path.join(WS, c, "model", C.DEMAND), "rb").read() for c in (a, e))
    rows = list(csv.DictReader(io.StringIO(n.decode("utf-8"))))
    at = list(csv.DictReader(open(os.path.join(WS, "compare", f"{b}__{b2}", "demand_attribution.csv"), encoding="utf-8")))
    rec = {"workspace": os.path.relpath(WS, REPO), "m01_case": a, "m02_equivalent_case": e, "same_bytes": o == n,
           "sha256_m01": hashlib.sha256(o).hexdigest(), "sha256_m02": hashlib.sha256(n).hexdigest(),
           "rows": len(rows), "lots": sum(int(x["quantity"]) for x in rows),
           "keys": len({(x["sku_id"], x["region"]) for x in rows}), "preview_m02": pv_e.message, "save_m02": sv_e.message,
           "demand_method_m02": C.demand_method(WS, e),
           "rate_change": {"base": b, "alt": b2, "attribution_rows": len(at),
                           "w20": [x for x in at if x["week"] == "2027-W20"], "cause_message": cr["message"],
                           "method_notes": V.method_notes(WS, b, b2)},
           "rounding": {"case": r, "preview": pv_r.message, "method_notes_vs_m01": V.method_notes(WS, a, r)}}
    with open(os.path.join(HERE, "reproduce.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(json.dumps({k: rec[k] for k in ("m02_equivalent_case", "same_bytes", "sha256_m02", "rows", "lots", "keys")},
                     ensure_ascii=False))
    print(json.dumps({"attribution_rows": len(at), "cause": cr["message"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
