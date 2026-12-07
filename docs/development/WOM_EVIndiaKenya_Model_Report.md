# WOM 報告書：インド製 EV「C model」をケニアで売るモデルの作成（ev-india-kenya-2027-2028）

- 日付：2026-12-07
- ブランチ：`wom-v1r6m0_BS-SEAF`（コミットはしていない。git は大杉さんが行う）
- モデル：`data/sample/ev-india-kenya-2027-2028/`（CSV 28 本＋README）
- モデルの詳しい仮定と出典：同じフォルダの `README.md`（正本）

---

## 0. 要約

| 項目 | 結果 |
|---|---|
| モデルの作成 | インドの組立工場からケニアの 3 つの販売チャネルまでを 1 製品 `EV_C` で定義した。実在の企業・ブランドの名前は使っていない |
| 需要 | ケニアの新車の乗用車の市場の 10%。2027〜2028 年の合計 1,051 台 |
| headless | エラーなし。全 1,051 台を出荷し、全ノードで CO 0（立ち上がりも含む）。PPC の粗利率 15.7%（INR） |
| Value Chain の台帳 | マスター 5 本を足して台帳を作った。売上・費用の各行・利益の合計が PPC と一致（利益 307,671,200 INR） |
| 見つけた不具合 | 台帳が組立の加工費を 2 回計上していた（421 lot × 80,000 INR）。`wom/valuechain/ledger.py` を 1 行直し、テストを足した |
| LOVEM | 観測のデータを作り、照合はすべて一致（31,944 / 31,944） |
| 保護対象のコア・golden | 変えていない |
| 未確認 | GUI での実機の確認、LOVEM Viewer の窓での確認 |

---

## 1. 依頼の内容

親のセッションからの依頼（要旨）：

1. `docs/WOM_Start_Here.md` を読み、WOM のモデルの定義の仕方を確かめる（必須のマスター CSV、フォルダの形、手本のモデル、プラグイン、`planning_config.csv`）。
2. インドで作りケニアで売る EV「C model」のモデルを、`data/sample/` に新しいフォルダとして作る。
3. 需要と能力は「ケニアの対象市場の需要の 10%」。市場の規模は出典のある推定から決め、仮定と出典を README に書く。
4. インド側は InBound（leaf_in の部材の供給者、組立の MOM、supply point）、ケニア側は OutBound（モンバサ港の輸入 DC・ナイロビ DC、leaf_out の販売チャネル）。現実的なリードタイム、関税と為替（INR／KES／USD）、PPC の CSV、node_master の座標を入れる。
5. 完了の条件：`python -m tools.run_headless_from_folder` でエラーなく動き、PSI が妥当で、助走と立ち上がりの CO を `planning_config.csv` で扱っていること。README に構造と 10% の決め方があること。結果をオーナー向けにまとめること。
6. 制約：保護対象のコアと golden に触らない。git add・commit をしない。

そのあと、大杉さんから次の依頼が続いた。

- Cost Debugger に入れる Lot_ID の例を示す（→ §5）。
- 台帳の作り方を教える（→ §5。マスターを足して台帳を作った）。
- 台帳の加工費の二重計上を直す（→ §6）。
- LOVEM Viewer の起動コマンドを示す（→ §7）。

---

## 2. 進め方

1. Start Here と、手本のモデル（Cookie-jp-2026、ev-thailand-2026_update、ev-europe-2026、cosmetics-sg-th-2027-2029）を読んだ。
2. CSV を作るスクリプト（作業用。リポジトリの外）でモデルのフォルダを作った。
3. headless で回し、PSI・CO・在庫・PPC を確かめた。関税 0% の写しでも試算した（フォルダは変えていない）。
4. 全サンプルを走査するテスト（実在の名前の検査など）を回した。
5. Value Chain のマスターを足し、台帳を PPC と突き合わせ、見つけた差の原因を直した。
6. LOVEM の観測を回して照合した。

---

## 3. モデルの構造

### 3.1 ネットワーク

```text
InBound（インド）
  Battery_Pack_IN（電池パック）    → Battery_Pack_Yard   ┐
  Drive_Body_Kit_IN（駆動・車体）  → Drive_Body_Kit_Yard ┴→ Assembly_IN_C（組立工場、MOM）
                                                              ↓ SP_EV_C_KE（供給点、仮想）
OutBound（ケニア）
  DC_Mombasa_Port（モンバサ港の輸入 DC、在庫バッファ） → DC_Nairobi（ナイロビ DC）
      → KE_NBO_Own（ナイロビ直営ショールーム）
      → KE_Dealer（地方の外部ディーラー網）
      → KE_Online_Fleet（オンライン直販・法人フリート）
```

- 部材は 2 つで、それぞれ Stock Yard（Kitting Gate）を通る。全部材が揃った lot だけを組み立てる（ev-thailand-2026_update と同じ形）。
- 国境を越える区間は `Assembly_IN_C → DC_Mombasa_Port` で、関税もここに置いた。
- `demand_forecast.csv` の `region` は leaf_out の識別子（地理ではない）。
- 全ノードに `node_master.csv` の座標を入れた（World Map で「座標なし」0）。

### 3.2 リードタイムと安全在庫

| ノード | `lt_wks`（親→自分） | `ss_days` | 意味 |
|---|---:|---:|---|
| Battery_Pack_IN | 2 | — | 電池パックの供給 |
| Drive_Body_Kit_IN | 1 | — | 工場近郊の部品供給 |
| Assembly_IN_C | 空欄 | — | `parent_node` が空の MOM の `lt_wks` は使われないので置かない |
| DC_Mombasa_Port | 4 | 14 | インド南部の港→モンバサの海上輸送（約 2〜2.5 週）＋船積み・荷揚げ・通関。在庫のバッファ |
| DC_Nairobi | 1 | 7 | モンバサ→ナイロビ（約 500 km） |
| 各 leaf_out | 1 | — | ナイロビ DC から各チャネルへ |

### 3.3 期間と助走

- 販売の期間：2027-W01〜2028-W52（104 週）。1 lot ＝ 1 台。
- `planning_config.csv` に `warmup_lt=17`。計画は 2026-W37 から 121 週。最初の実行で `warmup.py` が助走の行（`source=warmup`）を書いた。
- 最上流から市場までの累積（B＋X1）は 11 週で、17 週の助走に収まる。

---

## 4. 10% の需要と能力

### 4.1 対象市場

対象市場は「ケニアの新車の乗用車」にした（KNBS の登録、2024 年 5,367 台）。

- 電動の乗用車だけ（2024 年 約 123 台）だと、10% は年 12 台で事業の計画にならないため採らなかった。
- 新車の全車種（トラック・バスを含む）と中古の輸入車は採らなかった。理由は README の表。

### 4.2 需要（`demand_forecast.csv`）

| 年 | 対象市場（仮定） | 10% | 需要の合計 |
|---|---:|---:|---:|
| 2027 | 5,500 台 | 550 台 | 481 台（販売開始から 13 週は 50% の立ち上がり） |
| 2028 | 5,700 台 | 570 台 | 570 台 |
| 合計 | | | **1,051 台** |

- チャネルの配分（仮定）：直営 45%、ディーラー網 35%、オンライン・フリート 20%。
- 週の需要は 4〜12 台。季節の波は置いていない。

### 4.3 能力（`capacity_plan.csv`）

`Assembly_IN_C` の `max_supply` を 16 台／週にした（ピーク週 12 台 × 1.3 を切り上げ。インドの工場のうちケニア向けの割当）。全販売期間の週に行を置いた。

---

## 5. 金額：PPC と Value Chain

### 5.1 PPC の仮定（主なもの）

| 項目 | 値 |
|---|---|
| 為替（一定） | 1 USD ＝ 88 INR、1 KES ＝ 0.68 INR |
| 部材の仕入 | 電池パック 400,000 INR、駆動・車体キット 350,000 INR |
| 組立の加工費 | 80,000 INR |
| 振替価格（FOB インド） | USD 11,500 |
| 輸入関税 | 25%（振替価格に課税） |
| 物品税・IDF・RDL・港湾 | モンバサ DC の費用として固定額で置いた（202,500 KES＋120,000 KES） |
| 販売価格（VAT 抜き） | 直営 2,900,000 KES、ディーラーへの卸 2,550,000 KES、オンライン 2,750,000 KES |
| 販売費 | 直営 8%、ディーラー向けの販促協賛金 2%、オンライン 5% |

規則は全部モデルのフォルダの中にある（共有の `data/ppc` は使わない）。

### 5.2 Value Chain のマスター（追加）

Cost Debugger は Value Chain の台帳を読むので、Cookie-jp-2026・cosmetics と同じ形でマスターを 5 本足した。

| ファイル | 中身 |
|---|---|
| `vc_config.csv` | 報告通貨 INR、共通通貨 USD、報告の開始 2027-W01 |
| `vc_entity.csv` | インド本社 `E_IN`（INR）、ケニア販社 `E_KE`（KES）、外部の供給者、外部のディーラー網 |
| `vc_node_assignment.csv` | 工場まで＝`E_IN`、モンバサ・ナイロビの DC と直営・オンライン＝`E_KE`、ディーラー網＝外部 |
| `vc_price_rule.csv` | ディーラーへの卸 2,550,000 KES |
| `vc_sales_cost_rule.csv` | 直営 8%・オンライン 5%（`sga_cost`）、販促協賛金 2%（`distributor_mdf`） |

途中で直したこと：

| 起きたこと | 原因 | 直し方 |
|---|---|---|
| 台帳の読み込みが「価格が 2 か所に書かれている」で止まった | 法人間の価格を `vc_price_rule.csv` にも書いていた。Value Chain は `ppc_transfer_price_rule.csv` から読む | `vc_price_rule.csv` から法人間の行を消した |
| issues が 684 件出た | 売上比の販売費は `vc_sales_cost_rule.csv` が要る。外部のディーラーの 2% は販促協賛金として読む必要がある | `vc_sales_cost_rule.csv` を足し、`ppc_node_cost_rule.csv` のディーラーの行の費目を `sga_cost` から `marketing_cost` に変えた（金額は同じ） |

Cost Debugger の Lot_ID の例：`EV_C:KE_NBO_Own:2027-W10:00001`（形式 `{sku_id}:{region}:{要求週}:{連番5桁}`、連番は 00001 から）。

台帳は Planning Engine の実行の後に自動で作られる。CSV で出すときは `python -m tools.valuechain_run`。

---

## 6. 見つけて直した不具合：台帳の組立の加工費の二重計上

### 6.1 症状

台帳の「加工・取扱」が PPC より 33,680,000 INR 多かった。これは 421 lot × 組立の加工費 80,000 INR にあたる。1,051 lot のうち 421 lot で、工場の加工費の行が 2 行あった。

### 6.2 原因

`wom/valuechain/ledger.py` の `_receipt`：

1. 2 つの部材が工場に別々の週に着くと、加工費は先に着いた部材の記録に付き、「計上済み」の印（`costs_done`）が付く。
2. 後の部材が着いて 2 つの記録を 1 つにまとめるとき、残す記録にこの印を引き継いでいなかった。
3. そのため、まとめた記録に加工費がもう一度計上された。

モデルの CSV の誤りではない。部材を 2 つ持つ組立（Stock Yard）と Value Chain のマスターを両方持つサンプルはこのモデルだけなので、ここで初めて表に出た。

### 6.3 直し方

まとめるときに印を引き継ぐ 1 行を足した（コメント付き）：

```python
keep.costs_done |= other.costs_done
```

`ledger.py` は保護対象のコアではない。

### 6.4 テスト

`tests/test_valuechain_assembly_merge.py`（新規、3 件）。`tests/conftest.py` の対応表に 1 行足した（領域 `ppc`）。

- 工場の加工費の行が lot ごとに 1 行で、合計が 1,051 × 80,000 INR。
- `vc_ppc_comparison.csv` の「加工・取扱」の差が 0。
- 直した行がソースにあること。

### 6.5 直した後の結果

- 売上、費用の各行、利益の合計（307,671,200 INR）が PPC と台帳で一致（差 0）。
- 数量の保存 OK、issues 0、未評価 0、未実現利益の消去後の週の差 0。
- 既存の Value Chain のテスト、`test_stage_d_part0.py`、Cost Debugger のテストと合わせて 146 件がすべて通った。
- golden には影響しない（headless の実行は台帳を使わない）。

---

## 7. LOVEM

観測のデータを作ってから Viewer で開く 2 段で動かす。

```powershell
python -m tools.lovem_observe --model-dir data/sample/ev-india-kenya-2027-2028 --out output/lovem/ev-india-kenya-2027-2028/run_A
```

```powershell
python -m wom.lovem.viewer output/lovem/ev-india-kenya-2027-2028/run_A
```

- 観測は実行済み（約 17 秒）。照合 31,944 / 31,944 が一致（`all_match=True`）。出力は `output/`（git の対象外）。
- 例の Lot_ID `EV_C:KE_NBO_Own:2027-W10:00001` が観測のデータにあることを確かめた。Viewer の窓での確認はしていない。
- `--help` は PowerShell の文字コード（cp932）だと表示の途中で止まる。先に `$env:PYTHONIOENCODING="utf-8"` を実行する。

---

## 8. 結果（headless、2026-12-07）

```powershell
python -m tools.run_headless_from_folder --model-dir data/sample/ev-india-kenya-2027-2028
```

| 項目 | 値 |
|---|---|
| 期間 | 2026-W37 から 121 週 |
| 需要と供給 | 1,051 台を全量出荷。全ノードで CO 0、能力の繰り延べ 0 |
| 在庫 | DC_Mombasa_Port の I 最大 23 台（約 2 週分）、DC_Nairobi 最大 12 台。工場・Stock Yard は 0 |
| PPC | 売上 1,963,568,000 INR、費用 1,655,896,800 INR、粗利 307,671,200 INR（15.7%）、関税 265,903,000 INR |
| trust event | 312 件すべて `TARIFF_SHOCK`。関税 25% が振替価格の 20% を超えるためで、データの誤りではない |
| 関税 0% の試算（写し） | 粗利率 29.2%、trust event 0 |

| チャネル | 粗利率 |
|---|---:|
| 直営ショールーム | 17.5% |
| ディーラー網（卸） | 12.6% |
| オンライン・フリート | 16.3% |

全サンプルを走査するテスト（`test_no_real_names`、`test_rice_retire`、`test_public_readiness`、`test_stage_d_part0`、`test_ppc_no_silent_fallback`）は 88 件が通った。

---

## 9. 変えたファイル

| ファイル | 変更 |
|---|---|
| `data/sample/ev-india-kenya-2027-2028/`（新規） | CSV 28 本＋README |
| `wom/valuechain/ledger.py` | `_receipt` に 1 行（印の引き継ぎ）とコメント |
| `tests/test_valuechain_assembly_merge.py`（新規） | 台帳の回帰テスト 3 件 |
| `tests/conftest.py` | テストのファイルと領域の対応表に 1 行 |
| `docs/development/WOM_EVIndiaKenya_Model_Report.md`（新規） | 本報告書 |

保護対象のコア（`backward_planner.py` など 6 本）と golden（`tests/golden/`）は変えていない。改行はすべて LF。

---

## 10. 大杉さんに決めていただくこと

1. **税率**：輸入関税 25%、物品税 10%、その他の課徴金 4.5% は確かめていない仮定。EV の輸入関税の免除の報道と、Finance Bill 2026 の VAT の扱いがある。KRA の公示で確かめる必要がある（関税 0% なら粗利率 29.2%）。
2. **golden**：このモデルの golden を作るか。
3. **インドの工場の休業**：入れていない。部材を複数持つ工場に休業を置くと擬似の CO が出る既知の事象（CLAUDE.md）があるため、その扱いを確かめてから。

## 11. 残っている確認

- GUI での実機の確認（Load Model Folder → Run Planning Engine → Cost Debugger で `EV_C:KE_NBO_Own:2027-W10:00001` の加工費が 1 回だけ出ること）。
- LOVEM Viewer の窓での確認。
- コミット（大杉さんが行う）。
