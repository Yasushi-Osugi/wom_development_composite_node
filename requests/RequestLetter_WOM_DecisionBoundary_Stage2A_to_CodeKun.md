# 依頼書：第 2 段 A「判断の境目」 — Code君へ

- 依頼：Claude君（設計担当）、2027-01-01／オーナー：大杉さん（§11 の 6 つを推奨どおりに決定、2027-01-01）
- 設計書：`requests/WOM_DecisionBoundary_Stage2_Design_v0.2.md`（先に全部読む）
- 参照：アーキテクトGPT君のレビュー `docs/design/drafts/WOM_DecisionBoundary_Stage2_ArchitectureReview_GPT_v0.1.md`、判断の試行の作り方 `docs/development/WOM_JudgmentTrial_RaiseThreeCases_appendix/run_trial.py`
- 使う判断カード：J5（作り方の選択は Code君が決めてよい）、N19

## 1. お願い（2 回に分ける）

**1 回目：束を作って照らす（画面はまだ）。** 終わったら報告して止まる。設計担当が数字を照らしてから、2 回目に進む。

| | 作るもの |
|---|---|
| A 調べ | 終わりの週 2029-W46 の根拠（生産 → 出荷判定 → 輸送 → 納品の週の対応）。遅れて届いた要求の lot の数え方が、今の表（要求の ID と納品の週）で出せるか |
| B 束を作る道具 | `output/decision_boundary/` の下に、設計 §4 の束（Q1：需要 6 水準 × 2 案、Q2：需要 100% の 8 候補）を作る道具。どの候補も増産しない案から作り、能力の入力と費用の行を一組で書き、作った後に検査する。束の表（設計 §4）を残す |
| C 照合と値 | 束の案ごとに、今と同じ照合（K1〜K4 に当たるもの）を行い、設計 §6 の値を束の表に書く。費用は案の参照先を明示して読む（設計 §5） |

**2 回目：画面（1 回目の確認の後に声をかける）。**

| | 作るもの |
|---|---|
| D 費用の参照 | 5 画面の費用の参照先を明示する作り（設計 §5）。今の計画の案は「計画の費用」を明示して読み、数字は変えない |
| E 画面 | 資金の画面の下の「判断の境目」（設計 §7）、読み込み（設計 §8） |

commit・push はしない。コミット文の案は、1 回目は `commit_msg417.txt`、2 回目は `commit_msg419.txt`（設計書と依頼書は 416 で先に入れる）。

## 2. 変えないもの

- エンジン・財務層・golden。今の `output/judgment_trial/ws_*` と、元のモデル・既存の費用の行（受入 B9）。
- 段1〜段4、事業の地図、地図のデモ、初回利用試行の直しの受入。
- 普段の起動。

## 3. 受入

設計書 §9 の B1〜B10。1 回目は B1・B2・B4・B5・B6（合成の例）・B7（合成の例）・B9。2 回目は B3・B8 と画面。実物の Q1・Q2 の数字は、**報告の本文の後ろの節（「実物の値」）にだけ書く**。設計担当が期待値を残してから開く。

## 4. 報告

1 回目：`docs/development/WOM_DecisionBoundary_Stage2A_Bundle_Report.md`。A の調べ、束の表の形、照合の結果、時間（束を作る・財務の計算・照合を分けて）、B の受入。
2 回目：`docs/development/WOM_DecisionBoundary_Stage2A_Screen_Report.md`。

## 5. 止める理由

- 能力の入力の検査で、範囲の外が基準と違う候補が出たとき。
- 費用の行が、案の条件と合わないとき。
- 1 回目の B1（今の試算と同じ作り方での一致）が合わないとき。
- エンジン・財務層を変えないと値が取れないとき。

設計で決めた範囲の不足（例：準備の期間が無いので意思決定の期限は未算定）は、止める理由ではない。

ファイルの改行は、元の形のまま保つ。git add のとき、docs/development/WOM_DemandPlanning_StepD1_appendix/ の 4 ファイル、docs/design/drafts/Screenshot_20261219-100223.png、docs/design/drafts/WOM_BusinessMap_Entry_Draft_v0.1.zip は入れない。
