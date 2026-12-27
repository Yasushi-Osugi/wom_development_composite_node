# -*- coding: utf-8 -*-
"""
財務層 第 2 段 段 4：カードを当てて、案を選ぶ（依頼書 段 4、受入 D1〜D7 のうち、事実の表で確かめる分）。
実データの確認（D1〜D3・D4・D7）は docs/development/WOM_FinancialLayer_Stage2_JudgmentTrial_appendix/stage4_run.py。
D1〜D3 は実装の確認で、規則が正しい証拠ではない（同じ例を見て作った規則）。
"""
import copy

import pytest

from wom.finance import FinanceError
from wom.finance import choose as CH

RULES = {"rule1": True, "rule2": True, "status": {k: "仮" for k in CH.RULE_KEYS}}
E0, E15 = "中・割増0%", "中・割増15%"


def est(gain, loss, F=0.0, cc=0.0, weekly=None, weeks=0):
    rc = (weekly or 0) * weeks
    return {"gain": gain, "loss": loss, "F": F, "continuing_cost": cc, "raise_weekly": weekly, "raise_weeks": weeks,
            "gain_before_raise": gain + rc, "gain_before_raise_shock": -loss + rc}


def case(cid, name, e0, e15, stop=0, deliveries=None):
    return {"case": cid, "name": name, "reasons": [], "deliveries": deliveries or {}, "stop_weeks": stop,
            "est": {E0: e0, E15: e15}}


def facts(*cases, cap=5_000_000.0):
    return {"base": "C01", "estimates": [E0, E15], "credit_capacity": cap, "min_delivered": {},
            "shock": {"rate": 20, "computed": True, "reasons": []}, "bracket": {}, "cases": list(cases)}


NONE = case("C01", "増産しない", est(0, 0), est(0, 0))
# 中の水準（D1 の値。保有費・償却・その他の固定費 0）
MID = facts(NONE,
            case("C02", "全期間", est(5_323_768, 6_920_000, cc=6_920_000, weekly=40_000, weeks=173),
                 est(5_323_768, 6_920_000, cc=6_920_000, weekly=40_000, weeks=173), stop=4),
            case("C03", "88週", est(8_723_768, 3_520_000, cc=3_520_000, weekly=40_000, weeks=88),
                 est(8_195_768, 4_048_000, cc=4_048_000, weekly=46_000, weeks=88), stop=4))


def test_d1_mid_picks_88_weeks_and_rule1_drops_the_full_period():
    out = CH.choose(MID, RULES)
    assert out["decision"] == "C03"
    d = {x["case"]: x["reasons"] for x in out["dropped"]}
    assert any("規則 1" in r and "6,920,000" in r and "5,323,768" in r for r in d["C02"])
    assert out["cards"][:4] == ["J5", "J2", "J4", "J6"] and "J1" in out["cards"]
    assert any("仮の規則" in r for r in out["rules"])
    assert "仮の規則" in CH.report_text(out)


def test_d6_all_raise_cases_fail_then_no_raise_and_if_that_fails_return():
    f = copy.deepcopy(MID)
    for c in f["cases"][1:]:
        for e in c["est"].values():
            e["F"] = 9_000_000.0                        # 資金枠を超える
    out = CH.choose(f, RULES)
    assert out["decision"] == "C01"
    f["min_delivered"] = {"COS_Cream": 1700}            # 増産しない案も条件を外れる
    f["cases"][0]["deliveries"] = {"COS_Cream": 1680}
    for c in f["cases"][1:]:
        c["deliveries"] = {"COS_Cream": 1768}
    out = CH.choose(f, RULES)
    assert out["decision"] == CH.RETURN and out["missing"]


def test_d5_first_place_flips_within_the_estimate_range_j3_picks_lower_continuing_cost():
    f = facts(NONE,
              case("C02", "A", est(1_000_000, 0, cc=900_000), est(700_000, 0, cc=900_000), stop=4),
              case("C03", "B", est(900_000, 0, cc=500_000), est(800_000, 0, cc=600_000), stop=8))
    out = CH.choose(f, RULES)
    assert out["decision"] == "C03"
    assert "J3" in out["cards"] and "J7" in out["cards"]
    assert any("J3" in x for x in out["log"])
    # 規則 2 を使わない設定では、選ばない
    out = CH.choose(f, dict(RULES, rule2=False))
    assert out["decision"] == CH.RETURN


def test_d5_same_continuing_cost_then_shorter_stop_weeks_and_unset_returns():
    f = facts(NONE,
              case("C02", "A", est(1_000_000, 0, cc=500_000), est(700_000, 0, cc=500_000), stop=8),
              case("C03", "B", est(900_000, 0, cc=500_000), est(800_000, 0, cc=500_000), stop=4))
    assert CH.choose(f, RULES)["decision"] == "C03"
    f["cases"][2]["stop_weeks"] = None
    out = CH.choose(f, RULES)
    assert out["decision"] == CH.RETURN and "未設定" in out["missing"][0]


@pytest.mark.parametrize("what", ["credit", "shock", "cost"])
def test_d4_a_missing_value_returns_to_a_human(what):
    f = copy.deepcopy(MID)
    if what == "credit":
        f["credit_capacity"] = None
    elif what == "shock":
        f["shock"] = {"rate": 20, "computed": False, "reasons": []}
    else:
        f["estimates"] = []
    out = CH.choose(f, RULES)
    assert out["decision"] == CH.RETURN
    word = {"credit": "資金枠", "shock": "下振れ", "cost": "見積もり"}[what]
    assert any(word in m for m in out["missing"])


def test_d7_same_facts_same_output():
    a, b = CH.choose(copy.deepcopy(MID), RULES), CH.choose(copy.deepcopy(MID), RULES)
    assert CH.report_text(a) == CH.report_text(b)


def test_boundaries_and_review_conditions():
    out = CH.choose(MID, RULES)
    assert out["first_break"] is not None
    assert any("P09" in x["premise"] for x in out["boundaries"])
    assert out["review"]


def test_no_raise_chosen_lists_only_the_conditions_that_fail_now():
    f = copy.deepcopy(MID)
    for e in f["cases"][2]["est"].values():          # 88 週は資金枠だけで外れる
        e["F"] = 5_650_156.0
    out = CH.choose(f, RULES)
    assert out["decision"] == "C01"
    prem = [x["premise"] for x in out["boundaries"]]
    assert "C03 の資金枠" in prem and "C03 の確保費の週額" not in prem     # 規則 1 は満たしている
    assert "C02 の確保費の週額" in prem                                   # 全期間は規則 1 で外れる
    # 全期間は週額 40,000 → 35,387 円（11.5%）、88 週は資金枠 5,650,156 円（13%）。近いのは全期間
    assert out["first_break"]["premise"] == "C02 が戻る条件"
    assert "-0 円" not in CH.report_text(out)


def test_rules_file(tmp_path):
    p = tmp_path / CH.RULES_FILE
    p.write_text("key,value,status,note\nrule1_loss_le_gain,on,仮,\nrule2_tie_by_estimate_range,off,仮,\n",
                 encoding="utf-8")
    r = CH.read_rules(str(p))
    assert r["rule1"] and not r["rule2"]
    p.write_text("key,value,status,note\nrule1_loss_le_gain,on,仮,\n", encoding="utf-8")
    with pytest.raises(FinanceError):
        CH.read_rules(str(p))
