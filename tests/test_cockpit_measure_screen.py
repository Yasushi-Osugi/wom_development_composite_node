# -*- coding: utf-8 -*-
"""段 D3：画面で施策を変えて、再実行・再比較・根拠の確認までを通す
（RequestLetter_DemandPlanning_StepD3_ChangeMeasuresOnScreen §3 の 1〜13）。

速いテストは、化粧品の写しの作業に施策の記録の案を置き、case_actions の関数と画面のダイアログを呼ぶ
（計画は回さない。状態の確認は、需要の段だけ本物の差し替えの実行で回す）。遅いテストは、画面のメソッドだけで
複製 → 開店週 → 書かない確認 → 変える → 実行 → 並べる → 需要の仮定 → 結果の差から戻る、を通す。
"""
import hashlib
import json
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
from test_cockpit_measure_log import _log, _store_changes, _stub_run, STORE4

COS = B.COS
TARGETS = [("COS_Serum", "SG_Store"), ("COS_Cream", "SG_Store")]
REBOUND = SC2.R("R02", "2027-W34", 2, 0.2, region="SG_Store")


@pytest.fixture
def ws(tmp_path):
    w = str(tmp_path / "ws")
    C.create_workspace(w, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    return w


def _case(ws, tmp_path, name, rows, parent="C01"):
    cid = C.copy_case(ws, parent, name)
    C.set_measure_log(ws, cid, _log(tmp_path, name, rows))
    return cid


def _hashes(ws, cid):
    d = C.case_dir(ws, cid)
    out = {}
    for root, _ds, fs in os.walk(d):
        for f in fs:
            p = os.path.join(root, f)
            out[os.path.relpath(p, d)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


def _versions(ws, cid):
    _f, rows, _p = C.read_measure_log(ws, cid)
    return {r["measure_id"]: r["version"] for r in rows}


def _demand(ws, cid):
    return open(os.path.join(C.case_dir(ws, cid), "model", C.DEMAND), "rb").read()


# ── 3・9・11：書かない確認 ──────────────────────────────────────────────────────────────────────
def test_launch_preview_gives_minus_91_and_writes_nothing(ws, tmp_path):
    a = _case(ws, tmp_path, "A 記録", B.cosmetics_log_rows())
    before = _hashes(ws, a)
    ch = A.launch_week_changes(ws, a, TARGETS, "2027-W27")
    assert ch.ok and ch.data["changes"] == _store_changes()
    r = A.preview_measure_change(ws, a, ch.data["changes"])
    assert r.ok
    pv = r.data["preview"]
    assert (pv["total_before"], pv["total_after"], pv["total_diff"]) == (4056, 3965, -91)
    assert {(k["sku_id"], k["region"]): (k["diff"], k["weeks"]) for k in pv["keys"]} == \
        {("COS_Serum", "SG_Store"): (-52, 26), ("COS_Cream", "SG_Store"): (-39, 26)}
    assert [w["week"] for w in pv["weeks"]][0] == "2027-W14" and len(pv["weeks"]) == 26
    assert pv["version"] == "v2" and pv["from_versions"] == {m: "v1" for m in STORE4}
    assert not pv["moved_only"] and A.MOVED_ONLY not in r.message
    assert "需要の差 -91 lot" in r.message and "COS_Serum:SG_Store -52" in r.message
    assert _hashes(ws, a) == before                         # nothing of the case changed (files, trace, history)
    assert set(_versions(ws, a).values()) == {"v1"}


def test_stop_conditions_give_the_reason_and_write_nothing(ws, tmp_path):
    a = _case(ws, tmp_path, "A 記録", B.cosmetics_log_rows())
    before = _hashes(ws, a)
    # only launch_ramp moved: tool B stops (the reason names the row and how to fix it, with the case's own path)
    r = A.preview_measure_change(ws, a, {"M01_RAMP": {"start_week": "2027-W27"}})
    assert not r.ok and "launch_ramp の start_week 2027-W27 が channel_launch" in r.message
    assert C.case_dir(ws, a) in r.message and "wom_preview_" not in r.message
    # the screen does not let the user change the linked field alone
    v = A.value_changes(ws, a, "M01_RAMP", {"start_week": "2027-W27"})
    assert not v.ok and "入力できない" in v.message
    # a wrong week, a week outside the period, a row that does not exist
    assert not A.launch_week_changes(ws, a, TARGETS, "2027-W60").ok
    r = A.preview_measure_change(ws, a, A.launch_week_changes(ws, a, TARGETS, "2031-W01").data["changes"])
    assert not r.ok and "期間" in r.message
    assert not A.value_changes(ws, a, "NOPE", {"param_1": "1"}).ok
    assert not A.save_measure_change(ws, a, {"M01_RAMP": {"start_week": "2027-W27"}}, None).ok
    assert _hashes(ws, a) == before


# ── 9・10：保存、版、無効になる確認、失敗 ─────────────────────────────────────────────────────
def test_save_changes_four_rows_with_one_version_once(ws, tmp_path):
    a = _case(ws, tmp_path, "A 記録", B.cosmetics_log_rows())
    ref = C.copy_case(ws, a, "参照")
    C.set_measure_values(ws, ref, _store_changes())
    ch = A.launch_week_changes(ws, a, TARGETS, "2027-W27").data["changes"]
    p = A.preview_measure_change(ws, a, ch)
    s = A.save_measure_change(ws, a, ch, p.data["token"])
    assert s.ok and "版 v2" in s.message
    vs = _versions(ws, a)
    assert {m for m, v in vs.items() if v == "v2"} == set(STORE4) and set(vs.values()) == {"v1", "v2"}
    assert _demand(ws, a) == _demand(ws, ref)               # same as the D1 function with the same change
    changes = [c for c in C.read_case(ws, a)["changes"] if c["what"] == "measure_values"]
    assert len(changes) == 1
    # the same token again: the files changed, so the preview is no longer valid; the version stays v2
    again = A.save_measure_change(ws, a, ch, p.data["token"])
    assert not again.ok and again.message == A.PREVIEW_STALE and _versions(ws, a) == vs


def test_preview_becomes_invalid_when_the_input_or_the_case_changes(ws, tmp_path):
    a = _case(ws, tmp_path, "A 記録", B.cosmetics_log_rows())
    b = C.copy_case(ws, a, "B")
    before = (_hashes(ws, a), _hashes(ws, b))
    ch = A.launch_week_changes(ws, a, TARGETS, "2027-W27").data["changes"]
    tok = A.preview_measure_change(ws, a, ch).data["token"]
    ch28 = A.launch_week_changes(ws, a, TARGETS, "2027-W28").data["changes"]
    assert A.save_measure_change(ws, a, ch28, tok).message == A.PREVIEW_STALE      # another input
    assert A.save_measure_change(ws, b, ch, tok).message == A.PREVIEW_STALE        # another case
    assert A.save_measure_change(ws, a, ch, None).message == A.PREVIEW_STALE       # no preview
    assert (_hashes(ws, a), _hashes(ws, b)) == before


def test_no_change_and_a_failed_save_keep_the_files_and_the_version(ws, tmp_path, monkeypatch):
    a = _case(ws, tmp_path, "A 記録", B.cosmetics_log_rows())
    before = _hashes(ws, a)
    v = A.value_changes(ws, a, "M01_LAUNCH", {"start_week": "2027-W14", "param_1": "4"})   # the same values
    assert v.ok and v.data["changes"] == {}
    assert not A.preview_measure_change(ws, a, v.data["changes"]).ok
    assert not A.save_measure_change(ws, a, v.data["changes"], None).ok
    ch = A.launch_week_changes(ws, a, TARGETS, "2027-W27").data["changes"]
    tok = A.preview_measure_change(ws, a, ch).data["token"]

    def boom(*_a, **_k):
        raise C.CaseError("生成の失敗（テスト）")
    monkeypatch.setattr(C, "_gen_measure", boom)
    s = A.save_measure_change(ws, a, ch, tok)
    assert not s.ok and "生成の失敗" in s.message
    assert _hashes(ws, a) == before and set(_versions(ws, a).values()) == {"v1"}


# ── 4・10・11：施策の値（割合・倍率・連動・配置だけの変化） ───────────────────────────────────
def test_values_of_the_shift_and_the_promotion(ws, tmp_path):
    s = _case(ws, tmp_path, "S 移動", B.cosmetics_log_rows() + [SC.shift_row()])
    sp = _case(ws, tmp_path, "S＋販促", B.cosmetics_log_rows() + [SC.shift_row()] + SC2.store_promo(), parent=s)
    v = A.value_changes(ws, s, "S01", {"param_1": "0.3"})
    assert v.data["changes"] == {"S01": {"param_1": "0.3"}}
    pv = A.preview_measure_change(ws, s, v.data["changes"]).data["preview"]
    assert pv["total_diff"] == 130 and [(k["region"], k["diff"]) for k in pv["keys"]] == [("SG_EC", 130)]
    v = A.value_changes(ws, sp, "P02", {"param_1": "1.25"})
    pv = A.preview_measure_change(ws, sp, v.data["changes"]).data["preview"]
    assert pv["total_diff"] == -4 and [w["week"] for w in pv["weeks"]] == [f"2027-W{n}" for n in (30, 31, 32, 33)]
    # a larger factor moves more lots than the source market has: tool B stops, the reason is shown
    r = A.preview_measure_change(ws, sp, A.value_changes(ws, sp, "P02", {"param_1": "2.0"}).data["changes"])
    assert not r.ok and "移動量 T" in r.message


def test_promotion_end_moves_its_rebound_in_the_same_change(ws, tmp_path):
    rows = B.cosmetics_log_rows() + [SC.shift_row()] + SC2.store_promo() + [REBOUND]
    r = _case(ws, tmp_path, "S＋販促＋反動減", rows)
    v = A.value_changes(ws, r, "P02", {"end_week": "2027-W34"})
    assert v.data["changes"] == {"P02": {"end_week": "2027-W34"}, "R02": {"start_week": "2027-W35"}}
    assert v.data["linked"] == ["R02"]
    p = A.preview_measure_change(ws, r, v.data["changes"], v.data["linked"])
    assert p.ok and "連動して変わる行：R02 の start_week 2027-W34 → 2027-W35" in p.message
    assert [c for c in p.data["preview"]["changes"] if c["linked"]] == \
        [{"measure_id": "R02", "column": "start_week", "before": "2027-W34", "after": "2027-W35", "linked": True}]
    assert A.save_measure_change(ws, r, v.data["changes"], p.data["token"]).ok
    vs = _versions(ws, r)
    assert vs["P02"] == vs["R02"] == "v2"


def test_moving_a_promotion_period_says_only_the_placement_changes(ws, tmp_path):
    r = _case(ws, tmp_path, "販促だけ", B.cosmetics_log_rows() + SC2.store_promo())
    ch = {"P02": {"start_week": "2027-W31", "end_week": "2027-W34"}}
    assert A.value_changes(ws, r, "P02", ch["P02"]).data["changes"] == ch
    p = A.preview_measure_change(ws, r, ch)
    pv = p.data["preview"]
    assert pv["total_diff"] == 0 and pv["moved_only"] and A.MOVED_ONLY in p.message
    assert [(w["week"], w["diff"]) for w in pv["weeks"]] == [("2027-W30", -2), ("2027-W34", 2)]


# ── 12：入力欄の意味と単位 ───────────────────────────────────────────────────────────────────
def test_fields_have_meaning_and_unit_and_modes(ws, tmp_path):
    r = _case(ws, tmp_path, "全部", B.cosmetics_log_rows() + [SC.shift_row()] + SC2.store_promo() + [REBOUND])
    rows = {x["measure_id"]: {f["col"]: f for f in x["fields"]} for x in A.measure_rows(ws, r).data["rows"]}
    lab = lambda m, c: (rows[m][c]["label"], rows[m][c]["unit"], rows[m][c]["mode"])  # noqa: E731
    assert lab("M01_LAUNCH", "start_week") == ("開店週", "週", "edit")
    assert lab("M01_LAUNCH", "param_1") == ("定常需要", "lot／週", "edit")
    assert lab("M01_LAUNCH", "param_2")[2] == "unused"
    assert lab("M01_RAMP", "start_week")[2] == "linked" and lab("M01_RAMP", "param_2") == ("立ち上がりの割合", "割合", "edit")
    assert lab("S01", "param_1") == ("移動率", "割合", "edit") and lab("S01", "param_2") == ("移り元", "販路名", "fixed")
    assert lab("P02", "param_1") == ("販促倍率", "倍", "edit") and lab("P02", "end_week")[2] == "edit"
    assert lab("R02", "start_week")[2] == "linked" and lab("R02", "param_2") == ("反動減率", "割合", "edit")
    labels = {f["label"] for x in rows.values() for f in x.values()}
    assert not any("値1" in s or "値2" in s or "param" in s for s in labels)
    # a field that is not editable is refused even when the screen is bypassed
    assert not A.value_changes(ws, r, "S01", {"param_2": "SG_Distributor"}).ok


# ── 5・6：ボタンの出し分け・案内・状態 ──────────────────────────────────────────────────────────
def test_state_after_a_change_and_a_rerun(ws, tmp_path):
    a = _case(ws, tmp_path, "A 記録", B.cosmetics_log_rows())
    assert R.run_case(ws, a, stage_funcs=_stub_run())["state"] == C.ST_DONE
    ch = A.launch_week_changes(ws, a, TARGETS, "2027-W27").data["changes"]
    assert A.save_measure_change(ws, a, ch, A.preview_measure_change(ws, a, ch).data["token"]).ok
    assert C.status(ws, a)["state"] == C.ST_CHANGED
    assert R.run_case(ws, a, stage_funcs=_stub_run())["state"] == C.ST_DONE


def test_running_case_cannot_be_changed(ws, tmp_path):
    a = _case(ws, tmp_path, "A 記録", B.cosmetics_log_rows())
    case = C.read_case(ws, a)
    case["run"] = {**(case.get("run") or {}), "state": C.ST_RUNNING}
    C.write_case(ws, a, case)
    ch = A.launch_week_changes(ws, a, TARGETS, "2027-W27").data["changes"]
    assert "実行中" in A.preview_measure_change(ws, a, ch).message
    assert "実行中" in A.save_measure_change(ws, a, ch, "x").message


def test_texts_of_the_notes_and_the_trace():
    assert V.EVALUATION_NOTES == ("追加した販促の費用は、費用の行を結んだ販促だけが評価に入っています（既存の P0 の費用に"   # 段 D5
                                  "含まれない追加の支出を入れる前提です）。費用が未評価の販促は、採算の判断を保留してください。"
                                  "値引きは扱っていません。",
                                  "『失った需要』は計算後の分類で、計画上は後で販売され、利益に残る場合があります。"
                                  "採用の判断に使う前に、扱いを確認してください")
    assert V.TRACE_SAME == ("この製品・販路・要求週の需要は、両案で同じです。他市場の需要変化や供給配分を経由した影響は、"
                            "この追跡では説明できません")
    assert V.TRACE_TOTAL_LABEL == "全計画期間の P0 差"
    assert A.MEASURE_ONLY == "この案は施策の記録で需要を作っています。『開店週…』『施策の値…』を使ってください"


def test_buttons_and_dialogs_by_case_type(ws, tmp_path):
    a = _case(ws, tmp_path, "A 記録", B.cosmetics_log_rows() + SC2.store_promo() + [REBOUND])
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr.select("C01")                                  # demand CSV only: unchanged (no measure buttons)
        root.update()
        assert all(not w.grid_info() for w in scr._measure_buttons)
        scr.select(a)
        root.update()
        assert [w.cget("text") for w in scr._measure_buttons if w.grid_info()][:2] == ["開店週…", "施策の値…"]   # (段 D4 adds two more)
        scr._dlg_hypothesis()
        assert scr.op_msg.cget("text") == A.MEASURE_ONLY
        # 開店週: choose two targets, preview, a new input makes the preview invalid, preview again, change
        scr._dlg_measure_launch()
        h = scr._mlaunch_dialog
        assert len(h["tree"].get_children()) == 8
        h["tree"].selection_set([f"{s}|{r}" for s, r in TARGETS])
        h["entry"].insert(0, "2027-W27")
        root.update()
        before = _hashes(ws, a)
        # -93 here (not -91): this record also has the store promotion W30..W33, which falls in the moved ramp
        assert h["preview_fn"]().ok and "需要の差 -93 lot" in h["preview"].get()
        assert _hashes(ws, a) == before
        h["entry"].delete(0, "end")
        h["entry"].insert(0, "2027-W28")
        h["invalidate"]()
        assert h["preview"].get() == scr.PREVIEW_AGAIN and h["state"]["token"] is None
        assert not h["ok"]().ok and _hashes(ws, a) == before
        h["entry"].delete(0, "end")
        h["entry"].insert(0, "2027-W27")
        h["preview_fn"]()
        assert h["ok"]().ok and {m for m, v in _versions(ws, a).items() if v == "v2"} == set(STORE4)
        root.update()
        # 施策の値: the promotion row; linked and unused fields are disabled; the rebound moves with the end week
        scr._dlg_measure_values()
        h = scr._mvalues_dialog
        h["tree"].selection_set("P02")
        h["build"]()
        en = h["entries"]
        assert en["param_2"][0].instate(["disabled"]) and not en["end_week"][0].instate(["disabled"])
        assert all(e.instate(["disabled"]) for e in h["fixed"].values())
        en["end_week"][0].delete(0, "end")
        en["end_week"][0].insert(0, "2027-W34")
        r = h["preview_fn"]()
        assert r.ok and "R02 の start_week 2027-W34 → 2027-W35" in h["preview"].get()
        assert h["ok"]().ok                                # the version rule of D1: the changed rows' largest + 1
        assert (_versions(ws, a)["P02"], _versions(ws, a)["R02"], _versions(ws, a)["M01_LAUNCH"]) == ("v2", "v2", "v2")
        scr.destroy()
    finally:
        root.destroy()


# ── 1・2・13：画面のメソッドだけで一往復（遅い） ──────────────────────────────────────────────
def test_round_trip_on_the_screen(ws, tmp_path):
    a = _case(ws, tmp_path, "A 記録", B.cosmetics_log_rows())
    ref = C.copy_case(ws, a, "参照 直営店 W27")                 # the D1 way, to check the screen's case against
    C.set_measure_values(ws, ref, _store_changes())
    for c in (a, ref):
        assert R.run_case(ws, c)["state"] == C.ST_DONE, c
    R.compare_cases(ws, a, ref)
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr.select(a)
        assert scr.do_copy("X 直営店 W27").ok
        x = scr.selected
        scr._dlg_measure_launch()
        h = scr._mlaunch_dialog
        h["tree"].selection_set([f"{s}|{r}" for s, r in TARGETS])
        h["entry"].insert(0, "2027-W27")
        assert "需要の差 -91 lot" in h["preview_fn"]().message
        assert h["ok"]().ok
        assert _demand(ws, x) == _demand(ws, ref)              # 2: byte for byte
        assert scr.do_run().ok
        scr.wait_idle()
        assert C.status(ws, x)["state"] == C.ST_DONE
        scr.select(a)
        scr._set_role("base")
        scr.select(x)
        scr._set_role("alt")
        assert scr.do_compare().ok
        scr.wait_idle()
        for f in ("money_by_week_sku.csv", V.TRACE_FILE, "demand_attribution.csv"):   # 2: the same results
            pa = os.path.join(ws, "compare", f"{a}__{x}", f)
            pr = os.path.join(ws, "compare", f"{a}__{ref}", f)
            assert open(pa, "rb").read() == open(pr, "rb").read(), f
        t = scr.displayed_tables()
        assert len(t["assume_log"]) == 8 and len(t["assume_demand"]) == 52
        scr.assume_show_same.set(True)
        scr._draw_assume_log()
        lg = scr.displayed_tables()["assume_log"]
        assert len(lg) == 20
        txt = dict(zip(t["assume_text"]["part"], t["assume_text"]["text"]))
        assert "基準 4,056 → 相手 3,965（-91）" in txt["total"]
        tt = dict(zip(t["trace_text"]["part"], t["trace_text"]["text"]))
        md = pd.read_csv(os.path.join(ws, "compare", f"{a}__{x}", V.TRACE_FILE), dtype={"lot_id": str},
                         keep_default_na=False)
        assert tt["total"].startswith(f"{V.TRACE_TOTAL_LABEL} {md['p0_diff'].sum():+,.0f} 円")
        scr.select_trace_week("2027-W09")
        assert len(scr.displayed_tables()["trace_lots"]) == 4
        iid = next(i for i, r in scr._trace_rows.items() if r[0] == "COS_Serum:SG_Store:2027-W14:00001")
        assert scr.select_trace_lot(iid)["kind"] == "found"
        root.update()
        cz = scr.displayed_tables()["assume_cause"]
        assert list(cz["施策@版"]) == ["M01_LAUNCH@v1 → v2", "M01_RAMP@v1 → v2"]
        notes = "\n".join(scr.displayed_tables()["notes"]["note"])
        assert all(n in notes for n in V.EVALUATION_NOTES)
        scr.destroy()
    finally:
        root.destroy()
