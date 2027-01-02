# -*- coding: utf-8 -*-
"""判断の境目（第 2 段 A）の 1 回目：束の決まり・検査・境目の読み方（受入 B1・B2・B4〜B7、依頼書 §6）。

小例は output/ が無くても動く。実物の束（output/decision_boundary）と照らす試験は、束が無ければ飛ばす。
実物の Q1・Q2 の値は、ここには書かない（報告書の「実物の値」にだけ置く）。
"""
import copy
import csv
import os
import shutil

import pandas as pd
import pytest

from tools import decision_boundary as T
from wom.cockpit import cases as C
from wom.plan_cockpit import PlanError
from wom.plan_cockpit import boundary as B
from wom.plan_cockpit import cash_value as CV
from wom.plan_cockpit import plan as PL

PLAN = os.path.join(B.REPO, "data", "plans", "cosmetics-sg-th")
TRIAL = os.path.join(B.REPO, "output", "judgment_trial")
D = B.read_defs(PLAN)
CS = {c["key"]: c for c in D["cases"]}
real = pytest.mark.skipif(not os.path.exists(os.path.join(B.folder_of(D), B.BUNDLE)), reason="束がまだ無い（tools.decision_boundary build）")


@pytest.fixture(scope="module")
def bundle():
    return B.load(PL.read_plan(PLAN), D)


# ── 束の定義 ──
def test_definition_of_the_bundle():
    assert len(D["cases"]) == 48 and sorted({c["pct"] for c in D["cases"]}) == [95, 96, 97, 98, 99, 100]
    q2 = {c["id"]: (c["from"], c["to"], c["step"], c["weeks"]) for c in D["cases"] if "q2" in c["questions"]}
    assert q2 == {"base": ("", "", 0, 0), "R88": ("2028-W11", "2029-W46", 1, 88),
                  "D1": ("2028-W24", "2029-W46", 1, 75), "D2": ("2028-W37", "2029-W46", 1, 62),
                  "D3": ("2028-W50", "2029-W46", 1, 49), "D4": ("2029-W05", "2029-W46", 1, 42),
                  "E1": ("2028-W50", "2029-W46", 2, 49), "E2": ("2029-W05", "2029-W46", 2, 42), "E3": ("2029-W10", "2029-W46", 2, 37),
                  "E4": ("2029-W02", "2029-W46", 2, 45), "E5": ("2029-W03", "2029-W46", 2, 44), "E6": ("2029-W04", "2029-W46", 2, 43)}


def test_the_short_raises_are_the_same_at_every_demand():
    """短期の案は、需要のほかは、どの水準でも同じ条件。88 週の案の図（q1）には入らない。"""
    short = [c for c in D["cases"] if "q1_short" in c["questions"]]
    assert sorted((c["id"], c["pct"]) for c in short) == [(i, p) for i in ("E4", "E5") for p in range(95, 101)]
    same = lambda c: (c["label"], c["from"], c["to"], c["step"], c["weeks"])
    assert all(same(c) == same(CS["100:" + c["id"]]) for c in short)
    assert {c["id"] for c in D["cases"] if "q1" in c["questions"]} == {"base", "R88"}


def test_the_start_weeks_by_demand_are_the_same_candidates():
    """週 +2 の 6 つの始まりを、需要 100〜96% にそろえる。需要のほかは 100% の同じ案と同じ。"""
    by = [c for c in D["cases"] if "q2_demand" in c["questions"]]
    assert sorted((c["pct"], c["id"]) for c in by) == [(p, f"E{i}") for p in range(96, 101) for i in range(1, 7)]
    assert all((c["label"], c["from"], c["to"], c["step"]) == tuple(CS["100:" + c["id"]][k] for k in ("label", "from", "to", "step")) for c in by)
    assert sum(1 for c in by if c["questions"] == ["q2_demand"]) == 16


@pytest.mark.parametrize("old,new,msg", [
    ("100,D1,2028-W24から+1,2028-W24,2029-W46,1,q2", "100,D1,x,2028-W24,2029-W46,3,q2", "週額が boundary.csv に無い"),
    ("99,base,増産しない,,,0,q1\n", "", "増産しない案（base）の行が無い"),
    ("100,D2,2028-W37から+1,2028-W37", "100,D2,x,2030-W01", "読めない"),
    ("100,D2,", "100,D1,", "2 行ある")])
def test_definition_errors_stop(tmp_path, old, new, msg):
    for f in (B.DEFS, B.CASES):
        shutil.copy(os.path.join(PLAN, f), tmp_path)
    p = tmp_path / B.CASES
    s = p.read_text(encoding="utf-8")
    assert old in s
    p.write_text(s.replace(old, new), encoding="utf-8")
    with pytest.raises(PlanError, match=msg.replace("（", ".").replace("）", ".")):
        B.read_defs(str(tmp_path))


# ── 案を作る（計画は回さない）：能力と費用を一組で書く。B4 ──
@pytest.fixture(scope="module")
def made(tmp_path_factory):
    f = str(tmp_path_factory.mktemp("bundle"))
    d = copy.deepcopy(D)
    d["cases"] = [c for c in d["cases"] if c["key"] in ("100:base", "100:D3", "100:E1", "97:base")]
    return f, d, T.make_cases(f, d, log=lambda *_: None)


def _cap(ws, cid):
    return B._rows(os.path.join(C.case_dir(ws, cid), "model", C.CAPACITY))


def test_candidates_are_copied_from_the_no_raise_case(made):
    f, d, ids = made
    ws = os.path.join(f, "d100")
    for k, step in (("100:D3", 1), ("100:E1", 2)):
        assert C.read_case(ws, ids[k][1])["parent"] == ids["100:base"][1]
        cream = [r for r in _cap(ws, ids[k][1]) if r["sku_id"] == "COS_Cream" and r["node_name"] == "Factory_JP"]
        inside = [r for r in cream if "2028-W50" <= r["week"] <= "2029-W46"]
        assert len(inside) == 49 and {r["cap_soft"] for r in inside} == {str(11 + step)}
        assert {r["cap_soft"] for r in cream if r not in inside} == {"11"} and {r["max_supply"] for r in cream} == {"13"}
        serum = lambda c: [r for r in _cap(ws, c) if r["sku_id"] == "COS_Serum"]
        assert serum(ids[k][1]) == serum(ids["100:base"][1])
        (row,) = B.read_cost(ws, ids[k][1])[0]
        assert (row["weekly_amount"], row["paid_start_week"], row["paid_end_week"]) == (str(D["cost_per_week"][step]), "2028-W50", "2029-W46")
    assert B.read_cost(ws, ids["100:base"][1]) == ([], "")


def test_demand_is_shrunk_as_in_the_trial(made):
    f = os.path.join(made[0], "d97", "C01", "model", C.DEMAND)
    d, full = pd.read_csv(f), pd.read_csv(os.path.join(B.REPO, D["source_model"], C.DEMAND))
    assert d.quantity.sum() == 3934 and full.quantity.sum() == 4056
    old = os.path.join(TRIAL, "model_97", C.DEMAND)
    if os.path.exists(old):
        pd.testing.assert_frame_equal(d, pd.read_csv(old))


def test_other_cost_rows_are_kept(tmp_path):
    ws = str(tmp_path / "w")
    cid = C.create_workspace(ws, os.path.join(B.REPO, D["source_model"]), max_age_weeks=52)
    for s, (m, x) in D["capacity"].items():
        C.set_capacity(ws, cid, s, str(m), str(x))
    other = {"cost_item": "storage", "entity": "E_JP", "paid_start_week": "2028-W01", "paid_end_week": "2028-W10",
             "weekly_amount": "1000", "currency": "JPY", "note": "別の費用", "display_name": "保管"}
    C.set_fixed_cost(ws, cid, rows=[other])
    n = T.make_candidate(ws, cid, D, CS["100:D3"])
    assert [r["cost_item"] for r in B.read_cost(ws, n)[0]] == ["storage", "planned_output_raise"]


def test_wrong_capacity_or_cost_is_found(made):
    f, d, ids = made
    ws = os.path.join(f, "d100")
    base, x, c = _cap(ws, ids["100:base"][1]), _cap(ws, ids["100:D3"][1]), CS["100:D3"]
    assert B.check_capacity(d, c, x, base) == []
    y = copy.deepcopy(x)
    next(r for r in y if r["sku_id"] == "COS_Cream" and r["week"] == "2028-W49")["cap_soft"] = "12"
    assert any("範囲の外" in b for b in B.check_capacity(d, c, y, base))
    y = copy.deepcopy(x)
    next(r for r in y if r["sku_id"] == "COS_Cream" and r["week"] == "2028-W50")["cap_soft"] = "11"
    assert any("範囲の中" in b for b in B.check_capacity(d, c, y, base))
    y = copy.deepcopy(x)
    next(r for r in y if r["sku_id"] == "COS_Serum")["cap_soft"] = "15"
    assert B.check_capacity(d, c, y, base)
    row = B.raise_row(D, c)
    assert B.check_cost(D, c, [row]) == []
    # 別の案の週額・期間の費用は通さない（B4）。行が無い・空欄も、無償とはみなさない
    for bad in ([B.raise_row(D, CS["100:R88"])], [B.raise_row(D, CS["100:E1"])], [], [dict(row, weekly_amount="")], None,
                [dict(row, weekly_amount="0")], [row, row]):
        assert B.check_cost(D, c, bad), bad
    assert B.check_cost(D, CS["100:base"], [row]) and B.check_cost(D, CS["100:base"], []) == []


def test_cost_states_are_told_apart(tmp_path):
    row = B.raise_row(D, CS["100:D3"])
    st = lambda rows: B.cost_state(rows, D["cost_item"])
    assert [st([]), st([dict(row, weekly_amount="0")]), st([dict(row, weekly_amount="")]), st([dict(row, weekly_amount="x")]),
            st(None), st([row])] == ["費用なし", "確定 0 円", "金額が未設定", "読めない", "読めない", "金額あり"]
    ws = str(tmp_path / "w")
    cid = C.create_workspace(ws, os.path.join(B.REPO, D["source_model"]), max_age_weeks=52)
    assert B.read_cost(ws, cid) == ([], "")
    C.set_fixed_cost(ws, cid, rows=[row])
    p = os.path.join(C.case_dir(ws, cid), "inputs", C.FIXED_COST_FILE)
    os.remove(p)                                          # 記録にあるのに、ファイルが無い：費用なしにはしない
    assert B.read_cost(ws, cid)[0] is None


# ── 境目（B7） ──
@pytest.mark.parametrize("vals,state,ivs,zeros", [
    ([500, 0.5, -300], "境目あり", [(100, 98)], [99]),
    ([500, -20, 300], "境目あり", [(100, 99), (99, 98)], []),
    ([500, 20, 300], "境目なし", [], []),
    ([-500, -20, -300], "境目なし", [], []),
    ([500, None, -300], "判断できない", [], []),
    ([500, None, 300], "判断できない", [], []),
    ([None, 200, -300], "境目あり", [(99, 98)], []),
    ([500, 0, 300], "境目なし", [], [99]),
    ([0, 0, 0], "境目なし", [], [100, 99, 98]),
    ([1.0, -1.0, -1.01], "境目なし", [], [100, 99])])
def test_crossings(vals, state, ivs, zeros):
    r = B.crossings(list(zip((100, 99, 98), vals)))
    assert (r["state"], [(i["high"], i["low"]) for i in r["intervals"]], r["zeros"]) == (state, ivs, zeros)
    assert r["complete"] == (None not in vals)
    if vals == [500, 0.5, -300]:
        assert r["text"] == "100%（正）と 98%（負）の間（99%は 0）"
    if vals == [None, 200, -300]:
        assert "100%は未算定" in r["text"]


# ── 始まりの週（B5・B6） ──
def _c(i, w, und, late, step=1, worse=()):
    return {"id": i, "from": w, "step": step, "undelivered": und, "late": late, "others_worse": list(worse)}


def test_resolved_by_the_end_and_no_delay_are_two_answers():
    one_late = _c("a", "2028-W24", 0, 1)
    assert B.resolved_by_end(one_late) and not B.no_delay(one_late)
    cs = [_c("a", "2028-W11", 0, 0), _c("b", "2028-W24", 0, 1), _c("c", "2028-W37", 3, 9)]
    a, b = B.latest_start(cs, B.resolved_by_end), B.latest_start(cs, B.no_delay)
    assert (a["week"], a["next_fail"], b["week"], b["next_fail"]) == ("2028-W24", "2028-W37", "2028-W11", "2028-W24")
    assert "試した候補" in a["text"] and "間の週は試していない" in a["text"]
    r = B.latest_start([_c("c", "2028-W37", 3, 9)], B.no_delay)
    assert r["week"] == "" and B.NONE_FOUND in r["text"]
    assert not B.resolved_by_end(_c("s", "2028-W11", 0, 0, worse=["COS_Serum:SG_EC"]))   # ほかの製品が悪くなる案は合格にしない


# ── 束の読み方（§6）：照合が通らない案・古い束は、結論に入らない ──
def _bundle():
    """A synthetic bundle: the profit difference is + at 100〜98 %, − below; D1 is the latest start with 0 undelivered."""
    und = {"base": (88, 40), "R88": (0, 0), "D1": (0, 5), "D2": (4, 9), "D3": (9, 9), "D4": (20, 9), "E1": (0, 9), "E2": (0, 9), "E3": (3, 9),
           "E4": (0, 9), "E5": (0, 9), "E6": (0, 9)}
    cs = {}
    for c in D["cases"]:
        u, l = und[c["id"]]
        v = {"profit_diff": 0.0 if not c["step"] else (c["pct"] - 97.5) * 1e6, "others_worse": [],
             "raise_sku": {"undelivered": u, "late": l}, "npv": {r: {"diff": (c["pct"] - 98.5) * 1e6} for r in ("5%", "8%", "12%")}}
        cs[c["key"]] = {"pct": c["pct"], "id": c["id"], "workspace": f"d{c['pct']}", "case": "C01", "problems": [], "values": v,
                        "fingerprint": {"案の入力": "a"}}
    return {"fingerprint": {"元のモデル": "m", "計画のコード": "p"}, "cases": cs}


def _concl(b, now=None, case_now=lambda ws, cid: {"案の入力": "a"}):
    b["invalid"] = B.validity(b, now or {"元のモデル": "m", "計画のコード": "p"}, "x", case_now)
    return B.conclusions(b, D)


def test_conclusions_of_a_good_bundle():
    c = _concl(_bundle())
    assert c["invalid"] == {} and [(i["high"], i["low"]) for i in c["q1"]["profit"]["intervals"]] == [(98, 97)]
    assert [(i["high"], i["low"]) for i in c["q1"]["npv:8%"]["intervals"]] == [(99, 98)]
    e, n = c["q2"]["期末までに解消"], c["q2"]["期中の遅れも 0"]
    assert (e[1]["week"], e[2]["week"], n[1]["week"], n[2]["week"]) == ("2028-W24", "2029-W05", "2028-W11", "")


def test_each_short_raise_has_its_own_crossing():
    b = _bundle()
    for p in range(95, 101):
        b["cases"][f"{p}:E5"]["values"]["profit_diff"] = 1e6
    c = _concl(b)
    assert [(i["high"], i["low"]) for i in c["q1_short"]["E4"]["profit"]["intervals"]] == [(98, 97)]
    assert c["q1_short"]["E5"]["profit"]["state"] == "境目なし" and c["q1"] == _concl(_bundle())["q1"]
    b["cases"]["98:E4"]["problems"] = ["照合 K1〜K4：合わない"]
    c = _concl(b)
    assert c["q1_short"]["E4"]["profit"]["state"] == "判断できない" and c["q1_short"]["E5"]["profit"]["complete"]


def test_a_failed_candidate_does_not_enter():
    b = _bundle()
    b["cases"]["100:D1"]["problems"] = ["照合 K1〜K4：合わない"]
    b["cases"]["98:R88"]["problems"] = ["増分の照合が通らない：A3"]
    c = _concl(b)
    assert set(c["invalid"]) == {"100:D1", "98:R88"} and c["q2"]["期末までに解消"][1]["week"] == "2028-W11"
    assert "100:D1" in c["q2_left_out"] and "2028-W24 から始まる候補は、有効な値が無い" in c["q2"]["期末までに解消"][1]["text"]
    assert c["q1"]["profit"]["state"] == "判断できない" and c["q1"]["profit"]["gaps"] == [98]     # 97 % との間を、補わない
    b = _bundle()                                         # 基準の案が使えなければ、その需要の差も使わない
    b["cases"]["97:base"]["problems"] = ["照合 K1〜K4：合わない"]
    c = _concl(b)
    assert set(c["invalid"]) == {"97:base", "97:R88"} | {f"97:E{i}" for i in range(1, 7)} and c["q1"]["profit"]["gaps"] == [97]


def test_latest_start_by_demand():
    b = _bundle()
    for i in range(1, 7):
        b["cases"][f"96:E{i}"]["values"]["raise_sku"]["undelivered"] = 0          # どの候補でも解消
        b["cases"][f"97:E{i}"]["values"]["raise_sku"]["undelivered"] = 1          # どの候補でも解消しない
    b["cases"]["98:E3"]["problems"] = ["照合 K1〜K4：合わない"]
    q = _concl(b)["q2_demand"]
    assert set(q) == {(p, 2) for p in range(96, 101)}
    assert (q[100, 2]["week"], q[100, 2]["next_fail"], q[100, 2]["all"]) == ("2029-W05", "2029-W10", False)
    assert (q[96, 2]["week"], q[96, 2]["all"]) == ("2029-W10", True) and (q[97, 2]["week"], q[97, 2]["all"]) == ("", False)
    assert q[98, 2]["week"] == "2029-W05" and q[98, 2]["left_out"] == ["2029-W10"] and not q[98, 2]["all"]      # 欠けた候補を「解消」と数えない


def test_funding_breakdown_adds_up_once():
    """期首の差を含めて、合計が累積の資金になる。増産の費用は損益に入っているので、別に引かない。"""
    z = dict.fromkeys(CV.FUNDING_KEYS, 0.0)
    fd = {"week": "2029-W19", "cum_profit": 100.0, "balances": dict(z, inventory=84.0, receivable=316.0, payable=25.0, accrued_expense=7.0),
          "opening": dict(z, inventory=10.0, payable=4.0), "cost": 300.0}
    e = CV.funding_effects(fd)
    assert e["start"] == 6.0 and e["effects"]["inventory"] == -84.0 and e["effects"]["payable"] == 25.0
    assert e["total"] == 100 - 84 - 316 + 25 + 7 + 6


@pytest.mark.parametrize("now", [{"元のモデル": "m2", "計画のコード": "p"}, {"元のモデル": "m", "計画のコード": "p2"},
                                 {"元のモデル": "m", "計画のコード": "p", "資金の前提": "new"}])
def test_an_old_bundle_does_not_enter(now):
    c = _concl(_bundle(), now)
    assert len(c["invalid"]) == len(CS) == 48 and all(w[0].startswith("古い束") for w in c["invalid"].values())
    assert c["q1"]["profit"]["state"] == "判断できない" and c["q2"]["期末までに解消"][1]["week"] == ""


def test_a_changed_or_missing_case_folder_does_not_enter():
    c = _concl(_bundle(), case_now=lambda ws, cid: {"案の入力": "a" if ws.endswith("d100") else "b"})
    assert {k.split(":")[0] for k in c["invalid"]} == {"99", "98", "97", "96", "95"}

    def gone(ws, cid):
        raise FileNotFoundError(ws)
    assert len(_concl(_bundle(), case_now=gone)["invalid"]) == 48


# ── 実物の束 ──
@real
def test_real_bundle_is_complete_and_checked(bundle):
    assert set(bundle["cases"]) == set(CS) and not any(bundle["invalid"].values())
    for k, r in bundle["cases"].items():
        c = CS[k]
        assert all(r["checks"].values()) and {"入力", "K1〜K4", "費用の合計"} <= set(r["checks"]) and len(r["checks"]) >= 6
        assert (r["from"], r["to"], r["step"], r["weeks"]) == (c["from"], c["to"], c["step"], c["weeks"])
        assert r["parent"] == (None if c["id"] == B.BASE else "C01")
        assert r["values"]["cost"] == (D["cost_per_week"].get(c["step"], 0) * c["weeks"])               # B4
        assert r["capacity"]["good_base"] == [10.0] and r["capacity"]["good"] == ([] if not c["step"] else [10.0 + c["step"]])


@real
def test_real_funding_breakdown_of_every_raise(bundle):
    for k, r in bundle["cases"].items():
        v, fd = r["values"], r["values"]["funding"]
        if not CS[k]["step"]:
            assert fd is None and v["funding_increment"] == 0
            continue
        t = CV.funding_effects(fd)["total"]
        assert abs(t - fd["cum_cf"]) <= 1 and abs(max(0.0, -t) - v["funding_increment"]) <= 1 and r["checks"]["必要資金の内訳"], k
        assert v["funding_increment_week"] in ("", fd["week"]) and fd["cost"] == v["cost"] and fd["cost_weeks"] == r["weeks"]


@real
@pytest.mark.skipif(not os.path.exists(os.path.join(TRIAL, "results.csv")), reason="判断の試行の結果が無い")
def test_b1_same_as_the_trial(bundle):
    n = 0
    for t in csv.DictReader(open(os.path.join(TRIAL, "results.csv"), encoding="utf-8-sig")):
        k = {"C01": "base", "C03": "R88"}.get(t["case"])
        if k and f"{t['demand_case']}:{k}" in CS:                # 90% は束に無い
            v = bundle["cases"][f"{t['demand_case']}:{k}"]["values"]
            for p, lots in (x.split("=") for x in t["deliveries"].split()):
                assert sum(x["on_time"] + x["early"] + x["late"] for y, x in v["deliveries"].items() if y.startswith(p)) == int(lots)
            assert abs(v["p0_report"] - float(t["P0"])) <= 0.5
            n += 1
    assert n == 6


@real
def test_b2_a_plan_without_a_raise_has_no_difference(bundle):
    v = bundle["cases"]["100:base"]["values"]
    assert v["p0_diff"] == v["profit_diff"] == v["funding_increment"] == v["delivered_diff"] == 0
    assert all(x["diff"] == 0 for x in v["npv"].values())
