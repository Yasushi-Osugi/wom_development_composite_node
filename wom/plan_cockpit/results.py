# -*- coding: utf-8 -*-
"""
計算結果のフォルダ（WOM の実行済みの作業）から、計画の案と基準の案の資金と利益を計算する（wom/finance をそのまま使う）。

    案       increment.case_result（案の追加費用は、計画の cost.csv。作業の中の案の fixed_cost.csv は使わない）
    基準     increment.case_result（作業の中の基準の案の fixed_cost.csv）
    増分     increment.increment（案 − 基準）→ 増産の必要資金（required_funding）

前提（finance_params.csv）は、計画の 1 つを両方に使う。納品と需要は、案の実行の記録（case.json の summary、報告期間）。
モノの動きと、工場・販路の数字は goods.load（段2 §5、案の実行の結果を数えるだけ）。値の "goods" に入れる。

フォルダが無い・案が「済み」でない（入力が変わった等）・資金を計算できない・照合が通らない ときは、数字を返さない
（computed=False、理由と直し方）。返すのは画面に要る値だけ（重い表は持たない）。
"""
from __future__ import annotations

import os
from typing import Optional

import numpy as np

from wom.finance import FinanceError
from wom.finance import increment as I
from wom.finance.weeks import week_ord
from wom.plan_cockpit import goods as GD


def _summary(ws: str, cid: str) -> dict:
    from wom.cockpit import cases as C
    return ((C.read_case(ws, cid).get("run") or {}).get("summary") or {})


def _undelivered(s: dict):
    dem, dlv = s.get("demand_by_sku") or {}, s.get("deliveries_by_sku") or {}
    if not dem:
        return None, None, None, {}
    by = {k: int(dem[k]) - int(dlv.get(k, 0)) for k in sorted(dem)}
    return int(sum(dem.values())), int(sum(dlv.get(k, 0) for k in dem)), int(sum(by.values())), by


def load(plan: dict, option: str, label: str = "") -> dict:
    """The values of one results option. Never raises for a reason of the data."""
    r = plan["results"][option]
    ws = r["path"]
    out = {"option": option, "label": label or option, "workspace": r["workspace"], "computed": False,
           "reasons": [], "how_to_make": r["how_to_make"]}
    name = f"「{label}」の" if label else ""
    if not os.path.isdir(ws):
        out["reasons"].append(f"{name}計算結果のフォルダ {r['workspace']} が無い")
        return out
    from wom.cockpit import cases as C
    from wom.cockpit import compare_view_model as V
    res = {}
    for cid, rows in ((plan["base_case"], None), (plan["case"], plan["cost_rows"])):
        try:
            if cid not in C.case_ids(ws):
                out["reasons"].append(f"{name}計算結果のフォルダ {r['workspace']} に案 {cid} が無い")
                continue
            c = V.cash_case(ws, cid)
            if "vc_dir" not in c:
                out["reasons"] += [f"{name}計算結果（{r['workspace']}）：" + x for x in c["result"]["reasons"]]
                out["how_to_make"] = (f"python -m tools.cockpit_cases run --ws {r['workspace']} --case {cid}"
                                      f"（作業の案を実行し直して、済みにする）")
                continue
            if c["hq"] != plan["currency"]:
                out["reasons"].append(f"案 {cid} の報告通貨 {c['hq']} が計画の {plan['currency']} と違う")
                continue
            fc = rows if rows is not None else c["fixed_cost"]
            res[cid] = I.case_result(cid, c["vc_dir"], fc, plan["finance_params_rows"], c["hq"], c["name"])
        except (FinanceError, OSError, ValueError, KeyError) as e:
            out["reasons"].append(f"{name}案 {cid} を読めない：{e}")
    if out["reasons"]:
        return out
    base, case = res[plan["base_case"]], res[plan["case"]]
    for x in (base, case):
        if not x["computed"]:
            out["reasons"] += [f"{name}案 {x['case']} の資金を計算できない：" + y for y in x["reasons"]]
    if out["reasons"]:
        return out
    inc = I.increment(base, case)
    if not inc["computed"]:
        out["reasons"] += [f"{name}増分を計算できない：" + y for y in inc["reasons"]]
        return out
    if not inc["checks"]["ok"]:
        bad = [k for k, v in inc["checks"].items() if isinstance(v, dict) and not v["ok"]]
        out["reasons"].append(f"{name}資金の照合が通らない：{bad}")
        return out
    w = case["result"]["weekly"]
    weeks = w.week.tolist()
    if weeks[0] != plan["period_start"] or weeks[-1] != plan["period_end"]:
        out["reasons"].append(f"{name}資金の計算の週 {weeks[0]}〜{weeks[-1]} が、計画の期間 {plan['period_start']}〜"
                              f"{plan['period_end']} と違う（finance_params.csv の calc_start・eval_end を確かめる）")
        return out
    ev = case["events"]
    eo = np.array([week_ord(x) for x in ev.week])
    s, e = week_ord(weeks[0]), week_ord(weeks[-1])
    inw = ev[(eo >= s) & (eo <= e)]
    revenue = float(inw.loc[(inw.source == "vc") & (inw.kind == "revenue"), "amount_hq"].sum())
    dem, dlv, und, by = _undelivered(_summary(ws, plan["case"]))
    bdem, _bd, bund, bby = _undelivered(_summary(ws, plan["base_case"]))
    if dem is None or bdem is None:
        out["reasons"].append(f"{name}案の実行の記録に、需要と納品（summary）が無い")
        return out
    out.update(computed=True, weeks=weeks, cum_cf=w.cum_cf.to_numpy(dtype=float).copy(), revenue=revenue,
               profit_before=float(case["operating_profit_window"]),
               raise_cost=float(inc["metrics"]["additional_cost_window"]),
               raise_required_funding=float(inc["metrics"]["required_funding"]),
               demand=dem, delivered=dlv, undelivered=und, undelivered_by_sku=by,
               base_undelivered=bund, base_undelivered_by_sku=bby,
               case_name=case["name"], base_name=base["name"])
    # モノの動きと、工場・販路の数字（段2 §5）。読めなくても、資金の数字はそのまま出す
    g = GD.load(C.case_dir(ws, plan["case"]), weeks, plan["flow_weeks"], _summary(ws, plan["case"]))
    if g["computed"]:
        p0 = out["profit_before"] + out["raise_cost"]
        if abs(g["p0_ledger"] - p0) > 1.0:
            g = {"computed": False, "reasons": [f"{name}販路の利益の合計 {g['p0_ledger']:,.0f} 円が、"
                                                f"案の利益 {p0:,.0f} 円と合わない"]}
    out["goods"] = g
    return out


def load_all(plan: dict, progress=None) -> dict:
    """{option: values} for every results option (the screen loads them all once)."""
    labels = {}
    if plan["results_premise"]:
        p = next(x for x in plan["premises"] if x["id"] == plan["results_premise"])
        labels = {o["id"]: o["label"] for o in p["options"]}
    out = {}
    for i, opt in enumerate(plan["results"]):
        if progress:
            progress(i, len(plan["results"]), labels.get(opt, opt))
        out[opt] = load(plan, opt, labels.get(opt, ""))
    return out


def option_of(plan: dict, sel: dict) -> str:
    return sel[plan["results_premise"]] if plan["results_premise"] else ""


def get(cache: dict, plan: dict, sel: dict, loader=None) -> dict:
    """The values of the selected results option (loaded on first use)."""
    opt = option_of(plan, sel)
    if opt not in cache:
        labels = {}
        if plan["results_premise"]:
            p = next(x for x in plan["premises"] if x["id"] == plan["results_premise"])
            labels = {o["id"]: o["label"] for o in p["options"]}
        cache[opt] = (loader or load)(plan, opt, labels.get(opt, ""))
    return cache[opt]
