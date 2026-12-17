# -*- coding: utf-8 -*-
"""段 U4a の付録：画面の操作（のメソッド）だけで H3（使わない欄の文字）と H2（共通の理由を代用する組の確かめ）をたどり、
写真と再現の記録を作る。

    python docs/development/WOM_DemandPlanning_StepU4a_appendix/make_screens.py

作業：output/demand_stepU4a/ws（このスクリプトだけが作る。あれば消して作り直す）。元のモデル（data/sample）は写すだけ。
1. 元の案 C01 から、U1 の M01 の案 A（C02）を作る（テストと同じ値）
2. H3：「需要の最初の案を作る…」で COS_Serum:SG_Store を M02 にする（他の組は M01）→ 写真 u4a_1
3. H2：案内を A で開いた形（SG_EC の美容液だけ「通常週販の資料なし・M02 は仮定・試用経由の部分評価」＝候補 M02）で入り、
   全組 M01 を選ぶ（SG_EC は案内と違う方式。組ごとの理由は空欄）→ 写真 u4a_2（確かめの欄）
   確かめずに「需要を確かめる」→ 止まる → 写真 u4a_3
   確かめる → 通る。共通の理由の本文を変える → 確かめが外れ、保存できない → 写真 u4a_4
   確かめ直す → 保存（G＝C03）→ ② の写真 u4a_5
4. 案内を使わずに、G と同じ表の値で N（C04）を作る。input_hashes を比べる（理由・確かめの記録は計算の入力に入らない）
写真を撮るとき、マウスは動かさず、キーの入力の先（フォーカス）も取らない。
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "docs", "development", "WOM_DemandPlanning_StepU3_appendix"))
import make_screens as U3                                              # noqa: E402  (写真・入力の道具は U3 と同じ)

C, G, METHOD, example_rows = U3.C, U3.G, U3.METHOD, U3.example_rows
SHOTS = os.path.join(HERE, "screens")
U3.SHOTS = SHOTS
WS = os.path.join(REPO, "output", "demand_stepU4a", "ws")
COS = U3.COS
EC, EC_PK = U3.EC, U3.EC_PK
STORE = ("COS_Serum", "SG_Store")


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
    from wom.cockpit import case_actions as A
    scr = CompareScreen(root, WS)
    root.update()
    rows_a = [dict(r, method="M01") for r in example_rows()]
    a, _pv, _sv = U3.m01_dialog(scr, "C01", "A M01", rows_a, root)
    scr.select(a)
    root.update()
    # 2. H3
    scr._dlg_m01()
    h = scr._m01_dialog
    h["dialog"].geometry("+30+20")
    h["parent"].set(a)
    h["fill"]()
    h["method_vars"][STORE].set("M02")
    root.update()
    h["dialog"].winfo_children()[0].yview_moveto(0.3)     # COS_Serum:SG_Store の組が見える所へ
    h3 = {U3.G.pair_key(k): lab.cget("text") for k, lab in h["unused_labels"].items()}
    U3.shot(root, "u4a_1_unused_text.png", h["dialog"])
    h["method_vars"][STORE].set("M01")
    h3_back = h["unused_labels"][STORE].cget("text")
    h["dialog"].destroy()
    # 3. H2
    g = A.guide_start(WS, a).data["guide"]
    for pk in g["pairs"]:
        g["answers"][pk] = {"data": {"steady": "assumed", "visits": "none", "trial": "none", "purchase": "none",
                                     "units": "none"}, "route": "unknown", "structure": ""}
    g["answers"][EC_PK] = {"data": {"steady": "none", "visits": "assumed", "trial": "assumed", "purchase": "assumed",
                                    "units": "assumed"}, "route": "trial_route_only", "structure": ""}
    h = scr.apply_guide(g)
    h["dialog"].geometry("+30+20")
    for k in h["method_vars"]:
        h["method_vars"][k].set("M01")                     # SG_EC も M01（案内の候補は M02 だけ）
    h["choice"]()
    U3.put(h["name"], "G 共通の理由を確かめた")
    for k, w in h["method"].items():
        U3.put(w, METHOD[k])
    h["invalidate"]()
    did = f"method:{EC_PK}"
    var, cb, _p, _m = h["guide_view"]["confirms"][did]
    root.update()
    U3.shot(root, "u4a_2_confirm_common_reason.png", h["dialog"])
    pv_stop = h["preview_fn"]()
    assert not pv_stop.ok
    U3.shot(root, "u4a_3_stops_without_confirmation.png", h["dialog"])
    cv = h["dialog"].winfo_children()[0]
    cb.invoke()
    pv_ok = h["preview_fn"]()
    assert pv_ok.ok, pv_ok.message
    h["method"]["reason"].insert("end", "（SG_EC も同じ）")
    h["invalidate"]()
    stale = {"checked": bool(var.get()), "save_enabled": h["save_button"].instate(["!disabled"]),
             "message": h["preview"].get()}
    cv.yview_moveto(0.0)
    U3.shot(root, "u4a_4_stale_after_reason_change.png", h["dialog"])
    pv_stale = h["preview_fn"]()
    assert not pv_stale.ok
    cb.invoke()
    pv_g = h["preview_fn"]()
    assert pv_g.ok, pv_g.message
    sv_g = h["save_fn"]()
    assert sv_g.ok, sv_g.message
    g_id = scr.selected
    root.update()
    t = scr.inputs
    t.see(t.search("案内と違う選択", "1.0") or "end")
    U3.shot(root, "u4a_5_inputs_record.png")
    # 4. the same table without the guide
    rows_g = [dict(r, method="M01") for r in example_rows()]
    method_n = {**METHOD, "reason": METHOD["reason"] + "（SG_EC も同じ）"}
    pv_n = A.preview_m01(WS, a, "N 案内なし", rows_g, method_n)
    assert pv_n.ok, pv_n.message
    sv_n = A.save_m01(WS, a, "N 案内なし", rows_g, method_n, pv_n.data["token"])
    assert sv_n.ok, sv_n.message
    n_id = sv_n.data["id"]
    scr.destroy()
    root.destroy()
    rec = {"workspace": os.path.relpath(WS, REPO), "parent": a, "guided_case": g_id, "unguided_case": n_id,
           "h3_unused_text": h3, "h3_after_back_to_M01": h3_back,
           "h2_preview_without_confirmation": pv_stop.message,
           "h2_after_reason_change": stale, "h2_preview_after_reason_change": pv_stale.message,
           "h2_preview": pv_g.message, "h2_save": sv_g.message,
           "selection_deviations": C.demand_method(WS, g_id)["selection"]["deviations"],
           "same_input_hashes": C.input_hashes(WS, g_id) == C.input_hashes(WS, n_id)}
    with open(os.path.join(HERE, "reproduce.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(json.dumps({k: rec[k] for k in ("guided_case", "unguided_case", "h2_after_reason_change", "same_input_hashes")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
