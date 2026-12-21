---
title: WOM Financial Layer v0.1 実装依頼書（最小財務層・仮置き実装）
version: v0.1（ドラフト）
date: 2026-12-21
author: 大杉靖 / Gemini君（対話から起草）
status: ドラフト（設計レビュー・実装着手待ち）
role: 既存の週次シミュレーション結果（PSI〜試算利益）の直下に、仮置きパラメータによる最小の財務層を接続し、Living Business Plan および仮想最終報告書（化粧品・タイ参入ケース）の要件を満たすための実装依頼書
related:
  - WOM_Living_Business_Plan_Chatlog_20261220.md
  - WOM_Cockpit_FutureExperience_WorkingBackwards_v0.1.md
---

# WOM Financial Layer v0.1 実装依頼書（ドラフト）

> 編集注　2026年12月21日に共有された検討原案。見出し・表・数式の書式を整理し、仕様は原案のまま収録した。検討原案として採択済み。計算式の確定と実装着手は未承認。今回の作業範囲は[設計依頼書](RequestLetter_WOM_Financial_Layer_Design_to_Claude_v0.1.md)を参照。

## 1. 目的と背景

### 1.1 背景

WOMが目指す到達点「Living Business Plan（生きている事業計画書）」では、経営者が需要や供給能力の前提を変更した際に、利益・納品だけでなく投資・固定費込み営業利益・NPV/IRR・資金繰り（資金の谷）まで同一モデル内で即座に再計算され、その根拠（Trace）へ戻れる体験が必要である。

財務層を外側の表計算や別スクリプトに切り出すと、従来の「Excel経営の分断」が残り、対話的な意思決定体験とTraceが分断される。

### 1.2 本依頼の目的（v0.1のゴール）

会計の完全再現は目指さない。

既存の週次シミュレーション出力（試算利益・控除後利益・売上・仕入等）の直下に、最小限の財務層（Financial Layer v0.1）を薄い派生モジュールとして実装する。

仮置きパラメータを明示したうえで、1本目の仮想最終報告書（化粧品・タイ参入）およびオズの魔法使い法による体験検証で「資金の谷やNPVを見ながら問いが変わるか」を検証できる状態にする。

## 2. スコープと割り切り

### 2.1 対象（In Scope）

- 初期投資（CapEx）　発生週と金額のスケジュール入力、簡易減価償却（定額・均等割）
- 固定費込み営業利益　既存の週次試算利益（または控除後利益）から週次固定費・減価償却相当を控除
- 資金の谷（最大資金需要）　回収サイト・支払サイトの週次ラグ（`ar_lag_weeks`, `ap_lag_weeks`）による簡易CFと累積残高の最小値・発生週の算出
- NPV / IRR　週次FCF列からの算出（年率割引率を週次変換）
- 案間比較の差分出力　基準案 vs 比較案における $\Delta\text{NPV}$、$\Delta\text{trough}$、固定費の損益分岐 $f^*$ との接続
- Traceメタデータ　主要指標から「効いた週（trough_week, min_margin_week）」および既存WOMの施策行・週次PSIログへ戻れるキーの保持

### 2.2 対象外（Out of Scope / excluded_items として出力に明記）

- 法人税・消費税等の精密な税務計算
- 借入金返済スケジュール・支払利息・財務CFの厳密計算
- 完全なB/S・運転資金の厳密連携（棚卸資産・買掛・売掛の会計残高一致）
- 会計基準準拠の財務諸表（P/L, B/S, C/F）の正式出力

## 3. アーキテクチャと接続位置

**配置場所**　既存WOMの週次シミュレーション（Weekly PSI〜在庫・納品〜試算利益）の直下（Post-Simulation / Derived Financial Layer）。

**原則**　既存のPSI・配分・試算利益の計算ロジックは変更せず、同一の scenario_id と week（week_index）を共有する純粋な派生層として実装する。

**仮置きフラグ**　すべての出力メタデータに `assumption_mode: "provisional_v0_1"` を付与し、WOM本体の計算値と仮置き財務パラメータ由来であることを識別可能にする。

## 4. 最小入力スキーマ

### 4.1 既存WOMからの接続入力（Read-Only）

| フィールド | 型・単位 | 用途 |
|---|---|---|
| scenario_id | string | シナリオ／比較案の識別子 |
| week | int (例: W01〜W104) | 週次タイムライン |
| weekly_operating_margin | currency | 既存WOMの試算利益（または控除後利益） |
| weekly_revenue | currency | 回収ラグ適用前の売上高 |
| weekly_variable_cost | currency | 支払ラグ適用前の変動費／仕入等 |
| trace_refs[] | string[] | 既存WOMの施策行ID・代表lot等への参照キー |

### 4.2 Financial Layer v0.1 仮置きパラメータ

| 区分 | フィールド | 型・単位 | 備考 |
|---|---|---|---|
| 初期投資 | capex_schedule[] | `{week: int, amount: float, label: string}` | 発生週・金額・用途ラベル |
| 減価償却 | depreciation_weeks | int | CapExの均等償却週数（0または未指定の場合は償却なし） |
| 固定費 | weekly_fixed_opex | float (currency / week) | 拠点維持費等（例：タイ立ち上げ週固定費） |
| 回収サイト | ar_lag_weeks | int (weeks) | 売上発生から入金までの週数ラグ |
| 支払サイト | ap_lag_weeks | int (weeks) | 仕入・費用発生から支払までの週数ラグ |
| 割引率 | discount_rate_annual | float (例: 0.08) | NPV計算用の年率割引率 |

## 5. 計算ロジック（v0.1仕様）

### 週次減価償却費 $\text{Dep}_t$

capex_schedule の各要素を week 以降 depreciation_weeks 週にわたって均等配分し合算。

### 固定費込み営業利益

$$
\text{OP}_t=\text{weekly\_operating\_margin}_t-\text{weekly\_fixed\_opex}-\text{Dep}_t
$$

### 週次キャッシュイン / キャッシュアウト

$$
\text{CashIn}_t=\text{weekly\_revenue}_{t-\text{ar\_lag\_weeks}}
$$

（範囲外は0）

$$
\text{CashOut}_t=\text{weekly\_variable\_cost}_{t-\text{ap\_lag\_weeks}}+\text{weekly\_fixed\_opex}
$$

### 週次FCF・累積資金

$$
\text{FCF}_t=\text{CashIn}_t-\text{CashOut}_t-\text{CapEx}_t
$$

$$
\text{CumCash}_t=\sum_{\tau=1}^{t}\text{FCF}_{\tau}
$$

### 資金の谷（最大資金需要）

$$
\text{trough\_cash}=\min_t(\text{CumCash}_t)
$$

$$
\text{trough\_week}=\arg\min_t(\text{CumCash}_t)
$$

### NPV（正味現在価値）

$$
r_w=(1+\text{discount\_rate\_annual})^{1/52}-1
$$

$$
\text{NPV}=\sum_t\frac{\text{FCF}_t}{(1+r_w)^t}
$$

### IRR（内部収益率）

週次FCF列に対して次式を解く週次 $r_w$ を求め、$(1+r_w)^{52}-1$ で年率換算。

$$
\sum_t\frac{\text{FCF}_t}{(1+r_w)^t}=0
$$

符号反転が存在しない、または収束しない場合は `irr_annual: null` とし、irr_note に理由を記録。

## 6. 最小出力項目（JSON / 表出力共通）

### 6.1 サマリ出力（シナリオ単位）

| フィールド | 内容 |
|---|---|
| scenario_id | シナリオID |
| assumption_mode | "provisional_v0_1" 固定 |
| total_capex | 初期投資合計 |
| total_operating_profit | 固定費込み営業利益（期間合計） |
| min_margin_week | 営業利益が最小となる週（Trace用） |
| trough_cash | 資金の谷（最小累積残高） |
| trough_week | 資金の谷が発生する週（Trace用） |
| npv | NPV |
| irr_annual | 年率IRR（算出不可時は null） |
| irr_note | IRR算出状況・警告メモ |
| excluded_items | `["tax", "debt_and_interest", "full_balance_sheet"]` |

### 6.2 案間比較出力（差分）

- delta_operating_profit（比較案 − 基準案）
- delta_npv
- delta_trough_cash
- trough_week_shift

## 7. 受入基準（Acceptance Criteria）

1. **既存機能非破壊**　既存のWeekly PSI・配分・試算利益の出力結果が変わらないこと。
2. **一気通貫・再現性**　同一入力・同一パラメータで実行した際、常に完全一致する結果が出力されること。
3. **Trace可能性**　trough_week および min_margin_week から、既存WOMの該当週データ（売上・欠品・施策行ID等）を参照できること。
4. **境界ケースの安全性**　irr_annual の符号反転なし、ar_lag_weeks/ap_lag_weeks が0の場合、および capex_schedule が空の場合に例外終了しないこと。
5. **仮置き・対象外の明示**　すべての出力に assumption_mode と excluded_items が含まれていること。

## 8. 検証ステップ（完了後の進め方）

1. **単体検証**　化粧品のタイ参入サンプル（基準案・早期参入案・週1 lot増産案）で本モジュールを通し、手計算と照合する。
2. **仮想報告書接続**　仮想最終報告書の「収支計画・投資計画・資金計画」の章に結果を流し込み、不足する説明要素を洗い出す。
3. **体験検証**　オズの魔法使い法（WOM_Cockpit_FutureExperience_WorkingBackwards_v0.1.md）の記録票に「資金の谷やNPVを見て問いが変わったか」を追加し、優先順位を再評価する。
