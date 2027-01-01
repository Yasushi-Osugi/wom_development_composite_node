# -*- coding: utf-8 -*-
"""経営コックピット 段4 の 2 回目「CCC と NPV」：受入 Q10〜Q16（設計 段4 §5〜§7、T1〜T7・T10）。

小例は output/ が無くても動く。実物の値は output/judgment_trial が無ければ飛ばす。
"""
import datetime as dt
import shutil

import pandas as pd
import pytest

from test_plan_cockpit import HAVE, PLAN, real
from test_plan_cockpit_screen import _new_root
from wom.finance import cash as K
from wom.finance import commitments as CM
from wom.finance import increment as I
from wom.finance import params as P
from wom.finance.weeks import week_label, week_ord, week_range
from wom.plan_cockpit import PlanError
from wom.plan_cockpit import cash_value as CV
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import results as RS
from wom.plan_cockpit import screen as S
from wom.plan_cockpit import view_cash as VC
from wom.plan_cockpit import view_model as VM

W0 = week_ord("2027-W01")
wk = lambda n: week_label(W0 + n - 1)               # 第 n 週（1 から）


def _flows(cash=None, pending=(), n=13, gaps=()):
    cf = [0.0] * n
    for k, v in (cash or {}).items():
        cf[k - 1] = v
    return {"weeks": [wk(i) for i in range(1, n + 1)], "cash_flow": cf, "gaps": list(gaps),
            "pending": [{"week": wk(k), "cash": v, "kind": "settlement"} for k, v in pending]}


# ── NPV の小例（Q12） ───────────────────────────────────────────────────
LATER = [(17, -10_000.0), (21, 120_000.0)]


@pytest.mark.parametrize("rate,want", [(0.05, 7823), (0.08, 6585), (0.12, 5009)])
def test_t1_small_npv(rate, want):
    """T1：時点 0 に −100,000、第 17 週末に −10,000、第 21 週末に ＋120,000。丸める前の値で足し、出すときに丸める。"""
    pv = CV.present_values(_flows(pending=LATER), rate)
    assert pv["inside"] == 0.0 and pv["last_week"] == wk(21)
    assert round(CV.present_value(-100_000.0, 0, rate) + pv["total"]) == want
    if rate == 0.08:
        assert round(pv["after"]) == 106_585


def test_t2_first_week_end_is_not_time_zero():
    pv = CV.present_values(_flows({1: -100_000.0}, LATER), 0.08)
    assert round(pv["total"]) == 6733 and pv["inside"] == pytest.approx(-100_000 / 1.08 ** (7 / 365))


def test_t3_same_flows_have_no_difference():
    """T3：同じ出入りの基準と案は、①②③の差が 0（間接部門の費用は、両方から一度ずつ引く）。"""
    f = dict(_flows({2: -500_000.0, 9: 800_000.0}, LATER), end_inventory=0.0, end_fixed_asset=0.0, investment_pending_out=0.0)
    plan = {"case": "C2", "base_case": "C1"}
    oh = {"computed": True, "weekly": [30_000.0] * 13}
    t, ch = VC.npv(plan, {"flows": {"case": f, "base": dict(f)}}, {"rate": 0.08, "label": "8%", "all": ["8%"]}, oh, {})
    cells = t["views"][""]["cells"]
    assert [r[3].replace("（仮）", "") for r in cells[1:]] == ["0"] * 4 and all(r[1] == r[2] for r in cells[1:])
    assert "基準の案と同じ" in t["conclusion"]
    assert ch["cum"][-1] == round(CV.present_values(f, 0.08, oh["weekly"])["inside"])
    assert sum(CV.present_values(f, 0.0, oh["weekly"])["weekly"]) == pytest.approx(300_000 - 13 * 30_000)


def _case(rows, invest=(), opening="0", credit=""):
    """財務層の本物の計算（cash.compute ＋ 投資）を通した 1 つの案。rows：(週, 種類, 費目, 額)。"""
    ev = pd.DataFrame([{"event_id": f"x{i}", "case": "X", "week_index": n, "week": wk(n), "kind": k, "family": fam,
                        "amount_hq": float(a), "lot_id": "", "line_id": str(i), "src_id": "", "source": "vc",
                        "channel": "CH", "scope": "", "price_type": "", "basis": "", "cost_item": ""}
                       for i, (n, k, fam, a) in enumerate(rows)], columns=K.EVENT_COLS)
    pr = [("opening_cash", opening), ("credit_line", credit), ("calc_start_week", wk(1)), ("eval_end_week", wk(13)),
          ("collect_lag:CH", "4"), ("pay_lag:purchase", "2")]
    p = P.resolve([{"key": k, "value": v, "nature": "仮定"} for k, v in pr], (wk(-20), wk(13)))
    r = K.compute(ev, p, "X")
    assert r["computed"], r["reasons"]
    inv = CM.check_investments([dict(investment_id=i, decide_week=wk(a), payment_week=wk(b), use_start_week=wk(b),
                                     use_weeks="10", amount=str(x), residual="0", currency="JPY", nature="仮定")
                                for i, a, b, x in invest], "JPY")
    I._add_investments(r, inv, W0, 13)
    late = sum(x["amount_v"] for x in inv if week_ord(x["payment_week"]) > W0 + 12 and week_ord(x["decide_week"]) <= W0 + 12)
    return {"result": r, "events": ev, "investments": inv, "investment_pending_out": float(late)}


ROWS = [(-10, "revenue", "sale", 7_000), (-1, "revenue", "sale", 40_000), (3, "acquisition", "purchase", 60_000),
        (5, "revenue", "sale", 90_000), (12, "acquisition", "purchase", 20_000), (13, "revenue", "sale", 100_000)]
INVEST = [("OLD", 1, 6, 5_000), ("NEW", 10, 20, 30_000), ("AFTER", 15, 16, 999_000)]


def test_t5_every_payment_is_counted_once():
    """T5：期首の未決済・期間の後の回収と支払・投資の支払を、予定の週で一度だけ数える。割引率 0 の②は財務層の値。"""
    f = CV.gather_flows(_case(ROWS, INVEST))
    assert f["gaps"] == []
    assert {(x["week"], x["cash"]) for x in f["pending"]} == {(wk(14), -20_000.0), (wk(17), 100_000.0), (wk(20), -30_000.0)}
    pv = CV.present_values(f, 0.0)
    assert pv["after"] == f["pending_in"] - f["pending_out"] - f["investment_pending_out"] == 100_000 - 20_000 - 30_000
    assert pv["inside"] == 40_000 - 60_000 - 5_000 + 90_000                     # 期首より前に済んだ 7,000 は入らない
    p8 = CV.present_values(f, 0.08)
    want = sum(c / 1.08 ** (7 * n / 365) for n, c in ((3, 40_000), (5, -60_000), (6, -5_000), (9, 90_000), (14, -20_000),
                                                      (17, 100_000), (20, -30_000)))
    assert p8["total"] == pytest.approx(want) and p8["last_week"] == wk(20)


def test_t5_unreadable_payment_leaves_the_total_out(tmp_path):
    """読めない支払があれば、②と③は「未算定」（分かる回収だけで③を出さない）。①は出す。"""
    c = _case(ROWS)
    c["investment_pending_out"] = 30_000.0                                       # 財務層の合計だけにある投資
    bad = CV.gather_flows(c)
    assert "合わない" in bad["gaps"][0]
    (tmp_path / "finance_investments.csv").write_text("x\n", encoding="utf-8")
    assert "finance_investments.csv" in CV.gather_flows(_case(ROWS), str(tmp_path))["gaps"][0]
    both = _case(ROWS, INVEST)
    both["result"]["settlements"].loc[0, "cost_item"] = "NEW"
    assert "両方にある" in CV.gather_flows(both)["gaps"][0]
    pv = CV.present_values(bad, 0.08)
    assert pv["after"] is None and pv["total"] is None and pv["inside"] != 0
    good = CV.gather_flows(_case(ROWS))
    t, ch = VC.npv({"case": "A", "base_case": "B"}, {"flows": {"case": bad, "base": good}},
                   {"rate": 0.08, "label": "8%", "all": ["8%"]}, None, {})
    cells = t["views"][""]["cells"]
    assert [r[1] for r in cells[2:4]] == ["未算定"] * 2 == [r[3] for r in cells[2:4]] and cells[3][2].endswith("（仮）")
    assert t["conclusion"].startswith("②と③は未算定") and any(x.startswith("この計画：") for x in t["notes"])
    assert ch["after"] is None and ch["total_label"] == ""


def test_t4_opening_cash_and_credit_are_not_in_the_npv():
    """T4：割引率 0 の①は、期首の資金を含まない累計の資金の終わり。期首の資金や資金枠を変えても、NPV は同じ。"""
    a, b = _case(ROWS), _case(ROWS, opening="5000000", credit="9000000")
    assert a["result"]["weekly"].balance.iloc[-1] != b["result"]["weekly"].balance.iloc[-1]
    fa, fb = CV.gather_flows(a), CV.gather_flows(b)
    assert fa == fb and CV.present_values(fa, 0.0)["inside"] == pytest.approx(a["result"]["weekly"].cum_cf.iloc[-1])


# ── CCC の小例（Q10・Q11） ──────────────────────────────────────────────
def _cycle(inv=20.0, ar=10.0, ap=5.0, cogs=80.0, rev=100.0, acq=100.0, ok=True):
    n = 13
    c = {"weeks": week_range(wk(1), wk(n)), "scope": {"ok": ok, "kinds": [["finished", "node"]],
                                                      "reasons": [] if ok else ["原料の在庫が無い"]}}
    c.update({k: [v] * n for k, v in (("inventory", inv), ("receivable", ar), ("payable", ap))})
    c.update({k: [v / n] * n for k, v in (("cogs", cogs), ("revenue", rev), ("acquisition", acq))})
    return c


def _val(c):
    return {k: (v if v is None else round(v, 6), why) for k, (v, why) in CV.cycle_days(c, c["weeks"]).items()}


def test_t6_cycle_days():
    """T6：DIO 22.75、DSO 9.1、DPO 4.55（分母は取得。原価 80 で代わりにしない）、CCC 27.3 日。平均は週末の平均。"""
    assert _val(_cycle()) == {"dio": (22.75, ""), "dso": (9.1, ""), "dpo": (4.55, ""), "ccc": (27.3, "")}
    c = _cycle()
    c["inventory"] = [0.0] * 12 + [260.0]                                       # 期末は 260、平均は 20
    assert _val(c)["dio"] == (22.75, "")
    assert _val(_cycle(ap=200.0))["ccc"][0] == pytest.approx(22.75 + 9.1 - 182)     # 負の CCC は、そのまま


def test_t7_days_that_cannot_be_made_have_a_reason():
    v = _val(_cycle(cogs=0.0))
    assert v["dio"] == (None, "未算定：当期の売上原価が0") and v["ccc"] == (None, "未算定：在庫日数が出せない")
    assert v["dso"] == (9.1, "")
    assert _val(_cycle(rev=-1.0))["dso"] == (None, "未算定：当期の売上が負")
    assert _val(_cycle(ap=0.0, acq=0.0))["dpo"] == (None, "対象の取引なし")
    assert _val(_cycle(ar=0.0))["dso"] == (0.0, "")                               # 正常な 0 日
    c = _cycle()
    c["receivable"][4] = None
    assert _val(c)["dso"] == (None, "未算定：欠けた週がある")
    assert CV.cycle_days(_cycle(), week_range(wk(1), wk(14)))["dio"] == (None, "未算定：欠けた週がある")
    v = _val(_cycle(ok=False))
    assert v["ccc"] == (None, "未算定：対象の在庫の範囲が足りない") and v["dio"] == (22.75, "")


def test_t7_reasons_are_on_the_table():
    ch, t = VC.ccc({"cycle": _cycle(ok=False)}, None, {})
    cells, notes = t["views"][""]["cells"], "".join(t["notes"])
    assert "範囲が足りない" in cells[1][0] and cells[1][1] == "22.8" and cells[4][1] == "未算定" and "原料の在庫が無い" in notes
    assert ch["series"][-1]["values"] == [None]
    ch, t = VC.ccc({"cycle": _cycle(cogs=0.0)}, None, {})
    assert "在庫日数は未算定：当期の売上原価が0" in "".join(t["notes"])
    ch, _t = VC.ccc({"cycle": _cycle(cogs=1.0)}, None, {})                      # 1,820 日：線にせず、数字で書く
    assert ch["series"][0]["values"] == [None] and "1,820日" in ch["over"][0]["text"]
    assert "対象外" not in str(t)
    assert not VC.ccc({}, None, {})[0]["computed"]


def test_q11_scope_is_checked_against_the_ledger(tmp_path):
    """在庫の範囲：台帳の在庫の表（原料の輸送中を含む）と週ごとに一致すれば足りる。欠けていれば理由。"""
    w = pd.DataFrame({"week": [wk(1), wk(2)], "inventory": [30.0, 20.0]})
    assert not CV.inventory_scope(w, str(tmp_path))["ok"]
    rows = [(wk(1), "transit", "material:M", 1, 0, 1, 10.0), (wk(1), "node", "finished", 1, 0, 1, 20.0),
            (wk(2), "transit", "finished", 1, 0, 1, 20.0), (wk(2), "transit", "finished", 1, 1, 5, 0.0)]
    cols = ["week", "location_kind", "item", "valued", "external", "lots", "group_hq"]

    def put(rs):
        pd.DataFrame(rs, columns=cols).to_csv(tmp_path / CV.INVENTORY_FILE, index=False)
        return CV.inventory_scope(w, str(tmp_path))
    s = put(rows)
    assert s["ok"] and ["material", "transit"] in s["kinds"]
    assert "最大 10 円" in put(rows[1:])["reasons"][0]
    assert "額の付いていない" in put(rows + [(wk(2), "node", "wip:F", 0, 0, 3, 0.0)])["reasons"][0]


# ── 前提の表 ───────────────────────────────────────────────────────────
def test_discount_premise_is_read_and_checked(tmp_path):
    p = PL.read_plan(PLAN)
    d = next(x for x in p["premises"] if x["role"] == "discount")
    assert [(o["id"], o["value"]) for o in d["options"]] == [("r5", 0.05), ("r8", 0.08), ("r12", 0.12)]
    assert d["default"] == "r8" and p["discount_premise"] == "discount" and "仮" in d["label"]
    src = open(PLAN + "/premises.csv", encoding="utf-8").read()
    dst = tmp_path / "p"
    shutil.copytree(PLAN, dst)
    for body, word in ((src.replace("5%,0.05", "5%,5"), "割引率 r5"), (src.replace("5%,0.05", "5%,"), "割引率 r5"),
                       (src + "d2,別,discount,a,A,0.1,1\n", "2 つある")):
        (dst / "premises.csv").write_text(body, encoding="utf-8")
        with pytest.raises(PlanError, match=word):
            PL.read_plan(str(dst))
    (dst / "premises.csv").write_text("".join(x for x in src.splitlines(True) if ",discount," not in x), encoding="utf-8")
    q = PL.read_plan(str(dst))
    t, ch = VC.npv(q, {"flows": {}}, VC.discount(q, PL.default_selection(q)), None, {})
    assert not t["computed"] and "割引率" in t["sub"] and not ch["computed"]


# ── 実物 ──────────────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def cache():
    if not HAVE:
        pytest.skip("飛ばした：output/judgment_trial が無い")
    plan = PL.read_plan(PLAN)
    return plan, RS.load_all(plan)


def _vm(plan, c, **kw):
    sel = dict(PL.default_selection(plan), **kw)
    return VM.build(plan, RS.get(c, plan, sel), sel, c)


@real
def test_q14_rate_zero_equals_the_cash_screen(cache):
    """Q14：割引率 0 の①＝資金の画面の累計の終わり、②＝pending_in − pending_out − investment_pending_out（需要 3 × AI 3）。"""
    plan, c = cache
    for d in plan["results"]:
        for k in ("case", "base"):
            f = c[d]["flows"][k]
            assert f["gaps"] == [] and f["investment_pending_out"] == 0 and max(x["week"] for x in f["pending"]) == "2030-W08"
        assert sum(f["cash_flow"]) != 0 and c[d]["flows"]["case"]["cash_flow"] == pytest.approx(
            [b - a for a, b in zip([0.0] + list(c[d]["cum_cf"]), c[d]["cum_cf"])], abs=0.01)
        for ai in ("ramp", "keep20", "none"):
            core = VM._core(plan, c[d], dict(PL.default_selection(plan), demand=d, ai_ratio=ai))
            f = c[d]["flows"]["case"]
            pv = CV.present_values(f, 0.0, [float(x) for x in core["oh"]["weekly"]])
            assert pv["inside"] == pytest.approx(core["after"]["end"], abs=0.01)
            assert pv["after"] == pytest.approx(f["pending_in"] - f["pending_out"] - f["investment_pending_out"], abs=0.01)


@real
def test_q14_ccc_uses_the_weekly_table(cache):
    """Q14・Q11：分子の週末の値は財務層の weekly そのもの。在庫の範囲は台帳と一致。表の期末の残高も同じ値。"""
    plan, c = cache
    from wom.cockpit import compare_view_model as V
    x = V.cash_case(plan["results"]["minus20"]["path"], plan["case"])
    r = I.case_result(plan["case"], x["vc_dir"], plan["cost_rows"], plan["finance_params_rows"], x["hq"], x["name"])
    cy, w = c["minus20"]["cycle"], r["result"]["weekly"]
    for k in ("inventory", "receivable", "payable"):
        assert cy[k] == w[k].tolist()
    for d in plan["results"]:
        s = c[d]["cycle"]["scope"]
        assert s["ok"] and ["material", "transit"] in s["kinds"] and ["finished", "transit"] in s["kinds"]
        assert sum(c[d]["cycle"]["revenue"]) == pytest.approx(c[d]["revenue"])
    t = _vm(plan, c, demand="minus20")["cash"]["ccc_table"]["views"][""]["cells"]
    assert t[8][-2].split("\n")[0] == f"{round(w.payable.tolist()[week_ord('2029-W39') - week_ord(w.week.iloc[0])] / 1e4):,}"
    assert len(t[0]) == 14 and "未算定" not in str(t)


@real
def test_q13_t10_only_the_npv_changes(cache):
    """Q13・T10：割引率だけを変えると、NPV と割引率の表示だけが変わる。"""
    plan, c = cache

    def rest(vm):
        vm = dict(vm, cash={k: v for k, v in vm["cash"].items() if k not in ("npv", "npv_chart")})
        vm["cash"]["items"] = [x for x in vm["cash"]["items"] if x["id"] != "npv"]          # 上の「増産の効果（NPV の差）」
        for k in ("selection", "premises", "is_first_premise"):
            vm.pop(k)
        vm["values"] = {k: v for k, v in vm["values"].items() if k != "premise:discount"}
        return repr(vm)
    for d in ("expected", "minus20"):
        vs = {r: _vm(plan, c, demand=d, discount=r) for r in ("r5", "r8", "r12")}
        assert len({rest(v) for v in vs.values()}) == 1
        assert len({v["cash"]["npv"]["conclusion"] for v in vs.values()}) == 3
        for v in vs.values():                          # 上の NPV の差 ＝ 下の表の ③ の差
            t, gap = v["cash"]["items"][2]["text"], v["cash"]["npv"]["views"][""]["cells"][3][3]
            assert t.endswith("　" + gap.replace("（仮）", "万円")), (t, gap)
        assert len({tuple(v["cash"]["npv_chart"]["ylim"]) for v in vs.values()}) == 1
        for v in vs.values():
            ch = v["cash"]["npv_chart"]
            lo, hi = ch["ylim"]
            assert all(lo < x < hi for x in ch["values"] + ch["cum"] + [ch["after"], ch["total"]])
            assert abs(ch["cum"][-1] + ch["after"] - ch["total"]) <= 1


@real
def test_q15_provisional_marks(cache):
    """Q15：③と差の列に「仮」。間接部門の費用が差で消える注。差は AI の比率で変わらない。"""
    plan, c = cache
    diffs = set()
    for ai in ("ramp", "keep20", "none"):
        n = _vm(plan, c, ai_ratio=ai)["cash"]["npv"]
        v = n["views"][""]
        assert v["cells"][0][3].startswith("差（仮）") and v["bold_col"] == 3
        assert v["cells"][3][0].startswith("③") and all(x.endswith("（仮）") for x in v["cells"][3][1:])
        assert "両方の案で同じなので差では消える" in "".join(n["notes"]) and "換金しない" in "".join(n["notes"])
        assert "8%（仮）" in n["notes"][0] and "2026-W37" in n["notes"][0]
        diffs.add(tuple(r[3] for r in v["cells"][1:]))
    assert len(diffs) == 1
    assert "を採る" not in str(n) and "対象外" not in str(_vm(plan, c)["cash"])


@pytest.fixture
def root():
    r = _new_root()
    r.geometry("1440x900")
    yield r
    r.destroy()


@real
def test_q13_q16_screen(cache, root, monkeypatch):
    """Q16：画面の表 ＝ 道具の表、幅に収まる、切り替えは 1 秒未満。Q13：割引率のボタンは、計画も台帳も読み直さない。"""
    plan, c = cache

    def no(*_a, **_k):
        raise AssertionError("読み直した")
    app = S.PlanCockpit(root, PLAN, values=c)
    app.show("cash")
    root.update()
    for m, n in ((RS, "load"), (RS, "load_all"), (I, "case_result"), (CV, "gather_flows")):
        monkeypatch.setattr(m, n, no)
    assert app.snapshot() == S.expected_snapshot(app.vm)
    secs = {x.key: x for x in app.sections["cash"]}
    assert list(secs)[:5] == ["waterfall", "ccc", "ccc_table", "npv", "npv_chart"]          # この下は「判断の境目」
    for _ in range(2):                                            # 混んだ機械のために、もう 1 回だけ測る
        times = []
        for k, o in (("discount", "r5"), ("discount", "r12"), ("demand", "minus20"), ("ai_ratio", "none"), ("discount", "r8")):
            app.select(k, o)
            times.append(app.last_switch_seconds)
            root.update()
            assert app.snapshot() == S.expected_snapshot(app.vm), o
        if max(times) < 1.0:
            break
    print(f"switch {[round(x, 2) for x in times]} s")
    assert max(times) < 1.0, times
    for s in ("ccc_table", "npv"):
        assert secs[s].table.winfo_reqwidth() <= secs[s].frame.winfo_width(), s
    bar = app.opt_btns["discount"]["r12"]
    assert bar.winfo_rootx() + bar.winfo_width() <= root.winfo_rootx() + 1440                     # 前提の帯が切れない
    txt = VM.text_report(app.vm)
    n = app.vm["cash"]["npv"]
    assert n["title"] in txt and n["conclusion"] in txt and app.vm["cash"]["ccc"]["conclusion"] in txt


@real
def test_figures_reused_look_the_same(cache):
    """段3 直し 3 と同じ決まり：軸を残して描き直した図は、最初から描いた図と 1 画素も違わない。"""
    import numpy as np
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from wom.plan_cockpit import charts as CH
    plan, c = cache

    def pixels(fig):
        cv = FigureCanvasAgg(fig)
        cv.draw()
        return np.asarray(cv.buffer_rgba()).copy()
    for key, fn in (("ccc", CH.draw_days), ("npv_chart", CH.draw_pv)):
        kept, axes = Figure(figsize=(8.0, 2.6), dpi=100), None
        for o in ("expected", "minus20", "expected"):
            d = _vm(plan, c, demand=o)["cash"][key]
            if key == "npv_chart" and o == "minus20":
                d = dict(d, after=None, total=None)
            fresh = Figure(figsize=(8.0, 2.6), dpi=100)
            fn(kept, d), fn(fresh, d)
            axes = axes or kept.axes
            assert axes == kept.axes and np.array_equal(pixels(kept), pixels(fresh)), (key, o)


def test_base_date_is_the_monday_of_the_first_week():
    """週の番号の差で数えた日数 ＝ 暦で数えた日数（年をまたいでも）。"""
    mon = lambda w: dt.date.fromisocalendar(int(w[:4]), int(w[6:]), 1)
    f = {"weeks": ["2026-W52", "2026-W53", "2027-W01"], "cash_flow": [0, 0, 1.0], "gaps": [],
         "pending": [{"week": "2028-W02", "cash": 1.0, "kind": "settlement"}]}
    pv = CV.present_values(f, 0.08)
    for w, got in (("2027-W01", pv["inside"]), ("2028-W02", pv["after"])):
        assert got == pytest.approx(1.08 ** (-((mon(w) - mon("2026-W52")).days + 7) / 365))
