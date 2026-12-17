# -*- coding: utf-8 -*-
"""
tools/compare_measure_logs.py — 2 つの施策の記録の違いと、需要の差の原因（施策の行）を表にする（需要計画 段 C）
==========================================================================================================
RequestLetter_DemandPlanning_StepC_Compare_and_ChannelShift（2026-12-11）。設計：
requests/WOM_DemandPlanning_StepC_Compare_and_ChannelShift_v0.1.md §3。

    python -m tools.compare_measure_logs --log-a <表A> --log-b <表B> --trace-a <トレースA> --trace-b <トレースB> --out <フォルダ>

入力：施策の記録（plan_measure_log.csv の形）を 2 つと、それぞれから tools.gen_demand_from_measure_log が書いた
demand_measure_trace.json。CSV と JSON を読んで書くだけ（WOM のエンジンを import しない）。

出力（--out、改行 LF）：
    measure_log_diff.csv   施策の行（measure_id）ごとの違い。change ＝ added／removed／changed／same、
                           affects_quantity ＝ 計算に影響する列（start_week・end_week・param_1・param_2・sku_id・
                           region・measure_kind・p_type）の変更、または行の追加・削除なら 1。説明（basis_note）・
                           根拠（evidence_class）・版（version）だけの変更は 0（行は出す）。違う列ごとに 1 行。
                           並び：measure_id、列の順
    demand_attribution.csv 需要（lot）が両案で違う鍵 × 週ごとに qty_a・qty_b・diff（＝ b − a）、rows_a・rows_b
                           （その週の量を出した施策の行：トレースの launch・steady・ramp・shift と、shift が依存した
                           移り先の行）、cause_rows（rows_a・rows_b に現れ、affects_quantity ＝ 1 の変更がある行）、
                           cause_note。並び：製品・販路・週。段 C2：トレースの promo・rebound も、量を出した行として読む
                           （shift が依存した移り先の行にも含める）。cause_rows は採用したモデルの中の計算上の依存関係で、
                           顧客行動の因果効果を示すものではない

止める条件（終了コード 2。理由を出す。何も書かない）：ファイルが無い、列の不足、表とトレースの食い違い
（トレースの measure_log_sha256 が表の sha256 と違う）、両案の期間（週）が違う、需要が違う週に原因の行が 1 つも
特定できない（記録の計算に影響する違いが無いのに需要が違う）。
販促後の落ち込みが計画の期間外に出る記録（トレースの rebound_truncation）は、止めずに、標準出力に注意を 1 行出す。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Set, Tuple

REQUIRED_COLS = ["measure_id", "version", "p_type", "measure_kind", "sku_id", "region", "start_week",
                 "end_week", "param_1", "param_2", "evidence_class", "basis_note"]
# the trace entries that name the measure rows a week's quantity came from (段 C2 adds promo・rebound)
ROW_KEYS = ("launch", "steady", "ramp", "promo", "rebound", "base")   # 段 U2：base ＝ M02 の方式の入力の行
QTY_COLS = ("start_week", "end_week", "param_1", "param_2", "sku_id", "region", "measure_kind", "p_type")
DIFF_COLS = ["measure_id", "measure_kind", "sku_id", "region", "change", "affects_quantity", "column",
             "value_a", "value_b", "version_a", "version_b"]
ATTR_COLS = ["sku_id", "region", "week", "qty_a", "qty_b", "diff", "rows_a", "rows_b", "cause_rows", "cause_note"]
# 段 U2：方式の入力（demand_method_inputs.csv）の違い。どちらかの案が方式の入力を持つときだけ書く
METHOD_DIFF_FILE = "method_input_diff.csv"
METHOD_COLS = ["input_id", "version", "method_id", "sku_id", "region", "visits_per_week", "trial_rate",
               "purchase_rate_after_trial", "units_per_purchase_visit", "visits_nature", "trial_nature",
               "purchase_nature", "units_nature", "count_basis", "base_meaning", "scope", "evidence_class",
               "basis_note"]
METHOD_NUM_COLS = ("visits_per_week", "trial_rate", "purchase_rate_after_trial", "units_per_purchase_visit")
METHOD_QTY_COLS = METHOD_NUM_COLS + ("method_id", "sku_id", "region")
METHOD_DIFF_COLS = ["input_id", "sku_id", "region", "change", "affects_quantity", "column", "value_a", "value_b",
                    "version_a", "version_b"]
METHOD_LABELS = {"visits_per_week": "来店件数", "trial_rate": "試用率", "purchase_rate_after_trial": "試用後購入率",
                 "units_per_purchase_visit": "購入来店 1 件当たり個数"}


class MeasureCompareError(ValueError):
    """The two logs cannot be compared (the message says where and how to fix it)."""


def _read_log(path: str) -> Tuple[Dict[str, dict], str]:
    if not os.path.exists(path):
        raise MeasureCompareError(f"{path} がありません")
    raw = open(path, "rb").read()
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(text.splitlines())
    cols = [c.strip() for c in (reader.fieldnames or [])]
    miss = [c for c in REQUIRED_COLS if c not in cols]
    if miss:
        raise MeasureCompareError(f"{path}: 列が足りません {miss}")
    rows: Dict[str, dict] = {}
    for i, r in enumerate(reader, start=2):
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k is not None}
        if r["measure_id"] in rows:
            raise MeasureCompareError(f"{path} の {i} 行目: measure_id {r['measure_id']!r} が重複しています"
                                      "（1 つの記録の中では 1 施策 1 行）")
        rows[r["measure_id"]] = r
    return rows, hashlib.sha256(raw).hexdigest()


def _read_inputs(path: Optional[str]) -> Tuple[Optional[Dict[str, dict]], Optional[str]]:
    """段 U2: the method inputs by input_id and their sha256, or (None, None) when the case has none."""
    if not path or not os.path.exists(path):
        return None, None
    raw = open(path, "rb").read()
    reader = csv.DictReader(raw.decode("utf-8-sig").splitlines())
    miss = [c for c in METHOD_COLS if c not in [x.strip() for x in (reader.fieldnames or [])]]
    if miss:
        raise MeasureCompareError(f"{path}: 列が足りません {miss}")
    rows: Dict[str, dict] = {}
    for i, r in enumerate(reader, start=2):
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k is not None}
        if r["input_id"] in rows:
            raise MeasureCompareError(f"{path} の {i} 行目: input_id {r['input_id']!r} が重複しています")
        rows[r["input_id"]] = r
    return rows, hashlib.sha256(raw).hexdigest()


def _read_trace(path: str, log_sha: str, log_path: str, inputs_sha: Optional[str] = None,
                inputs_path: Optional[str] = None) -> dict:
    if not os.path.exists(path):
        raise MeasureCompareError(f"{path} がありません")
    t = json.load(open(path, encoding="utf-8"))
    if t.get("measure_log_sha256") != log_sha:
        raise MeasureCompareError(f"{path} の measure_log_sha256（{t.get('measure_log_sha256')}）が、表 {log_path} の "
                                  f"sha256（{log_sha}）と違います（表とトレースの食い違い）。直し方：その表から作り直した"
                                  "トレースを渡す")
    if t.get("method_inputs_sha256") != inputs_sha:
        raise MeasureCompareError(f"{path} の method_inputs_sha256（{t.get('method_inputs_sha256')}）が、方式の入力 "
                                  f"{inputs_path or '（無し）'} の sha256（{inputs_sha}）と違います（方式の入力とトレースの"
                                  "食い違い）。直し方：その施策の記録と方式の入力から作り直したトレースを渡す")
    if "trace" not in t:
        raise MeasureCompareError(f"{path} に trace がありません")
    return t


def log_diff(a: Dict[str, dict], b: Dict[str, dict]) -> List[dict]:
    out = []
    for mid in sorted(set(a) | set(b)):
        ra, rb = a.get(mid), b.get(mid)
        ref = ra or rb
        base = {"measure_id": mid, "measure_kind": ref["measure_kind"], "sku_id": ref["sku_id"],
                "region": ref["region"], "version_a": ra["version"] if ra else "",
                "version_b": rb["version"] if rb else ""}
        if ra is None or rb is None:
            out.append({**base, "change": "added" if ra is None else "removed", "affects_quantity": 1,
                        "column": "", "value_a": "", "value_b": ""})
            continue
        diffs = [c for c in REQUIRED_COLS if c != "measure_id" and ra[c] != rb[c]]
        if not diffs:
            out.append({**base, "change": "same", "affects_quantity": 0, "column": "", "value_a": "", "value_b": ""})
            continue
        for c in diffs:
            out.append({**base, "change": "changed", "affects_quantity": int(c in QTY_COLS), "column": c,
                        "value_a": ra[c], "value_b": rb[c]})
    return out


def _ref(x: Optional[dict]) -> Optional[str]:
    return None if not x else f"{x.get('measure_id') or x['input_id']}@{x['version']}"


def _same_num(a: str, b: str) -> bool:
    try:
        return Decimal(a) == Decimal(b)
    except InvalidOperation:
        return a == b


def method_diff(a: Optional[Dict[str, dict]], b: Optional[Dict[str, dict]]) -> List[dict]:
    """段 U2: the method input rows (input_id) of the two cases, as log_diff. Numbers compare as numbers (0.10 = 0.1).
    affects_quantity: the four values, method_id, sku_id, region, or a row added / removed."""
    a, b = a or {}, b or {}
    out = []
    for iid in sorted(set(a) | set(b)):
        ra, rb = a.get(iid), b.get(iid)
        ref = ra or rb
        base = {"input_id": iid, "sku_id": ref["sku_id"], "region": ref["region"],
                "version_a": ra["version"] if ra else "", "version_b": rb["version"] if rb else ""}
        if ra is None or rb is None:
            out.append({**base, "change": "added" if ra is None else "removed", "affects_quantity": 1,
                        "column": "", "value_a": "", "value_b": ""})
            continue
        diffs = [c for c in METHOD_COLS if c != "input_id" and
                 not (_same_num(ra[c], rb[c]) if c in METHOD_NUM_COLS else ra[c] == rb[c])]
        if not diffs:
            out.append({**base, "change": "same", "affects_quantity": 0, "column": "", "value_a": "", "value_b": ""})
            continue
        for c in diffs:
            out.append({**base, "change": "changed", "affects_quantity": int(c in METHOD_QTY_COLS), "column": c,
                        "value_a": ra[c], "value_b": rb[c]})
    return out


def week_rows(entry: dict) -> Set[str]:
    """measure rows the quantity of this key-week came from (launch, steady, ramp, shift and the destination rows
    a shift depended on)."""
    out = {_ref(entry.get(k)) for k in ROW_KEYS}
    for s in entry.get("shift") or []:
        out.add(_ref(s))
        for k in ROW_KEYS:
            out.add(_ref((s.get("b_rows") or {}).get(k)))
    out.discard(None)
    return out


def _mid(ref: str) -> str:
    return ref.rsplit("@", 1)[0]


def attribution(ta: dict, tb: dict, diff: List[dict], mdiff: Optional[List[dict]] = None) -> List[dict]:
    qa = {k: {e["week"]: e for e in lst} for k, lst in ta["trace"].items()}
    qb = {k: {e["week"]: e for e in lst} for k, lst in tb["trace"].items()}
    wa = [e["week"] for lst in ta["trace"].values() for e in lst]
    wb = [e["week"] for lst in tb["trace"].values() for e in lst]
    if set(wa) != set(wb):
        raise MeasureCompareError(f"両案の期間（週）が違います（A {min(wa)}〜{max(wa)}、B {min(wb)}〜{max(wb)}）。"
                                  "直し方：同じ --plan-start・--plan-end で作ったトレースを渡す")
    weeks = sorted(set(wa))
    effective = {}
    for d in diff:
        if d["affects_quantity"] == 1 and d["change"] in ("changed", "added", "removed"):
            effective.setdefault(d["measure_id"], []).append(d)
    for d in mdiff or []:                               # 段 U2：方式の入力の行（input_id）も原因になる
        if d["affects_quantity"] == 1 and d["change"] in ("changed", "added", "removed"):
            effective.setdefault(d["input_id"], []).append(d)
    out = []
    for key in sorted(set(qa) | set(qb), key=lambda k: tuple(k.split(":"))):
        s, g = key.split(":")
        for w in weeks:
            ea, eb = qa.get(key, {}).get(w), qb.get(key, {}).get(w)
            x = ea["quantity"] if ea else 0
            y = eb["quantity"] if eb else 0
            if x == y:
                continue
            ra = week_rows(ea) if ea else set()
            rb = week_rows(eb) if eb else set()
            causes = sorted({_mid(r) for r in ra | rb} & set(effective))
            if not causes:
                raise MeasureCompareError(
                    f"{s} × {g} の {w} で需要が違う（A {x}、B {y}）のに、原因の施策の行が特定できません（その週の量を出した"
                    f"行 A {sorted(ra)}・B {sorted(rb)} に、計算に影響する違いがありません）。記録を変えずに需要だけが"
                    "変わっている。直し方：トレースを、渡した表から作り直す")
            notes = []
            for mid in causes:
                for d in effective[mid]:
                    if d["change"] == "changed":
                        col = METHOD_LABELS.get(d["column"], d["column"]) if "input_id" in d else d["column"]
                        notes.append(f"{mid} の {col} {d['value_a']} → {d['value_b']}")
                    else:
                        notes.append(f"{mid} を{'追加' if d['change'] == 'added' else '削除'}")
            out.append({"sku_id": s, "region": g, "week": w, "qty_a": x, "qty_b": y, "diff": y - x,
                        "rows_a": ";".join(sorted(ra)), "rows_b": ";".join(sorted(rb)),
                        "cause_rows": ";".join(causes),
                        "cause_note": "、".join(notes) + f" により、この週は {x} → {y}"})
    return out


def _write(path: str, cols: List[str], rows: List[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def compare(log_a: str, log_b: str, trace_a: str, trace_b: str, out: str, inputs_a: Optional[str] = None,
            inputs_b: Optional[str] = None) -> dict:
    """inputs_a / inputs_b (段 U2): the method input files of the two cases (None or a missing file = none). When
    neither has one, the output and the result are those of 段 C〜D."""
    a, sha_a = _read_log(log_a)
    b, sha_b = _read_log(log_b)
    ia, isha_a = _read_inputs(inputs_a)
    ib, isha_b = _read_inputs(inputs_b)
    ta = _read_trace(trace_a, sha_a, log_a, isha_a, inputs_a)
    tb = _read_trace(trace_b, sha_b, log_b, isha_b, inputs_b)
    diff = log_diff(a, b)
    has_m = ia is not None or ib is not None
    mdiff = method_diff(ia, ib) if has_m else None
    attr = attribution(ta, tb, diff, mdiff)             # stops before anything is written
    os.makedirs(out, exist_ok=True)
    _write(os.path.join(out, "measure_log_diff.csv"), DIFF_COLS, diff)
    _write(os.path.join(out, "demand_attribution.csv"), ATTR_COLS, attr)
    if has_m:
        _write(os.path.join(out, METHOD_DIFF_FILE), METHOD_DIFF_COLS, mdiff)
    notices = [f"{x['sku_id']} × {x['region']} の落ち込み {x['measure_id']}（案 {n}）は {x['weeks']} 週のうち "
               f"{x['out_of_period_weeks']} 週が計画の期間外"
               for n, t in (("A", ta), ("B", tb)) for x in t.get("rebound_truncation", []) if x["out_of_period_weeks"]]
    return {"notices": notices, "diff_rows": len(diff), "changed": sum(1 for d in diff if d["change"] != "same"),
            "affects_quantity": sum(1 for d in diff if d["affects_quantity"]),
            "attribution_rows": len(attr), "total_diff": sum(r["diff"] for r in attr),
            "total_a": sum(e["quantity"] for lst in ta["trace"].values() for e in lst),
            "total_b": sum(e["quantity"] for lst in tb["trace"].values() for e in lst),
            **({"method_input_diff": METHOD_DIFF_FILE,
                "method_changed": sum(1 for d in mdiff if d["change"] != "same"),
                "method_affects_quantity": sum(1 for d in mdiff if d["affects_quantity"])} if has_m else {})}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Compare two measure logs and attribute the demand difference")
    ap.add_argument("--log-a", required=True)
    ap.add_argument("--log-b", required=True)
    ap.add_argument("--trace-a", required=True)
    ap.add_argument("--trace-b", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--inputs-a", default=None, help="段 U2: demand_method_inputs.csv of A (optional)")
    ap.add_argument("--inputs-b", default=None, help="段 U2: demand_method_inputs.csv of B (optional)")
    a = ap.parse_args(argv)
    try:
        r = compare(a.log_a, a.log_b, a.trace_a, a.trace_b, a.out, a.inputs_a, a.inputs_b)
    except MeasureCompareError as e:
        print(f"[compare_measure_logs] 止めました（何も書いていません）: {e}", file=sys.stderr)
        return 2
    if r["notices"]:
        print("[compare_measure_logs] 注意：販促後の落ち込みの一部（またはすべて）が計画の期間外です（期間内の純増が大きく"
              "見えます）：" + "；".join(r["notices"]))
    print(f"[compare_measure_logs] 施策の違い {r['changed']} 行（計算に影響 {r['affects_quantity']}）、需要の差のある鍵 × 週 "
          f"{r['attribution_rows']}、差の合計 {r['total_diff']:+d} lot（{r['total_a']} → {r['total_b']}） -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
