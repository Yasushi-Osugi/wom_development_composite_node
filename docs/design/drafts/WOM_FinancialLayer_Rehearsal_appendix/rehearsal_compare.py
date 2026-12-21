# -*- coding: utf-8 -*-
"""演技用の補助計算（実装ではない）：販促案の WOM 実行結果を基準案と比べる。
前提：各案は output/rehearsal/case_<name>（需要だけを変えた写し）を run_valuechain で計画・台帳化したもの。
資金は「タイ向け lot に対応付けた取引」の範囲。仕入の支払 4 週後・回収 8 週後・その他 0 週（すべて仮定）。
販促費は実施の前の週に一括支払（仮定）。"""
import sys, numpy as np, pandas as pd

ROOT = "output/rehearsal"
CASES = {"base": (0, None), "small": (500_000, "2028-W13"), "large": (2_000_000, "2028-W13"),
         "small_half": (500_000, "2028-W13"), "large_half": (2_000_000, "2028-W13")}
LP, LR = 4, 8


def load(n):
    d = pd.read_csv(f"{ROOT}/vc_{n}/vc_money_lines.csv.gz")
    p = d.lot_id.str.split(":", expand=True)
    d["prod"], d["region"], d["req"] = p[0], p[1], p[2]
    return d


def ext_rev(d):
    return d[(d.kind == "revenue") & (d.scope == "external") & (d.basis == "all")]


def cash(d, promo, pay_week, wk_index):
    th = d[d.region == "TH_Distributor"]
    rev = ext_rev(th)
    out = th[th.kind.isin(["acquisition", "expense"]) & th.basis.str.contains("group")
             & th.scope.isin(["external", "internal", "period", "selling"])]
    N = int(d.week_index.max()) + 40
    cf = np.zeros(N)
    for w, a in rev.groupby("week_index").amt_hq.sum().items():
        cf[int(w) + LR] += a
    lag = np.where((out.scope == "external") & (out.family == "purchase"), LP, 0)
    for (w, l), a in out.assign(l=lag).groupby(["week_index", "l"]).amt_hq.sum().items():
        cf[int(w) + int(l)] -= a
    if promo:
        cf[wk_index[pay_week]] -= promo
    return cf


def main():
    data = {n: load(n) for n in CASES}
    b = data["base"]
    wk = b.drop_duplicates("week_index").set_index("week_index").week.to_dict()
    inv = {v: k for k, v in wk.items()}
    END = int(b.week_index.max())
    v3b = pd.read_csv(f"{ROOT}/vc_base/vc_v3_weekly.csv")
    base_key = ext_rev(b).groupby(["prod", "region", "req"]).size()
    base_wk = ext_rev(b).groupby(["prod", "region", "req"]).week_index.max()
    rows, curves = [], {}
    for n, (promo, pw) in CASES.items():
        d = data[n]
        r = ext_rev(d)
        key = r.groupby(["prod", "region", "req"]).size()
        kw = r.groupby(["prod", "region", "req"]).week_index.max()
        j = pd.concat([base_key.rename("b"), key.rename("c")], axis=1).fillna(0)
        ex = j.drop(index="TH_Distributor", level=1, errors="ignore")
        short = ex[ex.c < ex.b]
        jw = pd.concat([base_wk.rename("b"), kw.rename("c")], axis=1).dropna()
        late = jw[(jw.c > jw.b) & (jw.index.get_level_values(1) != "TH_Distributor")]
        ths = j.xs(("COS_Serum", "TH_Distributor"), level=[0, 1])
        add = ths[ths.c != ths.b]
        v3 = pd.read_csv(f"{ROOT}/vc_{n}/vc_v3_weekly.csv")
        inr = v3[v3.in_report == 1] if "in_report" in v3 else v3
        p0 = inr.profit_r2_hq_wk.sum()
        p0b = v3b[v3b.in_report == 1].profit_r2_hq_wk.sum() if "in_report" in v3b else v3b.profit_r2_hq_wk.sum()
        th = d[d.region == "TH_Distributor"]
        R = ext_rev(th).amt_hq.sum()
        C = th[(th.kind == "cogs") & (th.scope == "external") & (th.basis == "group")].amt_hq.sum()
        cf = cash(d, promo, pw, inv)
        bal = np.cumsum(cf)
        curves[n] = bal
        i = int(bal.argmin())
        # 販促後の谷：2028-W13 以後の最小
        s = inv["2028-W13"]
        k = s + int(bal[s:END + 1].argmin())
        neg_after = np.where(bal[s:] < 0)[0]
        rec = wk.get(s + int(neg_after[-1]) + 1, "-") if len(neg_after) else "谷なし"
        prod_wk = th[(th.kind == "acquisition") & (th.scope == "external") & (th.prod == "COS_Serum")]
        rows.append(dict(case=n, add_lots=int((add.c - add.b).sum()),
                         add_req_weeks=",".join(add.index.tolist()),
                         existing_short=len(short), existing_late=len(late),
                         th_rev=R, th_gm=round((R - C) / R * 100, 1),
                         dP0=p0 - p0b, promo=promo, inc_profit=p0 - p0b - promo,
                         max_out=-bal[:END + 1].min(), max_out_week=wk[i],
                         post_trough=bal[k], post_trough_week=wk[k], recover=rec,
                         eval_end=bal[END]))
    df = pd.DataFrame(rows)
    pd.set_option("display.width", 250)
    print(df.to_string())
    for n in CASES:
        d = data[n]
        th = d[(d.region == "TH_Distributor") & (d["prod"] == "COS_Serum")]
        a = th[(th.kind == "acquisition") & (th.scope == "external")]
        r = ext_rev(th)
        sel = [f"2028-W{k:02d}" for k in range(8, 26)]
        print(n, "仕入週の lot 数", a.groupby("week").size().reindex(sel).fillna(0).astype(int).tolist())
        print(n, "卸売週の lot 数", r.groupby("week").size().reindex(sel).fillna(0).astype(int).tolist())
    np.save(f"{ROOT}/curves.npy", np.vstack([curves[n][:END + 1] for n in CASES]))
    pd.Series(wk).to_csv(f"{ROOT}/weeks.csv")


if __name__ == "__main__":
    main()
