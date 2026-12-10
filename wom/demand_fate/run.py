# -*- coding: utf-8 -*-
"""
wom/demand_fate/run.py — モデルを計画して（写しで）、末端の需要の行方の台帳を書く（段階 A・案 X）

    from wom.demand_fate.run import run_demand_fate
    run_demand_fate(model_dir, out_dir, plugins=None)

- 指定表（モデルのフォルダの demand_fate_policy.csv）がなければ、計画もせず、何も書かない（state="no_policy"）。
- 計画は wom.valuechain.run.plan_model と同じ（一時フォルダの写しで headless の計画。元のモデルに書かない）。
  Backward の past_due を拾うため、計画の間だけ BackwardPlanner.run を包む（結果は変えない）。
- 末端が旧方式（lot_flow_mode=legacy）なら止める（調査報告 M6：旧方式は末端の不足を出さない）。
出力（out_dir）：lost_demand_ledger.csv・demand_fate_weekly.csv・demand_fate_lots.csv・demand_fate_summary.json
"""
from __future__ import annotations

import csv
import json
import os
from typing import Optional

from wom.demand_fate.ledger import (POLICY_FILE, LEDGER_COLS, LOT_COLS, WEEKLY_COLS, DemandFateError,
                                    carried_subset_of_co, check_balance, classify, ledger_rows, lot_rows,
                                    read_policy, requests_from_tree, weekly_table)


def _write(path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def plan_with_past_due(model_dir: str, ppc_out: str, plugins: Optional[str] = None):
    """plan_model with a wrapper on BackwardPlanner.run that keeps the past_due lots (read only)."""
    from wom.engine import backward_planner as BP
    from wom.valuechain.run import plan_model
    past_due = set()
    orig = BP.BackwardPlanner.run

    def spy(self, prod_nm):
        res = orig(self, prod_nm)
        for _node, lot, _w in getattr(res, "past_due_lots", []) or []:
            past_due.add(lot)
        return res
    BP.BackwardPlanner.run = spy
    try:
        sc_tree, snap, plugins_used, mode = plan_model(model_dir, ppc_out, plugins)
    finally:
        BP.BackwardPlanner.run = orig
    return sc_tree, snap, plugins_used, mode, past_due


def build(sc_tree, policy, report_idx: int, past_due: set, mode: str) -> dict:
    """Classify a planned tree (no file I/O). Stops on legacy and on policy rows for unknown keys."""
    if str(mode or "identity").lower() != "identity":
        raise DemandFateError(f"指定表 {POLICY_FILE} があるのに、計画が旧方式（lot_flow_mode={mode}）です。"
                              "旧方式は末端の不足を出さないので、行き先を分類できません（planning_config.csv の "
                              "lot_flow_mode を identity にするか、指定表を外してください）")
    reqs, co_check = requests_from_tree(sc_tree, past_due, report_idx)
    keys = {(q.sku_id, q.region) for q in reqs}
    unknown = sorted(k for k in policy.rules if k not in keys)
    if unknown:
        raise DemandFateError(f"指定表の製品×販路が、計画の末端の需要にありません：{unknown}"
                              f"（末端の製品×販路は {sorted(keys)}）")
    labels = list(sc_tree.week_labels)
    fates = classify(reqs, len(labels), report_idx, policy)
    weekly = weekly_table(fates, labels)
    chk = check_balance(fates, weekly, len(labels))
    sub = carried_subset_of_co(sc_tree, fates)
    co_bad = {k: v for k, v in co_check.items() if v}
    if co_bad:
        chk["problems"].append(f"末端の CO[w+1] が週末の未出荷の要求と違う週がある：{co_bad}")
    if sub:
        chk["problems"].append(f"期末の繰越が CO[w+1] に無い要求：{sub[:10]}")
    chk["ok"] = not chk["problems"]
    cpu = int(getattr(sc_tree, "cpu_size", 1) or 1)
    return {"fates": fates, "weekly": weekly, "check": chk, "labels": labels, "cpu_size": cpu,
            "ledger": ledger_rows(fates, labels, policy.version, cpu), "lots": lot_rows(fates, labels),
            "co_check": co_check}


def run_demand_fate(model_dir: str, out_dir: str, plugins: Optional[str] = None) -> dict:
    model_dir = os.path.abspath(model_dir)
    ppath = os.path.join(model_dir, POLICY_FILE)
    if not os.path.exists(ppath):
        return {"state": "no_policy", "message": f"{POLICY_FILE} が無いので、何もしていません（計画も出力もなし）"}
    policy = read_policy(ppath)
    from wom.engine.report_start import report_start_index
    sc_tree, snap, plugins_used, mode, past_due = plan_with_past_due(model_dir, os.path.join(out_dir, "ppc"), plugins)
    labels = list(sc_tree.week_labels)
    report_idx, rs_src = report_start_index(model_dir, labels)
    mode = str(getattr(sc_tree, "lot_flow_mode", "") or mode)
    res = build(sc_tree, policy, report_idx, past_due, mode)
    if not res["check"]["ok"]:
        raise DemandFateError("照合が合わないので、書きません：" + "；".join(res["check"]["problems"][:5]))
    os.makedirs(out_dir, exist_ok=True)
    _write(os.path.join(out_dir, "lost_demand_ledger.csv"), LEDGER_COLS, res["ledger"])
    _write(os.path.join(out_dir, "demand_fate_weekly.csv"), WEEKLY_COLS, res["weekly"])
    _write(os.path.join(out_dir, "demand_fate_lots.csv"), LOT_COLS, res["lots"])
    summary = {"model": model_dir, "policy_version": policy.version, "plugins": plugins_used,
               "lot_flow_mode": mode, "report_start": labels[report_idx], "report_start_source": rs_src,
               "cpu_size": res["cpu_size"], "unit_note": "週の収支・区分の数は lot。台帳の数量は lot × cpu_size",
               "totals": res["check"]["totals"], "checks_ok": res["check"]["ok"],
               "policy_rows": [{"sku_id": k[0], "region": k[1], "fate": v.fate,
                                "carry_expire_weeks": v.expire, "reason": v.reason}
                               for k, v in sorted(policy.rules.items())],
               "default_for_missing_rows": "lose"}
    with open(os.path.join(out_dir, "demand_fate_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    return {"state": "written", **summary}
