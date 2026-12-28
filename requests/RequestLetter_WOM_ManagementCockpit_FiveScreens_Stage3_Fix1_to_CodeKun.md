# 依頼書：経営コックピット 段3 の直し 1（届かない量が 0 のときの言い方） — Code君へ

- 依頼：Claude君（設計担当）、2026-12-28／決定：大杉さん、2026-12-28（「0 なら『増産しなくても全部届く』と書く」）
- 前提：段3 のコミット（`commit_msg379.txt`）が入っていること
- 設計：`requests/WOM_ManagementCockpit_FiveScreens_Stage3_Design_v0.2.md` §4.3・§4.4（この依頼書が足すところだけ変わる）
- 使う判断カード：J5、N19（実機で見ながら少しずつ直す）

## 1. なぜ直すか

2割減で、クリームの「なぜ問題か」が「増産しないと 0 lot が届かない」と出る（段3 報告 §6 の 2）。2割減では増産しなくても全部届くので、問題ではない。文が問題を言っているように読める。

## 2. 直すこと

判断の表（`decisions.csv`）に 2 つの列を足す。

| 列 | 中身 |
|---|---|
| problem_ok_when | 値の名前（§4.4 の値。例 `base_undelivered_sku:COS_Cream`）。この値が 0 または「無い」のとき、`problem` の代わりに `problem_ok` を使う |
| problem_ok | そのときの文。`problem` と同じく `{値}` を入れられる |

- 両方が空なら、今までどおり `problem` を使う。片方だけのときは、計画の表の誤りとして、読み込みのときに理由を出す。
- 段3 で入れた「`first_short_week` が『無い』なら『計画の期間は全部届く』」の特別な扱いは、この列で書き直す（S2 の文は今と同じになること）。コードの特別な扱いは消す。

見本の計画（`data/plans/cosmetics-sg-th/decisions.csv`）：

| 判断 | problem_ok_when | problem_ok |
|---|---|---|
| S1 | base_undelivered_sku:COS_Cream | クリームは需要が週 {demand_wk:COS_Cream}、作れる量は週 {base_capable_wk:COS_Cream}。増産しなくても、計画の期間は全部届く |
| S2 | first_short_week:COS_Serum | 美容液は需要が週 {demand_wk:COS_Serum}、作れる量は週 {capable_wk:COS_Serum}。計画の期間は全部届く |

## 3. 受入

| # | 確かめること | 期待する結果 |
|---|---|---|
| J1 | 2割減の S1 | 「クリームは需要が週 10.4 lot、作れる量は週 10 lot。増産しなくても、計画の期間は全部届く」。赤い帯と右の判断の欄、道具の文で同じ |
| J2 | 5%減の S1 | 基準の案で届かない量が 0 なら、J1 と同じ形の文（数字は 5%減の値）。0 でなければ `problem` の文 |
| J3 | 見込みどおりの S1・S2 | 段3 と同じ文（変わらない） |
| J4 | 2割減の S2 | 段3 と同じ文（「…。計画の期間は全部届く」） |
| J5 | 表の誤り | `problem_ok_when` と `problem_ok` の片方だけ、または無い値の名前なら、理由が出る |
| J6 | 段1〜段3 の試験 | 通ったまま |

## 4. 報告

`docs/development/WOM_ManagementCockpit_FiveScreens_Stage3_Fix1_Report.md`。J1〜J6 の結果と、2割減のクリームの画像 1 枚。commit・push はせず、コミット文の案を `commit_msg382.txt` に置く。

## 5. 気をつけること

ファイルの改行は、元の形のまま保つ（段3 で `tools/run_headless_from_folder.py` が全体 CRLF に変わり、設計担当が LF に戻した）。
