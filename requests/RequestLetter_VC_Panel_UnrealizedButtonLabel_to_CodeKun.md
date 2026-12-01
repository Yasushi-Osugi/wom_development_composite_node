---
handoff:
  case_id: VC-PANEL-SMALL-FIX-2
  task_id: vc-panel-unrealized-button-label
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "この依頼書の commit 以降の HEAD"
  acceptance:
    ref: "この依頼書 §2"
  status: "試行可能"
  stop_reasons: []
  next: implement
---

# Request Letter：Value Chain の画面の小さな直し（続き） — 未実現利益のボタンの名前を、選んだ週に合わせる

- 宛先：Code君／起草：Claude君（2026-12-01）／版：v0.1
- 範囲：`wom/gui/valuechain_panel.py` とそのテストだけ。計算は変えない
- 背景：直し（`WOM_VC_Panel_FilterAndUnrealizedWeek_Report.md`）で、表で週を選べるようになったのに、隅のボタンの名前は「未実現利益（2029-W52 末）0 JPY」のまま。2028-W28 を選んでいても、ボタンは最後の週末の残高を示し、押すと 2028-W28 の列が出る。名前と中身が食い違って誤読を招く（大杉さんの指摘、2026-12-01）

## 1. 直すこと

- 左の表で週の行を選んだら（`<<TreeviewSelect>>`）、ボタンの名前を **その週の週末の残高の合計** に変える：「未実現利益（2028-W28 末）＜合計＞ JPY」。合計は、未実現利益の一覧のその週の列の合計と同じ値（`unrealized_table` と同じ出どころ）。
- 行の選択を外したとき・表を作り直したとき（表示・期間・通貨・法人・ノードの切り替え、新しい計画）は、今と同じ「報告期間の最後の週末」に戻す。
- 名前の通貨は、今と同じ HQ の報告通貨。

## 2. 合格の条件

| # | 条件 |
|---|---|
| S1 | 2028-W28 の行を選ぶと、ボタンが「未実現利益（2028-W28 末）＜合計＞ JPY」になり、押した一覧の 2028-W28 の列の合計と同じ |
| S2 | 選択を外す・表を作り直すと、「未実現利益（2029-W52 末）0 JPY」に戻る |
| S3 | テスト（ボタンの名前を作る関数を画面に依らずに切り出して確かめる）と `quick_check --changed` が通る |

報告は前回の報告書に節を足すだけでよい。commit メッセージの下書き `commit_msg250.txt`。

| 版 | 日付 | 内容 |
|---|---|---|
| v0.1 | 2026-12-01 | 初版 |
