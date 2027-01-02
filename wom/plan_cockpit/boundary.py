# -*- coding: utf-8 -*-
"""
判断の境目（第 2 段 A）：前もって計算した案の束の、決まりと読み方（画面に依存しない。計画も財務の計算もしない）。
設計 `requests/WOM_DecisionBoundary_Stage2_Design_v0.2.md`。束を作る道具は tools/decision_boundary.py。

    read_defs(plan_dir)     boundary.csv・boundary_cases.csv（束の定義。計画のフォルダの表）
    read_cost(ws, cid)      案の費用（cost_ref.py）。別のファイルの費用は当てない
    check_capacity・check_cost   作った後の検査（能力の入力と費用の行が、束の条件と合うか）
    fingerprint・load       束の表を読み、今の入力・コードの版・前提と合わないもの（古い束）と、照合が通らない案を外す
    crossings               差の符号が変わる区間（1 つとは限らない。補間しない。未算定を 0 にしない）
    latest_start            条件を満たす、試した候補のうちの最も遅い始まり
    conclusions             Q1・Q2 の結論（q1_short ＝ 短期の増産の案の、需要別の境目。q2_demand ＝ 需要別の、最も遅い始まり）。有効な案の値だけを使う

能力の入力（cap_soft）の増え方 step と、良品の数は別（良品は歩留まりで決まる）。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from typing import Callable, Dict, List, Optional, Tuple

from wom.finance.weeks import is_week, week_ord
from wom.plan_cockpit import PlanError
from wom.plan_cockpit.cost_ref import (AMOUNT, NO_COST, REF_CASE, REF_PLAN, UNREADABLE, UNSET, ZERO,  # noqa: F401
                                       cost_state, read_cost)

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFS, CASES, BUNDLE = "boundary.csv", "boundary_cases.csv", "bundle.json"
BASE = "base"
NEED = ("source_model", "folder", "max_age_weeks", "raise_sku", "raise_node", "cost_item", "cost_name", "cost_entity",
        "cost_currency", "zero_yen")
CASE_COLS = ("demand_pct", "id", "label", "from_week", "to_week", "step", "questions")
# 画面の文だけに使う定義（boundary.csv に書く。計画も値も変えないので、束の指紋に入れない）
DISPLAY_KEYS = ("folder", "demand_options", "cost_mark", "cost_notes", "end_note")
NONE_FOUND = "該当なし"
# 束の表の、計画を作るコードと、値を数えるコード（どちらかが変わった束は古い）
CODE_PLAN = ("wom/engine", "wom/model", "wom/plugins", "wom/ppc", "wom/valuechain", "wom/capacity_layer",
             "wom/config.py", "wom/data", "wom/lovem", "wom/worldmap_ne/flows.py", "wom/cockpit/cases.py",
             "wom/cockpit/case_runner.py", "tools/run_headless_from_folder.py", "tools/valuechain_run.py",
             "tools/shelf_life_check.py", "tools/compare_scenarios.py")
CODE_VALUES = ("wom/finance", "wom/plan_cockpit/psi.py", "wom/plan_cockpit/psi_run.py", "wom/plan_cockpit/cash_value.py",
               "wom/plan_cockpit/overhead.py", "wom/plan_cockpit/plan.py", "wom/plan_cockpit/cost_ref.py",
               "wom/plan_cockpit/boundary.py", "tools/decision_boundary.py")


# ── 束の定義 ────────────────────────────────────────────────────────────
def _rows(path: str) -> List[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


def n_weeks(a: str, b: str) -> int:
    return week_ord(b) - week_ord(a) + 1 if a else 0


def read_defs(plan_dir: str) -> dict:
    """The definition of the bundle. Raises PlanError (file, row, what is wrong)."""
    kv = {r["key"]: r["value"] for r in _rows(os.path.join(plan_dir, DEFS))}
    miss = [k for k in NEED if not kv.get(k)]
    if miss:
        raise PlanError(f"{DEFS} に {miss} が無い")
    d = {k: kv[k] for k in NEED}
    try:
        d["max_age_weeks"], d["zero_yen"] = int(kv["max_age_weeks"]), float(kv["zero_yen"])
        d["capacity"] = {k.split(":", 1)[1]: tuple(int(x) for x in v.split()) for k, v in kv.items() if k.startswith("capacity:")}
        d["cost_per_week"] = {int(k.split(":", 1)[1]): int(v) for k, v in kv.items() if k.startswith("cost_per_week:")}
        d["cost_mark"] = {int(k.split(":", 1)[1]): v for k, v in kv.items() if k.startswith("cost_mark:")}
        d["cost_notes"] = [kv[k] for k in sorted((k for k in kv if k.startswith("cost_note:")), key=lambda k: int(k.split(":", 1)[1]))]
        d["demand_options"] = {k.split(":", 1)[1]: int(v) for k, v in kv.items() if k.startswith("demand_option:")}
    except ValueError as e:
        raise PlanError(f"{DEFS} の数が読めない：{e}") from e
    d["end_note"] = kv.get("end_note", "")
    if d["raise_sku"] not in d["capacity"] or any(len(v) != 2 for v in d["capacity"].values()):
        raise PlanError(f"{DEFS}：capacity:<製品> は「max_supply cap_soft」の 2 つ。{d['raise_sku']} の行も要る")
    cases, seen = [], set()
    for i, r in enumerate(_rows(os.path.join(plan_dir, CASES))):
        err = lambda m: PlanError(f"{CASES} の {i + 2} 行目：{m}")
        try:
            c = {"pct": int(r["demand_pct"]), "id": r["id"], "label": r["label"], "from": r["from_week"], "to": r["to_week"],
                 "step": int(r["step"]), "questions": r["questions"].split()}
        except (KeyError, ValueError) as e:
            raise err(f"読めない（列は {list(CASE_COLS)}）：{e}") from e
        if (c["pct"], c["id"]) in seen:
            raise err(f"需要 {c['pct']}% の {c['id']} が 2 行ある")
        seen.add((c["pct"], c["id"]))
        if not 0 < c["pct"] <= 100:
            raise err(f"demand_pct {c['pct']} は 1〜100")
        if (c["id"] == BASE) != (c["step"] == 0) or (c["step"] == 0) != (not c["from"] and not c["to"]):
            raise err("増産しない案は id が base・step が 0・週が空、ほかは step と始まり・終わりの週を書く")
        if c["step"]:
            if not (is_week(c["from"]) and is_week(c["to"])) or n_weeks(c["from"], c["to"]) < 1:
                raise err(f"週 {c['from']}〜{c['to']} が読めない")
            if c["step"] not in d["cost_per_week"]:
                raise err(f"入力 +{c['step']} の週額が {DEFS} に無い（cost_per_week:{c['step']}）。無償とはみなさない")
            if sum(d["capacity"][d["raise_sku"]][1:]) + c["step"] > d["capacity"][d["raise_sku"]][0]:
                raise err(f"入力 +{c['step']} が、設備の上限 {d['capacity'][d['raise_sku']][0]} を超える")
        c["weeks"] = n_weeks(c["from"], c["to"])
        c["key"] = f"{c['pct']}:{c['id']}"
        cases.append(c)
    for p in {c["pct"] for c in cases}:
        if (p, BASE) not in seen:
            raise PlanError(f"{CASES}：需要 {p}% に、増産しない案（base）の行が無い")
    d["cases"] = cases
    return d


# ── 費用の参照（設計 §5） ───────────────────────────────────────────────
def raise_row(d: dict, c: dict) -> dict:
    return {"cost_item": d["cost_item"], "entity": d["cost_entity"], "paid_start_week": c["from"], "paid_end_week": c["to"],
            "weekly_amount": str(d["cost_per_week"][c["step"]]), "currency": d["cost_currency"],
            "note": f"入力 +{c['step']} lot／週を {c['weeks']} 週確保する費用。確保した週に、作った数によらず出る（仮定）",
            "display_name": d["cost_name"]}


def check_cost(d: dict, c: dict, rows: Optional[List[dict]], why: str = "") -> List[str]:
    """The cost rows of the case against the condition of the candidate. Empty = consistent."""
    st = cost_state(rows, d["cost_item"])
    if st == UNREADABLE:
        return [f"費用が読めない（{why or '週額が数でない'}）"]
    mine = [r for r in rows if r["cost_item"] == d["cost_item"]]
    if not c["step"]:
        return [f"増産しない案に、増産の費用 {d['cost_item']} が付いている"] if mine else []
    if st == NO_COST:
        return ["増産の費用の行が無い（無償とはみなさない）"]
    if st == UNSET:
        return ["増産の費用の週額が未設定（無償とはみなさない）"]
    want = raise_row(d, c)
    bad = [f"{k} が {mine[0].get(k)!r}（条件は {want[k]!r}）" for k in ("entity", "paid_start_week", "paid_end_week", "currency")
           if mine[0].get(k) != want[k]]
    if float(mine[0]["weekly_amount"]) != float(want["weekly_amount"]):
        bad.append(f"週額が {mine[0]['weekly_amount']}（条件は {want['weekly_amount']}）")
    if len(mine) != 1:
        bad.append(f"増産の費用の行が {len(mine)} 行ある")
    return ["増産の費用が、案の条件と合わない：" + x for x in bad]


# ── 能力の入力の検査（設計 §4） ─────────────────────────────────────────
def check_capacity(d: dict, c: dict, rows: List[dict], base_rows: List[dict]) -> List[str]:
    """capacity_plan.csv of the case: only the raised product's cap_soft, only inside the weeks. Empty = as defined."""
    ms, soft = d["capacity"][d["raise_sku"]]
    bad = []
    if len(rows) != len(base_rows):
        return [f"能力の行の数が、増産しない案と違う（{len(rows)} と {len(base_rows)}）"]
    n = 0
    for r, b in zip(rows, base_rows):
        mine = r["sku_id"] == d["raise_sku"] and r["node_name"] == d["raise_node"]
        inside = bool(mine and c["step"] and week_ord(c["from"]) <= week_ord(r["week"]) <= week_ord(c["to"]))
        want = dict(b, cap_soft=str(soft + c["step"])) if inside else b
        n += inside
        if mine and (b["cap_soft"], b["max_supply"]) != (str(soft), str(ms)):
            bad.append(f"増産しない案の {b['week']} が {b['max_supply']}・{b['cap_soft']}（定義は {ms}・{soft}）")
        if r != want:
            bad.append(f"{r['sku_id']} {r['week']} の能力が条件と違う（{'範囲の中' if inside else '範囲の外'}。cap_soft "
                       f"{r['cap_soft']}、max_supply {r['max_supply']}）")
    if n != c["weeks"]:
        bad.append(f"増やした週が {n} 週（条件は {c['weeks']} 週）")
    return bad


# ── 今の入力・コード・前提の指紋（古い束を見分ける） ────────────────────
def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_json(x) -> str:
    return _sha(json.dumps(x, sort_keys=True, ensure_ascii=False).encode("utf-8"))


def _text_sha(path: str) -> str:
    with open(path, "rb") as f:                            # 改行の形（LF・CRLF）では古くしない
        return _sha(f.read().replace(b"\r\n", b"\n"))


# 計画を回したときに決まるもの（値だけを数え直しても、新しくならない）
AT_BUILD = ("元のモデル", "束の定義", "計画のコード")


def code_files(names) -> List[str]:
    out = []
    for n in names:
        p = os.path.join(REPO, n)
        if not os.path.exists(p):
            raise PlanError(f"コードの指紋の対象 {n} が無い（名前が変わったら、boundary.py の一覧を直す）")
        if os.path.isfile(p):
            out.append(n)
        for root, ds, fs in os.walk(p):
            ds[:] = sorted(x for x in ds if x != "__pycache__")
            out += [os.path.relpath(os.path.join(root, f), REPO).replace("\\", "/") for f in sorted(fs) if f.endswith(".py")]
    return sorted(out)


def code_sha(names) -> str:
    return sha_json({f: _text_sha(os.path.join(REPO, f)) for f in code_files(names)})


def fingerprint(plan: dict, d: dict) -> Dict[str, str]:
    """What the bundle depends on, as it is now."""
    src = os.path.join(REPO, d["source_model"])
    disc = [p for p in plan["premises"] if p["role"] == "discount"]
    return {"元のモデル": sha_json({f: _text_sha(os.path.join(src, f)) for f in sorted(os.listdir(src))
                                  if os.path.isfile(os.path.join(src, f))}),
            "束の定義": sha_json({k: v for k, v in d.items() if k not in DISPLAY_KEYS}),
            "資金の前提": sha_json(plan["finance_params_rows"]),
            "割引率の選択肢": sha_json([[o["id"], o["value"]] for p in disc for o in p["options"]]),
            "間接部門の費用": sha_json(plan["overhead_rows"]),
            "評価の期間と通貨": sha_json([plan["period_start"], plan["period_end"], plan["currency"]]),
            "計画のコード": code_sha(CODE_PLAN), "値を数えるコード": code_sha(CODE_VALUES)}


def case_fingerprint(ws: str, cid: str) -> Dict[str, str]:
    """The files of one case: what the plan read, the cost, and the record the values came from."""
    from wom.cockpit import cases as C
    cdir = C.case_dir(ws, cid)
    fc = os.path.join(cdir, "inputs", C.FIXED_COST_FILE)
    out = {"案の入力": sha_json(C.input_hashes(ws, cid)), "案の費用": _text_sha(fc) if os.path.exists(fc) else ""}
    h = hashlib.sha256()
    for f in ("snapshot.json", os.path.join("vc", "vc_money_lines.csv.gz")):
        with open(os.path.join(cdir, "run", f), "rb") as g:
            h.update(g.read())
    out["計算の記録"] = h.hexdigest()
    return out


def stale(then: Dict[str, str], now: Dict[str, str]) -> List[str]:
    return [k for k in now if then.get(k) != now[k]]


def folder_of(d: dict) -> str:
    return d["folder"] if os.path.isabs(d["folder"]) else os.path.join(REPO, d["folder"])


def validity(bundle: dict, now: Dict[str, str], folder: str,
             case_now: Callable[[str, str], Dict[str, str]] = case_fingerprint) -> Dict[str, List[str]]:
    """{key: reasons why the values are not usable}. An empty list = checked, and the same as now."""
    old = stale(bundle.get("fingerprint") or {}, now)
    out = {}
    for k, r in bundle["cases"].items():
        why = [f"古い束：{'・'.join(old)}が、束を作ったときと違う"] if old else []
        why += list(r["problems"])
        if not old:
            try:
                ch = stale(r["fingerprint"], case_now(os.path.join(folder, r["workspace"]), r["case"]))
                why += [f"古い束：{'・'.join(ch)}が、束を作ったときと違う"] if ch else []
            except (OSError, ValueError, KeyError) as e:
                why.append(f"古い束：案の作業を確かめられない（{type(e).__name__}）")
        out[k] = why
    for k, r in bundle["cases"].items():              # 差の値は、比べる基準の案も有効なときだけ
        b = f"{r['pct']}:{BASE}"
        if k != b and out.get(b, ["無い"]):
            out[k] = out[k] + ["比べる「増産しない案」が有効でない"]
    return out


def load(plan: dict, d: dict) -> dict:
    """The bundle with its validity. Raises PlanError when there is none."""
    folder = folder_of(d)
    try:
        with open(os.path.join(folder, BUNDLE), encoding="utf-8") as f:
            b = json.load(f)
        b["invalid"] = validity(b, fingerprint(plan, d), folder)
    except (OSError, ValueError, KeyError) as e:
        raise PlanError(f"判断の境目の束 {d['folder']}/{BUNDLE} を読めない（{e}）。python -m tools.decision_boundary build で作る") from e
    return b


# ── 境目（設計 §3 の 4） ────────────────────────────────────────────────
def sign(v: Optional[float], zero: float = 1.0) -> Optional[int]:
    return None if v is None else 0 if abs(v) <= zero else 1 if v > 0 else -1


def crossings(points: List[Tuple[float, Optional[float]]], zero: float = 1.0) -> dict:
    """The sections of the tried levels where the sign changes, between the nearest known + and − (never interpolated).
    points: [(需要の %, 差（円） か None＝未算定)]. state: 境目あり / 境目なし / 判断できない; 'complete' is False with any
    unknown point. zeros: the levels where the difference is 0 (±zero). gaps: the levels not known."""
    ps = sorted(points, key=lambda x: -x[0])
    sg = [(x, sign(v, zero)) for x, v in ps]
    out = {"signs": sg, "intervals": [], "zeros": [x for x, s in sg if s == 0], "gaps": [x for x, s in sg if s is None]}
    last = None                                              # 直前の、0 でない符号（間に未算定があれば、つながない）
    hole = False
    for x, s in sg:
        if s is None:
            hole = True
        elif s:
            if last and last[1] != s and not hole:
                out["intervals"].append({"high": last[0], "low": x, "from": last[1], "to": s,
                                         "zeros": [z for z in out["zeros"] if x < z < last[0]]})
            last, hole = (x, s), False
    out["complete"] = bool(sg) and not out["gaps"]
    pct = lambda x: f"{x:g}%"
    name = {1: "正", -1: "負", 0: "0"}
    if out["intervals"]:
        out["state"] = "境目あり"
        out["text"] = "、".join(f"{pct(i['high'])}（{name[i['from']]}）と {pct(i['low'])}（{name[i['to']]}）の間"
                               + (f"（{'・'.join(pct(z) for z in i['zeros'])}は 0）" if i["zeros"] else "") for i in out["intervals"])
        if out["gaps"]:
            out["text"] += f"。ほかに、{'・'.join(pct(x) for x in out['gaps'])}は未算定で、その前後は判断できない"
    elif not out["complete"]:
        out["state"] = "判断できない"
        out["text"] = f"判断できない（{'・'.join(pct(x) for x in out['gaps'])}が未算定）" if sg else "判断できない（値が無い）"
    else:
        out["state"] = "境目なし"
        kinds = {s for _x, s in sg}
        out["text"] = (f"試した {pct(ps[-1][0])}〜{pct(ps[0][0])} の中に、符号の変わり目は無い（"
                       + (f"全部{name[kinds.pop()]}" if len(kinds) == 1 else
                          f"{'・'.join(pct(x) for x in out['zeros'])}は 0、ほかは{name[max(kinds, key=abs)]}") + "）")
    return out


# ── 始まりの週（設計 §3 の 6・§4.2） ────────────────────────────────────
def resolved_by_end(v: dict) -> bool:
    """期末までに未納が解消する。ほかの製品の納品が基準より悪い案は、合格にしない。"""
    return v["undelivered"] == 0 and not v.get("others_worse")


def no_delay(v: dict) -> bool:
    """期末の未納が無く、要求の週より遅れて届いた lot も無い。"""
    return resolved_by_end(v) and v["late"] == 0


def latest_start(cands: List[dict], ok: Callable[[dict], bool]) -> dict:
    """The latest start among the tried candidates that satisfies ok. cands: [{"id", "from", "step", "undelivered", "late", "others_worse"}].
    next_fail: the next later tried start that does not (the weeks between are not tried)."""
    cs = sorted(cands, key=lambda c: week_ord(c["from"]))
    good = [c for c in cs if ok(c)]
    tried = f"試した候補（{'・'.join(dict.fromkeys(c['from'] for c in cs)) or '無い'}）のうち"
    if not good:
        return {"week": "", "ids": [], "next_fail": "", "text": f"{tried}、{NONE_FOUND}"}
    w = good[-1]["from"]
    ids = [c["id"] for c in good if c["from"] == w]
    later = [c["from"] for c in cs if week_ord(c["from"]) > week_ord(w)]
    nxt = later[0] if later else ""
    return {"week": w, "ids": ids, "next_fail": nxt,
            "text": f"{tried}、最も遅い始まりは {w}" + (f"（次の週に始める {nxt} は満たさない）" if nxt and week_ord(nxt) == week_ord(w) + 1
                                              else f"（次に試した {nxt} は満たさない。間の週は試していない）" if nxt else
                                              "（これより遅い始まりは試していない）")}


def candidate(c: dict, v: dict) -> dict:
    return {"id": c["id"], "from": c["from"], "step": c["step"], "undelivered": v["raise_sku"]["undelivered"],
            "late": v["raise_sku"]["late"], "others_worse": v["others_worse"]}


def start_at(defs: dict, val: Callable[[str], Optional[dict]], pct: int, step: int, question: str) -> dict:
    """One demand level and one input step: the latest tried start that leaves nothing undelivered at the end.
    "all": every tried start does (then the limit is not known). "left_out": the starts without a usable value."""
    cs = [c for c in defs["cases"] if question in c["questions"] and (c["pct"], c["step"]) == (pct, step)]
    got = [candidate(c, val(c["key"])) for c in cs if val(c["key"]) is not None]
    left = sorted((c["from"] for c in cs if val(c["key"]) is None), key=week_ord)
    return dict(latest_start(got, resolved_by_end), cands=sorted(got, key=lambda c: week_ord(c["from"])), left_out=left,
                all=bool(got) and not left and all(resolved_by_end(c) for c in got))


def conclusions(bundle: dict, defs: dict) -> dict:
    """Q1（差の符号が変わる区間）and Q2（最も遅い始まり）. Only the valid cases are used; the others are listed."""
    bad = {k: w for k, w in bundle["invalid"].items() if w}
    cs, val = bundle["cases"], lambda k: None if k in bad or k not in bundle["cases"] else bundle["cases"][k]["values"]
    q1 = [c for c in defs["cases"] if "q1" in c["questions"] and c["step"]]
    q2 = [c for c in defs["cases"] if "q2" in c["questions"] and c["step"]]
    rates = next((list(r["values"]["npv"]) for r in cs.values() if r.get("values") and r["values"].get("npv")), [])

    def turns(group):
        cross = lambda f: crossings([(c["pct"], None if val(c["key"]) is None else f(val(c["key"]))) for c in group], defs["zero_yen"])
        return dict({"profit": cross(lambda v: v["profit_diff"])}, **{f"npv:{r}": cross(lambda v, r=r: v["npv"][r]["diff"]) for r in rates})
    short = [c for c in defs["cases"] if "q1_short" in c["questions"] and c["step"]]
    out = {"invalid": bad, "q1": turns(q1), "q2": {},
           "q1_short": {i: turns([c for c in short if c["id"] == i]) for i in dict.fromkeys(c["id"] for c in short)}}
    cand = [candidate(c, val(c["key"])) for c in q2 if val(c["key"]) is not None]
    for name, ok in (("期末までに解消", resolved_by_end), ("期中の遅れも 0", no_delay)):
        out["q2"][name] = {s: latest_start([c for c in cand if c["step"] == s], ok) for s in sorted({c["step"] for c in q2})}
    out["q2_demand"] = {(c["pct"], c["step"]): None for c in defs["cases"] if "q2_demand" in c["questions"] and c["step"]}
    for pct, s in out["q2_demand"]:
        out["q2_demand"][pct, s] = start_at(defs, val, pct, s, "q2_demand")
    left = [c for c in q2 if val(c["key"]) is None]
    out["q2_left_out"] = [c["key"] for c in left]
    for by in out["q2"].values():
        for s, x in by.items():
            no = [c["from"] for c in left if c["step"] == s]
            if no:
                x["text"] += f"。{'・'.join(no)} から始まる候補は、有効な値が無いので入っていない"
    return out
