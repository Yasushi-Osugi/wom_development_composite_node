# -*- coding: utf-8 -*-
"""
財務層 第 1 段の計算部 (1)：台帳の行の選び方とイベント表、道具の出力（依頼書 §4 の T10〜T12、lot_id の読み方）。
小さな Value Chain 台帳を手で作って確かめる（化粧品の実出力での確認は test_cockpit_finance.py の通しの試験）。
"""
import json
import os

import pandas as pd
import pytest

from wom.finance import events as E
from wom.finance import overlay as O
from wom.model.lot_generator import LotIDGenerator

W = ["2027-W01", "2027-W02", "2027-W03", "2027-W04", "2027-W05", "2027-W06"]
COLS = ["line_id", "src_id", "week_index", "week", "product", "lot_id", "entity", "node", "counterparty", "kind",
        "scope", "basis", "family", "price_type", "amount_orig", "currency_orig", "fx_method", "amt_hq", "amt_common",
        "amt_func", "func_currency", "amt_local", "local_currency", "valued", "note"]


def lot(ch, i):
    return f"COS_Serum:{ch}:2027-W04:{i:05d}"


def ledger(extra_th_lots=0):
    """Per lot: purchase 10 (W01), freight 2 (W02, group+entity+v1), management transfer, cogs 12 in three views
    (entity, group, v1 = 30), revenue 40 external (all) and 25 management (v1), expense 3 (W04), observation 50."""
    rows = []

    def add(wk, l, kind, scope, basis, fam, pt, amt):
        rows.append({"line_id": len(rows) + 1, "src_id": f"s{len(rows) + 1}", "week_index": W.index(wk), "week": wk,
                     "product": "COS_Serum", "lot_id": l, "entity": "E_JP", "node": "n", "counterparty": "c",
                     "kind": kind, "scope": scope, "basis": basis, "family": fam, "price_type": pt,
                     "amount_orig": amt, "currency_orig": "JPY", "fx_method": "", "amt_hq": amt, "amt_common": amt,
                     "amt_func": amt, "func_currency": "JPY", "amt_local": amt, "local_currency": "JPY",
                     "valued": True, "note": ""})
    lots = [lot("TH_Distributor", i) for i in range(2 + extra_th_lots)] + [lot("SG_EC", 0)]
    for l in lots:
        add("2027-W01", l, "acquisition", "external", "v1,entity,group", "purchase", "supplier", 10.0)
        add("2027-W02", l, "acquisition", "internal", "v1,entity,group", "freight", "edge", 2.0)
        add("2027-W02", l, "acquisition", "management", "v1", "transfer", "mgmt", 99.0)
        add("2027-W04", l, "cogs", "external", "entity", "sale", "x", 12.0)
        add("2027-W04", l, "cogs", "external", "group", "sale", "x", 12.0)
        add("2027-W04", l, "cogs", "external", "v1", "sale", "x", 30.0)
        add("2027-W04", l, "revenue", "external", "all", "wholesale", "market", 40.0)
        add("2027-W04", l, "revenue", "management", "v1", "transfer", "mgmt", 25.0)
        add("2027-W04", l, "expense", "selling", "v1,entity,group", "marketing_cost", "x", 3.0)
        add("2027-W04", l, "expense", "selling", "v1,entity,group", "tariff", "x", 0.0)      # zero-amount row is kept
        add("2027-W05", l, "observation_sale", "observation", "obs", "consumer", "x", 50.0)
    return pd.DataFrame(rows, columns=COLS)


def write_vc(d, m):
    os.makedirs(d, exist_ok=True)
    m.to_csv(os.path.join(d, "vc_money_lines.csv.gz"), index=False)
    k = E.classify(m)
    rev = m[k == "revenue"].groupby("week").amt_hq.sum()
    cg = m[k == "cogs"].groupby("week").amt_hq.sum()
    ex = m[k == "expense"].groupby("week").amt_hq.sum()
    v3 = pd.DataFrame({"week_index": range(len(W)), "week": W, "in_report": True})
    v3["profit_r2_hq_wk"] = [rev.get(w, 0) - cg.get(w, 0) - ex.get(w, 0) for w in W]
    v3.to_csv(os.path.join(d, "vc_v3_weekly.csv"), index=False)
    return d


PARAMS = [{"key": "collect_lag:TH_Distributor", "value": "2", "nature": "仮定"},
          {"key": "pay_lag:purchase", "value": "1", "nature": "仮定"},
          {"key": "pay_lag:freight", "value": "0", "nature": "仮定"},
          {"key": "pay_lag:marketing_cost", "value": "0", "nature": "仮定"},
          {"key": "pay_lag:tariff", "value": "0", "nature": "仮定"}]


@pytest.mark.parametrize("lid", ["COS_Serum:TH_Distributor:2027-W04:00001", "A:B:2027-W01:00000",
                                 "SKU_X:Retail_A:2026-W53:12345"])
def test_lot_channel_is_the_region_of_lot_generator(lid):
    assert E.lot_channel(lid) == LotIDGenerator.parse(lid)[1]


def test_t10_selection_and_scope(tmp_path):
    vc = E.read_vc(write_vc(str(tmp_path / "vc"), ledger()))
    ev, summ, reasons = E.build(vc, [], "C1", "JPY")
    assert reasons == []
    assert set(ev.channel) == {"TH_Distributor"}
    by = ev.groupby("kind").amount_hq.sum().to_dict()
    assert by == {"acquisition": 24.0, "cogs": 24.0, "expense": 6.0, "revenue": 80.0}    # 2 lots, group view once
    assert (ev.amount_hq == 0).sum() == 2                                                # zero rows kept
    oos = pd.DataFrame(summ["out_of_scope"])
    assert set(oos.channel) == {"SG_EC"} and oos.n.sum() == 11
    kinds_not = {(x["kind"], x["basis"]) for x in summ["not_events"]}
    assert {("cogs", "entity"), ("cogs", "v1"), ("acquisition", "v1"), ("revenue", "v1"),
            ("observation_sale", "obs")} <= kinds_not
    cc = E.company_report_check(vc)
    assert cc["ok"] and cc["p0_from_lines"] == pytest.approx(3 * (40 - 12 - 3))
    sp = E.scope_profit_check(vc, ev)
    assert sp["ok"] and sp["profit_events"] == pytest.approx(2 * 25)


def test_t10_t11_checks_on_the_tool_output(tmp_path):
    d = write_vc(str(tmp_path / "vc"), ledger())
    res = O.compare([{"case": "C1", "name": "基準", "vc_dir": d, "params": PARAMS}], "JPY")
    c = res["checks"]["cases"]["C1"]
    assert res["checks"]["ok"], c
    for k in ("T10b_settlement_coverage", "T10c_profit_minus_cash_equals_balances", "T10c_balances_recounted",
              "T11_profit_duplicates", "T11_cash_duplicates"):
        assert c[k]["ok"], k
    s = res["summary"].iloc[0]
    # purchase paid W02, freight paid W02, revenue (W04) collected at W06, expense paid at W04
    assert s.max_outflow == pytest.approx(2 * (10 + 2) + 2 * 3)
    assert s.max_outflow_week == "2027-W05" or s.max_outflow_week == "2027-W04"
    assert s.recovery_week == "2027-W06"


def test_t11_duplicated_line_is_caught(tmp_path):
    m = ledger()
    m = pd.concat([m, m[m.line_id == 1]], ignore_index=True)       # the same ledger line twice
    d = write_vc(str(tmp_path / "vc"), m)
    res = O.compare([{"case": "C1", "vc_dir": d, "params": PARAMS}], "JPY")
    assert not res["checks"]["cases"]["C1"]["T11_profit_duplicates"]["ok"]
    assert not res["checks"]["ok"]


def test_intercompany_in_scope_is_a_reason(tmp_path):
    m = ledger()
    m.loc[m.line_id == 2, "scope"] = "intercompany"
    d = write_vc(str(tmp_path / "vc"), m)
    r = O.compare([{"case": "C1", "vc_dir": d, "params": PARAMS}], "JPY")["results"][0]
    assert not r["computed"] and "法人間" in r["reasons"][0]


def test_t12_overlay_outputs_are_reproducible(tmp_path):
    d1 = write_vc(str(tmp_path / "a"), ledger())
    d2 = write_vc(str(tmp_path / "b"), ledger(extra_th_lots=1))
    fc = [{"cost_item": "promo_add:COS_Serum:TH_Distributor:2027-W03", "entity": "E_JP",
           "paid_start_week": "2027-W03", "paid_end_week": "2027-W04", "weekly_amount": "5", "currency": "JPY",
           "payment_week": "2027-W02"}]
    cases = [{"case": "A", "vc_dir": d1, "params": PARAMS}, {"case": "A2", "vc_dir": d1, "params": PARAMS},
             {"case": "B", "vc_dir": d2, "fixed_cost": fc, "params": PARAMS}]
    outs = []
    for k in ("o1", "o2"):
        res = O.compare(cases, "JPY")
        O.write_outputs(res, str(tmp_path / k))
        outs.append(res)
    for f in O.OUT_FILES:
        a, b = (open(tmp_path / k / f, "rb").read() for k in ("o1", "o2"))
        assert a == b, f                         # the same inputs give the same files (the png too)
    t12 = json.load(open(tmp_path / "o1" / "fin_checks.json", encoding="utf-8"))["overlay"]["T12"]
    assert t12["ok"] and t12["same_premises"] and t12["same_weeks"] and t12["graph_min_equals_summary"]
    assert t12["duplicated_inputs"] == [{"cases": ["A", "A2"], "curves_equal": True}]
    s = outs[0]["summary"].set_index("case")
    assert s.loc["B", "additional_cost"] == 10 and s.loc["B", "delta_delivered_lots"] == 1
    assert s.loc["B", "incremental_profit_scope"] == pytest.approx(25 - 10)
    assert s.loc["B", "first_payment_week"] == "2027-W02"
    sc = pd.read_csv(tmp_path / "o1" / "fin_scope.csv")
    assert {"前提", "含む行（イベント）", "含まない行（同じ範囲）", "対象外（範囲外の販路）", "案の追加費用", "期首状態",
            "期末", "含まれない費目", "注意書き"} <= set(sc.section)


def test_t12_different_premises_are_not_overlaid(tmp_path):
    d = write_vc(str(tmp_path / "a"), ledger())
    res = O.compare([{"case": "A", "vc_dir": d, "params": PARAMS},
                     {"case": "B", "vc_dir": d, "params": PARAMS + [{"key": "credit_line", "value": "100",
                                                                     "nature": "仮定"}]}], "JPY")
    assert res["overlay_reasons"] and "資金枠" in res["overlay_reasons"][0]
    assert not res["checks"]["overlay"]["T12"]["same_premises"]


def test_tool_command_line(tmp_path):
    from tools import finance_cash as T
    d = write_vc(str(tmp_path / "a"), ledger())
    pf = tmp_path / "p.csv"
    pd.DataFrame(PARAMS).assign(source="", reason="").to_csv(pf, index=False)
    assert T.main(["--case", f"基準={d}", "--params", str(pf), "--hq-currency", "JPY", "--out",
                   str(tmp_path / "o")]) == 0
    assert all(os.path.exists(tmp_path / "o" / f) for f in O.OUT_FILES)
    assert T.main(["--case", f"基準={d}", "--hq-currency", "JPY", "--out", str(tmp_path / "o2")]) == 2   # no lags
    assert T.main(["--case", f"基準={d}", "--out", str(tmp_path / "o3")]) == 1                            # no currency


# ── 直し その 1（F1〜F5） ─────────────────────────────────────────────────
FC_B = [{"cost_item": "promo_add:COS_Serum:TH_Distributor:2027-W03", "entity": "E_JP",
         "paid_start_week": "2027-W03", "paid_end_week": "2027-W04", "weekly_amount": "5", "currency": "JPY",
         "payment_week": "2027-W02"}]


def test_f1_trough_after_payment_from_the_common_week(tmp_path):
    """Measured from the earliest payment week of the overlaid cases; the base (no cost) gets a value too."""
    d1 = write_vc(str(tmp_path / "a"), ledger())
    d2 = write_vc(str(tmp_path / "b"), ledger(extra_th_lots=1))
    res = O.compare([{"case": "A", "vc_dir": d1, "params": PARAMS},
                     {"case": "B", "vc_dir": d2, "fixed_cost": FC_B, "params": PARAMS}], "JPY")
    s = res["summary"].set_index("case")
    assert (s.loc["A", "first_payment_week"], s.loc["B", "first_payment_week"]) == ("", "2027-W02")
    for c in ("A", "B"):
        assert s.loc[c, "post_payment_from_week"] == "2027-W02" and s.loc[c, "post_payment_reason"] == ""
        w = next(r for r in res["results"] if r["case"] == c)["result"]["weekly"]
        tail = w[w.week >= "2027-W02"]
        k = tail.balance.idxmin()
        assert s.loc[c, "post_payment_trough"] == pytest.approx(tail.balance.min())
        assert s.loc[c, "post_payment_trough_week"] == w.week[k]
    # no case with an additional cost: blank and the reason
    res = O.compare([{"case": "A", "vc_dir": d1, "params": PARAMS}, {"case": "B", "vc_dir": d2, "params": PARAMS}],
                    "JPY")
    s = res["summary"].set_index("case")
    for c in ("A", "B"):
        assert pd.isna(s.loc[c, "post_payment_trough"]) and s.loc[c, "post_payment_from_week"] == ""
        assert s.loc[c, "post_payment_reason"] == O.NO_PAYMENT_REASON
    from wom.cockpit import compare_view_model as V
    tb = V.cash_table(res).set_index("指標")
    assert O.NO_PAYMENT_REASON in tb.loc["販促などの支払の後の谷（円）"].iloc[0]


def test_f2_unconfirmed_values_are_listed_until_entered(tmp_path):
    from wom.cockpit import compare_view_model as V
    d = write_vc(str(tmp_path / "a"), ledger())
    res = O.compare([{"case": "A", "vc_dir": d, "params": PARAMS}], "JPY")
    un = res["scope"][res["scope"].section == O.UNCONFIRMED]
    assert set(un["item"]) == {"期首資金", "最低維持資金", "総資金枠（期首資金を含む）", "計算の開始週", "評価期間の終わりの週"}
    assert (un.nature == "既定").all()
    lines = V.cash_unconfirmed(res)
    assert "期首資金：0（A）" in lines
    assert V.cash_notes(res)[0].startswith("⚠ まだ確認していない値（既定）")
    entered = PARAMS + [{"key": k, "value": v, "nature": "仮定"} for k, v in
                        (("opening_cash", "0"), ("min_cash", "0"), ("credit_line", "30"), ("calc_start_week", "2027-W01"),
                         ("eval_end_week", "2027-W06"))]
    res = O.compare([{"case": "A", "vc_dir": d, "params": entered}], "JPY")
    assert not (res["scope"].section == O.UNCONFIRMED).any() and V.cash_unconfirmed(res) == []
    O.write_outputs(res, str(tmp_path / "o"))
    sc = pd.read_csv(tmp_path / "o" / "fin_scope.csv")
    assert O.UNCONFIRMED not in set(sc.section)


def test_f3_start_at_a_later_week_moves_the_past_into_the_opening_state(tmp_path):
    d = write_vc(str(tmp_path / "a"), ledger())
    res = O.compare([{"case": "A", "vc_dir": d, "params": PARAMS}], "JPY")
    assert res["results"][0]["params"].calc_start == W[0]                    # default: the first planning week
    later = PARAMS + [{"key": "calc_start_week", "value": "2027-W03", "nature": "仮定"}]
    res = O.compare([{"case": "A", "vc_dir": d, "params": later}], "JPY")
    r = res["results"][0]
    o = r["result"]["opening"]
    assert o["events_before_start"] > 0 and o["inventory"] > 0
    assert res["checks"]["ok"]
    assert r["result"]["weekly"].check_diff.abs().max() <= 1e-6              # T10 (c)


def test_f4_colour_by_case_id():
    assert O.case_color("C01") == O.COLORS[0] and O.case_color("C03") == O.COLORS[2]
    assert O.case_color("C09") == O.COLORS[0]
    assert O.case_color("small") == O.case_color("small")                    # a name: stable


def _legend_touches(fig, az, leg):
    """Rendered check: the legend box against the drawn polylines and horizontal lines of the axes."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    FigureCanvasAgg(fig).draw()
    r = fig.canvas.get_renderer()
    bb = leg.get_window_extent(r)
    for ln in az.get_lines():
        xy = ln.get_transform().transform(ln.get_xydata()) if ln.get_xydata().size else []
        if len(xy) == 2 and xy[0][1] == xy[1][1] and ln.get_xdata()[0] == 0 and ln.get_xdata()[-1] == 1:
            if bb.y0 - 2 <= xy[0][1] <= bb.y1 + 2:                       # axhline
                return True
            continue
        if len(xy) < 2:
            continue
        for k in range(len(xy) - 1):
            for t in [i / 8 for i in range(9)]:
                x = xy[k][0] + (xy[k + 1][0] - xy[k][0]) * t
                y = xy[k][1] + (xy[k + 1][1] - xy[k][1]) * t
                if bb.x0 - 2 <= x <= bb.x1 + 2 and bb.y0 - 2 <= y <= bb.y1 + 2:
                    return True
    return False


@pytest.mark.parametrize("n", [3, 4])
def test_f5_lowest_value_notes_touch_no_line(tmp_path, n):
    from matplotlib.figure import Figure
    d = [write_vc(str(tmp_path / f"v{i}"), ledger(extra_th_lots=i)) for i in range(n)]
    p = PARAMS + [{"key": "credit_line", "value": "30", "nature": "仮定"}]
    res = O.compare([{"case": f"C{i + 1:02d}", "vc_dir": d[i], "params": p,
                      "fixed_cost": FC_B if i else []} for i in range(n)], "JPY")
    for footer, size in ((False, (9, 3.6)), (True, (12, 6.8))):
        fig = Figure(figsize=size, dpi=90)
        O.draw(fig, res, footer=footer)
        az = fig.axes[1]
        leg = az.get_legend()
        assert leg is not None and len(leg.get_texts()) == n
        assert not _legend_touches(fig, az, leg), (footer, leg.wom_loc)


# ── 直し その 2：総資金枠（期首資金を含む） ─────────────────────────────────────
def _fund_line(fig, k=0):
    """(the y of the 総資金枠 line, its label) on the k-th axes; None when there is no such line."""
    for ln in fig.axes[k].get_lines():
        if ln.get_linestyle() == "--":
            return ln.get_ydata()[0], ln.get_label()
    return None


@pytest.mark.parametrize("opening, mincash, limit, basis, y, formula", [
    (0, 0, 800_000, None, -800_000, "最低維持資金 − 総資金枠"),                      # as before
    (300_000, 0, 800_000, "cum_cf", -800_000, "最低維持資金 − 総資金枠"),
    (300_000, 0, 800_000, "balance", -500_000, "最低維持資金 −（総資金枠 − 期首資金）"),
    (300_000, 0, 800_000, None, -500_000, "最低維持資金 −（総資金枠 − 期首資金）"),       # the default shows the balance
    (300_000, 200_000, 800_000, "cum_cf", -600_000, "最低維持資金 − 総資金枠"),
    (300_000, 200_000, 800_000, "balance", -300_000, "最低維持資金 −（総資金枠 − 期首資金）")])
def test_fix2_g4_line_of_the_total_fund_limit(tmp_path, opening, mincash, limit, basis, y, formula):
    from matplotlib.figure import Figure
    d = write_vc(str(tmp_path / "a"), ledger())
    p = PARAMS + [{"key": k, "value": str(v), "nature": "仮定"} for k, v in
                  (("opening_cash", opening), ("min_cash", mincash), ("credit_line", limit))]
    res = O.compare([{"case": "C01", "vc_dir": d, "params": p}], "JPY")
    fig = Figure(figsize=(9, 3.6), dpi=90)
    plotted = O.draw(fig, res, basis=basis)
    got, label = _fund_line(fig)
    assert got == pytest.approx(y) and _fund_line(fig, 1)[0] == pytest.approx(y)
    assert "期首資金を含む" in label and formula in label.replace("\n", "")
    w = res["results"][0]["result"]["weekly"]
    shown = basis or ("cum_cf" if opening == 0 else "balance")
    assert list(plotted["C01"][1]) == pytest.approx(w[shown].tolist())
    # the distance from the lowest point to the line is the margin of the table, whichever is drawn
    m = res["results"][0]["result"]["metrics"]
    if m["required_funding"] > 0:
        assert min(plotted["C01"][1]) - got == pytest.approx(m["credit_margin"])


def test_fix2_g3_no_line_and_the_reason_when_the_limit_is_below_the_opening_cash(tmp_path):
    from matplotlib.figure import Figure
    d = write_vc(str(tmp_path / "a"), ledger())
    p = PARAMS + [{"key": k, "value": v, "nature": "仮定"} for k, v in
                  (("opening_cash", "300000"), ("credit_line", "200000"))]
    res = O.compare([{"case": "C01", "vc_dir": d, "params": p}], "JPY")
    fig = Figure(figsize=(9, 3.6), dpi=90)
    O.draw(fig, res)
    assert _fund_line(fig) is None
    sc = res["scope"]
    assert (sc[(sc.section == "総資金枠の判定") & (sc["item"] == "判定")].value.iloc[0]
            == "判定しない：総資金枠が期首資金より小さい")
    from wom.cockpit import compare_view_model as V
    tb = V.cash_table(res).set_index("指標")
    assert "総資金枠が期首資金より小さい" in tb.loc["総資金枠の判定"].iloc[0]
