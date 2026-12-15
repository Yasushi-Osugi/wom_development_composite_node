# -*- coding: utf-8 -*-
"""段 D5 の付録：画面の操作（のメソッド）だけで例 D・E・F を通し、写真と、画面の数字と CSV の見比べ表を作る。

段 D1 の付録の作業（output/demand_stepD1/ws、案 C01〜C05）を output/demand_stepD5/ws に写す（段 D1 の作業は変えない）。

    python docs/development/WOM_DemandPlanning_StepD5_appendix/make_screens.py

例 D：C04 → 複製（X）→「販促を加える…」COS_Serum:SG_Store、2027-W30〜W33、1.5 倍、追加費用 200 SGD／週 →
      書かない確認 → 変える → 実行 → C04 を基準・X を相手に並べる。P0 差 +592,992・費用 92,000・控除後 +500,992。
状態：X の費用の前提を、空欄（未設定）・0 円・別の費用の行だけ（評価前）に変えて並べ直す（案は「済み」のまま）。
例 E：X → 複製（XE）→「この案では販促を実施しない…」P01 → 実行 → 並べる。控除後の差 0。X は変わらない。
例 F：X → 複製（XF）→「施策の値…」P01 の開始週 2027-W31 → 実行 → X と並べる（開始週の変更による対応）。
      衝突：X → 複製（XG）に同じ費目コードの行を手で書く → 止まる。
R3：C04 から別々に加えた案（XB：W31、XC：W30）と X を並べる（対応未確定・同じ費目コード）。
版：X → 複製（XV）で倍率を変える → 印の版が v2。
境界：報告期間の始まりを 2027-W32 にしたモデルの写しで、W30〜W33 の販促（報告期間の中 2 週）。

写真を撮るとき、マウスは動かさず、キーの入力の先（フォーカス）も取らない（Owner が PC を使っていてもよいように）。
出力：この付録のフォルダの screens/*.png・screen_vs_csv.csv・examples.json。
"""
import csv
import ctypes
import hashlib
import json
import os
import shutil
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
OUT = os.path.join(REPO, "output", "demand_stepD5")
WS = os.path.join(OUT, "ws")
SHOTS = os.path.join(HERE, "screens")
PROMO = {"start_week": "2027-W30", "end_week": "2027-W33", "ratio": "1.5"}
ITEM30 = "promo_add:COS_Serum:SG_Store:2027-W30"
ITEM31 = "promo_add:COS_Serum:SG_Store:2027-W31"
rows, examples = [], {}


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
    y = widget.winfo_rooty() - scr._assume_area.winfo_rooty()     # the place in the scrolled area, not in the parent
    scr.assume_scroll.yview_moveto(max(0, y - up) / h)
    scr.master.update()


def compare_on_screen(scr, base, alt):
    scr.select(base)
    scr._set_role("base")
    scr.select(alt)
    scr._set_role("alt")
    r = scr.do_compare()
    assert r.ok, r.message
    scr.wait_idle(1800)
    scr.master.update()


def run_on_screen(scr, cid):
    scr.select(cid)
    assert scr.do_run().ok
    scr.wait_idle(1800)
    assert C.status(scr.ws, cid)["state"] == C.ST_DONE, scr.op_msg.cget("text")


def promo_text(scr):
    return "\n".join(scr.displayed_tables()["promo_cost_text"]["line"])


def add_on_screen(scr, cid, values=PROMO, cost=("amount", "200", "SGD")):
    scr.select(cid)
    scr._dlg_promo_add()
    h = scr._promo_add_dialog
    h["combo"].set("COS_Serum:SG_Store")
    for c, v in values.items():
        h["entries"][c].insert(0, v)
    h["cost_mode"].set(cost[0])
    if cost[0] == "amount":
        h["cost_amount"].insert(0, cost[1])
        h["cost_currency"].insert(0, cost[2])
    return h


def fc_row(ws, base, alt, item):
    fc = pd.read_csv(os.path.join(ws, "compare", f"{base}__{alt}", "fixed_cost_breakeven.csv"), dtype=str,
                     keep_default_na=False)
    return fc[fc["cost_item"] == item].iloc[0] if (fc["cost_item"] == item).any() else None


def cost_dialog_set(scr, cid, amount):
    """「費用の前提…」で、結ばれた行の週額だけを変えて保存する。"""
    scr.select(cid)
    scr._dlg_cost()
    h = scr._cost_dialog
    tv = h["tree"]
    iid = next(i for i, r in zip(tv.get_children(), h["rows"]) if C.is_promo_cost_row(r))
    tv.selection_set(iid)
    h["pick"]()
    h["entries"]["weekly_amount"].delete(0, "end")
    h["entries"]["weekly_amount"].insert(0, amount)
    h["update"]()
    return h


def boundary_example():
    """報告期間の始まりを 2027-W32 にしたモデルの写しで、W30〜W33 の販促を比べる（計算は CLI と同じ関数）。"""
    model = os.path.join(OUT, "model_report_start_W32")
    if os.path.exists(model):
        shutil.rmtree(model)
    shutil.copytree(C.open_workspace(WS)["source_model"], model)
    p = os.path.join(model, "vc_config.csv")
    _f, kv, term, bom = C._read_rows(p)
    for r in kv:
        if r["key"] == "report_start":
            r["value"] = "2027-W32"
    C._write_rows(p, _f, kv, term, bom)
    ws2 = os.path.join(OUT, "ws_boundary")
    if os.path.exists(ws2):
        shutil.rmtree(ws2)
    C.create_workspace(ws2, model, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    log = os.path.join(HERE, "c04_measure_log.csv")
    shutil.copy2(os.path.join(WS, "C04", "model", C.MEASURE_LOG), log)
    b = C.copy_case(ws2, "C01", "S 移動（C04 と同じ記録）")
    C.set_measure_log(ws2, b, log)
    x = C.copy_case(ws2, b, "X 販促＋費用（境界）")
    r = A.promo_add_rows(ws2, x, "COS_Serum", "SG_Store", PROMO, False)
    op = {"add": r.data["rows"], "cost": A.promo_cost_spec("amount", "200", "SGD").data["cost"]}
    pv = A.preview_measure_rows(ws2, x, op)
    assert pv.ok, pv.message
    assert A.save_measure_rows(ws2, x, op, pv.data["token"]).ok
    for c in (b, x):
        assert R.run_case(ws2, c)["state"] == C.ST_DONE, c
    R.compare_cases(ws2, b, x)
    cmp = V.comparison(ws2, b, x)
    pc = cmp["promo_cost"]
    fr = fc_row(ws2, b, x, ITEM30)
    check("境界：報告期間 2027-W32〜（workspace）", C.open_workspace(ws2)["report_period"]["start"], "2027-W32")
    check("境界：書かない確認の注記（報告期間の外 2 週）", "2 週は報告期間の外" in pv.message, True)
    check("境界：比較の表の W_alt（報告期間の中の有償の週）", int(float(fr["W_alt"])), 2)
    check("境界：比較の表の cost_alt", float(fr["cost_alt"]), 46000.0)
    check("境界：画面の控除後の差 ＝ 報告期間の P0 差 − 46,000", pc["after_diff"], float(fr["delta_P0"]) - 46000.0)
    check("境界：比較の表の delta_P_after", float(fr["delta_P_after"]), float(fr["delta_P0"]) - 46000.0)
    check("境界：注記（報告期間の外 2 週）", any("2 週は報告期間の外" in x_ for x_ in pc["lines"]), True)
    examples["boundary"] = {"ws": os.path.relpath(ws2, REPO), "lines": pc["lines"], "delta_P0": float(fr["delta_P0"]),
                            "preview": pv.message}


def main():
    if os.path.exists(WS):
        shutil.rmtree(WS)
    shutil.copytree(SRC, WS)
    os.makedirs(SHOTS, exist_ok=True)
    root = tk.Tk()
    root.geometry("1700x980+10+10")
    root.title("経営コックピット — 事業計画の比較（段 D5 の付録）")
    scr = S.CompareScreen(root, WS)
    root.update()
    c4_before = tree_sha(WS, "C04")
    # ── 例 D ──
    scr.select("C04")
    assert scr.do_copy("X 販促＋費用").ok
    x = scr.selected
    h = add_on_screen(scr, x)
    root.update()
    pv = h["preview_fn"]()
    assert pv.ok, pv.message
    check("例 D 書かない確認：控除後の利益を出さない", ("500,992" in pv.message, A.AFTER_COST_LATER in pv.message), (False, True))
    check("例 D 書かない確認：費用額", "0 円 → 92,000 円（23,000 円／週 × 4 週）" in pv.message, True)
    shot(root, "d5_1_add_dialog_preview.png", h["dialog"])
    assert h["ok"]().ok
    examples["D_preview"] = pv.message
    check("例 D 需要 CSV が C05 とバイトで同じ", sha(os.path.join(WS, x, "model", C.DEMAND)),
          sha(os.path.join(WS, "C05", "model", C.DEMAND)))
    fc = C.read_fixed_cost(WS, x)
    check("例 D 費用の行", [(r["cost_item"], r["weekly_amount"], r["paid_start_week"], r["paid_end_week"]) for r in fc],
          [(ITEM30, "23000", "2027-W30", "2027-W33")])
    # 需要を変えた直後（実行前）は、比べた結果を出さない
    scr.select(x)
    root.update()
    run_on_screen(scr, x)
    compare_on_screen(scr, "C04", x)
    scr.nb.select(scr.tab_assume)
    root.update()
    t = scr.displayed_tables()
    txt = promo_text(scr)
    fr = fc_row(WS, "C04", x, ITEM30)
    check("例 D 比較の表 delta_P0（報告期間）", float(fr["delta_P0"]), 592992.0)
    check("例 D 比較の表 cost_alt", float(fr["cost_alt"]), 92000.0)
    check("例 D 比較の表 delta_P_after", float(fr["delta_P_after"]), 500992.0)
    check("例 D 画面の控除後の行",
          "控除後の差（相手 − 基準、報告期間）：P0 差 +592,992 −（追加した販促の費用の差 +92,000）＝ +500,992 円" in txt, True)
    check("例 D 画面の販促の表（費用の評価）", list(t["promo_cost"]["費用の評価"]), ["正の金額"])
    check("例 D 画面の販促の表（週額）", list(t["promo_cost"]["週額（円）"]), ["23,000"])
    scr.nb.select(scr.tab_assume)
    scroll_to(scr, scr.promo_cost_tbl, up=40)
    shot(root, "d5_2_compare_promo_cost.png")
    examples["D_compare"] = txt.splitlines()
    # ── 4 状態（費用の前提を変えても案は「済み」。並べ直す） ──
    orig = C.read_fixed_cost(WS, x)[0]
    states = {}
    for label, amount in (("未設定", ""), ("0 円", "0")):
        cost_dialog_set(scr, x, amount)["save"]()
        compare_on_screen(scr, "C04", x)
        pc = scr.cmp["promo_cost"]
        states[label] = {"state": pc["states"][0]["state_text"], "ranking": scr.cmp["money"]["ranking"],
                         "lines": pc["lines"]}
    check("状態 未設定：表示", states["未設定"]["state"], "未設定（週額が空欄）")
    check("状態 未設定：採算の順位", states["未設定"]["ranking"], V.PENDING)
    check("状態 0 円：控除後の差", any("＝ +592,992 円" in x_ for x_ in states["0 円"]["lines"]), True)
    assert A.set_fixed_cost(WS, x, [{"cost_item": "store_staff", "entity": "E_SG", "paid_start_week": "2027-W30",
                                     "paid_end_week": "2027-W33", "weekly_amount": "1000", "currency": "JPY",
                                     "note": "手で書いた行（別の費用）"}]).ok
    compare_on_screen(scr, "C04", x)
    pc = scr.cmp["promo_cost"]
    states["評価前（別の費用の行あり）"] = {"state": pc["states"][0]["state_text"], "ranking": scr.cmp["money"]["ranking"],
                                   "lines": pc["lines"]}
    check("状態 評価前：別の費用の行があっても評価前", pc["states"][0]["state_text"], "追加費用評価前（費用の行なし）")
    check("状態 評価前：採算の順位", scr.cmp["money"]["ranking"], V.PENDING)
    root.update()
    scr.nb.select(scr.tab_assume)
    scroll_to(scr, scr.promo_cost_tbl, up=40)
    shot(root, "d5_3_state_before_with_other_cost.png")
    assert C.set_fixed_cost(WS, x, rows=[orig])          # back to 23,000 (the save-side check passes)
    compare_on_screen(scr, "C04", x)
    states["正の金額"] = {"state": scr.cmp["promo_cost"]["states"][0]["state_text"]}
    examples["states"] = states
    # ── 例 E ──
    x_before = tree_sha(WS, x)
    scr.select(x)
    assert scr.do_copy("XE 販促を実施しない").ok
    xe = scr.selected
    scr._dlg_promo_remove()
    h = scr._promo_remove_dialog
    h["tree"].selection_set("P01")
    root.update()
    pv = h["preview_fn"]()
    check("例 E 書かない確認：外れる費用の行", ("外れる費用の行（1 行" in pv.message, ITEM30 in pv.message), (True, True))
    check("例 E 書かない確認：控除後の利益を出さない", "500,992" in pv.message, False)
    shot(root, "d5_4_remove_dialog_preview.png", h["dialog"])
    asked, orig_ask = [], messagebox.askokcancel
    messagebox.askokcancel = lambda *a, **k: (asked.append(a[1]), True)[1]
    try:
        assert h["ok"]().ok
    finally:
        messagebox.askokcancel = orig_ask
    examples["E_preview"] = pv.message
    check("例 E 費用の前提のファイルが無くなる", os.path.exists(os.path.join(WS, xe, "inputs", C.FIXED_COST_FILE)), False)
    check("例 E 需要 CSV が C04 とバイトで同じ", sha(os.path.join(WS, xe, "model", C.DEMAND)),
          sha(os.path.join(WS, "C04", "model", C.DEMAND)))
    run_on_screen(scr, xe)
    compare_on_screen(scr, "C04", xe)
    txt = promo_text(scr)
    check("例 E 画面の控除後の差 0", "P0 差 +0 −（追加した販促の費用の差 +0）＝ +0 円" in txt, True)
    check("例 E 孤立した費用（−92,000）が出ない", "92,000" in txt, False)
    check("例 E 元の案 X は変わらない（全ファイルの hash）", tree_sha(WS, x), x_before)
    examples["E_compare"] = txt.splitlines()
    # ── 例 F ──
    scr.select(x)
    assert scr.do_copy("XF 開始週 W31").ok
    xf = scr.selected
    scr._dlg_measure_values()
    h = scr._mvalues_dialog
    h["tree"].selection_set("P01")
    h["build"]()
    en = h["entries"]["start_week"][0]
    en.delete(0, "end")
    en.insert(0, "2027-W31")
    h["invalidate"]()
    pv = h["preview_fn"]()
    check("例 F 書かない確認：費用の行の前 → 後", (f"前：{ITEM30}" in pv.message, f"後：{ITEM31}" in pv.message), (True, True))
    shot(root, "d5_5_values_dialog_preview.png", h["dialog"])
    assert h["ok"]().ok
    examples["F_preview"] = pv.message
    check("例 F 費用の行が W31 へ（旧費目が残らない）", [r["cost_item"] for r in C.read_fixed_cost(WS, xf)], [ITEM31])
    run_on_screen(scr, xf)
    compare_on_screen(scr, x, xf)
    pc = scr.cmp["promo_cost"]
    check("例 F 案をまたぐ対応", [p["relation"] for p in pc["pairs"]], [V.PROMO_MOVED])
    root.update()
    scr.nb.select(scr.tab_assume)
    scroll_to(scr, scr.promo_cost_tbl, up=40)
    shot(root, "d5_6_moved_pair.png")
    examples["F_compare"] = pc["lines"]
    # 衝突：同じ費目コードの行が既にある → 止まる
    scr.select(x)
    assert scr.do_copy("XG 衝突").ok
    xg = scr.selected
    with open(os.path.join(WS, xg, "inputs", C.FIXED_COST_FILE), "a", encoding="utf-8", newline="\n") as f:
        f.write(f"{ITEM31},E_SG,2027-W01,2027-W02,1,JPY,手で書いた行,\n")
    before = tree_sha(WS, xg)
    ch = A.value_changes(WS, xg, "P01", {"start_week": "2027-W31"}).data
    r = A.preview_measure_change(WS, xg, ch["changes"], ch["linked"])
    check("例 F 衝突：止まる（上書きしない）", (r.ok, "同じ費目コード" in r.message, tree_sha(WS, xg) == before),
          (False, True, True))
    examples["F_conflict"] = r.message
    # ── R3：別々に加えた案 ──
    for name, week in (("XB 別に加えた W31", "2027-W31"), ("XC 別に加えた W30", "2027-W30")):
        scr.select("C04")
        assert scr.do_copy(name).ok
        c = scr.selected
        h = add_on_screen(scr, c, {**PROMO, "start_week": week})
        h["preview_fn"]()
        assert h["ok"]().ok
        run_on_screen(scr, c)
        compare_on_screen(scr, x, c)
        pc = scr.cmp["promo_cost"]
        rel = [p["relation"] for p in pc["pairs"]]
        examples[f"R3_{week}"] = pc["lines"]
        if week == "2027-W31":
            check("R3 別々の案の P01（W30 と W31）：対応未確定", all(x_.startswith(V.PROMO_UNKNOWN) for x_ in rel) and len(rel) == 2,
                  True)
            root.update()
            scr.nb.select(scr.tab_assume)
            scroll_to(scr, scr.promo_cost_tbl, up=40)
            shot(root, "d5_7_independent_unknown.png")
        else:
            check("R3 別々の案の P01（同じ W30）：同じ費目コード", rel, [V.PROMO_SAME_CODE])
        check(f"R3 {week}：「同じ販促」と書かない", any("同じ販促" in x_ for x_ in pc["lines"]), False)
    # ── 版の更新 ──
    scr.select(x)
    assert scr.do_copy("XV 倍率 1.6").ok
    xv = scr.selected
    ch = A.value_changes(WS, xv, "P01", {"param_1": "1.6"}).data
    pv = A.preview_measure_change(WS, xv, ch["changes"], ch["linked"])
    assert A.save_measure_change(WS, xv, ch["changes"], pv.data["token"]).ok
    check("版：印の版", C.promo_cost_tag(C.read_fixed_cost(WS, xv)[0]["note"])["version"], "v2")
    # ── 需要を変えた直後は、古い控除後の利益を出さない（XF の倍率を変える） ──
    ch = A.value_changes(WS, xf, "P01", {"param_1": "1.6"}).data
    pv = A.preview_measure_change(WS, xf, ch["changes"], ch["linked"])
    assert A.save_measure_change(WS, xf, ch["changes"], pv.data["token"]).ok
    scr.base, scr.alt = x, xf
    scr.select(xf)
    scr._show_comparison()
    root.update()
    check("需要を変えた直後：比較は出さない", V.comparison(WS, x, xf)["available"], False)
    check("需要を変えた直後：画面に控除後の行がない", "控除後の差" in promo_text(scr), False)
    check("C04 は変わらない（全ファイルの hash）", tree_sha(WS, "C04"), c4_before)
    examples["cases"] = {"X": x, "XE": xe, "XF": xf, "XG": xg, "XV": xv}
    scr.destroy()
    root.destroy()
    boundary_example()
    with open(os.path.join(HERE, "examples.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(examples, f, ensure_ascii=False, indent=1)
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(HERE, "screen_vs_csv.csv"), index=False, encoding="utf-8-sig")
    print(f"{len(df)} checks, {int(df['match'].sum())} match, {int((~df['match']).sum())} differ")
    if (~df["match"]).any():
        print(df[~df["match"]].to_string())


if __name__ == "__main__":
    main()
