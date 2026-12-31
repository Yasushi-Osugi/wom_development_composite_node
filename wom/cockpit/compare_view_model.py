# -*- coding: utf-8 -*-
"""
wom/cockpit/compare_view_model.py — 事業計画の比較の 1 画面に出す表（画面に依存しない。Tk を import しない）
=========================================================================================================
RequestLetter_Cockpit_Stage3_Step2 B・Step3 A、設計書 `requests/Cockpit_Stage3_DesignMD_PlanCompareScreen_v0.1.md`
§1・§2。

段 1 の関数（`wom/cockpit/cases.py`・`case_runner.py`）と、道具 2（`tools/compare_scenarios.py`）の出力から、
① 案の表、② 選んだ案の入力、③ 基準と相手の比較（要点・供給・工場・金額と境目）、④ 読むときの注意 を作る。
**数字を作り直さない**（ファイルを読み、並べ替え、見出しを付け、文章に並べるだけ）。ファイルは書かない。

黙って誤らないための決まり（設計書 §2.2、段 3 B3）：
1. 案の状態が「入力が変わった」なら、結果を出さず「実行し直す」と変わったファイルの名前を出す。
2. 比較の状態が「済み」でなければ（未実行・入力が変わった・不整合）、③ の数字を出さず理由だけを出す。
   費用の前提だけが変わったときは、固定費の表と要点の「判断に要るもの」だけを出さない（並べ直す）。
3. 未設定と 0 を分ける：週額が空欄の行は「未設定」。控除後の利益は合計の行だけに出し、未設定があれば「未算出」。
4. どちらの案が良いかは言わない（差・境目・順位を決められない理由まで）。
5. 衝突・未達・止まった・不整合の案は、状態と理由を出す。
"""
from __future__ import annotations

import glob
import json
import math
import os
from typing import Dict, List, Optional

import pandas as pd

from wom.cockpit import cases as C
from wom.cockpit import case_runner as R

UNSET = "未設定"
NOT_COMPUTED = "未算出"
NOT_APPLICABLE = "対象外"
PENDING = "保留"
RERUN = "実行し直す"
RECOMPARE = "並べ直す"
STATE_DISPLAY = {C.ST_CHANGED: RERUN}
WEEK_RULE_SHORT = {"trim_to_capacity_latest": "削って最低", "proportional_early_tie": "比例・早い週優先",
                   "proportional_even": "比例・均等", "earliest_first": "早い週から"}
EDGE_WEEKS_TEXT = "計画の端の週（計画の最初の 1 週と最後の 4 週）"
MIN_INPUTS_WIDTH = 360     # px: ② keeps at least this width however wide ③'s tables get (控除後の依頼 A3)


# ── 小道具 ─────────────────────────────────────────────────────────────
def _csv(path: str, **kw) -> pd.DataFrame:
    return pd.read_csv(path, encoding="utf-8-sig", **kw)


def _blank(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v)) or str(v).strip() in ("", "nan")


def _num(v) -> Optional[float]:
    try:
        f = float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def fmt_yen(v) -> str:
    f = _num(v)
    if f is None:
        return str(v) if not _blank(v) else ""
    return f"{f:,.0f}" if abs(f - round(f)) < 1e-6 else f"{f:,.2f}"


KEY_WORDS = ("置けない", "衝突", "不整合", "止め", "未達", "Error", "error", "がありません", "違います")


def message_gist(msg: str, limit: int = 3) -> str:
    """The lines of a tool's message that say what happened (not the output path that often comes last)."""
    lines = [x.strip() for x in (msg or "").splitlines() if x.strip() and not x.strip().startswith("->")]
    key = [x for x in lines if any(w in x for w in KEY_WORDS)]
    pick = key[-limit:] if key else lines[-1:]
    return " / ".join(pick)[:400]


def compare_dir(ws: str, base: str, alt: str) -> str:
    return os.path.join(ws, "compare", f"{base}__{alt}")


def available_comparisons(ws: str) -> List[tuple]:
    out = []
    for d in sorted(glob.glob(os.path.join(ws, "compare", "*__*"))):
        b, a = os.path.basename(d).split("__", 1)
        out.append((b, a))
    return out


def policy_short(pol: Optional[dict]) -> str:
    """Short name of a supply policy for the case table (the file names go to ②)."""
    if not pol:
        return "なし"
    rule = WEEK_RULE_SHORT.get(pol.get("week_rule") or "", pol.get("week_rule") or "")
    return ("数量枠＋最低供給" if pol.get("min_supply") or pol.get("policy_file") else "数量枠") + f"・{rule}"


def side_label(side: str, cid: str) -> str:
    return f"{'基準' if side == 'base' else '相手'}（{cid}）"


# ── ① 案の表 ───────────────────────────────────────────────────────────
def case_table(ws: str) -> dict:
    """{"columns": [...], "rows": [ {"id", "cells": [...], "state", "show_result", "reason"} ]}.
    Only the inputs that differ between cases get a column (as cases.format_list)."""
    rows = C.list_cases(ws)
    for r in rows:      # 段 4 A3: a case that has run shows the capacity the engine used for its factories
        e = engine_capacity(ws, r["id"])
        if e is not None:
            for (p, f), g in e.groupby(["product", "factory"]):
                r["inputs"]["capacity"][f"{p}@{f}"] = engine_capacity_cell(g)

    def varying(getter):
        keys = sorted({k for r in rows for k in getter(r)})
        return [k for k in keys if len({getter(r).get(k) for r in rows}) > 1]

    lw = varying(lambda r: r["inputs"]["launch_week"])
    cap = varying(lambda r: r["inputs"]["capacity"])
    skus = sorted({s for r in rows for s in ((r["result"] or {}).get("deliveries_by_sku") or {})})
    cols = ["ID", "案の名前", "親"] + [f"投入 {k}" for k in lw] + [f"能力 {k}（hard/soft）" for k in cap] + \
        ["供給の方針"] + [f"納品 {s}" for s in skus] + ["未配分", "未充足（期末）", "P0（円、報告期間）", "状態"]
    out = []
    for r in rows:
        res = r["result"] or {}
        show = r["state"] == C.ST_DONE and bool(res)
        cells = [r["id"], r["name"], r["parent"] or "—"] + [r["inputs"]["launch_week"].get(k, "") for k in lw] + \
            [r["inputs"]["capacity"].get(k, "") for k in cap] + [policy_short(r["inputs"]["policy"])]
        if show:
            ua = res.get("unallocated_by_key")
            cells += [f"{(res.get('deliveries_by_sku') or {}).get(s, 0):,}" for s in skus]
            ml = case_market_labels(ws, r["id"])
            cells += ["—" if ua is None else _kv(ua, ml), _kv(res.get("backlog_end_by_key"), ml),
                      fmt_yen(res.get("P0_report"))]
        else:
            cells += [""] * (len(skus) + 3)
        cells.append(STATE_DISPLAY.get(r["state"], r["state"]))
        out.append({"id": r["id"], "name": r["name"], "cells": cells, "state": r["state"], "show_result": show,
                    "reason": r["reason"], "result": res if show else None})
    return {"columns": cols, "rows": out}


def _kv(d, labels: Optional[Dict[str, str]] = None) -> str:
    d = {k: v for k, v in (d or {}).items() if v}
    return "、".join(f"{(labels or {}).get(k, k)} {v}" for k, v in sorted(d.items())) or "0"


def case_market_labels(ws: str, cid: str) -> Dict[str, str]:
    """'sku:region' -> 'sku:market（region）' from the case model's sc_tree_master.csv (段 4 A2); same names unchanged."""
    p = os.path.join(C.case_dir(ws, cid), "model", "sc_tree_master.csv")
    if not os.path.exists(p):
        return {}
    t = _csv(p, dtype=str, keep_default_na=False)
    t = t[t["node_type"].str.strip() == "leaf_out"]
    return {f"{r.product_name}:{r.region}": f"{r.product_name}:{r.node_name}（{r.region}）"
            for r in t.itertuples() if r.region and r.region != r.node_name}


# ── 到達点 5：製品 × 市場の表・需要の仮説 ──────────────────────────────
def entry_matrix(ws: str, cid: str) -> dict:
    """The entry plan as a product x market table: {"products": [...], "markets": [...],
    "cells": {(sku, region): {"text": '2028-W01・定常 3・×0.5（13 週）', **row}}}. Markets are listed in the
    order of the entry plan rows; a product without a row in a market has no cell."""
    rows = case_inputs(ws, cid)["entry_plan"]
    products = list(dict.fromkeys(r["sku_id"] for r in rows))
    markets = list(dict.fromkeys(r["region"] for r in rows))
    cells = {(r["sku_id"], r["region"]): {**r, "text": f"{r['launch_week']}・定常 {r['steady_lots_per_week']}・"
                                                     f"×{r['ramp_ratio']}（{r['ramp_weeks']} 週）"} for r in rows}
    return {"products": products, "markets": markets, "cells": cells,
            "demand_source_note": demand_source_info(ws, cid)["demand_source_note"]}   # 段 D1


def notes_changed_after_compare(ws: str, base: str, alt: str) -> List[str]:
    """Keys whose entry-plan text (basis_note / promotion_note) changed after the comparison (到達点 5 A0-4).
    The numbers of the comparison stay valid; only the text on the screen is newer. Empty when the comparison
    has no record of the text (made before)."""
    p = os.path.join(compare_dir(ws, base, alt), "compare.json")
    if not os.path.exists(p):
        return []
    rec = json.load(open(p, encoding="utf-8"))
    out = []
    for cid, key in ((base, "base_entry_notes"), (alt, "alt_entry_notes")):
        if key not in rec:
            continue
        now = C.entry_notes(ws, cid)
        for k in sorted(set(now) | set(rec[key])):
            if now.get(k) != rec[key].get(k):
                out.append(f"{cid} {k}")
    return out


# ── ② 選んだ案の入力 ─────────────────────────────────────────────────────
def _calendar(cdir: str) -> Optional[pd.DataFrame]:
    p = os.path.join(cdir, "model", C.OPCAL)
    return _csv(p, dtype=str, keep_default_na=False) if os.path.exists(p) else None


def engine_capacity(ws: str, cid: str) -> Optional[pd.DataFrame]:
    """The capacity the engine used in the case's last run (run/capacity.csv, 段 4 A3), only when the case is 済み
    (the run matches the inputs). None otherwise (not run, inputs changed, or a run made before the file existed)."""
    p = os.path.join(C.case_dir(ws, cid), "run", "capacity.csv")
    if not os.path.exists(p) or C.status(ws, cid)["state"] != C.ST_DONE:
        return None
    return _csv(p, dtype=str, keep_default_na=False)


def engine_capacity_text(e: pd.DataFrame) -> str:
    """One factory's planned output as the engine used it, e.g. '18 シフト → 686 lot／週（設備 800 × 18 ÷ 21）、
    休業 2027-W18, 2028-W18, 2028-W33' or 'max_supply 13・cap_soft 2028-W11〜2029-W46 は 12、ほかは 11'."""
    opn = e[e["closed"].astype(str) != "1"].to_dict("records")
    closed = sorted(e[e["closed"].astype(str) == "1"]["week"])
    tail = f"、休業 {len(closed)} 週（{', '.join(closed)}）" if closed else ""
    if not opn:
        return "全週休業"
    if all(r["cap_soft_source"] == "calendar" for r in opn):
        groups = {}
        for r in opn:
            groups.setdefault((r["shifts"], r["cap_hard"], r["cap_soft"]), []).append(r)
        if len(groups) == 1:
            (sh, ch, cs), = groups.keys()
            return f"{sh} シフト → {cs} lot／週（設備 {ch} × {sh} ÷ {C.MAX_SHIFTS}）{tail}（エンジンの値）"
        txt, _m = range_text([{**r, "v": f"{r['shifts']} シフト → {r['cap_soft']}"} for r in opn], "v")
        return f"{txt} lot／週（設備 × シフト ÷ {C.MAX_SHIFTS}）{tail}（エンジンの値）"
    hard, _ = range_text(opn, "cap_hard")
    soft, _ = range_text(opn, "cap_soft")
    return f"max_supply {hard}・cap_soft {soft}{tail}（エンジンの値）"


def engine_capacity_cell(e: pd.DataFrame) -> str:
    """① the case table's capacity cell from the engine's values: 'hard/soft' over the open weeks."""
    opn = [{"week": r["week"], "max_supply": r["cap_hard"], "cap_soft": r["cap_soft"]}
           for r in e.to_dict("records") if str(r["closed"]) != "1"]
    return C.capacity_text(opn) if opn else "休業"


def range_text(rows: List[dict], col: str):
    """(text, main value) of one capacity column over the weeks of the rows.
    One value → ('11', '11'). Several → ('2028-W11〜2029-W46 は 12、ほかは 11', '11'): the value at both ends of
    the plan is 'ほか' (else the value held for the most weeks); the other values are listed with their week ranges
    (never shown as one value)."""
    srt = sorted(rows, key=lambda r: r["week"])
    runs = []
    for r in srt:
        v = (r.get(col) or "").strip()
        if runs and runs[-1][0] == v:
            runs[-1][2] = r["week"]
            runs[-1][3] += 1
        else:
            runs.append([v, r["week"], r["week"], 1])
    weeks = {}
    for v, _a, _b, n in runs:
        weeks[v] = weeks.get(v, 0) + n
    if len(weeks) == 1:
        v = next(iter(weeks))
        return (v if v else UNSET), v
    # 'ほか' = the value at both ends of the plan (a raise inside the plan reads "<range> は 12、ほかは 11");
    # if the two ends differ, the value held for the most weeks
    main = runs[0][0] if runs[0][0] == runs[-1][0] else max(weeks, key=lambda v: (weeks[v], v))
    parts = []
    for v in sorted((v for v in weeks if v != main), key=lambda v: min(a for x, a, _b, _n in runs if x == v)):
        rng = "・".join(f"{a}〜{b}" if a != b else a for x, a, b, _n in runs if x == v)
        parts.append(f"{rng} は {v if v else UNSET}")
    return "、".join(parts) + f"、ほかは {main if main else UNSET}", main


DEMAND_SOURCE_NOTE = {
    C.SRC_ENTRY_PLAN: "この案は投入の表（market_entry_plan.csv）で需要を作っています",
    C.SRC_MEASURE_LOG: "この案は施策の記録（plan_measure_log.csv）で需要を作っています。投入の表はありません",
    C.SRC_DEMAND_ONLY: "この案は投入の表も施策の記録も持たず、モデルの需要 CSV をそのまま使います",
}


def demand_source_info(ws: str, cid: str) -> dict:
    """段 D1: {"demand_source", "demand_source_note", "measure_log_sha256"} for the input view. A case with both an
    entry plan and a measure log shows the stop reason as the note (it cannot run) instead of failing."""
    try:
        src = C.demand_source(ws, cid)
    except C.CaseError as e:
        return {"demand_source": "both", "demand_source_note": str(e), "measure_log_sha256": None}
    p = os.path.join(C.case_dir(ws, cid), "model", C.MEASURE_LOG)
    return {"demand_source": src, "demand_source_note": DEMAND_SOURCE_NOTE[src],
            "measure_log_sha256": C._sha256_file(p) if src == C.SRC_MEASURE_LOG else None}


def case_inputs(ws: str, cid: str) -> dict:
    cdir = C.case_dir(ws, cid)
    case = C.read_case(ws, cid)
    st = C.status(ws, cid)
    run = case.get("run") or {}
    out = {"id": cid, "name": case["name"], "parent": case.get("parent"), "state": st["state"],
           "state_display": STATE_DISPLAY.get(st["state"], st["state"]), "reason": st["reason"],
           "changed_files": st.get("changed_files", []), "entry_plan": [], "capacity": [], "policy": None,
           "fixed_cost": [], "run_message": run.get("message", "") if st["state"] not in (C.ST_DONE, C.ST_CHANGED) else "",
           "log_dir": os.path.join(cdir, "run", "logs"),
           "note": "入力を変えるのは ② の下のボタンから（変えたら実行し直す）"}
    out.update(demand_source_info(ws, cid))
    ep = os.path.join(cdir, "model", C.ENTRY_PLAN)
    if os.path.exists(ep):
        d = _csv(ep, dtype=str, keep_default_na=False)
        for c in C.NOTE_COLS:
            if c not in d.columns:
                d[c] = ""
        out["entry_plan"] = d[["sku_id", "region", "launch_week", "steady_lots_per_week", "ramp_weeks",
                               "ramp_ratio", "basis_note", "promotion_note"]].to_dict("records")
    cap = _csv(os.path.join(cdir, "model", C.CAPACITY), dtype=str, keep_default_na=False)
    if "cap_soft" not in cap.columns:
        cap["cap_soft"] = ""
    eng = engine_capacity(ws, cid)
    cal = _calendar(cdir)
    out["has_calendar"] = cal is not None
    out["capacity_source"] = "engine" if eng is not None else "inputs"
    for (sku, node), g in cap.groupby(["sku_id", "node_name"]):
        recs = g.to_dict("records")
        ms_text, ms_main = range_text(recs, "max_supply")
        cs_text, cs_main = range_text(recs, "cap_soft")
        cr = cal[(cal["sku_id"] == sku) & (cal["node_name"] == node)].to_dict("records") if cal is not None else []
        x = {"sku_id": sku, "node": node, "rows": len(g), "max_supply": ms_text, "cap_soft": cs_text,
             "max_supply_main": ms_main, "cap_soft_main": cs_main, "runs": C.capacity_runs(recs),
             "calendar": bool(cr), "shifts": "", "shifts_main": "", "closed_weeks": [], "source": "inputs"}
        if cr:
            opn = [r for r in cr if str(r["shifts"]).strip() != "0"]
            x["closed_weeks"] = sorted(r["week"] for r in cr if str(r["shifts"]).strip() == "0")
            x["shifts"], x["shifts_main"] = range_text(opn, "shifts") if opn else ("", "")
        e = eng[(eng["product"] == sku) & (eng["factory"] == node)] if eng is not None else None
        if e is not None and len(e):
            x["source"] = "engine"
            x["text"] = engine_capacity_text(e)
        elif cr:
            x["text"] = (f"max_supply {ms_text}・シフト {x['shifts']}"
                         + (f"（休業 {', '.join(x['closed_weeks'])}）" if x["closed_weeks"] else "")
                         + "。計画値はシフトで決まる（実行するとエンジンの値が出る）")
        else:
            x["text"] = f"max_supply {ms_text}・cap_soft {cs_text}"
        out["capacity"].append(x)
    pol = case["inputs"].get("policy")
    if pol:
        out["policy"] = {"allocation_file": pol.get("allocation_file"), "policy_file": pol.get("policy_file"),
                         "week_rule": pol.get("week_rule"), "knowledge_file": pol.get("knowledge_file"),
                         "unallocated_note": pol.get("unallocated_note"), "short": policy_short(pol)}
    fc = case["inputs"].get("fixed_cost")
    if fc and os.path.exists(os.path.join(cdir, fc)):
        d = _csv(os.path.join(cdir, fc), dtype=str, keep_default_na=False)
        for _, r in d.iterrows():
            out["fixed_cost"].append({
                "cost_item": r["cost_item"], "display_name": (r.get(C.DISPLAY_COL, "") or "").strip(),
                "label": (r.get(C.DISPLAY_COL, "") or "").strip() or r["cost_item"], "entity": r["entity"],
                "paid_start_week": r["paid_start_week"], "paid_end_week": r["paid_end_week"],
                "paid": f"{r['paid_start_week']}〜{r['paid_end_week']}",
                "weekly_amount": r["weekly_amount"] if r["weekly_amount"].strip() else UNSET,
                "weekly_amount_raw": r["weekly_amount"].strip(), "currency": r["currency"],
                "count_outside_report": (r.get(C.COUNT_OUTSIDE_COL, "") or "").strip() == "1",
                "payment_week": (r.get(C.PAYMENT_WEEK_COL, "") or "").strip(),           # 財務層 第 1 段
                "note": r.get("note", ""), "linked_measure": (C.promo_cost_tag(r.get("note", "")) or {}).get("measure", "")})
            x = out["fixed_cost"][-1]
            if x["linked_measure"]:                                      # 段 D5
                x["label"] = f"{linked_cost_label(x['linked_measure'])}（{x['cost_item']}）"
    out["finance_params"] = C.read_finance_params(ws, cid)              # 財務層 第 1 段（無い案は []）
    out["demand_method"] = case["inputs"].get(C.DEMAND_METHOD)          # 段 U1（無い案は None）
    out["method_base"] = C.method_base(ws, cid)                         # 段 U2（M02 の組が無い案は None）
    out["steady_base"] = C.steady_base(ws, cid)                         # 定常の週販が小数の M01 の組（無い案は None）
    return out


# ── 需要の最初の案（需要計画 段 U1）：複製元の条件 ─────────────────────────────────────
# 価格・期首在庫は中身を出さず、元のモデルから「変わった／元のまま／未確認」だけを出す（作業が記録した元のモデルの
# sha256 との比較。記録が無い・ファイルが無いときは「未確認」と出し、「元のまま」と断定しない）。
SOURCE_GROUPS = (("価格", ("sku_master.csv", "ppc_market_price.csv", "vc_price_rule.csv")),
                 ("期首在庫", ("inventory_master.csv",)))
FROM_SOURCE = {"same": "元のモデルのまま", "changed": "変わった", "unknown": "未確認"}
M01_LATER = "計画・利益：保存・実行・比較の後に算定（この確認では計算しない）"


def model_vs_source(ws: str, cid: str) -> dict:
    """The case's model/ against the source model's files recorded by the workspace (source_model_sha256):
    {"changed": [...], "added": [...], "removed": [...], "recorded": bool}."""
    src = C.open_workspace(ws).get("source_model_sha256")
    mdir = os.path.join(C.case_dir(ws, cid), "model")
    now = {f: C._sha256_file(os.path.join(mdir, f)) for f in sorted(os.listdir(mdir))
           if os.path.isfile(os.path.join(mdir, f))}
    if not src:
        return {"changed": [], "added": [], "removed": [], "recorded": False, "now": now}
    return {"changed": sorted(f for f in now if f in src and now[f] != src[f]),
            "added": sorted(f for f in now if f not in src), "removed": sorted(f for f in src if f not in now),
            "recorded": True, "now": now}


def lineage(ws: str, cid: str) -> List[dict]:
    """The case and its parents (oldest last): id, name and the kinds of its own changes (the history is not copied
    by copy_case, so each case's changes are its own)."""
    out, seen, c = [], set(), cid
    while c and c not in seen:
        seen.add(c)
        try:
            case = C.read_case(ws, c)
        except C.CaseError:
            out.append({"id": c, "name": "（無い）", "changes": []})
            break
        out.append({"id": c, "name": case.get("name", ""), "changes": [x.get("what", "") for x in case.get("changes") or []]})
        c = case.get("parent")
    return out


def source_conditions(ws: str, cid: str) -> dict:
    """What a new case made from `cid` inherits (段 U1 (b)), shown before it is made: the demand source, the planned
    output, the supply policy, the cost premises, whether the price / opening inventory files are the source model's,
    the files changed from the source model, and the lineage. Also "lines" (the text for the screen)."""
    d = case_inputs(ws, cid)
    mv = model_vs_source(ws, cid)
    groups = []
    for label, files in SOURCE_GROUPS:
        st = []
        for f in files:
            if not mv["recorded"] or f not in mv["now"] or f in mv["added"]:
                st.append("unknown")
            else:
                st.append("changed" if f in mv["changed"] else "same")
        g = "changed" if "changed" in st else ("unknown" if "unknown" in st else "same")
        groups.append({"label": label, "files": list(files), "state": g, "text": FROM_SOURCE[g],
                       "unknown_files": [f for f, s in zip(files, st) if s == "unknown"]})
    lin = lineage(ws, cid)
    L = [f"複製元：{cid}　{d['name']}（状態 {d['state_display']}）",
         f"需要の元：{d['demand_source_note']}",
         "計画の生産量：" + ("；".join(f"{r['sku_id']} @ {r['node']} {r['text']}" for r in d["capacity"]) or "なし"),
         "供給の方針：" + (d["policy"]["short"] if d["policy"] else "なし"),
         "費用の前提：" + ("、".join(f"{f['label']}（週額 {f['weekly_amount']}）" for f in d["fixed_cost"]) or "なし")]
    for g in groups:
        L.append(f"{g['label']}：{g['text']}" + (f"（比べられないファイル {g['unknown_files']}）" if g["unknown_files"] else ""))
    if not mv["recorded"]:
        L.append("元のモデルから変わったファイル：未確認（作業に元のモデルの記録がありません）")
    else:
        L.append("元のモデルから変わったファイル：" + ("、".join(mv["changed"]) or "なし")
                 + (f"。増えたファイル：{'、'.join(mv['added'])}" if mv["added"] else "")
                 + (f"。無くなったファイル：{'、'.join(mv['removed'])}" if mv["removed"] else ""))
    L.append("系統：" + " ← ".join(f"{x['id']} {x['name']}" + (f"（{'・'.join(x['changes'])}）" if x["changes"] else "")
                                  for x in lin))
    L.append("新しい案は、需要だけを M01 の入力から作り直し、ほかの入力（能力・方針・費用・価格・在庫・配分）は複製元のまま"
             "引き継ぐ")
    return {"case": d, "groups": groups, "model_vs_source": {k: v for k, v in mv.items() if k != "now"},
            "lineage": lin, "lines": L}


# 段 U2：M02（来店・試用・購入型）の表示
ROUNDING_LARGE = "丸め差が大きい"
ROUNDING_HOLD = "丸め差が大きい組を含む比較は、優劣をそのまま採択理由にしない（保留）"
ROUNDING_NOTE = ("丸め差の目安（{p}%）は定常週だけの補助の判定。警告が無いことは、丸めの影響が小さい証明ではない")
PARTIAL_EVAL = "試用経由の部分評価"
ROUTE_CHECK = ("経路の確認：M01（定常の週販）は購入経路を区別しない。M02 の範囲が「試用経由の販売だけ」なら、比べている需要に"
               "含めた購入経路が同じかを確かめる（自動では検査しない）")


def rounding_line(r: dict) -> str:
    """The rounding gap of one pair (M02, or M01 with fractional steady lots): the same words for both methods."""
    from decimal import Decimal
    rel = r.get("max_steady_relative_gap")
    return (f"  丸め差（丸め後−丸め前）：累計 {Decimal(r['cumulative_gap']).normalize():+f} lot、定常週 {r['steady_weeks']} 週の最大の"
            f"相対差 {'—' if rel is None else f'{Decimal(rel) * 100:.1f}%'}" + (f"　⚠ {ROUNDING_LARGE}" if r["large"] else ""))


def m01_pair_lines(key: str, x: dict) -> List[str]:
    """One M01 pair whose steady lots are not integers (the trace's steady_base entry): before and after the rounding."""
    st = x["steady"]
    r = x["rounding"]
    after = sorted({w["rounded"] for w in r["weeks"] if w["steady_week"]})
    pre = "→".join(f"{s['lots_pre_round']}" + (f"（{s['start_week']}〜）" if len(st) > 1 else "") for s in st)
    return [f"{key}　{C.M01_LABEL}（{'、'.join(s['measure_id'] + '@' + s['version'] for s in st)}、出典の種類 "
            f"{'・'.join(dict.fromkeys(s['evidence_class'] for s in st))}）",
            f"  定常の週販：丸め前 {pre} lot／週（定常週の丸め後 {'・'.join(map(str, after)) or '—'} lot）", rounding_line(r)]


def m02_pair_lines(key: str, x: dict) -> List[str]:
    """One M02 pair (the trace's method_base entry): the heading and scope, the values with their natures, the base
    lots before rounding, the rounding gap (cumulative and the largest relative gap in the steady weeks)."""
    from decimal import Decimal
    r = x["rounding"]
    nat = {c: x.get(n, "") for c, n in zip(C.M02_VALUE_COLS, C.M02_NATURE_COLS)}
    vals = "・".join(f"{C.M02_VALUE_LABELS[c]} {x[c]}（{nat[c]}）" for c in C.M02_VALUE_COLS)
    lots = Decimal(x["lots_pre_round"])
    L = [f"{key}　{C.M02_HEADING}：{C.SCOPE_LABELS.get(x['scope'], x['scope'])}　（{x['input_id']}@{x['version']}、"
         f"出典の種類 {x['evidence_class']}）",
         f"  {vals}",
         f"  基本数量：{Decimal(x['units_per_week']).normalize():f} 個／週 ÷ cpu_size {x['cpu_size']} ＝ "
         f"丸め前 {lots.normalize():f} lot／週（定常週の丸め後 {min((w['rounded'] for w in r['weeks'] if w['steady_week']), default='—')}"
         f" lot）", rounding_line(r)]
    return L


def method_notes(ws: str, base: str, alt: str) -> List[str]:
    """段 U2: what a comparison including M02 pairs shows: the partial evaluation (trial route), the route check when a
    pair is M01 in one case and M02 in the other (or the scope differs), and the hold when a pair's rounding gap is
    large (M02, or M01 with fractional steady lots). [] when neither case has such pairs."""
    mb = {c: (C.method_base(ws, c) or {}) for c in (base, alt)}
    sb = {c: (C.steady_base(ws, c) or {}) for c in (base, alt)}
    if not any(mb.values()) and not any(sb.values()):
        return []
    out = []
    for c in (base, alt):
        if mb[c]:
            out.append(f"{c} は{C.M02_HEADING}（M02）の組を含む：" + "、".join(
                f"{k}（{PARTIAL_EVAL if x['scope'] == 'trial_route_only' else C.SCOPE_LABELS.get(x['scope'], x['scope'])}）"
                for k, x in sorted(mb[c].items())))
    diff = sorted({k for k in set(mb[base]) ^ set(mb[alt])} |
                  {k for k in set(mb[base]) & set(mb[alt]) if mb[base][k]["scope"] != mb[alt][k]["scope"]})
    if diff:
        out.append(f"{ROUTE_CHECK}：{'、'.join(diff)}")
    big = sorted({k for c in (base, alt) for k, x in {**mb[c], **sb[c]}.items() if x["rounding"]["large"]})
    if big:
        out.append(f"⚠ {ROUNDING_HOLD}：{'、'.join(big)}")
    import sys
    if C.REPO not in sys.path:
        sys.path.insert(0, C.REPO)
    from tools.gen_demand_from_measure_log import ROUNDING_GAP_WARN
    out.append(ROUNDING_NOTE.format(p=f"{ROUNDING_GAP_WARN * 100:.0f}"))
    return out


def demand_method_lines(dm: Optional[dict], mb: Optional[dict] = None, sb: Optional[dict] = None) -> List[str]:
    """The business record of the case's demand (段 U1) for ②. 段 U2: mb = the trace's method_base (the M02 pairs'
    scope, values and rounding). sb = the trace's steady_base (the M01 pairs whose steady lots are not integers)."""
    if not dm:
        return []
    L = [f"  方式：{dm.get('label') or dm.get('method_id')}（{dm.get('method_id')}・{dm.get('version')}。固定）"]
    for k in C.METHOD_TEXT_COLS:
        L.append(f"  {C.METHOD_TEXT_LABELS[k]}：{dm.get(k, '')}")
    b = dm.get("basis") or []
    if b and any(x.get("method") == "M02" for x in b):
        L.append("  組ごとの方式・値の性質・出典の種類：")
        for x in b:
            if x.get("method") == "M02":
                L.append(f"    {x['sku_id']}:{x['region']}　M02・{C.SCOPE_LABELS.get(x.get('scope'), x.get('scope'))}"
                         f"・立ち上がり {x['ramp_nature'] or '—'}・{x['evidence_class']}")
            else:
                L.append(f"    {x['sku_id']}:{x['region']}　M01・{x['steady_nature']}／{x['ramp_nature'] or '—'}"
                         f"・{x['evidence_class']}")
    elif b:
        L.append("  値の性質（定常／立ち上がり）・出典の種類：")
        L += [f"    {x['sku_id']}:{x['region']}　{x['steady_nature']}／{x['ramp_nature'] or '—'}・{x['evidence_class']}"
              for x in b]
    if mb:
        L.append(f"  {C.M02_HEADING}（M02 の組の入力値と丸め前後）：")
        for k, x in sorted(mb.items()):                  # the table's order (product x channel)
            L += ["    " + s for s in m02_pair_lines(k, x)]
    if sb:
        L.append("  定常の週販が小数の M01 の組（丸め前後）：")
        for k, x in sorted(sb.items()):
            L += ["    " + s for s in m01_pair_lines(k, x)]
    if dm.get("selection"):                              # 段 U3：方式の案内の要約と版（採用の方式は最終の入力から）
        from wom.cockpit import method_guide as G
        L += G.selection_lines(dm)
    L.append("  ※ 説明だけを直しても、実行し直しは要らない（実行の入力に入らない）")
    return L


# ── ③ 比較 ─────────────────────────────────────────────────────────────
def _min_supply_exact(ws: str, cid: str) -> Dict[tuple, bool]:
    """(sku, region, request week) -> True when the supply in scope equals the minimum supply
    (udp_min_supply_check.csv of a policy case). The value says whether the week was cut to the minimum
    (unallocated > 0) or the demand itself equals the minimum."""
    run = (C.read_case(ws, cid).get("run") or {})
    if not run.get("udp_dir"):
        return {}
    p = os.path.join(C.case_dir(ws, cid), run["udp_dir"], "udp_min_supply_check.csv")
    if not os.path.exists(p):
        return {}
    d = _csv(p)
    sel = os.path.join(C.case_dir(ws, cid), run["udp_dir"], "udp_selection_ledger.csv")
    q3 = {}
    if os.path.exists(sel):
        s = _csv(sel, dtype=str)
        q3 = {r["source_demand_ref"]: int(r["q3"]) for _, r in s.iterrows()}
    out = {}
    for _, r in d.iterrows():
        if int(r["min_supply_lots"]) > 0 and int(r["q2"]) == int(r["min_supply_lots"]):
            sku, reg, wk = r["source_demand_ref"].split("|")
            out[(sku, reg, wk)] = q3.get(r["source_demand_ref"], 0) > 0
    return out


def comparison(ws: str, base: str, alt: str) -> dict:
    """③ and the comparison part of ④. When the comparison is not 済み, only state and reason.
    When only the cost premises changed, everything but the fixed cost table (and the judgement paragraph)."""
    st = R.compare_status(ws, base, alt)
    d = compare_dir(ws, base, alt)
    out = {"base": base, "alt": alt, "state": st, "reason": "", "available": False, "cost_stale": False}
    if st not in (C.ST_DONE, R.ST_COST_CHANGED):
        if st == C.ST_NOT_RUN:
            left = [f"{c}（{x['state']}）" for c, x in ((c, C.status(ws, c)) for c in (base, alt)) if x["state"] != C.ST_DONE]
            out["label"] = "比べる表は未作成"
            out["reason"] = (f"案 {'・'.join(left)} の計画の結果が、まだ使えない。その案を実行してから「並べる」を押す" if left else
                             f"{base} と {alt} は、どちらも計算済み。比べる表だけを、まだ作っていない。「並べる」を押すと、計算済みの結果から"
                             f"表を作り、作業の compare/{base}__{alt} に保存する（計画は計算し直さない。案の入力と結果も変えない）")
        elif st == C.ST_CHANGED:
            out["reason"] = f"比べた後に案の入力が変わったか、案を実行し直した。{RECOMPARE}"
        else:
            rec = json.load(open(os.path.join(d, "compare.json"), encoding="utf-8"))
            out["reason"] = rec.get("message", "")
        return out
    out["available"] = True
    if st == R.ST_COST_CHANGED:
        out["cost_stale"] = True
        out["reason"] = f"費用の前提が変わった：{RECOMPARE}（固定費の表と「判断に要るもの」は出さない）"
    out["record"] = json.load(open(os.path.join(d, "compare.json"), encoding="utf-8"))
    out["supply"] = supply_view(ws, base, alt)
    out["supply_diff"] = supply_diff(out["supply"], base, alt)
    out["factory"] = factory_view(d, base, alt)
    out["money"] = money_view(d, base, alt, hide_fixed_cost=out["cost_stale"])
    raise_use(ws, d, base, alt, out["money"]["fixed_cost"])
    out["money"]["after_cost"] = after_cost_view(ws, d, base, alt, hide=out["cost_stale"])
    out["summary"] = summary(ws, base, alt, out)
    out["assumption"] = demand_assumption_view(ws, base, alt, out["record"], out["supply"])     # 段 D2
    out["profit_trace"] = profit_trace_view(ws, base, alt)                                       # 段 D2b
    out["promo_cost"] = promo_cost_view(ws, d, base, alt, out["record"], hide=out["cost_stale"])  # 段 D5
    if out["promo_cost"]["pending"]:
        out["money"]["ranking"] = PENDING
    return out


SUPPLY_KEYS = ["demand", "in_scope", "unallocated", "on_time", "early", "late", "backlog"]


def market_labels(d: str) -> Dict[tuple, str]:
    """(sku, demand region) -> 'sku:market（region）' (or 'sku:region' when the names are the same), from the
    comparison's market_map.csv (段 4 A2). Comparisons made before have no file: 'sku:region'."""
    p = os.path.join(d, "market_map.csv")
    out = {}
    if os.path.exists(p):
        for r in _csv(p, dtype=str, keep_default_na=False).itertuples():
            out[(r.sku_id, r.region)] = (f"{r.sku_id}:{r.market}（{r.region}）" if r.market != r.region
                                         else f"{r.sku_id}:{r.region}")
    return out


def key_text(sv: dict, sku: str, region: str) -> str:
    return (sv.get("labels") or {}).get((sku, region), f"{sku}:{region}")


def supply_view(ws: str, base: str, alt: str) -> dict:
    """Key x request week for both cases: demand, on time, early, late, unallocated (③),
    backlog after allocation (⑤), and the minimum-supply-exact mark."""
    d = compare_dir(ws, base, alt)
    p = os.path.join(d, "supply_allocation_by_request_week.csv")
    if os.path.exists(p):
        s = _csv(p, dtype={"request_week": str})
        m = {"demand": "q1_original", "in_scope": "q2_in_scope", "unallocated": "q3_unallocated",
             "on_time": "on_time", "early": "early", "late": "late", "backlog": "q5_backlog_end"}
        allocation = True
    else:
        s = _csv(os.path.join(d, "supply_by_request_week.csv"), dtype={"request_week": str})
        m = {"demand": "demand", "in_scope": "demand", "unallocated": None, "on_time": "on_time", "early": "early",
             "late": "late", "backlog": "backlog_end"}
        allocation = False
    marks = {base: _min_supply_exact(ws, base), alt: _min_supply_exact(ws, alt)}
    cells, totals = [], []
    for side, cid in (("base", base), ("alt", alt)):
        for _, r in s.iterrows():
            k = (r["sku_id"], r["region"], r["request_week"])
            x = {"case": cid, "side": side, "sku_id": k[0], "region": k[1], "request_week": k[2]}
            for name, col in m.items():
                x[name] = 0 if col is None else int(r[f"{col}_{side}"])
            x["min_supply_exact"] = k in marks[cid]
            x["cut_to_minimum"] = bool(marks[cid].get(k, False))
            cells.append(x)
    cdf = pd.DataFrame(cells)
    for (cid, side, sku, reg), g in cdf.groupby(["case", "side", "sku_id", "region"], sort=False):
        t = {k: int(g[k].sum()) for k in SUPPLY_KEYS}
        dl = t["on_time"] + t["early"] + t["late"]
        totals.append({"case": cid, "side": side, "sku_id": sku, "region": reg, **t,
                       "min_supply_exact_weeks": int(g["min_supply_exact"].sum()),
                       "cut_to_minimum_weeks": int(g["cut_to_minimum"].sum()),
                       # 到達点 6 A3: the allocation rule (② ÷ ①) and the delivery result (④ ÷ ①, ④ ÷ ②) apart
                       "r21": t["in_scope"] / t["demand"] if t["demand"] else None,
                       "r41": dl / t["demand"] if t["demand"] else None,
                       "r42": dl / t["in_scope"] if t["in_scope"] else None})
    return {"allocation": allocation, "cells": cdf, "totals": pd.DataFrame(totals),
            "weeks": list(dict.fromkeys(s["request_week"])),
            "keys": list(dict.fromkeys(zip(s["sku_id"], s["region"]))), "labels": market_labels(d)}


def fmt_pct(v) -> str:
    return "—" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v * 100:.1f}%"


def rule_and_result(sv: dict, base: str, alt: str) -> str:
    """到達点 6 A3: one sentence keeping the allocation rule (② ÷ ①) apart from the delivery result (④ ÷ ①).
    The tolerance of the result is not decided, so the result is not judged. Never says which case is better."""
    t = sv["totals"]
    rule, res = [], []
    for side, cid in (("base", base), ("alt", alt)):
        g = t[t["side"] == side]
        who = f"{'基準' if side == 'base' else '相手'} {cid}"
        r21 = [x for x in g["r21"] if pd.notna(x)]
        if (g["unallocated"] == 0).all():
            rule.append(f"{who} は配分なし（② ＝ ①）")
        elif r21:
            lo, hi = min(r21), max(r21)
            full = [key_text(sv, r.sku_id, r.region) for r in g.itertuples() if pd.notna(r.r21) and r.r21 >= 1]
            rule.append(f"{who} は {fmt_pct(lo)}〜{fmt_pct(hi)}" + (f"（100% は {'・'.join(full)}）" if full else ""))
        g41 = g[g["r41"].notna()]
        if len(g41):
            mn, mx = g41.loc[g41["r41"].idxmin()], g41.loc[g41["r41"].idxmax()]
            res.append(f"{who} は {fmt_pct(mn.r41)}（{key_text(sv, mn.sku_id, mn.region)}）〜"
                       f"{fmt_pct(mx.r41)}（{key_text(sv, mx.sku_id, mx.region)}）")
    return (f"配分の規則（② ÷ ①）：{'、'.join(rule)}。納品の結果（④ ÷ ①）：{'、'.join(res)}。"
            "結果の達否は未判定（許容の幅が未決）")


DIFF_COLS = ["demand", "on_time", "early", "late", "unallocated", "backlog", "min_supply_exact_weeks"]


def supply_diff(sv: dict, base: str, alt: str) -> pd.DataFrame:
    """Key totals: alt − base, only the keys where some difference is not 0 (empty = 供給の差なし)."""
    t = sv["totals"]
    b = t[t["side"] == "base"].set_index(["sku_id", "region"])
    a = t[t["side"] == "alt"].set_index(["sku_id", "region"])
    rows = []
    for k in sv["keys"]:
        dif = {c: int(a.loc[k, c]) - int(b.loc[k, c]) for c in DIFF_COLS}
        if any(dif.values()):
            rows.append({"sku_id": k[0], "region": k[1], **dif})
    return pd.DataFrame(rows, columns=["sku_id", "region"] + DIFF_COLS)


def factory_view(d: str, base: str, alt: str) -> dict:
    fw = _csv(os.path.join(d, "factory_weekly.csv"), dtype={"week": str})
    inv = _csv(os.path.join(d, "inventory_by_week_sku.csv"), dtype={"week": str})
    age = _csv(os.path.join(d, "age_summary.csv"), dtype=str)
    pw_p = os.path.join(d, "planned_output_weeks.csv")
    pw = _csv(pw_p, dtype=str, keep_default_na=False) if os.path.exists(pw_p) else pd.DataFrame()
    idle = _csv(os.path.join(d, "factory_idle_weeks.csv"), dtype={"week": str})
    inv_sum = []
    for p, g in inv.groupby("product"):
        last = g[g["week_index"] == g["week_index"].max()]
        inv_sum.append({"product": p, "lot_weeks_base": int(g["lots_base"].sum()),
                        "lot_weeks_alt": int(g["lots_alt"].sum()), "max_base": int(g["lots_base"].max()),
                        "max_alt": int(g["lots_alt"].max()), "end_base": int(last["lots_base"].sum()),
                        "end_alt": int(last["lots_alt"].sum())})
    a = age[age["channel"] == "*"][["case", "product", "deliveries", "fifo_age_max", "over_max_age"]]
    labels = list(dict.fromkeys(fw["week"]))
    # 段 4 A3: the factories to choose on the screen. One factory per SKU -> the SKU alone (as before);
    # several -> 'SKU @ factory'. Comparisons made before have no factory column.
    choices = []
    if "factory" in fw.columns:
        n = fw.groupby("product")["factory"].nunique()
        for (p, f) in dict.fromkeys(zip(fw["product"], fw["factory"])):
            choices.append({"label": p if n[p] == 1 else f"{p} @ {f}", "sku": p, "factory": f})
    else:
        choices = [{"label": p, "sku": p, "factory": None} for p in dict.fromkeys(fw["product"])]
    engine = ("capacity_source" in fw.columns and (fw["capacity_source"] == "engine").all())
    return {"weekly": fw, "inventory": inv, "inventory_summary": pd.DataFrame(inv_sum), "age": a,
            "planned_output_weeks": pw, "idle": idle, "labels": labels, "choices": choices,
            "capacity_from_engine": bool(engine),
            "boundary_weeks": [labels[0]] + labels[-4:] if len(labels) >= 5 else labels,
            "note": "計画の上限は soft の値（良品＝floor(cap_soft × 歩留まり)）。物理の上限（hard）は計画には使わない"
                    + ("。上限はエンジンが使った値（操業カレンダーのシフトを含む）" if engine else
                       "。上限は capacity_plan.csv の値で、エンジンの値ではない（この比較の実行には能力の記録が無い）")}


def _fc_display(r: pd.Series) -> dict:
    """One row of fixed_cost_breakeven.csv for the screen. Blank weekly amount of a present row = 未設定;
    a case without a row = 対象外 (0). The P0 after cost is shown on the 合計 row only (rule 3)."""
    x = {k: ("" if _blank(v) else v) for k, v in r.items()}
    total = x.get("cost_item") == "合計"
    x["label"] = "合計" if total else (x.get("display_name") or x.get("cost_item") or "（固定費の表なし）")
    for c in ("base", "alt"):
        if total:
            continue
        has = not _blank(x.get(f"paid_start_{c}"))
        wa = x.get(f"weekly_amount_{c}", "")
        if not has:
            x[f"weekly_amount_{c}"] = NOT_APPLICABLE
            x[f"cost_{c}"] = 0
        elif wa == "":
            x[f"weekly_amount_{c}"] = UNSET
            x[f"cost_{c}"] = UNSET
        x[f"P_after_{c}"] = ""                  # the after-cost profit lives on the 合計 row only
    if not total:
        x["delta_P_after"] = ""
    return x


def raise_use(ws: str, d: str, base: str, alt: str, rows: List[dict]) -> None:
    """保有費の依頼 A3: on the raise cost row, per case, the weeks the factory made exactly the raised planned output
    inside the paid weeks (made_at_cap_*) and the paid weeks it did not use (unused_* = W − made_at_cap_*), from the
    comparison's factory_weekly.csv and the (SKU, factory) the case raised (case_actions.raised_targets)."""
    from wom.cockpit import case_actions as A
    items = [r for r in rows if r.get("cost_item") == A.RAISE_ITEM]
    if not items:
        return
    fw = _csv(os.path.join(d, "factory_weekly.csv"), dtype={"week": str})
    labels = list(dict.fromkeys(fw.sort_values("week_index")["week"]))
    rp = (C._read_json(os.path.join(ws, C.WORKSPACE_FILE)).get("report_period") or {})
    for r in items:
        outside = str(r.get("count_outside_report", "")) in ("1", "1.0")
        ps, pe = (labels[0], labels[-1]) if outside else (rp.get("start", labels[0]), rp.get("end", labels[-1]))
        for side, cid in (("base", base), ("alt", alt)):
            r[f"made_at_cap_{side}"] = r[f"unused_{side}"] = r[f"use_note_{side}"] = ""
            if _blank(r.get(f"paid_start_{side}")):
                continue
            tg = A.raised_targets(ws, cid)
            if len(tg) != 1:
                r[f"use_note_{side}"] = ("引き上げた工場が見つからない" if not tg else
                                         "引き上げた工場が複数：" + "、".join(f"{s} @ {f}" for s, f in tg))
                continue
            sku, fac = tg[0]
            lo, hi = max(r[f"paid_start_{side}"], ps), min(r[f"paid_end_{side}"], pe)
            sel = (fw["case"] == cid) & (fw["product"] == sku) & (fw["week"] >= lo) & (fw["week"] <= hi)
            if "factory" in fw.columns:
                sel &= fw["factory"] == fac
            g = fw[sel]
            soft = pd.to_numeric(g["shippable_soft"], errors="coerce")
            at = int((soft.notna() & (g["production_lots"] == soft)).sum())
            r[f"made_at_cap_{side}"] = at
            r[f"unused_{side}"] = int(float(r[f"W_{side}"])) - at
            r[f"use_note_{side}"] = f"{sku} @ {fac}"


def after_cost_view(ws: str, d: str, base: str, alt: str, hide: bool = False) -> dict:
    """控除後の依頼 A3: the two cases' after-cost profit for each weekly amount scenario of the workspace
    (inputs/raise_cost_scenarios.csv) x holding rate, built from this comparison's outputs with the same function
    as the CLI (after_cost.after_cost_rows). Not shown when the workspace has no scenario table."""
    from wom.cockpit import after_cost as AC
    out = {"available": False, "shown": False, "rows": [], "reason": "",
           "title": "確保費の週額の仮置き（GPT-MC 見積もり）での控除後の差（相手 − 基準）"}
    try:
        scen = AC.read_raise_scenarios(ws)
    except AC.AfterCostError as e:
        out.update(shown=True, reason=str(e))
        return out
    if scen is None:
        return out                               # no table: not shown (the weekly amount stays 未設定)
    out["shown"] = True
    if hide:
        out["reason"] = f"費用の前提が変わった：{RECOMPARE}"
        return out
    hb_p = os.path.join(d, "holding_base.csv")
    if not os.path.exists(hb_p):
        out["reason"] = f"この比較には保有費の欄が無い（{RECOMPARE}）"
        return out
    fc = _csv(os.path.join(d, "fixed_cost_breakeven.csv"), dtype=str, keep_default_na=False)
    hb = _csv(hb_p)
    fw = _csv(os.path.join(d, "factory_weekly.csv"), dtype={"week": str})
    labels = list(dict.fromkeys(fw.sort_values("week_index")["week"]))
    rr = fc[fc["cost_item"] == AC.RAISE_ITEM]
    facts = []
    for side, cid in (("base", base), ("alt", alt)):
        ps = pe = ""
        w = 0
        if len(rr) and not _blank(rr.iloc[0][f"paid_start_{side}"]):
            ps, pe = rr.iloc[0][f"paid_start_{side}"], rr.iloc[0][f"paid_end_{side}"]
            w = int(float(rr.iloc[0][f"W_{side}"]))
        tot = hb[(hb["case"] == cid) & (hb["product"] == "*") & (hb["location_kind"] == "*")].set_index("period")
        facts.append({"case": cid, "P0": float(fc.iloc[0][f"P0_{side}"]), "paid_start": ps, "paid_end": pe, "W": w,
                      "kind": AC.raise_kind(ps, pe, labels[0], labels[-1]),
                      "B_report": float(tot["B_group_hq"].get("report", 0.0)),
                      "B_warmup": float(tot["B_group_hq"].get("warmup", 0.0))})
    rows = AC.after_cost_rows(scen, facts)
    pdiff = AC.pair_diffs(rows, base, alt)
    out.update(available=True, rows=pdiff.to_dict("records"), facts=facts, note=AC.OVERLAP_NOTE,
               status=sorted(set(scen["status"])))
    return out


def after_cost_sentence(av: dict) -> List[str]:
    """One sentence at the 10 % holding rate: the range of the after-cost difference over the scenarios,
    and per level. Never says which is better."""
    if not av.get("available"):
        return []
    g = [r for r in av["rows"] if r["holding_rate_text"] == "10%" and r["diff"] != NOT_COMPUTED]
    if not g:
        return []
    v = [float(r["diff"]) for r in g]
    levels = []
    for lv in dict.fromkeys(r["level"] for r in g):
        x = [float(r["diff"]) for r in g if r["level"] == lv]
        lo, hi = min(x), max(x)
        levels.append(f"{lv} {fmt_yen(lo)}" + ("" if fmt_yen(lo) == fmt_yen(hi) else f"〜{fmt_yen(hi)}"))
    prem = sorted({str(r["premium_pct"]) for r in g}, key=lambda t: float(t) if t else 0)
    return [f"確保費の週額の仮置き（GPT-MC 見積もり、{'・'.join(dict.fromkeys(r['level'] for r in g))}、"
            f"割増 {'・'.join(prem)}%）で、控除後の差（相手 − 基準、保有費 年率 10%）は "
            f"{fmt_yen(min(v))}〜{fmt_yen(max(v))} 円（{'、'.join(levels)}）"]


def holding_view(d: str, hide: bool = False) -> dict:
    """保有費の依頼 A3: tool 2's holding_sensitivity.csv for the screen (rates are placeholders)."""
    p = os.path.join(d, "holding_sensitivity.csv")
    if hide:
        return {"available": False, "rows": [], "reason": f"費用の前提が変わった：{RECOMPARE}"}
    if not os.path.exists(p):
        return {"available": False, "rows": [], "reason": f"この比較には保有費の欄が無い（{RECOMPARE}）"}
    hs = _csv(p, dtype=str, keep_default_na=False)
    rows = []
    for _, x in hs.iterrows():
        r = dict(x)
        r["rate_text"] = f"{float(x['annual_rate']) * 100:g}%"
        r["label"] = x.get("display_name") or x.get("cost_item") or "（固定費の表なし）"
        rows.append(r)
    return {"available": True, "rows": rows, "reason": "",
            "valuation_status": hs["valuation_status"].iloc[0] if len(hs) else "",
            "title": "在庫の保有費（感度。年率は仮置き、採用する率は未設定。P0 には入っていない）"}


def holding_sentence(hv: dict) -> List[str]:
    """One sentence per cost item: the boundary range over the placeholder rates. Never says which is better."""
    if not hv.get("available") or not hv["rows"]:
        return []
    out = []
    rates = sorted({float(r["annual_rate"]) for r in hv["rows"]})
    rt = f"年率 {rates[0] * 100:g}〜{rates[-1] * 100:g}% の仮置き" if len(rates) > 1 else f"年率 {rates[0] * 100:g}% の仮置き"
    for item in dict.fromkeys(r["cost_item"] for r in hv["rows"]):
        g = [r for r in hv["rows"] if r["cost_item"] == item]
        label = g[0]["label"]

        def rng(col, labcol):
            v = [_num(r[col]) for r in g]
            if all(x is not None for x in v):
                lo, hi = min(v), max(v)
                return f"{fmt_yen(lo)} 円／週" if fmt_yen(lo) == fmt_yen(hi) else f"{fmt_yen(lo)}〜{fmt_yen(hi)} 円／週"
            return "、".join(f"{r['rate_text']} {r[labcol]}" for r in g)
        if not item:
            out.append(f"在庫の保有費（{rt}）：保有費の差（相手 − 基準、助走を含む）"
                       + "、".join(f"{r['rate_text']} {fmt_yen(r['dH_total'])} 円" for r in g))
            continue
        out.append(f"在庫の保有費（{rt}）を入れると、{label}の境目は {rng('f_star_incl_warmup', 'boundary_incl_warmup')}"
                   f"（助走を含む。報告期間だけなら {rng('f_star_report_only', 'boundary_report_only')}）")
    return out


def money_view(d: str, base: str, alt: str, hide_fixed_cost: bool = False) -> dict:
    tot = _csv(os.path.join(d, "money_totals.csv"), dtype=str)
    rep = tot[tot["period"] == "report"]
    full = tot[tot["period"] == "full"]
    mb = _csv(os.path.join(d, "money_by_week_sku.csv"), dtype={"week": str})
    star = mb.groupby(["week_index", "week", "in_report"])[["profit_r2_base", "profit_r2_alt"]].sum().reset_index()
    r_ = star[star["in_report"].astype(str) == "True"].sort_values("week_index").copy()
    r_["cum_base"] = r_["profit_r2_base"].cumsum()
    r_["cum_alt"] = r_["profit_r2_alt"].cumsum()
    fc = _csv(os.path.join(d, "fixed_cost_breakeven.csv"), dtype=str, keep_default_na=False)
    rows = [_fc_display(r) for _, r in fc.iterrows()]
    names = {r["cost_item"]: r["label"] for r in rows if r.get("cost_item") not in ("", "合計")}
    for r in rows:                              # the assumption text of tool 2 names the items by code
        a = r.get("boundary_assumption", "")
        for code, label in names.items():
            a = a.replace(code, label)
        r["boundary_assumption"] = a
    if len(rows) == 1 and rows[0].get("cost_item") not in ("", "合計"):
        # one item: the after-cost profit of that item is the total -> a 合計 row the reader can rely on
        x = dict(rows[0])
        t = {k: "" for k in x}
        t.update({"cost_item": "合計", "label": "合計", "P0_base": x.get("P0_base"), "P0_alt": x.get("P0_alt"),
                  "delta_P0": x.get("delta_P0"), "valuation_status": x.get("valuation_status")})
        src = fc.iloc[0]
        for c in ("base", "alt"):
            t[f"cost_{c}"] = src[f"cost_{c}"] if src[f"cost_{c}"] != "" else (NOT_COMPUTED if x[f"weekly_amount_{c}"] == UNSET else 0)
            t[f"P_after_{c}"] = src[f"P_after_{c}"] if src[f"P_after_{c}"] != "" else (
                NOT_COMPUTED if x[f"weekly_amount_{c}"] == UNSET else x.get(f"P0_{c}"))
        t["delta_P_after"] = src["delta_P_after"] if src["delta_P_after"] != "" else NOT_COMPUTED
        rows.append(t)
    rows.sort(key=lambda r: 0 if r.get("cost_item") == "合計" else 1)          # the 合計 row on top
    unset = sorted({r["label"] for r in rows if r.get("cost_item") not in ("", "合計")
                    and UNSET in (r.get("weekly_amount_base"), r.get("weekly_amount_alt"))})
    no_table = any(r.get("cost_item", "") == "" for r in rows)
    ranking = PENDING if (unset or no_table or hide_fixed_cost) else "週額が設定済み：合計の行の控除後の差を見る"
    return {"report_by_product": rep, "full_by_product": full, "cumulative_report": r_,
            "fixed_cost": [] if hide_fixed_cost else [r for r in rows if r.get("cost_item")],
            "no_fixed_cost_table": no_table, "unset_costs": unset, "ranking": ranking,
            "hidden": hide_fixed_cost, "holding": holding_view(d, hide_fixed_cost)}


# ── 要点 ───────────────────────────────────────────────────────────────
def _inv_totals(fv: dict) -> tuple:
    s = fv["inventory_summary"]
    return int(s["lot_weeks_base"].sum()), int(s["lot_weeks_alt"].sum())


def _pct(b: int, a: int) -> str:
    return f"{(a - b) / b * 100:+.1f}%" if b else "—"


def inventory_text(fv: dict) -> str:
    """Lot-weeks per SKU and in total, base -> alt (difference in %)."""
    s = fv["inventory_summary"]
    parts = [f"{r.product} {r.lot_weeks_base:,} → {r.lot_weeks_alt:,}（{_pct(r.lot_weeks_base, r.lot_weeks_alt)}）"
             for r in s.itertuples()]
    lb, la = _inv_totals(fv)
    return "、".join(parts) + f"、計 {lb:,} → {la:,}（{_pct(lb, la)}）"


def _method_input_rows(ws: str, cid: str) -> Dict[str, dict]:
    """段 U2: the case's method inputs by input_id ({} when the case has none)."""
    p = os.path.join(C.case_dir(ws, cid), "model", C.METHOD_INPUTS)
    if not os.path.exists(p):
        return {}
    d = _csv(p, dtype=str, keep_default_na=False)
    return {r["input_id"]: dict(r) for _, r in d.iterrows()}


def method_input_diffs(ws: str, base: str, alt: str) -> List[str]:
    """段 U2: the 要点's 違い for the method inputs (M02). The values compare as numbers (0.10 and 0.1 are the
    same); the natures and the scope as text. The basis text is left out (the measure log line covers the notes)."""
    from decimal import Decimal, InvalidOperation
    xb, xa = _method_input_rows(ws, base), _method_input_rows(ws, alt)
    out = []
    for iid in sorted(set(xb) | set(xa)):
        x, y = xb.get(iid), xa.get(iid)
        if x is None or y is None:
            out.append(f"方式の入力 {iid}（基準 {'なし' if x is None else 'あり'}、相手 {'なし' if y is None else 'あり'}）")
            continue
        for c in C.M02_VALUE_COLS:
            try:
                same = Decimal(x.get(c, "").strip()) == Decimal(y.get(c, "").strip())
            except InvalidOperation:
                same = x.get(c, "").strip() == y.get(c, "").strip()
            if not same:
                out.append(f"方式の入力 {iid} の{C.M02_VALUE_LABELS[c]}（基準 {x.get(c)}、相手 {y.get(c)}）")
        names = {n: f"{C.M02_VALUE_LABELS[v]}の値の性質" for v, n in zip(C.M02_VALUE_COLS, C.M02_NATURE_COLS)}
        for c in C.M02_NATURE_COLS + ("scope",):
            if (x.get(c) or "").strip() != (y.get(c) or "").strip():
                sb, sa = ((C.SCOPE_SHORT.get(v, v) if c == "scope" else v) or "なし" for v in (x.get(c), y.get(c)))
                out.append(f"方式の入力 {iid} の{names.get(c, '範囲')}（基準 {sb}、相手 {sa}）")
    return out


def summary(ws: str, base: str, alt: str, cmp: dict) -> List[dict]:
    """Five paragraphs of the comparison, built from numbers already on the screen. Never says which is better."""
    B, A = side_label("base", base), side_label("alt", alt)
    out = []
    # 違い
    ib, ia = case_inputs(ws, base), case_inputs(ws, alt)
    diffs = []
    eb = {(r["sku_id"], r["region"]): r for r in ib["entry_plan"]}
    ea = {(r["sku_id"], r["region"]): r for r in ia["entry_plan"]}
    for k in sorted(set(eb) | set(ea)):
        x, y = eb.get(k, {}), ea.get(k, {})
        for col, name in (("launch_week", "投入週"), ("steady_lots_per_week", "定常の lot／週"),
                          ("ramp_weeks", "立ち上がりの週数"), ("ramp_ratio", "立ち上がりの割合")):
            if x.get(col) != y.get(col):
                diffs.append(f"{k[0]}:{k[1]} の{name}（基準 {x.get(col, 'なし')}、相手 {y.get(col, 'なし')}）")
        for col, name in (("basis_note", "根拠"), ("promotion_note", "販促のメモ")):     # 到達点 5: the text now in the files
            if (x.get(col) or "") != (y.get(col) or ""):
                diffs.append(f"{k[0]}:{k[1]} の{name}（基準「{x.get(col) or 'なし'}」、相手「{y.get(col) or 'なし'}」）")
    # 段 D1: the demand source and the measure log (the rows that differ are in measure_log_diff.csv)
    names = {C.SRC_ENTRY_PLAN: "投入の表", C.SRC_MEASURE_LOG: "施策の記録", C.SRC_DEMAND_ONLY: "需要 CSV だけ",
             "both": "投入の表と施策の記録の両方（実行できない）"}
    if ib["demand_source"] != ia["demand_source"]:
        diffs.append(f"需要の元（基準 {names[ib['demand_source']]}、相手 {names[ia['demand_source']]}）")
    elif ib["demand_source"] == C.SRC_MEASURE_LOG and ib["measure_log_sha256"] != ia["measure_log_sha256"]:
        diffs.append("施策の記録（違う行は比較の measure_log_diff.csv）")
    diffs += method_input_diffs(ws, base, alt)                   # 段 U2：方式の入力（M02）の値の違い
    late = notes_changed_after_compare(ws, base, alt)
    if late:
        diffs.append(f"（根拠の文は比べた後に変わった（数字は同じ）：{'、'.join(late)}）")
    cb = {(r["sku_id"], r["node"]): r for r in ib["capacity"]}
    ca = {(r["sku_id"], r["node"]): r for r in ia["capacity"]}
    for k in sorted(set(cb) | set(ca)):
        x, y = cb.get(k, {}), ca.get(k, {})
        if x.get("calendar") or y.get("calendar"):
            if (x.get("text"), x.get("shifts")) != (y.get("text"), y.get("shifts")):
                diffs.append(f"{k[0]} @ {k[1]} の計画の生産量（基準 {x.get('text')}；相手 {y.get('text')}）")
        elif (x.get("max_supply"), x.get("cap_soft")) != (y.get("max_supply"), y.get("cap_soft")):
            diffs.append(f"{k[0]} の計画の生産量（cap_soft 基準 {x.get('cap_soft')}、相手 {y.get('cap_soft')}；"
                         f"max_supply 基準 {x.get('max_supply')}、相手 {y.get('max_supply')}）")
    if (ib["policy"] or {}).get("short") != (ia["policy"] or {}).get("short") or \
            {k: v for k, v in (ib["policy"] or {}).items() if k.endswith("_file")} != \
            {k: v for k, v in (ia["policy"] or {}).items() if k.endswith("_file")}:
        pb, pa = ib["policy"] or {}, ia["policy"] or {}
        if pb.get("short") != pa.get("short"):
            diffs.append(f"供給の方針（基準 {pb.get('short', 'なし')}、相手 {pa.get('short', 'なし')}）")
        for col, name in (("allocation_file", "数量枠"), ("policy_file", "最低供給量")):
            if pb and pa and pb.get(col) != pa.get(col):
                diffs.append(f"{name}のファイル（基準 {os.path.basename(pb.get(col) or '') or 'なし'}、"
                             f"相手 {os.path.basename(pa.get(col) or '') or 'なし'}）")
    fb = {f["cost_item"]: f for f in ib["fixed_cost"]}
    fa = {f["cost_item"]: f for f in ia["fixed_cost"]}
    for k in sorted(set(fb) | set(fa)):
        x, y = fb.get(k), fa.get(k)
        name = (x or y)["label"]
        if x is None or y is None:
            diffs.append(f"{name}（{'相手' if x is None else '基準'}だけにある）")
        elif (x["paid"], x["weekly_amount"], x["count_outside_report"]) != (y["paid"], y["weekly_amount"],
                                                                            y["count_outside_report"]):
            diffs.append(f"{name}の有償の週（基準 {x['paid']}、相手 {y['paid']}）")
    out.append({"title": "違い", "text": ("2 案で違う入力：" + "、".join(diffs) + "。") if diffs else "入力の違いなし。"})
    # 工場
    fv = cmp["factory"]
    labels = fv["labels"]
    pw = fv["planned_output_weeks"]
    if len(pw) and "row" in pw.columns:
        per_value = pw[pw["row"] == "値ごと"]
        pw = pw[pw["row"] != "値ごと"]
    else:
        per_value = pd.DataFrame()
    parts = []
    multi = set(pw.groupby("product")["factory"].nunique().loc[lambda x: x > 1].index) if len(pw) else set()
    if len(pw):
        for (sku, fac), g in pw.groupby(["product", "factory"], sort=False):
            rb = g[g["case"] == base]
            ra = g[g["case"] == alt]
            if rb.empty or ra.empty:
                continue
            rb, ra = rb.iloc[0], ra.iloc[0]
            fw = fv["weekly"]
            fsel = (fw["factory"] == fac) if "factory" in fw.columns else True
            made = {c: int(fw[(fw["case"] == c) & (fw["product"] == sku) & fsel]["production_lots"].sum())
                    for c in (base, alt)}
            name = f"{sku} @ {fac}" if sku in multi else sku
            same = all(r.span_weeks == r.weeks_at_cap for r in (rb, ra))
            if not (rb.shippable_soft_values or ra.shippable_soft_values):
                t = f"{name}：計画の上限（soft）なし（設備の上限だけで動く）。"
            else:
                t = (f"{name}：上限（良品）基準 {rb.shippable_soft_values or 'なし'}・相手 {ra.shippable_soft_values or 'なし'} lot／週。"
                     f"上限ちょうど作った期間 基準 {rb.first_week_at_cap}〜{rb.last_week_at_cap}（{rb.span_weeks} 週）、"
                     f"相手 {ra.first_week_at_cap}〜{ra.last_week_at_cap}（{ra.span_weeks} 週）"
                     + ("、2 案とも途中に穴なし" if same else "") + "。")
            if rb.first_week_at_cap in labels and ra.first_week_at_cap in labels:
                dw = labels.index(rb.first_week_at_cap) - labels.index(ra.first_week_at_cap)
                if dw > 0:
                    t += f"相手は {dw} 週早く作り始めた。"
                elif dw < 0:
                    t += f"相手は {-dw} 週遅く作り始めた。"
            if made[base] != made[alt]:
                t += f"作った量 基準 {made[base]:,}・相手 {made[alt]:,} lot（差 {made[alt] - made[base]:+,}）。"
            for c, who in ((base, "基準"), (alt, "相手")):
                pv = (per_value[(per_value["case"] == c) & (per_value["product"] == sku) & (per_value["factory"] == fac)]
                      if len(per_value) else per_value)
                if len(pv):
                    t += f"{who}は週で上限が違う：" + "、".join(
                        f"上限 {r.shippable_soft_values} の {r.planned_weeks} 週（{r.planned_first_week}〜"
                        f"{r.planned_last_week}）のうち、ちょうど作った週 {r.weeks_at_cap}" for r in pv.itertuples()) + "。"
            parts.append(t)
    parts.append(f"在庫 lot・週（基準 → 相手）：{inventory_text(fv)}。")
    out.append({"title": "工場", "text": "".join(parts)})
    # 供給
    sv, sd = cmp["supply"], cmp["supply_diff"]
    t = sv["totals"]
    parts = []
    for r in sd.itertuples():
        ch = [f"{n} {getattr(r, c):+,}" for c, n in (("unallocated", "未配分"), ("backlog", "配分後の未充足"),
                                                      ("late", "遅配"), ("demand", "需要"), ("on_time", "当週"))
              if getattr(r, c)]
        if ch:
            parts.append(f"{key_text(sv, r.sku_id, r.region)} は 相手 − 基準 で " + "、".join(ch))
    if not parts:
        parts.append("鍵ごとの供給の差なし")
    full = []
    for sku in sorted(set(t["sku_id"])):
        g = t[t["sku_id"] == sku]
        if ((g["on_time"] + g["early"] + g["late"]) == g["demand"]).all():
            full.append(sku)
    text = "。".join(parts) + "。" + rule_and_result(sv, base, alt) + "。"
    if full:
        text += f"{'・'.join(full)} は 2 案とも需要が全部届いた。"
    for c in common_shortages(sv):
        text += c + "。"
    out.append({"title": "供給", "text": text})
    # お金
    mv = cmp["money"]
    rep = mv["report_by_product"]
    star = rep[rep["product"] == "*"].iloc[0]
    by = [f"{r.product} {fmt_yen(r.profit_r2_diff)}" for r in rep.itertuples() if r.product != "*"
          and abs(float(r.profit_r2_diff)) >= 0.5]
    fullr = mv["full_by_product"]
    fs = fullr[fullr["product"] == "*"]
    text = (f"報告期間の P0（固定費の前）基準 {fmt_yen(star.profit_r2_base)}・相手 {fmt_yen(star.profit_r2_alt)}、"
            f"差 {fmt_yen(star.profit_r2_diff)} 円" + (f"（内訳 {'、'.join(by)}）" if by else "") + "。")
    if len(fs):
        text += f"（参考：全計画期間の差 {fmt_yen(fs.iloc[0].profit_r2_diff)} 円）"
    out.append({"title": "お金", "text": text})
    # 判断に要るもの
    if mv["hidden"]:
        out.append({"title": "判断に要るもの", "text": f"費用の前提が変わった：{RECOMPARE}（境目は出さない）。"})
    elif mv["no_fixed_cost_table"]:
        out.append({"title": "判断に要るもの", "text": f"費用の前提が無い：採算の順位は{PENDING}。"})
    else:
        parts = []
        for r in mv["fixed_cost"]:
            if r.get("cost_item") == "合計":
                continue
            parts.append(_judgement(r))
        tot = [r for r in mv["fixed_cost"] if r.get("cost_item") == "合計"]
        if tot and tot[0].get("delta_P_after") not in ("", NOT_COMPUTED):
            parts.append(f"週額を入れた費用を引いた後の差（相手 − 基準）{fmt_yen(tot[0]['delta_P_after'])} 円")
        elif mv["unset_costs"]:
            parts.append(f"週額が未設定の費用があるので、控除後の利益は{NOT_COMPUTED}、採算の順位は{PENDING}")
        parts += holding_sentence(mv["holding"])
        parts += after_cost_sentence(mv.get("after_cost") or {})
        out.append({"title": "判断に要るもの", "text": "。".join(parts) + "。"})
    return out


def _judgement(r: dict) -> str:
    """One cost item in words, from its row of the fixed cost table (no new numbers)."""
    name = r["label"]
    dw = _num(r.get("delta_W"))
    f = _num(r.get("f_star_per_week"))
    unset = UNSET in (r.get("weekly_amount_base"), r.get("weekly_amount_alt"))
    assume = r.get("boundary_assumption", "")
    if dw == 0 and NOT_APPLICABLE not in (r.get("weekly_amount_base"), r.get("weekly_amount_alt")):
        return f"{name}：両案で同じ週数（{r.get('W_base')} 週）なので打ち消し合う"
    if not unset:
        cb, ca = _num(r.get("cost_base")) or 0, _num(r.get("cost_alt")) or 0
        return f"{name}：費用 基準 {fmt_yen(cb)}・相手 {fmt_yen(ca)} 円（差 {fmt_yen(ca - cb)} 円）"
    wtxt = f"有償の週 基準 {r.get('W_base')}・相手 {r.get('W_alt')} 週（差 {r.get('delta_W')}）"
    if f is not None and dw is not None:
        dp = _num(r.get("delta_P0_net")) if not _blank(r.get("delta_P0_net")) else _num(r.get("delta_P0"))
        if dw > 0 and (dp or 0) > 0:
            t = (f"{name}：週額は未設定。{wtxt}。週額が {fmt_yen(f)} 円／週より小さければ相手の試算利益が上、"
                 f"等しければ同額、大きければ基準が上")
        else:
            t = f"{name}：週額は未設定。{wtxt}。境目 {fmt_yen(f)} 円／週（{r.get('boundary', '')}）"
    else:
        t = f"{name}：週額は未設定。{wtxt}。{r.get('boundary', '')}"
    if assume:
        t += f"（{assume}）"
    return t


def common_shortages(sv: dict) -> List[str]:
    """Keys whose unallocated or backlog-after-allocation is the same (and > 0) in both cases."""
    t = sv["totals"]
    b = t[t["side"] == "base"].set_index(["sku_id", "region"])
    a = t[t["side"] == "alt"].set_index(["sku_id", "region"])
    out = []
    for k in sv["keys"]:
        for c, n in (("unallocated", "未配分"), ("backlog", "配分後の未充足")):
            if int(b.loc[k, c]) > 0 and int(b.loc[k, c]) == int(a.loc[k, c]):
                out.append(f"{key_text(sv, k[0], k[1])} の{n} {int(b.loc[k, c]):,} lot は 2 案に共通（比べている入力では変わらない）")
    return out


# ── ④ 読むときの注意 ─────────────────────────────────────────────────────
# ── 段 D2：需要の仮定（施策の記録の違い・需要の差・原因の施策の行） ──────────────────────
# 設計 requests/WOM_DemandPlanning_StepD2_DemandAssumptionTab_v0.1.md §3。読むだけ（比較のフォルダの CSV と
# compare.json、両案の plan_measure_log.csv）。数字を作り直さない。
LOG_DIFF_COLS = ["measure_id", "measure_kind", "sku_id", "region", "change", "affects_quantity", "column", "value_a",
                 "value_b", "version_a", "version_b"]
ATTR_COLS = ["sku_id", "region", "week", "qty_a", "qty_b", "diff", "rows_a", "rows_b", "cause_rows", "cause_note"]
MEASURE_COLS = ["measure_id", "version", "measure_kind", "sku_id", "region", "start_week", "end_week", "param_1",
                "param_2", "evidence_class", "basis_note"]
METHOD_DIFF_COLS = ["input_id", "sku_id", "region", "change", "affects_quantity", "column", "value_a", "value_b",
                    "version_a", "version_b"]
METHOD_KIND = "方式の入力（M02）"
METHOD_BAND_NOTE = "方式の入力は、出典の種類と各値の性質を分けて判定（どちらかが仮定なら仮定。両案を見る）"
NO_QTY_EFFECT = "数量計算への影響なし"
ASSUMPTION_BAND = "この差の原因の行は、仮定（教育用）です。実証された効果ではありません"
SAME_DEMAND = "この週の需要は、両案で同じです"
DEPENDENCY = "依存（移し替え・変えていない）"
EARLY_RESULT_NOTE = ("結果の差が、需要の差より前の週から出ています。需要の差のある要求週の Lot_ID の費用が、前の週に"
                     "計上されるためと考えられます（確認した例：設例の W09 の差は、要求週 W14 の 4 つの Lot_ID の倉庫費）。"
                     "個々の週の理由は、工場の見出し・明細で確かめてください")
OLD_COMPARE = ("この比較には施策の記録の比較の記録がありません（段 D1 より前に並べた比較）。両案が施策の記録を持つなら、"
               f"{RECOMPARE}と出ます")


def _need_cols(df: pd.DataFrame, cols: List[str], name: str) -> None:
    miss = [c for c in cols if c not in df.columns]
    if miss:
        raise ValueError(f"{name} に列がありません：{', '.join(miss)}")


def _ids(s: str) -> List[str]:
    return [x for x in str(s or "").split(";") if x]


def _strip_ver(ref: str) -> str:
    return ref.split("@", 1)[0]


def demand_assumption_view(ws: str, base: str, alt: str, record: dict, sv: Optional[dict] = None) -> dict:
    """The 需要の仮定 tab. {"available", "reason", "error", "log_diff", "attribution", "totals", "logs", "band",
    "start", "notices", "link"}. Not available (reason only, no tables) when the cases do not both hold a measure
    log. A missing file, column or value is an error (shown as such, never an empty table)."""
    out = {"available": False, "reason": "", "error": "", "notices": [], "band": "", "start": {}, "link": {}}
    if "measure_log_compare" not in record:
        out["reason"] = OLD_COMPARE
        return out
    mlc = record.get("measure_log_compare")
    if not mlc:
        out["reason"] = record.get("measure_log_compare_skipped") or "施策の記録の比較は出していない"
        return out
    d = compare_dir(ws, base, alt)
    try:
        ld = _csv(os.path.join(d, "measure_log_diff.csv"), dtype=str, keep_default_na=False)
        _need_cols(ld, LOG_DIFF_COLS, "measure_log_diff.csv")
        at = _csv(os.path.join(d, "demand_attribution.csv"), dtype=str, keep_default_na=False)
        _need_cols(at, ATTR_COLS, "demand_attribution.csv")
        for c in ("sku_id", "region", "week", "qty_a", "qty_b", "diff"):
            bad = at[at[c].str.strip() == ""]
            if len(bad):
                raise ValueError(f"demand_attribution.csv の {c} が空の行があります（{len(bad)} 行）")
        for c in ("qty_a", "qty_b", "diff"):
            at[c] = at[c].astype(int)
        if ((at["qty_b"] - at["qty_a"]) != at["diff"]).any():
            raise ValueError("demand_attribution.csv の diff が qty_b − qty_a と合わない行があります")
        if (at["diff"] != 0).any() and (at.loc[at["diff"] != 0, "cause_rows"].str.strip() == "").any():
            raise ValueError("demand_attribution.csv に原因（cause_rows）の無い差の行があります")
        ld["affects_quantity"] = ld["affects_quantity"].astype(int)
        logs = {}
        for side, cid in (("base", base), ("alt", alt)):
            p = os.path.join(C.case_dir(ws, cid), "model", C.MEASURE_LOG)
            lg = _csv(p, dtype=str, keep_default_na=False)
            _need_cols(lg, MEASURE_COLS, f"{cid} の {C.MEASURE_LOG}")
            logs[side] = {r["measure_id"]: r for r in lg.to_dict("records")}
        md, minp = None, {"base": {}, "alt": {}}            # 段 U2：方式の入力（比較の記録にあるときだけ）
        if mlc.get("method_input_diff"):
            md = _csv(os.path.join(d, mlc["method_input_diff"]), dtype=str, keep_default_na=False)
            _need_cols(md, METHOD_DIFF_COLS, mlc["method_input_diff"])
            md["affects_quantity"] = md["affects_quantity"].astype(int)
            for side, cid in (("base", base), ("alt", alt)):
                p = os.path.join(C.case_dir(ws, cid), "model", C.METHOD_INPUTS)
                if os.path.exists(p):
                    minp[side] = {r["input_id"]: r for r in _csv(p, dtype=str, keep_default_na=False).to_dict("records")}
    except FileNotFoundError as e:
        out["error"] = f"施策の記録の比較のファイルがありません：{os.path.basename(str(e.filename))}"
        return out
    except ValueError as e:
        out["error"] = str(e)
        return out
    tot = {"base": int(mlc["total_a"]), "alt": int(mlc["total_b"]), "diff": int(mlc["total_diff"])}
    if int(at["diff"].sum()) != tot["diff"]:
        out["error"] = (f"demand_attribution.csv の差の合計 {int(at['diff'].sum()):+,} が compare.json の "
                        f"{tot['diff']:+,} と合いません")
        return out
    out.update(available=True, log_diff=ld, attribution=at, totals=tot, logs=logs,
               notices=list(mlc.get("notices") or []), method_diff=md, method_inputs=minp,
               method_notes=method_notes(ws, base, alt))
    causes = sorted({c for s in at["cause_rows"] for c in _ids(s)})
    in_ids = [c for c in causes if c in minp["base"] or c in minp["alt"]]
    ev = {c: (logs["alt"].get(c) or logs["base"].get(c) or {}).get("evidence_class", "") for c in causes
          if c not in in_ids}
    n_assume = sum(1 for c in ev if ev[c] == "assumption") + sum(1 for c in in_ids if method_input_assumed(minp, c))
    if n_assume:
        out["band"] = f"⚠ {ASSUMPTION_BAND}（原因の行 {len(causes)} 行のうち、根拠が仮定（assumption）の行 {n_assume} 行）"
        if in_ids:
            out["band"] += f"。{METHOD_BAND_NOTE}"
    out["start"] = start_weeks(d, at)
    out["link"] = link_check(sv, at) if sv is not None else {"ok": True, "reason": ""}
    return out


def method_input_assumed(minp: dict, iid: str) -> bool:
    """段 U2 (R5): a method input row counts as an assumption when, on either side, its source kind is assumption or
    the nature of any of its values is 仮定 (a primary source with an assumed trial rate is an assumption)."""
    for side in ("base", "alt"):
        r = minp[side].get(iid)
        if r and (r.get("evidence_class") == "assumption" or any(r.get(n) == "仮定" for n in C.M02_NATURE_COLS)):
            return True
    return False


def start_weeks(d: str, at: pd.DataFrame) -> dict:
    """The first week of the result difference (supply by request week, P0 by booking week, from tool 2's
    diff_weeks.csv) next to the first week of the demand difference. The caution only when a result is earlier."""
    nz = at[at["diff"] != 0]
    out = {"demand": min(nz["week"]) if len(nz) else "", "supply": "", "money": "", "early": False, "note": "",
           "text": ""}
    p = os.path.join(d, "diff_weeks.csv")
    if os.path.exists(p):
        dw = _csv(p, dtype=str, keep_default_na=False)
        first = dw[dw["which"] == "first"].set_index("measure")["week"].to_dict()
        out["supply"] = first.get("supply_by_request_week", "")
        out["money"] = first.get("profit_r2_by_week", "")
    res = [w for w in (out["supply"], out["money"]) if w]
    out["text"] = (f"結果の差の始まり：供給（要求週）{out['supply'] or '差なし'}、金額（P0、計上週）{out['money'] or '差なし'}"
                   f" ／ 需要の差の始まり：{out['demand'] or '差なし'}")
    if not os.path.exists(p):
        out["text"] += "（diff_weeks.csv が無い：結果の始まりの週は出せない）"
    if out["demand"] and res and min(res) < out["demand"]:
        out["early"], out["note"] = True, EARLY_RESULT_NOTE
    return out


def link_check(sv: dict, at: pd.DataFrame) -> dict:
    """The demand difference and the supply table are joined on (product, demand region). A key of the demand
    difference that the supply table does not have means the names do not link (the button is disabled)."""
    keys = set(sv["keys"])
    miss = sorted({(r.sku_id, r.region) for r in at.itertuples()} - keys)
    if miss:
        return {"ok": False, "reason": "需要の差の鍵が供給の表に見つかりません（market_map.csv の市場の名前と販路の名前が"
                                       f"結べない）：{'、'.join(f'{s}:{g}' for s, g in miss)}"}
    return {"ok": True, "reason": ""}


def log_diff_rows(av: dict, show_same: bool = False) -> List[dict]:
    """The rows of the measure log difference as shown. A change with no effect on the quantity (description,
    evidence, version only) is kept and marked with the text (and gray on the screen); unchanged rows are hidden
    unless show_same."""
    rows = []
    for r in av["log_diff"].to_dict("records"):
        if r["change"] == "same" and not show_same:
            continue
        if r["change"] == "same":
            eff = "変えていない"
        else:
            eff = "あり" if r["affects_quantity"] else NO_QTY_EFFECT
        ver = (f"{r['version_a'] or '—'} → {r['version_b'] or '—'}" if r["version_a"] != r["version_b"]
               else r["version_a"])
        rows.append({**r, "effect": eff, "gray": r["change"] != "same" and not r["affects_quantity"],
                     "version_text": ver})
    md = av.get("method_diff")                    # 段 U2：方式の入力の違い（施策の行の後に）
    if md is not None:
        for r in md.to_dict("records"):
            if r["change"] == "same" and not show_same:
                continue
            eff = "変えていない" if r["change"] == "same" else ("あり" if r["affects_quantity"] else NO_QTY_EFFECT)
            ver = (f"{r['version_a'] or '—'} → {r['version_b'] or '—'}" if r["version_a"] != r["version_b"]
                   else r["version_a"])
            rows.append({**r, "measure_id": r["input_id"], "measure_kind": METHOD_KIND, "effect": eff,
                         "gray": r["change"] != "same" and not r["affects_quantity"], "version_text": ver})
    return rows


def attribution_rows(av: dict, sku: str = "", region: str = "") -> pd.DataFrame:
    at = av["attribution"]
    if sku:
        at = at[at["sku_id"] == sku]
    if region:
        at = at[at["region"] == region]
    return at


def _pair(a: str, b: str) -> str:
    return a if a == b else f"{a or '—'} → {b or '—'}"


def cause_rows(av: dict, sku: str, region: str, week: str) -> dict:
    """The cause rows of one demand difference (product x market x request week): {"found", "message", "row",
    "rows"}. Each row: the measure with its version (base → alt), kind, start and end weeks and parameters
    (base → alt), evidence class and description. A channel_shift used for this week (not changed) is listed after
    the causes, so the dependency of a moved quantity is visible."""
    at = av["attribution"]
    hit = at[(at["sku_id"] == sku) & (at["region"] == region) & (at["week"] == week)]
    if hit.empty:
        return {"found": False, "message": SAME_DEMAND, "row": None, "rows": []}
    r = hit.iloc[0].to_dict()
    lb, la = av["logs"]["base"], av["logs"]["alt"]
    out = []
    causes = _ids(r["cause_rows"])
    used = [_strip_ver(x) for x in _ids(r["rows_a"]) + _ids(r["rows_b"])]
    shifts = [m for m in dict.fromkeys(used) if m not in causes
              and (la.get(m) or lb.get(m) or {}).get("measure_kind") == "channel_shift"]
    mi = av.get("method_inputs") or {"base": {}, "alt": {}}
    for role, mids in (("原因", causes), (DEPENDENCY, shifts)):
        for m in mids:
            if m in mi["base"] or m in mi["alt"]:          # 段 U2：方式の入力の行
                b, a = mi["base"].get(m, {}), mi["alt"].get(m, {})
                g = lambda c: _pair(b.get(c, ""), a.get(c, ""))
                out.append({"role": role, "measure": f"{m}@{g('version')}", "measure_id": m, "kind": METHOD_KIND,
                            "sku_id": a.get("sku_id") or b.get("sku_id", ""),
                            "region": a.get("region") or b.get("region", ""), "start_week": "", "end_week": "",
                            "param_1": "・".join(f"{C.M02_VALUE_LABELS[c]} {g(c)}" for c in C.M02_VALUE_COLS),
                            "param_2": "範囲 " + g("scope") + "・性質 " + "／".join(g(n) for n in C.M02_NATURE_COLS),
                            "evidence_class": g("evidence_class"), "basis_note": g("basis_note"),
                            "in_base": bool(b), "in_alt": bool(a)})
                continue
            b, a = lb.get(m, {}), la.get(m, {})
            g = lambda c: _pair(b.get(c, ""), a.get(c, ""))
            out.append({"role": role, "measure": f"{m}@{g('version')}", "measure_id": m,
                        "kind": a.get("measure_kind") or b.get("measure_kind", ""),
                        "sku_id": a.get("sku_id") or b.get("sku_id", ""), "region": a.get("region") or b.get("region", ""),
                        "start_week": g("start_week"), "end_week": g("end_week"), "param_1": g("param_1"),
                        "param_2": g("param_2"), "evidence_class": g("evidence_class"), "basis_note": g("basis_note"),
                        "in_base": bool(b), "in_alt": bool(a)})
    return {"found": True, "message": r["cause_note"], "row": r, "rows": out}


def first_supply_week(sv: dict, base: str, alt: str, sku: str, region: str) -> str:
    """The first request week where the supply of one key differs between the cases ('' when none)."""
    c = sv["cells"]
    cols = SUPPLY_KEYS
    b = c[(c["case"] == base) & (c["sku_id"] == sku) & (c["region"] == region)].set_index("request_week")[cols]
    a = c[(c["case"] == alt) & (c["sku_id"] == sku) & (c["region"] == region)].set_index("request_week")[cols]
    for w in sv["weeks"]:
        if w in b.index and w in a.index and (b.loc[w] != a.loc[w]).any():
            return w
    return ""


# ── 段 D5：販促の追加費用（販促ごとの評価・控除後の差・案をまたぐ対応） ────────────────────────────
PROMO_STATE_TEXT = {"before": "追加費用評価前（費用の行なし）", "unset": "未設定（週額が空欄）", "zero": "0 円（確定）",
                    "positive": "正の金額"}
PROMO_COST_TITLE = "追加した販促の費用（Lot_ID に戻れない：費用の前提の行。報告期間で数える）"
PROMO_PENDING = "追加費用が未評価の販促があります。採算判断は保留です"
PROMO_SAME_CODE = "同じ費目コード（製品・販路・開始週が同じ）"
PROMO_MOVED = "開始週の変更による対応"
PROMO_UNKNOWN = "対応未確定"
PROMO_FULL_NOTE = "上の「全計画期間の P0 差」からは引かない。期間が違う"
PROMO_ADDED = "相手だけ（相手で追加）"
PROMO_REMOVED = "基準だけ（相手では除外）"


def linked_cost_label(measure_id: str) -> str:
    return f"{measure_id} に結ばれた費用"


def promo_states(ws: str, cid: str) -> List[dict]:
    """The promotions (promo_uplift) of the case's measure log, each with the state of its additional cost: no cost
    row (before) / blank weekly amount (unset) / 0 yen (zero) / a positive amount (positive). Judged per promotion,
    also when the case has other cost rows (e.g. the raise cost)."""
    try:
        if C.demand_source(ws, cid) != C.SRC_MEASURE_LOG:
            return []
        _f, rows, _p = C.read_measure_log(ws, cid)
    except C.CaseError:
        return []
    cost = {}
    for r in C.promo_cost_rows(ws, cid):
        t = C.promo_cost_tag(r["note"])
        if t:
            cost[t["measure"]] = r
    out = []
    for r in rows:
        if (r.get("measure_kind") or "").strip() != "promo_uplift":
            continue
        mid = (r.get("measure_id") or "").strip()
        c = cost.get(mid)
        wa = (c or {}).get("weekly_amount", "")
        st = "before" if c is None else "unset" if wa == "" else "zero" if float(wa) == 0 else "positive"
        out.append({"case": cid, "measure_id": mid, "version": (r.get("version") or "").strip(),
                    "sku_id": r["sku_id"].strip(), "region": r["region"].strip(),
                    "start_week": r["start_week"].strip(), "end_week": r["end_week"].strip(),
                    "cost_item": (c or {}).get("cost_item", ""), "weekly_amount": wa, "state": st,
                    "state_text": PROMO_STATE_TEXT[st],
                    "paid_weeks": len(C._week_list(c["paid_start_week"], c["paid_end_week"])) if c else 0})
    return out


def _lineage(ws: str, cid: str) -> List[str]:
    out, seen = [], set()
    while cid and cid not in seen:
        seen.add(cid)
        out.append(cid)
        try:
            cid = C.read_case(ws, cid).get("parent")
        except C.CaseError:
            break
    return out


def start_week_move(ws: str, older: str, newer: str, item: str) -> Optional[str]:
    """Where the cost code `item` of `older` went in `newer`, following only what the files prove: `newer` descends
    from `older` (case.json parents) and the measure_values records of the cases between them moved the code. None
    when it cannot be proved (no lineage, or no record that moves this code)."""
    chain = _lineage(ws, newer)
    if older not in chain or older == newer:
        return None
    path = list(reversed(chain[:chain.index(older)]))
    x = item
    for cid in path:
        for ch in C.read_case(ws, cid).get("changes") or []:
            if ch.get("what") != "measure_values":
                continue
            for c in ch.get("cost") or []:
                if c["before"]["cost_item"] == x:
                    x = c["after"]["cost_item"]
    return x if x != item else None


def promo_cost_view(ws: str, d: str, base: str, alt: str, record: dict, hide: bool = False) -> dict:
    """段 D5 (§3.5・§3.6): per promotion the state of its additional cost (both cases); the promo cost rows of the
    comparison's fixed cost table (report period, tool 2's W and cost); the pairs of the two cases by cost code (never
    by the promotion's number); and the after-cost difference = the report period's P0 difference − the difference of
    the promo costs. The D2b total (whole plan period) is not used."""
    out = {"available": False, "reason": "", "states": promo_states(ws, base) + promo_states(ws, alt), "rows": [],
           "pairs": [], "lines": [], "pending": False, "title": PROMO_COST_TITLE}
    out["pending"] = any(s["state"] in ("before", "unset") for s in out["states"])
    if hide:
        out["reason"] = f"費用の前提が変わった：{RECOMPARE}"
        return out
    fc = _csv(os.path.join(d, "fixed_cost_breakeven.csv"), dtype=str, keep_default_na=False)
    rows = [r for _, r in fc.iterrows() if C.parse_promo_cost_item(r.get("cost_item", ""))]
    tot = {"base": 0.0, "alt": 0.0}
    unset = False
    total_weeks = {}
    for side, cid in (("base", base), ("alt", alt)):
        for r in C.promo_cost_rows(ws, cid):
            total_weeks[(side, r["cost_item"])] = len(C._week_list(r["paid_start_week"], r["paid_end_week"]))
    for r in rows:
        x = {"cost_item": r["cost_item"]}
        for side in ("base", "alt"):
            has = not _blank(r.get(f"paid_start_{side}"))
            w = int(float(r[f"W_{side}"])) if has and not _blank(r.get(f"W_{side}")) else 0
            if not has:
                cost = 0.0
            elif _blank(r.get(f"weekly_amount_{side}")):
                cost = None
                unset = True
            else:
                cost = float(r[f"cost_{side}"])
            x.update({f"has_{side}": has, f"W_{side}": w, f"cost_{side}": cost,
                      f"outside_{side}": max(total_weeks.get((side, r["cost_item"]), w) - w, 0) if has else 0})
            if cost is not None:
                tot[side] += cost
        out["rows"].append(x)
    # pairs (R3): by cost code; codes of one side only are linked only when the lineage proves a start-week move
    only_b = [x["cost_item"] for x in out["rows"] if x["has_base"] and not x["has_alt"]]
    only_a = [x["cost_item"] for x in out["rows"] if x["has_alt"] and not x["has_base"]]
    used = set()
    for x in out["rows"]:
        if x["has_base"] and x["has_alt"]:
            out["pairs"].append({"base": x["cost_item"], "alt": x["cost_item"], "relation": PROMO_SAME_CODE})
    for b in only_b:
        m = start_week_move(ws, base, alt, b)
        a = m if m in only_a and m not in used else None
        if a is None:
            for y in only_a:
                if y not in used and start_week_move(ws, alt, base, y) == b:
                    a = y
                    break
        if a is not None:
            used.add(a)
            out["pairs"].append({"base": b, "alt": a, "relation": PROMO_MOVED})
    left_b = [b for b in only_b if b not in {p["base"] for p in out["pairs"]}]
    left_a = [a for a in only_a if a not in used]
    both = bool(left_b and left_a)            # codes on both sides that may or may not be the same promotion
    for b in left_b:
        out["pairs"].append({"base": b, "alt": "", "relation": (f"{PROMO_UNKNOWN}：" if both else "") + PROMO_REMOVED})
    for a in left_a:
        out["pairs"].append({"base": "", "alt": a, "relation": (f"{PROMO_UNKNOWN}：" if both else "") + PROMO_ADDED})
    dp0 = float(record.get("delta_P0", 0.0))
    out.update(available=True, cost_base=None if unset else tot["base"], cost_alt=None if unset else tot["alt"],
               delta_P0=dp0)
    L = []
    if unset:
        L.append(f"追加した販促の費用（支出、報告期間）：{NOT_COMPUTED}（週額が未設定の行がある）")
        out["delta_cost"] = out["after_diff"] = None
    else:
        dc = tot["alt"] - tot["base"]
        out["delta_cost"], out["after_diff"] = dc, dp0 - dc
        L.append(f"追加した販促の費用（支出、正の値、報告期間）：基準 {base} {fmt_yen(tot['base'])} 円、相手 {alt} "
                 f"{fmt_yen(tot['alt'])} 円。差（相手 − 基準）{dc:+,.0f} 円 → 利益への寄与 "
                 f"{'−' if dc > 0 else '+'}{fmt_yen(abs(dc))} 円")
        head = "控除後の差の参考値（費用の行がある販促だけ。未評価の販促を含まない）" if out["pending"] else "控除後の差"
        L.append(f"{head}（相手 − 基準、報告期間）：P0 差 {dp0:+,.0f} −（追加した販促の費用の差 {dc:+,.0f}）＝ "
                 f"{dp0 - dc:+,.0f} 円（{PROMO_FULL_NOTE}）")
    if out["pending"]:
        names = "、".join(f"{s['case']} の {s['measure_id']}（{s['sku_id']}:{s['region']} {s['start_week']}〜"
                         f"{s['end_week']}：{s['state_text']}）" for s in out["states"] if s["state"] in ("before", "unset"))
        L.append(f"{PROMO_PENDING}：{names}")
    for x in out["rows"]:
        for side, cid in (("base", base), ("alt", alt)):
            if x[f"outside_{side}"]:
                L.append(f"{cid} の {x['cost_item']}：有償の週のうち {x[f'outside_{side}']} 週は報告期間の外"
                         f"（引いたのは報告期間の中の {x[f'W_{side}']} 週だけ）")
    cost_of = {x["cost_item"]: x for x in out["rows"]}

    def amt(item, side):
        c = cost_of[item][f"cost_{side}"]
        return NOT_COMPUTED if c is None else f"{fmt_yen(c)} 円"
    for p in out["pairs"]:
        if p["relation"] == PROMO_SAME_CODE:
            L.append(f"{p['base']}：基準と相手で{PROMO_SAME_CODE}。基準 {amt(p['base'], 'base')}、相手 {amt(p['alt'], 'alt')}")
        elif p["relation"] == PROMO_MOVED:
            L.append(f"{p['base']}（基準 {amt(p['base'], 'base')}）→ {p['alt']}（相手 {amt(p['alt'], 'alt')}）："
                     f"{PROMO_MOVED}（複製の系統と変更履歴で確かめた）")
        elif p["base"]:
            L.append(f"{p['base']}：{p['relation']}。基準 {amt(p['base'], 'base')}")
        else:
            L.append(f"{p['alt']}：{p['relation']}。相手 {amt(p['alt'], 'alt')}")
    out["lines"] = L
    return out


# ── 段 D2b：結果の差から戻る（利益 P0 の差 → Lot_ID → 需要の差 → 施策の行）────────────────────────
TRACE_FILE = "money_diff_by_lot.csv"
TRACE_COLS = ["week", "lot_id", "sku_id", "region", "request_week", "item", "p0_a", "p0_b", "p0_diff"]
TRACE_TOP = 200                       # rows of one week shown on the screen (all rows are in the CSV)
TRACE_TITLE = "結果の差から戻る（利益 P0 の差）"
TRACE_HELP = ("計上週を選ぶと、その週の Lot_ID が出る。Lot_ID を選ぶと、同じ製品 × 販路 × 要求週の需要の差が上の表で選ばれ、"
              "原因が「選んだ行の原因」に出る")
TRACE_WEEK_NOTE = "計上週と要求週は違います（例：W09 の倉庫費は、W14 に店頭で売る lot の費用）"
TRACE_SCOPE = "対象外：在庫・生産・工場の週の差、固定費・確保費・保有費（Lot_ID を持たない）"
TRACE_OLD = "この比較には、利益の差の Lot_ID の表がありません（もう一度比較すると作られます）"
TRACE_NO_LOT = "Lot_ID がなく、需要へ結べません"
TRACE_SAME = ("この製品・販路・要求週の需要は、両案で同じです。他市場の需要変化や供給配分を経由した影響は、"
              "この追跡では説明できません")
TRACE_TOTAL_LABEL = "全計画期間の P0 差"     # 段 D3: the total covers the whole plan period (not only the report period)
TRACE_NO_DIFF = "P0 に入る明細に、両案の差はありません"
EVALUATION_NOTES = ("追加した販促の費用は、費用の行を結んだ販促だけが評価に入っています（既存の P0 の費用に含まれない"   # 段 D5
                    "追加の支出を入れる前提です）。費用が未評価の販促は、採算の判断を保留してください。値引きは扱っていません。",
                    "『失った需要』は計算後の分類で、計画上は後で販売され、利益に残る場合があります。"
                    "採用の判断に使う前に、扱いを確認してください")
TRACE_TOL = 0.5                       # yen, as tool 2's TOL


def profit_trace_view(ws: str, base: str, alt: str) -> dict:
    """The part 結果の差から戻る: tool 2's money_diff_by_lot.csv, read only. {"available", "reason", "error",
    "rows", "weeks", "total"}. An older comparison (no file) gives the reason; a missing column, a difference that is
    not alt − base, a Lot_ID that does not match its key columns, or week sums that differ from money_by_week_sku.csv
    give an error (never an empty table)."""
    out = {"available": False, "reason": "", "error": ""}
    d = compare_dir(ws, base, alt)
    p = os.path.join(d, TRACE_FILE)
    if not os.path.exists(p):
        out["reason"] = TRACE_OLD
        return out
    try:
        t = pd.read_csv(p, dtype=str, keep_default_na=False)
        _need_cols(t, TRACE_COLS, TRACE_FILE)
        for c in ("week", "item", "p0_a", "p0_b", "p0_diff"):
            if (t[c].str.strip() == "").any():
                raise ValueError(f"{TRACE_FILE} の {c} が空の行があります")
        for c in ("p0_a", "p0_b", "p0_diff"):
            t[c] = pd.to_numeric(t[c], errors="raise")
        if ((t["p0_b"] - t["p0_a"] - t["p0_diff"]).abs() > TRACE_TOL).any():
            raise ValueError(f"{TRACE_FILE} の p0_diff が p0_b − p0_a と合わない行があります")
        lot = t[t["lot_id"] != ""]
        key = lot["sku_id"] + ":" + lot["region"] + ":" + lot["request_week"] + ":"
        if (~pd.Series([a.startswith(k) for a, k in zip(lot["lot_id"], key)], dtype=bool)).any():
            raise ValueError(f"{TRACE_FILE} の Lot_ID と 製品・販路・要求週 が合わない行があります")
        mb = _csv(os.path.join(d, "money_by_week_sku.csv"))
        wk = mb.groupby("week")["profit_r2_diff"].sum()
        tw = t.groupby("week")["p0_diff"].sum()
        bad = [w for w in sorted(set(wk.index) | set(tw.index))
               if abs(float(tw.get(w, 0.0)) - float(wk.get(w, 0.0))) > TRACE_TOL]
        if bad:
            raise ValueError(f"{TRACE_FILE} の計上週ごとの差の合計が money_by_week_sku.csv と合いません（{len(bad)} 週。"
                             f"最初：{bad[0]} Lot_ID 別 {float(tw.get(bad[0], 0.0)):,.0f} ≠ 週別 "
                             f"{float(wk.get(bad[0], 0.0)):,.0f}）")
    except FileNotFoundError as e:
        out["error"] = f"比較のファイルがありません：{os.path.basename(str(e.filename))}"
        return out
    except ValueError as e:
        out["error"] = str(e)
        return out
    g = t.assign(lot=t["lot_id"].replace("", "(Lot_ID なし)")).groupby("week")
    weeks = pd.DataFrame({"p0_diff": g["p0_diff"].sum(), "lots": g["lot"].nunique(), "rows": g.size()}).reset_index()
    out.update(available=True, rows=t, weeks=weeks.sort_values("week").reset_index(drop=True),
               total=float(t["p0_diff"].sum()))
    return out


def trace_lots(pt: dict, week: str, top: int = TRACE_TOP) -> dict:
    """The rows of one booking week, largest |difference| first; at most `top` (all rows are in the CSV)."""
    r = pt["rows"][pt["rows"]["week"] == week]
    r = r.assign(_a=r["p0_diff"].abs()).sort_values(["_a", "lot_id", "item"], ascending=[False, True, True])
    return {"rows": r.drop(columns="_a").head(top).reset_index(drop=True), "total": len(r), "shown": min(top, len(r))}


def trace_link(av: dict, lot_id: str, sku: str, region: str, request_week: str) -> dict:
    """From one Lot_ID to the demand difference of the same product x market x request week.
    kind: no_lot (the line has no Lot_ID) / no_table (the comparison has no demand difference tables) /
    same (the demand is the same in both cases: not traceable here) / found."""
    if not lot_id:
        return {"kind": "no_lot", "message": TRACE_NO_LOT}
    if not av.get("available"):
        why = f"エラー：{av['error']}" if av.get("error") else av.get("reason", "")
        return {"kind": "no_table", "message": f"需要の差と原因は出せません：{why}"}
    cr = cause_rows(av, sku, region, request_week)
    if not cr["found"]:
        return {"kind": "same", "message": TRACE_SAME}
    r = cr["row"]
    return {"kind": "found", "row": r, "causes": cr,
            "message": f"需要の差：基準 {int(r['qty_a']):,} → 相手 {int(r['qty_b']):,}（{int(r['diff']):+,}）。"
                       f"原因の行：{r['cause_rows']}"}


def notes(ws: str, base: Optional[str], alt: Optional[str], cmp: Optional[dict] = None) -> List[str]:
    out = []
    if base and alt:
        late = notes_changed_after_compare(ws, base, alt)
        if late:
            out.append(f"根拠の文は比べた後に変わった（数字は同じ。画面の文は今のファイルのもの）：{'、'.join(late)}")
    table = case_table(ws)
    for r in table["rows"]:
        if r["state"] == C.ST_CHANGED:
            out.append(f"{r['id']}（{r['name']}）：{RERUN}。{r['reason']}")
        elif r["state"] not in (C.ST_DONE,):
            line = f"{r['id']}（{r['name']}）：{r['state']}" + (f"。{r['reason']}" if r["reason"] else "")
            msg = (C.read_case(ws, r["id"]).get("run") or {}).get("message", "")
            if msg and r["state"] != C.ST_NOT_RUN:
                line += f"。理由：{message_gist(msg)}（ログ：{os.path.join(ws, r['id'], 'run', 'logs')}）"
            out.append(line)
        elif r["result"] and r["result"].get("unvalued_consolidated_lines"):
            out.append(f"{r['id']}：連結の法人の未評価の明細 {r['result']['unvalued_consolidated_lines']} 件")
    if not (base and alt):
        out.append("基準（◎）と相手（○）を選ぶと、2 案の比較を出す")
        return out
    cmp = cmp or comparison(ws, base, alt)
    if not cmp["available"]:
        out.append(f"比較 {base} → {alt}：{cmp.get('label') or cmp['state']}。{cmp['reason']}（数字は出さない）")
        return out
    if cmp["cost_stale"]:
        out.append(f"比較 {base} → {alt}：{cmp['reason']}")
    mv = cmp["money"]
    if mv["unset_costs"]:
        out.append(f"週額が未設定の費用：{'、'.join(mv['unset_costs'])} → 控除後の利益は{NOT_COMPUTED}、"
                   f"採算の順位は{PENDING}（出すのは差と境目だけ）")
    elif mv["ranking"] == PENDING and not mv["hidden"]:
        out.append(f"費用の前提が無い → 採算の順位は{PENDING}")
    pc = cmp.get("promo_cost") or {}
    if pc.get("pending"):                                                # 段 D5: per promotion
        out.append(f"{PROMO_PENDING}（採算の順位は{PENDING}。合計の行の控除後は、未評価の販促の費用を含まない）")
    for r in mv["fixed_cost"]:
        if r.get("boundary_assumption"):
            out.append(f"{r['label']} の境目：{r['boundary_assumption']}")
    fv = cmp["factory"]
    out.append("在庫の保有費は P0 に入っていない。感度は金額と境目の見出しに（年率は仮置き、採用する率は未設定）。"
               f"在庫 lot・週（基準 {base} → 相手 {alt}）：{inventory_text(fv)}")
    hv = mv.get("holding") or {}
    if not hv.get("available") and hv.get("reason") and not mv["hidden"]:
        out.append(f"在庫の保有費：{hv['reason']}")
    av = mv.get("after_cost") or {}
    if av.get("available"):
        out.append(f"確保費の週額は{'・'.join(av['status'])}（GPT-MC 見積もり、採用額ではない）。{av['note']}")
    elif av.get("shown") and av.get("reason") and not mv["hidden"]:
        out.append(f"確保費の週額の仮置き：{av['reason']}")
    for c in common_shortages(cmp["supply"]):
        out.append(c)
    out.extend(method_notes(ws, base, alt))                              # 段 U2: M02 の組を含む比較
    for n in (cmp.get("assumption") or {}).get("notices", []):         # 段 D2: the notices of the measure log comparison
        out.append(f"施策の記録の比較の注意：販促後の落ち込みの一部（またはすべて）が計画の期間外です（期間内の純増が大きく見えます）：{n}"
                   f"（案 A ＝ 基準 {base}、案 B ＝ 相手 {alt}）")
    out.extend(EVALUATION_NOTES)                                         # 段 D3: what the evaluation does not hold
    out.append(f"{EDGE_WEEKS_TEXT}：{', '.join(fv['boundary_weeks'])}。ここで工場が計画値より少なく作るのは計画の端の効果")
    sv = cmp["supply"]
    t = sv["totals"]
    ex = t[t["min_supply_exact_weeks"] > 0]
    for x in ex.itertuples():
        cut = f"（うち削って最低ちょうど {x.cut_to_minimum_weeks} 週）" if x.cut_to_minimum_weeks else "（需要が最低供給量と同じ）"
        out.append(f"{x.case} {key_text(sv, x.sku_id, x.region)}：最低供給量ちょうどの週 {x.min_supply_exact_weeks}{cut}")
    out.append("突き合わせ：要求週別の供給の合計 ＝ Flow Check の表 2、SKU 別の試算利益の合計 ＝ 連結の値"
               + ("、金額の実行の出荷 ＝ 数量配分の結果" if sv["allocation"] else "") + "（道具 2 で確認済み）")
    out.append("どちらの案が上かは、この画面は言わない（差・境目・決められない理由まで）")
    return out


# ── 財務層 第 1 段：資金（タイ向け lot に対応付けた取引の資金収支） ─────────────────────────────────
# 計算は wom/finance（道具 tools/finance_cash.py と同じ関数）。画面の値は、作業の finance/<案>__<案>… に書いた道具の
# 出力そのもの（依頼書 T15）。資金の区画だけ 3 案まで重ねる（◎・○・＋）。4 案以上は道具の図（4 案以上を重ねる…）。
CASH_THIRD_MARK = "＋"
CASH_MAX_ON_SCREEN = 3


def cash_dir(ws: str, ids: List[str]) -> str:
    return os.path.join(ws, "finance", "__".join(ids))


def cash_case(ws: str, cid: str) -> dict:
    """The input of one case for wom.finance.overlay.compare, or {"result": not_computed} with the reason."""
    from wom.finance import overlay as O
    case = C.read_case(ws, cid)
    st = C.status(ws, cid)
    if st["state"] != C.ST_DONE:
        why = f"案 {cid} は「{STATE_DISPLAY.get(st['state'], st['state'])}」"
        if st.get("reason"):
            why += f"（{st['reason']}）"
        return {"case": cid, "result": O.not_computed(cid, case.get("name", ""), [why + "。実行して済みにしてから"])}
    cdir = C.case_dir(ws, cid)
    mm = os.path.join(cdir, (case.get("run") or {}).get("money_model") or "model")
    return {"case": cid, "name": case.get("name", ""), "vc_dir": os.path.join(cdir, "run", "vc"),
            "fixed_cost": C.read_fixed_cost(ws, cid), "params": C.read_finance_params(ws, cid),
            "hq": C.promo_cost_currency(mm)}


def _file_key(p: str):
    try:
        st = os.stat(p)
        return (p, st.st_mtime_ns, st.st_size)
    except OSError:
        return (p, None, None)


def cash_key(ws: str, ids: List[str]) -> tuple:
    """What the cash comparison of these cases reads (to know whether a cached result is still the current one)."""
    out = []
    for cid in ids:
        cdir = C.case_dir(ws, cid)
        st = C.status(ws, cid)
        out.append((cid, st["state"], _file_key(os.path.join(cdir, "run", "vc", "vc_money_lines.csv.gz")),
                    _file_key(C._fixed_cost_path(ws, cid)), _file_key(C.finance_params_path(ws, cid)),
                    (C.read_case(ws, cid).get("name") or "")))
    return tuple(out)


def cash_comparison(ws: str, ids: List[str], write: bool = True) -> dict:
    """The cash comparison of the cases (the first is the base), written to cash_dir (the same files as the tool)."""
    from wom.finance import FinanceError
    from wom.finance import overlay as O
    cases = [cash_case(ws, cid) for cid in ids]
    hqs = {c["hq"] for c in cases if "hq" in c}
    if len(hqs) > 1:
        raise FinanceError(f"案の報告通貨が違います：{sorted(hqs)}")
    hq = hqs.pop() if hqs else "JPY"
    res = O.compare(cases, hq)
    res["key"] = cash_key(ws, ids)
    res["dir"] = cash_dir(ws, ids)
    if write:
        res["paths"] = O.write_outputs(res, res["dir"])
    return res


def _cash_cell(key: str, v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)) or v == "":
        return "—"
    if key in ("gross_margin_pct",):
        return f"{float(v):.1f}%"
    if key in ("trough_weeks", "below_weeks", "delivered_lots", "delta_delivered_lots"):
        return f"{int(v):,}"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return fmt_yen(v)
    return str(v)


def cash_table(res: dict) -> pd.DataFrame:
    """The comparison table of the cash section: one row per indicator, one column per case (the same values as
    fin_summary.csv). A case not computed shows its reason in the first row."""
    from wom.finance import overlay as O
    s = res["summary"]
    cols = []
    for i, r in s.iterrows():
        mark = "◎" if i == 0 else ("○" if i == 1 else CASH_THIRD_MARK)
        cols.append(f"{mark} {r['case']} {r['name']}".strip() if r["name"] != r["case"] else f"{mark} {r['case']}")
    rows = []
    rows.append(["計算", *[("計算した" if r["computed"] else "計算しない：" + str(r["reasons"])) for _i, r in s.iterrows()]])
    for key, label in O.TABLE_ROWS:
        cells = []
        for _i, r in s.iterrows():
            if not r["computed"]:
                cells.append("—")
            elif key == "post_payment_trough" and _cash_cell(key, r[key]) == "—" and r["post_payment_reason"]:
                cells.append(f"— （{r['post_payment_reason']}）")
            else:
                cells.append(_cash_cell(key, r[key]))
        rows.append([label, *cells])
    return pd.DataFrame(rows, columns=["指標", *cols])


TROUGH_ROWS = (("min_balance_week", "最低残高の週"), ("max_outflow_week", "最大持出の週"),
               ("post_payment_trough_week", "販促などの支払の後の谷の週"))


def cash_troughs(res: dict) -> List[dict]:
    """The trough weeks of each computed case (to choose one and see the settlements up to it)."""
    out = []
    summ = res["summary"].set_index("case")
    for r in res["results"]:
        if not r["computed"]:
            continue
        m = dict(r["result"]["metrics"])
        m["post_payment_trough_week"] = summ.loc[r["case"], "post_payment_trough_week"]   # the common start (F1)
        for key, label in TROUGH_ROWS:
            if m.get(key):
                w = r["result"]["weekly"]
                row = w[w.week == m[key]].iloc[0]
                out.append({"case": r["case"], "what": label, "week": m[key], "cum_cf": float(row.cum_cf),
                            "balance": float(row.balance)})
    return out


def cash_trough_detail(res: dict, case: str, week: str) -> dict:
    """The settlements of `case` from the start of the calculation up to the end of `week`, by kind and family
    (and the period of the event). The total equals the cumulative cash flow of that week (T15)."""
    from wom.finance import cash as K
    from wom.finance.weeks import week_ord
    r = next(x for x in res["results"] if x["case"] == case)
    p = r["params"]
    st = r["result"]["settlements"]
    s, t = week_ord(p.calc_start), week_ord(week)
    x = st[(st.settle_ord >= s) & (st.settle_ord <= t)].copy()
    x["種類"] = x.kind.map(K.KIND_LABEL)
    x["取引の週"] = [("開始前" if o < s else "期間内") for o in x.event_ord]
    g = (x.groupby(["種類", "family", "取引の週"], sort=False)
         .agg(件数=("event_id", "size"), 最初の決済週=("settle_week", "min"), 最後の決済週=("settle_week", "max"),
              資金=("cash", "sum")).reset_index().rename(columns={"family": "費目"}))
    g = g.sort_values("資金").reset_index(drop=True)
    w = r["result"]["weekly"]
    cum = float(w.loc[w.week == week, "cum_cf"].iloc[0])
    total = float(x.cash.sum())
    return {"case": case, "week": week, "table": g, "total": total, "cum_cf": cum, "ok": abs(total - cum) <= 1e-6,
            "lots": int(x.lot_id.replace("", pd.NA).dropna().nunique())}


def cash_unconfirmed(res: dict) -> List[str]:
    """まだ確認していない値（既定）（直し その 1、F2）：the premises no one has entered, one line per item and value with
    the cases that have it (the same rows as the section of fin_scope.csv)."""
    from wom.finance import overlay as O
    sc = res["scope"]
    g = sc[sc.section == O.UNCONFIRMED]
    out: Dict[tuple, List[str]] = {}
    for _i, r in g.iterrows():
        v = r["value"] if isinstance(r["value"], str) else ""
        out.setdefault((r["item"], v or "空欄（未入力）"), []).append(r["case"])
    return [f"{item}：{value}（{'・'.join(cs)}）" for (item, value), cs in out.items()]


def cash_notes(res: dict) -> List[str]:
    """The text of the cash section: premises with their nature, opening state, the end, what is not included,
    the mandatory notes and the reasons (from fin_scope.csv)."""
    def t(v) -> str:
        return v if isinstance(v, str) else ""
    sc = res["scope"]
    L = []
    un = cash_unconfirmed(res)
    if un:
        L.append("⚠ まだ確認していない値（既定）：入力されていない前提。資金の前提…で値と性質を入れると消える")
        L += [f"  ⚠ {x}" for x in un]
    for x in res["overlay_reasons"]:
        L.append(f"重ねない：{x}")
    first = True
    for cid in res["cases"]:
        g = sc[sc.case == cid]
        L.append(f"■ {cid}")
        for _i, r in g.iterrows():
            sec, item, value, why = r["section"], r["item"], t(r["value"]), t(r["reason"])
            if sec == "前提":
                src = t(r["source"])
                L.append(f"  前提 {item}：{value or '空欄'}（{t(r['nature'])}{('・' + src) if src else ''}）"
                         + (f" {why}" if why else ""))
            elif sec in ("期首状態", "期末", "総資金枠の判定", "計算できない理由", "案の追加費用"):
                amt = "" if pd.isna(r["amount"]) else f" {fmt_yen(r['amount'])}"
                L.append(f"  {sec} {item}{amt}" + (f"：{value}" if value else "") + (f"（{why}）" if why else ""))
        if first:
            first = False
            ex = g[g.section == "含まれない費目"]
            if len(ex):
                L.append("■ 含まれない費目：" + "、".join(f"{a}（{b}）" for a, b in zip(ex["item"], ex["reason"])))
            for _i, r in g[g.section == "注意書き"].iterrows():
                L.append(f"※ {r['item']}")
            for _i, r in g[g.section == "仮定"].iterrows():
                L.append(f"※ 仮定：{t(r['reason'])}")
    return L


def cash_needed_keys(ws: str, cid: str) -> List[str]:
    """The lag keys the cash comparison of the case needs (from the case's ledger, the scope only). [] if not run."""
    from wom.finance import SCOPE_CHANNEL
    from wom.finance import events as E
    p = os.path.join(C.case_dir(ws, cid), "run", "vc", "vc_money_lines.csv.gz")
    if not os.path.exists(p):
        return []
    m = pd.read_csv(p, usecols=["lot_id", "kind", "scope", "basis", "family"], low_memory=False)
    m = m[[E.lot_channel(x) == SCOPE_CHANNEL for x in m.lot_id]]
    k = E.classify(m)
    out = [f"collect_lag:{SCOPE_CHANNEL}"] if (k == "revenue").any() else []
    out += [f"pay_lag:{f}" for f in sorted(set(m.loc[k.isin(["acquisition", "expense"]), "family"]))]
    return out

