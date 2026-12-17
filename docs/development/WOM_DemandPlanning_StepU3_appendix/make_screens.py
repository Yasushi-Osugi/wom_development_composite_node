# -*- coding: utf-8 -*-
"""段 U3 の付録：画面の操作（のメソッド）だけで、方式の案内 → 需要の最初の案 → 保存 をたどり、写真と再現の記録を作る。

    python docs/development/WOM_DemandPlanning_StepU3_appendix/make_screens.py

作業：output/demand_stepU3/ws（このスクリプトだけが作る。あれば消して作り直す）。元のモデル（data/sample）は写すだけ。
1. 元の案 C01（需要 CSV だけ）から、U1 の M01 の案 A（C02）を作る（テストと同じ値）
2. 「方式の案内…」を A で開く。全部の組を「通常週販は仮定で置く・M02 は未準備・試用経路は分からない」にそろえ、
   SG_EC（COS_Serum）だけ「通常週販の資料なし・来店 観測・試用 仮定・購入 仮定・個数 推計・試用経由の部分評価」にする
   → 写真 u3_1（カードと問い）、u3_2（結果。SG_EC の組を表示）。案内の前後で作業のファイルが 1 つも変わらないことを確かめる
3. 「この結果で、需要の最初の案を作る…へ進む」→ 写真 u3_3（候補が 1 つの組は方式が入り、SG_EC は M02・範囲・性質が入る）
4. SG_EC の来店の性質に「観測」を選び（観測資料がある。案内は入れない）、個数の性質を「推計」→「観測」に変える → 案内と違う選択の欄が出る → 写真 u3_4。出所・算出方法・対象期間・理由を
   書き、確かめる → 保存 → G（C03）。② の写真 u3_5
5. 案内を使わずに、G と同じ表の値で N（C04）を作る。G と N の需要 CSV・input_hashes を比べる（案内は需要を変えない）
6. もう一度、案内から入り、複製元を C01 に変える → ⚠ 未適用 → 写真 u3_6
7. 主の窓を低くしても ④ が残る → 写真 u3_7
写真を撮るとき、マウスは動かさず、キーの入力の先（フォーカス）も取らない。
"""
import ctypes
import hashlib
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
WS = os.path.join(REPO, "output", "demand_stepU3", "ws")
COS = os.path.join(REPO, "data", "sample", "cosmetics-sg-th-2027-2029")
EC = ("COS_Serum", "SG_EC")
EC_PK = "COS_Serum:SG_EC"

from wom.cockpit import cases as C                                     # noqa: E402
from wom.cockpit import method_guide as G                              # noqa: E402
from test_cockpit_m01_initial_case import METHOD, example_rows        # noqa: E402  (the test's values: one source)
from test_cockpit_m02_initial_case import m02_row                      # noqa: E402

EC_VALUES = {**m02_row(3), "steady_nature": ""}                       # SG_EC：M02（来店 600 × 0.2 × 0.5 × 1.2 ÷ 24 ＝ 3 lot）
RECORD = {"source": "店舗の購入記録（POS）", "calc": "購入した個数 ÷ 購入した来店", "period": "2026-W10〜W21",
          "reason": "購入記録で数えられた"}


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


def tree(ws):
    out = {}
    for r, _ds, fs in os.walk(ws):
        for f in fs:
            p = os.path.join(r, f)
            out[os.path.relpath(p, ws)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


def fill_rows(h, rows):
    """put the rows' values in the table (the method first: the cells it does not use are locked and stay blank)"""
    for r in rows:
        k = (r["sku_id"], r["region"])
        if r.get("method"):
            h["method_vars"][k].set(r["method"])
        allc = {**h["cells"][k], **h["m02_cells"][k]}
        for c, w in allc.items():
            if c == "method" or c not in r:
                continue
            if w.instate(["disabled"]):
                continue
            v = r[c]
            put(w, C.SCOPE_LABELS.get(v, v) if c == "scope" else v)


def m01_dialog(scr, parent, name, rows, root):
    scr._dlg_m01()
    h = scr._m01_dialog
    h["parent"].set(parent)
    h["fill"]()
    put(h["name"], name)
    fill_rows(h, rows)
    for k, w in h["method"].items():
        put(w, METHOD[k])
    pv = h["preview_fn"]()
    assert pv.ok, pv.message
    sv = h["save_fn"]()
    assert sv.ok, sv.message
    root.update()
    return scr.selected, pv, sv


def open_guide(scr, parent, root):
    scr._dlg_guide(parent)
    gh = scr._guide_dialog
    gh["dialog"].geometry("+20+10")
    lab = G.STATE_LABELS
    ac = gh["all_cells"]
    ac["steady"].set(lab["assumed"])
    for x in ("visits", "trial", "purchase", "units"):
        ac[x].set(lab["none"])
    ac["route"].set(G.ROUTE_LABELS["unknown"])
    gh["align"]()
    ec = gh["cells"][EC_PK]
    for x, st in (("steady", "none"), ("visits", "observed"), ("trial", "assumed"), ("purchase", "assumed"),
                  ("units", "estimated")):
        ec[x].set(lab[st])
    ec["route"].set(G.ROUTE_LABELS["trial_route_only"])
    gh["judge"]()
    root.update()
    return gh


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
    rows_a = [dict(r, method="M01") for r in example_rows()]
    a, _pv, _sv = m01_dialog(scr, "C01", "A M01", rows_a, root)
    scr.select(a)
    root.update()
    # 2. the guide (writes nothing)
    before = tree(WS)
    gh = open_guide(scr, a, root)
    shot(root, "u3_1_guide_cards_questions.png", gh["dialog"])
    gh["dialog"].update_idletasks()
    gh["dialog"].nametowidget(gh["dialog"].winfo_children()[0]).yview_moveto(1.0)
    out = gh["result_text"]
    out.yview(out.search(f"■ {EC_PK}", "1.0"))                         # the SG_EC pair's result at the top of the box
    shot(root, "u3_2_guide_results.png", gh["dialog"])
    result_text = gh["result_text"].get("1.0", "end").rstrip("\n")
    guide_answers = json.loads(json.dumps(gh["guide"]["answers"]))
    assert tree(WS) == before
    # 3. proceed
    h = gh["proceed"]()
    h["dialog"].geometry("+30+20")
    root.update()
    after_proceed = tree(WS)
    initial = {G.pair_key(k): {"method": h["method_vars"][k].get(),
                               "scope": h["m02_cells"][k]["scope"].get(),
                               **{c: h["m02_cells"][k][c].get() for c in C.M02_NATURE_COLS},
                               "steady_nature": h["cells"][k]["steady_nature"].get()} for k in h["m02_cells"]}
    shot(root, "u3_3_case_from_guide.png", h["dialog"])
    # 4. a nature other than the guide's, its record, check, save
    put(h["name"], "G 案内から")
    fill_rows(h, [{"sku_id": EC[0], "region": EC[1], **{c: v for c, v in EC_VALUES.items() if not c.endswith("_nature")
                                                       and c not in ("scope", "steady")}}])
    h["m02_cells"][EC]["visits_nature"].set("観測")        # 観測資料がある項目：観測は利用者が選ぶ（案内は入れない）
    h["m02_cells"][EC]["units_nature"].set("観測")         # 案内（推計）と違う選択
    for k, w in h["method"].items():
        put(w, METHOD[k])
    h["choice"]()
    view = h["guide_view"]
    did = f"nature:{EC_PK}:units_nature"
    h["dialog"].update_idletasks()
    shot(root, "u3_4_case_deviation_record.png", h["dialog"])
    for f, v in RECORD.items():
        put(view["entries"][(did, f)], v)
    pv_g = h["preview_fn"]()
    assert pv_g.ok, pv_g.message
    rows_g = h["rows"]()
    sv_g = h["save_fn"]()
    assert sv_g.ok, sv_g.message
    g_id = scr.selected
    root.update()
    shot(root, "u3_5_inputs_guide_record.png")
    # 5. the same table without the guide
    n_id, _pv, _sv = m01_dialog(scr, a, "N 案内なし", rows_g, root)
    dg, dn = (open(os.path.join(WS, c, "model", C.DEMAND), "rb").read() for c in (g_id, n_id))
    # 6. unapplied
    scr.select(a)
    gh = open_guide(scr, a, root)
    h = gh["proceed"]()
    h["dialog"].geometry("+30+20")
    h["parent"].set("C01")
    h["fill"]()
    root.update()
    unapplied = list(h["guide_view"]["unapplied"])
    shot(root, "u3_6_case_guide_unapplied.png", h["dialog"])
    h["dialog"].destroy()
    # 7. ④ stays
    root.geometry("1500x620+20+20")
    for _ in range(5):
        root.update()
        time.sleep(0.1)
    notes_h = scr.notes_height()
    shot(root, "u3_7_main_notes_visible.png")
    scr.destroy()
    root.destroy()
    rec = {"workspace": os.path.relpath(WS, REPO), "parent": a, "guided_case": g_id, "unguided_case": n_id,
           "guide_writes_nothing": after_proceed == before,
           "guide_answers": guide_answers, "guide_result_text": result_text.split("\n"),
           "initial_values": initial, "preview_guided": pv_g.message, "save_guided": sv_g.message,
           "selection": C.demand_method(WS, g_id)["selection"],
           "same_demand_bytes": dg == dn, "sha256_demand": hashlib.sha256(dg).hexdigest(),
           "same_input_hashes": C.input_hashes(WS, g_id) == C.input_hashes(WS, n_id),
           "unapplied_reasons": unapplied, "notes_height_px": notes_h}
    with open(os.path.join(HERE, "reproduce.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(json.dumps({k: rec[k] for k in ("guided_case", "unguided_case", "guide_writes_nothing", "same_demand_bytes",
                                          "same_input_hashes", "unapplied_reasons", "notes_height_px")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
