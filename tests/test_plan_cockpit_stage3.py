# -*- coding: utf-8 -*-
"""経営コックピット 段3「供給は、エンジンの PSI を読む」：受入 H1〜H13（設計 段3 §7）。

H7・H11・H13 と K2 の「止まる」は、合成の表で確かめる（output/ が無くてよい）。実物の値（H1〜H6・H8・H9・H12）は
output/judgment_trial が無ければ飛ばす。H10 は、計画を子プロセスで回すので対象外（K1 が案の記録との一致を確かめる）。
"""
import copy
import csv
import glob
import os
import shutil
import tempfile
import threading
import time

import pytest

from test_plan_cockpit import HAVE, PLAN, TRIAL, real
from test_plan_cockpit_screen import _new_root
from wom.plan_cockpit import PlanError
from wom.plan_cockpit import charts as CH
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import psi as PS
from wom.plan_cockpit import results as RS
from wom.plan_cockpit import screen as S
from wom.plan_cockpit import view_model as VM
from wom.plan_cockpit import view_psi as VP
from wom.finance.weeks import week_range

SW = week_range("2027-W01", "2027-W26")


# ── 合成（H7・H11・H13・K2） ───────────────────────────────────────────
def _w(path, head, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(head)
        w.writerows(rows)


def _tables(d, products=("PA", "PB", "PC"), channels=("CH1", "CH2"), late=0, factories=("FAC",), opening=0, per=4):
    """1 週に 1 販路 per lot（既定 4）。late: PA の CH1 の最後の late 週の 1 lot が届かない。opening: SP の期首の在庫。"""
    n = len(channels) * per
    psi, req, fc = [], [], []
    for p in products:
        def add(nd, kind, P, S_, ship, inv, open_i=0):
            fc.append([p, nd, open_i])
            for i, w in enumerate(SW):
                psi.append([p, nd, kind, w, P[i], S_[i], ship[i], 0, inv[i]])
        miss = [1 if p == "PA" and i >= len(SW) - late else 0 for i in range(len(SW))]
        full, out = [n] * len(SW), [n - m for m in miss]
        for k, f in enumerate(factories):
            q = out if len(factories) == 1 else [x / len(factories) for x in out]
            q = [int(x) for x in q]
            add(f, "mom", q, q, q, [0] * len(SW))
        add("SP", "supply_point", out, full, out, [opening] * len(SW), opening)
        for nd in ("WH", "MK"):
            add(nd, "dad", out, full, out, [0] * len(SW))
        for c in channels:
            m = miss if c == channels[0] else [0] * len(SW)
            got = [per - x for x in m]
            add(c, "leaf_out", got, [per] * len(SW), got, [0] * len(SW))
            for i, w in enumerate(SW):
                req += [[p, c, f"{p}:{c}:{w}:{j:05d}", w, "" if j < m[i] else w] for j in range(per)]
    _w(d / "psi.csv", ["product", "node_id", "node_type", "week", "P", "S", "ship", "CO", "I"], psi)
    _w(d / "requests.csv", ["product", "node_id", "lot_id", "request_week", "ship_week"], req)
    _w(d / "flow_check_nodes.csv", ["product", "node", "opening_I"], fc)
    _w(d / "capacity.csv", ["product", "factory", "week", "shippable_soft", "closed"],
       [[p, f, w, 7 if p == "PB" else 10, 0] for p in products for f in factories for w in SW])
    return PS.read_tables(str(d))


ROLES = (("FAC", "factory", "", 1), ("SP", "factory", "FAC", 1), ("WH", "hub", "", 2), ("MK", "", "", 0),
         ("CH2", "channel", "", 3), ("CH1", "channel", "", 4))


def _plan(roles=ROLES):
    return {"names": {"CH1": "店A"}, "sku_names": {"PA": "品A"}, "flow_weeks": week_range("2027-W14", "2027-W26"),
            "nodes": [dict(node_id=a, role=b, show_as=c or a, order=o) for a, b, c, o in roles], "decisions": [],
            "quantity_note": ""}


def _q(plan, t, base=None):
    return VP.quantity(plan, t, base, VP.scales(plan, [t, base]), [], {"FAC": "工場X"})


def test_h7_synthetic_plan_with_nodes_table(tmp_path):
    t = _tables(tmp_path, late=3)
    PS.check_balance(t)
    q = _q(_plan(), t)
    assert q["computed"] and [x["id"] for x in q["items"]] == ["PA", "PB", "PC"] and q["default"] == "PA"
    it = q["items"][0]
    assert [x["title"] for x in it["panels"]] == ["工場｜工場X", "工場の在庫｜工場X", "倉庫｜WH", "販路｜CH2", "販路｜店A"]
    assert it["conclusion"].startswith("品Aは、需要が作れる量の中に収まる。2027-W24（2027年6月）から届かない要求が出て")
    assert "3 lot" in it["conclusion"] and it["conclusion"].endswith("店A3 lot")
    assert it["panels"][-1]["red"] == [23, 24, 25] and it["panels"][-1]["unmet"].startswith("2027-W24から未納")
    # 能力を超える製品（8 と 7）。超過は小さくても消さない
    assert q["items"][1]["conclusion"] == "PBは2027年1月から、需要が作れる量を週1 lot超える。工場の作り置きは使わずに、計画の期間は全部届く"
    t = _tables(tmp_path, opening=5)                             # 工場に在庫があるときだけ「在庫で補う」と言う
    assert "先に作った在庫で補い" in _q(_plan(), t)["items"][1]["conclusion"]


def test_h11_factory_production_is_not_added_twice(tmp_path):
    """工場（mom）と Supply Point をまとめて見せても、生産は 1 回だけ数える。"""
    t = _tables(tmp_path)
    fac = _q(_plan(), t)["items"][0]["panels"][0]
    assert sum(fac["bars"]["values"]) == 8 * len(SW) == sum(t["series"]["PA"]["FAC"]["ship"])
    t = _tables(tmp_path, per=50)                               # 工場から Supply Point へ 100 lot が渡る週の生産は 100
    assert t["series"]["PA"]["FAC"]["ship"][0] == 100 and t["series"]["PA"]["SP"]["P"][0] == 100
    assert _q(_plan(), t)["items"][0]["panels"][0]["bars"]["values"] == [100] * len(SW)
    t2 = _tables(tmp_path, factories=("FAC", "FAC2"))          # 2 つの工場が 1 つの Supply Point に合流：分けない
    q = _q(_plan(ROLES + (("FAC2", "factory", "FAC", 1),)), t2)
    p = q["items"][0]["panels"][0]
    assert p["reason"].startswith("未計算") and "bars" not in p
    assert VP._one_factory(t2["capable"], "PA") is None and "未計算" in q["items"][0]["conclusion"]


def test_h13_unmet_is_counted_by_request_id(tmp_path):
    t = _tables(tmp_path, late=3)
    c = t["channels"]["PA"]["CH1"]
    assert c["unmet"][-4:] == [0, 1, 2, 3] and c["undelivered"][-4:] == [0, 1, 1, 1] and c["backlog_end"] == 3
    assert t["series"]["PA"]["CH1"]["CO"] == [0] * len(SW)       # CO は読まない（合成の表では 0 のまま）


def test_k2_opening_inventory_and_tampering(tmp_path):
    t = _tables(tmp_path, opening=5)                             # 期首の在庫を 0 と決め打ちしない
    PS.check_balance(t)
    bad = copy.deepcopy(t)
    bad["opening"]["PA"]["SP"] = 0
    with pytest.raises(PS.PsiError, match="K2：PA SP 2027-W01"):
        PS.check_balance(bad)
    bad = copy.deepcopy(t)
    bad["series"]["PA"]["SP"]["ship"][4] -= 1
    with pytest.raises(PS.PsiError, match="K2"):
        PS.check_balance(bad)
    rows = open(tmp_path / "psi.csv", encoding="utf-8").read().replace("2027-W03,8,8,8,", "2027-W03,8,8,,", 1)
    (tmp_path / "psi.csv").write_text(rows, encoding="utf-8")
    with pytest.raises(PS.PsiError, match="出荷の記録が無い"):      # 要求では埋めない
        PS.read_tables(str(tmp_path))


def test_h3_role_table_problems(tmp_path):
    t = _tables(tmp_path)
    p = _plan(ROLES[:-1])
    q = _q(p, t)
    assert not q["computed"] and "CH1" in q["reasons"][0] and "items" not in q
    q = _q(_plan(ROLES + (("ZZ", "hub", "", 9),)), t)
    assert not q["computed"] and "ZZ" in q["reasons"][0]
    q = _q(dict(_plan(), nodes=[]), t)
    assert not q["computed"] and "nodes.csv" in q["reasons"][0]
    # 役割と並びは表のとおり（コードに拠点の名前が無い）
    q = _q(_plan((ROLES[0], ROLES[1], ("WH", "", "", 0), ("MK", "hub", "", 2), ("CH1", "channel", "", 3),
                  ("CH2", "channel", "", 4))), t)
    assert [x["key"] for x in q["items"][0]["panels"]][2:] == ["hub:MK", "channel:CH1", "channel:CH2"]


def _copy_plan(tmp_path):
    d = tmp_path / "plan" / "p"
    shutil.copytree(PLAN, d)
    return d


@pytest.mark.parametrize("row,word", [("DC_SG,hub,,9", "2 回"), ("X,depot,,9", "depot"), ("X,hub,,a", "整数"),
                                      ("X,hub,DC_SG,9", "show_as")])
def test_nodes_csv_is_checked(tmp_path, row, word):
    d = _copy_plan(tmp_path)
    with open(d / "nodes.csv", "a", encoding="utf-8", newline="") as f:
        f.write(row + "\n")
    with pytest.raises(PlanError, match=word):
        PL.read_plan(str(d))


def test_old_plan_without_nodes_and_problem(tmp_path):
    d = _copy_plan(tmp_path)
    os.remove(d / "nodes.csv")
    rows = list(csv.reader(open(d / "decisions.csv", encoding="utf-8", newline="")))
    k = rows[0].index("problem")
    _w(d / "decisions.csv", rows[0][:k], [r[:k] for r in rows[1:]])
    p = PL.read_plan(str(d))
    assert p["nodes"] == [] and all(x["problem"] == "" for x in p["decisions"])


# ── 直し 1：届かない量が 0 のときの言い方（J1〜J5） ─────────────────────────
@pytest.mark.parametrize("when,text,word", [
    ("base_undelivered", "", "problem_ok が空"), ("", "全部届く", "problem_ok_when が空"),
    ("no_such_value", "全部届く", "no_such_value"), ("base_undelivered_sku:", "全部届く", "知らない値"),
    ("base_undelivered_sku:NO_SKU", "全部届く", "NO_SKU"), ("premise:demand", "全部届く", "知らない値"), ("base_undelivered", "{no_such}", "no_such")])
def test_j5_problem_ok_columns_are_checked(tmp_path, when, text, word):
    d = _copy_plan(tmp_path)
    rows = list(csv.reader(open(d / "decisions.csv", encoding="utf-8", newline="")))
    rows[1][-2:] = [when, text]
    _w(d / "decisions.csv", rows[0], rows[1:])
    with pytest.raises(PlanError, match=word):
        PL.read_plan(str(d))


def test_problem_ok_is_used_only_for_zero_or_none():
    d = {"problem": "足りない {base_undelivered}", "problem_ok_when": "x", "problem_ok": "全部届く"}

    def text(v):
        return VM.problem_text(d, {"x": {"value": v, "text": ""}, "base_undelivered": {"value": 3, "text": "3 lot"}})
    assert text(0) == text(0.0) == text("") == "全部届く"
    assert text(3) == text("2029-W13") == text(None) == "足りない 3 lot"      # 未計算を 0 と読まない
    assert VM.problem_text(d, {}) == "足りない 未設定"
    assert VM.problem_text({"problem": "a", "problem_ok_when": "", "problem_ok": ""}, {}) == "a"


# ── 実物 ──────────────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def cache():
    if not HAVE:
        pytest.skip("飛ばした：output/judgment_trial が無い")
    plan = PL.read_plan(PLAN)
    t = time.perf_counter()
    c = RS.load_all(plan)
    print(f"load {time.perf_counter() - t:.1f} s")
    return plan, c


def _vm(plan, cache, **kw):
    sel = dict(PL.default_selection(plan), **kw)
    return VM.build(plan, RS.get(cache, plan, sel), sel, cache)


def _ws(plan, opt="expected"):
    return plan["results"][opt]["path"]


@pytest.fixture(autouse=True)
def _own_temp(tmp_path_factory, monkeypatch):
    """一時フォルダの残りを、同時に回っているほかの試験と混ぜない。"""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path_factory.mktemp("psi_temp")))


def _left():
    return glob.glob(os.path.join(tempfile.gettempdir(), "wom_psi_*"))


@real
def test_h1_checks_pass_and_h12_case_unchanged(cache):
    plan, c = cache
    for opt in plan["results"]:
        assert c[opt]["computed"], c[opt]["reasons"]
        assert c[opt]["psi"]["computed"]
    cdir = os.path.join(_ws(plan), plan["case"])
    before = {x: PS._hash_dir(os.path.join(cdir, x)) for x in ("model", "run")}
    cj = open(os.path.join(cdir, "case.json"), "rb").read()
    r = PS.PsiRun(_ws(plan), plan["case"])
    t = r.result()
    assert t["series"] == c["expected"]["psi"]["series"]
    assert before == {x: PS._hash_dir(os.path.join(cdir, x)) for x in ("model", "run")}
    assert cj == open(os.path.join(cdir, "case.json"), "rb").read() and not _left()


@real
def test_h1_changed_copy_stops(cache, tmp_path):
    """記録や入力が変わった写しは、数字を出さない（K1・K3・K4 の理由）。"""
    plan, _c = cache
    ws = tmp_path / "ws"
    cid = plan["case"]
    shutil.copytree(_ws(plan), ws, ignore=lambda d, names: [n for n in names if d == _ws(plan) and
                                                            os.path.isdir(os.path.join(d, n)) and n != cid])
    run = ws / cid / "run"

    def stops(path, change, match):
        old = path.read_bytes()
        new = change(old)
        assert new != old
        path.write_bytes(new)
        try:
            with pytest.raises(PS.PsiError, match=match):
                PS.PsiRun(str(ws), cid).result()
        finally:
            path.write_bytes(old)
        assert not _left()
    snap = run / "snapshot.json"
    import json
    s = json.loads(snap.read_text(encoding="utf-8"))
    md5 = s["psi"]["COS_Serum"]["DC_SG"]["series_md5"].encode()
    stops(snap, lambda b: b.replace(md5, b"0" * 12), "K1：.*COS_Serum DC_SG")
    inv = run / "vc" / "vc_inventory_weekly.csv"

    def first_finished(b):
        ls = b.decode("utf-8").splitlines(keepends=True)
        r = csv.reader(ls)
        head = next(r)
        for i, x in enumerate(r, start=1):
            y = dict(zip(head, x))
            if y["item"] == "finished" and y["location"] == "Factory_JP":
                del ls[i]
                return "".join(ls).encode("utf-8")
    stops(inv, first_finished, "K3")
    mk = next((run / "flow_check").glob("*/flow_check_market.csv"))
    stops(mk, lambda b: b.replace(b",104,", b",105,", 1) if b",104," in b else
          b[:-3] + bytes([b[-3] ^ 1]) + b[-2:], "K1")
    cj = ws / cid / "case.json"
    n = str(json.loads(cj.read_text(encoding="utf-8"))["run"]["summary"]["deliveries_by_sku"]["COS_Serum"])
    stops(cj, lambda b: b.replace(n.encode(), str(int(n) - 1).encode()), "K4")
    dem = ws / cid / "model" / "demand_forecast.csv"
    if dem.exists():
        stops(dem, lambda b: b + b"\n", "K1：.*変わった")
    p2 = copy.deepcopy(plan)                                      # 画面の側：理由と直し方だけ
    p2["results"]["expected"].update(path=str(ws), workspace="ws")
    snap.write_bytes(snap.read_bytes().replace(md5, b"0" * 12))
    shutil.copytree(os.path.join(_ws(plan), plan["base_case"]), ws / plan["base_case"])
    v = RS.load(p2, "expected", "見込みどおり")
    assert not v["computed"] and "K1" in v["reasons"][0] and "cockpit_cases run" in v["how_to_make"]
    assert "goods" not in v and "psi" not in v


@real
def test_h2_numbers(cache):
    plan, c = cache
    t = c["expected"]["psi"]
    from wom.plan_cockpit.goods import buckets
    pos = {w: i for i, w in enumerate(t["weeks"])}

    def row(p, nd, k, stock=False):
        v = t["series"][p][nd][k]
        return [v[pos[b["weeks"][-1]]] if stock else sum(v[pos[w]] for w in b["weeks"]) for b in buckets(t["weeks"])]
    assert row("COS_Serum", "SP_COS_Serum", "P") == [208] + [169] * 11 + [117]
    assert row("COS_Serum", "SP_COS_Serum", "ship") == [20, 93, 155, 169, 177, 203, 221, 221, 221, 214, 190, 181, 119]
    assert row("COS_Serum", "SP_COS_Serum", "I", True) == [188, 264, 278, 278, 270, 236, 184, 132, 80, 35, 14, 2, 0]
    assert row("COS_Serum", "SG_Store", "P") == [0, 4, 30] + [52] * 8 + [40, 34]
    assert row("COS_Serum", "SG_Store", "ship") == [0, 0, 26] + [52] * 8 + [43, 39]
    assert row("COS_Serum", "SG_Store", "I", True) == [0, 4] + [8] * 9 + [5, 0]
    tot = [a + b for a, b in zip(*(t["series"][p][f"SP_{p}"]["I"] for p in t["products"]))]
    assert tot[pos["2027-W52"]] == 467 and max(tot) == 483 and t["weeks"][tot.index(483)] == "2027-W20"


@real
def test_h13_unmet_is_not_the_raw_co(cache):
    _plan_, c = cache
    t = c["expected"]["psi"]
    ch = t["channels"]["COS_Serum"]
    assert {k: x["unmet"][-1] for k, x in ch.items()} == {"SG_Store": 22, "SG_EC": 27, "SG_Distributor": 50,
                                                          "TH_Distributor": 5}
    assert t["series"]["COS_Serum"]["SG_Store"]["CO"][-1] != 22


@real
def test_fix2_waterfall_is_on_the_cash_screen(cache):
    """直し 2（L1〜L4）：利益の流れの図は資金の画面。前提で数字は変わり、目盛は動かない。"""
    from wom.plan_cockpit import screen as S
    plan, c = cache
    a, b, n = _vm(plan, c), _vm(plan, c, demand="minus20"), _vm(plan, c, ai_ratio="none")
    wf = a["cash"]["waterfall"]
    assert [(r["label"], r["text"]) for r in (wf["rows"][0], wf["rows"][-1])] == [("売上", "11.2"), ("残る利益（仮）", "4.1")]
    assert "waterfall" not in a["supply"]
    assert [k for k, *_ in S.CASH_SECTIONS] == ["waterfall"]
    assert [k for k, *_ in S.SUPPLY_SECTIONS] == ["quantity", "balance", "util_ship", "factory_gp"]
    assert b["cash"]["waterfall"]["rows"] != wf["rows"] != n["cash"]["waterfall"]["rows"]
    assert wf["xmax"] == b["cash"]["waterfall"]["xmax"] == n["cash"]["waterfall"]["xmax"]
    txt = VM.text_report(a)
    assert txt.count(wf["title"]) == 1 and txt.index("■ 資金") < txt.index(wf["title"]) < txt.index("■ 人員とAI")


@real
def test_fix4_note_under_the_waterfall(cache, root):
    """直し 4（P1・P2）：資金と利益の違いの 1 行が、図の下と道具の文に出る。前提を変えても同じで、数字を入れない。"""
    plan, c = cache
    note = ("残る利益は、売上から費用を引いたもの。資金の累計は、期間中に入金と支払が済んだお金。"
            "差は、期末に残る売掛金や在庫と、まだ払っていない買掛金など、お金の出入りがまだ済んでいない分です。")
    app = S.PlanCockpit(root, PLAN, values=c)
    app.show("cash")
    sec = app.sections["cash"][0]
    for k, v in (("demand", "minus20"), ("ai_ratio", "none"), ("raise_fund", "6m"), ("demand", "expected")):
        app.select(k, v)
        root.update()
        assert sec.notes.cget("text") == "※" + note and sec.notes.winfo_ismapped()
        assert sec.notes.winfo_rooty() >= sec.canvas.get_tk_widget().winfo_rooty() + 280      # 図の下
        assert VM.text_report(app.vm).count(note) == 1


@real
def test_h4_problem_texts(cache):
    plan, c = cache
    vm = _vm(plan, c)
    d = {x["id"]: x for x in vm["decisions"]}
    assert d["S1"]["problem"] == ("クリームは需要が週 13 lot、作れる量は週 10 lot（増産すれば週 11 lot）。"
                                  "増産しないと 88 lot が届かない")
    assert d["S2"]["problem"] == "美容液は需要が週 17 lot、作れる量は週 13 lot。2029-W13 から届かない"
    b = vm["band_items"][0]
    assert b["problem"] == d["S1"]["problem"] and "565万円" in b["reason"]
    vm = _vm(plan, c, demand="minus20")
    d = {x["id"]: x for x in vm["decisions"]}
    s1 = "クリームは需要が週 10.4 lot、作れる量は週 10 lot。増産しなくても、計画の期間は全部届く"            # J1
    assert d["S1"]["problem"] == s1 == next(b for b in vm["band_items"] if b["screen"] == "supply")["problem"]
    assert VM.text_report(vm).count("なぜ問題か：" + s1) == 2                 # 道具の文：赤い帯と、判断の一覧
    assert d["S2"]["problem"] == "美容液は需要が週 13.6 lot、作れる量は週 13 lot。計画の期間は全部届く"      # J4
    d5 = {x["id"]: x for x in _vm(plan, c, demand="minus5")["decisions"]}                                 # J2
    assert c["minus5"]["base_undelivered_by_sku"]["COS_Cream"] == 0
    assert d5["S1"]["problem"] == "クリームは需要が週 12.3 lot、作れる量は週 10 lot。増産しなくても、計画の期間は全部届く"
    assert vm["supply"]["quantity"]["default"] == "COS_Cream"


@real
def test_h5_h6_scales_and_baseline(cache):
    plan, c = cache
    a, b = _vm(plan, c)["supply"]["quantity"], _vm(plan, c, demand="minus20")["supply"]["quantity"]
    assert a["ticks"] == b["ticks"] and len(a["ticks"]) == 13
    for x, y in zip(a["items"], b["items"]):
        assert [(p["key"], p["ylim"]) for p in x["panels"]] == [(p["key"], p["ylim"]) for p in y["panels"]]
        assert all(p["baseline"] is None for p in x["panels"])
        assert all(len(s["values"]) == len(a["weeks"]) for p in x["panels"] for s in [p["bars"]] + p["lines"])
        for p in x["panels"] + y["panels"]:
            assert max(v for s in [p["bars"]] + p["lines"] for v in s["values"]) <= p["ylim"]
    kinds = {p["key"].split(":")[0] for p in b["items"][0]["panels"] if p["baseline"]}
    assert kinds == {"factory", "factory_inv", "channel"}         # 点線は 3 種類だけ（倉庫には出さない）
    assert "点線" in b["notes"][0] and "点線" not in "".join(a["notes"])
    assert "作り置きは使わずに" in b["items"][1]["conclusion"]     # 2割減のクリームは、工場の在庫がずっと 0
    m5 = _vm(plan, c, demand="minus5")["supply"]["quantity"]["items"]
    assert all("超える" in x["conclusion"] and "全部届く" in x["conclusion"] for x in m5)   # しきい値で消さない
    notes = "".join(a["notes"])
    assert "代理店の在庫は、モデルの外" in notes and "2027-W13 の4月4日" in notes and "実績ではない" in notes


@real
def test_text_report_has_the_tables(cache):
    plan, c = cache
    t = VM.text_report(_vm(plan, c))
    for x in ("数量編", "倉庫｜出荷判定の倉庫", "販路｜直営店", "なぜ問題か：クリームは需要が週 13 lot",
              "生産（良品）　208　169　169"):
        assert x in t, x


@pytest.fixture
def root():
    r = _new_root()
    r.geometry("1440x900")
    yield r
    r.destroy()


@real
def test_h8_h9_screen_products_and_switch(cache, root):
    plan, c = cache
    app = S.PlanCockpit(root, PLAN, values=c)
    app.show("supply")
    root.update()
    snap = app.snapshot()
    assert snap == S.expected_snapshot(app.vm)
    assert snap["sections"]["supply"][0]["products"] == ["美容液", "クリーム"]
    assert snap["sections"]["supply"][0]["selected"] == "クリーム" and snap["flow"][0] == "原料（日本で調達）"
    app.quantity.btns["COS_Serum"].event_generate("<Button-1>")
    root.update()
    assert app.snapshot() == S.expected_snapshot(app.vm, "COS_Serum")
    app.draw_all()
    assert len(app.quantity.shown) == 9 and not app._dirty("supply")
    axs = [x.fig.axes[0] for x in app.quantity.shown]
    assert len({a.get_xlim() for a in axs}) == 1 and all(len(x.fig.axes) == 1 for x in app.quantity.shown)
    lim = [a.get_ylim() for a in axs]
    times = []
    for _ in range(2):                                            # 混んだ機械のために、もう 1 回だけ測る
        times = []
        for o in ("minus20", "expected", "minus5", "minus20"):
            app.select("demand", o)
            times.append(app.last_switch_seconds)
            root.update()
        if max(times) < 1.0:
            break
    print(f"switch {[round(x, 2) for x in times]} s")
    assert max(times) < 1.0, times
    assert app.quantity.product == "COS_Serum"                    # 選んだ製品は、前提を変えても残る
    app.draw_all()
    assert [x.fig.axes[0].get_ylim() for x in app.quantity.shown] == lim


def test_h12_old_loading_does_not_overwrite(root):
    """古い読み込みの結果は、後から来ても捨てる。"""
    from test_plan_cockpit import fake_values
    plan = PL.read_plan(PLAN)
    gate, calls = threading.Event(), []

    def loader(_p, opt, _l):
        calls.append(opt)
        first = len(calls) == 1
        if first:
            gate.wait(20)
        return dict(fake_values(plan), option=opt, label="old" if first else "new")
    app = S.PlanCockpit(root, PLAN, loader=loader)
    while not calls:
        time.sleep(0.01)
    app.reload()
    t = time.time()
    while not app.loaded() and time.time() - t < 20:
        root.update()
        time.sleep(0.01)
    gate.set()
    for _ in range(40):
        root.update()
        time.sleep(0.01)
    assert {v["label"] for v in app.cache.values()} == {"new"} and app.vm is not None


@real
def test_cancel_leaves_nothing(cache):
    plan, _c = cache
    ev = threading.Event()
    ev.set()
    r = PS.PsiRun(_ws(plan), plan["case"])
    with pytest.raises(PS.PsiCancelled):
        r.result(ev)
    assert r.proc.poll() is not None and not _left()


@real
def test_a_run_writes_nothing_by_default(tmp_path):
    """口（psi_out・requests_out）は、求めたときだけ書く。返す値は変わらない。"""
    from tools.run_headless_from_folder import run
    src = os.path.join(TRIAL, "ws_100", "C03", "model")
    m = tmp_path / "m"
    shutil.copytree(src, m)
    a = run(str(m), plugins_spec="safe", ppc=False, verbose=False)
    b = run(str(m), plugins_spec="safe", ppc=False, verbose=False, psi_out=str(tmp_path / "psi.csv"),
            requests_out=str(tmp_path / "req.csv"))
    assert a == b and (tmp_path / "psi.csv").exists() and (tmp_path / "req.csv").exists()


@real
def test_fix3_reused_figures_look_the_same(cache):
    """直し 3：軸を残して中身だけを描き直した図は、最初から描いた図と 1 画素も違わない（前提を続けて変えても）。"""
    import numpy as np
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    plan, c = cache
    kept, axes = {}, {}

    def pixels(fig):
        cv = FigureCanvasAgg(fig)
        cv.draw()
        return np.asarray(cv.buffer_rgba()).copy()
    base = PL.default_selection(plan)
    for sel in (base, dict(base, demand="minus20"), dict(base, demand="minus5", raise_fund="6m"), base):
        vm = VM.build(plan, RS.get(c, plan, sel), sel, c)
        o, sp, dm = vm["overview"], vm["supply"], vm["demand"]
        q = sp["quantity"]
        for name, fn, args in (
                ("money", CH.draw_cash_overview, (o["chart"], S._month)), ("goods", CH.draw_goods_overview, (o["goods"],)),
                ("cash", CH.draw_cash_full, (vm["cash"]["chart"], S._month)),
                ("waterfall", CH.draw_waterfall, (vm["cash"]["waterfall"],)), ("balance", CH.draw_balance, (sp["balance"],)),
                ("util_ship", CH.draw_util_ship, (sp["util_ship"],)), ("factory_gp", CH.draw_factory_gp, (sp["factory_gp"],)),
                ("quantity", CH.draw_quantity, (q, q["items"][0]["panels"][0])),
                ("revenue", CH.draw_stack, (dm["revenue"],)), ("gross_profit", CH.draw_stack, (dm["gross_profit"],))):
            fresh = Figure(figsize=(8.0, 3.0), dpi=100)
            fn(fresh, *args)
            fig = kept.setdefault(name, Figure(figsize=(8.0, 3.0), dpi=100))
            fn(fig, *args)
            assert axes.setdefault(name, fig.axes) == fig.axes, (name, "軸を作り直している")
            assert np.array_equal(pixels(fig), pixels(fresh)), (name, sel)
