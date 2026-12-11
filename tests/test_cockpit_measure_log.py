# -*- coding: utf-8 -*-
"""需要計画 段 D1：コックピットの案が、施策の記録（plan_measure_log.csv）を持てる
（RequestLetter_DemandPlanning_StepD1_CasesWithMeasureLog §3 の 1〜8）。

速いテストは、実行の段を差し替える（需要の段だけは本物）。化粧品の写しで計画まで回す通しは
test_cosmetics_measure_log_cases_end_to_end（遅い：計画を 5 回）。"""
import csv
import json
import os
import shutil

import pandas as pd
import pytest

from wom.cockpit import cases as C
from wom.cockpit import case_runner as R
from wom.cockpit import compare_view_model as V

from test_cockpit_cases import _model, PLAN
import test_demand_measure_log as B
import test_demand_step_c as SC
import test_demand_step_c2 as SC2

COS = B.COS
STORE4 = ("M01_LAUNCH", "M01_RAMP", "M04_LAUNCH", "M04_RAMP")      # SG_Store x 2 products


def _bytes(p):
    with open(p, "rb") as f:
        return f.read()


def _log(tmp_path, name, rows):
    p = tmp_path / f"{name}.csv"
    B.write_log(str(p), rows)
    return str(p)


def _stub_run(order=None):
    """Every stage but demand is replaced (the demand stage is the real one)."""
    def make(name):
        def f(ctx):
            if order is not None:
                order.append(name)
            if name == "check":
                ctx["summary"] = {"P0_report": 1.0}
            return {}
        return f
    return {n: make(n) for n in R.STAGE_FUNCS if n != "demand"}


@pytest.fixture
def cos_ws(tmp_path):
    w = str(tmp_path / "ws")
    C.create_workspace(w, COS, max_age_weeks=52)
    return w


@pytest.fixture
def cos_log(tmp_path):
    return _log(tmp_path, "cos16", B.cosmetics_log_rows())


def _store_changes(week="2027-W27"):
    return {m: {"start_week": week} for m in STORE4}


# ── 1：記録に切り替えると、需要 CSV が元とバイトで同じ ───────────────────────────
def test_switch_to_the_measure_log_reproduces_the_demand_byte_for_byte(cos_ws, cos_log):
    assert C.demand_source(cos_ws, "C01") == C.SRC_DEMAND_ONLY
    r = C.set_measure_log(cos_ws, "C01", cos_log)
    m = os.path.join(cos_ws, "C01", "model")
    assert _bytes(os.path.join(m, C.DEMAND)) == _bytes(os.path.join(COS, C.DEMAND))
    assert C.demand_source(cos_ws, "C01") == C.SRC_MEASURE_LOG
    assert r == {"total_lots": 4056, "from_source": C.SRC_DEMAND_ONLY, "rows": 16,
                 "kept": [f"inputs/{C.SAVED_DIR}/{C.DEMAND}"]}
    # the trace is in the case model; the case records the change (file, sha256, total lots)
    t = json.load(open(os.path.join(m, C.MEASURE_TRACE), encoding="utf-8"))
    assert t["total_lots"] == 4056 and t["measure_log_sha256"] == C._sha256_file(os.path.join(m, C.MEASURE_LOG))
    ch = C.read_case(cos_ws, "C01")["changes"][-1]
    assert ch["what"] == "measure_log" and ch["total_lots"] == 4056
    assert ch["sha256"] == C._sha256_file(cos_log) and ch["file"] == os.path.abspath(cos_log)
    # the demand of the moment is kept (restorable); the source model is not touched
    assert _bytes(os.path.join(cos_ws, "C01", "inputs", C.SAVED_DIR, C.DEMAND)) == _bytes(os.path.join(COS, C.DEMAND))
    assert not os.path.exists(os.path.join(COS, C.MEASURE_LOG))
    # the run's demand stage accepts it
    rec = R.run_case(cos_ws, "C01", stage_funcs=_stub_run())
    assert rec["state"] == C.ST_DONE, rec["message"]
    assert rec["stages"][0]["info"]["source"] == C.SRC_MEASURE_LOG
    assert rec["stages"][0]["info"]["total_lots"] == 4056
    # the measure log is part of the input hash; the trace is not (derived)
    assert f"model/{C.MEASURE_LOG}" in rec["input_hashes"]
    assert f"model/{C.MEASURE_TRACE}" not in rec["input_hashes"]


def test_switch_from_an_entry_plan_keeps_it_and_restore_puts_it_back(tmp_path):
    src = _model(tmp_path)
    w = str(tmp_path / "ws")
    C.create_workspace(w, src, max_age_weeks=52)
    plan = tmp_path / "plan.csv"
    plan.write_text(PLAN, encoding="utf-8", newline="\n")
    C.set_entry_plan(w, "C01", str(plan))
    m = os.path.join(w, "C01", "model")
    ep_before, dem_before = _bytes(os.path.join(m, C.ENTRY_PLAN)), _bytes(os.path.join(m, C.DEMAND))
    base = {"version": "v1", "sku_id": "PA", "end_week": "", "evidence_class": "assumption", "basis_note": "t"}
    rows = [dict(base, measure_id="X_L", p_type="place", measure_kind="channel_launch", region="X",
                 start_week="2027-W02", param_1="4", param_2=""),
            dict(base, measure_id="X_R", p_type="promotion", measure_kind="launch_ramp", region="X",
                 start_week="2027-W02", param_1="2", param_2="0.5"),
            dict(base, measure_id="Y_L", p_type="place", measure_kind="channel_launch", region="Y",
                 start_week="2027-W03", param_1="2", param_2="")]
    r = C.set_measure_log(w, "C01", _log(tmp_path, "syn", rows))
    assert r["from_source"] == C.SRC_ENTRY_PLAN
    assert not os.path.exists(os.path.join(m, C.ENTRY_PLAN))
    saved = os.path.join(w, "C01", "inputs", C.SAVED_DIR)
    assert _bytes(os.path.join(saved, C.ENTRY_PLAN)) == ep_before
    assert C.demand_source(w, "C01") == C.SRC_MEASURE_LOG
    back = C.restore_entry_plan(w, "C01")
    assert back["to_source"] == C.SRC_ENTRY_PLAN
    assert _bytes(os.path.join(m, C.ENTRY_PLAN)) == ep_before and _bytes(os.path.join(m, C.DEMAND)) == dem_before
    assert not os.path.exists(os.path.join(m, C.MEASURE_LOG)) and not os.path.exists(os.path.join(m, C.MEASURE_TRACE))
    assert not os.path.exists(saved)


def test_a_stopped_switch_puts_every_file_back(cos_ws, tmp_path):
    rows = B.cosmetics_log_rows()
    rows[1]["start_week"] = "2027-W15"                  # launch_ramp != channel_launch: tool B stops
    m = os.path.join(cos_ws, "C01", "model")
    before = _bytes(os.path.join(m, C.DEMAND))
    with pytest.raises(C.CaseError, match="channel_launch"):
        C.set_measure_log(cos_ws, "C01", _log(tmp_path, "bad", rows))
    assert _bytes(os.path.join(m, C.DEMAND)) == before
    assert not os.path.exists(os.path.join(m, C.MEASURE_LOG)) and not os.path.exists(os.path.join(m, C.MEASURE_TRACE))
    assert not os.path.exists(os.path.join(cos_ws, "C01", "inputs", C.SAVED_DIR))
    assert C.demand_source(cos_ws, "C01") == C.SRC_DEMAND_ONLY


# ── 2：両方を持つ案・需要を直接書き換えた案・需要 CSV だけの案 ─────────────────
def test_a_case_with_both_sources_stops(cos_ws, cos_log, tmp_path):
    C.set_measure_log(cos_ws, "C01", cos_log)
    with open(os.path.join(cos_ws, "C01", "model", C.ENTRY_PLAN), "w", encoding="utf-8", newline="\n") as f:
        f.write(PLAN.splitlines()[0] + "\nCOS_Serum,SG_EC,2027-W01,3,13,0.5,,,,\n")
    with pytest.raises(C.CaseError, match="両方"):
        C.demand_source(cos_ws, "C01")
    with pytest.raises(C.CaseError, match="両方"):
        C.set_measure_values(cos_ws, "C01", _store_changes())
    rec = R.run_case(cos_ws, "C01", stage_funcs=_stub_run())
    assert rec["state"] == C.ST_STOPPED and "両方" in rec["message"] and rec["stages"][-1]["stage"] == "demand"
    assert V.case_inputs(cos_ws, "C01")["demand_source"] == "both"      # the view does not fail


def test_a_hand_edited_demand_of_a_measure_log_case_stops_at_the_demand_stage(cos_ws, cos_log):
    C.set_measure_log(cos_ws, "C01", cos_log)
    p = os.path.join(cos_ws, "C01", "model", C.DEMAND)
    open(p, "a", encoding="utf-8").write("COS_Serum,SG_EC,2029-W52,1\n")
    order = []
    rec = R.run_case(cos_ws, "C01", stage_funcs=_stub_run(order))
    assert rec["state"] == C.ST_STOPPED and "道具 B で作った需要と違います" in rec["message"]
    assert order == []                                   # no later stage ran


def test_a_stale_trace_stops_at_the_demand_stage(cos_ws, cos_log):
    C.set_measure_log(cos_ws, "C01", cos_log)
    os.remove(os.path.join(cos_ws, "C01", "model", C.MEASURE_TRACE))
    rec = R.run_case(cos_ws, "C01", stage_funcs=_stub_run())
    assert rec["state"] == C.ST_STOPPED and "トレース" in rec["message"]
    C.regenerate_demand(cos_ws, "C01")
    assert R.run_case(cos_ws, "C01", stage_funcs=_stub_run())["state"] == C.ST_DONE


def test_a_demand_only_case_runs_as_before(cos_ws):
    m = os.path.join(cos_ws, "C01", "model")
    before = _bytes(os.path.join(m, C.DEMAND))
    ctx = {"model": m, "ws": C.open_workspace(cos_ws), "cid": "C01"}
    assert R._stage_demand(ctx) == {"note": "投入の表なし：モデルの需要をそのまま使う"}
    rec = R.run_case(cos_ws, "C01", stage_funcs=_stub_run())
    assert rec["state"] == C.ST_DONE
    assert rec["stages"][0]["info"] == {"note": "投入の表なし：モデルの需要をそのまま使う"}
    assert _bytes(os.path.join(m, C.DEMAND)) == before
    assert set(rec["input_hashes"]) == {os.path.relpath(os.path.join(r, f), os.path.join(cos_ws, "C01"))
                                        .replace("\\", "/") for r, _d, fs in os.walk(m) for f in fs} | {"(policy)"}
    with pytest.raises(C.CaseError, match="施策の記録"):         # nothing to change, nothing written
        C.set_measure_values(cos_ws, "C01", _store_changes())
    with pytest.raises(C.CaseError, match="道具 1"):              # as before: tool 1 needs an entry plan
        C.regenerate_demand(cos_ws, "C01")


# ── 施策の値を変える ─────────────────────────────────────────────────────
def test_set_measure_values_changes_the_rows_with_one_new_version(cos_ws, cos_log):
    C.set_measure_log(cos_ws, "C01", cos_log)
    r = C.set_measure_values(cos_ws, "C01", _store_changes())
    assert r["version"] == "v2" and r["total_lots"] == 3965
    assert r["changes"] == {m: {"start_week": ["2027-W14", "2027-W27"]} for m in STORE4}
    _f, rows, p = C.read_measure_log(cos_ws, "C01")
    by = {x["measure_id"]: x for x in rows}
    assert all(by[m]["version"] == "v2" and by[m]["start_week"] == "2027-W27" for m in STORE4)
    assert sum(1 for x in rows if x["version"] == "v1") == 12
    ch = C.read_case(cos_ws, "C01")["changes"][-1]
    assert ch["what"] == "measure_values" and ch["version"] == "v2" and ch["total_lots"] == 3965
    assert ch["sha256"] == C._sha256_file(p)
    # an explicit version
    r = C.set_measure_values(cos_ws, "C01", {"M02_LAUNCH": {"param_1": "4"}}, version="v7")
    assert r["version"] == "v7" and r["from_versions"] == {"M02_LAUNCH": "v1"}


@pytest.mark.parametrize("changes, version, msg", [
    ({"M99": {"start_week": "2027-W27"}}, None, "M99"),
    ({"M01_LAUNCH": {"measure_kind": "steady_level"}}, None, "変えられません"),
    ({"M01_LAUNCH": {"start_week": "2027-W60"}}, None, "存在しない週"),
    ({"M01_LAUNCH": {"start_week": "2027-W27"}}, None, "channel_launch"),            # ramp not moved with it
    ({"M01_LAUNCH": {"param_1": "-1"}}, None, "M01_LAUNCH"),                       # tool B's check
    ({"M01_RAMP": {"param_2": "x"}}, None, "M01_RAMP"),                            # not a number: tool B stops
    ({"M01_LAUNCH": {"param_1": "4"}}, None, "今と同じ"),
    ({"M01_LAUNCH": {"param_1": "5"}}, "v1", "今の版と同じ"),
    ({}, None, "変える施策がありません"),
])
def test_set_measure_values_stops_and_keeps_the_files(cos_ws, cos_log, changes, version, msg):
    C.set_measure_log(cos_ws, "C01", cos_log)
    m = os.path.join(cos_ws, "C01", "model")
    before = {k: _bytes(os.path.join(m, k)) for k in (C.MEASURE_LOG, C.MEASURE_TRACE, C.DEMAND)}
    n = len(C.read_case(cos_ws, "C01")["changes"])
    with pytest.raises(C.CaseError, match=msg):
        C.set_measure_values(cos_ws, "C01", changes, version)
    assert {k: _bytes(os.path.join(m, k)) for k in before} == before
    assert len(C.read_case(cos_ws, "C01")["changes"]) == n


def test_changes_are_refused_while_the_case_runs(cos_ws, cos_log):
    C.set_measure_log(cos_ws, "C01", cos_log)
    case = C.read_case(cos_ws, "C01")
    case["run"] = {"state": C.ST_RUNNING}
    C.write_case(cos_ws, "C01", case)
    for f in (lambda: C.set_measure_values(cos_ws, "C01", _store_changes()),
              lambda: C.set_measure_log(cos_ws, "C01", cos_log),
              lambda: C.restore_entry_plan(cos_ws, "C01")):
        with pytest.raises(C.CaseError, match="実行中"):
            f()


# ── 3：設例（直営店の開始週 2027-W27・v2）の 2 つの表（道具を案の記録に当てる） ─────────────
def test_store_launch_example_tables_from_the_case_files(cos_ws, cos_log, tmp_path):
    from tools import compare_measure_logs as CM
    C.set_measure_log(cos_ws, "C01", cos_log)
    b = C.copy_case(cos_ws, "C01", "直営店 W27")
    C.set_measure_values(cos_ws, b, _store_changes())
    ma, mb = (os.path.join(cos_ws, c, "model") for c in ("C01", b))
    res = CM.compare(os.path.join(ma, C.MEASURE_LOG), os.path.join(mb, C.MEASURE_LOG),
                     os.path.join(ma, C.MEASURE_TRACE), os.path.join(mb, C.MEASURE_TRACE), str(tmp_path / "cmp"))
    _check_store_tables(str(tmp_path / "cmp"), res)


def _check_store_tables(d, res=None):
    diff = pd.read_csv(os.path.join(d, "measure_log_diff.csv"), dtype=str, keep_default_na=False)
    ch = diff[diff["change"] == "changed"]
    assert len(ch) == 8 and (diff["change"] == "same").sum() == 12
    assert set(ch["measure_id"]) == set(STORE4)
    assert sorted(ch["column"].tolist()) == ["start_week"] * 4 + ["version"] * 4
    assert set(ch[ch["column"] == "start_week"]["affects_quantity"]) == {"1"}
    assert set(ch[ch["column"] == "version"]["affects_quantity"]) == {"0"}
    at = pd.read_csv(os.path.join(d, "demand_attribution.csv"), dtype=str, keep_default_na=False)
    at["diff"] = at["diff"].astype(int)
    assert len(at) == 52 and at["diff"].sum() == -91
    assert at.groupby("sku_id")["diff"].sum().to_dict() == {"COS_Cream": -39, "COS_Serum": -52}
    assert set(at["region"]) == {"SG_Store"} and (at["cause_rows"] != "").all()
    assert set(";".join(at["cause_rows"]).split(";")) == set(STORE4)
    if res is not None:
        assert (res["total_a"], res["total_b"], res["total_diff"], res["changed"]) == (4056, 3965, -91, 8)


# ── 4：入力の hash（変える → 入力が変わった、元のファイルと版を戻す → 済み、値だけ戻す v3 → 変わったまま） ─
def test_input_hash_follows_the_measure_log(cos_ws, cos_log, tmp_path):
    C.set_measure_log(cos_ws, "C01", cos_log)
    assert R.run_case(cos_ws, "C01", stage_funcs=_stub_run())["state"] == C.ST_DONE
    original = _bytes(os.path.join(cos_ws, "C01", "model", C.MEASURE_LOG))
    C.set_measure_values(cos_ws, "C01", _store_changes())                       # v2
    st = C.status(cos_ws, "C01")
    assert st["state"] == C.ST_CHANGED and st["changed_files"] == [f"model/{C.DEMAND}", f"model/{C.MEASURE_LOG}"]
    C.set_measure_values(cos_ws, "C01", _store_changes("2027-W14"))             # values back, v3
    assert C.read_measure_log(cos_ws, "C01")[1][0]["version"] == "v3"
    st = C.status(cos_ws, "C01")
    assert st["state"] == C.ST_CHANGED and st["changed_files"] == [f"model/{C.MEASURE_LOG}"]   # demand is the same
    C.set_measure_log(cos_ws, "C01", cos_log)                                   # the original file and versions
    assert _bytes(os.path.join(cos_ws, "C01", "model", C.MEASURE_LOG)) == original
    assert C.status(cos_ws, "C01")["state"] == C.ST_DONE
    # close and open again: same case, same state
    w2 = str(tmp_path / "moved")
    shutil.copytree(cos_ws, w2)
    assert C.status(w2, "C01")["state"] == C.ST_DONE
    assert C.input_hashes(w2, "C01") == C.read_case(cos_ws, "C01")["run"]["input_hashes"]
    assert C.list_cases(w2)[0]["inputs"]["launch_week"]["COS_Serum:SG_Store"] == "2027-W14"


# ── 5：片方だけが施策の記録 → 新しい 2 つの表は出さず、理由を残す ─────────────────────
def test_compare_skips_the_measure_tables_when_one_case_has_no_log(cos_ws, cos_log, monkeypatch):
    from tools import compare_scenarios as CS
    calls = []

    def fake_compare(run_b, run_a, mb, ma, out, **kw):
        calls.append(out)
        open(os.path.join(out, "x.csv"), "w").write("a\n")
        return {"fixed_cost": pd.DataFrame([{"P0_base": 1.0, "P0_alt": 2.0, "delta_P0": 1.0}])}
    monkeypatch.setattr(CS, "compare", fake_compare)
    b = C.copy_case(cos_ws, "C01", "記録")
    C.set_measure_log(cos_ws, b, cos_log)
    for c in ("C01", b):
        assert R.run_case(cos_ws, c, stage_funcs=_stub_run())["state"] == C.ST_DONE
    rec = R.compare_cases(cos_ws, "C01", b)
    out = os.path.join(cos_ws, "compare", f"C01__{b}")
    assert sorted(os.listdir(out)) == ["compare.json", "x.csv"]
    assert rec["measure_log_compare"] is None and "両方の案が施策の記録を持つときだけ" in rec["measure_log_compare_skipped"]
    assert (rec["base_demand_source"], rec["alt_demand_source"]) == (C.SRC_DEMAND_ONLY, C.SRC_MEASURE_LOG)
    assert json.load(open(os.path.join(out, "compare.json"), encoding="utf-8"))["measure_log_compare_skipped"]
    # both with a log: the two tables are added next to the existing outputs
    c3 = C.copy_case(cos_ws, b, "直営店 W27")
    C.set_measure_values(cos_ws, c3, _store_changes())
    assert R.run_case(cos_ws, c3, stage_funcs=_stub_run())["state"] == C.ST_DONE
    rec = R.compare_cases(cos_ws, b, c3)
    out = os.path.join(cos_ws, "compare", f"{b}__{c3}")
    assert sorted(os.listdir(out)) == ["compare.json", "demand_attribution.csv", "measure_log_diff.csv", "x.csv"]
    assert rec["measure_log_compare_skipped"] is None and rec["measure_log_compare"]["total_diff"] == -91
    _check_store_tables(out)
    assert R.compare_status(cos_ws, b, c3) == C.ST_DONE


# ── 6：既存の view model ───────────────────────────────────────────────────
def test_the_view_model_opens_a_measure_log_case(cos_ws, cos_log):
    C.set_measure_log(cos_ws, "C01", cos_log)
    d = V.case_inputs(cos_ws, "C01")
    assert d["entry_plan"] == [] and d["demand_source"] == C.SRC_MEASURE_LOG
    assert "投入の表はありません" in d["demand_source_note"]
    m = V.entry_matrix(cos_ws, "C01")
    assert m["cells"] == {} and "投入の表はありません" in m["demand_source_note"]
    assert V.notes_changed_after_compare(cos_ws, "C01", "C01") == []
    t = V.case_table(cos_ws)
    assert t["rows"][0]["id"] == "C01"
    assert V.case_market_labels(cos_ws, "C01") is not None


# ── コマンド ───────────────────────────────────────────────────────────────
def test_command_line(cos_ws, cos_log, capsys):
    from tools import cockpit_cases as CLI
    assert CLI.main(["set", "--ws", cos_ws, "--case", "C01", "measure-log", "--file", cos_log]) == 0
    args = ["set", "--ws", cos_ws, "--case", "C01", "measure-values"]
    for m in STORE4:
        args += ["--change", f"{m}:start_week=2027-W27"]
    assert CLI.main(args) == 0
    assert '"version": "v2"' in capsys.readouterr().out
    assert CLI.main(["set", "--ws", cos_ws, "--case", "C01", "measure-values", "--change", "M01_LAUNCH"]) == 2
    assert "<measure_id>:<列>=<値>" in capsys.readouterr().err
    assert CLI.main(["set", "--ws", cos_ws, "--case", "C01", "regenerate-demand"]) == 0
    assert CLI.main(["set", "--ws", cos_ws, "--case", "C01", "restore-entry-plan"]) == 0
    assert C.demand_source(cos_ws, "C01") == C.SRC_DEMAND_ONLY
    assert _bytes(os.path.join(cos_ws, "C01", "model", C.DEMAND)) == _bytes(os.path.join(COS, C.DEMAND))


# ── 1・3・5・8：化粧品の写しで、実行と比較の経路を通す（遅い） ──────────────────────────
KEYS = ("P0_report", "deliveries_by_sku", "demand_by_sku", "backlog_end_by_key", "late_by_key",
        "unallocated_by_key", "ppc_gross_profit_full", "ppc_revenue_full", "valuation")


def _compare_files(d):
    return {f: _bytes(os.path.join(d, f)) for f in sorted(os.listdir(d)) if f != "compare.json"}


def test_cosmetics_measure_log_cases_end_to_end(tmp_path):
    from tools import compare_scenarios as CS
    w = str(tmp_path / "ws")
    C.create_workspace(w, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    log16 = _log(tmp_path, "cos16", B.cosmetics_log_rows())
    a = C.copy_case(w, "C01", "A 記録")
    C.set_measure_log(w, a, log16)
    b = C.copy_case(w, a, "B 直営店 W27")
    C.set_measure_values(w, b, _store_changes())
    s = C.copy_case(w, a, "S 移動")
    C.set_measure_log(w, s, _log(tmp_path, "shift", B.cosmetics_log_rows() + [SC.shift_row()]))
    sp = C.copy_case(w, s, "S 移動＋直営店の販促")
    C.set_measure_log(w, sp, _log(tmp_path, "shift_promo",
                                  B.cosmetics_log_rows() + [SC.shift_row()] + SC2.store_promo()))
    recs = {}
    for c in ("C01", a, b, s, sp):
        recs[c] = R.run_case(w, c)
        assert recs[c]["state"] == C.ST_DONE, (c, recs[c]["message"])
    # 1: the log case gives the same result as the original case
    assert {k: recs[a]["summary"][k] for k in KEYS} == {k: recs["C01"]["summary"][k] for k in KEYS}
    # 3: the store launch example through compare_cases
    rec = R.compare_cases(w, a, b)
    assert rec["measure_log_compare"]["total_diff"] == -91 and rec["measure_log_compare"]["changed"] == 8
    _check_store_tables(os.path.join(w, "compare", f"{a}__{b}"))
    # 5: one side without a log -> no new tables, the reason is recorded, the existing outputs are the same bytes
    rec = R.compare_cases(w, "C01", a)
    assert rec["measure_log_compare"] is None and rec["measure_log_compare_skipped"]
    ref = str(tmp_path / "ref")
    os.makedirs(ref)
    rb, ra = recs["C01"], recs[a]
    CS.compare(os.path.join(w, "C01", "run"), os.path.join(w, a, "run"), os.path.join(w, "C01", rb["money_model"]),
               os.path.join(w, a, ra["money_model"]), ref, fixed_cost_plan=None, base_name="C01", alt_name=a,
               base_udp=None, alt_udp=None)
    assert _compare_files(os.path.join(w, "compare", f"C01__{a}")) == _compare_files(ref)
    # 6: the view model reads the comparison of two log cases
    cmp = V.comparison(w, a, b)
    assert cmp["available"]
    assert "施策の記録（違う行は比較の measure_log_diff.csv）" in V.summary(w, a, b, cmp)[0]["text"]
    cmp = V.comparison(w, "C01", a)
    assert "需要の元（基準 需要 CSV だけ、相手 施策の記録）" in V.summary(w, "C01", a, cmp)[0]["text"]
    # 8: shift + store promotion through the cockpit run and compare
    rec = R.compare_cases(w, s, sp)
    mc = rec["measure_log_compare"]
    assert (mc["total_a"], mc["total_b"], mc["total_diff"]) == (3783, 3787, 4)
    at = pd.read_csv(os.path.join(w, "compare", f"{s}__{sp}", "demand_attribution.csv"), dtype=str,
                     keep_default_na=False)
    at["diff"] = at["diff"].astype(int)
    assert at.groupby("region")["diff"].sum().to_dict() == {"SG_EC": -4, "SG_Store": 8}
    wk = at[at["week"].isin(["2027-W30", "2027-W31", "2027-W32", "2027-W33"])]
    assert set(wk["region"]) == {"SG_EC", "SG_Store"} and len(wk) == 8
    assert (wk["cause_rows"] == "P02").all()
    assert set(at["week"]) == {"2027-W30", "2027-W31", "2027-W32", "2027-W33"}
    # the results differ as the demand does (the store gets more serum lots)
    assert recs[sp]["summary"]["demand_by_sku"]["COS_Serum"] - recs[s]["summary"]["demand_by_sku"]["COS_Serum"] == 4
