---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepD1-cockpit-cases-with-measure-log
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "この依頼書の commit 以降の HEAD（着手時の SHA を記録）"
  acceptance:
    ref: "この依頼書 §3（設計書 §6 の D1 の 1〜8）"
  status: "試行可能"
  stop_reasons: []
  next: implement
---

# Request Letter：需要計画 段 D1 — コックピットの案が、施策の記録を持てるようにする（画面なし）

- 宛先：Code君／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-11）／版：v0.1
- 設計：`requests/WOM_DemandPlanning_StepD_TraceInCockpit_v0.1.md`（§4 D1、§6 D1 の受入、§7 判断）。関連：`requests/Cockpit_Stage3_DesignMD_PlanCompareScreen_v0.1.md`、`docs/development/WOM_DemandPlanning_StepB_Report.md`・`StepC_Report.md`・`StepC2_Report.md`
- 範囲：`wom/cockpit/`（`cases.py`・`case_runner.py`、必要なら `compare_view_model.py` の最小の変更）に、**案が施策の記録（`plan_measure_log.csv`）を持つ仕組み**を足す。**画面（`compare_screen.py`）は変えない**（D2 で扱う）。
- 守ること：**コミットメッセージのファイル（`commit_msgNNN.txt`）は作らない。`git commit` もしない。** 既存の案・golden・Core・段 B/C/C2 の道具の動きは変えない。WOM は Stand Alone の Windows PC 前提で、画面は tkinter・matplotlib だけ（この段は画面なし）。

## 一言で

**コックピットの案が、投入の表のかわりに、施策の記録で需要を作れるようにし、2 案の比較に、施策の記録の違いと需要の差の帰属（段 C の 2 つの表）を足す。**

## 0. 最初に調べること（実装の前）

1. 案の置き場・実行・比較・既存の比較画面の view model が、**投入の表（`market_entry_plan.csv`）をどこで読んでいるか**を調べる（`cases.py`・`case_runner.py`・`compare_view_model.py` の `entry_matrix`・`case_market_labels`・`notes_changed_after_compare` など）。
2. 施策の記録を持つ案（投入の表なし）を、これらが**落ちずに**扱うために必要な変更を一覧にする。
3. **影響が設計書の想定（`cases.py`・`case_runner.py` と、view model の最小の変更）を超えて広い場合は、実装の前に止めて、報告書に影響範囲と案（推奨つき）を書く。**

## 1. 作るもの（設計書 §4）

- **案の置き場**：案の `model/` に `plan_measure_log.csv` を置ける。案が需要を作る元は、**投入の表か施策の記録の、どちらか一方**。両方あれば、止める（理由と直し方を出す）。需要 CSV は、**段 B の道具で作り、直接書き換えない**。トレース `demand_measure_trace.json` は、案の `model/` に置く。入力の hash に、施策の記録を含める。`case.json` に、変更の記録（ファイル・sha256・総 lot）を残す。
- **操作（関数。コマンドにもする）**：
  - 施策の記録に切り替える：投入の表を持つ案に、施策の記録を置く。投入の表は案から外し、記録を残す（元に戻せる形）。直後に需要を作り直し、止まれば元に戻す。
  - 施策の値を変える：施策の行（`measure_id`）の列（`start_week`・`end_week`・`param_1`・`param_2`）を変え、**版を上げて**（`v1` → `v2`）行を置き換える。1 回の操作で、複数の行を、同じ版で変えられる（`launch_ramp` の開始週は `channel_launch` と同じにする規則があるため）。段 B の止める条件は、そのまま効く。
  - 需要を作り直す：変更のたびに、段 B の道具で作り直す。
  - すでに施策の記録を持つ案への**置き換え**（ファイルを丸ごと）も、同じ操作で行える（受入 8 の案 B のように、行を足した記録を使う）。行の追加・削除の専用の操作は、この段では作らない。
- **需要の元が無い既存の案は、従来どおり**：投入の表も施策の記録もなく、需要 CSV だけを持つ案は、動きを変えない（受入 2）。
- **「戻す」の定義**：元のファイルと版を復元した場合に「済み」へ戻る。値だけ戻して版を進めた案は、再実行の対象（受入 4）。
- **実行**：`_stage_demand` は、施策の記録を持つ案では、需要 CSV が段 B の道具の出力と一致することを確かめ、違えば止める。
- **比較**：`compare_cases` は、基準と相手の**両方が施策の記録を持つとき**、`compare/<基準>__<相手>/` に `measure_log_diff.csv` と `demand_attribution.csv`（`tools/compare_measure_logs.py` を使う）も出す。片方が持たないときは、出さずに、理由を比較の記録に残す（止めない）。**既存の比較の出力は変えない。**
- **既存の比較画面の view model**：施策の記録を持つ案を開いても落ちない（投入の表がないことを、表示の値に出す。画面そのものは変えない）。

## 2. 止める条件

- 投入の表と施策の記録の両方を持つ案。需要 CSV が、段 B の道具の出力と違う案。
- 施策の値を変える操作で、存在しない `measure_id`・列、不正な値（段 B の止める条件）、`launch_ramp` と `channel_launch` の開始週のずれ。
- 実行中の案への変更（既存の `_guard_not_running` と同じ）。
- 理由（ファイル・値・直し方）を出して止める。黙った既定値を作らない。

## 3. 受入の条件（設計書 §6 の D1。1〜8）

試す場所：テスト。化粧品の写し（`data/sample/cosmetics-sg-th-2027-2029` の写し。元は変えない）と、段 B の化粧品の記録（16 行。付録 `docs/development/WOM_DemandPlanning_StepB_appendix/plan_measure_log_cosmetics_example.csv`）。

| # | 試すこと |
|---|---|
| 1 | 化粧品の案に、16 行の記録を置く（記録に切り替える）と、需要 CSV が元と**バイトで同じ**。実行結果（試算利益 P0・納品・未充足など）が、元の案と一致する |
| 2 | 投入の表と施策の記録の**両方**を持つ案は、止まって理由を出す。需要 CSV を直接書き換えた案（施策の記録・投入の表がある案）は、実行の段で止まる（既存と同じ）。**投入の表も施策の記録もなく、需要 CSV だけを持つ既存の案は、従来どおり動く**（`_stage_demand` の「投入の表なし：モデルの需要をそのまま使う」の経路。テストで、動きと出力が変わらないことを確かめる） |
| 3 | **設例**：案 B ＝ 案 A（記録）の直営店 `SG_Store` の 4 施策（`channel_launch`・`launch_ramp` × 2 製品）の `start_week` を `2027-W27` にする（版 v2）。`measure_log_diff.csv` は**違う列ごとに 1 行**なので、**開始週の変更 4 行（`affects_quantity` ＝ 1）＋版の変更 4 行（`affects_quantity` ＝ 0）＝ 8 行 `changed`、変えていない 12 施策が `same`（12 行）**。`demand_attribution.csv` は、需要 4,056 → 3,965（−91 lot、美容液 −52・クリーム −39）で、52 の鍵 × 週のすべてに原因（直営店の開始週の 4 行）がある。段 C の道具は変えない |
| 4 | 入力の hash：施策の記録を変えると「入力が変わった」になる。**元のファイルと版を復元した場合に「済み」へ戻る**。値だけを元に戻して版を進めた場合（v1 → v2 → v3）は、ファイルが元と違うので「入力が変わった」のまま（再実行の対象。これは仕様）。閉じて開き直しても、同じ案・同じ結果 |
| 5 | 片方の案が施策の記録を持たないとき、比較は止まらず、新しい 2 つの表を出さない理由が記録に残る。既存の比較の出力は、バイトで変わらない |
| 6 | 施策の記録を持つ案を、既存の view model で開いても落ちない（投入の表がないことが表示に出る） |
| 7 | 既存の案・golden・Core・段 B/C/C2 の道具を変えていない。コックピットの既存のテスト、段 B（36）・段 C（28）・段 C2（31）のテスト、`quick_check --changed`、`--area golden` が通る。実在名の検査が通る。新しいテストのファイルは、`tests/conftest.py` に 1 行足す |
| 8 | **販促と `channel_shift` を含む案を、コックピットの実行・比較の経路で一組**：案 A ＝ 化粧品の記録 ＋ `channel_shift`（美容液、EC → 直営店、f ＝ 0.5）。案 B ＝ 案 A ＋ 直営店（美容液）の `promo_uplift`（W30〜W33・m ＝ 1.5、落ち込みなし）。需要は 3,783 → 3,787（+4 lot：直営店 +8、EC −4）。`demand_attribution.csv` の W30〜W33 は、直営店も EC も、原因に販促の行が出る（EC は `channel_shift` の依存先として）。道具単体の合格（段 C・C2）だけでなく、**新しい接続の経路**を確かめる |

- 期待値の出どころ：#3 は段 C の報告で確認済みの数字。#8 は段 C2 の報告で確認済みの数字（設計側の手計算とも一致）。#1 は、元の案との一致で確かめる。

## 4. やらないこと

- 比較画面の変更（見出し「需要の仮定」は D2）。画面からの施策の編集（D3）。
- 段 B/C/C2 の道具の変更。投入の表の廃止・置き換え。逆引き（段 F）。販促費・値引き・採算の評価。

## 5. 報告

`docs/development/WOM_DemandPlanning_StepD1_Report.md` に、「止める理由」と「申し送り」を分けて書く。§0 の調査結果（影響範囲）を先に書く。§3 の 8 項目ごとに、結果（合格／不合格）と確認の方法（実機／コードを読んだだけ）を表にする。迷った点は、推奨を付けた表にする。付録は `docs/development/WOM_DemandPlanning_StepD1_appendix/` に置く。
