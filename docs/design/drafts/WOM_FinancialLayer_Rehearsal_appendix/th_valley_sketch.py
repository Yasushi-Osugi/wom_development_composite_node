# -*- coding: utf-8 -*-
"""演技用の下書き（実装ではない）：タイ代理店向けの lot だけの「資金の谷」を、Value Chain 台帳の行から試算する。
使い方: python th_valley_sketch.py <vc 出力フォルダ>   例: output/financial_asis/cos_vc
読み取りだけ。支払ラグ・回収ラグ・開始の遅れは演技用の仮定（値の性質＝仮定）。"""
import sys, os
import numpy as np, pandas as pd

folder = sys.argv[1] if len(sys.argv) > 1 else "output/financial_asis/cos_vc"
d = pd.read_csv(os.path.join(folder, "vc_money_lines.csv.gz"))
wk = d.drop_duplicates("week_index").set_index("week_index").week.to_dict()
th = d[d.lot_id.str.contains(":TH_Distributor:", na=False)]
rev = th[(th.kind == "revenue") & (th.scope == "external") & (th.basis == "all")]
out = th[th.kind.isin(["acquisition", "expense"]) & th.basis.str.contains("group")
         & th.scope.isin(["external", "internal", "period", "selling"])]
N = int(d.week_index.max()) + 80


def profile(lag_pay, lag_col, shift=0):
    cf = np.zeros(N)
    for w, a in rev.groupby("week_index").amt_hq.sum().items():
        cf[int(w) + lag_col + shift] += a
    lag = np.where((out.scope == "external") & (out.family == "purchase"), lag_pay, 0)
    for (w, l), a in out.assign(l=lag).groupby(["week_index", "l"]).amt_hq.sum().items():
        cf[int(w) + int(l) + shift] -= a
    return cf


END = int(d.week_index.max())  # 評価期間の最終週（2029-W52）


def summary(cf):
    b = np.cumsum(cf)
    i = int(b.argmin())
    neg = np.where(b < 0)[0]
    return dict(min_balance_mjpy=round(b.min() / 1e6, 2), trough_week=wk.get(i, i),
                weeks_below_zero=len(neg),
                first_below_zero=wk.get(int(neg[0]), int(neg[0])) if len(neg) else "-",
                last_below_zero=wk.get(int(neg[-1]), int(neg[-1])) if len(neg) else "-",
                eval_end_balance_mjpy=round(b[END] / 1e6, 1),
                unsettled_after_end_mjpy=round(cf[END + 1:].sum() / 1e6, 1),
                all_settled_balance_mjpy=round(b[-1] / 1e6, 1))


if __name__ == "__main__":
    print("lots", rev.lot_id.nunique(), "revenue(MJPY)", round(rev.amt_hq.sum() / 1e6, 1),
          "cash_out(MJPY)", round(out.amt_hq.sum() / 1e6, 1))
    print("first sale", rev.week.min(), "last sale", rev.week.max(), "first cash-out", out.week.min())
    # 注意：開始時期の比較はしない（時系列の平行移動は発売時期の比較ではない）
    for shift, name in ((0, "基準"),):
        for lp in (4,):
            for lr in (4, 8, 12):
                print(name, "支払ラグ", lp, "回収ラグ", lr, summary(profile(lp, lr, shift)))
