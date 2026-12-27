# -*- coding: utf-8 -*-
"""
財務層 第 2 段 段 2：固定費と投資（依頼書 段 2、受入 B1〜B5）。手計算の期待値（Claude君）で確かめる。
"""
import pytest

from wom.finance import commitments as CM
from wom.finance import increment as I

from test_finance_increment import ALT, BASE, RAISE, prm, vc_of

INV = {"investment_id": "INV1", "decide_week": "2027-W08", "payment_week": "2027-W10", "use_start_week": "2027-W14",
       "use_weeks": "52", "amount": "1040000", "residual": "0", "currency": "JPY", "nature": "仮定", "source": "試験",
       "note": ""}
FIXED = {"cost_item": "rent", "kind": "固定費", "start_week": "2027-W01", "end_week": "2027-W04",
         "weekly_amount": "1000", "currency": "JPY", "stop_weeks": "2", "cancel_fee": "0", "category": "not_in_p0",
         "nature": "仮定", "source": "試験", "note": ""}
TERMS = {"cost_item": "planned_output_raise", "kind": "追加費用", "start_week": "", "end_week": "", "weekly_amount": "",
         "currency": "", "stop_weeks": "4", "cancel_fee": "100000", "category": "", "nature": "仮定", "source": "試験",
         "note": ""}


def res(lines, fc=(), commits=(), invs=(), notice=None, **kw):
    return I.case_result("C", "", list(fc), prm(eval_end_week="2027-W30", **kw), "JPY", vc=vc_of(lines),
                         commit_rows=list(commits), invest_rows=list(invs), notice_weeks=notice)


def wk(r, w):
    t = r["result"]["weekly"]
    return t[t.week == w].iloc[0]


def test_b1_investment_depreciation_cash_and_asset():
    r = res([], invs=[INV])
    assert r["computed"], r["reasons"]
    w23 = wk(r, "2027-W23")
    assert w23.depreciation == pytest.approx(20000)
    assert -w23.cum_profit == pytest.approx(200000)                    # 償却の累計
    assert w23.cum_cf == pytest.approx(-1040000)
    assert w23.fixed_asset == pytest.approx(840000)
    assert abs(r["result"]["weekly"].check_diff).max() < 1e-6       # 照合の差 0
    assert wk(r, "2027-W10").investment_payment == pytest.approx(1040000)
    assert r["depreciation_window"] == pytest.approx(17 * 20000)      # W14〜W30


def test_b2_before_use_starts():
    r = res([], invs=[INV])
    w13 = wk(r, "2027-W13")
    assert w13.cum_profit == 0 and w13.depreciation == 0
    assert w13.fixed_asset == pytest.approx(1040000)
    assert wk(r, "2027-W09").fixed_asset == 0


def test_b3_stop_cost_and_its_cap():
    s = CM.stop_cost(46000, 8, 4, 100000, remaining_weeks=88)
    assert s["value"] == pytest.approx(652000) and not s["capped"]
    s = CM.stop_cost(46000, 8, 4, 100000, remaining_weeks=5)
    assert s["value"] == pytest.approx(230000) and s["capped"]   # 最後まで続けた額で頭打ち（解約の追加払いは無い。GPT-MC君の値）
    s = CM.stop_cost(46000, 8, 4, 100000, remaining_weeks=13)
    assert s["value"] == pytest.approx(598000) and s["capped"]   # 解約（652,000）より、続けるほうが安い
    r = res(ALT, fc=[dict(RAISE, paid_start_week="2027-W01", paid_end_week="2027-W20")], commits=[TERMS], notice=8)
    t = r["commitment_table"].iloc[0]
    assert t.stop_cost == pytest.approx(100000 * 12 + 100000) and t.amount_to_end == pytest.approx(2000000)


def test_b4_a_cost_already_in_p0_stops_as_double():
    for row in (dict(FIXED, category="selling"), dict(FIXED, cost_item="selling")):
        r = res(ALT, commits=[row], **{"pay_lag:rent": 0})
        assert not r["computed"] and "二重" in r["reasons"][0], r["reasons"]


def test_b5_blank_stop_weeks_or_residual_is_unset_not_zero():
    r = res(ALT, commits=[dict(FIXED, stop_weeks="", cancel_fee="")], notice=8, **{"pay_lag:rent": 0})
    t = r["commitment_table"].iloc[0]
    assert t.stop_weeks == "未設定" and t.cancel_fee == "未設定" and t.stop_cost is None
    assert t.stop_cost_status.startswith("未設定")
    r = res([], invs=[dict(INV, residual="")])
    assert not r["computed"] and any("残存額が未設定" in x for x in r["reasons"])


def test_fixed_cost_enters_the_operating_profit_and_cash():
    r = res(ALT, commits=[FIXED], **{"pay_lag:rent": 1})
    assert r["computed"], r["reasons"]
    assert r["fixed_cost_window"] == pytest.approx(4000)
    assert r["operating_profit_window"] == pytest.approx(r["p0_window"] - 4000)
    st = r["result"]["settlements"]
    assert st[st.source == "commitment"].settle_week.tolist() == ["2027-W02", "2027-W03", "2027-W04", "2027-W05"]


def test_fixed_cost_needs_its_pay_lag():
    r = res(ALT, commits=[FIXED])
    assert not r["computed"] and any("pay_lag:rent" in x for x in r["reasons"])


def test_the_same_amount_is_not_held_in_two_places():
    r = res(ALT, fc=[RAISE], commits=[dict(TERMS, weekly_amount="46000")])
    assert not r["computed"] and "2 か所" in r["reasons"][0]
    r = res(ALT, fc=[RAISE], commits=[dict(FIXED, cost_item="planned_output_raise")])
    assert not r["computed"] and "2 か所" in r["reasons"][0]
    r = res(ALT, commits=[TERMS])                                   # 追加費用の行が無い
    assert not r["computed"] and "fixed_cost.csv" in r["reasons"][0]


def test_increment_with_investment_and_fixed_cost_reconciles():
    base = res(BASE, **{"pay_lag:rent": 0})
    alt = res(ALT, fc=[RAISE], commits=[FIXED], invs=[INV], **{"pay_lag:rent": 0})
    inc = I.increment(base, alt)
    assert inc["computed"], inc["reasons"]
    m = inc["metrics"]
    assert m["depreciation_window"] == pytest.approx(17 * 20000)
    assert m["operating_profit_window"] == pytest.approx(295 - 300000 - 4000 - 17 * 20000)
    assert m["incremental_profit"] == pytest.approx(m["operating_profit_window"])
    assert inc["checks"]["ok"], inc["checks"]
