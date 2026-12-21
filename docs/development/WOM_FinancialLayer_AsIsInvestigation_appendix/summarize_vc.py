# -*- coding: utf-8 -*-
"""台帳の出力（run_valuechain）から、財務層の設計に要る事実を数える（読み取りだけ）。

    python docs/development/WOM_FinancialLayer_AsIsInvestigation_appendix/summarize_vc.py <vc の出力フォルダ>
"""
import sys
import pandas as pd

O = sys.argv[1].rstrip("/\\") + "/"
m = pd.read_csv(O + "vc_money_lines.csv.gz")
v3 = pd.read_csv(O + "vc_v3_weekly.csv")
inv = pd.read_csv(O + "vc_inventory_weekly.csv")
pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)
ent = m["basis"].str.contains("entity|all", regex=True)
rs = "2027-W01"
print("== vc_v3_weekly の列"); print(list(v3.columns))
print("\n== vc_inventory_weekly の列"); print(list(inv.columns))
print("\n== 外部からの仕入（acquisition・external、法人の帳簿）の週：最初・最後、助走（<", rs, "）と報告期間の額（JPY）")
p = m[ent & (m["kind"] == "acquisition") & (m["scope"] == "external")]
print(p["week"].min(), p["week"].max(), " 助走:", p[p["week"] < rs]["amt_hq"].sum(), " 報告:", p[p["week"] >= rs]["amt_hq"].sum())
print("\n== 加工費（conversion_cost）助走／報告")
c = m[ent & (m["family"] == "conversion_cost")]
print(c[c["week"] < rs]["amt_hq"].sum(), c[c["week"] >= rs]["amt_hq"].sum())
print("\n== 外部売上（revenue・external）と外部売上の原価（cogs・external・basis=group）助走／報告")
r = m[(m["kind"] == "revenue") & (m["scope"] == "external")]
g = m[(m["kind"] == "cogs") & (m["scope"] == "external") & (m["basis"] == "group")]
print("売上", r[r["week"] < rs]["amt_hq"].sum(), r[r["week"] >= rs]["amt_hq"].sum())
print("原価", g[g["week"] < rs]["amt_hq"].sum(), g[g["week"] >= rs]["amt_hq"].sum())
print("\n== 費用（expense）の内訳（報告期間、JPY）")
e = m[(m["kind"] == "expense") & (m["week"] >= rs)]
print(e.groupby(["entity", "scope", "family", "price_type"])["amt_hq"].sum().to_string())
print("\n== V3（連結）の報告期間の合計（_wk 列の合計、法人の行があれば合計）")
wk = [c for c in v3.columns if c.endswith("_wk")]
rr = v3[v3["week"] >= rs]
print(rr[wk].sum().to_string())
print("\n== 期末（最後の週）のグループの在庫（inv_group）")
last = v3["week"].max()
print(v3[v3["week"] == last][[c for c in v3.columns if "inv" in c or "unreal" in c]].sum().to_string())
