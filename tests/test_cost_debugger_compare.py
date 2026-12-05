# -*- coding: utf-8 -*-
"""
RequestLetter_CostDebugger_Slice2_Compare v0.2 §4・§5 — the A / B comparison, tested without a window.

A is the ledger of the cosmetics sample built the way the GUI does (as in test_cost_debugger_one_lot).
B is built the way the window does (§0): the same records and FX table, copies of the masters / FX with the
changed values and emptied logs, a new Ledger with a LotLines sink. The three B cases are those of §4.
While they are built, every master / FX loader is replaced by one that fails, and the model folder's
file times are compared before and after (no CSV read or written).
"""
from __future__ import annotations

import copy
import os

import pandas as pd
import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COS = os.path.join(REPO, "data", "sample", "cosmetics-sg-th-2027-2029")
LOT_EC = "COS_Cream:SG_EC:2028-W30:00001"
LOT_TH = "COS_Cream:TH_Distributor:2028-W30:00001"

PR = {"kind": "price_rule", "key": ("WH_JP_Released->DC_SG", "COS_Cream", "intercompany"), "old": 5000.0,
      "new": 5500.0, "currency": "JPY"}
TP = {"kind": "transfer_price", "key": ("Factory_JP", "COS_Cream"), "old": 5000.0, "new": 5500.0,
      "currency": "JPY"}
TA = {"kind": "tariff", "key": ("WH_JP_Released->DC_TH", "COS_Cream"), "old": 0.0, "new": 0.3, "currency": ""}
CASES = {"4.1": [PR, TP], "4.2": [TA], "4.3": [PR]}


def _mtimes(d):
    return {f: os.stat(os.path.join(d, f)).st_mtime_ns for f in sorted(os.listdir(d))
            if os.path.isfile(os.path.join(d, f))}


def _no_load(*_a, **_k):
    raise AssertionError("a master / FX file was read while building B")


@pytest.fixture(scope="module")
def ab(tmp_path_factory):
    from wom.valuechain.run import build_ledger, plan_model
    import wom.gui.cost_debugger as cd
    out = tmp_path_factory.mktemp("cost_debugger_compare")
    sc_tree, _snap, _pl, _mode = plan_model(COS, str(out / "ppc"))
    lines = cd.LotLines()
    res = build_ledger(sc_tree, COS, "cosmetics-cost-debugger-compare", sink=lines)
    res["lines"] = lines
    before = {"views": {k: res["views"][k].copy() for k in ("v1", "v2", "v3", "unrealized", "inventory")},
              "price_log": copy.deepcopy(res["masters"].price_log), "fx_log": copy.deepcopy(res["fx"].log),
              "price_rules": copy.deepcopy(res["masters"].price_rules),
              "transfer_price": copy.deepcopy(res["masters"].transfer_price),
              "tariff": copy.deepcopy(res["masters"].tariff),
              "lines_ec": lines.frame(LOT_EC), "n_lines": lines.n_lines, "mtimes": _mtimes(COS)}
    b = {}
    with pytest.MonkeyPatch.context() as mp:
        import wom.valuechain.masters as M
        import wom.valuechain.run as R
        from wom.valuechain.fx import FxTable
        for name in ("load_masters", "_read", "load_sales_cost_rule", "load_customs_valuation_rule",
                     "load_trade_terms"):
            mp.setattr(M, name, _no_load)
        mp.setattr(R, "load_masters", _no_load)
        mp.setattr(FxTable, "load", classmethod(_no_load))
        mp.setattr(pd, "read_csv", _no_load)
        for k, ch in CASES.items():
            b[k] = cd.compute_case_b(res, ch)
    return {"res": res, "b": b, "before": before}


def _row(t, key):
    return t.set_index("row").loc[key]


def _gp(ab, case, lot, units=None):
    import wom.gui.cost_debugger as cd
    res, b = ab["res"], ab["b"][case]
    return cd.compare_gross_profit(res["lines"].frame(lot), b["lines"].frame(lot), units=units)


# ── §4.1 法人間の価格と工場の移転価格を 5,500 円に ─────────────────────────────
def test_41_ec_gross_profit(ab):
    g = _gp(ab, "4.1", LOT_EC)
    t = g["rows"]
    exp = {"E_JP": (72_480, 84_480, 12_000), "E_SG": (239_352, 227_352, -12_000), "連結": (311_832, 311_832, 0)}
    for k, (a, b, d) in exp.items():
        r = _row(t, k)
        assert (r["gross_profit_a"], r["gross_profit_b"], r["gross_profit_d"]) == pytest.approx((a, b, d))
    assert g["check_a"]["status"] == "ok" and g["check_b"]["status"] == "ok"
    assert g["check_b"]["text"] == "答え合わせ：84,480 ＋ 227,352 ＝ 311,832"
    pu = _gp(ab, "4.1", LOT_EC, units=24)["rows"]
    assert [round(_row(pu, k)["gross_profit_a"]) for k in ("E_JP", "E_SG", "連結")] == [3_020, 9_973, 12_993]
    assert [round(_row(pu, k)["gross_profit_b"]) for k in ("E_JP", "E_SG", "連結")] == [3_520, 9_473, 12_993]
    assert [round(_row(pu, k)["gross_profit_d"]) for k in ("E_JP", "E_SG", "連結")] == [500, -500, 0]


def test_41_ec_week_end_and_trial_pl(ab):
    import wom.gui.cost_debugger as cd
    res, b = ab["res"], ab["b"]["4.1"]
    w = cd.compare_week_end(res["lines"].frame(LOT_EC), b["lines"].frame(LOT_EC), res["records"], LOT_EC)
    w = w.set_index("week")
    for wk in ("2028-W27", "2028-W28", "2028-W29"):
        assert (w.loc[wk, "unrealized_hq_a"], w.loc[wk, "unrealized_hq_b"], w.loc[wk, "unrealized_hq_d"]) == \
            pytest.approx((72_480, 84_480, 12_000))
    la = cd.lot_trial_pl(res["lines"].frame(LOT_EC))["life_pl"]
    lb = cd.lot_trial_pl(b["lines"].frame(LOT_EC))["life_pl"]
    assert (la, lb) == pytest.approx((194_364, 194_364))


def test_41_th_customs_and_model(ab):
    import wom.gui.cost_debugger as cd
    res, b = ab["res"], ab["b"]["4.1"]
    c = cd.compare_customs(res["ledger"].customs_rows, b["ledger"].customs_rows, LOT_TH).iloc[0]
    assert (c["goods_value_a"], c["goods_value_b"]) == (120_000, 132_000)
    assert (c["customs_value_a"], c["customs_value_b"]) == (121_680, 133_680)
    assert (c["tariff_rate_a"], c["tariff_rate_b"], c["duty_a"], c["duty_b"]) == (0, 0, 0, 0)
    t = _gp(ab, "4.1", LOT_TH)["rows"]
    assert (_row(t, "連結")["gross_profit_a"], _row(t, "連結")["gross_profit_b"]) == pytest.approx((123_744, 123_744))
    m = cd.compare_model(b["period_a"], b["period"]).set_index("key")
    assert tuple(m.loc["profit_round2_hq", ["a", "b", "d"]]) == pytest.approx((631_119_240, 631_119_240, 0))
    assert tuple(m.loc["profit_round1_hq", ["a", "b", "d"]]) == pytest.approx((629_395_560, 629_287_560, -108_000))
    assert tuple(m.loc["unrealized_opening_hq", ["a", "b", "d"]]) == pytest.approx((1_723_680, 1_831_680, 108_000))


def test_41_affected_kinds(ab):
    import wom.gui.cost_debugger as cd
    af = ab["b"]["4.1"]["affected"]
    t = af["table"].set_index("lot_id")
    assert t.loc[LOT_EC, "kind"] == cd.AFFECT_PL
    assert t.loc[LOT_TH, "kind"] == cd.AFFECT_CUSTOMS
    assert (t.loc[LOT_TH, "goods_value_a"], t.loc[LOT_TH, "goods_value_b"]) == (120_000, 132_000)
    assert af["counts"][cd.AFFECT_CUSTOMS] == 299            # the Thai cream lots
    assert af["total"] == sum(af["counts"].values())
    cust = cd.affected_filter(af, cd.AFFECT_CUSTOMS)
    assert set(cust["kind"]) == {cd.AFFECT_CUSTOMS} and LOT_TH in set(cust["lot_id"])
    assert all(x.startswith("COS_Cream:TH_") for x in cust["lot_id"])
    cv = cust["customs_value_d"].tolist()
    assert cv == sorted(cv, key=abs, reverse=True)


def test_41_diff_lines_and_links(ab):
    import wom.gui.cost_debugger as cd
    res, b = ab["res"], ab["b"]["4.1"]
    d = cd.diff_lines(res["lines"].frame(LOT_EC), b["lines"].frame(LOT_EC))
    assert len(d) and (d["diff"] == 12_000).all()
    ic = d[(d["kind"] == "revenue") & (d["scope"] == "intercompany")].iloc[0]
    assert ("gp", "E_JP", "revenue") in ic["links"]
    acq = d[(d["kind"] == "acquisition") & (d["scope"] == "intercompany")].iloc[0]
    assert ("stack", "E_SG") in acq["links"] and ("gp", "E_SG", "cogs_via_stock") in acq["links"]
    st, s = cd.compare_cost_stack(res["lines"].frame(LOT_EC), b["lines"].frame(LOT_EC), "entity", "E_SG")
    assert (s["total_a"], s["total_b"], s["diff"]) == pytest.approx((122_208, 134_208, 12_000))
    st, s = cd.compare_cost_stack(res["lines"].frame(LOT_EC), b["lines"].frame(LOT_EC), "group")
    assert s["diff"] == pytest.approx(0) and s["total_b"] == pytest.approx(49_728)


# ── §4.2 タイ向けの関税を 0 → 0.3 に ─────────────────────────────────────────
def test_42_th(ab):
    import wom.gui.cost_debugger as cd
    res, b = ab["res"], ab["b"]["4.2"]
    a_lines, b_lines = res["lines"].frame(LOT_TH), b["lines"].frame(LOT_TH)
    d = cd.diff_lines(a_lines, b_lines)
    duty = d[d["family"] == "tariff"]
    assert len(duty) == 1
    r = duty.iloc[0]
    assert (r["week"], r["entity"], r["node"], r["status"]) == ("2028-W29", "E_JP", "DC_TH", "B だけ")
    assert pd.isna(r["amt_a"]) and r["amt_b"] == pytest.approx(36_504) and r["diff"] == pytest.approx(36_504)
    c = cd.compare_customs(res["ledger"].customs_rows, b["ledger"].customs_rows, LOT_TH).iloc[0]
    assert (c["customs_value_a"], c["customs_value_b"]) == (121_680, 121_680)
    assert (c["duty_a"], c["duty_b"]) == pytest.approx((0, 36_504))
    t = _gp(ab, "4.2", LOT_TH)["rows"]
    for k in ("E_JP", "連結"):
        rr = _row(t, k)
        assert (rr["cogs_a"], rr["cogs_b"], rr["cogs_d"]) == pytest.approx((49_056, 85_560, 36_504))
        assert (rr["gross_profit_a"], rr["gross_profit_b"], rr["gross_profit_d"]) == \
            pytest.approx((123_744, 87_240, -36_504))
    st, s = cd.compare_cost_stack(a_lines, b_lines, "group")
    assert s["diff"] == pytest.approx(36_504)
    assert "B だけ" in set(st["status"])                       # the duty row is on B only, and shown


def test_42_ec_and_model_and_affected(ab):
    import wom.gui.cost_debugger as cd
    res, b = ab["res"], ab["b"]["4.2"]
    assert cd.diff_lines(res["lines"].frame(LOT_EC), b["lines"].frame(LOT_EC)).empty
    t = _gp(ab, "4.2", LOT_EC)["rows"]
    assert (t["gross_profit_d"] == 0).all()
    m = cd.compare_model(b["period_a"], b["period"]).set_index("key")
    assert tuple(m.loc["profit_round2_hq", ["a", "b", "d"]]) == pytest.approx((631_119_240, 620_204_544, -10_914_696))
    assert tuple(m.loc["profit_round1_hq", ["a", "b"]]) == pytest.approx((629_395_560, 618_480_864))
    af = b["affected"]
    assert af["total"] == 299 and af["counts"][cd.AFFECT_PL] == 299
    tt = af["table"].set_index("lot_id")
    assert tt.loc[LOT_TH, "kind"] == cd.AFFECT_PL and LOT_EC not in tt.index
    assert all(x.startswith("COS_Cream:TH_") for x in tt.index)


# ── §4.3 法人間の価格だけを 5,500 円に ───────────────────────────────────────
def test_43(ab):
    import wom.gui.cost_debugger as cd
    res, b = ab["res"], ab["b"]["4.3"]
    t = _gp(ab, "4.3", LOT_EC)["rows"]
    assert tuple(t.set_index("row")["gross_profit_d"]) == pytest.approx((12_000, -12_000, 0))
    c = cd.compare_customs(res["ledger"].customs_rows, b["ledger"].customs_rows, LOT_TH).iloc[0]
    assert (c["goods_value_a"], c["goods_value_b"]) == (120_000, 120_000)
    m = cd.compare_model(b["period_a"], b["period"]).set_index("key")
    assert tuple(m.loc["profit_round2_hq", ["a", "b"]]) == pytest.approx((631_119_240, 631_119_240))
    assert b["affected"]["counts"][cd.AFFECT_CUSTOMS] == 0


# ── 変えていないこと：A 案・記録・CSV ───────────────────────────────────────────
def test_a_unchanged(ab):
    res, bf = ab["res"], ab["before"]
    for k, v in bf["views"].items():
        pd.testing.assert_frame_equal(res["views"][k], v)
    pd.testing.assert_frame_equal(res["lines"].frame(LOT_EC), bf["lines_ec"])
    assert res["lines"].n_lines == bf["n_lines"]
    assert res["masters"].price_rules == bf["price_rules"]
    assert res["masters"].transfer_price == bf["transfer_price"]
    assert res["masters"].tariff == bf["tariff"]


def test_logs_kept_per_case(ab):
    res, bf = ab["res"], ab["before"]
    assert res["masters"].price_log == bf["price_log"]          # the A records did not move
    assert res["fx"].log == bf["fx_log"]
    for b in ab["b"].values():
        assert b["masters"] is not res["masters"] and b["fx"] is not res["fx"]
        assert b["masters"].price_log is not res["masters"].price_log and b["fx"].log is not res["fx"].log
        assert b["fx"]._rate == res["fx"]._rate                 # the same FX table


def test_no_csv_read_or_written(ab):
    assert _mtimes(COS) == ab["before"]["mtimes"]              # B was built with every loader failing


def test_b_values_applied(ab):
    b = ab["b"]["4.1"]["masters"]
    assert {p for (_w, p, _c) in b.price_rules[PR["key"]]} == {5500.0}
    assert b.transfer_price[TP["key"]]["fixed_price"] == 5500.0
    assert ab["b"]["4.2"]["masters"].tariff[TA["key"]]["rate"] == 0.3
    assert ab["b"]["4.1"]["title"] == ("A 案：今の台帳　／　B 案：法人間の価格 WH_JP_Released->DC_SG・COS_Cream "
                                       "5,000 → 5,500 JPY、工場の移転価格 Factory_JP・COS_Cream 5,000 → 5,500 JPY")


# ── 突き合わせの鍵 ───────────────────────────────────────────────────────────
def test_match_key_unique(ab):
    import wom.gui.cost_debugger as cd
    assert cd.key_duplicates(ab["res"]["lines"].frame_all()) == 0
    for b in ab["b"].values():
        assert cd.key_duplicates(b["lines"].frame_all()) == 0
        assert b["affected"] is not None


def test_match_key_duplicate_stops():
    import wom.gui.cost_debugger as cd
    x = pd.read_csv(os.path.join(REPO, "docs", "development", "WOM_Knowledge_Ch1_OneLot_Reconcile_appendix",
                                 "ec_lot_lines_base.csv"), encoding="utf-8-sig")
    dup = pd.concat([x, x.iloc[[0]]], ignore_index=True)
    assert cd.key_duplicates(dup) == 2
    with pytest.raises(cd.LineMatchError, match="一意に突き合わせられません"):
        cd.diff_lines(x, dup)


# ── 条件の一覧と入力の検査 ──────────────────────────────────────────────────────
def test_conditions_of_the_lot(ab):
    import wom.gui.cost_debugger as cd
    res = ab["res"]
    c = cd.lot_conditions(res["records"], res["masters"], LOT_EC)
    assert list(c["kind"][:2]) == ["price_rule", "transfer_price"]
    pr = c.iloc[0]
    assert (pr["label"], pr["target"], pr["value"]) == ("法人間の価格", "WH_JP_Released->DC_SG・COS_Cream", 5000.0)
    assert "E_JP → E_SG" in pr["effective"]
    assert c.iloc[1]["label"] == "工場の移転価格" and c.iloc[1]["value"] == 5000.0
    assert set(c[c["kind"] == "tariff"]["target"]) >= {"WH_JP_Released->DC_SG・COS_Cream"}
    assert "WH_JP_Released->DC_TH・COS_Cream" not in set(c["target"])     # only the lot's edges
    th = cd.lot_conditions(res["records"], res["masters"], LOT_TH)
    assert "課税価格の商品価額" in th[th["kind"] == "transfer_price"].iloc[0]["effective"]


def test_input_check(ab):
    import wom.gui.cost_debugger as cd
    c = cd.lot_conditions(ab["res"]["records"], ab["res"]["masters"], LOT_TH)
    tariff_row = int(c.index[(c["kind"] == "tariff") & (c["target"] == "WH_JP_Released->DC_TH・COS_Cream")][0])
    assert cd.parse_condition_value("price_rule", "-1")[1] == "負の価格は使えません"
    assert cd.parse_condition_value("tariff", "1.5")[1].startswith("税率は 0〜1")
    assert cd.parse_condition_value("tariff", "abc")[1] == "数ではありません"
    assert cd.parse_condition_value("tariff", "0.3") == (0.3, "")
    ch, err, msg = cd.collect_changes(c, {0: "-5", tariff_row: "1.5"})
    assert ch == [] and set(err) == {0, tariff_row} and msg == ""
    ch, err, msg = cd.collect_changes(c, {1: "5000"})                    # the same value
    assert ch == [] and err == {} and msg == cd.NO_CHANGE
    ch, err, msg = cd.collect_changes(c, {tariff_row: "0.3"})
    assert err == {} and ch == [{"kind": "tariff", "key": ("WH_JP_Released->DC_TH", "COS_Cream"), "old": 0.0,
                                 "new": 0.3, "currency": "0〜1"}]


# ── 遅れて返った結果を捨てる ───────────────────────────────────────────────────
def test_late_result_dropped():
    import wom.gui.cost_debugger as cd
    res = {"plan_id": "p1"}
    st = cd.CompareState("p1", res)
    t1 = st.begin()
    assert st.accept(t1, "p1", res)                            # current: shown
    t2 = st.begin()
    assert not st.accept(t2, "p2", res)                        # the plan changed meanwhile
    t3 = st.begin()
    assert not st.accept(t3, "p1", {"plan_id": "p1"})          # the ledger was rebuilt (another result)
    t4 = st.begin()
    st.cancel()                                                # 元に戻す
    assert not st.accept(t4, "p1", res)
    t5 = st.begin()
    t6 = st.begin()                                            # a newer condition
    assert not st.accept(t5, "p1", res) and st.accept(t6, "p1", res)
    t7 = st.begin()
    st.close()                                                 # the window was closed
    assert not st.accept(t7, "p1", res)


# ── R1 1 個あたりの書式 ─────────────────────────────────────────────────────────
def test_per_unit_format():
    from wom.gui.cost_debugger import fmt_amount
    assert [fmt_amount(v, True) for v in (57.5, 34.5, 8128.5, 8098.5, 3020.0)] == \
        ["57.5", "34.5", "8,128.5", "8,098.5", "3,020"]
    assert fmt_amount(72_480 / 24, True) == "3,020" and fmt_amount(34.45, True) == "34.5"
    assert fmt_amount(8128.5) == "8,128" or fmt_amount(8128.5) == "8,129"   # a box stays an integer
    assert fmt_amount(float("nan"), True) == "—"
