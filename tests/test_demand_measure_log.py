# -*- coding: utf-8 -*-
"""
需要計画 段 B：施策の変更記録（plan_measure_log.csv）から週別需要を作る道具
（RequestLetter_DemandPlanning_StepB_MeasureLog §5、設計書 §6）。

化粧品の正式なサンプルは写しで使い、元は変えない。化粧品の記録の表は、サンプルの README の仮定 A7（販売開始）
・A8（定常の需要、開始から 13 週は 50%）から、写しの中だけに作る。
"""
from __future__ import annotations

import csv
import json
import os
import shutil

import pytest

from tools import gen_demand_from_entry_plan as EP
from tools import gen_demand_from_measure_log as ML

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COS = os.path.join(REPO, "data", "sample", "cosmetics-sg-th-2027-2029")
START, END = "2026-W37", "2029-W52"
COLS = ML.REQUIRED_COLS
NOTE = "教育用の仮定（サンプル README の A7・A8）"

# (sku, region, launch week, steady lots/week) in the order of the sample's demand rows from 2027-W01
COS_KEYS = [("COS_Serum", "SG_Store", "2027-W14", 4), ("COS_Serum", "SG_EC", "2027-W01", 3),
            ("COS_Serum", "SG_Distributor", "2027-W01", 6), ("COS_Cream", "SG_Store", "2027-W14", 3),
            ("COS_Cream", "SG_EC", "2027-W01", 2), ("COS_Cream", "SG_Distributor", "2027-W01", 5),
            ("COS_Serum", "TH_Distributor", "2028-W01", 4), ("COS_Cream", "TH_Distributor", "2028-W01", 3)]


def cosmetics_log_rows():
    rows = []
    for n, (s, g, w, steady) in enumerate(COS_KEYS, start=1):
        base = {"version": "v1", "sku_id": s, "region": g, "start_week": w, "end_week": "",
                "evidence_class": "assumption", "basis_note": NOTE}
        rows.append({**base, "measure_id": f"M{n:02d}_LAUNCH", "p_type": "place", "measure_kind": "channel_launch",
                     "param_1": str(steady), "param_2": ""})
        rows.append({**base, "measure_id": f"M{n:02d}_RAMP", "p_type": "promotion", "measure_kind": "launch_ramp",
                     "param_1": "13", "param_2": "0.5"})
    return rows


def write_log(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLS})


@pytest.fixture()
def cos_copy(tmp_path):
    d = tmp_path / "cosmetics-sg-th-2027-2029"
    shutil.copytree(COS, d)
    return d


def _bytes(p):
    with open(p, "rb") as f:
        return f.read()


# ── 1・2・4：化粧品の需要の再現、2 つの経路、記録からたどる ───────────────────────────────────────────────
def test_cosmetics_reproduced_byte_for_byte(cos_copy, tmp_path):
    """§5-1: the measure log of the 8 keys gives the sample's demand_forecast.csv exactly."""
    write_log(cos_copy / "plan_measure_log.csv", cosmetics_log_rows())
    out = tmp_path / "gen" / "demand_forecast.csv"
    log = ML.run(str(cos_copy), START, END, out=str(out))
    assert _bytes(out) == _bytes(os.path.join(COS, "demand_forecast.csv"))
    assert log["rows_written"] == 1384 and os.path.exists(tmp_path / "gen" / ML.TRACE_FILE)
    assert not os.path.exists(tmp_path / "gen" / "demand_generation_log.json")   # the existing name is not used


def test_two_paths_agree(cos_copy, tmp_path):
    """§5-2: the same values through market_entry_plan.csv and the existing tool give the same file."""
    with open(cos_copy / "market_entry_plan.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(EP.REQUIRED_COLS)
        for s, g, wk, steady in COS_KEYS:
            w.writerow([s, g, wk, steady, 13, "0.5", "", "", "", NOTE])
    a = tmp_path / "a" / "demand_forecast.csv"
    EP.run(str(cos_copy), START, END, out=str(a))
    write_log(cos_copy / "plan_measure_log.csv", cosmetics_log_rows())
    b = tmp_path / "b" / "demand_forecast.csv"
    ML.run(str(cos_copy), START, END, out=str(b))
    assert _bytes(a) == _bytes(b) == _bytes(os.path.join(COS, "demand_forecast.csv"))


def test_trace_leads_each_week_to_its_measure_rows(cos_copy, tmp_path):
    """§5-4: every week's quantity names the measure rows (measure_id, version, line) it came from."""
    write_log(cos_copy / "plan_measure_log.csv", cosmetics_log_rows())
    out = tmp_path / "gen" / "demand_forecast.csv"
    ML.run(str(cos_copy), START, END, out=str(out))
    log = json.load(open(tmp_path / "gen" / ML.TRACE_FILE, encoding="utf-8"))
    tr = {t["week"]: t for t in log["trace"]["COS_Serum:SG_Store"]}
    assert tr["2027-W13"] == {"week": "2027-W13", "quantity": 0, "launch": None, "steady": None, "ramp": None}
    assert tr["2027-W14"]["quantity"] == 2 and tr["2027-W14"]["launch"] == {"measure_id": "M01_LAUNCH", "version": "v1", "row": 2}
    assert tr["2027-W14"]["ramp"] == {"measure_id": "M01_RAMP", "version": "v1", "row": 3}
    assert tr["2027-W27"]["quantity"] == 4 and tr["2027-W27"]["ramp"] is None and tr["2027-W27"]["steady"] is None
    # the trace and the CSV agree for every key and week
    with open(out, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    got = {(r["sku_id"], r["region"], r["week"]): int(r["quantity"]) for r in rows}
    for k, lst in log["trace"].items():
        s, g = k.split(":")
        for t in lst:
            assert got[(s, g, t["week"])] == t["quantity"]
    assert log["measure_log_sha256"] and len(log["measure_log_rows"]) == 16
    assert sum(log["totals_by_key"].values()) == sum(got.values())


def test_plan_with_generated_demand_equals_golden(cos_copy, tmp_path):
    """§5-3: planning the copy with the generated demand gives the cosmetics golden (period, config, PPC, PSI)."""
    from tools.run_headless_from_folder import run
    write_log(cos_copy / "plan_measure_log.csv", cosmetics_log_rows())
    ML.run(str(cos_copy), START, END)                     # writes the copy's demand_forecast.csv
    golden = json.load(open(os.path.join(REPO, "tests", "golden", "cosmetics-sg-th-2027-2029.json"), encoding="utf-8"))
    plugins = ",".join(golden["config"]["plugins"]) or "none"
    snap = run(str(cos_copy), plugins_spec=plugins, output_ppc_dir=str(tmp_path / "ppc"), verbose=False,
               lot_flow_mode=golden["config"].get("lot_flow_mode", "legacy"))
    for k in ("period", "products", "config", "forward", "backward", "ppc", "psi"):
        if k in golden:
            assert snap[k] == golden[k], k


# ── 人工例：立ち上げ期間と定常量の変更の組み合わせ ──────────────────────────────────────────────────────
def _art(tmp_path, measures, start="2027-W08", end="2027-W16"):
    d = tmp_path / "m"
    d.mkdir(exist_ok=True)
    shutil.copy(os.path.join(COS, "sc_tree_master.csv"), d / "sc_tree_master.csv")
    base = {"version": "v1", "sku_id": "COS_Serum", "region": "SG_EC", "end_week": "",
            "evidence_class": "assumption", "basis_note": "人工例"}
    rows = []
    for mid, kind, wk, p1, p2 in measures:
        rows.append({**base, "measure_id": mid, "p_type": ML.KINDS.get(kind, "place"), "measure_kind": kind,
                     "start_week": wk, "param_1": p1, "param_2": p2})
    write_log(d / "plan_measure_log.csv", rows)
    out = tmp_path / "o" / "demand_forecast.csv"
    log = ML.run(str(d), start, end, out=str(out))
    with open(out, encoding="utf-8") as f:
        q = {r["week"]: int(r["quantity"]) for r in csv.DictReader(f)}
    return q, log


def test_artificial_ramp_with_steady_change(tmp_path):
    """Letter §5: W10 launch 5, ramp 4 weeks 0.5, steady 9 from W12 -> W10..W14 = 3, 3, 5, 5, 9 (W09 = 0)."""
    q, log = _art(tmp_path, [("A1", "channel_launch", "2027-W10", "5", ""),
                             ("A2", "launch_ramp", "2027-W10", "4", "0.5"),
                             ("A3", "steady_level", "2027-W12", "9", "")])
    assert [q[f"2027-W{i:02d}"] for i in range(9, 15)] == [0, 3, 3, 5, 5, 9]
    t = {x["week"]: x for x in log["trace"]["COS_Serum:SG_EC"]}
    assert t["2027-W12"]["steady"]["measure_id"] == "A3" and t["2027-W12"]["ramp"]["measure_id"] == "A2"
    assert t["2027-W14"]["ramp"] is None and t["2027-W11"]["steady"] is None


def test_artificial_other_combinations(tmp_path):
    """Hand-computed: a steady change after the ramp; ratio 1.0; two steady changes in week order."""
    q, _ = _art(tmp_path, [("B1", "channel_launch", "2027-W10", "5", ""),
                           ("B2", "launch_ramp", "2027-W10", "2", "0.5"),
                           ("B3", "steady_level", "2027-W13", "7", "")])
    assert [q[f"2027-W{i:02d}"] for i in range(10, 15)] == [3, 3, 5, 7, 7]
    q, _ = _art(tmp_path, [("C1", "channel_launch", "2027-W10", "5", ""),
                           ("C2", "launch_ramp", "2027-W10", "3", "1.0")])
    assert [q[f"2027-W{i:02d}"] for i in range(9, 14)] == [0, 5, 5, 5, 5]
    q, _ = _art(tmp_path, [("D1", "channel_launch", "2027-W09", "4", ""),
                           ("D3", "steady_level", "2027-W14", "1", ""),
                           ("D2", "steady_level", "2027-W11", "6", "")])
    assert [q[f"2027-W{i:02d}"] for i in range(8, 16)] == [0, 4, 4, 6, 6, 6, 1, 1]


# ── 5：止める条件（1 条件に 1 テスト以上） ───────────────────────────────────────────────────────────────
LAUNCH = ("L", "channel_launch", "2027-W10", "5", "")
RAMP = ("R", "launch_ramp", "2027-W10", "4", "0.5")


@pytest.mark.parametrize("measures, msg", [
    ([RAMP], "channel_launch がありません"),                                                     # no launch
    ([LAUNCH, ("L2", "channel_launch", "2027-W11", "5", "")], "channel_launch が"),              # duplicate launch
    ([LAUNCH, RAMP, ("R2", "launch_ramp", "2027-W10", "2", "0.5")], "launch_ramp が"),            # two ramps
    ([LAUNCH, ("R", "launch_ramp", "2027-W11", "4", "0.5")], "channel_launch（"),                 # ramp start differs
    ([LAUNCH, ("S1", "steady_level", "2027-W12", "9", ""), ("S2", "steady_level", "2027-W12", "8", "")],
     "同じ開始週"),                                                                              # steady duplicate
    ([LAUNCH, ("S1", "steady_level", "2027-W09", "9", "")], "販売開始"),                          # steady before launch
    ([("L", "channel_launch", "2027-W30", "5", "")], "期間"),                                    # start outside period
    ([("L", "channel_launch", "2027-W10", "-1", "")], "0 以上"),                                 # negative
    ([("L", "channel_launch", "2027-W10", "x", "")], "数値ではありません"),                       # not a number
    ([LAUNCH, ("R", "launch_ramp", "2027-W10", "2.5", "0.5")], "整数"),                          # weeks not integer (lots may be: U4 の直し)
    ([("L", "channel_launch", "2027-W10", "", "")], "空欄"),                                     # blank number
    ([LAUNCH, ("R", "launch_ramp", "2027-W10", "4", "")], "param_2 が空欄"),                     # ramp ratio blank
    ([("L", "channel_launch", "2027-W10", "5", "0.5")], "param_2 を使いません"),                  # unused param_2
    ([("L", "channel_launch", "2027-WXX", "5", "")], "start_week が不正"),                       # bad week label
    ([("L", "bundle_offer", "2027-W10", "5", "")], "measure_kind"),                              # unknown kind (promo_uplift is known since stage C2)
])
def test_stop_conditions_measures(tmp_path, measures, msg):
    with pytest.raises(ML.MeasureLogError) as e:
        _art(tmp_path, measures)
    assert msg in str(e.value)


def _one_row(tmp_path, **over):
    d = tmp_path / "m"
    d.mkdir(exist_ok=True)
    shutil.copy(os.path.join(COS, "sc_tree_master.csv"), d / "sc_tree_master.csv")
    r = {"measure_id": "L", "version": "v1", "p_type": "place", "measure_kind": "channel_launch",
         "sku_id": "COS_Serum", "region": "SG_EC", "start_week": "2027-W10", "end_week": "", "param_1": "5",
         "param_2": "", "evidence_class": "assumption", "basis_note": "人工例"}
    extra = over.pop("_extra", [])
    r.update(over)
    write_log(d / "plan_measure_log.csv", [r] + extra)
    return ML.run(str(d), "2027-W08", "2027-W16", out=str(tmp_path / "o" / "demand_forecast.csv"))


@pytest.mark.parametrize("over, msg", [
    ({"end_week": "2027-W20"}, "end_week"),
    ({"evidence_class": ""}, "evidence_class が空"),
    ({"evidence_class": "guess"}, "未知の値"),
    ({"p_type": "price"}, "段 B では扱いません"),
    ({"p_type": "product"}, "段 B では扱いません"),
    ({"p_type": "people"}, "未対応"),
    ({"p_type": "promotion"}, "p_type は place"),
    ({"region": "JP_Store"}, "計画の木の市場にありません"),
    ({"sku_id": ""}, "sku_id・region が空"),
    ({"measure_id": ""}, "measure_id・version が空"),
    ({"version": ""}, "measure_id・version が空"),
    ({"_extra": [{"measure_id": "L", "version": "v1", "p_type": "place", "measure_kind": "channel_launch",
                  "sku_id": "COS_Serum", "region": "SG_Store", "start_week": "2027-W10", "end_week": "",
                  "param_1": "5", "param_2": "", "evidence_class": "assumption", "basis_note": "x"}]}, "重複しています"),
    ({"_extra": [{"measure_id": "L", "version": "v2", "p_type": "place", "measure_kind": "channel_launch",
                  "sku_id": "COS_Serum", "region": "SG_Store", "start_week": "2027-W10", "end_week": "",
                  "param_1": "5", "param_2": "", "evidence_class": "assumption", "basis_note": "x"}]}, "版が複数"),
])
def test_stop_conditions_rows(tmp_path, over, msg):
    with pytest.raises(ML.MeasureLogError) as e:
        _one_row(tmp_path, **over)
    assert msg in str(e.value)


def test_missing_columns_stop(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    shutil.copy(os.path.join(COS, "sc_tree_master.csv"), d / "sc_tree_master.csv")
    (d / "plan_measure_log.csv").write_text("measure_id,version,sku_id\nL,v1,COS_Serum\n", encoding="utf-8")
    with pytest.raises(ML.MeasureLogError) as e:
        ML.run(str(d), "2027-W08", "2027-W16", out=str(tmp_path / "o.csv"))
    assert "列が足りません" in str(e.value)


def test_cli_stops_with_code_2(tmp_path, capsys):
    d = tmp_path / "m"
    d.mkdir()
    shutil.copy(os.path.join(COS, "sc_tree_master.csv"), d / "sc_tree_master.csv")
    assert ML.main(["--model-dir", str(d), "--plan-start", "2027-W01", "--plan-end", "2027-W10"]) == 2
    assert "plan_measure_log.csv がありません" in capsys.readouterr().err
