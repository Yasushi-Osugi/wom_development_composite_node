# -*- coding: utf-8 -*-
"""
計画のフォルダを読み、検査する（設計 §4）。

    plan.csv           key,value,note     題名、期間、報告通貨、案（case）と基準の案（base_case）、前提の役割、品目の名前、注記
                       （段3）quantity_note（数量編の図の下に書く、この計画だけの注）
                       （段2）flow_start・flow_end（モノの流れを見る期間）、name:<拠点か販路> （画面に出す名前）
    premises.csv       premise,premise_label,role,option,option_label,value,default
                       role：results（計算結果のフォルダを選ぶ）・ai_ratio（間接部門の AI の比率を選ぶ）・value（条件で見るだけ）・
                       discount（NPV の割引率。value は年の実効率、8% なら 0.08。1 つまで。無い計画は NPV に理由だけを出す）
    results.csv        option,workspace,how_to_make     結果の前提の選択肢ごとの、WOM の実行済みの作業（リポジトリから
                       の相対パスか絶対パス）。結果の前提が無い計画は、option が空の 1 行
    cost.csv           案の追加費用（fixed_cost.csv の形）。計画に 1 つ。どの需要でも同じ行を使う。使うのは、plan.csv の
                       cost_ref が「計画の費用」のときだけ（「案の費用」なら、作業の中の案の fixed_cost.csv。cost_ref.py）
    finance_params.csv 資金の前提（wom/finance/params.py の形）
    overhead.csv       間接部門の表（overhead.py）
    decisions.csv      id,screen,kind,question,owner,state,note,action[,problem,problem_ok_when,problem_ok]
                       problem＝なぜ問題か（モノの言葉。段3 §4.3）。problem_ok_when の値が 0 か「無い」のときは、
                       problem の代わりに problem_ok を出す（2 つの列は、両方書くか、両方空）
    conditions.csv     decision_id,value,op,threshold,new_state,reason
    milestones.csv     week,label（無くてよい）
    nodes.csv          node_id,role,show_as,order   拠点の役割（factory・hub・channel・空＝画面に出さない）と、画面でまとめる先
                       （段3 §3.3。無い計画は、供給の「数量編」に理由だけを出す）
    markets.csv        channel,market,region   販路ごとの市場（国）と経営の地域（段4 §4.1。無い計画は、市場の表に理由だけを出す）。
                       表示の名前は plan.csv の name:。物流の経路はモデルの木が決め、この表では変わらない

判断と見直しの条件は表に書く。見る値は、前提の選択と、計算した値だけ（VALUE_NAMES）。式を書く仕組みは作らない。
文の中の {名前} は、その値を表示に置き換える（view_model.fmt_value）。読めない表は PlanError（ファイル・行・直し方）。
"""
from __future__ import annotations

import csv
import os
import re
from typing import Dict, List

from wom.finance import params as P
from wom.finance.weeks import is_week, week_ord
from wom.plan_cockpit import PlanError
from wom.plan_cockpit import cost_ref as CR

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

SCREENS = {"overview": "全体", "cash": "資金", "people": "人員とAI", "demand": "需要（4P）", "supply": "供給"}
TAB_ORDER = ["overview", "cash", "people", "demand", "supply"]
DECISION_SCREENS = ("cash", "people", "demand", "supply")
PLAN_STATES = ("決定", "条件待ち", "未検討")
ROLES = ("results", "ai_ratio", "value", "discount")
OPS = {"eq": "＝", "ne": "≠", "gt": "＞", "ge": "≧", "lt": "＜", "le": "≦"}
ACTIONS = ("", "compare")
# 条件で見てよい計算した値（設計 §4：増産の必要資金、届かない量、残る利益）
VALUE_NAMES = {"raise_required_funding": "yen", "undelivered": "lot", "base_undelivered": "lot",
               "remaining_profit": "yen"}
VALUE_PREFIXES = {"undelivered_sku:": "lot"}
# 文の中で使える値（条件の値に加えて、表示だけのもの）
TEXT_NAMES = dict(VALUE_NAMES, raise_cost="yen", max_shortfall="yen", max_shortfall_before="yen", revenue="yen",
                  profit_before="yen", overhead_total="yen")
# 文の中だけで使える、製品ごとの値（段3 §4.4。エンジンの PSI と、基準の案の記録から）
TEXT_PREFIXES = {"demand_wk:": "lot", "capable_wk:": "lot", "base_capable_wk:": "lot", "base_undelivered_sku:": "lot",
                 "first_short_week:": "week"}
NODE_ROLES = ("factory", "hub", "channel", "")
PLACEHOLDER = re.compile(r"\{([^{}]+)\}")

FILES = {"plan": "plan.csv", "premises": "premises.csv", "results": "results.csv", "cost": "cost.csv",
         "finance_params": "finance_params.csv", "overhead": "overhead.csv", "decisions": "decisions.csv",
         "conditions": "conditions.csv", "milestones": "milestones.csv", "nodes": "nodes.csv",
         "markets": "markets.csv", "demo_marks": "demo_marks.csv"}
OPTIONAL = ("milestones", "nodes", "markets", "demo_marks")
COLS = {"plan": ["key", "value"],
        "premises": ["premise", "premise_label", "role", "option", "option_label", "value", "default"],
        "results": ["option", "workspace", "how_to_make"],
        "cost": ["cost_item", "entity", "paid_start_week", "paid_end_week", "weekly_amount", "currency"],
        "overhead": ["kind", "name", "year", "value", "unit", "nature", "note"],
        "decisions": ["id", "screen", "kind", "question", "owner", "state", "note", "action"],
        "conditions": ["decision_id", "value", "op", "threshold", "new_state", "reason"],
        "milestones": ["week", "label"], "nodes": ["node_id", "role", "show_as", "order"],
        "markets": ["channel", "market", "region"], "demo_marks": ["week", "label", "note"]}
PLAN_KEYS = ("title", "period_start", "period_end", "currency", "case", "base_case", "cost_ref")


def read_csv(path: str) -> List[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in rows]


def _read(folder: str, key: str) -> List[dict]:
    path = os.path.join(folder, FILES[key])
    if not os.path.isfile(path):
        if key in OPTIONAL:
            return []
        raise PlanError(f"計画のフォルダに {FILES[key]} が無い（{folder}）。設計 §4 の表を置く")
    rows = read_csv(path)
    if key in COLS:
        with open(path, encoding="utf-8-sig", newline="") as f:
            head = [h.strip() for h in (next(csv.reader(f), []) or [])]
        miss = [c for c in COLS[key] if c not in head]
        if miss:
            raise PlanError(f"{FILES[key]} に列 {miss} が無い")
    return rows


def _err(file: str, i: int, msg: str) -> PlanError:
    return PlanError(f"{file} の {i + 2} 行目：{msg}")


def value_kind(name: str, premises: Dict[str, dict], text: bool = False):
    """The kind ('premise' / 'yen' / 'lot') of a value name, or None when unknown."""
    if name.startswith("premise:"):
        return "premise" if name[len("premise:"):] in premises else None
    names = TEXT_NAMES if text else VALUE_NAMES
    if name in names:
        return names[name]
    for pre, k in (dict(VALUE_PREFIXES, **TEXT_PREFIXES) if text else VALUE_PREFIXES).items():
        if name.startswith(pre) and len(name) > len(pre):
            return k
    return None


def _check_text(text: str, file: str, i: int, premises: dict) -> None:
    for m in PLACEHOLDER.finditer(text or ""):
        if value_kind(m.group(1), premises, text=True) is None:
            raise _err(file, i, f"文の中の {{{m.group(1)}}} は知らない値（使える値：{sorted(TEXT_NAMES)}、"
                                f"undelivered_sku:<品目>、{'・'.join(k + '<品目>' for k in TEXT_PREFIXES)}、"
                                f"premise:<前提>）")


def resolve_path(folder: str, p: str) -> str:
    """A workspace path of results.csv: absolute, or relative to the repository (else to the plan folder)."""
    if os.path.isabs(p):
        return p
    a = os.path.join(REPO, p)
    return a if os.path.exists(a) or not os.path.exists(os.path.join(folder, p)) else os.path.join(folder, p)


def read_plan(folder: str) -> dict:
    """The plan of a plan folder (dict). Raises PlanError for a table that cannot be read."""
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder):
        raise PlanError(f"計画のフォルダが無い：{folder}")
    t = {k: _read(folder, k) for k in FILES}
    kv = {}
    for i, r in enumerate(t["plan"]):
        k = r["key"]
        if not k:
            continue
        if k in kv:
            raise _err("plan.csv", i, f"キー {k} が 2 回ある")
        kv[k] = r["value"]
    miss = [k for k in PLAN_KEYS if not kv.get(k)]
    if miss:
        raise PlanError(f"plan.csv にキー {miss} が無い（値が空）")
    for k in ("period_start", "period_end") + tuple(x for x in ("overview_chart_end", "flow_start", "flow_end")
                                                     if kv.get(x)):
        if not is_week(kv[k]):
            raise PlanError(f"plan.csv の {k} {kv[k]!r} が週のラベル（2027-W01 の形）でない")
    if week_ord(kv["period_end"]) < week_ord(kv["period_start"]):
        raise PlanError("plan.csv の period_end が period_start より前")
    if kv["cost_ref"] not in CR.REFS:
        raise PlanError(f"plan.csv の cost_ref {kv['cost_ref']!r} は {list(CR.REFS)} のどれか（計画の案の費用を読む所）")
    plan = {"folder": folder, "title": kv["title"], "subtitle": kv.get("subtitle", ""),
            "period_start": kv["period_start"], "period_end": kv["period_end"], "currency": kv["currency"],
            "case": kv["case"], "base_case": kv["base_case"], "cost_ref": kv["cost_ref"], "results_premise": kv.get("results_premise", ""),
            "ai_premise": kv.get("ai_premise", ""), "overview_chart_end": kv.get("overview_chart_end", ""),
            "footer": kv.get("footer", ""), "quantity_note": kv.get("quantity_note", ""),
            "sku_names": {k[len("sku_name:"):]: v for k, v in kv.items() if k.startswith("sku_name:")},
            "names": {k[len("name:"):]: v for k, v in kv.items() if k.startswith("name:")}}
    # モノの流れを見る期間（無ければ計画の全期間）
    from wom.finance.weeks import week_range
    period = week_range(plan["period_start"], plan["period_end"])
    fs, fe = kv.get("flow_start") or plan["period_start"], kv.get("flow_end") or plan["period_end"]
    plan["flow_weeks"] = [w for w in period if week_ord(fs) <= week_ord(w) <= week_ord(fe)]
    if not plan["flow_weeks"]:
        raise PlanError(f"plan.csv の flow_start {fs}〜flow_end {fe} が、計画の期間に入っていない")

    # 前提
    prem: Dict[str, dict] = {}
    for i, r in enumerate(t["premises"]):
        pid, oid = r["premise"], r["option"]
        if not pid or not oid:
            raise _err("premises.csv", i, "premise・option が空")
        if r["role"] not in ROLES:
            raise _err("premises.csv", i, f"role {r['role']!r} は {list(ROLES)} のどれか")
        p = prem.setdefault(pid, {"id": pid, "label": r["premise_label"] or pid, "role": r["role"], "options": [],
                                  "default": None})
        if p["role"] != r["role"]:
            raise _err("premises.csv", i, f"前提 {pid} の role が行によって違う")
        if any(o["id"] == oid for o in p["options"]):
            raise _err("premises.csv", i, f"前提 {pid} の選択肢 {oid} が 2 回ある")
        val = None
        if r["value"]:
            try:
                val = float(r["value"])
            except ValueError:
                raise _err("premises.csv", i, f"value {r['value']!r} が数でない") from None
        p["options"].append({"id": oid, "label": r["option_label"] or oid, "value": val})
        if r["default"] not in ("", "0", "1"):
            raise _err("premises.csv", i, "default は 1 か空")
        if r["default"] == "1":
            if p["default"]:
                raise _err("premises.csv", i, f"前提 {pid} に最初に選ぶもの（default=1）が 2 つある")
            p["default"] = oid
    for pid, p in prem.items():
        if not p["default"]:
            raise PlanError(f"premises.csv：前提 {pid} に最初に選ぶもの（default=1）が無い")
    plan["premises"] = list(prem.values())
    for key, role in (("results_premise", "results"), ("ai_premise", "ai_ratio")):
        pid = plan[key]
        if pid and (pid not in prem or prem[pid]["role"] != role):
            raise PlanError(f"plan.csv の {key} {pid!r} が premises.csv に role={role} の前提として無い")
        if not pid and any(p["role"] == role for p in prem.values()):
            raise PlanError(f"premises.csv に role={role} の前提があるのに、plan.csv に {key} が無い")

    disc = [p for p in prem.values() if p["role"] == "discount"]
    if len(disc) > 1:
        raise PlanError(f"premises.csv：role=discount の前提が {len(disc)} つある（割引率は 1 つ）")
    for o in disc[0]["options"] if disc else []:
        if o["value"] is None or not 0 <= o["value"] < 1:
            raise PlanError(f"premises.csv：割引率 {o['id']} の value {o['value']} は、0 以上 1 未満の数にする（8% なら 0.08）")
    plan["discount_premise"] = disc[0]["id"] if disc else ""

    # 計算結果のフォルダ
    res = {}
    for i, r in enumerate(t["results"]):
        if r["option"] in res:
            raise _err("results.csv", i, f"option {r['option']!r} が 2 回ある")
        if not r["workspace"]:
            raise _err("results.csv", i, "workspace が空")
        res[r["option"]] = {"workspace": r["workspace"], "path": resolve_path(folder, r["workspace"]),
                            "how_to_make": r["how_to_make"]}
    if plan["results_premise"]:
        want = {o["id"] for o in prem[plan["results_premise"]]["options"]}
        if set(res) != want:
            raise PlanError(f"results.csv の option {sorted(res)} が、前提 {plan['results_premise']} の選択肢 "
                            f"{sorted(want)} とそろわない")
    elif list(res) != [""]:
        raise PlanError("結果の前提（results_premise）が無い計画では、results.csv は option が空の 1 行")
    plan["results"] = res

    plan["cost_rows"] = t["cost"] if kv["cost_ref"] == CR.REF_PLAN else []      # 使わない方の表は、画面の文にも出さない
    try:
        plan["finance_params_rows"] = P.check_rows(t["finance_params"], "finance_params.csv")
    except Exception as e:                                   # FinanceError or ValueError
        raise PlanError(f"finance_params.csv：{e}") from None
    plan["overhead_rows"] = t["overhead"]

    # 判断
    dec, ids = [], set()
    for i, r in enumerate(t["decisions"]):
        if not r["id"] or r["id"] in ids:
            raise _err("decisions.csv", i, f"id {r['id']!r} が空か、2 回ある")
        ids.add(r["id"])
        if r["screen"] not in DECISION_SCREENS:
            raise _err("decisions.csv", i, f"screen {r['screen']!r} は {list(DECISION_SCREENS)} のどれか")
        if r["state"] not in PLAN_STATES:
            raise _err("decisions.csv", i, f"state {r['state']!r} は {list(PLAN_STATES)} のどれか")
        if r["action"] not in ACTIONS:
            raise _err("decisions.csv", i, f"action {r['action']!r} は空か compare")
        if not r["question"]:
            raise _err("decisions.csv", i, "question が空")
        _check_text(r["question"], "decisions.csv", i, prem)
        _check_text(r["note"], "decisions.csv", i, prem)
        _check_text(r.get("problem", ""), "decisions.csv", i, prem)
        ok_when, ok_text = r.get("problem_ok_when", ""), r.get("problem_ok", "")
        if bool(ok_when) != bool(ok_text):
            raise _err("decisions.csv", i, "problem_ok_when と problem_ok は、両方書くか、両方空にする（"
                                           f"{'problem_ok' if ok_when else 'problem_ok_when'} が空）")
        if ok_when and value_kind(ok_when, prem, text=True) in (None, "premise"):
            raise _err("decisions.csv", i, f"problem_ok_when {ok_when!r} は知らない値（値の名前だけを、{{}} を付けずに書く。"
                                           f"使える値：{sorted(TEXT_NAMES)}、undelivered_sku:<品目>、"
                                           f"{'・'.join(k + '<品目>' for k in TEXT_PREFIXES)}）")
        sku = ok_when.partition(":")[2]                # 品目の書き間違いは、ずっと problem が出るので、ここで止める
        if sku and plan["sku_names"] and sku not in plan["sku_names"]:
            raise _err("decisions.csv", i, f"problem_ok_when の品目 {sku!r} が plan.csv の sku_name に無い"
                                           f"（今ある品目：{sorted(plan['sku_names'])}）")
        _check_text(ok_text, "decisions.csv", i, prem)
        dec.append(dict({k: r[k] for k in COLS["decisions"]}, problem=r.get("problem", ""),
                        problem_ok_when=ok_when, problem_ok=ok_text))
    plan["decisions"] = dec

    # 見直しの条件
    cond = []
    for i, r in enumerate(t["conditions"]):
        if r["decision_id"] not in ids:
            raise _err("conditions.csv", i, f"判断 {r['decision_id']!r} が decisions.csv に無い")
        k = value_kind(r["value"], prem)
        if k is None:
            raise _err("conditions.csv", i, f"見る値 {r['value']!r} は使えない（前提の選択 premise:<前提> か、"
                                            f"{sorted(VALUE_NAMES)}、undelivered_sku:<品目>）")
        if r["op"] not in OPS:
            raise _err("conditions.csv", i, f"比べ方 {r['op']!r} は {list(OPS)} のどれか")
        th = r["threshold"]
        if th.startswith("premise:"):
            tp = th[len("premise:"):]
            if tp not in prem or any(o["value"] is None for o in prem[tp]["options"]):
                raise _err("conditions.csv", i, f"しきい値 {th} は、value が全部の選択肢にある前提を指す")
        elif k == "premise":
            p = prem[r["value"][len("premise:"):]]
            if th not in {o["id"] for o in p["options"]}:
                raise _err("conditions.csv", i, f"しきい値 {th!r} は前提 {p['id']} の選択肢でない")
            if r["op"] not in ("eq", "ne"):
                raise _err("conditions.csv", i, "前提の選択は eq か ne で比べる")
        else:
            try:
                float(th)
            except ValueError:
                raise _err("conditions.csv", i, f"しきい値 {th!r} が数でない（premise:<前提> も使える）") from None
        if not r["new_state"] or not r["reason"]:
            raise _err("conditions.csv", i, "new_state・reason が空")
        _check_text(r["reason"], "conditions.csv", i, prem)
        cond.append({k2: r[k2] for k2 in COLS["conditions"]})
    plan["conditions"] = cond

    ms = []
    for i, r in enumerate(t["milestones"]):
        if not is_week(r["week"]):
            raise _err("milestones.csv", i, f"週 {r['week']!r} が週のラベルでない")
        ms.append({"week": r["week"], "label": r["label"]})
    plan["milestones"] = ms
    plan["nodes"] = _read_nodes(t["nodes"])
    plan["markets"] = _read_markets(t["markets"], plan["nodes"])
    plan["map"] = _read_map(kv, t["demo_marks"], plan)
    plan["matrix"] = _read_matrix(kv)
    return plan


def _read_map(kv: Dict[str, str], marks: List[dict], plan: dict) -> dict:
    """What the map demo reads (接続デモ §6): the insets, the first product, the marks, and names only for the map."""
    insets = []
    for k, v in kv.items():
        if not k.startswith("map_inset:"):
            continue
        try:
            lat0, lat1, lon0, lon1 = (float(x) for x in v.split())
        except ValueError:
            raise PlanError(f"plan.csv の {k} {v!r} は、南の緯度・北の緯度・西の経度・東の経度の 4 つの数（空白で区切る）") from None
        if not (-90 <= lat0 < lat1 <= 90 and -180 <= lon0 < lon1 <= 180):
            raise PlanError(f"plan.csv の {k} {v!r} の範囲が、南 < 北、西 < 東 になっていない")
        nid = k[len("map_inset:"):]
        insets.append({"id": nid, "name": plan["names"].get(nid, nid), "box": (lon0, lat0, lon1, lat1)})
    product = kv.get("map_product", "")
    if product and product not in plan["sku_names"]:
        raise PlanError(f"plan.csv の map_product {product!r} が sku_name に無い（今ある品目：{sorted(plan['sku_names'])}）")
    out = []
    for i, r in enumerate(marks):
        if not is_week(r["week"]):
            raise _err("demo_marks.csv", i, f"週 {r['week']!r} が週のラベルでない")
        if not week_ord(plan["period_start"]) <= week_ord(r["week"]) <= week_ord(plan["period_end"]):
            raise _err("demo_marks.csv", i, f"週 {r['week']} が、計画の期間に入っていない")
        if not r["label"]:
            raise _err("demo_marks.csv", i, "label が空")
        out.append({k: r[k] for k in COLS["demo_marks"]})
    pick = lambda pre: {k[len(pre):]: v for k, v in kv.items() if k.startswith(pre)}
    return {"insets": insets, "product": product, "marks": sorted(out, key=lambda m: week_ord(m["week"])),
            "names": pick("map_name:"), "case_names": pick("case_name:"), "question": kv.get("map_question", "")}


def _read_matrix(kv: Dict[str, str]) -> dict:
    """What the 事業の地図 reads (設計 事業の地図 §5). 足りない・誤った値でも止めない：理由を持ち、普段の画面と世界地図は動く。
    lookahead は先を見る週数（使えなければ None と problem）、start は地図のデモを開いたときの見方（無ければ map）。"""
    v, s = kv.get("matrix_lookahead_weeks", ""), kv.get("demo_start", "")
    n = int(v) if re.fullmatch(r"[0-9]+", v) else 0
    bad = "" if n > 0 else ("plan.csv の matrix_lookahead_weeks（黄の先を見る週数）が未設定" if not v else
                            f"plan.csv の matrix_lookahead_weeks {v!r} が、1 以上の整数でない")
    return {"lookahead": n or None, "problem": bad, "start": s if s in ("matrix", "map") else "map",
            "start_problem": "" if s in ("", "matrix", "map") else
            f"plan.csv の demo_start {s!r} は matrix か map にする（世界地図から始めた）"}


def _read_nodes(rows: List[dict]) -> List[dict]:
    """The roles of the nodes (段3 §3.3): [{node_id, role, show_as, order}]. show_as is filled with the node itself."""
    out, seen = [], {}
    for i, r in enumerate(rows):
        nid, role = r["node_id"], r["role"]
        if not nid or nid in seen:
            raise _err("nodes.csv", i, f"node_id {nid!r} が空か、2 回ある")
        if role not in NODE_ROLES:
            raise _err("nodes.csv", i, f"role {role!r} は factory・hub・channel・空 のどれか")
        order = 0
        if role:
            try:
                order = int(r["order"])
            except ValueError:
                raise _err("nodes.csv", i, f"order {r['order']!r} が整数でない（上からの並び）") from None
        seen[nid] = role
        out.append({"node_id": nid, "role": role, "show_as": r["show_as"] or nid, "order": order})
    for i, n in enumerate(out):
        if n["show_as"] != n["node_id"] and (n["role"] != "factory" or seen.get(n["show_as"]) != "factory"):
            raise _err("nodes.csv", i, f"show_as {n['show_as']!r} は、factory の拠点を factory の拠点にまとめるときだけ使う")
    return out


def _read_markets(rows: List[dict], nodes: List[dict]) -> List[dict]:
    """The market and region of each channel (段4 §4.1): [{channel, market, region, row}]. Every problem is listed."""
    out, bad = [], []
    seen: Dict[str, int] = {}
    region: Dict[str, tuple] = {}
    channels = {n["node_id"] for n in nodes if n["role"] == "channel"}
    for i, r in enumerate(rows):
        n = i + 2
        blank = [c for c in COLS["markets"] if not r[c]]
        if blank:
            bad.append(f"{n} 行目：{'・'.join(blank)} が空欄")
            continue
        c, m, g = r["channel"], r["market"], r["region"]
        if c in seen:
            bad.append(f"{n} 行目：販路 {c!r} が {seen[c]} 行目にもある（1 つの販路は 1 つの市場に付ける）")
            continue
        seen[c] = n
        if channels and c not in channels:
            bad.append(f"{n} 行目：販路 {c!r} が、nodes.csv の role=channel の拠点に無い（今ある販路：{sorted(channels)}）")
        if region.setdefault(m, (g, n))[0] != g:
            bad.append(f"{n} 行目：市場 {m!r} の地域 {g!r} が、{region[m][1]} 行目の {region[m][0]!r} と違う")
        out.append({"channel": c, "market": m, "region": g, "row": n})
    if bad:
        raise PlanError("markets.csv の " + "／".join(bad))
    return out


def base_view(plan: dict) -> dict:
    """The same plan seen from its base case (接続デモ §3)：基準の案の数字を中心に出す。計画の増産の費用（cost.csv）は当てず、
    基準の案が自分で持つ費用だけを使う。判断の表は増産の案の計画なので、画面はそう書く（view_model.build の judged）。"""
    return dict(plan, case=plan["base_case"], cost_ref=CR.REF_CASE, cost_rows=[], plan_case=plan["case"])


def default_selection(plan: dict) -> Dict[str, str]:
    return {p["id"]: p["default"] for p in plan["premises"]}


def check_selection(plan: dict, sel: Dict[str, str]) -> Dict[str, str]:
    """The full selection (defaults filled in). Raises PlanError for an unknown premise or option."""
    out = default_selection(plan)
    prem = {p["id"]: p for p in plan["premises"]}
    for k, v in (sel or {}).items():
        if k not in prem:
            raise PlanError(f"知らない前提 {k!r}（使える前提：{sorted(prem)}）")
        if v not in {o["id"] for o in prem[k]["options"]}:
            raise PlanError(f"前提 {k} の知らない選択肢 {v!r}（使える選択肢："
                            f"{[o['id'] for o in prem[k]['options']]}）")
        out[k] = v
    return out
