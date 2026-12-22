# -*- coding: utf-8 -*-
"""GPT-MC君の独立計算（MC01〜MC06）と同じ入力・前提を、WOM の財務計算部（wom.finance.cash）に与えて
実装出力を作り、GPT-MC君の期待値 CSV と週ごとに照合する（読み取りだけ。製品コードは変えない）。

使い方（リポジトリ直下）：
    python docs/development/WOM_FinancialLayer_Stage1_IndependentMatch/mc_match.py
出力（同じフォルダ）：
    mc_impl_weekly.csv   実装出力（週ごと。GPT-MC君の CSV と同じ列名に揃えた写し）
    mc_impl_metrics.csv  実装の指標（最低残高・追加必要資金・期間末の未決済など）
    mc_match_result.csv  列ごとの照合（期待値・実装値・差）
相対週 W01 は 2027-W01 に対応させる。1 lot ＝ 1 個、金額は円。
"""
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..")))
from wom.finance import cash as K       # noqa: E402
from wom.finance import events as E     # noqa: E402
from wom.finance import params as P     # noqa: E402

EXPECTED = os.path.join(HERE, "..", "..", "design", "drafts",
                        "WOM_FinancialLayer_Stage1_GPTMC_Independent_Weekly_Calculation_v0.1.csv")
Y = "2027"
HORIZON = (f"{Y}-W01", f"{Y}-W30")


def wk(n):
    return f"{Y}-W{n:02d}"


def ev_table(rows):
    out = []
    for i, (w, kind, fam, amt, lot, ch) in enumerate(rows):
        out.append({"event_id": f"mc:{i + 1:05d}", "case": "mc", "week_index": 0, "week": w, "kind": kind,
                    "family": fam, "amount_hq": float(amt), "lot_id": lot, "line_id": str(i + 1), "src_id": "",
                    "source": "vc", "channel": ch, "scope": "", "price_type": "", "basis": "group",
                    "cost_item": ""})
    return pd.DataFrame(out, columns=K.EVENT_COLS)


def mc01_events():
    """W01 に 1,000 個を取得（1 個 1,000 円）、W10 に 600 個を販売（1 個 2,000 円）。"""
    rows = [(wk(1), "acquisition", "purchase", 1000, f"S:TH:{wk(10)}:{i:05d}", "TH") for i in range(1000)]
    rows += [(wk(10), "revenue", "sale", 2000, f"S:TH:{wk(10)}:{i:05d}", "TH") for i in range(600)]
    rows += [(wk(10), "cogs", "sale", 1000, f"S:TH:{wk(10)}:{i:05d}", "TH") for i in range(600)]
    return ev_table(rows)


def fc_events(payment_week):
    fc = [{"cost_item": f"promo_add:S:TH_Distributor:{wk(14)}", "entity": "E_JP", "paid_start_week": wk(14),
           "paid_end_week": wk(17), "weekly_amount": "23000", "currency": "JPY", "note": "",
           "payment_week": payment_week}]
    ev, _listing, reasons = E.fixed_cost_events(fc, "mc", wk(1), "JPY")
    assert not reasons, reasons
    ev.insert(0, "event_id", [f"mc:{i + 1:05d}" for i in range(len(ev))])
    return ev


def params(start, end, collect=4, pay=2, opening=0, min_cash=0):
    rows = [{"key": "collect_lag:TH", "value": str(collect), "nature": "仮定"},
            {"key": "pay_lag:purchase", "value": str(pay), "nature": "仮定"},
            {"key": "calc_start_week", "value": start, "nature": "仮定"},
            {"key": "eval_end_week", "value": end, "nature": "仮定"},
            {"key": "opening_cash", "value": str(opening), "nature": "仮定"},
            {"key": "min_cash", "value": str(min_cash), "nature": "仮定"}]
    return P.resolve(rows, HORIZON)


CASES = {
    "MC01": (mc01_events, dict(start=wk(1), end=wk(14))),
    "MC02": (mc01_events, dict(start=wk(1), end=wk(14), collect=2)),
    "MC03A": (mc01_events, dict(start=wk(1), end=wk(14), opening=300000)),
    "MC03B": (mc01_events, dict(start=wk(1), end=wk(14), opening=300000, min_cash=200000)),
    "MC04_prepaid": (lambda: fc_events(wk(13)), dict(start=wk(13), end=wk(18))),
    "MC04_deferred": (lambda: fc_events(wk(18)), dict(start=wk(13), end=wk(18))),
    "MC05_full": (mc01_events, dict(start=wk(1), end=wk(14), opening=1000000)),
    "MC05_restart": (mc01_events, dict(start=wk(11), end=wk(14), opening=0)),
    "MC06": (mc01_events, dict(start=wk(1), end=wk(12))),
}
COLS = {"net_cf_yen": "cash_flow", "cumulative_cf_yen": "cum_cf", "cash_balance_yen": "balance",
        "profit_yen": "profit", "cumulative_profit_yen": "cum_profit", "inventory_yen": "inventory",
        "receivable_yen": "receivable", "payable_yen": "payable", "prepaid_yen": "prepaid_expense",
        "accrued_yen": "accrued_expense"}


def main():
    exp = pd.read_csv(EXPECTED, encoding="utf-8-sig")
    weekly, metrics, match = [], [], []
    for case, (mk, kw) in CASES.items():
        r = K.compute(mk(), params(**kw), case)
        assert r["computed"], (case, r.get("reasons"))
        w = r["weekly"].copy()
        w["case"] = case
        w["rel_week"] = [x.replace(f"{Y}-", "") for x in w.week]
        weekly.append(w)
        m = dict(r["metrics"]); m["case"] = case
        m["checks_ok"] = all(c["ok"] for c in r["checks"].values())
        metrics.append(m)
        e = exp[(exp.case == case) & (exp.period_role != "post_evaluation")].set_index("week")
        wi = w.set_index("rel_week")
        for week in e.index:
            for ec, ic in COLS.items():
                ev_, iv = float(e.at[week, ec]), float(wi.at[week, ic]) if week in wi.index else float("nan")
                match.append({"case": case, "week": week, "column": ec, "expected": ev_, "implementation": iv,
                              "diff": iv - ev_})
    out_w = pd.concat(weekly, ignore_index=True)
    out_w.to_csv(os.path.join(HERE, "mc_impl_weekly.csv"), index=False, encoding="utf-8-sig")
    keep = ["case", "min_balance", "min_balance_week", "trough_first_week", "trough_last_week", "trough_weeks",
            "below_weeks", "required_funding", "recovery_week", "end_balance", "pending_in", "pending_out",
            "balance_after_all_settled", "checks_ok"]
    pd.DataFrame(metrics)[[c for c in keep if c in pd.DataFrame(metrics).columns]].to_csv(
        os.path.join(HERE, "mc_impl_metrics.csv"), index=False, encoding="utf-8-sig")
    mt = pd.DataFrame(match)
    mt.to_csv(os.path.join(HERE, "mc_match_result.csv"), index=False, encoding="utf-8-sig")
    bad = mt[(mt["diff"].abs() > 0.5) | mt["implementation"].isna()]
    print("照合した値", len(mt), "不一致", len(bad))
    if len(bad):
        print(bad.groupby(["case", "column"]).size().to_string())
        print(bad.head(30).to_string())
    print(pd.DataFrame(metrics)[[c for c in keep if c in pd.DataFrame(metrics).columns]].to_string())


if __name__ == "__main__":
    main()
