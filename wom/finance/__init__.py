# -*- coding: utf-8 -*-
"""
wom/finance/ — 財務層 第 1 段：資金の谷と、案を重ねた資金の比較（計算部）
==========================================================================
依頼書 `requests/RequestLetter_WOM_FinancialLayer_Stage1_to_CodeKun.md`、設計書
`requests/WOM_Financial_Layer_Design_Request_v0.6.md` §4〜§6。

エンジン・GUI を import しない純粋な計算部。2 つに分ける（設計書 §6）：

    events.py   (1) イベント表の作成：1 つの案の Value Chain 台帳の行と、案の追加費用（inputs/fixed_cost.csv）から
    cash.py     (2) 決済と残高の計算：イベント表と前提（finance_params.csv）から、決済の行・週ごとの残高・指標・照合
    overlay.py  複数の案を重ねる（比較表・グラフ・出力のファイル）

既存の台帳・PSI・P0・money.py・PPC は読むだけで、変えない。
"""
from __future__ import annotations

SCOPE_CHANNEL = "TH_Distributor"          # 第 1 段の範囲（大杉さんの決定 K1）：lot_id の販路がこれの取引だけ
SCOPE_NAME = "タイ向け lot に対応付けた取引の資金収支"

NOTE_BASIS = "週末残高に基づく、資金調達前の簡易・税引前の試算。週の途中の一時的な不足は判定しない"
NOTE_SCOPE = ("タイ向け lot に対応付けた取引の資金収支。全社の資金不足、タイ参入の増分の資金需要とは別")
NOTE_FUND = ("総資金枠は、この事業に使える、期首資金を含む総額（期首資金は総資金枠の内数）。追加で使える額 ＝ 総資金枠 − 期首資金。"
             "余裕 ＝ 追加で使える額 − 追加必要資金 F（負なら不足額）で、0 以上なら枠の内")
NOTE_FX = "為替：取引の週のレートで円換算した値（Value Chain 台帳の amt_hq）。決済週のレート差は扱わない"
NOT_INCLUDED = (
    ("固定費", "第 2 段。既存の費目のうち P0 に入っているもの（運賃・保管費・MDF など）は含む"),
    ("投資", "第 2 段（意思決定週・支払週・使用開始週）"),
    ("税", "税引前の試算"),
    ("借入", "資金調達前の試算"),
    ("在庫の保有費 H", "資本コスト相当。資金に出さない（F16）"),
    ("歩留まりの損の支払", "未計上。必要資金を過小に見積もる可能性がある。影響額・影響率は未算定（F12）"),
)
ASSUMPTION_CONVERSION = ("工場の加工費（間接費を含む）は、全額を資金に出す（試行用の明示的な仮定。償却が含まれるかは"
                         "データに無い。F11）")


class FinanceError(ValueError):
    """The input cannot be read (the message says where and how to fix it)."""
