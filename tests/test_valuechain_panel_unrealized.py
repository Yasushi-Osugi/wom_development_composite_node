# -*- coding: utf-8 -*-
"""
RequestLetter_VC_Panel_FilterAndUnrealizedWeek — the Value Chain panel's small fixes, tested without a window:
which filters act in which view (§1.1), and the unrealized profit list with a chosen week (§1.2).

The ledger is built from the cosmetics sample the way the GUI does (plan with the recommended plugins, then
build_ledger on the planned tree). The expected balances are the ones of the chapter 1 reconciliation
(docs/development/WOM_Knowledge_Ch1_OneLot_Reconcile_Report.md §3).
"""
from __future__ import annotations

import os

import pandas as pd
import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COS = os.path.join(REPO, "data", "sample", "cosmetics-sg-th-2027-2029")


@pytest.fixture(scope="module")
def ledger(tmp_path_factory):
    from wom.valuechain.run import build_ledger, plan_model
    out = tmp_path_factory.mktemp("vc_panel")
    sc_tree, _snap, _pl, _mode = plan_model(COS, str(out / "ppc"))
    return build_ledger(sc_tree, COS, "cosmetics-panel-test")


def _table(res, week):
    from wom.gui.valuechain_panel import unrealized_table
    labels = res["records"].week_labels
    wi = labels.index(week) if week else None
    return unrealized_table(res["views"], wi, res["report_idx"], labels, res["masters"].hq_currency,
                            res["masters"].common_currency), labels


def _num(s):
    return float(str(s).replace(",", ""))


def test_filter_state_follows_the_view():
    from wom.gui.valuechain_panel import filter_state
    assert filter_state("V1") == (True, True, "")
    ent, node, note = filter_state("V2")
    assert (ent, node) == (True, False) and note == "法人（V2）ではノードの絞り込みは使えません"
    ent, node, note = filter_state("V3")
    assert (ent, node) == (False, False) and note == "連結（V3）では法人・ノードの絞り込みは使えません"


@pytest.mark.parametrize("week", ["2028-W28", "2028-W29"])
def test_chosen_week_shows_the_ship_and_the_way_to_the_ec(ledger, week):
    t, labels = _table(ledger, week)
    cols = list(t.columns)
    sel_lot, sel_un = f"lot（{week} 末）", f"未実現利益 {week} 末（JPY）"
    # the chosen week's two columns sit left of the existing ones
    assert cols.index(sel_lot) < cols.index("lot") and cols.index(sel_un) < cols.index("lot")
    k = t.set_index(["法人", "製品", "ノード／区間"])
    ship = k.loc[("E_SG", "COS_Cream", "WH_JP_Released->DC_SG")]
    assert (_num(ship[sel_lot]), _num(ship[sel_un])) == (20, 1_449_600)
    if week == "2028-W29":
        ec = k.loc[("E_SG", "COS_Cream", "DC_SG->SG_EC")]
        assert (_num(ec[sel_lot]), _num(ec[sel_un])) == (2, 144_960)


def test_opening_and_last_week_end_totals(ledger):
    t, labels = _table(ledger, None)
    rep = ledger["report_idx"]
    assert labels[rep - 1] == "2026-W53"
    last = labels[int(ledger["views"]["unrealized_week"]["week_index"].max())]
    assert last == "2029-W52"
    assert sum(_num(v) for v in t["期首 2026-W53 末（JPY）"]) == 1_723_680
    assert sum(_num(v) for v in t["未実現利益 2029-W52 末（JPY）"]) == 0


def test_no_chosen_week_is_the_list_as_before(ledger):
    """the table without a chosen week = the code before this change (kept here as the reference)"""
    t, labels = _table(ledger, None)
    res = ledger
    d = res["views"]["unrealized"]
    last = int(res["views"]["unrealized_week"]["week_index"].max())
    rep = res["report_idx"]
    cols = ["owner", "product", "location_kind", "location", "lots", "entity_hq", "group_hq",
            "unrealized_hq", "unrealized_common", "lots_unvalued"]
    x = d[d["week_index"] == last][cols]
    x = x[(x[["lots", "unrealized_hq", "lots_unvalued"]].abs().sum(axis=1) > 0)]
    o = d[d["week_index"] == rep - 1][["owner", "product", "location_kind", "location", "unrealized_hq"]]
    o = o.rename(columns={"unrealized_hq": "opening_unrealized_hq"})
    r = x.merge(o, on=["owner", "product", "location_kind", "location"], how="outer").fillna(0)
    r = r[(r[["lots", "unrealized_hq", "opening_unrealized_hq", "lots_unvalued"]].abs().sum(axis=1) > 0)]
    hq = res["masters"].hq_currency
    r = r.rename(columns={"owner": "法人", "product": "製品", "location_kind": "所在", "location": "ノード／区間",
                          "lots": "lot", "entity_hq": f"法人の原価（{hq}）", "group_hq": f"グループの原価（{hq}）",
                          "unrealized_hq": f"未実現利益 {labels[last]} 末（{hq}）",
                          "unrealized_common": f"同（{res['masters'].common_currency}）",
                          "opening_unrealized_hq": f"期首 {labels[rep - 1]} 末（{hq}）",
                          "lots_unvalued": "未評価の lot"})
    for c in r.columns:
        if r[c].dtype.kind == "f":
            r[c] = r[c].map(lambda v: f"{v:,.0f}")
    pd.testing.assert_frame_equal(t.reset_index(drop=True), r.reset_index(drop=True))


# ── RequestLetter_VC_Panel_UnrealizedButtonLabel: the corner button follows the chosen week ──────────────
def test_button_label_chosen_week_equals_the_list_column_total(ledger):
    from wom.gui.valuechain_panel import unrealized_button_label
    t, labels = _table(ledger, "2028-W28")
    total = sum(_num(v) for v in t["未実現利益 2028-W28 末（JPY）"])
    lab = unrealized_button_label(ledger["views"], labels.index("2028-W28"), labels, "JPY")
    assert lab == f"未実現利益（2028-W28 末）{total:,.0f} JPY"
    assert total > 0


def test_button_label_without_a_chosen_week_is_the_last_week_end(ledger):
    from wom.gui.valuechain_panel import unrealized_button_label
    labels = ledger["records"].week_labels
    assert unrealized_button_label(ledger["views"], None, labels, "JPY") == "未実現利益（2029-W52 末）0 JPY"
    # the last week chosen in the table gives the same total as the default
    last = int(ledger["views"]["unrealized_week"]["week_index"].max())
    assert unrealized_button_label(ledger["views"], last, labels, "JPY") == "未実現利益（2029-W52 末）0 JPY"
