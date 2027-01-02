# -*- coding: utf-8 -*-
"""
tools/decision_boundary.py — 判断の境目（第 2 段 A）の案の束を、作って照らす（画面なし）
================================================================================================
設計 `requests/WOM_DecisionBoundary_Stage2_Design_v0.2.md`。束の定義は計画のフォルダの boundary.csv・boundary_cases.csv。

    python -m tools.decision_boundary build  --plan data/plans/cosmetics-sg-th [--out <場所>] [--jobs 2]
    python -m tools.decision_boundary values --plan … [--out <場所>] [--jobs 2]     値と照合だけをやり直す（計画は回さない）
    python -m tools.decision_boundary show   --plan … [--out <場所>]               束の表と結論を出す

build は、置き場がすでにあれば止まる（上書きしない）。次の順に進む：
    1 需要の水準ごとに、元のモデルを写して需要を縮める（判断の試行の run_trial.py と同じ式）
    2 「増産しない案」C01 を作り、どの候補も C01 から写して、増やす週の能力と費用の行を一組で書く → 検査（合わなければ止まる）
    3 案を実行する（tools.cockpit_cases run と同じ実行）
    4 照合 K1〜K4（計画の案と同じ psi.PsiRun）→ 財務の計算と増分の照合 → bundle.json・bundle.csv
元のモデル・今の作業場・エンジン・財務層は変えない。
"""
from __future__ import annotations

import argparse
import csv
import datetime
import json
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List

import numpy as np

from wom.cockpit import case_runner as R
from wom.cockpit import cases as C
from wom.finance import increment as I
from wom.plan_cockpit import PlanError
from wom.plan_cockpit import boundary as B
from wom.plan_cockpit import cash_value as CV
from wom.plan_cockpit import overhead as OH
from wom.plan_cockpit import plan as PL
from wom.plan_cockpit import psi as PS


class BundleStop(Exception):
    """The candidates are not what the definition says (the message says what)."""


# ── 1 需要 ──────────────────────────────────────────────────────────────
def scale_demand(path: str, pct: int) -> None:
    """The demand × pct %, by rounding the cumulative quantity of each product × channel (the same as run_trial.py)."""
    import pandas as pd
    if pct == 100:
        return
    d = pd.read_csv(path)
    for _k, g in d.groupby(["sku_id", "region"], sort=False):
        c = (g.quantity.cumsum() * pct / 100 + 1e-9).round().astype(int)
        d.loc[g.index, "quantity"] = c.diff().fillna(c.iloc[0]).astype(int)
    d.to_csv(path, index=False)


def demand_of(model: str) -> dict:
    p = os.path.join(model, C.DEMAND)
    by: Dict[str, int] = {}
    for r in B._rows(p):
        by[r["sku_id"]] = by.get(r["sku_id"], 0) + int(float(r["quantity"]))
    return {"total": sum(by.values()), "by_sku": by, "sha256": C._sha256_file(p)}


# ── 2 案を作る ──────────────────────────────────────────────────────────
def make_candidate(ws: str, base: str, d: dict, c: dict) -> str:
    """One candidate from the no-raise case: the capacity of the weeks and the cost row, written together and checked."""
    cid = C.copy_case(ws, base, c["label"])
    cap = d["capacity"][d["raise_sku"]][1] + c["step"]
    C.set_planned_output(ws, cid, d["raise_sku"], str(cap), d["raise_node"], c["from"], c["to"])
    rows, why = B.read_cost(ws, cid)
    if rows is None:
        raise BundleStop(f"{c['key']}：{why}")
    keep = [r for r in rows if r["cost_item"] != d["cost_item"]]          # set_fixed_cost は渡した行で書き直す：ほかの行も渡す
    C.set_fixed_cost(ws, cid, rows=keep + [B.raise_row(d, c)])
    bad = check_case(ws, base, cid, d, c)
    if bad:
        raise BundleStop(f"{c['key']}（{cid}）が、束の条件と合わない：" + "／".join(bad[:5]))
    return cid


def check_case(ws: str, base: str, cid: str, d: dict, c: dict) -> List[str]:
    """The inputs of the case against the no-raise case and the definition (capacity, cost, and every other file)."""
    cap = lambda x: B._rows(os.path.join(C.case_dir(ws, x), "model", C.CAPACITY))
    bad = B.check_capacity(d, c, cap(cid), cap(base))
    a, b = C.input_hashes(ws, cid), C.input_hashes(ws, base)
    other = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k) and k != f"model/{C.CAPACITY}")
    if other:
        bad.append(f"能力のほかの入力が、増産しない案と違う（{other[:4]}）")
    rows, why = B.read_cost(ws, cid)
    bad += B.check_cost(d, c, rows, why)
    if c["step"] and rows is not None:
        base_rows = B.read_cost(ws, base)[0]
        if [r for r in rows if r["cost_item"] != d["cost_item"]] != base_rows:
            bad.append("増産のほかの費用の行が、増産しない案と違う")
    return bad


def make_cases(folder: str, d: dict, log=print) -> Dict[str, tuple]:
    """{key: (workspace name, case id)}."""
    src, out = os.path.join(B.REPO, d["source_model"]), {}
    os.makedirs(os.path.join(folder, "models"))
    for pct in dict.fromkeys(c["pct"] for c in d["cases"]):
        name = f"d{pct}"
        model, ws = os.path.join(folder, "models", name), os.path.join(folder, name)
        shutil.copytree(src, model, ignore=shutil.ignore_patterns("__pycache__", "output"))
        scale_demand(os.path.join(model, C.DEMAND), pct)
        cs = [c for c in d["cases"] if c["pct"] == pct]
        base = next(c for c in cs if c["id"] == B.BASE)
        cid = C.create_workspace(ws, model, max_age_weeks=d["max_age_weeks"], first_name=base["label"])
        for sku, (ms, soft) in d["capacity"].items():
            C.set_capacity(ws, cid, sku, str(ms), str(soft))
        bad = check_case(ws, cid, cid, d, base)
        if bad:
            raise BundleStop(f"{base['key']}（{cid}）が、束の条件と合わない：" + "／".join(bad[:5]))
        out[base["key"]] = (name, cid)
        for c in cs:
            if c is not base:
                out[c["key"]] = (name, make_candidate(ws, cid, d, c))
        log(f"[decision_boundary] 需要 {pct}%：{len(cs)} 案を作った")
    return out


# ── 3・4 実行と照合 ─────────────────────────────────────────────────────
def _parallel(fn, items, jobs):
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        return list(ex.map(fn, items))


def run_cases(folder: str, ids: Dict[str, tuple], jobs: int, log=print) -> None:
    def one(k):
        ws, cid = os.path.join(folder, ids[k][0]), ids[k][1]
        rec = R.run_case(ws, cid)
        log(f"[decision_boundary] {k}（{ids[k][0]}/{cid}）：{rec['state']}（{sum(s['seconds'] or 0 for s in rec['stages']):.0f} 秒）")
        return None if rec["state"] == C.ST_DONE else f"{k}：{rec['state']} {rec['reason']} {rec['message'][-300:]}"
    bad = [x for x in _parallel(one, list(ids), jobs) if x]
    if bad:
        raise BundleStop("実行できない案がある：" + "／".join(bad))


def deliveries(t: dict) -> dict:
    """The requests of each product × channel by their Lot_ID (the split of the weekly plan's Flow Check)."""
    out = {}
    for p, chs in t["channels"].items():
        for ch, x in chs.items():
            out[f"{p}:{ch}"] = {"demand": x["demand"], "on_time": x["on_time"], "early": x["early"], "late": x["late"],
                                "undelivered": x["backlog_end"], "unmet_lot_weeks": sum(x["unmet"]),
                                "first_unmet": next((w for w, u in zip(t["weeks"], x["unmet"]) if u), "")}
    return out


def by_product(dl: dict, sku: str) -> dict:
    xs = [v for k, v in dl.items() if k.split(":")[0] == sku]
    out = {k: sum(x[k] for x in xs) for k in ("demand", "on_time", "early", "late", "undelivered", "unmet_lot_weeks")}
    out["delivered"] = out["on_time"] + out["early"] + out["late"]
    out["first_unmet"] = min((x["first_unmet"] for x in xs if x["first_unmet"]), default="")
    return out


def worse(dl: dict, base: dict, sku: str) -> List[dict]:
    """The channels of the other products delivered worse than in the no-raise case."""
    out = []
    for k, b in base.items():
        if k.split(":")[0] != sku:
            ch = {m: [b[m], dl[k][m]] for m, up in (("undelivered", 1), ("late", 1), ("unmet_lot_weeks", 1), ("on_time", -1))
                  if (dl[k][m] - b[m]) * up > 0}
            if ch:
                out.append({"key": k, "worse": ch})
    return out


def shortfall(cum: np.ndarray, weeks: List[str]) -> dict:
    j = int(np.argmin(cum))
    return {"shortfall": float(max(0.0, -cum[j])), "week": weeks[j] if cum[j] < 0 else ""}


def money(plan: dict, base: dict, x: dict, inputs: Dict[str, str]) -> dict:
    """The money values of one case, and the premises they were counted with. base = the no-raise case of the same demand."""
    w = x["result"]["weekly"]
    weeks, cum = w.week.tolist(), w.cum_cf.to_numpy(dtype=float)
    out = {"p0": float(x["p0_window"]), "cost": float(x["additional_cost_window"]), "profit": float(x["operating_profit_window"]),
           "npv": {}, "funding_all": {"間接部門の前": dict(shortfall(cum, weeks), ai_ratio=None)}}
    disc = [p for p in plan["premises"] if p["role"] == "discount"]
    fl = {k: CV.gather_flows(y, inputs[k]) for k, y in (("case", x), ("base", base))}
    gaps = fl["case"]["gaps"] + fl["base"]["gaps"]
    for o in [o for p in disc for o in p["options"]]:
        pv = {k: CV.present_values(f, float(o["value"])) for k, f in fl.items()}
        a, b = pv["case"]["total"], pv["base"]["total"]
        out["npv"][o["id"]] = {"rate": float(o["value"]), "case": a, "base": b, "diff": None if a is None or b is None else a - b}
    out["npv_note"] = "間接部門の費用を引く前（両方の案で同じ額なので、差は変わらない）。期間の後の決済を含む"
    ai = next((p for p in plan["premises"] if p["id"] == plan["ai_premise"]), None)
    for o in (ai["options"] if ai else []):
        oh = OH.compute(plan["overhead_rows"], o["id"], weeks)
        out["funding_all"][o["id"]] = dict(shortfall(cum - np.cumsum(oh["weekly"]), weeks), ai_ratio=o["label"]) \
            if oh["computed"] else {"shortfall": None, "week": "", "ai_ratio": o["label"], "reasons": oh["reasons"]}
    return dict(out, gaps=gaps)


def evaluate(folder: str, plan: dict, d: dict, ids: Dict[str, tuple], jobs: int, log=print) -> dict:
    """Check every case (K1〜K4, the inputs, the finance) and collect the values. A case that fails keeps its reasons only."""
    cs = {c["key"]: c for c in d["cases"]}
    ws = lambda k: os.path.join(folder, ids[k][0])
    fp = B.fingerprint(plan, d)
    t0 = time.perf_counter()

    def psi(k):
        t = time.perf_counter()
        try:
            r = deliveries(PS.PsiRun(ws(k), ids[k][1]).result())
            return r, "", time.perf_counter() - t
        except PS.PsiError as e:
            return None, str(e), time.perf_counter() - t
    tables = dict(zip(ids, _parallel(psi, list(ids), jobs)))
    t1 = time.perf_counter()
    log(f"[decision_boundary] 照合 K1〜K4：{sum(1 for v in tables.values() if v[0] is not None)}/{len(ids)} 案（{t1 - t0:.0f} 秒）")

    recs, prev, base_res = {}, None, None
    for k in ids:                                         # 需要の水準ごとに、増産しない案が先
        c, (name, cid) = cs[k], ids[k]
        bk = f"{c['pct']}:{B.BASE}"
        bcid = ids[bk][1]
        cdir = C.case_dir(ws(k), cid)
        case = C.read_case(ws(k), cid)
        wsj = C.open_workspace(ws(k))
        t = time.perf_counter()
        problems = [f"入力の検査：{x}" for x in check_case(ws(k), bcid, cid, d, c)]
        rows, why = B.read_cost(ws(k), cid)
        dem = demand_of(os.path.join(cdir, "model"))
        caps = [r for r in B._rows(os.path.join(cdir, "run", "capacity.csv")) if r["product"] == d["raise_sku"]
                and r["factory"] == d["raise_node"]]
        inside = [r for r in caps if c["step"] and B.week_ord(c["from"]) <= B.week_ord(r["week"]) <= B.week_ord(c["to"])]
        dl, kwhy, ksec = tables[k]
        checks = {"入力": not problems, "K1〜K4": dl is not None}
        if dl is None:
            problems.append(f"照合 K1〜K4：{kwhy}")
        vals = None
        st = C.status(ws(k), cid)["state"]
        if st != C.ST_DONE:
            problems.append(f"案が「済み」でない（{st}）")
        if rows is not None and st == C.ST_DONE:
            hq = C.promo_cost_currency(os.path.join(cdir, case["run"]["money_model"]))
            res = I.case_result(cid, os.path.join(cdir, "run", "vc"), rows, plan["finance_params_rows"], hq, c["label"])
            if k == bk:
                base_res, prev = res, c["pct"]
            if prev != c["pct"]:
                raise BundleStop(f"{k}：増産しない案を先に数えていない")
            inc = I.increment(base_res, res)
            if hq != plan["currency"]:
                problems.append(f"通貨 {hq} が計画の {plan['currency']} と違う")
            if not inc["computed"]:
                problems += [f"財務の計算：{x}" for x in inc["reasons"]]
                checks["財務の計算"] = False
            else:
                fin = {n: bool(v["ok"]) for n, v in inc["checks"].items() if isinstance(v, dict)}
                checks.update({f"増分 {n}": v for n, v in fin.items()})
                problems += [f"増分の照合が通らない：{n}" for n, v in fin.items() if not v]
                wk = res["result"]["weekly"].week.tolist()
                if (wk[0], wk[-1]) != (plan["period_start"], plan["period_end"]):
                    problems.append(f"資金の計算の週 {wk[0]}〜{wk[-1]} が計画の期間と違う")
                m = money(plan, base_res, res, {"case": os.path.join(cdir, "inputs"),
                                               "base": os.path.join(C.case_dir(ws(k), bcid), "inputs")})
                want = d["cost_per_week"][c["step"]] * c["weeks"] if c["step"] else 0
                checks["費用の合計"] = abs(m["cost"] - want) <= 0.5
                if not checks["費用の合計"]:
                    problems.append(f"増産の費用の合計 {m['cost']:,.0f} 円が、週額 × 週数 {want:,} 円と違う")
                fund = None
                if c["step"]:                        # 必要資金の増分の内訳（相手は同じ需要の増産しない案。週は、増分の累積の資金がいちばん低い週）
                    fund = CV.gather_funding(inc, base_res, res)
                    t_ = CV.funding_effects(fund)["total"]
                    checks["必要資金の内訳"] = abs(t_ - fund["cum_cf"]) <= CV.YEN and abs(max(0.0, -t_) - fund["required"]) <= CV.YEN
                    if not checks["必要資金の内訳"]:
                        problems.append(f"必要資金の内訳の合計 {t_:,.0f} 円が、累積の資金 {fund['cum_cf']:,.0f} 円・必要資金 {fund['required']:,.0f} 円と合わない")
                if dl is not None:
                    mi = inc["metrics"]
                    # p0＝計画期間（助走を含む。資金の画面と同じ）、p0_report＝報告期間（案の一覧と同じ）
                    vals = dict(m, p0_report=float(case["run"]["summary"]["P0_report"]), raise_sku=by_product(dl, d["raise_sku"]), deliveries=dl,
                                p0_diff=float(mi["delta_p0_window"]), profit_diff=float(mi["operating_profit_window"]),
                                funding_increment=float(mi["required_funding"]), funding_increment_week=mi["max_outflow_week"], funding=fund,
                                check_diff_yen={"増分の損益": float(inc["checks"]["A3_profit_equals_dP0_minus_cost"]["detail"]["diff"]),
                                                "損益と資金と残高": float(inc["checks"]["A4_profit_minus_cash_equals_balances"]["detail"]["max_abs_diff"])})
        recs[k] = {
            "pct": c["pct"], "id": c["id"], "label": c["label"], "workspace": name, "case": cid, "parent": case.get("parent"),
            "git_sha": wsj["git_sha"], "from": c["from"], "to": c["to"], "step": c["step"], "weeks": c["weeks"],
            "capacity": {"product": d["raise_sku"], "node": d["raise_node"], "max_supply": d["capacity"][d["raise_sku"]][0],
                         "cap_soft_base": d["capacity"][d["raise_sku"]][1], "cap_soft": d["capacity"][d["raise_sku"]][1] + c["step"],
                         "good_base": sorted({float(r["shippable_soft"]) for r in caps if r not in inside}),
                         "good": sorted({float(r["shippable_soft"]) for r in inside})},
            "demand": dem, "cost": {"ref": B.REF_CASE, "state": B.cost_state(rows, d["cost_item"]), "rows": rows},
            "premises": {"currency": plan["currency"], "period": [plan["period_start"], plan["period_end"]],
                         "finance_params": plan["finance_params_rows"]},
            "run": {"finished": case["run"]["finished"], "plugins": case["run"]["plugins"],
                    "seconds": round(sum(s["seconds"] or 0 for s in case["run"]["stages"]), 1)},
            "fingerprint": B.case_fingerprint(ws(k), cid), "checks": checks, "problems": problems,
            "values": vals if not problems else None,
            "seconds": {"K1〜K4": round(ksec, 1), "財務": round(time.perf_counter() - t, 1)}}
    for k, r in recs.items():                              # ほかの製品の納品は、同じ需要の増産しない案と比べる
        b = recs[f"{r['pct']}:{B.BASE}"]
        if r["values"] and b["values"]:
            r["values"]["others_worse"] = worse(r["values"]["deliveries"], b["values"]["deliveries"], d["raise_sku"])
            r["values"]["delivered_diff"] = r["values"]["raise_sku"]["delivered"] - b["values"]["raise_sku"]["delivered"]
        elif r["values"]:
            r["values"], r["problems"] = None, r["problems"] + ["比べる「増産しない案」が照合を通らない"]
    t2 = time.perf_counter()
    log(f"[decision_boundary] 財務の計算と増分の照合：{t2 - t1:.0f} 秒")
    return {"made": datetime.datetime.now().isoformat(timespec="seconds"), "git_sha": C._git_head(), "fingerprint": fp,
            "seconds": {"照合 K1〜K4": round(t1 - t0, 1), "財務の計算と増分の照合": round(t2 - t1, 1), "jobs": jobs}, "cases": recs}


# ── 束の表 ──────────────────────────────────────────────────────────────
def flat(k: str, r: dict) -> dict:
    v = r["values"] or {}
    x = {"key": k, "workspace": r["workspace"], "case": r["case"], "ok": int(not r["problems"]), "demand_lots": r["demand"]["total"],
         "from": r["from"], "to": r["to"], "input_step": r["step"], "weeks": r["weeks"],
         "good_per_week": "/".join(f"{g:g}" for g in r["capacity"]["good"] or r["capacity"]["good_base"]), "cost_state": r["cost"]["state"]}
    if v:
        s = v["raise_sku"]
        x.update({"cost": v["cost"], "delivered": s["delivered"], "delivered_diff": v["delivered_diff"], "undelivered_end": s["undelivered"],
                  "late_lots": s["late"], "first_unmet": s["first_unmet"], "others_worse": len(v["others_worse"]), "p0_window": v["p0"],
                  "p0_report": v["p0_report"],
                  "p0_diff": v["p0_diff"], "profit_diff": v["profit_diff"], "funding_increment": v["funding_increment"]})
        x.update({f"npv_diff_{o}": n["diff"] for o, n in v["npv"].items()})
        x.update({f"funding_all_{o}": n["shortfall"] for o, n in v["funding_all"].items()})
    x["problems"] = "／".join(r["problems"])
    return x


def write(folder: str, b: dict) -> None:
    tmp = os.path.join(folder, B.BUNDLE + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(b, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(folder, B.BUNDLE))
    rows = [flat(k, r) for k, r in b["cases"].items()]
    cols = list(dict.fromkeys(c for r in rows for c in r))
    with open(os.path.join(folder, "bundle.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="判断の境目の案の束を作って照らす")
    ap.add_argument("cmd", choices=["build", "values", "show"])
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", help="束の置き場（既定は boundary.csv の folder）")
    ap.add_argument("--jobs", type=int, default=2, help="同時に回す案の数")
    a = ap.parse_args(argv)
    try:
        plan, d = PL.read_plan(a.plan), B.read_defs(a.plan)
        folder = os.path.abspath(a.out) if a.out else B.folder_of(d)
        ids_file = os.path.join(folder, "case_ids.json")
        if a.cmd == "build":
            if os.path.exists(folder):
                raise BundleStop(f"{folder} がすでにある。上書きしない。--out で別の場所を指定するか、中を確かめて片付ける")
            t, fp = [time.perf_counter()], B.fingerprint(plan, d)
            os.makedirs(folder)
            ids = make_cases(folder, d)
            t.append(time.perf_counter())
            run_cases(folder, ids, a.jobs)
            t.append(time.perf_counter())
            C._write_json(ids_file, {"ids": ids, "fingerprint": {k: fp[k] for k in B.AT_BUILD},
                                     "seconds": {"案を作る": round(t[1] - t[0], 1), "案を実行する": round(t[2] - t[1], 1)}})
        if a.cmd in ("build", "values"):
            made = C._read_json(ids_file)
            b = evaluate(folder, plan, d, {k: tuple(v) for k, v in made["ids"].items()}, a.jobs)
            b["fingerprint"].update(made["fingerprint"])     # 計画を回したときの版（値の数え直しで新しくしない）
            b["seconds"] = dict(made["seconds"], **b["seconds"])
            write(folder, b)
        d = dict(d, folder=folder)
        b = B.load(plan, d)
        bad = {k: w for k, w in b["invalid"].items() if w}
        print(f"[decision_boundary] {folder}：{len(b['cases'])} 案、有効 {len(b['cases']) - len(bad)}、時間 {b['seconds']}")
        for k, w in bad.items():
            print(f"  使わない案 {k}：{'／'.join(w)}")
        if a.cmd == "show":
            with open(os.path.join(folder, "bundle.csv"), encoding="utf-8") as f:
                print(f.read())
            c = B.conclusions(b, d)
            for k, x in c["q1"].items():
                print(f"  Q1 {k}：{x['state']}　{x['text']}")
            for i, by in c["q1_short"].items():
                for k, x in by.items():
                    print(f"  Q1 {i} {k}：{x['state']}　{x['text']}")
            for n, by in c["q2"].items():
                for s, x in by.items():
                    print(f"  Q2 {n}（入力 +{s}）：{x['text']}")
        return 3 if bad else 0
    except (BundleStop, PlanError, C.CaseError) as e:
        print(f"[decision_boundary] 止めました：{e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
