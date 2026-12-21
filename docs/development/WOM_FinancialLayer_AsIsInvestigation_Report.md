# 報告書：Financial Layer — 既存の金額計算の現状調査（読み取りのみ）

- 依頼書：`requests/RequestLetter_WOM_FinancialLayer_AsIsInvestigation_to_CodeKun.md`（v0.1）
- 調査：Code君／2026-12-21
- 範囲：読み取りだけ。プロダクトコード・テスト・データ・設計書は変えていない。実行は `output/financial_asis/` の作業用の場所だけ（モデルは複写して計画。原本の `data/` は不変。`vc_run_info.json` の `model_unchanged_by_run: true`）。
- 証拠の区分：**[設計]** 設計書の記述／**[コード]** ファイル・関数・行で確認／**[実行]** コマンドと値で確認／**[未確認]** 調べていない、または確かめられなかった。未確認を「未実装」とは書かない。

## 0. 調査の条件

| 項目 | 値 |
|---|---|
| リポジトリ | `Yasushi-Osugi/wom_development_composite_node`（作業コピー） |
| ブランチ | `wom-v1r6m0_BS-SEAF` |
| コミット（着手時の HEAD） | `111c288236e7579891337f5e6d2c85a1e56c914c`（作業ツリーの変更は依頼書にある D1 付録の 4 ファイルだけ。調査の対象外） |
| 対象ケース | `data/sample/cosmetics-sg-th-2027-2029`（最後の変更のコミット `18147885`。全ファイルの sha256 は `output/financial_asis/cos_vc/vc_run_info.json` の `model_hashes`） |
| 計画の条件 | identity、cpu_size 24（1 lot ＝ 24 個）、計画期間 2026-W37〜2029-W52（173 週、助走 17 週）、報告の開始週 2027-W01、プラグイン `HolidayCalendarPlugin,BufferingStockOptimizerPlugin,CapacityOverridePlugin`（モデルの推奨の組） |
| Python | `C:\Users\ohsug\anaconda3\python.exe` |

## 1. 設計に影響する発見（まとめ）

1. **金額の計算は 3 つあり、互いに別の台帳である。** [コード][実行]
   - (a) `wom/engine/money.py`：Management タブの P&L・CCC の元。`sku_master.csv` の価格・原価を使う。
   - (b) PPC：`wom/ppc/`、`ppc_event_ledger.csv`。
   - (c) Value Chain の台帳：`wom/valuechain/`、`vc_money_lines.csv.gz`。法人別・週別・Lot_ID 別の金額の明細を持つ。
   - コックピットの比較値 P0 は (c) の `vc_v3_weekly.csv` の `profit_r2_hq_wk`（連結・未実現利益の消去後）を使う。
   - 財務層の土台に一番近いのは (c) である。
2. **化粧品ケースでは、money.py の金額はすべて 0 になる。** [実行]
   - `sku_master.csv` の `unit_cost`・`selling_price`・`dso_wks`・`dpo_wks` が空欄で、money.py が黙って 0・0・6 週・8 週で埋める（`money.py:91-94`、`wom/data/loader.py:67`）。
   - 売上・原価・AR・AP・CCC は 0。DSO 6・DPO 8 の既定値は、データに無いのに使われている。
3. **入金・支払の週（決済）は、どの台帳にも無い。**
   - 週ごとの入金・支払の予定、AR・AP の残高の推移、Net Cash は見つからない。[コード]（`dso|dpo|settle|cash|payment` の検索。見つかったのは money.py の比例按分と、convert.py の「費用の発生の週で、現金の支払いの週ではない」という注記だけ）
   - AR・AP は「期間の合計 × DSO（DPO）÷ 期間の週数」の 1 つの値だけ。[コード]（`money.py:177-178`）
4. **支払義務のもとになる週は、Value Chain の台帳にある。** [コード][実行]
   - 外部からの仕入（`kind=acquisition, scope=external`）は、原料が工場へ出荷される週に立つ。
   - 加工費は、lot が工場の P に入る週に立つ。
   - 売上は、外部へ出荷する週（代理店へは卸売の週）に立つ。
   - 代表の lot（§2）では、仕入 2027-W48 → 生産 W49 → 卸売の売上と原価 W52 → 代理店から消費者への販売（観測）2028-W01。
   - **PPC は、仕入を含む全部の金額を lot の要求週（販売の週）に計上する**（18,200 行すべて）。PPC からは支払義務の週を作れない。[実行]
5. **identity の計画では、作った lot はすべて需要の lot で、期末までに全部売れる。** [コード][実行]
   - 化粧品の最後の週のグループの在庫は 0。外部からの仕入 4,056 行＝消費者への販売 4,056 行。
   - T01（1,000 個を作って 600 個だけ売る）の「売れ残る生産」は、推奨の方式では表せない。
   - 需要に紐づかない lot を作る push の Mode 1〜3 は非推奨（`push_pull.py:212-220`）。
   - 途中の週の在庫（輸送中を含む）と、生産と販売の時間差は表せる（最大の在庫 7.0 百万円、2028-W12）。
6. **固定費の一部は、すでに P0（控除前の比較値）に入っている。** [実行][設計]
   - 店舗運営費 35%（「固定費の近似」M5）と販社販管費 10% は、売上の比率の費用として P0 に入っている。
   - 店舗運営費は報告期間で 142.5 百万円、販社販管費は 71.2 百万円。
   - 財務層で固定費を足すと、二重に控除するおそれがある。
   - 案の追加費用 `inputs/fixed_cost.csv`（B_add）と在庫の保有費 H は P0 の外にある。B_add の週は「費用の発生の週」で、支払の週ではない（`convert.py:47`）。
7. **設備投資・減価償却・NPV・IRR・投資回収に当たる関数・列・データは見つからない。** [コード]（`invest|capex|depreciat|npv|irr|payback|割引率|減価償却|設備投資` を wom・tools・data/sample で検索。当たったのは "mirror"・"irrelevant" などの別の語だけ）
8. **タイ向けの取引条件は無い。**
   - タイの法人も無い。タイの DC（DC_TH）は日本本社 E_JP の持ち物で、タイの代理店は外部（THB）。[実行]（`vc_entity.csv`・`vc_node_assignment.csv`）
   - `vc_trade_terms.csv` にあるのは、日本→シンガポールの CIF の 1 区間（2 SKU）だけ。
   - 回収・支払の条件（日数）は、どの市場にも無い（`sku_master` の dso・dpo は全部空欄）。

## 2. 代表の 1 ロットの経路（外部向け販売）

- 選んだ lot：`COS_Serum:TH_Distributor:2028-W01:00001`（美容液。タイの代理店。報告期間で最初に卸売された lot）
- 道具：付録の `trace_one_lot.py`。
- 区分：[実行]

| 週 | 出来事（出荷の記録） | 金額の明細（法人の帳簿、JPY） |
|---|---|---|
| 2027-W48 | 原料 → 工場（`purchase_in`、外部の供給者 EXT_SUP_JP → E_JP） | 外部からの仕入 36,000（1,500 円 × 24 個）。在庫原価 |
| 2027-W49 | 工場で生産（MOM の P）→ supply point → 判定済み倉庫へ出荷 | 加工費 16,800（700 円 × 24）。在庫原価。法人内の管理価格の売上 144,000（V1 だけ）。運賃 480 |
| 2027-W50 | 判定済み倉庫 → DC_TH（海上 2 週） | 運賃 1,680（在庫原価）。保管費 720（その週の費用） |
| 2027-W52 | DC_TH 着 → タイの代理店へ卸売 | **外部売上 45,600 THB ＝ 205,200 円**（卸価格 1,900 THB × 24）。**売上原価 56,256**（法人＝グループ）。MDF 10,260・運賃 864（その週の販売費）。取扱費 1,296（在庫原価） |
| 2028-W01 | 代理店から消費者へ販売 | 観測の売上 205,200（`observation_sale`。グループの売上に入れない） |
| — | 代理店からの入金、供給者への支払 | **該当する記録なし** |

- 需要 → 配分 → 生産：lot の要求週は 2028-W01。Backward が工場の生産を 2027-W49 に置いた。配分（`lane_assignment.csv`）は、製品 × 販路で静的に決まる。
- 法人：E_JP が仕入から卸売まで持つ（DC_TH は E_JP の持ち物）。タイの法人は無い。
- **タイの取引条件の仮定**：回収・支払の条件がタイにもシンガポールにも無い。他の市場の値を流用していない。
  - 財務層で回収の週を作るには、タイの代理店の回収の条件を置く必要がある。
  - その値は、タイ向けの資金の谷の深さと長さに直接効く（W52 の売上が何週後に入金されるか）。

## 3. Gap 表（「現状と証拠」の列だけ。目標と差分・対応区分は Claude君が決める）

| ID | 現状と証拠 | 証拠の区分 | 未確認点 |
|---|---|---|---|
| G01-a 売上の認識週（Value Chain） | **外部への出荷の週**に外部売上が立つ（`ledger.py` 冒頭 18〜31 行の売上と仕入の規則）。<br>・代理店（外部チャネル ②）：DC → 代理店の卸売の週・卸価格。代理店から消費者への販売は「観測」で、グループの売上ではない。<br>・直販（①③）：leaf_out → 消費者の販売の週・市場価格。<br>・法人間：法人間の価格で、売り手は法人間売上・買い手は仕入（V3 の第 2 回で消去）。<br>・化粧品の報告期間：外部売上 1,155,158,400 円。 | [コード] `wom/valuechain/ledger.py` 1-59・`views.py` 1-20／[実行] `summarize_vc.py` | 売上の認識を「支配の移転」で判定する概念は無い。出荷の週で代用している（[コード]の範囲。設計書での定義は未確認） |
| G01-b 数量の根拠 | `QTY_BASIS`（`sc_tree_to_df`）：identity は `actual_ship`（実出荷）、legacy は `request`、記録が無ければ `unknown`（NaN）。化粧品の planning df は全行 `actual_ship`（2,422 行）。money.py は DAD の行を売上の数量に数えない（`money.py:121-124`、units だけ）。 | [コード] `money.py:8-29`／[実行] `probe_money_py.py` | — |
| G01-c 売上原価・ロット原価 | Value Chain の台帳は、Lot_ID ごとに原価を 3 つの基準で持つ（v1 管理評価／entity 法人の帳簿／group 連結）。<br>・在庫原価＝仕入＋運賃＋関税＋加工費（`policy.py` の表）。<br>・外部売上の週に、その lot の原価を `cogs` として払い出す（代表の lot：group 56,256 円）。<br>・money.py は `COGS = demand_fulfilled × unit_cost`（出荷の週の数量 × 一律の単価）。化粧品は unit_cost が空欄で 0。<br>・PPC は lot の全費用を要求週（販売の週）に計上する。 | [コード] `policy.py:36-50`、`money.py:97-98`／[実行] `trace_one_lot.py`、PPC の event ledger | — |
| G01-d 3 つの台帳の差 | 化粧品の報告期間：<br>・PPC の売上 1,156,284,480・粗利 631,849,608。<br>・Value Chain：外部売上 1,155,158,400・P0（`profit_r2_hq`）631,119,240。<br>・money.py：売上 0。<br>PPC は代理店（②）の消費者への販売をグループの売上にしている（`vc_ppc_comparison.csv` の説明列）。 | [実行] | 3 つの差をすべて説明する照合表は作っていない（Value Chain と PPC の照合 `vc_ppc_comparison.csv` はある） |
| G02-a 支払義務のもと | 支払の義務・決済を表す行は無い。最も近いのは Value Chain の取得の行（`kind=acquisition`）。<br>・外部からの仕入：原料が工場へ出荷される週（`purchase_in` の `ship_week`）。単価は `ppc_supplier_cost.csv`（週ごとの表、有効な週より前は最初の行）。<br>・加工費：lot が工場の P に入る週。<br>・運賃・関税：区間の出荷・受入の週。<br>化粧品：外部からの仕入は 2026-W49〜2029-W47。助走 1,524,000、報告期間 136,005,600 円。加工費は助走 578,820、報告 68,858,184。 | [コード] `ledger.py` 冒頭、`records.py:30,166-` ／[実行] | 支払条件（何週後に払うか）を持つ列・表は見つからない |
| G02-b money.py の COGS | `COGS = demand_fulfilled × unit_cost`（`money.py:98`）は**出荷の週の原価**で、生産・仕入の週でも支払の週でもない。在庫額は `closing_inv × unit_cost`（`money.py:105`）。 | [コード] | — |
| G02-c 輸送中在庫 | Value Chain は在庫の所在を「ノード」と「輸送中（出荷の ID）」に分け、所有者（法人）と原価を持つ（`vc_inventory_weekly.csv`：owner・location_kind・location・lots・v1/entity/group の額）。化粧品の例（2028-W10）：E_JP の輸送中 68 lot・2,933,280 円。到着は所在の振替だけで、原価は変わらない。 | [コード] `ledger.py:8-16`／[実行] | — |
| G02-d 売れ残り・期首在庫・先行生産 | ・identity では、作る lot はすべて需要の lot（決定記録 §5）。化粧品の最後の週のグループの在庫は 0。<br>・需要に紐づかない生産（push の Mode 1〜3）は非推奨（`push_pull.py:212-220`）。<br>・期首在庫：`inventory_master.csv` は全部 0。助走 17 週の中で作った在庫は、報告の開始週に持ち越される（V3 の期首の在庫原価＝報告の開始週の前の週末の残高。2027-W01 の inv_group 1,846,464 円）。<br>・先行生産：X2（`init_stock_days`）・助走・能力の押し戻しで、需要の lot を前の週に作る（生産と販売の時間差は表せる）。 | [設計] CLAUDE.md・決定記録／[コード]／[実行] | 期末に売れ残る在庫が出るケース（需要の取り消し、能力の不足など）で、台帳がどう振る舞うかは調べていない |
| G03-a AR・AP | 週ごとの入金・支払の予定は無い。<br>・AR ＝ 売上合計 × DSO ÷ 期間の週数、AP ＝ COGS 合計 × DPO ÷ 期間の週数。どちらも期間の 1 つの値（`money.py:176-178`）。<br>・CCC ＝ DSO ＋ DIO − DPO。<br>・Management タブの CCC 欄（`app.py:984`）が表示する。 | [コード] | — |
| G03-b DSO・DPO の出所 | `sku_master.csv` の `dso_wks`・`dpo_wks`（SKU × region）。<br>・列が無いと loader が 6・8 を入れる（`loader.py:67`）。<br>・値が空欄だと money.py が 6・8 で埋める（`money.py:93-94`）。<br>・化粧品は 8 行すべて空欄 → 6・8 が使われた。 | [コード]／[実行] `probe_money_py.py`（`dso_wks [6.0]`・`dpo_wks [8.0]`） | — |
| G03-c タイ・シンガポールの条件 | 回収・支払の条件は無い（上の空欄）。`vc_trade_terms.csv` は日本 → シンガポールの CIF の 1 区間だけで、運賃の負担を決める（決済の条件ではない）。 | [実行] データの確認 | — |
| G04-a P0 に含まれる費用 | P0 ＝ V3 第 2 回の利益（外部売上 − 外部売上の原価〔グループ〕− 費用）。報告期間の費用の内訳（JPY）：<br>・E_JP：保管費 2,900,880（その週の費用）、運賃 595,296・MDF 6,584,760・関税 0（販売費）<br>・E_SG：配送梱包 6,243,120、運賃 1,362,060、デジタル広告 45,790,056、MDF 15,555,084、販社販管費 71,236,152、決済手数料 15,263,352、**店舗運営費 142,483,068（固定費の近似 M5）**、関税 0<br>どれも「その週に控除」で、支払の週の扱いは無い。在庫原価（仕入・運賃・関税・加工費）は、売れた週に原価として控除される。 | [コード] `policy.py:5-17,36-50`、`views.py:1-20`／[実行] `summarize_vc.py` | — |
| G04-b P0 の外の費用 | ・案の追加費用 B_add（`inputs/fixed_cost.csv`：cost_item・entity・paid_start_week・paid_end_week・weekly_amount）。A ＝ P0 − B_add（`compare.py:13-16`）。週は「費用の発生の週。現金の支払いの週を決めたものではない」（`convert.py:47`）。<br>・増産の確保費（`raise_cost_scenarios.csv`。週額は仮置き）と在庫の保有費 H（年率 ÷ 52 × 連結原価の在庫・週）（`after_cost.py:1-17`）。<br>・`vc_config.csv` の `holding_rate_weekly` は化粧品では空欄＝未設定（台帳は 0 として計算しない）。 | [コード]／[実行] `vc_checks.json` | AfterCost の報告書の 3 案の値は読んだだけで、再実行していない |
| G04-c 二重控除の危険 | 店舗運営費は売上の比率（35%）として P0 に入っている。注記にも「固定費の近似（M5）」とある（`ppc_node_cost_rule.csv`・`vc_sales_cost_rule.csv`）。財務層で店舗の固定費を別に足すと、二重に控除する。工場の加工費（1 個 600・700 円、工場の間接費を含む）も P0 に入っている（`after_cost.py` の OVERLAP_NOTE）。 | [実行] データ／[コード] | — |
| G05 設備投資・償却 | 投資・減価償却・残存価値に当たる関数・列・データは見つからない。能力は `capacity_plan.csv` の週の上限だけで、投資額とは結びつかない。 | [コード] 検索（§1 の 7） | 設計書・note 記事に、投資の扱いを書いたものがあるかは調べていない |
| G06-a 通貨・為替 | ・為替は `ppc_fx_rate.csv`（週 × 通貨。基準通貨を経由して換算）。取引の週のレートを使う。在庫原価は取得時の換算額のまま。<br>・表の最初の週より前は、最初の週のレートを使い、記録する。表の外・欠けは未評価（NaN）で、黙って 1 にしない（`fx.py:1-15`）。<br>・金額は 4 つ持つ：HQ（JPY）、共通（USD）、法人の機能通貨、取引の現地通貨。<br>・化粧品の為替は全期間一定（SGD 115、THB 4.5、USD 150）。 | [コード]／[実行] | — |
| G06-b 法人・連結・内部取引の消去 | ・`vc_entity.csv`：E_JP（JPY）・E_SG（SGD）は連結。外部の供給者 1、外部チャネル 2。<br>・V2 は法人別、V3 は連結。V3 は第 1 回（消去前）と第 2 回（未実現利益の消去後）を並べる。<br>・未実現利益の週末残高も記録する（`views.py:1-20`、`ledger.py:51-58`）。化粧品の報告期間の未実現利益の増減は −1,723,680 円。<br>・法人別の資金は無い（資金の概念が無い）。 | [コード]／[実行] | — |
| G07 NPV・IRR・投資回収 | 関数・列は見つからない（§1 の 7）。割引率・時点 0・年率の換算もない。ほかにある近い概念は、Phase 6 の配分の利益の地形（`wom/allocation`、粗利だけ）。 | [コード] 検索 | — |
| G08-a 既存の追跡 | ・段 D2b の「結果の差から戻る」：比較の道具の `money_diff_by_lot.csv`（week・lot_id・sku_id・region・request_week・item・p0_a・p0_b・p0_diff）を読み、計上の週 → Lot_ID → 需要の差の行（施策の変更記録）へ戻る（`compare_view_model.py:1637-1730`、`profit_trace_view`・`trace_lots`・`trace_link`）。<br>・週ごとの合計を `money_by_week_sku.csv` と照合する（合わなければエラー）。<br>・案・実行版は case.json と `vc_run_info.json`（plan_id・code_sha・model_hashes）で識別する。 | [コード]／[設計] `WOM_DemandPlanning_StepD2b_Report.md` | 化粧品の作業で D2b を動かしてはいない |
| G08-b 資金の指標から戻るのに足りないもの | ・決済の行（入金・支払の週と、元の売上・取得の行の ID の対応）が無い。<br>・固定費・投資には契約の行・投資の行が無い（B_add は費目 × 週額だけで、lot に結びつかない）。<br>・`money_diff_by_lot.csv` は P0（利益）の差だけで、在庫・取得の行を持たない。 | [コード] | — |

## 4. 追加の確認（依頼書 §2）

### 4.1 T01（1,000 個を W01 に生産し W03 に支払う。600 個を W10 に販売し W14 に回収する）は表せるか

**結論：一部だけ表せる。全体は、今の入力・道具では表せない。** 実行用の入力は作っていない（表せない部分が T01 の要点なので、作っても期待値の主な行は出ない）。区分は [コード]・[実行]（化粧品の結果から）。

| T01 の要素 | 今の WOM で | 根拠 |
|---|---|---|
| W01 に生産し、W10 に販売する（時間差） | **表せる**。需要の lot を前の週に作る（X2・助走・能力の押し戻し）。Value Chain は取得を生産の週に、売上・原価を販売の週に立てる | 代表の lot（§2）：仕入 W48 → 卸売 W52 |
| 1,000 個作って 600 個だけ売る（売れ残り 400 個） | **推奨の方式では表せない**。identity では、作る lot ＝ 需要の lot。需要 600 個なら、作るのも 600 個。push の Mode 1（固定量）なら需要に紐づかない lot を作れるが、非推奨（警告が出る） | `push_pull.py:212-220`、化粧品の期末の在庫 0 |
| W03 に 100 万円を支払う | **表せない**。支払・決済の週の概念が無い。取得の行は生産・仕入の週（W01）に立つ | §1 の 3・4 |
| W10 の売上 120 万円・原価 60 万円 | **表せる**（Value Chain：外部売上と、その lot の原価〔取得＋加工〕の払い出し）。money.py でも、sku_master に価格・原価があれば出る | `ledger.py`、`money.py:97-98` |
| 在庫 40 万円相当 | 売れ残りを作れないので、この形では出ない。途中の週の在庫（作ってから売るまで）は出る | `vc_inventory_weekly.csv` |
| W14 に 120 万円を回収する | **表せない**（回収の週の概念が無い）。money.py の AR は期間の 1 つの値 | `money.py:177` |
| 単位 | 1 lot ＝ cpu_size 個。1,000 個・600 個は cpu_size 100（10 lot・6 lot）などで表せる | `planning_config.csv` |

**足りないもの**：
- (1) 決済の条件（回収・支払の週数。取引の相手・区間ごと）と、それから作る決済の行。
- (2) 需要に紐づかない生産（売れ残り）を扱う、推奨の方式の経路。あるいは T01 を「全部売れる」形に変える判断。
- (3) 期首の現金・最低残高・資金の残高の計算。

### 4.2 週ごとの入出金のもとになる情報の所在（列名と型）

区分：[実行]（pandas の dtypes）。

| 出力 | 主な列（型） | 1 行の意味 |
|---|---|---|
| `vc_money_lines.csv.gz`（Value Chain） | week_index（int）、week（str、ISO 年週）、product、lot_id、entity、node、counterparty、kind（acquisition・revenue・cogs・expense・observation_sale）、scope（external・intercompany・internal・management・period・selling・observation）、basis（v1・entity・group）、family、price_type、amount_orig（float）、currency_orig、fx_method、amt_hq・amt_common・amt_func・amt_local（float）、valued（int）、src_id、line_id | 金額の明細 1 行。化粧品は 111,007 行（kind・scope・family・price_type の組は 27） |
| `vc_shipments.csv.gz` | ship_id、product、lot_id、node、phys_from、to、edge、kind（purchase_in・handoff_to_sp・outbound_move・consumer_sale）、ship_week_index（int）、ship_week、arrival_week_index（float）、arrival_week、arrival_in_horizon（int）、revenue_week、lots（int）、units（float）、unit | 実出荷 1 件（LOVEM と同じ ID） |
| `vc_inventory_weekly.csv` | week_index、week、owner、location_kind（node・transit）、location、product、item、valued、external、lots、v1_hq・entity_hq・group_hq・entity_common・entity_func・v1_common・group_common | 週末の在庫の残高 |
| `vc_v3_weekly.csv` | week、in_report、external_revenue・external_cogs・expense・ic_profit・profit・external_cogs_r2・profit_r2・unrealized_change・unrealized_balance の _hq/_common/_func × _wk/_cum、inv_group_hq 等 | 連結の週ごとの集計（P0 の元） |
| `ppc/ppc_event_ledger.csv`（PPC） | week、lot_id、node_id、edge_id、product_id、qty、ppc_event_type（supplier_cost・conversion_cost・market_revenue など 12 種）、amount_local・currency・fx_rate・amount_base・amount_per_unit_base、direction | PPC の出来事。**週は lot の要求週だけ**（18,200 行すべて） |
| planning df → money.py の `weekly_df` | scenario、sku_id、region、week、demand_fulfilled、closing_inv、selling_price、unit_cost、revenue、cogs、gross_profit、inv_value_cost、dso_wks、dpo_wks、qty_basis | SKU × region × 週。生産の週・ロットの ID は持たない |

### 4.3 試算利益・控除後の利益の計算経路

区分：[コード]。

1. 計画：`tools/run_headless_from_folder.run`（GUI では `_planning_thread`）→ sc_tree
2. 出荷の記録：`wom.valuechain.records.build_records(sc_tree, plan_id)`
3. 台帳：`wom.valuechain.ledger.Ledger`（費用の分け方は `policy.COST_POLICY` の 1 か所、為替は `fx.FxTable`）
4. 視点：`wom.valuechain.views.build_views` → V1・V2・V3（`profit_r2_hq_wk` ＝ P0 の週の値）
5. 全体の実行と出力：`wom.valuechain.run.run_valuechain`（`tools/valuechain_run.py`）。コックピットの案の実行（`wom.cockpit.case_runner`）が同じ経路を使う
6. 比較：`wom.cockpit.case_runner.compare_cases`（`tools.compare_scenarios` の固定費の表）→ P0・B_add
7. 案の要約：`wom.strategy.compare`（A ＝ P0 − B_add、ΔA、保有費の列 `holding_columns`）
8. 控除後の利益：`wom.cockpit.after_cost.after_cost_rows`（P0 − 確保費 − 保有費 H）。比較の画面（`compare_view_model`）と CLI（`tools/cockpit_cases after-cost`）が同じ関数を使う
9. 別の経路：GUI の Management は money.py（`evaluate_money` → `build_scenario_money_kpi`）。P&L は PPC の台帳で上書きする（CLAUDE.md v1r2m0 の節）。PPC は `_run_ppc_from_planning` → `wom/ppc/ppc_engine`

費用を施策から作る変換（`wom/strategy/convert.py`）は、需要と `fixed_cost.csv`（週額）を書くだけで、金額の計算はしない。

### 4.4 既存の出力を保護する範囲

区分：[設計]・[コード]。

- **保護対象のコア**（CLAUDE.md の禁足ルール）：`backward_planner.py`・`forward_planner.py`・`plan_copy.py`・`plan_node.py`・`sc_tree.py`・`push_pull.py`。
  - 財務層を「計画の結果から作る派生の層」として足すなら、触る必要は無い。
  - §4.1 の (2) 売れ残りを扱う生産をエンジンに入れると、ここに触れる。
- **golden**（`tests/golden/*.json`）：period・products・config・forward・backward・ppc・psi。
  - PPC の出力（`ppc_kpi_summary` の値）と PSI の系列が守られている。
  - PPC の計算を変えると golden に出る。
  - Value Chain の台帳は golden に入っていない。代わりに `tests/test_valuechain_*.py`（8 本。手計算・統合・関税・MDF・取引条件など）が守る。
- **既存の比較の値**：P0（`profit_r2_hq_wk`）・A・ΔA・控除後の利益は、コックピットの比較・報告書の値。財務層が P0 の定義を変えると、過去の案の比較が変わる。
- **money.py**：Management タブの値。既定値 6・8・0 の振る舞いを変えると、ほかのモデルの表示が変わる（化粧品では今 0 を表示している）。

## 5. 実行した調査（コマンドと結果）

すべて作業フォルダで実行した。`data/` の原本は変わっていない（`git status data` は空）。

1. Value Chain の台帳（化粧品）
   ```
   python -c "from wom.valuechain.run import run_valuechain; run_valuechain('data/sample/cosmetics-sg-th-2027-2029','output/financial_asis/cos_vc')"
   ```
   → 出力 19 ファイル。`vc_checks.json` の結果：
   - conservation_ok true（最大の差 0.0）
   - issues 0、missing_price_rows 0、unvalued_lines 0
   - holding_rate 未設定
2. 代表の lot の追跡：
   ```
   python docs/development/WOM_FinancialLayer_AsIsInvestigation_appendix/trace_one_lot.py output/financial_asis/cos_vc
   ```
   → §2 の表。
3. 台帳の要約：
   ```
   python docs/development/WOM_FinancialLayer_AsIsInvestigation_appendix/summarize_vc.py output/financial_asis/cos_vc
   ```
   → 仕入・加工費・売上・原価の助走と報告期間の額、費用の内訳、V3 の合計、在庫の推移（§3）。
   - V3 の報告期間：外部売上 1,155,158,400、P0（profit_r2_hq）631,119,240。
   - 在庫：最大の inv_group 7,022,688（2028-W12）、最後の週 0。
4. money.py の経路：
   ```
   python docs/development/WOM_FinancialLayer_AsIsInvestigation_appendix/probe_money_py.py
   ```
   → 売上・原価・AR・AP・CCC がすべて 0、units 97,344、dso 6・dpo 8（既定値）。
5. PPC の出来事の週：`ppc/ppc_event_ledger.csv` で `week` と lot の要求週を比べた → 違う行 0／18,200。
6. 検索（ripgrep）：
   - `dso|dpo|payment_term|settle|cash|npv|irr|capex|deprec|amortiz|payback|discount_rate|入金|支払`
   - `invest|capex|depreciat|減価償却|設備投資|npv|irr|payback|割引率`（wom・tools・data/sample）

## 6. 止める理由と申し送り

**止める理由：なし。**
- 調べるために、プロダクトコード・データを変える必要はなかった。
- 保護対象のコアの動作が財務層の前提と矛盾する、とは判断していない。
- ただし、T01 の「売れ残る生産」は identity の設計（作る lot ＝ 需要の lot）と合わない。これは矛盾ではなく、**設計で決める点**として下に書く。

**申し送り（記録して先へ進む）**：
- **F1**：T01 を、推奨の方式で表せる形（全部売れる、生産と販売の時間差だけ）に変えるか。それとも、売れ残る生産の経路を足すか。後者は push・エンジン、つまり保護対象のコアに関わる。Claude君・大杉さんの判断。
- **F2**：資金の計算の土台をどれにするか。Value Chain の台帳（法人・週・Lot_ID・取得の週を持つ）が最も近い。PPC（全部が販売の週）と money.py（化粧品では 0）は、支払の週の土台にならない。
- **F3**：money.py の黙った既定値（価格・原価 0、DSO 6・DPO 8）は、財務層が AR・AP・CCC を読むなら誤りのもとになる。直すかどうかは別の依頼で決める（今回は変えていない）。
- **F4**：固定費の近似（店舗運営費 35%・工場の加工費の間接費分）が P0 に入っている。固定費込みの営業利益を作るとき、どれを置き換え、どれを足すかを費目ごとに決める必要がある。
- **F5**：タイの回収の条件・代理店の支払の条件、供給者への支払の条件は、データに無い。仮置きするなら、値と出所を記録する。
- **F6**：Value Chain の台帳の外部からの仕入の週は「原料が工場へ出荷される週」である。発注の週・検収の週・請求の週とは別物である。支払義務の起点をどれにするかは、設計で決める必要がある。

## 7. 付録

`docs/development/WOM_FinancialLayer_AsIsInvestigation_appendix/`：
- `trace_one_lot.py`：代表の 1 ロットを、出荷の記録と金額の明細で追う
- `summarize_vc.py`：台帳の出力から、仕入・費用・売上・在庫・V3 の値を数える
- `probe_money_py.py`：money.py の経路を、化粧品の写しで実行する

実行の出力（`output/financial_asis/`）は git の対象外。同じコミットで上の §5 のコマンドを回せば作り直せる。
