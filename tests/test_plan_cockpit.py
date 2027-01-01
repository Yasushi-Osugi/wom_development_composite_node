# -*- coding: utf-8 -*-
"""経営コックピット「画面は 5 つ、計画は 1 つ」段 1 の A（数字）：計画のフォルダ・間接部門の費用・画面に出す表・道具。

依頼書 `requests/RequestLetter_WOM_ManagementCockpit_FiveScreens_Stage1_to_CodeKun.md` §3 の F1〜F10・F12。
output/ が無い環境でも動く（設計 §7 の実物の確認は、output/judgment_trial が無ければ飛ばす）。
"""
import copy
import csv
import hashlib
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest

from wom.finance.weeks import week_range
from wom.plan_cockpit import PlanError
from wom.plan_cockpit import overhead as OH
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import results as RS
from wom.plan_cockpit import view_model as VM

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PLAN = os.path.join(REPO, "data", "plans", "cosmetics-sg-th")
TRIAL = os.path.join(REPO, "output", "judgment_trial")
HAVE = all(os.path.isdir(os.path.join(TRIAL, w)) for w in ("ws_100", "ws_95", "ws_80"))
real = pytest.mark.skipif(not HAVE, reason="飛ばした：output/judgment_trial（ws_100・ws_95・ws_80）が無い")
WEEKS = week_range("2026-W37", "2029-W52")


def _sel(**kw):
    s = {"demand": "expected", "ai_ratio": "ramp", "raise_fund": "5m", "raise_support": "yes"}
    s.update(kw)
    return s


def fake_values(plan, cum=None, F=5650156.0, und=104, base_und=192, raise_cost=4048000.0, profit=609645332.0):
    """Synthetic results (no output/ needed): a V-shaped cumulative cash."""
    n = len(WEEKS)
    if cum is None:
        cum = np.concatenate([np.linspace(0, -28e6, 26), np.linspace(-28e6, 553e6, n - 26)])
    return {"computed": True, "reasons": [], "how_to_make": "", "workspace": "fake", "option": "expected",
            "weeks": list(WEEKS), "cum_cf": np.asarray(cum, dtype=float), "revenue": 1.12e9, "profit_before": profit,
            "raise_cost": raise_cost, "raise_required_funding": F, "demand": 4056, "delivered": 4056 - und,
            "undelivered": und, "undelivered_by_sku": {"COS_Cream": 0, "COS_Serum": und},
            "base_undelivered": base_und, "base_undelivered_by_sku": {"COS_Cream": base_und, "COS_Serum": 0},
            "case_name": "88週", "base_name": "増産しない"}


# ── 計画のフォルダ ────────────────────────────────────────────────────
def test_sample_plan_reads():
    p = PL.read_plan(PLAN)
    assert len(p["decisions"]) == 15
    assert {d["screen"] for d in p["decisions"]} == {"cash", "people", "demand", "supply"}
    assert [x["id"] for x in p["premises"]] == ["demand", "ai_ratio", "raise_fund", "raise_support", "discount"]
    assert p["case"] == "C03" and p["base_case"] == "C01"
    assert len(p["cost_rows"]) == 1 and p["cost_rows"][0]["weekly_amount"] == "46000"


def _copy_plan(tmp_path):
    d = tmp_path / "plan"
    shutil.copytree(PLAN, d)
    return d


def _edit(path, fn):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
        head = list(rows[0].keys()) if rows else []
    rows = fn(rows)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, head, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


@pytest.mark.parametrize("file,fn,msg", [
    ("decisions.csv", lambda r: r + [dict(r[0])], "2 回ある"),
    ("decisions.csv", lambda r: [dict(r[0], state="決めた")] + r[1:], "state"),
    ("conditions.csv", lambda r: [dict(r[0], value="max_shortfall")] + r[1:], "見る値"),
    ("conditions.csv", lambda r: [dict(r[0], decision_id="X9")] + r[1:], "decisions.csv に無い"),
    ("premises.csv", lambda r: [dict(x, default="") for x in r], "default=1"),
    ("results.csv", lambda r: r[:2], "そろわない"),
])
def test_plan_errors_stop(tmp_path, file, fn, msg):
    d = _copy_plan(tmp_path)
    _edit(d / file, fn)
    with pytest.raises(PlanError, match=msg):
        PL.read_plan(str(d))


def test_unknown_premise_option_stops():
    p = PL.read_plan(PLAN)
    with pytest.raises(PlanError, match="知らない選択肢"):
        PL.check_selection(p, {"demand": "half"})
    with pytest.raises(PlanError, match="知らない前提"):
        PL.check_selection(p, {"weather": "rain"})


# ── 間接部門の費用（§5・§7） ──────────────────────────────────────────
@pytest.mark.parametrize("opt,total", [("ramp", 200353846), ("keep20", 231553846), ("none", 266153846)])
def test_overhead_totals(opt, total):
    oh = OH.compute(PL.read_plan(PLAN)["overhead_rows"], opt, WEEKS)
    assert oh["computed"] and oh["provisional"]
    assert round(oh["total"]) == total
    if opt == "ramp":
        assert [round(y["humans"], 6) for y in oh["years"]] == [8.2, 7.3, 6.4, 5.5]
        assert [y["ai_work"] for y in oh["years"]][-1] == 5.0
        assert round(oh["years"][0]["cost_in_period"]) == 22753846          # 2026 年は 17 週（W53 を含む）


def test_f7_blank_unit_price_is_unset_not_zero(tmp_path):
    d = _copy_plan(tmp_path)
    _edit(d / "overhead.csv", lambda r: [dict(x, value="") if x["kind"] == "human_annual_cost" else x for x in r])
    plan = PL.read_plan(str(d))
    oh = OH.compute(plan["overhead_rows"], "ramp", WEEKS)
    assert not oh["computed"] and any("人の年の費用が未設定" in x for x in oh["reasons"])
    vm = VM.build(plan, fake_values(plan), _sel())
    assert vm["values"]["remaining_profit"]["text"] == "未設定"
    assert vm["values"]["max_shortfall"]["text"] == "未設定"
    k = {x["label"]: x for x in vm["overview"]["kpis"]}
    card = {c["screen"]: c for c in vm["overview"]["cards"]}            # 段2：間接部門の人は 4 つのカードへ（設計 段2 §3）
    assert k["残る利益"]["value"] == "未設定" and card["people"]["sentence"] == "間接部門の表に未設定の値がある"
    assert "未設定のため入れていない" in vm["headline"]
    assert vm["cash"]["chart"]["after"] is None
    assert [r["kind"] for r in vm["cash"]["breakdown"]["rows"]] == ["ops", "total"]    # 0 円の行は作らない
    assert any("0 円としては計算していない" in x for x in vm["footer"])


# ── 見直しの知らせ（§7 の 3 つ目の表の形、合成の値） ────────────────────────
def _state(vm, did):
    return next(d for d in vm["decisions"] if d["id"] == did)


def test_f3_logic_with_synthetic_values():
    plan = PL.read_plan(PLAN)
    v = fake_values(plan)
    s1 = _state(VM.build(plan, v, _sel()), "S1")
    assert s1["state"] == "見直す" and s1["reasons"] == ["必要な資金565万円が、使える500万円を超える"]
    vm = VM.build(plan, v, _sel(raise_fund="6m"))
    assert _state(vm, "S1")["state"] == "決定" and vm["band"] == "" and vm["review_total"] == 0
    s1 = _state(VM.build(plan, v, _sel(raise_fund="6m", raise_support="no")), "S1")
    assert s1["state"] == "見直す" and s1["reasons"] == ["増産の応援を続けられない"]
    v95 = fake_values(plan, F=4048000.0, und=0, base_und=0)
    s1 = _state(VM.build(plan, v95, _sel()), "S1")
    assert s1["state"] == "見直す"
    assert s1["reasons"] == ["需要が減ると、増産しなくても計画の期間は全部届き、増産の費用405万円がそのまま損になる"]


def test_unknown_value_is_not_judged():
    plan = PL.read_plan(PLAN)
    vm = VM.build(plan, {"computed": False, "reasons": ["x"], "how_to_make": "y"}, _sel(raise_support="no"))
    s1 = _state(vm, "S1")
    assert s1["state"] == "見直す" and s1["reasons"] == ["増産の応援を続けられない"]    # 前提だけの条件は判定する
    assert s1["not_judged"]                                                           # 計算した値の条件は判定しない


# ── F5：前提を変えても計画は変わらない ─────────────────────────────────
def test_f5_plan_part_does_not_change():
    plan = PL.read_plan(PLAN)
    before = copy.deepcopy(plan)
    v = fake_values(plan)
    parts = [VM.build(plan, v, _sel(demand=d, ai_ratio=a, raise_fund=f, raise_support=s))["plan"]
             for d in ("expected", "minus5", "minus20") for a in ("ramp", "keep20", "none")
             for f in ("5m", "6m") for s in ("yes", "no")]
    assert all(p == parts[0] for p in parts)
    assert parts[0]["case"] == "C03" and parts[0]["cost_rows"] == plan["cost_rows"]
    assert plan == before


# ── F8：仮の数字 ──────────────────────────────────────────────────────
def test_f8_provisional_marks():
    plan = PL.read_plan(PLAN)
    vm = VM.build(plan, fake_values(plan), _sel())
    k = {x["label"]: x for x in vm["overview"]["kpis"]}
    assert k["残る利益"]["value"].endswith("（仮）")
    card = {c["screen"]: c for c in vm["overview"]["cards"]}
    assert card["people"]["sentence"].endswith("（仮）")
    assert "（仮）足りなくなり" in vm["headline"]
    rows = {r["kind"]: r["label"] for r in vm["cash"]["breakdown"]["rows"]}
    assert rows["overhead"].endswith("（仮）") and rows["total"].endswith("（仮）")
    assert not rows["ops"].endswith("（仮）")
    assert not k["納品"]["value"].endswith("（仮）")


# ── F6：計算結果が無い・案が「入力が変わった」 ────────────────────────
def test_f6_missing_workspace(tmp_path):
    d = _copy_plan(tmp_path)
    _edit(d / "results.csv", lambda r: [dict(x, workspace=str(tmp_path / "nothing" / x["option"])) for x in r])
    plan = PL.read_plan(str(d))
    v = RS.get({}, plan, _sel())
    assert not v["computed"] and "が無い" in v["reasons"][0]
    vm = VM.build(plan, v, _sel())
    assert not vm["computed"] and vm["how_to_make"].startswith("python ")
    assert vm["headline"].startswith("数字を出せません")
    assert vm["overview"]["chart"] is None and vm["cash"]["chart"] is None
    assert all(k["value"] in ("未計算", "未設定") or k["label"] == "見直す判断" for k in vm["overview"]["kpis"])
    txt = VM.text_report(vm)
    assert "直し方：python" in txt and "億円" not in txt


def test_f6_case_input_changed(tmp_path, monkeypatch):
    from wom.cockpit import cases as C
    from wom.cockpit import compare_view_model as V
    from wom.finance import overlay as O
    d = _copy_plan(tmp_path)
    ws = tmp_path / "ws"
    ws.mkdir()
    _edit(d / "results.csv", lambda r: [dict(x, workspace=str(ws)) for x in r])
    plan = PL.read_plan(str(d))
    monkeypatch.setattr(C, "case_ids", lambda _w: ["C01", "C03"])
    monkeypatch.setattr(V, "cash_case", lambda _w, cid: {"case": cid, "result": O.not_computed(
        cid, "", [f"案 {cid} は「実行し直す」（実行の後に入力が変わった）。実行して済みにしてから"])})
    v = RS.load(plan, "expected", "見込みどおり")
    assert not v["computed"] and "入力が変わった" in v["reasons"][0]
    assert "tools.cockpit_cases run" in v["how_to_make"]
    vm = VM.build(plan, v, _sel())
    assert vm["values"]["max_shortfall"]["value"] is None


# ── F12：別の小さな計画（判断 2 件、前提 1 つ） ─────────────────────────
def test_f12_small_plan_without_code_change(tmp_path):
    d = tmp_path / "small"
    d.mkdir()
    files = {
        "plan.csv": "key,value,note\ntitle,小さな試験の計画,\nperiod_start,2026-W37,\nperiod_end,2029-W52,\n"
                    "currency,JPY,\ncase,C03,\nbase_case,C01,\ncost_ref,計画の費用,\n",
        "premises.csv": "premise,premise_label,role,option,option_label,value,default\n"
                        "fund,使える資金,value,low,300万円,3000000,1\nfund,使える資金,value,high,900万円,9000000,\n",
        "results.csv": "option,workspace,how_to_make\n,ws_small,作り方の文\n",
        "cost.csv": "cost_item,entity,paid_start_week,paid_end_week,weekly_amount,currency,note,display_name\n",
        "finance_params.csv": open(os.path.join(PLAN, "finance_params.csv"), encoding="utf-8").read(),
        "overhead.csv": "kind,name,year,value,unit,nature,note\n",
        "decisions.csv": "id,screen,kind,question,owner,state,note,action\n"
                         "A1,cash,調達,資金をどう賄うか,財務,未検討,不足は{max_shortfall},\n"
                         "B1,supply,能力,増産するか,生産,決定,,\n",
        "conditions.csv": "decision_id,value,op,threshold,new_state,reason\n"
                          "B1,raise_required_funding,gt,premise:fund,見直す,{raise_required_funding}が{premise:fund}を超える\n",
    }
    for n, b in files.items():
        (d / n).write_text(b, encoding="utf-8")
    plan = PL.read_plan(str(d))
    assert plan["ai_premise"] == "" and len(plan["decisions"]) == 2
    v = fake_values(plan)
    vm = VM.build(plan, v, {})
    assert vm["selection"] == {"fund": "low"}
    b1 = _state(vm, "B1")
    assert b1["state"] == "見直す" and b1["reasons"] == ["565万円が300万円を超える"]
    assert _state(VM.build(plan, v, {"fund": "high"}), "B1")["state"] == "決定"
    assert [t["text"] for t in vm["tabs"]] == ["全体", "資金", "人員とAI", "需要（4P）", "供給　1"]
    k = {x["label"]: x for x in vm["overview"]["kpis"]}
    card = {c["screen"]: c for c in vm["overview"]["cards"]}
    assert card["people"]["sentence"] == "間接部門の費用は、この計画に無い" and "（仮）" not in k["残る利益"]["value"]
    assert vm["values"]["max_shortfall"]["text"] == vm["values"]["max_shortfall_before"]["text"]
    VM.text_report(vm)


# ── 設計 §7 の実物（output/judgment_trial が無ければ飛ばす） ─────────────────
F1 = {"expected": (1123328040, 609645332, 28051104, "2027-W08", 5650156, 3952, 4056),
      "minus5": (1098416280, 596174882, 23584218, "2027-W20", 4048000, 3853, 3853),
      "minus20": (925135440, 501472610, 6149292, "2027-W08", 4048000, 3245, 3245)}
F2 = {("expected", "ramp"): (75588066, "2028-W05", 409291486), ("expected", "keep20"): (77688066, "2028-W08", 378091486),
      ("expected", "none"): (85288066, "2028-W13", 343491486), ("minus5", "ramp"): (71762868, "2028-W07", 395821036),
      ("minus5", "keep20"): (73862868, "2028-W10", 364621036), ("minus5", "none"): (81462868, "2028-W16", 330021036),
      ("minus20", "ramp"): (51313512, "2028-W07", 301118764), ("minus20", "keep20"): (53413512, "2028-W11", 269918764),
      ("minus20", "none"): (61013512, "2028-W20", 235318764)}


@pytest.fixture(scope="module")
def loaded():
    plan = PL.read_plan(PLAN)
    return plan, RS.load_all(plan)


@real
@pytest.mark.parametrize("opt", list(F1))
def test_f1_before_overhead(loaded, opt):
    plan, cache = loaded
    v = cache[opt]
    assert v["computed"], v["reasons"]
    rev, prof, sf, wk, F, dlv, dem = F1[opt]
    assert round(v["revenue"]) == rev and round(v["profit_before"]) == prof
    vm = VM.build(plan, v, _sel(demand=opt))
    assert round(vm["values"]["max_shortfall_before"]["value"]) == sf
    t = VM._trough(v["weeks"], v["cum_cf"])
    assert t["week"] == wk
    assert round(v["raise_required_funding"]) == F
    assert (v["delivered"], v["demand"]) == (dlv, dem)
    assert round(v["raise_cost"]) == 4048000                                    # F4


@real
@pytest.mark.parametrize("key", list(F2))
def test_f2_after_overhead(loaded, key):
    plan, cache = loaded
    opt, ai = key
    vm = VM.build(plan, cache[opt], _sel(demand=opt, ai_ratio=ai))
    sf, rec, rp = F2[key]
    assert abs(vm["values"]["max_shortfall"]["value"] - sf) <= 1
    assert abs(vm["values"]["remaining_profit"]["value"] - rp) <= 1
    cf = VM.cash_figures(cache[opt], OH.compute(plan["overhead_rows"], ai, cache[opt]["weeks"]))
    assert cf["after"]["week"] == "2027-W21" and cf["after"]["recovery"] == rec


@real
def test_f3_notices_real(loaded):
    plan, cache = loaded
    vm = VM.build(plan, cache["expected"], _sel())
    s1 = _state(vm, "S1")
    assert s1["state"] == "見直す" and s1["reasons"] == ["必要な資金565万円が、使える500万円を超える"]
    assert vm["band"].endswith("クリームの不足に、どう対応するか")
    vm = VM.build(plan, cache["expected"], _sel(raise_fund="6m"))
    assert _state(vm, "S1")["state"] == "決定" and vm["band"] == ""
    vm = VM.build(plan, cache["expected"], _sel(raise_fund="6m", raise_support="no"))
    assert _state(vm, "S1")["reasons"] == ["増産の応援を続けられない"]
    s1 = _state(VM.build(plan, cache["minus5"], _sel(demand="minus5")), "S1")
    assert s1["state"] == "見直す" and len(s1["reasons"]) == 1 and "全部届き" in s1["reasons"][0]
    assert not any("資金" in r for r in s1["reasons"])


@real
def test_f10_tool_twice_same_bytes(tmp_path):
    files = [os.path.join(r, f) for r, _d, fs in os.walk(PLAN) for f in fs]
    h0 = {p: hashlib.sha256(open(p, "rb").read()).hexdigest() for p in files}
    outs = []
    for i in range(2):
        o = tmp_path / f"o{i}"
        r = subprocess.run([sys.executable, "-m", "tools.plan_cockpit", "--plan", PLAN, "--set", "demand=minus20",
                            "--set", "ai_ratio=none", "--out", str(o)], cwd=REPO, capture_output=True,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
        outs.append({n: (o / n).read_bytes() for n in ("view.json", "view.txt")})
    assert outs[0] == outs[1]
    assert {p: hashlib.sha256(open(p, "rb").read()).hexdigest() for p in files} == h0
    txt = outs[0]["view.txt"].decode("utf-8")
    assert "見直す判断　4件" in txt and "[今は不要] S2" in txt


def test_tool_stops_on_unknown_option(tmp_path):
    r = subprocess.run([sys.executable, "-m", "tools.plan_cockpit", "--plan", PLAN, "--set", "demand=half",
                        "--out", str(tmp_path / "o")], cwd=REPO, capture_output=True,
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    assert r.returncode == 1 and "知らない選択肢" in r.stderr.decode("utf-8")
