---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepB-measure-log-to-weekly-demand
  role_from: implement         # Code君
  role_to: owner               # 大杉さん（と設計の Claude君）
  start_sha: a90252b
  request: requests/RequestLetter_DemandPlanning_StepB_MeasureLog_to_CodeKun.md（v0.1）
  acceptance: "依頼書 §5 の 1〜6（設計書 §6）"
  status: "実装済み。§5 の 6 項目すべて合格。化粧品の需要を施策の記録だけから 1 行も違わず再現した"
  stop_reasons: []
  open_items:
    - "名前と規則の選択 C1〜C4（§5）。どれも推奨どおりに実装してある"
    - "申し送り M1〜M4（§6）"
  next: owner
---

# 報告：需要計画 段 B — 施策の変更記録から、週次の需要（`demand_forecast.csv`）を作る

- 依頼書：`requests/RequestLetter_DemandPlanning_StepB_MeasureLog_to_CodeKun.md`（v0.1）
- 設計：`requests/WOM_DemandPlanning_StepB_MeasureLog_to_WeeklyDemand_v0.1.md`（§2〜§7）
- 着手時の SHA：`a90252b`
- 付録：`docs/development/WOM_DemandPlanning_StepB_appendix/`（化粧品の施策の記録の例と、記録（トレース）の抜粋）
- 依頼書のとおり、commit メッセージのファイルは作っていません

## 0. 一言で

施策の記録の表 `plan_measure_log.csv` から、既存と同じ形の `demand_forecast.csv` を作る新しい道具 `tools/gen_demand_from_measure_log.py` を足しました。化粧品の 8 つの製品 × 販路を、`channel_launch` と `launch_ramp` の 16 行で書くと、正式なサンプルの `demand_forecast.csv` と **1 バイトも違わない**ファイルができます（1,384 行・4,056 lot）。

## 1. 足したもの

| ファイル | 中身 |
|---|---|
| `tools/gen_demand_from_measure_log.py` | 施策の記録の読み込みと検査、週別需要の生成、トレースの記録。`python -m tools.gen_demand_from_measure_log --model-dir <モデル> --plan-start 2026-W37 --plan-end 2029-W52 [--log <表>] [--out <CSV>]` |
| `tests/test_demand_measure_log.py` | 36 件（§2）。`tests/conftest.py` の領域の表に 1 行（`allocation`） |

- 既存の `tools/gen_demand_from_entry_plan.py` から、週の読み取り・期間・丸め（`Decimal`・`ROUND_HALF_UP`）・書き出し・販路の確かめの関数を import して使います。既存のファイルは変えていません。
- WOM のエンジンは import しません（CSV を読んで CSV を書くだけ。既存の道具と同じ）。
- `market_entry_plan.csv`・正式なサンプル・golden・Core・PPC・Value Chain は変えていません。

### 1.1 生成の規則（設計書 §5 の 1）

製品 × 販路ごと・週ごとに、次の順で決めます。

1. 当週に有効な定常量を決める（`channel_launch` の `param_1`。`steady_level` があれば、開始週の順に差し替える）。
2. 当週が立ち上げ期間（`launch_ramp` の開始から `param_1` 週）なら、その定常量に `param_2` を掛ける。
3. 最後に一度だけ四捨五入する（0.5 は切り上げ）。

開始週より前は 0 です。

並びは既存の道具と同じです。最初の非ゼロ需要週より前（助走の部分）は、週ごとに `sku_id`・`region` の昇順。それ以降は、`channel_launch` の行の順に、週の昇順で並べます。

### 1.2 出力

- `demand_forecast.csv`：4 列 `sku_id,region,week,quantity`、改行 LF。`source` 列は足していません。
- `demand_measure_trace.json`：出力と同じフォルダに書きます（既存の道具の `demand_generation_log.json` とは別の名前）。
  - 入力の記録の内容（行番号つき）と sha256、期間、製品 × 販路ごとの合計、出力の sha256。
  - **製品 × 販路 × 週ごとの量と、その量を出した施策の行**：`launch`（`channel_launch`）・`steady`（その週に効いた `steady_level`。開始時の定常量なら null）・`ramp`（立ち上げ期間なら `launch_ramp`）。それぞれ `measure_id`・`version`・入力の行番号。

## 2. 受入の条件（依頼書 §5）

| # | 試すこと | 結果 | 確認の方法 |
|---|---|---|---|
| 1 | 化粧品の 8 つの製品 × 販路の記録（`channel_launch`・`launch_ramp`）から作った `demand_forecast.csv` が、正式サンプルと 1 行も違わず一致（値・並び・改行） | 合格 | 実機：写しのモデルに 16 行の記録を置いて生成し、バイトで比べて一致（1,384 行）。記録の数値はサンプルの README の A7（販売開始）・A8（定常量、開始から 13 週は 50%）から。`evidence_class` は `assumption`、`basis_note` は「教育用の仮定（サンプル README の A7・A8）」 |
| 2 | 同じ値で、`market_entry_plan.csv`（写しの上）経由で既存の道具が作るものとも一致 | 合格 | 実機：写しに同じ値の投入の表を作り、既存の道具で生成。新しい道具の出力・正式サンプルの 3 つがバイトで一致 |
| 3 | 道具が作った需要で、化粧品の写しを計画した結果が、今の結果と一致 | 合格 | 実機：写しの `demand_forecast.csv` を道具の出力で置き換え、golden と同じプラグインの組・方式で計画した。golden（`tests/golden/cosmetics-sg-th-2027-2029.json`）の `period`・`products`・`config`・`forward`・`backward`・`ppc`・`psi` がすべて一致 |
| 4 | 出力の記録から、各週の量を施策の行（`measure_id`・`version`）までたどれる | 合格 | 実機：美容液の直営店で、W13 は 0（施策なし）、W14 は 2（`M01_LAUNCH` の 2 行目と `M01_RAMP` の 3 行目）、W27 は 4（`M01_LAUNCH` だけ）。全製品 × 販路・全週で、記録の量と CSV の量が一致し、合計も一致 |
| 5 | §3 の止める条件のそれぞれが理由付きで止まる | 合格 | 実機：30 の場合（施策の組み合わせ・値 15、行 13、列の不足 1、ファイルが無い 1）で止まり、理由（ファイル・行・値・直し方）を出すことをテスト。CLI は終了コード 2 |
| 6 | 既存の道具・正式なサンプル・golden・Core を変えていない | 合格 | `git status`：変わったのは `tests/conftest.py`（1 行）だけで、ほかは新しいファイル。`quick_check --changed` と `--area golden` が通った（§4） |

### 2.1 人工例（依頼書 §5）

| 例 | 施策 | 結果（lot） |
|---|---|---|
| 依頼書の例 | W10 開始・定常 5、立ち上げ 4 週・0.5、W12 から定常 9 | W09〜W14 が **0・3・3・5・5・9**（期待どおり）。W12 のトレースは `steady`＝A3・`ramp`＝A2、W14 は立ち上げ期間の外 |
| 定常の変更が立ち上げの後 | W10 開始・5、立ち上げ 2 週・0.5、W13 から 7 | W10〜W14：3・3・5・7・7 |
| 割合 1.0 | W10 開始・5、立ち上げ 3 週・1.0 | W09〜W13：0・5・5・5・5 |
| 定常の変更が 2 つ（行の順と週の順が逆） | W09 開始・4、W14 から 1、W11 から 6 | W08〜W15：0・4・4・6・6・6・1・1（週の順に効く） |

### 2.2 止める条件（テストで確かめたもの）

- **施策の組み合わせ**：`channel_launch` が無い／重複、`launch_ramp` が 2 つ、`launch_ramp` の開始週が `channel_launch` と違う、同じ開始週の `steady_level` の重複、`steady_level` の開始週が販売開始より前（C2）。
- **値**：`start_week` が期間の外、週のラベルが不正、数値が負・数値でない・lot が整数でない・空欄、`launch_ramp` の割合が空欄、使わない `param_2` に値がある（C2）、`end_week` が空でない。
- **種類**：`measure_kind` が未対応（例 `promo_uplift`）、`p_type` が `price`・`product`（段 B では扱わない）・未知の値、`measure_kind` と `p_type` の組み合わせの違い（C2）。
- **根拠**：`evidence_class` が空・未知の値。
- **鍵**：販路が計画の木に無い、`sku_id`・`region`・`measure_id`・`version` の空欄、同じ `measure_id`・`version` の重複（鍵の重複）、同じ `measure_id` の複数の版。
- **ファイル**：列の不足、ファイルが無い（CLI は終了コード 2）。

## 3. 止める理由

ありません。

## 4. テスト

- `tests/test_demand_measure_log.py`：36 passed（約 8 秒。§2 の 3 は計画を 1 回回す）。
- `python -m tools.quick_check --changed`：領域 allocation・public・smoke、969 passed・0 failed（239 秒）。新しい道具は quick_check の対応表に規則が無いので、smoke として選ばれた。
- `python -m tools.quick_check --area golden`：19 passed・0 failed（160 秒）。
- 実在名の検査（`tests/test_no_real_names.py`、`public` に含まれる）：付録の記録の例（追跡外のファイルも対象）を含めて 20 passed。

## 5. 名前と規則の選択（推奨どおりに実装。変えるなら言ってください）

| # | 迷った点 | 選択肢 | 推奨（実装） |
|---|---|---|---|
| C1 | 記録（トレース）のファイル名 | (a) `demand_measure_trace.json` (b) `demand_generation_log_measures.json` | **(a)**。既存の `demand_generation_log.json` と名前の頭が違い、取り違えにくい |
| C2 | 依頼書の一覧に無い止める条件 | (a) 足す：`steady_level` の開始週が販売開始より前、使わない `param_2` に値がある、`measure_kind` と `p_type` の組み合わせの違い (b) 足さない（黙って無視する） | **(a)**。どれも書いた値が効かないのに黙って通る場合なので、「黙った既定値を作らない」に合わせて止める |
| C3 | 道具の置き場所と形 | (a) `tools/` に 1 ファイル（既存の道具と同じ形。エンジンを import しない） (b) `wom/` の下にパッケージを作る | **(a)**。既存の道具と並べて比べやすく、関数をそのまま共有できる |
| C4 | 期間の与え方 | (a) 既存の道具と同じく `--plan-start`・`--plan-end` で渡す (b) 記録の表に期間の行を持たせる | **(a)**。化粧品の期間（2026-W37〜2029-W52）は既存の道具と同じ引数で再現した。期間を記録に入れるかは、段 C でコックピットに組み込むときに決める |

## 6. 申し送り

- **M1**：化粧品の記録の表は、写しのモデルの中だけで作りました（テストが毎回作る）。正式なサンプルには置いていません。例は付録の `plan_measure_log_cosmetics_example.csv` です（`measure_id` は `M01_LAUNCH`・`M01_RAMP` のような仮の名前）。正式なサンプルに置くかは、設計側で決めてください。
- **M2**：`launch_ramp` の `p_type` は、設計書の表のとおり `promotion` です。「立ち上がりを販促として分類しても、販促の効果を実証したことにはならない」（設計書 §7 の位置づけ）ので、`basis_note` に仮定であることを書いています。
- **M3**：新しい道具は、まだコックピットの案・経営施策の変換・GUI からは呼ばれません（依頼書 §4）。既存の道具 1 が `demand_forecast.csv` を作り直す経路は、今のままです。
- **M4**：段階 A の指定表（`demand_fate_policy.csv`）とは別の入力です。2 つを同じモデルに置いても、互いに影響しません。

## 7. 付録（`docs/development/WOM_DemandPlanning_StepB_appendix/`）

| ファイル | 中身 |
|---|---|
| `plan_measure_log_cosmetics_example.csv` | 化粧品の 8 つの製品 × 販路の施策の記録（16 行）。テストが写しの中に作るものと同じ |
| `demand_measure_trace_excerpt.json` | 上の記録から作ったときの記録（トレース）。週は 2027-W13・W14・W26・W27 だけ抜粋（全週は約 250 KB）。パスはリポジトリからの相対に直した |

| 版 | 日付 | 内容 |
|---|---|---|
| v0.1 | 2026-12-11 | 初版 |
