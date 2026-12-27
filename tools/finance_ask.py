# -*- coding: utf-8 -*-
"""計画の弱点を問う（案は決めない。設計 `requests/WOM_DecisionQuestions_Design_v0.1.md`）。

    python -m tools.finance_ask --facts facts.json --answers answers.csv --out <フォルダ>
    python -m tools.finance_ask --blind-csv docs/development/WOM_JudgmentTrial_BlindCases/inputs.csv --sheet 1 \
        --weeks 104 --life-weeks 260 [--answers answers.csv] --out <フォルダ>

人の答え（CSV）の列：item, case, value, amount, note。項目は wom.finance.ask.ITEMS。空欄・ファイル無しは「未設定」。
出力：ask_report.txt（1 枚の文）・ask_result.json。同じ入力なら出力はバイト単位で同じ。入力ファイルは書き換えない。
終了コード：0 ＝ 出した、2 ＝ 入力で止めた（知らない値・足りない事実）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

from wom.finance import FinanceError
from wom.finance import ask as A


def _hash(paths):
    out = {}
    for p in paths:
        if p and os.path.exists(p):
            with open(p, "rb") as f:
                out[p] = hashlib.sha256(f.read()).hexdigest()
    return out


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--facts", help="事実の表（JSON。choose.py の事実の表に、wom/finance/ask.py の冒頭の項目を足したもの）")
    src.add_argument("--blind-csv", help="選び方の照合の問題の表（inputs.csv の形）")
    ap.add_argument("--sheet", help="--blind-csv の問題の番号")
    ap.add_argument("--weeks", type=int, help="--blind-csv の評価期間の週数（得を数えた期間）")
    ap.add_argument("--life-weeks", type=int, help="--blind-csv の設備を使う週数（償却の期間）")
    ap.add_argument("--answers", help="人の答え（CSV）。省くと全部の項目が未設定")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    ins = [a.facts, a.blind_csv, a.answers]
    before = _hash(ins)
    try:
        if a.facts:
            with open(a.facts, encoding="utf-8") as f:
                facts = json.load(f)
        else:
            miss = [k for k in ("sheet", "weeks", "life_weeks") if getattr(a, k) is None]
            if miss:
                raise FinanceError("--blind-csv には " + "・".join("--" + m.replace("_", "-") for m in miss) + " が要る")
            facts = A.facts_from_blind(A.read_blind_csv(a.blind_csv, a.sheet), a.weeks, a.life_weeks)
        answers = A.read_answers(a.answers, facts)
        out = A.ask(facts, answers)
    except FinanceError as e:
        print(f"止めた：{e}")
        return 2
    os.makedirs(a.out, exist_ok=True)
    text = A.report_text(out)
    with open(os.path.join(a.out, "ask_report.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    with open(os.path.join(a.out, "ask_result.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")
    after = _hash(ins)
    print(text)
    print("入力：変えていない" if before == after else "入力：変わった（要確認）")
    return 0 if before == after else 1


if __name__ == "__main__":
    sys.exit(main())
