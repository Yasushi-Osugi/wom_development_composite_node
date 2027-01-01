# -*- coding: utf-8 -*-
"""地図と経営コックピットの接続デモ 第 1 段（`requests/WOM_MapCockpit_ConnectedDemo_Design_v0.2.md` §8 の R1〜R9・R11・R12）。

保存済みの表の変換・照合・地図・5 画面との往復。output/judgment_trial が無ければ、実物の確認は飛ばす。
"""
import csv
import gzip
import json
import os
import shutil
import time

import numpy as np
import pytest

from wom.plan_cockpit import PlanError
from wom.plan_cockpit import map_data as MD
from wom.plan_cockpit import map_demo as D
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import screen as S
from wom.plan_cockpit import view_map as VMAP
from wom.plan_cockpit.view_map import BASE, CASE
from wom.worldmap_ne.flows import CO_IDX, I_IDX, P_IDX, S_IDX, UNKNOWN, FlowData

from test_plan_cockpit import PLAN, TRIAL, real
from test_plan_cockpit_screen import _new_root

CREAM, SERUM, DIST = "COS_Cream", "COS_Serum", "SG_Distributor"
WS100 = os.path.join(TRIAL, "ws_100")
BAD_WORDS = ("AsIs", "台帳", "CO ", "psi", "vc_", "Lot_ID", "warmup")


@pytest.fixture(scope="module")
def plan():
    return PL.read_plan(PLAN)


@pytest.fixture(scope="module")
def data(plan):
    return {o: D.load_option(plan, o, o, 1) for o in plan["results"]}


@pytest.fixture
def root():
    r = _new_root()
    r.geometry("1440x900+0+0")
    r.update()
    yield r
    r.destroy()


@pytest.fixture
def app(root, data):
    a = D.MapDemo(root, PLAN, load=False)
    a._gen, a.data = 1, dict(data)
    a.show_view("map")                                 # この試験は世界地図の見方。事業の地図は test_business_map_matrix.py
    root.update()
    return a


def _week(app, w):
    app.set_week(app.axis.weeks.index(w))


def _numbers(panel):
    return {k: a.get_text().strip() for k, a in panel._sales_txt.items() if a.get_visible()}


# ── 計画の表 ──────────────────────────────────────────────────────────
def test_plan_map_rows(plan):
    m = plan["map"]
    assert [x["id"] for x in m["insets"]] == ["SG", "JP"] and m["product"] == CREAM
    assert [x["week"] for x in m["marks"]] == ["2028-W11", "2029-W01", "2029-W10", "2029-W30", "2029-W52"]


def _copy_plan(tmp_path, **new):
    d = str(tmp_path / "p")
    shutil.copytree(PLAN, d)
    p = os.path.join(d, "plan.csv")
    t = open(p, encoding="utf-8-sig").read()
    for a, b in new.items():
        old = next(x for x in t.splitlines() if x.startswith(a.replace("__", ":")))
        t = t.replace(old, b)
    open(p, "w", encoding="utf-8", newline="").write(t)
    return d


@pytest.mark.parametrize("key,row,word", [
    ("map_inset__SG", "map_inset:SG,1.2 1.4 103.7,", "4 つの数"),
    ("map_inset__SG", "map_inset:SG,1.4 1.2 103.7 104,", "南 < 北"),
    ("map_product", "map_product,COS_X,", "COS_X")])
def test_plan_map_rows_stop(tmp_path, key, row, word):
    with pytest.raises(PlanError, match=word):
        PL.read_plan(_copy_plan(tmp_path, **{key: row}))


@pytest.mark.parametrize("row,word", [("2031-W01,a,b", "期間"), ("2029-X,a,b", "週のラベル"), ("2029-W10,,b", "label")])
def test_marks_stop(tmp_path, row, word):
    d = _copy_plan(tmp_path)
    open(os.path.join(d, "demo_marks.csv"), "w", encoding="utf-8").write("week,label,note\n" + row + "\n")
    with pytest.raises(PlanError, match=word):
        PL.read_plan(d)


def test_marks_and_insets_are_optional(tmp_path):
    d = _copy_plan(tmp_path, map_inset__SG="x1,1,", map_inset__JP="x2,1,", map_product="x3,1,")
    os.remove(os.path.join(d, "demo_marks.csv"))
    m = PL.read_plan(d)["map"]
    assert (m["insets"], m["marks"], m["product"]) == ([], [], "")


def test_base_view_has_no_raise_cost(plan):
    b = PL.base_view(plan)
    assert (b["case"], b["cost_rows"], b["plan_case"]) == ("C01", [], "C03") and plan["cost_rows"]


# ── 変換と照合（R2・R3・R5・R11） ───────────────────────────────────────
@real
def test_all_demands_pass_the_checks(data):
    assert {o: d["problems"] for o, d in data.items()} == {"expected": [], "minus5": [], "minus20": []}


@real
def test_map_items_equal_the_psi_of_the_five_screens(data):
    """R2 ① 両方の案：出荷・到着・在庫・週末の未納（全部の製品・拠点・週）。"""
    for d in data.values():
        for f in (BASE, CASE):
            mc, psi = d["cases"][f], d["values"][f]["psi"]
            for (p, n) in mc.flows.node_keys:
                s = psi["series"][p][n]
                assert (mc.ship[(p, n)] == s["ship"]).all()
                if mc.kind[n] != "leaf_in":
                    assert (mc.receipt[(p, n)] == s["P"]).all()
                if (p, n) in mc.inventory:
                    assert (mc.inventory[(p, n)] == s["I"]).all()
                if (p, n) in mc.unmet:
                    assert (mc.unmet[(p, n)] == psi["channels"][p][n]["unmet"]).all()


@real
@pytest.mark.parametrize("cid,focus", [("C01", BASE), ("C03", CASE)])
def test_map_arrays_equal_a_replanned_tree(data, tmp_path, cid, focus):
    """R2 ② 同じ版で計画し直した木からの配列と、全部を比べる（S と CO だけ、計画し直した値で補って比べる）。"""
    from wom.valuechain.records import build_records
    from wom.valuechain.run import plan_model
    src = os.path.join(WS100, cid)
    run = json.load(open(os.path.join(src, "case.json"), encoding="utf-8"))["run"]
    shutil.copytree(os.path.join(src, "model"), tmp_path / "model")
    tree = plan_model(str(tmp_path / "model"), str(tmp_path / "ppc"), run["plugins"])[0]
    B = FlowData.from_records(build_records(tree, "x"), tree)
    A = data["expected"]["cases"][focus].flows
    assert (A.week_labels, A.lt_master, A.lt_observed) == (B.week_labels, B.lt_master, B.lt_observed)
    assert sorted(A.node_keys) == sorted(B.node_keys) and sorted(A.edge_keys) == sorted(B.edge_keys)
    e, nd = [B.edge_keys.index(k) for k in A.edge_keys], [B.node_keys.index(k) for k in A.node_keys]
    assert (A.ship == B.ship[:, e]).all() and (A.transit == B.transit[:, e]).all() and (A.sales == B.sales[:, nd]).all()
    psi, want = A.psi.copy(), B.psi[:, nd]
    psi[:, :, [S_IDX, CO_IDX]] = want[:, :, [S_IDX, CO_IDX]]
    mc = data["expected"]["cases"][focus]
    for j, (p, n) in enumerate(A.node_keys):           # 保存済みの表に無い P・I は UNKNOWN：原料と、工場（在庫は Supply Point に）
        for i in (P_IDX, I_IDX):
            if (psi[:, j, i] == UNKNOWN).all():
                assert mc.kind[n] in ("leaf_in", "mom")
                psi[:, j, i] = want[:, j, i]
    assert (psi == want).all()


@real
def test_missing_items_are_not_zero(data):
    mc = data["expected"]["cases"][BASE]
    assert mc.flows.missing == ("S", "CO") and (mc.flows.psi[:, :, [S_IDX, CO_IDX]] == UNKNOWN).all()
    assert (data["expected"]["cases"][CASE].flows.unmet >= 0).all()


@real
def test_facts_of_the_script(plan, data):
    """R4・R5・R11：台本の数 ＝ 地図の数。"""
    b, c = (data["expected"]["cases"][x] for x in (BASE, CASE))
    W = b.weeks
    at = lambda mc, p, w: {k[1]: int(v[W.index(w)]) for k, v in mc.unmet.items() if k[0] == p and v[W.index(w)]}
    assert at(b, CREAM, "2029-W09") == {} and list(at(b, CREAM, "2029-W10")) == [DIST]
    assert at(b, CREAM, "2029-W30") == {DIST: 24, "SG_EC": 9, "SG_Store": 4}
    assert at(b, CREAM, "2029-W52") == {DIST: 47, "SG_EC": 18, "SG_Store": 19, "TH_Distributor": 4}
    assert not any(v.any() for k, v in c.unmet.items() if k[0] == CREAM)
    assert sum(at(b, SERUM, "2029-W52").values()) == sum(at(c, SERUM, "2029-W52").values()) == 104
    sp = (CREAM, b.plant_sp[(CREAM, "Factory_JP")])
    diff = c.inventory[sp] - b.inventory[sp]
    assert W[int(np.flatnonzero(diff)[0])] == "2028-W11" and diff.max() == 47
    s = VMAP.explain(plan, data["expected"]["cases"], BASE, CREAM, None, W.index("2029-W30"))
    assert "2029-W10" in s and "88 lot" in s and "37 lot" in s
    assert "まだ解けていない" in VMAP.explain(plan, data["expected"]["cases"], CASE, SERUM, None, W.index("2029-W30"))


@real
def test_every_explanation_uses_plain_words(plan, data):
    for d in data.values():
        cs = d["cases"]
        for f in (BASE, CASE):
            for p in (CREAM, SERUM):
                for sel in [None] + [("node", n) for n in cs[f].kind]:
                    t = VMAP.explain(plan, cs, f, p, sel, 150)
                    assert "間に合わない" not in t and not any(x in t for x in BAD_WORDS) and "_" not in t, t


@real
def test_evidence_is_read_from_the_files(plan, data):
    t = "\n".join(x for _h, ls in VMAP.evidence(plan, data["expected"]["cases"], WS100) for x in ls)
    assert "11 → 12、2028-W11〜2029-W46（88 週）" in t and "週 46,000 円" in t and "C03/model/capacity_plan.csv" in t


@pytest.fixture
def copied(tmp_path):
    ws = tmp_path / "ws_100"
    ws.mkdir()
    for x in os.listdir(WS100):
        s = os.path.join(WS100, x)
        if os.path.isfile(s):
            shutil.copy2(s, ws / x)
        elif x in ("C01", "C03"):
            shutil.copytree(s, ws / x)
    return str(ws)


def _edit(ws, cid, change):
    p = os.path.join(ws, cid, "run", "vc", "vc_shipments.csv.gz")
    with gzip.open(p, "rt", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    change(rows)
    with gzip.open(p, "wt", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)


@real
def test_changed_copies_are_refused(data, copied):
    """R3：出荷の表・入力・由来を 1 か所変えた写しは、必ず止まる。"""
    psi = data["expected"]["values"][BASE]["psi"]
    assert MD.check_psi(MD.load_case(copied, "C01"), psi) == []

    def later(rows):                                   # 1 lot の到着を 1 週遅らせる（合計は変わらない）
        r = next(x for x in rows if x["kind"] == "outbound_move" and x["to"] == "DC_SG" and int(x["ship_week_index"]) == 60)
        r["arrival_week_index"] = str(int(float(r["arrival_week_index"])) + 1)
    _edit(copied, "C01", later)
    mc = MD.load_case(copied, "C01")
    assert MD.check_totals(mc) == [] and any("到着" in x for x in MD.check_psi(mc, psi))
    _edit(copied, "C01", lambda rows: rows.pop())
    with pytest.raises(MD.MapDataError, match="行の数"):
        MD.load_case(copied, "C01")
    p = os.path.join(copied, "C03", "model", "demand_forecast.csv")
    open(p, "a", encoding="utf-8").write("\n")
    with pytest.raises(MD.MapDataError):
        MD.load_case(copied, "C03")


@real
def test_sale_dropped_from_the_table_breaks_the_totals(copied):
    def lost(rows):                                    # 納品を 1 lot、ほかの種類に書き換える（行の数は同じ）
        r = next(x for x in rows if x["kind"] == "consumer_sale")
        r["kind"] = "outbound_move"
    _edit(copied, "C01", lost)
    try:
        bad = MD.check_totals(MD.load_case(copied, "C01"))
    except MD.MapDataError as e:
        bad = [str(e)]
    assert bad


# ── 画面（R1・R4・R6〜R9・R12） ─────────────────────────────────────────
@real
def test_map_shows_the_unmet_of_the_week(app):
    sg = app.insets[0][2]
    _week(app, "2029-W09")
    assert not any("未納" in x for x in _numbers(sg).values()) and not sg.a_co.get_visible()
    _week(app, "2029-W10")
    assert [k for k, v in _numbers(sg).items() if "未納" in v] == [DIST]
    _week(app, "2029-W30")
    n = _numbers(sg)
    assert n[DIST] == "納品 4・未納 24" and n["SG_EC"].endswith("未納 9") and n["SG_Store"].endswith("未納 4")
    assert _numbers(app.main)["inset:SG"] == "未納 37"
    app.set_focus(CASE)
    for i in range(0, len(app.axis.weeks), 4):
        app.set_week(i)
        assert not any("未納" in v for pn in app.panels() for v in _numbers(pn).values())


@real
def test_same_scale_in_both_cases(app):
    """R7：同じ数は、案を切り替えても同じ太さ・同じ大きさ。"""
    i = app.axis.weeks.index("2027-W30")               # 増産の前：2 つの案で同じ
    out = []
    for f in (BASE, CASE):
        app.set_focus(f)
        app.set_week(i)
        out.append([(np.round(pn.a_flow.get_linewidths(), 6).tolist(), np.round(pn.a_nodes.get_sizes(), 6).tolist(),
                     dict(pn._sel["max"]), pn._sel["imax"], pn._sel["umax"]) for pn in app.panels()])
    assert out[0] == out[1]


@real
def test_names_do_not_overlap_in_the_insets(app, root):
    """R8：小窓の拠点の名前と数字が、全部出て、重ならない（いちばん長い数字の週）。"""
    app.set_week(len(app.axis.weeks) - 1)
    root.update()
    for x, _fr, pn in app.insets:
        r = pn.canvas.get_renderer()
        inside = app.inside[x["id"]]
        shown = [n for n in inside if n in pn._labels]
        assert len(shown) == (4 if x["id"] == "SG" else 3)
        bb = {n: pn._sales_txt[n].get_window_extent(r).union([pn._sales_txt[n].get_window_extent(r),
                                                             pn._labels[n].get_window_extent(r)]) for n in shown}
        bb = {n: b.padded(-1.5) for n, b in bb.items()}   # 字の回りの余白は、触れてよい
        for n in shown:
            assert pn._labels[n].get_visible()
            assert bb[n].x0 >= -1 and bb[n].x1 <= pn.ax.bbox.x1 + 1, n
            assert not [m for m in shown if m > n and bb[n].overlaps(bb[m])], n


@real
def test_selection_is_shared_by_the_maps(app):
    """R12：本図・小窓・横の欄で同じ所。小窓で押しても同じ。"""
    sg = app.insets[0][2]
    app.select(("node", DIST))
    assert all(pn.picked() == ("node", DIST) for pn in app.panels())
    sg.opt.on_pick(("edge", ("DC_SG", DIST)))
    assert all(pn.picked() == ("edge", ("DC_SG", DIST)) for pn in app.panels())
    assert "→" in app.sel_title.cget("text")
    app.set_product(SERUM)
    assert all(pn.picked() == ("edge", ("DC_SG", DIST)) for pn in app.panels())


@real
def test_failed_check_shows_only_the_reason(app, data, root):
    """R3・R9：照合が通らない前提では、前の数字を残さず、理由だけ。切り替えて戻れば、また出る。"""
    app.select(("node", DIST))
    app.data["minus5"] = dict(data["minus5"], problems=["①：ためしの食い違い"])
    app.set_option("minus5")
    root.update()
    assert "ためしの食い違い" in app.reason.cget("text") and app.reason.winfo_ismapped()
    assert all(pn.flows is None for pn in app.panels()) and not app.cells
    assert app.explain.cget("text") == "" and app.next_btns["supply"].cget("state") == "disabled"
    assert not any(fr.winfo_ismapped() for _x, fr, _p in app.insets)
    app.set_option("minus20")
    root.update()
    assert not app.reason.winfo_ismapped() and app.main.flows is data["minus20"]["cases"][BASE].flows
    assert app.last_switch_seconds < 2.0


@real
def test_old_load_is_thrown_away(app, root, data, monkeypatch):
    import queue
    gen = app._gen
    q = queue.Queue()
    q.put(("data", ("expected", {"cases": {}, "values": {}, "problems": ["古い"]}, 0.0)))
    app._gen += 1
    app._poll(gen, q)
    assert app.data["expected"] is data["expected"]


@real
def test_round_trip_keeps_the_context(app, root, data):
    """R1：基準の案・増産の案の両方で、供給・資金へ行って戻る。案・製品・所・週が残り、基準の案に増産の費用を当てない。"""
    app.select(("node", DIST))
    _week(app, "2029-W30")
    ctx = (CREAM, ("node", DIST), app.axis.weeks.index("2029-W30"))
    for f, funds in ((BASE, "基準の案（増産しない）"), (CASE, "増産の案（88週だけ増産する）")):
        app.set_focus(f)
        app.open_cockpit("supply")
        root.update()
        ck = app.cockpit
        q = ck.quantity
        assert (q.product, q.mark[0], q.mark[2]) == (CREAM, "2029-W30", DIST) and q.chosen() is not None
        assert funds in ck.link_lbl.cget("text") and "2029-W30" in ck.link_lbl.cget("text")
        v = data["expected"]["values"][f]
        assert ck.cache["expected"] is v and ck.vm["supply"]["quantity"]["computed"]
        app.open_cockpit("cash")
        root.update()
        assert "事業全体の資金" in ck.link_lbl.cget("text")
        assert ck.vm["judgement_note"] == ("" if f == CASE else ck.judge_lbls[0].cget("text")) and \
            bool(ck.vm["judgement_note"]) == (f == BASE)
        app.back()
        assert (app.ctx.product, app.ctx.selected, app.ctx.week) == ctx and app.ctx.focus == f
    b, c = (data["expected"]["values"][f] for f in (BASE, CASE))
    assert b["raise_cost"] == 0 and c["raise_cost"] > 0 and b["undelivered"] == 192 and c["undelivered"] == 104


@real
def test_changes_in_the_five_screens_come_back(app, root):
    app.open_cockpit("supply")
    app.cockpit.select("demand", "minus20")
    app.cockpit.quantity.select(SERUM)
    root.update()
    assert app.option == "minus20" and app.ctx.product == SERUM
    assert app.main.flows is app.data["minus20"]["cases"][BASE].flows and app.main._sku_var.get() == SERUM
    app.set_focus(CASE)
    app._push()
    assert app.cockpit.plan["case"] == "C03" and app.cockpit.sel["demand"] == "minus20"


@real
def test_unshowable_premise_closes_the_five_screens(app, root, data):
    app.open_cockpit("cash")
    app.data["minus5"] = dict(data["minus5"], problems=["①：x"])
    app.set_option("minus5")
    app._push()
    assert app.cockpit is None


@real
def test_wheel_stays_in_its_window(app, root):
    """R12：5 画面のホイールは、その窓だけ。閉じたら、受け取るものが残らない。"""
    before = root.bind_all("<MouseWheel>")
    app.open_cockpit("supply")
    root.update()
    ck = app.cockpit
    assert root.bind_all("<MouseWheel>") == before and "_wheel" in ck.winfo_toplevel().bind("<MouseWheel>")
    assert "_wheel" not in root.bind("<MouseWheel>").replace("scroll_event", "")
    ck.canvas.yview_moveto(0)
    root.update()
    y = ck.canvas.yview()[0]
    app.week_lbl.event_generate("<MouseWheel>", delta=-120)
    root.update()
    assert ck.canvas.yview()[0] == y
    ck.link_lbl.event_generate("<MouseWheel>", delta=-240)
    root.update()
    assert ck.canvas.yview()[0] > y
    app.close_cockpit()
    app.week_lbl.event_generate("<MouseWheel>", delta=-120)
    root.update()
    assert app.cockpit is None


@real
def test_play_and_marks(app, root):
    app.go_mark(app.axis.marks[1])
    assert app.axis.weeks[app.ctx.week] == "2029-W01"
    app.go_mark(app.axis.marks[2])
    assert app.axis.weeks[app.ctx.week] == "2029-W10"
    app.toggle_play()
    assert app._playing and app.ctx.week == app.axis.weeks.index("2029-W11")
    app.pause()
    assert not app._playing and app._after is None
    app.toggle_explain()
    app.step(1)
    assert app.axis.weeks[app.ctx.week] == "2029-W12"


# ── 初回利用試行の直し（`requests/WOM_BusinessMap_FirstUse_Fixes_Design_v0.1.md`） ─────────────────────
def _npv_row(ck):
    return next(s for s in ck.sections["cash"] if s.key == "npv").texts()["cells"][3][1:]


@real
@pytest.mark.parametrize("first,second", [("minus5", "expected"), ("expected", "minus5")])
def test_f07_the_band_and_the_numbers_have_one_premise(app, root, first, second):
    """P1〜P3：5 画面で需要を替えた直後から、帯・ボタン・見直しの件数・NPV の表・上の 3 つが同じ条件。地図へ行って戻っても残る。"""
    want = {"expected": ("見込みどおり", 1, ["33,316（仮）", "32,712（仮）", "+604（仮）"]),
            "minus5": ("5%減", 3, ["32,088（仮）", "32,363（仮）", "−275（仮）"])}
    app.set_focus(CASE)
    app.select(("node", DIST))
    _week(app, "2029-W52")
    here = (CASE, CREAM, ("node", DIST), app.ctx.week)
    app.set_option(first)
    app.open_cockpit("cash")
    root.update()
    ck = app.cockpit

    def check(o):
        label, n, npv = want[o]
        assert f"需要：{label}　" in ck.link_lbl.cget("text") and ck.opt_btns["demand"][o].cget("bg") == S.GREEN
        assert ck.badge.cget("text") == f"見直す判断　{n}件" and _npv_row(ck) == npv
        assert npv[2].replace("（仮）", "万円") in ck.cash_items[2][1].cget("text")
        assert (app.ctx.focus, app.ctx.product, app.ctx.selected, app.ctx.week) == here and app.option == o
    check(first)
    ck.opt_btns["demand"][second].event_generate("<Button-1>")          # 窓の更新を待たずに確かめる
    check(second)
    if ck.last_switch_seconds >= 1.0:                  # 混んだ機械のために、もう 1 回だけ測る
        root.update()
        ck.select("demand", first)
        ck.select("demand", second)
    assert ck.last_switch_seconds < 1.0
    app.back()
    app.open_cockpit("cash")
    check(second)


@real
def test_f07_the_band_says_when_the_map_is_not_ready(app, data):
    app.open_cockpit("cash")
    ck = app.cockpit
    app.data = {"expected": data["expected"]}
    ck._say_link()
    assert "地図は読み込み中" in ck.link_lbl.cget("text")
    app.data = dict(data, minus5=dict(data["minus5"], problems=["①：x"]))
    ck.select("demand", "minus5")                      # 帯は 5 画面の条件。地図が数字を出せないことも書く
    assert "需要：5%減" in ck.link_lbl.cget("text") and "照合が通らない" in ck.link_lbl.cget("text")


@real
def test_the_band_follows_the_product_of_the_supply_screen(app):
    app.open_cockpit("supply")
    app.cockpit.quantity.select(SERUM)
    assert "製品：美容液" in app.cockpit.link_lbl.cget("text")


@real
def test_f06_f08_the_top_of_the_cash_screen(app, root):
    app.set_focus(CASE)
    app.open_cockpit("cash")
    ck = app.cockpit
    root.update()
    t = [[lb.cget("text") for lb in x] for x in ck.cash_items]
    assert t[0][1] == ck.vm["headline"] and t[1][1] == "必要 565万円 ／ 使える枠 500万円"
    assert t[2][1] == "増産の案 − 増産しない案　+604万円" and "年8%、仮。計画の後の予定の決済を含む" in t[2][2]
    for x in ck.cash_items:                            # 送らずに見える
        assert x[2].winfo_rooty() + x[2].winfo_height() < ck.canvas.winfo_rooty() + ck.canvas.winfo_height()
    ck.cash_items[1][3].event_generate("<Button-1>")
    root.update()
    assert ck.funding.frame.winfo_ismapped()
    fd = ck.vm["cash"]["funding"]
    raw = ck.cache["expected"]["raise_funding"]
    b = raw["balances"]
    assert raw["cum_profit"] - b["inventory"] - b["receivable"] + b["payable"] - b["prepaid_expense"] + b["accrued_expense"] \
        == pytest.approx(-raw["required"], abs=1)
    assert fd["rows"][fd["bold_row"] - 1][1] == "−565" and fd["rows"][-1][1] == "405" and "88週" in fd["rows"][-1][0]
    ck.select("raise_fund", "6m")
    assert "使える枠 600万円" in ck.cash_items[1][1].cget("text") and "枠に収まる" in ck.cash_items[1][2].cget("text")
    ck.cash_items[1][3].event_generate("<Button-1>")
    ck.cash_items[2][3].event_generate("<Button-1>")   # 下の NPV の表が見える所まで送る
    root.update()
    w = next(s for s in ck.sections["cash"] if s.key == "npv").frame
    assert not ck.funding.frame.winfo_ismapped() and 0 <= w.winfo_rooty() - ck.canvas.winfo_rooty() < ck.canvas.winfo_height()
    app.set_focus(BASE)                                # 基準の案を中心に見ても、増産の 2 つは増産の案の値
    app._push()
    assert [x[1].cget("text") for x in ck.cash_items[1:]] == ["必要 565万円 ／ 使える枠 600万円", t[2][1]]


def test_f08_no_table_when_the_rows_do_not_add_up():
    from wom.plan_cockpit import view_cash as VC
    b = dict.fromkeys(("inventory", "receivable", "payable", "prepaid_expense", "accrued_expense", "fixed_asset"), 0.0)
    fd = {"week": "2029-W19", "cum_profit": -1e6, "cum_cf": -3e6, "balances": dict(b, inventory=3e6, payable=1e6, accrued_expense=5e5),
          "opening": dict(b, inventory=5e5), "required": 3e6, "cost": 2e6, "cost_weeks": 4}
    ok = VC.funding(dict(fd, cum_cf=-2e6, required=2e6))
    assert ok["computed"] and [r[1] for r in ok["rows"]] == ["−100", "−300", "0", "+100", "+50", "+50", "−200", "200"]
    bad = VC.funding(dict(fd, required=2.5e6, cum_cf=-2e6))
    assert not bad["computed"] and bad["rows"] == [] and "合わない" in bad["sub"]
    assert not VC.funding(None)["computed"] and not VC.funding(dict(fd, required=0.0))["computed"]


@real
def test_f02_the_warning_names_its_case_and_product(app, root):
    app.set_focus(CASE)
    app.set_product(SERUM)
    app.select(("node", DIST))
    app.open_cockpit("supply")
    root.update()
    ck = app.cockpit
    assert ck.band_scope.cget("text").startswith("事業全体の見直し｜増産の案（C03）｜クリーム　")
    q, m, _r, _s = ck.band_items[0]
    assert q.cget("text").endswith("→ 供給の画面の、クリームの判断の欄へ") and m.cget("text").startswith("クリーム（全販路）：")
    q.event_generate("<Button-1>")
    root.update()
    box = ck.supply_list
    marked = [i for h, (i, _l) in zip(box.holders, box.items) if int(h.cget("highlightthickness"))]
    assert marked == ["S1"] and ck.quantity.product == SERUM == app.ctx.product
    h = box.holders[[i for i, _l in box.items].index("S1")]
    assert ck.canvas.winfo_rooty() <= h.winfo_rooty() < ck.canvas.winfo_rooty() + ck.canvas.winfo_height()
    ck.show("cash")
    assert not int(h.cget("highlightthickness"))


@real
def test_f04_the_comparison_says_what_is_done_and_what_is_not(tmp_path):
    from wom.cockpit import compare_view_model as V
    ws = str(tmp_path / "ws")                          # 表がまだ無い作業（5%減と同じ形）の写し
    shutil.copytree(os.path.join(TRIAL, "ws_95"), ws)
    x = V.comparison(ws, "C01", "C03")
    assert not x["available"] and x["label"] == "比べる表は未作成"
    assert all(w in x["reason"] for w in ("C01 と C03 は、どちらも計算済み", "計画は計算し直さない", "compare/C01__C03")) and "C02" not in x["reason"]


# ── 判断の境目（第 2 段 A）：地図のデモから開いた資金の画面 ─────────────────────────
@real
def test_boundary_in_the_cash_screen_from_the_map(app, root):
    """基準の案・増産の案のどちらを見ていても、同じ束の同じ表。開き直しても読み直さない。"""
    from wom.plan_cockpit import view_boundary as VB
    app.set_focus(BASE)
    app.open_cockpit("cash")
    ck, t = app.cockpit, time.time()
    while ck.boundary is None and time.time() - t < 120:
        root.update()
        time.sleep(0.02)
    if ck.boundary["bundle"] is None:
        pytest.skip("束がまだ無い（tools.decision_boundary build）")
    want = VB.parts(ck.plan, ck.boundary, ck.sel)
    assert want["boundary"]["computed"] and {k: ck.vm["cash"][k] for k in want} == want
    assert app._boundary is ck.boundary
    first = want["boundary_q2"]
    app.close_cockpit()
    app.set_focus(CASE)
    app.open_cockpit("cash")
    assert app.cockpit.boundary is app._boundary and app.cockpit.vm["cash"]["boundary_q2"] == first
    assert "（C01・C03）" in app.cockpit.vm["cash"]["boundary"]["sub"]
