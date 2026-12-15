# -*- coding: utf-8 -*-
"""段 D5：販促 1 件に追加費用 1 費目を結び、控除後の利益で比べる
（RequestLetter_DemandPlanning_StepD5_PromoCost §3 の 1〜13）。

速いテストは、化粧品の写しの作業に施策の記録の案（C02 相当＝販路の移動）を置き、cases・case_actions・画面のダイアログ・
比較の見せ方の関数を呼ぶ（計画は回さない。比較の表は手で作る）。遅いテストは、画面のメソッドだけで、複製 → 費用つきで
販促を加える → 実行 → 並べる（例 D の数字）→ 外す → 実行 → 並べる（例 E：控除後の差 0）を通す。
"""
import hashlib
import json
import os

import pandas as pd
import pytest

from wom.cockpit import case_actions as A
from wom.cockpit import case_runner as R
from wom.cockpit import cases as C
from wom.cockpit import compare_view_model as V

import test_demand_measure_log as B
import test_demand_step_c as SC
from test_cockpit_compare_view_model import _tk_root
from test_cockpit_measure_log import _log

COS = B.COS
PROMO = {"start_week": "2027-W30", "end_week": "2027-W33", "ratio": "1.5"}
SGD200 = {"mode": "amount", "weekly_amount": "200", "currency": "SGD"}
ITEM30 = "promo_add:COS_Serum:SG_Store:2027-W30"
ITEM31 = "promo_add:COS_Serum:SG_Store:2027-W31"


@pytest.fixture
def ws(tmp_path):
    w = str(tmp_path / "ws")
    C.create_workspace(w, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    return w


@pytest.fixture
def s(ws, tmp_path):
    """The channel-shift case (C04 of the D1 example): no promotion, no cost premises."""
    cid = C.copy_case(ws, "C01", "S 移動")
    C.set_measure_log(ws, cid, _log(tmp_path, "S 移動", B.cosmetics_log_rows() + [SC.shift_row()]))
    return cid


def _hashes(ws, cid):
    d = C.case_dir(ws, cid)
    out = {}
    for root, _ds, fs in os.walk(d):
        for f in fs:
            p = os.path.join(root, f)
            out[os.path.relpath(p, d)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


def _fc_path(ws, cid):
    return os.path.join(C.case_dir(ws, cid), "inputs", C.FIXED_COST_FILE)


def _op(ws, cid, cost=SGD200, values=PROMO, region="SG_Store"):
    r = A.promo_add_rows(ws, cid, "COS_Serum", region, values, False)
    assert r.ok, r.message
    op = {"add": r.data["rows"]}
    if cost is not None:
        op["cost"] = cost
    return op


def _save(ws, cid, op):
    pv = A.preview_measure_rows(ws, cid, op)
    assert pv.ok, pv.message
    sv = A.save_measure_rows(ws, cid, op, pv.data["token"])
    assert sv.ok, sv.message
    return pv, sv


def _x(ws, s, name="X", cost=SGD200):
    x = C.copy_case(ws, s, name)
    _save(ws, x, _op(ws, x, cost))
    return x


# ── 費目コード・印は 1 か所（12） ───────────────────────────────────────────────────────────────
def test_code_and_tag_in_one_place():
    assert C.promo_cost_item("COS_Serum", "SG_Store", "2027-W30") == ITEM30
    assert C.parse_promo_cost_item(ITEM30) == ("COS_Serum", "SG_Store", "2027-W30")
    assert C.parse_promo_cost_item("promo_campaign_add") is None
    note = C.promo_cost_note("P01", "v1", "換算時の記録 0 JPY/週")
    assert note.startswith("measure_log_promo; measure=P01; version=v1;")
    assert C.promo_cost_tag(note) == {"measure": "P01", "version": "v1", "text": "換算時の記録 0 JPY/週"}
    assert C.promo_cost_tag("strategy_convert; campaign=P01; measure=P01; version=v1") is None   # the conversion's tag
    assert C.PROMO_COST_TAG != "strategy_convert"


def test_entity_rule(ws, s):
    m = os.path.join(C.case_dir(ws, s), "model")
    assert C.promo_cost_entity(m, "COS_Serum", "SG_Store") == "E_SG"          # consolidated market
    assert C.promo_cost_entity(m, "COS_Serum", "SG_Distributor") == "E_SG"    # external -> the parent DC_SG
    assert C.promo_cost_entity(m, "COS_Serum", "TH_Distributor") == "E_JP"    # external -> the parent DC_TH
    with pytest.raises(C.CaseError, match="1 つに解決できません"):
        C.promo_cost_entity(m, "COS_Serum", "NOWHERE")
    os.remove(os.path.join(m, "vc_entity.csv"))
    with pytest.raises(C.CaseError, match="法人が決まりません"):
        C.promo_cost_entity(m, "COS_Serum", "SG_Store")


# ── 1・8：例 D の書かない確認と保存 ──────────────────────────────────────────────────────────────
def test_example_d_preview_and_save(ws, s):
    x = C.copy_case(ws, s, "X")
    op = _op(ws, x)
    before = _hashes(ws, x)
    assert not os.path.exists(_fc_path(ws, x))
    pv = A.preview_measure_rows(ws, x, op)
    assert pv.ok, pv.message
    assert _hashes(ws, x) == before and not os.path.exists(_fc_path(ws, x))      # 8: nothing written, no file made
    m = pv.message
    assert "需要の差 +4 lot" in m and "加わる費用の行（1 行）" in m
    assert (f"{ITEM30},E_SG,2027-W30,2027-W33,23000,JPY,measure_log_promo; measure=P01; version=v1; "
            "換算時の記録 200 SGD/週 × 115 JPY/SGD = 23000 JPY/週（ppc_fx_rate.csv、2027-W30〜2027-W33）,0") in m
    assert "有償の週：0 週 → 4 週（2027-W30〜2027-W33）" in m and "0 円 → 92,000 円（23,000 円／週 × 4 週）" in m
    assert "利益への寄与 −92,000 円" in m and A.AFTER_COST_LATER in m and "2 案の比較の差ではない" in m
    assert "500,992" not in m and "592,992" not in m                             # no after-cost profit in the preview
    sv = A.save_measure_rows(ws, x, op, pv.data["token"])
    assert sv.ok and ITEM30 in sv.message
    rows = C.read_fixed_cost(ws, x)
    assert len(rows) == 1 and rows[0]["cost_item"] == ITEM30 and rows[0]["weekly_amount"] == "23000"
    assert (rows[0]["paid_start_week"], rows[0]["paid_end_week"], rows[0]["currency"], rows[0]["entity"],
            rows[0]["count_outside_report"]) == ("2027-W30", "2027-W33", "JPY", "E_SG", "0")
    assert C.read_case(ws, x)["inputs"]["fixed_cost"] == "inputs/fixed_cost.csv"
    ch = C.read_case(ws, x)["changes"][-1]                                        # 10: the history
    assert ch["what"] == "measure_add" and ch["cost_rows"] == rows and ch["rows"] == op["add"]


def test_same_code_stops_and_token_has_the_cost_file(ws, s):
    x = _x(ws, s)
    op = _op(ws, x)
    op["add"][0]["measure_id"] = "P09"
    before = _hashes(ws, x)
    pv = A.preview_measure_rows(ws, x, op)
    assert not pv.ok and "同じ費目コード" in pv.message and "上書きしません" in pv.message
    assert _hashes(ws, x) == before
    # the token includes the cost premises: a change of fixed_cost.csv after the preview makes it stale
    y = C.copy_case(ws, s, "Y")
    op = _op(ws, y, cost={"mode": "zero"})
    pv = A.preview_measure_rows(ws, y, op)
    assert pv.ok
    assert A.set_fixed_cost(ws, y, [{"cost_item": "store_staff", "entity": "E_SG", "paid_start_week": "2027-W01",
                                     "paid_end_week": "2027-W02", "weekly_amount": "1", "currency": "JPY"}]).ok
    assert A.save_measure_rows(ws, y, op, pv.data["token"]).message == A.PREVIEW_STALE


def test_none_is_d4(ws, s):
    """13: 「評価しない」 is the D4 operation: the same files (demand, log, no cost premises) and the same history."""
    a, b = C.copy_case(ws, s, "A"), C.copy_case(ws, s, "B")
    _save(ws, a, _op(ws, a, cost=None))                 # D4 (no cost key)
    pv, sv = _save(ws, b, _op(ws, b, cost={"mode": "none"}))
    assert A.COST_NONE_TEXT in pv.message and A.COST_NONE_TEXT in sv.message
    skip = {C.CASE_FILE, os.path.join("model", C.MEASURE_TRACE)}   # the trace holds the case folder's absolute path
    ha, hb = _hashes(ws, a), _hashes(ws, b)
    assert {k: v for k, v in ha.items() if k not in skip} == {k: v for k, v in hb.items() if k not in skip}
    ca, cb = C.read_case(ws, a)["changes"][-1], C.read_case(ws, b)["changes"][-1]
    assert {k: v for k, v in ca.items() if k != "at"} == {k: v for k, v in cb.items() if k != "at"}
    assert "cost_rows" not in cb and not os.path.exists(_fc_path(ws, b))


def test_zero_and_yen_amounts(ws, s):
    z = _x(ws, s, "Z", cost={"mode": "zero"})
    r = C.read_fixed_cost(ws, z)[0]
    assert r["weekly_amount"] == "0" and "0 円と確定" in r["note"]
    j = _x(ws, s, "J", cost={"mode": "amount", "weekly_amount": "23000", "currency": "jpy"})
    r = C.read_fixed_cost(ws, j)[0]
    assert r["weekly_amount"] == "23000" and r["currency"] == "JPY" and "換算なし" in r["note"]
    k = C.copy_case(ws, s, "K")
    for cost, msg in (({"mode": "amount", "weekly_amount": "", "currency": "SGD"}, "週額が空"),
                      ({"mode": "amount", "weekly_amount": "-1", "currency": "SGD"}, "負です"),
                      ({"mode": "amount", "weekly_amount": "1", "currency": "XXX"}, "レートがありません")):
        pv = A.preview_measure_rows(ws, k, _op(ws, k, cost=cost))
        assert not pv.ok and msg in pv.message, pv.message


# ── 2：販促ごとの 4 状態 ─────────────────────────────────────────────────────────────────────────
def test_four_states_per_promotion(ws, s):
    x = _x(ws, s)
    assert [(p["measure_id"], p["state"]) for p in V.promo_states(ws, x)] == [("P01", "positive")]
    row = C.read_fixed_cost(ws, x)[0]
    assert A.set_fixed_cost(ws, x, [dict(row, weekly_amount="")]).ok
    assert V.promo_states(ws, x)[0]["state_text"] == V.PROMO_STATE_TEXT["unset"]
    assert A.set_fixed_cost(ws, x, [dict(row, weekly_amount="0")]).ok
    assert V.promo_states(ws, x)[0]["state"] == "zero"
    # another cost row (e.g. the raise cost) does not make a promotion without its own row evaluated
    assert A.set_fixed_cost(ws, x, [{"cost_item": "planned_output_raise", "entity": "E_JP", "paid_start_week": "2027-W20",
                                     "paid_end_week": "2027-W21", "weekly_amount": "1000", "currency": "JPY"}]).ok
    st = V.promo_states(ws, x)
    assert st[0]["state"] == "before" and st[0]["state_text"] == "追加費用評価前（費用の行なし）"


# ── 3：例 E（結んだ費用も外れる。手で書いた行・変換の行は残る） ──────────────────────────────────────
def test_example_e_removes_only_the_linked_row(ws, s):
    x = _x(ws, s)
    linked = C.read_fixed_cost(ws, x)[0]
    manual = {"cost_item": "store_fixture", "entity": "E_SG", "paid_start_week": "2027-W30", "paid_end_week": "2027-W33",
              "weekly_amount": "500", "currency": "JPY", "note": "手で書いた行（P01 の販促の什器）"}
    conv = {"cost_item": "promo_campaign_add", "entity": "E_SG", "paid_start_week": "2027-W30",
            "paid_end_week": "2027-W33", "weekly_amount": "100", "currency": "JPY",
            "note": "strategy_convert; campaign=P01; measure=P01; version=v1"}
    assert A.set_fixed_cost(ws, x, [linked, manual, conv]).ok
    op = {"remove": A.promo_remove_ids(ws, x, "P01").data["ids"]}
    before = _hashes(ws, x)
    pv = A.preview_measure_rows(ws, x, op)
    assert pv.ok and _hashes(ws, x) == before
    assert "外れる費用の行（1 行" in pv.message and ITEM30 in pv.message and "store_fixture" not in pv.message
    assert "92,000 円（23,000 円／週 × 4 週） → 0 円" in pv.message and A.AFTER_COST_LATER in pv.message
    assert A.save_measure_rows(ws, x, op, pv.data["token"]).ok
    assert [r["cost_item"] for r in C.read_fixed_cost(ws, x)] == ["store_fixture", "promo_campaign_add"]
    ch = C.read_case(ws, x)["changes"][-1]
    assert ch["what"] == "measure_remove" and [r["cost_item"] for r in ch["cost_rows"]] == [ITEM30]
    # the last linked row out -> the cost premises file goes (the case had none before the addition)
    y = _x(ws, s, "Y")
    _save(ws, y, {"remove": ["P01"]})
    assert not os.path.exists(_fc_path(ws, y)) and C.read_case(ws, y)["inputs"]["fixed_cost"] is None
    assert V.promo_states(ws, y) == []


# ── 4：複製 ───────────────────────────────────────────────────────────────────────────────────
def test_copy_carries_the_cost_row_and_keeps_the_original(ws, s):
    x = _x(ws, s)
    before = _hashes(ws, x)
    hist = C.read_case(ws, x)["changes"]
    c = C.copy_case(ws, x, "X の複製")
    assert C.read_fixed_cost(ws, c) == C.read_fixed_cost(ws, x)
    _save(ws, c, {"remove": ["P01"]})
    assert _hashes(ws, x) == before and C.read_case(ws, x)["changes"] == hist


# ── 5・6：版の更新・開始週の変更・衝突 ────────────────────────────────────────────────────────────────
def test_version_update_retags(ws, s):
    x = _x(ws, s)
    ch = A.value_changes(ws, x, "P01", {"param_1": "1.6"}).data
    pv = A.preview_measure_change(ws, x, ch["changes"], ch["linked"])
    assert pv.ok and "前：" in pv.message and "version=v2" in pv.message
    assert A.save_measure_change(ws, x, ch["changes"], pv.data["token"]).ok
    r = C.read_fixed_cost(ws, x)[0]
    assert C.promo_cost_tag(r["note"])["version"] == "v2" and r["cost_item"] == ITEM30
    rec = C.read_case(ws, x)["changes"][-1]
    assert rec["what"] == "measure_values" and rec["cost"][0]["before"]["note"].count("version=v1") == 1
    assert rec["cost"][0]["after"]["note"].count("version=v2") == 1


def test_example_f_start_week_moves_the_code(ws, s):
    x = _x(ws, s)
    ch = A.value_changes(ws, x, "P01", {"start_week": "2027-W31"}).data
    before = _hashes(ws, x)
    pv = A.preview_measure_change(ws, x, ch["changes"], ch["linked"])
    assert pv.ok and _hashes(ws, x) == before
    assert f"前：{ITEM30}" in pv.message and f"後：{ITEM31}" in pv.message
    assert "4 週（2027-W30〜2027-W33） → 3 週（2027-W31〜2027-W33）" in pv.message and "換算し直さない" in pv.message
    assert A.save_measure_change(ws, x, ch["changes"], pv.data["token"]).ok
    rows = C.read_fixed_cost(ws, x)
    assert [r["cost_item"] for r in rows] == [ITEM31] and rows[0]["paid_start_week"] == "2027-W31"
    assert rows[0]["weekly_amount"] == "23000"
    # the new code already in the case: stop, nothing overwritten
    y = _x(ws, s, "Y")
    other = {"cost_item": ITEM31, "entity": "E_SG", "paid_start_week": "2027-W01", "paid_end_week": "2027-W02",
             "weekly_amount": "1", "currency": "JPY", "note": "手で書いた行"}
    # a hand-written row cannot take a promo cost code without the tag (save-side check)
    assert "印" in A.set_fixed_cost(ws, y, C.read_fixed_cost(ws, y) + [other]).message
    p = _fc_path(ws, y)
    with open(p, "a", encoding="utf-8", newline="\n") as f:          # written by hand into the file
        f.write(f"{ITEM31},E_SG,2027-W01,2027-W02,1,JPY,手で書いた行,\n")
    before = _hashes(ws, y)
    ch = A.value_changes(ws, y, "P01", {"start_week": "2027-W31"}).data
    pv = A.preview_measure_change(ws, y, ch["changes"], ch["linked"])
    assert not pv.ok and "同じ費目コード" in pv.message and _hashes(ws, y) == before


# ── 8：保存の失敗で、施策と費用の両方が元に戻る ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("what", ["add", "remove", "values"])
def test_failure_puts_everything_back(ws, s, monkeypatch, what):
    x = C.copy_case(ws, s, "X") if what == "add" else _x(ws, s)
    op = _op(ws, x) if what == "add" else None
    before = _hashes(ws, x)
    exists = os.path.exists(_fc_path(ws, x))

    def boom(*a, **k):
        raise OSError("書けない（テスト）")
    monkeypatch.setattr(C, "write_case", boom)
    with pytest.raises(OSError):
        if what == "add":
            C.add_measure_rows(ws, x, op["add"], cost=op["cost"])
        elif what == "remove":
            C.remove_measure_rows(ws, x, ["P01"])
        else:
            C.set_measure_values(ws, x, {"P01": {"start_week": "2027-W31"}})
    monkeypatch.undo()
    assert _hashes(ws, x) == before and os.path.exists(_fc_path(ws, x)) == exists


# ── 9：「費用の前提…」の保存の側の検査・週額の履歴 ──────────────────────────────────────────────────────
@pytest.mark.parametrize("col,val", [("paid_start_week", "2027-W29"), ("paid_end_week", "2027-W34"), ("currency", "SGD"),
                                     ("count_outside_report", "1"), ("cost_item", ITEM31), ("entity", "E_JP"),
                                     ("note", "measure_log_promo; measure=P01; version=v9; x")])
def test_save_side_checks_the_linked_row(ws, s, col, val):
    x = _x(ws, s)
    row = C.read_fixed_cost(ws, x)[0]
    before = _hashes(ws, x)
    r = A.set_fixed_cost(ws, x, [dict(row, **{col: val})])
    assert not r.ok and "販促" in r.message, r.message
    assert _hashes(ws, x) == before


def test_amount_edit_keeps_the_conversion_record_apart(ws, s):
    x = _x(ws, s)
    row = C.read_fixed_cost(ws, x)[0]
    assert A.set_fixed_cost(ws, x, [dict(row, weekly_amount="30000")]).ok
    r = C.read_fixed_cost(ws, x)[0]
    assert r["weekly_amount"] == "30000" and "換算時の記録 200 SGD/週" in r["note"] and C.PROMO_COST_EDITED in r["note"]
    rec = C.read_case(ws, x)["changes"][-1]
    assert rec["promo_cost_amounts"] == [{"cost_item": ITEM30, "weekly_amount": ["23000", "30000"]}]
    assert A.set_fixed_cost(ws, x, []).ok                            # taking the row out is allowed
    assert C.read_case(ws, x)["changes"][-1]["promo_cost_removed"][0]["cost_item"] == ITEM30
    assert V.promo_states(ws, x)[0]["state"] == "before"


# ── 6・7：比較の見せ方（比較の表は手で作る） ─────────────────────────────────────────────────────────
def _breakeven(d, rows):
    cols = ["cost_item", "display_name", "entity", "P0_base", "P0_alt", "count_outside_report", "paid_start_base",
            "paid_end_base", "W_base", "paid_start_alt", "paid_end_alt", "W_alt", "weekly_amount_base",
            "weekly_amount_alt", "cost_base", "cost_alt", "P_after_base", "P_after_alt", "delta_P0", "delta_P_after"]
    os.makedirs(d, exist_ok=True)
    pd.DataFrame([{c: r.get(c, "") for c in cols} for r in rows], columns=cols).to_csv(
        os.path.join(d, "fixed_cost_breakeven.csv"), index=False)


def test_pairs_by_code_and_lineage(ws, s, tmp_path):
    x = _x(ws, s)                                      # P01 at W30
    f = C.copy_case(ws, x, "F")
    C.set_measure_values(ws, f, {"P01": {"start_week": "2027-W31"}})     # W31, by the history
    b = _x(ws, s, "B 別に加えた")
    C.set_measure_values(ws, b, {"P01": {"start_week": "2027-W31"}})     # an independent P01 at W31
    c = _x(ws, s, "C 別に加えた（同じ週）")
    assert V.start_week_move(ws, x, f, ITEM30) == ITEM31 and V.start_week_move(ws, x, b, ITEM30) is None
    rec = {"delta_P0": 500000.0}
    base_row = {"paid_start_base": "2027-W30", "paid_end_base": "2027-W33", "W_base": 4, "weekly_amount_base": 23000,
                "cost_base": 92000}
    alt31 = {"paid_start_alt": "2027-W31", "paid_end_alt": "2027-W33", "W_alt": 3, "weekly_amount_alt": 23000,
             "cost_alt": 69000}
    d = str(tmp_path / "cmp")
    _breakeven(d, [dict(cost_item=ITEM30, **base_row), dict(cost_item=ITEM31, **alt31)])
    pv = V.promo_cost_view(ws, d, x, f, rec)
    assert [p["relation"] for p in pv["pairs"]] == [V.PROMO_MOVED]
    assert pv["after_diff"] == 500000 - (69000 - 92000)
    pv = V.promo_cost_view(ws, d, x, b, rec)                         # the same number P01, not provable
    rel = [p["relation"] for p in pv["pairs"]]
    assert all(r.startswith(V.PROMO_UNKNOWN) for r in rel) and len(rel) == 2
    assert not any("同じ販促" in line for line in pv["lines"])
    _breakeven(d, [dict(cost_item=ITEM30, **base_row, paid_start_alt="2027-W30", paid_end_alt="2027-W33", W_alt=4,
                        weekly_amount_alt=23000, cost_alt=92000)])
    pv = V.promo_cost_view(ws, d, x, c, rec)
    assert [p["relation"] for p in pv["pairs"]] == [V.PROMO_SAME_CODE]
    assert any("同じ費目コード（製品・販路・開始週が同じ）" in line for line in pv["lines"])
    assert not any("同じ販促" in line for line in pv["lines"])


def test_report_period_boundary_and_pending(ws, s, tmp_path):
    x = _x(ws, s)
    d = str(tmp_path / "cmp")
    # the comparison counted only 2 of the 4 paid weeks (the report period starts inside the promotion)
    _breakeven(d, [{"cost_item": ITEM30, "paid_start_alt": "2027-W30", "paid_end_alt": "2027-W33", "W_alt": 2,
                    "weekly_amount_alt": 23000, "cost_alt": 46000}])
    pv = V.promo_cost_view(ws, d, s, x, {"delta_P0": 592992.0})
    assert pv["after_diff"] == 592992 - 46000 and not pv["pending"]
    assert any("2 週は報告期間の外" in line and "2 週だけ" in line for line in pv["lines"])
    assert any(line.startswith("控除後の差（相手 − 基準、報告期間）") for line in pv["lines"])
    # a promotion without a cost row: pending, the after-cost line is a reference value only
    _save(ws, x, _op(ws, x, cost=None, values={**PROMO, "start_week": "2027-W40", "end_week": "2027-W41"}))
    pv = V.promo_cost_view(ws, d, s, x, {"delta_P0": 592992.0})
    assert pv["pending"] and any(line.startswith(V.PROMO_PENDING) for line in pv["lines"])
    assert any(line.startswith("控除後の差の参考値") for line in pv["lines"])
    pv = V.promo_cost_view(ws, d, s, x, {"delta_P0": 0.0}, hide=True)
    assert not pv["available"] and V.RECOMPARE in pv["reason"]


def test_notes_text():
    assert V.EVALUATION_NOTES[0] == ("追加した販促の費用は、費用の行を結んだ販促だけが評価に入っています（既存の P0 の費用に"
                                     "含まれない追加の支出を入れる前提です）。費用が未評価の販促は、採算の判断を保留してください。"
                                     "値引きは扱っていません。")


# ── 画面のダイアログ ──────────────────────────────────────────────────────────────────────────────
def test_dialogs(ws, s):
    x = _x(ws, s)
    y = C.copy_case(ws, s, "Y")
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        # 費用の前提…：結ばれた行は週額だけ
        scr.select(x)
        root.update()
        scr._dlg_cost()
        h = scr._cost_dialog
        assert h["tree"].item(h["tree"].get_children()[0], "values")[1] == "P01 に結ばれた費用"
        h["tree"].selection_set(h["tree"].get_children()[0])
        h["pick"]()
        assert h["entries"]["weekly_amount"].instate(["!disabled"])
        assert all(w.instate(["disabled"]) for c, w in h["entries"].items() if c != "weekly_amount")
        assert "P01 に結ばれた費用" in h["linked_msg"].cget("text")
        h["entries"]["weekly_amount"].delete(0, "end")
        h["entries"]["weekly_amount"].insert(0, "0")
        h["update"]()
        n = len(h["rows"])
        h["add"]()
        assert len(h["rows"]) == n                                   # no new linked row from here
        h["save"]()
        assert C.read_fixed_cost(ws, x)[0]["weekly_amount"] == "0"
        root.update()
        # 販促を加える…：追加費用の欄（既定は評価しない）
        scr.select(y)
        root.update()
        scr._dlg_promo_add()
        h = scr._promo_add_dialog
        assert h["cost_mode"].get() == "none" and h["cost_amount"].instate(["disabled"])
        h["combo"].set("COS_Serum:SG_Store")
        for c, v in PROMO.items():
            h["entries"][c].insert(0, v)
        assert A.COST_NONE_TEXT in h["preview_fn"]().message
        h["cost_mode"].set("amount")
        root.update()
        assert h["preview"].get() == scr.PREVIEW_AGAIN and h["cost_amount"].instate(["!disabled"])
        h["cost_amount"].insert(0, "200")
        h["cost_currency"].insert(0, "SGD")
        r = h["preview_fn"]()
        assert r.ok and "92,000 円" in r.message and A.AFTER_COST_LATER in r.message
        assert h["ok"]().ok and C.read_fixed_cost(ws, y)[0]["cost_item"] == ITEM30
        scr.destroy()
    finally:
        root.destroy()


# ── 1・3：画面のメソッドだけで、費用つきで加える → 比べる → 外す → 比べる（遅い） ─────────────────────────────
def test_round_trip_with_cost_on_the_screen(ws, s):
    assert R.run_case(ws, s)["state"] == C.ST_DONE
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr.select(s)
        assert scr.do_copy("X 販促＋費用").ok
        x = scr.selected
        scr._dlg_promo_add()
        h = scr._promo_add_dialog
        h["combo"].set("COS_Serum:SG_Store")
        for c, v in PROMO.items():
            h["entries"][c].insert(0, v)
        h["cost_mode"].set("amount")
        h["cost_amount"].insert(0, "200")
        h["cost_currency"].insert(0, "SGD")
        assert "500,992" not in h["preview_fn"]().message
        assert h["ok"]().ok
        assert scr.do_run().ok
        scr.wait_idle()
        scr.select(s)
        scr._set_role("base")
        scr.select(x)
        scr._set_role("alt")
        assert scr.do_compare().ok
        scr.wait_idle()
        root.update()
        t = scr.displayed_tables()
        text = "\n".join(t["promo_cost_text"]["line"])
        assert "P0 差 +592,992 −（追加した販促の費用の差 +92,000）＝ +500,992 円" in text
        fc = pd.read_csv(os.path.join(ws, "compare", f"{s}__{x}", "fixed_cost_breakeven.csv"), dtype=str,
                         keep_default_na=False)
        r = fc[fc["cost_item"] == ITEM30].iloc[0]
        assert (float(r["cost_alt"]), float(r["delta_P0"]), float(r["delta_P_after"])) == (92000.0, 592992.0, 500992.0)
        assert list(t["promo_cost"]["費用の評価"]) == ["正の金額"]
        # 外す → 実行 → 並べる：控除後の差 0（孤立した費用が残らない）
        scr._dlg_promo_remove()
        h = scr._promo_remove_dialog
        h["tree"].selection_set("P01")
        root.update()
        assert "外れる費用の行（1 行" in h["preview_fn"]().message
        from tkinter import messagebox
        orig = messagebox.askokcancel
        messagebox.askokcancel = lambda *a, **k: True
        try:
            assert h["ok"]().ok
        finally:
            messagebox.askokcancel = orig
        assert not os.path.exists(_fc_path(ws, x))
        assert scr.do_run().ok
        scr.wait_idle()
        assert scr.do_compare().ok
        scr.wait_idle()
        root.update()
        text = "\n".join(scr.displayed_tables()["promo_cost_text"]["line"])
        assert "P0 差 +0 −（追加した販促の費用の差 +0）＝ +0 円" in text and "92,000" not in text
        scr.destroy()
    finally:
        root.destroy()
