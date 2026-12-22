# -*- coding: utf-8 -*-
"""
財務層 第 1 段の計算部 (2)：決済と残高（依頼書 §4 の T01〜T03、T13、T14）。手計算の小さなイベント表で確かめる。
"""
import pytest

from wom.finance import FinanceError
from wom.finance import cash as K
from wom.finance import events as E
from wom.finance import params as P

import pandas as pd

H = ("2027-W01", "2027-W20")


def ev_table(rows):
    """rows: (week, kind, family, amount, lot_id, channel[, cost_item])."""
    out = []
    for i, r in enumerate(rows):
        wk, kind, fam, amt, lot, ch = r[:6]
        out.append({"event_id": f"t:{i + 1:04d}", "case": "t", "week_index": 0, "week": wk, "kind": kind,
                    "family": fam, "amount_hq": float(amt), "lot_id": lot, "line_id": str(i + 1), "src_id": "",
                    "source": "fixed_cost" if kind.startswith("fc_") else "vc", "channel": ch, "scope": "",
                    "price_type": "", "basis": "group", "cost_item": r[6] if len(r) > 6 else ""})
    return pd.DataFrame(out, columns=K.EVENT_COLS)


def params(**kw):
    rows = [{"key": "collect_lag:TH", "value": str(kw.pop("collect", 4)), "nature": "仮定"},
            {"key": "pay_lag:purchase", "value": str(kw.pop("pay", 2)), "nature": "仮定"},
            {"key": "calc_start_week", "value": kw.pop("start", "2027-W01"), "nature": "仮定"},
            {"key": "eval_end_week", "value": kw.pop("end", "2027-W20"), "nature": "仮定"}]
    for k, v in kw.items():
        rows.append({"key": k, "value": str(v), "nature": "仮定"})
    return P.resolve(rows, H)


def t01_events():
    """1,000 lots of 0.1 bought at W01 (paid 2 weeks later); 600 lots sold at W10 for 0.2 each (collected 4 weeks
    later). Cash: −100 from W03, +120 at W14. P&L: 600 × (0.2 − 0.1) = 60. Inventory 400 × 0.1 = 40."""
    rows = [("2027-W01", "acquisition", "purchase", 0.1, f"S:TH:2027-W10:{i:05d}", "TH") for i in range(1000)]
    rows += [("2027-W10", "revenue", "sale", 0.2, f"S:TH:2027-W10:{i:05d}", "TH") for i in range(600)]
    rows += [("2027-W10", "cogs", "sale", 0.1, f"S:TH:2027-W10:{i:05d}", "TH") for i in range(600)]
    return ev_table(rows)


def week_row(r, wk):
    w = r["weekly"]
    return w[w.week == wk].iloc[0]


def test_t01_valley_and_balances():
    r = K.compute(t01_events(), params())
    assert r["computed"], r["reasons"]
    m = r["metrics"]
    assert m["min_balance"] == pytest.approx(-100)
    assert m["min_balance_week"] == "2027-W03"
    assert (m["trough_first_week"], m["trough_last_week"], m["trough_weeks"]) == ("2027-W03", "2027-W13", 11)
    assert m["required_funding"] == pytest.approx(100)
    assert m["recovery_week"] == "2027-W14"
    w14 = week_row(r, "2027-W14")
    assert w14.cum_cf == pytest.approx(20)
    assert w14.cum_profit == pytest.approx(60)
    assert w14.inventory == pytest.approx(40)
    assert w14.cum_profit - w14.cum_cf == pytest.approx(40)       # the difference is the inventory
    assert all(c["ok"] for c in r["checks"].values()), r["checks"]


def test_t02_collection_earlier_shortens_the_valley():
    a = K.compute(t01_events(), params())["metrics"]
    b = K.compute(t01_events(), params(collect=2))["metrics"]       # collected at W12
    assert a["below_weeks"] - b["below_weeks"] == 2
    assert a["trough_weeks"] - b["trough_weeks"] == 2
    assert b["recovery_week"] == "2027-W12"


def test_t03_required_funding_with_opening_cash_and_minimum():
    assert K.compute(t01_events(), params(opening_cash=30))["metrics"]["required_funding"] == pytest.approx(70)
    m = K.compute(t01_events(), params(opening_cash=30, min_cash=20))["metrics"]
    assert m["required_funding"] == pytest.approx(90)
    # 総資金枠 T includes the opening cash: T − B_open is compared with F (直し その 2)
    m = K.compute(t01_events(), params(opening_cash=30, credit_line=80))["metrics"]
    assert (m["credit_margin"], m["credit_judgement"]) == (pytest.approx(-20), "枠を超える")   # 直し その 2：(80 − 30) − 70
    m = K.compute(t01_events(), params(opening_cash=30, min_cash=20, credit_line=80))["metrics"]
    assert m["credit_judgement"] == "枠を超える"


def mc03(**kw):
    """MC03 of the independent review: 1,000 lots of 1,000 yen (D = 1,000,000), opening cash 300,000, M = 0."""
    ev = t01_events()
    ev["amount_hq"] *= 10_000
    return K.compute(ev, params(opening_cash=300_000, **kw))["metrics"]


def test_fix2_g1_g3_total_fund_limit_includes_the_opening_cash():
    m = mc03(credit_line=800_000)                                              # G1：the counter example
    assert m["max_outflow"] == pytest.approx(1_000_000) and m["required_funding"] == pytest.approx(700_000)
    assert m["additional_capacity"] == pytest.approx(500_000)
    assert (m["credit_margin"], m["credit_judgement"]) == (pytest.approx(-200_000), "枠を超える")
    m = mc03(credit_line=1_000_000)                                            # G2：exactly enough
    assert m["additional_capacity"] == pytest.approx(700_000)
    assert (m["credit_margin"], m["credit_judgement"]) == (pytest.approx(0, abs=1e-6), "枠の内")
    m = mc03(credit_line=200_000)                                              # G3：T < B_open, computed, not judged
    assert m["required_funding"] == pytest.approx(700_000)
    assert m["credit_margin"] is None and "総資金枠が期首資金より小さい" in m["credit_judgement"]
    m = mc03()                                                                 # not entered
    assert m["additional_capacity"] is None and m["credit_margin"] is None and "未入力" in m["credit_judgement"]


FC = [{"cost_item": "promo_add:COS_Serum:TH_Distributor:2028-W14", "entity": "E_JP", "paid_start_week": "2028-W14",
       "paid_end_week": "2028-W17", "weekly_amount": "23000", "currency": "JPY", "note": "",
       "payment_week": "2028-W13"}]


def fc_case(fc_rows, start="2028-W10", end="2028-W20"):
    ev, listing, reasons = E.fixed_cost_events(fc_rows, "t", "2028-W01", "JPY")
    ev.insert(0, "event_id", [f"t:{i + 1:06d}" for i in range(len(ev))])
    rows = [{"key": "calc_start_week", "value": start, "nature": "仮定"},
            {"key": "eval_end_week", "value": end, "nature": "仮定"}]
    return ev, listing, reasons, K.compute(ev, P.resolve(rows, ("2028-W01", "2028-W30")), "t", reasons)


def test_t13_additional_cost_paid_once_with_prepaid():
    ev, listing, reasons, r = fc_case(FC)
    assert reasons == [] and r["computed"]
    acc, pay = ev[ev.kind == "fc_accrual"], ev[ev.kind == "fc_payment"]
    assert list(acc.week) == ["2028-W14", "2028-W15", "2028-W16", "2028-W17"]
    assert acc.amount_hq.sum() == 92000
    assert list(pay.week) == ["2028-W13"] and list(pay.amount_hq) == [92000]
    pre = r["weekly"].set_index("week").prepaid_expense
    assert (pre["2028-W12"], pre["2028-W13"], pre["2028-W14"], pre["2028-W17"]) == (0, 92000, 69000, 0)
    assert week_row(r, "2028-W13").cash_flow == -92000
    assert r["metrics"]["additional_cost"] == 92000
    assert all(c["ok"] for c in r["checks"].values()), r["checks"]


def test_t13_blank_payment_week_is_a_reason():
    ev, listing, reasons, r = fc_case([dict(FC[0], payment_week="")])
    assert not r["computed"]
    assert any("支払週（payment_week）が未設定" in x for x in r["reasons"])
    assert len(ev) == 0


def test_t13_payment_outside_the_period():
    # paid before the start: in the opening state (prepaid at the start), not in the period's cash
    ev, listing, reasons, r = fc_case(FC, start="2028-W14")
    assert r["computed"]
    assert r["opening"]["prepaid_expense"] == 92000
    assert r["weekly"].cash_flow.sum() == 0
    st = r["settlements"]
    assert list(st[st.kind == "fc_payment"].status) == [K.ST_BEFORE]
    # paid after the end of the evaluation: pending, accrued at the end
    late = [dict(FC[0], payment_week="2028-W25")]
    ev, listing, reasons, r = fc_case(late, end="2028-W20")
    assert r["metrics"]["pending_out"] == 92000
    assert r["weekly"].accrued_expense.iloc[-1] == 92000


def test_t13_scope_of_fixed_cost_rows():
    rows = [dict(FC[0], cost_item="promo_add:COS_Serum:SG_EC:2028-W14"),       # another channel: listed, out of scope
            dict(FC[0], cost_item="office_rent")]                              # cannot be placed: a reason
    ev, listing, reasons = E.fixed_cost_events(rows, "t", "2028-W01", "JPY")
    assert len(ev) == 0
    assert listing[0]["handling"].startswith("対象外")
    assert listing[1]["handling"] == "範囲を決められない" and len(reasons) == 1
    for bad, word in ((dict(FC[0], weekly_amount=""), "週額が未設定"), (dict(FC[0], currency="USD"), "報告通貨")):
        assert word in E.fixed_cost_events([bad], "t", "2028-W01", "JPY")[2][0]


def test_t14_missing_lag_is_not_computed():
    ev = t01_events()
    rows = [{"key": "pay_lag:purchase", "value": "2", "nature": "仮定"}]
    r = K.compute(ev, P.resolve(rows, H))
    assert not r["computed"]
    assert r["reasons"] == ["回収ラグが未設定：販路 TH（前提 collect_lag:TH。0 週も仮定として書く）"]
    # 0 weeks is an explicit assumption: then it is computed
    rows.append({"key": "collect_lag:TH", "value": "0", "nature": "仮定"})
    assert K.compute(ev, P.resolve(rows, H))["computed"]


@pytest.mark.parametrize("row,word", [
    ({"key": "collect_lag:TH", "value": "", "nature": "仮定"}, "ラグ"),
    ({"key": "collect_lag:TH", "value": "-1", "nature": "仮定"}, "ラグ"),
    ({"key": "credit_line", "value": "-5", "nature": "仮定"}, "資金枠"),
    ({"key": "opening_cash", "value": "1", "nature": ""}, "性質"),
    ({"key": "opening_cash", "value": "1", "nature": "たぶん"}, "性質"),
    ({"key": "unknown", "value": "1", "nature": "仮定"}, "知らない"),
])
def test_params_are_checked(row, word):
    with pytest.raises(FinanceError, match=word):
        P.resolve([row], H)


def test_defaults_are_marked():
    p = P.resolve([], H)
    assert (p.opening_cash, p.min_cash, p.credit_line, p.calc_start, p.eval_end) == (0, 0, None, *H)
    assert {t["key"]: t["nature"] for t in p.table}["opening_cash"] == P.DEFAULT_NATURE
