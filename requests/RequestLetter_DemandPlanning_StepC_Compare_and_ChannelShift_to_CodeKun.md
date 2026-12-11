---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepC-compare-measure-logs-and-channel-shift
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "この依頼書の commit 以降の HEAD（着手時の SHA を記録）"
  acceptance:
    ref: "この依頼書 §4（設計書 §6 の 1〜11）"
  status: "試行可能"
  stop_reasons: []
  next: implement
---

# Request Letter：需要計画 段 C — 施策を変えたときの差を施策の行までたどる比較の道具と、`channel_shift`

- 宛先：Code君／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-11）／版：v0.1
- 設計：`requests/WOM_DemandPlanning_StepC_Compare_and_ChannelShift_v0.1.md`（§3 出力の表、§4 設例、§5 `channel_shift`、§6 受入、§7 決定）。前段：`requests/WOM_DemandPlanning_StepB_MeasureLog_to_WeeklyDemand_v0.1.md`、`docs/development/WOM_DemandPlanning_StepB_Report.md`
- 範囲：**(1) 新しい比較の道具 `tools/compare_measure_logs.py`（案）を足す。(2) 段 B の道具 `tools/gen_demand_from_measure_log.py` に、施策の種類 `channel_shift` を足す**（これは段 B で作った新しい道具なので、変えてよい）。**既存の `tools/compare_scenarios.py`・`tools/gen_demand_from_entry_plan.py`・`market_entry_plan.csv`・正式なサンプル・golden・Core は変えない**
- 守ること：**コミットメッセージのファイル（`commit_msgNNN.txt`）は作らない。** 設計担当が用意する

## 一言で

**2 つの施策の記録（案 A・案 B）の違いと、需要の差の原因（どの施策の行の違いか）を表に出す。あわせて、チャネル間の移動 `channel_shift` を需要の生成に足す。**

## 1. `channel_shift`（設計書 §5。`gen_demand_from_measure_log` に足す）

| 列 | 値 |
|---|---|
| `p_type`・`measure_kind` | `place`・`channel_shift` |
| `sku_id` | 対象の製品（移り元と移り先は同じ製品） |
| `region` | **移り先 B**（新しい販路） |
| `param_1` | 移る割合 f（0 以上 1 以下） |
| `param_2` | **移り元 A の販路**（`region`。計画の木にあること） |
| `start_week`・`end_week` | 空欄のみ（B の `channel_launch` の開始週から効く） |
| `evidence_class` | 必須（通常は `assumption`） |

**式**（週ごと。段 B で作った整数の量を基準にし、**整数の移動量 T を A と B の両方で共通に使う**）：

```text
A0 ＝ 移り元の段 B の量（lot）、B0 ＝ 移り先の段 B の量（lot）
T  ＝ 四捨五入（0.5 切り上げ）( f × B0 )        … 整数
A の量 ＝ A0 − T                                … T が A0 を超えたら、止める（0 に切り上げて通さない）
B の量 ＝ B0（移動で変えない）。内訳：移動分 T ＋ 新規分（B0 − T）
```

- **数量の保存**：A の減少 ＝ T。トレースに、丸め前の f × B0・T・丸めの差（T − f × B0）・A0・B0・新規分を残す。
- **止める条件（数量）を足す**：T が A0 を超える週（理由に鍵・週・A0・T）。同じ移り元から複数の移り先へ移すとき、**移り元ごと**の T の合計が A0 を超える。同じ移り先へ複数の移り元から移すとき、**移り先ごと**の T の合計が B0 を超える。

- **止める条件（記録）を足す**：移り先が `channel_launch` を持たない、移り元＝移り先、移り元と移り先の製品が違う（同じ `sku_id` の行でしか書けない）、f が 0〜1 の外・数値でない、移り元の販路が計画の木に無い、**1 つの販路が移り元と移り先の両方になる（連鎖）**、同じ（製品・移り先・移り元）の `channel_shift` が複数、`start_week`・`end_week` が空でない。f が 0 の行は、許可する（効果なし）。
- **段 B の結果は変えない**：`channel_shift` の行がない記録は、段 B と**バイトで同じ**出力になる。
- トレース（`demand_measure_trace.json`）に、`shift` を足す：A の量に効いた `channel_shift` の `measure_id`・`version`・入力の行番号と、**その量が依存した B の施策の行**（B の `launch`・`steady`・`ramp`）。B の行が変わると A の量も変わるため、原因をたどるのに要る。

## 2. 新しい比較の道具 `tools/compare_measure_logs.py`

```text
python -m tools.compare_measure_logs --log-a <表A> --log-b <表B> --trace-a <トレースA> --trace-b <トレースB> --out <フォルダ>
```

- **CSV と JSON を読んで書くだけ**（WOM のエンジンを import しない。既存の `compare_scenarios` と同じ）。
- 出力（設計書 §3）：
  - `measure_log_diff.csv`：施策の行（`measure_id`）ごとに、`change`（`added`／`removed`／`changed`／`same`）、`affects_quantity`（計算に影響する変更なら 1、**説明（`basis_note`）・根拠（`evidence_class`）・版だけの変更なら 0**。これらの変更も出す）、違う列と両案の値、両案の版。値の違う列が複数なら、列ごとに 1 行。計算に影響する列は、`start_week`・`end_week`・`param_1`・`param_2`・`sku_id`・`region`・`measure_kind`・`p_type`。
  - `demand_attribution.csv`：需要（lot）が両案で違う鍵 × 週ごとに、`qty_a`・`qty_b`・`diff`、`rows_a`・`rows_b`（その週の量を出した施策の行。トレースの `launch`・`steady`・`ramp`・`shift`）、`cause_rows`（`measure_log_diff.csv` の `changed`／`added`／`removed` のうち、その週の量に効いた行）、`cause_note`（一言。例：「開始週 2027-W14 → 2027-W27 により、この週は 0」）。
- **「効いた行」の決め方**：その週の `rows_a` または `rows_b` に現れ、かつ **`affects_quantity` ＝ 1 の変更がある行**（行の追加・削除を含む）。`shift` が `rows_a`/`rows_b` に含む移り先 B の行も数える。**説明・根拠・版だけの変更（`affects_quantity` ＝ 0）は、原因にしない。** `cause_rows` は、採用したモデルの中の計算上の依存関係であり、実際の顧客行動の因果効果を示すものではない。
- **止める条件**：需要が違う週に、原因の行が 1 つも特定できないとき（記録に違いがないのに需要が違う）。理由（鍵・週・両案の量）を出して止める。ほかに、列の不足、表とトレースの食い違い（トレースの入力の sha256 と表が合わない）、ファイルが無い。終了コードは 2。
- **出力の並び**：`measure_log_diff.csv` は `measure_id`・列の順、`demand_attribution.csv` は製品・販路・週の昇順。改行は LF。

## 3. やらないこと

- `promo_uplift`（期間限定の販促）、`end_week` を使う施策、反動（落ち込み）、`price`・`product` の施策（段 C の範囲外）。
- 既存の `compare_scenarios` の変更・呼び出し・出力の置き換え（両方の出力を鍵 × 週で並べて読むだけ）。
- コックピット・GUI への組み込み（段 D）。実績の取り込み、f の推定。

## 4. 受入の条件（設計書 §6。1〜11）

試す場所：テスト。化粧品の写し（`data/sample/cosmetics-sg-th-2027-2029` の写し。元は変えない）と、段 B の化粧品の記録（16 行。付録 `docs/development/WOM_DemandPlanning_StepB_appendix/plan_measure_log_cosmetics_example.csv` と同じもの）を使う。

| # | 試すこと |
|---|---|
| 1 | **設例**：案 A ＝ 化粧品の記録。案 B ＝ 直営店 `SG_Store` の `channel_launch`・`launch_ramp`（美容液・クリームの 4 行）の `start_week` だけを `2027-W27` にしたもの。需要の差が、美容液（W14〜W26：−2、W27〜W39：−2、W40 以降：0）・クリーム（W14〜W26：−2、W27〜W39：−1、W40 以降：0）になり、合計が **−91 lot**（美容液 −52、クリーム −39。4,056 → 3,965）。EC・代理店・タイの需要は変わらない |
| 2 | `demand_attribution.csv` の全行に原因の行がある。**意図的に、記録を変えずに需要だけを書き換えたトレース**を渡すと、止まって理由を出す |
| 3 | `measure_log_diff.csv` が、直営店の 4 行（`channel_launch`・`launch_ramp` × 2 製品）の `start_week`（`2027-W14` → `2027-W27`）だけを `changed`、ほかの 12 行を `same` とする |
| 4 | **`channel_shift` の期待値**：美容液、f ＝ 0.5、移り元 EC → 移り先 直営店。案 A（開店 W14）の EC は、W14〜W26 が 2、W27 以降が 1（W01〜W13 は立ち上がりで 2。直営店の量は変わらない）。案 B（開店 W27）の EC は、W14〜W26 が 3、W27〜W39 が 2、W40 以降が 1。直営店の量は、`channel_shift` の有無で変わらない |
| 5 | f ＝ 0 の `channel_shift` の行があっても、需要が `channel_shift` なしと同じになる（`channel_shift` の行がない記録は、段 B と**バイトで同じ**出力） |
| 6 | §1 の止める条件のそれぞれが、理由付きで止まる（1 条件につき 1 テスト以上）。連鎖（EC → 直営店、直営店 → 代理店）を含む |
| 7 | 既存の `compare_scenarios` の出力 `demand_diff.csv`（案 A・案 B を、同じ前提で計画して作る）と、`demand_attribution.csv` の需要の差が、鍵 × 週で一致する。**一度は、`diff_weeks.csv` の「差の出た最初の週」から、`demand_attribution.csv` の原因の行へ戻れること**を、実機で示す |
| 8 | 既存の道具・正式なサンプル・golden・Core を変えていない。`quick_check --changed` と `--area golden` が通る。実在名の検査（`tests/test_no_real_names.py`）が通る |
| 9 | **数量の保存**：A0 ＝ 1・B0 ＝ 4・f ＝ 0.5（T ＝ 2）で止まり、理由が出る。A の減少 ＝ T で、トレースに f × B0・T・丸めの差が残る。移り元ごと・移り先ごとの合計の検査も止まる |
| 10 | **説明・根拠・版だけの変更**：`basis_note` だけを変えた 2 つの記録で、需要が変わらず、`measure_log_diff.csv` に `affects_quantity` ＝ 0 の行として出る。`basis_note` だけを変えて、トレースの数量を書き換えたものは、原因なしとして止まる |
| 11 | **移動なしと移動ありを分けて報告する**：移動なし（#1）は 4,056 → 3,965（−91 lot）。移動あり（美容液だけ EC → 直営店・f ＝ 0.5）は、W14 開店 3,783 → W27 開店 3,718（−65 lot）になる（設計側が算術で検算済み）。直営店を遅らせると EC に需要が残るため、減少が小さくなる。これは需要仮説の計算結果で、納品・利益は別に確かめる |

- **#4 の EC の値は、設計側の手計算**である。段 B の EC の量（W14 以降は 3）から、移動量 T ＝ 四捨五入（f × 直営店の量）（W14〜W26 は T ＝ 1、W27 以降は T ＝ 2）を引いた結果（案 A：3 − 1 ＝ 2、3 − 2 ＝ 1。案 B：W27〜W39 は直営店 2 なので T ＝ 1 で 2、W40 以降は T ＝ 2 で 1）。一致しなければ、**式の読み方を確かめて**、不一致の週とその値を報告に書く（黙って合わせない）。
- 手計算の期待値で、`promo` の事例の型（C 型）は使わない。f の値は仮定である。

## 5. 報告

`docs/development/WOM_DemandPlanning_StepC_Report.md` に、「止める理由」と「申し送り」を分けて書く。§4 の 11 項目ごとに、結果（合格／不合格）と、確認の方法（実機／コードを読んだだけ）を表にする。付録に、設例の `measure_log_diff.csv`・`demand_attribution.csv`（全行が大きければ抜粋）を載せる。名前や列の選択に迷った点は、一言で言い表した選択肢と推奨を添えて、大杉さんに戻す。
