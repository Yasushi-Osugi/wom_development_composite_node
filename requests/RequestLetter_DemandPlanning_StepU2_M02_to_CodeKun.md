---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepU2-m02-trial-purchase
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "着手時の HEAD の SHA を記録"
  acceptance:
    ref: "設計書 §5（1〜10）"
  status: "起草（GPT君レビュー待ち）。レビュー後に Code君へ渡す"
  stop_reasons: []
  next: review
---

# Request Letter：需要計画 段 U2 — M02（来店・試用・購入型）で需要の最初の案を作る

- 宛先：Code君／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-16）／版：v0.3（独立レビュー担当 6 件＋アーキテクトGPT君のレビュー R1〜R5 を反映。`docs/design/drafts/WOM_DemandPlanning_StepU2_RequestReview_v0.1.md`）
- 設計：`requests/WOM_DemandPlanning_StepU2_M02_v0.1.md`（§2 決めたこと、§3 方式の入力ファイル、§4 作るもの、§5 受入）。根拠：`docs/development/WOM_DemandPlanning_StageU0_Survey_Report.md`（§2・§4〜§6）、`docs/design/drafts/WOM_DemandPlanning_M01M02_BusinessReview_v0.1.md`、前段の報告 `docs/development/WOM_DemandPlanning_StepU1_Report.md`。
- 範囲：`tools/gen_demand_from_measure_log.py`・`tools/compare_measure_logs.py`（**今回は変える。ただし M01 の入力規則・出力・トレースは変えない**）、`wom/cockpit/cases.py`（複製・復元・`set_measure_log`・`demand_source` を含む）・`case_actions.py`・`case_runner.py`（`_compare_measure_logs`・`MEASURE_COMPARE_FILES`）・`compare_screen.py`・`compare_view_model.py`、新しいテスト（`tests/conftest.py` に行）。保護対象のコア・golden は変えない。M02 以外の方式・方式の選択画面は作らない。
- 守ること：**`commit_msgNNN.txt` は作らない。`git commit` もしない。** 画面は tkinter と matplotlib だけ。既存の見出し・数字・操作を変えない。**ファイルの改行コードは LF のまま保つ（Windows 側の編集で CRLF になっていないか、保存前に確認する。U1 で 4 ファイルが CRLF になっていた）。**

## 0. 最初に調べる（実装の前。報告書の最初に書く）

1. `read_log` の `channel_launch` の `param_1` の検査（U0 §1。約 202・217 行）を、「その組に方式の入力があるときだけ空欄を許す」に変える最小の方法。既存の種類の整数検査と `tests/test_demand_measure_log.py:190` を壊さないことの確認。
2. `generate` の基本量（`steady` の Decimal）を、方式の入力から作った値に差し替える場所。丸め前の lot をトレースに残す形。
3. 製品×販路ごとの方式の入力の読み込み・検査（設計 §2 の重複防止、§3 の列・範囲）の置き場と、エラー文（行・値・直し方）。
4. `compare_measure_logs.py` の原因の帰属（`week_rows`・`log_diff`・原因なしで止まる箇所、U0 §6）に、方式の入力の行を足す方法。数としての比較（`0.10`＝`0.1`）の入れ方と、M01 の既存の動きを変えない確認。D2b の文。
5. U1 の案作成（`m01_log_rows`・`build…`・`save_m01`・`preview_m01`・一時フォルダ→改名）に、方式の入力のファイルを加える方法。施策の記録・事業の記録と一緒に書き、失敗で残さない。複製元からの表の初期表示（U1 の案の `demand_method` と施策の記録・方式の入力から）。
6. `cpu_size` の必須読み込み（`read_cpu_size` は変えず、M02 用に別の読み込み）。
7. 丸め差の仮の閾値 10% を、変えられる定数としてどこに置くか。
8. **比較と D2b の経路**：`case_runner._compare_measure_logs` の固定の引数・出力名、`compare_measure_logs` の `ROW_KEYS`・原因なしで止まる箇所、`compare_view_model` の `cause_rows`・`demand_assumption_view`、旧 `compare.json` の扱い。方式の入力の行まで届かせる最小の変更。
9. **確認印と入力の取り込み**：`m01_entries`・`_m01_token`・`M01_ENTRY_COLS` を、方式・M02 の全列を含める形にする方法。
10. **一括配置（R1）**：`set_measure_log` が先に `demand_source` を呼ぶので、方式の入力を先に置くと新しい検査に自分で止められる。需要の元の確認・退避を先に済ませ、施策の記録と方式の入力を 1 つの操作で置く方法。需要 CSV だけ・投入表・施策の記録の各複製元で通ることと、失敗時の復元。
11. **販路間移動のトレース（R2・R4）**：`_apply_shifts` の `b_rows` に M02 の `base` を伝播させる方法。丸め直前・丸め直後（移動前）・移動後の数量の区別（現行の `quantity` が移動後で上書きされる点）。
12. **D3・D4 の確認印と実行の段の照合（R3）**：`_token`・`_token_op` と `_stage_demand_measure` に、方式の入力と `planning_config.csv` を含める方法。
13. **仮定の帯（R5）**：出典区分と `*_nature` を分けて判定する方法（現行は `evidence_class == assumption` だけ）。
14. **複製・復元・書く順序**：`copy_case` が複製する方式の入力、M02 の案から M01 だけの案を作るときの除去、`set_measure_log` の退避（`files`・`snap`）と `restore_entry_plan` の対象、方式の入力を道具 B の実行の前に置く順序。
15. 影響が設計書の想定を超えて広い場合は、実装の前に止めて、影響範囲と案を報告する。

## 1. 作るもの
設計書 §4 のとおり。

## 2. 止める条件
- 設計書 §2 の重複防止・§5-6 の入力検査に当たる入力：行・値・直し方を出して保存しない。
- 複製元が U1 と同じ止める条件（実行中・販促に結ばれた費用・旧変換の印）に当たる：作る前に止める。
- 既存の動き・見出し・数字・M01 の出力を変えないと実現できないと分かったとき：変えずに、報告書に理由と案を書く。

## 3. 受入
設計書 §5 の 1〜10。**1（M02 の等価の値で M01 とバイト一致）・2（M01 の維持）は固定の検査としてテスト化する。**

## 4. 報告
`docs/development/WOM_DemandPlanning_StepU2_Report.md` に、調べた結果・作ったもの・受入の結果・申し送り（止める理由と分けて）・大杉さんの Windows 確認手順書を書く。実行したテストのコマンドと結果を載せる。
