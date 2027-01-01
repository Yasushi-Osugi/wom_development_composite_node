# -*- coding: utf-8 -*-
"""経営コックピット 段2「モノの動きが見える」：G1〜G11（依頼書
`requests/RequestLetter_WOM_ManagementCockpit_FiveScreens_Stage2_to_CodeKun.md`）。

G9（製品・販路の数が違う小さな計画）は、合成の計算結果のフォルダで動く（output/ が無くてよい）。
実物の数字（設計 段2 §6）は output/judgment_trial が無ければ飛ばす。
"""
import gzip
import os

import pandas as pd
import pytest

from test_plan_cockpit import HAVE, PLAN, real
from wom.finance.weeks import week_range
from wom.plan_cockpit import goods as GD
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import results as RS
from wom.plan_cockpit import view_goods as VG
from wom.plan_cockpit import view_model as VM


# ── G9：合成の小さな計画（製品 3・販路 2、名前はコードに無い） ───────────
SW = week_range("2027-W01", "2027-W26")


def _write_case(d, products=("PA", "PB", "PC"), channels=("CH1", "CH2"), cap=10, per=4):
    run, model, vc = d / "run", d / "model", d / "run" / "vc"
    for x in (run, model, vc):
        x.mkdir(parents=True, exist_ok=True)
    tree = []
    for p in products:
        tree += [dict(node_name="FAC", parent_node="", product_name=p, node_type="mom", lt_wks="", description="工場A"),
                 dict(node_name="MAT", parent_node="FAC", product_name=p, node_type="leaf_in", lt_wks="1",
                      description="原料A"),
                 dict(node_name="SP", parent_node="", product_name=p, node_type="supply_point", lt_wks="",
                      description=""),
                 dict(node_name="WH", parent_node="SP", product_name=p, node_type="dad", lt_wks="0", description=""),
                 dict(node_name="MK", parent_node="WH", product_name=p, node_type="dad", lt_wks="2",
                      description="市場A")]
        tree += [dict(node_name=c, parent_node="MK", product_name=p, node_type="leaf_out", lt_wks="1",
                      description=f"販路{c[-1]}") for c in channels]
    pd.DataFrame(tree).to_csv(model / "sc_tree_master.csv", index=False)
    pd.DataFrame([dict(sku_id=p, region=c, week=w, quantity=per) for p in products for c in channels for w in SW]
                 ).to_csv(model / "demand_forecast.csv", index=False)
    pd.DataFrame([dict(product=p, factory="FAC", week=w, shippable_soft=cap) for p in products for w in SW]
                 ).to_csv(run / "capacity.csv", index=False)
    nch = len(channels)
    shp, inv, mon = [], [], []
    for p in products:
        for w in SW:
            shp.append(dict(product=p, lot_id="", phys_from="MAT", to="FAC", kind="purchase_in", ship_week=w,
                            arrival_week=w, lots=per * nch))
            shp.append(dict(product=p, lot_id="", phys_from="FAC", to="WH", kind="outbound_move", ship_week=w,
                            arrival_week=w, lots=per * nch))
            shp.append(dict(product=p, lot_id="", phys_from="WH", to="MK", kind="outbound_move", ship_week=w,
                            arrival_week=w, lots=per * nch))
            inv.append(dict(week=w, location_kind="node", location="FAC", product=p, item="finished", lots=2))
            mon.append(dict(week=w, product=p, lot_id=f"{p}:{channels[0]}:{w}:00001", node="FAC", kind="revenue",
                            scope="management", basis="v1", family="", amt_hq=50.0 * per * nch))
            mon.append(dict(week=w, product=p, lot_id=f"{p}:{channels[0]}:{w}:00001", node="FAC", kind="cogs",
                            scope="management", basis="v1", family="", amt_hq=20.0 * per * nch))
            for c in channels:
                lot = f"{p}:{c}:{w}:00001"
                shp.append(dict(product=p, lot_id="", phys_from="MK", to=c, kind="outbound_move", ship_week=w,
                                arrival_week=w, lots=per))
                shp.append(dict(product=p, lot_id=lot, phys_from=c, to="", kind="consumer_sale", ship_week=w,
                                arrival_week=w, lots=per))
                mon += [dict(week=w, product=p, lot_id=lot, node=c, kind="revenue", scope="external",
                             basis="v1,entity,group", family="", amt_hq=100.0 * per),
                        dict(week=w, product=p, lot_id=lot, node=c, kind="cogs", scope="external",
                             basis="v1,entity,group", family="", amt_hq=30.0 * per),
                        dict(week=w, product=p, lot_id=lot, node=c, kind="expense", scope="external",
                             basis="v1,entity,group", family="sga_cost", amt_hq=10.0 * per)]
    with gzip.open(vc / "vc_shipments.csv.gz", "wt", encoding="utf-8", newline="") as f:
        pd.DataFrame(shp).to_csv(f, index=False)
    pd.DataFrame(inv).to_csv(vc / "vc_inventory_weekly.csv", index=False)
    with gzip.open(vc / "vc_money_lines.csv.gz", "wt", encoding="utf-8", newline="") as f:
        pd.DataFrame(mon).to_csv(f, index=False)


def _small_plan(names=None):
    return {"names": names or {}, "sku_names": {}, "flow_weeks": week_range("2027-W14", "2027-W26"),
            "cost_rows": [{"cost_item": "x", "display_name": "案の費用"}]}


def test_g9_small_plan_other_counts(tmp_path):
    _write_case(tmp_path)
    g = GD.load(str(tmp_path), SW, week_range("2027-W14", "2027-W26"))
    assert g["computed"], g.get("reasons")
    assert g["products"] == ["PA", "PB", "PC"] and [c["node"] for c in g["channels"]] == ["CH1", "CH2"]
    assert [b["label"] for b in g["buckets"]] == ["27Q1", "27Q2"]
    n = 26 * 3 * 2 * 4
    assert g["revenue_external"] == 100.0 * n and g["p0_ledger"] == (100 - 30 - 10) * n
    plan = _small_plan()
    d = VG.derive(plan, g)
    assert d["util"] == [80.0, 80.0] and d["status"] == "spare"
    assert VG.supply_sentence(d) == "工場の能力に余裕がある"
    sc = VG.scales(plan, [g])
    values = {"raise_cost": 0.0, "profit_before": g["p0_ledger"]}
    sp = VG.supply(plan, g, d, None, sc, [])
    assert sp["computed"] and len(sp["balance"]["items"]) == 3 and "waterfall" not in sp
    assert VG.waterfall(plan, g, values, None, False, sc)["computed"]
    assert sp["flow"]["factory"] == "工場A" and sp["flow"]["markets"][0]["name"] == "市場A"   # 木の説明（コードに無い）
    assert [x["text"] for x in sp["flow"]["loads"]] == ["80%"] * 3
    dm = VG.demand(plan, g, d, None, sc, [])
    assert [r["name"] for r in dm["table"]["rows"]] == ["販路1", "販路2"]          # 木の説明
    assert dm["table"]["total"]["left"] == f"{(100 - 30 - 10) * n:,}"
    # 計画の名前を付ければ、その名前で出る
    dm2 = VG.demand(_small_plan({"CH2": "販路B", "CH1": "販路A"}), g, d, None, sc, [])
    assert [r["name"] for r in dm2["table"]["rows"]] == ["販路B", "販路A"]          # name: の順


def test_g9_no_names_in_code():
    src = ""
    for m in ("goods.py", "view_goods.py", "view_model.py", "screen.py", "charts.py", "psi.py", "psi_run.py",
              "view_psi.py", "results.py"):
        src += open(os.path.join(os.path.dirname(PLAN), "..", "..", "wom", "plan_cockpit", m), encoding="utf-8").read()
    for word in ("COS_", "Factory_JP", "DC_SG", "DC_TH", "SG_EC", "SG_Store", "Distributor", "シンガポール", "タイ",
                 "美容液", "クリーム"):
        assert word not in src, word


def test_goods_stops_when_capacity_blank(tmp_path):
    _write_case(tmp_path)
    p = tmp_path / "run" / "capacity.csv"
    df = pd.read_csv(p)
    df.loc[0, "shippable_soft"] = None
    df.to_csv(p, index=False)
    g = GD.load(str(tmp_path), SW, SW)
    assert not g["computed"] and "空欄" in g["reasons"][0]


# ── 実物（設計 段2 §6） ───────────────────────────────────────────────
@pytest.fixture(scope="module")
def cache():
    if not HAVE:
        pytest.skip("飛ばした：output/judgment_trial が無い")
    plan = PL.read_plan(PLAN)
    return plan, RS.load_all(plan)


def _vm(plan, cache, **kw):
    sel = dict(PL.default_selection(plan), **kw)
    return VM.build(plan, RS.get(cache, plan, sel), sel, cache)


UTIL = {"expected": [94.1] + [100.0] * 11 + [69.9], "minus5": [69.6] + [100.0] * 11 + [69.0],
        "minus20": [7.4, 45.2, 74.6, 85.3, 93.6, 98.3, 97.8, 97.4, 97.1, 97.8, 97.4, 97.8, 65.4]}


@real
def test_g1_goods_numbers(cache):
    plan, c = cache
    for opt, u in UTIL.items():
        g = c[opt]["goods"]
        assert g["computed"]
        d = VG.derive(plan, g)
        assert [round(x, 1) for x in d["util"]] == u, opt
    g = c["expected"]["goods"]
    assert [b["label"] for b in g["buckets"]][:2] == ["2026", "27Q1"] and len(g["buckets"]) == 13
    assert g["factory_ship"]["COS_Cream"] == [16, 76, 123, 130, 138, 160, 169, 169, 169, 169, 169, 169, 111]
    assert g["factory_ship"]["COS_Serum"] == [20, 93, 155, 169, 177, 203, 221, 221, 221, 214, 190, 181, 119]
    gp = VG.derive(plan, g)["gp_total"]
    assert [round(x / 1e4) for x in gp] == [301, 1414, 2329, 2508, 2641, 3042, 3273, 3273, 3273, 3209, 2990, 2908, 1911]
    assert [round(sum(VG.derive(plan, c[o]["goods"])["gp_total"])) for o in ("expected", "minus5", "minus20")] == \
        [330720000, 323186400, 272188800]
    for opt, mx, wk, ye in (("expected", 483, "2027-W20", (467, 172)), ("minus5", 437, "2027-W48", (426, 208)),
                            ("minus20", 54, "2028-W11", (45, 28))):
        g = c[opt]["goods"]
        assert (round(g["inventory_max"]["lots"]), g["inventory_max"]["week"]) == (mx, wk)
        assert (round(g["inventory_year_end"]["2027"]), round(g["inventory_year_end"]["2028"])) == ye
    for opt, ld in (("expected", (130.8, 118.2)), ("minus20", (104.7, 94.4))):
        f = c[opt]["goods"]["flow"]
        assert (round(f["load"]["COS_Serum"] * 100, 1), round(f["load"]["COS_Cream"] * 100, 1)) == ld
    assert c["expected"]["goods"]["shortage"]["COS_Serum"] == {"total": 104, "first_week": "2029-W13"}
    assert all(s["total"] == 0 for o in ("minus5", "minus20") for s in c[o]["goods"]["shortage"].values())
    f = c["expected"]["goods"]["flow"]
    assert round(f["factory_out_per_week"]) == 30
    assert {m["node"]: round(m["per_week"]) for m in f["markets"]} == {"DC_SG": 23, "DC_TH": 7}


@real
def test_g2_channels_and_p0(cache):
    plan, c = cache
    ch = {x["node"]: x for x in c["expected"]["goods"]["channels"]}
    assert {k: round(v["revenue"]) for k, v in ch.items()} == {
        "SG_Distributor": 302015760, "SG_EC": 293567400, "SG_Store": 397075680, "TH_Distributor": 130669200}
    assert {k: round(v["gross_profit"]) for k, v in ch.items()} == {
        "SG_Distributor": 217628460, "SG_EC": 254333544, "SG_Store": 346558560, "TH_Distributor": 94342896}
    assert {k: round(v["left"]) for k, v in ch.items()} == {
        "SG_Distributor": 200049324, "SG_EC": 159720324, "SG_Store": 167197704, "TH_Distributor": 86725980}
    for opt in plan["results"]:
        v = c[opt]
        assert abs(v["goods"]["p0_ledger"] - (v["profit_before"] + v["raise_cost"])) <= 1.0, opt
    g = c["minus20"]["goods"]
    assert round(g["revenue_external"]) == 925135440 and round(g["p0_ledger"]) == 505520610
    vm = _vm(plan, c)
    assert vm["demand"]["headline"] == "粗利は直営店が一番大きいが、販売の費用を引いた後は代理店（シンガポール）が一番大きい"
    assert vm["demand"]["sub"].endswith("施策の内容は、次の段で作ります")


def _baselines(vm):
    o, sp, dm = vm["overview"], vm["supply"], vm["demand"]
    return {"money": o["chart"]["baseline"], "goods": o["goods"]["baseline"], "cash": vm["cash"]["chart"]["baseline"],
            "util_ship": sp["util_ship"]["baseline"], "factory_gp": sp["factory_gp"]["baseline"],
            "balance": [x["baseline"] for x in sp["balance"]["items"]],
            "revenue": dm["revenue"]["baseline"], "gross_profit": dm["gross_profit"]["baseline"]}


@real
def test_g3_first_premise_has_no_baseline(cache):
    plan, c = cache
    vm = _vm(plan, c)
    b = _baselines(vm)
    assert all(v is None for k, v in b.items() if k != "balance") and all(x is None for x in b["balance"])
    assert all(k["delta"] is None for k in vm["overview"]["kpis"])
    assert all(not any(r["delta"].values()) for r in vm["demand"]["table"]["rows"])
    assert vm["overview"]["headline"] == "この事業は、2028年1月まで資金を食い、2029年から届かない製品が出る"


@real
def test_g4_demand_minus20_shows_first_premise(cache):
    plan, c = cache
    vm = _vm(plan, c, demand="minus20")
    k = {x["label"]: x for x in vm["overview"]["kpis"]}
    assert k["資金の不足（いちばん苦しい時）"]["delta"]["text"] == "2,430万円 軽い"
    assert k["残る利益"]["delta"]["text"] == "1.1億円 減る"
    assert k["工場の在庫（最大）"]["delta"]["text"] == "429 lot 減る"
    assert k["納品"]["delta"]["text"] == "104 lotの不足が、無くなる"
    assert vm["overview"]["headline"] == "最初の前提と比べると、資金の不足は2,430万円軽くなり、残る利益は1.1億円減る"
    b = _baselines(vm)
    assert b["money"] and b["goods"] and b["cash"] and b["util_ship"] and b["revenue"]


@real
def test_g5_fund_only_changes_decisions(cache):
    plan, c = cache
    vm = _vm(plan, c, raise_fund="6m")
    b = _baselines(vm)
    assert all(v is None for k, v in b.items() if k != "balance") and all(x is None for x in b["balance"])
    k = {x["label"]: x for x in vm["overview"]["kpis"]}
    assert [x["delta"] for x in vm["overview"]["kpis"] if x["label"] != "見直す判断"] == [None] * 4
    assert k["見直す判断"]["delta"]["text"] == "最初の前提では1件"
    assert vm["overview"]["headline"] == "最初の前提と比べて、お金とモノの数字は変わらない。変わるのは、見直す判断だけ"


@real
def test_g6_scales_do_not_move(cache):
    plan, c = cache
    sels = [{}, {"demand": "minus20"}, {"demand": "minus5", "ai_ratio": "none"}, {"raise_fund": "6m"},
            {"ai_ratio": "keep20", "raise_support": "no"}]
    vms = [_vm(plan, c, **s) for s in sels]
    assert all(v["scales"] == vms[0]["scales"] for v in vms)
    keys = lambda v: (v["overview"]["chart"]["ylim"], v["overview"]["goods"]["ylim"], v["cash"]["chart"]["ylim"],
                      v["supply"]["balance"]["ylim"], v["supply"]["util_ship"]["ylim"], v["supply"]["factory_gp"]["ylim"],
                      v["cash"]["waterfall"]["xmax"], v["demand"]["revenue"]["ylim"], v["demand"]["gross_profit"]["ylim"])
    assert all(keys(v) == keys(vms[0]) for v in vms)


@real
def test_g7_band_one_line_per_decision(cache):
    plan, c = cache
    vm = _vm(plan, c, demand="minus20")
    assert vm["band_title"] == "前提が、計画と合わなくなりました。見直す判断は、次の3件です"
    assert len(vm["band_items"]) == vm["review_total"] == 3
    assert all(b["reason"] and b["screen"] in PL.SCREENS for b in vm["band_items"])
    assert _vm(plan, c, raise_fund="6m")["band_items"] == []


@real
def test_g8_cautions_near_the_charts(cache):
    plan, c = cache
    vm = _vm(plan, c)
    assert VG.UTIL_NOTE in vm["overview"]["goods"]["notes"] and VG.END_NOTE in vm["overview"]["goods"]["notes"]
    assert vm["supply"]["factory_gp"]["notes"][:2] == [VG.GP_NOTE_1, VG.GP_NOTE_2]
    assert VG.UTIL_NOTE in vm["supply"]["util_ship"]["notes"]
    assert vm["demand"]["table"]["notes"] == [VG.LEFT_NOTE]
    wf = vm["cash"]["waterfall"]
    assert wf["computed"] and wf["rows"][-1]["label"].startswith("残る利益")


@real
def test_g10_tool_text_matches(cache, tmp_path):
    from tools import plan_cockpit as T
    plan, c = cache
    vm_tool, _o = T.run(PLAN, {"demand": "minus20"}, str(tmp_path / "o"))
    vm = _vm(plan, c, demand="minus20")
    from wom.plan_cockpit import view_boundary as VB
    vm["cash"].update(VB.parts(plan, VB.read(plan), vm["selection"]))
    assert T.to_json(vm_tool) == T.to_json(vm)
    txt = (tmp_path / "o" / "view.txt").read_text(encoding="utf-8")
    assert "2,430万円 軽い" in txt and "429 lot 減る" in txt and "施策の内容は、次の段で作ります" in txt
