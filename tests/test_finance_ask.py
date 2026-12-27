# -*- coding: utf-8 -*-
"""計画の弱点を問う（wom.finance.ask）の受入 E1〜E9。

依頼書 `requests/RequestLetter_WOM_DecisionQuestions_to_CodeKun.md` §3。E1〜E4 は、照合の問題用紙
`docs/development/WOM_JudgmentTrial_BlindCases/inputs.csv` を読むだけで使う（単位は万円）。
E1〜E4 は実装の確認で、選び方が正しい証拠ではない（この 3 問を見て作ったカードのため）。
"""
import csv
import hashlib
import json
import os

import pytest

from wom.finance import FinanceError
from wom.finance import ask as A

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLIND = os.path.join(ROOT, "docs", "development", "WOM_JudgmentTrial_BlindCases", "inputs.csv")
LOW, HIGH = "低い見積もり", "高い見積もり"


def facts(sheet):
    return A.facts_from_blind(A.read_blind_csv(BLIND, sheet), weeks=104, life_weeks=260)


def answers_file(tmp_path, rows, name="answers.csv"):
    p = tmp_path / name
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item", "case", "value", "amount", "note"])
        for r in rows:
            w.writerow(list(r) + [""] * (5 - len(r)))
    return str(p)


def run(sheet, tmp_path=None, rows=()):
    f = facts(sheet)
    ans = A.read_answers(answers_file(tmp_path, rows) if rows else None, f)
    out = A.ask(f, ans)
    return out, A.report_text(out)


def warn(out, card, case=None):
    return [w for w in out["warnings"] if w["card"] == card and (case is None or w.get("case") == case)]


def items(out):
    return [q["item"] for q in out["questions"]]


BANNED = ("お勧め", "おすすめ", "選ぶ", "選んだ", "選びます")


def no_choice(out, text):
    assert not any(b in text for b in BANNED)
    assert out["human_decision"] == {"case": "", "reason": "", "change_conditions": ""}


# ---------------------------------------------------------------- E1
def test_e1_problem1_duration_104(tmp_path):
    out, text = run("1", tmp_path, [("duration", "", "104")])
    j8 = warn(out, "J8", "2")[0]
    assert j8["payback"] == {"expected": [79, 95], "down": [186, 240]}
    assert j8["warn"] is True
    assert "回収 79〜95 週（見込み）、186〜240 週（2 割減）" in j8["text"]
    assert "見込みでは 104 週に収まる" in j8["text"] and "2 割減で、続く長さ 104 週を超える" in j8["text"]
    assert "費用にし終えていない投資 3,120〜3,600" in j8["text"]
    assert "after_use" in items(out)
    # 資金：高い見積もりだけ 300 超える → 超える恐れ、外さない
    assert out["cannot_keep"] == []
    risk = out["at_risk"][0]
    assert risk["case"] == "2" and "高い見積もりだけ 300 超える" in risk["text"] and "超える恐れ（外さない）" in risk["text"]
    assert any(c == "2" for c, _ in out["boundaries"][LOW]["expected"])
    # 応援班：高い見積もりだけ J6（失う 2,264 ＞ 得 1,536）
    j6 = warn(out, "J6", "1")[0]
    assert j6["estimates"] == [HIGH]
    assert "失う 2,264 ＞ 見込みどおりの得 1,536" in j6["text"]
    no_choice(out, text)


# ---------------------------------------------------------------- E2
def test_e2_problem2_duration_unset():
    out, text = run("2")
    assert items(out)[0] == "duration"
    j8 = warn(out, "J8", "1")[0]
    assert j8["payback"] == {"expected": [46, 80], "down": [95, 336]}
    assert "続く長さが未設定のため、比べられない" in j8["text"]
    j7 = warn(out, "J7")
    assert j7 and out["boundaries"][LOW]["top_expected"] == ["1"] and out["boundaries"][HIGH]["top_expected"] == ["2"]
    no_choice(out, text)


# ---------------------------------------------------------------- E3
def test_e3_problem3():
    out, text = run("3")
    j6 = warn(out, "J6", "1")[0]
    assert j6["estimates"] == [LOW, HIGH]
    assert "失う 1,260〜1,468 ＞ 見込みどおりの得 1,040〜832" in j6["text"]
    assert warn(out, "J6", "2") == []
    assert "brand_quality" in items(out)
    no_choice(out, text)


# ---------------------------------------------------------------- E4
@pytest.mark.parametrize("sheet", ["1", "2", "3"])
def test_e4_header_and_question_limit(sheet):
    out, text = run(sheet)
    assert out["status"] == "まだ決められない"
    assert "■ 見出し：まだ決められない" in text
    assert 1 <= len(out["questions"]) <= 5
    assert "other_conditions" in items(out)
    no_choice(out, text)


# ---------------------------------------------------------------- E5
def test_e5_after_use_with_expected_gross(tmp_path):
    out, text = run("1", tmp_path, [("duration", "", "104"), ("after_use", "2", "ある", "50")])
    j8 = warn(out, "J8", "2")[0]
    assert "必要な週の粗利 40.0〜46.1、見込み 50.0" in j8["text"]
    assert "費用にし終えていない投資" not in j8["text"]
    assert "after_use" not in items(out)
    assert all(x["item"] != "after_use" for x in out["more_unset"])


# ---------------------------------------------------------------- E6
def test_e6_brand_cannot_keep(tmp_path):
    out, text = run("3", tmp_path, [("brand_quality", "2", "守れない")])
    assert [x["case"] for x in out["cannot_keep"]] == ["2"]
    assert out["cannot_keep"][0]["card"] == "J9"
    for b in out["boundaries"].values():
        assert all(c != "2" for c, _ in b["expected"] + b["down"])
    assert "brand_quality" in items(out)                    # 案1 はまだ未設定
    q = next(q for q in out["questions"] if q["item"] == "brand_quality")
    assert q["cases"] == ["1"]


# ---------------------------------------------------------------- E7
FULL = {
    "1": [("duration", "", "104"), ("demand_outlook", "", "現状維持"), ("after_use", "2", "ない"),
          ("brand_quality", "1", "守れる"), ("brand_quality", "2", "守れる"),
          ("trial", "1", "該当しない"), ("trial", "2", "該当しない"), ("other_conditions", "", "ない")],
    "2": [("duration", "", "期限なし"), ("demand_outlook", "", "強い"),
          ("brand_quality", "1", "守れる"), ("brand_quality", "2", "条件つき"),
          ("trial", "1", "該当しない"), ("trial", "2", "該当しない"), ("other_conditions", "", "ない")],
    "3": [("duration", "", "104"), ("demand_outlook", "", "弱い"),
          ("brand_quality", "1", "守れる"), ("brand_quality", "2", "守れる"),
          ("trial", "1", "一度に広げる案"), ("trial", "2", "試す案"), ("other_conditions", "", "ない")],
}


@pytest.mark.parametrize("sheet", ["1", "2", "3"])
def test_e7_all_answered(tmp_path, sheet):
    out, text = run(sheet, tmp_path, FULL[sheet])
    assert out["questions"] == [] and out["more_unset"] == []
    assert out["status"] == "人が選べる状態"
    assert "■ 見出し：人が選べる状態" in text
    no_choice(out, text)


def test_e7_long_duration_needs_no_after_use(tmp_path):
    rows = [r for r in FULL["1"] if r[0] not in ("duration", "after_use")] + [("duration", "", "260")]
    out, _ = run("1", tmp_path, rows)
    assert out["status"] == "人が選べる状態"


# ---------------------------------------------------------------- E8
@pytest.mark.parametrize("row", [
    ("brand_quality", "1", "問題なし"), ("other_conditions", "", "問題なし"), ("other_conditions", "", "特になし"),
    ("demand_outlook", "", "普通"), ("duration", "", "2年"), ("duration", "", "0"),
    ("after_use", "2", "ある"), ("after_use", "1", "ない"), ("trial", "0", "試す案"),
    ("unknown_item", "", "x"), ("brand_quality", "9", "守れる"),
])
def test_e8_unknown_values_stop(tmp_path, row):
    with pytest.raises(FinanceError):
        run("1", tmp_path, [row])


def test_e8_duplicate_stops(tmp_path):
    with pytest.raises(FinanceError):
        run("1", tmp_path, [("duration", "", "104"), ("duration", "", "52")])


def test_e8_blank_is_unset_question(tmp_path):
    out, _ = run("1", tmp_path, [("duration", "", ""), ("brand_quality", "1", ""), ("other_conditions", "", "")])
    assert {"duration", "brand_quality", "other_conditions"} <= set(items(out))
    assert out["status"] == "まだ決められない"


# ---------------------------------------------------------------- E9
def test_e9_byte_identical_and_inputs_unchanged(tmp_path):
    from tools import finance_ask as T
    ans = answers_file(tmp_path, [("duration", "", "104"), ("other_conditions", "", "初めての取引先")])
    h = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
    before = (h(BLIND), h(ans))
    outs = []
    for k in ("a", "b"):
        d = str(tmp_path / k)
        assert T.main(["--blind-csv", BLIND, "--sheet", "1", "--weeks", "104", "--life-weeks", "260",
                       "--answers", ans, "--out", d]) == 0
        outs.append([open(os.path.join(d, n), "rb").read() for n in ("ask_report.txt", "ask_result.json")])
    assert outs[0] == outs[1]
    assert (h(BLIND), h(ans)) == before
    j = json.loads(outs[0][1])
    assert j["human_decision"]["case"] == ""
    assert any(w["card"] == "J11" for w in j["warnings"])


def test_cli_stops_on_unknown_value(tmp_path):
    from tools import finance_ask as T
    ans = answers_file(tmp_path, [("brand_quality", "1", "問題なし")])
    assert T.main(["--blind-csv", BLIND, "--sheet", "1", "--weeks", "104", "--life-weeks", "260",
                   "--answers", ans, "--out", str(tmp_path / "o")]) == 2
    assert not os.path.exists(tmp_path / "o" / "ask_report.txt")


# ---------------------------------------------------------------- 計算の小さな確認
def test_payback_rounds_up_and_cannot_recover():
    assert A.payback_weeks(100, 12, 2) == 10
    assert A.payback_weeks(101, 12, 2) == 11
    assert A.payback_weeks(100, 10, 10) is None


def test_demand_boundary_problem3():
    out, text = run("3")
    fc = out["boundaries"][LOW]["first_change"]
    assert fc["from"] == ["1"] and fc["to"] == ["2"] and fc["pct"] == 7.4
    assert "直線で結んだ目安" in text


def test_facts_mismatch_stops():
    f = facts("1")
    f["cases"][2]["est"][LOW]["unrecovered"] = 1.0
    with pytest.raises(FinanceError):
        A.ask(f, A.read_answers(None, f))
