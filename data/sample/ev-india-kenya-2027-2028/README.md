# ev-india-kenya-2027-2028

インドで組み立てる EV（**C model**、製品 ID `EV_C`）を、ケニアの市場で売るモデル。
**ケニアの対象市場の需要の 10%** を取る前提で、需要と能力を決めた。

**架空のメーカー・架空の車種の、教育・実証用のモデルである。** 実在の企業・ブランドの名前や値は使っていない。
市場の規模・税率・価格は公開の報道から取った**仮定**で、業務の判断に使える精度ではない（下の「根拠」と「既知の限界」）。

## 業務の問い

インドの工場の能力をケニア向けに週 16 台割り当てて、ケニアの対象市場の 10% を取れるか。
インドの港からモンバサ港までの海上輸送と、モンバサ・ナイロビの在庫で、販売開始から欠品なく届けられるか。
輸入関税・物品税・為替（INR／KES／USD）を入れて、チャネルごとにいくら残るか。

## 物理のネットワーク

```text
InBound（インド）
  Battery_Pack_IN（電池パック）    → Battery_Pack_Yard   ┐
  Drive_Body_Kit_IN（駆動・車体）  → Drive_Body_Kit_Yard ┴→ Assembly_IN_C（組立工場）
                                                              ↓ SP_EV_C_KE（供給点、仮想）
OutBound（ケニア）
  DC_Mombasa_Port（モンバサ港の輸入 DC、在庫バッファ） → DC_Nairobi（ナイロビ DC）
      → KE_NBO_Own（ナイロビ直営ショールーム、自社 ①）
      → KE_Dealer（地方の外部ディーラー網、外部 ②）
      → KE_Online_Fleet（オンライン直販・法人フリート、自社ネット ③）
```

- 物理の区間は supply point を飛ばして `Assembly_IN_C → DC_Mombasa_Port` と結ぶ（Start Here §2.1）。国境を越えるのはこの区間で、関税もここに置く（R9）。
- 2 つの部材は Stock Yard（Kitting Gate）を通る。全部材が揃った lot だけが組み立てられる（ev-thailand-2026_update と同じ形）。
- `demand_forecast.csv` の `region` は leaf_out の識別子（`KE_NBO_Own` など）で、地理ではない。

| ノード | `lt_wks`（親→自分） | `ss_days` | 意味 |
|---|---:|---:|---|
| Battery_Pack_IN | 2 | — | 電池パックの供給（セル輸入・国内パック組立） |
| Drive_Body_Kit_IN | 1 | — | 工場近郊の部品供給 |
| Assembly_IN_C | （空欄） | — | 組立。`parent_node` が空の MOM の `lt_wks` は使われないので置かない |
| DC_Mombasa_Port | **4** | 14 | インド南部の港→モンバサの海上輸送（約 2〜2.5 週）＋船積み・荷揚げ・通関。在庫のバッファ（`buffering_stock_flag=1`） |
| DC_Nairobi | 1 | 7 | モンバサ→ナイロビ（鉄道・トラック、約 500 km） |
| 各 leaf_out | 1 | — | ナイロビ DC から各チャネルへの配送 |

## 単位

**1 lot ＝ 1 台**（`cpu_size=1`）。需要・能力は台、価格・費用は **1 台当たり、VAT 抜き**。報告の通貨は **INR**（インドのメーカーの本社）。

## 期間

| 項目 | 値 |
|---|---|
| 販売の期間 | 2027-W01〜2028-W52（104 週） |
| 助走 | `warmup_lt=17`（R3）。計画は 2026-W37 から 121 週 |
| 助走の行 | 最初の実行で `warmup.py` が `demand_forecast.csv`（需要 0）・`capacity_plan.csv`（最初の実週の能力を写す）に `source=warmup` の行を書いた。以後の実行では書き換わらない |

最上流の部材から市場までの累積（B＋X1）は 2＋4＋2（ss 14 日）＋1＋1（ss 7 日）＋1 ＝ 11 週で、17 週の助走に収まる。
立ち上がりの注文残（startup CO）は出ない（下の「結果」）。

## 10% の需要の決め方

### 対象市場の定義

「C model が競合する市場」＝ **ケニアの新車の乗用車（セダン等）の市場**とした。

| 候補 | 年間の台数 | 採否 |
|---|---:|---|
| ケニアの電動の乗用車の登録（2024 年、約 123 台） | 約 120 | 採らない。10% は年 12 台で、事業の計画にならない。EV の登録の 9 割は電動二輪 |
| **新車の乗用車の登録（KNBS、2024 年 5,367 台／2023 年 6,378 台）** | **約 5,400〜6,400** | **採る**。C model は新車の小型車の代替として売る |
| 新車の全車種（KMI の会員の販売、2024 年 約 11,000 台） | 約 11,000 | 採らない。トラック・バスを含む |
| 中古の輸入車を含む市場 | 不明（中古が主流） | 採らない。年間の台数を確かめられる出典が見つからなかった |

### 計画の値

| 年 | 対象市場（仮定） | 10% | 需要 CSV の合計 |
|---|---:|---:|---:|
| 2027 | 5,500 台（2024 年 5,367 台に回復を少し見込む） | 550 台 | **481 台**（販売開始から 13 週は 50% の立ち上がり） |
| 2028 | 5,700 台（＋約 3.6%） | 570 台 | **570 台** |
| 合計 | | | **1,051 台** |

- チャネルの配分：直営ショールーム 45%、ディーラー網 35%、オンライン・フリート 20%（仮定）。
- 週の値は「年の 10% × 配分 ÷ 週数」の累積を四捨五入して作った（年の合計が 10% に一致する）。季節の波は置いていない。
- 週の需要は 4〜12 台（ピーク 12 台／週）。

| チャネル | 2027 | 2028 | 合計 |
|---|---:|---:|---:|
| KE_NBO_Own | 217 | 256 | 473 |
| KE_Dealer | 168 | 200 | 368 |
| KE_Online_Fleet | 96 | 114 | 210 |

### 能力

`capacity_plan.csv`：`Assembly_IN_C` の `max_supply` ＝ **16 台／週**（ピーク週 12 台 × 1.3 を切り上げ。インドの工場の全体の能力のうち、ケニア向けの割当）。
全販売期間の週に行を置いた（R5）。部材の供給者・DC の能力は置いていない（上限なし）。

## 金額（PPC）の仮定

規則は全部このフォルダの中にある（共有の規則 `data/ppc` は使わない、R22）。

| # | 仮定 | 値 |
|---|---|---|
| M1 | 為替（期間中一定） | 1 USD ＝ 88 INR、1 KES ＝ 0.68 INR（USD/KES ≈ 129）。`ppc_fx_rate.csv` |
| M2 | 部材の仕入 | 電池パック 400,000 INR、駆動・車体キット 350,000 INR（1 台当たり） |
| M3 | 組立の加工費 | 80,000 INR（`ppc_node_cost_rule.csv`） |
| M4 | 輸出の価格（振替価格、FOB インド） | USD 11,500（＝1,012,000 INR）。`ppc_transfer_price_rule.csv` |
| M5 | 海上運賃・保険（インド→モンバサ） | USD 1,200＋振替価格の 0.5%（`ppc_edge_cost_rule.csv`、物理の区間だけ、R8） |
| M6 | **輸入関税 25%**（EAC の共通対外関税の完成車の税率、振替価格に課税） | `ppc_tariff_rule.csv` の `Assembly_IN_C->DC_Mombasa_Port` |
| M7 | **物品税 10%**（(CIF＋輸入関税) × 10% の固定額近似、202,500 KES） | `DC_Mombasa_Port` のノード費用 |
| M8 | IDF 2.5%・RDL 2%（CIF 比）＋港湾・通関・保税保管 | 120,000 KES（同上） |
| M9 | 国内輸送 | モンバサ→ナイロビ 50,000 KES、ナイロビ→直営 8,000・ディーラー 25,000・オンライン 10,000 KES |
| M10 | ナイロビ DC の PDI・保管 | 25,000 KES |
| M11 | 販売価格（VAT 16% 抜き） | 直営 2,900,000 KES、ディーラーへの卸 2,550,000 KES、オンライン・フリート 2,750,000 KES |
| M12 | チャネルの販売費 | 直営 売上の 8%、ディーラー支援 2%、オンライン 5% |

`ppc_profit_zone_rule.csv` は見出しの行だけ（cosmetics と同じ。利益の配分の規則は置かない）。`ppc_node_profit_zone.csv` はノード→国の対応（Management の Landed Cost の国別の集計に使う）。
`edge_cost_master.csv`・`node_cost_master.csv` は見出しの行だけ（Management の Tariff & FX パネルは空になる）。

## Value Chain（法人別・連結、Cost Debugger）

Management → Value Chain・Cost Debugger の台帳を作るためのマスター（2026-12-07 に追加）。台帳は Planning Engine の実行の後に自動で作られる。

| ファイル | 中身 |
|---|---|
| `vc_config.csv` | 報告通貨 INR、共通通貨 USD、報告の開始 2027-W01 |
| `vc_entity.csv` | インド本社 `E_IN`（INR）、ケニア販社 `E_KE`（KES）、外部の供給者 `EXT_SUP_IN`、外部のディーラー網 `EXT_CH_KE_DEALER` |
| `vc_node_assignment.csv` | 部材の供給者＝外部。Stock Yard・工場・供給点＝`E_IN`。モンバサ・ナイロビの DC、直営、オンライン＝`E_KE`。ディーラー網＝外部（②） |
| `vc_price_rule.csv` | ディーラーへの卸 2,550,000 KES（`DC_Nairobi->KE_Dealer`）。法人間の価格（工場→モンバサ）は `ppc_transfer_price_rule.csv` の USD 11,500 を使う（両方に書くと止まる） |
| `vc_sales_cost_rule.csv` | 直営 8%・オンライン 5%（`sga_cost`）、ディーラー向けの販促協賛金 2%（`distributor_mdf`、`marketing_cost`、負担はケニア販社）。`ppc_node_cost_rule.csv` の率と同じ |

Cost Debugger の Lot_ID の例：`EV_C:KE_NBO_Own:2027-W10:00001`（形式は `{sku_id}:{region}:{要求週}:{連番5桁}`）。

`python -m tools.valuechain_run` の結果：数量の保存 OK、未評価 0、issues 0、未実現利益の消去後（第 2 回）の週の差 0。
売上・費用の各行・利益の合計（307,671,200 INR）が PPC と台帳で一致（差 0）。

**直した台帳の不具合（2026-12-07）**：前は「加工・取扱」が台帳で 33,680,000 INR 多かった（＝421 lot × 組立の加工費 80,000 INR）。
2 つの部材が工場に別の週に着いた lot で、台帳（`wom/valuechain/ledger.py` の `_receipt`）が部材の記録をまとめるときに
「加工費を計上済み」の印を引き継がず、加工費を 2 回計上していた。印を引き継ぐように直した（テスト `tests/test_valuechain_assembly_merge.py`）。
部材を 2 つ持つ組立（Stock Yard）と Value Chain のマスターを両方持つサンプルはこのモデルだけで、ここで初めて表に出た。

## 実行の方法

```bash
python -m tools.run_headless_from_folder --model-dir data/sample/ev-india-kenya-2027-2028
```

GUI：`python -m main` → Load Model Folder でこのフォルダ → Run Planning Engine。プラグインは `recommended_plugins`（golden の無いモデルの `safe` の組）に合う。

## 結果（headless、2026-12-07）

| 項目 | 値 |
|---|---|
| 期間 | 2026-W37 から 121 週 |
| 需要と供給 | 需要 1,051 台を全量出荷（各 leaf_out の P＝S、全ノードで CO 0）。能力の繰り延べ 0 |
| 在庫 | DC_Mombasa_Port の I 最大 23 台（約 2 週分＝`ss_days=14`）、DC_Nairobi 最大 12 台。工場・Stock Yard は 0 |
| PPC | `評価済み`。売上 1,963,568,000 INR、費用 1,655,896,800 INR、粗利 307,671,200 INR（**15.7%**）。関税 265,903,000 INR |
| trust event | 312 件すべて `TARIFF_SHOCK`（関税が振替価格の 20% を超える。25% の関税の当然の結果で、データの誤りではない） |

| チャネル | 売上（INR/台） | 費用（INR/台） | 粗利率 |
|---|---:|---:|---:|
| 直営ショールーム | 1,972,000 | 1,627,160 | 17.5% |
| ディーラー網（卸） | 1,734,000 | 1,515,640 | 12.6% |
| オンライン・フリート | 1,870,000 | 1,564,260 | 16.3% |

**輸入関税を 0% にした場合**（EV の輸入関税の免除の報道がある。下の根拠）：粗利率 **29.2%**、trust event 0（このフォルダは変えず、写しで試算）。

## 根拠（出典、2026-12-07 に確認）

- 新車の乗用車の登録（KNBS、2023 年 6,378 台→2024 年 5,367 台）：[The Star 2025-05-06](https://www.the-star.co.ke/news/infographics/2025-05-06-motor-vehicles-registered-in-kenya-in-2024)
- 新車の販売（KMI、2024 年 国内 11,059 台）：[Business Daily](https://www.businessdailyafrica.com/bd/corporate/industry/manufacturing/assembled-cars-fall-to-7-year-low-despite-incentives-5003820)、[Kenyans.co.ke](https://www.kenyans.co.ke/news/108358-car-sales-drop-three-year-low-amid-credit-challenges)
- 電動の乗用車（2024 年 約 123 台、累計 318 台）・EV 全体 5,294 台（2024 年、9 割は二輪）：[Citizen Digital](https://citizen.digital/article/kenyas-electric-vehicles-doubled-to-5294-in-2024-n362192)、[CleanTechnica 2026-06-22](https://cleantechnica.com/2026/06/22/kenya-is-surprisingly-one-of-the-slowest-markets-in-africa-when-it-comes-to-adoption-of-electric-cars/)
- EV の輸入関税の免除の指示（報道）・完成車の関税の引下げ：[The Standard](https://www.standardmedia.co.ke/sports/amp/business/2001549955/how-treasurys-tax-proposals-are-threatening-to-stall-ev-momentum)
- 物品税 10%（2019 年に 20%→10%）・Finance Bill 2026 の VAT の扱い：[AllAfrica 2026-05](https://allafrica.com/stories/202605190803.html)、[KPMG Finance Act 2025](https://assets.kpmg.com/content/dam/kpmg/ke/pdf/tax/2025/Finance_Act%202025_KPMG_Analysis.pdf)

## 既知の限界

- **税率は確かめていない。** 輸入関税 25% は EAC の共通対外関税の完成車の一般的な率を置いた。EV の免除の指示（報道）、Finance Bill 2026 の VAT の扱いは、KRA の公示で確かめる必要がある。関税 0% の試算は上のとおり。
- 物品税・IDF・RDL は CIF 比の率を固定額に直して置いた（PPC の規則は振替価格だけに課税するため）。価格・為替を変えたら手で直す。
- 対象市場は新車の乗用車だけ。中古の輸入車（ケニアの主流）からの代替は数えていない。
- 為替は一定。KES・INR の変動は置いていない。
- 休業を置いていない（`holiday_calendar.csv` は見出しの行だけ）。インドの祝祭日の工場の休業を入れるなら、複数の部材（Stock Yard）を持つ工場の休業の扱い（CLAUDE.md の既知の事象）を確かめてから。
- 歩留まり・季節の波・世代交代は置いていない。
- golden は作っていない（作るかは大杉さんが決める）。GUI での実機の確認はまだ。

## このフォルダの CSV について

登録した CSV を正本とする。値を変えるときは CSV を直接直す。
