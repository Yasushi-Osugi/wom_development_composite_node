---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepU1-m01-initial-case
  role_from: implement         # Code君
  role_to: owner               # 大杉さん（と設計の Claude君）
  start_sha: 59d227d
  request: requests/RequestLetter_DemandPlanning_StepU1_M01InitialCase_to_CodeKun.md（v0.2）
  acceptance: "設計書 §4 の 1〜8"
  status: "実装済み。受入 1〜8 は合格。8 は大杉さんが 2026-12-16 に Windows で確認し、合格（§6.1）"
  stop_reasons: []
  open_items:
    - "申し送り N1〜N7（§5・§6.1）"
  next: owner   # commit
---

# 報告：需要計画 段 U1 — M01 で需要の最初の案を画面から作る

- 依頼書：`requests/RequestLetter_DemandPlanning_StepU1_M01InitialCase_to_CodeKun.md`（v0.2）
- 設計：`requests/WOM_DemandPlanning_StepU1_M01InitialCase_v0.1.md`（v0.2）
- 着手時の SHA：`59d227d`
- 付録：`docs/development/WOM_DemandPlanning_StepU1_appendix/`
- 依頼書のとおり、commit メッセージのファイルは作っていません。`git commit` もしていません
- 着手の前から、`docs/development/WOM_DemandPlanning_StepD1_appendix/` の `compare_*/compare.json` 3 つと `transcript.txt` に変更がありました。今回は触っていません
- **道具 B（`tools/gen_demand_from_measure_log.py`）・`tools/compare_measure_logs.py`・既存の整数の検査・保護対象のコア・golden は変えていません**

**上位方針との関係**：上位の目標（事業の特徴から需要生成方式を選び、最初の案を画面で作る）のうち、M01（定常週販型）だけで、需要の最初の案を画面から作れるようにした段です。作った案は施策の記録を持つ普通の案で、既存の「実行・並べる・根拠をたどる」にそのまま乗ります。M02・方式の選択画面は作っていません。

## 0. 最初に調べたこと（実装の前。依頼書 §0）

| # | 調べたこと | 結果と決めたこと |
| :- | :---- | :---- |
| 1 | 施策 ID・版・根拠の書き方、ID の規則、行の順 | 段 B の例は `M01_LAUNCH`・`M01_RAMP`…（番号は 8 組の並び順）、版 `v1`、`evidence_class` は `assumption`、`basis_note` は文。需要 CSV に施策 ID は入らないので、**ID は `LAUNCH:製品:販路`・`RAMP:製品:販路`**（製品 × 販路 × 役割で一意・安定。版は別の列）にした。D4 の販促の番号（`P01`・`R01`、`^[PR]\d+$`）とぶつからない。**行の順は道具 B の出力の順に効く**（助走の週は組の名前順、最初に 0 でない週からは `channel_launch` の行の順に組ごと）。そこで、保存の順＝**複製元の需要 CSV で、需要が最初に 0 でない週から、各組が初めて現れる順**（`cases.demand_key_order`）にした。同じ複製元からは同じ順。画面の表は製品・販路の名前順で、保存の順とは別（入力の順を変えても記録は同じ。テストで確認） |
| 2 | 対象の組を一式で出す元 | **複製元の `model/demand_forecast.csv` の製品 × 販路の全部**（化粧品は 8 組）。どの組も道具 B の検査（計画の木の市場か）を通る。未入力（定常の週販が空欄）の組・対象に無い組・同じ組の 2 行は止める。未入力は 0 にも対象外にもしない。複製元の需要から値を補わない |
| 3 | 失敗したときに案を残さない方法 | 案は**一時の作業（作業のフォルダの外）**で `copy_case` → `set_measure_log` → 事業の記録の順に組み立てる。保存では、それを作業の中の**仮の名前**（`_new_C02_xxxxxxxx`。C 番号でないので `case_ids` が数えない）に写し、案の ID とトレースの 2 つの情報の欄（絶対パス）を直してから、**一度の rename で C 番号にする**。どこで止まっても完成した案は残らない。仮のフォルダが消せない環境でも、それは案として数えられず、次の採番も複製も妨げない（テストで確認） |
| 4 | `inputs.demand_method` が複製で写り、実行の hash に入らないか | 実物で確認。`copy_case` は `case.json` の `inputs` を写す（変更履歴は写さない）。`input_hashes` は `model/` と方針のファイル・方針の dict だけを見る。説明を直しても `input_hashes` は同じ（テスト `test_business_record`） |
| 5 | 引き継ぐ入力との整合（R2） | 複製元の費用の前提に、販促に結ばれた D5 の費用の行（`promo_add:` の費目・印 `measure_log_promo`）があれば、作る前に止める（`cases.promo_cost_rows`）。念のため、組み立てた後に `check_promo_cost_rows` も通す。手入力の費用・通常の費用は、そのまま写る（消さない）。**旧変換**（`wom.strategy.convert`）は需要 CSV を直接書き換え、印 `strategy_convert` の費用の行と `inputs/strategy_change_log.csv` を残す。M01 で需要を作り直すと変換の需要だけが消えて費用が残るので、**未対応として作る前に止める**（変更記録・費用の印・変更履歴のどれかがあれば） |
| 6 | 書かない確認と無効化（R4） | 確認は一時の作業だけで行う（作業の案・C 番号・変更履歴を変えない。テストで作業の全ファイルの hash を確認）。保存を許す印は、入力の値・事業の記録・名前・複製元・**複製元の `model/` と `inputs/` の全ファイルの hash・複製元の `case.json` の `inputs`・作業の期間**から作る。どれかが変わると保存は止まり、もう一度確認を求める（能力・配分・価格・費用を外から変えたときもテストで確認）。保存は確認と同じ組立の関数を通る |
| 7 | 根拠の分類（R5） | 値の性質（観測／推計／仮定）は、各行の `basis_note` の頭（`値の性質：仮定。…`）と、`demand_method.basis`（製品 × 販路ごとに、定常・立ち上がりの値の性質と出典の種類・根拠の一言）に残す。出典の種類は既存の 5 区分（`primary`・`party`・`vendor`・`secondary`・`assumption`）から選び、`evidence_class` に書く。立ち上がりの値の性質は定常と別に選ぶ。CSV の列は増やしていない |
| 8 | 影響の広さ | 設計書の想定の範囲（`cases.py`・`case_actions.py`・`compare_screen.py`・`compare_view_model.py`・新しいテスト 1 ファイル・`tests/conftest.py` に 2 行）。止める理由は無かった |

## 1. 作ったもの

| ファイル | 中身 |
| :---- | :---- |
| `wom/cockpit/cases.py`（段 U1 の節を末尾に追加） | `demand_key_order`（対象の組と保存の順）、`m01_log_rows`（入力 → 施策の記録の行。画面と保存で共通）、`m01_parent_check`（複製元の検査：実行中・需要の元が止まる案・旧変換・販促の費用）、`m01_check_inputs`（U1 の検査：未入力・対象外・値の性質・事業の記録）、`build_m01_case`（copy_case → set_measure_log → 事業の記録）、`preview_m01_case`・`create_m01_case`（一時の作業で組み立て／仮の名前から rename）、`demand_method`・`set_demand_method_text`（説明だけを直す。方式 ID・版は変えられない） |
| `wom/cockpit/case_actions.py` | `m01_form`（ダイアログに出す組・条件・複製元の検査）、`m01_entries`（表の行 → 入力。同じ組の 2 行は止める）、`preview_m01`・`save_m01`（書かない確認の文と、保存を許す印）、`set_demand_method_text` |
| `wom/cockpit/compare_view_model.py` | `source_conditions`（複製元の条件：需要の元・計画の生産量・供給の方針・費用の前提・価格と期首在庫の「元のモデルのまま／変わった／未確認」・元のモデルから変わったファイル・系統）、`model_vs_source`、`lineage`、`demand_method_lines`（② の表示）。`case_inputs` に `demand_method` を足した（無い案は None） |
| `wom/cockpit/compare_screen.py` | ① に「需要の最初の案を作る…」。ダイアログ（複製元・名前、複製元の条件、製品 × 販路の表、事業の記録、「需要を確かめる（書かない）」「保存する（案を作る）」「取消」）。② に「■ 需要の作り方（方式）」と、方式のある案だけに出る「需要の作り方の説明…」 |
| `tests/test_cockpit_m01_initial_case.py`（新規、20 件。うち 1 件は遅い） | §3 |
| `tests/conftest.py` | 領域の表に 1 行、遅いテストの一覧に 1 行 |

**画面の作り**（付録の写真 `screens/u1_1`〜`u1_3`）

- 製品 × 販路の表の列：開店週、定常の週販（lot／週）、立ち上がり週数（任意）、立ち上がり係数（任意）、値の性質（定常）、値の性質（立ち上がり）、出典の種類、根拠の一言（任意）。立ち上がりを空欄にした組は、立ち上がりの行を作らない。
- 保存のボタンは、確認が通った後だけ押せる。表・名前・事業の記録・複製元のどれかを変えると押せなくなる。外の操作で複製元が変わった場合は、保存の時に止まる（古い確認では保存しない）。
- 値の検査（整数・負・週・期間・立ち上がりの片方・出典の区分）は道具 B の言葉で出す。画面に別の規則は作っていない。0 は今の規則どおり通る。
- 計画・利益は確認で計算しない（「保存・実行・比較の後に算定」と出す）。
- ② の事業の記録は文字単位で折り返す（大杉さんの Windows 確認で見つかった表示の不具合の修正。語単位の折り返しでは、空白の無い日本語の長い文が行頭の字下げの直後で改行され、空行に見えた。保存される記録は変わらない）。

## 2. 確認の文の例（化粧品、複製元 C01）

```
新しい案の需要：全体 4,056 lot（1,384 行・8 組）
製品 × 販路の合計：COS_Cream:SG_Distributor 754、COS_Cream:SG_EC 299、COS_Cream:SG_Store 416、…
複製元 C01 との需要の差：なし（需要 CSV がバイト単位で同じ）
保存する施策の記録：16 行（開店 8・立ち上がり 8）。施策 ID は LAUNCH:製品:販路／RAMP:製品:販路、版 v1。行の順は複製元の需要の順
複製元は施策の記録を持ちません（需要 CSV だけ）。この 2 案を並べると、需要と計画は比べられますが、施策の比較は対象外になり、その理由が出ます（複製元は施策の記録の案に変えません）
引き継ぐ条件：上の「複製元の条件」のとおり（需要だけを作り直す）
計画・利益：保存・実行・比較の後に算定（この確認では計算しない）
```

## 3. 受入の結果（設計書 §4）

| # | 受入 | 結果 | 確かめたテスト |
| :- | :---- | :---- | :---- |
| 1 | 再現（固定の検査）：画面と共通の行組立から、O（C01）→ A。需要 CSV がバイト一致、計画の結果も一致。施策の比較は対象外の理由 | **合格**。sha256 `b9ae795e…829e`、1,384 行・4,056 lot・8 組 × 173 週。A を実行した結果の要点（`run.summary`）は O と同じ、O → A の lot ごとの利益の差は合計 0、比較の記録の `measure_log_compare_skipped` に「需要 CSV だけ」の理由。付録 `reproduce.json` にも同じ記録 | `test_reproduction_byte_for_byte_from_the_screen`（ダイアログを操作）、`test_targets_and_the_save_order`、`test_round_trip_o_a_b` |
| 2 | 変更と追跡：A を複製した B で、D3 の操作で開店週を変える。実行・並べる・施策の行へ戻る | **合格**。B の `LAUNCH:COS_Serum:SG_Store` の開店週 2027-W14 → W27（D3 の連動で `RAMP:…` も）。需要の差 −52 lot（26 週）。A → B の `demand_attribution.csv` の原因に `LAUNCH:COS_Serum:SG_Store` | `test_round_trip_o_a_b`（遅い。3 回の実行と 2 回の比較、107 秒） |
| 3 | 不変：確認の前後・保存の後に、複製元・ほかの案・作業が変わらない。外から複製元を変えた後は古い確認で保存できない | **合格**。確認の前後で作業の全ファイルの hash が同じ。保存の後は新しい案のフォルダが増えるだけ。能力・配分（`lane_assignment.csv`）・価格・費用の前提・入力・名前・事業の記録を変えると保存は止まる | `test_reproduction_…`、`test_confirmation_becomes_invalid` |
| 4 | 失敗のときの戻し | **合格**。複製・記録の設定・事業の記録の保存・最後の rename の各地点で止めても、案は残らず、作業は元のまま。仮のフォルダを消せないときも、次の採番と複製ができる。販促の費用を持つ複製元は止まる（理由と直し方）。手入力の費用を持つ複製元からは作れて、費用の前提はバイトで同じに写る | `test_failures_leave_no_case_and_no_number_taken`、`test_promo_cost_parent_stops_and_a_plain_cost_is_kept`、`test_parent_stops`（旧変換・需要の元が 2 つ・実行中） |
| 5 | 事業の記録 | **合格**。保存・読み直し・複製で現在の値が残る（変更履歴は写らない）。説明を直しても `input_hashes` は同じ（実行し直し・並べ直しを求めない）。方式 ID の変更は止まる。値の性質と出典の種類は別に保存（例：定常は観測・`primary`、立ち上がりは仮定） | `test_business_record`、`test_method_text_dialog` |
| 6 | 入力の検査 | **合格**。非整数（2.5）・負・存在しない週・期間の外・未知の出典区分・立ち上がりの片方・値の性質の未選択・未入力・同じ組の 2 行・対象外の組・事業の記録の空欄・名前の空欄で止まり、作業は変わらない。0 は通る（立ち上がりを空欄にした組は 15 行の記録）。`tests/test_demand_measure_log.py:190` は通る | `test_input_checks`（9 通り）、`test_input_checks_of_the_table_and_the_record` |
| 7 | 既存への影響 | **合格**（下のコマンドと結果） | — |
| 8 | Windows 確認（大杉さん） | **合格**（2026-12-16。§6.1） | — |

**実行したテストのコマンドと結果**（Windows、2026-12-15）

| コマンド | 結果 |
| :---- | :---- |
| `python -m pytest tests/test_cockpit_m01_initial_case.py -q -p no:cacheprovider --deselect tests/test_cockpit_m01_initial_case.py::test_round_trip_o_a_b` | 19 passed（20 秒）。表示の修正の後、関連の cockpit のテストと合わせて 92 passed |
| `python -m pytest tests/test_cockpit_m01_initial_case.py::test_round_trip_o_a_b -q -p no:cacheprovider` | 1 passed（107 秒） |
| `python -m pytest tests/test_no_real_names.py tests/test_demand_measure_log.py tests/test_cockpit_m01_initial_case.py -q -p no:cacheprovider --deselect …::test_round_trip_o_a_b` | 75 passed |
| `python -m tools.quick_check --changed` | **951 passed・3 skipped・0 failed**（領域 allocation・gui・public。3 時間 43 分。保護対象のコアは変えていないので full・3 層テストは求められない） |
| `python -m tools.quick_check --area golden` | **19 passed・0 failed**（golden は不変。2 分 25 秒。単独で実行） |

full は回していません（保護対象のコアを変えていないため）。

## 4. 迷った点

- **H1：対象の組の出どころ**。設計書は「複製元で需要計画の対象になっている製品 × 販路」。複製元の需要 CSV の全組にしました。施策の記録を持つ複製元でも、記録ではなく需要 CSV から取ります（記録に無い組が需要にあれば、それも対象）。
- **H2：未入力の判定**。「M01 の基本量」＝定常の週販としました。定常の週販が空欄なら未入力。開店週の空欄は道具 B の検査（週が不正）で止まります。
- **H3：値の性質の置き場**。`basis_note` の頭と、`demand_method.basis` の両方に置きました。`basis_note` は D3 で値を変えても残り、`demand_method.basis` は作った時の現在値（D3 で値を変えても値の性質は変えていない、という扱い）。
- **H4：事業の記録の 3 つの文は必須**にしました（空欄は止める）。
- **H5：変更履歴の `measure_log` の `file`**。組み立てた記録は一時ファイルなので、その絶対パスの代わりに「画面の M01 の入力から組み立てた記録…」と書きました。

## 5. 申し送り（止める理由は無し）

- **N1**：旧変換（`strategy_convert`）の印を持つ案は、複製元にできません（未対応として止める）。対応するなら、変換の需要の差を M01 の上に載せ直す設計が要ります。
- **N2**：販促に結ばれた費用を持つ案も、複製元にできません。既存の販促を新しい案へ移す操作は作っていません（設計どおり）。
- **N3**：`demand_method.basis`（値の性質）は、D3 で開店週・定常量を変えても変わりません。値を変えたときに値の性質も選び直す操作は、まだありません。
- **N4**：トレースの 2 つの情報の欄（`measure_log_path`・`out`）は、仮のフォルダから移すときに最終の場所へ書き直しています。実行の段の検査（版の hash とトレースの中身）は、この 2 つを見ません。
- **N5**：価格・期首在庫は「元のモデルのまま／変わった／未確認」までで、中身は出していません（U0 の N5）。価格のファイルは `sku_master.csv`（販売価格の列を持つ）・`ppc_market_price.csv`・`vc_price_rule.csv` としました。
- **N6**：ダイアログは 8 組で画面に収まります。組がもっと多いモデルでは、表をスクロールにする必要があります。

## 6. 大杉さんの Windows 確認の手順書（受入 8）

作業は新しく作ります（既存の作業・元のモデルは変えません）。PowerShell で、リポジトリのフォルダから実行します。

1. 確認用の作業を作る（元の案 C01＝需要 CSV だけ）。

```powershell
python -c "from wom.cockpit import cases as C; print(C.create_workspace(r'output\u1_check\ws', r'data\sample\cosmetics-sg-th-2027-2029', max_age_weeks=52, first_name='元（需要 CSV だけ）'))"
```

（`output\u1_check\ws` がすでにあって空でないときは止まります。別の名前にしてください。）

2. 画面を開く。

```powershell
python -m main --cockpit-compare --ws output\u1_check\ws
```

3. ① で C01 を選び、「需要の最初の案を作る…」を押す。複製元が C01、「複製元の条件」に、需要の元・計画の生産量・供給の方針（なし）・費用の前提（なし）・価格と期首在庫（元のモデルのまま）・変わったファイル（なし）・系統が出ることを見る（付録 `u1_1`）。
4. 新しい案の名前に `A M01` と入れる。表の 8 組に次を入れる（立ち上がりは全組 13 週・0.5、値の性質は定常・立ち上がりとも「仮定」、出典の種類は `assumption`、根拠の一言は任意）。

| 製品 × 販路 | 開店週 | 定常の週販 |
| :---- | :---- | :---- |
| COS_Cream:SG_Distributor | 2027-W01 | 5 |
| COS_Cream:SG_EC | 2027-W01 | 2 |
| COS_Cream:SG_Store | 2027-W14 | 3 |
| COS_Cream:TH_Distributor | 2028-W01 | 3 |
| COS_Serum:SG_Distributor | 2027-W01 | 6 |
| COS_Serum:SG_EC | 2027-W01 | 3 |
| COS_Serum:SG_Store | 2027-W14 | 4 |
| COS_Serum:TH_Distributor | 2028-W01 | 4 |

5. 事業の記録の 3 つ（対象事業の説明・選んだ理由・根拠と仮定）に文を入れる。
6. 「需要を確かめる（書かない）」を押す。「全体 4,056 lot（1,384 行・8 組）」と「複製元 C01 との需要の差：なし（需要 CSV がバイト単位で同じ）」が出ることを見る（付録 `u1_2`）。この時点で ① の案は増えていないこと。
7. （任意）表の値を 1 つ変えると、「保存する（案を作る）」が押せなくなることを見る。元に戻して、もう一度 6。
8. 「保存する（案を作る）」を押す。① に C02（A M01）が増え、② に「■ 需要の作り方（方式）」が出ることを見る（付録 `u1_3`）。
9. 需要 CSV がバイトで同じことを確かめる（「FC: 相違点は検出されませんでした」）。

```powershell
fc.exe /b output\u1_check\ws\C01\model\demand_forecast.csv output\u1_check\ws\C02\model\demand_forecast.csv
```

10. C02 を選び「複製…」で `B 直営店 W27` を作る（C03）。C03 を選び「施策の値…」で `LAUNCH:COS_Serum:SG_Store` を選び、開店週を `2027-W27` にする。「需要の差を見る（書かない）」で「需要の差 -52 lot」と「連動して変わる行：RAMP:COS_Serum:SG_Store」を見てから「変える」。
11. C01・C02・C03 を順に選び、それぞれ「実行」（1 案 30 秒前後）。
12. C01 を「基準にする ◎」、C02 を「比べる相手にする ○」にして「並べる」。次を見る。
    - 「要点」のタブ：P0・供給・工場の差がすべて 0。④ の在庫 lot・週も「19,864 → 19,864（+0.0%）」
    - 「需要の仮定」のタブ：上に赤字で「施策の記録の比較…は出さない：両方の案が施策の記録を持つときだけ出す（基準 C01：需要 CSV だけ、相手 C02：施策の記録）」。「施策の記録の違い」と「需要の差」の表は空（需要が同じなので、これが正しい）
13. C02 を基準 ◎、C03 を相手 ○ にして「並べる」。「需要の仮定」のタブで、上から次を見る。
    - 橙色の注意：原因の行が仮定（assumption）であること
    - 「施策の記録の違い」：`LAUNCH:COS_Serum:SG_Store` と `RAMP:COS_Serum:SG_Store` の `start_week` が 2027-W14 → 2027-W27（数量への影響「あり」）、`version` が v1 → v2（「数量計算への影響なし」）
    - 「需要の差（鍵 × 週）」の右：「総 lot：基準 4,056 → 相手 4,004（−52）、需要の差の行 26」。各行の「原因の行」に `LAUNCH:…;RAMP:…`。行を 1 つ選ぶと、その下（タブを下へスクロール）に原因の行の中身が出る
    - 利益の差からたどる道：「供給：鍵 × 要求週」のタブで `COS_Serum:SG_Store` の行を選び、「需要の仮定で見る」を押す。「需要の仮定」のタブに移り、同じ鍵 × 週の需要の差の行と、その原因の施策の行が出る
14. C02 を選び「需要の作り方の説明…」で「選んだ理由」を直して「直す」。C02 の状態が「済み」のまま（実行し直しを求めない）こと、③ の比較が並べ直しを求めないことを見る。

### 6.1 大杉さんの Windows での確認結果（受入 8。2026-12-16）

作業 `output\u1_check\ws` で、§6 の手順 1〜14 を画面の操作で通した。結果は **合格**。

| 手順 | 確認した内容 | 結果 |
|---|---|---|
| 1〜2 | 確認用の作業を作り（C01＝需要 CSV だけ）、画面を開く | 期待どおり |
| 3〜8 | 「需要の最初の案を作る…」：複製元の条件、8 組の値と事業の記録を入れて確かめる（全体 4,056 lot・1,384 行・8 組、「需要 CSV がバイト単位で同じ」）。値を変えると保存が押せなくなり、確かめ直して保存 → C02（A M01）。② に「■ 需要の作り方（方式）」 | 期待どおり |
| 9 | `fc.exe /b` で C01 と C02 の需要 CSV：「相違点は検出されませんでした」 | 期待どおり |
| 10〜11 | C02 を複製（C03）、「施策の値…」で `LAUNCH:COS_Serum:SG_Store` の開店週を 2027-W27（需要の差 −52 lot、連動して RAMP も）。3 案を実行 | 期待どおり |
| 12 | C01 ◎・C02 ○：差なし（在庫 19,864 → 19,864）。「需要の仮定」に、施策の比較を出さない理由（基準 C01 は需要 CSV だけ） | 期待どおり |
| 13 | C02 ◎・C03 ○：施策の記録の違い（start_week W14 → W27・版 v1 → v2）、需要の差 4,056 → 4,004（−52、26 行）、原因の行 LAUNCH・RAMP、仮定の注意。「供給：鍵 × 要求週」から「需要の仮定で見る」で、同じ鍵 × 週の原因の施策の行へ。P0 差 −10,026,744 円 | 期待どおり |
| 14 | 「需要の作り方の説明…」で「選んだ理由」を直す：② の文が変わり、状態は「済み」のまま、比較もそのまま、帯に「実行し直しは要らない」 | 期待どおり |

大杉さんの確認で直した点・気づいた点：

- **表示の修正（確認の途中で直した）**：② の事業の記録は、語単位の折り返しで、字下げの直後に改行されて空行に見えていた。文字単位の折り返しに直した（§1）。起動し直した画面で直ったことを確認（「開き直す」は作業を読み直すだけで、コードは起動し直さないと替わらない）。
- **手順書の書き方（直した）**：手順 12・13 で「需要の仮定」のタブのどこを見るかが分かりにくかった。見る場所と期待値を書き足した。
- **申し送り N7**：文字単位の折り返しでは、「202｜8 年」のように数字の途中で行が変わることがある。表示だけで、記録は変わらない。

## 7. 付録

| ファイル | 中身 |
| :---- | :---- |
| `make_screens.py` | 画面の操作（のメソッド）だけで、C01 から M01 の初期案を作り、写真と再現の記録を作る。作業は `output/demand_stepU1/ws`（このスクリプトが作り直す） |
| `reproduce.json` | C01 と新しい案の需要 CSV の sha256・行数・lot・組の数・確認と保存の文・事業の記録 |
| `screens/u1_1_dialog_conditions.png` | ダイアログを開いたところ（複製元の条件、空の表） |
| `screens/u1_2_dialog_confirmed.png` | 8 組と事業の記録を入れて、確かめたところ |
| `screens/u1_3_inputs_method.png` | 保存した後の画面（① に C02、② に方式） |
