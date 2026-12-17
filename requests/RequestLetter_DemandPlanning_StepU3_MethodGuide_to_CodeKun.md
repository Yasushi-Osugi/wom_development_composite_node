---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepU3-method-guide
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "着手時の HEAD の SHA を記録"
  acceptance:
    ref: "設計書 §7（1〜11）"
  status: "v0.3（GPT君・GPT-MC君のレビュー反映済み）。Code君へ渡せる"
  stop_reasons: []
  next: review
---

# Request Letter：需要計画 段 U3 — 需要の作り方（方式）を案内する

- 宛先：Code君／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-17）／版：v0.3（GPT君のレビュー R1〜R4 と追加 2 点、GPT-MC君の業務確認 4 点を反映。`docs/design/drafts/WOM_DemandPlanning_StepU3_RequestReview_v0.1.md`）
- 設計：`requests/WOM_DemandPlanning_StepU3_MethodGuide_v0.1.md`（§2 決めたこと、§3 利用者が見るもの、§4 条件表、§5 文言、§6 作るもの、§7 受入）。根拠：`docs/design/drafts/WOM_DemandPlanning_UpperArchitecture_Draft_v0.1.md` §5・§8、`docs/design/drafts/WOM_DemandPlanning_M01M02_BusinessReview_v0.1.md`、前段の報告 `docs/development/WOM_DemandPlanning_StepU1_Report.md`・`StepU2_Report.md`。
- 範囲：新しい `wom/cockpit/method_guide.py`（規則と文言のデータ、判定の純粋な関数）、`compare_screen.py`（ダイアログ）、`case_actions.py`・`cases.py`（`inputs.demand_method.selection` の保存・複製と、U1・U2 の保存・確認印への追加）、`compare_view_model.py`（② の表示）、新しいテスト（`tests/conftest.py` に行）。**道具 B・比較の道具・実行の段・保護対象のコア・golden・需要の計算は変えない。**
- 守ること：**`commit_msgNNN.txt` は作らない。`git commit` もしない。** 画面は tkinter と matplotlib だけ。既存の見出し・数字・操作を変えない。**ファイルは LF のまま（保存の前に確認）。** 点数・適合度・順位・業種名による自動決定・AI による分類は作らない。画面に需要の計算規則を持たせない。

## 0. 最初に調べる（実装の前。報告書の最初に書く）

1. 「需要の最初の案を作る…」のダイアログ（U1・U2）の作り（表の行・初期値の入れ方・保存の組立・確認印）と、案内からの初期値の受け渡しの方法。
2. `inputs.demand_method`（U1・U2）に `selection` を足す場所と、複製・表示・保存の失敗時の戻し・確認印・`input_hashes` に入らないことの確認。
3. `cpu_size` を案のモデルから読む方法（U2 の必須読み込みの再利用）と、無いときの表示。
4. 文言を 1 か所のデータに置く形（直したら版を上げる）と、判定関数を画面から切り離す形。
5. **未選択の扱い（R2）**：`entry_method` が空欄を M01 として扱う現行の動きを変えずに、案内から入った案だけ「未選択の組が残る間はプレビュー・保存に進めない」を足す方法。
6. **値の性質の受け渡し（R3）**：案内の答え（仮定・推計・実績）から、U2 の `*_nature` の初期値を入れる方法と、案内の回答と異なる性質を採用するときの確認・記録（出所・算出方法・対象期間・変更理由。確認の操作だけで仮定は観測にならない）。**あわせて、問 2 の評価範囲を `scope` へ受け渡し、複製元と異なるときの差の表示・確認、案内と異なる範囲を採用したときの記録を調べる。**
7. **`selection` の保存と未適用（R4）**：複製元・対象の組に加えて、**同じ複製元で `cpu_size` が変わった場合も**未適用にする。`build_m01_case` で事業の記録を組み立て直す処理、確認印、② の表示、複製元・対象の組が変わったときの「未適用」の判定を、一つの仕様としてつなぐ方法。採用方式を最終入力から記録し、`selection` の書き換えで変えられないこと。
8. **小さな画面の整え**：U2 の N9・N11・N6・N14 の現状と、表示だけで直せる範囲。
9. 影響が設計書の想定を超えて広い場合は、実装の前に止めて、影響範囲と案を報告する。

## 1. 作るもの
設計書 §6 のとおり。条件表（§4）と文言（§5）は、レビューで直る可能性があるので、**データとして 1 か所に置き、判定のコードに文言を埋め込まない。**

## 2. 止める条件
- 案内が作業のファイルを変える形になるとき（案内は何も書かない）。
- 既存の動き・見出し・数字・U1・U2 の出力を変えないと実現できないと分かったとき：変えずに、報告書に理由と案を書く。

## 3. 受入
設計書 §7 の 1〜11。**1（条件表の全行）と 11（GPT君の追加の例）は純粋な関数・保存の試験にする。**

## 4. 報告
`docs/development/WOM_DemandPlanning_StepU3_Report.md` に、調べた結果・作ったもの・受入の結果・申し送り（止める理由と分けて）・大杉さんの Windows 確認手順書を書く。実行したテストのコマンドと結果を載せる。
