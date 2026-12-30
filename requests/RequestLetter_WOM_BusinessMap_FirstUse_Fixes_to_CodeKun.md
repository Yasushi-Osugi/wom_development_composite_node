# 依頼書：初回利用試行の直し — Code君へ

- 依頼：Claude君（設計担当）、2026-12-31／オーナー：大杉さん
- 設計書：`requests/WOM_BusinessMap_FirstUse_Fixes_Design_v0.1.md`（先に全部読む）
- 出どころ：`docs/development/WOM_BusinessMap_FirstUse_Trial_2026-12-30/` の試行報告と改善課題（再現の手順と照らす数字がある）
- 使う判断カード：J5、N19

## 1. お願い

**順番**：F07 → F06・F08 → F01・F02・F05 → F04（確かめてから）→ F03（切り分けだけ）。返事は待たずに進んでよい。**F07 の見立て（設計 §2）が違ったら、そこで止めて報告する。** commit・push はしない。コミット文の案は `commit_msg411.txt`（設計書と依頼書は 410 で先に入れる）。

## 2. 変えないもの

- 数字と色の判定、財務層・エンジン・golden・原本の作業場。F08 は財務層の増分の系列を並べるだけ。
- 往復の受入（事業の地図 X1〜X13、接続デモ R1〜R12）、段1〜段4 の受入、切り替えの速さ（1 秒未満）。
- 普段の起動。

## 3. 受入

設計書の P1〜P4（F07）と、各節の受入。F08 の数字は、設計担当が別に計算して照らすので、報告では画面の数字だけを書く（設計担当が期待値を残してから開く）。

## 4. 報告

`docs/development/WOM_BusinessMap_FirstUse_Fixes_Report.md`。F ごとに、直したこと・受入の結果・画像（直す前と後）。F04 は「並べる」が何をするかの調べ、F03 は切り分けの結果。

ファイルの改行は、元の形のまま保つ。git add のとき、docs/development/WOM_DemandPlanning_StepD1_appendix/ の 4 ファイル、docs/design/drafts/Screenshot_20261219-100223.png、docs/design/drafts/WOM_BusinessMap_Entry_Draft_v0.1.zip は入れない。
