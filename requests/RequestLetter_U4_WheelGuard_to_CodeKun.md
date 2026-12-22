---
handoff:
  case_id: U4-PRE-002
  task_id: u4-combobox-wheel-guard
  role_from: design            # Claude君
  role_to: implement           # Code君
  target_commit: "この依頼書の commit 以降の HEAD（着手時の SHA を記録）"
  knowledge_used:
    - id: U4 予行の記録
      version: "2026-12-23"
      applicability: "docs/design/drafts/WOM_DemandPlanning_StepU4_Rehearsal_Record_20261223.md の R6"
  acceptance:
    ref: "この依頼書 §3"
  status: "試行可能"
  open_items: []
  stop_reasons: []
  next: implement
---

# Request Letter：U4 試行前の直し — マウスのホイールで選択欄の値が変わらないようにする

- 宛先：Code君（Claude Code、Windows）／依頼者：大杉（WOM Project Owner）／起草：Claude君（2026-12-23）／版：v0.1
- 作業フォルダ：`C:\Users\ohsug\WOM_V0R2M1_new_cockpit\wom-v1r6m0_BS-SEAF`
- 範囲：`wom/cockpit/`（主に `compare_screen.py`。選択欄 `ttk.Combobox` を使う窓すべて）、テスト、報告
- 保護対象のコア・golden・P0 は触らない。最後のテストは `--changed` だけ

## 一言で

**窓をマウスのホイールでスクロールしたとき、ポインタの下にある選択欄の値が黙って変わらないようにしてください。** U4 の予行で、大杉さんが「需要の最初の案を作る…」の窓をスクロールしたところ、2 つの組の「値の性質（立ち上がり）」が「仮定」から「推計」に変わり、気づかないまま記録されるところだった（予行の記録 R6）。値の性質は利用者の判断の記録なので、黙って変わると誤った記録が残る。初見の利用者の試行（U4）の前に直す。

## 1. 直し方の要件

1. 選択欄（`ttk.Combobox`、読み取り専用のものを含む）の上でホイールを回しても、**値は変わらない**。
2. そのとき、**窓のスクロールは続けて動く**（選択欄の上でスクロールが止まらない）。今の窓のスクロールの作り（`d.bind("<MouseWheel>", …)`、`bind_all` の切り替え）と整合させる。
3. 値は、クリックで開く一覧からの選択、またはキーボードの上下キーで変えられる（今のまま）。
4. 直す場所は 1 か所に集める（例：コックピットのパッケージで、選択欄のクラスのホイールの扱いを一度だけ差し替える）。窓ごとに書き足さない。
5. Shift ＋ホイール（横スクロール）も同じ扱い。

## 2. 触らないもの

選択欄の値・選択肢・検査、ほかの入力欄、計算。

## 3. 受入

| ID | 内容 |
|---|---|
| W1 | 「需要の最初の案を作る…」「方式の案内…」「資金の前提…」などの窓で、選択欄の上でホイールを回しても値が変わらない（テストでイベントを送って確かめる） |
| W2 | 同じ操作で、窓のスクロールの位置は動く |
| W3 | 一覧を開いての選択と、キーボードでの変更は今までどおり |
| 最後 | `--changed` と `tests/test_no_real_names.py` が通る。大杉さんの実機確認（予行と同じ窓で、ホイールで値が変わらない） |

## 4. 報告

`docs/development/WOM_U4_WheelGuard_Report.md`。直した場所、W1〜W3 の結果、止める理由と申し送り。コミットはしない。
