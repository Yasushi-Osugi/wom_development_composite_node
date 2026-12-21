# -*- coding: utf-8 -*-
"""money.py（Management タブの P&L・CCC の元）を、化粧品ケースで実行し、値と既定値の効き方を見る（読み取りだけ）。

    python docs/development/WOM_FinancialLayer_AsIsInvestigation_appendix/probe_money_py.py [作業フォルダ]

モデルは作業フォルダ（既定 output/financial_asis/money_probe）に複写してから計画する（原本に書かない）。
GUI の _on_planning_done と同じ順：sc_tree_to_planning_df → apply_inv_value → evaluate_money → build_scenario_money_kpi。
"""
import os, shutil, sys
sys.path.insert(0, os.getcwd())
import pandas as pd
import tools.run_headless_from_folder as rh
from wom.engine.sc_tree_to_df import sc_tree_to_planning_df, apply_inv_value, SCENARIO_PLANNING
from wom.engine.money import evaluate_money, build_scenario_money_kpi

work = sys.argv[1] if len(sys.argv) > 1 else "output/financial_asis/money_probe"
src = "data/sample/cosmetics-sg-th-2027-2029"
if os.path.exists(work):
    shutil.rmtree(work)
shutil.copytree(src, work)
store = {}
o_sig = rh._psi_signature
def sig(t, n):
    store["tree"] = t
    return o_sig(t, n)
rh._psi_signature = sig
rh.run(work, plugins_spec="HolidayCalendarPlugin,BufferingStockOptimizerPlugin,CapacityOverridePlugin",
       output_ppc_dir=os.path.join(work, "_ppc"), verbose=False)
tree = store["tree"]
sku = pd.read_csv(os.path.join(work, "sku_master.csv"))
print("sku_master の金額・条件の列（化粧品）：")
print(sku[["sku_id", "region", "unit_cost", "selling_price", "dso_wks", "dpo_wks"]].to_string(index=False))
df = sc_tree_to_planning_df(tree, scenario_name=SCENARIO_PLANNING, lot_flow_mode=getattr(tree, "lot_flow_mode", None))
apply_inv_value(df, sku)
print("\nplanning df の列：", list(df.columns))
print("qty_basis：", df["qty_basis"].value_counts(dropna=False).to_dict() if "qty_basis" in df else "-")
wk, sm = evaluate_money(df, sku)
k = build_scenario_money_kpi(sm)
print("\nscenario money KPI：")
print(k.T.to_string())
print("\n使われた dso_wks・dpo_wks（空欄が既定値で埋まったか）：", sorted(set(wk["dso_wks"])), sorted(set(wk["dpo_wks"])))
