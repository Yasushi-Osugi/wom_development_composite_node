---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepU1-m01-initial-case
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "着手時の HEAD の SHA を記録"
  acceptance:
    ref: "設計書 §4（1〜8）"
  status: "起草（GPT君レビュー待ち）。レビュー後に Code君へ渡す"
  stop_reasons: []
  next: review
---

# Request Letter：需要計画 段 U1 — M01 で需要の最初の案を画面から作る

- 宛先：Code君／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-15）／版：v0.1
- 設計：`requests/WOM_DemandPlanning_StepU1_M01InitialCase_v0.1.md`（§2 決めたこと、§3 作るもの、§4 受入）。根拠：`docs/development/WOM_DemandPlanning_StageU0_Survey_Report.md`（付録に再現の出力とスクリプト）。業務条件：`docs/design/drafts/WOM_DemandPlanning_M01M02_BusinessReview_v0.1.md`。
- 範囲：`wom/cockpit/cases.py`（案を作る関数、`demand_method` の読み書き）・`case_actions.py`・`compare_screen.py`・`compare_view_model.py`（複製元の条件の表示、② の方式の表示）、新しいテスト 1 ファイル（`tests/conftest.py` に 1 行）。**道具 B（`tools/gen_demand_from_measure_log.py`）・`tools/compare_measure_logs.py`・既存の整数検査は変えない。** M02 は作らない。
- 守ること：**`commit_msgNNN.txt` は作らない。`git commit` もしない。** 画面は tkinter と matplotlib だけ（Stand Alone の Windows PC 前提）。既存の画面の見出し・数字・操作・golden を変えない。需要の計算は道具 B に任せ、画面側に別の計算規則を作らない。

## 0. 最初に調べる（実装の前。報告書の最初に書く）

1. 化粧品の施策の記録の例（段 B の付録）が、製品×販路ごとにどの `measure_id`・版・根拠の種類の書き方か。画面の入力から**同じ行**を組み立てる規則（ID の付け方、行の並び順）。バイト一致に効く順序・書式を確認する。
2. 「入力で作れる製品×販路の組」を、モデルのどのファイルから出すか（道具 B が受け付ける組と一致させる）。
3. 案を作る処理（複製 → `set_measure_log` → `demand_method` 書き込み）を、失敗時に案ごと消す方法（`copy_case` で作った案ディレクトリの後始末。削除が許可されない環境でも動く方法）。
4. `inputs.demand_method` が複製で写ること、実行の hash に入らないこと（U0 §3）を、実物で再確認。
5. 影響が設計書の想定を超えて広い場合は、実装の前に止めて、影響範囲と案を報告する。

## 1. 作るもの
設計書 §3 のとおり（「需要の最初の案を作る…」ダイアログ、複製元の条件の表示、書かない確認、保存、② の方式の表示と説明の後からの変更）。

## 2. 止める条件
- 道具 B の検査に当たる入力：行・値・直し方を出して保存しない。
- 複製元が実行中、または `demand_source` が止める案：作らない。
- 既存の動き・見出し・数字を変えないと実現できないと分かったとき：変えずに、報告書に理由と案を書く。

## 3. 受入
設計書 §4 の 1〜8。**1（バイト一致）は固定の検査としてテスト化する。**

## 4. 報告
`docs/development/WOM_DemandPlanning_StepU1_Report.md` に、調べた結果・作ったもの・受入の結果・申し送り（止める理由と分けて）・大杉さんの Windows 確認手順書を書く。実行したテストのコマンドと結果を載せる。
