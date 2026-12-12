# -*- coding: utf-8 -*-
"""段 D5 の調査：作業用の写しで、費用の前提の 4 条件・施策と費用の対応・既存の変換を試す（読むだけ・書くのは output/ の下）。

    python docs/development/WOM_DemandPlanning_StepD5_Survey_appendix/probe.py

元：output/demand_stepD1/ws（変えない）→ 写し：output/demand_stepD5_survey/ws。
結果：この付録のフォルダの conditions.csv・cost_rows_ops.csv・ad_cost_by_node.csv・probe_log.txt。
"""
import csv, gzip, json, os, shutil, sys, io
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, REPO)
from wom.cockpit import cases as C, case_runner as R, compare_view_model as V
from wom.strategy import StrategyError, sheets as SH, rules as RU, convert as CV

SRC = os.path.join(REPO, "output", "demand_stepD1", "ws")
WS = os.path.join(REPO, "output", "demand_stepD5_survey", "ws")
LOG = []


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOG.append(s)


def fc_text(cid):
    p = os.path.join(C.case_dir(WS, cid), "inputs", C.FIXED_COST_FILE)
    return open(p, encoding="utf-8").read() if os.path.exists(p) else None


def run(cid):
    rec = R.run_case(WS, cid)
    say(f"  run {cid}: {rec['state']} {rec.get('reason', '')}")
    return rec


def compare_read(base, alt):
    rec = R.compare_cases(WS, base, alt)
    d = os.path.join(WS, "compare", f"{base}__{alt}")
    fc = list(csv.DictReader(open(os.path.join(d, "fixed_cost_breakeven.csv"), encoding="utf-8")))
    lot = list(csv.DictReader(open(os.path.join(d, "money_diff_by_lot.csv"), encoding="utf-8")))
    cv = V.comparison(WS, base, alt)
    return rec, fc, sum(float(r["p0_diff"]) for r in lot), cv


def main():
    if os.path.exists(WS):
        shutil.rmtree(WS)
    shutil.copytree(SRC, WS)
    say("写し:", WS)
    # ── 準備：C06 = C04 + 販促 P01（D4 の例 A と同じ行） ──
    c6 = C.copy_case(WS, "C04", "X 直営店の販促（費用の調査）")
    row = {"measure_id": "P01", "version": "v1", "p_type": "promotion", "measure_kind": "promo_uplift",
           "sku_id": "COS_Serum", "region": "SG_Store", "start_week": "2027-W30", "end_week": "2027-W33",
           "param_1": "1.5", "param_2": "", "evidence_class": "assumption", "basis_note": "画面から加えた仮定"}
    r = C.add_measure_rows(WS, c6, [row])
    say(f"{c6} = C04 + P01: total_lots {r.get('total_lots')}")
    run(c6)

    # ── 問い 1：既存の変換の費用の経路 ──
    fx = list(csv.DictReader(open(os.path.join(C.open_workspace(WS)["source_model"], "ppc_fx_rate.csv"), encoding="utf-8")))
    weeks = RU.week_range("2027-W30", "2027-W33")
    rate = RU.fx_rate_for_weeks(fx, "SGD", "JPY", weeks)
    yen = RU.dec("200", "v") * rate
    say(f"問い1: rules.fx_rate_for_weeks(SGD→JPY, W30〜W33) = {rate}; 200 SGD/週 → {yen} JPY/週")
    sheets_dir = os.path.join(REPO, "docs", "development", "WOM_Promo_Convert_Slice1_appendix", "sheets")
    cat = SH.read_catalog()
    sh = SH.read_sheets(sheets_dir, cat)
    # cost-only campaign: drop the demand row in memory
    sh2 = json.loads(json.dumps(sh))
    sh2["measures"] = [m for m in sh2["measures"] if m["measure_type"] != SH.T_DEMAND] \
        if isinstance(sh2.get("measures"), list) else sh2["measures"]
    try:
        if isinstance(sh2.get("measures"), list):
            SH.select_plan(sh2, "P_PROMO_MID")
            say("問い1: 費用だけのキャンペーン → 止まらない")
        else:
            say("問い1: sheets の形が想定と違う", type(sh2.get("measures")))
    except StrategyError as e:
        say("問い1: 費用だけのキャンペーン →", e)
    for cid in ("C02", c6):
        try:
            pc = CV.plan_changes(WS, cid, "P_PROMO_MID", sheets_dir, C.open_workspace(WS)["source_model"])
            say(f"問い1: convert の検査（{cid}・施策の記録の案）→ 止まらない。需要を書く {pc['demand']['changed']}、"
                f"費用の行 {[x['cost_item'] for x in pc['cost']['new']]}")
        except StrategyError as e:
            say(f"問い1: convert の検査（{cid}）→ 止まる：", str(e)[:200])
    c_conv = C.copy_case(WS, "C02", "変換を施策の記録の案へ（調査）")
    try:
        CV.convert(WS, c_conv, "P_PROMO_MID", sheets_dir, C.open_workspace(WS)["source_model"])
        say(f"問い1: convert（{c_conv}＝C02 の写し）→ 書いた。状態 {C.status(WS, c_conv)['state']}")
        rec = R.run_case(WS, c_conv)
        say(f"問い1: その案を実行 → {rec['state']}：{json.dumps(rec.get('stages', [])[-1:], ensure_ascii=False)[:400]}")
    except Exception as e:
        say("問い1: convert →", type(e).__name__, str(e)[:200])

    # ── 問い 2・4：4 条件 ──
    base_row = {"cost_item": "promo_campaign_add", "entity": "E_SG", "paid_start_week": "2027-W30",
                "paid_end_week": "2027-W33", "currency": "JPY", "display_name": "追加の販促費（P01）",
                "count_outside_report": "",
                "note": f"{CV.TAG}; campaign=P01; measure=P01; version=v1; 200 SGD/週 × {rate} JPY/SGD"}
    conds = [("a", "行なし", None), ("b", "空欄（未設定）", ""), ("c", "明示の 0 円", "0"), ("d", "正の金額", str(yen))]
    out = []
    for key, label, amt in conds:
        if amt is None:
            C.set_fixed_cost(WS, c6, clear=True)
        else:
            C.set_fixed_cost(WS, c6, rows=[dict(base_row, weekly_amount=amt)])
        st_case = C.status(WS, c6)["state"]
        st_cmp_before = R.compare_status(WS, "C04", c6)
        rec, fc, lot_sum, cv = compare_read("C04", c6)
        item = [x for x in fc if x["cost_item"]]
        x = item[0] if item else fc[0]
        money = cv["money"]
        tot = [r for r in money["fixed_cost"] if r.get("cost_item") == "合計"]
        t = tot[0] if tot else {}
        summ = C.input_summary(WS, c6)["fixed_cost"]
        out.append({"cond": key, "label": label, "case_state_after_set": st_case,
                    "compare_state_after_set": st_cmp_before,
                    "P0_base(report)": rec["P0_base"], "P0_alt(report)": rec["P0_alt"], "delta_P0(report)": rec["delta_P0"],
                    "D2b_full_P0_diff(money_diff_by_lot)": round(lot_sum),
                    "fc.weekly_amount_alt": x.get("weekly_amount_alt", ""), "fc.W_alt": x.get("W_alt", ""),
                    "fc.cost_alt": x.get("cost_alt", ""), "fc.P_after_alt": x.get("P_after_alt", ""),
                    "fc.delta_P_after": x.get("delta_P_after", ""), "fc.boundary": x.get("boundary", ""),
                    "fc.note": x.get("note", ""),
                    "screen.total.cost_alt": t.get("cost_alt", ""), "screen.total.delta_P_after": t.get("delta_P_after", ""),
                    "screen.unset_costs": "|".join(money["unset_costs"]), "screen.ranking": money["ranking"],
                    "input_summary": json.dumps(summ, ensure_ascii=False)})
        say(f"条件 {key}（{label}）: 案 {st_case}、設定直後の比較 {st_cmp_before}；P0 差 {rec['delta_P0']:,.0f}；"
            f"D2b {lot_sum:,.0f}；cost_alt {x.get('cost_alt')!r}；控除後の差 {x.get('delta_P_after')!r}；"
            f"画面の順位 {money['ranking']}")
    with open(os.path.join(HERE, "conditions.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)

    # ── 問い 2.3：売上比の広告費（vc_money_lines、販促の週） ──
    agg = defaultdict(float)
    for cid in ("C04", c6):
        with gzip.open(os.path.join(C.case_dir(WS, cid), "run", "vc", "vc_money_lines.csv.gz"), "rt", encoding="utf-8") as f:
            for l in csv.DictReader(f):
                if l["product"] == "COS_Serum" and l["kind"] == "expense" and l["scope"] == "external" \
                        and "2027-W28" <= l["week"] <= "2027-W35" and l["valued"] == "1" and "group" in l["basis"]:
                    agg[(cid, l["node"], l["price_type"], l["family"])] += float(l["amt_hq"] or 0)
    keys = sorted({k[1:] for k in agg})
    with open(os.path.join(HERE, "ad_cost_by_node.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["node", "price_type", "family", "C04_JPY", f"{c6}_JPY", "diff_JPY"])
        for k in keys:
            a, b = agg[("C04",) + k], agg[(c6,) + k]
            w.writerow(list(k) + [round(a), round(b), round(b - a)])
            say(f"問い2.3: {k}: C04 {a:,.0f} → {c6} {b:,.0f}（{b - a:+,.0f}）")

    # ── 問い 3：複製・版の更新・除外（条件 d の行が C06 にある状態から） ──
    ops = []
    before6 = fc_text(c6)
    c7 = C.copy_case(WS, c6, "複製（費用の調査）")
    ops.append({"op": "複製 copy_case", "case": c7, "fixed_cost_in_case_json": C.read_case(WS, c7)["inputs"].get("fixed_cost"),
                "fixed_cost_same_as_parent": fc_text(c7) == before6, "measure_version": "", "cost_tag": json.dumps(
                    [CV.tag_of(r["note"]) for r in csv.DictReader(io.StringIO(fc_text(c7) or ""))], ensure_ascii=False)})
    res = C.set_measure_values(WS, c7, {"P01": {"param_1": "1.25"}})
    ml = {r["measure_id"]: r for r in csv.DictReader(open(os.path.join(C.case_dir(WS, c7), "model", C.MEASURE_LOG), encoding="utf-8"))}
    ops.append({"op": "版の更新 set_measure_values（P01 倍率 1.5→1.25）", "case": c7,
                "fixed_cost_in_case_json": C.read_case(WS, c7)["inputs"].get("fixed_cost"),
                "fixed_cost_same_as_parent": fc_text(c7) == before6, "measure_version": ml["P01"]["version"],
                "cost_tag": json.dumps([CV.tag_of(r["note"]) for r in csv.DictReader(io.StringIO(fc_text(c7)))], ensure_ascii=False)})
    C.remove_measure_rows(WS, c6, ["P01"])
    ml6 = [r["measure_id"] for r in csv.DictReader(open(os.path.join(C.case_dir(WS, c6), "model", C.MEASURE_LOG), encoding="utf-8"))]
    ops.append({"op": "除外 remove_measure_rows（P01）", "case": c6,
                "fixed_cost_in_case_json": C.read_case(WS, c6)["inputs"].get("fixed_cost"),
                "fixed_cost_same_as_parent": fc_text(c6) == before6, "measure_version": "P01 in log: %s" % ("P01" in ml6),
                "cost_tag": json.dumps([CV.tag_of(r["note"]) for r in csv.DictReader(io.StringIO(fc_text(c6)))], ensure_ascii=False)})
    for o in ops:
        say("問い3:", o)
    run(c6)
    rec, fc, lot_sum, cv = compare_read("C04", c6)
    x = [r for r in fc if r["cost_item"]][0]
    say(f"問い3: 除外の後に実行・並べる：P0 差 {rec['delta_P0']:,.0f}、D2b {lot_sum:,.0f}、"
        f"cost_alt {x['cost_alt']}、控除後の差 {x['delta_P_after']}、需要の差の行 "
        f"{len(list(csv.DictReader(open(os.path.join(WS, 'compare', f'C04__{c6}', 'demand_attribution.csv'), encoding='utf-8'))))}")
    ops.append({"op": "除外の後に実行・並べる", "case": c6, "fixed_cost_in_case_json": "",
                "fixed_cost_same_as_parent": "", "measure_version": f"P0 差 {rec['delta_P0']:.0f}",
                "cost_tag": f"cost_alt {x['cost_alt']}; delta_P_after {x['delta_P_after']}; D2b {lot_sum:.0f}"})
    with open(os.path.join(HERE, "cost_rows_ops.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(ops[0]))
        w.writeheader()
        w.writerows(ops)
    open(os.path.join(HERE, "probe_log.txt"), "w", encoding="utf-8").write("\n".join(LOG) + "\n")


if __name__ == "__main__":
    main()
