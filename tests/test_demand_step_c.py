# -*- coding: utf-8 -*-
"""
需要計画 段 C：施策の記録の比較の道具（tools.compare_measure_logs）と、channel_shift
（RequestLetter_DemandPlanning_StepC_Compare_and_ChannelShift §4 の 1〜11、設計書 §6）。

化粧品の正式なサンプルは写しで使う。案 A ＝ 段 B の化粧品の記録（16 行）、案 B ＝ 直営店 SG_Store の
channel_launch・launch_ramp（美容液・クリームの 4 行）の start_week だけを 2027-W27 にしたもの。
"""
from __future__ import annotations

import copy
import csv
import json
import os
import shutil

import pandas as pd
import pytest

from tools import compare_measure_logs as CM
from tools import gen_demand_from_measure_log as ML

import test_demand_measure_log as B   # the stage B helpers (cosmetics log, writer)

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COS = B.COS
START, END = B.START, B.END
STORE_IDS = {"M01_LAUNCH", "M01_RAMP", "M04_LAUNCH", "M04_RAMP"}   # SG_Store: serum (M01), cream (M04)


def log_a():
    return B.cosmetics_log_rows()


def log_b():
    rows = copy.deepcopy(B.cosmetics_log_rows())
    for r in rows:
        if r["measure_id"] in STORE_IDS:
            r["start_week"] = "2027-W27"
    return rows


def shift_row(f="0.5", src="SG_EC", dest="SG_Store", sku="COS_Serum", mid="S01", **over):
    r = {"measure_id": mid, "version": "v1", "p_type": "place", "measure_kind": "channel_shift", "sku_id": sku,
         "region": dest, "start_week": "", "end_week": "", "param_1": f, "param_2": src,
         "evidence_class": "assumption", "basis_note": "教育用の仮定（移る割合 f は根拠の弱い係数）"}
    r.update(over)
    return r


def gen(tmp_path, name, rows, model=None):
    """write the log under <tmp>/<name>/ and generate demand + trace there; returns (log, csv, trace)."""
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    model = model or _model(tmp_path)
    lp = d / "plan_measure_log.csv"
    B.write_log(lp, rows)
    out = d / "demand_forecast.csv"
    ML.run(str(model), START, END, out=str(out), log_path=str(lp))
    return lp, out, d / ML.TRACE_FILE


def _model(tmp_path):
    m = tmp_path / "_model"
    if not m.exists():
        m.mkdir()
        shutil.copy(os.path.join(COS, "sc_tree_master.csv"), m / "sc_tree_master.csv")
    return m


def demand(p):
    with open(p, encoding="utf-8") as f:
        return {(r["sku_id"], r["region"], r["week"]): int(r["quantity"]) for r in csv.DictReader(f)}


def weeks(y0, w0, y1, w1):
    from tools.gen_demand_from_entry_plan import week_range
    return week_range(f"{y0}-W{w0:02d}", f"{y1}-W{w1:02d}")


def compare(tmp_path, a, b, name="cmp"):
    out = tmp_path / name
    r = CM.compare(str(a[0]), str(b[0]), str(a[2]), str(b[2]), str(out))
    return r, pd.read_csv(out / "measure_log_diff.csv", dtype=str, keep_default_na=False), \
        pd.read_csv(out / "demand_attribution.csv", dtype={"week": str}, keep_default_na=False)


# ── 1・2・3：設例（直営店の開店週 W14 → W27） ────────────────────────────────────────────────────────────
@pytest.fixture()
def example(tmp_path):
    return gen(tmp_path, "A", log_a()), gen(tmp_path, "B", log_b())


def test_example_store_opening_moved(tmp_path, example):
    a, b = example
    r, diff, attr = compare(tmp_path, a, b)
    assert (r["total_a"], r["total_b"], r["total_diff"]) == (4056, 3965, -91)
    qa, qb = demand(a[1]), demand(b[1])
    d = {k: qb[k] - qa[k] for k in qa if qb[k] != qa[k]}
    assert {(s, g) for s, g, _w in d} == {("COS_Serum", "SG_Store"), ("COS_Cream", "SG_Store")}   # EC/agents unchanged
    for (s, exp) in (("COS_Serum", {14: -2, 27: -2, 40: 0}), ("COS_Cream", {14: -2, 27: -1, 40: 0})):
        for w in weeks(2027, 14, 2027, 26):
            assert d.get((s, "SG_Store", w), 0) == exp[14]
        for w in weeks(2027, 27, 2027, 39):
            assert d.get((s, "SG_Store", w), 0) == exp[27]
        for w in weeks(2027, 40, 2029, 52):
            assert d.get((s, "SG_Store", w), 0) == exp[40]
    assert sum(v for (s, _g, _w), v in d.items() if s == "COS_Serum") == -52
    assert sum(v for (s, _g, _w), v in d.items() if s == "COS_Cream") == -39
    assert attr["diff"].astype(int).sum() == -91 and len(attr) == len(d)


def test_attribution_has_causes_and_tampered_trace_stops(tmp_path, example):
    """§4-2: every row has a cause; a trace whose quantity is rewritten without changing the log stops."""
    a, b = example
    _r, _diff, attr = compare(tmp_path, a, b)
    assert (attr["cause_rows"] != "").all()
    row = attr[(attr["sku_id"] == "COS_Serum") & (attr["week"] == "2027-W20")].iloc[0]
    assert set(row["cause_rows"].split(";")) == {"M01_LAUNCH", "M01_RAMP"}
    assert "start_week 2027-W14 → 2027-W27" in row["cause_note"] and "2 → 0" in row["cause_note"]
    # same log for both, B's trace rewritten
    t = json.load(open(a[2], encoding="utf-8"))
    t["trace"]["COS_Serum:SG_EC"][30]["quantity"] += 1
    bad = tmp_path / "bad_trace.json"
    json.dump(t, open(bad, "w", encoding="utf-8"))
    with pytest.raises(CM.MeasureCompareError) as e:
        CM.compare(str(a[0]), str(a[0]), str(a[2]), str(bad), str(tmp_path / "x"))
    assert "原因の施策の行が特定できません" in str(e.value) and "COS_Serum × SG_EC" in str(e.value)
    assert not (tmp_path / "x").exists()


def test_measure_log_diff_four_changed_twelve_same(tmp_path, example):
    """§4-3"""
    a, b = example
    _r, diff, _attr = compare(tmp_path, a, b)
    ch = diff[diff["change"] == "changed"]
    assert set(ch["measure_id"]) == STORE_IDS and set(ch["column"]) == {"start_week"}
    assert set(zip(ch["value_a"], ch["value_b"])) == {("2027-W14", "2027-W27")}
    assert (ch["affects_quantity"] == "1").all()
    same = diff[diff["change"] == "same"]
    assert len(same) == 12 and len(diff) == 16
    assert list(diff["measure_id"]) == sorted(diff["measure_id"])


# ── 4・5・11：channel_shift ──────────────────────────────────────────────────────────────────────────────
def test_channel_shift_expected_values(tmp_path):
    """§4-4: serum, f = 0.5, EC -> store."""
    a0 = demand(gen(tmp_path, "A0", log_a())[1])
    a = demand(gen(tmp_path, "AS", log_a() + [shift_row()])[1])
    b = demand(gen(tmp_path, "BS", log_b() + [shift_row()])[1])
    b0 = demand(gen(tmp_path, "B0", log_b())[1])
    ec = ("COS_Serum", "SG_EC")
    for w in weeks(2027, 1, 2027, 13):
        assert a[ec + (w,)] == 2 and b[ec + (w,)] == 2
    for w in weeks(2027, 14, 2027, 26):
        assert a[ec + (w,)] == 2 and b[ec + (w,)] == 3
    for w in weeks(2027, 27, 2027, 39):
        assert a[ec + (w,)] == 1 and b[ec + (w,)] == 2
    for w in weeks(2027, 40, 2029, 52):
        assert a[ec + (w,)] == 1 and b[ec + (w,)] == 1
    st = ("COS_Serum", "SG_Store")
    assert all(a[k] == a0[k] for k in a0 if k[:2] == st) and all(b[k] == b0[k] for k in b0 if k[:2] == st)
    # only the serum EC moves
    assert {k[:2] for k in a0 if a[k] != a0[k]} == {ec}


def test_shift_f_zero_and_no_shift_bytes(tmp_path):
    """§4-5: f = 0 gives the same demand as no shift; a log without shift is byte-identical to stage B."""
    _l, p0, _t = gen(tmp_path, "N", log_a())
    _l, p1, _t = gen(tmp_path, "Z", log_a() + [shift_row(f="0")])
    assert open(p0, "rb").read() == open(p1, "rb").read() == open(os.path.join(COS, "demand_forecast.csv"), "rb").read()


def test_shift_totals_with_and_without(tmp_path):
    """§4-11: no shift 4,056 -> 3,965 (-91); with the serum shift 3,783 -> 3,718 (-65)."""
    a = gen(tmp_path, "AS", log_a() + [shift_row()])
    b = gen(tmp_path, "BS", log_b() + [shift_row()])
    r, diff, attr = compare(tmp_path, a, b)
    assert (r["total_a"], r["total_b"], r["total_diff"]) == (3783, 3718, -65)
    # EC rows (moved by the shift) are attributed to the store rows the shift depended on
    ec = attr[(attr["region"] == "SG_EC") & (attr["sku_id"] == "COS_Serum")]
    assert len(ec) == 26 and set(";".join(ec["cause_rows"]).split(";")) <= STORE_IDS
    assert ec["rows_a"].str.contains("S01@v1").all()


def test_shift_trace_records_rounding(tmp_path):
    """§4-9 (trace): T, f x B0, the rounding difference, A0, B0, the new part and the destination rows."""
    _l, _p, tr = gen(tmp_path, "AS", log_a() + [shift_row(f="0.3")])
    t = json.load(open(tr, encoding="utf-8"))
    e = {x["week"]: x for x in t["trace"]["COS_Serum:SG_EC"]}["2027-W30"]
    s = e["shift"][0]
    assert (s["a0"], s["b0"], s["T"], s["f_times_b0"], s["rounding_diff"], s["new_part"]) == (3, 4, 1, "1.2", "-0.2", 3)
    assert s["b_rows"]["launch"]["measure_id"] == "M01_LAUNCH" and e["quantity"] == 2
    din = {x["week"]: x for x in t["trace"]["COS_Serum:SG_Store"]}["2027-W30"]
    assert din["shift_in"][0]["T"] == 1 and din["quantity"] == 4
    assert "shift_rule" in t


# ── 6・9：止める条件 ───────────────────────────────────────────────────────────────────────────────────
def _art_rows(tmp_path, measures):
    base = {"version": "v1", "sku_id": "COS_Serum", "end_week": "", "evidence_class": "assumption", "basis_note": "人工例"}
    rows = []
    for mid, kind, region, wk, p1, p2 in measures:
        rows.append({**base, "measure_id": mid, "p_type": ML.KINDS.get(kind, "place"), "measure_kind": kind,
                     "region": region, "start_week": wk, "param_1": p1, "param_2": p2})
    d = tmp_path / "art"
    d.mkdir(exist_ok=True)
    lp = d / "plan_measure_log.csv"
    B.write_log(lp, rows)
    return ML.run(str(_model(tmp_path)), "2027-W08", "2027-W16", out=str(d / "demand_forecast.csv"), log_path=str(lp))


def L(region, steady, mid=None, wk="2027-W10"):
    return (mid or f"L_{region}", "channel_launch", region, wk, str(steady), "")


def S(dest, src, f, mid=None):
    return (mid or f"S_{src}_{dest}", "channel_shift", dest, "", str(f), src)


@pytest.mark.parametrize("measures, msg", [
    ([L("SG_EC", 3), S("SG_Store", "SG_EC", 0.5)], "移り先 COS_Serum × SG_Store に channel_launch がありません"),
    ([L("SG_Store", 4), S("SG_Store", "SG_EC", 0.5)], "移り元 COS_Serum × SG_EC に channel_launch がありません"),
    ([L("SG_EC", 3), L("SG_Store", 4), S("SG_Store", "SG_Store", 0.5)], "移り元と移り先が同じ"),
    ([L("SG_EC", 3), L("SG_Store", 4), S("SG_Store", "COS_Cream:SG_EC", 0.5)], "同じ製品"),
    ([L("SG_EC", 3), L("SG_Store", 4), S("SG_Store", "JP_Store", 0.5)], "計画の木の市場にありません"),
    ([L("SG_EC", 3), L("SG_Store", 4), S("SG_Store", "SG_EC", 1.5)], "0 以上 1 以下"),
    ([L("SG_EC", 3), L("SG_Store", 4), S("SG_Store", "SG_EC", -0.1)], "0 以上"),
    ([L("SG_EC", 3), L("SG_Store", 4), S("SG_Store", "SG_EC", "x")], "数値ではありません"),
    ([L("SG_EC", 3), L("SG_Store", 4), S("SG_Store", "SG_EC", "")], "空欄"),
    ([L("SG_EC", 3), L("SG_Store", 4), S("SG_Store", "", 0.5)], "移り元の販路）が空欄"),
    ([L("SG_EC", 3), L("SG_Store", 4), L("SG_Distributor", 6),
      S("SG_Store", "SG_EC", 0.5), S("SG_Distributor", "SG_Store", 0.2)], "連鎖"),
    ([L("SG_EC", 3), L("SG_Store", 4), S("SG_Store", "SG_EC", 0.5, "S1"), S("SG_Store", "SG_EC", 0.2, "S2")],
     "重複しています"),
    ([L("SG_EC", 3), L("SG_Store", 4), ("S1", "channel_shift", "SG_Store", "2027-W10", "0.5", "SG_EC")],
     "start_week・end_week は空欄だけ"),
    # quantity (§4-9)
    ([L("SG_EC", 1), L("SG_Store", 4), S("SG_Store", "SG_EC", 0.5)], "A0 ＝ 1 を超えます"),
    ([L("SG_EC", 3), L("SG_Store", 4), L("SG_Distributor", 4),
      S("SG_Store", "SG_EC", 0.5), S("SG_Distributor", "SG_EC", 0.5)], "移動量 T の合計 4"),
    ([L("SG_EC", 5), L("SG_Distributor", 5), L("SG_Store", 3),
      S("SG_Store", "SG_EC", 0.6), S("SG_Store", "SG_Distributor", 0.6)], "B0 ＝ 3 を超えます"),
])
def test_shift_stop_conditions(tmp_path, measures, msg):
    with pytest.raises(ML.MeasureLogError) as e:
        _art_rows(tmp_path, measures)
    assert msg in str(e.value)


def test_shift_end_week_and_evidence_stop(tmp_path):
    for over, msg in (({"end_week": "2027-W20"}, "空欄だけ"), ({"evidence_class": ""}, "evidence_class")):
        rows = [dict(r) for r in log_a()] + [shift_row(**over)]
        with pytest.raises(ML.MeasureLogError) as e:
            gen(tmp_path, "E" + str(len(msg)), rows)
        assert msg in str(e.value)


def test_shift_quantity_conservation(tmp_path):
    """§4-9: A0 = 3, B0 = 4, f = 0.5 -> T = 2, A = 1, B = 4 (A's decrease = T)."""
    log = _art_rows(tmp_path, [L("SG_EC", 3), L("SG_Store", 4), S("SG_Store", "SG_EC", 0.5)])
    e = {x["week"]: x for x in log["trace"]["COS_Serum:SG_EC"]}["2027-W12"]
    assert e["quantity"] == 1 and e["shift"][0]["T"] == 2 and e["shift"][0]["a0"] - e["quantity"] == 2
    assert {x["week"]: x for x in log["trace"]["COS_Serum:SG_Store"]}["2027-W12"]["quantity"] == 4


# ── 10：説明・根拠・版だけの変更 ────────────────────────────────────────────────────────────────────────
def test_note_only_change(tmp_path):
    rows_b = copy.deepcopy(log_a())
    rows_b[0]["basis_note"] = "説明だけ変えた"
    rows_b[1]["evidence_class"] = "secondary"
    a, b = gen(tmp_path, "A", log_a()), gen(tmp_path, "B", rows_b)
    r, diff, attr = compare(tmp_path, a, b)
    assert r["total_diff"] == 0 and len(attr) == 0
    ch = diff[diff["change"] == "changed"]
    assert set(ch["column"]) == {"basis_note", "evidence_class"} and (ch["affects_quantity"] == "0").all()
    # the note-only log with a rewritten quantity in its trace: no cause -> stop
    t = json.load(open(b[2], encoding="utf-8"))
    t["trace"]["COS_Serum:SG_Store"][40]["quantity"] += 2
    bad = tmp_path / "bad.json"
    json.dump(t, open(bad, "w", encoding="utf-8"))
    with pytest.raises(CM.MeasureCompareError) as e:
        CM.compare(str(a[0]), str(b[0]), str(a[2]), str(bad), str(tmp_path / "y"))
    assert "原因の施策の行が特定できません" in str(e.value)


def test_compare_input_checks(tmp_path, example):
    a, b = example
    with pytest.raises(CM.MeasureCompareError) as e:                    # trace from another log
        CM.compare(str(a[0]), str(b[0]), str(a[2]), str(a[2]), str(tmp_path / "z"))
    assert "食い違い" in str(e.value)
    with pytest.raises(CM.MeasureCompareError):
        CM.compare(str(tmp_path / "nofile.csv"), str(b[0]), str(a[2]), str(b[2]), str(tmp_path / "z"))
    p = tmp_path / "short.csv"
    p.write_text("measure_id,version\nM,v1\n", encoding="utf-8")
    with pytest.raises(CM.MeasureCompareError) as e:
        CM.compare(str(p), str(b[0]), str(a[2]), str(b[2]), str(tmp_path / "z"))
    assert "列が足りません" in str(e.value)
    assert CM.main(["--log-a", str(p), "--log-b", str(b[0]), "--trace-a", str(a[2]), "--trace-b", str(b[2]),
                    "--out", str(tmp_path / "z")]) == 2


# ── 7：既存の compare_scenarios（計画して比べる）と一致し、差の出た最初の週から原因の行へ戻れる ───────────
def test_matches_compare_scenarios_and_diff_weeks(tmp_path):
    from wom.cockpit import cases as C
    from wom.cockpit import case_runner as R
    a, b = gen(tmp_path, "A", log_a()), gen(tmp_path, "B", log_b())
    _r, _diff, attr = compare(tmp_path, a, b)
    ws = tmp_path / "ws"
    C.create_workspace(str(ws), COS, max_age_weeks=52)
    C.copy_case(str(ws), "C01", "store_W27")
    shutil.copyfile(a[1], ws / "C01" / "model" / "demand_forecast.csv")
    shutil.copyfile(b[1], ws / "C02" / "model" / "demand_forecast.csv")
    for cid in ("C01", "C02"):
        R.run_case(str(ws), cid)
        assert C.status(str(ws), cid)["state"] == C.ST_DONE
    R.compare_cases(str(ws), "C01", "C02")
    out = ws / "compare" / "C01__C02"
    dd = pd.read_csv(out / "demand_diff.csv", dtype={"week": str})
    dd = dd[dd["diff"] != 0]
    got = {(r.sku_id, r.region, r.week): int(r.diff) for r in dd.itertuples()}
    exp = {(r.sku_id, r.region, r.week): int(r.diff) for r in attr.itertuples()}
    assert got == exp
    dw = pd.read_csv(out / "diff_weeks.csv", dtype={"week": str})
    first = dw[(dw["measure"] == "supply_by_request_week") & (dw["which"] == "first")]["week"].iloc[0]
    back = attr[attr["week"] == first]
    assert len(back) and (back["cause_rows"] != "").all()
    assert set(";".join(back["cause_rows"]).split(";")) <= STORE_IDS
