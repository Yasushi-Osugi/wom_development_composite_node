# -*- coding: utf-8 -*-
"""段 D2 §0 の調査（実装ではない）：結果の差から、需要の差・施策の行へ、既存の出力だけで戻れるか。

代表 1 件：設例（C02 → C03、直営店の開店週 W14 → W27）の W09 の金額（P0）の差。
    W09 の金額の明細（vc_money_lines.csv.gz のうち P0 に入る行：連結の法人・評価済みの、外部の売上・グループの外部原価・費用。
                      道具 2 の consolidated_money_frames と同じ選び方。行に lot_id）
    → Lot_ID（{sku}:{region}:{要求週}:{連番}。wom.model.lot_generator.LotIDGenerator.parse）
    → 対象の市場と元の要求週
    → 需要の差（比較の demand_attribution.csv の sku_id・region・week）
    → 施策の行（cause_rows → 相手の案の plan_measure_log.csv）
全週についても、P0 の差のうち、どれだけが「需要の差のある鍵 × 要求週」の Lot_ID の行で説明できるかを数える。

    python docs/development/WOM_DemandPlanning_StepD2_appendix/survey_trace_w09.py [--ws output/demand_stepD1/ws]
           [--base C02 --alt C03 --week 2027-W09]

出力：この付録のフォルダに survey_<base>__<alt>_<週>_chain.csv・survey_<base>__<alt>_all_weeks.csv。作業のフォルダは読むだけ。
"""
import argparse
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, REPO)
from tools import compare_scenarios as CS  # noqa: E402
from wom.model.lot_generator import LotIDGenerator  # noqa: E402


def p0_lines(ws, cid):
    """The lines whose sum is P0 (tool 2's selection), signed: revenue +, cogs and expense −."""
    run = CS.load_run(os.path.join(ws, cid, "run"), os.path.join(ws, cid, "model"))
    rev, cogs, exp = CS.consolidated_money_frames(run)
    parts = []
    for frame, sign, what in ((rev, 1.0, "外部売上"), (cogs, -1.0, "グループの外部原価"), (exp, -1.0, "費用")):
        f = frame[["week", "product", "lot_id", "kind", "family", "node", "amt_hq"]].copy()
        f["p0"] = sign * pd.to_numeric(f["amt_hq"])
        f["what"] = what
        parts.append(f)
    m = pd.concat(parts, ignore_index=True)
    m["lot_id"] = m["lot_id"].fillna("").astype(str)
    return m


def key_of(lot):
    if not lot:
        return ("", "", "")
    sku, region, week, _seq = LotIDGenerator.parse(lot)
    return (sku, region, week)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws", default=os.path.join(REPO, "output", "demand_stepD1", "ws"))
    ap.add_argument("--base", default="C02")
    ap.add_argument("--alt", default="C03")
    ap.add_argument("--week", default="2027-W09")
    a = ap.parse_args(argv)
    pair = f"{a.base}__{a.alt}"
    cd = os.path.join(a.ws, "compare", pair)
    att = pd.read_csv(os.path.join(cd, "demand_attribution.csv"), dtype=str, keep_default_na=False)
    att_keys = {(r.sku_id, r.region, r.week): r for r in att.itertuples()}
    log = {s: pd.read_csv(os.path.join(a.ws, c, "model", "plan_measure_log.csv"), dtype=str, keep_default_na=False)
           .set_index("measure_id") for s, c in (("base", a.base), ("alt", a.alt))}
    mb, ma = p0_lines(a.ws, a.base), p0_lines(a.ws, a.alt)
    mw = pd.read_csv(os.path.join(cd, "money_by_week_sku.csv"), dtype={"week": str})
    p0_diff_week = float(mw.loc[mw["week"] == a.week, "profit_r2_diff"].sum())

    # (1) the week: P0 lines that differ, by (lot, what, family, node)
    keys = ["product", "lot_id", "what", "family", "node"]
    g = lambda m: m[m["week"] == a.week].groupby(keys)["p0"].sum()
    d = pd.concat([g(mb).rename("p0_base"), g(ma).rename("p0_alt")], axis=1).fillna(0.0)
    d["p0_diff"] = d["p0_alt"] - d["p0_base"]
    d = d[d["p0_diff"].abs() > 1e-6].reset_index()
    rows = []
    for r in d.itertuples():
        sku, reg, wk = key_of(r.lot_id)
        ar = att_keys.get((sku, reg, wk))
        causes = ar.cause_rows.split(";") if ar is not None and ar.cause_rows else []

        def desc(side, c):
            lg = log[side]
            if c not in lg.index:
                return f"{c}（{side} の記録に無い）"
            x = lg.loc[c]
            return f"{c}@{x.version} {x.measure_kind} 開始 {x.start_week} 根拠 {x.evidence_class}"
        rows.append({"money_week": a.week, "product": r.product, "what": r.what, "family": r.family, "node": r.node,
                     "lot_id": r.lot_id, "p0_base": r.p0_base, "p0_alt": r.p0_alt, "p0_diff": r.p0_diff,
                     "market": reg, "request_week": wk,
                     "demand_diff": f"{ar.qty_a}→{ar.qty_b}（{ar.diff}）" if ar is not None else "需要の差なし",
                     "cause_rows": ";".join(causes),
                     "measure_base": " | ".join(desc("base", c) for c in causes),
                     "measure_alt": " | ".join(desc("alt", c) for c in causes)})
    chain = pd.DataFrame(rows)
    chain.to_csv(os.path.join(HERE, f"survey_{pair}_{a.week}_chain.csv"), index=False, encoding="utf-8-sig")

    # (2) all weeks
    G = lambda m: m.groupby(["week", "lot_id"])["p0"].sum()
    D = pd.concat([G(mb).rename("base"), G(ma).rename("alt")], axis=1).fillna(0.0)
    D["diff"] = D["alt"] - D["base"]
    D = D[D["diff"].abs() > 1e-6].reset_index()
    D["key"] = D["lot_id"].map(key_of)
    D["in_attr"] = D["key"].map(lambda k: k in att_keys)
    D["no_lot"] = D["lot_id"] == ""
    D["req_week"] = D["key"].map(lambda k: k[2])
    D["money_before_request"] = D["week"] < D["req_week"]
    by = []
    for w, x in D.groupby("week"):
        by.append({"week": w, "lots": x["lot_id"].nunique(), "p0_diff": x["diff"].sum(),
                   "abs_diff": x["diff"].abs().sum(), "abs_on_attr_lots": x.loc[x["in_attr"], "diff"].abs().sum(),
                   "abs_no_lot": x.loc[x["no_lot"], "diff"].abs().sum()})
    pd.DataFrame(by).to_csv(os.path.join(HERE, f"survey_{pair}_all_weeks.csv"), index=False, encoding="utf-8-sig")

    tot, ina = D["diff"].abs().sum(), D.loc[D["in_attr"], "diff"].abs().sum()
    nol = D.loc[D["no_lot"], "diff"].abs().sum()
    oth = D.loc[~D["in_attr"] & ~D["no_lot"]]
    print(f"[{pair}] {a.week}: P0 の差（money_by_week_sku）{p0_diff_week:+,.0f} 円；P0 の行の差の合計 "
          f"{chain['p0_diff'].sum() if len(chain) else 0:+,.0f} 円（{len(chain)} 行、Lot_ID {chain['lot_id'].nunique() if len(chain) else 0}）")
    if len(chain):
        print(chain[["product", "what", "family", "node", "lot_id", "p0_diff", "request_week", "demand_diff",
                     "cause_rows"]].to_string(index=False))
    print(f"[{pair}] 全週：|P0 の差| {tot:,.0f} 円、うち需要の差のある鍵×要求週の Lot_ID の行 {ina:,.0f}"
          f"（{ina / tot:.1%}）、Lot_ID の無い行 {nol:,.0f}、ほかの Lot_ID の行 {oth['diff'].abs().sum():,.0f}"
          f"（{oth['lot_id'].nunique()} Lot_ID）。金額の週が要求週より前の行：{int(D['money_before_request'].sum())} / {len(D)}")
    if len(oth):
        net = oth.groupby("lot_id")["diff"].sum()
        print(f"  ほかの Lot_ID：差の合計 {net.sum():+,.0f}、Lot_ID ごとの差の合計が 0 のもの {int((net.abs() < 1e-6).sum())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
