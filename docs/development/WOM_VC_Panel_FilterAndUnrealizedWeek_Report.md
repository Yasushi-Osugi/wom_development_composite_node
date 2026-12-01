---
handoff:
  case_id: VC-PANEL-SMALL-FIX
  task_id: vc-panel-filter-state-and-unrealized-week
  role_from: implement         # Code君
  role_to: owner               # 大杉さん
  start_sha: 60692e6
  request: requests/RequestLetter_VC_Panel_FilterAndUnrealizedWeek_to_CodeKun.md（v0.1）
  acceptance: "S1〜S4（§2）"
  status: "実装済み。S1〜S4 合う。S1・S2 は大杉さんが実機で確かめた（2026-12-01）"
  open_items:
    - "実機の確認は済み（S1・S2）。Claude君が HANDSON_Ep1_OnWOM.md の「画面では見られないこと」を直す"
  stop_reasons: []
  next: owner
---

# 報告：Value Chain の画面の小さな直し — 効かない絞り込みを押せなくする、未実現利益の一覧で週を選ぶ

- 依頼書：`requests/RequestLetter_VC_Panel_FilterAndUnrealizedWeek_to_CodeKun.md`（v0.1）
- 着手時の SHA：`60692e6`
- 変えたもの：`wom/gui/valuechain_panel.py`、テスト `tests/test_valuechain_panel_unrealized.py`（新規）、`tests/conftest.py`（領域の表に 1 行）。計算（`wom/valuechain`）・エンジン・PPC・正式なサンプル・golden は変えていない

## 1. 直したこと

### 1.1 効かない絞り込みを押せなくする

- Tk に依らない関数 `filter_state(view)` を足した。V1 は法人・ノードとも押せる、V2 は法人だけ、V3 はどちらも押せない（依頼書 §1.1 の表）。
- `_refresh()` で、押せない絞り込みを灰色（`disabled`）にする。選んでいた値は残す。説明の行の先頭に「連結（V3）では法人・ノードの絞り込みは使えません」（V2 では「法人（V2）ではノードの絞り込みは使えません」）を出す。
- 絞り込みは、押せるときだけ表に当てる（前と同じ挙動。V1 に戻すと、残しておいた値で絞り込む）。

### 1.2 未実現利益の一覧で週を選ぶ

- 一覧を作る部分を、Tk に依らない関数 `unrealized_table(views, week_index, report_idx, labels, hq, common)` に切り出した。
- 左の表で行（週）を選んでからボタンを押すと、その週の週末の **lot** と **未実現利益** の 2 列（「lot（2028-W28 末）」「未実現利益 2028-W28 末（JPY）」）を左に足す。今の列（最後の週末・期首）は残す。一覧の題に「選んだ週 2028-W28 末を左に。」と書く。
- 行を選んでいなければ、前と同じ一覧。

## 2. 合格の条件

| # | 条件 | 結果 | 根拠 |
|---|---|---|---|
| S1 | §1.1 の表のとおりに押せる・押せない。説明の行が出る。V1 に戻すと絞り込みが効く | 合う | テスト `test_filter_state_follows_the_view`。画面を出さずにパネルを作って動かした確かめ（§3） |
| S2 | 2028-W28 の行を選んでボタンを押すと、2028-W28 末の列に、販社・クリーム・船の上 20 lot・1,449,600 円 | 合う | テスト（2028-W28・W29）と、パネルの行を選んでボタンを押した確かめ（§3） |
| S3 | 行を選ばないときの一覧が今と同じ | 合う | テスト `test_no_chosen_week_is_the_list_as_before`（前のコードをテストの中に置いて、同じ表になることを確かめた） |
| S4 | `valuechain_panel.py` とテストだけが変わる。`--changed` が通る | 合う | `git status` は `wom/gui/valuechain_panel.py`・`tests/conftest.py`（新しいテストのファイルの 1 行）・新しいテストと本報告書だけ。`--changed` 546 passed・0 failed（§5） |

## 3. 確かめたこと

**テスト**（`tests/test_valuechain_panel_unrealized.py`、5 件 passed、約 20 秒）：化粧品の正式なサンプルを推奨のプラグインの組で計画し、GUI と同じ `build_ledger` で台帳を作って確かめる（画面は出さない）。

| 確かめたこと | 結果 |
|---|---|
| 絞り込みの押せる・押せない（V1・V2・V3）と説明の文 | 依頼書 §1.1 の表のとおり |
| 2028-W28 末：販社・クリーム・`WH_JP_Released->DC_SG` | 20 lot・1,449,600 円 |
| 2028-W29 末：同じ区間 | 20 lot・1,449,600 円。`DC_SG->SG_EC` は 2 lot・144,960 円（第 1 章の照合の報告 §3 と同じ） |
| 選んだ週の列が今の列の左 | そのとおり |
| 期首 2026-W53 末の合計、2029-W52 末の合計 | 1,723,680 円、0 円 |
| 行を選ばないときの一覧 | 前のコードの一覧と同じ |

**パネルを動かした確かめ**（画面は隠したまま。作業用のスクリプトで、リポジトリには置いていない）：

- 法人 `E_SG`・ノード `SG_EC ③` を選んでから V3 → V2 → V1 と切り替えた。
  - V3：法人・ノードとも灰色、説明の行の先頭に V3 の文。
  - V2：法人だけ押せる、V2 の文。
  - V1：両方押せる、説明の行に絞り込みの文は無い。
  - 選んだ値は 3 つの表示で残り、V1 では絞り込んだ値（2027-W44 の売上 2,023,080）が出た（V3 の同じ週は 7,068,360）。
- 表で 2028-W28 の行を選んでボタンを押すと、題に「選んだ週 2028-W28 末を左に。」が付き、`E_SG`・`COS_Cream`・`WH_JP_Released->DC_SG` が 20 lot・1,449,600 円で出た。

**実機の確認（大杉さん、2026-12-01）**：S1 の画面の写し 3 枚（化粧品の正式なサンプル、計画 ID `20261201-231128.030-fe94d9__cosmetics-sg-th-2027-2029`）。V1（法人 `E_SG`・ノード `SG_EC ③`）は両方押せて、絞り込んだ表（2027-W01 の売上 1,228,200）。V2 はノードだけ灰色で、説明の行の先頭に「法人（V2）ではノードの絞り込みは使えません」。V3 は法人・ノードとも灰色（値は残ったまま）で、「連結（V3）では法人・ノードの絞り込みは使えません」。S2 も写し 1 枚で確かめた：V3 の表で 2028-W28 の行を選んで「未実現利益」を押すと、題に「選んだ週 2028-W28 末を左に。」が付き、左の列「lot（2028-W28 末）」「未実現利益 2028-W28 末」に `E_SG`・`COS_Cream`・`WH_JP_Released->DC_SG` が 20・1,449,600、`DC_SG->SG_EC` が 2・144,960 で出た（ほかに店舗の在庫 `SG_Store` 6・434,880 なども）。一覧の窓は画面の右端より広く、右側の今の列は窓を広げるか横に送って見る。

## 4. 実機で確かめる手順（大杉さん）

1. `python -m main` で起動し、`data/sample/cosmetics-sg-th-2027-2029` を Load Model Folder で読む（推奨のプラグインの組に合う）。Run Planning Engine を押し、Management の「Value Chain」の表示を待つ。
2. 法人を `E_SG`、ノードを `SG_EC ③` にしてから V3 を選ぶ。法人・ノードが灰色になり、説明の行に「連結（V3）では…」が出る。V2 ではノードだけ灰色。V1 に戻すと `E_SG`・`SG_EC` で絞り込んだ表になる。
3. 左の表で 2028-W28 の行をクリックしてから、隅の「未実現利益」ボタンを押す。一覧の左に「lot（2028-W28 末）」「未実現利益 2028-W28 末（JPY）」の列が出て、`E_SG`・`COS_Cream`・`WH_JP_Released->DC_SG` が 20・1,449,600。
4. 行の選択を外して（同じ行を Ctrl ＋クリック）ボタンを押すと、前と同じ一覧（最後の週末と期首だけ）。

## 5. テストの段

`python -m tools.quick_check --changed`：領域 gui・ppc・public、546 passed・3 skipped・0 failed（1,016 秒）。

## 6. 続き：未実現利益のボタンの名前を、選んだ週に合わせる（2026-12-01）

- 依頼書：`requests/RequestLetter_VC_Panel_UnrealizedButtonLabel_to_CodeKun.md`（v0.1）。着手時の SHA `a84bf8c`
- 変えたもの：`wom/gui/valuechain_panel.py`、テスト `tests/test_valuechain_panel_unrealized.py`（2 件を足した）

### 6.1 直したこと

- 画面に依らない関数 `unrealized_button_label(views, week_index, labels, hq)` を足した。週を選んでいれば、その週の週末の未実現利益の合計（`views["unrealized"]` のその週の `unrealized_hq` の和＝一覧のその週の列と同じ出どころ）と、未評価の lot があればその数。週を選んでいなければ、前と同じ最後の週末の残高。
- 左の表で行を選ぶ・外す（`<<TreeviewSelect>>`）と、ボタンの名前を作り直す。
- 表を作り直すとき（`_refresh()`：表示・期間・通貨・法人・ノードの切り替え、新しい計画の表示）は、行の選択を外して最後の週末の名前に戻す。通貨は前と同じ HQ の報告通貨。

### 6.2 合格の条件

| # | 条件 | 結果 | 根拠 |
|---|---|---|---|
| S1 | 2028-W28 の行を選ぶと「未実現利益（2028-W28 末）＜合計＞ JPY」で、一覧の 2028-W28 の列の合計と同じ | 合う | テスト `test_button_label_chosen_week_equals_the_list_column_total`。パネルを動かした確かめ：5,907,360 JPY、一覧の列の合計も 5,907,360 |
| S2 | 選択を外す・表を作り直すと「未実現利益（2029-W52 末）0 JPY」に戻る | 合う | テスト `test_button_label_without_a_chosen_week_is_the_last_week_end`。パネルで、選択を外したとき・期間を累計に変えたときに戻った（表の選択も外れる） |
| S3 | テストと `quick_check --changed` が通る | 合う | §6.3 |

パネルを動かした確かめは、前回と同じく画面を隠したままの作業用のスクリプト（リポジトリには置いていない）：起動時「2029-W52 末 0 JPY」→ 2028-W28 を選ぶ「2028-W28 末 5,907,360 JPY」→ 外す「2029-W52 末 0 JPY」→ もう一度選ぶ「2028-W28 末 5,907,360 JPY」→ 期間を累計に変える「2029-W52 末 0 JPY」。

### 6.3 テストの段

`tests/test_valuechain_panel_unrealized.py` 7 件 passed。`python -m tools.quick_check --changed`：領域 gui・ppc、490 passed・3 skipped・0 failed（611 秒）。

**実機で確かめる手順（大杉さん）**：化粧品のサンプルで計画した後、Value Chain の左の表で 2028-W28 の行をクリックし、隅のボタンが「未実現利益（2028-W28 末）5,907,360 JPY」になることを見る。押した一覧の 2028-W28 の列の合計と同じ。同じ行を Ctrl ＋クリックで外すか、期間・表示を切り替えると「2029-W52 末 0 JPY」に戻る。

| 版 | 日付 | 内容 |
|---|---|---|
| v0.1 | 2026-12-01 | 初版 |
| v0.2 | 2026-12-01 | §6 を足した（未実現利益のボタンの名前を選んだ週に合わせる） |
