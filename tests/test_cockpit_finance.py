# -*- coding: utf-8 -*-
"""
財務層 第 1 段：コックピットの資金の区画（依頼書 §4 の T08・T13 の画面側・T15〜T17）。

速いテストは、化粧品の写しの作業に施策の記録の案（現状維持・小規模の販促＋追加費用）を置き、cases・case_actions・画面の
ダイアログの操作を呼ぶ（計画は回さない）。遅いテストは 3 案を実行し、画面の資金の区画の値が道具の 3 案の出力と同じこと、
谷の週の内訳の合計が累積 CF になること、3 つ目の案が資金の区画だけに出ることを確かめる。
"""
import os
import shutil

import pandas as pd
import pytest

from wom.cockpit import case_actions as A
from wom.cockpit import case_runner as R
from wom.cockpit import cases as C
from wom.cockpit import compare_view_model as V
from wom.finance import overlay as O

import test_demand_measure_log as B
from test_cockpit_compare_view_model import _tk_root

PROMO = {"start_week": "2028-W14", "end_week": "2028-W17", "ratio": "1.5"}
BIG = {"start_week": "2028-W14", "end_week": "2028-W21", "ratio": "1.75"}
COMMON = {"opening_cash": "0", "min_cash": "0", "credit_line": "5000000"}
LAGS = {"collect_lag:TH_Distributor": "8", "pay_lag:purchase": "4", "pay_lag:conversion_cost": "0",
        "pay_lag:freight": "0", "pay_lag:tariff": "0", "pay_lag:warehouse_cost": "0", "pay_lag:marketing_cost": "0"}


def _vals(d, nature="仮定"):
    return {k: {"value": v, "nature": nature, "source": "試験", "reason": "演技と同じ"} for k, v in d.items()}


def _promo_case(ws, base, name, promo, amount):
    cid = C.copy_case(ws, base, name)
    rows = A.promo_add_rows(ws, cid, "COS_Serum", "TH_Distributor", promo, False).data["rows"]
    C.add_measure_rows(ws, cid, rows, cost={"mode": "amount", "weekly_amount": amount, "currency": "JPY"})
    return cid


@pytest.fixture
def ws(tmp_path):
    """C01 元, C02 現状維持（施策の記録）, C03 小規模（販促＋追加費用 125,000 円／週、支払週は未設定）."""
    w = str(tmp_path / "ws")
    C.create_workspace(w, B.COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    base = C.copy_case(w, "C01", "現状維持")
    log = str(tmp_path / "plan_measure_log.csv")
    B.write_log(log, B.cosmetics_log_rows())
    C.set_measure_log(w, base, log)
    _promo_case(w, base, "小規模", PROMO, "125000")
    return w


ITEM = "promo_add:COS_Serum:TH_Distributor:2028-W14"


def test_payment_week_is_set_checked_and_recorded(ws):
    assert "payment_week" not in C.read_fixed_cost(ws, "C03")[0]            # no column yet: rows read as before
    r = A.set_payment_week(ws, "C03", ITEM, "2028-W13")
    assert r.ok, r.message
    assert C.read_fixed_cost(ws, "C03")[0]["payment_week"] == "2028-W13"
    ch = C.read_case(ws, "C03")["changes"][-1]
    assert (ch["what"], ch["cost_item"], ch["before"], ch["after"]) == ("payment_week", ITEM, "", "2028-W13")
    assert not A.set_payment_week(ws, "C03", ITEM, "2028-13").ok             # not a week label
    assert not A.set_payment_week(ws, "C03", "nothing", "2028-W13").ok      # no such row
    assert A.set_payment_week(ws, "C03", ITEM, "").ok                       # blank = 未設定 again
    assert C.read_fixed_cost(ws, "C03")[0].get("payment_week", "") == ""


def test_t08_payment_week_does_not_touch_the_comparison_inputs(ws):
    """The comparison's cost hash and its cost plan do not see the payment week (existing outputs unchanged)."""
    h0 = C.fixed_cost_hash(ws, "C03")
    p = C._fixed_cost_path(ws, "C03")
    raw0 = open(p, "rb").read()
    assert b"payment_week" not in raw0                                        # no column until one is set
    assert A.set_payment_week(ws, "C03", ITEM, "2028-W13").ok
    assert b"payment_week" in open(p, "rb").read()
    assert C.fixed_cost_hash(ws, "C03") == h0
    assert A.set_payment_week(ws, "C03", ITEM, "").ok
    assert open(p, "rb").read() == raw0                                       # back to the same bytes
    assert C.input_hashes(ws, "C03") == C.input_hashes(ws, "C03")
    import inspect
    assert "payment_week" not in inspect.getsource(R._fixed_cost_plan)


def test_payment_week_follows_copy_and_survives_other_cost_edits(ws):
    assert A.set_payment_week(ws, "C03", ITEM, "2028-W13").ok
    cid = A.copy(ws, "C03", "写し").data["id"]
    assert C.read_fixed_cost(ws, cid)[0]["payment_week"] == "2028-W13"
    # 費用の前提… (the dialog sends the rows without the payment week): the payment week stays
    rows = [{k: r.get(k, "") for k in A.COST_KEYS} for r in C.read_fixed_cost(ws, cid)]
    rows[0]["weekly_amount"] = "130000"
    assert A.set_fixed_cost(ws, cid, rows).ok
    r = C.read_fixed_cost(ws, cid)[0]
    assert (r["weekly_amount"], r["payment_week"]) == ("130000", "2028-W13")


def test_start_week_change_resets_the_payment_week(ws):
    assert A.set_payment_week(ws, "C03", ITEM, "2028-W13").ok
    C.set_measure_values(ws, "C03", {"P01": {"start_week": "2028-W15"}})
    r = C.read_fixed_cost(ws, "C03")[0]
    assert r["cost_item"] == "promo_add:COS_Serum:TH_Distributor:2028-W15"
    assert r.get("payment_week", "") == ""                                            # 決め直す
    # the cash of the case is not computed, with the reason
    from wom.finance import events as E
    _ev, _l, reasons = E.fixed_cost_events(C.read_fixed_cost(ws, "C03"), "C03", "2026-W37", "JPY")
    assert any("支払週（payment_week）が未設定" in x for x in reasons)


def test_remove_promo_removes_the_cost_row_with_its_payment_week(ws):
    assert A.set_payment_week(ws, "C03", ITEM, "2028-W13").ok
    C.remove_measure_rows(ws, "C03", ["P01"])
    assert C.read_fixed_cost(ws, "C03") == []
    gone = C.read_case(ws, "C03")["changes"][-1]
    assert "2028-W13" in str(gone)


def test_t16_finance_params_checked_recorded_and_persisted(ws):
    ids = ["C01", "C02", "C03"]
    r = A.set_finance_params(ws, ids, _vals(COMMON))
    assert r.ok, r.message
    assert r.data["changed"] == ids
    for cid in ids:
        rows = {x["key"]: x for x in C.read_finance_params(ws, cid)}
        assert rows["credit_line"]["value"] == "5000000" and rows["credit_line"]["nature"] == "仮定"
        assert C.read_case(ws, cid)["changes"][-1]["what"] == "finance_params"
    # errors: nothing written
    before = [C.read_finance_params(ws, c) for c in ids]
    for bad, word in (({"credit_line": {"value": "-1", "nature": "仮定"}}, "0 以上"),
                      ({"pay_lag:purchase": {"value": "1.5", "nature": "仮定"}}, "整数"),
                      ({"pay_lag:purchase": {"value": "", "nature": "仮定"}}, "整数"),
                      ({"min_cash": {"value": "10", "nature": ""}}, "性質"),
                      ({"calc_start_week": {"value": "2027-1", "nature": "仮定"}}, "週のラベル")):
        r = A.set_finance_params(ws, ids, bad)
        assert not r.ok and word in r.message, r.message
    assert [C.read_finance_params(ws, c) for c in ids] == before
    # the same values again: nothing changes, nothing recorded
    n = len(C.read_case(ws, "C02")["changes"])
    assert A.set_finance_params(ws, ids, _vals(COMMON)).data["changed"] == []
    assert len(C.read_case(ws, "C02")["changes"]) == n
    # the premises follow a copy
    cid = A.copy(ws, "C03", "写し").data["id"]
    assert C.read_finance_params(ws, cid) == C.read_finance_params(ws, "C03")
    # they do not touch the run inputs
    assert not any("finance" in k for k in C.input_hashes(ws, "C03"))


def test_t16_dialogs_on_the_screen(ws):
    from wom.cockpit.compare_screen import CompareScreen
    root = _tk_root()
    try:
        s = CompareScreen(root, ws)
        s.select("C03")
        r = s.do_set_finance_params({**_vals(COMMON), **_vals(LAGS)})
        assert r.ok, r.message
        r = s.do_set_payment_week(ITEM, "2028-W13")
        assert r.ok, r.message
        s.reopen()                                     # persisted: read back from the files
        s.select("C03")
        lines = s.displayed_tables()["inputs"].line.tolist()
        assert any("支払週 2028-W13" in x for x in lines)
        assert any(x.strip() == "総資金枠（期首資金を含む）：5000000（仮定）" for x in lines)
        assert any(x.strip() == "回収ラグ（TH_Distributor）：8（仮定）" for x in lines)
        for cid in ("C01", "C02"):                    # the common premises go to every case; lags too by default
            keys = {x["key"] for x in C.read_finance_params(ws, cid)}
            assert {"credit_line", "collect_lag:TH_Distributor"} <= keys
        # ② keeps its width with the two new buttons
        root.geometry("1440x900")
        root.update()
        assert s.inputs_width() >= V.MIN_INPUTS_WIDTH
        s._dlg_cash_params()
        s._dlg_payment_week()
        root.update()
    finally:
        root.destroy()


def test_t17_third_case_cannot_be_base_or_alt(ws):
    from wom.cockpit.compare_screen import CompareScreen
    root = _tk_root()
    try:
        s = CompareScreen(root, ws)
        s.select("C02")
        s._set_role("base")
        s.select("C03")
        s._set_role("alt")
        s.select("C02")
        assert not s.do_cash_third().ok
        s.select("C03")
        assert not s.do_cash_third().ok
        s.select("C01")
        assert s.do_cash_third().ok and s.cash_third == "C01"
        assert s.displayed_tables()["cases"].set_index("ID").loc["C01"].iloc[0] == V.CASH_THIRD_MARK
        assert s.do_cash_third().ok and s.cash_third is None                # again: taken out
        assert s.do_cash_third().ok
        s._set_role("alt")                                                  # made ○: no longer ＋
        assert s.cash_third is None and s.alt == "C01"
    finally:
        root.destroy()


def test_t15_t17_three_cases_on_the_screen_equal_the_tool(tmp_path, ws):
    """Run three cases; the screen's cash section shows the tool's 3-case output (T15, T17); the trough detail sums
    to the cumulative cash flow; the other sections stay the 2 cases ◎ ○."""
    from tools import finance_cash as T
    from wom.cockpit.compare_screen import CompareScreen
    big = _promo_case(ws, "C02", "拡大", BIG, "250000")
    ids = ["C02", "C03", big]
    for cid in ids[1:]:
        assert A.set_payment_week(ws, cid, ITEM, "2028-W13").ok
    assert A.set_finance_params(ws, ids, {**_vals(COMMON), **_vals(LAGS)}).ok
    for cid in ids:
        assert R.run_case(ws, cid)["state"] == C.ST_DONE
    R.compare_cases(ws, "C02", "C03")
    out = str(tmp_path / "tool")
    assert T.main(["--ws", ws, "--cases", ",".join(ids), "--out", out]) == 0
    tool = pd.read_csv(os.path.join(out, "fin_summary.csv"))
    # the rehearsal's reference values (演技 2026-12-21)
    t = tool.set_index("case")
    assert t.loc["C03", "max_outflow"] == pytest.approx(2_267_040) and t.loc["C03", "max_outflow_week"] == "2028-W07"
    assert t.loc["C03", "post_payment_trough"] == pytest.approx(-422_480)
    assert t.loc["C03", "post_payment_trough_week"] == "2028-W13"
    # 直し その 1、F1：measured from the common week 2028-W13; the base gets a value too (演技：+399,000)
    assert (t.post_payment_from_week == "2028-W13").all()
    assert t.loc["C02", "post_payment_trough"] == pytest.approx(399_000)
    assert t.loc["C02", "post_payment_trough_week"] == "2028-W13"
    others = ("money_p0", "money_fixed_cost", "money_after_cost", "supply_totals", "factory_weeks", "summary")
    root = _tk_root()
    try:
        s = CompareScreen(root, ws, base="C02", alt="C03")
        s.nb.select(s.tab_cash)
        s._show_cash()
        s.wait_cash()
        two = s.displayed_tables()
        assert len(two["cash_table"].columns) == 3 and set(s.cash_plotted) == {"C02", "C03"}
        s.select(big)
        assert s.do_cash_third().ok
        s._show_cash()
        s.wait_cash()
        d = s.displayed_tables()
        for k in others:                                              # T17: the other sections do not change
            pd.testing.assert_frame_equal(d[k], two[k])
        # T15: the drawn values = fin_balance_weekly.csv (cum CF, opening cash 0); the premises = fin_scope.csv
        bw = pd.read_csv(os.path.join(out, "fin_balance_weekly.csv"))
        assert set(s.cash_plotted) == set(ids)
        for c, (weeks, vals) in s.cash_plotted.items():
            g = bw[bw.case == c]
            assert list(weeks) == g.week.tolist() and list(vals) == pytest.approx(g.cum_cf.tolist())
        scope = pd.read_csv(os.path.join(out, "fin_scope.csv"), keep_default_na=False)
        text = "\n".join(d["cash_text"].line)
        for _i, r in scope[scope.section == "前提"].iterrows():
            assert f"前提 {r['item']}：{r['value'] or '空欄'}（{r['nature']}" in text
        tb = d["cash_table"]
        assert len(tb.columns) == 4 and tb.columns[3].startswith(V.CASH_THIRD_MARK)
        exp = V.cash_table(O.assemble([V.cash_case(ws, c)["result"] if "result" in V.cash_case(ws, c) else
                                       O.case_result(c, V.cash_case(ws, c)["vc_dir"], C.read_fixed_cost(ws, c),
                                                     C.read_finance_params(ws, c), "JPY",
                                                     label=C.read_case(ws, c)["name"]) for c in ids]))
        assert tb.values.tolist() == exp.astype(str).values.tolist()
        # 直し その 2、G6：every cell of the table is the value of the tool's fin_summary.csv
        for i, (key, _label) in enumerate(O.TABLE_ROWS):
            for j, c in enumerate(ids):
                v = t.loc[c, key]
                assert tb.iloc[i + 1, j + 1] == V._cash_cell(key, v.item() if hasattr(v, "item") else v), (key, c)
        k = [x for x, _l in O.TABLE_ROWS].index("credit_margin") + 1
        assert tb.iloc[k, 2] == "2,732,960"                                # G5：5,000,000 − 2,267,040
        assert (t.additional_capacity == 5_000_000).all()
        # the screen wrote the same files as the tool
        scr = pd.read_csv(os.path.join(V.cash_dir(ws, ids), "fin_summary.csv"))
        pd.testing.assert_frame_equal(scr, tool)
        for f in ("fin_balance_weekly.csv", "fin_settlements.csv", "fin_events.csv"):
            assert open(os.path.join(V.cash_dir(ws, ids), f), "rb").read() == open(os.path.join(out, f), "rb").read()
        # trough detail = cumulative CF of that week
        for i, tr in enumerate(s._cash_troughs):
            det = s.select_cash_trough(tr["case"], tr["week"])
            assert det["ok"] and det["total"] == pytest.approx(tr["cum_cf"])
        assert "計" in s.displayed_tables()["cash_detail"].iloc[-1, 0]
        # the other sections: 2 cases only
        heads = list(d["money_p0"].columns)
        assert any("C02" in h for h in heads) and any("C03" in h for h in heads) and not any(big in h for h in heads)
        # 直し その 1、F4：the colour of a case is fixed by its id, whatever its role
        def colours():
            return {ln.get_label().split()[1]: ln.get_color() for ln in s.cash_fig.axes[0].get_lines()
                    if ln.get_label() and not ln.get_label().startswith(("_", "総資金枠", "最低維持"))}
        assert colours() == {c: O.case_color(c) for c in ids}
        s.select("C02")
        s._set_role("alt")
        s.select("C03")
        s._set_role("base")
        s._show_cash()
        s.wait_cash()
        assert s.cash_third == big and colours() == {c: O.case_color(c) for c in ids}
        s.select("C02")
        s._set_role("base")
        s.select("C03")
        s._set_role("alt")
        s._show_cash()
        s.wait_cash()
        # taken out: back to the 2 cases
        s.select(big)
        assert s.do_cash_third().ok and s.cash_third is None
        s._show_cash()
        s.wait_cash()
        assert set(s.cash_plotted) == {"C02", "C03"}
        assert s.displayed_tables()["cash_table"].values.tolist() == two["cash_table"].values.tolist()
        # 4 cases or more: the tool's figure
        r = s.do_cash_many(["C02", "C03", big, "C01"])
        assert r.ok and os.path.exists(r.data["png"])
        assert "C01" in r.message                                    # C01 is not run: its reason is in the message
    finally:
        root.destroy()
