---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepB-measure-log-to-weekly-demand
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "この依頼書の commit 以降の HEAD（着手時の SHA を記録）"
  acceptance:
    ref: "この依頼書 §5（設計書 §6 の 1〜6 を試す）"
  status: "試行可能"
  stop_reasons: []
  next: implement
---

# Request Letter：需要計画 段 B — 施策の変更記録から、週次の需要（`demand_forecast.csv`）を作る

- 宛先：Code君／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-11）／版：v0.1
- 設計：`requests/WOM_DemandPlanning_StepB_MeasureLog_to_WeeklyDemand_v0.1.md`（§2 作るもの、§3 記録の列、§4 数量の式、§5 規則と止める条件、§6 受入、§7 決定）。業務定義：`requests/WOM_DemandPlanning_4P_Definition_v0.1.md` §6 段 B
- 範囲：**新しい道具と、その入力・テストだけを足す。** 既存の `tools/gen_demand_from_entry_plan.py`・`market_entry_plan.csv`・正式なサンプル・golden・Core・PPC・Value Chain は変えない。置き場所は、既存の構成に合わせて Code君が決める（`wom/engine/` の中には置かない）
- 守ること：**コミットメッセージのファイル（`commit_msgNNN.txt`）は作らない。** 設計担当が用意する（番号の重なりを防ぐため）

## 一言で

**施策の記録の表 `plan_measure_log.csv` から、既存と同じ形の `demand_forecast.csv` を作る新しい道具を足し、化粧品サンプルの需要を、1 行も違わず再現する。**

## 1. 入力：`plan_measure_log.csv`（設計書 §3・§4）

| 列 | 意味 |
|---|---|
| `measure_id`・`version` | 施策の識別と、記録の版 |
| `p_type` | `place`／`promotion`（段 B はこの 2 つ。`price`・`product` は、あっても処理せず、止めて理由を出す） |
| `measure_kind` | `channel_launch`／`launch_ramp`／`steady_level`（3 種類だけ。それ以外は止める） |
| `sku_id`・`region` | 製品・販路（`sc_tree_master.csv` の `leaf_out` の region にあること） |
| `start_week`・`end_week` | 始まる週・終わる週。**`end_week` は空欄のみ許可**（段 B） |
| `param_1`・`param_2` | 種類ごとの数値（下） |
| `evidence_class` | `primary`／`party`／`vendor`／`secondary`／`assumption`。**空欄は止める** |
| `basis_note` | 根拠の説明 |

| 施策の種類 | `param_1` | `param_2` | 数量への効き方 |
|---|---|---|---|
| `channel_launch` | 定常の週あたり lot | （使わない） | 開始週より前は 0。開始週以降の基準になる |
| `launch_ramp` | 立ち上げの週数 | 割合 | 開始（`channel_launch` の `start_week`）から `param_1` 週は、定常 × `param_2` を四捨五入（0.5 切り上げ）。以降は定常 |
| `steady_level` | 新しい定常の週あたり lot | （使わない） | `start_week` 以降の定常を差し替える（複数なら週の順に効く） |

- 1 つの製品 × 販路に、`channel_launch` は必ず 1 つ。`launch_ramp` は 0 または 1 つ。`steady_level` は複数でよい。
- `launch_ramp` の `start_week` は、対応する `channel_launch` の `start_week` と**同じ**にする。立ち上がりの期間は、週数から決める。
- 同じ製品 × 販路・同じ開始週の `steady_level` は、重複として止める（行の順で勝ち負けを決めない）。
- 同じ `measure_id` の複数の版は、一度の生成には採用する 1 版だけを渡す。入力に複数あれば止める（自動で最新版を選ばない）。
- **適用の順序（設計書 §5 の 1 と同じ）**：当週に有効な定常量を決める → 当週が立ち上げ期間なら、その定常量に割合を掛ける → 最後に一度だけ丸める。

## 2. 出力

- `demand_forecast.csv`：**既存と同じ形**（4 列 `sku_id,region,week,quantity`、改行 LF）。並びは、**通常の期間は `channel_launch` の行の順、助走の部分は既存の道具と同じ順**（助走の正規形）。`source` 列は足さない。
- `demand_generation_log.json` に相当する記録：入力の記録の内容と sha256、期間、製品 × 販路ごとの合計、**各週の量がどの施策の行から出たか**（週ごとに、開始・その週に適用された定常量の変更・立ち上がりの、それぞれの `measure_id` と `version`、入力の行番号）。既存の道具の記録と**同じ名前で上書きしない**（出力先を分ける。名前は Code君が決める）。

## 3. 規則と止める条件（設計書 §5）

- 丸め：四捨五入（0.5 は切り上げ）。既存の道具の実装（`Decimal`・`ROUND_HALF_UP`）と**同じ関数を使う**（`gen_demand_from_entry_plan` から import してよい。既存のファイルは変えない）。
- 止める条件（ファイル・行・値と直し方を出す。黙った既定値を作らない）：`channel_launch` が無い／重複、`launch_ramp` が複数、`launch_ramp` の `start_week` が `channel_launch` と違う、同じ開始週の `steady_level` の重複、同じ `measure_id` の複数の版、`end_week` が空でない、`start_week` が期間の外、数値が不正・負、種類・4P の値が未対応、`evidence_class` が空・未知の値、販路が計画の木に無い、鍵の重複。
- **対象外**（設計書 §5 の 6 と同じ）：価格・通貨の照合（入力の表に価格・通貨が無い）。実在名の検出は道具の中では行わず、commit する記録の表を、既存の `tests/test_no_real_names.py` の対象にする（そのテストが通ることを確かめる）。

## 4. やらないこと

- `channel_shift`（チャネル間の移動）、`promo_uplift`（販促）、`price`・`product` の施策、変更前後の比較（段 C）。
- 需要仮説の係数の推定、実績の取り込み、逆引き（段 F）。
- 既存の `market_entry_plan.csv` や、コックピット・案の実行への組み込み。まず単独の道具として足す（段階 A と同じ進め方）。

## 5. 受入の条件（設計書 §6）

試す場所：テスト。正式なサンプル `data/sample/cosmetics-sg-th-2027-2029` は**写しを作って**使い、元は変えない。

| # | 試すこと |
|---|---|
| 1 | 化粧品の 8 つの製品 × 販路（美容液・クリーム × 直営店・EC・代理店 SG・代理店 TH）について、施策の記録（`channel_launch`・`launch_ramp`）を作り、道具が作る `demand_forecast.csv` が、正式サンプルの `demand_forecast.csv` と**1 行も違わず**一致する（値・並び・改行）。記録の数値は、サンプルの README の仮定（A7・A8）と、サンプルの CSV から読む。`evidence_class` は `assumption`、`basis_note` に「教育用の仮定」と書く |
| 2 | 同じ値で、既存の `market_entry_plan.csv`（写しの上に作る）経由で作った `demand_forecast.csv` とも、1 行も違わず一致する（2 つの経路の一致） |
| 3 | 道具が作った需要で、化粧品の写しを計画した結果が、現在の結果と一致する（需要が同一なら同一になるはずだが、一度は計画を回して確かめる） |
| 4 | 出力の記録から、各週の量を、施策の行（`measure_id`・`version`）までたどれる |
| 5 | §3 の止める条件のそれぞれが、理由付きで止まる（1 条件につき 1 テスト以上） |
| 6 | 既存の道具・正式なサンプル・golden・Core を変えていない（既存のテストが全部通る） |

- `steady_level` と、立ち上げ期間をまたぐ組み合わせは、化粧品には無い。次の**人工例を、テストの期待値として入れる**：W10 開始・定常 5 lot・立ち上げ 4 週・割合 0.5・W12 から定常 9 lot → **W10〜W14 が 3・3・5・5・9**（W09 以前は 0）。ほかの組み合わせ（定常変更が立ち上げ期間の前・後、割合 1.0 など）は、手で計算して追加してよい。
- 化粧品の記録の表は、**写しのモデルの中だけ**に作る。正式なサンプルには置かない（置くかどうかは、設計側で後から決める）。必要なら、報告の付録に例として載せる。

## 6. 報告

`docs/development/WOM_DemandPlanning_StepB_Report.md` に、「止める理由」と「申し送り」を分けて書く。§5 の 6 項目ごとに、結果（合格／不合格）と、確認の方法（実機／コードを読んだだけ）を表にする。`python -m tools.quick_check --changed` と `--area golden` の結果も書く。名前や列の選択に迷った点は、一言で言い表した選択肢と推奨を添えて、大杉さんに戻す。
