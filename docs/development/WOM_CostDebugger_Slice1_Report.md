---
handoff:
  case_id: COST-DEBUGGER
  task_id: cost-debugger-slice1-one-lot-breakdown
  role_from: implement         # Code君
  role_to: owner               # 大杉さん
  target_commit: "7ac2b29（着手時の HEAD）"
  acceptance:
    ref: "requests/RequestLetter_CostDebugger_Slice1_OneLot_to_CodeKun.md §5"
  status: "実装済み・試験は緑。実機で確認済み（大杉さん、2026-12-05）"
  stop_reasons: []
  next: owner
---

# 報告：Cost Debugger 段 1 — 1 箱の物流・原価・法人別粗利益・連結粗利益を 1 画面で

- 依頼書：`requests/RequestLetter_CostDebugger_Slice1_OneLot_to_CodeKun.md`（v0.2）／設計：`requests/WOM_CostDebugger_OneLot_Design_v0.1.md`
- 実装：Code君（2026-12-05）。着手時の HEAD `7ac2b29`

## 一言で

Value Chain の画面の右上に **Lot_ID の欄と「1 箱をたどる」** を足しました。Lot_ID を入れて Enter（またはボタン）で Cost Debugger のウィンドウが開き、① 旅程・② 原価の積み上がり・③ 法人別と連結の粗利益（答え合わせ）・④ 週末の残高・⑤ 試算の損益・⑥ 課税価格・⑦ 明細が出ます。数字は GUI が作る台帳の明細そのもので、新しい計算はしていません。

![Cost Debugger（公式 EC の箱。⑦ で W26 の加工費の行を選んだところ）](WOM_CostDebugger_Slice1_screen.png)

## 変えたもの（S5）

| ファイル | 内容 |
|---|---|
| `wom/gui/cost_debugger.py`（新規） | `LotLines`（台帳の sink。明細を Lot_ID ごとに残す）、Tk に依らない表の関数（`lot_units`・`lot_itinerary`・`cost_stack`・`lot_gross_profit`・`lot_week_end_balances`・`lot_trial_pl`・`lot_customs`・`lot_lines_table`・`line_links`）、それを並べるだけの `CostDebuggerWindow` |
| `wom/gui/valuechain_panel.py` | `start_build` で `build_ledger(..., sink=LotLines())`、結果に `lines`。入口（欄・ボタン）。`close_debuggers()` を `set_current_plan`（計画が変わったとき）・`clear`・`show`（台帳の作り直し）から呼ぶ |
| `tests/test_cost_debugger_one_lot.py`（新規） | 14 件（下の §試験） |
| `tests/conftest.py` | `AREAS` に 1 行（`("ppc", "gui")`） |
| `docs/development/WOM_CostDebugger_Slice1_Report.md`・`…_screen.png` | この報告と画面の写し |

計算（`wom/valuechain`）・エンジン・PPC・サンプル・golden は変えていません。

## 試験（S1・S4）

`python -m pytest tests/test_cost_debugger_one_lot.py`：**14 passed**。

- 公式 EC の箱：明細 31 行、個数 24、① 6 件（識別子・週は照合の `ec_lot_shipments.csv` と一致、持ち主が変わるのは W27 `WH_JP_Released → DC_SG` の 1 件）、② 連結 49,728・販社 122,208・日本本社 47,520、③ 72,480／239,352／311,832 と答え合わせ、1 個あたり 3,020・9,973・12,993、④ は `ec_lot_week_end_balances.csv` と完全一致、⑤ 195,084・194,364、⑥ なし
- タイの代理店の箱：③ 日本本社＝連結 172,800／49,056／123,744、法人間売上の行 0、② 49,056、⑥ 120,000（transfer_price）＋1,680＝121,680・税率 0・関税 0・2028-W29
- 合成：未販売（④ は 2029-W52 まで、未実現 72,480、答え合わせの等式なし、⑤ 未完了）、未評価（②「評価済み分の小計 35,328（未評価 1 行）」、その行は 0 の行を隠しても残る、答え合わせはしない）、個数 24
- 変えていないこと：`sink` あり・なしで `views`（v1・v2・v3・unrealized・inventory）が同一、V3 の消去後の利益（報告期間）631,119,240 円

`python -m tools.quick_check --changed`（gui・ppc・public）：562 passed・3 skipped・0 failed（§最後の確認）。

## 台帳づくりの時間とメモリ（S4）

化粧品の正式なサンプル、同じ計画の木・同じ出荷の記録で `build_ledger` を 3 回ずつ（Windows、Anaconda Python）：

| | 1 回目 | 2 回目 | 3 回目 |
|---|---:|---:|---:|
| sink なし | 3.96 秒 | 3.09 秒 | 4.01 秒 |
| sink あり（`LotLines`） | 3.83 秒 | 3.82 秒 | 3.58 秒 |

**差はばらつきの中（増えたとしても 1 秒未満、目安の 2 割以内）**。明細は 111,007 行・4,056 Lot。台帳づくり全体の使用メモリは tracemalloc で終了時 約 44 MB・最大 約 69 MB（明細を含む）。

## 決めたこと（迷ったところ）

- **持ち主（④）**：照合のスクリプトと同じ規則。その週末までの最後の法人間の取得の法人、無ければ最初に取得した法人。① の「出した法人／受けた法人」は `masters.entity_of` から（印は ★ 法人間＝両方がグループの法人で違う、「外部から」「外部へ」は印なし）。
- **場所（④）**：その週末までに出た最後の区間（仮想の受け渡し・消費者への販売は数えない）。まだ着いていなければ「区間（輸送中）」、着いていれば受けた拠点。照合の期待値と一致。未販売の箱は最後の拠点にとどまる（合成のケースで SG_EC）。
- **販売の週**：その箱の外部売上の行の週（タイの箱は代理店への卸売の 2028-W29）。④ はその前の週まで、外部売上が無ければ計画の最後の週まで。
- **① の段の名前**：原料の仕入・製造（工程の間）・製造の完了（仮想の受け渡し・金額なし、灰色）・倉庫へ・法人間の出荷・DC → チャネル（外部へ卸売）・販売／外部チャネルの販売（観測）。
- **行の強調（⑦ → ②・③）**：`line_links` が各行の読まれる所を返し、⑦ に「読まれる所」の列として出す。取得の行は、② の該当の積み上がりと、**在庫を経て③の売上原価**（連結、その法人）の両方を強調する（例：W26 の加工費 → ②連結・②E_JP・③連結・③E_JP）。`management` の行は ③ に入れず、「読まれる所」も空。
- **未評価の扱い（§3.1）**：明細の `valued=0` か円の金額が空の行は足さない。②・④・⑤ の合計に関わるときは「評価済み分の小計 …（未評価 n 行）」、③ は各数字の前に「評価済み分の小計」。答え合わせは、その箱の売上・売上原価・取得の行に未評価があれば出さない（取得の行も含めたのは、合成の未評価のケースが取得の行だけを変えるため）。
- **ウィンドウの使い回し**：鍵は（計画 ID、台帳の結果、Lot_ID）。同じなら前に出す、違う Lot_ID は別のウィンドウ。計画が変わる・台帳を作り直す・画面を空にすると全部閉じる（実機に近い手順で確認：2 つ開いて `set_current_plan` で 0 個）。
- **その他**：画面に収まるよう、ウィンドウの大きさは画面の大きさに合わせて縮める。LOVEM へは「Lot_ID をコピー（LOVEM 用）」でクリップボードに写すだけ。

## 実機で確かめる手順（大杉さん）

1. `python -m main` → 化粧品の正式なサンプル（`data/sample/cosmetics-sg-th-2027-2029`）を Load Model Folder（推奨のプラグインの組）→ Run Planning Engine。
2. Management → Value Chain。台帳ができたら、2 段目（「金額は、評価できた明細の合計…」の説明の右、紫の「未実現利益」ボタンの左）の **「Lot_ID:」の右の暗い入力欄**に `COS_Cream:SG_EC:2028-W30:00001` を入れて Enter。
3. ③ の 3 行（72,480／239,352／311,832）と ④ の W28 の行（120,000／47,520／72,480）を確かめ、⑦ の行を選んで ②・③ の強調を見る。「1 個あたり」も切り替える。
4. 存在しない Lot_ID で説明の行が出ること、計画をもう一度実行するとウィンドウが閉じることを確かめる。

## 最後の確認

`python -m tools.quick_check --changed`（領域 gui・ppc・public、2026-12-05、Windows）：**562 passed・3 skipped・0 failed**（約 17 分）。golden の領域は対象外（保護対象のコアは変えていない）。

## 段 2 へ

移転価格・関税を画面で変えて同じ箱を並べる機能は作っていません（依頼書 §6）。

## 実機の確認（大杉さん、2026-12-05）

手順 1〜4 をすべて確認：③・④・⑤ の数字（箱 1 つ・1 個あたり）、⑦ の行を選んだときの ②・③ の強調、無い Lot_ID の説明（Value Chain の画面の側）、計画のやり直しでウィンドウが閉じること。気づいた直す候補（1 個あたりの 0.5 円の丸め、旅程の 6 行目の高さ、⑦ の選択行の色、「読まれる所」の列の幅、Lot_ID の欄と説明の見えにくさ）は段 2 の依頼書で扱う（Claude君）。
