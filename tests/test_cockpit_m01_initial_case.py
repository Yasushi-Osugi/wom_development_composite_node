# -*- coding: utf-8 -*-
"""段 U1：M01（定常週販型）で需要の最初の案を画面から作る（RequestLetter_DemandPlanning_StepU1_M01InitialCase、
設計書 requests/WOM_DemandPlanning_StepU1_M01InitialCase_v0.1.md §4 の 1〜7）。

速いテストは、化粧品の写しの作業で、画面のダイアログ・case_actions・cases を呼ぶ（計画は回さない）。
再現（受入 1）は固定の検査：画面と同じ行組立（cases.m01_log_rows）から作り、完成済みの付録の CSV は読まない。
遅いテストは、元の案 O と画面で作った案 A を実行して並べ（計画の結果が同じ、施策の比較は対象外の理由）、A を複製した
B の開店週を D3 の操作で変えて実行・並べる（需要の差が施策の行へ戻る）。
"""
import csv
import hashlib
import io
import json
import os
import shutil

import pytest

from wom.cockpit import case_actions as A
from wom.cockpit import case_runner as R
from wom.cockpit import cases as C
from wom.cockpit import compare_view_model as V

import test_demand_measure_log as B
from test_cockpit_compare_view_model import _tk_root
from test_cockpit_measure_log import _log
from test_cockpit_promo_cost import _x, s  # noqa: F401  (fixture s: the channel-shift case)

COS = B.COS
SHA = "b9ae795e4a713cd880a5b35cb41035106b227b0e2b9d12c37b0c519c619d829e"     # U0 §9
METHOD = {"business": "化粧品（美容液・クリーム）を SG・TH の直営店・EC・卸で売る（教育用）",
          "reason": "通常時の週販が販路ごとにほぼ一定と置ける（M01）",
          "assumptions": "定常の週販・立ち上がりとも教育用の仮定（サンプル README の A7・A8）"}
NOTE = "教育用の仮定（サンプル README の A7・A8）"


def example_rows(over=None):
    """The rows of the dialog's table for the cosmetics example (U0 §9: open week and steady lots of
    test_demand_measure_log.COS_KEYS; ramp 13 weeks x 0.5 everywhere)."""
    out = []
    for s_, g, w, steady in B.COS_KEYS:
        r = {"sku_id": s_, "region": g, "launch_week": w, "steady": str(steady), "ramp_weeks": "13", "ramp_ratio": "0.5",
             "steady_nature": "仮定", "ramp_nature": "仮定", "evidence_class": "assumption", "note": NOTE}
        r.update((over or {}).get((s_, g), {}))
        out.append(r)
    return out


@pytest.fixture
def ws(tmp_path):
    w = str(tmp_path / "ws")
    C.create_workspace(w, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    return w


def _tree(ws):
    out = {}
    for root, _ds, fs in os.walk(ws):
        for f in fs:
            p = os.path.join(root, f)
            out[os.path.relpath(p, ws)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


def _make(ws, parent="C01", name="A M01", rows=None, method=METHOD):
    pv = A.preview_m01(ws, parent, name, rows or example_rows(), method)
    assert pv.ok, pv.message
    sv = A.save_m01(ws, parent, name, rows or example_rows(), method, pv.data["token"])
    assert sv.ok, sv.message
    return sv.data["id"], pv


def _demand(ws, cid):
    return open(os.path.join(C.case_dir(ws, cid), "model", C.DEMAND), "rb").read()


# ── 1：再現（固定の検査） ─────────────────────────────────────────────────────────────────────────
def test_targets_and_the_save_order(ws):
    assert C.demand_key_order(ws, "C01") == [(s_, g) for s_, g, _w, _q in B.COS_KEYS]   # the example's order
    f = A.m01_form(ws, "C01")
    assert f.ok and len(f.data["targets"]) == 8 and f.data["targets"] == sorted(f.data["targets"])
    assert f.data["save_order"] == C.demand_key_order(ws, "C01")
    assert f.data["demand_source"] == C.SRC_DEMAND_ONLY
    rows = C.m01_log_rows(C.demand_key_order(ws, "C01"), A.m01_entries(example_rows()).data["entries"])
    assert [r["measure_id"] for r in rows[:2]] == ["LAUNCH:COS_Serum:SG_Store", "RAMP:COS_Serum:SG_Store"]
    assert {r["version"] for r in rows} == {"v1"} and len(rows) == 16
    assert rows[0]["basis_note"] == f"値の性質：仮定。{NOTE}" and rows[0]["evidence_class"] == "assumption"
    # the display order does not change the save order
    rev = C.m01_log_rows(C.demand_key_order(ws, "C01"), A.m01_entries(example_rows()[::-1]).data["entries"])
    assert rev == rows


def test_reproduction_byte_for_byte_from_the_screen(ws):
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    before = _tree(ws)
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr._dlg_m01()
        h = scr._m01_dialog
        assert h["parent"].get() == "C01"
        cond = h["conditions"].get("1.0", "end")
        for t in ("需要の元：", "計画の生産量：", "供給の方針：", "費用の前提：", "価格：元のモデルのまま", "期首在庫：元のモデルのまま",
                  "元のモデルから変わったファイル：なし", "系統：C01"):
            assert t in cond, t
        assert len(h["cells"]) == 8
        h["name"].insert(0, "A M01")
        for r in example_rows():
            cells = h["cells"][(r["sku_id"], r["region"])]
            for c, w in cells.items():
                w.set(r[c]) if hasattr(w, "current") else w.insert(0, r[c])
        for k, w in h["method"].items():
            w.insert(0, METHOD[k])
        assert h["save_button"].instate(["disabled"])
        pv = h["preview_fn"]()
        assert pv.ok, pv.message
        assert "全体 4,056 lot（1,384 行・8 組）" in pv.message
        assert "バイト単位で同じ" in pv.message and V.M01_LATER in pv.message and A.M01_DEMAND_ONLY_NOTE in pv.message
        assert _tree(ws) == before                                        # 3: the preview writes nothing
        assert not h["save_button"].instate(["disabled"])
        sv = h["save_fn"]()
        assert sv.ok, sv.message
        a = scr.selected
        assert a == "C02" and C.case_ids(ws) == ["C01", "C02"]
        root.update()
        assert "■ 需要の作り方（方式）" in scr.inputs.get("1.0", "end")
        scr.destroy()
    finally:
        root.destroy()
    got = _demand(ws, a)
    assert got == _demand(ws, "C01") and hashlib.sha256(got).hexdigest() == SHA
    rows = list(csv.DictReader(io.StringIO(got.decode("utf-8"))))
    assert len(rows) == 1384 and sum(int(r["quantity"]) for r in rows) == 4056
    per = {}
    for r in rows:
        per[(r["sku_id"], r["region"])] = per.get((r["sku_id"], r["region"]), 0) + 1
    assert len(per) == 8 and set(per.values()) == {173}
    after = _tree(ws)
    assert {k: v for k, v in after.items() if not k.startswith("C02")} == before   # 3: nothing else changed
    assert C.demand_source(ws, a) == C.SRC_MEASURE_LOG and C.status(ws, a)["state"] == C.ST_NOT_RUN
    assert not [n for n in os.listdir(ws) if n.startswith("_")]


# ── 3・4：書かない確認、確認の無効化、失敗のときの戻し ────────────────────────────────────────────────
def test_confirmation_becomes_invalid(ws, tmp_path):
    pv = A.preview_m01(ws, "C01", "A", example_rows(), METHOD)
    assert pv.ok
    tok = pv.data["token"]
    changed = example_rows({("COS_Serum", "SG_EC"): {"steady": "4"}})
    assert A.save_m01(ws, "C01", "A", changed, METHOD, tok).message == A.M01_STALE          # the input
    assert A.save_m01(ws, "C01", "A", example_rows(), {**METHOD, "reason": "x"}, tok).message == A.M01_STALE
    assert A.save_m01(ws, "C01", "B", example_rows(), METHOD, tok).message == A.M01_STALE   # the name
    for f in (C.CAPACITY, "lane_assignment.csv", "ppc_market_price.csv"):                    # the parent, outside
        p = os.path.join(C.case_dir(ws, "C01"), "model", f)
        old = open(p, "rb").read()
        open(p, "ab").write(b"\n")
        assert A.save_m01(ws, "C01", "A", example_rows(), METHOD, tok).message == A.M01_STALE, f
        open(p, "wb").write(old)
    C.set_fixed_cost(ws, "C01", rows=[{"cost_item": "f", "entity": "E_SG", "paid_start_week": "2027-W01",
                                       "paid_end_week": "2027-W02", "weekly_amount": "1", "currency": "JPY", "note": ""}])
    assert A.save_m01(ws, "C01", "A", example_rows(), METHOD, tok).message == A.M01_STALE   # the cost premises
    assert A.save_m01(ws, "C01", "A", example_rows(), METHOD, None).message == A.M01_STALE
    assert C.case_ids(ws) == ["C01"]


def test_failures_leave_no_case_and_no_number_taken(ws, monkeypatch):
    before = _tree(ws)
    real_sml, real_wc, real_rename = C.set_measure_log, C.write_case, os.rename

    def boom(*_a, **_k):
        raise C.CaseError("止めた（テスト）")
    pv = A.preview_m01(ws, "C01", "A", example_rows(), METHOD)
    tok = pv.data["token"]
    # the copy, the measure log, the business record, the final rename
    monkeypatch.setattr(C, "copy_case", boom)
    assert not A.save_m01(ws, "C01", "A", example_rows(), METHOD, tok).ok
    monkeypatch.undo()
    monkeypatch.setattr(C, "set_measure_log", boom)
    assert not A.save_m01(ws, "C01", "A", example_rows(), METHOD, tok).ok
    monkeypatch.setattr(C, "set_measure_log", real_sml)
    calls = {"n": 0}

    def wc(*a, **k):
        calls["n"] += 1
        if calls["n"] == 2:                        # the 1st is set_measure_log's record, the 2nd the business record
            raise OSError("書けない（テスト）")
        return real_wc(*a, **k)
    monkeypatch.setattr(C, "write_case", wc)
    assert not A.save_m01(ws, "C01", "A", example_rows(), METHOD, tok).ok
    monkeypatch.setattr(C, "write_case", real_wc)

    def bad_rename(a, b):
        if os.path.basename(b) == "C02":
            raise OSError("名前を変えられない（テスト）")
        return real_rename(a, b)
    monkeypatch.setattr(os, "rename", bad_rename)
    assert not A.save_m01(ws, "C01", "A", example_rows(), METHOD, tok).ok
    # the stage folder cannot be removed either: it stays under a name that is not a case and takes no number
    monkeypatch.setattr(C.shutil, "rmtree", lambda *a, **k: None)
    assert not A.save_m01(ws, "C01", "A", example_rows(), METHOD, tok).ok
    monkeypatch.undo()
    left = [n for n in os.listdir(ws) if n.startswith(C._STAGE_PREFIX)]
    assert len(left) == 1 and C.case_ids(ws) == ["C01"]
    assert {k: v for k, v in _tree(ws).items() if not k.startswith(C._STAGE_PREFIX)} == before
    assert C.copy_case(ws, "C01", "次") == "C02"                           # the next number is free
    new, _pv = _make(ws)
    assert new == "C03"


def test_promo_cost_parent_stops_and_a_plain_cost_is_kept(ws, s):  # noqa: F811
    x = _x(ws, s, "X 販促＋費用")
    f = A.m01_form(ws, x)
    assert not f.ok and "販促に結ばれた費用" in f.message and "この案では販促を実施しない" in f.message
    assert len(f.data["conditions"]) > 3                                  # the conditions are still shown
    before = _tree(ws)
    r = A.preview_m01(ws, x, "A", example_rows(), METHOD)
    assert not r.ok and "販促に結ばれた費用" in r.message and _tree(ws) == before
    # a plain cost row (not tied to a promotion) goes over as it is
    C.set_fixed_cost(ws, s, rows=[{"cost_item": "store_rent", "entity": "E_SG", "paid_start_week": "2027-W01",
                                   "paid_end_week": "2027-W52", "weekly_amount": "1000", "currency": "JPY", "note": "手入力"}])
    pv = A.preview_m01(ws, s, "A", example_rows(), METHOD)
    assert pv.ok and "引き継がない行：" in pv.message and "channel_shift" in pv.message
    a, _ = _make(ws, parent=s)
    assert open(C._fixed_cost_path(ws, a), "rb").read() == open(C._fixed_cost_path(ws, s), "rb").read()


def test_parent_stops(ws, tmp_path):
    x = C.copy_case(ws, "C01", "変換の印")
    open(os.path.join(C.case_dir(ws, x), "inputs", C.STRATEGY_CHANGE_LOG), "w").write("plan_id\n")
    r = A.preview_m01(ws, x, "A", example_rows(), METHOD)
    assert not r.ok and "strategy_convert" in r.message and "未対応" in r.message
    y = C.copy_case(ws, "C01", "両方")
    C.set_measure_log(ws, y, _log(tmp_path, "y", B.cosmetics_log_rows()))
    open(os.path.join(C.case_dir(ws, y), "model", C.ENTRY_PLAN), "w").write("sku_id\n")
    assert not A.preview_m01(ws, y, "A", example_rows(), METHOD).ok
    case = C.read_case(ws, "C01")
    case["run"] = {"state": C.ST_RUNNING}
    C.write_case(ws, "C01", case)
    r = A.preview_m01(ws, "C01", "A", example_rows(), METHOD)
    assert not r.ok and "実行中" in r.message


# ── 6：入力の検査 ───────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("over, want", [
    ({("COS_Serum", "SG_EC"): {"steady": ""}}, "未入力"),
    ({("COS_Serum", "SG_EC"): {"ramp_weeks": "2.5"}}, "整数"),          # 定常の週販は小数も可（U4 の直し）。週数は整数
    ({("COS_Serum", "SG_EC"): {"steady": "-1"}}, "SG_EC"),
    ({("COS_Serum", "SG_EC"): {"launch_week": "2027-W60"}}, "start_week"),
    ({("COS_Serum", "SG_EC"): {"launch_week": "2031-W01"}}, "期間"),
    ({("COS_Serum", "SG_EC"): {"evidence_class": "観測"}}, "evidence_class"),
    ({("COS_Serum", "SG_EC"): {"ramp_ratio": ""}}, "param_2"),
    ({("COS_Serum", "SG_EC"): {"steady_nature": ""}}, "値の性質"),
    ({("COS_Serum", "SG_EC"): {"ramp_nature": ""}}, "立ち上がりの値の性質"),
])
def test_input_checks(ws, over, want):
    before = _tree(ws)
    r = A.preview_m01(ws, "C01", "A", example_rows(over), METHOD)
    assert not r.ok and want in r.message, r.message
    assert _tree(ws) == before


def test_input_checks_of_the_table_and_the_record(ws):
    rows = example_rows()
    assert "2 回" in A.preview_m01(ws, "C01", "A", rows + [rows[0]], METHOD).message
    r = A.preview_m01(ws, "C01", "A", rows[1:], METHOD)
    assert not r.ok and "未入力" in r.message and "COS_Serum:SG_Store" in r.message
    extra = {**rows[0], "region": "XX"}
    assert "対象に無い" in A.preview_m01(ws, "C01", "A", rows + [extra], METHOD).message
    assert "事業の記録が空" in A.preview_m01(ws, "C01", "A", rows, {**METHOD, "business": " "}).message
    assert "名前が空" in A.preview_m01(ws, "C01", " ", rows, METHOD).message
    # 0 is a value (the current rule); a ramp left out is allowed (no launch_ramp row)
    z = example_rows({("COS_Cream", "TH_Distributor"): {"steady": "0", "ramp_weeks": "", "ramp_ratio": "",
                                                           "ramp_nature": ""}})
    a, pv = _make(ws, rows=z)
    assert "COS_Cream:TH_Distributor 0" in pv.message
    _f, log, _p = C.read_measure_log(ws, a)
    assert len(log) == 15 and "RAMP:COS_Cream:TH_Distributor" not in [r_["measure_id"] for r_ in log]


# ── 5：事業の記録 ───────────────────────────────────────────────────────────────────────────────────
def test_business_record(ws):
    rows = example_rows({("COS_Serum", "SG_Store"): {"steady_nature": "観測", "evidence_class": "primary"}})
    a, _ = _make(ws, rows=rows)
    dm = C.demand_method(ws, a)
    assert (dm["method_id"], dm["version"]) == ("M01", "v1") and all(dm[k] == METHOD[k] for k in C.METHOD_TEXT_COLS)
    b0 = dm["basis"][0]
    assert (b0["sku_id"], b0["steady_nature"], b0["ramp_nature"], b0["evidence_class"]) == \
        ("COS_Serum", "観測", "仮定", "primary")                          # the value's nature and the source, apart
    _f, log, _p = C.read_measure_log(ws, a)
    assert log[0]["basis_note"].startswith("値の性質：観測") and log[1]["basis_note"].startswith("値の性質：仮定")
    assert [c["what"] for c in C.read_case(ws, a)["changes"]] == ["measure_log", C.DEMAND_METHOD]
    assert C.read_case(ws, a)["changes"][0]["file"] == C.M01_LOG_FILE_NOTE
    # the texts change without changing the run's inputs; the id and version do not change
    h0 = C.input_hashes(ws, a)
    r = A.set_demand_method_text(ws, a, {"reason": "販路ごとの通常の週販が安定している"})
    assert r.ok and "実行し直しは要らない" in r.message
    assert C.input_hashes(ws, a) == h0
    assert C.demand_method(ws, a)["reason"] == "販路ごとの通常の週販が安定している"
    assert C.read_case(ws, a)["changes"][-1]["what"] == "demand_method_text"
    assert "変えられません" in A.set_demand_method_text(ws, a, {"method_id": "M02"}).message
    assert "同じ" in A.set_demand_method_text(ws, a, {"reason": "販路ごとの通常の週販が安定している"}).message
    # a copy has the current record, not the history
    b = C.copy_case(ws, a, "B")
    assert C.demand_method(ws, b) == C.demand_method(ws, a) and C.read_case(ws, b)["changes"] == []
    # ② shows it
    lines = "\n".join(V.demand_method_lines(V.case_inputs(ws, a)["demand_method"]))
    assert "M01 定常週販型" in lines and "販路ごとの通常の週販が安定している" in lines
    assert V.case_inputs(ws, "C01")["demand_method"] is None


def test_source_conditions_of_a_changed_case(ws, s):  # noqa: F811
    C.set_capacity(ws, s, "COS_Serum", 1000, 900)
    sc = V.source_conditions(ws, s)
    assert C.CAPACITY in sc["model_vs_source"]["changed"]
    assert C.MEASURE_LOG in sc["model_vs_source"]["added"]
    assert [x["id"] for x in sc["lineage"]] == [s, "C01"]
    assert {g["label"]: g["text"] for g in sc["groups"]} == {"価格": "元のモデルのまま", "期首在庫": "元のモデルのまま"}
    p = os.path.join(C.case_dir(ws, s), "model", "inventory_master.csv")
    os.remove(p)
    assert {g["label"]: g["text"] for g in V.source_conditions(ws, s)["groups"]}["期首在庫"] == "未確認"
    w = json.load(open(os.path.join(ws, C.WORKSPACE_FILE), encoding="utf-8"))
    w.pop("source_model_sha256")
    json.dump(w, open(os.path.join(ws, C.WORKSPACE_FILE), "w", encoding="utf-8"))
    sc = V.source_conditions(ws, s)
    assert {g["text"] for g in sc["groups"]} == {"未確認"} and any("未確認" in x for x in sc["lines"])


def test_method_text_dialog(ws):
    a, _ = _make(ws)
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        scr.select(a)
        root.update()
        assert scr._method_button.winfo_ismapped()
        # the business record wraps by character (no blank-looking line after the indent)
        rng = [str(x) for x in scr.inputs.tag_ranges("wrap_char")]
        assert len(rng) == 2 and scr.inputs.get(rng[0], f"{rng[0]} lineend").startswith("  方式：M01")
        assert "対象事業の説明：" in scr.inputs.get(*rng) and "値の性質" in scr.inputs.get(*rng)
        scr._dlg_method_text()
        h = scr._method_dialog
        h["entries"]["business"].delete(0, "end")
        h["entries"]["business"].insert(0, "直した説明")
        assert h["ok"]().ok
        assert C.demand_method(ws, a)["business"] == "直した説明"
        scr.select("C01")
        root.update()
        assert not scr._method_button.winfo_ismapped()
        scr.destroy()
    finally:
        root.destroy()


# ── 1・2：実行・並べる・施策への追跡（遅い） ──────────────────────────────────────────────────────────
def test_round_trip_o_a_b(ws):
    a, _ = _make(ws)
    b = C.copy_case(ws, a, "B 直営店 W27")
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr.select(b)                                               # the D3 operation: open week of SG_Store
        vc = A.value_changes(ws, b, "LAUNCH:COS_Serum:SG_Store", {"start_week": "2027-W27"})
        assert vc.ok and vc.data["linked"] == ["RAMP:COS_Serum:SG_Store"]
        changes = vc.data["changes"]
        pv = scr.do_preview_measure(changes)
        assert pv.ok, pv.message
        assert scr.do_save_measure(changes, pv.data["token"]).ok
        for c in ("C01", a, b):
            scr.select(c)
            assert scr.do_run().ok
            scr.wait_idle()
            assert C.status(ws, c)["state"] == C.ST_DONE, c
        for base, alt in (("C01", a), (a, b)):
            scr.select(base)
            scr._set_role("base")
            scr.select(alt)
            scr._set_role("alt")
            assert scr.do_compare().ok
            scr.wait_idle()
        root.update()
        scr.destroy()
    finally:
        root.destroy()
    # 1: O and A give the same plan
    ro, ra = (C.read_case(ws, c)["run"]["summary"] for c in ("C01", a))
    assert ro == ra
    oa = C._read_json(os.path.join(ws, "compare", f"C01__{a}", "compare.json"))
    assert oa["measure_log_compare"] is None and "需要 CSV だけ" in oa["measure_log_compare_skipped"]
    import pandas as pd
    m = pd.read_csv(os.path.join(ws, "compare", f"C01__{a}", V.TRACE_FILE))
    assert m["p0_diff"].abs().sum() == 0
    # 2: A and B both hold a measure log -- the demand difference goes back to the open-week rows
    ab = os.path.join(ws, "compare", f"{a}__{b}")
    at = pd.read_csv(os.path.join(ab, "demand_attribution.csv"), dtype=str, keep_default_na=False)
    assert len(at) > 0
    causes = ";".join(at["cause_rows"])
    assert "LAUNCH:COS_Serum:SG_Store" in causes
    assert C.read_case(ws, b)["inputs"][C.DEMAND_METHOD]["method_id"] == "M01"
