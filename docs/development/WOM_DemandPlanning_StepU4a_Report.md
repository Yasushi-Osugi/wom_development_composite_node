---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepU4a-pretrial-fixes
  role_from: implement         # Code君
  role_to: review              # 大杉さん（Windows 確認）
  target_commit: "8de5415019988b3b8236af3502a818b8fdc400e3"
  acceptance:
    ref: "依頼書 §3（1〜4）／設計書 §12（H1 確認・H2・H3）"
  status: "実装・自動の受入（1〜4）済み。Windows 確認（H2・H3 の画面）は大杉さん"
  stop_reasons: []
  next: owner-windows-check
---

# 報告書：需要計画 段 U4a — 初見の人の試行の前に入れる、小さな修正

- 依頼：`requests/RequestLetter_DemandPlanning_StepU4_PreTrialFixes_to_CodeKun.md`（v0.1）／設計：`requests/WOM_DemandPlanning_StepU4_FirstUserCheck_v0.1.md`（§8・§12）
- 着手時の HEAD：`8de5415019988b3b8236af3502a818b8fdc400e3`／作業ブランチ：`wom-v1r6m0_BS-SEAF`
- 付録：`docs/development/WOM_DemandPlanning_StepU4a_appendix/`（`make_screens.py`・`reproduce.json`・`screens/` の写真 5 枚）
- 範囲：H1 の確認、H2、H3 の 3 点だけ。判定・条件表・需要の計算・道具 B・golden・保護対象のコアは変えていない。案内の答えの自動保存（H1）、結果の表示の作り替え（H5）、画面の大きさの作り直し（H4・H7）は作っていない。
- `commit_msgNNN.txt` は作っていない。`git commit` もしていない。作業の前からあった `docs/development/WOM_DemandPlanning_StepD1_appendix/` の 4 ファイルの変更には触れていない。ファイルはすべて LF。

## 0. 最初に調べた結果（実装の前）

| # | 調べたこと | 結果 | 取った形 |
| :- | :- | :- | :- |
| 1 | H1：保存した `selection` は、作業を開き直した後・複製した案でも ② に出るか | 記録は `case.json` の `inputs.demand_method.selection` にあり、② は選ぶたびに `case.json` を読み直す（`compare_view_model.demand_method_lines` → `method_guide.selection_lines`）。複製は `case.json` をそのまま写す。U3 のテストは、複製で `selection` が同じになること（`test_selection_is_kept_copied_and_not_hashed`）と、② の文（`test_selection_cannot_change_the_adopted_method`、`test_screen_guide_to_case`）を確かめていたが、**新しく開いた画面で、保存した案と複製した案の ② を読む**テストは無かった。記録が失われる経路は見つからなかった | テストを 1 つ足した（`test_u4a_h1_selection_after_reopen_and_copy`）。案内の答えの自動保存は作らない（案内の答えは、案を保存したときだけ `selection` に残る。U3 のまま） |
| 2 | H2：方式の違い（`kind: method`）で理由が空欄のときの代用 | `method_guide.check_selection` が、組ごとの理由が空欄なら事業の記録の「選んだ理由」を写し、`reason_from: "事業の記録の「選んだ理由」"` を付けていた（確かめは無し）。画面（`compare_screen._draw_guide_state`）は「方式の理由を空欄にすると事業の記録の「選んだ理由」を記録する」と書くだけ。② は理由の文だけを出していた（代用かどうかは出ない）。確認印（`case_actions._m01_token`）は案内の状態（`guide`、記録を含む）と事業の記録の文を材料にしている。`input_hashes` は計算の入力ファイルだけで、`selection` は入らない | 確かめの記録は案内の状態（`guide["records"]`）に置く。確認印の材料に既に入るので、確かめ・理由を変えると確認印は自動で無効になる。`input_hashes` は触らない |
| 3 | H3：N9（使わない欄は入力できない）の見た目 | `_dlg_m01` の `lock` が、使わない欄を `disabled` にするだけ（灰色）。文字の説明は無い。値は残り、確かめ・保存には空欄で送る（`rows`） | `lock` が、組ごとに「この方式では計算に使いません：…」の文字を出す（灰色は補助）。入力不可・空欄で送る動きは変えない |
| 4 | 影響の広さ | 変えるのは `method_guide.py`（確かめの判定と ② の文）、`compare_screen.py`（確かめの欄・使わない欄の文字）、`cases.py`（後から組ごとの理由を書いたとき、代用の記録を外す 1 行）。`case_actions.py`・`compare_view_model.py` は変えない。U3 のテストのうち、方式の違いを保存する 1 つは期待が変わる（確かめが要る） | 依頼の範囲内。止める条件には当たらない |

## 1. 作ったもの

### 1.1 H2：方式を変えた理由を、組ごとに本人が確かめる（`wom/cockpit/method_guide.py`・`compare_screen.py`・`cases.py`）

- 案内の候補と違う方式を採用した組（`kind: method`）は、その組の理由を書くか、**「この理由（事業の記録の「選んだ理由」）は、この組にも当てはまる」**にチェックする。どちらも無い組があると、確かめ（書かない）も保存も止まる。
  - 止まるときの文：「組ごとの方式の理由が空欄で、事業の記録の「選んだ理由」がこの組にも当てはまることを確かめていません：COS_Serum:SG_EC の方式：案内 M02 → 入力 M01（確かめは、この組・採用した方式・理由の本文に結び付く。どれかを変えたら確かめ直す）。直し方：組ごとの理由を書くか、「…この組にも当てはまる」にチェックする」
  - 組ごとの理由を書いた組には、確かめは要らない（チェックの欄は出るが、見ない）。
- **確かめは 3 つに結び付く**：`method_guide.common_reason_binding(組, 採用した方式, 共通の理由の本文)` を `guide["records"][id]["confirmed"]` に置く。`common_reason_confirmed` が、今の組・方式・本文と一致するときだけ有効とみなす。どれかが変わったら無効になる（古い確かめのまま保存しない）。
  - 画面では、事業の記録の「選んだ理由」を打ち変えると、その場でチェックが外れる（`sync_confirms`。保存のボタンも使えなくなる）。方式を変えると案内の欄が描き直され、一致しない確かめは外れて見える。
  - 共通の理由が空欄なら、チェックしても代用できない。
- **二つを区別した**：
  - (a) 計算の入力の hash（`input_hashes`）：理由・確かめの記録は `selection` にあり、計算の入力ではないので変わらない（再実行は求めない）。
  - (b) 保存前の確認印：確かめ・理由は確認印の材料（案内の状態と事業の記録の文）に入るので、変えると確認印は無効になり、「需要を確かめる（書かない）」の取り直しを求める。
- 記録：該当の行に `reason`（代用した本文）・`reason_from: "事業の記録の「選んだ理由」"`・`reason_confirmed: true`。複製で写る。② は「理由は事業の記録の「選んだ理由」で、この組にも当てはまると確かめた」と出す。
- 後から組ごとの理由を書いた（`set_selection_texts`）ときは、代用の記録（`reason_from`・`reason_confirmed`）を外す。
- 確かめの記録が無い古い案（U3 で保存した案）は、そのまま読める。② は「理由は事業の記録の「選んだ理由」」とだけ出す（確かめたとは出さない）。

### 1.2 H3：使う値と使わない値を、見て区別できるようにした（`compare_screen._dlg_m01`）

- 組の上の行の右（「範囲」の列の上の空き）に、選んだ方式に合わせて文字を出す。
  - M01 の組：「この方式では計算に使いません：下の行（M02 の欄）」
  - M02 の組：「この方式では計算に使いません：この行の「定常の週販」「値の性質（定常）」」
  - 方式が空欄（案内の未選択）の組：何も出さない。
- 色（茶色の文字・灰色の欄）は補助。入力できない・確かめと保存には空欄で送る・方式を戻すと元の値が見える、の動きは U3 のまま。見出し・数字・操作は変えていない。

### 1.3 H1：テストを 1 つ足した（記録の扱いは変えていない）

- 案内から保存した案と、その複製を、新しく開いた画面で選ぶと、② に「方式の案内（guide-v1…」と「COS_Serum:SG_EC　候補 M02／採用 M02」が出る。案内の答えだけを置くファイルは作業に無い。

## 2. 受入の結果

| # | 観点 | 結果 | 確かめたもの |
| :- | :- | :- | :- |
| 1 | H1：開き直し・複製の後も ② に案内の記録。自動保存は無い | 合格 | `test_u4a_h1_selection_after_reopen_and_copy` |
| 2 | H2：確かめが無ければ止まる。確かめると通り、記録が残り、複製で写る | 合格 | `test_method_other_than_the_guide_is_recorded`（U3 のテストを、確かめが要る形に直した）、`test_u4a_h2_preview_token_and_input_hashes`、`test_u4a_h2_screen_confirmation`、付録 u4a_2・u4a_3・u4a_5 |
| 2 | H2：組・方式・本文のどれかを変えると確かめは無効 | 合格 | `test_u4a_h2_confirmation_is_bound_to_pair_method_and_text`（別の組・別の方式・別の本文、本文の追記）、画面では本文を打ち変えるとチェックが外れる（`test_u4a_h2_screen_confirmation`、付録 u4a_4） |
| 2 | H2：確かめ・理由を変えると確認印が無効 | 合格 | 前の確認印で、理由を変えた案内の状態では保存できない（`test_u4a_h2_preview_token_and_input_hashes`）。画面で本文を変えると保存のボタンが使えなくなる（`test_u4a_h2_screen_confirmation`） |
| 2 | H2：理由・確かめの記録だけの違いでは `input_hashes` が同じ | 合格 | 確かめで代用した案と、組ごとの理由を書いた案（同じ表）の `input_hashes` が同じ。後から理由を書き換えても同じ（`test_u4a_h2_preview_token_and_input_hashes`）。付録：案内なしで同じ表から作った案とも同じ（`reproduce.json` の `same_input_hashes: true`） |
| 2 | H2：確かめの記録が無い古い案が読める | 合格 | `test_u4a_h2_old_case_without_confirmation_reads`（② が読め、複製できる） |
| 3 | H3：使わない欄に「この方式では計算に使いません」の文字。戻すと値が見える。確かめ・保存は U3 と同じ | 合格 | `test_u4a_h3_unused_cells_say_so`（M01→M02→M01→空欄、使わない欄は空欄で送る）、付録 u4a_1 |
| 4 | 既存：U1・U2・U3 のテストと golden 19 が変わらない。LF | 合格 | §5 の表（U3 のテストで期待が変わったのは、方式の違いを保存する 1 件だけ。依頼どおり確かめが要る形にした）。変えたファイルはすべて LF |

## 3. 付録（`docs/development/WOM_DemandPlanning_StepU4a_appendix/`）

`make_screens.py` は、画面の操作のメソッドだけでたどる（写真・入力の道具は U3 の付録のものを使う）。作業は `output/demand_stepU4a/ws`。

| 写真 | 内容 |
| :- | :- |
| `screens/u4a_1_unused_text.png` | H3：COS_Serum:SG_Store だけ M02。その組は「この行の「定常の週販」「値の性質（定常）」」、ほかの組は「下の行（M02 の欄）」を計算に使わないと出る |
| `screens/u4a_2_confirm_common_reason.png` | H2：SG_EC（美容液）が案内 M02 → 入力 M01。理由の欄（任意）と、「この理由（事業の記録の「選んだ理由」）は、この組にも当てはまる」のチェック |
| `screens/u4a_3_stops_without_confirmation.png` | H2：確かめずに「需要を確かめる（書かない）」→ 止まる（文は §1.1） |
| `screens/u4a_4_stale_after_reason_change.png` | H2：確かめて通った後、「選んだ理由」に追記 → チェックが外れ、保存のボタンが使えない |
| `screens/u4a_5_inputs_record.png` | H2：保存した案（C03）の ②。「理由は事業の記録の「選んだ理由」で、この組にも当てはまると確かめた」 |

`reproduce.json`：各組の H3 の文字、止まったときの文、本文を変えた後の状態（チェック外れ・保存不可）、保存した `selection.deviations`（`reason_confirmed: true`）、案内なしで同じ表から作った案（C04）と `input_hashes` が同じこと。

## 4. 大杉さんの Windows 確認の手順（H2・H3 の画面）

起動（U3 の確認と同じ作業。M01 の案 C02 がある）：

```powershell
python -m main --cockpit-compare --ws output\u2_check\ws
```

### 4.1 H3：使わない欄の文字

1. ① で C02 を選び、「需要の最初の案を作る…」を開く。
2. どの組も方式は M01。各組の上の行の右（「範囲」の列の上）に、茶色で「この方式では計算に使いません：下の行（M02 の欄）」が出る。
3. COS_Serum:SG_Store の方式を M02 にする → その組の文字が「この方式では計算に使いません：この行の「定常の週販」「値の性質（定常）」」に変わる。定常の週販は灰色で入力できない（値は見えたまま）。
4. 方式を M01 に戻す → 文字が戻り、M02 の行は入力できなくなる（入れた値は残って見える）。
5. 「取消」で閉じる。

### 4.2 H2：共通の理由を、組ごとに確かめる

1. ① で C02 を選び、「方式の案内…」を開く。
2. 全部の組を「通常週販：仮定値を置いて試す／M02 の 4 項目：資料も仮定値も未準備／(c)」にそろえる。COS_Serum:SG_EC の行だけ「問 1：資料も仮定値も未準備／M02 の 4 項目：仮定値を置いて試す／(a)」にする → 結果は SG_EC が「候補：M02」。
3. 「この結果で、需要の最初の案を作る…へ進む」。SG_EC の方式を **M01** に変える（案内と違う方式）。
4. 案内の欄に「COS_Serum:SG_EC の方式：案内 M02 → 入力 M01　理由（任意）」と、その下に「□ この理由（事業の記録の「選んだ理由」）は、この組にも当てはまる」が出る。
5. 名前と事業の記録（3 つ）を入れ、理由（任意）は空欄のまま「需要を確かめる（書かない）」→ **止まる**（「…この組にも当てはまることを確かめていません…」）。
6. チェックを入れて、もう一度確かめる → 通る。保存のボタンが使える。
7. 事業の記録の「選んだ理由」の末尾に何か書き足す → **チェックが外れ**、保存のボタンが使えなくなる（「入力が変わりました…」）。
8. もう一度チェックを入れ、確かめて、保存する。
9. ② に「案内と違う選択：COS_Serum:SG_EC の方式：案内 M02 → 入力 M01（理由 …。理由は事業の記録の「選んだ理由」で、この組にも当てはまると確かめた）」が出る。
10. （任意）手順 5 で理由（任意）に組ごとの理由を書けば、チェックしなくても通ることを確かめる。

## 5. 実行したテスト

コマンドはすべて `C:\Users\ohsug\anaconda3\python.exe`、`PYTHONIOENCODING=utf-8`。

| テスト | 結果 |
| :- | :- |
| `python -m pytest tests/test_cockpit_method_guide.py -q -p no:cacheprovider`（U3 の 35 件＋U4a の 6 件。U3 の 1 件は確かめが要る形に直した） | 41 passed（51.6 秒） |
| `python docs/development/WOM_DemandPlanning_StepU4a_appendix/make_screens.py` | 写真 5 枚と `reproduce.json`。`same_input_hashes: true`、本文を変えた後 `checked: false`・`save_enabled: false` |
| `python -m tools.quick_check --changed`（領域 allocation・gui・public） | 1047 passed, 3 skipped, failed 0（26 分 5 秒） |
| `python -m tools.quick_check --area golden`（単独で） | 19 passed（golden は変わらない。2 分 41 秒） |

## 6. 申し送り（止める理由ではない）

- H2-a：確かめは、保存のときに代用した**本文を `reason` に写して**残す。保存の後で事業の記録の「選んだ理由」を書き換えても（`set_demand_method_text`）、`selection` の代用の本文と確かめは前の本文のまま残る（確かめたのはその本文だから）。② には両方の文が出る。保存の後の書き換えで確かめを求め直すかは、試行の結果を見て決める。
- H2-b：方式の違いの行に、組ごとの理由を書いた組では、チェックの欄は出たままになる（押しても害は無い）。試行で迷う人がいれば、理由を書いたらチェックを隠す。
- H3-a：文字は組の上の行の右（範囲の列の上の空き）に出す。画面の幅が狭いと、横にスクロールしないと見えない（U3 の N6 の横スクロールで見られる）。画面の大きさの作り直し（H4・H7）は範囲外。
- H3-b：案内で未選択の組（方式が空欄）には文字を出さない（どちらの欄も入力できる状態のため）。
