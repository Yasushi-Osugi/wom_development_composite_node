# -*- coding: utf-8 -*-
"""段 U3：需要の作り方（方式）を案内する（RequestLetter_DemandPlanning_StepU3_MethodGuide、設計書
requests/WOM_DemandPlanning_StepU3_MethodGuide_v0.1.md §7 の 1〜9・11）。

受入 1（条件表の全行）と 11（GPT君の追加の例）は、純粋な関数（method_guide.judge_pair）と保存の試験。
保存の試験は、化粧品の写しの作業で U1 の M01 の案 A を作り、それを複製元にする（case_actions を通す）。
画面のテストは、案内のダイアログ → 「需要の最初の案を作る…」への受け渡し → 保存（N9・N11・N14 の整えを含む）。
"""
import json
import os
import re

import pytest

from wom.cockpit import case_actions as A
from wom.cockpit import cases as C
from wom.cockpit import compare_view_model as V
from wom.cockpit import method_guide as G

import test_demand_measure_log as B
from test_cockpit_compare_view_model import _tk_root
from test_cockpit_m01_initial_case import METHOD, example_rows, _make, _tree
from test_cockpit_m02_initial_case import m02_example_rows, m02_row, EC, STORE

COS = B.COS
EC_PK = "COS_Serum:SG_EC"
M02_ITEMS = ("visits", "trial", "purchase", "units")


def ans(steady="", m02="", route="", structure="", **over):
    """one pair's answers: steady = question 1's state, m02 = the state of the four M02 items (or a dict)"""
    d = {"steady": steady}
    for x in M02_ITEMS:
        d[x] = m02.get(x, "") if isinstance(m02, dict) else m02
    d.update(over)
    return {"data": d, "route": route, "structure": structure}


@pytest.fixture
def ws(tmp_path):
    w = str(tmp_path / "ws")
    C.create_workspace(w, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    return w


def _guide(ws, parent, default=None, **per_pair):
    """the guide for `parent` with every pair answered `default` (M01 by steady sales, M02 unknown) and the pairs given
    by name ("COS_Serum:SG_EC": answers)"""
    g = A.guide_start(ws, parent).data["guide"]
    for pk in g["pairs"]:
        g["answers"][pk] = default or ans("assumed", "none", "unknown")
    for pk, a in per_pair.items():
        g["answers"][pk] = a
    return g


def _rows(over=None, methods=None):
    """the cosmetics example (M01, steady sales assumed) with every pair's method given (default M01) and some pairs
    replaced (over: key -> row fields)"""
    out = example_rows()
    for r in out:
        k = (r["sku_id"], r["region"])
        r["method"] = (methods or {}).get(k, "M01")
        r.update((over or {}).get(k, {}))
    return out


def _ec_m02(**over):
    r = {**m02_row(3), "steady_nature": ""}
    r.update(over)
    return r


# ── 1：条件表の全行（方式ごとに独立に判定する） ─────────────────────────────────────────────────
TABLE = [
    # (答え, cpu_size, M01 の状態, M02 の状態, 候補)
    ("通常週販に観測資料・M02 は未準備", ans("observed", "none", "trial_route_only"), 24, "candidate", "short", ["M01"]),
    ("通常週販に推計資料", ans("estimated", "none", "trial_route_only"), 24, "candidate", "short", ["M01"]),
    ("通常週販を仮定で置く", ans("assumed", "none", "trial_route_only"), 24, "candidate", "short", ["M01"]),
    ("双方の条件がそろう（部分評価）", ans("estimated", "observed", "trial_route_only"), 24, "candidate", "candidate",
     ["M01", "M02"]),
    ("双方の条件がそろう（すべて試用経由）", ans("assumed", "assumed", "all_via_trial"), 24, "candidate", "candidate",
     ["M01", "M02"]),
    ("M01 不足・M02 充足", ans("none", "observed", "trial_route_only"), 24, "short", "candidate", ["M02"]),
    ("M02 の 1 項目だけ未準備", ans("assumed", {"visits": "observed", "trial": "assumed", "purchase": "none",
                                         "units": "estimated"}, "trial_route_only"), 24, "candidate", "short", ["M01"]),
    ("試用経路の有無・範囲が分からない", ans("assumed", "observed", "unknown"), 24, "candidate", "unconfirmed", ["M01"]),
    ("試用経由は対象にしない", ans("assumed", "observed", "not_target"), 24, "candidate", "not_applicable", ["M01"]),
    ("cpu_size が無い", ans("assumed", "observed", "trial_route_only"), None, "candidate", "short", ["M01"]),
    ("問 2 が未回答", ans("assumed", "observed", ""), 24, "candidate", "unanswered", ["M01"]),
    ("問 1 が未回答", ans("", "observed", "trial_route_only"), 24, "unanswered", "candidate", ["M02"]),
    ("両方とも未準備", ans("none", "none", "trial_route_only"), 24, "short", "short", []),
    ("指名買いが中心＋週販の根拠あり", ans("observed", "none", "unknown", "brand_preselected"), 24, "candidate",
     "unconfirmed", ["M01"]),
    ("会員継続が中心＋週販の根拠なし", ans("none", "none", "unknown", "stateful"), 24, "short", "unconfirmed", []),
    ("購買構造が分からない＋週販を置ける", ans("assumed", "none", "unknown", "unknown"), 24, "candidate", "unconfirmed",
     ["M01"]),
]


@pytest.mark.parametrize("name,a,cpu,m01,m02,cand", TABLE, ids=[t[0] for t in TABLE])
def test_condition_table(name, a, cpu, m01, m02, cand):
    r = G.judge_pair(a, cpu)
    assert r["methods"]["M01"]["status"] == m01
    assert r["methods"]["M02"]["status"] == m02
    assert r["candidates"] == cand
    assert r["guide_method"] == (cand[0] if len(cand) == 1 else "")


def test_structure_does_not_change_the_candidates():
    """問 3 は候補の判定を変えない（注意と「未実装」の表示だけ）"""
    base = ans("observed", "observed", "trial_route_only")
    want = G.judge_pair(base, 24)["candidates"]
    for code, _lab in G.STRUCTURES:
        assert G.judge_pair({**base, "structure": code}, 24)["candidates"] == want


# ── 2：点数を出さない・業種名を聞かない ─────────────────────────────────────────────────────────
def _keys(x):
    if isinstance(x, dict):
        for k, v in x.items():
            yield k
            yield from _keys(v)
    elif isinstance(x, list):
        for v in x:
            yield from _keys(v)


def test_no_score_and_no_industry():
    r = G.judge_pair(ans("observed", "observed", "trial_route_only"), 24)
    bad = {k for k in _keys(r) if re.search(r"score|rank|fit|order|point|weight", str(k), re.I)}
    assert not bad
    text = "\n".join(G.result_lines(EC_PK, r))
    assert not re.search(r"点|適合度|おすすめ|順位|%", text)
    assert set(G.blank_answers()) == {"data", "route", "structure"}               # 業種名の答えは無い
    assert all("業種" not in q for q in G.QUESTIONS.values())


# ── 3：案内は何も書かない ─────────────────────────────────────────────────────────────────────
def test_guide_writes_nothing(ws):
    a, _pv = _make(ws)
    before = _tree(ws)
    g = _guide(ws, a, **{EC_PK: ans("assumed", "observed", "trial_route_only")})
    G.judge_guide(g)
    A.guide_start(ws, "C01", g)
    assert _tree(ws) == before and C.case_ids(ws) == ["C01", a]


# ── 4：不足と仮定 ──────────────────────────────────────────────────────────────────────────────
def test_shortage_and_assumption():
    r = G.judge_pair(ans("assumed", "assumed", "trial_route_only"), 24)
    assert r["candidates"] == ["M01", "M02"]
    assert r["methods"]["M02"]["assumed"] == ["来店件数", "試用実施率", "試用後購入率", "購入来店 1 件当たり個数"]
    assert any("仮定値で置く項目" in n for n in r["notes"])
    r = G.judge_pair(ans("assumed", {"visits": "none", "trial": "observed", "purchase": "observed",
                                     "units": "observed"}, "trial_route_only"), 24)
    assert r["candidates"] == ["M01"] and r["methods"]["M02"]["status"] == "short"
    assert "来店件数" in r["methods"]["M02"]["missing"][0] and "用意するもの" in r["methods"]["M02"]["missing"][0]
    # 分母 0・未測定を率 0 として扱う選択肢は無い（4 状態だけ）
    assert [c for c, _l in G.STATES] == ["observed", "estimated", "assumed", "none"]
    assert not any("0" in lab for _c, lab in G.STATES)
    assert "0 としない" in G.TEXT["rate"]


# ── 5：候補の判定（R1） ─────────────────────────────────────────────────────────────────────────
def test_candidates_r1():
    # (i) 双方の条件・必要項目がそろったときだけ両候補
    assert G.judge_pair(ans("assumed", "observed", "trial_route_only"), 24)["candidates"] == ["M01", "M02"]
    assert G.judge_pair(ans("assumed", "observed", "unknown"), 24)["candidates"] == ["M01"]
    # (ii) 指名買い・会員継続でも週販を置ければ M01 が候補。購買構造から算出する方式の未実装が別に出る
    for st in ("brand_preselected", "stateful"):
        r = G.judge_pair(ans("assumed", "none", "unknown", st), 24)
        assert r["candidates"] == ["M01"] and G.TEXT["not_implemented"] in r["notes"]
        r = G.judge_pair(ans("none", "none", "unknown", st), 24)
        assert r["methods"]["M01"]["status"] == "short" and G.TEXT["not_implemented"] in r["notes"]
    # (iii) 購買構造が未確認でも週販を置けば M01 が候補、M02 は適用条件未確認
    r = G.judge_pair(ans("estimated", "observed", "unknown", ""), 24)
    assert r["candidates"] == ["M01"] and r["methods"]["M02"]["status"] == "unconfirmed"
    # (iv) M01 不足でも M02 で進める。未実装のカードは実行できる候補にならない
    assert G.judge_pair(ans("none", "observed", "trial_route_only"), 24)["guide_method"] == "M02"
    m03 = {"id": "M03", "label": "会員継続型（未実装）", "implemented": False, "items": (), "route": False,
           "needs_cpu_size": False}
    r = G.judge_pair(ans("assumed", "observed", "trial_route_only"), 24, cards=G.CARDS + (m03,))
    assert r["methods"]["M03"]["status"] == "not_implemented" and "M03" not in r["candidates"]
    # (v) 部分評価：試用経由 60 個・試用なし 40 個の例で、店舗全体 100 個の評価として説明しない
    r = G.judge_pair(ans("assumed", "observed", "trial_route_only"), 24)
    part = next(n for n in r["notes"] if n.startswith("M02（部分評価）"))
    assert "60 個" in part and "100 個の評価ではない" in part and "すべて試用経由" in part
    assert "部分評価" in G.CARD_BY_ID["M02"]["represents"] and "店舗全体の需要・採算を表さない" in G.CARD_BY_ID["M02"]["represents"]
    r = G.judge_pair(ans("assumed", "observed", "trial_route_only", "brand_preselected"), 24)
    assert G.TEXT["brand_warn"] in r["notes"]
    # (vi) 試用経路の有無・範囲が分からないときは、データがそろっていても M02 は候補にならない
    r = G.judge_pair(ans("none", "observed", "unknown"), 24)
    assert r["candidates"] == [] and r["methods"]["M02"]["status"] == "unconfirmed"


# ── 6：受け渡しと未選択・範囲・値の性質（R2・R3） ───────────────────────────────────────────────
def test_initial_values_and_unselected(ws):
    a, _pv = _make(ws)
    g = _guide(ws, a, **{EC_PK: ans("assumed", {"visits": "observed", "trial": "assumed", "purchase": "assumed",
                                                "units": "estimated"}, "trial_route_only")})
    res = G.judge_guide(g)
    assert G.initial_values(res[EC_PK]) == {"method": "", "scope": "trial_route_only", "steady_nature": "仮定",
                                            "trial_nature": "仮定", "purchase_nature": "仮定", "units_nature": "推計"}
    assert "visits_nature" not in G.initial_values(res[EC_PK])          # 観測資料があっても観測と自動で認定しない
    assert G.initial_values(res["COS_Cream:SG_EC"])["method"] == "M01"
    pv = A.preview_m01(ws, a, "G", _rows(methods={EC: ""}), METHOD, g)
    assert not pv.ok and "未選択" in pv.message and EC_PK in pv.message
    assert C.case_ids(ws) == ["C01", a]
    # 案内を使わない入口の「空欄＝M01」は U1・U2 のまま
    pv = A.preview_m01(ws, a, "X", _rows(methods={EC: ""}), METHOD)
    assert pv.ok, pv.message


def test_method_other_than_the_guide_is_recorded(ws):
    a, _pv = _make(ws)
    g = _guide(ws, a, **{EC_PK: ans("none", "assumed", "trial_route_only")})          # 候補は M02 だけ
    rows = _rows()                                                                  # EC も M01 を選ぶ
    pv = A.preview_m01(ws, a, "G", rows, METHOD, g)                                 # 段 U4a：共通の理由の代用は確かめが要る
    assert not pv.ok and "この組にも当てはまることを確かめていません" in pv.message and EC_PK in pv.message
    g["records"] = {f"method:{EC_PK}": {"confirmed": G.common_reason_binding(EC_PK, "M01", METHOD["reason"])}}
    pv = A.preview_m01(ws, a, "G", rows, METHOD, g)
    assert pv.ok, pv.message
    sv = A.save_m01(ws, a, "G", rows, METHOD, pv.data["token"], g)
    assert sv.ok and "方式の案内（guide-v1）の記録を残した" in sv.message
    sel = C.demand_method(ws, sv.data["id"])["selection"]
    d = [x for x in sel["deviations"] if x["kind"] == "method"]
    assert d == [{"id": f"method:{EC_PK}", "kind": "method", "pair": EC_PK, "guide": "M02", "final": "M01",
                  "reason": METHOD["reason"], "reason_from": "事業の記録の「選んだ理由」", "reason_confirmed": True}]
    p = next(x for x in sel["pairs"] if (x["sku_id"], x["region"]) == EC)
    assert p["candidates"] == ["M02"] and p["final_method"] == "M01" and p["reason"] == METHOD["reason"]
    # 理由を書けば、その理由が残る
    g["records"] = {f"method:{EC_PK}": {"reason": "週販の試験販売の結果がある"}}
    pv = A.preview_m01(ws, a, "G2", rows, METHOD, g)
    sv = A.save_m01(ws, a, "G2", rows, METHOD, pv.data["token"], g)
    sel = C.demand_method(ws, sv.data["id"])["selection"]
    assert [x["reason"] for x in sel["deviations"]] == ["週販の試験販売の結果がある"]


def test_scope_from_question_2(ws):
    a, _pv = _make(ws)
    g = _guide(ws, a, **{EC_PK: ans("none", "assumed", "trial_route_only")})
    rows = _rows(over={EC: _ec_m02(scope="all_via_trial", visits_nature="仮定", units_nature="仮定")},
                 methods={EC: "M02"})
    pv = A.preview_m01(ws, a, "G", rows, METHOD, g)
    assert not pv.ok and "範囲：案内 試用経由の部分評価 → 入力 すべて試用経由（理由）" in pv.message
    g["records"] = {f"scope:{EC_PK}": {"reason": "教育用に店舗全体として試す"}}
    pv = A.preview_m01(ws, a, "G", rows, METHOD, g)
    assert pv.ok, pv.message
    sv = A.save_m01(ws, a, "G", rows, METHOD, pv.data["token"], g)
    sel = C.demand_method(ws, sv.data["id"])["selection"]
    sc = next(x for x in sel["deviations"] if x["kind"] == "scope")
    assert (sc["guide"], sc["final"], sc["reason"]) == ("trial_route_only", "all_via_trial", "教育用に店舗全体として試す")
    assert next(x for x in sel["pairs"] if x["region"] == "SG_EC" and x["sku_id"] == "COS_Serum")["final_scope"] == \
        "all_via_trial"


def test_nature_other_than_the_guide_needs_its_record(ws):
    a, _pv = _make(ws)
    g = _guide(ws, a, **{EC_PK: ans("none", {"visits": "observed", "trial": "assumed", "purchase": "assumed",
                                             "units": "estimated"}, "trial_route_only")})
    ok = _ec_m02(visits_nature="観測", trial_nature="仮定", purchase_nature="仮定", units_nature="推計")
    pv = A.preview_m01(ws, a, "G", _rows(over={EC: ok}, methods={EC: "M02"}), METHOD, g)
    assert pv.ok, pv.message                       # 観測資料がある項目を観測と選ぶのは、案内と違う選択ではない
    rows = _rows(over={EC: {**ok, "trial_nature": "観測"}}, methods={EC: "M02"})       # 仮定と答えた率を観測にする
    did = f"nature:{EC_PK}:trial_nature"
    g["records"] = {did: {"reason": "実測した"}}                                    # 理由だけ（確認の操作だけ）では足りない
    pv = A.preview_m01(ws, a, "G", rows, METHOD, g)
    assert not pv.ok and "出所・算出方法・対象期間" in pv.message and "仮定値が観測値になることは無い" in pv.message
    g["records"] = {did: {"source": "店舗の試用記録", "calc": "試用した来店 ÷ 来店", "period": "2026-W10〜W21",
                          "reason": "試行の結果が出た"}}
    pv = A.preview_m01(ws, a, "G", rows, METHOD, g)
    assert pv.ok, pv.message
    sv = A.save_m01(ws, a, "G", rows, METHOD, pv.data["token"], g)
    d = C.demand_method(ws, sv.data["id"])["selection"]["deviations"]
    assert d == [{"id": did, "kind": "nature", "pair": EC_PK, "guide": "仮定", "final": "観測", "item": "trial",
                  "source": "店舗の試用記録", "calc": "試用した来店 ÷ 来店", "period": "2026-W10〜W21",
                  "reason": "試行の結果が出た"}]


# ── 7：記録（R4） ──────────────────────────────────────────────────────────────────────────────
def _guided_case(ws):
    a, _pv = _make(ws)
    g = _guide(ws, a, **{EC_PK: ans("none", "assumed", "trial_route_only")})
    rows = _rows(over={EC: _ec_m02(visits_nature="仮定", units_nature="仮定")}, methods={EC: "M02"})
    pv = A.preview_m01(ws, a, "G", rows, METHOD, g)
    assert pv.ok, pv.message
    sv = A.save_m01(ws, a, "G", rows, METHOD, pv.data["token"], g)
    assert sv.ok, sv.message
    return a, sv.data["id"], g, rows


def test_selection_is_kept_copied_and_not_hashed(ws):
    a, b, g, _rows_ = _guided_case(ws)
    sel = C.demand_method(ws, b)["selection"]
    assert sel["guide_version"] == G.GUIDE_VERSION
    assert sel["target"] == {"parent": a, "pairs": [G.pair_key(k) for k in C.demand_key_order(ws, a)], "cpu_size": 24}
    p = next(x for x in sel["pairs"] if (x["sku_id"], x["region"]) == EC)
    assert p["answers"] == g["answers"][EC_PK] and p["candidates"] == ["M02"] and p["final_method"] == "M02"
    assert p["status"] == {"M01": "short", "M02": "candidate"} and "M01" in p["missing"]
    assert any(c.get("guide_version") == G.GUIDE_VERSION for c in C.read_case(ws, b)["changes"])
    # 複製で写る
    c = A.copy(ws, b, "写し").data["id"]
    assert C.demand_method(ws, c)["selection"] == sel
    # 実行の hash に入らない：説明・理由の文だけを変えても input_hashes は同じ
    h0 = C.input_hashes(ws, b)
    assert A.set_demand_method_text(ws, b, {"reason": "別の理由"}).ok
    assert C.input_hashes(ws, b) == h0
    case = C.read_case(ws, b)
    case["inputs"][C.DEMAND_METHOD]["selection"]["deviations"] = [
        {"id": "method:X:Y", "kind": "method", "pair": "X:Y", "guide": "M02", "final": "M01", "reason": "旧"}]
    C.write_case(ws, b, case)
    r = A.set_selection_texts(ws, b, {"method:X:Y": {"reason": "新しい理由"}})
    assert r.ok, r.message
    assert C.input_hashes(ws, b) == h0
    assert not A.set_selection_texts(ws, b, {"method:X:Y": {"final": "M02"}}).ok      # 方式は文で変えられない


def test_selection_cannot_change_the_adopted_method(ws):
    _a, b, _g, _r = _guided_case(ws)
    h0 = C.input_hashes(ws, b)
    case = C.read_case(ws, b)
    for p in case["inputs"][C.DEMAND_METHOD]["selection"]["pairs"]:
        p["final_method"] = "M01"                                                     # selection だけを書き換える
    C.write_case(ws, b, case)
    lines = G.selection_lines(C.demand_method(ws, b))
    assert any(l.strip().startswith(f"{EC_PK}　候補 M02／採用 M02") for l in lines)     # 採用は最終の入力（basis）から
    assert C.input_hashes(ws, b) == h0
    text = "\n".join(V.demand_method_lines(C.demand_method(ws, b)))
    assert "方式の案内（guide-v1" in text and "採用 M02（試用経由の部分評価）" in text


def test_unapplied_after_parent_pairs_or_cpu_size_change(ws):
    a, _pv = _make(ws)
    g = _guide(ws, a)
    rows = _rows()
    pv = A.preview_m01(ws, a, "G", rows, METHOD, g)
    assert pv.ok, pv.message
    # 複製元を変える
    pv2 = A.preview_m01(ws, "C01", "G", rows, METHOD, g)
    assert not pv2.ok and "未適用" in pv2.message and "複製元 C01" in pv2.message
    # 対象の組が変わる
    g2 = json.loads(json.dumps(g))
    g2["pairs"] = g2["pairs"][:-1]
    pv2 = A.preview_m01(ws, a, "G", rows, METHOD, g2)
    assert not pv2.ok and "未適用" in pv2.message and "組が案内のときと違う" in pv2.message
    # 同じ複製元のまま cpu_size が変わる（確認印も無効になる）
    p = os.path.join(C.case_dir(ws, a), "model", "planning_config.csv")
    s = open(p, encoding="utf-8", newline="").read()
    open(p, "w", encoding="utf-8", newline="").write(s.replace("cpu_size,24", "cpu_size,12"))
    assert not A.save_m01(ws, a, "G", rows, METHOD, pv.data["token"], g).ok
    pv2 = A.preview_m01(ws, a, "G", rows, METHOD, g)
    assert not pv2.ok and "未適用" in pv2.message and "cpu_size）が案内のとき 24、今 12" in pv2.message
    # 案内を開き直す（再評価）と、新しい cpu_size で確かめられる
    g3 = A.guide_start(ws, a, g).data["guide"]
    assert g3["cpu_size"] == 12 and g3["answers"] == g["answers"]
    assert A.preview_m01(ws, a, "G", rows, METHOD, g3).ok


# ── 8：文言は 1 か所のデータ ─────────────────────────────────────────────────────────────────
def test_wording_is_in_one_place(monkeypatch):
    m01, m02 = G.CARD_BY_ID["M01"], G.CARD_BY_ID["M02"]
    assert "通常時とは、追加施策の前の販売ペースで、卸への出荷・店舗補充・初期陳列を含めない" in m01["represents"]
    assert "対象 SKU について、同じ来店内に試用して購入する経路の数量を表す" in m02["represents"]
    assert "分母が 0・未測定のときは率 0 とせず「未算定」" in m02["needs"]
    assert "指名買い・会員継続などが中心かどうかだけで一律に除外せず" in m02["not_applicable"]
    assert "検証済み需要とは表示しない" in m01["not_applicable"]
    monkeypatch.setitem(m01, "represents", "直した文")
    assert "  何を表すか：直した文" in G.card_lines(m01)
    monkeypatch.setitem(G.TEXT, "both", "両方の文を直した")
    assert "両方の文を直した" in G.judge_pair(ans("assumed", "observed", "trial_route_only"), 24)["notes"]


# ── 11：追加の例（GPT君） ─────────────────────────────────────────────────────────────────────
def test_brand_preselected_with_steady_sales():
    r = G.judge_pair(ans("observed", "none", "unknown", "brand_preselected"), 24)
    assert r["guide_method"] == "M01"
    assert G.TEXT["not_implemented"] in r["notes"] and "M01 で供給・採算への影響を試算できる" in G.TEXT["not_implemented"]
    text = "\n".join(G.result_lines(EC_PK, r))
    assert "M01：候補" in text and "M02：適用条件未確認" in text


def _parent_with_ec_scope(ws, scope):
    a, _pv = _make(ws)
    rows = m02_example_rows(only={EC}, over={EC: {"scope": scope}})
    pv = A.preview_m01(ws, a, "P", rows, METHOD)
    sv = A.save_m01(ws, a, "P", rows, METHOD, pv.data["token"])
    assert sv.ok, sv.message
    return sv.data["id"], rows


@pytest.mark.parametrize("parent_scope,route", [("all_via_trial", "trial_route_only"),
                                                ("trial_route_only", "all_via_trial")])
def test_parent_scope_differs_from_the_guide(ws, parent_scope, route):
    p, rows = _parent_with_ec_scope(ws, parent_scope)
    g = _guide(ws, p, **{EC_PK: ans("none", {"visits": "observed", "trial": "assumed", "purchase": "assumed",
                                             "units": "estimated"}, route)})
    res = G.judge_guide(g)
    notes = G.parent_notices(g, res, C.initial_entries(ws, p))
    assert [n["id"] for n in notes] == [f"scope:{EC_PK}"]
    assert f"複製元 {C.SCOPE_SHORT[parent_scope]}、案内 {C.SCOPE_SHORT[route]}" in notes[0]["text"]
    new = [dict(r) for r in rows]
    for r in new:
        if (r["sku_id"], r["region"]) == EC:
            r["scope"] = route                                          # 案内の範囲を採る
        r.setdefault("method", "M01")
    pv = A.preview_m01(ws, p, "G", new, METHOD, g)
    assert not pv.ok and "複製元と案内の違いを確かめていません" in pv.message
    g["ack_parent"] = True
    pv = A.preview_m01(ws, p, "G", new, METHOD, g)
    assert pv.ok, pv.message
    sv = A.save_m01(ws, p, "G", new, METHOD, pv.data["token"], g)
    assert C.demand_method(ws, sv.data["id"])["selection"]["parent_notices"] == [notes[0]["text"]]


# ── 画面：案内 → 需要の最初の案 → 保存（N9・N11・N14 を含む） ──────────────────────────────────────
def test_screen_guide_to_case(ws):
    a, _pv = _make(ws)
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr.select(a)
        before = _tree(ws)
        scr._dlg_guide(a)
        gh = scr._guide_dialog
        lab = G.STATE_LABELS
        ac = gh["all_cells"]
        ac["steady"].set(lab["assumed"])
        for x in M02_ITEMS:
            ac[x].set(lab["none"])
        ac["route"].set(G.ROUTE_LABELS["unknown"])
        gh["align"]()
        ec = gh["cells"][EC_PK]
        for x, st in (("steady", "observed"), ("visits", "observed"), ("trial", "assumed"), ("purchase", "assumed"),
                      ("units", "estimated")):
            ec[x].set(lab[st])
        ec["route"].set(G.ROUTE_LABELS["trial_route_only"])
        res = gh["judge"]()
        assert res[EC_PK]["candidates"] == ["M01", "M02"]
        out = gh["result_text"].get("1.0", "end")
        assert f"■ {EC_PK}　候補：M01・M02（両方が候補。一つを選ぶ）" in out and "点" not in out
        h = gh["proceed"]()
        root.update()
        assert _tree(ws) == before and C.case_ids(ws) == ["C01", a]            # 案内は何も書かない
        mc = h["m02_cells"]
        assert mc[EC]["method"].get() == "" and mc[STORE]["method"].get() == "M01"
        assert [mc[EC][c].get() for c in C.M02_NATURE_COLS] == ["", "仮定", "仮定", "推計"]
        assert mc[EC]["scope"].get() == C.SCOPE_LABELS["trial_route_only"]
        assert h["guide_view"]["unselected"] == [EC_PK]
        # N9：選んだ方式が使わない欄は入力できない（値は送らない）
        assert h["cells"][STORE]["steady"].instate(["!disabled"]) and mc[STORE]["visits_per_week"].instate(["disabled"])
        h["method_vars"][EC].set("M02")
        h["choice"]()
        assert h["cells"][EC]["steady"].instate(["disabled"]) and mc[EC]["visits_per_week"].instate(["!disabled"])
        # N11：M02 の行にも組の名前
        labels = [w.cget("text") for w in h["cells"][EC]["steady"].master.winfo_children() if isinstance(w, tk_label())]
        assert f"　└ {EC_PK} の M02" in labels
        h["name"].insert(0, "G 案内")
        for c, v in (("visits_per_week", "600"), ("trial_rate", "0.2"), ("purchase_rate_after_trial", "0.5"),
                     ("units_per_purchase_visit", "1.2")):
            mc[EC][c].insert(0, v)
        mc[EC]["visits_nature"].set("観測")
        h["cells"][EC]["note"].insert(0, "教育用の仮定")
        for k, w in h["method"].items():
            w.insert(0, METHOD[k])
        h["choice"]()
        assert [r for r in h["rows"]() if (r["sku_id"], r["region"]) == EC][0]["steady"] == ""
        pv = h["preview_fn"]()
        assert pv.ok, pv.message
        assert h["save_fn"]().ok
        b = scr.selected
        root.update()
        assert "方式の案内（guide-v1" in scr.inputs.get("1.0", "end")
        assert C.demand_method(ws, b)["selection"]["pairs"]
        scr.destroy()
    finally:
        root.destroy()


def tk_label():
    from tkinter import ttk
    return ttk.Label


def test_screen_guide_unapplied_when_the_parent_changes(ws):
    a, _pv = _make(ws)
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr.select(a)
        scr._dlg_guide(a)
        gh = scr._guide_dialog
        h = gh["proceed"]()
        assert h["guide_view"]["applied"]
        h["parent"].set("C01")
        h["fill"]()
        assert not h["guide_view"]["applied"] and "複製元 C01" in h["guide_view"]["unapplied"][0]
        h["drop_guide"]()
        assert h["guide"] is None and not h["guide_view"]["applied"]
        scr.destroy()
    finally:
        root.destroy()


def test_screen_notes_stay_visible(ws):
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.geometry("1200x640+-3000+-3000")
        for _ in range(5):
            root.update()
        assert scr.notes_height() >= scr.NOTES_MIN_HEIGHT - 2
        scr.destroy()
    finally:
        root.destroy()


# ── 段 U4a ─────────────────────────────────────────────────────────────────────────────────
def test_u4a_h1_selection_after_reopen_and_copy(ws):
    """H1: the guide's record of a saved case shows in ② after the workspace is opened again, and for its copy. The
    guide's answers are not saved by themselves (only with the case)."""
    _a, b, _g, _r = _guided_case(ws)
    c = A.copy(ws, b, "写し").data["id"]
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        for cid in (b, c):
            scr = CompareScreen(root, ws)                       # 作業を開き直す（新しい画面で読む）
            root.update()
            scr.select(cid)
            root.update()
            text = scr.inputs.get("1.0", "end")
            assert "方式の案内（guide-v1" in text and f"{EC_PK}　候補 M02／採用 M02" in text, cid
            scr.destroy()
    finally:
        root.destroy()
    assert not [f for f in os.listdir(ws) if "guide" in f.lower()]                   # 案内の答えだけを置くファイルは無い


def _method_dev_case(ws):
    a, _pv = _make(ws)
    g = _guide(ws, a, **{EC_PK: ans("none", "assumed", "trial_route_only")})          # 候補は M02 だけ、EC は M01 を選ぶ
    return a, g, _rows()


def test_u4a_h2_confirmation_is_bound_to_pair_method_and_text(ws):
    a, g, rows = _method_dev_case(ws)
    did = f"method:{EC_PK}"
    bad = {"別の組": G.common_reason_binding("COS_Cream:SG_EC", "M01", METHOD["reason"]),
           "別の方式": G.common_reason_binding(EC_PK, "M02", METHOD["reason"]),
           "別の本文": G.common_reason_binding(EC_PK, "M01", "前の理由")}
    for why, conf in bad.items():
        g["records"] = {did: {"confirmed": conf}}
        pv = A.preview_m01(ws, a, "G", rows, METHOD, g)
        assert not pv.ok and "確かめていません" in pv.message, why
    g["records"] = {did: {"confirmed": G.common_reason_binding(EC_PK, "M01", METHOD["reason"])}}
    assert A.preview_m01(ws, a, "G", rows, METHOD, g).ok
    # 共通の理由の本文を変えると、確かめは無効（確かめ直す）
    m2 = {**METHOD, "reason": METHOD["reason"] + "（追記）"}
    pv = A.preview_m01(ws, a, "G", rows, m2, g)
    assert not pv.ok and "確かめていません" in pv.message
    # 組ごとの理由を書けば、確かめは要らない
    g["records"] = {did: {"reason": "週販の試験販売の結果がある"}}
    assert A.preview_m01(ws, a, "G", rows, m2, g).ok
    # 共通の理由が空なら、確かめても代用できない
    g["records"] = {did: {"confirmed": G.common_reason_binding(EC_PK, "M01", "")}}
    assert not G.common_reason_confirmed(g["records"][did], EC_PK, "M01", "")


def test_u4a_h2_preview_token_and_input_hashes(ws):
    a, g, rows = _method_dev_case(ws)
    did = f"method:{EC_PK}"
    g["records"] = {did: {"confirmed": G.common_reason_binding(EC_PK, "M01", METHOD["reason"])}}
    pv = A.preview_m01(ws, a, "G", rows, METHOD, g)
    assert pv.ok, pv.message
    # 確かめ・理由を変えたら、前の確認印では保存できない（確かめ直す）
    g2 = json.loads(json.dumps(g))
    g2["records"] = {did: {"reason": "週販の試験販売の結果がある"}}
    assert not A.save_m01(ws, a, "G", rows, METHOD, pv.data["token"], g2).ok
    sv1 = A.save_m01(ws, a, "G", rows, METHOD, pv.data["token"], g)
    assert sv1.ok, sv1.message
    pv2 = A.preview_m01(ws, a, "G2", rows, METHOD, g2)
    sv2 = A.save_m01(ws, a, "G2", rows, METHOD, pv2.data["token"], g2)
    assert sv2.ok, sv2.message
    b1, b2 = sv1.data["id"], sv2.data["id"]
    # 計算の入力は同じ：理由・確かめの記録だけの違いでは input_hashes は変わらない（再実行を求めない）
    assert C.input_hashes(ws, b1) == C.input_hashes(ws, b2)
    d1 = C.demand_method(ws, b1)["selection"]["deviations"][0]
    d2 = C.demand_method(ws, b2)["selection"]["deviations"][0]
    assert d1["reason_confirmed"] is True and "reason_confirmed" not in d2 and "reason_from" not in d2
    # 複製で写る・② に出る
    c = A.copy(ws, b1, "写し").data["id"]
    assert C.demand_method(ws, c)["selection"]["deviations"][0] == d1
    text = "\n".join(V.demand_method_lines(C.demand_method(ws, c)))
    assert "理由は事業の記録の「選んだ理由」で、この組にも当てはまると確かめた" in text
    # 後から組ごとの理由を書くと、代用の記録は外れる
    assert A.set_selection_texts(ws, b1, {d1["id"]: {"reason": "組ごとの理由"}}).ok
    d1b = C.demand_method(ws, b1)["selection"]["deviations"][0]
    assert d1b["reason"] == "組ごとの理由" and "reason_confirmed" not in d1b and "reason_from" not in d1b
    assert C.input_hashes(ws, b1) == C.input_hashes(ws, b2)


def test_u4a_h2_old_case_without_confirmation_reads(ws):
    _a, b, _g, _r = _guided_case(ws)
    case = C.read_case(ws, b)
    case["inputs"][C.DEMAND_METHOD]["selection"]["deviations"] = [      # 段 U3 の形（確かめの記録なし）
        {"id": f"method:{EC_PK}", "kind": "method", "pair": EC_PK, "guide": "M02", "final": "M01",
         "reason": METHOD["reason"], "reason_from": "事業の記録の「選んだ理由」"}]
    C.write_case(ws, b, case)
    text = "\n".join(V.demand_method_lines(C.demand_method(ws, b)))
    assert "理由は事業の記録の「選んだ理由」）" in text and "確かめた" not in text.split("理由は事業の記録")[1].split("\n")[0]
    c = A.copy(ws, b, "写し")
    assert c.ok, c.message


def test_u4a_h2_screen_confirmation(ws):
    a, g, _rows_ = _method_dev_case(ws)
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr.select(a)
        h = scr.apply_guide(g)
        root.update()
        for k in h["method_vars"]:
            h["method_vars"][k].set("M01")
        h["choice"]()
        h["name"].insert(0, "G 確かめ")
        for k, w in h["method"].items():
            w.insert(0, METHOD[k])
        h["invalidate"]()
        did = f"method:{EC_PK}"
        var, cb, _p, _m = h["guide_view"]["confirms"][did]
        assert cb.cget("text") == G.TEXT["confirm_common"] and not var.get()
        pv = h["preview_fn"]()
        assert not pv.ok and "確かめていません" in pv.message
        cb.invoke()                                                  # この組にも当てはまる
        assert var.get()
        pv = h["preview_fn"]()
        assert pv.ok, pv.message
        assert h["save_button"].instate(["!disabled"])
        h["method"]["reason"].insert("end", "（追記）")                 # 共通の理由の本文を変える
        h["invalidate"]()
        assert not var.get()                                         # 確かめは外れる
        assert h["save_button"].instate(["disabled"]) and h["state"]["token"] is None
        pv = h["preview_fn"]()
        assert not pv.ok and "確かめていません" in pv.message
        cb.invoke()
        pv = h["preview_fn"]()
        assert pv.ok, pv.message
        assert h["save_fn"]().ok
        d = C.demand_method(ws, scr.selected)["selection"]["deviations"]
        assert d[0]["reason_confirmed"] is True and d[0]["reason"].endswith("（追記）")
        scr.destroy()
    finally:
        root.destroy()


def test_u4a_h3_unused_cells_say_so(ws):
    a, _pv = _make(ws)
    root = _tk_root()
    if root is None:
        pytest.skip("no display available for tkinter")
    try:
        from wom.cockpit.compare_screen import CompareScreen
        scr = CompareScreen(root, ws)
        root.update()
        scr.select(a)
        scr._dlg_m01(a)
        h = scr._m01_dialog
        lab = h["unused_labels"][STORE]
        mc = h["m02_cells"][STORE]
        assert "この方式では計算に使いません" in lab.cget("text") and "M02 の欄" in lab.cget("text")
        assert mc["visits_per_week"].instate(["disabled"])
        h["method_vars"][STORE].set("M02")
        mc["visits_per_week"].insert(0, "600")
        assert "この方式では計算に使いません" in lab.cget("text") and "定常の週販" in lab.cget("text")
        steady = h["cells"][STORE]["steady"].get()
        assert steady and h["cells"][STORE]["steady"].instate(["disabled"])
        row = [r for r in h["rows"]() if (r["sku_id"], r["region"]) == STORE][0]
        assert row["steady"] == "" and row["visits_per_week"] == "600"       # 使わない欄は空欄で送る（U3 のまま）
        h["method_vars"][STORE].set("M01")
        assert h["cells"][STORE]["steady"].get() == steady                   # 戻すと値が見える
        assert mc["visits_per_week"].get() == "600" and mc["visits_per_week"].instate(["disabled"])
        assert "M02 の欄" in lab.cget("text")
        h["method_vars"][STORE].set("")
        assert lab.cget("text") == ""
        scr.destroy()
    finally:
        root.destroy()
