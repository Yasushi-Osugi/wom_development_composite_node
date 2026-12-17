---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepU4a-pretrial-fixes
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "着手時の HEAD の SHA を記録"
  acceptance:
    ref: "設計書 §12（H1 確認・H2・H3）"
  status: "v0.1（起草。大杉さんの確認後に Code君へ渡す）"
  stop_reasons: []
  next: review
---

# Request Letter：需要計画 段 U4a — 初見の人の試行の前に入れる、小さな修正

- 宛先：Code君／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-17）／版：v0.1
- 設計：`requests/WOM_DemandPlanning_StepU4_FirstUserCheck_v0.1.md`（§8 申し送りの扱い、§12 受入の観点）。前段：U3 の設計 `requests/WOM_DemandPlanning_StepU3_MethodGuide_v0.1.md`、報告 `docs/development/WOM_DemandPlanning_StepU3_Report.md`（H1〜H7）。試行キット（参考）：`docs/design/drafts/WOM_DemandPlanning_StepU4_TrialKit_v0.1.md`
- 範囲：**H1 の確認（読むだけ。足りなければテストの追加）、H2（方式を変えた理由の確認）、H3（使わない欄の表示）の 3 点だけ。** `wom/cockpit/method_guide.py`、`compare_screen.py`、必要なら `case_actions.py`・`compare_view_model.py` と、新しいテスト（`tests/conftest.py` に行）。判定・条件表・計算・道具 B・golden・保護対象のコアは変えない。案内の答えの自動保存、結果の表示の作り替え（H5）、画面の大きさの作り直し（H4・H7）は**作らない**（試行の結果を見て別に依頼する）。
- 守ること：**`commit_msgNNN.txt` は作らない。`git commit` もしない。** 画面は tkinter と matplotlib だけ。既存の見出し・数字・操作を変えない。**ファイルは LF のまま（保存の前に確認）。** 作業の前からある `docs/development/WOM_DemandPlanning_StepD1_appendix/` の 4 ファイルの変更には触れない。
- 呼び名：本書の U4 は需要計画（DemandPlanning）の段。`BSSEAF_Cosmetics_…_U4` の系統とは別。

## 0. 最初に調べる（実装の前。報告書の最初に書く）

1. **H1**：案に保存した `selection` は、作業を開き直した後も ② の「需要の作り方」に出るか。複製した案でも出るか（U3 のテストが既に覆っていれば、その名前を書くだけでよい）。足りない場合だけテストを足す。**案内の答えの自動保存は作らない。**
2. **H2**：`method_guide.deviations`・`check_selection` で、方式の違い（`kind: method`）の理由が空欄のとき、事業の記録の「選んだ理由」を代用している箇所（`reason_from`）と、画面でそれを見せている箇所。
3. **H3**：N9 で使わない欄を入力不可にした実装（`compare_screen.py`）。見た目の区別（色・文字）が今どうなっているか。
4. 影響の広さ。想定の範囲を超えるなら、止めて報告する。

## 1. 作るもの

### 1.1 H2：方式を変えた理由を、組ごとに本人が確認する

- 案内の候補と違う方式を採用した組（`kind: method`）で、その組の理由が空欄のとき、今は共通の「選んだ理由」を代用している。**代用するなら、その共通の理由がこの組にも当てはまると、本人が組ごとに確認した記録を要求する**（組ごとのチェックなどで確認。画面の見出しは「この理由は、この組にも当てはまる」など、読んで意味が分かる文）。
- 確認がない組があるときは、確かめ・保存に進めない（理由を組ごとに書く場合は、確認を要求しない）。
- 記録：`selection.deviations` の該当の行に、確認した事実が残るようにする（例：`reason_from: "事業の記録"` と `reason_confirmed: true`）。複製で写る。説明・理由の文だけを変えても再実行を求めない（`input_hashes` が同じ）。
- 既存の保存済みの案（確認の記録がないもの）を開いたとき、読めなくならない（そのまま表示する）。

### 1.2 H3：使う値と使わない値を、見て区別できるようにする

- U1・U2 の案作成の表で、選んだ方式では計算に使わない欄（M01 の組の M02 の行、M02 の組の「定常の週販」「値の性質（定常）」）に、**「この方式では計算に使いません」と分かる表示**を付ける（行の注記、欄の文字色など。どちらか一方でよい）。
- 方式を戻したとき元の値が見える挙動は変えない。確かめ・保存には、使わない欄は空欄で送るままにする。

## 2. 止める条件

- H2 の確認の追加が、既存の `input_hashes`・確認印・複製の動きを変える設計に見えるとき。
- 判定・条件表・golden・道具 B を変えないと実現できないとき。
- H1 で、保存済みの記録が失われる経路が見つかったとき（これは直す。範囲を広げる前に報告する）。

## 3. 受入

1. **H1**：保存した案を開き直す・複製すると、② に案内の記録が出る（テスト）。案内の答えの自動保存は作られていない。
2. **H2**：候補外の方式を採用した組で、組ごとの理由が空欄のとき、確認がなければ確かめ・保存に進めない。確認すると進め、記録が残り、複製で写る。理由・説明だけを変えても `input_hashes` が同じ。確認の記録がない古い案が読める。
3. **H3**：方式を M01／M02 に切り替えると、使わない欄が分かる表示になり、方式を戻すと値が見える。確かめ・保存の結果は U3 と同じ。
4. **既存**：U1・U2・U3 のテストと golden 19 が変わらない。LF のまま。

## 4. 報告

`docs/development/WOM_DemandPlanning_StepU4a_Report.md` に、調べた結果・作ったもの・受入の結果・申し送り（止める理由と分けて）・大杉さんの Windows 確認手順書（H2・H3 の画面）を書く。実行したテストのコマンドと結果を載せる。
