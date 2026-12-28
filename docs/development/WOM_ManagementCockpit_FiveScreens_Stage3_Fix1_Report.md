# 報告：経営コックピット 段3 の直し 1（届かない量が 0 のときの言い方）

- 依頼書：`requests/RequestLetter_WOM_ManagementCockpit_FiveScreens_Stage3_Fix1_to_CodeKun.md`
- 作業：Code君、2026-12-29。commit・push はしていない（案は `commit_msg382.txt`）

## 1. 結論

- 直した。2割減と 5%減で、クリームの「なぜ問題か」は「増産しなくても、計画の期間は全部届く」と出る。見込みどおりの文は変わらない。
- J1〜J6 は通った。エンジン・計算した値は変えていない。

## 2. 直したこと

| ファイル | 中身 |
|---|---|
| `wom/plan_cockpit/plan.py` | `decisions.csv` の `problem_ok_when`・`problem_ok` を読み、検査する。列の無い古い計画も読める |
| `wom/plan_cockpit/view_model.py` | `problem_ok_when` の値が 0 か「無い」なら `problem_ok`、それ以外は `problem` を使う |
| `wom/plan_cockpit/view_psi.py` | `first_short_week` の特別な扱いを消した |
| `data/plans/cosmetics-sg-th/decisions.csv` | 2 つの列を足し、S1・S2 に依頼書の文を入れた |
| `tests/test_plan_cockpit_stage3.py` | J1〜J5 の試験 |

## 3. 受入

| # | 結果 |
|---|---|
| J1 | **一致**。「クリームは需要が週 10.4 lot、作れる量は週 10 lot。増産しなくても、計画の期間は全部届く」。赤い帯・右の判断の欄・道具の文で同じ |
| J2 | **通った**。5%減も、基準の案で届かない量は 0。「クリームは需要が週 12.3 lot、作れる量は週 10 lot。増産しなくても、計画の期間は全部届く」 |
| J3 | **変わらない**。S1・S2 とも段3 と同じ文 |
| J4 | **変わらない**。「美容液は需要が週 13.6 lot、作れる量は週 13 lot。計画の期間は全部届く」 |
| J5 | **通った**。片方だけ、知らない値の名前、知らない品目のとき、行番号と理由が出る |
| J6 | **通った**。下の §4 |

画像：`docs/development/WOM_ManagementCockpit_FiveScreens_Stage3_screens/5_fix1_minus20_cream.png`

## 4. 試験

- 最後のコードで、`test_plan_cockpit_stage3.py` 29 件と、段1・段2・画面・実名・領域の試験 78 件が全部通った（1 組ずつ順に実行）。
- 途中で 2 組を並行で回したとき、切り替え時間の試験が 1 件、1.05 秒で落ちた（基準は 1 秒以内）。単独では 0.57〜0.89 秒で通る。段3 のときの 0.53〜0.59 秒より遅いが、図を描くコードは変えておらず、機械の混み具合と見ている（原因は確かめていない）。
- 直したのは経営コックピットの中だけなので、golden を含む広い範囲は回していない。

## 5. 決めたこと

- 値が未計算のときは、0 と読まずに `problem` を使う。
- 品目の名前は、`plan.csv` に `sku_name` があれば、そこに無い品目を誤りとして止める。書き間違えると、0 のときも `problem` が出続けて気づけないため。
- `problem_ok_when` に前提（`premise:`）は使えない（0 か「無い」かを決められない）。

## 6. 改行

変えたファイルは、元と同じ LF のまま（`git ls-files --eol` で確かめた）。段3 の `tools/run_headless_from_folder.py` は、作業フォルダで CRLF だったので CRLF のまま残したもの。いまは LF に戻っていて、今回は触っていない。
