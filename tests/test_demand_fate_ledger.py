# -*- coding: utf-8 -*-
"""
需要計画 段階 A（案 X）：末端の需要の行方の台帳（RequestLetter_DemandPlanning_StageA_DemandFateLedger_X §5、
設計書 §7 の 1〜12）。計画は変えない。小さなモデルをエンジンで計画し（識別子の方式）、結果を分類する。

モデル M1：調査の trial.py と同じ（製品 1・販路 EC／ST・16 週。工場の能力 4、DC_EC は W11〜W13 に 2、DC_ST は W15 に 0）。
  EC:W10:00006 前倒しで当週／EC:W13:00003・00004 +1 週／EC:W13:00005 +2 週／ST:W01 上流へ伝わらず届かない／ST:W16 最後の週に届かない
モデル M2：EC だけ、W10 に 10 lot、DC_EC の能力 0（W09〜W11）→ 全量 W13 に届く
モデル M3：EC だけ、cpu_size 10、W10 に 100 個（10 lot）、DC_EC の能力 8（W09）・0（W10）→ 8 lot 当週、2 lot は W12 に届く
"""
from __future__ import annotations

import csv
import json
import os
import shutil

import pandas as pd
import pytest

from wom.demand_fate.ledger import (Decision, DemandFateError, FatePolicy, FateRule, Request, check_balance,
                                    classify, desire_reconcile, ledger_rows, read_policy, weekly_table)
from wom.demand_fate.run import build, run_demand_fate

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


# ── small engine models ──────────────────────────────────────────────────────────────────────────────
def _plan(weeks, demand, regions, mom_cap, dc_caps, cpu_size=1):
    from wom.model.sc_tree import build_demo_sc_tree
    from wom.model.lot_generator import assign_demand_lots_from_dict
    from wom.engine.backward_planner import BackwardPlanner
    from wom.engine.plan_copy import copy_demand_to_supply
    from wom.engine.forward_planner import ForwardPlanner
    sku = "P1"
    sm = pd.DataFrame([{"sku_id": sku, "sku_name": "P1", "region": r, "lead_time_wks": 1} for r in regions])
    t = build_demo_sc_tree(sm, weeks, lt_wks_ot=1, lt_wks_in=2, cpu_size=cpu_size)
    t.lot_flow_mode = "identity"
    mom = t.get_in_root(sku)
    for w in range(len(weeks)):
        mom.set_capacity(w, cap_hard=mom_cap)
    for reg, caps in dc_caps.items():
        dc = next(n for n in t.iter_all_nodes(sku) if n.node_id == f"OUT:DC:{reg}:{sku}")
        for w, c in caps.items():
            dc.set_capacity(w, cap_hard=c)
    assign_demand_lots_from_dict(t, demand, cpu_size=cpu_size)
    bres = BackwardPlanner(t).run(sku)
    copy_demand_to_supply(t, sku)
    ForwardPlanner(t, lot_flow_mode="identity").run(sku)
    return t, {lot for _n, lot, _w in bres.past_due_lots}


W16 = [f"2027-W{i:02d}" for i in range(1, 17)]


@pytest.fixture(scope="module")
def m1():
    d = {("P1", "EC", "2027-W07"): 2, ("P1", "EC", "2027-W10"): 6, ("P1", "EC", "2027-W13"): 5,
         ("P1", "EC", "2027-W16"): 2, ("P1", "ST", "2027-W01"): 1, ("P1", "ST", "2027-W10"): 4,
         ("P1", "ST", "2027-W16"): 1}
    return _plan(W16, d, ("EC", "ST"), 4, {"EC": {10: 2, 11: 2, 12: 2}, "ST": {14: 0}})


@pytest.fixture(scope="module")
def m2():
    return _plan(W16, {("P1", "EC", "2027-W10"): 10}, ("EC",), 20, {"EC": {8: 0, 9: 0, 10: 0}})


def _m3(n):
    weeks = [f"2027-W{i:02d}" for i in range(1, n + 1)]
    return _plan(weeks, {("P1", "EC", "2027-W10"): 100}, ("EC",), 20, {"EC": {8: 8, 9: 0}}, cpu_size=10)


def pol(**rules):
    """pol(EC=("carry", 2), ST=("lose", None)) for product P1"""
    return FatePolicy({("P1", r): FateRule(f, e, "test", True) for r, (f, e) in rules.items()}, "test@v")


def cat(res):
    return {f.lot_id: f for f in res["fates"]}


def wk(res, region, week):
    return next(r for r in res["weekly"] if r["region"] == region and r["week"] == week)


# ── engine model M1: the three examples, per-channel rules, the CO checks ─────────────────────────────
def test_m1_three_examples_carry(m1):
    t, pdue = m1
    res = build(t, pol(EC=("carry", 1), ST=("carry", None)), 0, pdue, "identity")
    assert res["check"]["ok"], res["check"]["problems"]
    c = cat(res)
    f = c["P1:EC:2027-W10:00006"]                           # made earlier at the factory, on time
    assert (f.category, f.ship, f.req) == ("on_time", 9, 9)
    f = c["P1:EC:2027-W13:00003"]                           # +1 week, within 1 week
    assert (f.category, f.event) == ("carried_fulfilled", 13)
    f = c["P1:EC:2027-W13:00005"]                           # +2 weeks: expired at the end of W14, shipped W15
    assert (f.category, f.lost_reason, f.event, f.shipped_later, f.ship) == ("lost", "expired", 13, True, 14)
    f = c["P1:ST:2027-W01:00001"]                           # never supplied; plan boundary; carried to the end
    assert (f.category, f.boundary) == ("end_carry", True)
    f = c["P1:ST:2027-W16:00001"]                           # last week, never in any CO
    assert (f.category, f.boundary) == ("end_carry", False)
    # the unshipped requests equal CO[w+1] at every week-end (identity) and carried ⊆ CO[w+1]
    assert all(not v for v in res["co_check"].values())


def test_m1_lose_and_per_channel(m1):
    t, pdue = m1
    res = build(t, pol(EC=("lose", None), ST=("carry", None)), 0, pdue, "identity")
    c = cat(res)
    f = c["P1:EC:2027-W13:00003"]
    assert (f.category, f.lost_reason, f.lost_basis, f.event, f.shipped_later) == ("lost", "not_available", "assumed", 12, True)
    assert c["P1:EC:2027-W10:00006"].category == "on_time"
    assert c["P1:ST:2027-W16:00001"].category == "end_carry"        # ST carries, EC loses (§7-6)
    res2 = build(t, pol(EC=("carry", 2)), 0, pdue, "identity")       # ST has no row -> lose (the default)
    c2 = cat(res2)
    assert c2["P1:EC:2027-W13:00005"].category == "carried_fulfilled"
    assert (c2["P1:ST:2027-W16:00001"].category, c2["P1:ST:2027-W16:00001"].lost_reason) == ("lost", "not_available")
    assert c2["P1:ST:2027-W01:00001"].boundary and c2["P1:ST:2027-W01:00001"].category == "lost"


def test_m1_weekly_balance_and_request_week(m1):
    """§7-4/7: carried requests keep their request week and are not new; the balance holds every week."""
    t, pdue = m1
    res = build(t, pol(EC=("carry", 1), ST=("carry", None)), 0, pdue, "identity")
    assert all(r["balance_ok"] for r in res["weekly"])
    r = wk(res, "EC", "2027-W14")
    assert (r["open_carried"], r["new_requests"], r["policy_fulfilled_carried"], r["lost_expired"],
            r["lost_shipped_later_in_plan"], r["end_carried"]) == (3, 0, 2, 1, 1, 0)
    r = wk(res, "EC", "2027-W13")
    assert (r["new_requests"], r["policy_fulfilled_on_time"], r["end_carried"]) == (5, 2, 3)
    tot = res["check"]["totals"]
    assert tot["identity"] and tot["plan_shipped"] == tot["policy_fulfilled"] + tot["lost_shipped_later_in_plan"]


def test_m1_undetermined_before_report_start_not_in_ledger(m1):
    """§7-8 and past_due (a): with the report period from W02, ST:W01 is undetermined, not in the ledger."""
    t, pdue = m1
    res = build(t, pol(EC=("lose", None), ST=("lose", None)), 1, pdue, "identity")
    f = cat(res)["P1:ST:2027-W01:00001"]
    assert (f.category, f.boundary) == ("undetermined", False)
    assert "P1:ST:2027-W01:00001" not in {r["lot_id"] for r in res["ledger"]}
    assert wk(res, "ST", "2027-W16")["end_undetermined"] == 1
    assert res["check"]["ok"]


def test_m1_co_sum_is_not_the_lost_quantity(m1):
    """§7-12: the CO summed over weeks (lot × weeks) is not used; ST has CO sum 15 and 2 requests not shipped."""
    from wom.model.plan_node import CO
    t, pdue = m1
    st = next(n for n in t.iter_all_nodes("P1") if n.node_id == "OUT:Sales:ST:P1")
    assert sum(len(st.psi4supply[w][CO]) for w in range(16)) == 15
    res = build(t, pol(ST=("lose", None), EC=("lose", None)), 0, pdue, "identity")
    assert sum(1 for r in res["ledger"] if r["region"] == "ST") == 2


def test_legacy_stops(m1):
    """§7-11"""
    t, pdue = m1
    with pytest.raises(DemandFateError):
        build(t, pol(EC=("lose", None)), 0, pdue, "legacy")


def test_unknown_policy_key_stops(m1):
    t, pdue = m1
    with pytest.raises(DemandFateError):
        build(t, FatePolicy({("P1", "XX"): FateRule("lose", None, "", True)}, "v"), 0, pdue, "identity")


# ── engine model M2: W10 10 lots, 2 weeks, all shipped in W13 (the letter's example) ─────────────────
def test_m2_expired_but_shipped_later(m2):
    from wom.model.plan_node import CO
    t, pdue = m2
    res = build(t, pol(EC=("carry", 2)), 0, pdue, "identity")
    tot = res["check"]["totals"]
    assert (tot["plan_shipped"], tot["policy_fulfilled"], tot["lost"], tot["lost_shipped_later_in_plan"],
            tot["end_carry"]) == (10, 0, 10, 10, 0)
    leaf = next(n for n in t.iter_all_nodes("P1") if n.node_type == "leaf_out")
    assert len(leaf.psi4supply[12][CO]) == 10                       # the original CO[W13]
    assert {f.ship for f in res["fates"]} == {12}
    assert all(r["lost_reason"] == "expired" and r["lost_week"] == "2027-W12" and r["shipped_later_in_plan_qty"] == 1
               for r in res["ledger"])
    r = wk(res, "EC", "2027-W12")
    assert (r["open_carried"], r["lost_expired"], r["end_carried"]) == (10, 10, 0)


# ── engine model M3: 100 units (10 lots × 10), 80 on time ────────────────────────────────────────────
def test_m3_lose_100_80_with_later_shipment():
    """§7-1: lose -> lost 20 units (not_available, assumed); 80 on time; the 20 shipped later in the plan."""
    t, pdue = _m3(16)
    res = build(t, pol(EC=("lose", None)), 0, pdue, "identity")
    tot = res["check"]["totals"]
    assert res["cpu_size"] == 10
    assert (tot["on_time"], tot["lost"], tot["lost_shipped_later_in_plan"]) == (8, 2, 2)
    led = res["ledger"]
    assert sum(r["lost_demand_qty"] for r in led) == 20 and sum(r["shipped_later_in_plan_qty"] for r in led) == 20
    assert {(r["lost_reason"], r["lost_basis"], r["lost_week"]) for r in led} == {("not_available", "assumed", "2027-W10")}


def test_m3_carry_end_carried_is_in_co():
    """§7-2: the 2 lots that do not arrive in the horizon are carried; at W10's end they are in CO[W11];
    at the last week they are counted from the Lot_IDs."""
    from wom.model.plan_node import CO
    t, pdue = _m3(11)
    res = build(t, pol(EC=("carry", None)), 0, pdue, "identity")
    tot = res["check"]["totals"]
    assert (tot["on_time"], tot["end_carry"], tot["lost"]) == (8, 2, 0)
    leaf = next(n for n in t.iter_all_nodes("P1") if n.node_type == "leaf_out")
    carried = {f.lot_id for f in res["fates"] if f.category == "end_carry"}
    assert carried == set(leaf.psi4supply[10][CO])
    assert wk(res, "EC", "2027-W11")["end_carried"] == 2
    assert res["check"]["ok"]


# ── pure data: §7-3 expiry boundaries, §7-9 desire, §7-10 undetermined decisions ─────────────────────
LAB = [f"2027-W{i:02d}" for i in range(1, 21)]


def test_expiry_counts_from_the_request_week():
    """§7-3 / §6.1: W10 + 2 -> W11 and W12 fulfil, the rest expires at the end of W12."""
    reqs = [Request("P1:EC:2027-W10:00001", "P1", "EC", 9, 10), Request("P1:EC:2027-W10:00002", "P1", "EC", 9, 11),
            Request("P1:EC:2027-W10:00003", "P1", "EC", 9, 12), Request("P1:EC:2027-W10:00004", "P1", "EC", 9, None)]
    f = {x.lot_id[-1]: x for x in classify(reqs, 20, 0, pol(EC=("carry", 2)))}
    assert f["1"].category == f["2"].category == "carried_fulfilled"
    assert (f["3"].category, f["3"].event, f["3"].shipped_later) == ("lost", 11, True)
    assert (f["4"].category, f["4"].event, f["4"].shipped_later) == ("lost", 11, False)
    rows = weekly_table(list(f.values()), LAB)
    r = next(x for x in rows if x["week"] == "2027-W12")
    assert (r["open_carried"], r["policy_fulfilled_carried"], r["lost_expired"], r["end_carried"]) == (3, 1, 2, 0)
    # a carry whose deadline is past the horizon stays carried at the end
    g = classify([Request("P1:EC:2027-W19:00001", "P1", "EC", 18, None)], 20, 0, pol(EC=("carry", 2)))[0]
    assert g.category == "end_carry"


def test_desire_vs_plan():
    """§7-9: plan 100, desire 120, sold 80 -> lost 40, hypothesis error -20 (test data; lots of 20)"""
    r = desire_reconcile(planned_sellout=100, desired=120, sold=80)
    assert (r["lost_demand_qty"], r["demand_hypothesis_error"], r["not_supplied_qty"]) == (40, -20, 40)


def test_undetermined_decisions_balance():
    """§7-10: 20 undetermined, none new; at W08 12 -> carried, 5 -> lost, 3 stay. 20 = 12 + 5 + 3; not new."""
    reqs = [Request(f"P1:EC:2027-W05:{i:05d}", "P1", "EC", 4, None) for i in range(1, 21)]
    dec = {}
    for i, q in enumerate(reqs):
        if i < 12:
            dec[q.lot_id] = Decision(7, "carry")
        elif i < 17:
            dec[q.lot_id] = Decision(7, "lose", reason="cancelled")
    fates = classify(reqs, 20, 0, pol(EC=("carry", None)), undetermined={q.lot_id for q in reqs}, decisions=dec)
    rows = weekly_table(fates, LAB)
    r = next(x for x in rows if x["week"] == "2027-W08")
    assert (r["open_undetermined"], r["new_requests"], r["end_carried"], r["lost_demand"], r["end_undetermined"],
            r["undetermined_to_carried"]) == (20, 0, 12, 5, 3, 12)
    assert r["balance_ok"]
    led = ledger_rows(fates, LAB, "v")
    assert len(led) == 5 and {x["lost_reason"] for x in led} == {"cancelled"}
    assert check_balance(fates, rows, 20)["ok"]
    # the carried ones keep the request week W05 (expiry is counted from it)
    fates2 = classify(reqs, 20, 0, pol(EC=("carry", 4)), undetermined={q.lot_id for q in reqs}, decisions=dec)
    exp = [f for f in fates2 if f.category == "lost" and f.lost_reason == "expired"]
    assert len(exp) == 12 and {f.event for f in exp} == {8}               # W05 + 4 = W09 (index 8)


# ── the policy file and the no-table case ────────────────────────────────────────────────────────────
def test_read_policy_stops_on_bad_rows(tmp_path):
    p = tmp_path / "demand_fate_policy.csv"
    p.write_text("sku_id,region,fate,carry_expire_weeks,reason\nP1,EC,carry,2,x\nP1,ST,lose,,y\n", encoding="utf-8")
    r = read_policy(str(p))
    assert r.rule("P1", "EC").expire == 2 and r.rule("P1", "ST").fate == "lose" and r.rule("P1", "XX").fate == "lose"
    for bad in ("P1,EC,keep,,x", "P1,EC,carry,-1,x", "P1,EC,lose,2,x", "P1,EC,carry,1.5,x"):
        p.write_text("sku_id,region,fate,carry_expire_weeks,reason\n" + bad + "\n", encoding="utf-8")
        with pytest.raises(DemandFateError):
            read_policy(str(p))
    p.write_text("sku_id,region,fate,carry_expire_weeks,reason\nP1,EC,lose,,x\nP1,EC,carry,,y\n", encoding="utf-8")
    with pytest.raises(DemandFateError):
        read_policy(str(p))


def test_no_policy_does_nothing(tmp_path):
    """§7-5: without the table nothing is planned or written."""
    out = tmp_path / "out"
    r = run_demand_fate(os.path.join(REPO, "data", "sample", "bom-test-2026"), str(out))
    assert r["state"] == "no_policy" and not out.exists()


def test_end_to_end_on_a_sample_copy(tmp_path):
    """A sample copy with a table: written, the checks hold, the ledger matches the totals."""
    src = os.path.join(REPO, "data", "sample", "soysauce-jpy-2027-alloc")
    d = tmp_path / "model"
    shutil.copytree(src, d)
    (d / "demand_fate_policy.csv").write_text(
        "sku_id,region,fate,carry_expire_weeks,reason\nSoy_Sauce,JP,carry,2,test\nSoy_Sauce,US_W,carry,,test\n",
        encoding="utf-8")
    out = tmp_path / "out"
    r = run_demand_fate(str(d), str(out))
    assert r["state"] == "written" and r["checks_ok"]
    t = r["totals"]
    assert t["identity"] and t["plan_shipped"] == t["policy_fulfilled"] + t["lost_shipped_later_in_plan"]
    led = pd.read_csv(out / "lost_demand_ledger.csv")
    assert len(led) == t["lost"]
    wkly = pd.read_csv(out / "demand_fate_weekly.csv")
    assert wkly["balance_ok"].all()
    lots = pd.read_csv(out / "demand_fate_lots.csv")
    assert set(lots.loc[lots["region"] != "JP"].loc[lots["region"] != "US_W", "fate"]) <= {"lose"}
