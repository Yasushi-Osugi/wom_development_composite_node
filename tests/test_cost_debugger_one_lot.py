# -*- coding: utf-8 -*-
"""
RequestLetter_CostDebugger_Slice1_OneLot v0.2 §4 — the Cost Debugger's tables, tested without a window.

The ledger is built from the cosmetics sample the way the GUI does (plan with the recommended plugins, then
build_ledger on the planned tree, with the LotLines sink). The expected values are those of the chapter 1
reconciliation (docs/development/WOM_Knowledge_Ch1_OneLot_Reconcile_Report.md §2・§3・§4.1). The small
synthetic cases pass lines directly (from the reconciliation's ec_lot_lines_base.csv), without the ledger.
"""
from __future__ import annotations

import datetime
import os
from types import SimpleNamespace

import pandas as pd
import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COS = os.path.join(REPO, "data", "sample", "cosmetics-sg-th-2027-2029")
APX = os.path.join(REPO, "docs", "development", "WOM_Knowledge_Ch1_OneLot_Reconcile_appendix")
LOT_EC = "COS_Cream:SG_EC:2028-W30:00001"
LOT_TH = "COS_Cream:TH_Distributor:2028-W30:00001"


@pytest.fixture(scope="module")
def ledger(tmp_path_factory):
    from wom.valuechain.run import build_ledger, plan_model
    from wom.gui.cost_debugger import LotLines
    out = tmp_path_factory.mktemp("cost_debugger")
    sc_tree, _snap, _pl, _mode = plan_model(COS, str(out / "ppc"))
    lines = LotLines()
    res = build_ledger(sc_tree, COS, "cosmetics-cost-debugger-test", sink=lines)
    res["lines"] = lines
    res["sc_tree"] = sc_tree
    return res


def _row(t, key):
    return t.set_index("row").loc[key]


# ── 公式 EC の箱 ─────────────────────────────────────────────────────────────
def test_ec_lines_and_units(ledger):
    from wom.gui.cost_debugger import lot_units
    assert len(ledger["lines"].frame(LOT_EC)) == 31
    u = lot_units(ledger["records"], LOT_EC)
    assert (u["product"], u["units"], u["note"]) == ("COS_Cream", 24, "")


def test_ec_itinerary(ledger):
    from wom.gui.cost_debugger import lot_itinerary
    it = lot_itinerary(ledger["records"], ledger["masters"], LOT_EC)
    exp = pd.read_csv(os.path.join(APX, "ec_lot_shipments.csv"), encoding="utf-8-sig")
    assert list(it["ship_id"]) == list(exp["ship_id"])
    assert list(it["ship_week"]) == list(exp["ship_week"])
    assert len(it) == 6
    ch = it[it["owner_change"] == "法人間"]
    assert len(ch) == 1
    r = ch.iloc[0]
    assert (r["ship_week"], r["from"], r["to"], r["from_entity"], r["to_entity"]) == \
        ("2028-W27", "WH_JP_Released", "DC_SG", "E_JP", "E_SG")
    assert r["stage"] == "法人間の出荷"
    assert bool(it[it["virtual"]]["stage"].str.contains("金額なし").all()) and int(it["virtual"].sum()) == 1
    assert it.iloc[-1]["stage"] == "販売"


@pytest.mark.parametrize("basis,entity,total", [("group", None, 49_728), ("entity", "E_SG", 122_208),
                                                ("entity", "E_JP", 47_520)])
def test_ec_cost_stack(ledger, basis, entity, total):
    from wom.gui.cost_debugger import cost_stack
    t, s = cost_stack(ledger["lines"].frame(LOT_EC), basis, entity)
    assert s["total"] == pytest.approx(total) and s["n_unvalued"] == 0
    assert s["text"] == f"{total:,}"
    assert (t["amt_hq"].abs() > 0).all()            # rows of 0 hidden by default
    if basis == "group":
        assert [round(v) for v in t["amt_hq"]] == [31_200, 14_400, 480, 1_440, 1_380, 828]
        assert list(t["week"]) == ["2028-W25", "2028-W26", "2028-W26", "2028-W27", "2028-W29", "2028-W29"]
        t0, _ = cost_stack(ledger["lines"].frame(LOT_EC), basis, entity, show_zero=True)
        assert len(t0) > len(t)


def test_ec_gross_profit_and_per_unit(ledger):
    from wom.gui.cost_debugger import lot_gross_profit
    lines = ledger["lines"].frame(LOT_EC)
    gp = lot_gross_profit(lines)
    t = gp["rows"]
    for key, exp in (("E_JP", (120_000, 47_520, 72_480)), ("E_SG", (361_560, 122_208, 239_352)),
                     ("連結", (361_560, 49_728, 311_832))):
        r = _row(t, key)
        assert (round(r["revenue"]), round(r["cogs"]), round(r["gross_profit"])) == exp
    assert gp["check"]["status"] == "ok"
    assert gp["check"]["text"] == "答え合わせ：72,480 ＋ 239,352 ＝ 311,832"
    pu = lot_gross_profit(lines, units=24)["rows"]
    assert [round(_row(pu, k)["gross_profit"]) for k in ("E_JP", "E_SG", "連結")] == [3_020, 9_973, 12_993]


def test_ec_week_end_balances(ledger):
    from wom.gui.cost_debugger import lot_week_end_balances
    b = lot_week_end_balances(ledger["lines"].frame(LOT_EC), ledger["records"], LOT_EC)
    exp = pd.read_csv(os.path.join(APX, "ec_lot_week_end_balances.csv"), encoding="utf-8-sig")
    got = b[["week", "location_kind", "location", "owner", "entity_hq", "group_hq", "unrealized_hq"]]
    got = got.reset_index(drop=True).copy()
    for c in ("entity_hq", "group_hq", "unrealized_hq"):
        got[c] = got[c].round(6)
        exp[c] = exp[c].round(6)
    pd.testing.assert_frame_equal(got, exp, check_dtype=False)
    w28 = b.set_index("week").loc["2028-W28"]
    assert (w28["location"], w28["owner"], w28["entity_hq"], w28["group_hq"], w28["unrealized_hq"]) == \
        ("WH_JP_Released->DC_SG", "E_SG", 120_000, 47_520, 72_480)


def test_ec_trial_pl_and_no_customs(ledger):
    from wom.gui.cost_debugger import lot_customs, lot_trial_pl
    pl = lot_trial_pl(ledger["lines"].frame(LOT_EC))
    assert pl["status"] == "sold" and pl["sale_week"] == "2028-W30"
    assert pl["sale_week_pl"] == pytest.approx(195_084) and pl["life_pl"] == pytest.approx(194_364)
    assert lot_customs(ledger["ledger"].customs_rows, LOT_EC).empty


def test_ec_lines_table_links(ledger):
    from wom.gui.cost_debugger import line_links, lot_lines_table
    t = lot_lines_table(ledger["lines"].frame(LOT_EC))
    assert len(t) == 31 and (t["valued"] == 1).all()
    k = t.set_index("line_id")
    lines = ledger["lines"].frame(LOT_EC).set_index("line_id")
    # the W26 conversion cost: in the group and the E_JP stacks, and (through the stock) in their cogs
    conv = lines[(lines["family"] == "conversion_cost") & (lines["week"] == "2028-W26")].iloc[0]
    assert set(line_links(conv.to_dict())) == {("stack", "group"), ("stack", "E_JP"),
                                              ("gp", "連結", "cogs_via_stock"), ("gp", "E_JP", "cogs_via_stock")}
    # the group cogs of the external sale -> ③ 連結 売上原価; management rows feed nothing
    gc = lines[(lines["kind"] == "cogs") & (lines["basis"] == "group")].iloc[0]
    assert line_links(gc.to_dict()) == [("gp", "連結", "cogs")]
    mg = lines[lines["scope"] == "management"]
    assert len(mg) and all(line_links(r) == [] for r in mg.reset_index().to_dict("records"))
    assert (k.loc[mg.index, "used_in"] == "").all()


# ── タイの代理店の箱 ─────────────────────────────────────────────────────────
def test_th_lot(ledger):
    from wom.gui.cost_debugger import cost_stack, lot_customs, lot_gross_profit
    lines = ledger["lines"].frame(LOT_TH)
    gp = lot_gross_profit(lines)
    t = gp["rows"]
    assert list(t["row"]) == ["E_JP", "連結"]
    for key in ("E_JP", "連結"):
        r = _row(t, key)
        assert (round(r["revenue"]), round(r["cogs"]), round(r["gross_profit"])) == (172_800, 49_056, 123_744)
    assert int(((lines["kind"] == "revenue") & (lines["scope"] == "intercompany")).sum()) == 0
    assert gp["check"]["status"] == "ok"
    tab, s = cost_stack(lines, "group")
    assert s["total"] == pytest.approx(49_056)
    assert [round(v) for v in tab["amt_hq"]] == [31_200, 14_400, 480, 1_680, 1_296]
    c = lot_customs(ledger["ledger"].customs_rows, LOT_TH)
    assert len(c) == 1
    r = c.iloc[0]
    assert r["goods_value_basis"] == "transfer_price"
    assert (r["goods_value"], r["freight_added"], r["customs_value"]) == (120_000, 1_680, 121_680)
    assert (float(r["tariff_rate"]), float(r["duty"]), r["duty_week"]) == (0.0, 0.0, "2028-W29")


# ── 小さな合成のケース（台帳を使わない） ──────────────────────────────────────
def _labels():
    """the plan's week labels as in the sample: index 93 = 2028-W25, the last week 2029-W52"""
    d0 = datetime.date.fromisocalendar(2028, 25, 1) - datetime.timedelta(weeks=93)
    out, d = [], d0
    while True:
        y, w, _ = d.isocalendar()
        out.append(f"{y}-W{w:02d}")
        if (y, w) == (2029, 52):
            return out
        d += datetime.timedelta(weeks=1)


def _records(cut_week=None):
    from wom.valuechain.records import Shipment
    s = pd.read_csv(os.path.join(APX, "ec_lot_shipments.csv"), encoding="utf-8-sig")
    out = []
    for r in s.to_dict("records"):
        if cut_week is not None and r["ship_week_index"] > cut_week:
            continue
        aw = None if pd.isna(r["arrival_week_index"]) else int(r["arrival_week_index"])
        out.append(Shipment(r["ship_id"], r["product"], r["lot_id"], r["node"], r["node_id"],
                            int(r["ship_week_index"]), 0, r["kind"], r["phys_from"], r["to"],
                            "" if pd.isna(r["edge"]) else r["edge"], aw, bool(r["arrival_in_horizon"]),
                            float(r["units"]), r["item"]))
    labels = _labels()
    assert labels[93] == "2028-W25"
    return SimpleNamespace(week_labels=labels, shipments=out, nodes={})


def _lines():
    return pd.read_csv(os.path.join(APX, "ec_lot_lines_base.csv"), encoding="utf-8-sig")


def test_synthetic_unsold():
    from wom.gui.cost_debugger import lot_gross_profit, lot_trial_pl, lot_week_end_balances
    rec = _records(cut_week=97)                                 # through 2028-W29
    x = _lines()
    x = x[x["week"] <= "2028-W29"]
    b = lot_week_end_balances(x, rec, LOT_EC)
    assert b["week"].iloc[-1] == "2029-W52"                     # to the last week of the plan
    last = b.iloc[-1]
    assert (last["owner"], last["location_kind"], last["location"]) == ("E_SG", "node", "SG_EC")
    assert (last["entity_hq"], last["group_hq"], last["unrealized_hq"]) == \
        pytest.approx((122_208, 49_728, 72_480))
    gp = lot_gross_profit(x, week_labels=rec.week_labels, unrealized=float(last["unrealized_hq"]))
    t = gp["rows"]
    assert round(_row(t, "E_JP")["gross_profit"]) == 72_480
    assert _row(t, "E_SG")["revenue"] == 0 and _row(t, "連結")["revenue"] == 0
    assert gp["check"]["status"] == "unsold"
    assert "＝" not in gp["check"]["text"]
    assert "外部に未販売" in gp["check"]["text"] and "72,480" in gp["check"]["text"]
    pl = lot_trial_pl(x, rec.week_labels)
    assert pl["status"] == "unsold" and pl["text"].startswith("未完了")
    assert "sale_week_pl" not in pl and "life_pl" not in pl


def test_synthetic_unvalued():
    from wom.gui.cost_debugger import cost_stack, lot_gross_profit, lot_lines_table
    x = _lines()
    m = (x["week"] == "2028-W26") & (x["family"] == "conversion_cost")
    assert m.sum() == 1
    x.loc[m, "valued"] = 0
    x.loc[m, "amt_hq"] = float("nan")
    t, s = cost_stack(x, "group")
    assert s["n_unvalued"] == 1 and s["total"] == pytest.approx(35_328)
    assert s["text"] == "評価済み分の小計 35,328（未評価 1 行）"
    assert "49,728" not in s["text"]
    lid = int(x.loc[m, "line_id"].iloc[0])
    assert lid in set(t["line_id"])                             # not hidden with the 0 rows
    assert int(t.set_index("line_id").loc[lid, "valued"]) == 0
    gp = lot_gross_profit(x)
    assert gp["check"]["status"] == "unvalued"
    assert gp["check"]["text"].startswith("未評価の行があるため、答え合わせはしません")
    lt = lot_lines_table(x)
    assert int((lt["valued"] == 0).sum()) == 1


def test_synthetic_units():
    from wom.gui.cost_debugger import lot_gross_profit, lot_units
    rec = _records()
    u = lot_units(rec, LOT_EC)
    assert u["units"] == 24
    pu = lot_gross_profit(_lines(), units=u["units"])["rows"]
    assert [round(_row(pu, k)["gross_profit"]) for k in ("E_JP", "E_SG", "連結")] == [3_020, 9_973, 12_993]


# ── 変えていないこと：sink を渡しても集計は同じ ─────────────────────────────────
def test_views_same_with_and_without_sink(ledger):
    from wom.valuechain.run import build_ledger
    res0 = build_ledger(ledger["sc_tree"], COS, "cosmetics-cost-debugger-test", records=ledger["records"])
    for k in ("v1", "v2", "v3", "unrealized", "inventory"):
        pd.testing.assert_frame_equal(res0["views"][k], ledger["views"][k])
    v3 = ledger["views"]["v3"]
    assert float(v3["profit_r2_hq_wk"][v3["in_report"]].sum()) == pytest.approx(631_119_240)
    assert ledger["lines"].n_lines > 100_000
