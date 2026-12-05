---
handoff:
  case_id: COST-DEBUGGER
  task_id: cost-debugger-slice1-one-lot-breakdown
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "この依頼書の commit 以降の HEAD（着手時の SHA を記録）"
  acceptance:
    ref: "この依頼書 §5"
  status: "試行可能"
  stop_reasons: []
  next: implement
---

# Request Letter：Cost Debugger 段 1 — 同じ計画の 1 箱の物流・原価・法人別粗利益・連結粗利益を 1 画面でたどる

- 宛先：Code君（Claude Code、Windows）／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-05）／版：v0.1
- 設計：`requests/WOM_CostDebugger_OneLot_Design_v0.1.md`（大杉さん承認 2026-12-05：名前・置き場所・比較の範囲・段 1 から）
- 範囲：**新しい `wom/gui/cost_debugger.py`、`wom/gui/valuechain_panel.py` の小さな追加、テスト 1 つ**。計算（`wom/valuechain`）・エンジン・PPC・正式なサンプル・golden は変えない。matplotlib と Tk だけ（Web 系の部品は使わない）
- 背景：note 第 2 回で「WOM で計算すると」の後に完成した表が出るだけでは、WOM の価値が伝わらない（大杉さん）。1 箱の金額の明細を出す画面がまだ無い（`guide/HANDSON_Ep1_OnWOM.md` §5）

## 一言で

**Value Chain の画面で Lot_ID を入れると別のウィンドウが開き、その箱の旅程・原価の積み上がり・法人別と連結の粗利益・週末の残高・明細が出る。** 数字は GUI がすでに作っている台帳のもの。新しい計算はしない。

## 0. 前提（調べてあること。設計書 §1）

- GUI は `build_ledger(..., records=records)` を `sink=None` で呼んでいて、金額の明細を残していない。`build_ledger` は `sink` を受け取れる（`LINE_COLS` の順のタプルが 1 行ずつ来る）。
- 明細はサンプル全体で約 11 万行。Lot_ID → 行の索引を持てば 1 箱はすぐ出る。
- 出荷の記録 `res["records"].shipments` は同じ Lot_ID を持ち、GUI のメモリにある（World Map と共用）。
- 課税価格の記録は `res["ledger"].customs_rows`（列は `run.py` の `CUSTOMS_COLS`）にある。
- 週末の残高の出し方は、第 1 章の照合で使った `output/knowledge_ch1/reconcile_ch1.py` の `week_end_positions`・`lot_balances` が手本になる（git の対象外。読んで同じ考え方で書く。import しない）。

## 1. 明細を残す（`valuechain_panel.py`）

- `start_build` の中で `build_ledger` に `sink` を渡し、明細を集める。結果の dict に `lines`（Lot_ID → 行の一覧の索引を持つ小さな入れ物）を足す。
- 集計（`views`）・表示・試験の値は今と変えない。
- メモリと時間：台帳づくりの時間が今より何秒延びたかを報告に書く（目安：今の 2 割増しまでなら可。超えるときは報告で相談）。

## 2. 開く入口（`valuechain_panel.py`）

- 右上のボタンの並び（未実現利益・未評価…の行）に「1 箱をたどる」のボタンと Lot_ID の入力欄を足す。入力して Enter かボタンで、Cost Debugger のウィンドウを開く。
- 台帳がまだ無い・その Lot_ID の行が無いときは、説明の行（`self._note_var`）にそう出す（例外で落ちない）。
- 同じ Lot_ID で 2 回押したら、開いているウィンドウを前に出す。違う Lot_ID なら別のウィンドウでよい。

## 3. Cost Debugger のウィンドウ（`cost_debugger.py`）

表の中身は **Tk に依らない関数**で作り、ウィンドウはそれを並べるだけにする（`valuechain_panel` の `filter_state`・`unrealized_table` と同じ型）。試験は関数に対して書く。

| 区画 | 関数（名前は例） | 中身 |
|---|---|---|
| 題 | — | Lot_ID、個数（24）、製品。「箱 1 つ／1 個あたり」の切替（1 個あたり ＝ 箱の金額 ÷ 個数。表示だけ） |
| ① 旅程 | `lot_itinerary(records, masters, lot)` | 出荷の記録 1 件 1 行：段（原料の仕入・製造・倉庫へ・法人間の出荷・DC → チャネル・販売）、出荷の識別子、出る週、着く週、出した法人、受けた法人（`masters.entity_of`）。**持ち主が変わる行**（法人間の出荷）に印。仮想の受け渡し（`handoff_to_sp`）は出さないか、灰色で「金額なし」 |
| ② 原価の積み上がり | `cost_stack(lines, basis, entity=None)` | `kind=acquisition` の行のうち、`basis` にその基準を含む行を週の順に。列：週、法人、ノード、費目（`family`・`price_type`）、現地通貨の金額、円、根拠の文（`note`）。合計の行。**連結（group）・各法人（entity）を選べる**。金額 0 の行は既定で隠す（「0 の行も出す」のチェック） |
| ③ 粗利益 | `lot_gross_profit(lines)` | 法人ごと：売上（`kind=revenue`・`scope` が `intercompany` か `external`）、売上原価（`kind=cogs`・`basis=entity`・同じ `scope`）、粗利益。連結：売上（`external`）、売上原価（`basis=group`・`external`）、粗利益。下に「答え合わせ：法人の粗利益の和 ＝ 連結」の 1 行 |
| ④ 週末の残高 | `lot_week_end_balances(lines, records, lot)` | 最初の出荷の週から販売の前の週まで：週、場所（拠点か輸送中の区間）、持ち主、法人の帳簿、グループ、未実現（差） |
| ⑤ 試算の損益 | `lot_trial_pl(lines)` | 連結：販売の週の試算損益（外部売上 − 連結の売上原価 − 販売の週の費用）と、箱の一生の試算損益（期間費用を含む全部） |
| ⑥ 課税価格 | `lot_customs(customs_rows, lot)` | その箱の課税価格の記録（商品価額の出どころ・商品価額・運賃・保険・課税価格・税率・関税・関税の週）。無ければ区画ごと出さない |
| ⑦ 明細 | `lot_lines_table(lines)` | その箱の全部の行（`LINE_COLS` の主な列）。行を選ぶと、②・③ の該当の行を強調 |

- 売上・原価の行は基準ごとに複数ある（照合報告 §2.3）。③ は上の決め方で読み、`management`（V1 の見方の行）は ③ に入れない。⑦ には出す（列で区別できるように）。
- 金額の書式は Value Chain の画面と同じ（`_fmt`）。
- 「LOVEM で開く」：段 1 は **Lot_ID をクリップボードに写す**ボタンだけでよい（LOVEM の起動の引数は試験用しか無いため）。

## 4. テスト

`tests/test_cost_debugger_one_lot.py` を 1 つ足す（GUI を立ち上げない）。台帳は `test_valuechain_panel_unrealized.py` と同じ作り方（化粧品の正式なサンプルを `plan_model` で計画 → `build_ledger(..., sink=...)`）。期待値は照合報告 `docs/development/WOM_Knowledge_Ch1_OneLot_Reconcile_Report.md` §2・§3・§4.1 のもの。

**公式 EC の箱 `COS_Cream:SG_EC:2028-W30:00001`**

| 確認 | 期待 |
|---|---|
| 明細の行の数 | 31 |
| ① 旅程 | 出荷 6 件（§2.1 の識別子・週）。持ち主が変わる行は 2028-W27 の `WH_JP_Released → DC_SG` |
| ② 連結の積み上がり | 31,200（W25 原料）＋14,400（W26 加工）＋480（W26 運賃）＋1,440（W27 海上運賃）＋1,380（W29 DC 取扱、12 SGD）＋828（W29 EC への運賃、7.2 SGD）＝ **49,728** |
| ② 販社の積み上がり | 120,000（W27 法人間の取得）＋1,380＋828 ＝ **122,208** |
| ② 日本本社の積み上がり | 31,200＋14,400＋480＋1,440 ＝ **47,520** |
| ③ 粗利益 | 日本本社 120,000／47,520／**72,480**、販社 361,560／122,208／**239,352**、連結 361,560／49,728／**311,832**。和 72,480＋239,352 ＝ 311,832 |
| ③ 1 個あたり | 3,020・9,973・12,993 |
| ④ 週末の残高 | W25 輸送中 31,200／31,200／0、W26 46,080／46,080／0、W27・W28 `WH_JP_Released->DC_SG` 販社 120,000／47,520／**72,480**、W29 `DC_SG->SG_EC` 122,208／49,728／72,480 |
| ⑤ 試算の損益 | 販売の週 **195,084**、箱の一生 **194,364** |
| ⑥ 課税価格 | 区画なし（この箱の記録は無い） |

**タイの代理店の箱 `COS_Cream:TH_Distributor:2028-W30:00001`**

| 確認 | 期待 |
|---|---|
| ③ 粗利益 | 日本本社 172,800／49,056／**123,744**、連結も同じ。法人間の売上の行は 0 |
| ② 連結の積み上がり | 31,200＋14,400＋480＋1,680（タイへの運賃）＋1,296（DC の取扱）＝ **49,056** |
| ⑥ 課税価格 | 商品価額 120,000（`transfer_price`）＋運賃 1,680 ＝ 121,680、税率 0、関税 0、関税の週 2028-W29 |

**変えていないことの確認**：`views` の集計（V3 の消去後の利益 631,119,240 円など、既存の試験の値）が、`sink` を渡しても渡さなくても同じ。

最後の確認は `python -m tools.quick_check --changed`。

## 5. 合格の条件

| # | 条件 |
|---|---|
| S1 | §4 の値がすべて試験で一致する |
| S2 | Value Chain の画面で Lot_ID を入れると、§3 の区画を持つウィンドウが開く。行が無い Lot_ID では説明が出て落ちない |
| S3 | 集計・既存の画面・golden が変わらない。台帳づくりの時間の増え方を報告に書く |
| S4 | 変わるのは `wom/gui/cost_debugger.py`（新規）・`wom/gui/valuechain_panel.py`・テストだけ。`--changed` が通る |

実機の確認（大杉さん）：化粧品の正式なサンプルを推奨のプラグインの組で計算し、`COS_Cream:SG_EC:2028-W30:00001` を開いて、③ の 3 行と ④ の W28 の行が §4 のとおりか。画面だけで「日本本社と販社と連結の粗利益が、なぜ違うか」を説明できるか（設計書 §0 の受入）。

## 6. 報告

- 短い報告書 `docs/development/WOM_CostDebugger_Slice1_Report.md`（冒頭に引き継ぎの欄、`next: owner`）。大杉さんが実機で確かめる手順を 3〜5 行で。画面の写しが撮れれば 1 枚。
- 迷ったところ（持ち主の決め方、④ の場所の決め方、行の強調）は、決めた内容を報告に書く。止めるほどでなければ止めずに進めてよい。
- commit メッセージの下書きを 1 つ（`commit_msg252.txt`）。git の操作は大杉さんが行う。
- 段 2（移転価格・関税を画面で変えて同じ箱を並べる）は、段 1 の実機の確認のあとに別の依頼書で頼む。段 1 では作らない。

| 版 | 日付 | 内容 |
|---|---|---|
| v0.1 | 2026-12-05 | 初版 |
