# -*- coding: utf-8 -*-
"""段 D2：比較画面の「需要の仮定」（RequestLetter_DemandPlanning_StepD2_DemandAssumptionTab、設計書 §5 の 1〜13）。

速いテストは、化粧品の写しの案に施策の記録を置き（道具 B）、段 C の道具で比較の 2 つの表を作って、view model を読む
（計画は回さない）。遅いテストは、コックピットで 6 つの案を回して並べ、画面（tkinter）で確かめる。
"""
import json
import os

import pandas as pd
import pytest

from wom.cockpit import cases as C
from wom.cockpit import case_runner as R
from wom.cockpit import compare_view_model as V

import test_demand_measure_log as B
import test_demand_step_c as SC
import test_demand_step_c2 as SC2
from test_cockpit_compare_view_model import _tk_root
from test_cockpit_measure_log import STORE4, _log, _store_changes

COS = B.COS


@pytest.fixture
def ws(tmp_path):
    w = str(tmp_path / "ws")
    C.create_workspace(w, COS, max_age_weeks=52)
    return w


def _case(ws, tmp_path, name, rows, parent="C01"):
    cid = C.copy_case(ws, parent, name)
    C.set_measure_log(ws, cid, _log(tmp_path, name, rows))
    return cid


def _pair(ws, a, b, notices_extra=None):
    """The comparison's two tables (step C tool, as compare_cases makes them) and its record, without planning."""
    from tools import compare_measure_logs as CM
    ma, mb = (os.path.join(C.case_dir(ws, c), "model") for c in (a, b))
    d = V.compare_dir(ws, a, b)
    os.makedirs(d, exist_ok=True)
    res = CM.compare(os.path.join(ma, C.MEASURE_LOG), os.path.join(mb, C.MEASURE_LOG),
                     os.path.join(ma, C.MEASURE_TRACE), os.path.join(mb, C.MEASURE_TRACE), d)
    if notices_extra:
        res["notices"] = list(res["notices"]) + notices_extra
    return {"base_demand_source": "measure_log", "alt_demand_source": "measure_log",
            "measure_log_compare": {"files": list(R.MEASURE_COMPARE_FILES), **res},
            "measure_log_compare_skipped": None}


def _sv(ws, cid):
    dm = pd.read_csv(os.path.join(C.case_dir(ws, cid), "model", "demand_forecast.csv"), dtype=str)
    return {"keys": list(dict.fromkeys(zip(dm["sku_id"], dm["region"])))}


@pytest.fixture
def store(ws, tmp_path):
    """A (16 rows) and B (the 4 store rows start W27, v2)."""
    a = _case(ws, tmp_path, "A", B.cosmetics_log_rows())
    b = C.copy_case(ws, a, "B")
    C.set_measure_values(ws, b, _store_changes())
    rec = _pair(ws, a, b)
    return a, b, rec, V.demand_assumption_view(ws, a, b, rec, _sv(ws, a))


# ── 1・2・3：設例（直営店 W14 → W27） ───────────────────────────────────────────────────────────────────
def test_store_example_rows_and_numbers_match_the_csv(ws, store):
    a, b, rec, av = store
    assert av["available"] and not av["error"] and av["link"]["ok"]
    rows = V.log_diff_rows(av)
    assert len(rows) == 8 and all(r["change"] == "changed" for r in rows)
    gray = [r for r in rows if r["gray"]]
    assert len(gray) == 4 and {r["column"] for r in gray} == {"version"}
    assert {r["effect"] for r in gray} == {V.NO_QTY_EFFECT}
    assert {r["effect"] for r in rows if not r["gray"]} == {"あり"}
    allr = V.log_diff_rows(av, show_same=True)
    assert len(allr) == 20 and sum(r["effect"] == "変えていない" for r in allr) == 12
    d = V.compare_dir(ws, a, b)
    csv = pd.read_csv(os.path.join(d, "demand_attribution.csv"), dtype=str, keep_default_na=False)
    got = av["attribution"].astype(str)
    assert got[V.ATTR_COLS].values.tolist() == csv[V.ATTR_COLS].values.tolist()       # 2: the same rows and values
    assert len(got) == 52 and av["totals"] == {"base": 4056, "alt": 3965, "diff": -91}
    ld = pd.read_csv(os.path.join(d, "measure_log_diff.csv"), dtype=str, keep_default_na=False)
    assert [r["measure_id"] for r in allr] == ld["measure_id"].tolist()
    # 3: every demand difference has its causes; all are store rows, with the version change and the evidence
    for r in av["attribution"].itertuples():
        cr = V.cause_rows(av, r.sku_id, r.region, r.week)
        assert cr["found"] and cr["message"] == r.cause_note
        assert {x["measure_id"] for x in cr["rows"]} <= set(STORE4) and cr["rows"]
        for x in cr["rows"]:
            assert x["role"] == "原因" and x["evidence_class"] == "assumption" and x["measure"].endswith("@v1 → v2")
            assert x["start_week"] == "2027-W14 → 2027-W27" and x["basis_note"]
    cr = V.cause_rows(av, "COS_Serum", "SG_Store", "2027-W14")
    assert [x["measure_id"] for x in cr["rows"]] == ["M01_LAUNCH", "M01_RAMP"]
    assert [x["kind"] for x in cr["rows"]] == ["channel_launch", "launch_ramp"]
    assert V.cause_rows(av, "COS_Serum", "SG_EC", "2027-W14") == {"found": False, "message": V.SAME_DEMAND,
                                                                  "row": None, "rows": []}
    # 6: the band (all 4 causes are assumptions)
    assert V.ASSUMPTION_BAND in av["band"] and "原因の行 4 行のうち、根拠が仮定（assumption）の行 4 行" in av["band"]


def test_filters_by_sku_and_market(store):
    av = store[3]
    assert len(V.attribution_rows(av, "COS_Serum")) + len(V.attribution_rows(av, "COS_Cream")) == 52
    assert V.attribution_rows(av, "COS_Serum", "SG_Store")["diff"].sum() == -52
    assert V.attribution_rows(av, region="SG_EC").empty


# ── 5：販促と channel_shift ───────────────────────────────────────────────────────────────────────────
def test_shift_promo_causes_name_the_store_promotion(ws, tmp_path):
    s = _case(ws, tmp_path, "S", B.cosmetics_log_rows() + [SC.shift_row()])
    sp = _case(ws, tmp_path, "SP", B.cosmetics_log_rows() + [SC.shift_row()] + SC2.store_promo(), parent=s)
    av = V.demand_assumption_view(ws, s, sp, _pair(ws, s, sp), _sv(ws, s))
    assert av["totals"] == {"base": 3783, "alt": 3787, "diff": 4}
    for w in ("2027-W30", "2027-W31", "2027-W32", "2027-W33"):
        cr = V.cause_rows(av, "COS_Serum", "SG_EC", w)
        assert cr["found"] and int(cr["row"]["diff"]) == -1
        causes = [x for x in cr["rows"] if x["role"] == "原因"]
        assert [x["measure_id"] for x in causes] == ["P02"]
        p = causes[0]
        assert (p["kind"], p["region"], p["in_base"], p["in_alt"]) == ("promo_uplift", "SG_Store", False, True)
        assert p["start_week"] == "— → 2027-W30" and p["param_1"] == "— → 1.5"
        dep = [x for x in cr["rows"] if x["role"] != "原因"]
        assert [x["measure_id"] for x in dep] == ["S01"] and dep[0]["kind"] == "channel_shift"
        assert V.cause_rows(av, "COS_Serum", "SG_Store", w)["rows"][0]["measure_id"] == "P02"
    assert V.ASSUMPTION_BAND in av["band"]


# ── 6：説明だけを変えた行は灰色、原因に出ない ───────────────────────────────────────────────────────────────
def test_a_description_only_change_is_gray_and_never_a_cause(ws, tmp_path, store):
    a, b = store[0], store[1]
    rows = pd.read_csv(os.path.join(C.case_dir(ws, b), "model", C.MEASURE_LOG), dtype=str,
                       keep_default_na=False).to_dict("records")
    for r in rows:
        if r["measure_id"] == "M02_LAUNCH":
            r.update(basis_note="説明だけ変えた", version="v2")
    c = C.copy_case(ws, b, "B 説明")
    C.set_measure_log(ws, c, _log(tmp_path, "bnote", rows))
    av = V.demand_assumption_view(ws, a, c, _pair(ws, a, c), _sv(ws, a))
    m2 = [r for r in V.log_diff_rows(av) if r["measure_id"] == "M02_LAUNCH"]
    assert m2 and all(r["gray"] and r["effect"] == V.NO_QTY_EFFECT for r in m2)
    assert {r["column"] for r in m2} == {"basis_note", "version"}
    assert "M02_LAUNCH" not in ";".join(av["attribution"]["cause_rows"])
    assert av["totals"]["diff"] == -91
    # only the description changed (no demand difference): rows shown gray, no demand rows, no band
    av = V.demand_assumption_view(ws, b, c, _pair(ws, b, c), _sv(ws, b))
    assert av["available"] and av["attribution"].empty and av["band"] == ""
    assert {r["gray"] for r in V.log_diff_rows(av)} == {True}


# ── 7：結果と需要の始まりの週 ──────────────────────────────────────────────────────────────────────────
def _dw(d, supply, money):
    pd.DataFrame([{"measure": "supply_by_request_week", "which": "first", "week": supply, "abs_diff": 1},
                  {"measure": "profit_r2_by_week", "which": "first", "week": money, "abs_diff": 1}]).to_csv(
        os.path.join(d, "diff_weeks.csv"), index=False)


def _neutral(note):
    """H5 (2026-12-12): the caution does not speak as if it were about one particular case; the store example
    may appear only as an example that was checked. It does not assert lead time as the reason."""
    for w in ("この設例", "開店週で確認", "開店週）では", "段 C の報告", "リードタイムのため"):
        assert w not in note, w
    assert "考えられます" in note and "確認した例" in note


def test_the_same_neutral_caution_for_the_promotion_pair(ws, tmp_path):
    """H5: C04 → C05 (promotion and channel_shift; money from W25, demand from W30) gets the same text."""
    s = _case(ws, tmp_path, "S", B.cosmetics_log_rows() + [SC.shift_row()])
    sp = _case(ws, tmp_path, "SP", B.cosmetics_log_rows() + [SC.shift_row()] + SC2.store_promo(), parent=s)
    av = V.demand_assumption_view(ws, s, sp, _pair(ws, s, sp), _sv(ws, s))
    d = V.compare_dir(ws, s, sp)
    _dw(d, "2027-W30", "2027-W25")
    st = V.start_weeks(d, av["attribution"])
    assert (st["demand"], st["money"], st["early"]) == ("2027-W30", "2027-W25", True)
    assert st["note"] == V.EARLY_RESULT_NOTE
    _neutral(st["note"])
    _dw(d, "2027-W30", "2027-W30")
    assert not V.start_weeks(d, av["attribution"])["early"]


def test_start_weeks_caution_only_when_a_result_is_earlier(ws, store):
    a, b, _rec, av = store
    d = V.compare_dir(ws, a, b)
    at = av["attribution"]
    _dw(d, "2027-W14", "2027-W09")
    st = V.start_weeks(d, at)
    assert (st["demand"], st["supply"], st["money"], st["early"]) == ("2027-W14", "2027-W14", "2027-W09", True)
    assert st["note"] == V.EARLY_RESULT_NOTE and "リードタイム" not in st["note"]
    _neutral(st["note"])
    _dw(d, "2027-W14", "2027-W14")
    st = V.start_weeks(d, at)
    assert not st["early"] and st["note"] == ""
    _dw(d, "2027-W20", "2027-W15")
    assert not V.start_weeks(d, at)["early"]
    os.remove(os.path.join(d, "diff_weeks.csv"))
    st = V.start_weeks(d, at)
    assert not st["early"] and "diff_weeks.csv が無い" in st["text"]


# ── 8：表示しない場合・止める不整合 ─────────────────────────────────────────────────────────────────────
def test_reasons_when_the_tables_are_not_made(ws, store):
    a, b = store[0], store[1]
    skipped = "施策の記録の比較（…）は出さない：両方の案が施策の記録を持つときだけ出す（基準 C01：…）"
    av = V.demand_assumption_view(ws, a, b, {"measure_log_compare": None, "measure_log_compare_skipped": skipped})
    assert not av["available"] and av["reason"] == skipped and not av["error"]
    av = V.demand_assumption_view(ws, a, b, {"state": "済み"})              # a comparison made before 段 D1
    assert not av["available"] and av["reason"] == V.OLD_COMPARE


def _broken(ws, a, b, rec, change):
    d = V.compare_dir(ws, a, b)
    p = os.path.join(d, "demand_attribution.csv")
    at = pd.read_csv(p, dtype=str, keep_default_na=False)
    change(at, p)
    return V.demand_assumption_view(ws, a, b, rec)


@pytest.mark.parametrize("change, msg", [
    (lambda at, p: at.drop(columns=["cause_rows"]).to_csv(p, index=False), "列がありません：cause_rows"),
    (lambda at, p: at.assign(week=[""] + list(at["week"][1:])).to_csv(p, index=False), "week が空の行"),
    (lambda at, p: at.assign(cause_rows="").to_csv(p, index=False), "原因（cause_rows）の無い差の行"),
    (lambda at, p: at.assign(diff="0").to_csv(p, index=False), "qty_b − qty_a と合わない"),
    (lambda at, p: at.iloc[1:].to_csv(p, index=False), "compare.json の -91 と合いません"),
    (lambda at, p: os.remove(p), "ファイルがありません：demand_attribution.csv"),
])
def test_a_broken_output_is_an_error_not_an_empty_table(ws, store, change, msg):
    a, b, rec, _av = store
    av = _broken(ws, a, b, rec, change)
    assert not av["available"] and msg in av["error"]


def test_names_that_do_not_link_disable_the_jump(ws, store):
    a, b, rec, _av = store
    sv = {"keys": [k for k in _sv(ws, a)["keys"] if k[1] != "SG_Store"]}
    av = V.demand_assumption_view(ws, a, b, rec, sv)
    assert av["available"] and not av["link"]["ok"] and "COS_Serum:SG_Store" in av["link"]["reason"]


# ── 13：注意の引き継ぎ ──────────────────────────────────────────────────────────────────────────────────
def _rebound_end_rows():
    return [SC2.P("PE", "2029-W51", "2029-W52", 1.5), SC2.R("RE", "2030-W01", 2, 0.2)]


def test_the_rebound_outside_the_period_notice_is_kept(ws, tmp_path):
    a = _case(ws, tmp_path, "A", B.cosmetics_log_rows())
    n = _case(ws, tmp_path, "N", B.cosmetics_log_rows() + _rebound_end_rows(), parent=a)
    rec = _pair(ws, a, n)
    assert rec["measure_log_compare"]["notices"]
    av = V.demand_assumption_view(ws, a, n, rec, _sv(ws, a))
    assert av["notices"] == rec["measure_log_compare"]["notices"] and "RE（案 B）" in av["notices"][0]


# ── 遅い：コックピットで回して並べ、画面で確かめる（1〜8・12・13） ───────────────────────────────────────────
def _tags(tv):
    return [tv.item(i, "tags") for i in tv.get_children()]


def test_screen_end_to_end(tmp_path):
    w = str(tmp_path / "ws")
    C.create_workspace(w, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    a = _case(w, tmp_path, "A 記録", B.cosmetics_log_rows())
    b = C.copy_case(w, a, "B 直営店 W27")
    C.set_measure_values(w, b, _store_changes())
    s = _case(w, tmp_path, "S 移動", B.cosmetics_log_rows() + [SC.shift_row()], parent=a)
    sp = _case(w, tmp_path, "S＋販促", B.cosmetics_log_rows() + [SC.shift_row()] + SC2.store_promo(), parent=s)
    n = _case(w, tmp_path, "N 期末の販促", B.cosmetics_log_rows() + _rebound_end_rows(), parent=a)
    for c in ("C01", a, b, s, sp, n):
        assert R.run_case(w, c)["state"] == C.ST_DONE, c
    for x, y in (("C01", a), (a, b), (s, sp), (a, n)):
        R.compare_cases(w, x, y)
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, w, a, b)
        root.update()
        t = scr.displayed_tables()
        # 1・2: the log difference (8 rows, the 4 version rows gray) and the 52 demand rows, as in the CSV
        lg = t["assume_log"]
        assert len(lg) == 8 and sorted(lg["列"]) == ["start_week"] * 4 + ["version"] * 4
        tags = _tags(scr.assume_log)
        assert [("gray",) == tg for tg in tags] == list(lg["列"] == "version")
        assert set(lg.loc[lg["列"] == "version", "数量への影響"]) == {V.NO_QTY_EFFECT}
        scr.assume_show_same.set(True)
        scr._draw_assume_log()
        assert len(scr.displayed_tables()["assume_log"]) == 20
        dm = t["assume_demand"]
        csv = pd.read_csv(os.path.join(w, "compare", f"{a}__{b}", "demand_attribution.csv"), dtype=str,
                          keep_default_na=False)
        assert len(dm) == 52
        assert [(r["週"], int(r["基準"]), int(r["相手"]), int(r["差"]), r["原因の行"]) for _i, r in dm.iterrows()] == \
            [(r.week, int(r.qty_a), int(r.qty_b), int(r.diff), r.cause_rows) for r in csv.itertuples()]
        txt = dict(zip(t["assume_text"]["part"], t["assume_text"]["text"]))
        assert "基準 4,056 → 相手 3,965（-91）" in txt["total"] and V.ASSUMPTION_BAND in txt["band"]
        # 7: the result (P0 from W09) is earlier than the demand (W14)
        assert "金額（P0、計上週）2027-W09" in txt["start"] and "需要の差の始まり：2027-W14" in txt["start"]
        assert V.EARLY_RESULT_NOTE in txt["early"]
        _neutral(txt["early"])
        # 4: the representative operation from the supply table
        scr.select_supply_key("COS_Serum", "SG_Store")
        assert scr.jump_week.get() == "2027-W14" and str(scr.jump_button.cget("state")) == "normal"
        cr = scr.do_show_demand()
        root.update()
        assert scr.nb.index(scr.nb.select()) == 4
        assert scr.assume_demand.selection() == ("COS_Serum|SG_Store|2027-W14",)
        cz = scr.displayed_tables()["assume_cause"]
        assert list(cz["施策@版"]) == ["M01_LAUNCH@v1 → v2", "M01_RAMP@v1 → v2"]
        assert set(cz["根拠の種類"]) == {"assumption"} and cr["found"]
        scr.select_supply_key("COS_Serum", "SG_EC", "2027-W14")
        assert scr.do_show_demand()["message"] == V.SAME_DEMAND
        assert V.SAME_DEMAND in scr.displayed_tables()["assume_text"].set_index("part").loc["cause", "text"]
        # 12: ② shows the demand source note for a measure log case, not an empty heading
        scr.select(b)
        lines = scr.displayed_tables()["inputs"]["line"].tolist()
        i = lines.index("■ 投入の表（需要の仮説）")
        assert lines[i + 1].strip() == V.DEMAND_SOURCE_NOTE[C.SRC_MEASURE_LOG]
        scr.select("C01")
        lines = scr.displayed_tables()["inputs"]["line"].tolist()
        assert V.DEMAND_SOURCE_NOTE[C.SRC_MEASURE_LOG] not in "\n".join(lines)
        # 5: shift + store promotion
        scr.base, scr.alt = s, sp
        scr._fill_case_table()
        scr._show_comparison()
        root.update()
        txt = dict(zip(scr.displayed_tables()["assume_text"]["part"], scr.displayed_tables()["assume_text"]["text"]))
        assert "金額（P0、計上週）2027-W25" in txt["start"] and "需要の差の始まり：2027-W30" in txt["start"]
        assert V.EARLY_RESULT_NOTE in txt["early"]                     # H5: the same text as for the store pair
        scr.select_supply_key("COS_Serum", "SG_EC", "2027-W30")
        cz = (scr.do_show_demand(), scr.displayed_tables()["assume_cause"])[1]
        assert list(cz["関係"]) == ["原因", V.DEPENDENCY]
        assert list(cz["施策@版"]) == ["P02@— → v1", "S01@v1"] and cz.iloc[0]["販路"] == "SG_Store"
        # 8: one side without a measure log: the reason, no tables, the jump is disabled
        scr.base, scr.alt = "C01", a
        scr._fill_case_table()
        scr._show_comparison()
        root.update()
        t = scr.displayed_tables()
        reason = dict(zip(t["assume_text"]["part"], t["assume_text"]["text"]))["reason"]
        assert "両方の案が施策の記録を持つときだけ出す" in reason
        assert t["assume_log"].empty and t["assume_demand"].empty
        scr.select_supply_key("COS_Serum", "SG_Store")
        assert str(scr.jump_button.cget("state")) == "disabled"
        # 13: the notice of a rebound outside the period, in the tab and in ④
        scr.base, scr.alt = a, n
        scr._fill_case_table()
        scr._show_comparison()
        root.update()
        t = scr.displayed_tables()
        assert "計画の期間外" in dict(zip(t["assume_text"]["part"], t["assume_text"]["text"]))["notices"]
        assert any("施策の記録の比較の注意" in x and "RE（案 B）" in x for x in t["notes"]["note"])
    finally:
        root.destroy()
