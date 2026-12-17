# -*- coding: utf-8 -*-
"""段 U2：M02（来店・試用・購入型）で需要の最初の案を作る（RequestLetter_DemandPlanning_StepU2_M02、設計書
requests/WOM_DemandPlanning_StepU2_M02_v0.1.md §5 の 1〜9）。

速いテストは、化粧品の写し（道具 B・比較の道具を直接）と、化粧品の写しの作業（画面のダイアログ・case_actions・cases）。
受入 1（M02 の等価の値で M01 とバイト一致）・2（M01 の維持）は固定の検査。
遅いテストは、M01 の案 A・等価の M02 の案 E・1 組だけ M02（等価でない）の案 B を実行して並べる（計画の結果が同じ、
需要の差が方式の入力の行へ戻る、D2b の文）。
"""
import csv
import hashlib
import json
import os
import shutil

import pytest

from wom.cockpit import case_actions as A
from wom.cockpit import case_runner as R
from wom.cockpit import cases as C
from wom.cockpit import compare_view_model as V
from tools import compare_measure_logs as CM
from tools import gen_demand_from_measure_log as ML

import test_demand_measure_log as B
from test_cockpit_compare_view_model import _tk_root
from test_cockpit_m01_initial_case import METHOD, NOTE, SHA, example_rows, _demand, _make, _tree

COS = B.COS
M02_NOTE_TEXT = "教育用の仮定（来店件数・率は通常時の値。販促の効果を含めていない）"


def m02_values(steady):
    """values whose V x T x B x U / 24 equals the steady lots exactly (steady 3 -> 72 units = 600 x 0.2 x 0.5 x 1.2)"""
    return {"visits_per_week": str(200 * steady), "trial_rate": "0.2", "purchase_rate_after_trial": "0.5",
            "units_per_purchase_visit": "1.2"}


def m02_row(steady, **over):
    r = {"method": "M02", "steady": "", **m02_values(steady), "visits_nature": "観測", "trial_nature": "仮定",
         "purchase_nature": "仮定", "units_nature": "推計", "scope": "trial_route_only", "note": M02_NOTE_TEXT}
    r.update(over)
    return r


def m02_example_rows(only=None, over=None):
    """the cosmetics example with every pair (or the pairs in `only`) as M02 with the equivalent values"""
    out = []
    for r, (_s, _g, _w, steady) in zip(example_rows(), B.COS_KEYS):
        k = (r["sku_id"], r["region"])
        if only is None or k in only:
            r.update(m02_row(steady))
        r.update((over or {}).get(k, {}))
        out.append(r)
    return out


@pytest.fixture
def ws(tmp_path):
    w = str(tmp_path / "ws")
    C.create_workspace(w, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    return w


# ── 道具 B の写し ───────────────────────────────────────────────────────────────────────────────────
def _model(tmp_path, name="m"):
    d = tmp_path / name
    shutil.copytree(COS, d)
    return d


def _inputs_row(s, g, steady=None, **over):
    r = {"input_id": f"M02:{s}:{g}", "version": "v1", "method_id": "M02", "sku_id": s, "region": g,
         **(m02_values(steady) if steady is not None else {}), "visits_nature": "観測", "trial_nature": "仮定",
         "purchase_nature": "仮定", "units_nature": "推計", "count_basis": "visit_count", "base_meaning": "normal_time",
         "scope": "trial_route_only", "evidence_class": "assumption", "basis_note": "x"}
    r.update(over)
    return r


def write_inputs(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=ML.METHOD_INPUT_COLS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in ML.METHOD_INPUT_COLS})


def _art(d, m02_keys, log_over=None, inputs=None, extra_log=()):
    """the cosmetics log with the pairs in m02_keys as M02 (blank launch param_1) and their equivalent inputs"""
    rows = B.cosmetics_log_rows()
    for r in rows:
        if r["measure_kind"] == "channel_launch" and (r["sku_id"], r["region"]) in m02_keys:
            r["param_1"] = ""
        r.update((log_over or {}).get(r["measure_id"], {}))
    B.write_log(d / "plan_measure_log.csv", rows + list(extra_log))
    if inputs is None:
        inputs = [_inputs_row(s, g, st) for s, g, _w, st in B.COS_KEYS if (s, g) in m02_keys]
    write_inputs(d / ML.METHOD_INPUT_FILE, inputs)


def _gen(d, out_dir):
    out = os.path.join(out_dir, "demand_forecast.csv")
    return ML.run(str(d), B.START, B.END, out=out), out


ALL = {(s, g) for s, g, _w, _q in B.COS_KEYS}
EC = ("COS_Serum", "SG_EC")
STORE = ("COS_Serum", "SG_Store")


# ── 1・2：等価の再現と M01 の維持（固定の検査） ─────────────────────────────────────────────────────
def test_m02_equivalent_values_give_the_m01_demand_byte_for_byte(tmp_path):
    d = _model(tmp_path)
    _art(d, ALL)
    log, out = _gen(d, str(tmp_path / "g"))
    assert open(out, "rb").read() == open(os.path.join(COS, "demand_forecast.csv"), "rb").read()
    mb = log["method_base"]
    assert len(mb) == 8 and mb["COS_Serum:SG_EC"]["lots_pre_round"] == "3.000"     # 600 x 0.2 x 0.5 x 1.2 / 24
    assert mb["COS_Serum:SG_EC"]["units_per_week"] == "72.000" and mb["COS_Serum:SG_EC"]["cpu_size"] == 24
    w = [t for t in log["trace"]["COS_Serum:SG_EC"] if t["week"] == "2027-W20"][0]
    assert w["base"] == {"input_id": "M02:COS_Serum:SG_EC", "version": "v1", "row": 3}
    assert w["pre_round"] == "3.000" and w["rounded"] == 3 == w["quantity"]
    assert not any(x["rounding"]["large"] for x in mb.values())


def test_m01_trace_is_unchanged(tmp_path):
    """no method input file: the same output and the same trace keys as 段 B〜D (no key is added)"""
    d = _model(tmp_path)
    B.write_log(d / "plan_measure_log.csv", B.cosmetics_log_rows())
    log, out = _gen(d, str(tmp_path / "g"))
    assert open(out, "rb").read() == open(os.path.join(COS, "demand_forecast.csv"), "rb").read()
    assert not [k for k in log if k.startswith("method")] and "rounding_gap_warn" not in log
    t = json.load(open(os.path.join(tmp_path, "g", ML.TRACE_FILE), encoding="utf-8"))
    assert all(set(e) == {"week", "quantity", "launch", "steady", "ramp"} for lst in t["trace"].values() for e in lst)


def test_m01_case_from_the_screen_is_unchanged(ws):
    a, _pv = _make(ws)
    assert hashlib.sha256(_demand(ws, a)).hexdigest() == SHA
    assert not os.path.exists(os.path.join(C.case_dir(ws, a), "model", C.METHOD_INPUTS))
    dm = C.demand_method(ws, a)
    assert dm["method_id"] == "M01" and "methods" not in dm and all("method" not in b for b in dm["basis"])


def test_m02_case_from_the_screen_matches_the_m01_case(ws):
    a, _pv = _make(ws)
    e, pv = _make(ws, parent="C01", name="E M02", rows=m02_example_rows())
    assert _demand(ws, e) == _demand(ws, a)
    assert hashlib.sha256(_demand(ws, e)).hexdigest() == SHA
    mp = os.path.join(C.case_dir(ws, e), "model", C.METHOD_INPUTS)
    raw = open(mp, "rb").read()
    assert b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")                  # UTF-8 without BOM, LF
    rows = list(csv.DictReader(raw.decode("utf-8").splitlines()))
    assert [r["input_id"] for r in rows] == [f"M02:{s}:{g}" for s, g, _w, _q in B.COS_KEYS]
    log = list(csv.DictReader(open(os.path.join(C.case_dir(ws, e), "model", C.MEASURE_LOG), encoding="utf-8")))
    assert all(r["param_1"] == "" for r in log if r["measure_kind"] == "channel_launch")
    dm = C.demand_method(ws, e)
    assert dm["method_id"] == "M02" and dm["methods"] == [C.M02_METHOD] and dm["label"] == C.M02_LABEL
    assert all(b["method"] == "M02" and b["scope"] == "trial_route_only" for b in dm["basis"])
    assert C.M02_HEADING in pv.message and "保存する方式の入力" in pv.message and "丸め前 3 lot" in pv.message
    m02 = pv.message.split(C.M02_HEADING, 1)[1]                                    # the table's order (product x channel)
    pos = [m02.index(f"  {s}:{g}　") for s, g in sorted((s, g) for s, g, _w, _q in B.COS_KEYS)]
    assert pos == sorted(pos)
    t = C._read_json(os.path.join(C.case_dir(ws, e), "model", C.MEASURE_TRACE))
    assert t["method_inputs_path"] == mp                                            # rewritten to the final folder


# ── 3：混在 ─────────────────────────────────────────────────────────────────────────────────────────
def test_mixed_case_and_initial_table(ws):
    a, _pv = _make(ws)
    f = A.m01_form(ws, a)
    init = f.data["initial"]
    assert init[EC]["method"] == "M01" and init[EC]["steady"] == "3" and init[EC]["launch_week"] == "2027-W01"
    assert init[EC]["steady_nature"] == "仮定" and init[EC]["note"] == NOTE
    over = {EC: {**m02_row(3), "visits_per_week": "700"}}                          # not equivalent: 3.5 lot
    b, _pv = _make(ws, parent=a, name="B EC M02", rows=m02_example_rows(only=set(), over=over))
    dm = C.demand_method(ws, b)
    assert dm["method_id"] == "M01+M02" and [m["method_id"] for m in dm["methods"]] == ["M01", "M02"]
    assert {(x["sku_id"], x["region"]): x["method"] for x in dm["basis"]}[EC] == "M02"
    init_b = A.m01_form(ws, b).data["initial"]                                   # a later case starts from B's record
    assert init_b[EC]["method"] == "M02" and init_b[EC]["visits_per_week"] == "700" and init_b[EC]["steady"] == ""
    assert init_b[STORE]["method"] == "M01"
    t = C._read_json(os.path.join(C.case_dir(ws, b), "model", C.MEASURE_TRACE))
    assert list(t["method_base"]) == ["COS_Serum:SG_EC"]
    assert "base" not in t["trace"]["COS_Serum:SG_Store"][-1]                     # only the M02 pair's weeks


def test_save_message_names_the_method(ws):
    # 大杉さんの Windows 確認で発見：M02 の組を含む案でも、保存の文が「M01 定常週販型」だった
    rows = m02_example_rows(only={EC}, over={EC: {"visits_per_week": "500", "scope": "all_via_trial"}})
    pv = A.preview_m01(ws, "C01", "R", rows, METHOD)
    assert pv.ok, pv.message
    sv = A.save_m01(ws, "C01", "R", rows, METHOD, pv.data["token"])
    assert sv.ok and f"（{C.demand_method(ws, sv.data['id'])['label']}。需要 4,043 lot）" in sv.message
    assert C.M02_LABEL in sv.message
    pv = A.preview_m01(ws, "C01", "A", example_rows(), METHOD)
    sv = A.save_m01(ws, "C01", "A", example_rows(), METHOD, pv.data["token"])
    assert f"（{C.M01_LABEL}。需要 4,056 lot）" in sv.message                    # M01 だけの案は前のまま


def test_m01_only_case_from_a_m02_case_removes_the_old_inputs(ws):
    e, _pv = _make(ws, rows=m02_example_rows(), name="E")
    a, _pv = _make(ws, parent=e, name="A M01", rows=example_rows())
    assert not os.path.exists(os.path.join(C.case_dir(ws, a), "model", C.METHOD_INPUTS))
    assert hashlib.sha256(_demand(ws, a)).hexdigest() == SHA
    assert C.demand_method(ws, a)["method_id"] == "M01"


# ── 4：率だけの変更の追跡（道具の写しで） ──────────────────────────────────────────────────────────────
def _pair(tmp_path, t_a, t_b, v="1200"):
    """two models whose only difference is the trial rate of SG_EC (V 1200, B 0.5, U 1.2): 3 -> 3.6 -> 4 lot"""
    out = {}
    for n, t in (("a", t_a), ("b", t_b)):
        d = _model(tmp_path, n)
        rows = [_inputs_row(*EC, visits_per_week=v, trial_rate=t, purchase_rate_after_trial="0.5",
                            units_per_purchase_visit="1.2")]
        _art(d, {EC}, inputs=rows)
        log, _o = _gen(d, str(d))
        out[n] = (d, log)
    return out


def _cmp(p, out):
    (da, _la), (db, _lb) = p["a"], p["b"]
    return CM.compare(str(da / "plan_measure_log.csv"), str(db / "plan_measure_log.csv"), str(da / ML.TRACE_FILE),
                      str(db / ML.TRACE_FILE), str(out), str(da / ML.METHOD_INPUT_FILE), str(db / ML.METHOD_INPUT_FILE))


def test_rate_only_change_is_traced_to_the_method_input_row(tmp_path):
    p = _pair(tmp_path, "0.10", "0.12")
    r = _cmp(p, tmp_path / "out")
    assert r["method_changed"] == 1 and r["method_affects_quantity"] == 1 and r["changed"] == 0
    md = list(csv.DictReader(open(tmp_path / "out" / CM.METHOD_DIFF_FILE, encoding="utf-8")))
    assert [(x["input_id"], x["column"], x["value_a"], x["value_b"]) for x in md if x["change"] == "changed"] == \
        [("M02:COS_Serum:SG_EC", "trial_rate", "0.10", "0.12")]
    at = list(csv.DictReader(open(tmp_path / "out" / "demand_attribution.csv", encoding="utf-8")))
    w = [x for x in at if x["week"] == "2027-W20"][0]                          # a steady week (after the ramp)
    assert (w["qty_a"], w["qty_b"]) == ("3", "4") and w["cause_rows"] == "M02:COS_Serum:SG_EC"
    assert w["cause_note"] == "M02:COS_Serum:SG_EC の 試用率 0.10 → 0.12 により、この週は 3 → 4"
    assert "M02:COS_Serum:SG_EC@v1" in w["rows_a"]


def test_number_spelling_is_not_a_change(tmp_path):
    p = _pair(tmp_path, "0.10", "0.1")
    r = _cmp(p, tmp_path / "out")
    assert r["method_changed"] == 0 and r["attribution_rows"] == 0


def test_compare_without_method_inputs_is_unchanged(tmp_path):
    da, db = _model(tmp_path, "a"), _model(tmp_path, "b")
    for d in (da, db):
        B.write_log(d / "plan_measure_log.csv", B.cosmetics_log_rows())
        _gen(d, str(d))
    r = CM.compare(str(da / "plan_measure_log.csv"), str(db / "plan_measure_log.csv"), str(da / ML.TRACE_FILE),
                   str(db / ML.TRACE_FILE), str(tmp_path / "out"))
    assert not [k for k in r if k.startswith("method")]
    assert sorted(os.listdir(tmp_path / "out")) == ["demand_attribution.csv", "measure_log_diff.csv"]


def _summary_case(ws, cid, rows):
    d = os.path.join(ws, cid, "model")
    os.makedirs(d)
    open(os.path.join(ws, cid, C.CASE_FILE), "w").close()
    if rows is not None:
        write_inputs(os.path.join(d, C.METHOD_INPUTS), rows)


def test_summary_lists_a_rate_only_change(tmp_path):
    # 大杉さんの Windows 確認で発見：試用率だけを変えた 2 案で、要点の「違い」が「入力の違いなし」だった
    ws = str(tmp_path)
    _summary_case(ws, "C04", [_inputs_row(*EC, 3, visits_per_week="1200", trial_rate="0.10")])
    _summary_case(ws, "C05", [_inputs_row(*EC, 3, visits_per_week="1200", trial_rate="0.12")])
    _summary_case(ws, "C06", [_inputs_row(*EC, 3, visits_per_week="1200", trial_rate="0.1")])
    _summary_case(ws, "C07", [_inputs_row(*EC, 3, visits_per_week="1200", trial_rate="0.10", trial_nature="観測",
                                          scope="all_via_trial")])
    _summary_case(ws, "C08", None)
    assert V.method_input_diffs(ws, "C04", "C05") == [
        "方式の入力 M02:COS_Serum:SG_EC の試用実施率（基準 0.10、相手 0.12）"]
    assert V.method_input_diffs(ws, "C04", "C06") == []                     # 0.10 と 0.1 は同じ値
    assert V.method_input_diffs(ws, "C04", "C07") == [
        "方式の入力 M02:COS_Serum:SG_EC の試用実施率の値の性質（基準 仮定、相手 観測）",
        "方式の入力 M02:COS_Serum:SG_EC の範囲（基準 試用経由の部分評価、相手 すべて試用経由）"]
    assert V.method_input_diffs(ws, "C08", "C04") == ["方式の入力 M02:COS_Serum:SG_EC（基準 なし、相手 あり）"]
    assert V.method_input_diffs(ws, "C08", "C08") == []


def test_trace_and_inputs_must_agree(tmp_path):
    p = _pair(tmp_path, "0.10", "0.12")
    (da, _la), (db, _lb) = p["a"], p["b"]
    raw = open(db / ML.METHOD_INPUT_FILE, encoding="utf-8").read().replace("観測", "推計", 1)
    open(db / ML.METHOD_INPUT_FILE, "w", encoding="utf-8", newline="").write(raw)
    with pytest.raises(CM.MeasureCompareError) as e:
        _cmp(p, tmp_path / "out")
    assert "方式の入力とトレースの食い違い" in str(e.value)
    with pytest.raises(CM.MeasureCompareError):                                # the inputs not passed at all
        CM.compare(str(da / "plan_measure_log.csv"), str(db / "plan_measure_log.csv"), str(da / ML.TRACE_FILE),
                   str(db / ML.TRACE_FILE), str(tmp_path / "out2"))


# ── 5・5b(i)：重複防止と、M02 の組に載せられる層 ──────────────────────────────────────────────────────
@pytest.mark.parametrize("log_over, extra, inputs, msg", [
    ({}, [{"measure_id": "S9", "version": "v1", "p_type": "promotion", "measure_kind": "steady_level", "sku_id": EC[0],
           "region": EC[1], "start_week": "2027-W30", "param_1": "5", "evidence_class": "assumption"}], None,
     "steady_level（定常量の差し替え）は置けません"),
    ({"M02_LAUNCH": {"param_1": "3"}}, [], None, "基本数量の元が 2 つ"),
    ({}, [], [_inputs_row("COS_Cream", "TH_Distributor", 3), _inputs_row(*EC, 3)], "の channel_launch が"),
    ({}, [], [_inputs_row(*EC, 3), _inputs_row(*EC, 3, input_id="X2")], "2 行あります"),
])
def test_duplicate_prevention(tmp_path, log_over, extra, inputs, msg):
    d = _model(tmp_path)
    if "の channel_launch が" in msg:                                     # TH_Distributor has no channel_launch
        rows = [r for r in B.cosmetics_log_rows() if r["region"] != "TH_Distributor" or r["sku_id"] != "COS_Cream"]
        for r in rows:
            if (r["sku_id"], r["region"]) == EC and r["measure_kind"] == "channel_launch":
                r["param_1"] = ""
        B.write_log(d / "plan_measure_log.csv", rows)
        write_inputs(d / ML.METHOD_INPUT_FILE, inputs)
    else:
        _art(d, {EC}, log_over=log_over, inputs=inputs, extra_log=extra)
    with pytest.raises(ML.MeasureLogError) as e:
        _gen(d, str(tmp_path / "g"))
    assert msg in str(e.value)


def test_blank_launch_quantity_only_with_a_method_input(tmp_path):
    d = _model(tmp_path)
    _art(d, {EC}, log_over={"M01_LAUNCH": {"param_1": ""}})                  # SG_Store has no method input
    with pytest.raises(ML.MeasureLogError) as e:
        _gen(d, str(tmp_path / "g"))
    assert "空欄" in str(e.value) and "M01_LAUNCH" in str(e.value)


def test_inputs_without_a_measure_log_stop(ws):
    open(os.path.join(C.case_dir(ws, "C01"), "model", C.METHOD_INPUTS), "w").write("x\n")
    with pytest.raises(C.CaseError) as e:
        C.demand_source(ws, "C01")
    assert "方式の入力" in str(e.value) and "施策の記録" in str(e.value)


def test_layers_on_a_m02_pair_and_the_shift_trace(tmp_path):
    """ramp, promotion, rebound and channel_shift sit on a M02 pair. 5b(i): SG_EC is M02 and the source of a shift to
    SG_Store (M01): its weeks keep pre_round (Decimal), rounded (before the shift) and quantity (after it). And a M02
    destination (SG_Store) is carried into the source's b_rows (base), so the M01 source goes back to the M02 input."""
    promo = [{"measure_id": "P1", "version": "v1", "p_type": "promotion", "measure_kind": "promo_uplift", "sku_id": EC[0],
              "region": EC[1], "start_week": "2027-W30", "end_week": "2027-W31", "param_1": "1.5",
              "evidence_class": "assumption"},
             {"measure_id": "P1R", "version": "v1", "p_type": "promotion", "measure_kind": "promo_rebound",
              "sku_id": EC[0], "region": EC[1], "start_week": "2027-W32", "param_1": "1", "param_2": "0.5",
              "evidence_class": "assumption"},
             {"measure_id": "SH", "version": "v1", "p_type": "place", "measure_kind": "channel_shift",
              "sku_id": STORE[0], "region": STORE[1], "param_1": "0.25", "param_2": EC[1],
              "evidence_class": "assumption"}]
    d = _model(tmp_path)
    _art(d, {EC}, inputs=[_inputs_row(*EC, visits_per_week="500", trial_rate="0.2", purchase_rate_after_trial="0.5",
                                      units_per_purchase_visit="1.2")], extra_log=promo)    # 2.5 lot
    log, _o = _gen(d, str(tmp_path / "g"))
    ec = {t["week"]: t for t in log["trace"]["COS_Serum:SG_EC"]}
    w = ec["2027-W20"]                    # steady: 2.5 -> 3, then SG_Store (4 lot) takes round(0.25 x 4) = 1
    assert (w["pre_round"], w["rounded"], w["quantity"]) == ("2.500", 3, 2) and w["shift"][0]["T"] == 1
    assert ec["2027-W30"]["pre_round"] == "3.7500" and ec["2027-W30"]["promo"]["measure_id"] == "P1"
    assert ec["2027-W32"]["rebound"]["measure_id"] == "P1R"
    rnd = log["method_base"]["COS_Serum:SG_EC"]["rounding"]
    assert rnd["large"] and rnd["max_steady_relative_gap"] == "0.2"            # 0.5 / 2.5 = 20 % >= 10 %
    # the destination as M02: SG_Store M02 (4 lot), SG_EC M01 -> SG_EC's shift depends on M02:COS_Serum:SG_Store
    d2 = _model(tmp_path, "m2")
    _art(d2, {STORE}, extra_log=promo[2:])
    log2, _o = _gen(d2, str(tmp_path / "g2"))
    ec2 = [t for t in log2["trace"]["COS_Serum:SG_EC"] if t["week"] == "2027-W20"][0]
    assert ec2["shift"][0]["b_rows"]["base"]["input_id"] == "M02:COS_Serum:SG_Store"
    assert "M02:COS_Serum:SG_Store@v1" in CM.week_rows(ec2)


def test_shift_attribution_goes_back_to_the_m02_destination(tmp_path):
    """5b(i): only SG_Store's (M02, the destination) trial rate differs: SG_EC (M01, the source) changes through the
    moved quantity, and its cause is the method input row of SG_Store."""
    shift = [{"measure_id": "SH", "version": "v1", "p_type": "place", "measure_kind": "channel_shift",
              "sku_id": STORE[0], "region": STORE[1], "param_1": "0.5", "param_2": EC[1], "evidence_class": "assumption"}]
    ds = []
    for n, t in (("a", "0.2"), ("b", "0.3")):
        d = _model(tmp_path, n)
        _art(d, {STORE}, inputs=[_inputs_row(*STORE, visits_per_week="800", trial_rate=t, purchase_rate_after_trial="0.5",
                                             units_per_purchase_visit="1.2")], extra_log=shift)
        _gen(d, str(d))
        ds.append(d)
    CM.compare(*(str(d / "plan_measure_log.csv") for d in ds), *(str(d / ML.TRACE_FILE) for d in ds),
               str(tmp_path / "out"), *(str(d / ML.METHOD_INPUT_FILE) for d in ds))
    at = list(csv.DictReader(open(tmp_path / "out" / "demand_attribution.csv", encoding="utf-8")))
    ec = [x for x in at if (x["sku_id"], x["region"]) == EC and x["week"] == "2027-W20"][0]
    assert ec["cause_rows"] == "M02:COS_Serum:SG_Store" and "試用率 0.2 → 0.3" in ec["cause_note"]


# ── 6：入力の検査 ─────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("over, msg", [
    ({"trial_rate": ""}, "空欄"), ({"visits_per_week": "x"}, "数値ではありません"), ({"trial_rate": "1.2"}, "0 以上 1 以下"),
    ({"purchase_rate_after_trial": "-0.1"}, "0 以上"), ({"units_per_purchase_visit": "-1"}, "0 以上"),
    ({"evidence_class": "rumor"}, "evidence_class"), ({"method_id": "M03"}, "method_id"),
    ({"count_basis": "people"}, "count_basis"), ({"base_meaning": "promo_time"}, "base_meaning"),
    ({"scope": ""}, "scope"), ({"trial_nature": "たぶん"}, "trial_nature"), ({"region": "SG_Mall"}, "計画の木"),
])
def test_input_checks_of_the_method_inputs(tmp_path, over, msg):
    d = _model(tmp_path)
    _art(d, {EC}, inputs=[_inputs_row(*EC, 3, **over)])
    with pytest.raises(ML.MeasureLogError) as e:
        _gen(d, str(tmp_path / "g"))
    assert msg in str(e.value)


def test_zero_passes(tmp_path):
    d = _model(tmp_path)
    _art(d, {EC}, inputs=[_inputs_row(*EC, 3, trial_rate="0")])
    log, _o = _gen(d, str(tmp_path / "g"))
    assert log["totals_by_key"]["COS_Serum:SG_EC"] == 0


@pytest.mark.parametrize("cfg, msg", [
    (None, "がありません"), ("warmup_lt,17\n", "cpu_size がありません"), ("cpu_size,\n", "正の整数ではありません"),
    ("cpu_size,0\n", "正の整数ではありません"), ("cpu_size,24.0\n", "正の整数ではありません"),
])
def test_cpu_size_is_required_for_m02(tmp_path, cfg, msg):
    d = _model(tmp_path)
    _art(d, {EC})
    p = d / "planning_config.csv"
    if cfg is None:
        os.remove(p)
    else:
        p.write_text("key,value\n" + cfg, encoding="utf-8")
    with pytest.raises(ML.MeasureLogError) as e:
        _gen(d, str(tmp_path / "g"))
    assert msg in str(e.value)


@pytest.mark.parametrize("over, want", [
    ({EC: {"scope": ""}}, "範囲が選ばれていません"),
    ({EC: {"note": ""}}, "根拠の一言が空です"),
    ({EC: {"trial_nature": ""}}, "値の性質が選ばれていません"),
    ({EC: {"trial_rate": ""}}, "M02 の値が未入力です"),
    ({EC: {"steady": "3"}}, "基本数量の元が 2 つ"),
    ({EC: {"method": "M09"}}, "未知の方式"),
    ({EC: {"trial_rate": "2"}}, "0 以上 1 以下"),
])
def test_input_checks_of_the_table(ws, over, want):
    pv = A.preview_m01(ws, "C01", "X", m02_example_rows(only={EC}, over=over), METHOD)
    assert not pv.ok and want in pv.message, pv.message
    assert C.case_ids(ws) == ["C01"]


# ── 5b(ii)・7：仮定の帯、丸め差と範囲の表示 ─────────────────────────────────────────────────────────────
def test_assumption_band_judges_the_natures_on_both_sides(ws):
    a, _pv = _make(ws, rows=m02_example_rows(only={EC}), name="A")
    b, _pv = _make(ws, parent=a, name="B", rows=m02_example_rows(only={EC}, over={EC: {"trial_rate": "0.25"}}))
    for cid in (a, b):          # the source kind is primary everywhere; only the trial rate's nature is 仮定 (in A)
        p = os.path.join(C.case_dir(ws, cid), "model", C.MEASURE_LOG)
        t = open(p, encoding="utf-8").read().replace("assumption", "primary")
        open(p, "w", encoding="utf-8", newline="").write(t)
        mp = os.path.join(C.case_dir(ws, cid), "model", C.METHOD_INPUTS)
        t = open(mp, encoding="utf-8").read().replace("assumption", "primary")
        if cid == b:
            t = t.replace("仮定", "観測")
        open(mp, "w", encoding="utf-8", newline="").write(t)
        C.regenerate_demand(ws, cid)
    out = V.compare_dir(ws, a, b)
    os.makedirs(out, exist_ok=True)
    rec = R._compare_measure_logs(ws, a, b, out)
    assert rec["measure_log_compare"]["files"][-1] == CM.METHOD_DIFF_FILE
    av = V.demand_assumption_view(ws, a, b, rec, None)
    assert av["available"], av
    assert "根拠が仮定（assumption）の行 1 行" in av["band"] and V.METHOD_BAND_NOTE in av["band"]
    assert any(V.PARTIAL_EVAL in n for n in av["method_notes"])
    w = [r for r in av["attribution"].to_dict("records") if r["week"] == "2027-W20" and r["region"] == "SG_EC"][0]
    cr = V.cause_rows(av, "COS_Serum", "SG_EC", "2027-W20")
    assert cr["rows"][0]["kind"] == V.METHOD_KIND and "試用実施率 0.2 → 0.25" in cr["rows"][0]["param_1"]
    assert w["cause_rows"] == "M02:COS_Serum:SG_EC"
    assert any(r["measure_kind"] == V.METHOD_KIND for r in V.log_diff_rows(av))


def test_rounding_and_scope_are_shown(ws):
    over = {EC: {"visits_per_week": "500", "scope": "all_via_trial"}}                        # 2.5 lot -> 3
    pv = A.preview_m01(ws, "C01", "R", m02_example_rows(only={EC}, over=over), METHOD)
    assert pv.ok, pv.message
    assert V.ROUNDING_LARGE in pv.message and "丸め前 2.5 lot" in pv.message
    assert C.SCOPE_LABELS["all_via_trial"] in pv.message
    a, _pv = _make(ws, name="A")
    r, _pv = _make(ws, parent=a, name="R", rows=m02_example_rows(only={EC}, over=over))
    d = V.case_inputs(ws, r)
    lines = "\n".join(V.demand_method_lines(d["demand_method"], d["method_base"]))
    assert C.M02_HEADING in lines and V.ROUNDING_LARGE in lines and "相対差 20.0%" in lines
    notes = V.method_notes(ws, a, r)
    assert any(V.ROUNDING_HOLD in n for n in notes) and any(V.ROUTE_CHECK in n for n in notes)


# ── 5b(iii)・(iv)：確認印と実行の段 ────────────────────────────────────────────────────────────────
def _touch_inputs(ws, cid, old="観測", new="推計"):
    p = os.path.join(C.case_dir(ws, cid), "model", C.METHOD_INPUTS)
    t = open(p, encoding="utf-8").read()
    open(p, "w", encoding="utf-8", newline="").write(t.replace(old, new, 1))


def test_d3_d4_tokens_include_the_method_inputs(ws):
    e, _pv = _make(ws, rows=m02_example_rows(only={EC}), name="E")
    ch = {"LAUNCH:COS_Serum:SG_Store": {"start_week": "2027-W20"}, "RAMP:COS_Serum:SG_Store": {"start_week": "2027-W20"}}
    pv = A.preview_measure_change(ws, e, ch)
    assert pv.ok, pv.message
    _touch_inputs(ws, e)
    assert not A.save_measure_change(ws, e, ch, pv.data["token"]).ok
    _touch_inputs(ws, e, "推計", "観測")
    r = A.promo_add_rows(ws, e, "COS_Serum", "SG_EC", {"start_week": "2027-W30", "end_week": "2027-W33",
                                                         "ratio": "1.5"}, False)
    assert r.ok, r.message
    op = {"add": r.data["rows"]}
    pv = A.preview_measure_rows(ws, e, op)
    assert pv.ok, pv.message
    cfg = os.path.join(C.case_dir(ws, e), "model", "planning_config.csv")
    old = open(cfg, "rb").read()
    open(cfg, "ab").write(b"\n")                                  # planning_config.csv (cpu_size) is in the token too
    assert not A.save_measure_rows(ws, e, op, pv.data["token"]).ok
    open(cfg, "wb").write(old)
    assert A.save_measure_rows(ws, e, op, pv.data["token"]).ok      # the promotion sits on the M02 pair


def test_run_stage_rejects_an_old_trace(ws):
    e, _pv = _make(ws, rows=m02_example_rows(only={EC}), name="E")
    mdir = os.path.join(C.case_dir(ws, e), "model")
    ctx = {"model": mdir, "ws": {"dir": ws}, "cid": e}
    assert R._stage_demand_measure(ctx)["source"] == C.SRC_MEASURE_LOG
    _touch_inputs(ws, e)                                  # a nature only: the demand is the same, the trace is old
    with pytest.raises(R.StageStop) as x:
        R._stage_demand_measure(ctx)
    assert "method_inputs_sha256" in str(x.value) and "古い根拠" in str(x.value)


# ── 8：不変・失敗時の戻し・一括配置 ───────────────────────────────────────────────────────────────────
def test_confirmation_and_stale_inputs(ws):
    before = _tree(ws)
    rows = m02_example_rows(only={EC})
    pv = A.preview_m01(ws, "C01", "A", rows, METHOD)
    assert pv.ok and _tree(ws) == before
    tok = pv.data["token"]
    for col, v in (("trial_rate", "0.21"), ("visits_per_week", "601"), ("scope", "all_via_trial"), ("method", "M01"),
                   ("trial_nature", "観測")):
        changed = m02_example_rows(only={EC}, over={EC: {col: v}})
        assert A.save_m01(ws, "C01", "A", changed, METHOD, tok).message == A.M01_STALE, col
    assert C.case_ids(ws) == ["C01"]


def _entry_plan_parent(ws, tmp_path):
    from tools import gen_demand_from_entry_plan as EP
    p = tmp_path / "market_entry_plan.csv"
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(EP.REQUIRED_COLS)
        for s, g, wk, steady in B.COS_KEYS:
            w.writerow([s, g, wk, steady, 13, "0.5", "", "", "", NOTE])
    x = C.copy_case(ws, "C01", "投入表")
    C.set_entry_plan(ws, x, str(p))
    return x


def test_from_three_parent_kinds(ws, tmp_path):
    ep = _entry_plan_parent(ws, tmp_path)
    ml, _pv = _make(ws, name="記録")
    for parent in ("C01", ep, ml):
        e, _pv = _make(ws, parent=parent, name=f"M02 from {parent}", rows=m02_example_rows())
        assert hashlib.sha256(_demand(ws, e)).hexdigest() == SHA, parent
        assert C.demand_source(ws, e) == C.SRC_MEASURE_LOG
    assert C.demand_source(ws, ep) == C.SRC_ENTRY_PLAN                           # the parents are not changed


def test_failure_rolls_back_the_placement(ws, monkeypatch):
    e, _pv = _make(ws, rows=m02_example_rows(only={EC}), name="E")
    snap = _tree(os.path.join(ws, e))
    real = C._gen_measure

    def boom(*a, **k):
        raise C.CaseError("止めた（テスト）")
    monkeypatch.setattr(C, "_gen_measure", boom)
    tmp = os.path.join(ws, "..", "log.csv")
    shutil.copy(os.path.join(C.case_dir(ws, e), "model", C.MEASURE_LOG), tmp)
    with pytest.raises(C.CaseError):
        C.set_measure_log(ws, e, tmp, remove_method_inputs=True)
    assert _tree(os.path.join(ws, e)) == snap                                    # the method inputs are back
    monkeypatch.setattr(C, "_gen_measure", real)
    before = _tree(ws)

    def bad_write(*a, **k):
        raise OSError("書けない（テスト）")
    pv = A.preview_m01(ws, "C01", "X", m02_example_rows(only={EC}), METHOD)
    assert pv.ok, pv.message
    monkeypatch.setattr(C, "_write_inputs_file", bad_write)
    assert not A.save_m01(ws, "C01", "X", m02_example_rows(only={EC}), METHOD, pv.data["token"]).ok
    assert _tree(ws) == before and not [n for n in os.listdir(ws) if n.startswith(C._STAGE_PREFIX)]


def test_restore_entry_plan_takes_the_inputs_out(ws, tmp_path):
    ep = _entry_plan_parent(ws, tmp_path)
    x = C.copy_case(ws, ep, "切り替え")
    d = tmp_path / "u"
    os.makedirs(d)
    rows = B.cosmetics_log_rows()
    for r in rows:
        if (r["sku_id"], r["region"]) == EC and r["measure_kind"] == "channel_launch":
            r["param_1"] = ""
    B.write_log(d / "log.csv", rows)
    write_inputs(d / "in.csv", [_inputs_row(*EC, 3)])
    C.set_measure_log(ws, x, str(d / "log.csv"), method_inputs=str(d / "in.csv"))   # from an entry plan, in one step
    mdir = os.path.join(C.case_dir(ws, x), "model")
    assert os.path.exists(os.path.join(mdir, C.METHOD_INPUTS)) and not os.path.exists(os.path.join(mdir, C.ENTRY_PLAN))
    C.restore_entry_plan(ws, x)
    assert not os.path.exists(os.path.join(mdir, C.METHOD_INPUTS)) and C.demand_source(ws, x) == C.SRC_ENTRY_PLAN


def test_dialog_has_the_method_and_m02_cells(ws):
    a, _pv = _make(ws, rows=m02_example_rows(only={EC}), name="A")
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr.select(a)
        scr._dlg_m01()
        h = scr._m01_dialog
        h["parent"].set(a)
        h["fill"]()
        assert h["m02_cells"][EC]["method"].get() == "M02" and h["m02_cells"][STORE]["method"].get() == "M01"
        assert h["m02_cells"][EC]["visits_per_week"].get() == "600"
        assert h["m02_cells"][EC]["scope"].get() == C.SCOPE_LABELS["trial_route_only"]
        assert h["cells"][STORE]["steady"].get() == "4"                       # the M01 cells start from A's record
        h["name"].insert(0, "B")
        h["m02_cells"][EC]["trial_rate"].delete(0, "end")
        h["m02_cells"][EC]["trial_rate"].insert(0, "0.3")
        for k, w in h["method"].items():
            w.insert(0, METHOD[k])
        pv = h["preview_fn"]()
        assert pv.ok, pv.message
        assert C.M02_HEADING in pv.message and "丸め前 4.5 lot" in pv.message
        assert h["save_fn"]().ok
        b = scr.selected
        root.update()
        assert C.M02_HEADING in scr.inputs.get("1.0", "end")
        rows = list(csv.DictReader(open(os.path.join(C.case_dir(ws, b), "model", C.METHOD_INPUTS), encoding="utf-8")))
        assert rows[0]["trial_rate"] == "0.3" and rows[0]["scope"] == "trial_route_only"
        scr.destroy()
    finally:
        root.destroy()


# ── 遅い：実行して並べる（受入 1 の計画の一致、3・4 の帰属と D2b） ──────────────────────────────────────
def test_round_trip_m01_m02(ws):
    a, _pv = _make(ws, name="A M01")
    e, _pv = _make(ws, parent=a, name="E M02 等価", rows=m02_example_rows())
    b, _pv = _make(ws, parent=a, name="B EC M02", rows=m02_example_rows(only={EC}, over={EC: {"trial_rate": "0.3"}}))
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        for c in (a, e, b):
            scr.select(c)
            assert scr.do_run().ok
            scr.wait_idle()
            assert C.status(ws, c)["state"] == C.ST_DONE, c
        for base, alt in ((a, e), (a, b)):
            scr.select(base)
            scr._set_role("base")
            scr.select(alt)
            scr._set_role("alt")
            assert scr.do_compare().ok
            scr.wait_idle()
        root.update()
        cr = scr._show_causes("COS_Serum", "SG_EC", "2027-W20")                 # D2b
        assert "M02:COS_Serum:SG_EC" in cr["message"] and "により、この週は 3 → 5" in cr["message"]
        assert cr["rows"][-1]["kind"] == V.METHOD_KIND
        assert any(V.PARTIAL_EVAL in n for n in V.notes(ws, a, b))
        scr.destroy()
    finally:
        root.destroy()
    ra, re_ = (C.read_case(ws, c)["run"]["summary"] for c in (a, e))
    assert ra == re_                                                           # 1: the same plan
    import pandas as pd
    m = pd.read_csv(os.path.join(ws, "compare", f"{a}__{e}", V.TRACE_FILE))
    assert m["p0_diff"].abs().sum() == 0
    at = pd.read_csv(os.path.join(ws, "compare", f"{a}__{b}", "demand_attribution.csv"), dtype=str,
                     keep_default_na=False)
    assert len(at) > 0 and set(at["sku_id"] + ":" + at["region"]) == {"COS_Serum:SG_EC"}
    assert all("M02:COS_Serum:SG_EC" in c for c in at["cause_rows"])
