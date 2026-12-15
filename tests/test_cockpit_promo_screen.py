# -*- coding: utf-8 -*-
"""段 D4：販促を加えた案と、実施しない案を比べる
（RequestLetter_DemandPlanning_StepD4_AddRemovePromo §3 の 1〜10）。

速いテストは、化粧品の写しの作業に施策の記録の案（C04 相当＝販路の移動、C05 相当＝移動＋直営店の販促、C06 相当＝
C05＋反動減）を置き、case_actions の関数と画面のダイアログを呼ぶ（計画は回さない）。遅いテストは、画面のメソッドだけで
複製 → 販促を加える → 実行 → 並べる → 結果の差から戻る → 販促を外す → 実行 → 並べる、を通す。
"""
import hashlib
import os

import pandas as pd
import pytest

from wom.cockpit import case_actions as A
from wom.cockpit import cases as C
from wom.cockpit import case_runner as R
from wom.cockpit import compare_view_model as V

import test_demand_measure_log as B
import test_demand_step_c as SC
import test_demand_step_c2 as SC2
from test_cockpit_compare_view_model import _tk_root
from test_cockpit_measure_log import _log, _stub_run

COS = B.COS
REBOUND = SC2.R("R02", "2027-W34", 2, 0.2, region="SG_Store")
PROMO_A = {"start_week": "2027-W30", "end_week": "2027-W33", "ratio": "1.5"}
PROMO_B = {**PROMO_A, "rebound_weeks": "2", "rebound_rate": "0.2"}
MONEY = ("money_by_week_sku.csv", V.TRACE_FILE)


@pytest.fixture
def ws(tmp_path):
    w = str(tmp_path / "ws")
    C.create_workspace(w, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    return w


def _case(ws, tmp_path, name, rows, parent="C01"):
    cid = C.copy_case(ws, parent, name)
    C.set_measure_log(ws, cid, _log(tmp_path, name, rows))
    return cid


def _s_rows():
    return B.cosmetics_log_rows() + [SC.shift_row()]


@pytest.fixture
def three(ws, tmp_path):
    """C04 (S 移動), C05 (+ store promotion P02), C06 (C05 + rebound R02), as in the D1／D3 examples."""
    s = _case(ws, tmp_path, "S 移動", _s_rows())
    sp = _case(ws, tmp_path, "S＋販促", _s_rows() + SC2.store_promo(), parent=s)
    spr = _case(ws, tmp_path, "S＋販促＋反動減", _s_rows() + SC2.store_promo() + [REBOUND], parent=sp)
    return s, sp, spr


def _hashes(ws, cid):
    d = C.case_dir(ws, cid)
    out = {}
    for root, _ds, fs in os.walk(d):
        for f in fs:
            p = os.path.join(root, f)
            out[os.path.relpath(p, d)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


def _demand(ws, cid):
    return open(os.path.join(C.case_dir(ws, cid), "model", C.DEMAND), "rb").read()


def _versions(ws, cid):
    _f, rows, _p = C.read_measure_log(ws, cid)
    return {r["measure_id"]: r["version"] for r in rows}


def _add(ws, cid, values=PROMO_A, rebound=False):
    r = A.promo_add_rows(ws, cid, "COS_Serum", "SG_Store", values, rebound)
    assert r.ok, r.message
    return {"add": r.data["rows"]}


def _save(ws, cid, op):
    pv = A.preview_measure_rows(ws, cid, op)
    assert pv.ok, pv.message
    sv = A.save_measure_rows(ws, cid, op, pv.data["token"])
    assert sv.ok, sv.message
    return pv, sv


# ── 1：例 A（加える） ───────────────────────────────────────────────────────────────────────────
def test_example_a_add_gives_c05(ws, three):
    s, sp, _spr = three
    x = C.copy_case(ws, s, "X 直営店の販促")
    before_s, before_x = _hashes(ws, s), _hashes(ws, x)
    op = _add(ws, x)
    row = op["add"][0]
    assert (row["measure_id"], row["version"], row["measure_kind"], row["evidence_class"], row["basis_note"]) == \
        ("P01", "v1", "promo_uplift", "assumption", A.PROMO_NOTE_DEFAULT)
    pv = A.preview_measure_rows(ws, x, op)
    assert pv.ok and _hashes(ws, x) == before_x                      # 4: the preview writes nothing
    p = pv.data["preview"]
    assert (p["total_before"], p["total_after"], p["total_diff"]) == (3783, 3787, 4)
    assert "需要の差 +4 lot" in pv.message and "加わる行（1 行" in pv.message
    assert "P01,v1,promotion,promo_uplift,COS_Serum,SG_Store,2027-W30,2027-W33,1.5,,assumption," in pv.message
    vers = _versions(ws, x)
    sv = A.save_measure_rows(ws, x, op, pv.data["token"])
    assert sv.ok and "販促を加えた（P01、版 v1）" in sv.message
    assert _demand(ws, x) == _demand(ws, sp)                         # byte for byte
    assert _hashes(ws, s) == before_s                                # 5: the original does not change
    assert {m: v for m, v in _versions(ws, x).items() if m in vers} == vers and _versions(ws, x)["P01"] == "v1"
    ch = C.read_case(ws, x)["changes"][-1]                           # 6: the history
    assert ch["what"] == "measure_add" and ch["rows"] == op["add"] and ch["total_lots"] == 3787
    assert ch["sha256"] == hashlib.sha256(open(C.read_measure_log(ws, x)[2], "rb").read()).hexdigest()


# ── 2：例 B（反動減つき） ─────────────────────────────────────────────────────────────────────
def test_example_b_rebound_gives_c06(ws, three):
    s, _sp, spr = three
    x = C.copy_case(ws, s, "X 販促＋反動減")
    op = _add(ws, x, PROMO_B, rebound=True)
    rb = op["add"][1]
    assert (rb["measure_id"], rb["measure_kind"], rb["start_week"], rb["param_1"], rb["param_2"]) == \
        ("R01", "promo_rebound", "2027-W34", "2", "0.2")                   # the week after the end, automatically
    pv, _sv = _save(ws, x, op)
    assert "加わる行（2 行" in pv.message
    assert _demand(ws, x) == _demand(ws, spr)
    # a start week typed for the rebound is not used (the screen has no such input; the value is not read)
    r = A.promo_add_rows(ws, s, "COS_Serum", "SG_Store", {**PROMO_B, "rebound_start": "2027-W40"}, True)
    assert r.data["rows"][1]["start_week"] == "2027-W34"


# ── 3：例 C（外す） ───────────────────────────────────────────────────────────────────────────
def test_example_c_remove_gives_c04(ws, three):
    s, _sp, _spr = three
    x = C.copy_case(ws, s, "X")
    _save(ws, x, _add(ws, x, PROMO_B, rebound=True))
    full = {r["measure_id"]: r for r in C.read_measure_log(ws, x)[1]}
    ids = A.promo_remove_ids(ws, x, "P01")
    assert ids.ok and ids.data["ids"] == ["P01", "R01"]                # the rebound goes out with its promotion
    before = _hashes(ws, x)
    pv = A.preview_measure_rows(ws, x, {"remove": ids.data["ids"]})
    assert pv.ok and _hashes(ws, x) == before
    assert "外れる行（2 行" in pv.message and "  P01,v1,promotion,promo_uplift" in pv.message \
        and "  R01,v1,promotion,promo_rebound" in pv.message
    sv = A.save_measure_rows(ws, x, {"remove": ids.data["ids"]}, pv.data["token"])
    assert sv.ok and "P01・R01 を記録から外した" in sv.message
    assert _demand(ws, x) == _demand(ws, s)
    left = {r["measure_kind"] for r in C.read_measure_log(ws, x)[1]}
    assert "promo_rebound" not in left and "promo_uplift" not in left
    ch = C.read_case(ws, x)["changes"][-1]                           # 6: the full text of the removed rows
    assert ch["what"] == "measure_remove" and [r["measure_id"] for r in ch["rows"]] == ["P01", "R01"]
    assert ch["rows"] == [{k: (v or "").strip() for k, v in full[m].items()} for m in ("P01", "R01")]


def test_only_promotions_can_be_removed(ws, three):
    _s, _sp, spr = three
    assert A.promo_remove_ids(ws, spr, "M01_LAUNCH").message == A.PROMO_ONLY
    assert A.promo_remove_ids(ws, spr, "S01").message == A.PROMO_ONLY
    assert A.promo_remove_ids(ws, spr, "R02").message == A.REBOUND_SELECT_PROMO
    assert A.promo_remove_ids(ws, spr, "P02").data["ids"] == ["P02", "R02"]
    pl = A.promo_list(ws, spr).data["promos"]
    assert [(p["measure_id"], p["rebounds"], p["rebound_text"]) for p in pl] == [("P02", ["R02"], "R02（2 週・0.2）")]


# ── 4：書かない確認と保存の整合 ────────────────────────────────────────────────────────────────
def test_preview_token_and_failures_keep_files(ws, three):
    s, _sp, _spr = three
    x = C.copy_case(ws, s, "X")
    op = _add(ws, x)
    pv = A.preview_measure_rows(ws, x, op)
    before = _hashes(ws, x)
    other = _add(ws, x, {**PROMO_A, "ratio": "1.4"})                 # another input: the preview is not valid for it
    assert A.save_measure_rows(ws, x, other, pv.data["token"]).message == A.PREVIEW_STALE
    assert A.save_measure_rows(ws, x, op, None).message == A.PREVIEW_STALE
    assert _hashes(ws, x) == before
    # a change of the files after the preview makes it invalid
    _save(ws, x, _add(ws, x, {"start_week": "2027-W40", "end_week": "2027-W41", "ratio": "1.2"}))
    assert A.save_measure_rows(ws, x, op, pv.data["token"]).message == A.PREVIEW_STALE
    # the save checks again: on a stop every file is put back (a bypassed screen, the cases function directly)
    before = _hashes(ws, x)
    bad = dict(op["add"][0], measure_id="P09", start_week="2027-W40", end_week="2027-W40")   # overlaps P01's W40..W41
    with pytest.raises(C.CaseError, match="期間が重なります"):
        C.add_measure_rows(ws, x, [bad])
    assert _hashes(ws, x) == before
    with pytest.raises(C.CaseError, match="もう使われています"):
        C.add_measure_rows(ws, x, [dict(op["add"][0], measure_id="M01_LAUNCH")])
    with pytest.raises(C.CaseError):                                 # a launch out alone: tool B stops (ramp left)
        C.remove_measure_rows(ws, x, ["M01_LAUNCH"])
    assert _hashes(ws, x) == before


# ── 7：止める条件 ────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("values,msg", [
    ({"start_week": "2030-W01", "end_week": "2030-W02", "ratio": "1.5"}, "の外です"),
    ({"start_week": "2027-W31", "end_week": "2027-W32", "ratio": "1.5"}, "期間が重なります"),
])
def test_stops_with_the_reason_and_saves_nothing(ws, three, values, msg):
    _s, sp, _spr = three
    before = _hashes(ws, sp)
    r = A.preview_measure_rows(ws, sp, _add(ws, sp, values))
    assert not r.ok and msg in r.message and "確かめただけ。保存していない" in r.message and "直し方" in r.message
    assert _hashes(ws, sp) == before


def test_ratio_too_high_with_the_shift_stops(ws, three):
    s, _sp, _spr = three
    r = A.preview_measure_rows(ws, s, _add(ws, s, {**PROMO_A, "ratio": "2.0"}))
    assert not r.ok and "A0" in r.message and "確かめただけ" in r.message


def test_targets_are_only_those_of_the_log(ws, three):
    s, _sp, _spr = three
    t = A.promo_targets(ws, s).data["targets"]
    assert ("COS_Serum", "SG_Store") in t and len(t) == 8
    r = A.promo_add_rows(ws, s, "COS_Serum", "JP_Store", PROMO_A, False)
    assert not r.ok and "記録に無い製品 × 販路" in r.message
    assert not A.promo_add_rows(ws, s, "COS_Serum", "SG_Store", {**PROMO_A, "end_week": "W33"}, False).ok
    assert "反動減の週数が空" in A.promo_add_rows(ws, s, "COS_Serum", "SG_Store", PROMO_A, True).message
    assert not A.promo_targets(ws, "C01").ok                         # no measure log: nothing to add to


def test_numbers_follow_the_log(ws, three):
    _s, sp, spr = three
    assert A.next_promo_number(ws, sp).data == {"promo_id": "P03", "rebound_id": "R03"}
    assert A.next_promo_number(ws, spr).data == {"promo_id": "P03", "rebound_id": "R03"}


def test_running_case_cannot_be_changed(ws, three):
    s, _sp, _spr = three
    op = _add(ws, s)
    case = C.read_case(ws, s)
    case["run"] = {**(case.get("run") or {}), "state": C.ST_RUNNING}
    C.write_case(ws, s, case)
    assert "実行中" in A.preview_measure_rows(ws, s, op).message
    assert "実行中" in A.save_measure_rows(ws, s, op, "x").message


# ── 5：元の案を残す案内 ────────────────────────────────────────────────────────────────────────
def test_warning_when_a_compared_case_is_changed(ws, three):
    s, sp, _spr = three
    assert A.remove_warning(ws, sp) == ""                            # not run
    assert R.run_case(ws, sp, stage_funcs=_stub_run())["state"] == C.ST_DONE
    assert A.remove_warning(ws, sp) == ""                            # run, but not compared
    assert A.remove_warning(ws, sp, base=sp) == A.REMOVE_KEEP_ORIGINAL
    os.makedirs(os.path.join(ws, "compare", f"{s}__{sp}"))
    assert A.remove_warning(ws, sp) == A.REMOVE_KEEP_ORIGINAL


# ── 9：入力欄・④ の文 ─────────────────────────────────────────────────────────────────────────
def test_fields_and_notes():
    lab = {c: (l, u) for c, l, u in A.PROMO_FIELDS}
    assert lab["start_week"] == ("開始週", "週") and lab["ratio"] == ("販促倍率", "倍")
    assert lab["rebound_weeks"] == ("反動減の週数", "週") and lab["rebound_rate"] == ("反動減率", "割合")
    assert "自動" in lab["rebound_start"][1]
    assert V.EVALUATION_NOTES[0] == ("追加した販促の費用は、費用の行を結んだ販促だけが評価に入っています（既存の P0 の費用に含まれない"
                                     "追加の支出を入れる前提です）。費用が未評価の販促は、採算の判断を保留してください。値引きは扱っていません。")  # 段 D5
    assert V.EVALUATION_NOTES[1].startswith("『失った需要』は計算後の分類で")


def test_dialogs(ws, three):
    s, sp, spr = three
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr.select("C01")
        root.update()
        assert all(not w.grid_info() for w in scr._measure_buttons)
        scr.select(s)
        root.update()
        s_demand = _demand(ws, s)                                    # C04 before the addition
        assert [w.cget("text") for w in scr._measure_buttons if w.grid_info()] == \
            ["開店週…", "施策の値…", "販促を加える…", "この案では販促を実施しない…"]
        # 加える
        scr._dlg_promo_add()
        h = scr._promo_add_dialog
        assert list(h["combo"].cget("values"))[0] == "COS_Serum:SG_Store"
        assert h["entries"]["rebound_start"].instate(["disabled"])
        assert h["entries"]["rebound_weeks"].instate(["disabled"])
        h["combo"].set("COS_Serum:SG_Store")
        for c, v in PROMO_B.items():
            h["entries"][c].state(["!disabled"])
            h["entries"][c].insert(0, v)
        h["rebound"].set(True)
        root.update()
        assert h["entries"]["rebound_start"].get() == "2027-W34" and h["entries"]["rebound_start"].instate(["disabled"])
        before = _hashes(ws, s)
        assert h["preview_fn"]().ok and "需要の差 +2 lot" in h["preview"].get() and "加わる行（2 行" in h["preview"].get()
        assert _hashes(ws, s) == before
        h["entries"]["ratio"].delete(0, "end")
        h["entries"]["ratio"].insert(0, "1.4")
        h["invalidate"]()
        assert h["preview"].get() == scr.PREVIEW_AGAIN and not h["ok"]().ok and _hashes(ws, s) == before
        h["entries"]["ratio"].delete(0, "end")
        h["entries"]["ratio"].insert(0, "1.5")
        h["preview_fn"]()
        assert h["ok"]().ok and _demand(ws, s) == _demand(ws, spr)
        root.update()
        # 外す
        scr.select(spr)
        scr._dlg_promo_remove()
        h = scr._promo_remove_dialog
        assert h["tree"].get_children() == ("P02",) and h["warning"] == ""
        h["tree"].selection_set("P02")
        root.update()
        assert h["preview_fn"]().ok and "外れる行（2 行" in h["preview"].get()
        assert h["ok"]().ok and _demand(ws, spr) == s_demand   # C06 without P02・R02 = C04
        root.update()
        # a run case used in the comparison: the screen asks before the removal
        assert R.run_case(ws, sp, stage_funcs=_stub_run())["state"] == C.ST_DONE
        scr.base = sp
        scr.select(sp)
        op = {"remove": ["P02"]}
        tok = A.preview_measure_rows(ws, sp, op).data["token"]
        r = scr.do_save_promo(op, tok)
        assert not r.ok and r.data.get("needs_confirm") and r.message == A.REMOVE_KEEP_ORIGINAL
        assert scr.do_save_promo(op, tok, confirmed=True).ok
        scr.destroy()
    finally:
        root.destroy()


# ── 1・3・8：画面のメソッドだけで、加える → 比べる → 外す → 比べる（遅い） ─────────────────────────
def test_round_trip_add_and_remove_on_the_screen(ws, three):
    s, sp, _spr = three
    for c in (s, sp):
        assert R.run_case(ws, c)["state"] == C.ST_DONE, c
    R.compare_cases(ws, s, sp)
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr.select(s)
        before_s = _hashes(ws, s)
        assert scr.do_copy("X 直営店の販促").ok
        x = scr.selected
        scr._dlg_promo_add()
        h = scr._promo_add_dialog
        h["combo"].set("COS_Serum:SG_Store")
        for c, v in PROMO_A.items():
            h["entries"][c].insert(0, v)
        assert "需要の差 +4 lot" in h["preview_fn"]().message
        assert h["ok"]().ok and _demand(ws, x) == _demand(ws, sp)
        assert scr.do_run().ok
        scr.wait_idle()
        assert C.status(ws, x)["state"] == C.ST_DONE
        scr.select(s)
        scr._set_role("base")
        scr.select(x)
        scr._set_role("alt")
        assert scr.do_compare().ok
        scr.wait_idle()
        for f in MONEY:                                              # 1: the same results as C04 -> C05
            pa = os.path.join(ws, "compare", f"{s}__{x}", f)
            pr = os.path.join(ws, "compare", f"{s}__{sp}", f)
            assert open(pa, "rb").read() == open(pr, "rb").read(), f
        t = scr.displayed_tables()
        lg = t["assume_log"]                                         # 8: the added row and its causes
        assert list(lg["施策"]) == ["P01"] and list(lg["変更"]) == ["added"]
        att = pd.read_csv(os.path.join(ws, "compare", f"{s}__{x}", "demand_attribution.csv"), dtype=str,
                          keep_default_na=False)
        dm = t["assume_demand"]
        assert len(dm) == len(att) > 0 and set(dm["原因の行"]) == {"P01"}
        assert all(n.startswith("P01 を追加") for n in att["cause_note"])
        md = pd.read_csv(os.path.join(ws, "compare", f"{s}__{x}", V.TRACE_FILE), dtype={"lot_id": str},
                         keep_default_na=False)
        lot = next(l for l in md["lot_id"] if l.startswith("COS_Serum:SG_Store:2027-W3"))
        scr.select_trace_week(md.loc[md["lot_id"] == lot, "week"].iloc[0])
        iid = next(i for i, r in scr._trace_rows.items() if r[0] == lot)
        assert scr.select_trace_lot(iid)["kind"] == "found"
        root.update()
        assert any("P01" in v for v in scr.displayed_tables()["assume_cause"]["施策@版"])
        assert _hashes(ws, s) == before_s                            # 5
        # 外す → 実行 → 並べる：差が無い
        scr._dlg_promo_remove()
        h = scr._promo_remove_dialog
        h["tree"].selection_set("P01")
        root.update()
        assert "外れる行（1 行" in h["preview_fn"]().message
        assert h["warning"] == A.REMOVE_KEEP_ORIGINAL                # 5: run and compared -> the screen asks first
        from tkinter import messagebox
        asked, orig = [], messagebox.askokcancel
        messagebox.askokcancel = lambda *a, **k: (asked.append(a[1]), True)[1]     # 「続ける」
        try:
            assert h["ok"]().ok and _demand(ws, x) == _demand(ws, s)
        finally:
            messagebox.askokcancel = orig
        assert len(asked) == 1 and A.REMOVE_KEEP_ORIGINAL in asked[0]
        assert scr.do_run().ok
        scr.wait_idle()
        assert C.status(ws, x)["state"] == C.ST_DONE, scr.op_msg.cget("text")
        assert scr.do_compare().ok
        scr.wait_idle()
        md = pd.read_csv(os.path.join(ws, "compare", f"{s}__{x}", V.TRACE_FILE), dtype={"lot_id": str},
                         keep_default_na=False)
        assert (md["p0_diff"].sum() if len(md) else 0) == 0          # 3: no difference left
        assert len(scr.displayed_tables()["assume_demand"]) == 0
        scr.destroy()
    finally:
        root.destroy()
