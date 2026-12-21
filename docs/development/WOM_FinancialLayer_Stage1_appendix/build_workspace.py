# -*- coding: utf-8 -*-
"""
財務層 第 1 段：確認用のコックピットの作業を作る（化粧品の写し、3 案＋元）。
    python docs/development/WOM_FinancialLayer_Stage1_appendix/build_workspace.py --ws output/cockpit_cases/finance_stage1 [--no-run]

    C01 元（需要 CSV だけ）
    C02 現状維持（施策の記録。需要は C01 と同じ）
    C03 小規模（C02 ＋ 販促 COS_Serum × TH_Distributor 2028-W14〜W17 × 1.5 ＝ 4 → 6 lot／週、追加費用 125,000 円／週、支払週 2028-W13）
    C04 拡大  （C02 ＋ 販促 2028-W14〜W21 × 1.75 ＝ 4 → 7 lot／週、追加費用 250,000 円／週、支払週 2028-W13）

資金の前提は演技（2026-12-21）と同じ：期首資金 0、最低維持資金 0、資金枠 500 万円、回収 8 週、原料仕入の支払 4 週、他 0 週。
画面の操作と同じ関数（case_actions）で書く（検査・変更履歴が残る）。--no-run なら実行しない。
"""
import argparse
import os
import sys
import tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))

from wom.cockpit import case_actions as A          # noqa: E402
from wom.cockpit import case_runner as R            # noqa: E402
from wom.cockpit import cases as C                  # noqa: E402

COS = os.path.join(REPO, "data", "sample", "cosmetics-sg-th-2027-2029")
SRC = "演技 2026-12-21（docs/design/drafts の演技記録）"
COMMON = {"opening_cash": "0", "min_cash": "0", "credit_line": "5000000"}
LAGS = {"collect_lag:TH_Distributor": "8", "pay_lag:purchase": "4", "pay_lag:conversion_cost": "0",
        "pay_lag:freight": "0", "pay_lag:tariff": "0", "pay_lag:warehouse_cost": "0", "pay_lag:marketing_cost": "0"}
PROMOS = (("小規模", {"start_week": "2028-W14", "end_week": "2028-W17", "ratio": "1.5"}, "125000"),
          ("拡大", {"start_week": "2028-W14", "end_week": "2028-W21", "ratio": "1.75"}, "250000"))


def ok(r):
    if not r.ok:
        raise SystemExit(r.message)
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws", required=True)
    ap.add_argument("--no-run", action="store_true")
    a = ap.parse_args()
    import test_demand_measure_log as B
    ws = os.path.abspath(a.ws)
    C.create_workspace(ws, COS, max_age_weeks=52, first_name="元（需要 CSV だけ）")
    base = C.copy_case(ws, "C01", "現状維持")
    log = os.path.join(tempfile.mkdtemp(prefix="wom_fin_"), "plan_measure_log.csv")
    B.write_log(log, B.cosmetics_log_rows())
    C.set_measure_log(ws, base, log)
    ids = [base]
    for name, promo, amount in PROMOS:
        cid = C.copy_case(ws, base, name)
        rows = ok(A.promo_add_rows(ws, cid, "COS_Serum", "TH_Distributor", promo, False)).data["rows"]
        C.add_measure_rows(ws, cid, rows, cost={"mode": "amount", "weekly_amount": amount, "currency": "JPY"})
        for r in C.read_fixed_cost(ws, cid):
            ok(A.set_payment_week(ws, cid, r["cost_item"], "2028-W13"))
        ids.append(cid)
    vals = {k: {"value": v, "nature": "仮定", "source": SRC, "reason": "経営者役の答え"} for k, v in COMMON.items()}
    vals["credit_line"]["reason"] = "手元資金 2,000 万円 − 既存事業 1,200 万円 − 確定支出 300 万円"
    ok(A.set_finance_params(ws, ids, vals))
    ok(A.set_finance_params(ws, ids, {k: {"value": v, "nature": "仮定", "source": SRC,
                                          "reason": "経営者役の答え（他の費目は 0 週）"} for k, v in LAGS.items()}))
    print("cases:", ids)
    if not a.no_run:
        for cid in ids:
            rec = R.run_case(ws, cid)
            print(cid, rec["state"], rec.get("reason", ""))
        for alt in ids[1:]:
            R.compare_cases(ws, base, alt)
            print("compared", base, alt)
    print(ws)


if __name__ == "__main__":
    main()
