# -*- coding: utf-8 -*-
"""判断の境目（第 2 段 A）の 2 回目：費用の参照先（D、受入 B3）と、資金の画面の節（E、受入 B8）。

小例は output/ が無くても動く。実物の値は、ここには書かない（報告書の「実物の値」にだけ置く）。
"""
import json
import os
import shutil
import time

import pytest

from test_decision_boundary import D, real
from test_plan_cockpit import HAVE, PLAN, fake_values
from test_plan_cockpit_screen import _same, root  # noqa: F401
from wom.cockpit import cases as C
from wom.plan_cockpit import PlanError
from wom.plan_cockpit import boundary as B
from wom.plan_cockpit import cash_value as CV
from wom.plan_cockpit import cost_ref as CR
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import prep_view as PV
from wom.plan_cockpit import results as RS
from wom.plan_cockpit import screen as S
from wom.plan_cockpit import view_boundary as VB
from wom.plan_cockpit import view_map as VMAP
from wom.plan_cockpit import view_model as VM

P = PL.read_plan(PLAN)
trial = pytest.mark.skipif(not HAVE, reason="飛ばした：output/judgment_trial が無い")
ROW = {"cost_item": "planned_output_raise", "weekly_amount": "46000"}


# ── D 費用の参照先（B3） ──
def test_plan_says_where_the_cost_is(tmp_path):
    assert P["cost_ref"] == CR.REF_PLAN and PL.base_view(P)["cost_ref"] == CR.REF_CASE
    d = tmp_path / "plan"
    shutil.copytree(PLAN, d)
    p = d / "plan.csv"
    s = p.read_text(encoding="utf-8")
    line = next(x for x in s.splitlines() if x.startswith("cost_ref,"))
    p.write_text(s.replace(line, "cost_ref,どちらか,"), encoding="utf-8")
    with pytest.raises(PlanError, match="cost_ref"):
        PL.read_plan(str(d))
    p.write_text(s.replace(line + "\n", ""), encoding="utf-8")
    with pytest.raises(PlanError, match="cost_ref"):
        PL.read_plan(str(d))
    p.write_text(s.replace(line, "cost_ref,案の費用,"), encoding="utf-8")
    assert PL.read_plan(str(d))["cost_rows"] == []                 # 使わない方の表は、画面の文にも出さない


@pytest.mark.parametrize("rows,why,raised,ok,msg", [
    ([ROW], "", True, True, ""), ([dict(ROW, weekly_amount="0")], "", True, True, ""),
    ([], "", False, True, ""), ([], "", True, False, "無償とはみなさない"),
    ([dict(ROW, weekly_amount="")], "", True, False, "未設定（0 円とはみなさない）"),
    ([dict(ROW, weekly_amount="abc")], "", True, False, "読めない"), (None, "列が無い", False, False, "読めない（列が無い）")])
@pytest.mark.parametrize("ref", CR.REFS)
def test_states_are_told_apart_and_never_fall_back(monkeypatch, ref, rows, why, raised, ok, msg):
    """B3：読めない・未設定・行が無いとき、もう一方の費用（999 円）を当てない。"""
    other = [dict(ROW, weekly_amount="999")]
    monkeypatch.setattr(CR, "read_cost", (lambda ws, cid: (rows, why)) if ref == CR.REF_CASE else (lambda ws, cid: (other, "")))
    if ref == CR.REF_PLAN and rows is None:
        return                                                     # 計画の表は、読めなければ read_plan で止まる
    got, no = CR.resolve(ref, rows if ref == CR.REF_PLAN else other, "ws", "C09", raised)
    assert (got == rows and no == "") if ok else (got is None and msg in no and ref in no)


def test_unknown_reference_stops():
    with pytest.raises(ValueError, match="参照先"):
        CR.resolve("", [], "ws", "C01", True)


@trial
def test_case_reference_does_not_use_the_plan_cost():
    """20%減の作業の増産の案は、費用の行を持たない。「案の費用」を読む計画にすると、計画の cost.csv で補わずに、止めて理由を出す。"""
    own = dict(P, cost_ref=CR.REF_CASE)
    v = RS.load(own, "minus20")
    assert not v["computed"] and "無償とはみなさない" in "".join(v["reasons"])
    a, b = RS.load(own, "expected"), RS.load(P, "expected")          # 見込みどおりの作業の案は、同じ費用の行を持つ
    assert a["computed"] and (a["raise_cost"], a["profit_before"]) == (b["raise_cost"], b["profit_before"])


@trial
def test_evidence_and_footer_say_the_file():
    txt = [h for h, _l in VMAP.evidence(P, _map_cases(), "ws")]
    assert any("計画の cost.csv" in h for h in txt)
    assert any("計画の cost.csv の行" in x for x in VM.build(P, fake_values(P), PL.default_selection(P))["footer"])
    own = dict(P, cost_ref=CR.REF_CASE)
    assert any("案の作業の fixed_cost.csv" in x for x in VM.build(own, fake_values(P), PL.default_selection(P))["footer"])


def _map_cases():
    from wom.plan_cockpit import map_data as MD
    ws = P["results"]["expected"]["path"]
    return {"base": MD.load_case(ws, "C01"), "case": MD.load_case(ws, "C03")}


# ── E 画面の表と文（小例） ──
def _fund(c):
    """小例の内訳：損益 +100 万・在庫 −200 万・売掛 −500 万・買掛 +50 万 ＝ −550 万円。"""
    if not c["step"]:
        return None
    z = dict.fromkeys(CV.FUNDING_KEYS, 0.0)
    return {"week": "2029-W19", "cum_profit": 1e6, "cum_cf": -5.5e6, "balances": dict(z, inventory=2e6, receivable=5e6, payable=5e5),
            "opening": z, "required": 5.5e6, "cost": float(D["cost_per_week"][c["step"]] * c["weeks"]), "cost_weeks": c["weeks"]}


def _bundle(**undelivered):
    """差の符号が、割引率ごとに違う所で変わる小さい束。遅れて届いた lot は、どの案も 0。"""
    und = dict({"base": 88, "R88": 0, "D1": 13, "D2": 26, "D3": 39, "D4": 46, "E1": 0, "E4": 0, "E5": 0, "E6": 2, "E2": 4, "E3": 14}, **undelivered)
    rate = {o["id"]: o["value"] for p in P["premises"] if p["role"] == "discount" for o in p["options"]}
    turn = dict(zip(rate, (95.5, 97.5, 98.5)))
    cs = {}
    for c in D["cases"]:
        u = und[c["id"]]
        dl = {"late": 0, "undelivered": u, "first_unmet": "2029-W10" if u else ""}
        cs[c["key"]] = {
            "pct": c["pct"], "id": c["id"], "workspace": f"d{c['pct']}", "case": "C01", "problems": [], "fingerprint": {},
            "capacity": {"good": [10.0 + c["step"]], "good_base": [10.0]}, "demand": {"total": c["pct"] * 40},
            "values": {"cost": D["cost_per_week"].get(c["step"], 0) * c["weeks"], "profit_diff": (c["pct"] - 96.5) * 1e6 if c["step"] else 0.0, "others_worse": [],
                       "npv": {r: {"rate": rate[r], "diff": (c["pct"] - turn[r]) * 1e6} for r in rate}, "raise_sku": dl,
                       "deliveries": {"COS_Cream:SG_EC": dl, "COS_Serum:SG_EC": {"undelivered": 104}}, "delivered_diff": 88 - u,
                       "funding_increment": 5.5e6, "funding": _fund(c), "funding_all": {a: {"shortfall": x} for a, x in (("ramp", 7e7), ("keep20", 8e7), ("none", 9e7))}}}
    return {"made": "2027-01-02T00:00:00", "cases": cs, "invalid": {k: [] for k in cs}}


def _data(b):
    return {"defs": D, "bundle": b, "cost_rows": P["cost_rows"], "prep": PV.read(PLAN), "reasons": []}


def _parts(b=None, **sel):
    return VB.parts(P, _data(b or _bundle()), dict(PL.default_selection(P), **sel))


def _txt(p):
    return "\n".join(VB.report_lines(p))


def test_b8_everything_follows_the_rate():
    want = {"r5": "96%（正）と 95%（負）", "r8": "98%（正）と 97%（負）", "r12": "99%（正）と 98%（負）"}
    q2 = {}
    for r, t in want.items():
        p = _parts(discount=r)
        lab = next(o["label"] for x in P["premises"] if x["role"] == "discount" for o in x["options"] if o["id"] == r)
        q, tb, q2[r] = p["boundary_q1"], p["boundary_q1t"], p["boundary_q2"]
        assert t in q["sub"].split("\n")[0] and lab in q["sub"] and lab in q["npv_name"]
        assert lab in tb["head"][-1] and lab in q2[r]["head"][-1]
        col = [row[-1] for row in tb["rows"]]
        assert [x[0] for x in col] == ["+" if v > 0 else "−" for v in q["npv"]]
        (iv,) = q["intervals"]
        assert q["npv"][iv[0]] > 0 > q["npv"][iv[1]] and iv[1] == iv[0] + 1
        assert sum(x.count("年") - x.count("年" + lab) for x in (q["sub"], q["npv_name"], tb["head"][-1], q2[r]["head"][-1])) == 0
    assert len({tuple(x["ylim"]) for x in (_parts(discount=r)["boundary_q1"] for r in want)}) == 1
    assert len({json.dumps([row[:-1] for row in x["rows"]]) for x in q2.values()}) == 1          # 率で変わるのは NPV だけ


def test_short_raises_by_demand():
    """短期の案の表：行は需要、E4・E5 の 4 列ずつ。今の割引率に従い、88 週の案の図と Q2 の表は変えない。"""
    want = {"r5": "96%（正）と 95%（負）", "r8": "98%（正）と 97%（負）", "r12": "99%（正）と 98%（負）"}
    b = _bundle()
    for i, u in (("base", 0), ("E4", 0), ("E5", 0)):
        b["cases"][f"95:{i}"]["values"]["raise_sku"]["undelivered"] = u
    for r, t in want.items():
        p = _parts(b, discount=r)
        q = p["boundary_q1s"]
        e4, e5 = q["sub"].split("\n")
        assert e4.startswith("E4") and e5.startswith("E5") and t in e4 and t in e5 and "97%（正）と 96%（負）" in e4.split("／")[1]
        assert len(q["head"]) == 9 and [row[0][:3] for row in q["rows"]] == ["100", "99%", "98%", "97%", "96%", "95%"]
        assert q["rows"][0][1] == "88 → 0" and q["rows"][-1][1] == "0 → 0" and "枠を超える" in q["rows"][0][3]
        assert [row[4][0] for row in q["rows"]] == ["+" if v > 0 else "−" for v in p["boundary_q1"]["npv"]] and len(p["boundary_q1"]["npv"]) == 6
    (n,) = [n for n in q["notes"] if "増産の費用だけが残る" in n]
    assert n.startswith("需要95%では") and any("仕入の支払が後ろへ動く効果" in n for n in q["notes"]) and any("一様に下げた仮定" in n for n in q["notes"]) and "採る" not in "".join(q["notes"])
    assert not any("増産の費用だけが残る" in n for n in _parts()["boundary_q1s"]["notes"])
    assert "今の5画面の需要" in _parts(demand="minus5")["boundary_q1s"]["rows"][-1][0]


def test_short_raise_without_a_crossing_says_so():
    b = _bundle()
    for c in range(95, 101):
        b["cases"][f"{c}:E5"]["values"]["profit_diff"] = 2e6
    e4, e5 = _parts(b)["boundary_q1s"]["sub"].split("\n")
    assert "費用を引いた利益の差：試した需要の水準では、符号は変わらない（全部正）" in e5 and "変わらない" not in e4
    b["invalid"]["97:E4"] = ["照合 K1〜K4：合わない"]
    q = _parts(b)["boundary_q1s"]
    assert "判断できない" in q["sub"].split("\n")[0] and q["rows"][3][1:5] == [VB.NOT_USED] * 4 and q["rows"][3][5] != VB.NOT_USED


def test_b8_a_rate_the_bundle_does_not_have_is_not_borrowed():
    b = _bundle()
    for r in b["cases"].values():
        r["values"]["npv"].pop("r5")
        r["values"]["npv"]["r12"]["rate"] = 0.11               # 名前が同じでも、率が違えば使わない
    for r in ("r5", "r12"):
        p = _parts(b, discount=r)
        assert p["boundary_q1"]["npv"] == [None] * 6 and {x[-1] for x in p["boundary_q1t"]["rows"]} == {VB.UNKNOWN}
        assert all(x[-1] in (VB.UNKNOWN, "―") for x in p["boundary_q2"]["rows"])


def test_b8_demand_choice_does_not_change_the_q2_table():
    a, b, c = (_parts(demand=o) for o in ("expected", "minus5", "minus20"))
    assert a["boundary_q2"]["rows"] == b["boundary_q2"]["rows"] == c["boundary_q2"]["rows"]
    n = len(D["cost_notes"])
    assert "需要100%の比較" in a["boundary_q2"]["notes"][n] and "5%減" in b["boundary_q2"]["notes"][n]
    assert (a["boundary_q1"]["selected"], b["boundary_q1"]["selected"], c["boundary_q1"]["selected"]) == (0, 5, None)
    assert "この束に無い" in c["boundary_q1t"]["notes"][0] and "80%" in c["boundary_q1t"]["notes"][0]
    assert a["boundary_q1"]["npv"] == c["boundary_q1"]["npv"]


def test_zero_late_is_never_shown_as_no_problem():
    """遅れ 0 の横に、必ず期末の未納を出す。遅れて届いた lot が無いことの意味も書く。"""
    p = _parts()["boundary_q2"]
    hu, hl = (next(i for i, h in enumerate(p["head"]) if x in h) for x in ("期末の未納", "遅れて届いた"))
    assert hl == hu + 1 and "届かないまま" in p["head"][hu]
    for r in p["rows"]:
        assert (r[hl] == "0") == (r[hu] == "0")                    # 未納があれば、0 だけでは出さない
        assert r[hu] == "0" or f"ほかに {r[hu]} は" in r[hl]
    assert "遅れ0は、問題なしという意味ではない" in p["note"] and "期末まで未納のまま" in p["note"]
    b = _bundle()
    b["cases"]["100:D1"]["values"]["raise_sku"]["late"] = 3
    assert "どの案にも無い" not in _parts(b)["boundary_q2"]["note"]


def test_the_cost_of_plus2_is_a_provisional_estimate():
    p = _parts()["boundary_q2"]
    two, one = [r for r in p["rows"] if "入力+2" in r[0]], [r for r in p["rows"] if "入力+1" in r[0]]
    assert len(two) == 6 and all("週69,000円（仮の見積もり）" in r[5] for r in two) and all("46,000円（仮の見積もり）" in r[5] for r in one)
    a, b, c = p["notes"][:3]                                       # 費用の注は、表の注の初めに 3 行
    assert all(x in a for x in ("立ち上げ・教育・終了", "最低保証", "支払の条件", "未設定で、0円ではない"))
    assert all(x in b for x in ("専任の要員", "「高」、週177,100円", "順が変わりうる")) and "週92,000円" in c and "比較用に別に残してある" in c
    assert not any("倍の比例で置いた" in n for n in p["notes"]) and "採る" not in "".join(p["notes"])


def test_two_answers_and_the_deadline():
    sub = _parts()["boundary_q2"]["sub"].split("\n")
    assert sub[0].endswith("入力+1は 2028-W11、入力+2は 2029-W03") 
    assert sub[2] == ("準備期間の仮定から逆算した参考日：入力+1は 2028-W11 に始めるなら 2028-W07 の週初、入力+2は 2029-W03 に始めるなら 2028-W49 の週初。"
                      "実行できる期限かどうかは未確認")
    none = _parts(_bundle(R88=1))["boundary_q2"]["sub"].split("\n")[0]
    assert "入力+1は 該当なし" in none
    assert any("次の週に始める 2029-W04 は満たさない" in n for n in _parts()["boundary_q2"]["notes"])
    txt = _txt(_parts())
    assert "納期の条件は、この計画に入っていない" in txt and "待つことの価値は、金額にしていない" in txt and "見合う" not in txt.replace("見合わなくなる", "")


# ── 準備期間の仮定から逆算した参考日 ──
def test_reference_week_is_start_minus_prep():
    p = PV.read(PLAN)
    assert p["problem"] == "" and p["steps"][1] == {"low": 2, "mid": 4, "high": 8} and p["steps"][2] == {"low": 3, "mid": 6, "high": 10, "year_end": 8}
    assert [PV.reference(p, s, w) for s, w in ((1, "2028-W11"), (2, "2029-W02"), (2, "2029-W03"))] == ["2028-W07", "2028-W48", "2028-W49"]
    assert [PV.reference(p, 2, w, "year_end") for w in ("2029-W02", "2029-W03")] == ["2028-W46", "2028-W47"]
    assert PV.back("2021-W01", 1) == "2020-W53" and PV.back("2029-W01", 1) == "2028-W52" and PV.back("2029-W01", 0) == "2029-W01"


def test_reference_week_in_the_q2_table_and_notes():
    q = _parts()["boundary_q2"]
    i = q["head"].index(PV.HEAD)
    got = {r[0].split("　")[0]: r[i].split("\n")[0] for r in q["rows"]}
    assert got.pop("増産しない（基準）") == "―"
    at = {c["id"]: c for c in D["cases"] if c["pct"] == 100 and c["step"]}
    assert len(got) == 11 and all(B.week_ord(at[k]["from"]) - B.week_ord(w) == {1: 4, 2: 6}[at[k]["step"]] for k, w in got.items())
    txt = "\n".join(q["notes"])
    for w in ("週初（月曜）", "前の週の会議", "+1 は 4 週、+2 は 6 週", "+1 が 2・4・8 週、+2 が 3・6・10 週", "GPT-MC 見積もり v0.1", "2 週早まる",
              "2029-W02 に始めるなら 2028-W46、2029-W03 に始めるなら 2028-W47", "得られるとは確かめていない", "計算し直したものではない", "契約の決裁は別"):
        assert w in txt, w
    assert "採る" not in txt and "採らない" not in txt and "意思決定の期限" not in _txt(_parts())


@pytest.mark.parametrize("text,why", [
    (None, "prep_weeks.csv が無い"), ("input_step,level,weeks,note\n1,mid,,x\n2,mid,6,\n", "2 行目"), ("input_step,level,weeks,note\n2,mid,-6,\n", "2 行目"),
    ("input_step,level,weeks,note\n2,mid,6,\n2,mid,7,\n", "2 回"), ("input_step,level,weeks,note\n2,low,3,\n", "代表値")])
def test_missing_prep_weeks_hide_only_the_dates(tmp_path, text, why):
    """期間が無い・読めないとき、0 週や 4・6 週で補わない。ほかの数字は消さない。"""
    if text is not None:
        (tmp_path / PV.FILE).write_text(text, encoding="utf-8")
    q = VB.parts(P, dict(_data(_bundle()), prep=PV.read(str(tmp_path))), PL.default_selection(P))["boundary_q2"]
    ok = _parts()["boundary_q2"]
    i = q["head"].index(PV.HEAD)
    assert {r[i] for r in q["rows"][1:]} == {PV.UNKNOWN} and "未確認" not in q["sub"] and why in "\n".join(q["notes"])
    assert [r[:i] + r[i + 1:] for r in q["rows"]] == [r[:i] + r[i + 1:] for r in ok["rows"]]


# ── 需要の水準ごとの、最も遅い始まり ──
def test_latest_start_by_demand_table():
    b = _bundle()
    for i in range(1, 7):
        b["cases"][f"96:E{i}"]["values"]["raise_sku"]["undelivered"] = 0
        b["cases"][f"97:E{i}"]["values"]["raise_sku"]["undelivered"] = 2
    b["cases"]["95:base"]["values"]["raise_sku"]["undelivered"] = 0
    b["invalid"]["98:E6"] = ["照合 K1〜K4：合わない"]
    t = _parts(b)["boundary_q2d"]
    r = {x[0].split("%")[0]: x for x in t["rows"]}
    assert list(r) == ["100", "99", "98", "97", "96", "95"] and [h[:4] for h in t["head"][2:]] == ["入力+1", "入力+2"]
    assert r["100"][2].startswith("2028-W11（R88）\n次に試した 2028-W24 は解消しない（期末の未納 13 lot）")
    assert all(r[p][2] == "この束では需要 100% だけ" for p in ("99", "98", "97", "96"))
    assert r["99"][3].startswith("2029-W03（E5）\n次に試した 2029-W04") and "2 lot" in r["99"][3]
    assert r["98"][3].startswith("2029-W03") and "2029-W04 は、有効な値が無い" in r["98"][3]
    assert r["97"][3].startswith(B.NONE_FOUND) and r["96"][3] == "2029-W10（E3）\n試した候補ではすべて解消。これより後の限界は分からない"
    assert "増産しなくても" in r["95"][2] and "増産しなくても" in r["95"][3]
    txt = json.dumps(t, ensure_ascii=False)
    assert "参考日" not in txt and "決裁" not in txt and "遅れて届く" in t["note"] and "期限ではない" in "".join(t["notes"])
    assert t["rows"] == _parts(b, discount="r12")["boundary_q2d"]["rows"]
    b["cases"]["99:E1"]["values"]["raise_sku"]["late"] = 1
    assert "遅れて届いた lot がある候補が 1 案" in _parts(b)["boundary_q2d"]["note"]


# ── 必要資金の増分の内訳 ──
def test_funding_detail_of_a_short_raise():
    d = VB.funding_detail(P, _data(_bundle()), "99:E5")
    assert d["computed"] and VB.DETAIL_TITLE in d["title"] and all(x in d["title"] for x in ("需要99%・E5", "週+2", "2029-W19"))
    assert [r[1] for r in d["rows"]][:5] == ["+100", "−200", "−500", "+50", "−550"]
    assert any("同じ需要の増産しない案" in n and "事業全体の必要資金" in n for n in d["notes"])
    p = _parts()
    for k in ("boundary_q1s", "boundary_q2"):
        for i, j, key in p[k]["links"]:
            assert "必要資金" in p[k]["head"][j] and D["cost_per_week"][2] and key.split(":")[1].startswith("E")
            assert p[k]["rows"][i - 1][j].startswith("550") and key.split(":")[1] in p[k]["rows"][i - 1][0] + p[k]["head"][j]
    assert len(p["boundary_q2"]["links"]) == 6 and len(p["boundary_q1s"]["links"]) == 12


def test_old_bundle_without_the_breakdown_is_not_zero():
    b = _bundle()
    for r in b["cases"].values():
        r["values"].pop("funding")
    d = VB.funding_detail(P, _data(b), "100:E5")
    assert not d["computed"] and d["rows"] == [] and "この束には内訳が無い。束を作り直すと出る" in d["sub"]
    b["invalid"]["100:E5"] = ["照合"]
    assert "出さない" in VB.funding_detail(P, _data(b), "100:E5")["sub"]


def test_prep_weeks_are_outside_the_fingerprint():
    files = B.code_files(B.CODE_PLAN + B.CODE_VALUES)
    assert not {"wom/plan_cockpit/prep_view.py", "wom/plan_cockpit/view_boundary.py", "wom/plan_cockpit/screen.py"} & set(files)
    assert "wom/plan_cockpit/boundary.py" in files and not any("prep" in str(k) for k in D)


def test_the_band_is_about_the_case_of_the_screens():
    sub = _parts()["boundary"]["sub"]
    assert "赤い帯" in sub and "C03、88週" in sub and "行ごとに枠の中か超えるか" in sub


def test_invalid_candidates_show_no_number():
    b = _bundle()
    b["invalid"]["100:E5"] = ["照合 K1〜K4：合わない"]
    b["invalid"]["97:base"] = b["invalid"]["97:R88"] = ["照合 K1〜K4：合わない"]
    p = _parts(b)
    row = next(r for r in p["boundary_q2"]["rows"] if r[0].startswith("E5"))
    assert set(row[3:]) == {VB.NOT_USED} and "入力+2は 2029-W02" in p["boundary_q2"]["sub"]
    assert p["boundary_q1"]["npv"][3] is None and p["boundary_q1"]["intervals"] == [] and set(p["boundary_q1t"]["rows"][3][1:]) == {VB.NOT_USED}
    assert any("100:E5" in n for n in p["boundary"]["notes"])


def test_old_missing_or_unread_bundle_shows_no_number(tmp_path):
    b = _bundle()
    b["invalid"] = {k: ["古い束：元のモデルが、束を作ったときと違う"] for k in b["cases"]}
    gone = VB.read(dict(P, folder=str(tmp_path)))
    for data, say in ((_data(b), "古い束"), (gone, "定義"), (None, "確かめています")):
        p = VB.parts(P, data, PL.default_selection(P))
        assert p["boundary_q1"] is p["boundary_q1t"] is p["boundary_q1s"] is p["boundary_q2"] is p["boundary_q2d"] is None and say in p["boundary"]["sub"]
        assert not p["boundary"]["computed"] and p["boundary"]["notes"] == [] and "万円" not in _txt(p)


def test_missing_bundle_file_is_explained(tmp_path):
    for f in (B.DEFS, B.CASES):
        s = open(os.path.join(PLAN, f), encoding="utf-8").read()
        (tmp_path / f).write_text("\n".join(f"folder,{tmp_path.as_posix()}/none," if x.startswith("folder,") else x for x in s.splitlines()) + "\n",
                                  encoding="utf-8")
    r = VB.read(dict(P, folder=str(tmp_path)))
    assert r["bundle"] is None and "tools.decision_boundary build" in r["reasons"][0]


def test_display_settings_do_not_make_the_bundle_old():
    a = B.fingerprint(P, D)
    assert B.fingerprint(P, dict(D, end_note="x", cost_mark={}, cost_notes=[], demand_options={})) == a
    assert B.fingerprint(P, dict(D, zero_yen=2.0))["束の定義"] != a["束の定義"]


# ── 窓 ──
def _fake_app(root, boundary):  # noqa: F811
    app = S.PlanCockpit(root, PLAN, values={o: dict(fake_values(P), option=o) for o in P["results"]}, boundary=boundary)
    app.show("cash")
    root.update()
    return app


def test_b8_screen_equals_the_tables(root):  # noqa: F811
    app = _fake_app(root, _data(_bundle()))
    secs = {x.key: x for x in app.sections["cash"]}
    for k, o in (("discount", "r5"), ("demand", "minus20"), ("discount", "r12"), ("demand", "minus5"), ("ai_ratio", "none")):
        app.select(k, o)
        ok, a, b = _same(app)
        assert ok, (k, o)
        assert secs["boundary_q1"].data == VB.parts(P, app.boundary, app.sel)["boundary_q1"]
    assert "この間で" in "".join(t.get_text() for t in secs["boundary_q1"].fig.axes[0].texts) or secs["boundary_q1"].dirty
    app.draw_all()
    ax = secs["boundary_q1"].fig.axes[0]
    assert all(ln.get_linestyle() == "None" for ln in ax.lines if len(ln.get_xdata()) > 2)        # 点を線で結ばない
    for k in ("boundary_q1t", "boundary_q1s", "boundary_q2", "boundary_q2d"):
        assert secs[k].table.winfo_reqwidth() <= secs[k].frame.winfo_width(), k
    app.go_boundary()
    assert app.canvas.yview()[0] > 0.3


def test_screen_opens_and_closes_the_breakdown(root):  # noqa: F811
    app = _fake_app(root, _data(_bundle()))
    secs = {x.key: x for x in app.sections["cash"]}
    for k in ("boundary_q1s", "boundary_q2"):
        sec, (box, tb) = secs[k], app.bd_detail[k]
        (i, j, key), (i2, j2, key2) = sec.data["links"][-1], sec.data["links"][0]
        assert sec.cells[i][j].cget("text").endswith(S.DETAIL) and not box.winfo_manager()
        sec.cells[i][j].event_generate("<Button-1>")
        root.update()
        assert box.winfo_ismapped() and tb.texts()["cells"] == S.table_cells(VB.funding_detail(P, app.boundary, key))
        app.select("discount", "r12")
        root.update()
        assert box.winfo_ismapped() and _same(app)[0]                 # 前提を変えても開いたまま
        sec.cells[i2][j2].event_generate("<Button-1>")
        assert key2.split(":")[1] in tb.title.cget("text")
        sec.cells[i2][j2].event_generate("<Button-1>")
        assert not box.winfo_manager()
        app.select("discount", "r8")


def test_supply_link_goes_to_the_boundary(root):  # noqa: F811
    """供給の画面のリンク：資金の画面の「判断の境目」が見える所へ。選んだ製品・前提は変わらない。"""
    app = _fake_app(root, _data(_bundle()))
    app.select("demand", "minus5")
    app.select("discount", "r12")
    app.show("supply")
    app.quantity.select("COS_Serum")
    root.update()
    was, n = (dict(app.sel), app.quantity.product, app.plan["case"]), len(app.cache)
    (link,) = [h.to_boundary for h in app.supply_list.holders if hasattr(h, "to_boundary")]
    link.event_generate("<Button-1>")
    root.update()
    sec = next(x for x in app.sections["cash"] if x.key == "boundary")
    y = sec.frame.winfo_rooty() - app.canvas.winfo_rooty()
    assert app.screen == "cash" and 0 <= y < app.canvas.winfo_height() / 2, y
    assert (dict(app.sel), app.quantity.product, app.plan["case"]) == was and len(app.cache) == n


def test_screen_without_a_bundle(root):  # noqa: F811
    app = _fake_app(root, {"defs": D, "bundle": None, "cost_rows": [], "reasons": ["束を読めない"]})
    secs = {x.key: x for x in app.sections["cash"]}
    assert "束を読めない" in secs["boundary"].texts()["sub"] and _same(app)[0]
    assert not any(secs[k].frame.winfo_manager() for k in ("boundary_q1", "boundary_q1t", "boundary_q1s", "boundary_q2", "boundary_q2d"))


def _wait(root, app, s=120):  # noqa: F811
    t = time.time()
    while app.boundary is None and time.time() - t < s:
        root.update()
        time.sleep(0.02)
    assert app.boundary is not None


@real
def test_real_bundle_loads_beside_the_screen_and_runs_no_plan(root, monkeypatch):  # noqa: F811
    from wom.cockpit import case_runner

    def no(*_a, **_k):
        raise AssertionError("計画を回した")
    monkeypatch.setattr(case_runner, "run_case", no)
    monkeypatch.setattr(C, "create_case", no, raising=False)
    app = _fake_app(root, None)
    assert "確かめています" in app.vm["cash"]["boundary"]["sub"]
    app._load_boundary()
    _wait(root, app)
    root.update()
    secs = {x.key: x for x in app.sections["cash"]}
    assert app.boundary["bundle"] is not None, app.boundary["reasons"]
    assert secs["boundary_q2"].frame.winfo_ismapped() and len(secs["boundary_q2"].texts()["cells"]) == 13 and _same(app)[0]
    print(f"boundary {app.boundary_seconds:.1f} s")


@real
def test_real_values_on_the_screen_are_the_bundle():
    """画面の表の数 ＝ 束の値（割引率 3 つ）。"""
    data = VB.read(P)
    b = data["bundle"]
    assert not any(b["invalid"].values())
    for r in ("r5", "r8", "r12"):
        p = VB.parts(P, data, dict(PL.default_selection(P), discount=r))
        assert p["boundary_q1"]["npv"] == [b["cases"][f"{x}:R88"]["values"]["npv"][r]["diff"] for x in (100, 99, 98, 97, 96, 95)]
        for row in p["boundary_q1s"]["rows"]:
            for j, i in enumerate(("E4", "E5")):
                v = b["cases"][f"{row[0].split('%')[0]}:{i}"]["values"]
                assert (row[2 + 4 * j], row[4 + 4 * j]) == (VB._gap(v["profit_diff"], 1.0), VB._gap(v["npv"][r]["diff"], 1.0))
                assert row[1 + 4 * j].endswith(f"→ {v['raise_sku']['undelivered']:,}") and row[3 + 4 * j].startswith(VB.VQ.man(v["funding_increment"]))
        for row in p["boundary_q2"]["rows"][1:]:
            v = b["cases"]["100:" + row[0].split("　")[0]]["values"]
            assert row[-1] == VB._gap(v["npv"][r]["diff"], 1.0) and row[6] == f"{v['raise_sku']['undelivered']:,}"
