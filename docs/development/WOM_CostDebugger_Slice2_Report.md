---
handoff:
  case_id: COST-DEBUGGER
  task_id: cost-debugger-slice2-compare
  role_from: implement         # Code君
  role_to: owner               # 大杉さん
  target_commit: "4ef1c5d（着手時の HEAD）"
  acceptance:
    ref: "requests/RequestLetter_CostDebugger_Slice2_Compare_to_CodeKun.md §6"
  status: "実装済み・試験は緑。実機（大杉さん）の確認待ち"
  stop_reasons: []
  next: owner
---

# 報告：Cost Debugger 段 2 — 条件を変えて、同じ箱を A 案・B 案で並べる（と段 1 の表示の直し）

- 依頼書：`requests/RequestLetter_CostDebugger_Slice2_Compare_to_CodeKun.md`（v0.2）
- 実装：Code君（2026-12-05）。着手時の HEAD `4ef1c5d`

## 一言で

Cost Debugger の上の段に **「条件を変えて比べる」** を足しました。この箱の区間・製品にかかる条件（法人間の価格・工場の移転価格〔固定価格〕・関税率）を一覧で変えて「B 案を計算」すると、計画はやり直さずに、同じ出荷の記録と為替から B 案の台帳を作り、**「A・B の比較」タブ**に ③' 粗利益・②' 原価の積み上がり・④' 週末の残高・⑥' 課税価格・⑦' 差のある明細・⑧ モデル全体・⑨ 副作用（ほかの箱）を並べます。B 案は条件の写し（`masters`・`fx` の deepcopy、記録は空）で作り、CSV は読みも書きもしません。

![A・B の比較（公式 EC の箱、法人間の価格 5,000 → 5,500。⑦' で法人間の売上の行を選び、③' の E_JP が強調されたところ）](WOM_CostDebugger_Slice2_compare.png)

![R5・R6：Value Chain の画面の Lot_ID の欄（黄の枠）と、無い Lot_ID の黄色の説明](WOM_CostDebugger_Slice2_lotid.png)

## 実機で確かめる手順（大杉さん）

1. Value Chain の画面で `COS_Cream:SG_EC:2028-W30:00001` を開き、「条件を変えて比べる」→ 法人間の価格（`WH_JP_Released->DC_SG`）を 5500 →「B 案を計算」。③' で E_JP +12,000・E_SG −12,000・連結 0、「1 個あたり」で ±500。
2. ⑦' で法人間の売上（revenue・intercompany）の行を選び、③' の E_JP の行が強調されること。下の帯に読まれる所の全文。
3. 「元に戻す」→ `COS_Cream:TH_Distributor:2028-W30:00001` で関税率を 0.3 → ⑥' 関税 0 → 36,504、③' 売上原価 49,056 → 85,560。
4. 工場の移転価格を 5500 にして ⑨ を「課税価格だけの差」で絞る → 299 件、タイ向けの箱を選んで「選んだ Lot を開く」→ 同じ B 案で開き、⑥' の商品価額 120,000 → 132,000。
5. 画面だけで「この箱の利益が変わった理由」を説明できるか。

## 変えたもの（S5）

| ファイル | 内容 |
|---|---|
| `wom/gui/cost_debugger.py` | 段 2 の関数（条件の一覧 `lot_conditions`・入力の検査 `parse_condition_value`／`collect_changes`・B 案の台帳 `masters_with_changes`／`build_case_b`／`compute_case_b`・遅れた結果を捨てる `CompareState`・突き合わせ `diff_lines`／`compare_gross_profit`／`compare_cost_stack`／`compare_week_end`／`compare_customs`／`compare_model`・⑨ `affected_lots`／`affected_filter`）と、ウィンドウの条件の画面・比較のタブ。R1〜R4・R6（ウィンドウ側） |
| `wom/gui/valuechain_panel.py` | R5（Lot_ID の欄の明るい背景と黄の枠）・R6（説明を黄で、前にある Cost Debugger の最上段にも）。⑨ から B 案のまま別の箱を開くための `open_lot(lot, case_b)` |
| `tests/test_cost_debugger_compare.py`（新規） | 18 件 |
| `tests/conftest.py` | `AREAS` に 1 行（`("ppc", "gui")`） |
| この報告と画面の写し 2 枚 | |

モデルの CSV・`wom/valuechain`・エンジン・golden は変えていません。改行は LF のまま（`git diff --stat`：`valuechain_panel.py` は 67 行の変更）。

## 試験（S1・S4）

`python -m pytest tests/test_cost_debugger_compare.py tests/test_cost_debugger_one_lot.py tests/test_test_areas.py`：**36 passed**（段 2 の 18・段 1 の 14・領域の表 4）。

- §4.1〜§4.3 の値：公式 EC の粗利益 72,480 → 84,480／239,352 → 227,352／連結 311,832、1 個あたり ±500、未実現 W27〜W29 84,480、試算の損益 194,364。タイの課税価格 120,000 → 132,000・121,680 → 133,680。モデル全体 P0 不変・消去前 −108,000・期首の未実現 +108,000。§4.2 関税 36,504（B だけ）、売上原価 49,056 → 85,560、P0 620,204,544、⑨ 299 件。§4.3 は §4.1 と同じ値で課税価格だけの差 0。
- A 案が変わらない／`price_log`・`fx.log` が案ごとに分かれる／**CSV を読まない・書かない**（読み込みの関数を失敗するものに差し替え、ファイルの更新時刻も同じ）。
- 突き合わせの鍵の重複：A 案と 3 つの B 案で 0。重複を作ると「明細を一意に突き合わせられません」で止まる。
- 入力の検査（負の価格・税率 1.5・数でない値・変えた値なし）、遅れて返った結果（計画の ID の変更・元に戻す・閉じた後）を捨てる、R1 の書式（57.5・34.5・8,128.5・8,098.5・3,020）。

`python -m tools.quick_check --changed`：領域 gui・ppc・public、**580 passed・3 skipped・failed 0**（1,114 秒）。警告 1 件は既存の `test_ppc_no_silent_fallback.py::test_t08_demo_still_uses_sample_data`（子プロセスの出力を cp932 で読む所の UnicodeDecodeError。段 2 とは関係なし）。

## B 案の作成の時間（S3）

化粧品のサンプル（cosmetics-sg-th-2027-2029）で、B 案の台帳 **1.8〜3.5 秒**、⑨（全 Lot の突き合わせ）**1.9〜3 秒**。GUI で押してから比較のタブが出るまで **約 4.7 秒**。その間ボタンは押せず、「B 案の台帳を作成中…」と出ます。

## 決めたこと（依頼書 §7）

1. **突き合わせの鍵**：依頼書 §3.1 のとおり（lot_id, src_id, week, entity, node, counterparty, kind, scope, basis, family, price_type）。`line_id` は使わない。足りない列は空として扱う。
2. **⑨ の種類の分け方**：依頼書は `scope` だけで分ける書き方でしたが、「損益に効く」を **② ③ に入る行と同じ集合**（scope が management でなく、basis に entity・group・all のどれかを含む）にしました。§4.1 でタイの箱に `cogs・external・basis v1`（V1 の見方だけ）の差の行があり、scope だけで分けると「損益に効く差」に入ってしまい、依頼書の §5 の期待（課税価格だけの差）と合わないためです。判定の順は 損益に効く差 → 課税価格だけの差 → V1 の見方だけの差。
3. **⑨ の並べ方**：連結の粗利益の差の絶対値 → 法人間の付け替えの大きさ → 課税価格の差 → 差のある行の数、の大きい順。件数は全部を出し、表は上位 300 件。
4. **条件の一覧の出し方**：この箱が通る区間・この製品にかかる条件だけ。工場の移転価格は固定価格（`fixed_price`）のときだけ変えられ、ほかの方式は理由付きで灰色。各条件に「この値が効く所」を出す。
5. 条件の画面は、B 案が出たら閉じる（比較の表の上に重ならないように）。もう一度開くと前に入れた値が入っている。
6. B 案はスレッドで作り、結果は箱に置いて Tk の側が 150 ms ごとに取りに行く（別スレッドから `after` を呼ぶと、Tk が動いていないときに結果が落ちたため）。
7. ボタン（条件を変えて比べる・箱 1 つ／1 個あたり・Lot_ID をコピー）は、題の行と分けて 1 段下へ。題が長いとボタンが画面の外に出たため。

## 気づいたこと（直していない）

- Value Chain の画面のグラフの題・凡例の日本語が豆腐（□）になっています（写し 2 枚目の右）。段 2 の前からで、範囲の外です。
- 画面の写しを撮る道具で、Tk は論理の座標（1536×864）、PIL は物理の画素（1920×1080）を使うため、そのまま切り抜くと右と下が欠けた写しになります（ウィンドウそのものは欠けていない）。写しは倍率を掛けて撮りました。
