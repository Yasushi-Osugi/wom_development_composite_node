# -*- coding: utf-8 -*-
"""
計算結果のフォルダ（WOM の実行済みの作業）から、計画の案と基準の案の資金と利益を計算する（wom/finance をそのまま使う）。

    案       increment.case_result（追加費用の参照先は plan.csv の cost_ref。「計画の費用」なら計画の cost.csv だけ）
    基準     increment.case_result（いつも「案の費用」＝作業の中の基準の案の fixed_cost.csv だけ）
    増分     increment.increment（案 − 基準）→ 増産の必要資金（required_funding）

前提（finance_params.csv）は、計画の 1 つを両方に使う。納品と需要は、案の実行の記録（case.json の summary、報告期間）。
モノの動きと、工場・販路の数字は goods.load（段2 §5、案の実行の結果を数えるだけ）。値の "goods" に入れる。
エンジンの PSI は、計画の案を裏の子プロセスで回して読む（psi.py、段3）。値の "psi" に入れる。照合 K1〜K4 が通らなければ、
その選択肢の数字は、お金も数量も出さない（数量とお金は 1 つの計画の結果として渡す。段3 §2 の 2）。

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
from wom.plan_cockpit import cash_value as CV
from wom.plan_cockpit import cost_ref as CR
from wom.plan_cockpit import goods as GD
from wom.plan_cockpit import psi as PS


def _summary(ws: str, cid: str) -> dict:
    from wom.cockpit import cases as C
    return ((C.read_case(ws, cid).get("run") or {}).get("summary") or {})


def _undelivered(s: dict):
    dem, dlv = s.get("demand_by_sku") or {}, s.get("deliveries_by_sku") or {}
    if not dem:
        return None, None, None, {}
    by = {k: int(dem[k]) - int(dlv.get(k, 0)) for k in sorted(dem)}
    return int(sum(dem.values())), int(sum(dlv.get(k, 0) for k in dem)), int(sum(by.values())), by


def _rerun_hint(workspace: str, cid: str) -> str:
    return f"python -m tools.cockpit_cases run --ws {workspace} --case {cid}（作業の案を実行し直して、済みにする）"


def load(plan: dict, option: str, label: str = "", cancel=None) -> dict:
    """The values of one results option. Never raises for a reason of the data. cancel: a threading.Event (the window
    was closed, or a newer loading started) -- raises psi.PsiCancelled."""
    started = []
    try:
        out = _read_record(plan, option, label, started)
        if not out["computed"]:
            return out
        psi = started[0].result(cancel)
    except PS.PsiError as e:
        r = plan["results"][option]
        name = f"「{label}」の" if label else ""
        return {"option": option, "label": label or option, "workspace": r["workspace"], "computed": False,
                "reasons": [f"{name}計算結果（{r['workspace']}）の計画を回し直して、確かめられない。{e}"],
                "how_to_make": _rerun_hint(r["workspace"], plan["case"])}
    finally:
        for x in started:
            x.close()
    out["psi"] = psi
    return out


def _read_record(plan: dict, option: str, label: str, started: list) -> dict:
    """The values from the case's record. The rerun of the plan (psi.PsiRun, appended to started) goes on meanwhile."""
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
    try:
        if plan["case"] in C.case_ids(ws) and C.status(ws, plan["case"])["state"] == C.ST_DONE:
            started.append(PS.PsiRun(ws, plan["case"]))    # 計画を回し始める（記録の計算は、その間に進める）
        not_started = f"案 {plan['case']} が「済み」でない"
    except (PS.PsiError, OSError, ValueError, KeyError) as e:
        not_started = str(e)
    res = {}
    # 費用の参照先を、案ごとに書く。plan_case があれば、基準の案を中心に見る計画（plan.base_view）：増産の費用は無い
    for cid, ref, raised in ((plan["base_case"], CR.REF_CASE, False), (plan["case"], plan["cost_ref"], not plan.get("plan_case"))):
        try:
            if cid not in C.case_ids(ws):
                out["reasons"].append(f"{name}計算結果のフォルダ {r['workspace']} に案 {cid} が無い")
                continue
            c = V.cash_case(ws, cid)
            if "vc_dir" not in c:
                out["reasons"] += [f"{name}計算結果（{r['workspace']}）：" + x for x in c["result"]["reasons"]]
                out["how_to_make"] = _rerun_hint(r["workspace"], cid)
                continue
            if c["hq"] != plan["currency"]:
                out["reasons"].append(f"案 {cid} の報告通貨 {c['hq']} が計画の {plan['currency']} と違う")
                continue
            fc, no_cost = CR.resolve(ref, plan["cost_rows"], ws, cid, raised)
            if no_cost:
                out["reasons"].append(name + no_cost)
                continue
            res[cid] = I.case_result(cid, c["vc_dir"], fc, plan["finance_params_rows"], c["hq"], c["name"])
        except (FinanceError, OSError, ValueError, KeyError) as e:
            out["reasons"].append(f"{name}案 {cid} を読めない：{e}")
    if not out["reasons"] and not started:             # 案の記録の側の理由があれば、それを先に出す
        out["reasons"].append(f"{name}計算結果（{r['workspace']}）：{not_started}")
        out["how_to_make"] = _rerun_hint(r["workspace"], plan["case"])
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
               raise_funding=CV.gather_funding(inc, base, case),
               demand=dem, delivered=dlv, undelivered=und, undelivered_by_sku=by,
               base_undelivered=bund, base_undelivered_by_sku=bby,
               case_name=case["name"], base_name=base["name"])
    # 週ごとの利益と、どの市場にも付かない費用（段4 §4.2。財務層の表をそのまま渡す）
    cw = I.cost_weekly(case)
    out["profit_weekly"] = w.profit.tolist()
    out["common_weekly"] = {"raise": cw.cost_accrual.tolist(), "fixed": cw.fixed_cost_accrual.tolist(),
                            "depreciation": w.depreciation.tolist()}
    # 回転の日数と現在価値に要る値（段4 §5・§6。同じ計算の結果から渡す。計算し直さない）
    out["cycle"] = CV.gather_cycle(case, case["vc_dir"])
    out["flows"] = {k: CV.gather_flows(x, os.path.join(C.case_dir(ws, x["case"]), "inputs"))
                    for k, x in (("case", case), ("base", base))}
    # モノの動きと、工場・販路の数字（段2 §5）。読めなくても、資金の数字はそのまま出す
    g = GD.load(C.case_dir(ws, plan["case"]), weeks, plan["flow_weeks"], _summary(ws, plan["case"]))
    if g["computed"]:
        p0 = out["profit_before"] + out["raise_cost"]
        if abs(g["p0_ledger"] - p0) > 1.0:
            g = {"computed": False, "reasons": [f"{name}販路の利益の合計 {g['p0_ledger']:,.0f} 円が、"
                                                f"案の利益 {p0:,.0f} 円と合わない"]}
    out["goods"] = g
    # 基準の案の作れる量（赤い帯の「増産しないと」の値。段3 §4.4）
    bcap = os.path.join(C.case_dir(ws, plan["base_case"]), "run", "capacity.csv")
    out["base_capable"] = PS.read_capable(bcap) if os.path.exists(bcap) else {}
    return out


def load_all(plan: dict, progress=None, cancel=None) -> dict:
    """{option: values} for every results option (the screen loads them all once)."""
    labels = {}
    if plan["results_premise"]:
        p = next(x for x in plan["premises"] if x["id"] == plan["results_premise"])
        labels = {o["id"]: o["label"] for o in p["options"]}
    out = {}
    for i, opt in enumerate(plan["results"]):
        if progress:
            progress(i, len(plan["results"]), labels.get(opt, opt))
        if cancel is not None and cancel.is_set():
            raise PS.PsiCancelled()
        out[opt] = load(plan, opt, labels.get(opt, ""), cancel)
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
