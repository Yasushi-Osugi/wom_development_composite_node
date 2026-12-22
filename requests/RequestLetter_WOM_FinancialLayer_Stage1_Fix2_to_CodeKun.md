---
handoff:
  case_id: FIN-L1-003
  task_id: financial-layer-stage1-fix2-total-fund-limit
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "この依頼書の commit 以降の HEAD（着手時の SHA を記録）"
  knowledge_used:
    - id: GPT-MC君の独立確認
      version: "v0.1（読取 SHA b7fb3f3）"
      applicability: "docs/design/drafts/WOM_FinancialLayer_Stage1_GPTMC_IndependentReview_v0.1.md §4.2・§8.1 S2"
    - id: 設計書
      version: "v0.6（2026-12-22 に S1・S2 を反映）"
      applicability: "requests/WOM_Financial_Layer_Design_Request_v0.6.md §4.1"
  acceptance:
    ref: "この依頼書 §3"
  status: "試行可能"
  open_items: []
  stop_reasons: []
  next: implement
---

# Request Letter：財務層 第 1 段の直し その 2 — 資金枠を「総資金枠（期首資金を含む）」に統一する

- 宛先：Code君（Claude Code、Windows）／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-22）／版：v0.1
- 作業フォルダ：`C:\Users\ohsug\WOM_V0R2M1_new_cockpit\wom-v1r6m0_BS-SEAF`
- 範囲：`wom/finance/`（cash・overlay・params の表示名）、`tools/finance_cash.py`、`wom/cockpit/compare_view_model.py`・`compare_screen.py`、テスト、報告への追記
- 保護対象のコア・golden・P0 は触らない。最後のテストは `--changed` だけ

## 一言で

**資金枠を「この事業に使える、期首資金を含む総額」と定め、判定・余裕・グラフの基準線をその意味にそろえてください。** 今は、追加必要資金 F と資金枠を直接比べているので、期首資金があると期首資金を二重に使って「足りる」と出ます。

## 0. 決定（2026-12-22、大杉さん。GPT-MC君・GPT君の推奨）

| 一言で | 内容 |
|---|---|
| 資金枠は期首資金込みの総額 | 表示名は「**総資金枠（期首資金を含む）**」。記号 T。期首資金 B_open は T の内数 |
| 追加で使える額 | T − B_open |
| 判定 | 「T − B_open ≧ F」なら枠の内、そうでなければ枠を超える。余裕 ＝ (T − B_open) − F（負なら不足額） |
| 整合の検査 | T < B_open なら計算はするが判定はせず、理由（「総資金枠が期首資金より小さい」）を出す |
| グラフの基準線 | 累積 CF の線には M − T、手元資金残高（期首資金を含む）の線には M − (T − B_open)。凡例に式の意味を書く |
| 期首資金 0 のとき | 判定・余裕・線の位置は今と同じ値（演技の 3 案の比較値は変わらない） |

前提の鍵の名前（今の資金枠の鍵）は変えなくてよい。表示名・説明・`fin_summary.csv` の列の意味を改める。既存の作業の前提の値は、そのまま総資金枠として読む（演技の作業は期首資金 0 なので値は変わらない）。

## 1. 直すところ

1. `wom/finance/cash.py`：資金枠の判定と余裕の式（今は `credit_margin = 資金枠 − F`）を §0 の式に。`additional_capacity`（T − B_open）の列を足す。
2. `wom/finance/overlay.py`・`tools/finance_cash.py`：グラフの基準線を §0 のとおりに。縦軸が累積 CF か手元資金残高かで線の位置を変える。
3. 画面：② の「資金の前提…」の入力名、③ の資金タブの比較表（総資金枠・追加で使える額・余裕）、前提の欄、注意書きの文。
4. `fin_summary.csv`・`fin_scope.csv` の列名・説明。

## 2. 触らないもの

最大持出・残高・照合・販促後の谷の計算、他の区画、既存の受入の期待値（期首資金 0 のもの）。

## 3. 受入

| ID | 内容 |
|---|---|
| G1 | 反例：GPT-MC君の MC03A（期首資金 300,000・最大持出 1,000,000・M 0）に総資金枠 800,000 を与えると、追加で使える額 500,000、F 700,000、余裕 −200,000、判定「枠を超える」 |
| G2 | 同じ例で総資金枠 1,000,000：追加で使える額 700,000、余裕 0、判定「枠の内」 |
| G3 | 総資金枠 200,000（期首資金 300,000 より小さい）：判定をせず理由が出る |
| G4 | グラフの基準線：期首資金 0 では今と同じ位置。期首資金 300,000・M 0・T 800,000 で、累積 CF の図は −800,000、手元資金残高の図は −500,000 に線が出る |
| G5 | 演技の作業（C02・C03・C04、期首資金 0、資金枠 5,000,000）の比較表の値が直す前と同じ（余裕 C03 ＝ 5,000,000 − 2,267,040 ＝ 2,732,960） |
| G6 | 画面と道具の出力（`fin_summary.csv`）が全件一致（T15 の拡張） |
| 最後 | T01〜T17・F1〜F5 が通る。`--changed` と `tests/test_no_real_names.py` が通る |

## 4. 報告

`docs/development/WOM_FinancialLayer_Stage1_Report.md` に「直し その 2」の節を足す。G1〜G6 の結果、止める理由と申し送り。コミットはしない。
