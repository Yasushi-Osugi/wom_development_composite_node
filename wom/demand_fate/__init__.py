# -*- coding: utf-8 -*-
"""
wom/demand_fate — 需要計画 段階 A（案 X）：計算の後で、末端の需要を「当週に充足／期限内に繰り越して充足／
失った／期末の繰越／行き先未判定」に分けて台帳に記録する（RequestLetter_DemandPlanning_StageA_DemandFateLedger_X）。

計画・PPC・Value Chain・golden・Core（wom/engine）は変えない。計画の結果（末端の要求の Lot_ID と実出荷）を読むだけ。
指定表 demand_fate_policy.csv がないモデルでは、何もしない。
"""
from wom.demand_fate.ledger import (     # noqa: F401
    POLICY_FILE, DemandFateError, FatePolicy, read_policy, classify, weekly_table, ledger_rows,
    check_balance, desire_reconcile,
)
