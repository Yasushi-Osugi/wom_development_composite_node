# -*- coding: utf-8 -*-
"""
tools/finance_choose.py — 財務層 第 2 段 段 4：カードを当てて、案を選ぶ（設計書 §3.4・§4）

    python -m tools.finance_choose --ws <作業（見込みどおり、済み）> --shock-ws <下振れの写し（済み）>
        --cases C02,C03 --params <資金の前提> --costs <確保費の見積もりの表> --level 中
        --conditions <条件の表> --rules <規則の設定> --out <フォルダ>
        [--base C01] [--shock-rate 20] [--levels <段 3 の shock_levels.csv>] [--step 5]

選ぶだけ。発注・契約・入力の書き換えはしない（案の inputs/ は読むだけ。確保費の週額は見積もりの表の値をメモリの上で
当てる）。「増産しない」（--base）は必ず候補に入る。

入力
  --costs       確保費の見積もりの表（wom/cockpit/after_cost.py の raise_cost_scenarios.csv と同じ形）。--level の行
                （同じ水準の割増 0%・15%）が見積もりの幅。全期間の案は weekly_amount_full、期間を絞った案は
                weekly_amount_narrowed（after_cost.raise_kind で決める）
  --conditions  条件の表（key,value,nature,source,note）。候補の案ごとに必ず明示する（無ければ人に戻す）：
                  holding_cost:<案>       在庫の保有費（円、評価期間の合計。P0 の外の別欄。0 も明示）
                  other_fixed_cost:<案>   0 か inputs（inputs ＝ 案の inputs/finance_commitments.csv の固定費）
                  depreciation:<案>       0 か inputs（inputs ＝ 案の inputs/finance_investments.csv）
                任意：min_delivered_lots:<SKU>（守る納品。報告期間の納品 lot の下限）
  --rules       規則 1・2 の設定（wom/finance/choose.py の RULE_COLS。仮の規則）
  --params      資金の前提（第 1 段・段 1 と同じ）。資金枠（credit_line）はここだけに置く

出力（同じ入力なら、バイト単位で同じ）：choose_report.txt・choose_result.json・choose_facts.json
終了コード：0 ＝ 選んだ、3 ＝ 人に戻した、1 ＝ 入力の誤り
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from wom.finance import FinanceError                     # noqa: E402
from wom.finance import choose as CH                     # noqa: E402
from wom.finance import commitments as CM                # noqa: E402
from wom.finance import events as E                      # noqa: E402
from wom.finance import increment as I                   # noqa: E402
from wom.finance import params as P                      # noqa: E402
from wom.finance import shock as S                       # noqa: E402

RAISE = "planned_output_raise"
COND_COLS = ["key", "value", "nature", "source", "note"]


def read_conditions(path):
    if not os.path.exists(path):
        raise FinanceError(f"条件の表 {path} がありません")
    with open(path, "rb") as f:
        rd = csv.DictReader(io.StringIO(f.read().decode("utf-8-sig"), newline=""))
        miss = [c for c in COND_COLS if c not in (rd.fieldnames or [])]
        if miss:
            raise FinanceError(f"{path}：列 {miss} がありません")
        rows = [{k: (r.get(k) or "").strip() for k in COND_COLS} for r in rd]
    out = {}
    for r in rows:
        if r["key"] in out:
            raise FinanceError(f"{path}：{r['key']} が 2 行あります")
        if r["nature"] not in P.NATURES:
            raise FinanceError(f"{path}：{r['key']} の値の性質 {r['nature']!r} は {list(P.NATURES)} のどれか")
        out[r["key"]] = r["value"]
    return out


def estimates(costs_path, level):
    from wom.cockpit import after_cost as AC
    import pandas as pd
    if not os.path.exists(costs_path):
        return []
    df = pd.read_csv(costs_path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    miss = [c for c in AC.SCEN_COLS if c not in df.columns]
    if miss:
        raise FinanceError(f"{costs_path}：列 {miss} がありません")
    rows = [dict(r) for _, r in df.iterrows() if r["level"] == level]
    for r in rows:
        for c in ("weekly_amount_full", "weekly_amount_narrowed"):
            if r[c].strip() == "":
                raise FinanceError(f"{costs_path}：{r['scenario']} の {c} が空（未設定。0 としない）")
    return rows


def case_facts(ws, cid, est_rows, params_rows, cond, vc_cache):
    """{est: case_result} for one case of one workspace, the raise weekly amount set in memory from each estimate."""
    from wom.cockpit import after_cost as AC
    from wom.cockpit import cases as C
    from wom.cockpit import compare_view_model as V
    c = V.cash_case(ws, cid)
    if "vc_dir" not in c:
        return None, c["result"]["reasons"]
    dp = C.open_workspace(ws)["demand_period"]
    inp = os.path.join(C.case_dir(ws, cid), "inputs")
    reasons = []
    commits = CM.read_commitments(os.path.join(inp, CM.COMMIT_FILE))
    invs = CM.read_investments(os.path.join(inp, CM.INVEST_FILE))
    ofc, dep = cond.get(f"other_fixed_cost:{cid}"), cond.get(f"depreciation:{cid}")
    for key, v, have in ((f"other_fixed_cost:{cid}", ofc, any(x["kind"] == CM.KIND_FIXED for x in commits)),
                         (f"depreciation:{cid}", dep, bool(invs))):
        if v is None:
            reasons.append(f"条件 {key} が無い（0 も明示する）")
        elif v not in ("0", "inputs"):
            reasons.append(f"条件 {key} の値 {v!r} は 0 か inputs")
        elif v == "0" and have:
            reasons.append(f"条件 {key}＝0 だが、案の inputs/ に値がある（同じ金額を 2 か所に持たない。inputs にする）")
    hc = cond.get(f"holding_cost:{cid}")
    if hc is None:
        reasons.append(f"条件 holding_cost:{cid} が無い（0 も明示する）")
    else:
        try:
            if float(hc.replace(",", "")) < 0:
                reasons.append(f"条件 holding_cost:{cid} が負")
        except ValueError:
            reasons.append(f"条件 holding_cost:{cid} の値 {hc!r} は数でない（空欄は未設定。0 としない）")
    if reasons:
        return None, reasons
    if ofc == "0":
        commits = [x for x in commits if x["kind"] != CM.KIND_FIXED]
    if dep == "0":
        invs = []
    if c["vc_dir"] not in vc_cache:
        vc_cache[c["vc_dir"]] = E.read_vc(c["vc_dir"])
    out = {}
    for e in est_rows:
        fc = []
        for r in c["fixed_cost"]:
            r = dict(r)
            if r.get("cost_item") == RAISE:
                kind = AC.raise_kind(r["paid_start_week"], r["paid_end_week"], dp["start"], dp["end"])
                r["weekly_amount"] = e["weekly_amount_full" if kind == AC.KIND_FULL else "weekly_amount_narrowed"]
            fc.append(r)
        out[e["scenario"]] = I.case_result(cid, c["vc_dir"], fc, params_rows, c["hq"], c["name"],
                                           vc=vc_cache[c["vc_dir"]], commit_rows=commits, invest_rows=invs)
    return out, []


def build_facts(a, params_rows, cond, est_rows):
    from wom.cockpit import cases as C
    ids = [a.base] + [x.strip() for x in a.cases.split(",") if x.strip() and x.strip() != a.base]
    facts = {"base": a.base, "estimates": [e["scenario"] for e in est_rows], "min_delivered": {}, "cases": [],
             "shock": {"rate": a.shock_rate, "computed": False, "reasons": []}, "bracket": {}}
    cap_rows = {r["key"]: r["value"] for r in params_rows}
    if cap_rows.get("credit_line", "") == "":
        facts["credit_capacity"] = None
    else:
        facts["credit_capacity"] = float(cap_rows["credit_line"]) - float(cap_rows.get("opening_cash") or 0)
    for k, v in cond.items():
        if k.startswith("min_delivered_lots:"):
            facts["min_delivered"][k.split(":", 1)[1]] = int(float(v))
    worlds = {}
    vc_cache = {}
    for tag, ws in (("exp", a.ws), ("shock", a.shock_ws)):
        if not ws or not os.path.exists(os.path.join(ws, C.WORKSPACE_FILE)):
            if tag == "shock":
                facts["shock"]["reasons"].append("下振れの作業が無い（--shock-ws）")
                continue
            raise FinanceError(f"作業 {ws} がありません")
        worlds[tag] = {cid: case_facts(ws, cid, est_rows, params_rows, cond, vc_cache) for cid in ids}
    if "shock" in worlds:
        bad = [f"{cid}：{' / '.join(r)}" for cid, (res, r) in worlds["shock"].items() if res is None]
        facts["shock"]["computed"] = not bad
        facts["shock"]["reasons"] += bad
    names = {r["id"]: r for r in C.list_cases(a.ws)}
    for cid in ids:
        res, rs = worlds["exp"][cid]
        row = {"case": cid, "name": names.get(cid, {}).get("name", cid), "reasons": list(rs), "est": {},
               "deliveries": ((names.get(cid, {}).get("result") or {}).get("deliveries_by_sku") or {}),
               "stop_weeks": 0}
        if res is not None:
            terms = [x for x in res[next(iter(res))].get("summary", {}).get("commitments", [])
                     if x["cost_item"] == RAISE] if res else []
            has_raise = any(r.get("cost_item") == RAISE for r in C.read_fixed_cost(a.ws, cid))
            if has_raise:
                row["stop_weeks"] = int(terms[0]["stop_weeks_v"]) if terms and terms[0]["stop_weeks_v"] is not None else None
        hold = lambda k: float(cond[f"holding_cost:{k}"].replace(",", ""))     # noqa: E731  (checked in case_facts)
        for e in facts["estimates"]:
            v = {"gain": None, "loss": None, "F": None, "continuing_cost": None}
            row["est"][e] = v
            if res is None or worlds["exp"][a.base][0] is None:
                continue
            b, x = worlds["exp"][a.base][0][e], res[e]
            inc = I.increment(b, x)
            if not inc["computed"] or not inc["checks"]["ok"]:
                row["reasons"].append(f"{e}：資金の増分を計算できない・照合が通らない（{' / '.join(inc['reasons'])}）")
                continue
            m = inc["metrics"]
            g = m["operating_profit_window"] - (hold(cid) - hold(a.base))
            rc = x["additional_cost_window"]
            v.update(gain=g, F=m["required_funding"],
                     continuing_cost=x["additional_cost_window"] + x["fixed_cost_window"] + x["depreciation_window"],
                     raise_weekly=None, raise_weeks=0, gain_before_raise=g + rc)
            ev = x["events"]
            rw = ev[(ev.source == "fixed_cost") & (ev.cost_item == RAISE)]
            if len(rw):
                v["raise_weekly"] = float(rw.amount_hq.iloc[0])
                v["raise_weeks"] = int(rw.week.nunique())
            if "shock" in worlds and worlds["shock"][cid][0] is not None and worlds["shock"][a.base][0] is not None:
                ins = I.increment(worlds["shock"][a.base][0][e], worlds["shock"][cid][0][e])
                if ins["computed"] and ins["checks"]["ok"]:
                    gs = ins["metrics"]["operating_profit_window"] - (hold(cid) - hold(a.base))
                    v["loss"] = -gs
                    v["gain_before_raise_shock"] = gs + worlds["shock"][cid][0][e]["additional_cost_window"]
                else:
                    row["reasons"].append(f"{e}：下振れの資金の増分を計算できない（{' / '.join(ins['reasons'])}）")
        facts["cases"].append(row)
    return facts


def brackets_from_levels(path, facts, step):
    """For each raise case, the 5%-step demand levels between which its gain first becomes ≤ 0, with each estimate's
    costs: gain(level) = ΔP0(level) − (ΔP0(見込みどおり) − gain). The estimate that breaks first is kept.
    path: the shock_levels.csv of tools.finance_demand_shock (ΔP0 = P0_diff, report period)."""
    if not path:
        return {}
    import pandas as pd
    d = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")
    d = d[d.level.str.isdigit() & (d.P0_diff != "")]
    out = {}
    for c in facts["cases"]:
        if c["case"] == facts["base"]:
            continue
        g = d[d.case == c["case"]]
        dp = {int(r.level): float(r.P0_diff) for r in g.itertuples()}
        if 100 not in dp:
            continue
        lv = sorted({x for x in dp if x == 100 or (100 - x) % step == 0}, reverse=True)
        best = None
        for e, v in c["est"].items():
            if v.get("gain") is None:
                continue
            cost = dp[100] - v["gain"]
            b = S.bracket([{"case": "x", "level": str(x), "gain": dp[x] - cost} for x in lv], "x", lv)
            b["estimate"] = e
            if best is None or (b["lower"] or 0) > (best["lower"] or 0):
                best = b
        if best:
            best["text"] = f"{best['text']}（{best['estimate']}）"
            out[c["case"]] = best
    return out


def _clean(o):
    if isinstance(o, float):
        return round(o, 6)
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    for k in ("--ws", "--cases", "--params", "--costs", "--level", "--conditions", "--rules", "--out"):
        ap.add_argument(k, required=True)
    ap.add_argument("--shock-ws", default="")
    ap.add_argument("--base", default="C01")
    ap.add_argument("--shock-rate", type=int, default=20)
    ap.add_argument("--levels", default="", help="段 3 の shock_levels.csv（需要の境目を挟む）")
    ap.add_argument("--step", type=int, default=5)
    a = ap.parse_args(argv)
    try:
        rules = CH.read_rules(a.rules)
        cond = read_conditions(a.conditions)
        params_rows = P.check_rows(P.read_rows(a.params), a.params)
        est_rows = estimates(a.costs, a.level)
        before = {w: S.tree_digest(w) for w in (a.ws, a.shock_ws) if w and os.path.exists(w)}
        facts = build_facts(a, params_rows, cond, est_rows)
        facts["bracket"] = brackets_from_levels(a.levels, facts, a.step)
        after = {w: S.tree_digest(w) for w in before}
    except FinanceError as e:
        print(f"止めた：{e}", file=sys.stderr)
        return 1
    out = CH.choose(facts, rules)
    out["inputs_unchanged"] = before == after
    out["level"] = a.level
    os.makedirs(a.out, exist_ok=True)
    for fn, obj in (("choose_facts.json", facts), ("choose_result.json", out)):
        with open(os.path.join(a.out, fn), "w", encoding="utf-8", newline="\n") as f:
            json.dump(_clean(obj), f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
    txt = f"水準：{a.level}（見積もりの幅：{'・'.join(facts['estimates']) or 'なし'}）\n" + CH.report_text(out) + \
        f"入力（案の作業）：{'変えていない' if out['inputs_unchanged'] else '変わった'}\n"
    with open(os.path.join(a.out, "choose_report.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(txt)
    print(txt, end="")
    return 0 if out["decision"] != CH.RETURN else 3


if __name__ == "__main__":
    sys.exit(main())
