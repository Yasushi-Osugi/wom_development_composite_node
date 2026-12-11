---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepC2-promo-uplift-and-rebound
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "この依頼書の commit 以降の HEAD（着手時の SHA を記録）"
  acceptance:
    ref: "この依頼書 §3（設計書 §6 の 1〜9）"
  status: "試行可能"
  stop_reasons: []
  next: implement
---

# Request Letter：需要計画 段 C2 — 期間限定の販促 `promo_uplift` と、販促後の落ち込み `promo_rebound`

- 宛先：Code君／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-11）／版：v0.1
- 設計：`requests/WOM_DemandPlanning_StepC2_PromoUplift_v0.1.md`（§3 種類、§4 数量の式と人工例、§5 止める条件、§6 受入、§7 決定）。前段：`requests/WOM_DemandPlanning_StepC_Compare_and_ChannelShift_v0.1.md`、`docs/development/WOM_DemandPlanning_StepC_Report.md`
- 範囲：**(1) 段 B の道具 `tools/gen_demand_from_measure_log.py` に、施策の種類 `promo_uplift`・`promo_rebound` を足す。(2) 比較の道具（`tools/compare_measure_logs.py`）の**最小の変更を、今回の範囲に含める**：(1) トレースの `promo`・`rebound` を、`launch`・`steady`・`ramp` と同じく、量を出した行として読む。(2) `shift` が依存する移り先の行にも、`promo`・`rebound` を含める（直営店の販促で EC が減る場合に、原因を直営店の販促までたどれるようにする）。出力の列・並び・WOM Core は変えない。**（現在の比較の道具は、トレースの `launch`・`steady`・`ramp`・`shift` だけを読むので、そのままでは、販促による需要の差を「原因なし」として止めてしまうため）。
- 守ること：**コミットメッセージのファイル（`commit_msgNNN.txt`）は作らない。** 設計担当が用意する。`git commit` もしない。既存の道具・正式なサンプル・golden・Core は変えない。

## 一言で

**期間限定の販促（何倍か）と、その後の落ち込み（定常の何割減か）を、施策の行として読み、週次の需要に展開する。** 変更前後の差は、段 C の比較の道具で、販促の行までたどれる。

## 1. 足すもの（設計書 §3・§4）

| 種類 | `p_type` | `start_week`・`end_week` | `param_1` | `param_2` |
|---|---|---|---|---|
| `promo_uplift` | promotion | 両方必須（両端を含む） | 倍率 m（1 以上） | 空欄のみ |
| `promo_rebound` | promotion | `start_week` ＝ 対応する `promo_uplift` の `end_week` の翌週。`end_week` は空欄のみ | 落ち込みの週数（1 以上の整数） | 割合 r（0 より大きく 1 以下） |

- 新しい列は足さない。`promo_rebound` は、`start_week` で `promo_uplift` に結ぶ（同じ `sku_id`・`region`。`launch_ramp` と同じ型）。
- **式の順序**：(a) 有効な定常量 → (b) 立ち上がりの割合 → (c) **販促の期間は × m、落ち込みの期間は × （1 − r）** → (d) 最後に一度だけ四捨五入（0.5 切り上げ）→ (e) `channel_shift`（段 C。丸めた整数の量に対して）。立ち上がりと販促が重なる週は掛け算。
- 落ち込みの期間は、計画の最終週で切る（切ったことをトレースに残す）。`promo_uplift` の `end_week` が計画の期間の外なら止める。
- **r の分母**：r は「販促がない場合の、その週の基準需要（定常量 × 立ち上がりの割合）に対する減少率」。販促で増えた量の r 割を減らす、という意味ではない。
- **落ち込みが計画の期間の外に出る場合は許可する**（すべて期間外でも止めない）。トレースに期間外の落ち込みの週数を残し、比較の道具が標準出力に注意を 1 行出し、報告書にも「落ち込みの一部（すべて）が期間外」と書く。

## 2. 止める条件（設計書 §5）

- `promo_uplift`：`end_week` が空・週のラベルが不正・`start_week` より前／計画の期間の外、`start_week` が `channel_launch` の開始週より前、m が数値でない・1 未満、`param_2` に値がある、同じ製品 × 販路に `channel_launch` がない。
- 同じ製品 × 販路で、販促の期間（と落ち込みの期間）が重なる（自動で掛け合わせない）。
- `promo_rebound`：`end_week` が空でない、対応する販促がない、同じ販促に落ち込みが 2 つ、週数が 1 以上の整数でない、r が範囲外、落ち込みの期間がほかの販促の期間に重なる。
- 段 B の「`end_week` が空でない」の停止は、**`promo_uplift` だけ**を例外にする。`measure_kind` × `p_type` の組み合わせの検査に、2 種類を足す。
- 理由（鍵・行・値）と直し方を出して止める。黙った既定値を作らない。
- **後方互換**：2 種類の行がない記録は、段 B・段 C と**バイトで同じ**出力にする。
- トレース（`demand_measure_trace.json`）に、週ごとの `promo`（`measure_id`・`version`・入力の行番号・掛けた係数）と、`rebound`（同様。切ったかどうか）を足す。

## 3. 受入の条件（設計書 §6。1〜9）

| # | 試すこと |
|---|---|
| 1 | **人工例**：W10 開始・定常 5・立ち上げ 4 週・0.5・W12 から定常 9・販促 W14〜W16・m ＝ 1.5・落ち込み 2 週・r ＝ 0.2。W09〜W20 は 0, 3, 3, 5, 5, 14, 14, 14, 7, 7, 9, 9。順序の確認例（販促 W11〜W12・m ＝ 2、落ち込みなし）は、W10〜W13 が 3, 5, 9, 5 |
| 2 | 後方互換：2 種類の行がない記録は、段 B・段 C と**バイトで同じ**。段 B（36 件）・段 C（28 件）のテストが、そのまま通る。化粧品の 16 行の記録が、正式サンプルを再現する |
| 3 | 化粧品の例：美容液 EC に、販促 W20〜W23・m ＝ 1.5、落ち込み 2 週・r ＝ 0.2。EC は W20〜W23 が 5、W24・W25 が 2（ほかは変わらない）。合計 4,056 → 4,062（+6 lot） |
| 4 | `channel_shift` との組み合わせ：美容液だけ EC → 直営店・f ＝ 0.5（直営店 W14 開店）に、直営店の販促 W30〜W33・m ＝ 1.5。直営店 6、T ＝ 3、EC 0（販促なしは 4・T ＝ 2・EC 1）。合計 3,783 → 3,787（+4 lot）。**設計側の手計算** |
| 5 | §2 の止める条件が、それぞれ理由付きで止まる（1 条件につき 1 テスト以上） |
| 6 | トレースで、各週の量が販促・落ち込みの行までたどれる。切った落ち込みが残る |
| 7 | 比較の道具：販促なし（案 A）と #3（案 B）を `compare_measure_logs` に渡す。`measure_log_diff.csv` は販促と落ち込みの 2 行を `added`（`affects_quantity` ＝ 1）とし、`demand_attribution.csv` の原因は W20〜W25 の 6 週だけ、その 2 行になる。`basis_note` だけを変えた販促の行は、需要を変えず、原因にならない。**#4 の組み合わせ（直営店の販促で EC が減る）を、販促なし・ありで比較し、W30〜W33 の EC の差の原因に、直営店の販促の行が出る**。段 C のテスト（28 件）は、そのまま通る |
| 8 | 段 C の比較の道具の最小の変更（上記）以外、既存の道具・正式なサンプル・golden・Core を変えていない。`quick_check --changed` と `--area golden` が通る。実在名の検査が通る（付録の CSV を含む） |
| 9 | 期間外の落ち込み：販促が計画の最終週に終わり、落ち込みがすべて期間外になる記録は、止まらずに生成され、トレースに期間外の週数が残り、比較の道具が注意を出す。一部だけ期間外の記録も同様 |

- 受入は 1〜9（#9 は #7 の後に置いた番号）。
- 期待値は設計側の手計算。倍率・落ち込みは**仮定**（`assumption`）で、事例集の観測値は使わない。

## 4. やらないこと

- 価格・製品の施策、販促の効果の持ち越し、悪い販促（m ＜ 1）、**販促費・値引き・予算・採算の評価**、実績の取り込み、コックピット・GUI への組み込み（段 D）。比較の道具は、上の最小の変更（(2)）以外は変えない（列・並びは段 C のまま）。

## 5. 報告

`docs/development/WOM_DemandPlanning_StepC2_Report.md` に、「止める理由」と「申し送り」を分けて書く。§3 の 9 項目ごとに、結果（合格／不合格）と確認の方法（実機／コードを読んだだけ）を表にする。迷った点は、推奨を付けた表にする。付録は `docs/development/WOM_DemandPlanning_StepC2_appendix/` に置く。
