# -*- coding: utf-8 -*-
"""代表の 1 ロット（外部向け販売）を、出荷の記録と金額の明細で端から端まで追う（読み取りだけ）。

    python docs/development/WOM_FinancialLayer_AsIsInvestigation_appendix/trace_one_lot.py <vc の出力フォルダ> [lot_id]

lot_id を省くと、TH_Distributor（タイの代理店）向けで、報告期間に卸売された最初の COS_Serum の lot を選ぶ。
"""
import sys
import pandas as pd

O = sys.argv[1].rstrip("/\\") + "/"
m = pd.read_csv(O + "vc_money_lines.csv.gz")
s = pd.read_csv(O + "vc_shipments.csv.gz")
if len(sys.argv) > 2:
    lot = sys.argv[2]
else:
    c = s[(s["to"] == "TH_Distributor") & (s["product"] == "COS_Serum") & (s["ship_week"] >= "2027-W01")]
    lot = c.sort_values("ship_week_index").iloc[0]["lot_id"]
print("lot:", lot)
pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 30)
print("\n== 出荷の記録 vc_shipments（週・区間・数量）")
print(s[s["lot_id"] == lot][["kind", "node", "phys_from", "to", "edge", "ship_week", "arrival_week",
                              "revenue_week", "lots", "units"]].sort_values("ship_week").to_string(index=False))
print("\n== 金額の明細 vc_money_lines（法人・種類・週・額。amt_hq は JPY）")
x = m[m["lot_id"] == lot][["week", "entity", "node", "counterparty", "kind", "scope", "basis", "family",
                           "price_type", "amount_orig", "currency_orig", "amt_hq"]].sort_values(["week"])
print(x.to_string(index=False))
print("\n== 法人・種類ごとの合計（amt_hq、basis に entity を含む行）")
y = m[(m["lot_id"] == lot) & m["basis"].str.contains("entity|all", regex=True)]
print(y.groupby(["entity", "kind", "scope"])["amt_hq"].sum().to_string())
