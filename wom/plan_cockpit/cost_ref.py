# -*- coding: utf-8 -*-
"""
案の追加費用の参照先（第 2 段 A の設計 §5）。どの案がどのファイルの費用を使うかを、読む側が必ず書く。

    REF_CASE  案の費用     案の作業の inputs/fixed_cost.csv（束の候補、基準の案）
    REF_PLAN  計画の費用   計画のフォルダの cost.csv（今の 5 画面の計画の案。plan.csv の cost_ref）

自動の後ろ盾は無い：参照先に費用が無くても、もう一方のファイルは読まない（消した費用がよみがえらないように）。
「費用なし・確定 0 円・金額が未設定・読めない」を分ける。未設定と読めないは、0 円にしないで理由を返す。
"""
from __future__ import annotations

import csv
import os
from typing import List, Optional, Tuple

REF_CASE, REF_PLAN = "案の費用", "計画の費用"
REFS = (REF_CASE, REF_PLAN)
NO_COST, ZERO, AMOUNT, UNSET, UNREADABLE = "費用なし", "確定 0 円", "金額あり", "金額が未設定", "読めない"


def cost_state(rows: Optional[List[dict]], item: Optional[str] = None) -> str:
    """The state of the amounts of the rows (of one cost item, when given). None = the file could not be read."""
    if rows is None:
        return UNREADABLE
    mine = [r for r in rows if item is None or (r.get("cost_item") or "").strip() == item]
    if not mine:
        return NO_COST
    try:
        amt = [(r.get("weekly_amount") or "").strip() for r in mine]
        if "" in amt:
            return UNSET
        return ZERO if all(float(a) == 0 for a in amt) else AMOUNT
    except ValueError:
        return UNREADABLE


def read_cost(ws: str, cid: str) -> Tuple[Optional[List[dict]], str]:
    """(rows, why) of the case's own inputs/fixed_cost.csv, and nothing else. rows: [] = 費用なし, None = 読めない."""
    from wom.cockpit import cases as C
    fc = (C.read_case(ws, cid).get("inputs") or {}).get("fixed_cost")
    path = os.path.join(C.case_dir(ws, cid), fc or os.path.join("inputs", C.FIXED_COST_FILE))
    if not fc:
        return ([], "") if not os.path.exists(path) else (None, "費用のファイルがあるのに、案の記録に無い")
    if not os.path.exists(path):
        return None, f"案の記録にある費用のファイル {fc} が無い"
    try:
        rows = C.read_fixed_cost(ws, cid)
        with open(path, encoding="utf-8-sig", newline="") as f:
            head = next(csv.reader(f), [])
        miss = [c for c in C.FIXED_COST_COLS if c not in head]
        return (None, f"{fc} に列 {miss} が無い") if miss else (rows, "")
    except (OSError, ValueError, StopIteration) as e:
        return None, f"{fc} を読めない：{e}"


def resolve(ref: str, plan_rows: List[dict], ws: str, cid: str, raised: bool) -> Tuple[Optional[List[dict]], str]:
    """(rows, why) of one case, from the one place ref says. rows is None when the cost cannot be used (why says it).
    raised: 増産の費用を持つはずの案。費用の行が無ければ、無償とはみなさない（確定 0 円は、0 の行を書く）。"""
    if ref not in REFS:
        raise ValueError(f"費用の参照先 {ref!r} は {list(REFS)} のどれか")
    rows, why = (list(plan_rows), "") if ref == REF_PLAN else read_cost(ws, cid)
    st = cost_state(rows)
    at = f"案 {cid} の費用（参照先：{ref}）"
    if st == UNREADABLE:
        return None, f"{at}を読めない（{why or '週額が数でない'}）"
    if st == UNSET:
        return None, f"{at}の週額が未設定（0 円とはみなさない）"
    if st == NO_COST and raised:
        return None, f"{at}の行が無い（無償とはみなさない。費用が 0 円なら、週額 0 の行を書く）"
    return rows, ""
