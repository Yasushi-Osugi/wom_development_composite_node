---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepC2-promo-uplift-and-rebound
  role_from: implement         # Code君
  role_to: owner               # 大杉さん（と設計の Claude君）
  start_sha: 913c64a
  request: requests/RequestLetter_DemandPlanning_StepC2_PromoUplift_to_CodeKun.md（v0.1）
  acceptance: "依頼書 §3 の 1〜9（設計書 §6）"
  status: "実装済み。§3 の 9 項目すべて合格。設計側の手計算の値とすべて一致"
  stop_reasons: []
  open_items:
    - "名前と規則の選択 C2〜C5（§5）、申し送り M1〜M4（§6）"
  next: owner
---

# 報告：需要計画 段 C2 — 期間限定の販促 `promo_uplift` と、販促後の落ち込み `promo_rebound`

- 依頼書：`requests/RequestLetter_DemandPlanning_StepC2_PromoUplift_to_CodeKun.md`（v0.1）
- 設計：`requests/WOM_DemandPlanning_StepC2_PromoUplift_v0.1.md`（§3〜§7）
- 着手時の SHA：`913c64a`
- 付録：`docs/development/WOM_DemandPlanning_StepC2_appendix/`
- 依頼書のとおり、commit メッセージのファイルは作っていません。`git commit` もしていません

## 0. 一言で

- **2 種類を足しました**：段 B の道具に `promo_uplift`（期間の間 × m）と `promo_rebound`（販促の後の数週間 × (1 − r)）を足しました。
- **計算の順序**：定常 → 立ち上がり → 販促・落ち込み → 一度だけ丸める → `channel_shift`。
- **比較の道具の最小の変更**：トレースの `promo`・`rebound` を「量を出した行」として読むようにしました（`shift` が依存する移り先の行にも含める）。
- **確かめた例**：
  - 美容液 EC の販促は 4,056 → 4,062（+6 lot）。
  - 移動 ＋ 直営店の販促は 3,783 → 3,787（+4 lot）で、EC の減少の原因に直営店の販促の行が出ます。
  - どちらも設計側の手計算と一致しました。

## 1. 変えたもの・足したもの

| ファイル | 中身 |
|---|---|
| `tools/gen_demand_from_measure_log.py` | `promo_uplift`・`promo_rebound` の読み込みと検査（`end_week` は `promo_uplift` だけに許可、落ち込みと販促を `start_week` で結ぶ、期間の重なりの検査）、計算（§1.1）、トレースの `promo`・`rebound`、記録の `promo_rule`・`rebound_truncation`。`shift` の `b_rows` に、移り先の `promo`・`rebound` を含める |
| `tools/compare_measure_logs.py`（最小の変更） | 量を出した行として `promo`・`rebound` を読む（`shift` の `b_rows` からも）。トレースの `rebound_truncation` に期間外の週があれば、標準出力に注意を 1 行出す。出力の列・並びは段 C のまま |
| `tests/test_demand_step_c2.py`（新規） | 31 件（§2）。`tests/conftest.py` の領域の表に 1 行 |
| `tests/test_demand_measure_log.py` | 1 か所だけ：未知の種類の例を `promo_uplift` → `bundle_offer` に（§5 の C1） |

既存の `compare_scenarios`・`gen_demand_from_entry_plan`・`market_entry_plan.csv`・正式なサンプル・golden・Core は変えていません。

### 1.1 計算

製品 × 販路ごと・週ごとに、次の順で決めます。

1. (a) 有効な定常量を決める。
2. (b) 立ち上げ期間なら × 割合。
3. (c) 販促の期間（`start_week`〜`end_week`、両端を含む）なら × m。落ち込みの期間（販促の翌週から `param_1` 週）なら × (1 − r)。
4. (d) 一度だけ四捨五入（0.5 切り上げ）。
5. (e) `channel_shift`（段 C）。

- 立ち上がりと販促が重なる週は、掛け算になります。
- r は、販促がない場合のその週の基準需要（定常 × 立ち上がりの割合）に対する減少率です。
- 落ち込みは計画の最終週で切ります。
  - 落ち込みの週のトレースには `truncated`（切ったかどうか）を残します。
  - 記録の `rebound_truncation` に、落ち込みごとの期間内・期間外の週数を残します。

## 2. 受入の条件（依頼書 §3）

確かめた場所：`tests/test_demand_step_c2.py`（化粧品の写し・人工例）と、付録の実行（`make_example.py`）。すべて実機で確かめました。

| # | 試すこと | 結果 | 確認の方法 |
|---|---|---|---|
| 1 | 人工例：W09〜W20 が 0・3・3・5・5・14・14・14・7・7・9・9。順序の確認例（販促 W11〜W12・m ＝ 2）は W10〜W13 が 3・5・9・5 | 合格 | 実機：両方とも期待どおり |
| 2 | 後方互換：2 種類の行がない記録は段 B・段 C とバイトで同じ。段 B（36 件）・段 C（28 件）のテストが通る。化粧品の 16 行が正式サンプルを再現 | 合格（段 B のテストを 1 件書き換えた） | 実機：16 行の記録の出力は正式サンプルとバイトで一致。トレースにも `promo`・`rebound`・`promo_rule` は入らない。段 C の 28 件はそのまま通った。段 B の 36 件は、1 件（未知の種類の例に `promo_uplift` を使っていた）を書き換えた後に通った（§5 の C1） |
| 3 | 化粧品：美容液 EC に販促 W20〜W23・m 1.5、落ち込み 2 週・r 0.2 → EC は W20〜W23 が 5、W24・W25 が 2、ほかは不変、4,056 → 4,062 | 合格 | 実機：変わったのは美容液 EC の W20〜W25 の 6 週だけ |
| 4 | `channel_shift`（美容液 EC → 直営店、f 0.5）＋直営店の販促 W30〜W33・m 1.5 → 直営店 6、T 3、EC 0（販促なしは 4・T 2・EC 1）、3,783 → 3,787 | 合格（設計側の手計算と一致） | 実機：W30〜W33 の各週で一致。EC のトレースの `shift` の T は 3、`b_rows` に直営店の販促の行 |
| 5 | §2 の止める条件のそれぞれが理由付きで止まる | 合格 | 実機：23 の場合（§2.1） |
| 6 | トレースで、各週の量が販促・落ち込みの行までたどれる。切った落ち込みが残る | 合格 | 実機：販促の週に `promo`（`measure_id`・版・行番号・係数 1.5）、落ち込みの週に `rebound`（係数 0.8・`truncated`）。最終週で切った落ち込みは、`truncated` が真で、`rebound_truncation` に期間内 2・期間外 1 |
| 7 | 比較の道具：販促なしと #3 → 2 行が `added`（`affects_quantity` 1）、原因は W20〜W25 の 6 週だけ、その 2 行。`basis_note` だけの変更は原因にならない。#4 の組み合わせで W30〜W33 の EC の差の原因に直営店の販促の行 | 合格 | 実機：`measure_log_diff.csv` は販促・落ち込みの 2 行が `added`、ほかの 16 行が `same`。原因は W20〜W23 が販促 `P01`、W24・W25 が落ち込み `P01R`。販促の行の `basis_note` だけを変えると需要の差 0（`affects_quantity` 0）。#4 では EC の W30〜W33（各 −1）と直営店の W30〜W33（各 +2）の原因が、どちらも直営店の販促 `P02` |
| 8 | 最小の変更以外、既存の道具・サンプル・golden・Core は不変。`--changed`・`--area golden`・実在名の検査が通る | 合格 | §4 |
| 9 | 期間外の落ち込み：すべて期間外・一部だけ期間外の記録が止まらずに生成され、トレースに期間外の週数、比較の道具が注意を出す | 合格 | 実機（人工例、期間 W08〜W20）：販促 W19〜W20 ＋ 落ち込み W21 から 2 週（すべて期間外）、販促 W17〜W18 ＋ 落ち込み W19 から 3 週（期間内 2・期間外 1）の両方で生成され、比較の道具が「注意：販促後の落ち込みの一部（またはすべて）が計画の期間外です…」を出した。化粧品でも、販促 2029-W51〜W52 ＋ 落ち込み 2030-W01 から 2 週の例で同じ（付録 `cmp_A_B_last/`） |

### 2.1 止める条件（テストで確かめたもの）

- **`promo_uplift`**：
  - 週：`end_week` が空・不正・`start_week` より前・計画の期間の外、`start_week` が販売開始より前。
  - 値：m が数値でない・1 未満、`param_2` に値がある。
  - そのほか：同じ製品 × 販路に `channel_launch` が無い、`p_type` の違い、`evidence_class` が空。
- **重なり**：販促と販促の期間の重なり、落ち込みとほかの販促の期間の重なり。
- **`promo_rebound`**：
  - 週：`end_week` が空でない。
  - 結び付き：対応する販促が無い（翌週が合わない場合、販促そのものが無い場合）、同じ販促に落ち込みが 2 つ。
  - 値：週数が 0・整数でない、r が 0・1 超。
  - そのほか：`p_type` の違い。
- **ほかの種類の `end_week`**：`steady_level` などに `end_week` を書いた記録は、これまでどおり止まります（「end_week を書けるのは promo_uplift だけ」）。

## 3. 止める理由

ありません。

## 4. テスト

- `tests/test_demand_step_c2.py`：31 passed（約 3 秒）。`tests/test_demand_step_c.py`：28 passed（約 58 秒。2 案を計画する 1 件を含む）。`tests/test_demand_measure_log.py`：36 passed（1 件を書き換えた後）。
- `python -m tools.quick_check --changed`：領域 allocation・public・smoke、1,028 passed・0 failed（301 秒）。
- `python -m tools.quick_check --area golden`：19 passed・0 failed（153 秒）。golden は変わっていません。
- 実在名の検査（`public` に含まれる）：通りました（付録の CSV を含む）。

## 5. 名前と規則の選択（推奨どおりに実装。変えるなら言ってください）

| # | 迷った点 | 選択肢 | 推奨（実装） |
|---|---|---|---|
| C1 | 段 B のテスト `test_stop_conditions_measures` の 1 件が、「未知の種類」の例に `promo_uplift` を使っていた（段 C2 で知っている種類になったので、止まる理由が変わる） | (a) 例を、まだ未知の種類（`bundle_offer`）に書き換える (b) 書き換えない（そのテストは落ちる） | **(a)**。テストの意図（未知の種類は止まる）は変わらない。依頼書の「そのまま通る」から外れるので、ここに書いた。**大杉さんが (a) を了承（2026-12-11）** |
| C2 | 重なりの検査の範囲 | (a) 販促どうし、販促と落ち込み、落ち込みどうし（別の販促のもの）のすべて (b) 依頼書の文の 2 つ（販促どうし、落ち込みとほかの販促）だけ | **(a)**。設計書の「販促の期間（と、その落ち込みの期間）が重なる」に合わせた。自動で掛け合わせない |
| C3 | トレースに `promo`・`rebound` を置く週 | (a) 効いた週だけ（効かない週には鍵自体を置かない） (b) すべての週に null で置く | **(a)**。販促の行が無い記録のトレースを、段 B・段 C と同じ形のまま保つため |
| C4 | 期間外の落ち込みの注意の出し方 | (a) 比較の道具の画面の出力（CLI）に 1 行。`compare()` は `notices` として返す (b) 出力の CSV に列を足す | **(a)**。出力の列・並びを段 C のまま保つ（依頼書 §4） |
| C5 | すべて期間外の落ち込みの行 | (a) 記録の違いとしては `added`（`affects_quantity` ＝ 1）と出すが、期間内の需要の差が無いので、原因の行には現れない (b) 期間内に効かない行は `affects_quantity` ＝ 0 にする | **(a)**。行の値は計算に影響する種類なので 1 のまま。期間内に効かないことは、注意の行と `rebound_truncation` で見る |

## 6. 申し送り

- **M1**：倍率 m・落ち込み r は仮定（`assumption`）です。事例集の観測値は使っていません。
- **M2**：落ち込みの `start_week` は、計画の期間の外の週（例 2030-W01）でも受け付けます（販促が最終週に終わる場合のため）。販促の `start_week`・`end_week` は期間の中でなければ止めます。
- **M3**：期間外に落ち込みが出る記録では、期間内の純増が大きく見えます。付録の `cmp_A_B_last/` では、販促 2 週の +4 lot が、落ち込みを引かれないまま残ります。
- **M4**：販促費・値引き・採算は、扱っていません（依頼書 §4）。需要の量だけです。

## 7. 付録（`docs/development/WOM_DemandPlanning_StepC2_appendix/`）

| フォルダ | 中身 |
|---|---|
| `cmp_A_B_promo/` | 化粧品（販促なし）と、美容液 EC の販促・落ち込みの比較（`measure_log_diff.csv`・`demand_attribution.csv`）と、案 B の記録 |
| `cmp_S_S_promo/` | 移動あり（美容液 EC → 直営店）と、それに直営店の販促を足した比較と、案 B の記録 |
| `cmp_A_B_last/` | 落ち込みがすべて期間外になる例の比較、案 B の記録、`rebound_truncation.json` |
| `make_example.py` | 上の出力を作るスクリプト（出力は `output/demand_stepC2/`） |

| 版 | 日付 | 内容 |
|---|---|---|
| v0.1 | 2026-12-11 | 初版 |
