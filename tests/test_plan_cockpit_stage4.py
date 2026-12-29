# -*- coding: utf-8 -*-
"""経営コックピット 段4「四半期で、販路・市場を見る」：受入 Q1〜Q9（設計 段4 §3・§4、T8・T9・T11）。

合成の表（Q3・Q5〜Q7）は output/ が無くても動く。実物の値は output/judgment_trial が無ければ飛ばす。
"""
import copy
import itertools
import os
import shutil

import pytest

from test_plan_cockpit import HAVE, PLAN, real
from test_plan_cockpit_screen import _new_root
from test_plan_cockpit_stage2 import SW, _small_plan, _write_case
from wom.finance.weeks import week_ord, week_range
from wom.plan_cockpit import PlanError
from wom.plan_cockpit import goods as GD
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import psi as PS
from wom.plan_cockpit import results as RS
from wom.plan_cockpit import screen as S
from wom.plan_cockpit import view_goods as VG
from wom.plan_cockpit import view_model as VM
from wom.plan_cockpit import view_quarters as VQ

CHS = ("CH1", "CH2", "CH3", "CH4")


# ── 合成 ──────────────────────────────────────────────────────────────
def _psi(channels, late=0):
    """1 販路・1 週 12 lot（3 製品 × 4）。late：CH1 の最後の late 週は、毎週 1 lot が届かない。"""
    n = len(SW)
    miss = [1 if i >= n - late else 0 for i in range(n)]
    out = {"computed": True, "weeks": list(SW), "channels": {"PA": {}}, "series": {"PA": {}}}
    for c in channels:
        m = miss if c == channels[0] else [0] * n
        out["series"]["PA"][c] = {"ship": [12 - x for x in m]}
        out["channels"]["PA"][c] = {"unmet": list(itertools.accumulate(m))}
    return out


def _values(g, channels, raise_cost=5.0, late=0):
    """財務層の値の合成：1 週の利益 ＝ 販路の利益 − 案の費用。"""
    n = len(SW)
    left = sum(c["left"] for c in g["channels"]) / n
    return {"weeks": list(SW), "profit_weekly": [left - raise_cost] * n, "psi": _psi(channels, late),
            "common_weekly": {"raise": [raise_cost] * n, "fixed": [0.0] * n, "depreciation": [0.0] * n}}


def _markets(rows):
    return [dict(channel=c, market=m, region=r, row=i + 2) for i, (c, m, r) in enumerate(rows)]


@pytest.fixture
def small(tmp_path):
    _write_case(tmp_path, channels=CHS, cap=20)
    g = GD.load(str(tmp_path), SW, week_range("2027-W14", "2027-W26"))
    assert g["computed"], g["reasons"]
    return g


def test_q7_two_regions_have_subtotals(small):
    """Q7：2 つの地域の合成の計画。小計は地域の数だけ出て、合計と合う。地域が 1 つなら小計は出ない。"""
    g = small
    plan = _small_plan({"M1": "国1", "R1": "地域1"})
    plan["markets"] = _markets([("CH1", "M1", "R1"), ("CH2", "M2", "R2"), ("CH3", "M1", "R1"), ("CH4", "M3", "R2")])
    m = VQ.markets(plan, g, _values(g, CHS), None, False, None)
    assert m["computed"], m["reasons"]
    cells = m["views"]["all"]["cells"]
    assert [r[0] for r in cells[1:]] == ["国1", "小計　地域1", "M2", "M3", "小計　R2", "市場の合計", "共通・未配賦の費用（引く）",
                                         "　うち 案の費用", "全体の残る利益"]
    t = VQ.market_totals(plan, g, _values(g, CHS), None)
    k = {(r["kind"], r["id"]): sum(r["left"]) for r in t["rows"]}
    assert k[("region", "R1")] == k[("market", "M1")] == k[("region", "R2")] == sum(t["total"]["left"]) / 2
    assert sum(t["total"]["left"]) - sum(t["common_total"]) == pytest.approx(sum(t["profit"]))
    plan["markets"] = _markets([(c, "M" + c, "R1") for c in CHS])
    assert not any("小計" in r[0] for r in VQ.markets(plan, g, _values(g, CHS), None, False, None)["views"]["all"]["cells"])


def test_q6_unlisted_channel_is_kept(small):
    """T9：表に無い販路は「地域未分類」に出て、合計から落ちない。知らない販路・表が無い計画は、理由を出す。"""
    g = small
    plan = _small_plan()
    plan["markets"] = _markets([("CH1", "M1", "R1")])
    t = VQ.market_totals(plan, g, _values(g, CHS), None)
    assert [(r["kind"], r["nodes"]) for r in t["rows"]] == [("market", ["CH1"]), ("unclassified", ["CH2", "CH3", "CH4"])]
    assert sum(sum(r["left"]) for r in t["rows"]) == pytest.approx(g["p0_ledger"])
    assert VQ.markets(plan, g, _values(g, CHS), None, False, None)["views"]["all"]["cells"][2][0] == "地域未分類"
    plan["markets"] = _markets([("CH1", "M1", "R1"), ("ZZ", "M1", "R1")])
    m = VQ.markets(plan, g, _values(g, CHS), None, False, None)
    assert not m["computed"] and "3 行目" in m["reasons"][0] and "ZZ" in m["reasons"][0]
    plan["markets"] = []
    assert "markets.csv" in VQ.markets(plan, g, _values(g, CHS), None, False, None)["reasons"][0]


def test_q4_mismatch_stops(small):
    """市場の側の利益と財務層の利益が合わなければ、数字を出さない。"""
    plan = _small_plan()
    plan["markets"] = _markets([(c, "M1", "R1") for c in CHS])
    v = _values(small, CHS)
    v["profit_weekly"][20] += 10.0
    m = VQ.markets(plan, small, v, None, False, None)
    assert not m["computed"] and "27Q2" in m["reasons"][0] and "views" not in m


def test_unset_overhead_is_not_zero(small):
    plan = _small_plan()
    plan["markets"] = _markets([(c, "M1", "R1") for c in CHS])
    m = VQ.markets(plan, small, _values(small, CHS), {"computed": False}, False, None)
    cells = m["views"]["all"]["cells"]
    assert cells[-2][0].endswith("間接部門の人とAI") and cells[-2][4] == "未設定"
    assert cells[-1][0] == "間接部門の費用を引く前の利益"
    for r in cells[-4:]:                                     # 共通の費用と残る利益の行：利益以外の欄は空（大杉さんの決定、2026-12-29）
        assert r[1:4] + r[5:] == [""] * 5 and r[4], r
    assert not any("対象外" in x for v in m["views"].values() for r in v["cells"] for x in r)


def test_q5_t8_delivered_and_unmet_by_quarter(tmp_path):
    """T8：第1四半期の要求 10、期内の納品 8、次の四半期に 2 → 納品 8・2、四半期末の未納 2・0（後で届いても 0 に直さない）。"""
    def w(name, head, rows):
        (tmp_path / name).write_text("\n".join([",".join(head)] + [",".join(map(str, r)) for r in rows]) + "\n",
                                     encoding="utf-8")
    ship = [0] * len(SW)
    ship[5], ship[15] = 8, 2
    dem = [0] * len(SW)
    dem[5] = 10
    w("psi.csv", ["product", "node_id", "node_type", "week", "P", "S", "ship", "CO", "I"],
      [["PA", "CH1", "leaf_out", wk, ship[i], dem[i], ship[i], 0, 0] for i, wk in enumerate(SW)])
    w("requests.csv", ["product", "node_id", "lot_id", "request_week", "ship_week"],
      [["PA", "CH1", f"PA:CH1:{SW[5]}:{j:05d}", SW[5], SW[5] if j < 8 else SW[15]] for j in range(10)])
    w("flow_check_nodes.csv", ["product", "node", "opening_I"], [["PA", "CH1", 0]])
    w("capacity.csv", ["product", "factory", "week", "shippable_soft", "closed"], [["PA", "FAC", wk, 9, 0] for wk in SW])
    bk = [dict(first_week=b["weeks"][0], last_week=b["weeks"][-1]) for b in GD.buckets(SW)]
    assert VQ.lots_by_bucket(PS.read_tables(str(tmp_path)), bk) == {"CH1": {"delivered": [8, 2], "unmet": [2, 0]}}


def test_q3_rate_rules():
    """率は合計 ÷ 合計、差はポイント、売上 0 は「—」。"""
    assert VQ.t_rate(VQ.rate(0.0, 0.0)) == "—" and VQ.t_rate(VQ.rate(350.0, 1000.0)) == "35.0%"
    assert VQ.t_rate(VQ.rate(-50.0, 1000.0)) == "−5.0%"
    assert VQ.d_rate(35.0, 30.0, "ポイント") == "+5.0ポイント" and VQ.d_rate(35.0, None) == "" == VQ.d_rate(None, 3.0)
    m = VQ._measures([{"revenue_by_bucket": [100.0, 300.0], "gp_by_bucket": [50.0, 30.0], "expense_by_bucket": [0, 0]}])
    assert VQ.rate(sum(m["gp"]), sum(m["revenue"])) == 20.0                  # 四半期の率の平均（30%）ではない
    bk = [{"label": f"Q{i}"} for i in range(4)]
    s = VQ.rate_sentence(["A", "B"], [[None, 30.0, 35.0, 35.0], [50.0, 50.2, 50.1, 50.0]], bk)
    assert s == "粗利率が変わる販路：AはQ2に5.0ポイント上がる。ほかは、ほぼ変わらない"


def test_q8_long_plan_chooses_the_year(small):
    """四半期が多い計画は、表示する年を選ぶ。全期間の列は、表示する年に関係なく全部の合計。"""
    g = copy.deepcopy(small)
    b0 = g["buckets"][0]
    g["buckets"] = [dict(b0, label=f"{y}Q{q}", year=2000 + y, quarter=q) for y in range(27, 32) for q in (1, 2, 3, 4)]
    for c in g["channels"]:
        for k in ("revenue_by_bucket", "gp_by_bucket", "expense_by_bucket"):
            c[k] = [c[k][0]] * 20
    q = VQ.channel_quarters(["a", "b", "c", "d"], g["channels"], {"end": 19}, g, None)
    assert [gr["key"] for gr in q["groups"]] == ["measure", "year"] and len(q["views"]) == 20
    a, b = q["views"]["revenue|2027"]["cells"], q["views"]["revenue|2031"]["cells"]
    assert len(a[0]) == 6 and a[-1][-1] == b[-1][-1]
    assert q["views"]["revenue|2027"]["end_col"] is None and q["views"]["revenue|2031"]["end_col"] == 4


@pytest.mark.parametrize("rows,words", [
    (["A,M1,R1", "A,M2,R1"], ["3 行目", "2 行目にもある"]), (["A,M1,R1", "B,M1,R2"], ["3 行目", "'M1' の地域 'R2'"]),
    (["A,M1,"], ["2 行目：region が空欄"]), ([",M1,R1"], ["2 行目：channel が空欄"]), (["NO,M1,R1"], ["2 行目", "'NO'"])])
def test_q6_markets_csv_is_checked(tmp_path, rows, words):
    d = tmp_path / "p"
    shutil.copytree(PLAN, d)
    ch = [n["node_id"] for n in PL.read_plan(PLAN)["nodes"] if n["role"] == "channel"]
    body = "\n".join(["channel,market,region"] + rows) + "\n"
    body = body.replace("A,M", ch[0] + ",M").replace("B,M", ch[1] + ",M")
    (d / "markets.csv").write_text(body, encoding="utf-8")
    with pytest.raises(PlanError) as e:
        PL.read_plan(str(d))
    assert all(w in str(e.value) for w in ["markets.csv"] + words), str(e.value)
    os.remove(d / "markets.csv")
    assert PL.read_plan(str(d))["markets"] == []


def test_q7_no_names_in_code():
    """市場・地域・販路の名前がコードに無い。"""
    plan = PL.read_plan(PLAN)
    src = "".join(open(os.path.join(os.path.dirname(VQ.__file__), f), encoding="utf-8").read()
                  for f in ("view_quarters.py", "view_goods.py", "goods.py", "view_model.py", "screen.py"))
    words = {r["channel"] for r in plan["markets"]} | {f'"{r[k]}"' for r in plan["markets"] for k in ("market", "region")}
    words |= {plan["names"][r[k]] for r in plan["markets"] for k in ("market", "region")}
    assert len(words) > 6 and not [w for w in words if w in src]


# ── 実物 ──────────────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def cache():
    if not HAVE:
        pytest.skip("飛ばした：output/judgment_trial が無い")
    plan = PL.read_plan(PLAN)
    return plan, RS.load_all(plan)


def _vm(plan, cache, **kw):
    sel = dict(PL.default_selection(plan), **kw)
    return VM.build(plan, RS.get(cache, plan, sel), sel, cache)


@real
def test_q1_q2_quarters_add_up(cache):
    """Q1：四半期の売上の合計 ＝ 年の売上・全期間の売上。Q2：四半期の販路の利益の合計 ＝ 全期間の販路の利益。"""
    plan, c = cache
    want = {"expected": 1123328040, "minus5": 1098416280, "minus20": 925135440}
    left = {"SG_Distributor": 200049324, "SG_Store": 167197704, "SG_EC": 159720324, "TH_Distributor": 86725980}
    for opt in plan["results"]:
        g = c[opt]["goods"]
        years = [b["year"] for b in g["buckets"]]
        for ch in g["channels"]:
            for y in set(years):
                got = sum(v for v, yy in zip(ch["revenue_by_bucket"], years) if yy == y)
                assert got == pytest.approx(ch["revenue_by_year"].get(str(y), 0.0), abs=1)
            m = VQ._measures([ch])
            assert sum(m["left"]) == pytest.approx(ch["left"], abs=1)
            if opt == "expected":
                assert sum(m["left"]) == pytest.approx(left[ch["node"]], abs=1)
        assert sum(VQ._measures(g["channels"])["revenue"]) == pytest.approx(want[opt], abs=1)
        assert sum(sum(ch["expense_by_bucket"]) for ch in g["channels"]) == pytest.approx(
            sum(g["expense_by_family"].values()), abs=1)
    vm = _vm(plan, c)
    q = vm["demand"]["quarters"]["views"]["revenue"]["cells"]
    assert len(q[0]) == 15 and q[1][1].startswith("113") and q[-1][-1] == "112,333"
    assert vm["demand"]["quarters"]["views"]["rate"]["cells"][3][1:4] == ["—", "—", "87.2%"]
    assert vm["demand"]["gp_rate"]["series"][2]["values"][:2] == [None, None]
    assert "17週（119日）" in "".join(vm["demand"]["quarters"]["notes"])


@real
def test_q4_t11_remaining_profit(cache):
    """Q4・T11：市場の利益の合計 − 共通の費用 ＝ 残る利益（四半期ごと・全期間、需要 3 つ × AI の比率 3 つ）。"""
    plan, c = cache
    for d in ("expected", "minus5", "minus20"):
        for ai in ("ramp", "keep20", "none"):
            sel = dict(PL.default_selection(plan), demand=d, ai_ratio=ai)
            core = VM._core(plan, c[d], sel)
            t = VQ.market_totals(plan, core["goods"], c[d], core["oh"])
            nb = len(core["goods"]["buckets"])
            for i in range(nb):
                m = sum(r["left"][i] for r in t["rows"])
                assert m - sum(x["values"][i] for x in t["common"]) == pytest.approx(t["profit"][i], abs=1), (d, ai, i)
            assert sum(t["profit"]) == pytest.approx(core["vals"]["remaining_profit"]["value"], abs=1)
            raised = next(x for x in t["common"] if x["kind"] == "raise")
            assert sum(raised["values"]) == pytest.approx(c[d]["raise_cost"], abs=1)


@real
def test_q5_unmet_equals_psi(cache):
    plan, c = cache
    for opt in plan["results"]:
        v = c[opt]
        psi, bk = v["psi"], v["goods"]["buckets"]
        lots = VQ.lots_by_bucket(psi, bk)
        pos = {w: i for i, w in enumerate(psi["weeks"])}
        for i, b in enumerate(bk):
            for ch, x in lots.items():
                assert x["unmet"][i] == sum(psi["channels"][p][ch]["unmet"][pos[b["last_week"]]] for p in psi["channels"])
        assert sum(sum(x["delivered"]) for x in lots.values()) == v["delivered"]
        assert sum(x["unmet"][-1] for x in lots.values()) == v["undelivered"]
        assert week_ord(bk[-1]["last_week"]) == week_ord(psi["weeks"][-1])


@pytest.fixture
def root():
    r = _new_root()
    r.geometry("1440x900")
    yield r
    r.destroy()


@real
def test_q8_q9_screen(cache, root):
    """Q8：幅 1440 で、表が右の判断の欄にかからない。Q9：画面の表 ＝ 道具の表。ボタンの選びは前提を変えても残る。"""
    plan, c = cache
    app = S.PlanCockpit(root, PLAN, values=c)
    app.show("demand")
    root.update()
    assert app.snapshot() == S.expected_snapshot(app.vm)
    by = {x.key: x for x in app.sections["demand"]}
    q, m = by["quarters"], by["markets"]
    assert q.texts()["buttons"][0] == ["売上（万円）", "粗利（万円）", "粗利率（%）", "販路の利益（万円）"]
    q.btns["measure"]["left"].event_generate("<Button-1>")
    m.btns["period"]["28Q4"].event_generate("<Button-1>")
    chosen = {"quarters": {"measure": "left"}, "markets": {"period": "28Q4"}}
    times = []
    for _ in range(2):                                            # 混んだ機械のために、もう 1 回だけ測る
        times = []
        for k, o in (("demand", "minus20"), ("demand", "minus5"), ("ai_ratio", "none"), ("demand", "expected")):
            app.select(k, o)
            times.append(app.last_switch_seconds)
            root.update()
            assert app.snapshot() == S.expected_snapshot(app.vm, chosen=chosen), o
        if max(times) < 1.0:
            break
    print(f"switch {[round(x, 2) for x in times]} s")
    assert max(times) < 1.0, times
    for measure in q.btns["measure"]:                             # いちばん幅を取る表（差の行つき）
        app.select("demand", "minus20")
        q.select("measure", measure)
        root.update()
        col = q.frame.winfo_width()
        for sec in (q, m):
            assert sec.table.winfo_reqwidth() <= col and sec.bar.winfo_reqwidth() <= col, (measure, sec.key)
    txt = VM.text_report(app.vm)
    for sec in ("quarters", "markets"):
        assert app.vm["demand"][sec]["title"] in txt
    assert txt.count("[28Q4]") == 1 and VQ.STOCK_NOTE in txt


@real
def test_rate_figure_reused_looks_the_same(cache):
    """段3 直し 3 と同じ決まり：軸を残して描き直した粗利率の図は、最初から描いた図と 1 画素も違わない。"""
    import numpy as np
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from wom.plan_cockpit import charts as CH
    plan, c = cache

    def pixels(fig):
        cv = FigureCanvasAgg(fig)
        cv.draw()
        return np.asarray(cv.buffer_rgba()).copy()
    kept, axes = Figure(figsize=(8.0, 2.3), dpi=100), None
    ylims = set()
    for o in ("expected", "minus20", "expected"):
        d = _vm(plan, c, demand=o)["demand"]["gp_rate"]
        d = dict(d, baseline=[[80.0] * 13] if o == "minus20" else None)           # 点線がある図も
        ylims.add(tuple(d["ylim"]))
        CH.draw_rate(kept, d)
        fresh = Figure(figsize=(8.0, 2.3), dpi=100)
        CH.draw_rate(fresh, d)
        axes = axes or kept.axes
        assert axes == kept.axes and np.array_equal(pixels(kept), pixels(fresh)), o
    assert len(ylims) == 1 and VG.scales(plan, [c["expected"]["goods"]])["ch_rate"][0] < 72
