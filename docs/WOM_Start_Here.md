# WOM Start Here — 新しい人と新しい AI のための入口

- 版：2026-11-08（ブランチ `wom-v1r6m0_BS-SEAF`。2026-11-06 に `wom-v1r5m1_cap_trial` から移った。それまでの報告書・依頼書の中の旧ブランチ名は、その時点の記録）
- 作成：Claude君（大杉さんの依頼）
- 位置づけ：**今有効な規則の索引と要約**。本文の正典は、各節で示す文書にある。この文書と正典が食い違ったら、正典が正しい（そしてこの文書を直す）。
- `CLAUDE.md` の大半は、日付順の**開発の経緯の記録**である。今有効な規則を探すときは、まずこの文書から辿ること。

---

## 0. 最初に読む順番

| 順 | 文書 | 何が分かるか |
|---|---|---|
| 1 | この文書 | 全体の地図、今有効な規則、新しいモデルの作り方 |
| — | `docs/design/drafts/WOM_Founding_Principles.md`（設立理念・基本原則。v0.1 草案）、`docs/design/drafts/WOM_TOBE_Vision_v0.1.md`（将来構想） | **何を守り、何を問い直すか**（7 つの原則、人と AI の分担、引継ぎの最初の一歩）と、WOM の将来像（4 つの開発方向）。個別の規則ではなく、判断のよりどころ。開発に参加する人・AI は、この文書と並べて読む |
| — | **[経営判断の原則](design/WOM_Management_Judgment_Principles_v1.0.md)**（v1.0、採用 2026-12-27） | **どの計画を選ぶか、AI がどこまで決めてよいか**。採用した判断を J1〜J5 の判断カードで示す。§0.2 に一覧。判断を伴う設計・比較・実装の前に読む |
| 2 | `docs/design/WOM_Forward_LotID_Decision_Record_2026-09-29.md` | **計画の正典**：Lot_ID の基本ルール、状態の呼び方、例外と決定 D1〜D7a |
| 3 | `docs/design/wom_canonical_concepts.md`、`demand_anchored_lot.md` | WOM の考え方（設計の憲法）、Demand Anchored Lot |
| 4 | `AGENTS.md` | 保護対象のコアと 3 層のテスト（コードを変えるとき必須） |
| 5 | 扱うテーマの設計書・報告書（§5 の機能の地図） | 詳細 |
| — | [BS-SEAF の進め方の知識](bsseaf/WOM_BSSEAF_Process_Knowledge.md)（WOM-KB-BSSEAF-001） | WOM を BS-SEAF の 8 段階で改良する進め方：段階と担当、誤りの型と打ち手、標準にするもの（知識 × 適用条件 × 根拠）、一巡ごとの記録、中心仮説。AI 間の自動ループの設計案（提案）へもここから辿る。**事例を始める前に読む** |
| — | [会計とサプライチェーン・シミュレーションの知識体系](knowledge/accounting_scsim/00_Index.md)（目次・用語の対応表・初心者向けガイド） | 原価・法人別の損益・連結・打ち手の比較を、会計の言葉で理解したいとき。ガイドは [第 0 章 数字の読み方](knowledge/accounting_scsim/03_Ch0_ReadingNumbers.md) から |
| — | `docs/semantics/`（業務の意味体系、[読み方](semantics/README.md)） | 業務の用語の定義と、判断に要る業務の情報。**機能の名前を探す前に**、扱う業務の問いの意味をここで確かめる（§0.1） |

### 0.1 生産配分と優先供給を調べる入口

**業務の問いから入る**：

| 業務の問い | 1. 意味を確かめる | 2. WOM での表し方 | 3. 事例 |
|---|---|---|---|
| 供給が足りない。どの市場・チャネルに、どれだけ供給するか／外した需要はどうなるか／計画の注文残は何か | [供給配分の意味体系](semantics/supply_allocation.md)（配分・未配分・受渡点・納期延期・注文残、追跡する 5 つの数量と成立条件、例題。採否：定義と数量の関係は採用〔2026-10-26〕、未決事項は保留。根拠は文書の §0） | [三層設計MD](design/WOM_Production_Allocation_ThreeLayer_BSSEAF_Design_v0.2.md)（既存の機能・入力・経路、適用の前の確認 ALC-Q） | 化粧品：`docs/development/WOM_BSSEAF_Cosmetics_ChangeTasks123_Report.md`（C3a）、`requests/BSSEAF_SupplyAllocation_ALC_Mapping_v0.2.md` |

**配分（供給の対象にする数量を決めること）と納期延期（後の時期に届けること）は別の判断である。** 計画の結果の注文残は「配分したが届かなかった量」であり、「配分で外した量（未配分）」とは別に数える。期末の注文残は、要求の Lot_ID と実出荷の Lot_ID を照合して数える（Flow Check 表2 の backlog_end）。最終週の CO や、毎週の CO の合計では数えない。

市場優先・チャネル優先・Global HQの需給調整（親心）・Demand Allocation・Supply Allocation・Capacity Envelopeを扱うときは、[生産配分と優先供給の三層設計MD](design/WOM_Production_Allocation_ThreeLayer_BSSEAF_Design_v0.2.md)を先に読む。**Managementの配分判断、Backwardの需要・生産配置、Forwardの制約下の供給計算は、WOMの既存機能群である。** 配分を需要CSVへ渡す`wom/allocation/handoff.py`、三層を一巡する`tools/run_planning_loop.py`、計画案を残す`wom/planning_state/`にも辿る。

機能の存在、対象モデルでの有効化、層間の接続、結果の検証を分けて確かめる。通常のBackwardが常に利益順で配分するとは仮定しない。「WOMに機能が無い」「Coreの新規実装が必要」と判断する前に、既存経路と適用条件を調べる。

### 0.2 判断に迷ったとき

採用済みの経営判断の原則。理由・使う場面・見直すときは[判断カード](design/WOM_Management_Judgment_Principles_v1.0.md)を見る。

| 番号 | 一言で |
|---|---|
| J1 | 利益は、続けるための条件 |
| J2 | 守れない案は、儲かっても外す |
| J3 | 迷ったら、身軽なほう（固定費が軽く、引き返しやすい案） |
| J4 | 下振れは、需要 2 割減で見る（仮の値） |
| J5 | 検算できて戻せるなら、AI が決める |
| J6（仮） | 失う額が得より大きければ、警告する（外さない） |
| J7（仮） | 見積もりの幅で順位が入れ替わるなら、引き分け |
| J8（仮） | 続く長さより、長い投資はしない |
| J9（仮） | ブランドと品質を守れない案は、儲かっても外す |
| J10（仮） | 小さく確かめてから、広げる |
| J11（仮） | 数字に無い条件を聞くまで、決めない |

**事業計画の案は、人が選ぶ。機械は問う。**

依頼書・判断票・報告書には、使った番号を書く。どれにも当てはまらない判断は、人に戻す。使った結果は、原則の §11 に 1 行で残す。

**前提が変わったとき**：どの判断を見直すかは、[判断のつながり](decisions/README.md)（試行版）で調べる。`python -m tools.decision_network_check`

---

## 1. WOM とは

- **WOM（Weekly Operation Model）**：週次の PSI（Production・Sales・Inventory）を単位にした、E2E のサプライチェーン計画とシミュレーションのツール。Python ＋ tkinter ＋ matplotlib。
- 目的は、日・時間単位の実行系ではなく、**経営層のための事業モデルの定義と評価**（新規事業の事業性評価、生産配分、世代交代、為替・関税の影響など）。
- **機密情報を扱う前提**で、Stand Alone の Windows PC で動かす。画面は Tk ＋ matplotlib だけで作り、Web 系の GUI（plotly など）は使わない。World Map も手元のデータ（Natural Earth）だけで描き、実行時にネットワークへ出ない。
- 公開のときは、固有の企業名とクリティカルな数字を出さない（架空のケースとして定義する）。
- 起動：`python -m main`（GUI）。headless：`python -m tools.run_headless_from_folder --model-dir data\sample\<モデル> --plugins safe`。

---

## 2. 基本の考え方（正典：決定記録 §1、`demand_anchored_lot.md`）

### 2.1 二つの木とノードの種類（`sc_tree_master.csv` の `node_type`）

```
InBound（作る側）: leaf_in（部材・原料） → stockyard（組立の置場） → mom（工場）
                                           ↓ 供給点（supply_point、仮想）
OutBound（売る側）:                         dad（DC・倉庫） → leaf_out（市場・販売チャネル）
```

- **supply_point は仮想のノード**（グローバル需給センター、仮想の HQ 機能）。物理の輸送・在庫・運賃を持たない。物理の区間は supply point を飛ばして「MOM → 最初の DAD」と結ぶ。
  - ただし、Backward が MOM の能力で lot を前倒しすると、MOM はその週に実出荷として記録し、作り置きは **supply point の I に現れる**（supply point の要求週は前倒しされないため）。これは**物理的には工場の完成品在庫**であり、エンジンの誤りではない。在庫の所在を読むときは「supply point の I ＝ 工場の完成品倉庫」と読み替える。使用期限・滞留を数えるときは、工場の出荷週を起点にする（`docs/development/WOM_BSSEAF_Cosmetics_Trial_Report.md` Q5）。
- `node_master.csv` の `node_type`（procurement・mother_plant・sku_supplier・region_dc・marketing）は地図の色の分類で、上の木の用語とは別の体系。`node_id` は木の `node_name` と同じ名前にする。

### 2.2 Lot_ID は需要の単位

- **要求 X は、同じ ID の lot X が出荷された週に満たされる**（Lot_ID の同一性）。
- Lot_ID は**需要の単位**であり、物理の個体ではない（部材ノードの同じ ID は、その需要に対応する部材）。
- 状態の呼び方：当週出荷／遅配／期末注文残／早出し（基本ルールでは起きない）／I と CO に同じ ID（休業などで正常に起きる）。
- **売上の数量は実際に出荷された lot の数**（予定の S ではない）。

### 2.3 計画の方式（`planning_config.csv` の `lot_flow_mode`）

- **identity（既定）**：Lot_ID の基本ルールで計画する。
- **legacy**：前の方式。**`data/sample/` に legacy で動くモデルは無い**（2026-10-09、rice が identity に移った。`tests/test_rice_retire.py` が全サンプルの identity を確かめる）。方式のコードは決定記録 D3 のとおり残し、`tests/golden/legacy/`（3 件）が守る。
- 前の rice（legacy＋HarvestBatch）は 236,937 ID の全部が当週出荷に見えたが、それは HarvestBatch の匿名の期首在庫（`OI_`）が助走の年の不足と収穫量の不足を隠していたため。identity では当週 141,210・注文残 95,727（`docs/development/WOM_RiceLegacyRetire_Report.md`）。**出どころの無い在庫は、不足を見えなくする。** 2026-10-16 からは、2025 年産を計画の中の普通の年産として持つ（計画は 2025-W33 から。`WOM_RiceOpeningCrop2025_Report.md`）。

---

## 3. 今有効な業務ルール（索引）

| # | ルール | 正典・根拠 |
|---|---|---|
| R1 | Lot_ID の基本ルール、例外 1・2 の扱い（D1〜D7a） | 決定記録 |
| R2 | **計画期間**は、需要 CSV の最初の週から最後の週までの連続した ISO の週。CSV に無い週は需要 0 として埋め、埋めた週を報告する | `wom/engine/plan_period.py`、`docs/development/WOM_PeriodDetection_Fix_Report.md` |
| R3 | **warmup**（先行生産の助走）は 17 週（約 4 か月）。リードタイムの長いモデルは 26 週。`planning_config.csv` の `warmup_lt` | 決定記録 D7・D7a、`docs/design/planning_warmup_and_reporting_horizon.md` |
| R4 | **能力の値**：空欄 ＝ 未設定（上限なし）、`0` ＝ 能力ゼロ、正の数 ＝ 上限、負・数値でない ＝ 読み込みで止める。計画の木に無いノード名の行も止める | `CLAUDE.md`「能力の値の意味」、`WOM_CapacityZeroBlank_Report.md` |
| R5 | **能力の行が無い週は「上限なし」**。発売前・生産終了後など作れない週は、行を省かず `0` を書く（省くと Backward がそこへ作り溜める） | 同上 §4 |
| R6 | **休業と能力ゼロは別の状態**。設備・拠点が止まる週は休業（`holiday_calendar.csv` の supply_closure・操業カレンダー）、「その週は作れない」だけなら能力 0 | `CLAUDE.md`「能力の値の意味」、`docs/design/holiday_calendar_and_capacity_semantics.md` |
| R7 | **`cpu_size`** は 1 lot の物量（例：smartphone-global-2026-2029 は 1,000 台）。PPC のマスターの単価は**物量当たり**（PPC が lot 数 × cpu_size を掛ける） | `WOM_StageD_Phase1_Report.md` §2・§12 |
| R8 | **運賃は物理の区間だけに書く**（`ppc_edge_cost_rule.csv`）。ノード費用（`ppc_node_cost_rule.csv`）に運賃を書かない。同じ輸送を 2 か所に書くと二重計上になる。Cookie は対応済み。ev・oil などはノード費用に運賃が残っており、Value Chain の題材にするときに寄せる（Value Chain のローダは、ノードに運賃があると止まる） | 同上 §2、`data/sample/Cookie-jp-2026/README.md` |
| R9 | **関税は国境を越える区間**に置く（soysauce-jpy-2027-alloc は対応済み。ほかの soysauce と apparel-global は最後の区間に残っており、題材にするときに移す） | 段階 D の決定 c |
| R10 | **販売チャネル**は、各国・各地域の中に ①自社 ②外部 ③自社ネット の 3 種類が並ぶ（PySI の時代から変わらない定義）。自社か外部かを名前から推測しない（割当表で明示） | `docs/design/drafts/WOM_ValueChain_Model_StageD_Design_v1.0.md` §3 |
| R11 | **通貨の三つの役割**：① HQ の報告通貨（例 JPY）② 国際共通の評価通貨（USD）③ 現地通貨（例 EUR）。為替は `ppc_fx_rate.csv` だけを使い、黙って 1 にしない。表の最初の週より前は最初の週のレートを使って記録、表の後や無い通貨は未評価 | 同上 §5 |
| R12 | **設定が無い価格**は未評価（NaN）にして一覧に出す（0 にしない）。助走週の仕入価格は、表の最初の行の価格を使って記録。**PPC も同じ（D8）**：結果に `valuation_status`（評価済み／一部未評価／未評価）を持つ。価格・仕入れの原価の行が無い製品 × 市場は 0 円で評価せず除き、除いた量を記録の件数・WOM の lot 数・物量で `excluded` に出す。未評価は金額のキーを持たない。一部未評価の金額は全計画の金額と比べない。規則の最初の週より前の週は最初の行の値を使い、件数を記録（`price_before_first_rule_week`）。費用の規則（ノード・区間・関税）の「行が無い」は費用なしとして扱い、件数だけを数える（未設定と区別するかは未決） | `WOM_StageD_Phase1_Report.md`、`docs/development/WOM_PPC_NoSilentFallback_Report.md` |
| R13 | **金額の三つの視点**：V1（ノード・区間の管理評価）、V2（法人別）、V3（連結。内部取引の消去と、内部の未実現利益の消去） | 段階 D 設計 v1.0、`WOM_StageD_Phase2_Report.md` |
| R14 | **能力を上位で扱う層**：市場の要求（週と Lot_ID）は変えず、内部の計画の位置だけを渡す。前倒しの窓（例 17 週）を設定する。プラグインで既定は OFF | `WOM_GenerationLine_UpperLayer_Report.md`、決定記録 §3（モデル 4） |
| R15 | **世代の切り替えのライン**：混流しない。空き期間（例 4 週）は両世代とも能力 0。切り替えの週は上位の層で候補を並べて選ぶ | 同上、`data/sample/smartx-2027-2029/README.md` |
| R16 | **季節の供給（rice）**：市場の要求（週と Lot_ID）は変えず、上位の層が ID ごとに収穫週と精米週を別々に選ぶ。週の設備の上限・収穫の週・年産の上限・保管の上限・歩留まりは別々の入力。匿名の期首在庫を作らず、報告の期首在庫は計画の中の先の収穫から作る。助走の年の不足は報告期間と分けて数える。**前年産は、計画の始まりを前年の収穫の前に延ばし、普通の年産としてデータで持つ**（rice は 2025-W33 から、2025 年産は仮定の量。期首在庫を外から置く機能は作らない。決定記録 D7 と同じ考え、`WOM_RiceOpeningCrop2025_Report.md`）。不足のときは要求週の早い順、同じ週は市場の要求量に比例して配る（精米の前倒しの少なさより優先） | `docs/development/WOM_RiceSeasonal_Implementation_Report.md`、`data/sample/rice-japan-2027-2028/README.md`、依頼書 §8 |
| R17 | **歩留まり**（`sc_tree_master.csv` の `yield_rate`、工場＝MOM の行だけ）：完成品の出荷時点に一本化した歩留まり。工程別の不良は見ない。`cap_hard`（Sealing_Qty）・`cap_soft`（Production_Qty）は物理の投入の能力のまま、エンジンは **floor（能力 × yield_rate）＝引当て可能な良品の lot 数**で lot を置き・封じる（`PlanNode.shippable_*`）。不良の分の Lot_ID は作らない。空欄・列なし＝1.0。不正な値、MOM 以外、push の MOM、legacy、Rice Seasonal ON では止まる。投入の物量（1／y）と金額は Part B（未実装） | `docs/development/WOM_YieldRate_PartA_Report.md`、`requests/BSSEAF_Cosmetics_SG_Stage1-3_DesignMD_v0.2.md` §7 |
| R18 | **製品の年齢（残存期間）は先入れ先出しで数える**。物の在る所（工場の完成品倉庫＝supply point の I、DAD、店頭）ごと・SKU ごとに製造週（工場の実出荷週）の札を並べ、古い札から出す。年齢＝納品週 − 製造週（計画の週の番号で数える）。**Lot_ID は需要の単位なので、物の年齢を Lot_ID で数えない**（作り置きのとき需要の単位と物が離れ、年齢を大きく数える。化粧品の B3：Lot_ID で最大 165 週、先入れ先出しで最大 21 週）。道具 `python -m tools.shelf_life_check --model-dir <モデル> --max-age-weeks <週>`（許容は必須）。**許容の値は業務で決める**：化粧品は 52 週（残存期間 24 か月のうち許容の滞留 12 か月。化粧品設計書 v0.5 の A6・COS-R05） | `docs/development/WOM_WarmupSoft_BlankAttrs_ShelfLifeFIFO_Report.md`、`requests/BSSEAF_Cosmetics_SG_Stage1-3_DesignMD_v0.4.md` §8.3 |
| R19 | **木の属性の空欄**（`sc_tree_master.csv`）：`ss_days`・`init_stock_days` の空欄は N/A（未設定。計画は 0 と同じ）、0 は明示の 0、0 以上の整数以外は止まる。`demand_envelope` の空欄は hard、hard・soft 以外は止まる（綴りの誤りを推測で直さない。直すのはモデルの CSV）。warmup の行には、能力の値の列（`max_supply`・`cap_soft`）を最初の実週から写す | 同上（`wom/engine/tree_attrs.py`、`wom/engine/warmup.py` の `_CAPACITY_COPY_COLS`） |
| R20 | **生産配分と優先供給は三層で扱う**：Managementが採用配分を決め、BackwardがLT・需要集約・能力を考慮して配置し、Forwardが制約下の実出荷・未充足を計算する。既存のCSVハンドオフと三層連携CLIがある。元需要・配分済み需要・実納品を分け、対象ケースでの有効化・接続・検証を確認してから差分を判断する | [三層設計MD](design/WOM_Production_Allocation_ThreeLayer_BSSEAF_Design_v0.2.md)（WOM-KB-ALLOCATION-001）、`wom/allocation/handoff.py`、`tools/run_planning_loop.py` |
| R22 | **PPC・Value Chain の規則の出どころ**：モデルのフォルダのファイルを先に使う。共有の規則（`data/ppc`）は、`planning_config.csv` の `ppc_shared_rules_dir` で宣言したモデルだけが、モデルに無いファイルについて読む（Cookie・rice・smartphone が宣言）。宣言が無ければ `data/ppc` は読まず未評価。見本の販売データで計算することは無い（`python -m wom.ppc` の実演だけ）。チャネルの対応方式（`use_node_name`）は規則の出どころとは別に決まる | `wom/ppc/ppc_rules.py` `resolve_ppc_rules()`、`docs/development/WOM_PPC_NoSilentFallback_Report.md` |
| R21 | **金額なしで配分を試すときは数量配分モード**：`tools/run_quantity_allocation.py`（SKU × チャネルの lot 数で配分を渡す。価格・原価・`ga_*` を読まず、PPC を呼ばず財務は「未評価」）。元の需要で計画期間・warmup・能力を固定し、①〜⑤ を Flow Check 表2 の明細で数える。不整合なら結果を保存せず `diagnostics/` に書く。配分後の未充足（⑤ > 0）は計画の結果として保存する。期末の注文残を最終週の CO や毎週の CO の合計で数えない（`backlog_lot_weeks` は lot × 週） | [意味体系](semantics/supply_allocation.md) §3、[三層設計MD](design/WOM_Production_Allocation_ThreeLayer_BSSEAF_Design_v0.2.md) §3.1、`docs/development/WOM_QuantityAllocationMode_Report.md` |
| R23 | **上位 Demand Plan（従来の需要 CSV の上位、Management の層）**：元の需要を台帳（鍵 `sku_id｜region｜要求週`）に残し、数量枠と週別の規則で供給の対象を選び、外した理由を記録し、実行の後に納品・未充足を要求週へ戻して Flow Check の表2 と照合する。`python -m tools.run_quantity_allocation ... --week-rule <規則> --udp-out <場所>`（規則：`proportional_early_tie`＝今までの結果で既定、`proportional_even`、`earliest_first`、`trim_to_capacity_latest`＝能力に合わせて後ろの週から各週の需要を能力の高さまで削る。同順位は要求週。化粧品の事例は `trim_to_capacity_latest` を採用〔大杉さん 2026-11-02〕）。**守る条件**：`--policy-file <udp_policy.csv>` で最低供給量（鍵ごとの比率・端数・必ず守るか）を渡す。計画の時と実際の当週の納品の二段階で確かめる。最低供給量と数量枠が両立しないときは**衝突**として計画の前に止まり（終了コード 3）、実納品で下回ったときは「未達（実納品不足）」（終了コード 4）。どちらも数量の不整合（終了コード 1）とは別。化粧品は最低供給量 5 割を採用〔2026-11-03〕、タイの代理店のクリームだけ 7 割〔2026-11-06〕。比率と切り上げで最低が元の需要と同じになることがある（意味体系 §6.1 の適用条件）。意味は意味体系 §6.1。時間の可否の診断は**要求時期までに満たせない量の参考値**で、期末の未充足の予測ではない。採否：提案（モード 1 は実行確認） | [詳細設計](design/drafts/WOM_Upper_Demand_Plan_DetailDesign_v0.1.md)、`wom/allocation/upper_demand_plan.py`、`docs/development/WOM_BSSEAF_Cosmetics_UpperDemandPlan_U4_Report.md`、`docs/development/WOM_BSSEAF_Cosmetics_CapacityAwareWeekRule_U4_Report.md`、`docs/development/WOM_BSSEAF_Cosmetics_MinimumSupply_Report.md` |
| R24 | **PPC の原価の持ち方と、引かれなかった規則の行**：原価は既定では部材の供給元（leaf_in）の仕入値から積み上げる。完成品の仕入値で持つ製品は `ppc_cost_basis.csv`（`product_id`・`cost_basis` = `parts`／`finished_goods`・`purchase_node` ＝ 最後の工場）に明示する（無ければ今まで通り。黙って切り替えない）。`finished_goods` の製品は最後の工場で仕入値を 1 回計上し、部材の積み上げとその工場のノードの費用を計上しない（行が無ければ止まる）。実行の後、一度も計上されなかった規則の行は `ppc_warnings.csv` に `unused_rule_row`（理由つき）として出る。止めず、`trust_event_count` にも数えない | `docs/development/WOM_MoneyBase_Smartx_CostFix_Report.md`、`docs/development/WOM_MoneyBase_UnappliedRules_Survey_Report.md` |
| R25 | **能力を超えた週の押し戻し方の既定は `proportional_week`**（その週の市場ごとの lot の数に比例し、端数は累積の丸め誤差の大きい市場へ。2026-11 段 3 から）。`tail`（並びの末尾から＝木の CSV の行の順で決まる、段 2 までの既定）・`balance_cut_ratio`（累積押戻負担率をそろえる）は `planning_config.csv` の `overflow_policy` で選べる。知らない値は止まる。既定以外を選んだときだけ headless の snapshot の `config.overflow_policy` に記録される。製品の年齢の検査も行の順に依らない（同じ所・同じ週の出庫は行き先のノード名 → Lot_ID の順に古い札を渡す） | `docs/development/WOM_M6_RowOrder_Stage1_OverflowPolicy_Report.md`・`_Stage2_PolicyTrial_Report.md`・`_Stage3_DefaultProportional_Report.md`、`wom/engine/overflow_policy.py` の `DEFAULT_POLICY` |
| R26 | **経営施策の変換（`tools/strategy_convert.py`、`wom/strategy`）**：打ち手のシート（`campaign_id` で結ぶ）から案の入力を書く。販促の型（需要の差・費用）は投入の表の無い案だけ、Product の投入週の型（投入週・一時の立ち上げ費・販路の維持費）は投入の表（`market_entry_plan.csv`）のある案だけに書く。投入の表のある案では需要の正本は投入の表で、道具は `launch_week` と費用の前提（`inputs/fixed_cost.csv`）だけを書き、対象の外の需要が凍結した元のモデルと一致しなければ止まる。変更の記録 `strategy_change_log.csv` の週別の `quantity` の行から、比較の道具が需要の差を数える | `docs/development/WOM_Promo_Convert_Slice1_Report.md`〜`_Slice4b_RaiseOnlyControls_Report.md`・`WOM_Launch_Convert_Slice1_Report.md`、`wom/strategy/measure_type_catalog.csv` |
| R27 | **計画の選び方と、AI に任せる範囲**：経営判断の原則 J1〜J11 に従う（J6〜J11 は仮）。事業計画の案は人が選び、機械は問う。判断を書く文書には、使った番号を添える。§0.2 | [経営判断の原則 v1.0](design/WOM_Management_Judgment_Principles_v1.0.md)（大杉さん、2026-12-27 採用） |

---

## 4. 新しいサプライチェーン・モデルを作る

### 4.1 手本にするモデル

- **Cookie-jp-2026**：1 地域に 3 種類のチャネル、2 法人（中国の工場と日本）、運賃は物理の区間だけ、Value Chain のマスターあり。最初の手本に向く。
- **soysauce-jpy-2027-alloc**：3 法人・3 通貨、法人間の価格・卸価格、関税は国境の区間。
- **smartx-2027-2029**：能力のボトルネック、世代の切り替えのライン、上位の層。金額は 2026-11 に直した（原価は組立工場の完成品の仕入値、運賃・関税は物理の区間。粗利率 47.0%、R24）。
- **ev-europe-2026**：組立と Stock Yard（Kitting）。
- **rice-japan-2027-2028**：季節の供給（収穫・玄米保管・精米）、品目共用の設備、不足の配分。Rice Seasonal のプラグインが要る（GUI はモデルを読むと自動で ON。Holiday Calendar は手で ON）。
- **cosmetics-sg-th-2027-2029**：1 工場から 2 か国・4 チャネル（直営店・EC・代理店 2 つ）へ、販売開始のずれ、店頭在庫（`ss_days`）、能力の平準化（`demand_envelope`＝soft）と歩留まり、製品の年齢（先入れ先出し、`tools/shelf_life_check.py`）、金額の規則を全部モデルの中に持つ PPC。BS-SEAF の検証の事例で、比べる案（能力の不足・数量配分・関税）の作り方は `docs/scenarios/cosmetics.md`、業務の意味は [供給配分の意味体系](semantics/supply_allocation.md)。

### 4.2 フォルダの中身（`data/sample/<モデル>/`）

| 区分 | ファイル | 要否 |
|---|---|---|
| 計画 | `sc_tree_master.csv`（木）、`node_master.csv`（拠点と座標）、`demand_forecast.csv`（`sku_id, region, week, quantity`）、`capacity_plan.csv`、`planning_config.csv`（`warmup_lt`、`lot_flow_mode`、`cpu_size`、`recommended_plugins` など） | 必須 |
| 計画（任意） | `holiday_calendar.csv`、`push_config.csv`（push のバッファ）、`operating_calendar.csv`、`inventory_master.csv`、`lane_assignment.csv`、`route_master.csv`、`sku_master.csv` | モデルに応じて |
| 金額（PPC） | `ppc_market_price.csv`、`ppc_supplier_cost.csv`、`ppc_node_cost_rule.csv`、`ppc_edge_cost_rule.csv`、`ppc_tariff_rule.csv`、`ppc_transfer_price_rule.csv`、`ppc_fx_rate.csv`（無ければ `data/ppc` の見本） | PPC を見るなら |
| 金額（Value Chain） | `vc_config.csv`、`vc_entity.csv`、`vc_node_assignment.csv`、`vc_price_rule.csv` | 法人・連結を見るなら |
| 上位の層 | `capacity_layer_config.csv` | 上位の層を使うなら |
| 説明 | `README.md`（決めごと・仮の値・根拠） | 推奨 |

### 4.3 よくある落とし穴（実際に起きたもの）

1. 能力の CSV のノード名が木と違う → 今は読み込みで止まる（前は黙って捨てられていた）。
2. 作れない週の能力の行を省く → 「上限なし」になり、何年も前から作り溜める（R5）。
3. 需要 CSV の週を抜かす → 今は 0 で埋めて報告される（前は計画の終わりが切れていた）。
4. 同じ運賃を区間とノードの両方に書く → 二重計上（R8）。
5. supply point に運賃や在庫を持たせる → 仮想のノードなので持たない（§2.1）。計画の結果として supply point の I に現れる作り置きは、工場の完成品在庫と読む（§2.1）。
6. 単価の単位を lot と物量で取り違える → `cpu_size` と PPC のマスターの単位を揃える（R7。smartphone の「1 万倍」の件）。
7. `node_master.csv` に座標が無い → World Map に描けない（一覧に出る）。Stock Yard は座標が無ければ親の組立工場の位置に描かれる。
8. 価格を 0 で埋める → 未評価として扱うべきもの（R12）。PPC の規則のファイルを見出しの行だけ置いたり、消したりしても、見本の金額にはならず未評価になる（R22。2026-10-26 より前は、見本の販売・見本の規則で、もっともらしい粗利率が出た）。
9. 報告の開始週を二か所に書く → `vc_config.csv` の `report_start` だけに書く（`wom/engine/report_start.py`。World Map・Flow Check・Value Chain・Rice が読む）。無ければ最初の非ゼロ需要週。Rice の設定に残すと止まる。
10. プラグインの組を GUI と headless で別々に選ぶ → 同じモデルで値が変わる（2026-10-09 の版の rice では、Holiday Calendar を忘れると当週出荷 139,554、正しくは 141,210）。モデルの `planning_config.csv` の `recommended_plugins` に golden と同じ組を書く。GUI は読み込みでチェックを合わせ、headless は `--plugins` を省けばこの組を使う。知らないプラグイン名は止まる。
11. 実在の企業・団体・製品の名前をサンプルや文書に書く → 公開のリポジトリなので一般名（`EMS_A`、`Retailer_A` など）にする。`tests/test_no_real_names.py` が止める。元の名前との対応表はリポジトリに入れない。
12. **計画の両端で能力が使えない**（化粧品の配分の試行 P1、`docs/development/WOM_BSSEAF_Cosmetics_AllocationP0P1_Report.md` §4）→ 需要の合計を能力の合計にそろえても、期末の注文残が残ることがある。(a) **最初の週**：Backward は計画の最初の週にも能力があるとして押し戻しの最後尾を置くが、原料の区間（InBound のリードタイム）があると Forward はその週に作れず、注文残になる。Backward・Forward・Flow Check のどの記録にも「置いたが作れない」とは出ない（lot を追跡して初めて分かった）。(b) **最後の週**：店頭在庫（`ss_days`）などで早く作る分があると、最後の数週の工場の余裕を埋める需要が無い（押し戻しは前の週にしか動かない）。実際に使える能力は合計より少し小さい（P1：美容液 2,184 → 2,182）。この量は計画の境界の効果で、業務の欠品と読まない（Owner、2026-10-26）。Backward の扱いは保護対象コアの話で、今は記録だけ
13. **選んだ週に届くとは限らない**（化粧品 U4、`docs/development/WOM_BSSEAF_Cosmetics_UpperDemandPlan_U4_Report.md` §5）→ 上位で「早い週を残し遠い週を外す」と選んでも、外した遠い週の能力は前の週の需要に使えず余り、能力の足りない区間で押し戻された lot が、残したはずの週で届かない（A1：未充足 119 lot がタイの 2029 年の春〜秋に出た）。どの lot が押し戻されるかは lot の並びの順で決まり、選んだ規則や優先は見ない（`bridge_backward()` の `market_priority` は使われていない置き場）。減らす週は、能力が足りなくなる区間に合わせて選ぶ：`trim_to_capacity_latest` は外す量を各週の能力を超える分に限り、同じ外す量で未充足 0・選んだ全部が当週に届いた（`docs/development/WOM_BSSEAF_Cosmetics_CapacityAwareWeekRule_U4_Report.md`）。**2026-11 から押し戻し方の既定は比例（`proportional_week`、R25）。`overflow_policy=tail` を選んだときだけ、どの lot が押し戻されるかが並びの順で決まる**
14. **配分をしない計画で、どの市場が欠けるかは木の CSV の行の順で決まる**（醤油 M6 の R0、`docs/development/WOM_M6_R0_R1_GlobalAllocation_Report.md` §3）→ Backward は工場の週の lot を木の子の順（`sc_tree_master.csv` の行の順）に並べ、能力を超えた並びの末尾を前の週へ押し戻すので、最後に並ぶ市場が欠ける（21 シフト：ベルギー・オランダが約 43%、ほかは約 98%）。行の順を入れ替えた写しでは、総納品は同じ 87,375 lot のまま不足が日本に移った。配分をしない案の市場別の欠け方を業務の判断として読まない（13 と同じ仕組み）。**業務の要件：CSV の行の順を供給の優先の根拠にしない**（大杉さん 2026-11-18）。直し方は設計で比べる（保護対象のコア）。**2026-11 から既定は比例（`proportional_week`、R25）で、欠けは市場に分かれる。`overflow_policy=tail` を選んだときだけ行の順で決まる**（段 1〜3 の報告書）
15. **増産の窓を助走の期間（例 2026-W37〜W53）の途中から始めても、窓は助走の全週に広がる**（投入週の 2 本目、`docs/development/WOM_Launch_Convert_Slice2_LimitedRaise_Report.md` §2）→ 計画の初めの処理（`wom/engine/warmup.py`）が、助走の週の能力（`max_supply`・`cap_soft`）を最初の実週の値で作り直すため。2026-W38 から 12 にした案は 2026-W37 も 12 に変わり、実行の最後の突き合わせで「モデルが実行の間に書き換わりました」と止まった。助走に掛かる窓は助走の最初の週から置き、確保費の有償の週もその週数で数える

### 4.4 確かめ方

| 道具 | 何を見るか |
|---|---|
| Network タブの Flow Check | ノードごとの数量の保存、市場の需要（当週・遅配・期末注文残）、Kitting |
| LOVEM（`python -m tools.lovem_observe` → `python -m wom.lovem.viewer`） | Lot を 1 本ずつ、ノード × 週で追う |
| World Map タブ | 実出荷の流れを地理の上で見る（出荷・輸送中） |
| Management → Value Chain | 法人別・連結の損益（消去前／消去後）、未評価・未設定価格の一覧 |
| `python -m tools.valuechain_run` | Value Chain の台帳を CSV で出す |
| headless（`tools.run_headless_from_folder`） | GUI 抜きで計画と PPC を回す |
| `python -m tools.quick_check` | テストの段（smoke・領域・全テスト）。§6 |

---

## 5. 機能の地図

| 機能 | 中身 | 設計・報告 |
|---|---|---|
| 計画エンジン（PSI） | Backward・Forward、identity | 決定記録、`WOM_LotIdentityFlow_Report.md` |
| 能力・休業 | cap_hard・cap_soft、休業、能力ゼロ | `holiday_calendar_and_capacity_semantics.md`、`WOM_CapacityZeroBlank_Report.md` |
| warmup・計画期間 | 助走、期間の検出 | `planning_warmup_and_reporting_horizon.md`、`WOM_Warmup17_IdentityGolden_Report.md`、`WOM_PeriodDetection_Fix_Report.md` |
| Kitting・Stock Yard | 組立の部材の揃い | `kitting_list_assembly.md`、`WOM_SmartphoneWarmup_EVUpdateKitting_S2_Report.md` |
| PPC（金額の旧方式） | 市場 leaf を起点にした価格・原価・利益 | `psi_ppc_separation.md`、`WOM_StageD_Survey_Report.md` |
| Value Chain（段階 D） | 実出荷の記録からの台帳、V1・V2・V3、連結、未実現利益の消去 | 設計 v1.0、`WOM_StageD_Phase1_Report.md`、`WOM_StageD_Phase2_Report.md` |
| LOVEM | Lot の観測と表示 | `docs/design/drafts/LOVEM_on_WOM_Observation_Visualization_Design_v0.2.md`、`WOM_LOVEM_StageAB_EVThailand_Report.md`、`WOM_LOVEM_StageC_Report.md` |
| World Map | Natural Earth ＋ 実出荷 | `WOM_WorldMap_ActualFlows_Report.md` |
| 生産配分と優先供給（三層） | 配分の利益評価・採用、需要CSVへのハンドオフ、Backward配置、Forward供給、計画案記録。用語の意味は[供給配分の意味体系](semantics/supply_allocation.md) | [三層設計MD](design/WOM_Production_Allocation_ThreeLayer_BSSEAF_Design_v0.2.md)、[配分仕様](design/ask_global_allocation_spec.md)、[計画案CLI](../tools/run_planning_loop.py)、[数量配分モード（金額なし）](../tools/run_quantity_allocation.py) |
| 上位の能力の層 | ボトルネック、世代の切り替え | `WOM_SmartxBottleneck_Report.md`、`WOM_GenerationLine_UpperLayer_Report.md` |
| 需要計画（4P の施策 → 週次の需要） | 施策の記録（`plan_measure_log.csv`）から週次需要を作る（開店・立ち上がり・定常量・販路間の移動・販促・反動減）。コックピットの案が記録を持ち、画面で値を変え、販促を加える・外し（追加費用 1 費目を結べる）、再実行・比較し、利益 P0 の差・控除後の利益差から施策の行まで戻れる（段 A〜D5・U1〜U3）。**値は仮定。値引きは評価外。** 最終目標と現在地は[上位方針](design/WOM_DemandPlanning_UpperGoal_v0.1.md)。M01・M02 の初期案は画面から作れ、「方式の案内」で適用条件と必要データから方式を選べる（段 U1〜U3、2026-12-17。条件表は仮説で実店舗の検証は未実施）。次：初めて使う人の確認（段 U4。上位設計。段 U0 の対応表 `design/drafts/WOM_DemandPlanning_UpperArchitecture_Correspondence_v0.1.md`） | `requests/WOM_DemandPlanning_4P_Definition_v0.1.md`、`docs/development/WOM_DemandPlanning_StepB_Report.md`〜`StepD5_Report.md`、[ロードマップ v0.6 の追記](design/drafts/Roadmap_WOM_Management_Cockpit_Product_Market_v0.6.md) |
| 授業の教材 | Lesson 000「お米が足りない」：台本と、rice から比較モデル（収穫・精米 +30%）を作る道具 `tools/lesson000_variants.py` | `docs/lessons/lesson000/`、`WOM_Lesson000_Public_Report.md` |

---

## 6. 開発の進め方

- **役割**（2026-11 時点）：大杉さん（Owner：方針・採否・実機確認・git）、GPT君（アーキテクト：ロードマップとレビュー）、GPT-MC君（経営コンサルタントの役：業務定義）、Claude君（設計・依頼書・検証・取りまとめ）、Code君（Claude Code：実装・実行）。過去に GPT-6 Astra君・GPT-6.1 Sol君・Gemini君が独立の調査・検証に加わった。
- **今どこにいるか**は [経営コックピットのロードマップ](design/drafts/Roadmap_WOM_Management_Cockpit_Product_Market_v0.6.md) の §0（今の位置。冒頭の v0.6・v0.5 の記録を含む）と §4（並行する作業と担当）を見る。
- **流れ**：依頼書（`requests/`）→ 実装 → 報告書（`docs/development/`）→ 検証（「止める理由」と「申し送り」を分ける）→ commit。依頼書と実装は別の commit にする。
- **BS-SEAF の一巡**：8 段階・誤りの型・標準の作法・報告書に残す記録は [BS-SEAF の進め方の知識](bsseaf/WOM_BSSEAF_Process_Knowledge.md)。最初の基準事例は化粧品（[検証報告](development/WOM_BSSEAF_Verification_Cosmetics_Report.md)）。
- **保護対象のコア**（`AGENTS.md` §10）：`backward_planner.py`、`forward_planner.py`、`plan_copy.py`、`plan_node.py`、`sc_tree.py`、`push_pull.py`。依頼書が無ければ変えない。変えるときは 3 層のテスト（単体・CSV からの結合・golden）を緑にし、大杉さんが diff を確かめる。
- **golden**：`tests/golden/*.json`（16 件。2026-10-30 に化粧品が加わった）と `tests/golden/legacy/`（3 件）。意図した変化のときだけ、変わるモデルを報告してから作り直す。プラグインの組はモデルの `recommended_plugins` と同じ（rice 以外は Holiday Calendar・Buffering Stock・Capacity Override、rice はこれに Rice Seasonal）。作るときは `--plugins` を明示する（`CLAUDE.md`、`tests/test_golden.py` の説明）。
- **テストの段**（`tests/README.md`、2026-10-15）：途中は `python -m tools.quick_check --smoke`（約 1 分）と、直した所の領域（`--area rice` など、`--changed` は変えたファイルから選ぶ）。全テスト（`--full`、約 36 分。2026-11-20 実測、1,346 件）は依頼書ごとに最後に 1 回。保護対象のコアを直したときは全テストと 3 層のテストが必須。依頼書には回す段を書く。新しいテストのファイルは `tests/conftest.py` の対応表に 1 行足す。golden を含む pytest は並行させない。
- **git**：Windows 側で行う。リモートは `composite_node`（`wom_development_composite_node`、default branch `wom-v1r6m0_BS-SEAF`。旧ブランチ `wom-v1r5m1_cap_trial` はそれまでの開発の記録として残す）。commit メッセージの下書きは `commit_msg*.txt`（git の対象外）。
- **誤読を招く名前**は見つけ次第、関連する資料をまとめて直す。黙った既定値（0・1・前の週）を作らない。

---

## 7. 今開いている課題（2026-10-15）

| 課題 | 状態 |
|---|---|
| rice の残り | rice は identity に移った（`WOM_RiceLegacyRetire_Report.md`）。2025 年産を計画に入れた（2026-10-16、`WOM_RiceOpeningCrop2025_Report.md`）。残り：年産上限の業務値（2025 年産 55,785 は仮定）、2026 年の休日がデータに無い、届かない需要が注文残として最後まで残る扱い（小売の米では失われる需要に近い）、収穫年ごとの価格と古い在庫の評価損、ぬか等の金額、rice の PPC の価格表（今は `data/ppc` の見本の規則）、大きな run での LOVEM `verify_run` のメモリ（`tools/lovem_interval_check.py` で照合） |
| 公開の前のサンプルの見直し | 済み（2026-10-09、`docs/development/WOM_SampleNames_PublicReview_Report.md`）。実在の企業・団体・製品の名前を一般名にした（値は不変）。スマートフォンのモデルは `smartphone-global-2026-2029`、古い方は削除。全モデルに golden。`tests/test_no_real_names.py`（公開の一覧＋手元だけの `private/real_name_denylist.txt`）。画像も確認済み（実名の写った画面 9 枚を削除、`docs/images/` の 12 枚は問題なし）。サンプルの 1 モデルは Owner の判断で削除。git の履歴は書き換えない（Owner の判断） |
| 需要の出どころ（4P） | 需要は `demand_forecast.csv` として外から与えられている。製品・価格・チャネル・販促（コトラーの 4P）から需要の ID を作り、出どころを ID の属性として持つ「需要の層」を、上位の層と同じくエンジンの外に置く構想（Owner、2026-10-09）。rice では「不足のとき、配分・価格・品目の誘導のどれで対応するか」を比べる題材になる |
| Backward の前倒しの上限 | 上位の層が OFF のとき上限が無い（`WOM_GenerationLine_UpperLayer_Report.md` §11.1） |
| 世代間の需要の移行 | 旧世代の残りの需要を新世代へ振り替える規則が無い |
| 歩留まり Part B | 投入の物量（良品 1 lot の裏に投入 1／y）、良品 1 lot 当たりの原価、画面の良品の上限の線（`WOM_YieldRate_PartA_Report.md` §6） |
| supply point の作り置きの在庫の表示 | 理由は分かった（§2.1、化粧品の試行 Q5）：工場の完成品在庫が supply point の I に表示される。表示（所在の名前）を工場に寄せるかは未決 |
| 在庫の保有費用・陳腐化の金額 | `vc_config.csv` の `holding_rate_weekly` を設定し、smartx などに Value Chain のマスターを用意してから |
| 画面の表示の誤読（化粧品のサンプルの登録で分かった、`WOM_BSSEAF_Cosmetics_RegisterSample_Report.md` §5） | Management の Tariff & FX パネルが空のとき「設定して」と出るが、原因は `edge_cost_master.csv` が見出しだけであること（メッセージと原因がずれる）。Inv Value・CCC・AR・AP が 0 と並ぶのは単価・回転日数が無いためで、「在庫が無い」と誤読しうる（未設定と 0 を分けていない。R12 と同じ問題）。PPC の Waterfall の GM（1 lot 当たりの平均）と KPI の GM（全体）が違う値で、同じ名前で並ぶ |
| Value Chain の金額の層（G1〜G5）：**すべて解決〔2026-11-12〕** | 化粧品の金額の試行（`docs/development/WOM_BSSEAF_Cosmetics_Money_M0_Report.md` §6）で分かった、Value Chain が表せないもの：外部の代理店のノードに置いた自社負担の費用（MDF）を計上せず issues にも出ない（G2）、関税の課税価格が振替価格だけ（G4、PPC も同じ）、CIF の運賃の負担（G5）。PPC は表せる。拡張するかは未決。**G3（sell-in の代理店の売上の週）は解決済み〔2026-11-08〕**：業務定義（`docs/design/drafts/WOM_G3_SellIn_Business_Definition_v0.1.md`、DC の実出荷の週に卸売の売上を 1 件）を Value Chain は改修なしで満たす（`docs/development/WOM_BSSEAF_Cosmetics_G3_SellIn_Verify_Report.md`）。PPC は代理店の leaf の出荷の週（1 週遅い）に立てる別の方式で、照合用の参考値として残す **G1（直販の売上比率の費用）も解決済み〔2026-11-08〕**：費目の表 `vc_sales_cost_rule.csv`（任意。無ければ従来どおり）で、販売の週に費目ごとに計上。表のあるノードでは `ppc_node_cost_rule.csv` の `basis=revenue` の行を PPC 用として扱い、二つの表の率がずれたら起動時に止まる（`docs/development/WOM_BSSEAF_Cosmetics_G1_SalesBasedCosts_Report.md`）。**G2（代理店向けの販促協賛金、MDF）も解決済み〔2026-11-12〕**：同じ表 `vc_sales_cost_rule.csv` に費目 `distributor_mdf` を外部の代理店の leaf に書くと、代理店への卸売の週に、税抜の卸売額 × 率を売り手（卸売をした拠点の会社）の販売費として 1 件ずつ計上する（取引通貨で小数第 2 位に四捨五入）。卸価格が無い・直販の leaf に書いた、は読み込みで止まる。外部の代理店の leaf に PPC の `basis=revenue` の行があって表の行が無ければ issues に出す。化粧品の正式サンプルは 5%（PPC との利益の差 0。PPC は代理店の leaf の出荷の週に 1 週遅れで立てる）（`docs/development/WOM_BSSEAF_Cosmetics_G2_DistributorMDF_Report.md`）。**G4（タイ向けの関税の課税価格）も解決済み〔2026-11-12〕**：任意の表 `vc_customs_valuation_rule.csv` に載せた区間では、課税価格 ＝ 評価用の商品価額（振替価格か明示の単価）＋ 価額に含まれない区間の運賃（1 回）＋ 保険・その他（明示の 0 を書く。空欄は未評価）、税額 ＝ 課税価格 × `ppc_tariff_rule.csv` の率。関税は受入の週（通関の確定の週の代用）に輸入する法人の在庫原価として 1 行。税額 0 なら行を立てず、出荷ごとの課税価格を `vc_customs_valuation.csv` に残す。PPC は振替価格だけに課税する参考値のまま（化粧品の 30% の試算で差 347,256 円）（`docs/development/WOM_BSSEAF_Cosmetics_G4_TariffBase_Report.md`）。**G5（CIF の運賃の負担）も解決済み〔2026-11-12〕**：任意の表 `vc_trade_terms.csv` で法人間の区間を `seller`・`1`（CIF 型：売り手が負担し価格に含む）と宣言すると、区間の運賃を出荷の週に売り手の法人間売上の原価として計上し、受け手の法人の原価（V1・法人）には足さず、lot のグループの原価にだけ 1 回足す（消去する未実現利益はその分小さい）。`buyer`・`0` は今までの動き、ほかの組合せは止まる。消去後の連結の利益とグループの在庫は変わらず、法人別の利益と消去前の列の週だけが動く（`docs/development/WOM_BSSEAF_Cosmetics_G5_CIF_Freight_Report.md`）。**これで化粧品の金額の積み残し（G1〜G5）はすべて解決し、正式サンプルで Value Chain と PPC の利益の差は 0 円** |
| 費用の規則の「行が無い」 | ノード・区間・関税の規則の行が無い組合せは、全 golden のモデルにある（`WOM_PPC_NoSilentFallback_Report.md` §6.1）。今は「費用なし」として扱い、件数だけを数える（Owner、2026-10-26）。明示の 0 の行を求めるかは、化粧品の費用を置く段階で、費用の種類ごとに決める |
| 計画の最初の週に置かれて作れない lot | Backward は計画の最初の週の能力を使うが、原料の区間があると Forward は作れない（§4.3 の 12）。記録を足すか、InBound のリードタイムの分の週を能力 0 とするかは未決（保護対象コア。Owner は今は記録だけ、2026-10-26） |
| 需要計画の画面の往復テストが 1 度だけ途中で止まった（2026-12-12、D4 の M1） | 販促を外した後の「実行」のあとで、案の記録が「実行中」のまま、段が始まらなかった。原因は不明。同じテストはその後 3 回続けて通った（`docs/development/WOM_DemandPlanning_StepD4_Report.md` §6 M1）。案が「実行中」のまま動かなくなったら、この件を調べる合図 |
| Cookie の CVS・soysauce の卸価格 | 仮の値（各モデルの README に根拠と損益分岐） |
