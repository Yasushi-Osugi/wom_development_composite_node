---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepD1-cockpit-cases-with-measure-log
  role_from: implement         # Code君
  role_to: owner               # 大杉さん（と設計の Claude君）
  start_sha: d076ec0
  request: requests/RequestLetter_DemandPlanning_StepD1_CasesWithMeasureLog_to_CodeKun.md（v0.1）
  acceptance: "依頼書 §3 の 1〜8（設計書 §6 の D1）"
  status: "実装済み。§3 の 8 項目すべて合格（コックピットの実行・比較の経路で、化粧品の写しを計画まで回して確認）"
  stop_reasons: []
  open_items:
    - "迷った点 D1〜D8（§5）。とくに D1（化粧品は投入の表を持たない案なので、需要 CSV だけの案からも切り替えられるようにした）と D2（トレースを入力の hash から外した）"
    - "申し送り M1〜M5（§6）"
  next: owner
---

# 報告：需要計画 段 D1 — コックピットの案が、施策の記録を持てるようにする（画面なし）

- 依頼書：`requests/RequestLetter_DemandPlanning_StepD1_CasesWithMeasureLog_to_CodeKun.md`（v0.1）
- 設計：`requests/WOM_DemandPlanning_StepD_TraceInCockpit_v0.1.md`（§4 D1、§6、§7）
- 着手時の SHA：`d076ec0`
- 付録：`docs/development/WOM_DemandPlanning_StepD1_appendix/`
- 依頼書のとおり、commit メッセージのファイルは作っていません。`git commit` もしていません

## 0. 一言で

- コックピットの案は、投入の表のかわりに**施策の記録（`plan_measure_log.csv`）**で需要を持てるようになりました。需要は段 B の道具で作り、トレースを案の `model/` に置きます。
- 2 案がどちらも施策の記録を持つとき、比較（`compare_cases`）が段 C の 2 つの表（`measure_log_diff.csv`・`demand_attribution.csv`）も出します。片方だけなら出さず、理由を `compare.json` に残します。
- 化粧品の写しで、コマンドだけで 5 つの案を作り、計画まで回して比べました（付録 `transcript.txt`）。
  - 16 行の記録に切り替えた案は、需要 CSV が元とバイトで同じで、P0 も同じ 631,119,240 円でした。
  - 直営店の開始週 W27 の設例は 4,056 → 3,965（−91）。移動 ＋ 販促の設例は 3,783 → 3,787（+4）。
- 画面（`compare_screen.py`）・段 B/C/C2 の道具・golden・Core は変えていません。

## 1. 最初に調べたこと（依頼書 §0：影響範囲）

投入の表（`market_entry_plan.csv`）を読んでいる所：

| 所 | 投入の表がない案での動き（変更前） | 段 D1 で要るもの |
|---|---|---|
| `cases.regenerate_demand` | 道具 1 が「投入の表がない」で止まる | 施策の記録の案は道具 B に分ける |
| `cases.set_entry_plan`・`set_launch_week`・`set_demand_hypothesis`・`preview_demand_change` | 投入の表がなければ止まる（理由を出す） | 変更なし（施策の記録の案には使わない） |
| `cases.entry_notes`・`input_summary` | 投入の表がなければ空 | `input_summary` の投入週を、施策の記録の `channel_launch` から出す（D6） |
| `cases.input_hashes` | `model/` のファイルをすべて hash | トレースを外す（D2） |
| `case_runner._stage_demand` | 投入の表がなければ「モデルの需要をそのまま使う」 | 施策の記録の案は道具 B の出力と照合 |
| `case_runner.compare_cases` | `entry_notes` を記録（空なら空） | 段 C の 2 つの表を足す |
| `compare_view_model.case_inputs`・`entry_matrix`・`summary`・`notes_changed_after_compare` | 投入の表がなければ空の表。**落ちない** | 需要の元を表示の値に出す。`summary` の「違い」に、需要の元と施策の記録の違いを 1 行出す（D6） |
| `compare_screen.py`（画面） | `entry_matrix` が空なら「投入の表が無い」と出す。② の見出し「■ 投入の表」の下は空になる | 変えない（M2） |
| `case_actions.py` | `cases` の関数を呼ぶだけ | 変更なし |

**影響は設計書の想定（`cases.py`・`case_runner.py` と view model の最小の変更）の中**だったので、止めずに実装しました。想定の外の変更は、依頼書の「コマンドにもする」のための `tools/cockpit_cases.py` だけです（D5）。

**調査で分かったこと**：化粧品のサンプル（`data/sample/cosmetics-sg-th-2027-2029`）は**投入の表を持たず、需要 CSV だけを持つ案**です。受入 1 の「化粧品の案に 16 行の記録を置く（記録に切り替える）」をそのまま行うには、需要 CSV だけの案からも切り替えられる必要があります（D1）。

## 2. 変えたもの・足したもの

| ファイル | 中身 |
|---|---|
| `wom/cockpit/cases.py` | `demand_source`（投入の表・施策の記録・需要 CSV だけ。両方なら止める）。`regenerate_demand` を需要の元で分ける。`set_measure_log`（置く・切り替える・置き換える）、`set_measure_values`（列を変えて版を上げる）、`restore_entry_plan`（切り替える前に戻す）、`read_measure_log`、`measure_launch_weeks`。`input_hashes` からトレースを外す。`input_summary` の投入週 |
| `wom/cockpit/case_runner.py` | `_stage_demand`：施策の記録の案は、道具 B を一時フォルダに回して、需要 CSV（バイト）とトレースが一致するかを確かめる。`compare_cases`：両方が施策の記録なら段 C の道具で 2 つの表、片方なら理由を記録 |
| `wom/cockpit/compare_view_model.py`（最小の変更） | `demand_source_info`。`case_inputs` に `demand_source`・`demand_source_note`・`measure_log_sha256`。`entry_matrix` に `demand_source_note`。`summary` の「違い」に 1 行 |
| `tools/cockpit_cases.py` | `set … measure-log`・`measure-values`・`regenerate-demand`・`restore-entry-plan`。`compare` が施策の記録の比較の要点（または出さない理由）を出す |
| `tests/test_cockpit_measure_log.py`（新規） | 24 件（うち 1 件は遅い通し）。`tests/conftest.py` の領域の表に 1 行、遅いテストの一覧に 1 行 |

### 2.1 置き場と操作

- **需要の元は一方だけ**：`model/` に投入の表と施策の記録の両方があれば、`demand_source` が止まります（理由と直し方を出す）。どちらもなければ「需要 CSV だけ」で、従来どおりです。
- **切り替え**（`set_measure_log`）：
  - 投入の表を持つ案：投入の表を `model/` から外し、そのときの投入の表と需要 CSV を `inputs/before_measure_log/` に残します。
  - 需要 CSV だけの案：そのときの需要 CSV を同じ所に残します。
  - すでに施策の記録を持つ案：ファイルを丸ごと置き換えます（受入 8 の案の作り方）。
  - 直後に道具 B で需要とトレースを作り直します。道具 B が止まれば、すべてのファイルを元に戻して止めます。
  - `case.json` の変更の記録に、ファイル・sha256・総 lot・切り替える前の元・残したファイルを書きます。
- **施策の値を変える**（`set_measure_values`）：`{measure_id: {列: 値}}` で、`start_week`・`end_week`・`param_1`・`param_2` を変えます。変えた行はすべて同じ新しい版になります（省略すると、変えた行の版の最大 + 1。`v1` → `v2`）。段 B の止める条件はそのまま効き、止まればファイルを元に戻します。
- **戻す**（`restore_entry_plan`）：残したファイルを `model/` に戻し、施策の記録とトレースを消します（投入の表があれば道具 1 で需要を作り直す）。

### 2.2 実行と比較

- 実行の需要の段は、施策の記録の案では、道具 B を一時フォルダで回し、**需要 CSV（バイト）とトレース（施策の記録の sha256 と週ごとの中身）**が案のファイルと同じかを確かめます。違えば止めます（案のファイルは書かない）。
- 比較は、既存の道具 2 の出力を作った後に、両方が施策の記録を持つときだけ、段 C の道具（`tools.compare_measure_logs.compare`）で 2 つの表を同じフォルダに出します。`compare.json` に `base_demand_source`・`alt_demand_source`・`measure_log_compare`（行数・総 lot・注意）・`measure_log_compare_skipped`（出さない理由）を足しました。

## 3. 受入の条件（依頼書 §3）

確認の方法：「実機」＝コードを動かして確かめた（テスト、または付録のコマンドの通し）。

| # | 結果 | 確認の方法 | 中身 |
|---|---|---|---|
| 1 | 合格 | 実機（テスト＋付録の通し） | 化粧品の写し（需要 CSV だけの案）に 16 行の記録を置くと、需要 CSV が元とバイトで同じ（総 4,056 lot）。計画まで回した結果は、元の案と P0 631,119,240 円・納品（美容液 2,288・クリーム 1,768）・未充足・遅配・PPC の売上と粗利・評価の状態がすべて一致。比較の ΔP0 は 0 |
| 2 | 合格 | 実機（テスト） | 両方を持つ案は `demand_source`・値の変更・実行の需要の段で止まり、理由（「両方」・直し方）を出す。view model は落ちず、止まる理由を表示の値に出す。施策の記録の案で需要 CSV を直接書き換えると、実行の需要の段で止まり、後の段は回らない。トレースが無い・違う案も止まる。需要 CSV だけの案は、需要の段の記録が前と同じ（`{"note": "投入の表なし：モデルの需要をそのまま使う"}`）、需要 CSV は書かれず、入力の hash の対象も前と同じ |
| 3 | 合格 | 実機（テスト＋付録の通し） | 案 B ＝ 案 A の直営店の 4 施策の `start_week` を `2027-W27`（v2、1 回の操作で）。`measure_log_diff.csv` は `changed` 8 行（`start_week` 4 行が `affects_quantity` 1、`version` 4 行が 0）・`same` 12 行。`demand_attribution.csv` は 52 行、4,056 → 3,965（−91、美容液 −52・クリーム −39）、すべての行に原因（直営店の 4 施策）がある。段 C の道具は変えていない |
| 4 | 合格 | 実機（テスト） | 値を変える（v2）と「入力が変わった」（需要 CSV と施策の記録）。値だけ元に戻す（v3）と、需要は同じでも施策の記録のファイルが違うので「入力が変わった」のまま。元のファイル（元の版）を置き直すと「済み」に戻る。作業のフォルダを写して開き直しても、同じ状態・同じ入力の hash・同じ一覧 |
| 5 | 合格 | 実機（テスト＋付録の通し） | 片方（需要 CSV だけ）と施策の記録の案の比較は止まらず、2 つの表を出さず、`compare.json` に理由が残る。既存の比較の出力（`compare.json` 以外のすべてのファイル）は、道具 2 を単独で回した出力とバイトで同じ |
| 6 | 合格 | 実機（テスト） | 施策の記録の案を `case_inputs`・`entry_matrix`・`case_table`・`summary` で開いても落ちない。`demand_source_note` に「この案は施策の記録（plan_measure_log.csv）で需要を作っています。投入の表はありません」 |
| 7 | 合格（数字は §4） | 実機 | 既存の案・golden・Core・段 B/C/C2 の道具を変えていない。コックピットの既存のテスト、段 B・C・C2 のテスト、`quick_check --changed`、`--area golden`、実在名の検査が通る。新しいテストのファイルは `tests/conftest.py` に 1 行 |
| 8 | 合格 | 実機（テスト＋付録の通し） | 案 S ＝ 16 行 ＋ `channel_shift`（美容液、EC → 直営店、f 0.5）、案 S＋販促 ＝ S ＋ 直営店（美容液）の `promo_uplift`（W30〜W33・× 1.5）。コックピットで作り・回し・並べた。需要は 3,783 → 3,787（+4：直営店 +8、EC −4）。`demand_attribution.csv` は W30〜W33 の 8 行（直営店 4・EC 4）だけで、原因はどれも販促の行 `P02`（EC は `channel_shift` の依存先として。`rows_b` に `P02@v1`）。P0 は 566,310,132 → 566,903,124 円 |

## 4. 既存のテストと検査

| 検査 | 結果 |
|---|---|
| `tests/test_cockpit_measure_log.py`（新規 24 件） | 速い 23 件 passed（12 秒）。遅い通し 1 件 passed（183 秒、5 案・計画 15 回） |
| コックピットの既存のテスト（cases・case_runner・compare_view_model・case_actions・after_cost） | 90 passed（遅い 1 件を除く。遅い 1 件は下の `--changed` に含まれる） |
| 段 B（36）・段 C2（31）・領域の表・実在名の検査 | 91 passed |
| `python -m tools.quick_check --changed`（領域 allocation・gui・public・smoke。新しい遅い通しを含む） | 1,186 passed・0 failed・3 skipped（782 秒） |
| `python -m tools.quick_check --area golden` | 19 passed・0 failed（258 秒） |

- 1 回目は、`quick_check` の出力を `tail` に渡したため、golden の段で文字コードの誤り（cp932 で `�` を書けない）が出て、合計の行が切れました。テストの結果ではありません。`PYTHONIOENCODING=utf-8` でファイルに書いて回し直した結果が、上の数字です。

## 5. 迷った点（推奨つき）

| # | 迷った点 | 選べる案 | 推奨・今の実装 |
|---|---|---|---|
| D1 | 化粧品のサンプルは投入の表を持たない（需要 CSV だけ）。受入 1 は「記録に切り替える」 | (a) 需要 CSV だけの案からも切り替えられるようにする（そのときの需要 CSV を `inputs/before_measure_log/` に残す） (b) 投入の表を持つ案からだけ切り替える（化粧品は先に投入の表を作る必要がある） | **(a)**。受入 1 をそのまま試せる。需要 CSV だけの案の動き（切り替えない限り）は変わらない |
| D2 | トレース（`demand_measure_trace.json`）を入力の hash に含めるか | (a) 含めない。実行の需要の段で、トレースが施策の記録と一致するかを確かめる (b) 含める | **(a)**。トレースは施策の記録（hash に含む）と需要の期間から導ける派生物で、中に絶対パス（記録・出力の場所）を持つ。含めると、中身が同じでも作り直した場所で hash が変わりうる |
| D3 | 「元に戻せる形」をどこまで作るか | (a) 残すだけ（戻す操作なし） (b) 戻す操作 `restore_entry_plan` も作る | **(b)**。小さな関数で、残したファイルを使って戻せることをテストで確かめられる。依頼書に操作の名前はないので、要らなければ外せる |
| D4 | 版の上げ方 | (a) 変えた行の版の最大 + 1 を全部の行に（版が `v<数>` でなければ止めて、版の指定を求める）。版を指定することもできる (b) 必ず版を指定させる | **(a)** |
| D5 | コマンドの置き場 | (a) 既存の `tools/cockpit_cases.py` に `set` の種類を足す (b) 新しいコマンド | **(a)**。依頼書の範囲（`wom/cockpit/`）の外だが、「コマンドにもする」のため |
| D6 | view model と案の一覧に出すもの | 設計書は「落ちない・投入の表がないことを出す」だけ | (1) `case_inputs`・`entry_matrix` に需要の元の文。(2) `summary` の「違い」に、需要の元が違えば 1 行、両方が施策の記録で記録が違えば「施策の記録（違う行は比較の measure_log_diff.csv）」の 1 行（足さないと「入力の違いなし」と出て誤読させる）。(3) 案の一覧（`input_summary`）の投入週を、施策の記録の `channel_launch` の開始週から出す。D2 の画面の設計で変えてよい |
| D7 | 比較で、段 C の道具が止まったとき（記録とトレースの食い違いなど） | (a) 比較を「不整合」にして止める（既存の出力は書いた後） (b) 記録だけ残して止めない | **(a)**。需要の段でトレースを確かめているので、通常は起きない |
| D8 | 値を変える操作で変えられる列 | (a) 依頼書の 4 列だけ（種類・販路・根拠などはファイルの置き換えで） (b) 全部の列 | **(a)**（依頼書どおり） |

## 6. 申し送り

| # | 中身 |
|---|---|
| M1 | 受入 4 の「閉じて開き直す」は、作業のフォルダを写して開き直すことで確かめた（画面では試していない） |
| M2 | 画面は変えていないので、施策の記録の案を画面で選ぶと、② の「■ 投入の表（需要の仮説）」の下が空になり、需要の元の文（`demand_source_note`）は画面に出ない。「需要の仮説を変える」は「この案には投入の表（market_entry_plan.csv）が無い」と出す（落ちない）。D2 で扱う |
| M3 | 案の一覧の投入週の列は、需要 CSV だけの案では空になる（付録 `transcript.txt` の C01）。前から同じ（需要 CSV だけの案には投入週の情報がない） |
| M4 | `compare.json` に 4 つのキーを足した（§2.2）。既存のキー・値は変えていない |
| M5 | 遅い通し（183 秒）を `tests/conftest.py` の遅いテストの一覧に足した。`--smoke` には入らない |

## 7. 付録

`docs/development/WOM_DemandPlanning_StepD1_appendix/`

- `make_example.py`：コマンド（`tools.cockpit_cases`）だけで、化粧品の写しに 5 つの案（元・A 記録・B 直営店 W27・S 移動・S＋販促）を作り、回し、3 組を並べる。作業は `output/demand_stepD1/`（git の対象外）
- `transcript.txt`：その実行の記録（コマンドと出力）
- `compare_C02__C03/`（受入 3）、`compare_C04__C05/`（受入 8）：`measure_log_diff.csv`・`demand_attribution.csv`・`compare.json`
- `compare_C01__C02/`（受入 1・5）：`compare.json`（2 つの表を出さない理由が残る）
