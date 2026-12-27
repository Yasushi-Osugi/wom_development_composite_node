# -*- coding: utf-8 -*-
"""計画の弱点を問う：問題 1〜3 の出力の実物を作る（報告 `WOM_DecisionQuestions_Report.md` 用）。

    python docs/development/WOM_DecisionQuestions_appendix/run_examples.py <出力フォルダ>

入力は照合の問題用紙 `docs/development/WOM_JudgmentTrial_BlindCases/inputs.csv`（読むだけ）。
  p1・p2・p3：人の答えなし（全部の項目が未設定）
  p1_duration104：問題 1 に「続く長さ 104 週」だけを書いたもの（受入 E1）
  p1_after_use50：さらに新しいラインの使い道「ある」、週の粗利の見込み 50（受入 E5）
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, ROOT)
from tools import finance_ask as T  # noqa: E402

BLIND = os.path.join(ROOT, "docs", "development", "WOM_JudgmentTrial_BlindCases", "inputs.csv")
RUNS = [("p1", "1", []), ("p2", "2", []), ("p3", "3", []),
        ("p1_duration104", "1", [("duration", "", "104")]),
        ("p1_after_use50", "1", [("duration", "", "104"), ("after_use", "2", "ある", "50")])]


def main(out):
    rc = 0
    for name, sheet, rows in RUNS:
        d = os.path.join(out, name)
        os.makedirs(d, exist_ok=True)
        args = ["--blind-csv", BLIND, "--sheet", sheet, "--weeks", "104", "--life-weeks", "260", "--out", d]
        if rows:
            p = os.path.join(d, "answers.csv")
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                w = csv.writer(f, lineterminator="\n")
                w.writerow(["item", "case", "value", "amount", "note"])
                for r in rows:
                    w.writerow(list(r) + [""] * (5 - len(r)))
            args += ["--answers", p]
        print(f"===== {name}")
        rc |= T.main(args)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
