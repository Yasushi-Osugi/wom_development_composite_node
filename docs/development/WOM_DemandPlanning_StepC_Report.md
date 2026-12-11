---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepC-compare-measure-logs-and-channel-shift
  role_from: implement         # Code君
  role_to: owner               # 大杉さん（と設計の Claude君）
  start_sha: b5f01e1
  request: requests/RequestLetter_DemandPlanning_StepC_Compare_and_ChannelShift_to_CodeKun.md（v0.1）
  acceptance: "依頼書 §4 の 1〜11（設計書 §6）"
  status: "実装済み。§4 の 11 項目すべて合格。#4 の手計算の値とも一致（不一致の週なし）"
  stop_reasons: []
  open_items:
    - "名前と規則の選択 C1〜C5（§5）。どれも推奨どおりに実装してある"
    - "申し送り M1〜M5（§6）"
  next: owner
---

# 報告：需要計画 段 C — 施策を変えたときの差を施策の行までたどる比較の道具と、`channel_shift`

- 依頼書：`requests/RequestLetter_DemandPlanning_StepC_Compare_and_ChannelShift_to_CodeKun.md`（v0.1）
- 設計：`requests/WOM_DemandPlanning_StepC_Compare_and_ChannelShift_v0.1.md`（§3〜§7）
- 着手時の SHA：`b5f01e1`
- 付録：`docs/development/WOM_DemandPlanning_StepC_appendix/`（設例と移動ありの例の `measure_log_diff.csv`・`demand_attribution.csv`、案 B の記録、`compare_scenarios` の `demand_diff`（差のある行）・`diff_weeks`、例を作るスクリプト）
- 依頼書のとおり、commit メッセージのファイルは作っていません

## 0. 一言で

- **比較の道具を足しました**：2 つの施策の記録（案 A・案 B）の違い（`measure_log_diff.csv`）と、需要の差の原因の施策の行（`demand_attribution.csv`）を出す `tools/compare_measure_logs.py`。
- **段 B の道具に `channel_shift` を足しました**：週ごとの整数の移動量 T を、移り元と移り先で共通に使います。
- **設例**：直営店の開店週を W14 → W27 にすると、需要は 4,056 → 3,965（−91 lot）。差のある 52 の鍵 × 週のすべてに、原因の行（直営店の 4 行の `start_week`）が付きました。
- **既存の道具との突き合わせ**：同じ 2 案を化粧品の写しで計画して作った `compare_scenarios` の `demand_diff.csv` と、鍵 × 週で一致しました。

## 1. 変えたもの・足したもの

| ファイル | 中身 |
|---|---|
| `tools/gen_demand_from_measure_log.py`（段 B の道具） | `channel_shift` を追加（読み込みの検査、週ごとの移動量の計算と数量の検査、トレースの `shift`・`shift_in`）。`channel_shift` の行が無い記録の出力は、段 B と同じ（バイトで） |
| `tools/compare_measure_logs.py`（新規） | 記録の違いと需要の差の帰属。CSV と JSON を読んで書くだけ（WOM のエンジンを import しない） |
| `tests/test_demand_step_c.py`（新規） | 28 件（§2）。`tests/conftest.py` の領域の表に 1 行（`allocation`）と、遅いテストの一覧に 1 行（2 案を計画する #7） |

既存の `tools/compare_scenarios.py`・`tools/gen_demand_from_entry_plan.py`・`market_entry_plan.csv`・正式なサンプル・golden・Core は変えていません。

### 1.1 `channel_shift` の計算

- 記録の書き方：`region` ＝ 移り先 B、`param_1` ＝ 移る割合 f（0〜1）、`param_2` ＝ 移り元 A の販路（同じ製品）。`start_week`・`end_week` は空欄。
- 週ごとに、段 B の量 A0（移り元）・B0（移り先）を基準にします。
  - T ＝ 四捨五入（0.5 切り上げ）(f × B0)
  - A ＝ A0 − T
  - B ＝ B0（内訳：移動分 T ＋ 新規分 B0 − T）
- 次の週があれば止めます：T（移り元からの合計）が A0 を超える週、移り先への T の合計が B0 を超える週。
- **トレースに残すもの**：
  - 移り元の各週の `shift`：施策の行、移り先、f、丸め前の f × B0、T、丸めの差（T − f × B0）、A0、B0、新規分と、その週に**移り先の量を出した施策の行**（`b_rows`：移り先の `launch`・`steady`・`ramp`）。
  - 移り先の各週の `shift_in`：移り元、T、新規分。

### 1.2 比較の道具の出力

| ファイル | 中身 |
|---|---|
| `measure_log_diff.csv` | `measure_id` ごとに `change`（`added`／`removed`／`changed`／`same`）、`affects_quantity`、違う列と両案の値、両案の版。違う列ごとに 1 行。計算に影響する列（`start_week`・`end_week`・`param_1`・`param_2`・`sku_id`・`region`・`measure_kind`・`p_type`）の変更と、行の追加・削除が `affects_quantity` ＝ 1。`basis_note`・`evidence_class`・`version` だけの変更は 0 |
| `demand_attribution.csv` | 需要が違う鍵 × 週ごとに `qty_a`・`qty_b`・`diff`（b − a）、`rows_a`・`rows_b`（その週の量を出した行。`shift` とその `b_rows` を含む）、`cause_rows`（`rows_a`・`rows_b` に現れ、`affects_quantity` ＝ 1 の変更がある行）、`cause_note` |

- 原因の行が 1 つも特定できない週があれば、止めます（終了コード 2、何も書かない）。
- そのほかに止める場合：ファイルが無い、列の不足、表とトレースの食い違い（トレースの `measure_log_sha256` が表と違う）、両案の期間が違う。
- `cause_rows` は、採用したモデルの中の計算上の依存関係です。顧客行動の因果効果を示すものではありません。

## 2. 受入の条件（依頼書 §4）

確かめた場所：`tests/test_demand_step_c.py`（化粧品の写し、段 B の化粧品の記録 16 行）と、付録の実行（`make_example.py`）。

| # | 試すこと | 結果 | 確認の方法 |
|---|---|---|---|
| 1 | 設例（直営店 4 行の `start_week` を W27 に）：美容液 W14〜W26 −2・W27〜W39 −2・W40 以降 0、クリーム −2・−1・0、合計 −91（美容液 −52・クリーム −39、4,056 → 3,965）、ほかの販路は不変 | 合格 | 実機：差のある鍵は直営店の 2 つだけ。週ごとの差・製品ごとの合計・総合計が期待どおり |
| 2 | 全行に原因の行。記録を変えずに需要だけを書き換えたトレースは止まる | 合格 | 実機：52 行すべてに `cause_rows`（例：美容液の W20 は `M01_LAUNCH;M01_RAMP`、「start_week 2027-W14 → 2027-W27 により、この週は 2 → 0」）。同じ表で、案 B のトレースの EC の 1 週の量を +1 したものは、鍵・週・両案の量を出して止まり、何も書かない |
| 3 | `measure_log_diff.csv`：直営店の 4 行の `start_week` だけが `changed`、ほかの 12 行が `same` | 合格 | 実機：`changed` は 4 行（`M01_LAUNCH`・`M01_RAMP`・`M04_LAUNCH`・`M04_RAMP`、列は `start_week`、2027-W14 → 2027-W27、`affects_quantity` ＝ 1）、`same` は 12 行 |
| 4 | `channel_shift`（美容液、f ＝ 0.5、EC → 直営店）の EC の値。直営店の量は変わらない | 合格（手計算と一致） | 実機：案 A の EC は W01〜W13 が 2、W14〜W26 が 2、W27 以降が 1。案 B の EC は W14〜W26 が 3、W27〜W39 が 2、W40 以降が 1。直営店の量は移動の有無で同じ。変わるのは美容液の EC だけ |
| 5 | f ＝ 0 の行があっても `channel_shift` なしと同じ。`channel_shift` の行がない記録は段 B とバイトで同じ | 合格 | 実機：f ＝ 0 の行を足した記録・足さない記録・正式サンプルの `demand_forecast.csv` の 3 つがバイトで一致。段 B のテスト 36 件も変更後に全部通った |
| 6 | §1 の止める条件のそれぞれが理由付きで止まる（連鎖を含む） | 合格 | 実機：移り先に `channel_launch` が無い、移り元に `channel_launch` が無い（C2）、移り元＝移り先、別の製品の販路（`COS_Cream:SG_EC`）、計画の木に無い販路、f が 1 超・負・数値でない・空欄、移り元の空欄、連鎖（EC → 直営店、直営店 → 代理店）、同じ（製品・移り先・移り元）の重複、`start_week`・`end_week` が空でない、`evidence_class` が空 |
| 7 | 既存の `compare_scenarios` の `demand_diff.csv` と鍵 × 週で一致。`diff_weeks.csv` の最初の週から原因の行へ戻れる | 合格 | 実機：コックピットの作業で 2 案（需要 A・B）を計画し、`compare_cases` で比べた。`demand_diff.csv` の差のある 52 行と `demand_attribution.csv` の 52 行が、鍵・週・差ですべて一致（合計 −91）。`diff_weeks.csv` の「supply_by_request_week の最初の週」は 2027-W14。`demand_attribution.csv` の同じ週の 2 行の原因は、直営店の `channel_launch`・`launch_ramp`（付録 `compare_scenarios/`） |
| 8 | 既存の道具・サンプル・golden・Core は不変。`--changed`・`--area golden`・実在名の検査が通る | 合格 | §4 |
| 9 | 数量の保存：A0 ＝ 1・B0 ＝ 4・f ＝ 0.5（T ＝ 2）で止まる。A の減少 ＝ T、トレースに f × B0・T・丸めの差。移り元ごと・移り先ごとの合計の検査も止まる | 合格 | 実機：A0 ＝ 1 で「T ＝ 2 が A0 ＝ 1 を超えます」で止まる。A0 ＝ 3・B0 ＝ 4・f ＝ 0.5 で A ＝ 1・B ＝ 4（減少 2 ＝ T）。f ＝ 0.3 のトレースは f × B0 ＝ 1.2・T ＝ 1・丸めの差 −0.2・新規分 3。1 つの移り元から 2 つの移り先へ（T の合計 4 ＞ A0 3）、2 つの移り元から 1 つの移り先へ（T の合計 4 ＞ B0 3）も止まる |
| 10 | 説明・根拠・版だけの変更は需要が変わらず `affects_quantity` ＝ 0。その記録でトレースの量を書き換えたものは止まる | 合格 | 実機：`basis_note` と `evidence_class` だけを変えた 2 つの記録で、需要の差 0、`demand_attribution.csv` は 0 行、`measure_log_diff.csv` に 2 行（`affects_quantity` ＝ 0）。案 B のトレースの直営店の 1 週の量を +2 したものは、原因なしで止まる |
| 11 | 移動なし 4,056 → 3,965（−91）、移動あり（美容液 EC → 直営店・f ＝ 0.5）3,783 → 3,718（−65） | 合格 | 実機：両方とも設計側の算術と一致。移動ありの EC の差の 26 行は、原因が直営店の行（移動の行 `S01` は `rows_a`・`rows_b` にあるが、両案で同じなので原因ではない） |

## 3. 止める理由

ありません。

## 4. テスト

- `tests/test_demand_step_c.py`：28 passed（約 90 秒。#7 で 2 案を計画する）。`tests/test_demand_measure_log.py`（段 B）：36 passed（変更後）。
- `python -m tools.quick_check --changed`：領域 allocation・public・smoke、996 passed・**1 failed**（437 秒）。
  - 落ちたのは `tests/test_merit_order_plot.py::test_plot_parallel_coordinates` で、`_tkinter.TclError: Can't find a usable init.tcl` でした（グラフの描画で Tcl を読み込めなかった）。
  - 今回の変更とは関係のないファイルで、同じファイルを単独で回し直すと 10 passed でした。
- `python -m tools.quick_check --area golden`：19 passed・0 failed（240 秒）。golden は変わっていません。
- 実在名の検査（`public` に含まれる）：通りました（付録の CSV を含む）。

## 5. 名前と規則の選択（推奨どおりに実装。変えるなら言ってください）

| # | 迷った点 | 選択肢 | 推奨（実装） |
|---|---|---|---|
| C1 | 移り元の書き方（`param_2`） | (a) 販路の名前だけ（製品は行の `sku_id`）。別の製品を書こうとした値（`COS_Cream:SG_EC` など）は、その製品の販路に無いので止める (b) `製品:販路` の形 | **(a)**。依頼書の「同じ `sku_id` の行でしか書けない」をそのまま表す |
| C2 | 依頼書の一覧に無い止める条件 | (a) 足す：移り元に `channel_launch` が無い (b) 足さない（A0 ＝ 0 として、量の検査で止まる） | **(a)**。理由がはっきりした文で出る |
| C3 | トレースの `shift` を置く週 | (a) 移り元のすべての週（T ＝ 0 の週も） (b) T ＞ 0 の週だけ | **(a)**。移り先の開店週が変わったとき、T が 0 になった週でも、移り先の行が原因としてたどれる（案 B の EC の W14〜W26 は、案 A の `b_rows` から原因が見つかる） |
| C4 | `cause_rows` の書き方 | (a) `measure_id` だけ（`rows_a`・`rows_b` は `measure_id@version`） (b) すべて `measure_id@version` | **(a)**。原因は `measure_log_diff.csv` の行（`measure_id` 単位）に対応させ、版は `rows_*` と `measure_log_diff.csv` で見る |
| C5 | 1 つの記録の中の同じ `measure_id` | (a) 比較の道具でも止める（段 B と同じ「1 施策 1 版 1 行」） (b) 版ごとに別の行として比べる | **(a)** |

## 6. 申し送り

- **M1（差の出る週）**：設例を計画した結果では、試算利益の差は **2027-W09** から出ます（`diff_weeks.csv` の `profit_r2_by_week` の最初の週）。需要の差（2027-W14 から）より前です。
  - 直営店向けの生産・出荷が、リードタイムの分だけ前の週に動くためです。
  - `demand_attribution.csv` は需要の差だけを扱うので、W09〜W13 の金額・在庫の差は、需要の差（W14〜）の結果として、`compare_scenarios` の側（代表の lot・在庫・工場の週）で読む必要があります。
- **M2**：`channel_shift` は、移り先の量が段 B の量（移動で変えない）であることを前提にしています。移り先の量そのものを移動で決める型（移り元の量の一部が移り先になる）は、段 C の範囲外です。
- **M3**：f の値（0.5 など）は仮定です。感度は、f だけを変えた 2 つの記録を比較の道具に渡して見られます（`param_1` の変更が `affects_quantity` ＝ 1 として出る）。
- **M4**：比較の道具は、2 つの記録から作ったトレースを読むだけで、計画はしません。計画の結果（納品・在庫・利益）の比較は、既存の `compare_scenarios` を使います（付録の例のとおり、コックピットの作業で 2 案を回す）。
- **M5**：コックピット・GUI への組み込みはしていません（段 D）。

## 7. 付録（`docs/development/WOM_DemandPlanning_StepC_appendix/`）

| ファイル | 中身 |
|---|---|
| `store/measure_log_diff.csv`・`store/demand_attribution.csv`・`store/plan_measure_log_B.csv` | 設例（移動なし）の比較の全行（差のある 52 行）と、案 B の記録 |
| `store_shift/measure_log_diff.csv`・`store_shift/demand_attribution.csv`・`store_shift/plan_measure_log_A_shift.csv` | 移動あり（美容液 EC → 直営店、f ＝ 0.5）の比較（差のある 78 行）と、案 A の記録 |
| `compare_scenarios/demand_diff_nonzero.csv`・`compare_scenarios/diff_weeks.csv` | 同じ 2 案を計画して `compare_scenarios` で比べた結果（需要の差のある 52 行、差の出た週） |
| `make_example.py` | 上の出力を作るスクリプト（出力は `output/demand_stepC/`） |

| 版 | 日付 | 内容 |
|---|---|---|
| v0.1 | 2026-12-11 | 初版 |
