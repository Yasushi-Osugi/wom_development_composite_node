---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stageA-demand-fate-ledger-x
  role_from: implement         # Code君
  role_to: owner               # 大杉さん（と設計の Claude君）
  start_sha: 4876980
  request: requests/RequestLetter_DemandPlanning_StageA_DemandFateLedger_X_to_CodeKun.md（v0.1）
  acceptance: "設計書 §7 の 1〜12（§2）"
  status: "実装済み。§7 の 12 項目すべて合格（9・10 は依頼書のとおり人工のテストデータで）。計画・PPC・Value Chain・golden・Core は変えていない"
  stop_reasons: []
  open_items:
    - "名前と扱いの選択 C1〜C5（§5）。どれも推奨どおりに実装してある"
    - "申し送り M1〜M7（§6）"
  next: owner
---

# 報告：需要計画 段階 A（案 X）— 計算の後で、需要を「充足・繰越・失った・未判定」に分けて台帳に記録する

- 依頼書：`requests/RequestLetter_DemandPlanning_StageA_DemandFateLedger_X_to_CodeKun.md`（v0.1）
- 設計：`requests/WOM_DemandPlanning_StageA_Quantities_and_DemandFate_v0.1.md`（§2・§3・§4・§5.1・§6.1・§7）
- 前段：`docs/development/WOM_DemandPlanning_StageA_Survey_Report.md`
- 着手時の SHA：`4876980`
- 付録：`docs/development/WOM_DemandPlanning_StageA_X_appendix/`（小さなモデル M1〜M3 の区分・週の収支・台帳の CSV と、それを作る `examples.py`。`soy/` にサンプルの写しでの指定表・週の収支・要約・台帳の先頭 200 行）

## 0. 一言で

計画はそのまま動かし、その結果（末端の要求の Lot_ID と実出荷）を、製品×販路の指定表で分類して台帳に出す処理を足しました。

- 区分は「当週に充足」「期限内に繰り越して充足」「失った」「期末の繰越」「行き先未判定」（と、未判定のまま計画で届いた分。§5 の C1）。
- 「方針上の充足」と「元の計画の出荷」を、別の数量として持ちます。
- 指定表（`demand_fate_policy.csv`）が無いモデルでは、計画もせず、何も書きません。
- 設計書 §7 の 12 項目は、すべて合格です。

## 1. 足したもの

| ファイル | 中身 |
|---|---|
| `wom/demand_fate/__init__.py`・`ledger.py` | 指定表の読み込み（`read_policy`）、要求ごとの分類（`classify`）、週の収支（`weekly_table`）、台帳（`ledger_rows`）、照合（`check_balance`）、購入希望との照合（`desire_reconcile`）、計画の木からの読み出し（`requests_from_tree`。CO[w+1] との突き合わせも） |
| `wom/demand_fate/run.py` | モデルを写しで計画し（`wom.valuechain.run.plan_model`）、台帳を書く。指定表が無ければ何もしない。旧方式なら止める |
| `tools/demand_fate_ledger.py` | 画面なしの入口：`python -m tools.demand_fate_ledger --model-dir <モデル> --out <フォルダ>` |
| `tests/test_demand_fate_ledger.py` | 16 件（§2）。`tests/conftest.py` の領域の表に 1 行（`allocation`） |

- `wom/engine/` の中には置いていません。計画・PPC・Value Chain・Core・正式なサンプル・golden は変えていません。
- past_due を拾うため、計画の間だけ `BackwardPlanner.run` を包みます（結果を読むだけで、計画は変えない。終わったら元に戻す）。

### 1.1 入力と出力

- **入力**：モデルのフォルダの `demand_fate_policy.csv`（列 `sku_id,region,fate,carry_expire_weeks,reason`）。
  - `region` は Lot_ID の販路（`demand_forecast.csv` の region）。
  - 表に行が無い製品×販路は `lose`。
  - 計画の末端に無い製品×販路の行、`carry`／`lose` 以外の値、0 以上の整数でない期限、`lose` の行の期限、重複は止めます。
- **出力**（`--out`）：

| ファイル | 中身 |
|---|---|
| `lost_demand_ledger.csv` | 設計書 §4 の列。1 行 ＝ 失った要求 1 lot。`lost_demand_qty` は個数（lot × `cpu_size`）、`lost_demand_lots` は lot 数。`shipped_later_in_plan_qty`・`shipped_later_week` は失った需要の内数。行き先未判定は入れない |
| `demand_fate_weekly.csv` | 製品×販路×週の収支（lot）。期首繰越・期首未判定・新規要求・方針上の充足（当週・繰越・未判定のまま）・失った（理由別・計画上は後で出荷）・期末繰越・期末未判定・未判定から繰越へ移った数・元の計画の出荷・`balance_ok` |
| `demand_fate_lots.csv` | 要求 1 lot ごとの区分・出来事の週・理由・`plan_boundary_flag` |
| `demand_fate_summary.json` | 指定表の版・合計・照合の結果 |

## 2. 受入の条件（設計書 §7）

確かめた場所：テスト `tests/test_demand_fate_ledger.py`。小さなモデルは、調査の試行と同じ作りのモデルをエンジンで計画したものです（識別子の方式）。

- **M1**：製品 1・販路 EC／ST・16 週。工場の能力 4、DC_EC は W11〜W13 に 2、DC_ST は W15 に 0。
- **M2**：EC だけ、W10 に 10 lot、DC_EC の能力 0（W09〜W11）。
- **M3**：EC だけ、`cpu_size` 10、W10 に 100 個（10 lot）、DC_EC の能力 8（W09）・0（W10）。

| # | 条件 | 結果 | 確認の方法 |
|---|---|---|---|
| 1 | 100 個に 80 個、`lose`：失った 20（`not_available`・`assumed`）、80 は当週、遅れて届いた分は別の列 | 合格 | 実機（M3）：当週 8 lot（80 個）、失った 2 lot（20 個、W10）、計画上は後で出荷 20 個（W12） |
| 2 | 同じ例で `carry`：期末の繰越 20 が、元の CO[w+1] のうち carry・期限内・未判定でないものと一致。最後の週の残は Lot_ID で数える | 合格 | 実機（M3 を 11 週で。2 lot が期間内に届かない）：期末の繰越 2 lot（20 個）。W10 の週末の繰越の集合 ＝ CO[W11]。最後の週 W11 の 2 lot は Lot_ID と実出荷で数えた |
| 3 | 期限 2・要求週 W10：W11・W12 に届けば繰越して充足、W12 の終わりに残れば `expired`。週内は充足が先。未判定から移しても要求週を保つ | 合格 | 実データの組（W11・W12 は充足、W13 に届く／届かないは W12 で失効）。実機（M2：W13 に全量届く → 全 10 lot が W12 で失効、後で出荷 10）。未判定から繰越へ移した要求は W05 から数えて失効した |
| 4 | 照合式が全期間・全製品・全販路で成立。1 つの要求は 1 つの区分。`shipped_later` は内数。W10・10 lot・期限 2・W13 出荷 → 元の出荷 10・方針上の充足 0・失った 10 | 合格 | 実機（M1 の 3 つの指定表・M2・M3・サンプルの写し）：全週 `balance_ok`、要求週ごとの照合、元の計画の出荷 ＝ 方針上の充足 ＋ 後で出荷。M2 は元の出荷 10・方針上の充足 0・失った 10（後で出荷 10）・期末繰越 0、元の CO[W13] は 10 |
| 5 | 指定表が無いケースは変化なし | 合格 | 実機：指定表の無いモデル（bom-test-2026）で、計画もせず何も書かない（出力のフォルダも作らない）。既存のコードは変えていない。`quick_check --changed` と `--area golden`（§4） |
| 6 | 製品・販路ごとに別の指定 | 合格 | 実機（M1）：EC `lose`・ST `carry`、EC `carry` 2・ST は行なし（→ `lose`） |
| 7 | 要求週別の照合。前週から繰り越して今週売れた数量を新規に数えない | 合格 | 実機（M1、EC `carry` 1）：W14 は期首繰越 3・新規 0・繰越して充足 2・失効 1（後で出荷 1）・期末 0。要求週ごとに、どの判定の週でも「要求 ＝ 充足 ＋ 繰越 ＋ 失った ＋ 未判定」 |
| 8 | 行き先未判定は台帳に入らない | 合格 | 実機（M1、報告期間を W02 から）：ST の W01 の要求は「未判定」、台帳に無し、W16 の期末未判定 1 |
| 9 | 計画 100・購入希望 120・販売 80 → 誤差 −20 と供給できなかった 40 を別に | 合格（人工のテストデータ） | `desire_reconcile(100, 120, 80)` → 失った 40、需要仮説の誤差 −20、供給できなかった量 40 |
| 10 | 期首未判定 20・新規 0 → 期末繰越 12・失った 5・期末未判定 3。未判定から確定した量を新規に数えない | 合格（人工のテストデータ） | 判定の変更（W08 に 12 を繰越、5 を失う）をテストデータで渡した：W08 は期首未判定 20・新規 0・期末繰越 12・失った 5（`cancelled`）・期末未判定 3・未判定から繰越 12 |
| 11 | 指定表があって旧方式なら止める | 合格 | 実機（M1 を旧方式として渡す）：止まり、理由を出す |
| 12 | CO の全週の和を使っていない | 合格 | コード：CO は `requests_from_tree`・`carried_subset_of_co` の突き合わせにだけ使い、数量には使っていない。実機（M1）：ST の CO の全週の和 15 に対し、失った要求は 2 |

### 2.1 依頼書 §5 の 3 例（M1、全行は付録 `M1_*_lots.csv`）

| Lot_ID | 要求週 | 実出荷週 | EC `carry` 1・ST `carry` | EC `lose`・ST `carry` |
|---|---|---|---|---|
| P1:EC:2027-W10:00006（工場で 2 週前倒し） | W10 | W10 | 当週に充足 | 当週に充足 |
| P1:EC:2027-W13:00003（+1 週） | W13 | W14 | 期限内に繰り越して充足 | 失った（W13、`not_available`、後で出荷） |
| P1:EC:2027-W13:00005（+2 週） | W13 | W15 | 失った（W14 の終わり、`expired`、後で出荷） | 失った（W13、`not_available`、後で出荷） |
| P1:ST:2027-W01:00001（上流へ伝わらない） | W01 | — | 期末の繰越（`plan_boundary_flag`＝1） | 期末の繰越（同） |
| P1:ST:2027-W16:00001（最後の週） | W16 | — | 期末の繰越（Lot_ID で数えた） | 期末の繰越 |

### 2.2 既存のサンプルの写しでの実行

`soysauce-jpy-2027-alloc` の写しに、JP は `carry` 2 週、US_W は `carry` 期限なし（ほかは行なし → `lose`）の表を置いて実行しました。いずれも試行のための仮置きで、業務の判断ではありません（付録 `soy/`）。

- 要求 100,501 lot：当週に充足 75,291、失った 20,603（後で出荷 0）、期末の繰越 4,607。照合は OK。
- 期末の繰越 4,607 は、調査で数えた Rest_US_West の期末の残 4,607 と同じです。

## 3. 止める理由

ありません。

## 4. テスト

- `tests/test_demand_fate_ledger.py`：16 passed（約 38 秒）。
- `python -m tools.quick_check --changed`：領域 allocation・public・smoke、933 passed・0 failed（310 秒）。新しい道具と `wom/demand_fate/` は、quick_check の対応表に規則が無いので smoke として選ばれた。
- `python -m tools.quick_check --area golden`：passed 19・failed 0・skipped 0（180 秒）。golden は変わっていない（`tests/golden/` に差分なし）。

## 5. 名前と扱いの選択（推奨どおりに実装。変えるなら言ってください）

| # | 迷った点 | 選択肢 | 推奨（実装） |
|---|---|---|---|
| C1 | 行き先未判定の要求が、判定の前に計画で届いたとき | (a) 「未判定のまま充足」（`fulfilled_undetermined`）として方針上の充足に入れる (b) 当週／繰越の充足に入れる (c) 未判定のまま残す | **(a)**。依頼書の 5 区分に 1 つ足すことになるが、照合式（充足 ＋ 繰越 ＋ 失った ＋ 未判定 ＝ 要求）を保ち、顧客の待つ方針とは別に記録できる |
| C2 | 数量の単位 | (a) 週の収支と区分は lot、台帳の `lost_demand_qty` は個数（lot × `cpu_size`）で、`lost_demand_lots` を併記 (b) すべて lot | **(a)**。設計書 §4 の「数量」を個数で読める。照合は lot で行う |
| C3 | `lose` の要求の「消えた週」 | (a) 要求週（その週の終わり） (b) 次の週 | **(a)**。§6.1 の「週内は充足が先、失効があと」に合わせた |
| C4 | 置き場所と呼び出し | (a) 単独の道具（`tools.demand_fate_ledger`）だけ (b) 案の実行（コックピット）・GUI にも組み込む | **(a)**。指定表が無いケースの出力を変えないことが確実で、段階 A の確かめに足りる。組み込みは、4P の施策の変更記録（次の依頼）と一緒に決める |
| C5 | 報告期間より前の要求 | (a) すべて行き先未判定（届いたものは「未判定のまま充足」） (b) 指定表どおりに分類する | **(a)**。設計書 §8 の past_due (a) のとおり |

列名（`policy_fulfilled`・`end_carried`・`lost_shipped_later_in_plan`・`undetermined_to_carried` など）は設計書の案に合わせました。`unmet` 系の名前は使っていません。

## 6. 申し送り

- **M1**：`plan_boundary_flag` は、要求週が報告期間の中で、かつ Backward の past_due（どのノードでも）に記録された要求に立てます。行き先は指定表どおりに分類します（ST:W01 は `carry` なら期末の繰越、`lose` なら失った）。
- **M2**：台帳と週の収支は参考数量です。売上・費用・Value Chain・PPC には入れていません。外部代理店の販路の実出荷は、消費者への販売として数えます（グループの売上は卸売のまま）。
- **M3**：末端が push・切り離し点・組立の下にある場合は、サンプルに実例が無く、試していません（調査報告 M7）。
- **M4**：`desire_reconcile`（§7 の 9）と判定の変更（§7 の 10）は、関数に渡す人工のデータだけで試しました。購入希望・実績・判定の履歴を読み込む機能はありません（依頼書 §4）。
- **M5**：分類は「計画の結果は変えない」ので、`lose`・期限切れの要求も計画の上では後で届き、売上に入ったままです。その量は `shipped_later_in_plan_qty` で見ます（設計書 §5.1）。計画を動かすのは次の段（Y1）です。
- **M6**：計画の実行のたびに、写しのモデルで計画をし直します（Value Chain の道具と同じ）。大きなモデルでは、その分の時間がかかります。
- **M7**：4P から作った需要の印（`plan_measure_log.csv`）は、次の依頼で決める範囲なので、何もしていません。

| 版 | 日付 | 内容 |
|---|---|---|
| v0.1 | 2026-12-10 | 初版 |
