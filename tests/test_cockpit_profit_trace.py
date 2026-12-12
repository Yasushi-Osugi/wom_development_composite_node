# -*- coding: utf-8 -*-
"""段 D2b：利益（P0）の差から、需要・施策の行まで戻る（RequestLetter_DemandPlanning_StepD2b_ProfitDiffTrace、
設計書 §3 の 1〜10）。

速いテストは、道具 2 の新しい表（money_diff_by_lot.csv）を作り物の明細で作り、view model を作り物の比較のフォルダで
読む（計画は回さない）。遅いテストは、コックピットで 4 つの案を回して並べ、画面（tkinter）で確かめる。
"""
import os

import pandas as pd
import pytest

from tools import compare_scenarios as CS
from wom.cockpit import cases as C
from wom.cockpit import case_runner as R
from wom.cockpit import compare_view_model as V

import test_demand_measure_log as B
import test_demand_step_c as SC
import test_demand_step_c2 as SC2
from test_cockpit_compare_view_model import _tk_root
from test_cockpit_measure_log import _log, _store_changes

COS = B.COS
LABELS = ["2027-W01", "2027-W02", "2027-W03"]
L1 = "P:SG_Store:2027-W03:00001"
L2 = "P:SG_EC:2027-W03:00001"


# ── 道具 2：money_diff_by_lot ───────────────────────────────────────────────────────────────────────
def _line(w, lot, kind, scope, family, amt, entity="E1", basis="", valued=1):
    return {"week_index": w, "lot_id": lot, "kind": kind, "scope": scope, "family": family, "amt_hq": amt,
            "entity": entity, "basis": basis, "valued": valued, "product": "P"}


def _run(lines):
    return {"entity": pd.DataFrame({"entity_id": ["E1", "E2"], "consolidated": ["1", "0"]}),
            "money": pd.DataFrame(lines), "week_labels": LABELS}


BASE_LINES = [
    _line(0, L1, "expense", "management", "warehouse_cost", 720.0),
    _line(2, L1, "revenue", "external", "sale", 1000.0),
    _line(2, L1, "cogs", "external", "sale", 300.0, basis="v1,entity,group"),
    _line(2, L1, "revenue", "internal", "sale", 999.0),                 # not in P0 (internal)
    _line(2, L1, "cogs", "external", "sale", 50.0, basis="v1,entity"),  # not in P0 (not the group basis)
    _line(2, L2, "revenue", "external", "sale", 400.0, entity="E2"),     # not in P0 (not consolidated)
]
ALT_LINES = [
    _line(2, L2, "revenue", "external", "sale", 800.0),
    _line(2, L2, "cogs", "external", "sale", 300.0, basis="group"),
    _line(1, "", "expense", "period", "sga_cost", 10.0),                 # a line without a Lot_ID
]


def _msbs(by_week):
    return pd.DataFrame({"week": list(by_week), "profit_r2_diff": list(by_week.values())})


def test_money_diff_by_lot_rows_signs_items_and_order():
    md = CS.money_diff_by_lot(_run(BASE_LINES), _run(ALT_LINES),
                              _msbs({"2027-W01": 720.0, "2027-W02": -10.0, "2027-W03": -700.0 + 500.0}))
    assert list(md.columns) == CS.MONEY_DIFF_BY_LOT_COLS
    got = [(r.week, r.lot_id, r.item, r.p0_a, r.p0_b, r.p0_diff) for r in md.itertuples()]
    assert got == [
        ("2027-W01", L1, "expense:warehouse_cost", -720.0, 0.0, 720.0),
        ("2027-W02", "", "expense:sga_cost", 0.0, -10.0, -10.0),
        ("2027-W03", L2, "external_cogs_group:sale", 0.0, -300.0, -300.0),
        ("2027-W03", L2, "external_revenue:sale", 0.0, 800.0, 800.0),
        ("2027-W03", L1, "external_cogs_group:sale", -300.0, 0.0, 300.0),
        ("2027-W03", L1, "external_revenue:sale", 1000.0, 0.0, -1000.0),
    ]
    r = md[md["lot_id"] == L1].iloc[0]
    assert (r.sku_id, r.region, r.request_week) == ("P", "SG_Store", "2027-W03")
    nl = md[md["lot_id"] == ""].iloc[0]
    assert (nl.sku_id, nl.region, nl.request_week) == ("", "", "")


def test_money_diff_by_lot_keeps_only_rows_that_differ():
    md = CS.money_diff_by_lot(_run(BASE_LINES), _run(BASE_LINES), _msbs({w: 0.0 for w in LABELS}))
    assert md.empty and list(md.columns) == CS.MONEY_DIFF_BY_LOT_COLS


def test_money_diff_by_lot_stops_when_a_week_does_not_add_up():
    with pytest.raises(CS.CompareError) as e:
        CS.money_diff_by_lot(_run(BASE_LINES), _run(ALT_LINES),
                             _msbs({"2027-W01": 720.0, "2027-W02": -10.0, "2027-W03": 0.0}))
    m = str(e.value)
    assert "money_diff_by_lot.csv" in m and "2027-W03" in m and "-200.00" in m and "0.00" in m


# ── view model：作り物の比較のフォルダ ───────────────────────────────────────────────────────────────────
TRACE = pd.DataFrame([
    {"week": "2027-W09", "lot_id": "S:SG_Store:2027-W14:00001", "sku_id": "S", "region": "SG_Store",
     "request_week": "2027-W14", "item": "expense:warehouse_cost", "p0_a": -720.0, "p0_b": 0.0, "p0_diff": 720.0},
    {"week": "2027-W09", "lot_id": "S:SG_EC:2027-W20:00003", "sku_id": "S", "region": "SG_EC",
     "request_week": "2027-W20", "item": "expense:warehouse_cost", "p0_a": 0.0, "p0_b": -720.0, "p0_diff": -720.0},
    {"week": "2027-W09", "lot_id": "", "sku_id": "", "region": "", "request_week": "",
     "item": "expense:sga_cost", "p0_a": 0.0, "p0_b": -5000.0, "p0_diff": -5000.0},
    {"week": "2027-W10", "lot_id": "S:SG_Store:2027-W14:00001", "sku_id": "S", "region": "SG_Store",
     "request_week": "2027-W14", "item": "expense:warehouse_cost", "p0_a": -720.0, "p0_b": 0.0, "p0_diff": 720.0},
])


def _write(tmp_path, trace=TRACE, by_week=None):
    ws = str(tmp_path / "ws")
    d = V.compare_dir(ws, "X", "Y")
    os.makedirs(d, exist_ok=True)
    if trace is not None:
        trace.to_csv(os.path.join(d, V.TRACE_FILE), index=False)
    by_week = by_week or {"2027-W09": -5000.0, "2027-W10": 720.0}
    pd.DataFrame({"week": list(by_week), "product": "S", "profit_r2_diff": list(by_week.values())}).to_csv(
        os.path.join(d, "money_by_week_sku.csv"), index=False)
    return ws


def test_trace_weeks_and_lots(tmp_path):
    pt = V.profit_trace_view(_write(tmp_path), "X", "Y")
    assert pt["available"] and not pt["error"] and pt["total"] == -4280.0
    assert [(r.week, r.p0_diff, r.lots, r.rows) for r in pt["weeks"].itertuples()] == \
        [("2027-W09", -5000.0, 3, 3), ("2027-W10", 720.0, 1, 1)]
    tl = V.trace_lots(pt, "2027-W09")
    assert tl["total"] == 3 and tl["shown"] == 3
    assert list(tl["rows"]["p0_diff"]) == [-5000.0, -720.0, 720.0]          # largest |difference| first
    top = V.trace_lots(pt, "2027-W09", top=2)
    assert top["total"] == 3 and top["shown"] == 2 and len(top["rows"]) == 2


def test_trace_no_difference_is_an_empty_table_not_an_error(tmp_path):
    pt = V.profit_trace_view(_write(tmp_path, trace=TRACE.iloc[0:0], by_week={"2027-W09": 0.0}), "X", "Y")
    assert pt["available"] and not pt["error"] and pt["weeks"].empty and pt["total"] == 0.0


def test_trace_old_comparison_gives_the_reason(tmp_path):
    pt = V.profit_trace_view(_write(tmp_path, trace=None), "X", "Y")
    assert not pt["available"] and pt["reason"] == V.TRACE_OLD and not pt["error"]


@pytest.mark.parametrize("change, words", [
    (lambda t: t.drop(columns="item"), "item"),
    (lambda t: t.assign(p0_diff=t["p0_diff"] + 1.0), "p0_b − p0_a"),
    (lambda t: t.assign(request_week=t["request_week"].replace("2027-W14", "2027-W15")), "Lot_ID と"),
    (lambda t: t.assign(week=t["week"].replace("2027-W10", "")), "week が空"),
])
def test_trace_broken_file_is_an_error(tmp_path, change, words):
    pt = V.profit_trace_view(_write(tmp_path, trace=change(TRACE.copy())), "X", "Y")
    assert not pt["available"] and words in pt["error"]


def test_trace_week_sums_must_match_money_by_week_sku(tmp_path):
    pt = V.profit_trace_view(_write(tmp_path, by_week={"2027-W09": -5000.0, "2027-W10": 0.0}), "X", "Y")
    assert not pt["available"] and "2027-W10" in pt["error"] and "money_by_week_sku.csv" in pt["error"]


def _av(rows):
    at = pd.DataFrame(rows, columns=V.ATTR_COLS)
    return {"available": True, "attribution": at, "logs": {"base": {}, "alt": {}}}


def test_trace_link_kinds():
    av = _av([{"sku_id": "S", "region": "SG_Store", "week": "2027-W14", "qty_a": 2, "qty_b": 0, "diff": -2,
               "rows_a": "M1@v1", "rows_b": "", "cause_rows": "M1", "cause_note": "M1 の開始週により 2 → 0"}])
    f = V.trace_link(av, "S:SG_Store:2027-W14:00001", "S", "SG_Store", "2027-W14")
    assert f["kind"] == "found" and "基準 2 → 相手 0（-2）" in f["message"] and "M1" in f["message"]
    s = V.trace_link(av, "S:SG_EC:2027-W20:00003", "S", "SG_EC", "2027-W20")      # no demand difference (made up)
    assert s["kind"] == "same" and s["message"] == V.TRACE_SAME
    assert "需要は、両案で同じです" in s["message"] and "この追跡では説明できません" in s["message"]   # 段 D3 の文
    n = V.trace_link(av, "", "", "", "")
    assert n["kind"] == "no_lot" and n["message"] == V.TRACE_NO_LOT and "需要へ結べません" in n["message"]
    t = V.trace_link({"available": False, "reason": "片方だけ"}, "S:SG_Store:2027-W14:00001", "S", "SG_Store", "2027-W14")
    assert t["kind"] == "no_table" and "片方だけ" in t["message"]


# ── 画面（遅い）：設例と、販促と channel_shift ─────────────────────────────────────────────────────────────
def _case(ws, tmp_path, name, rows, parent="C01"):
    cid = C.copy_case(ws, parent, name)
    C.set_measure_log(ws, cid, _log(tmp_path, name, rows))
    return cid


def test_screen_end_to_end(tmp_path):
    w = str(tmp_path / "ws")
    C.create_workspace(w, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    a = _case(w, tmp_path, "A 記録", B.cosmetics_log_rows())
    b = C.copy_case(w, a, "B 直営店 W27")
    C.set_measure_values(w, b, _store_changes())
    s = _case(w, tmp_path, "S 移動", B.cosmetics_log_rows() + [SC.shift_row()], parent=a)
    sp = _case(w, tmp_path, "S＋販促", B.cosmetics_log_rows() + [SC.shift_row()] + SC2.store_promo(), parent=s)
    for c in (a, b, s, sp):
        assert R.run_case(w, c)["state"] == C.ST_DONE, c
    for x, y in ((a, b), (s, sp)):
        R.compare_cases(w, x, y)
    # 2・3・4: the new table of tool 2
    md = pd.read_csv(os.path.join(w, "compare", f"{a}__{b}", V.TRACE_FILE), dtype={"lot_id": str},
                     keep_default_na=False)
    w9 = md[md["week"] == "2027-W09"]
    assert len(w9) == 4 and w9["p0_diff"].sum() == 2880.0 and set(w9["item"]) == {"expense:warehouse_cost"}
    assert sorted(w9["lot_id"]) == [f"COS_{p}:SG_Store:2027-W14:0000{i}" for p in ("Cream", "Serum") for i in (1, 2)]
    assert set(w9["request_week"]) == {"2027-W14"} and set(w9["p0_diff"]) == {720.0}
    mb = pd.read_csv(os.path.join(w, "compare", f"{a}__{b}", "money_by_week_sku.csv"))
    assert (md.groupby("week")["p0_diff"].sum().reindex(mb["week"].unique(), fill_value=0.0)
            - mb.groupby("week")["profit_r2_diff"].sum()).abs().max() < 0.5
    md2 = pd.read_csv(os.path.join(w, "compare", f"{s}__{sp}", V.TRACE_FILE), dtype={"lot_id": str},
                      keep_default_na=False)
    w30 = md2[md2["week"] == "2027-W30"]
    assert len(w30) == 12 and w30["lot_id"].nunique() == 4 and round(w30["p0_diff"].sum(), 6) == 149688.0
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, w, a, b)
        root.update()
        t = scr.displayed_tables()
        txt = dict(zip(t["trace_text"]["part"], t["trace_text"]["text"]))
        assert V.TRACE_WEEK_NOTE in txt["note"] and V.TRACE_SCOPE in txt["note"] and not txt["reason"]
        tw = t["trace_weeks"].set_index("計上週")
        assert tw.loc["2027-W09", "P0 の差（円）"] == "+2,880" and tw.loc["2027-W09", "Lot_ID の数"] == "4"
        # 5: W09 → 4 Lot_IDs → the serum Lot_ID → the demand difference (2 → 0) and its causes
        scr.select_trace_week("2027-W09")
        lots = scr.displayed_tables()["trace_lots"]
        assert len(lots) == 4 and set(lots["費目"]) == {"expense:warehouse_cost"} and set(lots["差（円）"]) == {"+720"}
        iid = next(i for i, r in scr._trace_rows.items() if r[0] == "COS_Serum:SG_Store:2027-W14:00001")
        lk = scr.select_trace_lot(iid)
        root.update()
        assert lk["kind"] == "found" and scr.assume_demand.selection() == ("COS_Serum|SG_Store|2027-W14",)
        cz = scr.displayed_tables()["assume_cause"]
        assert list(cz["施策@版"]) == ["M01_LAUNCH@v1 → v2", "M01_RAMP@v1 → v2"]
        assert set(cz["根拠の種類"]) == {"assumption"}
        tt = scr.displayed_tables()["trace_text"]
        link = dict(zip(tt["part"], tt["text"]))["link"]
        assert "基準 2 → 相手 0（-2）" in link and V.ASSUMPTION_BAND in scr.assume_band.cget("text")
        # 4: the promotion pair, W30
        scr.destroy()
        scr = CompareScreen(root, w, s, sp)
        root.update()
        tw = scr.displayed_tables()["trace_weeks"].set_index("計上週")
        assert tw.loc["2027-W30", "P0 の差（円）"] == "+149,688" and tw.loc["2027-W30", "Lot_ID の数"] == "4"
        assert len(scr.select_trace_week("2027-W30")["rows"]) == 12
        # 7: an older comparison (no table) gives the reason and does not fail
        os.remove(os.path.join(w, "compare", f"{s}__{sp}", V.TRACE_FILE))
        scr.reopen()
        root.update()
        t = scr.displayed_tables()
        assert dict(zip(t["trace_text"]["part"], t["trace_text"]["text"]))["reason"] == V.TRACE_OLD
        assert t["trace_weeks"].empty and t["trace_lots"].empty
        assert len(t["assume_demand"]) > 0                   # the rest of the tab is unchanged
        scr.destroy()
    finally:
        root.destroy()
