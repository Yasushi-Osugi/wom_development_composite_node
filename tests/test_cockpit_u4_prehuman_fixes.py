# -*- coding: utf-8 -*-
"""U4 の人の試行の前の直し（RequestLetter_U4_PreHumanFixes）。

1：M01 の定常の週販の小数（P1）と、整数の案の出力が変わらないこと（P2）。M02 の 2.625 lot は変わらない（P3）。
2：入力の誤りを、製品×販路と欄の名前で出す（P4）。
3：対象外の組を、一度に複製元のまま引き継ぐ（P5）。
4：表示の直し（P6。文字列のテスト。見た目は実機で確かめる）。
"""
import json
import os

import pytest

from tools import gen_demand_from_measure_log as ML
from wom.cockpit import case_actions as A
from wom.cockpit import case_runner as R
from wom.cockpit import cases as C
from wom.cockpit import compare_view_model as V
from wom.cockpit import method_guide as G

import test_demand_measure_log as B
from test_cockpit_compare_view_model import _tk_root
from test_cockpit_m01_initial_case import METHOD, _demand, _make, example_rows
from test_cockpit_m02_initial_case import STORE, m02_example_rows
from test_cockpit_method_guide import ans

STORE_PK = "COS_Serum:SG_Store"
FRAC = "4.2917"


@pytest.fixture
def ws(tmp_path):
    w = str(tmp_path / "ws")
    C.create_workspace(w, B.COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    return w


def _trace(ws, cid):
    return json.load(open(os.path.join(C.case_dir(ws, cid), "model", C.MEASURE_TRACE), encoding="utf-8"))


def _ctx(ws, cid):
    return {"ws": {"dir": ws}, "cid": cid, "model": os.path.join(C.case_dir(ws, cid), "model")}


@pytest.fixture
def a(ws):
    """the M01 case made on the screen (the parent of the next one)"""
    return _make(ws)[0]


@pytest.fixture
def screen(ws, a):
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    from wom.cockpit.compare_screen import CompareScreen
    try:
        scr = CompareScreen(root, ws)
        root.update()
        yield scr
        scr.destroy()
    finally:
        root.destroy()


# ── 1：小数（P1〜P3） ────────────────────────────────────────────────────────────────────────────
def test_p1_fractional_steady_lots(ws):
    a, pv = _make(ws, rows=example_rows({STORE: {"steady": FRAC}}))
    assert f"丸め前 {FRAC} lot／週（定常週の丸め後 4 lot）" in pv.message
    assert "相対差 6.8%" in pv.message and V.ROUNDING_LARGE not in pv.message             # 0.2917 / 4.2917 < 10 %
    _f, log, _p = C.read_measure_log(ws, a)
    assert [r["param_1"] for r in log if r["measure_id"] == f"LAUNCH:{STORE_PK}"] == [FRAC]      # as typed
    t = _trace(ws, a)
    assert list(t["steady_base"]) == [STORE_PK]
    weeks = [w for w in t["trace"][STORE_PK] if "pre_round" in w]
    assert {(w["pre_round"], w["rounded"]) for w in weeks} == {("2.14585", 2), ("4.2917", 4)}    # ramp first, then one rounding
    gap = 13 * (2 - 2.14585) + (len(weeks) - 13) * (4 - 4.2917)
    assert float(t["steady_base"][STORE_PK]["rounding"]["cumulative_gap"]) == pytest.approx(gap)
    d = V.case_inputs(ws, a)
    lines = "\n".join(V.demand_method_lines(d["demand_method"], d["method_base"], d["steady_base"]))
    assert f"丸め前 {FRAC} lot" in lines and "累計 -" in lines
    R._stage_demand_measure(_ctx(ws, a))                 # the run's own check passes


def test_p1_large_gap_is_shown_as_for_m02(ws):
    base, _ = _make(ws)
    a, pv = _make(ws, parent=base, name="小数", rows=example_rows({STORE: {"steady": "2.5"}}))
    assert f"⚠ {V.ROUNDING_LARGE}：{STORE_PK}。{V.ROUNDING_HOLD}" in pv.message
    assert any(V.ROUNDING_HOLD in n and STORE_PK in n for n in V.method_notes(ws, base, a))
    # the same lots by M02 (500 visits x 0.2 x 0.5 x 1.2 / 24 = 2.5): the same demand
    over = {STORE: {"visits_per_week": "500"}}
    m, _ = _make(ws, parent=base, name="M02", rows=m02_example_rows(only={STORE}, over=over))
    assert _demand(ws, m) == _demand(ws, a)


def test_run_stage_checks_the_rounding_record(ws):
    a, _ = _make(ws, rows=example_rows({STORE: {"steady": FRAC}}))
    t = _trace(ws, a)
    t["steady_base"][STORE_PK]["rounding"]["cumulative_gap"] = "0"
    p = os.path.join(C.case_dir(ws, a), "model", C.MEASURE_TRACE)
    json.dump(t, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    with pytest.raises(R.StageStop) as e:
        R._stage_demand_measure(_ctx(ws, a))
    assert "steady_base" in str(e.value) and C.MEASURE_LOG in str(e.value)


def test_p2_integer_case_has_no_new_records(ws):
    a, pv = _make(ws)
    t = _trace(ws, a)
    assert "steady_base" not in t and "rounding_gap_warn" not in t
    assert not any("pre_round" in w for ws_ in t["trace"].values() for w in ws_)
    assert "丸め" not in pv.message and V.case_inputs(ws, a)["steady_base"] is None
    assert V.method_notes(ws, "C01", a) == []
    b, _ = _make(ws, name="4.0", rows=example_rows({STORE: {"steady": "4.0"}}))                  # an integer written 4.0
    assert "steady_base" not in _trace(ws, b) and _demand(ws, b) == _demand(ws, a)


def test_p3_m02_rounding_unchanged(ws):
    over = {STORE: {"visits_per_week": "700", "trial_rate": "0.25", "purchase_rate_after_trial": "0.3"}}
    _a, pv = _make(ws, rows=m02_example_rows(only={STORE}, over=over))
    assert "63 個／週 ÷ cpu_size 24 ＝ 丸め前 2.625 lot／週（定常週の丸め後 3 lot）" in pv.message
    assert "累計 +44.6875 lot" in pv.message and "相対差 14.3%" in pv.message


def test_steady_level_may_be_fractional():
    assert ML._num("x", "param_1", "2.5", integer="steady_level" not in ML.STEADY_KINDS) == ML.Decimal("2.5")


# ── 2：入力の誤り（P4・C1-1） ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("col, value, label, detail", [
    ("steady", "-1", "定常の週販", "param_1"), ("steady", "四", "定常の週販", "param_1"),
    ("steady", "NaN", "定常の週販", "param_1"), ("ramp_weeks", "2.5", "立ち上がり週数", "param_1"),
    ("ramp_ratio", "半分", "立ち上がり係数", "param_2"), ("launch_week", "2027-W60", "開店週", "start_week")])
def test_p4_errors_name_the_pair_and_the_field(ws, col, value, label, detail):
    r = A.preview_m01(ws, "C01", "A", example_rows({STORE: {col: value}}), METHOD)
    assert not r.ok and f"{STORE_PK} の{label}：" in r.message
    assert "行目" not in r.message and r.message.index(label) < r.message.index(detail)           # the CSV's name goes behind
    assert "（詳細：" in r.message


def test_p4_m02_errors_name_the_field(ws):
    r = A.preview_m01(ws, "C01", "A", m02_example_rows(only={STORE}, over={STORE: {"trial_rate": "25"}}), METHOD)
    assert not r.ok and f"{STORE_PK} の試用実施率：" in r.message and "25% は 0.25" in r.message


# ── 3：複製元のまま引き継ぐ（P5・C1-5・R4） ───────────────────────────────────────────────────────────
def _guide_store(ws, parent):
    g = A.guide_start(ws, parent).data["guide"]
    g["answers"][STORE_PK] = ans("assumed", "none", "not_target")                    # the only pair considered
    return g


def _fill_record(h, name):
    h["name"].insert(0, name)
    for k, w in h["method"].items():
        w.insert(0, METHOD[k])
    h["invalidate"]()


def test_p5_carry_over_seven_pairs(ws, a, screen):
    scr = screen
    h = scr.apply_guide(_guide_store(ws, a))
    scr._dlg_carry(h)
    ch = scr._carry_dialog
    picked = [k for k, v in ch["vars"].items() if v.get()]
    assert len(picked) == 7 and STORE not in picked                                   # the unanswered pairs are checked first
    assert ch["ok"]().ok
    h["cells"][STORE]["steady"].delete(0, "end")
    h["cells"][STORE]["steady"].insert(0, FRAC)
    h["method_vars"][STORE].set("M01")
    h["choice"]()
    _fill_record(h, "引き継ぎ")
    assert h["readiness"]["missing"] == [] and h["readiness"]["records"] == [], h["readiness"]
    pv = h["preview_fn"]()
    assert pv.ok, pv.message
    assert h["save_fn"]().ok
    dm = C.demand_method(ws, scr.selected)
    devs = dm["selection"]["deviations"]
    assert len(devs) == 7 and {d["reason"] for d in devs} == {G.TEXT["carry_reason"]}
    assert {b["method"] if "method" in b else "M01" for b in dm["basis"]} == {"M01"}
    lines = "\n".join(V.demand_method_lines(dm))
    assert "複製元のまま引き継ぐ" in lines and "案内と違う選択" not in lines
    # the carried pairs' demand is the parent's
    fa, fb = _trace(ws, a)["trace"], _trace(ws, scr.selected)["trace"]
    assert all(fa[G.pair_key(k)] == fb[G.pair_key(k)] for k in picked) and fa[STORE_PK] != fb[STORE_PK]


def test_p5_reason_can_be_rewritten_and_a_changed_pair_is_not_carried(ws, a, screen):
    h = screen.apply_guide(_guide_store(ws, a))
    ks = [k for k in h["cells"] if k != STORE]
    assert screen.carry_pairs(h, ks).ok
    rec = h["guide"]["records"][f"carry:{G.pair_key(ks[0])}"]
    rec["reason"] = "自分の言葉"
    assert screen.carry_pairs(h, ks).ok and rec["reason"] == "自分の言葉"                   # a written reason stays
    h["cells"][ks[1]]["steady"].insert("end", "9")
    h["invalidate"]()
    pk = G.pair_key(ks[1])
    kinds = {d["pair"]: d["kind"] for d in h["guide_view"]["deviations"]}
    assert kinds[pk] == "method" and kinds[G.pair_key(ks[0])] == "carry"
    assert any(s.startswith(f"{pk}：案内に答えていない組") for s in h["readiness"]["records"])


def test_p5_stops(ws, a, screen):
    h = screen.apply_guide(_guide_store(ws, "C01"))                                     # the parent has no record
    r = screen.carry_pairs(h, [STORE])
    assert not r.ok and "記録がありません" in r.message
    p = os.path.join(C.case_dir(ws, a), "model", C.MEASURE_LOG)
    line = f"S1,v1,place,steady_level,{STORE[0]},{STORE[1]},2028-W01,,9,,assumption,x\n"
    cols = open(p, encoding="utf-8").readline().strip().split(",")
    row = dict(zip(["measure_id", "version", "p_type", "measure_kind", "sku_id", "region", "start_week", "end_week",
                    "param_1", "param_2", "evidence_class", "basis_note"], line.strip().split(",")))
    open(p, "a", encoding="utf-8", newline="").write(",".join(row.get(c, "") for c in cols) + "\n")
    assert C.carry_blocked(ws, a) == {STORE: ["S1"]}


# ── 4：表示（P6） ───────────────────────────────────────────────────────────────────────────────
def test_c1_6_unanswered_is_not_a_difference(ws):
    a, _pv = _make(ws)
    g = _guide_store(ws, a)
    rows = [{**r, "method": "M01"} for r in example_rows()]
    g["records"] = {f"method:{G.pair_key(k)}": {"reason": "前の案と同じ考え"} for k in
                    [(r["sku_id"], r["region"]) for r in rows]}
    pv = A.preview_m01(ws, a, "B", rows, METHOD, g)
    assert pv.ok, pv.message
    sv = A.save_m01(ws, a, "B", rows, METHOD, pv.data["token"], g)
    lines = "\n".join(V.demand_method_lines(C.demand_method(ws, sv.data["id"])))
    assert lines.count("案内に答えていない組") == 7 and "案内と違う選択" not in lines


def test_c1_7_8_11_wording():
    assert G.TEXT["reason_or_confirm"] == "理由（空欄なら下のチェックが要る）"
    for k, ja in (("primary", "一次"), ("party", "当事者"), ("vendor", "業者"), ("secondary", "二次"), ("assumption", "仮定")):
        assert f"{k}：{ja}＝" in A.EVIDENCE_NOTE
    assert set(C.EVIDENCE_LABELS) == set(A.m01_evidence_choices())
    assert "期間中ずっと同じ割合" in A.M01_RAMP_NOTE


def test_c1_11_the_ramp_note_is_the_real_behaviour(ws):
    a, _pv = _make(ws)
    q = [w["qty"] for w in _trace(ws, a)["trace"][STORE_PK]] if "qty" in _trace(ws, a)["trace"][STORE_PK][0] else None
    if q is None:
        import csv
        q = [int(float(r["quantity"])) for r in csv.DictReader(open(os.path.join(C.case_dir(ws, a), "model", C.DEMAND),
             encoding="utf-8")) if (r["sku_id"], r["region"]) == STORE]
    i = next(n for n, v in enumerate(q) if v)
    assert q[i:i + 13] == [2] * 13 and q[i + 13] == 4                                    # 13 weeks at half, then the steady 4


def test_c1_9_10_the_list_before_the_confirmation(ws, a, screen):
    screen._dlg_m01(a)
    h = screen._m01_dialog
    m = h["readiness"]["missing"]
    assert m[0] == "新しい案の名前" and len([x for x in m if x.startswith("事業の記録の")]) == 3
    long = "とても長い根拠の一言" * 8
    h["cells"][STORE]["note"].delete(0, "end")
    h["cells"][STORE]["note"].insert(0, long)
    h["cells"][STORE]["steady"].delete(0, "end")
    h["cells"][STORE]["steady"].insert(0, "-3")
    h["invalidate"]()
    text = h["ready_text"].get("1.0", "end")
    assert long in text and f"⚠ {STORE_PK} の定常の週販：" in text
    assert list(h["marks"]) == [(STORE, "steady")]                                       # the field itself is marked
    h["cells"][STORE]["steady"].delete(0, "end")
    h["invalidate"]()
    assert h["marks"] == {} and f"{STORE_PK} の定常の週販" in h["readiness"]["missing"]
    _fill_record(h, "名前")
    h["cells"][STORE]["steady"].insert(0, FRAC)
    h["invalidate"]()
    assert h["readiness"]["missing"] == [] and h["count_label"].cget("text") == "未入力・直す欄なし"
    shown = h["cells"][STORE]["evidence_class"].get()
    assert shown == "assumption：仮定"
    assert next(r for r in h["rows"]() if (r["sku_id"], r["region"]) == STORE)["evidence_class"] == "assumption"


def test_typing_marks_the_field(ws, a, screen):
    """the mark follows the typing itself (a key event), not only the confirmation"""
    screen._dlg_m01(a)
    h = screen._m01_dialog
    w = h["cells"][STORE]["steady"]
    w.delete(0, "end")
    w.insert(0, "x")
    w.focus_force()
    screen.update()
    w.event_generate("<KeyRelease>", keysym="x")
    screen.update()
    assert (STORE, "steady") in h["marks"]


def test_c1_13_red_rows_are_explained(screen):
    assert "赤い字の行：状態が「済み」でない案" in screen.red_note.cget("text")


def test_r7_and_c1_14_the_guide(ws, a, screen):
    screen._dlg_guide(a)
    gh = screen._guide_dialog
    legend = gh["route_legend"].get("1.0", "end")
    assert all(lab in legend for _c, lab in G.ROUTES)
    c = gh["cells"][STORE_PK]
    assert c["steady"].cget("values")[0] == G.UNANSWERED and c["route"].cget("values")[0] == G.UNANSWERED
    c["steady"].set(G.STATE_LABELS["assumed"])
    c["route"].set(G.ROUTE_LABELS["trial_route_only"])
    r = gh["judge"]()[STORE_PK]
    assert r["candidates"] and any(G.ROUTE_LABELS["trial_route_only"] in s for s in G.result_lines(STORE_PK, r))
    c["steady"].set(G.UNANSWERED)
    c["route"].set(G.UNANSWERED)
    r = gh["judge"]()[STORE_PK]
    assert r["candidates"] == [] and all(x["status"] == "unanswered" for x in r["methods"].values())
