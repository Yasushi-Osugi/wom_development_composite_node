# -*- coding: utf-8 -*-
"""選び方の照合：問題用紙 3 枚を、大杉さんの答えの後に、機械（wom.finance.choose）に選ばせる。

    python docs/development/WOM_JudgmentTrial_BlindCases/run_blind_cases.py --check   入力の計算だけ確かめる（選ばない）
    python docs/development/WOM_JudgmentTrial_BlindCases/run_blind_cases.py           選ぶ（答えの用紙が埋まるまで止まる）

入力は inputs.csv（単位：万円。2 年 = 104 週）。規則 1・2（J6・J7、仮）は両方使う。答えを見た後に、入力とこの手順を変えない。
"""
import csv, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..")))
sys.stdout.reconfigure(encoding="utf-8")
WEEKS, LIFE, MAN = 104, 260, 10000
ESTS = {"低い見積もり": "low", "高い見積もり": "high"}


def load():
    with open(os.path.join(HERE, "inputs.csv"), encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def numbers(r, e):
    """費用・得・2 割減のときの得・必要な資金（万円）。"""
    n = lambda k: float(r[k])
    cost = n("weekly_" + e) * WEEKS + n("invest_" + e) * WEEKS / LIFE
    return {"cost": cost, "gain": n("gross") - cost, "down": n("gross_down") - cost, "fund": n("fund_" + e)}


def facts(rows):
    cases = []
    for r in rows:
        est = {}
        for name, e in ESTS.items():
            v = numbers(r, e)
            est[name] = {"gain": v["gain"] * MAN, "loss": -v["down"] * MAN, "F": v["fund"] * MAN,
                         "continuing_cost": v["cost"] * MAN}
        cases.append({"case": r["option"], "name": r["name"], "deliveries": {}, "reasons": [],
                      "stop_weeks": int(r["stop_weeks"]), "est": est})
    return {"base": "0", "estimates": list(ESTS), "credit_capacity": float(rows[0]["fund_limit"]) * MAN,
            "min_delivered": {}, "shock": {"rate": 20, "computed": True, "reasons": []}, "bracket": {}, "cases": cases}


def main():
    rows = load()
    sheets = sorted({r["sheet"] for r in rows})
    if "--check" in sys.argv:
        for r in rows:
            for name, e in ESTS.items():
                v = numbers(r, e)
                print(r["sheet"], r["option"], r["name"], name, {k: round(x, 1) for k, x in v.items()})
        return 0
    answers = open(os.path.join(HERE, "Answer_Sheet.md"), encoding="utf-8").read()
    got = re.findall(r"^- 選んだ案[：:][ 　]*(\S.*)$", answers, re.M)
    if len(got) != len(sheets):
        print(f"止めた：答えの用紙が埋まっていない（{len(got)}／{len(sheets)}）。先に大杉さんの答えを書いてコミットする")
        return 1
    from wom.finance import choose as CH
    rules = {"rule1": True, "rule2": True, "status": {k: "仮" for k in CH.RULE_KEYS}}
    text = ""
    for s, a in zip(sheets, got):
        text += f"===== 問題 {s}（大杉さんの答え：{a}）\n" + CH.report_text(CH.choose(facts([r for r in rows if r["sheet"] == s]), rules))
    with open(os.path.join(HERE, "machine_result.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
