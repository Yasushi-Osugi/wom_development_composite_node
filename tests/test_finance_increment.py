# -*- coding: utf-8 -*-
"""
財務層 第 2 段 段 1：増産の費用を資金に入れる（依頼書 段 1、受入 A1〜A6）。手計算の小さな台帳で確かめる。
実データ（化粧品の 3 案）での確認は docs/development/WOM_FinancialLayer_Stage2_JudgmentTrial_appendix/stage1_run.py。
"""
import os
import shutil

import numpy as np
import pandas as pd
import pytest

from wom.finance import cash as K
from wom.finance import increment as I
from wom.finance import params as P
from wom.finance.weeks import week_ord, week_range

H = ("2027-W01", "2027-W20")
WEEKS = week_range(*H)
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RAISE = {"cost_item": "planned_output_raise", "entity": "E_JP", "paid_start_week": "2027-W10",
         "paid_end_week": "2027-W12", "weekly_amount": "100000", "currency": "JPY", "note": ""}


def prm(**kw):
    rows = [{"key": "collect_lag:X", "value": "4", "nature": "仮定"},
            {"key": "collect_lag:Y", "value": "4", "nature": "仮定"},
            {"key": "pay_lag:purchase", "value": "2", "nature": "仮定"},
            {"key": "pay_lag:selling", "value": "0", "nature": "仮定"}]
    if kw.pop("raise_lag", True):
        rows.append({"key": "pay_lag:planned_output_raise", "value": str(kw.pop("lag", 2)), "nature": "仮定"})
    for k, v in kw.items():
        rows.append({"key": k, "value": str(v), "nature": "仮定"})
    return rows


def line(i, lot, wk, kind, scope, basis, fam, amt):
    return {"line_id": i, "lot_id": lot, "kind": kind, "scope": scope, "basis": basis, "family": fam,
            "price_type": "", "amt_hq": float(amt), "week": wk, "week_index": week_ord(wk) - week_ord(H[0]),
            "src_id": ""}


def lot_lines(start, lot, wk_buy, wk_sell, price=100.0, cost=60.0, sell_exp=5.0):
    return [line(start, lot, wk_buy, "acquisition", "external", "group", "purchase", cost),
            line(start + 1, lot, wk_sell, "revenue", "external", "all", "sale", price),
            line(start + 2, lot, wk_sell, "cogs", "external", "group", "sale", cost),
            line(start + 3, lot, wk_sell, "expense", "selling", "group", "selling", sell_exp),
            # 法人間：グループ内で消える（入れない）
            line(start + 4, lot, wk_buy, "revenue", "intercompany", "entity", "transfer", 80),
            line(start + 5, lot, wk_buy, "acquisition", "intercompany", "entity", "transfer", 80)]


LINE_COLS = ["line_id", "lot_id", "kind", "scope", "basis", "family", "price_type", "amt_hq", "week", "week_index",
             "src_id"]


def vc_of(lines):
    m = pd.DataFrame(lines, columns=LINE_COLS)
    g = m[m.scope != "intercompany"]
    prof = {}
    for _i, r in g.iterrows():
        s = 1 if r.kind == "revenue" else (-1 if r.kind in ("cogs", "expense") else 0)
        prof[r.week] = prof.get(r.week, 0.0) + s * r.amt_hq
    v3 = pd.DataFrame({"week": WEEKS, "week_index": range(len(WEEKS)), "in_report": True,
                       "profit_r2_hq_wk": [prof.get(w, 0.0) for w in WEEKS]})
    info = {"vc_dir": "", "horizon": H, "horizon_start_index": 0, "report_start": H[0],
            "p0_report": float(v3.profit_r2_hq_wk.sum()), "run_info": {}}
    return {"lines": m, "v3": v3, "info": info}


BASE = lot_lines(1, "S:X:2027-W05:00001", "2027-W02", "2027-W05")
ALT = BASE + lot_lines(101, "S:Y:2027-W12:00001", "2027-W09", "2027-W12", price=400.0, cost=100.0)


def result(name, lines, fc, rows):
    return I.case_result(name, "", fc, rows, "JPY", vc=vc_of(lines))


def test_a1_raise_cost_paid_weekly_after_the_lag():
    """週 10 万円 × W10〜W12、支払ラグ 2 週 → W12〜W14 に 10 万円ずつ。合計 30 万円、W11 までは 0。"""
    r = result("C", [], [RAISE], prm())
    assert r["computed"], r["reasons"]
    st = r["result"]["settlements"]
    assert st[["week", "settle_week", "amount_hq"]].values.tolist() == [
        ["2027-W10", "2027-W12", 100000.0], ["2027-W11", "2027-W13", 100000.0], ["2027-W12", "2027-W14", 100000.0]]
    w = r["result"]["weekly"].set_index("week")
    assert (w.loc[:"2027-W11", "cash_flow"] == 0).all()
    assert w.loc["2027-W14", "cum_cf"] == pytest.approx(-300000)
    assert w.loc["2027-W12", "cum_profit"] == pytest.approx(-300000)          # 損益は発生の週
    assert w.loc["2027-W11", "accrued_expense"] == pytest.approx(200000)       # 未払：発生 − 支払
    assert all(c["ok"] for c in r["result"]["checks"].values())


def test_a2_same_case_increment_is_zero():
    a, b = result("C01", ALT, [RAISE], prm()), result("C02", ALT, [RAISE], prm())
    inc = I.increment(a, b)
    assert inc["computed"], inc["reasons"]
    w = inc["weekly"]
    for c in I.SERIES + ["cost_accrual", "cost_payment", "check_diff"]:
        assert (w[c] == 0).all(), c
    assert inc["checks"]["ok"]


def test_a3_a4_increment_profit_and_reconciliation():
    base, alt = result("C01", BASE, [], prm(credit_line=1000000)), result("C02", ALT, [RAISE], prm(credit_line=1000000))
    inc = I.increment(base, alt)
    assert inc["computed"], inc["reasons"]
    m = inc["metrics"]
    # 追加の lot：400 − 100 − 5 ＝ 295、確保費 300,000 → 増分の損益 −299,705
    assert m["delta_p0_window"] == pytest.approx(295)
    assert m["additional_cost_window"] == pytest.approx(300000)
    assert m["incremental_profit"] == pytest.approx(295 - 300000)
    assert inc["checks"]["A3_profit_equals_dP0_minus_cost"]["ok"]
    assert inc["checks"]["A4_profit_minus_cash_equals_balances"]["ok"]
    assert np.abs(inc["weekly"].check_diff).max() < 1e-6
    # 資金：W11 に仕入 −100、W12 に販売費 −5、W12〜W14 に確保費 −100,000 ずつ、W16 に回収 +400
    w = inc["weekly"].set_index("week")
    assert w.loc["2027-W11", "cash_flow"] == pytest.approx(-100)
    assert w.loc["2027-W14", "cum_cf"] == pytest.approx(-100 - 5 - 300000)     # 販売費 5 は W12 に払う
    assert w.loc["2027-W16", "cum_cf"] == pytest.approx(-300105 + 400)
    assert m["required_funding"] == pytest.approx(300105)
    assert m["credit_judgement"] == "枠内"


def test_different_premises_are_not_compared():
    inc = I.increment(result("C01", BASE, [], prm()), result("C02", ALT, [RAISE], prm(credit_line=1000000)))
    assert not inc["computed"] and "共通の前提" in inc["reasons"][0]


def test_intercompany_lines_are_left_out_and_counted():
    r = result("C02", ALT, [], prm())
    assert r["summary"]["intercompany_excluded"] == {"n": 4, "amount": 320.0}
    assert not (r["events"].scope == "intercompany").any()
    inc = I.increment(result("C01", BASE, [], prm()), r)
    assert inc["checks"]["no_intercompany_in_increment"]["ok"]


def test_a5_missing_raise_lag_is_not_computed():
    r = result("C02", ALT, [RAISE], prm(raise_lag=False))
    assert not r["computed"]
    assert any("pay_lag:planned_output_raise" in x for x in r["reasons"])
    inc = I.increment(result("C01", BASE, [], prm(raise_lag=False)), r)
    assert not inc["computed"] and I.p09_line(inc) is None


def test_cost_row_without_amount_or_in_another_currency_is_not_computed():
    for bad, word in ((dict(RAISE, weekly_amount=""), "週額が未設定"), (dict(RAISE, currency="USD"), "通貨")):
        r = result("C02", ALT, [bad], prm())
        assert not r["computed"] and any(word in x for x in r["reasons"])


def test_cost_row_with_payment_week_keeps_the_stage1_form():
    r = result("C02", ALT, [dict(RAISE, payment_week="2027-W09")], prm())
    st = r["result"]["settlements"]
    fc = st[st.source == "fixed_cost"]
    assert fc[["kind", "settle_week", "amount_hq"]].values.tolist() == [["fc_payment", "2027-W09", 300000.0]]


def test_a6_p09_and_the_decision_network(tmp_path):
    from tools import decision_network_check as D
    from tools import finance_increment as T
    base = result("C01", BASE, [], prm())
    F = I.increment(base, result("C02", ALT, [RAISE], prm()))["metrics"]["required_funding"]
    got = {}
    for tag, credit in (("minus1", F - 1), ("equal", F)):
        inc = I.increment(result("C01", BASE, [], prm(credit_line=int(credit))),
                          result("C02", ALT, [RAISE], prm(credit_line=int(credit))))
        line_ = I.p09_line(inc)
        folder = tmp_path / tag
        shutil.copytree(os.path.join(REPO, "docs", "decisions"), folder)
        row = T.p09_row(line_, "docs/decisions/README.md", "2026-12-28")
        assert T.append_state(str(folder), row)
        assert not T.append_state(str(folder), row)                 # 同じ行は 2 度書かない
        res = D.check(D.load(str(folder)), "2026-12-28")
        got[tag] = (row["state"], any(i == "N11" and link == "L17" for i, link, _d, _w in res["見直す"]))
    assert got == {"minus1": ("枠を超える", True), "equal": ("枠内", False)}
