---
handoff:
  case_id: DEMAND-PLANNING-4P
  task_id: stepU3-method-guide
  role_from: implement         # Code君
  role_to: review              # 大杉さん（Windows 確認）
  target_commit: "cdaa4147e3a525e33d707cf2219dbf22f0666a80"
  acceptance:
    ref: "設計書 §7（1〜11）"
  status: "実装・受入（1〜11）済み。受入 10 は大杉さんの Windows 確認で合格（2026-12-17）"
  stop_reasons: []
  next: review
---

# 報告書：需要計画 段 U3 — 需要の作り方（方式）を案内する

- 依頼：`requests/RequestLetter_DemandPlanning_StepU3_MethodGuide_to_CodeKun.md`（v0.3）／設計：`requests/WOM_DemandPlanning_StepU3_MethodGuide_v0.1.md`（v0.3）
- 着手時の HEAD：`cdaa4147e3a525e33d707cf2219dbf22f0666a80`／作業ブランチ：`wom-v1r6m0_BS-SEAF`
- 付録：`docs/development/WOM_DemandPlanning_StepU3_appendix/`（`make_screens.py`・`reproduce.json`・`screens/` の写真 7 枚）
- `commit_msgNNN.txt` は作っていない。`git commit` もしていない。作業の前からあった `docs/development/WOM_DemandPlanning_StepD1_appendix/` の 4 ファイルの変更には触れていない。

## 0. 最初に調べた結果（実装の前）

| # | 調べたこと | 結果 | 実装で取った形 |
| :- | :- | :- | :- |
| 1 | 「需要の最初の案を作る…」（U1・U2）の作り | `compare_screen._dlg_m01` が複製元の `m01_form`（条件・対象の組・初期値）で表を作る。組ごとに 2 行（上 M01、下 M02）。初期値は複製元の `initial_entries`。確かめる → `case_actions.preview_m01`（一時の作業で `cases.build_m01_case`、確認印＝入力の sha256）、保存 → `save_m01`（確認印が一致するときだけ `create_m01_case`） | 案内の状態（`guide`）を確認印の材料・`build_m01_case` の引数に**足すだけ**。案内から入らないとき（`guide=None`）は U1・U2 と 1 バイトも変わらない（確認印の材料にも入れない） |
| 2 | `inputs.demand_method` に `selection` を足す場所 | `build_m01_case` が `demand_method`（方式・版・事業の記録・組ごとの `basis`）を組み立てる。複製（`copy_case`）は `case.json` をそのまま写す。`input_hashes` は実行の入力ファイル（需要 CSV・能力など）の hash で、`case.json` の記録の文は入らない。保存の失敗時は一時の作業で組み立ててから移すので、途中の失敗は作業に残らない | `selection` は `build_m01_case` の中、`m01_check_inputs` の**前**に確かめて（未適用・未選択・記録不足なら止める）、`demand_method["selection"]` に置く。変更履歴に `guide_version`。複製は既存のまま写る。`input_hashes` には入らない（テストで確認） |
| 3 | `cpu_size` の読み方 | U2 が `tools.gen_demand_from_measure_log.read_cpu_size_strict`（案のモデルの `planning_config.csv`、無い・不正なら止める）を使う | 案内も同じ関数で読む（`method_guide.read_cpu_size`）。無いときは止めずに「cpu_size なし：M02 は止まる（理由）」と出し、M02 を「不足」にする（M01 の判定は続く） |
| 4 | 文言と判定の置き場 | — | `wom/cockpit/method_guide.py` に、規則・カード・問い・選択肢・注意の文言を**データ**（`ITEMS`・`ROUTES`・`STRUCTURES`・`QUESTIONS`・`CARDS`・`TEXT`）として置き、判定は Tk を使わない純粋な関数（`judge_pair`・`judge_guide`・`deviations`・`parent_notices`・`check_selection`）。版は `GUIDE_VERSION = "guide-v1"`（文言・規則を直したら上げる） |
| 5 | 未選択（R2） | `cases.entry_method` は方式の空欄を M01 とみなす（U1・U2） | `entry_method` は変えない。案内から入った案だけ、`check_selection` が「方式が空欄の組」を未選択として止める（確かめ・保存とも）。案内を使わない入口は今のまま |
| 6 | 値の性質・範囲（R3） | U2 の `*_nature` は観測／推計／仮定の 3 つ、`scope` は 2 つ（`trial_route_only`／`all_via_trial`） | 案内の答え「推計資料がある」→ 推計、「仮定値を置いて試す」→ 仮定 を初期値に入れる。「実績・観測資料がある」は**何も入れない**（観測は利用者が選ぶ）。問 2 の (a)(b) → `scope` の初期値。案内と違う性質は出所・算出方法・対象期間・理由の 4 つ、違う範囲は理由が無いと確かめ・保存に進めない。複製元の範囲・性質が案内と違うときは差を出し、「複製元との違いを確かめた」の印を求める |
| 7 | `selection` の保存と未適用（R4） | — | 案内の対象（複製元・組・`cpu_size`）を `selection.target` に残す。確かめ・保存の時点で、複製元・組・（同じ複製元の）`cpu_size` のどれかが違えば「未適用」で止める。**採用した方式・範囲は最終の入力（`basis`）から書き**、② の表示も `basis` から読む（`selection` を書き換えても採用方式の表示・計算は変わらない） |
| 8 | 小さな画面の整え（N9・N11・N6・N14） | N9：選んでいない方式の欄に入力できた。N11：M02 の行が「└ M02」だけで、どの組か読みにくい。N6：ダイアログが横に見切れる。N14：主の窓が低いと ④ が隠れる | 表示だけで直した（§1.3）。計算・保存の規則は変えていない |
| 9 | 影響の広さ | 設計書の想定（`method_guide.py` 新設、`compare_screen`・`case_actions`・`cases`・`compare_view_model` への追加）の中に収まった | 止めていない |

## 1. 作ったもの

### 1.1 規則と文言のデータ、判定の関数（新しい `wom/cockpit/method_guide.py`、Tk を使わない）

- **問い**：組（製品 × 販路）ごとに、問 1（通常週販の準備状況）、M02 の 4 項目（来店件数・試用実施率・試用後購入率・購入来店 1 件当たり個数）の準備状況、問 2（M02 で扱う経路：(a) 試用経由だけ／(b) すべて試用経由／(c) 分からない／(d) 対象にしない）、問 3（購買構造の注記。任意）。準備状況の選択肢は「実績・観測資料がある／推計資料がある／仮定値を置いて試す／資料も仮定値も未準備」の 4 つだけ（分母 0・未測定を 0 とする選択肢は無い）。業種名の問いは無い。
- **判定**（`judge_pair`）：方式ごとに独立に、候補／不足／適用条件未確認／合わない／未実装／未回答 を出す。候補が 1 つの組だけ `guide_method` を持つ。問 3 は候補を変えない（注意と「未実装」の表示だけ）。点数・順位の値は持たない。
- **結果の文**（`result_lines`）：候補、方式ごとの状態、適用の理由、足りないデータと用意するもの、対象外・未確認の理由、注意（部分評価の 60 個／100 個の例、ブランド倍率を重ねない、仮定値で置く項目など）。
- **案作成への受け渡し**（`initial_values`）、**確かめ**（`applicability`・`deviations`・`parent_notices`・`check_selection`）、**② の表示**（`selection_lines`）。

### 1.2 画面（`compare_screen.py`）

- ① に「方式の案内…」ボタン（何も書かないので、実行中も押せる）。「需要の最初の案を作る…」の中にも同じボタン。
- **方式の案内のダイアログ**（上下左右に動かせる枠）：複製元の案（製品 × 販路と `cpu_size` を読む。入力しない）、方式カード 2 枚、問いの表（「全部の組（そろえる元）」の行と「全部の組にそろえる」ボタン）、結果（組ごと）、「この結果で、需要の最初の案を作る…へ進む」「閉じる（何も書かない）」。
- **受け渡し**：進むと「需要の最初の案を作る…」を開き（開いていればそのまま使い）、複製元を案内の複製元にして、方式（候補が 1 つの組だけ）・範囲・値の性質の初期値を入れる。入力済みの数値・開店週・根拠は残す。
- **「需要の最初の案を作る…」の案内の欄**（表の上）：使っていない／適用中（版・複製元・組の数・`cpu_size`）／⚠ 未適用（理由と直し方）。未選択の組、案内と違う選択（組ごとに記録の欄）、複製元と案内の違いと「複製元との違いを確かめた」の印、「案内を外す」。

### 1.3 小さな画面の整え（表示だけ）

| # | 直したこと |
| :- | :- |
| N9 | 組の方式に合わせて、使わない方式の欄を入力できなくする（M01 の組は M02 の行、M02 の組は「定常の週販」「値の性質（定常）」）。欄の値は消さず、確かめ・保存には空欄で送る。**画面の振る舞いの変更**（依頼書 §1・設計書 §6.5 の指示どおり。U1・U2 の保存・計算の規則は変えていない） |
| N11 | M02 の行に組の名前（「└ COS_Serum:SG_EC の M02」）を出し、組の間に線を引く。組の名前を太字に |
| N6 | 「需要の最初の案を作る…」と「方式の案内…」の中身を横にも動かせる（横のスクロールバー、Shift ＋ ホイール）。幅は画面の幅 − 80 まで |
| N14 | 主の窓の縦が小さくても、④ に 90 px を残す（窓の高さが 270 px を超えるとき） |

### 1.4 保存・表示（`cases.py`・`case_actions.py`・`compare_view_model.py`）

- `build_m01_case`／`preview_m01_case`／`create_m01_case`、`preview_m01`／`save_m01` に `guide=None` を足した（省略時は今のまま）。保存の文に「方式の案内（guide-v1）の記録を残した。」。
- `case_actions.guide_start`（案内の状態を作る。読むだけ）、`set_selection_texts`（記録の文だけを後から直す。方式・範囲は直せない。変更履歴 `demand_method_selection_text`）。
- ② の「需要の作り方」に、案内の要約（版・複製元・組ごとの候補と採用・案内と違う選択・複製元との違い）を足した。

### 1.5 `selection` の形（`case.json` の `inputs.demand_method.selection`）

```
{"guide_version": "guide-v1",
 "target": {"parent": "C02", "pairs": ["COS_Cream:SG_Distributor", …], "cpu_size": 24},
 "pairs": [{"sku_id", "region", "answers", "candidates", "status": {"M01", "M02"}, "missing",
            "guide_method", "guide_scope", "final_method", "final_scope", "reason"}, …],
 "deviations": [{"id": "nature:COS_Serum:SG_EC:units_nature", "kind": "nature", "pair", "guide": "推計",
                 "final": "観測", "item": "units", "source", "calc", "period", "reason"}, …],
 "parent_notices": ["…"]}
```

方式の違い（`kind: method`）の理由が空欄のときは、事業の記録の「選んだ理由」を入れ、`reason_from` にそう書く。

## 2. 受入の結果

| # | 受入（設計書 §7） | 結果 | 確かめたもの |
| :- | :- | :- | :- |
| 1 | 条件表の全行 | 合格 | `test_condition_table`（16 行。M01・M02 を独立に判定）、`test_structure_does_not_change_the_candidates` |
| 2 | 点数を出さない・業種名を聞かない | 合格 | `test_no_score_and_no_industry`（結果の鍵と文に点数・順位・適合度が無い。問いに業種が無い） |
| 3 | 案内は何も書かない | 合格 | `test_guide_writes_nothing`（作業の全ファイルの sha256 が前後で同じ・案が増えない）、画面のテスト、付録 `reproduce.json` の `guide_writes_nothing: true` |
| 4 | 不足と仮定 | 合格 | `test_shortage_and_assumption` |
| 5 | 候補の判定（R1）(i)〜(vi) | 合格 | `test_candidates_r1`（未実装のカード M03 を足しても候補にならない、60 個／100 個の例を含む） |
| 6 | 受け渡し・未選択・範囲・性質（R2・R3） | 合格 | `test_initial_values_and_unselected`、`test_method_other_than_the_guide_is_recorded`、`test_scope_from_question_2`、`test_nature_other_than_the_guide_needs_its_record`、`test_parent_scope_differs_from_the_guide`（2 通り）、画面のテスト |
| 7 | 記録（R4） | 合格 | `test_selection_is_kept_copied_and_not_hashed`、`test_selection_cannot_change_the_adopted_method`、`test_unapplied_after_parent_pairs_or_cpu_size_change` |
| 8 | 文言は 1 か所 | 合格 | `test_wording_is_in_one_place`（データを直すとカードと結果の文が変わる） |
| 9 | 既存への影響 | 合格 | §5 のテスト。付録：案内から作った案 G（C03）と、同じ表の値で案内を使わずに作った案 N（C04）の需要 CSV がバイトで同じ（sha256 同じ）、`input_hashes` も同じ |
| 10 | Windows 確認 | 合格（大杉さん、2026-12-17） | §4.1。0・(a)・(b)・(c)・未選択と未適用。作った案：C07（(a)）、C08（(b)） |
| 11 | 追加の例（GPT君） | 合格 | 指名買い＋週販あり `test_brand_preselected_with_steady_sales`／M01 不足・M02 充足、両方が候補 `test_condition_table`／未選択 `test_initial_values_and_unselected`／案内後の複製元の変更・同じ複製元の `cpu_size` 変更 `test_unapplied_after_parent_pairs_or_cpu_size_change`／複製元が全体評価で案内が部分評価、その逆 `test_parent_scope_differs_from_the_guide` |

## 3. 付録（`docs/development/WOM_DemandPlanning_StepU3_appendix/`）

`python docs/development/WOM_DemandPlanning_StepU3_appendix/make_screens.py`（作業 `output/demand_stepU3/ws` を作り直す。マウスは動かさず、PrintWindow で撮る）。

| 写真 | 内容 |
| :- | :- |
| `u3_1_guide_cards_questions.png` | 方式の案内：カード 2 枚と問い（全部の組を「通常週販は仮定・M02 は未準備・(c) 分からない」にそろえ、SG_EC だけ M02 の資料・(a)） |
| `u3_2_guide_results.png` | 結果（SG_EC：M01 不足・M02 候補、部分評価の注意。SG_Store：M01 候補・M02 適用条件未確認） |
| `u3_3_case_from_guide.png` | 進んだ後の「需要の最初の案を作る…」（候補が 1 つの組に方式、SG_EC は M02・範囲・性質の初期値。使わない欄は入力できない） |
| `u3_4_case_deviation_record.png` | 個数の性質を「推計」→「観測」にしたときの、案内と違う選択の記録の欄 |
| `u3_5_inputs_guide_record.png` | 保存の後の主の窓（保存の文に案内の記録） |
| `u3_6_case_guide_unapplied.png` | 案内の後に複製元を C01 に変えたときの「⚠ 未適用」 |
| `u3_7_main_notes_visible.png` | 主の窓を 620 px に縮めても ④ が残る |

`reproduce.json`：案内の答え・結果の文・受け渡した初期値・確かめと保存の文・保存した `selection`・G と N の需要 CSV の比較・未適用の理由・④ の高さ。

## 4. 大杉さんの Windows 確認の手順

U2 と同じ作業場（`output\u2_check\ws`）で行う。起動：

```powershell
python -m main --cockpit-compare --ws output\u2_check\ws
```

0. **案内で案が増えない**：① の案の数を数える → 「方式の案内…」を開く → 答えを変える・結果を読む → 「閉じる（何も書かない）」 → ① の案の数が同じ。
1. **(a) 通常週販の根拠がある人**
   1. ① で M01 の案（U2 で作った A など）を選び、「方式の案内…」。複製元がその案、`1 lot＝24 個` が出る。
   2. 「全部の組（そろえる元）」の行で、問 1 を「実績・観測資料がある」、M02 の 4 項目を「資料も仮定値も未準備」、問 2 を「(d) 対象にしない」にして「全部の組にそろえる」。
   3. 結果：全組「候補：M01」、M02 は「合わない」。→「この結果で、需要の最初の案を作る…へ進む」。
   4. 案内の欄が「適用中」、全組の方式が M01、M02 の行は入力できない。名前と事業の記録（選んだ理由に「通常週販の根拠がある」など）を入れ、「需要を確かめる（書かない）」→「保存する」。
   5. ② の「需要の作り方」に「方式の案内（guide-v1、複製元 …）」と組ごとの「候補 M01／採用 M01」。
2. **(b) 試用経由の販売を扱う人**
   1. 同じ案から「方式の案内…」。SG_EC（COS_Serum）の行だけ、問 1「資料も仮定値も未準備」、来店件数「実績・観測資料がある」、試用実施率・試用後購入率「仮定値を置いて試す」、個数「推計資料がある」、問 2「(a) …同じ来店内で試して買う経路」。
   2. 結果の SG_EC：「M01：不足」（足りないデータと用意するもの）、「M02：候補」、注意に「試用経由 60 個・試用なし 40 個のとき、M02 の 60 個は店舗全体の 100 個の評価ではない」。
   3. 進む → SG_EC の方式が M02、範囲が「試用経由の販売だけを評価する（部分評価）」、性質が「（空）・仮定・仮定・推計」。**来店の性質は空**（観測資料があっても観測とは自動で入れない）。来店の性質に「観測」を選ぶ。
   4. 範囲を「すべて試用経由」に変える → 案内の欄に「範囲：案内 … → 入力 …」と理由の欄が出る。理由を空のまま確かめると止まる。理由を書くと確かめられる（または範囲を戻す）。
   5. 個数の性質を「観測」に変える → 出所・算出方法・対象期間・理由の欄が出る。4 つ書くまで確かめ・保存に進めない（確かめる操作だけでは観測にならない）。
   6. 来店件数・率・個数を入れ（例 600・0.2・0.5・1.2）、確かめ → 保存。② に案内の要約と「案内と違う選択」。
3. **(c) 指名買い・会員継続の事業**
   1. 「方式の案内…」で、ある組の問 3 を「指名買いが中心」にし、問 1 を「資料も仮定値も未準備」、問 2 を「(c) 分からない」。結果：「M01：不足」（**週販を置くための不足**）と、注意「購買構造から需要を算出する方式は未実装」（**未実装**）が別々に出る。「指名買いだから対象外」とは出ない。
   2. 問 1 を「仮定値を置いて試す」に変える → 「候補：M01」になり、未実装の注意は残る。
4. **未選択と未適用**
   1. 問 1 も M02 の 4 項目も準備がある組（例：問 1「仮定値」、M02 4 項目「仮定値」、問 2「(a)」）は「両方が候補」。進むとその組の方式は空欄で、案内の欄に「未選択の組」。方式を選ぶまで確かめると止まる。
   2. 「需要の最初の案を作る…」で複製元を別の案に変える → 「⚠ 案内の結果は未適用」。「方式の案内…」を開き直すか「案内を外す」。
5. **画面の整え**：16 行で M02 の行に組の名前がある。ダイアログが横に見切れるとき横のスクロールバーで動かせる。主の窓を縦に縮めても ④ が残る。

### 4.1 Windows 確認の結果（大杉さん、2026-12-17、作業 `output\u2_check\ws`）

| 場面 | 結果 | 確かめたこと |
| :- | :- | :- |
| 0 案内で案が増えない | 合格 | 案内を開き、答えを変えて結果が変わることを見て、閉じても ① の案の数が同じ |
| (a) 通常週販の根拠がある人 | 合格 | 全組「実績・観測／M02 未準備／(d)」→ 全組「候補：M01」・M02「合わない」→ 進む → 案内の欄「適用中（guide-v1、複製元 C02、8 組、cpu_size 24）」、全組 M01、M02 の行は入力できない → 保存（C07「U3a M01 案内から」）→ ② に「候補 M01／採用 M01」が 8 組 |
| (b) 試用経由の販売を扱う人 | 合格 | SG_EC（美容液）を「問 1 未準備・来店 観測・試用と購入 仮定・個数 推計・(a)」→ 結果「M01：不足」「M02：候補」と 60 個／100 個の注意 → 進む → 方式 M02・範囲「部分評価」・性質「（空）・仮定・仮定・推計」。範囲を「すべて試用経由」にすると理由の欄が出て、空では確かめが止まる。個数の性質を「観測」にすると 4 つの欄が出て、空では止まり、書くと通る → 保存（C08「U3b SG_EC M02 案内から」）。C08 の `case.json` の `selection.deviations` に 4 つの記録、SG_EC は候補 M02・採用 M02・`trial_route_only` |
| (c) 指名買い・会員継続 | 合格 | 指名買い＋週販未準備：「候補：なし」、「M01：不足（用意するもの）」と「購買構造から算出する方式は未実装」が別の行に出る。週販を仮定で置くと「候補：M01」、未実装の注意は残る。会員継続も同じ。「対象外」とは出ない |
| 未選択と未適用 | 合格 | 両方が候補の組（SG_Store の美容液）→ 方式が空欄、「需要を確かめる」で「方式が未選択の組があります」で止まる。複製元を C01 に変えると「⚠ 案内の結果は未適用」 |

確認のときに見つかった画面の点（表示だけ。判定・保存は正しい）。どちらも確認の後に直した（下の「直したこと」）：

- W1：方式の案内のダイアログで、「結果」の欄が注意書きの下にあり、スクロールしないと見えない（初めての人は結果が変わらないように見える）。
- W2：「全部の組（そろえる元）」の行の「全部の組にそろえる」ボタンが、画面の幅によっては右にはみ出して見えない。

直したこと（`wom/cockpit/compare_screen.py` の `_dlg_guide` だけ。文言のデータ・判定・保存は変えていない）：

- W1：方式カードの高さを 19 行から 6 行にし、カードの中に縦のスクロールバーを付けた。「結果」の欄を問いの表のすぐ下に移し（注意書きはその下）、高さ 10 行と縦のスクロールバーにした。答えを変えると、同じ画面のまま結果が変わるのが見える（付録 `screens/u3_1_guide_cards_questions.png`）。
- W2：「全部の組にそろえる ↓」ボタンを「全部の組（そろえる元）」の見出しの下（行の左端）に移した。

## 5. 実行したテスト

```powershell
python -m pytest tests/test_cockpit_method_guide.py -q -p no:cacheprovider
python -m pytest tests -q -p no:cacheprovider -k "cockpit or demand or real_names or test_areas"
python -m tools.quick_check --changed
python -m tools.quick_check --area golden
```

| コマンド | 結果 |
| :- | :- |
| `tests/test_cockpit_method_guide.py` | 35 passed（40 s） |
| cockpit・demand・実名・領域（`-k "cockpit or demand or real_names or test_areas"`） | 575 passed, 1190 deselected（25 分 46 秒） |
| 画面の最後の整えの後に、画面に関わるもの（`test_cockpit_method_guide`・`m01_initial_case`・`m02_initial_case`・`compare_view_model`・`no_real_names`・`test_areas`） | 168 passed（6 分 3 秒） |
| `quick_check --changed`（領域 allocation・gui・public） | 1041 passed, 3 skipped, failed 0（30 分 48 秒） |
| Windows 確認の後、W1・W2 を直してから：`compare_screen` を使うテストの全ファイル（cockpit 9 ファイル。`test_cockpit_method_guide` を含む） | 229 passed（17 分 30 秒）。付録の写真を `make_screens.py` で作り直した（`guide_writes_nothing` など前と同じ） |
| `quick_check --area golden`（単独で） | 19 passed, failed 0（4 分 44 秒）。golden は不変 |

LF：変更・追加したファイル（`method_guide.py`・`cases.py`・`case_actions.py`・`compare_screen.py`・`compare_view_model.py`・`tests/test_cockpit_method_guide.py`・`tests/conftest.py`・本報告書・付録）の CRLF は 0（python でバイトを数えた）。

## 6. 申し送り（止める理由ではない）

| # | 内容 |
| :- | :- |
| H1 | 案内の答え・記録（`guide`）は、ダイアログを閉じても主の窓に残る（同じ作業の中で開き直すと前の答えが入る）。作業を開き直すと消える。答えを作業に保存する機能は作っていない（案内は何も書かないため） |
| H2 | 方式の違いの理由は任意（空欄なら事業の記録の「選んだ理由」を記録し、そう書く）。範囲・性質の違いの記録は必須。設計書 §2 の R3 のとおりだが、方式の理由も必須にするかは U4 で利用者の反応を見て決めてよい |
| H3 | N9 で使わない欄を入力できなくしたが、値は消さない（方式を戻すと元の値が見える）。確かめ・保存には空欄で送る。U2 の画面の振る舞いの変更なので、Windows 確認で違和感がないかを見てほしい |
| H4 | N14 の ④ の最低の高さ（90 px）は、主の窓の高さが 270 px を超えるときだけ効く。とても低い窓では ① の表が 1 行になる（付録 u3_7） |
| H5 | 結果の文は組ごとに縦に並ぶ（8 組で約 100 行）。組の数が多いモデルでは読むのに時間がかかる。組を絞る・畳む表示は U4 の後に考える |
| H6 | 条件表は設計上の仮説で、実店舗の検証を経ていない（設計書 §8）。カード（`CARDS`）を足せば案内に出る形にしてある（テストで未実装のカード M03 を足して確かめた） |
| H7 | 方式カードと結果の文は、日本語を文字単位で折り返す（Tk のラベルは空白でしか折り返さないため、長い注意は読み取り専用の文字の欄で出した）。見た目は U4 の確認で直してよい |
