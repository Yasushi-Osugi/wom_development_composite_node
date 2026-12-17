---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepU2-m02-initial-case
  role_from: implement         # Code君
  role_to: owner               # 大杉さん（と設計の Claude君）
  start_sha: d91ef2b
  request: requests/RequestLetter_DemandPlanning_StepU2_M02_to_CodeKun.md（v0.3）
  acceptance: "設計書 §5 の 1〜10、5b(i)〜(iv)"
  status: "完了。受入 1〜10 と 5b は合格（10 は大杉さんが 2026-12-17 に Windows で確認、§6.1）"
  stop_reasons: []
  open_items:
    - "申し送り N1〜N8（§5）"
  next: design   # 段 U3（方式の案内）
---

# 報告：需要計画 段 U2 — M02（来店・試用・購入型）で需要の最初の案を作る

- 依頼書：`requests/RequestLetter_DemandPlanning_StepU2_M02_to_CodeKun.md`（v0.3）
- 設計：`requests/WOM_DemandPlanning_StepU2_M02_v0.1.md`（v0.3）。実装前のレビュー：`docs/design/drafts/WOM_DemandPlanning_StepU2_RequestReview_v0.1.md`（R1〜R5）
- 着手時の SHA：`d91ef2b`
- 付録：`docs/development/WOM_DemandPlanning_StepU2_appendix/`
- 依頼書のとおり、commit メッセージのファイルは作っていません。`git commit` もしていません
- 着手の前から、`docs/development/WOM_DemandPlanning_StepD1_appendix/` の `compare_*/compare.json` 3 つと `transcript.txt` に変更がありました。今回は触っていません
- **保護対象のコア・golden は変えていません。** 方式の入力のファイルが無いモデル（既存のすべて）の道具 B の出力・トレース、比較の出力は、U1 までと同じです（受入 2）

**上位方針との関係**：上位の目標（事業の特徴から需要生成方式を選び、最初の案を画面で作る）のうち、2 つ目の方式 M02（来店・試用・購入型）を足した段です。製品 × 販路ごとに M01 か M02 を選び、同じ案に混在できます。M02 の基本数量は、来店件数・試用実施率・試用後購入率・購入来店 1 件当たり個数から作り、既存の立ち上がり・販促・反動減・販路間移動はその上に掛かります。作った案は普通の案で、既存の「実行・並べる・根拠をたどる」に乗り、需要の差は方式の入力の行（`M02:製品:販路`・版）まで戻ります。方式の選択を案内する画面は作っていません（段 U3）。

**ファイルの改行**：触ったファイルはすべて LF（BOM なし）です。保存の前に Python でバイトを確かめました（`\r\n` を含まない）。このリポジトリは `core.autocrlf=true` なので、`git diff` は「LF will be replaced by CRLF the next time Git touches it」と出しますが、index は LF のままです（U1 で 4 ファイルが CRLF になっていたのは、作業コピーが CRLF のまま編集されたため。今回は編集の前に LF に直し、`git diff` で中身の変更が無いことを確かめた：`compare_screen.py`・`tests/test_cockpit_m01_initial_case.py`・`tools/compare_measure_logs.py`・`tools/gen_demand_from_measure_log.py`）。

## 0. 最初に調べたこと（実装の前。依頼書 §0）

影響は設計書の想定の範囲（道具 B・比較の道具・`cases.py`・`case_actions.py`・`case_runner.py`・`compare_view_model.py`・`compare_screen.py`・新しいテスト 1 ファイル・`tests/conftest.py` に 2 行）に収まりました。止める理由はありませんでした。

| # | 調べたこと | 結果と決めたこと |
| :- | :---- | :---- |
| 1 | `channel_launch` の `param_1` の検査を、方式の入力がある組だけ空欄を許す形に | `read_log` に引数 `method_keys`（方式の入力がある組の集合、既定 None）を足し、その組の `channel_launch` だけ空欄を `p1=None` として通す。`method_keys` を渡さない呼び出し（既存のすべて）は今のまま整数の検査で止まる。`tests/test_demand_measure_log.py:190` は通る。空欄が方式の入力の無い組にあれば、今と同じく行・値付きで止まる（テスト `test_blank_launch_quantity_only_with_a_method_input`） |
| 2 | `generate` の基本量の差し替えと、丸め前の lot | 組の `e["method"]` があるとき、定常の lot（Decimal）を `V×T×B×U ÷ cpu_size`（途中で丸めない）に差し替える。立ち上がり・販促・反動減を掛けて最後に 1 回だけ丸める順序は今のまま。M02 の組の週のトレースだけに `base`（`input_id`・版・行）、`pre_round`（丸め直前、Decimal の文字）、`rounded`（丸め直後・移動前）を足す。`quantity` は今どおり移動後 |
| 3 | 方式の入力の読み込み・検査の置き場 | 道具 B に `read_method_inputs`（列・ID・版・方式・数え方・基本の意味・範囲・出典区分・4 つの値の性質・計画の木の組・数・率の範囲・同じ組の 2 行）と `attach_method_inputs`（組に `channel_launch` が無い、`param_1` に整数がある〔元が 2 つ〕、`steady_level` がある、で止める）。エラー文はファイル・行・値・直し方 |
| 4 | 比較の帰属 | `compare_measure_logs.py` の `ROW_KEYS` に `base` を足し、原因の行に `input_id` が入る。方式の入力の違いを `method_input_diff.csv`（列ごとの before／after、数の列は Decimal で比較、`0.10`＝`0.1`）に出し、数量に効く列が変わった入力を「数量への影響あり」とする。D2b の文は「`M02:…` の 試用率 0.10 → 0.12 により、この週は 3 → 4」。両方の案に方式の入力が無いときは、出力ファイルも結果のキーも今のまま（テスト `test_compare_without_method_inputs_is_unchanged`） |
| 5 | U1 の案の作成に方式の入力を加える | `m01_log_rows` は M02 の組の `channel_launch` の `param_1` を空欄にし、根拠に「基本数量は方式の入力（…）から」と書く。方式の入力のファイルは一時の作業で施策の記録と一緒に置き（下の 10）、仮の名前のフォルダ → rename の流れは U1 のまま。表の初期値は複製元の `demand_method`・施策の記録・方式の入力から（`cases.initial_entries`） |
| 6 | `cpu_size` の必須読み込み | `read_cpu_size`（黙って 1）は変えず、道具 B に `read_cpu_size_strict` を新設。ファイル・キーが無い、空欄、正の整数の字でない（0、`24.0`）で止める。M02 の組があるときだけ使う |
| 7 | 丸め差の 10% の置き場 | 道具 B の定数 `ROUNDING_GAP_WARN = Decimal("0.10")`。トレースに `rounding_gap_warn` として書き、画面はトレースの値を読む（画面に別の閾値を持たない） |
| 8 | 比較と D2b の経路 | `case_runner._compare_measure_logs` が両案の `model/demand_method_inputs.csv` を渡し、作られたときだけ `method_input_diff.csv` を比較の記録の `files` に足す。トレースの `method_inputs_sha256` と方式の入力の sha を照合し、食い違えば止める（両方とも無ければ照合しない）。旧 `compare.json`（方式の入力の差の記録が無い）は「無い」として読み、今の表示のまま。`compare_view_model` の `cause_rows`・`demand_assumption_view`・`log_diff_rows` に方式の入力の行を足した |
| 9 | 確認印と入力の取り込み | `M01_ENTRY_COLS` に `method` と M02 の 9 列を足した。`_m01_token` は入力の全列から作るので、確認の後に方式・率・来店件数・範囲・値の性質を変えると保存が止まる（テスト `test_confirmation_and_stale_inputs`） |
| 10 | 一括配置（R1） | `set_measure_log` に引数 `method_inputs`・`remove_method_inputs` を足した。**先に**今の需要の元を確かめ、退避（施策の記録・方式の入力・投入表・需要・トレース）してから、施策の記録と方式の入力を 1 つの操作で置き（または方式の入力を取り除き）、生成する。失敗したら全部を戻す。需要 CSV だけ・投入表・施策の記録の各複製元から作れる（テスト `test_from_three_parent_kinds`）。保存済みの案で方式の入力だけがあり施策の記録が無いときは `demand_source` が止める |
| 11 | 販路間移動のトレース（R2・R4） | `_apply_shifts` の `b_rows` に、移り先の `base` を足した。移動量は T＝四捨五入（f × **移り先**の B0）で、移り元が A0−T、移り先は B0 のまま。**このため、M01 の組の差が M02 の方式の入力へ戻るのは、移り元が M01・移り先が M02 のとき**（下の §4 H1）。M02 の組の週は `pre_round`（丸め直前）・`rounded`（丸め直後・移動前）・`quantity`（移動後）を分けて持ち、丸め差は前二者から作る |
| 12 | D3・D4 の確認印と実行の段（R3） | `case_actions._method_shas` を新設し、方式の入力があるときだけ、その sha と `planning_config.csv` の sha を `_token`（D3）・`_token_op`（D4）に入れる（方式の入力が無い案の印は今のまま）。実行の段 `_stage_demand_measure` は、トレースと作り直した記録の `method_inputs_sha256`・`method_base`（丸め前の計算の記録）も比べ、違えば「古い根拠」で止める（丸め後の数量が同じでも） |
| 13 | 仮定の帯（R5） | 施策の行は今の判定のまま（相手の案の行、無ければ基準の案の行の `evidence_class`）。方式の入力の行は**基準・相手の両側**を見て、出典区分が `assumption` か、4 つの値の性質のどれかが「仮定」なら仮定として数える。帯に「方式の入力は、出典の種類と各値の性質を分けて判定（どちらかが仮定なら仮定。両案を見る）」と添える |
| 14 | 複製・復元・書く順序 | `copy_case` は `model/` を写すので方式の入力も写る。M02 の案から M01 だけの案を作るときは、一括配置で方式の入力を取り除く（`remove_method_inputs=True`）。`restore_entry_plan` は方式の入力も退避・削除する。方式の入力は道具 B の実行の前に置く |

## 1. 作ったもの

| ファイル | 中身 |
| :---- | :---- |
| `tools/gen_demand_from_measure_log.py` | 方式の入力の定数と読み込み・検査（`read_method_inputs`・`attach_method_inputs`・`read_cpu_size_strict`）。`read_log` の `method_keys`。`generate` の基本量の差し替えと M02 の週の `base`・`pre_round`・`rounded`。`_apply_shifts` の `b_rows` の `base`。丸め差の集計 `rounding_summary`（週・累計・定常週の最大の相対差・`large`）。トレースの `method_*` の項目（`method_trace`）。**方式の入力が無いときはトレースのキーも増えない** |
| `tools/compare_measure_logs.py` | `ROW_KEYS` に `base`、方式の入力の差（`method_input_diff.csv`、数としての比較）、トレースと方式の入力の sha の照合、原因の文（`METHOD_LABELS`：来店件数・試用率・試用後購入率・1 件当たり個数）。CLI に `--inputs-a`・`--inputs-b` |
| `wom/cockpit/cases.py` | `METHOD_INPUTS`、`demand_source` の検査（方式の入力だけ）、`set_measure_log` の一括配置と戻し、`restore_entry_plan` の対象。U1 の節：M02 の列・方式の選択・範囲の表示名、`m02_input_rows`・`_write_inputs_file`（UTF-8・LF）、`initial_entries`（複製元からの表の初期値）、`method_base`（トレースから）、`m01_check_inputs` の M02 の検査、`build_m01_case` の方式の入力、`demand_method` の拡張（方式の一覧 `methods`、組ごとの方式・範囲・値の性質・入力 ID。M01 だけの案は U1 と同じ形） |
| `wom/cockpit/case_actions.py` | `_method_shas`（D3・D4 の印）、`m01_form` の初期値、確認の文の M02 の節（`m02_preview_lines`） |
| `wom/cockpit/case_runner.py` | 実行の段の照合（`METHOD_TRACE_KEYS`）、比較に方式の入力を渡す |
| `wom/cockpit/compare_view_model.py` | `case_inputs` の `method_base`、② の M02 の節（`demand_method_lines`）、③ の注意（`method_notes`：部分評価・経路の確認・丸め差の保留・10% の注記）、仮定の帯・原因の行・施策の記録の違いの表に方式の入力の行 |
| `wom/cockpit/compare_screen.py` | 案を作るダイアログ：組ごとに 2 行（上の行に方式の選択と M01 の列、下の行に M02 の 4 つの値・4 つの値の性質・範囲）。表は複製元から初期表示。中身は上下に動かせる枠に入れ、ボタンは下に固定（§4 H7）。「需要の仮定」のタブに方式の注意の行 |
| `tests/test_cockpit_m02_initial_case.py`（新規、53 件。うち 1 件は遅い） | §3 |
| `tests/conftest.py` | 領域の表に 1 行、遅いテストの一覧に 1 行 |

**画面の作り**（付録の写真 `screens/u2_1`〜`u2_6`）

- 組ごとに「方式」（M01／M02）を選ぶ。M02 の組は定常の週販を空欄にし、下の行に 来店件数（件／週）・試用実施率（0〜1）・試用後購入率（0〜1）・1 件当たり個数（個）、それぞれの値の性質、範囲（二択・必須）を入れる。開店週・立ち上がり・出典の種類・根拠の一言は上の行（M01 と共通）。
- 表の下に固定の注意文：基本数量の式（途中で丸めない）、来店件数は延べ件数、来店件数・率は通常時の値（販促の効果を含めた値にさらに販促倍率を掛けない、ブランドの倍率を重ねない）、M02 の組は根拠の一言（対象店舗・期間・計測条件）が必須。
- 確認の文に「保存する方式の入力」と、組ごとの「■ 試用経由モデル」の節（範囲、4 つの値と値の性質、基本数量の計算と丸め前 lot、丸め差の累計と定常週の最大の相対差、10% 以上で「⚠ 丸め差が大きい」と保留の文）。
- ② の「需要の作り方（方式）」に、組ごとの方式・範囲と M02 の入力値・丸め前後。③ の「需要の仮定」のタブと ④ に、M02 の組を含む案の「試用経由の部分評価」、M01 と M02 の経路の確認、丸め差の保留、10% の注記。

## 2. 確認の文の例（化粧品、複製元 C02＝U1 の M01 の案、SG_EC だけ M02・来店 500 件）

```
新しい案の需要：全体 4,043 lot（1,384 行・8 組）
複製元 C02 との需要の差：-13 lot（4,056 → 4,043）。COS_Serum:SG_EC -13（13 週）
保存する方式の入力（demand_method_inputs.csv）：1 行（M02 の組）。入力 ID は M02:製品:販路、版 v1
■ 試用経由モデル（M02 の組。基本数量は来店件数・率・個数から。丸め前＝立ち上がり・販促を掛けた後、丸めの直前）
  COS_Serum:SG_EC　試用経由モデル：対象 SKU の購入はすべて試用経由（店舗全体の需要として使う。その仮定を記録）　（M02:COS_Serum:SG_EC@v1、出典の種類 assumption）
    来店件数／週 500（観測）・試用実施率 0.2（仮定）・試用後購入率 0.5（仮定）・購入来店 1 件当たり個数 1.2（推計）
    基本数量：60 個／週 ÷ cpu_size 24 ＝ 丸め前 2.5 lot／週（定常週の丸め後 3 lot）
    丸め差（丸め後−丸め前）：累計 +68.25 lot、定常週 143 週の最大の相対差 20.0%　⚠ 丸め差が大きい
  ⚠ 丸め差が大きい：COS_Serum:SG_EC。丸め差が大きい組を含む比較は、優劣をそのまま採択理由にしない（保留）
```

（立ち上がりの 13 週は丸め前 1.25 → 1 lot で、M01 の 1.5 → 2 lot より 1 lot ずつ少ない。これが −13 lot。定常週は 2.5 → 3 で M01 と同じ。）

## 3. 受入の結果（設計書 §5）

| # | 受入 | 結果 | 確かめたテスト |
| :- | :---- | :---- | :---- |
| 1 | 等価の再現（固定の検査） | **合格**。8 組すべてを M02（V＝200×定常の lot、試用実施率 0.2、試用後購入率 0.5、1 件当たり 1.2 個）にすると、需要 CSV がサンプルの需要と U1 の M01 の案と**バイト一致**（sha256 `b9ae795e…829e`、1,384 行・4,056 lot・8 組）。道具の段と画面の段の両方で固定。実行した計画の要点（`run.summary`）も M01 の案と同じ、lot ごとの P0 の差の合計 0。付録 `reproduce.json` にも同じ記録 | `test_m02_equivalent_values_give_the_m01_demand_byte_for_byte`、`test_m02_case_from_the_screen_matches_the_m01_case`、`test_round_trip_m01_m02` |
| 2 | M01 の維持（固定の検査） | **合格**。方式の入力が無いモデルの道具 B の出力はサンプルとバイト一致、トレースのキーは U1 までと同じ（`method*`・`rounding_gap_warn` も、週の `base`・`pre_round`・`rounded` も無い）。画面で作る M01 の案に方式の入力のファイルが作られず、`demand_method` は U1 の形。U1 のテスト 20 件と `tests/test_demand_measure_log.py`（`:190` を含む）が通る | `test_m01_trace_is_unchanged`、`test_m01_case_from_the_screen_is_unchanged`、`test_compare_without_method_inputs_is_unchanged` |
| 3 | 混在 | **合格**。SG_EC だけ M02（来店 700 件＝3.5 lot、等価でない）の案で `demand_method` は `M01+M02`、方式の一覧は M01・M02。トレースの `method_base` はその組だけ、`base` もその組の週だけ。M01 の案 A → 1 組だけ M02 の案 B（試用率 0.3＝4.5 lot）を実行・並べると、需要の差は SG_EC だけで、すべての差の行の原因が `M02:COS_Serum:SG_EC`。D2b は「…により、この週は 3 → 5」 | `test_mixed_case_and_initial_table`、`test_round_trip_m01_m02`（遅い） |
| 4 | 率だけの変更の追跡 | **合格**。V 1200・購入率 0.5・1.2 個で試用率 0.10 → 0.12：`method_input_diff.csv` に `trial_rate 0.10 → 0.12` の 1 行（数量への影響あり）、`measure_log_diff.csv` は変化なし、2027-W20 の原因の文は「M02:COS_Serum:SG_EC の 試用率 0.10 → 0.12 により、この週は 3 → 4」。`0.10` と `0.1` は「変わった」にならない（差の行 0）。画面（付録）でも同じ文が出て、需要の差の行は 143 | `test_rate_only_change_is_traced_to_the_method_input_row`、`test_number_spelling_is_not_a_change`、付録 |
| 5 | 重複防止 | **合格**。M02 の組の `steady_level`、`channel_launch` の整数、`channel_launch` が無い、同じ組の 2 行、方式の入力だけで施策の記録が無い、で理由付きで止まる。立ち上がり・販促・反動減・移動は M02 の組に載る（販促の週は丸め前 3.75 lot） | `test_duplicate_prevention`（4 通り）、`test_inputs_without_a_measure_log_stop`、`test_layers_on_a_m02_pair_and_the_shift_trace` |
| 5b(i) | 移動の追跡 | **合格**（向きは §4 H1）。M02 の組が移り元のとき、その週に丸め直前 2.5・丸め直後 3・移動後 2 が分かれて残る。M02 の組（直営店）が移り先・M01 の組（EC）が移り元のとき、EC の差の原因が直営店の方式の入力 `M02:COS_Serum:SG_Store` になり、文に「試用率 0.2 → 0.3」 | `test_layers_on_a_m02_pair_and_the_shift_trace`、`test_shift_attribution_goes_back_to_the_m02_destination` |
| 5b(ii) | 仮定の帯 | **合格**。出典を `primary` にして、基準の案だけ試用率の値の性質が「仮定」の場合も、方式の入力の行が仮定として数えられる（基準・相手の両側） | `test_assumption_band_judges_the_natures_on_both_sides` |
| 5b(iii) | D3・D4 の印 | **合格**。D3 の確認の後に方式の入力（値の性質だけ）を外から変えると保存が止まる。D4 の確認の後に `planning_config.csv` を変えると止まる。元に戻すと D4 は保存でき、販促が M02 の組に載る | `test_d3_d4_tokens_include_the_method_inputs` |
| 5b(iv) | 実行の段 | **合格**。方式の入力の値の性質だけを変えると（需要は同じ）、実行の段が「古い根拠」で止まる | `test_run_stage_rejects_an_old_trace` |
| 6 | 入力検査 | **合格**。方式の入力：空欄・非数・率の 0〜1 の外・負・未知の出典区分・`method_id`・`count_basis`・`base_meaning`・`scope`（空欄を含む）・値の性質・計画の木に無い組。`cpu_size`：ファイル・キーが無い、空欄、0、`24.0`。画面の表：範囲の未選択、根拠の一言の空欄、値の性質の未選択、M02 の値の未入力、定常の週販との両方、未知の方式、率 2。0 は通る（試用率 0 → その組は 0 lot） | `test_input_checks_of_the_method_inputs`（12 通り）、`test_cpu_size_is_required_for_m02`（5 通り）、`test_input_checks_of_the_table`（7 通り）、`test_zero_passes` |
| 7 | 丸め差と範囲の表示 | **合格**。V 500（2.5 → 3、相対差 20%）で、確認の文・② に丸め前後・丸め差・「丸め差が大きい」、範囲（すべて試用経由）。M01 の案と並べると ③ に保留の文と経路の確認の文。部分評価の組には「試用経由の部分評価」 | `test_rounding_and_scope_are_shown`、付録 `u2_4`〜`u2_6` |
| 8 | 不変・失敗時の戻し | **合格**。確認の前後で作業の全ファイルの hash が同じ。確認の後に率・来店件数・範囲・方式・値の性質を変えると保存が止まる。需要 CSV だけ・投入表・施策の記録の各複製元から作れて、複製元は変わらない。方式の入力の書き込みで失敗しても案は残らず、仮のフォルダも残らない。一括配置の生成で失敗すると、案のフォルダは元のまま（方式の入力も戻る）。M02 の案から M01 だけの案を作ると方式の入力が残らない。`restore_entry_plan` が方式の入力を取り除く。U1 の戻しのテスト（各段階の失敗）も通る | `test_confirmation_and_stale_inputs`、`test_from_three_parent_kinds`、`test_failure_rolls_back_the_placement`、`test_m01_only_case_from_a_m02_case_removes_the_old_inputs`、`test_restore_entry_plan_takes_the_inputs_out` |
| 9 | 既存への影響 | 下のコマンドと結果 | — |
| 10 | Windows 確認（大杉さん） | **合格**（2026-12-17、§6.1）。確認中に見つけた表示の不足 2 つを直した（§4 H8・H9） | `test_summary_lists_a_rate_only_change`、`test_save_message_names_the_method` |

ダイアログの操作（複製元を選ぶと表が初期表示され、M02 の値を変えて確かめ・保存し、② に試用経由モデルの節が出る）は `test_dialog_has_the_method_and_m02_cells` で確かめました。

**実行したテストのコマンドと結果**（Windows、2026-12-17）

| コマンド | 結果 |
| :---- | :---- |
| `python -m pytest tests/test_cockpit_m02_initial_case.py -q -p no:cacheprovider --deselect tests/test_cockpit_m02_initial_case.py::test_round_trip_m01_m02` | 52 passed（約 30 秒） |
| `python -m pytest tests/test_cockpit_m02_initial_case.py::test_round_trip_m01_m02 -q -p no:cacheprovider` | 1 passed（107 秒） |
| `python -m pytest tests/test_cockpit_*.py tests/test_demand_*.py tests/test_no_real_names.py -q -p no:cacheprovider -m "not slow"` | 397 passed・10 deselected（4 分 26 秒） |
| `python -m tools.quick_check --changed` | **1,344 passed・3 skipped・0 failed**（領域 allocation・gui・public・smoke。25 分 11 秒。保護対象のコアは変えていないので full・3 層テストは求められない） |
| `python -m tools.quick_check --area golden` | **19 passed・0 failed**（golden は不変。2 分 40 秒。単独で実行） |
| （下の 2 つの直しの後）`python -m pytest tests/test_cockpit_*.py tests/test_demand_*.py tests/test_no_real_names.py -q -p no:cacheprovider -m "not slow"` | 397 passed・10 deselected（3 分 40 秒） |
| （ダイアログの直しの後）`python -m pytest tests/test_cockpit_*.py -q -p no:cacheprovider -m "not slow"` | 264 passed・9 deselected（3 分 33 秒） |
| （Windows 確認の直し H8・H9 の後）`python -m pytest tests/test_cockpit_*.py tests/test_demand_*.py tests/test_no_real_names.py -q -p no:cacheprovider -m "not slow"` | 399 passed・10 deselected（4 分 54 秒。新しいテスト 2 件を含む） |

`quick_check --changed` の後に、表示だけの直しを 2 つ入れました（§4 H5 の並び、§4 H7 のダイアログの縦の大きさ）。どちらも画面の表示だけで、計算・保存・比較は変えていません。直した後に、上の 2 行のテストと付録をやり直しました。Windows 確認の後の直し（§4 H8・H9）も比較の文と帯の文だけで、最後の行のテストと付録（`make_screens.py`）をやり直しました。full は回していません（保護対象のコアを変えていないため）。

## 4. 迷った点

- **H1：5b(i) の移動の向き**。依頼書の例は「移り元が M02、移り先（M01）の差から M02 の方式の入力へ戻れる」。しかし道具 B の移動（段 C）は T＝四捨五入（f × **移り先**の B0）で、移り元の量が A0−T、移り先は B0 のままです。移り元が M02 だと、M02 の率を変えても T（移り先の M01 の量で決まる）も移り先の量も変わらず、M01 の側に差が出ません。そこで、(a) M02 の組が**移り元**の例で、丸め直前・丸め直後（移動前）・移動後が区別されること、(b) M02 の組が**移り先**（設計書 §4 2 の「直営店が M02、EC が M01」の例と同じ向き）で、M01 の移り元の差から M02 の方式の入力へ戻れること、の 2 つを確かめました。設計書 §4 2 の例とは一致しています。
- **H2：仮定の帯の施策の行**。設計は「基準・相手の両側を確認する」。施策の行も両側で数えると、既存の比較（D2）の帯の数が変わるので、施策の行は今の規則（相手の行、無ければ基準の行）のまま、方式の入力の行だけを両側で判定しました。
- **H3：丸め差の累計**。累計は「丸め後（移動前）−丸め前」を全週で足したもの（立ち上がりの週を含む）。10% の判定は設計どおり定常週だけです。例：V 500 では立ち上がりの 13 週は 1.25 → 1（−0.25）、定常の 143 週は 2.5 → 3（+0.5）で、累計 +68.25。
- **H4：`demand_method` の方式 ID**。M01 だけの案は U1 と同じ形（`method_id`＝M01、`methods` のキーなし）。M02 を含む案は `method_id` が `M02`（すべて M02）か `M01+M02`、`methods` に方式の一覧、`basis` の組ごとに `method`・`scope`・値の性質・`input_id`。
- **H5：画面の表の並び**。確認の文と ② の M02 の節は、表と同じ製品 × 販路の名前の順に並べます（最初の実装は道具 B の組の順で、表と並びが違っていたので直した。付録の写真は直した後のもの）。
- **H7：ダイアログの縦の大きさ**。組ごとに 2 行になったので、ダイアログの高さが 1,158 px になり、1,080 px の画面では確認の文と「需要を確かめる」「保存する」のボタンが画面の外に出ていました（付録の写真で気づいた）。ダイアログの中身を上下に動かせる枠に入れ（マウスのホイールでも動く）、高さを画面の高さ −220 px までにし、ボタンの行は下に固定しました。「需要を確かめる」の後は、確認の文が見えるところまで自動で下へ動きます。表・入力・保存の動きは変えていません。
- **H8：「要点」の「違い」の行（Windows 確認で発見）**。試用率だけを変えた案（C04 → C05）を並べると、「要点」の「違い」が「入力の違いなし。」になっていました（施策の記録は変わらず、方式の入力だけが変わるため）。`compare_view_model.summary()` に方式の入力の違いを足しました（`method_input_diffs`）。値は数として比べ（`0.10` と `0.1` は同じ）、値の性質・範囲は文字で比べ、根拠の一言は入れません。例：「方式の入力 M02:COS_Serum:SG_EC の試用実施率（基準 0.10、相手 0.12）」、片側に行が無いときは「方式の入力 M02:COS_Serum:SG_EC（基準 なし、相手 あり）」。方式の入力が無い案どうしの文は前と同じです。
- **H9：保存の後の帯の文（Windows 確認で発見）**。M01＋M02 の案を保存しても、下の帯に「（M01 定常週販型。需要 … lot）」と出ていました。案の `demand_method` の方式名を出すように直しました（例：「M01 定常週販型＋M02 来店・試用・購入型（組ごと）」）。M01 だけの案の文は前と同じです。
- **H6：「施策の値…」（D3）**。M02 の組の `channel_launch` の定常需要の欄は空欄のまま出ます。編集すると道具 B が「元が 2 つ」で止めるので、保存はされません（設計 §6 のとおり、案内文の調整は後）。

## 5. 申し送り（止める理由は無し）

- **N1**：方式の入力の値を後から直す操作（D3 型）はありません。値を変えた案は、複製元から表を初期表示して新しく作ります（設計どおり）。
- **N2**：M01 と M02 を比べるときの経路の確認は表示だけです（M01 の行に範囲の情報が無いため、自動では検査しません）。
- **N3**：10% は定常週だけの補助の判定です。警告が無いことは、丸めの影響が小さい証明ではありません（③ に注記を出しています）。立ち上がり中の丸め差は累計にだけ入ります。
- **N4**：来店件数の季節変化、複数店舗の合算、複数の購入経路の合算、観測の分子・分母の保存は将来です。入力は「対象期間で一定の週当たり」の値です。
- **N5**：「施策の値…」（D3）の案内文は、M02 の組の定常需要の欄について未調整です（H6）。
- **N6**：ダイアログは組ごとに 2 行になり、8 組で 16 行です。中身は上下に動かせるようにしました（H7）。横幅（約 1,790 px）は今のままで、画面の幅が足りない環境では右の列（範囲）が見切れます。
- **N7**：仮定の帯で施策の行を両側で数えるかは、既存の数を変えるので見送りました（H2）。揃えるなら別の段で。
- **N8**：方式の選択を案内する画面（購買パターンの問い・不足データ・対象外の条件）は段 U3 です。
- Windows 確認で気づいた、使いやすさの改善の候補（今回は直していない。計算・保存の誤りではない）：
  - **N9**：方式が M01 の組でも、下の行（M02 の値）に入力できます。保存では無視されますが、M01 の値を誤って M02 の行に入れても気づきにくい（確認の途中で実際に起きた）。M01 の組では下の行を入力できないようにする案。
  - **N10**：値の性質の選択欄は、一度選ぶと空欄に戻せません（M01 の組の下の行で選んでも保存には影響しない）。
  - **N11**：16 行の表で、どの行がどの組かを見分けにくく、別の組の値を変えてしまうことがありました（確認の途中で 2 回）。変えた組の行を色で示す、または組の名前を下の行にも出す案。
  - **N12**：「需要の仮定」のタブの原因の行で、列 `param_1`・`param_2` が狭く、範囲が `trial_…` の生の記号で出ます。日本語の名前（「すべて試用経由」など）で出す案。
  - **N13**：「需要の最初の案を作る…」で複製元の表は初期表示されますが、事業の記録（3 つの文）は初期表示されません（U1 から）。
  - **N14**：画面の縦が小さいと、④「読むときの注意」が ②・③ の下に隠れて見えません（ウィンドウを最大化すると見える）。

## 6. 大杉さんの Windows 確認の手順書（受入 10）

作業は新しく作ります（既存の作業・元のモデルは変えません）。Anaconda Prompt（または PowerShell）で、リポジトリのフォルダから実行します。

1. 確認用の作業を作る（元の案 C01＝需要 CSV だけ）。

```powershell
python -c "from wom.cockpit import cases as C; print(C.create_workspace(r'output\u2_check\ws', r'data\sample\cosmetics-sg-th-2027-2029', max_age_weeks=52, first_name='元（需要 CSV だけ）'))"
```

（`output\u2_check\ws` がすでにあって空でないときは止まります。別の名前にしてください。）

2. 画面を開く。

```powershell
python -m main --cockpit-compare --ws output\u2_check\ws
```

3. **M01 の案を作る**（U1 の手順 3〜8 と同じ）。C01 を選んで「需要の最初の案を作る…」、名前 `A M01`、8 組とも方式 M01 のまま、U1 の表（下）の開店週・定常の週販、立ち上がり 13 週・0.5、値の性質「仮定」、出典の種類 `assumption`、事業の記録の 3 つを入れ、「需要を確かめる（書かない）」→「保存する（案を作る）」。C02 ができる。

| 製品 × 販路 | 開店週 | 定常の週販 | (a) の来店件数 |
| :---- | :---- | :---- | :---- |
| COS_Cream:SG_Distributor | 2027-W01 | 5 | 1000 |
| COS_Cream:SG_EC | 2027-W01 | 2 | 400 |
| COS_Cream:SG_Store | 2027-W14 | 3 | 600 |
| COS_Cream:TH_Distributor | 2028-W01 | 3 | 600 |
| COS_Serum:SG_Distributor | 2027-W01 | 6 | 1200 |
| COS_Serum:SG_EC | 2027-W01 | 3 | 600 |
| COS_Serum:SG_Store | 2027-W14 | 4 | 800 |
| COS_Serum:TH_Distributor | 2028-W01 | 4 | 800 |

4. **(a) 等価の M02**。C02 を選んで「需要の最初の案を作る…」。複製元が C02 で、表に C02 の値（方式 M01・開店週・定常の週販・立ち上がり・値の性質・根拠の一言）が初めから入っていることを見る（付録 `u2_1`）。名前 `E M02 等価`。8 組すべてで、方式を `M02` にし、定常の週販を**空欄**にし、下の行に 来店件数（上の表の右の列）・試用実施率 `0.2`・試用後購入率 `0.5`・1 件当たり個数 `1.2`、値の性質（来店 観測・試用 仮定・購入 仮定・個数 推計）、範囲「試用経由の販売だけを評価する（部分評価）」、根拠の一言（例：教育用の仮定（来店件数・率は通常時の値。販促の効果を含めていない））を入れる。
5. 「需要を確かめる（書かない）」。確認の文が見えるところまで自動で下へ動く（文が長いので、最初の行はホイールで少し上へ戻ると見える）。「全体 4,056 lot（1,384 行・8 組）」「複製元 C02 との需要の差：なし（需要 CSV がバイト単位で同じ）」「保存する方式の入力…8 行」と、「■ 試用経由モデル」の節に 8 組の「丸め前 … lot」「相対差 0.0%」が出ることを見る（付録 `u2_2`）。（任意）試用実施率を 1 つ変えると「保存する」が押せなくなる。戻して確かめ直す。
6. 「保存する（案を作る）」→ C03。② の「需要の作り方（方式）」に「M02 来店・試用・購入型」と、組ごとの試用経由モデルの節が出る。
7. 需要 CSV がバイトで同じことを確かめる（「FC: 相違点は検出されませんでした」）。

```powershell
fc.exe /b output\u2_check\ws\C02\model\demand_forecast.csv output\u2_check\ws\C03\model\demand_forecast.csv
```

8. **(b) 試用率だけを変える**。C02 を選んで「需要の最初の案を作る…」、名前 `B 試用 0.10`。`COS_Serum:SG_EC` だけ方式 `M02`・定常の週販を空欄・来店件数 `1200`・試用実施率 `0.10`・試用後購入率 `0.5`・1 件当たり `1.2`（3 lot。M01 と同じ）、値の性質・範囲・根拠の一言を入れ、ほかの組は M01 のまま。確かめて保存 → C04。
9. C04 を選んで「需要の最初の案を作る…」、名前 `B2 試用 0.12`。表に C04 の値が入っているので、`COS_Serum:SG_EC` の試用実施率だけを `0.12` にする。確かめると「複製元 C04 との需要の差：+143 lot」、SG_EC の節に「丸め前 3.6 lot」「⚠ 丸め差が大きい」（3.6 → 4 は 11%）が出る。保存 → C05。
10. C04 と C05 を順に選んで「実行」（1 案 30 秒前後）。C04 を「基準にする ◎」、C05 を「比べる相手にする ○」にして「並べる」。「需要の仮定」のタブで次を見る（付録 `u2_6`）。
    - 上の注意：「C04 は試用経由モデル（M02）の組を含む：COS_Serum:SG_EC（試用経由の部分評価）」（C05 も）、「⚠ 丸め差が大きい組を含む比較は…（保留）」、10% の注記
    - 「施策の記録の違い」：`M02:COS_Serum:SG_EC`、種類「方式の入力（M02）」、列 `trial_rate`、`0.10` → `0.12`、数量への影響「あり」
    - 「需要の差（鍵 × 週）」：SKU `COS_Serum`・販路 `SG_EC`、「総 lot：基準 4,056 → 相手 4,199（+143）、需要の差の行 143」。2027-W20 の行を選ぶと、その下に「M02:COS_Serum:SG_EC の 試用率 0.10 → 0.12 により、この週は 3 → 4」と、原因の行（種類「方式の入力（M02）」、来店件数・試用実施率・購入率・個数）が出る（タブを下へスクロール）
11. **(c) 丸め差と範囲**。C02 を選んで「需要の最初の案を作る…」、名前 `R 丸め`。`COS_Serum:SG_EC` だけ方式 `M02`・来店件数 `500`・試用 `0.2`・購入 `0.5`・個数 `1.2`、範囲「対象 SKU の購入はすべて試用経由…」。確かめると「丸め前 2.5 lot／週（定常週の丸め後 3 lot）」「相対差 20.0%　⚠ 丸め差が大きい」と保留の文が出る（付録 `u2_4`）。保存 → C06。② に同じ節が出る（付録 `u2_5`）。④ の読むときの注意に、C02 と C06 を並べたときの経路の確認・保留の文が出る（並べるには両方を実行する）。

### 6.1 Windows 確認の結果（大杉さん、2026-12-17、作業 `output\u2_check\ws`）

| 手順 | 結果 |
| :---- | :---- |
| 1〜3：M01 の案 C02（`A M01`） | 合格。需要 4,056 lot |
| 4〜6：等価の M02 の案 C03（`E M02 等価`） | 合格。確認の文に「全体 4,056 lot（1,384 行・8 組）」「複製元 C02 との需要の差：なし（バイト単位で同じ）」「方式の入力 8 行」、8 組すべて相対差 0.0%。奇数の lot の組は立ち上がりの週の丸めで「丸め差 累計 +6.5 lot」（定常週は 0、10% の判定の外。§4 H3） |
| 7：`fc.exe /b` C02 と C03 の需要 CSV | 合格。「FC: 相違点は検出されませんでした」 |
| 8：C04（`B 試用 0.10`） | 合格。需要の差なし、丸め前 3 lot、相対差 0.0% |
| 9：C05（`B2 試用 0.12`） | 合格。「+143 lot（4,056 → 4,199）」、丸め前 3.6 lot、相対差 11.1%、⚠ 丸め差が大きい、保留の文 |
| 10：C04・C05 を実行して並べる | 合格。「要点」は P0 +33,947,628 円、COS_Serum の生産の開始が 38 週早い。「需要の仮定」の上に C04・C05 の M02 の注意（試用経由の部分評価）・保留・10% の注記。「施策の記録の違い」に `M02:COS_Serum:SG_EC` の試用実施率 0.10 → 0.12（影響あり）。需要の差は +143 lot（2027-W14 から）。2027-W20 の行で「M02:COS_Serum:SG_EC の 試用率 0.10 → 0.12 により、この週は 3 → 4」と原因の行（方式の入力（M02））。P0 → Lot_ID → 需要の差 → 原因の道もたどれた。**ここで「要点」の「違い」が「入力の違いなし。」になることに気づいた → H8 で直した** |
| 11：C06（`R 丸め`、来店 500・すべて試用経由） | 合格。確認の文と ② に「丸め前 2.5 lot／週（定常週の丸め後 3 lot）」「相対差 20.0%　⚠ 丸め差が大きい」と保留の文、C02 との差 −13 lot（立ち上がりの 13 週、§2）。C02 ◎・C06 ○ で実行・並べると、「需要の仮定」の上に仮定の帯（原因の行 2 行のうち仮定 2 行）、「C06 は試用経由モデル（M02）の組を含む：COS_Serum:SG_EC（対象 SKU の購入はすべて試用経由…）」、経路の確認、保留、10% の注記。「施策の記録の違い」に `M02:COS_Serum:SG_EC` の added、需要の差は −13 lot・13 行で原因の行は `LAUNCH:COS_Serum:SG_EC;M02:COS_Serum:SG_EC`。④ にも同じ注意（経路の確認・保留）。「要点」は P0 −3,088,308 円。**保存の後の帯が「M01 定常週販型」になることに気づいた → H9 で直した** |

H8・H9 の直しは、確認に使った画面（直す前に起動したもの）には出ていません。手元で同じ作業（`output\u2_check\ws`）から計算して、C04 → C05 の「違い」に「方式の入力 M02:COS_Serum:SG_EC の試用実施率（基準 0.10、相手 0.12）」、C02 → C06 に「方式の入力 M02:COS_Serum:SG_EC（基準 なし、相手 あり）」が出ることを確かめました。直した後のテストと付録は §3 の表と §7。

## 7. 付録

- `make_screens.py`：画面の操作（のメソッド）だけで、M01 の案 A（C02）、等価の M02 の案 E（C03）、試用率 0.10・0.12 の B・B2（C04・C05）、丸めの R（C06）を作り、B と B2 を実行して並べ、写真を撮る。作業は `output/demand_stepU2/ws`（このスクリプトが作り直す）。写真は PrintWindow で、マウスもキーの入力の先も動かさない。
- `reproduce.json`：A と E の需要 CSV のバイト一致（sha256・行・lot・組）、確認の文、E の `demand_method`、B → B2 の 2027-W20 の帰属の行と D2b の文、③ の注意、R の確認の文と注意。
- `screens/`：`u2_1`（複製元 C02 を選んだダイアログ。表が M01 の値で初期表示）、`u2_2`（8 組 M02 の確認の文の後半。最初の行は上にある）、`u2_3`（② の M01＋M02 の案）、`u2_4`（丸め差の確認の文）、`u2_5`（② の丸め差）、`u2_6`（「需要の仮定」のタブ：方式の注意・方式の入力の違い）。
