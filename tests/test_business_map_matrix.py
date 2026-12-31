# -*- coding: utf-8 -*-
"""事業の地図（製品 × 販路のマトリクス）第 1 段（`requests/WOM_BusinessMap_Matrix_Stage1_Design_v0.2.md` §6 の X1〜X10・X12・X13）。

色の決まりと合成の計画（製品 3 × 販路 6 × 地域 2）は、output/ が無くても動く。実物の確認は output/judgment_trial が無ければ飛ばす。
"""
import csv
import os
import shutil
import time
from types import SimpleNamespace

import numpy as np
import pytest

from wom.finance.weeks import week_range
from wom.plan_cockpit import map_data as MD
from wom.plan_cockpit import map_demo as D
from wom.plan_cockpit import matrix_grid as MG
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import view_map as VMAP
from wom.plan_cockpit import view_matrix as VX
from wom.plan_cockpit.view_map import BASE, CASE

from test_plan_cockpit import PLAN, real
from test_plan_cockpit_screen import _new_root

CREAM, SERUM = "COS_Cream", "COS_Serum"
DIST, EC, STORE, THAI = "SG_Distributor", "SG_EC", "SG_Store", "TH_Distributor"
WEEKS = week_range("2026-W37", "2029-W52")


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


def _open(root, folder, data):
    a = D.MapDemo(root, folder, load=False)
    a._gen, a.data = 1, dict(data)
    a._show()
    root.update()
    return a


@pytest.fixture
def app(root, data):
    return _open(root, PLAN, data)


def _week(app, w):
    app.set_week(app.axis.weeks.index(w))


def _at(plan, data, focus, w, option="expected"):
    cs = data[option]["cases"]
    return VX.build(plan, VX.read_axes(plan), cs, focus, cs[BASE].weeks.index(w))


# ── 色の決まり（合成の並び） ─────────────────────────────────────────────
def _mc(pairs, weeks):
    """{(製品, 販路): (需要, 週末の未納)} -> MapCase（地図の配列は使わない）。"""
    d = {k: np.array(v[0]) for k, v in pairs.items()}
    u = {k: np.array(v[1]) for k, v in pairs.items()}
    return MD.MapCase("X", "x", "", SimpleNamespace(week_labels=weeks, plan_id="x", node_keys=list(pairs)),
                      {c: "leaf_out" for _p, c in pairs}, {}, {}, {}, {}, {}, d, {}, u, 24.0, {})


T = week_range("2028-W45", "2029-W06")                 # 14 週（2028 年は 52 週）
Z = [0] * 14


@pytest.mark.parametrize("d,u,w,state,ahead,seen", [
    (Z, [0, 0, 3] + [0] * 11, 2, VX.RED, None, "2028-W50"),                       # 需要 0 でも、持ち越しがあれば赤
    ([1] * 14, [0, 0, 0, 2, 0, 1] + [0] * 8, 0, VX.YELLOW, 3, "2028-W48"),        # 最初に未納になる週まで
    ([1] * 14, [0, 0, 0, 0, 2] + [0] * 9, 0, VX.GREEN, None, "2028-W48"),         # 4 週後は、見る範囲の外
    ([0, 0, 0, 1] + [0] * 10, Z, 0, VX.GREEN, None, "2028-W48"),                  # N 週以内に需要が始まる
    ([0, 0, 0, 0, 1] + [0] * 9, Z, 0, VX.GRAY, None, "2028-W48"),
    (Z, Z, 10, VX.GRAY, None, "2029-W06"),                                        # ちょうど期間の終わりまで確かめられる
    (Z, Z, 11, VX.END, None, "2029-W06"),                                         # 需要が 0 でも、灰にしない
    ([1] * 14, Z, 13, VX.END, None, "2029-W06"),
    ([1] * 14, [0] * 13 + [1], 12, VX.YELLOW, 1, "2029-W06"),                     # 期間末でも、先の未納が見えれば黄
    ([1] * 14, [0] * 13 + [1], 13, VX.RED, None, "2029-W06")])
def test_the_rule_of_the_colours(d, u, w, state, ahead, seen):
    c = VX.cell(_mc({("p", "c"): (d, u)}, T), "p", "c", w, 3)
    assert (c.state, c.ahead, c.seen_to, c.lots) == (state, ahead, seen, u[w])
    if state == VX.YELLOW:                             # 大きな数字は、黄でも lot
        assert c.number == "0" and c.word == f"{ahead} 週後に未納" and T[w + ahead] in c.small


def test_a_pair_that_is_not_in_the_model_has_no_number():
    c = VX.cell(_mc({("p", "c"): (Z, Z)}, T), "p", "other", 0, 3)
    assert (c.state, c.lots, c.number) == (VX.ABSENT, None, "—") and "モデルに無い" in c.reason


def test_the_axes_come_from_the_plan_tables(plan):
    ax = VX.read_axes(plan)
    assert ax.products == (SERUM, CREAM)
    assert [(c.channel, c.market, c.region) for c in ax.columns] == [
        (STORE, "SG", "SEA"), (EC, "SG", "SEA"), (DIST, "SG", "SEA"), (THAI, "TH", "SEA")]
    assert plan["matrix"] == {"lookahead": 8, "problem": "", "start": "matrix", "start_problem": ""}


# ── 実物の数（X1〜X6） ────────────────────────────────────────────────
@real
def test_x1_x2_the_numbers_of_2029_w30(plan, data):
    b, c = _at(plan, data, BASE, "2029-W30"), _at(plan, data, CASE, "2029-W30")
    n = lambda m, p: [m.cells[(p, x)].lots for x in (DIST, EC, STORE, THAI)]
    assert n(b, CREAM) == [24, 9, 4, 0] and n(b, SERUM) == [22, 13, 1, 0]
    assert b.row_total == {SERUM: 36, CREAM: 37} and b.headline == "赤 6 組・黄 0 組・緑 2 組／未納の計 73 lot"
    assert b.market_text == {("SEA", "SG"): "赤 6・黄 0", ("SEA", "TH"): "赤 0・黄 0"}
    assert n(c, CREAM) == [0, 0, 0, 0] and n(c, SERUM) == n(b, SERUM)
    assert {c.cells[(CREAM, x.channel)].state for x in c.axes.columns} == {VX.GREEN}


@real
def test_x3_yellow_comes_before_red(plan, data):
    s = lambda w, p=CREAM, x=DIST: _at(plan, data, BASE, w).cells[(p, x)]
    assert s("2029-W01").state == VX.GREEN
    assert (s("2029-W02").state, s("2029-W02").word, s("2029-W02").lots) == (VX.YELLOW, "8 週後に未納", 0)
    assert (s("2029-W10").state, s("2029-W10").lots) == (VX.RED, 1)
    mc = data["expected"]["cases"][BASE]
    i = int(np.flatnonzero(mc.unmet[(SERUM, EC)])[0])
    got = [VX.cell(mc, SERUM, EC, w, 8) for w in range(i - 9, i + 1)]
    assert [c.state for c in got] == [VX.GREEN] + [VX.YELLOW] * 8 + [VX.RED]
    assert [c.ahead for c in got[1:9]] == list(range(8, 0, -1))


@real
def test_x4_gray_ends_n_weeks_before_the_demand(data):
    for mc in data["expected"]["cases"].values():
        for k, d in mc.demand.items():
            i = int(np.flatnonzero(d)[0])
            st = [VX.cell(mc, *k, w, 8).state for w in range(i + 1)]
            assert set(st[:i - 8]) == {VX.GRAY} and not set(st[i - 8:]) - {VX.GREEN, VX.YELLOW}, k


@real
@pytest.mark.parametrize("focus,w,now,end,head", [
    (BASE, "2028-W11", 0, 192, "赤 0 組・黄 0 組・緑 8 組"), (BASE, "2029-W10", 1, 192, "赤 1 組・黄 3 組・緑 4 組"),
    (BASE, "2029-W52", 192, 192, "赤 8 組・黄 0 組・緑 0 組"), (CASE, "2028-W11", 0, 104, "赤 0 組・黄 0 組・緑 8 組")])
def test_f01_the_week_and_the_end_side_by_side(app, focus, w, now, end, head):
    app.set_focus(focus)
    _week(app, w)
    assert app.mx_now.cget("text") == f"全 8 組｜選んだ週末 {w}：{now} lot"
    assert app.mx_end.cget("text") == f"全 8 組｜計画の最後の週末 2029-W52：{end} lot"
    assert app.mx_head.cget("text").startswith(head) and w in app.mx_span.cget("text")
    assert "クリーム（全販路）" in app.explain.cget("text") and "88 lot" in app.explain.cget("text")
    assert app.mx_title.cget("text") == "クリーム × 直営店" and app.mx_cells[2][1].cget("text").startswith("19\n")


@real
def test_f05_the_words_of_the_hatched_cells(app, root):
    app.set_focus(CASE)
    _week(app, "2029-W52")
    root.update()
    c = app.matrix.cells[(CREAM, STORE)]
    assert (c.state, c.word, c.lots) == (VX.END, "今週末の未納", 0) and c.small.replace("\n", "") == "計画の終わりのため、翌週から先は確かめられない"
    assert "今週末の未納 0 lot" in app.mx_state.cget("text") and app.matrix.row_total[SERUM] == 104
    _texts_fit(app)
    _week(app, "2029-W48")
    root.update()
    assert app.matrix.cells[(CREAM, STORE)].small == "確かめられたのは 2029-W52 まで"
    assert "0 lot（確かめられたのは 2029-W52 まで）" in app.mx_state.cget("text")
    _texts_fit(app)
    _week(app, "2029-W30")                             # 文字の位置は、元へ戻る
    root.update()
    _texts_fit(app)


@real
def test_x5_the_end_of_the_plan_is_not_green(plan, data):
    st = lambda w, f, p: {_at(plan, data, f, w).cells[(p, x)].state for x in (STORE, EC, DIST, THAI)}
    assert st("2029-W44", CASE, CREAM) == {VX.GREEN} and st("2029-W45", CASE, CREAM) == {VX.END}
    assert st("2029-W52", CASE, CREAM) == {VX.END} and st("2029-W52", BASE, CREAM) == {VX.RED}


@real
def test_x6_every_number_is_the_number_of_the_map(plan, data):
    ax = VX.read_axes(plan)
    for d in data.values():
        cs = d["cases"]
        for f, mc in cs.items():
            for w in range(len(mc.weeks)):
                m = VX.build(plan, ax, cs, f, w)
                assert set(m.cells) == set(mc.unmet)
                for (p, c), x in m.cells.items():
                    assert x.lots == int(mc.unmet[(p, c)][w])
                    if w % 13 == 0:                    # 世界地図の横の欄と、事業の地図の横の欄
                        t = {r[0]: r[1:] for r in VMAP.table(cs, p, ("node", c), w)}
                        s = VX.side_rows(cs, p, c, w)
                        assert t["その週末の未納"] == s[0][1:] and t["計画の終わりまでの未納"] == s[1][1:]
                        assert x.lots == s[0][1 if f == BASE else 2]
                for p in ax.products:
                    assert m.row_total[p] == int(VMAP.total_unmet(mc, p)[w])


# ── 画面（X7・X8・X10・X12） ───────────────────────────────────────────
def _texts_fit(app):
    """マスの 3 つの文字が、マスの中に入り、上下に重ならない。"""
    cv = app.grid_.canvas
    for k, it in app.grid_.items.items():
        x0, y0, x1, y1 = app.grid_.boxes[k]
        bb = [cv.bbox(it[t]) for t in ("word", "num", "small")]
        for a, b, c, d in bb:
            assert x0 < a and c < x1 and y0 < b and d < y1, k
        assert bb[0][3] <= bb[1][1] + 2 and bb[1][3] <= bb[2][1] + 2, (k, bb)


@real
def test_the_screen_starts_with_the_matrix(app):
    assert app.view == "matrix" and app.mx.winfo_ismapped()
    assert (app.ctx.product, app.ctx.channel) == (CREAM, STORE) == app.grid_.selected       # map_product × 最初の列
    assert app.mx_btns["map"].winfo_ismapped() and app.mx_btns["supply"].cget("state") == "normal"
    assert app.grid_.size == (4, 2)                    # 1440×900 で、8 マスが送らずに見える
    _texts_fit(app)


@real
def test_the_screen_shows_the_matrix_of_the_week(app):
    _week(app, "2029-W30")
    t = app.grid_.texts()
    for x in ("24 lot", "9 lot", "4 lot", "22 lot", "13 lot", "1 lot", "36 lot", "37 lot", "赤 6・黄 0", "東南アジア", "タイ"):
        assert x in t, x
    assert app.mx_head.cget("text") == "赤 6 組・黄 0 組・緑 2 組／未納の計 73 lot"
    app.pick_cell(CREAM, DIST)
    assert [[c.cget("text") for c in r] for r in app.mx_cells][1:] == [
        ["その週末の未納", "24\n(576)", "0\n(0)", "-24"], ["計画の最後の週末の未納", "47\n(1,128)", "0\n(0)", "-47"],
        ["最初の未納の週", "2029-W10", "なし", ""]]


@real
@pytest.mark.parametrize("focus", [BASE, CASE])
def test_x7_round_trip(app, root, focus):
    app.set_focus(focus)
    _week(app, "2029-W30")
    app.pick_cell(CREAM, DIST)
    here = (focus, app.axis.weeks.index("2029-W30"))
    app.open_map()
    root.update()
    assert app.view == "map" and not app.mx.winfo_ismapped() and (app.ctx.focus, app.ctx.week) == here
    assert all(pn.picked() == ("node", DIST) for pn in app.panels()) and app.main._sku_var.get() == CREAM
    assert {pn._week for pn in app.panels()} == {here[1]}
    # ① 工場・DC・区間を調べ、5 画面へ行って戻っても、起点のマスは変わらない
    app.insets[1][2].opt.on_pick(("node", "Factory_JP"))
    app.open_cockpit("supply")
    root.update()
    assert app.cockpit.quantity.product == CREAM and app.cockpit.quantity.mark[0] == "2029-W30"
    app.back()
    app.select(("node", "DC_SG"))
    app.select(("edge", ("DC_SG", EC)))
    app.show_view("matrix")
    root.update()
    assert app.grid_.selected == (CREAM, DIST) and (app.ctx.focus, app.ctx.week) == here
    assert app.mx_title.cget("text") == "クリーム × 代理店（シンガポール）"
    # ② 別の販路を押したら、それが起点
    app.open_map()
    app.insets[0][2].opt.on_pick(("node", EC))
    app.show_view("matrix")
    assert app.grid_.selected == (CREAM, EC)
    # ③ 製品を切り替えたら、起点の製品も
    app.pick_cell(CREAM, DIST)
    app.open_map()
    app.set_product(SERUM)
    app.show_view("matrix")
    assert app.grid_.selected == (SERUM, DIST) and (app.ctx.focus, app.ctx.week) == here


@real
def test_to_the_supply_screen_and_back(app, root):
    _week(app, "2029-W30")
    app.pick_cell(CREAM, DIST)
    app.ctx.selected = ("node", "Factory_JP")          # 前に地図で工場を調べた後
    app.mx_btns["supply"].invoke()
    root.update()
    q = app.cockpit.quantity
    assert (q.product, q.mark[0], q.mark[2]) == (CREAM, "2029-W30", DIST)
    q.select(SERUM)                                    # 5 画面で製品を替えると、起点の製品も替わる
    app.back()
    assert app.view == "matrix" and app.grid_.selected == (SERUM, DIST) == (app.ctx.product, app.ctx.channel)


@real
def test_the_product_button_moves_the_cell(app):
    app.pick_cell(CREAM, EC)
    app.set_product(SERUM)
    assert app.grid_.selected == (SERUM, EC) and app.btns["product"][SERUM].cget("fg") == "white"


@real
def test_x8_the_places_never_change(app, root):
    def heads():
        cv = app.grid_.canvas
        return [(cv.itemcget(i, "text"), cv.coords(i)) for i in cv.find_withtag("head")], dict(app.grid_.boxes)
    first = heads()
    for o in ("minus5", "minus20", "expected"):
        app.set_option(o)
        for foc in (CASE, BASE):
            app.set_focus(foc)
            for w in ("2027-W01", "2029-W10", "2029-W52"):
                _week(app, w)
                app.set_product(SERUM if w.endswith("10") else CREAM)
                root.update()
                assert heads() == first


@real
def test_x10_speed_and_play(app, root):
    s = []
    for i in range(100, 172):
        t = time.perf_counter()
        app.set_week(i)
        root.update_idletasks()
        s.append(time.perf_counter() - t)
    assert max(s) < 1.0 and np.median(s) < 0.2
    app.set_focus(CASE)
    assert app.last_switch_seconds < 1.0
    _week(app, "2029-W09")
    app.set_focus(BASE)
    app.toggle_play()
    assert app._playing and app.matrix.cells[(CREAM, DIST)].state == VX.RED       # W10
    timer = app._after
    app.pick_cell(CREAM, DIST)                         # マスを押すと、週を決めて止まる
    assert not app._playing and app._after is None and app.axis.weeks[app.ctx.week] == "2029-W10"
    assert timer not in root.tk.call("after", "info")
    app.toggle_play()
    app.open_map()
    assert not app._playing and app._after is None and {pn._week for pn in app.panels()} == {app.ctx.week}


@real
def test_x12_a_failed_check_leaves_no_number(app, root, data):
    _week(app, "2029-W30")
    app.pick_cell(CREAM, DIST)
    app.data["minus5"] = dict(data["minus5"], problems=["①：ためしの食い違い"])
    app.set_option("minus5")
    root.update()
    t = [x for x in app.grid_.texts() if x]
    assert "—" in t and not [x for x in t if "lot" in x or any(c.isdigit() for c in x)], t
    assert app.mx_head.cget("text") == "未算定 8 組" and not app.mx_cells and app.mx_sub.cget("text") == ""
    assert "ためしの食い違い" in app.mx_notes.cget("text") and app.explain.cget("text") == "" == app.question.cget("text")
    assert not app.mx_next.winfo_ismapped() and app.week_lbl.cget("text") == "―"
    app.open_map()
    assert app.view == "matrix"
    app.set_option("expected")
    root.update()
    assert "24 lot" in app.grid_.texts() and app.mx_next.winfo_ismapped()


def test_nothing_is_shown_before_the_checks(root):
    a = _open(root, PLAN, {})
    assert a.mx_head.cget("text") == "読み込み中 8 組" and not any("lot" in x for x in a.grid_.texts())
    assert not a.mx_next.winfo_ismapped()


# ── 計画の表（X9・X13） ────────────────────────────────────────────────
def _copy(tmp_path, drop=(), add=()):
    d = str(tmp_path / "p")
    shutil.copytree(PLAN, d)
    p = os.path.join(d, "plan.csv")
    t = [x for x in open(p, encoding="utf-8-sig").read().splitlines() if not x.startswith(tuple(drop) or ("\0",))]
    open(p, "w", encoding="utf-8", newline="").write("\n".join(t + list(add)) + "\n")
    return d


@real
def test_x13_an_older_plan_starts_with_the_world_map(root, data, tmp_path):
    a = _open(root, _copy(tmp_path, drop=("demo_start", "matrix_lookahead")), data)
    assert a.view == "map" and not a.mx.winfo_ismapped() and a.main.flows is data["expected"]["cases"][BASE].flows
    assert a.axis.weeks[a.ctx.week] == "2028-W11" and a.ctx.selected is None
    a.show_view("matrix")
    root.update()
    assert "matrix_lookahead_weeks" in a.mx_notes.cget("text") and "未設定" in a.mx_notes.cget("text")
    assert not any("lot" in x for x in a.grid_.texts())
    a.show_view("map")
    assert a.main.flows is not None and a.next_btns["supply"].cget("state") == "normal"


@pytest.mark.parametrize("n", ["0", "-3", "8.5", "abc"])
def test_a_wrong_setting_does_not_break_the_other_screens(tmp_path, n):
    m = PL.read_plan(_copy(tmp_path, ("demo_start", "matrix_lookahead"),
                           (f"matrix_lookahead_weeks,{n},", "demo_start,matrx,")))["matrix"]
    assert m["lookahead"] is None and "整数" in m["problem"] and m["start"] == "map" and "matrx" in m["start_problem"]


@pytest.fixture
def wide(tmp_path):
    """製品 3 × 販路 6 × 地域 2。1 つの組（3 つ目の製品 × 最後の販路）は、モデルに無い。"""
    d = _copy(tmp_path, add=("sku_name:P3,三つ目の製品,", "name:G2,二つ目の地域,", "name:M3,三つ目の市場,", "name:C5,五つ目の販路,",
                             "name:C6,六つ目の販路,"))
    for fn, rows in (("nodes.csv", [["C5", "channel", "", "1"], ["C6", "channel", "", "2"]]),
                     ("markets.csv", [["C6", "M3", "G2"], ["C5", "M3", "G2"]])):
        p = os.path.join(d, fn)
        have = list(csv.reader(open(p, encoding="utf-8-sig")))
        with open(p, "w", encoding="utf-8", newline="") as fh:
            csv.writer(fh, lineterminator="\n").writerows([r for r in have if r] + rows)
    prods, chans, n = [SERUM, CREAM, "P3"], [STORE, EC, DIST, THAI, "C5", "C6"], len(WEEKS)
    cs = {}
    for f_ in (BASE, CASE):
        pairs = {}
        for i, p in enumerate(prods):
            for j, c in enumerate(chans):
                if (p, c) != ("P3", "C6"):
                    u = np.zeros(n, dtype=int)
                    u[100 + 5 * j:] = (i + 1) * (j + 1) if f_ == BASE else 0
                    pairs[(p, c)] = (np.ones(n, dtype=int), u)
        cs[f_] = _mc(pairs, WEEKS)
    vals = {k: {} for k in (BASE, CASE)}
    return d, {o: {"cases": cs, "values": vals, "problems": []} for o in ("expected", "minus5", "minus20")}


def test_x9_another_plan_needs_no_code(root, wide):
    d, data = wide
    a = _open(root, d, data)
    a.set_week(WEEKS.index("2029-W30"))
    root.update()
    assert [c.channel for c in a.axes.columns] == [STORE, EC, DIST, THAI, "C5", "C6"] and a.grid_.size == (6, 3)
    a.set_focus(CASE)                                  # 斜線（計画の終わり）が、狭いマスに入る
    a.set_week(len(WEEKS) - 1)
    root.update()
    assert VX.END in {c.state for c in a.matrix.cells.values()}
    _texts_fit(a)
    a.set_focus(BASE)
    for w in ("2029-W30", "2028-W30", "2028-W32", "2026-W37"):          # 赤・黄・緑の、いちばん長い文字
        a.set_week(WEEKS.index(w))
        root.update()
        _texts_fit(a)
    a.set_week(WEEKS.index("2029-W30"))
    root.update()
    t = a.grid_.texts()
    for x in ("東南アジア", "二つ目の地域", "三つ目の市場", "五つ目の販路", "三つ目の製品"):
        assert x in t
    cv = a.grid_.canvas
    assert len(cv.find_withtag("region_line")) == 3 and len(cv.find_withtag("market_line")) == 1
    m = a.matrix
    assert m.cells[("P3", "C6")].state == VX.ABSENT and "—" in t
    assert m.row_total["P3"] == 3 * (1 + 2 + 3 + 4 + 5) and m.row_total[SERUM] == 21
    assert "未納の計 108 lot" in a.mx_head.cget("text") and "モデルに無い 1 組" in a.mx_head.cget("text")
    assert a.mx_head.cget("text").startswith("赤 17 組") and m.region_text["G2"] == "赤 5・黄 0"
    a.pick_cell("P3", "C6")                            # 理由を出すだけで、地図へは進めない
    root.update()
    assert "モデルに無い" in a.mx_notes.cget("text") and not a.mx_next.winfo_ismapped() and not a.mx_cells
    a.open_map()
    a.open_cell_supply()
    assert a.view == "matrix" and a.cockpit is None
    a.pick_cell("P3", "C5")
    root.update()
    assert a.mx_next.winfo_ismapped()


def test_a_small_window_scrolls_and_keeps_the_names(root, wide):
    d, data = wide
    root.geometry("1000x700+0+0")
    root.update()
    a = _open(root, d, data)
    root.update()
    g = a.grid_
    assert g.size[0] < 6 and g.xbar.winfo_ismapped() and "六つ目の販路" not in g.texts()
    a.pick_cell(CREAM, "C6")                           # 選んだマスが見える所まで送る
    root.update()
    assert (CREAM, "C6") in g.boxes and "六つ目の販路" in g.texts() and "クリーム" in g.texts()
    g.canvas.event_generate("<Button-1>", x=int(g.boxes[(CREAM, "C5")][0] + 9), y=int(g.boxes[(CREAM, "C5")][1] + 9))
    assert (a.ctx.product, a.ctx.channel) == (CREAM, "C5")


def test_a_channel_that_the_plan_does_not_list_stops_the_matrix(plan, wide):
    _d, data = wide                                    # 計画の表に無い販路を黙って落とすと、合計が足りなくなる
    m = VX.build(plan, VX.read_axes(plan), data["expected"]["cases"], BASE, 0)
    assert "C5" in m.reasons[0] and all(c.lots is None for c in m.cells.values()) and set(m.row_total.values()) == {None}


def test_no_name_of_the_plan_is_in_the_code(plan):
    import inspect
    names = set(plan["sku_names"]) | set(plan["sku_names"].values()) | {c.channel for c in VX.read_axes(plan).columns}
    names |= {plan["names"][k] for k in ("SG", "TH", "SEA", DIST, EC, STORE, THAI)} | {"2029-W", "2028-W"}
    for mod in (VX, MG, D):
        src = inspect.getsource(mod)
        assert not [n for n in names if n in src], mod.__name__
