# -*- coding: utf-8 -*-
"""
wom/cockpit/method_guide.py — 需要の作り方（方式）の案内（需要計画 段 U3。画面に依存しない。Tk を import しない）
==========================================================================================================
設計書 `requests/WOM_DemandPlanning_StepU3_MethodGuide_v0.1.md`（§2 決めたこと、§4 条件表、§5 文言）。

- 案内は**決めない**：答えから、方式ごとに独立して「候補／不足／適用条件未確認／合わない／未実装／未回答」を判定し、
  適用の理由・足りないデータ・注意を返すだけ。点数・適合度・順位は出さない。業種名は聞かない。
- 文言と規則は、この 1 か所のデータ（CARDS・ITEMS・ROUTES・STRUCTURES・TEXT）に置く。直したら GUIDE_VERSION を上げる。
- 案内は何も書かない。案に残すのは、「需要の最初の案を作る…」で保存したときの `inputs.demand_method.selection`
  （check_selection が作る）だけ。採用した方式・範囲は最終の入力から記録する（selection の書き換えでは変わらない）。
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

from wom.cockpit import cases as C

GUIDE_VERSION = "guide-v1"

# ── 資料・仮定の準備状況（項目ごとに 4 状態） ───────────────────────────────────────────────
STATES: Tuple[Tuple[str, str], ...] = (
    ("observed", "実績・観測資料がある"),
    ("estimated", "推計資料がある"),
    ("assumed", "仮定値を置いて試す"),
    ("none", "資料も仮定値も未準備"),
)
STATE_LABELS = dict(STATES)
UNANSWERED = "（未回答）"            # 問い 1・データの項目・問 2 の選択肢の先頭（選ぶと答えを未回答に戻す）
# 案内の回答から入れる値の性質の初期値。「実績・観測資料がある」は観測と自動で認定しない（利用者が選ぶ）
STATE_NATURE = {"estimated": "推計", "assumed": "仮定"}

# ── 必要な項目（方式ごと） ───────────────────────────────────────────────────────────────
ITEMS: Tuple[dict, ...] = (
    {"id": "steady", "method": "M01", "nature_col": "steady_nature", "value_col": "steady", "short": "通常時の週販",
     "label": "通常時の週の販売ペース（lot／週。追加施策の前）",
     "prepare": "通常時（追加施策の前）の製品×販路×週の販売個数。卸への出荷・店舗補充・初期陳列を含めない。欠品で抑えられた"
                "実績は補正した推計と分ける。資料が無ければ、仮定値を明示して置く（教育用・探索用）"},
    {"id": "visits", "method": "M02", "nature_col": "visits_nature", "value_col": "visits_per_week", "short": "来店件数",
     "label": "週当たりの来店件数（延べ来店。対象 SKU・店舗・期間をそろえる）",
     "prepare": "対象の店舗・期間の延べ来店件数（週当たり）。複数店舗は件数を合計してから率を出す"},
    {"id": "trial", "method": "M02", "nature_col": "trial_nature", "value_col": "trial_rate", "short": "試用実施率",
     "label": "試用実施率（対象 SKU を試用した来店 ÷ 来店）",
     "prepare": "対象 SKU を試用した来店件数と来店件数（率だけでなく分子・分母）"},
    {"id": "purchase", "method": "M02", "nature_col": "purchase_nature", "value_col": "purchase_rate_after_trial",
     "short": "試用後購入率",
     "label": "試用後購入率（対象 SKU を試用し、その来店で購入した来店件数 ÷ 対象 SKU を試用した来店件数）",
     "prepare": "対象 SKU を試用し、その来店で購入した来店件数と、試用した来店件数"},
    {"id": "units", "method": "M02", "nature_col": "units_nature", "value_col": "units_per_purchase_visit",
     "short": "購入来店 1 件当たり個数",
     "label": "購入来店 1 件当たり個数（上記の購入で売れた対象 SKU の個数 ÷ 上記の購入来店件数）",
     "prepare": "上記の購入で売れた対象 SKU の個数と、その購入来店件数"},
)
ITEM_BY_ID = {x["id"]: x for x in ITEMS}

# ── 問 2（M02 で扱う経路）・問 3（購買構造の注記） ───────────────────────────────────────────
ROUTES: Tuple[Tuple[str, str], ...] = (
    ("trial_route_only", "(a) 対象 SKU について、同じ来店内で試して買う経路だけを評価する（部分評価）"),
    ("all_via_trial", "(b) 対象 SKU・販路の購入がすべて同じ来店内の試用経由で完結すると仮定する（その仮定を記録）"),
    ("unknown", "(c) 試用経路の有無・範囲が分からない"),
    ("not_target", "(d) 試用経由は対象にしない"),
)
ROUTE_LABELS = dict(ROUTES)
ROUTE_SCOPE = {"trial_route_only": "trial_route_only", "all_via_trial": "all_via_trial"}   # 問 2 → scope

STRUCTURES: Tuple[Tuple[str, str], ...] = (
    ("", "（答えない）"),
    ("brand_preselected", "来店前から買うブランドが決まっていて試さずに買う人が多い"),
    ("stateful", "会員の継続・予約残高・設置台数など状態を持つ仕組みが主"),
    ("normal", "通常の購入"),
    ("unknown", "分からない"),
)
STRUCTURE_LABELS = dict(STRUCTURES)

QUESTIONS = {
    "q1": "問 1．通常時の週の販売ペースの準備状況",
    "q2": "問 2．M02 で扱う経路",
    "q3": "問 3．購買構造の注記（任意。候補の判定は変えない）",
    "data": "資料・仮定の準備状況（M02 の 4 項目）",
}

# ── 方式カード（§5。GPT-MC君の確認後の文言） ─────────────────────────────────────────────
CARD_FIELDS = (("represents", "何を表すか"), ("formula", "式"), ("needs", "必要なデータと単位"),
               ("examples", "適用できる事業の例"), ("not_applicable", "適用できない・別の方式が要る条件"),
               ("validation", "検証に要るデータ"), ("limits", "この版の限界"))
CARDS: Tuple[dict, ...] = (
    {"id": "M01", "label": C.M01_LABEL, "implemented": True, "items": ("steady",), "route": False,
     "needs_cpu_size": False,
     "represents": "通常時の週の販売ペース（lot／週）を直接置き、開店・立ち上がり・販促・反動減・販路間の移動を重ねる。"
                   "通常時とは、追加施策の前の販売ペースで、卸への出荷・店舗補充・初期陳列を含めない。欠品で抑えられた実績は、"
                   "補正した推計と分けて持つ。",
     "formula": "需要（lot／週）＝ 通常時の週販（lot／週）に、開店・立ち上がり・販促・反動減・販路間の移動を重ねる",
     "needs": "通常時の週の販売ペース（lot／週）。値の性質（観測・推計・仮定）と根拠の一言",
     "examples": "通常時の週販を、実績・試験販売・類似販路などから置ける事業。成熟した日用品、化粧品、既存販路の販売",
     "not_applicable": "ブランド選択・予約・会員継続・季節変動などの仕組みから数量を算出すること（これらの事業について"
                       "通常週販を直接置く試算とは区別する）。年間目標から逆算した数量を試す場合も、検証済み需要とは表示しない。",
     "validation": "製品×販路×週の販売個数、返品、営業日・時間、通常期／販促期の区分。",
     "limits": "購買構造そのものを説明・算出しない。根拠が乏しければ教育用・探索用の仮定とする（再現できる計算であることと、"
               "需要として妥当であることは別に評価する）。"},
    {"id": "M02", "label": C.M02_LABEL, "implemented": True,
     "items": ("visits", "trial", "purchase", "units"), "route": True, "needs_cpu_size": True,
     "represents": "対象 SKU について、同じ来店内に試用して購入する経路の数量を表す。試用なし購入などが混在するときは、その経路"
                   "だけの部分評価であり、店舗全体の需要・採算を表さない（全体を評価したい場合、M02 だけでは目的を満たさない）。"
                   "対象 SKU・販路の購入全体を M02 で表すには、その購入がすべて同じ来店内の試用経由で完結する条件が必要で、"
                   "初回の教育用試行ではこの条件を仮定として記録する。",
     "formula": "週当たり来店件数 ×（対象 SKU を試用した来店 ÷ 来店）×（対象 SKU を試用し、その来店で購入した来店 ÷ 対象 SKU を"
                "試用した来店）× 購入来店 1 件当たり個数 ÷ 1 lot の個数",
     "needs": "来店件数（延べ、週当たり）・試用実施率・試用後購入率・購入来店 1 件当たり個数と、1 lot＝何個（cpu_size。案の"
              "モデルから読む）。来店は延べ件数で統一し、複数店舗は件数を合計してから率を出す。分母が 0・未測定のときは率 0 と"
              "せず「未算定」。",
     "examples": "同じ来店で試用から購入につながる経路。対面接客による新製品販売、体験販売",
     "not_applicable": "試用なし購入を含む店舗全体の評価、後日の購入が中心の高額商品、会員更新・予約消化が主な事業。指名買い・"
                       "会員継続などが中心かどうかだけで一律に除外せず、今回対象とする試用経路の有無と範囲を確認する（それらの"
                       "購買構造そのものの算出は対象外）。",
     "validation": "来店件数・試用件数・購入件数・個数の実数（率だけでなく分子・分母）、欠品・試供品切れ・試用停止の記録、観測と"
                   "仮定の区別。",
     "limits": "入力は対象期間で一定の週当たりの値。来店件数の季節変化、複数店舗・複数の購入経路の合算は、この版では扱わない。"},
)
CARD_BY_ID = {c["id"]: c for c in CARDS}

STATUS_LABELS = {"candidate": "候補", "short": "不足", "unconfirmed": "適用条件未確認",
                 "not_applicable": "合わない（試用経由を対象にしない）", "not_implemented": "未実装（計算できない）",
                 "unanswered": "未回答"}

TEXT = {
    "title": "方式の案内（説明を読み、答え、自分で選ぶ。案内は方式を決めない）",
    "principle": "画面は方式を選ばない。点数・適合度・順位は出さない。業種名では決めない。案内は何も書かない（案も履歴も"
                 "作らない。保存は「需要の最初の案を作る…」の保存だけ）。方式は製品×販路ごとに、利用者が選ぶ。",
    "fit": "「資料がある」とは、対象 SKU・店舗・期間・分母（試用した来店など）が合う資料があること。合わない資料しかないときは、"
           "推計か仮定として答える。",
    "rate": "分母が 0・未測定の率は 0 としない（「資料も仮定値も未準備」と答える）。",
    "nature": "案内の答えは資料・仮定の準備状況。入力する値の性質（観測・推計・仮定）は、実際に採用した数値の由来で、別に選ぶ"
              "（「推計資料がある」「仮定値を置いて試す」と答えた項目は、値の性質の初期値を推計・仮定にする。「実績・観測資料がある」"
              "でも観測とは自動で認定しない）。観測・推計・仮定は由来の区別で、品質の順位ではない。観測値を将来へそのまま使う"
              "ときは、過去に観測した値であることと、将来にも当てはまるという仮定を分けて説明する。",
    "both": "両方が候補：同時に加算しない（同じ製品×販路に基本数量の元は 1 つ）。どちらか一つを選ぶ。両方を試すなら別の案にして"
            "比べる。",
    "partial": "M02（部分評価）：試用経由の部分だけを表し、店舗全体の需要・採算を表さない。例：試用経由 60 個・試用なし 40 個の"
               "とき、M02 の 60 個は店舗全体の 100 個の評価ではない。全体を評価するには「対象の購入がすべて試用経由」という条件が要る。",
    "all_via": "M02（すべて試用経由）：対象 SKU・販路の購入がすべて同じ来店内の試用経由で完結すると仮定する。この仮定を記録に残す。",
    "no_brand_mult": "M02 にブランド倍率を重ねない。",
    "route_align": "M01 と M02 を比べるときは、含める購入経路をそろえる。",
    "brand_warn": "試さずに買う人が多い：M02 は試用経由の部分だけで、店舗全体の需要・採算を表さない。",
    "brand_all_via": "「すべて試用経由」の仮定と「試さずに買う人が多い」が食い違う。評価範囲を確かめる。",
    "not_implemented": "購買構造（ブランド選択・会員継続・予約残高・設置台数など）から数量を算出する方式は、この版では未実装。"
                       "通常時の週販を根拠または明示した仮定で置ければ、M01 で供給・採算への影響を試算できる（M01 は購買構造"
                       "そのものを説明・算出しない）。",
    "no_cpu": "1 lot＝何個（cpu_size）が案のモデルにない（M02 は止まる）。直し方：model/planning_config.csv に cpu_size,<正の整数> を書く",
    "proceed": "この結果で、需要の最初の案を作る…へ進む",
    "proceed_note": "候補が 1 つの組だけ、その方式を初期値にする（変えられる）。両方が候補・不足・未確認などの組は未選択で渡す"
                    "（「需要の最初の案を作る…」で選ぶまで先へ進めない）。入力済みの数値・開店週・根拠はそのまま。",
    "unapplied": "案内の結果は未適用",
    "unapplied_fix": "直し方：「方式の案内…」を開き直して確かめる（再評価）か、「案内を外す」",
    # 段 U4a（H2）：組ごとの理由が空欄で、事業の記録の「選んだ理由」を代用するとき
    "confirm_common": "この理由（事業の記録の「選んだ理由」）は、この組にも当てはまる",
    "confirm_common_note": "組ごとの理由を空欄にするときだけ要る。確かめは、この組・採用した方式・理由の本文に結び付く（どれかを"
                           "変えたら確かめ直す）",
    "reason_from_common": "事業の記録の「選んだ理由」",
    "reason_or_confirm": "理由（空欄なら下のチェックが要る）",
    # 今回の検討の対象外の組を、複製元のまま引き継ぐ（組ごとの理由の初期の文。利用者が書き換えられる）
    "carry_reason": "複製元の方式と値をそのまま引き継ぐ（今回の検討の対象外）",
    "carry_changed": "引き継ぐと指定した後に、方式か値を変えた組（引き継ぎの扱いから外した）",
}


class GuideError(C.CaseError):
    """The guided case cannot be confirmed / saved (the message lists every reason and how to fix it)."""


def pair_key(k) -> str:
    return f"{k[0]}:{k[1]}"


def _split(pk: str) -> tuple:
    s, r = pk.split(":", 1)
    return s, r


def blank_answers() -> dict:
    return {"data": {x["id"]: "" for x in ITEMS}, "route": "", "structure": ""}


def read_cpu_size(model_dir: str) -> Tuple[Optional[int], str]:
    """cpu_size of a model (the same strict read as tool B for M02), or (None, the reason)."""
    import sys
    if C.REPO not in sys.path:
        sys.path.insert(0, C.REPO)
    from tools.gen_demand_from_measure_log import MeasureLogError, read_cpu_size_strict
    try:
        return read_cpu_size_strict(model_dir), ""
    except MeasureLogError as e:
        return None, str(e)


def case_cpu_size(ws: str, cid: str) -> Tuple[Optional[int], str]:
    return read_cpu_size(os.path.join(C.case_dir(ws, cid), "model"))


def new_guide(ws: str, parent: str, keep: Optional[dict] = None) -> dict:
    """The guide's target read from the parent (its products x channels and cpu_size; nothing is written). Answers of
    `keep` (an earlier guide) are kept for the pairs that are still there."""
    order = C.demand_key_order(ws, parent)
    cpu, why = case_cpu_size(ws, parent)
    pairs = sorted(pair_key(k) for k in order)
    old = (keep or {}).get("answers") or {}
    return {"version": GUIDE_VERSION, "parent": parent, "pairs": pairs, "cpu_size": cpu, "cpu_error": why,
            "answers": {pk: _copy_answers(old.get(pk)) for pk in pairs}, "records": dict((keep or {}).get("records") or {}),
            "ack_parent": False}


def _copy_answers(a: Optional[dict]) -> dict:
    out = blank_answers()
    if a:
        out["data"].update({k: v for k, v in (a.get("data") or {}).items() if k in out["data"]})
        out["route"] = a.get("route", "")
        out["structure"] = a.get("structure", "")
    return out


# ── 判定（方式ごとに独立。純粋な関数） ─────────────────────────────────────────────────────
def judge_method(card: dict, ans: dict, cpu_size: Optional[int]) -> dict:
    """One method for one pair: {"status", "reasons" (the conditions met), "missing" (what to prepare),
    "unanswered", "assumed" (items placed as assumptions), "issues" (why it is not a candidate)}."""
    data = ans.get("data") or {}
    out = {"status": "", "reasons": [], "missing": [], "unanswered": [], "assumed": [], "issues": []}
    if not card.get("implemented"):
        out["status"] = "not_implemented"
        out["issues"].append(f"{card['label']}：この版では未実装（実行できる候補にしない）")
        return out
    for iid in card["items"]:
        it = ITEM_BY_ID[iid]
        st = data.get(iid, "")
        if st not in STATE_LABELS:
            out["unanswered"].append(it["short"])
        elif st == "none":
            out["missing"].append(f"{it['short']}：{STATE_LABELS['none']} → 用意するもの：{it['prepare']}")
        else:
            out["reasons"].append(f"{it['short']}：{STATE_LABELS[st]}")
            if st == "assumed":
                out["assumed"].append(it["short"])
    route = ans.get("route", "")
    route_status = ""
    if card.get("route"):
        if route in ROUTE_SCOPE:
            out["reasons"].append(f"試用経由の対象経路：{C.SCOPE_SHORT[ROUTE_SCOPE[route]]}")
        elif route == "unknown":
            route_status = "unconfirmed"
            out["issues"].append("試用経路の有無・範囲が分からない（データがそろっていても候補にしない）")
        elif route == "not_target":
            route_status = "not_applicable"
            out["issues"].append("試用経由は対象にしない")
        else:
            out["unanswered"].append("問 2（M02 で扱う経路）")
    if card.get("needs_cpu_size"):
        if cpu_size:
            out["reasons"].append(f"1 lot＝{cpu_size} 個（cpu_size。案のモデルから）")
        else:
            out["missing"].append(TEXT["no_cpu"])
    if route_status:
        out["status"] = route_status
    elif out["missing"]:
        out["status"] = "short"
    elif out["unanswered"]:
        out["status"] = "unanswered"
    else:
        out["status"] = "candidate"
    return out


def judge_pair(ans: dict, cpu_size: Optional[int], cards=CARDS) -> dict:
    """One product x channel: every method judged on its own; candidates are the methods whose own conditions hold
    ("both" only when both hold). guide_method is set only when there is exactly one candidate."""
    methods = {c["id"]: judge_method(c, ans, cpu_size) for c in cards}
    cand = [m for m, r in methods.items() if r["status"] == "candidate"]
    route = ans.get("route", "")
    scope = ROUTE_SCOPE.get(route, "")
    natures = {}
    for it in ITEMS:
        n = STATE_NATURE.get((ans.get("data") or {}).get(it["id"], ""))
        if n:
            natures[it["nature_col"]] = n
    notes = []
    if len(cand) > 1:
        notes.append(TEXT["both"])
    if "M02" in cand or route in ROUTE_SCOPE:
        notes.append(TEXT["partial"] if route == "trial_route_only" else TEXT["all_via"] if route == "all_via_trial" else "")
        notes += [TEXT["no_brand_mult"], TEXT["route_align"]]
    st = ans.get("structure", "")
    if st == "brand_preselected":
        notes.append(TEXT["brand_warn"])
        if route == "all_via_trial":
            notes.append(TEXT["brand_all_via"])
    if st in ("brand_preselected", "stateful"):
        notes.append(TEXT["not_implemented"])
    assumed = [a for r in methods.values() for a in r["assumed"]]
    if assumed:
        notes.append(f"仮定値で置く項目：{'・'.join(assumed)}（値の性質の初期値は仮定。仮定であることを記録に残す）")
    full = [f"{QUESTIONS[q]}：{labels[a]}" for q, labels, a in (("q2", ROUTE_LABELS, route), ("q3", STRUCTURE_LABELS, st))
            if a in labels and a]
    return {"answers_text": full, "methods": methods, "candidates": cand, "guide_method": cand[0] if len(cand) == 1 else "",
            "guide_scope": scope, "guide_natures": natures, "notes": [n for n in notes if n]}


def judge_guide(guide: dict, cards=CARDS) -> Dict[str, dict]:
    return {pk: judge_pair(guide["answers"].get(pk) or blank_answers(), guide.get("cpu_size"), cards)
            for pk in guide["pairs"]}


def result_lines(pk: str, r: dict) -> List[str]:
    """The result of one pair as text (no score, no order of merit)."""
    cand = r["candidates"]
    L = [f"■ {pk}　候補：{'・'.join(cand) if cand else 'なし'}"
         + ("（両方が候補。一つを選ぶ）" if len(cand) > 1 else "")]
    for s in r.get("answers_text") or []:                # 選んだ答えの全文（欄の幅では切れるので）
        L.append("  答え：" + s)
    for m, x in r["methods"].items():
        L.append(f"  {m}：{STATUS_LABELS[x['status']]}")
        if x["reasons"]:
            L.append("    適用の理由：" + "／".join(x["reasons"]))
        for s in x["missing"]:
            L.append("    足りないデータ：" + s)
        if x["unanswered"]:
            L.append("    未回答：" + "／".join(x["unanswered"]))
        for s in x["issues"]:
            L.append("    対象外・未確認の理由：" + s)
    for n in r["notes"]:
        L.append("  注意：" + n)
    return L


def card_lines(card: dict) -> List[str]:
    L = [f"【{card['label']}】" + ("" if card.get("implemented") else "（未実装）")]
    L += [f"  {lab}：{card[k]}" for k, lab in CARD_FIELDS if card.get(k)]
    return L


# ── 案作成の画面への受け渡し・保存の確かめ ─────────────────────────────────────────────────
def applicability(guide: dict, parent: str, order: List[tuple], cpu_size: Optional[int]) -> List[str]:
    """Why the guide's result no longer applies ([] = it applies): another parent, other pairs, or the same parent
    whose cpu_size changed since the guide read it."""
    out = []
    if guide.get("parent") != parent:
        out.append(f"案内の複製元 {guide.get('parent')} と、今の複製元 {parent} が違う")
    now = sorted(pair_key(k) for k in order)
    if guide.get("pairs") != now:
        out.append(f"製品×販路の組が案内のときと違う（案内 {len(guide.get('pairs') or [])} 組、今 {len(now)} 組）")
    elif guide.get("cpu_size") != cpu_size:
        out.append(f"1 lot＝何個（cpu_size）が案内のとき {guide.get('cpu_size')}、今 {cpu_size}（案内の単位と需要を作る"
                   "単位をそろえる）")
    return out


def _entry(e: dict, c: str) -> str:
    return str((e or {}).get(c) or "").strip()


def carry_state(guide: dict, entries: Dict[tuple, dict], parent_initial: Dict[tuple, dict]) -> Tuple[List[str], List[str]]:
    """The pairs marked 「複製元の方式と値のまま引き継ぐ」 (guide["carry"]): (those whose method and values are still the
    parent's, those changed since). Only the first are treated as carried over."""
    same, changed = [], []
    for pk in guide.get("carry") or []:
        e, p = entries.get(_split(pk)), parent_initial.get(_split(pk))
        ok = bool(e and p) and all(_entry(e, c) == _entry(p, c) for c in C.M01_ENTRY_COLS)
        (same if ok else changed).append(pk)
    return same, changed


def deviations(guide: dict, results: Dict[str, dict], entries: Dict[tuple, dict],
               parent_initial: Optional[Dict[tuple, dict]] = None) -> List[dict]:
    """Where the final inputs differ from the guide: a method that is not a candidate, a scope other than question 2's
    answer, a value's nature other than the one the answer implies. Each with the fields its record needs.
    A pair carried over from the parent has one record instead (kind "carry": its reason): its method and values are the
    parent's, not a choice made against the guide. "unanswered": the method's questions were not answered."""
    out = []
    carried = carry_state(guide, entries, parent_initial or {})[0]
    for pk in guide["pairs"]:
        k = _split(pk)
        e = entries.get(k) or {}
        r = results[pk]
        fm = _entry(e, "method")
        if not fm:
            continue
        if pk in carried:
            out.append({"id": f"carry:{pk}", "kind": "carry", "pair": pk, "guide": "・".join(r["candidates"]) or "候補なし",
                        "final": fm, "fields": ("reason",), "required": ("reason",)})
            continue
        if fm not in r["candidates"]:
            out.append({"id": f"method:{pk}", "kind": "method", "pair": pk, "guide": "・".join(r["candidates"]) or "候補なし",
                        "final": fm, "fields": ("reason",), "required": (), "confirm_common": True,
                        "unanswered": (r["methods"].get(fm) or {}).get("status") == "unanswered"})
        if fm == "M02" and r["guide_scope"] and _entry(e, "scope") and _entry(e, "scope") != r["guide_scope"]:
            out.append({"id": f"scope:{pk}", "kind": "scope", "pair": pk, "guide": r["guide_scope"],
                        "final": _entry(e, "scope"), "fields": ("reason",), "required": ("reason",)})
        for it in ITEMS:
            if it["method"] != fm:
                continue
            exp = r["guide_natures"].get(it["nature_col"])
            got = _entry(e, it["nature_col"])
            if exp and got and got != exp:
                out.append({"id": f"nature:{pk}:{it['nature_col']}", "kind": "nature", "pair": pk, "item": it["id"],
                            "guide": exp, "final": got, "fields": ("source", "calc", "period", "reason"),
                            "required": ("source", "calc", "period", "reason")})
    return out


DEVIATION_FIELDS = {"reason": "理由", "source": "出所", "calc": "算出方法", "period": "対象期間"}
DEVIATION_KINDS = {"method": "方式", "scope": "範囲", "nature": "値の性質", "carry": "引き継ぎ"}


def common_reason_binding(pair: str, method: str, common_reason: str) -> dict:
    """段 U4a（H2）: what the confirmation 「この理由は、この組にも当てはまる」 is bound to: the pair, the adopted method and
    the text of the common reason (事業の記録の「選んだ理由」). Changing any of them makes the confirmation stale."""
    return {"pair": pair, "method": method, "reason": (common_reason or "").strip()}


def common_reason_confirmed(rec: Optional[dict], pair: str, method: str, common_reason: str) -> bool:
    """The confirmation in the record of a difference of method holds for this pair, method and common reason."""
    c = (rec or {}).get("confirmed")
    return bool(c) and bool((common_reason or "").strip()) and c == common_reason_binding(pair, method, common_reason)


def deviation_label(d: dict) -> str:
    if d["kind"] == "carry":
        return f"{d['pair']}：複製元のまま引き継ぐ（方式 {d['final']}）"
    if d.get("unanswered"):
        return f"{d['pair']}：案内に答えていない組（方式は {d['final']} を選んだ）"
    what = DEVIATION_KINDS[d["kind"]] + (f"（{ITEM_BY_ID[d['item']]['short']}）" if d.get("item") else "")
    g = C.SCOPE_SHORT.get(d["guide"], d["guide"])
    f = C.SCOPE_SHORT.get(d["final"], d["final"])
    return f"{d['pair']} の{what}：案内 {g} → 入力 {f}"


def parent_notices(guide: dict, results: Dict[str, dict], parent_initial: Dict[tuple, dict],
                   carried: Tuple[str, ...] = ()) -> List[dict]:
    """Where the parent's record differs from the guide's answers (its scope, its values' natures): shown, and the
    user confirms that the guide's value is the first value."""
    out = []
    for pk in guide["pairs"]:
        pe = parent_initial.get(_split(pk))
        if not pe or pk in carried:                     # 引き継ぐ組の値は複製元のまま（案内の答えを初期値にしない）
            continue
        r = results[pk]
        if _entry(pe, "method") == "M02" and r["guide_scope"] and _entry(pe, "scope") and \
                _entry(pe, "scope") != r["guide_scope"]:
            out.append({"id": f"scope:{pk}", "text": f"{pk} の範囲：複製元 {C.SCOPE_SHORT.get(_entry(pe, 'scope'))}、案内 "
                                                    f"{C.SCOPE_SHORT.get(r['guide_scope'])}（初期値は案内の範囲）"})
        for it in ITEMS:
            exp = r["guide_natures"].get(it["nature_col"])
            got = _entry(pe, it["nature_col"])
            if exp and got and got != exp and it["method"] == (_entry(pe, "method") or "M01"):
                out.append({"id": f"nature:{pk}:{it['nature_col']}",
                            "text": f"{pk} の{it['short']}の値の性質：複製元 {got}、案内の回答から {exp}"
                                    "（初期値は案内の回答から）"})
    return out


def initial_values(r: dict) -> dict:
    """What the guide puts in one row of the table: the method (only with exactly one candidate; '' = unselected),
    the scope (question 2), the values' natures (estimated / assumed only)."""
    return {"method": r["guide_method"], "scope": r["guide_scope"], **r["guide_natures"]}


def _record_gaps(devs: List[dict], recs: dict, method_reason: str) -> Tuple[List[str], List[str]]:
    """(records with a required field still blank, methods whose reason is blank and the common reason not confirmed)"""
    lack, unconf = [], []
    for d in devs:
        rec = recs.get(d["id"]) or {}
        miss = [DEVIATION_FIELDS[f] for f in d["required"] if not str(rec.get(f) or "").strip()]
        if miss:
            lack.append(f"{deviation_label(d)}（{'・'.join(miss)}）")
        # 段 U4a（H2）：共通の理由を代用する組は、組ごとに確かめる
        if d.get("confirm_common") and not str(rec.get("reason") or "").strip() and \
                not common_reason_confirmed(rec, d["pair"], d["final"], method_reason):
            unconf.append(deviation_label(d))
    return lack, unconf


def open_records(guide: dict, entries: Dict[tuple, dict], method_reason: str,
                 parent_initial: Dict[tuple, dict]) -> List[str]:
    """What the guide's records still need, for the list shown before 「需要を確かめる」 (the same rules as check_selection)."""
    results = judge_guide(guide)
    lack, unconf = _record_gaps(deviations(guide, results, entries, parent_initial), guide.get("records") or {},
                                method_reason)
    out = [f"{s} の理由（または、その下のチェック）" for s in unconf] + lack
    carried = tuple(carry_state(guide, entries, parent_initial)[0])
    if parent_notices(guide, results, parent_initial, carried) and not guide.get("ack_parent"):
        out.append("「複製元との違いを確かめた」のチェック")
    return out


def check_selection(guide: dict, parent: str, order: List[tuple], entries: Dict[tuple, dict],
                    cpu_size: Optional[int], parent_initial: Dict[tuple, dict], method_reason: str) -> dict:
    """The record to keep in inputs.demand_method.selection, or GuideError with every reason: the guide no longer
    applies (unapplied), a pair is unselected, a difference from the guide has no record, the parent's differences
    are not confirmed. The adopted method and scope are taken from the final inputs."""
    problems = []
    na = applicability(guide, parent, order, cpu_size)
    if na:
        problems.append(f"{TEXT['unapplied']}：{'／'.join(na)}。{TEXT['unapplied_fix']}")
        raise GuideError("案内から入った案を確かめられません：" + "。".join(problems))
    results = judge_guide(guide)
    unsel = sorted(pair_key(k) for k in order if not _entry(entries.get(k), "method"))
    if unsel:
        problems.append(f"方式が未選択の組があります {unsel}（案内から入った案は、全組の方式を選ぶまで確かめ・保存に"
                        "進めない）。直し方：組ごとに M01 か M02 を選ぶ")
    recs = guide.get("records") or {}
    devs = deviations(guide, results, entries, parent_initial)
    lack, unconf = _record_gaps(devs, recs, method_reason)
    if unconf:
        problems.append(f"組ごとの方式の理由が空欄で、{TEXT['reason_from_common']}がこの組にも当てはまることを確かめていません："
                        f"{'、'.join(unconf)}（確かめは、この組・採用した方式・理由の本文に結び付く。どれかを変えたら確かめ直す）。"
                        f"直し方：表の上の「方式の案内」の欄で、組ごとの理由を書くか、その下の「{TEXT['confirm_common']}」に"
                        "チェックする")
    if lack:
        problems.append(f"案内と違う選択の記録が足りません：{'、'.join(lack)}。直し方：「案内と違う選択」の欄に書く（値の性質を"
                        "案内と変えるときは出所・算出方法・対象期間・変更理由。確かめる操作だけで仮定値が観測値になることは無い）")
    notices = parent_notices(guide, results, parent_initial, tuple(d["pair"] for d in devs if d["kind"] == "carry"))
    if notices and not guide.get("ack_parent"):
        problems.append("複製元と案内の違いを確かめていません（" + "、".join(n["text"] for n in notices) + "）。直し方：「複製元との"
                        "違いを確かめた」にチェックする")
    if problems:
        raise GuideError("案内から入った案を確かめられません：" + "。".join(problems))
    pairs = []
    for k in order:
        pk = pair_key(k)
        r = results[pk]
        e = entries.get(k) or {}
        fm = _entry(e, "method")
        md = next((d for d in devs if d["id"] in (f"method:{pk}", f"carry:{pk}")), None)
        reason = ""
        if md:
            reason = str((recs.get(md["id"]) or {}).get("reason") or "").strip() or (method_reason or "").strip()
        pairs.append({"sku_id": k[0], "region": k[1], "answers": _copy_answers(guide["answers"].get(pk)),
                      "candidates": r["candidates"], "status": {m: x["status"] for m, x in r["methods"].items()},
                      "missing": {m: x["missing"] for m, x in r["methods"].items() if x["missing"]},
                      "guide_method": r["guide_method"], "guide_scope": r["guide_scope"],
                      "final_method": fm, "final_scope": _entry(e, "scope") if fm == "M02" else "", "reason": reason})
    out_devs = []
    for d in devs:
        rec = recs.get(d["id"]) or {}
        x = {"id": d["id"], "kind": d["kind"], "pair": d["pair"], "guide": d["guide"], "final": d["final"]}
        if d.get("item"):
            x["item"] = d["item"]
        for f in d["fields"]:
            x[f] = str(rec.get(f) or "").strip()
        if d["kind"] == "method" and not x["reason"]:
            x["reason"] = (method_reason or "").strip()
            x["reason_from"] = TEXT["reason_from_common"]
            x["reason_confirmed"] = True                 # 段 U4a（H2）：この組にも当てはまると本人が確かめた
        out_devs.append(x)
    return {"guide_version": guide.get("version") or GUIDE_VERSION,
            "target": {"parent": parent, "pairs": [pair_key(k) for k in order], "cpu_size": cpu_size},
            "pairs": pairs, "deviations": out_devs, "parent_notices": [n["text"] for n in notices]}


# ── ② の表示 ───────────────────────────────────────────────────────────────────────────
def selection_lines(dm: dict) -> List[str]:
    """The guide's summary for ②. The adopted method of each pair is read from the record of the final inputs
    (basis), not from the selection (editing the selection does not change the adopted method)."""
    sel = (dm or {}).get("selection")
    if not sel:
        return []
    basis = {(b.get("sku_id"), b.get("region")): b for b in dm.get("basis") or []}
    t = sel.get("target") or {}
    L = [f"  方式の案内（{sel.get('guide_version')}、複製元 {t.get('parent')}、{len(t.get('pairs') or [])} 組、cpu_size "
         f"{t.get('cpu_size') if t.get('cpu_size') else 'なし'}。案内は候補を示しただけで、方式は利用者が選んだ）："]
    for p in sorted(sel.get("pairs") or [], key=lambda p: (p["sku_id"], p["region"])):   # the table's order
        b = basis.get((p["sku_id"], p["region"])) or {}
        adopted = b.get("method") or ("M01" if b else "—")
        scope = b.get("scope") if adopted == "M02" else ""
        L.append(f"    {p['sku_id']}:{p['region']}　候補 {'・'.join(p['candidates']) or 'なし'}／採用 {adopted}"
                 + (f"（{C.SCOPE_SHORT.get(scope, scope)}）" if scope else ""))
    status = {f"{p['sku_id']}:{p['region']}": p.get("status") or {} for p in sel.get("pairs") or []}
    for d in sel.get("deviations") or []:
        un = d["kind"] == "method" and status.get(d["pair"], {}).get(d["final"]) == "unanswered"
        rec = "・".join(f"{DEVIATION_FIELDS[f]} {d[f]}" for f in ("source", "calc", "period", "reason") if d.get(f))
        if d.get("reason_from"):
            rec += f"。理由は{d['reason_from']}" + ("で、この組にも当てはまると確かめた" if d.get("reason_confirmed") else "")
        head = "" if un or d["kind"] == "carry" else "案内と違う選択："
        L.append(f"    {head}{deviation_label({**d, 'unanswered': un})}（{rec}）")
    for n in sel.get("parent_notices") or []:
        L.append(f"    複製元との違い（確かめた）：{n}")
    return L
