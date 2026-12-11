# -*- coding: utf-8 -*-
"""
需要計画 段 C2：期間限定の販促 promo_uplift と、販促後の落ち込み promo_rebound
（RequestLetter_DemandPlanning_StepC2_PromoUplift §3 の 1〜9、設計書 §6）。期待値は設計側の手計算、倍率・落ち込みは仮定。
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

import test_demand_measure_log as B
import test_demand_step_c as C

COS = B.COS


def P(mid, start, end, m, region="SG_EC", sku="COS_Serum"):
    return {"measure_id": mid, "version": "v1", "p_type": "promotion", "measure_kind": "promo_uplift", "sku_id": sku,
            "region": region, "start_week": start, "end_week": end, "param_1": str(m), "param_2": "",
            "evidence_class": "assumption", "basis_note": "教育用の仮定（販促の倍率）"}


def R(mid, start, weeks, r, region="SG_EC", sku="COS_Serum"):
    return {"measure_id": mid, "version": "v1", "p_type": "promotion", "measure_kind": "promo_rebound", "sku_id": sku,
            "region": region, "start_week": start, "end_week": "", "param_1": str(weeks), "param_2": str(r),
            "evidence_class": "assumption", "basis_note": "教育用の仮定（販促後の落ち込み）"}


def art_base():
    base = {"version": "v1", "sku_id": "COS_Serum", "region": "SG_EC", "end_week": "", "evidence_class": "assumption",
            "basis_note": "人工例"}
    return [{**base, "measure_id": "A1", "p_type": "place", "measure_kind": "channel_launch", "start_week": "2027-W10",
             "param_1": "5", "param_2": ""},
            {**base, "measure_id": "A2", "p_type": "promotion", "measure_kind": "launch_ramp", "start_week": "2027-W10",
             "param_1": "4", "param_2": "0.5"},
            {**base, "measure_id": "A3", "p_type": "promotion", "measure_kind": "steady_level", "start_week": "2027-W12",
             "param_1": "9", "param_2": ""}]


def art(tmp_path, rows, end="2027-W20", name="art"):
    d = tmp_path / name
    d.mkdir(exist_ok=True)
    lp = d / "plan_measure_log.csv"
    B.write_log(lp, rows)
    log = ML.run(str(C._model(tmp_path)), "2027-W08", end, out=str(d / "demand_forecast.csv"), log_path=str(lp))
    q = C.demand(d / "demand_forecast.csv")
    return {k[2]: v for k, v in q.items() if k[:2] == ("COS_Serum", "SG_EC")}, log, (lp, d / "demand_forecast.csv",
                                                                                   d / ML.TRACE_FILE)


def wk(a, b):
    return [f"2027-W{i:02d}" for i in range(a, b + 1)]


# ── 1：人工例と順序の確認例 ──────────────────────────────────────────────────────────────────────────────
def test_artificial_promo_and_rebound(tmp_path):
    q, log, _ = art(tmp_path, art_base() + [P("A4", "2027-W14", "2027-W16", 1.5), R("A5", "2027-W17", 2, 0.2)])
    assert [q[w] for w in wk(9, 20)] == [0, 3, 3, 5, 5, 14, 14, 14, 7, 7, 9, 9]
    q2, _l, _ = art(tmp_path, art_base() + [P("A6", "2027-W11", "2027-W12", 2)], name="ord")
    assert [q2[w] for w in wk(10, 13)] == [3, 5, 9, 5]                   # ramp x m in the same week, one rounding


# ── 2：後方互換 ─────────────────────────────────────────────────────────────────────────────────────────
def test_no_promo_rows_are_byte_identical(tmp_path):
    _l, p, _t = C.gen(tmp_path, "N", B.cosmetics_log_rows())
    assert open(p, "rb").read() == open(os.path.join(COS, "demand_forecast.csv"), "rb").read()
    t = json.load(open(_t, encoding="utf-8"))
    assert "promo_rule" not in t and "rebound_truncation" not in t
    assert all("promo" not in e and "rebound" not in e for lst in t["trace"].values() for e in lst)


# ── 3・4：化粧品の例と、channel_shift との組み合わせ ───────────────────────────────────────────────────
def promo_ec():
    return [P("P01", "2027-W20", "2027-W23", 1.5), R("P01R", "2027-W24", 2, 0.2)]


def test_cosmetics_ec_promotion(tmp_path):
    base = C.demand(C.gen(tmp_path, "N", B.cosmetics_log_rows())[1])
    q = C.demand(C.gen(tmp_path, "P", B.cosmetics_log_rows() + promo_ec())[1])
    ec = ("COS_Serum", "SG_EC")
    assert [q[ec + (w,)] for w in wk(20, 23)] == [5] * 4 and [q[ec + (w,)] for w in wk(24, 25)] == [2, 2]
    assert {k for k in q if q[k] != base[k]} == {ec + (w,) for w in wk(20, 25)}
    assert (sum(base.values()), sum(q.values())) == (4056, 4062)


def store_promo():
    return [P("P02", "2027-W30", "2027-W33", 1.5, region="SG_Store")]


def test_shift_with_store_promotion(tmp_path):
    """#4: serum EC -> store f = 0.5 (store opens W14); store promotion W30..W33 x 1.5 -> store 6, T 3, EC 0."""
    a = C.gen(tmp_path, "S", B.cosmetics_log_rows() + [C.shift_row()])
    b = C.gen(tmp_path, "SP", B.cosmetics_log_rows() + [C.shift_row()] + store_promo())
    qa, qb = C.demand(a[1]), C.demand(b[1])
    st, ec = ("COS_Serum", "SG_Store"), ("COS_Serum", "SG_EC")
    for w in wk(30, 33):
        assert (qa[st + (w,)], qa[ec + (w,)]) == (4, 1) and (qb[st + (w,)], qb[ec + (w,)]) == (6, 0)
    t = {e["week"]: e for e in json.load(open(b[2], encoding="utf-8"))["trace"]["COS_Serum:SG_EC"]}["2027-W31"]
    assert t["shift"][0]["T"] == 3 and t["shift"][0]["b_rows"]["promo"]["measure_id"] == "P02"
    assert (sum(qa.values()), sum(qb.values())) == (3783, 3787)


# ── 5：止める条件 ───────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("extra, msg", [
    ([P("X", "2027-W14", "", 1.5)], "end_week が空"),
    ([P("X", "2027-W14", "2027-WZZ", 1.5)], "end_week が不正"),
    ([P("X", "2027-W14", "2027-W13", 1.5)], "start_week"),                       # end before start
    ([P("X", "2027-W14", "2027-W25", 1.5)], "end_week 2027-W25 が期間"),          # end outside the period
    ([P("X", "2027-W09", "2027-W12", 1.5)], "販売開始"),                          # start before the launch
    ([P("X", "2027-W14", "2027-W15", "x")], "数値ではありません"),
    ([P("X", "2027-W14", "2027-W15", 0.9)], "1 以上"),
    ([dict(P("X", "2027-W14", "2027-W15", 1.5), param_2="0.2")], "param_2 を使いません"),
    ([P("X", "2027-W14", "2027-W15", 1.5, region="SG_Store")], "channel_launch がありません"),
    ([P("X", "2027-W14", "2027-W16", 1.5), P("Y", "2027-W16", "2027-W17", 1.2)], "販促の期間が重なります"),
    ([P("X", "2027-W14", "2027-W15", 1.5), R("XR", "2027-W16", 2, 0.2), P("Y", "2027-W17", "2027-W18", 1.2)],
     "落ち込みの期間"),
    ([P("X", "2027-W14", "2027-W15", 1.5), dict(R("XR", "2027-W16", 2, 0.2), end_week="2027-W17")], "空欄だけ"),
    ([P("X", "2027-W14", "2027-W15", 1.5), R("XR", "2027-W17", 2, 0.2)], "対応する販促がありません"),
    ([R("XR", "2027-W16", 2, 0.2)], "対応する販促がありません"),
    ([P("X", "2027-W14", "2027-W15", 1.5), R("XR", "2027-W16", 2, 0.2), R("XR2", "2027-W16", 1, 0.1)],
     "落ち込みが"),
    ([P("X", "2027-W14", "2027-W15", 1.5), R("XR", "2027-W16", 0, 0.2)], "1 以上の整数"),
    ([P("X", "2027-W14", "2027-W15", 1.5), R("XR", "2027-W16", 1.5, 0.2)], "整数"),
    ([P("X", "2027-W14", "2027-W15", 1.5), R("XR", "2027-W16", 2, 0)], "0 より大きく 1 以下"),
    ([P("X", "2027-W14", "2027-W15", 1.5), R("XR", "2027-W16", 2, 1.2)], "0 より大きく 1 以下"),
    ([dict(P("X", "2027-W14", "2027-W15", 1.5), p_type="place")], "p_type は promotion"),
    ([dict(R("XR", "2027-W16", 2, 0.2), p_type="place")], "p_type は promotion"),
    ([dict(P("X", "2027-W14", "2027-W15", 1.5), evidence_class="")], "evidence_class が空"),
])
def test_stop_conditions(tmp_path, extra, msg):
    with pytest.raises(ML.MeasureLogError) as e:
        art(tmp_path, art_base() + extra)
    assert msg in str(e.value)


def test_end_week_still_stops_for_other_kinds(tmp_path):
    rows = art_base()
    rows[2] = dict(rows[2], end_week="2027-W15")
    with pytest.raises(ML.MeasureLogError) as e:
        art(tmp_path, rows)
    assert "end_week を書けるのは promo_uplift だけ" in str(e.value)


# ── 6・9：トレースと、期間外の落ち込み ──────────────────────────────────────────────────────────────────
def test_trace_names_promo_and_rebound_rows(tmp_path):
    _q, log, _ = art(tmp_path, art_base() + [P("A4", "2027-W14", "2027-W16", 1.5), R("A5", "2027-W17", 2, 0.2)])
    t = {e["week"]: e for e in log["trace"]["COS_Serum:SG_EC"]}
    assert t["2027-W15"]["promo"] == {"measure_id": "A4", "version": "v1", "row": 5, "factor": "1.5"}
    assert t["2027-W18"]["rebound"] == {"measure_id": "A5", "version": "v1", "row": 6, "factor": "0.8", "truncated": False}
    assert "promo" not in t["2027-W17"] and "rebound" not in t["2027-W19"]
    assert log["rebound_truncation"] == [{"measure_id": "A5", "version": "v1", "row": 6, "sku_id": "COS_Serum",
                                          "region": "SG_EC", "promo_measure_id": "A4", "weeks": 2,
                                          "in_period_weeks": 2, "out_of_period_weeks": 0}]


def test_rebound_outside_the_period(tmp_path, capsys):
    """#9: all outside (promotion ends in the last week) and partly outside: generated, recorded, noticed."""
    q, log, f_all = art(tmp_path, art_base() + [P("A4", "2027-W19", "2027-W20", 1.5), R("A5", "2027-W21", 2, 0.2)],
                        name="all")
    assert q["2027-W20"] == 14 and log["rebound_truncation"][0]["out_of_period_weeks"] == 2
    q, log, f_part = art(tmp_path, art_base() + [P("A4", "2027-W17", "2027-W18", 1.5), R("A5", "2027-W19", 3, 0.2)],
                         name="part")
    assert (q["2027-W19"], q["2027-W20"]) == (7, 7)
    tr = log["rebound_truncation"][0]
    assert (tr["in_period_weeks"], tr["out_of_period_weeks"]) == (2, 1)
    e = {x["week"]: x for x in log["trace"]["COS_Serum:SG_EC"]}["2027-W20"]
    assert e["rebound"]["truncated"] is True
    _q, _l, f_none = art(tmp_path, art_base(), name="none")
    for f in (f_all, f_part):
        assert CM.main(["--log-a", str(f_none[0]), "--log-b", str(f[0]), "--trace-a", str(f_none[2]),
                        "--trace-b", str(f[2]), "--out", str(tmp_path / ("c_" + f[0].parent.name))]) == 0
        out = capsys.readouterr().out
        assert "注意：販促後の落ち込みの一部（またはすべて）が計画の期間外" in out and "A5（案 B）" in out


# ── 7：比較の道具 ───────────────────────────────────────────────────────────────────────────────────────
def test_compare_promo_added(tmp_path):
    a = C.gen(tmp_path, "A", B.cosmetics_log_rows())
    b = C.gen(tmp_path, "B", B.cosmetics_log_rows() + promo_ec())
    r, diff, attr = C.compare(tmp_path, a, b)
    ch = diff[diff["change"] != "same"]
    assert set(zip(ch["measure_id"], ch["change"], ch["affects_quantity"])) == {("P01", "added", "1"),
                                                                                ("P01R", "added", "1")}
    assert list(attr["week"]) == wk(20, 25) and set(attr["region"]) == {"SG_EC"}
    causes = dict(zip(attr["week"], attr["cause_rows"]))
    assert all(causes[w] == "P01" for w in wk(20, 23)) and all(causes[w] == "P01R" for w in wk(24, 25))
    assert r["total_diff"] == 6
    # basis_note only change of the promotion row: no demand change, not a cause
    rows_c = B.cosmetics_log_rows() + promo_ec()
    rows_c[-2] = dict(rows_c[-2], basis_note="説明だけ変えた")
    c = C.gen(tmp_path, "Cn", rows_c)
    r2, diff2, attr2 = C.compare(tmp_path, b, c, name="cmp2")
    assert r2["total_diff"] == 0 and len(attr2) == 0
    x = diff2[diff2["change"] == "changed"]
    assert list(x["column"]) == ["basis_note"] and list(x["affects_quantity"]) == ["0"]


def test_compare_shift_store_promotion(tmp_path):
    """#7: with the shift, the store promotion lowers EC in W30..W33; the cause is the store promotion row."""
    a = C.gen(tmp_path, "S", B.cosmetics_log_rows() + [C.shift_row()])
    b = C.gen(tmp_path, "SP", B.cosmetics_log_rows() + [C.shift_row()] + store_promo())
    r, _diff, attr = C.compare(tmp_path, a, b)
    ec = attr[attr["region"] == "SG_EC"]
    assert list(ec["week"]) == wk(30, 33) and (ec["diff"].astype(int) == -1).all()
    assert (ec["cause_rows"] == "P02").all() and ec["rows_b"].str.contains("P02@v1").all()
    st = attr[attr["region"] == "SG_Store"]
    assert list(st["week"]) == wk(30, 33) and (st["cause_rows"] == "P02").all()
    assert r["total_diff"] == 4
