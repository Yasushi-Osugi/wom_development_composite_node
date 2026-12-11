---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepD2-h5-caution-wording
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "この依頼書の commit 以降の HEAD（着手時の SHA を記録）"
  acceptance:
    ref: "この依頼書 §2"
  status: "試行可能"
  stop_reasons: []
  next: implement
---

# Request Letter：段 D2 の追補 — 「結果が早い」ときの注意の文を、設例に依らない中立の文に直す

- 宛先：Code君／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-12）／版：v0.1
- 前段：`docs/development/WOM_DemandPlanning_StepD2_Report.md`（H5 と §1 の調査）。設計：`requests/WOM_DemandPlanning_StepD2_DemandAssumptionTab_v0.1.md` §3.1 の 5
- 範囲：`wom/cockpit/compare_view_model.py` の `EARLY_RESULT_NOTE`（1 か所の文）と、`tests/test_cockpit_demand_assumption.py` の対応する検査。**それ以外は変えない。**
- 守ること：**`commit_msgNNN.txt` は作らない。`git commit` もしない。** 画面の見出し・数字・操作、道具、Core、golden は変えない。

## 1. なぜ直すか

依頼書の文は、「この設例（直営店の開店週）では…確認しています」を含んでいた。設例でない組（C04 → C05。販促と `channel_shift`）にも同じ文が出て、**確認していない説明が出る（誤読のもと）**。私（設計）の依頼書の書き方が原因。今回の調査（§1）で、実際に確認できた事実がある：設例の W09 の差は、W14 の Lot_ID 4 件の倉庫費（720 円 × 4）で、全週で、P0 の差の 100% が、需要の差のある鍵 × 要求週の Lot_ID に乗っていた。これを使って、設例に依らない文にする。

## 2. 直し方と受入

文（`EARLY_RESULT_NOTE`）を、次の趣旨にする（言い回しは、Code君が日本語として整えてよい）：

> 結果の差が、需要の差より前の週から出ています。需要の差のある要求週の Lot_ID の費用が、前の週に計上されるためと考えられます（確認した例：設例の W09 の差は、W14 の 4 つの Lot_ID の倉庫費）。個々の週の理由は、工場の見出し・明細で確かめてください

| # | 条件 |
|---|---|
| 1 | 文に、「この設例」「開店週で確認」のような、**特定の案に限る言い方を含めない**。「確認した例」として、設例を例に挙げる書き方は、よい |
| 2 | 「リードタイムのため」と**断定しない**（「考えられます」の趣旨を残す） |
| 3 | 出る条件は変えない（結果の差が需要の差より前のときだけ。同じ週・後のときは出ない） |
| 4 | テスト：文が `EARLY_RESULT_NOTE` と一致する検査は残し、**特定の案に限る言い方を含まない**検査を足す。C02・C03 と C04・C05 の両方で、同じ文が出ることを確かめる（C04・C05 は、金額 W25 ＜ 需要 W30） |
| 5 | 画面の写真に、この文が写っているものがあれば、撮り直す（付録を更新）。なければ、しない |
| 6 | `quick_check --area cockpit`（または、この変更に関係する領域）が通る。重い検査（`--changed`・golden）は、**この変更では、再実行しなくてよい**（文と対応するテストだけの変更のため。報告書にその旨を書く） |

## 3. 報告

短くてよい。`docs/development/WOM_DemandPlanning_StepD2_Report.md` の H5 の行に、「文を直した（2026-12-12）」と、直した文を書く。報告書の他の部分は変えない。
