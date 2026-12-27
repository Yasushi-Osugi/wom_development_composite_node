# -*- coding: utf-8 -*-
"""
財務層 第 2 段 段 3：全部の案に、需要の下振れを当てる（依頼書 段 3、設計書 §3.3）。

- 案の写し（作業ごと別の場所）を作り、需要（model/demand_forecast.csv）だけを縮めて実行し直す。元の作業・元の案は
  変えない。増産の期間と費用は、元の案のまま（inputs/ をそのまま写す。減らして良く見せない）。
- 縮め方は試算（WOM_JudgmentTrial_RaiseThreeCases_appendix/run_trial.py）と同じ：製品 × 販路（sku_id × region）ごとに、
  累積 × 率 を丸めた値の差を週の値にする（単位は lot、負にならない）。
- 得 ＝ P0（報告期間）の差（増産しない案との差）− 案の追加費用 − まだ P0 に入っていない固定費 − 償却。
  案の追加費用は fixed_cost.csv の週額 × 支払の週（count_outside_report が 1 なら需要の期間全体、そうでなければ報告期間に
  切る）。固定費・投資は段 2 の入力（finance_commitments.csv・finance_investments.csv）。
- 失う額 ＝ 下振れの水準での得の符号を反転したもの（増産しない案との差。設計 §4：最後まで続けた額で判定する）。
"""
from __future__ import annotations

import csv
import json
import os
import shutil
from typing import Dict, List, Optional

import pandas as pd

from wom.finance import FinanceError
from wom.finance import commitments as CM
from wom.finance.weeks import week_ord, week_range

DEMAND = "demand_forecast.csv"
RESULT_COLS = ["level", "demand_lots", "case", "case_name", "deliveries", "P0", "P0_diff", "additional_cost",
               "fixed_cost", "depreciation", "gain", "source"]


# ── 需要を縮める ─────────────────────────────────────────────────────────
def shrink_demand(path: str, pct: int) -> int:
    """Shrink demand_forecast.csv in place to pct % (sku_id × region, cumulative rounding). Returns the total lots.
    The same rule as the trial of 2026-12-27 (so its results are reproduced)."""
    d = pd.read_csv(path)
    for c in ("sku_id", "region", "quantity"):
        if c not in d.columns:
            raise FinanceError(f"{path}：列 {c} がありません")
    if pct != 100:
        for _k, g in d.groupby(["sku_id", "region"], sort=False):
            c = (g.quantity.cumsum() * pct / 100 + 1e-9).round().astype(int)
            d.loc[g.index, "quantity"] = c.diff().fillna(c.iloc[0]).astype(int)
        if (d.quantity < 0).any():
            raise FinanceError(f"{path}：縮めた需要に負の数がある（元の需要に負の週がある）")
        d.to_csv(path, index=False)
    return int(d.quantity.sum())


def demand_total(model_dir: str) -> int:
    return int(pd.read_csv(os.path.join(model_dir, DEMAND)).quantity.sum())


# ── 作業の写し ──────────────────────────────────────────────────────────
def copy_workspace(src: str, dst: str, case_ids: List[str]) -> None:
    """workspace.json and, for every case, case.json (the run cleared: the copy must be run again), model/ and inputs/.
    run/ and udp/ are not copied. dst must not exist."""
    from wom.cockpit import cases as C
    if os.path.exists(dst):
        raise FinanceError(f"{dst} が既にあります（写しの置き場は新しい場所にする）")
    os.makedirs(dst)
    shutil.copy2(os.path.join(src, C.WORKSPACE_FILE), os.path.join(dst, C.WORKSPACE_FILE))
    for cid in case_ids:
        s, d = os.path.join(src, cid), os.path.join(dst, cid)
        os.makedirs(d)
        shutil.copytree(os.path.join(s, "model"), os.path.join(d, "model"))
        shutil.copytree(os.path.join(s, "inputs"), os.path.join(d, "inputs"))
        case = C._read_json(os.path.join(s, C.CASE_FILE))
        case["run"] = None
        C._write_json(os.path.join(d, C.CASE_FILE), case)


def tree_digest(root: str) -> Dict[str, str]:
    """sha256 of every file under root (relative path → digest), to show the source did not change."""
    import hashlib
    out = {}
    for r, _dirs, files in os.walk(root):
        for fn in files:
            p = os.path.join(r, fn)
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for b in iter(lambda: f.read(1 << 20), b""):
                    h.update(b)
            out[os.path.relpath(p, root).replace("\\", "/")] = h.hexdigest()
    return dict(sorted(out.items()))


# ── 案の費用 ────────────────────────────────────────────────────────────
def case_costs(ws: str, cid: str) -> dict:
    """{additional_cost, fixed_cost, depreciation, reasons}: the costs of the case that the P0 does not hold.
    A blank or unreadable value is a reason (not 0)."""
    from wom.cockpit import cases as C
    w = C.open_workspace(ws)
    dp, rp = w["demand_period"], w["report_period"]
    reasons, add = [], 0.0
    fc_rows = C.read_fixed_cost(ws, cid)
    for r in fc_rows:
        item = r.get("cost_item", "")
        amt = (r.get("weekly_amount") or "").strip()
        if amt == "":
            reasons.append(f"{cid}：追加費用 {item} の週額が未設定")
            continue
        outside = (r.get("count_outside_report") or "").strip() == "1"
        lo, hi = (dp["start"], dp["end"]) if outside else (rp["start"], rp["end"])
        a, b = r.get("paid_start_week", ""), r.get("paid_end_week", "")
        if a == "" or b == "":
            reasons.append(f"{cid}：追加費用 {item} の支払の週が未設定")
            continue
        a, b = max(a, lo, key=week_ord), min(b, hi, key=week_ord)
        n = len(week_range(a, b)) if week_ord(a) <= week_ord(b) else 0
        add += float(amt.replace(",", "")) * n
    inp = os.path.join(C.case_dir(ws, cid), "inputs")
    fixed = dep = 0.0
    try:
        cm = CM.check_commitments(CM.read_commitments(os.path.join(inp, CM.COMMIT_FILE)), fc_rows, "JPY", set())
        fixed = sum(x["weekly_v"] * x["weeks_v"] for x in cm if x["kind"] == CM.KIND_FIXED)
        inv = CM.check_investments(CM.read_investments(os.path.join(inp, CM.INVEST_FILE)), "JPY")
        reasons += [f"{cid}：" + x for x in CM.investment_unset(inv)]
        if not CM.investment_unset(inv):
            lo = week_ord(dp["start"])
            iw, _a0 = CM.investment_weekly(inv, lo, week_ord(dp["end"]) - lo + 1)
            dep = float(iw.depreciation.sum())
    except FinanceError as e:
        reasons.append(f"{cid}：{e}")
    return {"additional_cost": add, "fixed_cost": fixed, "depreciation": dep, "reasons": reasons}


def level_rows(ws: str, level: str, base: str, source: str) -> List[dict]:
    """One row per case of a run workspace: P0 (report period), its difference to the base case, the costs, the gain.
    A case that is not 済み has no P0 (the row says why)."""
    from wom.cockpit import cases as C
    rows = {r["id"]: r for r in C.list_cases(ws)}
    if base not in rows:
        raise FinanceError(f"基準の案 {base} がありません（{ws}）")
    p0 = {k: (r["result"] or {}).get("P0_report") if r["state"] == C.ST_DONE else None for k, r in rows.items()}
    lots = demand_total(os.path.join(ws, base, "model"))
    out = []
    for cid, r in rows.items():
        cs = case_costs(ws, cid)
        res = r["result"] or {}
        x = {"level": level, "demand_lots": lots, "case": cid, "case_name": r["name"],
             "deliveries": " ".join(f"{k}={v}" for k, v in sorted((res.get("deliveries_by_sku") or {}).items()) if v),
             "P0": p0[cid], "P0_diff": None, "additional_cost": cs["additional_cost"], "fixed_cost": cs["fixed_cost"],
             "depreciation": cs["depreciation"], "gain": None, "source": source, "reasons": list(cs["reasons"])}
        if p0[cid] is None or p0[base] is None:
            x["reasons"].append(f"{cid if p0[cid] is None else base}：実行が済んでいない（{r['state']}）")
        else:
            x["P0_diff"] = p0[cid] - p0[base]
            if not cs["reasons"]:
                x["gain"] = x["P0_diff"] - cs["additional_cost"] - cs["fixed_cost"] - cs["depreciation"]
        out.append(x)
    return out


def bracket(rows: List[dict], case: str, levels: List[int]) -> dict:
    """The 5%-step levels (high to low) between which the gain of `case` first becomes ≤ 0."""
    g = {int(r["level"]): r["gain"] for r in rows if r["case"] == case and str(r["level"]).isdigit()}
    seq = [lv for lv in sorted(levels, reverse=True) if lv in g]
    if any(g[lv] is None for lv in seq):
        return {"case": case, "text": "得を出せない水準がある（理由は表）", "upper": None, "lower": None}
    for i, lv in enumerate(seq):
        if g[lv] <= 0.5:
            if i == 0:
                return {"case": case, "text": f"{_lvname(lv)}で既に得が 0 以下", "upper": None, "lower": lv}
            return {"case": case, "text": f"{_lvname(seq[i - 1])}と{_lvname(lv)}の間", "upper": seq[i - 1], "lower": lv}
    return {"case": case, "text": f"{_lvname(seq[-1])}でも得が残る", "upper": seq[-1], "lower": None}


def _lvname(lv: int) -> str:
    return "見込みどおり" if lv == 100 else f"{100 - lv}% 減"


def write_csv(path: str, rows: List[dict], cols: List[str]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: _fmt(r.get(c)) for c in cols})


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.0f}" if abs(v - round(v)) < 1e-6 else f"{v:.2f}"
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return v
