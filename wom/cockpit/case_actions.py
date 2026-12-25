# -*- coding: utf-8 -*-
"""
wom/cockpit/case_actions.py — 画面の操作を受ける薄い層（画面に依存しない。Tk を import しない）
================================================================================================
RequestLetter_Cockpit_Stage3_Step3 B。段 1 の関数（`cases.py`・`case_runner.py`）を呼ぶ前に入力を確かめ、
**例外を投げずに、画面に出す文（何が・どこで・どう直すか）を返す**。実行と比較は裏のスレッドで 1 本ずつ行い、
段ごとの進み具合を queue に入れる（画面は `after()` で `Worker.poll()` を読む。裏のスレッドから Tk を触らない）。
"""
from __future__ import annotations

import os
import queue
import re
import threading
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Callable, List, Optional

from wom.cockpit import cases as C
from wom.cockpit import case_runner as R

_WEEK_RE = re.compile(r"^\d{4}-W\d{2}$")
RAISE_ITEM = "planned_output_raise"
RAISE_NAME = "増産の確保費"


@dataclass
class Result:
    ok: bool
    message: str
    data: dict = field(default_factory=dict)


def _fail(what: str, where: str, fix: str) -> Result:
    return Result(False, f"{what}（{where}）。直し方：{fix}")


def _week_ok(w: str) -> bool:
    import datetime
    if not _WEEK_RE.match(w or ""):
        return False
    y, n = w.split("-W")
    try:
        datetime.date.fromisocalendar(int(y), int(n), 1)
    except ValueError:
        return False
    return True


def _guard(ws: str, cid: str) -> Optional[Result]:
    try:
        st = C.status(ws, cid)
    except C.CaseError as e:
        return Result(False, str(e))
    if st["state"] == C.ST_RUNNING:
        return _fail(f"案 {cid} は実行中", "① 案の表", "実行が終わってから変える")
    return None


def _call(fn: Callable, *a, ok_message: str, **kw) -> Result:
    try:
        data = fn(*a, **kw)
    except C.CaseError as e:
        return Result(False, str(e))
    except (OSError, ValueError) as e:
        return Result(False, f"{type(e).__name__}: {e}")
    return Result(True, ok_message, {"result": data})


# ── 複製・入力 ──────────────────────────────────────────────────────────
def copy(ws: str, cid: str, name: str) -> Result:
    if not (name or "").strip():
        return _fail("名前が空です", "複製", "案の名前を入れる")
    g = _guard(ws, cid)
    if g:
        return g
    try:
        new = C.copy_case(ws, cid, name.strip())
    except C.CaseError as e:
        return Result(False, str(e))
    return Result(True, f"{cid} を複製して {new}（{name.strip()}）を作った。未実行", {"id": new})


def set_launch_week(ws: str, cid: str, sku: str, region: str, week: str) -> Result:
    g = _guard(ws, cid)
    if g:
        return g
    week = (week or "").strip()
    if not _week_ok(week):
        return _fail(f"投入週 {week!r} は週のラベルではない", f"② 投入の表 {sku}:{region}", "2027-W27 の形で入れる")
    keys = {(r["sku_id"], r["region"]) for r in _entry_plan(ws, cid)}
    if (sku, region) not in keys:
        return _fail(f"鍵 {sku}:{region} が投入の表に無い", f"案 {cid}", f"今ある鍵 {sorted(keys)} から選ぶ")
    return _call(C.set_launch_week, ws, cid, sku, region, week,
                 ok_message=f"{cid}：{sku}:{region} の投入週を {week} にした（需要を作り直した）。実行し直す")


def _entry_plan(ws: str, cid: str) -> List[dict]:
    from wom.cockpit import compare_view_model as V
    return V.case_inputs(ws, cid)["entry_plan"]


def set_planned_output(ws: str, cid: str, sku: str, node: Optional[str], value: str,
                       from_week: Optional[str] = None, to_week: Optional[str] = None) -> Result:
    g = _guard(ws, cid)
    if g:
        return g
    try:
        d = Decimal(str(value).strip())
    except InvalidOperation:
        return _fail(f"cap_soft {value!r} は数ではない", f"② 計画の生産量 {sku}", "0 以上の数を入れる（例 12）")
    if d < 0:
        return _fail(f"cap_soft {value} は負", f"② 計画の生産量 {sku}", "0 以上の数を入れる")
    rngr = _range(from_week, to_week, f"② 計画の生産量 {sku}")
    if isinstance(rngr, Result):
        return rngr
    from_week, to_week = rngr
    rng = f"（{from_week}〜{to_week}）" if from_week else ""
    return _call(C.set_planned_output, ws, cid, sku, value, node, from_week, to_week,
                 ok_message=f"{cid}：{sku} の計画の生産量（cap_soft）を {value} にした{rng}。実行し直す")


def _range(from_week, to_week, where: str):
    """(from, to) with blanks as None (= all weeks), or a Result when the input is wrong (段 4 A5)."""
    a = (from_week or "").strip() or None
    b = (to_week or "").strip() or None
    if (a is None) != (b is None):
        return _fail("週の範囲の始まりと終わりの片方だけが入っている", where, "両方入れるか、両方空欄（全週）にする")
    for w in (a, b):
        if w is not None and not _week_ok(w):
            return _fail(f"週 {w!r} が週のラベルではない", where, "例 2028-W11 の形で入れる")
    if a and b < a:
        return _fail(f"終わり {b} が始まり {a} より前", where, "始まり ≦ 終わり にする")
    return a, b


def _hyp_where(sku: str, region: str) -> str:
    return f"② 需要の仮説 {sku}:{region}"


def preview_demand(ws: str, cid: str, sku: str, region: str, values: dict) -> Result:
    """到達点 5: the demand change of the key before anything is written (weeks, totals, and the reason when the
    rounding leaves it unchanged)."""
    vals = {k: v for k, v in values.items() if v not in (None, "")} if values else {}
    try:
        pv = C.preview_demand_change(ws, cid, sku, region, **vals)
    except C.CaseError as e:
        return Result(False, f"{e}（{_hyp_where(sku, region)}）")
    if pv["total_diff"] or pv["weeks"]:
        wk = pv["weeks"]
        span = f"{wk[0]['week']}〜{wk[-1]['week']} の {len(wk)} 週" if wk else ""
        msg = (f"需要の差 {pv['total_diff']:+d} lot（この鍵 {pv['total_before']:,} → {pv['total_after']:,}、"
               f"全体 {pv['all_before']:,} → {pv['all_after']:,}、{span}）")
        if wk and len({(w['before'], w['after']) for w in wk}) == 1:
            msg += f"。週ごと：各 {wk[0]['before']} → {wk[0]['after']}（{wk[0]['diff']:+d}）"
        elif wk:
            shown = "、".join(f"{w['week']} {w['before']}→{w['after']}" for w in wk[:8])
            msg += f"。週ごと：{shown}" + (f" ほか {len(wk) - 8} 週" if len(wk) > 8 else "")
    elif pv["numbers_changed"]:
        msg = f"需要の差 0 lot：{pv['reason']}"
    else:
        msg = "需要は変わらない（文の列だけの変更なら、実行し直しは要らない）"
    return Result(True, msg, {"preview": pv})


def set_demand_hypothesis(ws: str, cid: str, sku: str, region: str, values: dict) -> Result:
    g = _guard(ws, cid)
    if g:
        return g
    vals = {k: v for k, v in values.items() if v is not None}
    for k in ("steady", "ramp_weeks", "ramp_ratio", "launch_week"):
        if k in vals and str(vals[k]).strip() == "":
            return _fail(f"{k} が空欄", _hyp_where(sku, region), "値を入れるか、今の値のままにする")
    if "launch_week" in vals and not _week_ok(str(vals["launch_week"]).strip()):
        return _fail(f"投入週 {vals['launch_week']!r} が週のラベルではない", _hyp_where(sku, region), "例 2028-W01")
    try:
        r = C.set_demand_hypothesis(ws, cid, sku, region, **vals)
    except C.CaseError as e:
        return Result(False, str(e))
    what = "、".join(f"{c} {a or '（空）'} → {b or '（空）'}" for c, (a, b) in r["changes"].items())
    tail = "。実行し直す" if r["demand_regenerated"] else "。文の列だけなので計画の結果は使い回す（実行し直しは要らない）"
    return Result(True, f"{cid}：{sku}:{region} の需要の仮説を変えた（{what}）{tail}", {"result": r})


def has_calendar(ws: str, cid: str) -> bool:
    return os.path.exists(os.path.join(C.case_dir(ws, cid), "model", C.OPCAL))


def set_shifts(ws: str, cid: str, sku: str, node: str, value: str, from_week: Optional[str] = None,
               to_week: Optional[str] = None) -> Result:
    """段 4 A1: the shifts of the SKU x node in the operating calendar (1..21; closed weeks stay closed)."""
    g = _guard(ws, cid)
    if g:
        return g
    where = f"② シフト {sku} @ {node}"
    if not has_calendar(ws, cid):
        return _fail("このモデルには操業カレンダーが無い", where, "計画の生産量は「生産量…」で変える")
    v = str(value).strip()
    if not v.isdigit() or not 1 <= int(v) <= C.MAX_SHIFTS:
        return _fail(f"シフトの数 {value!r} が 1〜{C.MAX_SHIFTS} の整数ではない", where,
                     f"1〜{C.MAX_SHIFTS} の整数を入れる（0 ＝休業はここでは作らない）")
    rngr = _range(from_week, to_week, where)
    if isinstance(rngr, Result):
        return rngr
    from_week, to_week = rngr
    try:
        r = C.set_shifts(ws, cid, sku, node, int(v), from_week, to_week)
    except C.CaseError as e:
        return Result(False, str(e))
    rng = f"（{from_week}〜{to_week}）" if from_week else ""
    kept = f"。休業の {len(r['closed_kept'])} 週（{', '.join(r['closed_kept'])}）は休業のまま" if r["closed_kept"] else ""
    return Result(True, f"{cid}：{sku} @ {node} のシフトを {v} にした{rng}{kept}。実行し直す", {"result": r})


def set_policy(ws: str, cid: str, none: bool = False, allocation_file: str = None, policy_file: str = None,
               week_rule: str = None, knowledge_file: str = None, unallocated_note: str = None) -> Result:
    g = _guard(ws, cid)
    if g:
        return g
    for f, name in ((allocation_file, "数量枠"), (policy_file, "最低供給量"), (knowledge_file, "知識")):
        if f and not os.path.exists(f):
            return _fail(f"{name}のファイル {f} が無い", "② 供給の方針", "ファイルを選び直す")
    return _call(C.set_policy, ws, cid, none=none, allocation_file=allocation_file or None,
                 policy_file=policy_file or None, week_rule=week_rule or None,
                 knowledge_file=knowledge_file or None, unallocated_note=unallocated_note or None,
                 ok_message=f"{cid}：供給の方針を{'なし' if none else '変えた'}。実行し直す")


COST_KEYS = ["cost_item", "display_name", "entity", "paid_start_week", "paid_end_week", "weekly_amount", "currency",
             "count_outside_report", "note"]


def set_fixed_cost(ws: str, cid: str, rows: List[dict]) -> Result:
    """Rows of the cost premises (an empty list removes them). count_outside_report: bool or '0'/'1'."""
    g = _guard(ws, cid)
    if g:
        return g
    if not rows:
        return _call(C.set_fixed_cost, ws, cid, clear=True, ok_message=f"{cid}：費用の前提を消した。比較は並べ直す")
    out = []
    for i, r in enumerate(rows, start=1):
        where = f"② 費用の前提の {i} 行目"
        x = {k: str(r.get(k, "") if r.get(k) is not None else "").strip() for k in COST_KEYS}
        if not x["cost_item"]:
            return _fail("費目のコード（cost_item）が空", where, "英数字の名前を入れる（例 planned_output_raise）")
        for k, name in (("paid_start_week", "有償の最初の週"), ("paid_end_week", "有償の最後の週")):
            if not _week_ok(x[k]):
                return _fail(f"{name} {x[k]!r} は週のラベルではない", where, "2027-W01 の形で入れる")
        if x["paid_end_week"] < x["paid_start_week"]:
            return _fail("有償の最後の週が最初の週より前", where, "週を入れ直す")
        if x["weekly_amount"]:
            try:
                if Decimal(x["weekly_amount"]) < 0:
                    raise InvalidOperation
            except InvalidOperation:
                return _fail(f"週額 {x['weekly_amount']!r} は 0 以上の数ではない", where, "数を入れるか、空欄（未設定）にする")
        if not x["entity"] or not x["currency"]:
            return _fail("法人（entity）か通貨（currency）が空", where, "例 E_JP・JPY")
        v = r.get("count_outside_report")
        x["count_outside_report"] = "1" if v in (True, "1", 1) else ("" if v in (False, "", "0", 0, None) else str(v))
        out.append(x)
    return _call(C.set_fixed_cost, ws, cid, rows=out,
                 ok_message=f"{cid}：費用の前提を {len(out)} 行にした。案は「済み」のまま、比較は並べ直す")


# ── 財務層 第 1 段：資金の前提と支払週（実行し直さない。資金の区画だけが読む） ─────────────────────────
FINANCE_COMMON = [("opening_cash", "期首資金（円）"), ("min_cash", "最低維持資金（円）"), ("credit_line", "総資金枠（期首資金を含む、円）"),
                  ("calc_start_week", "計算の開始週"), ("eval_end_week", "評価期間の終わりの週")]
FINANCE_NATURES = ["観測", "推計", "仮定"]


def _finance_rows(values: dict, where: str):
    """values: {key: {"value", "nature", "source", "reason"}} -> (rows to set, keys to take out) or a Result."""
    from wom.finance.params import key_label
    rows, remove = [], []
    for k, v in values.items():
        val = str(v.get("value", "") if v.get("value") is not None else "").strip()
        nat = str(v.get("nature", "") or "").strip()
        lab = key_label(k)
        if v.get("remove"):
            remove.append(k)
            continue
        if k in ("calc_start_week", "eval_end_week"):
            if not _week_ok(val):
                return _fail(f"{lab} {val!r} は週のラベルではない", where, "2027-W01 の形で入れる")
        elif k in ("opening_cash", "min_cash", "credit_line"):
            if val == "" and k != "credit_line":
                return _fail(f"{lab}が空", where, "数を入れる（0 なら 0）")
            if val:
                try:
                    d = Decimal(val.replace(",", ""))
                    if d < 0 and k != "opening_cash":
                        raise InvalidOperation
                except InvalidOperation:
                    return _fail(f"{lab} {val!r} は 0 以上の数ではない", where, "円で数を入れる")
        else:
            if not re.fullmatch(r"\d+", val):
                return _fail(f"{lab} {val!r} は 0 以上の整数（週）ではない", where,
                             "週数を入れる（0 週も仮定として 0 と入れる）")
        if nat not in FINANCE_NATURES:
            return _fail(f"{lab}の値の性質が選ばれていない", where, "観測・推計・仮定のどれかを選ぶ")
        rows.append({"key": k, "value": val, "nature": nat, "source": str(v.get("source", "") or "").strip(),
                     "reason": str(v.get("reason", "") or "").strip()})
    return rows, remove


def set_finance_params(ws: str, cids: List[str], values: dict) -> Result:
    """Set premises of the cash comparison in the cases `cids` (the common ones go into every case compared, so the
    cases drawn together have the same premises). Every case is checked first; nothing is written on an error.
    Each change is in the case's history."""
    where = "② 資金の前提"
    x = _finance_rows(values, where)
    if isinstance(x, Result):
        return x
    rows, remove = x
    for cid in cids:
        cur = {r["key"] for r in C.read_finance_params(ws, cid)}
        rm = [k for k in remove if k in cur]
        try:
            from wom.finance import params as FP
            by = {r["key"]: r for r in C.read_finance_params(ws, cid)}
            for k in rm:
                by.pop(k)
            for r in rows:
                by[r["key"]] = r
            FP.check_rows(list(by.values()))
        except ValueError as e:
            return Result(False, f"案 {cid}：{e}（{where}）。何も書いていない")
    done = []
    for cid in cids:
        cur = {r["key"] for r in C.read_finance_params(ws, cid)}
        r = _call(C.set_finance_params, ws, cid, rows, [k for k in remove if k in cur], ok_message="")
        if not r.ok:
            return Result(False, f"{r.message}（{', '.join(done)} には書いた）" if done else r.message)
        if r.data["result"]["changed"]:
            done.append(cid)
    if not done:
        return Result(True, "資金の前提：変わったところはない", {"changed": []})
    return Result(True, f"資金の前提を {', '.join(done)} に書いた（実行し直さない。資金の区画を計算し直す）",
                  {"changed": done})


def payment_week_rows(ws: str, cid: str) -> List[dict]:
    """The cost rows of the case with their payment week (for the dialog)."""
    out = []
    for r in C.read_fixed_cost(ws, cid):
        try:
            n = len(C._week_list(r["paid_start_week"], r["paid_end_week"]))
        except Exception:      # noqa: BLE001 -- a bad row is shown as it is
            n = None
        amt = r["weekly_amount"]
        total = float(Decimal(amt)) * n if amt and n else None
        out.append({"cost_item": r["cost_item"], "label": r.get(C.DISPLAY_COL) or r["cost_item"],
                    "accrual": f"{r['paid_start_week']}〜{r['paid_end_week']}", "weeks": n,
                    "weekly_amount": amt or "未設定", "currency": r["currency"], "total": total,
                    "payment_week": r.get(C.PAYMENT_WEEK_COL, ""),
                    "promo": C.parse_promo_cost_item(r["cost_item"]) is not None})
    return out


def set_payment_week(ws: str, cid: str, cost_item: str, week: str) -> Result:
    """The week the total of one cost row is paid once (blank = 未設定). Recorded in the history."""
    week = (week or "").strip()
    if week and not _week_ok(week):
        return _fail(f"支払週 {week!r} は週のラベルではない", f"② 支払週（{cost_item}）", "2028-W13 の形で入れるか、空欄にする")
    r = _call(C.set_payment_week, ws, cid, cost_item, week, ok_message="")
    if not r.ok:
        return r
    d = r.data["result"]
    if not d["changed"]:
        return Result(True, f"{cid}：{cost_item} の支払週は変わらない（{week or '未設定'}）", r.data)
    return Result(True, f"{cid}：{cost_item} の支払週を {d['before'] or '未設定'} → {week or '未設定'} にした"
                        "（実行し直さない。資金の区画を計算し直す）", r.data)


# ── 増産の有償の週の手助け ─────────────────────────────────────────────
def _planned_values(ws: str, cid: str, engine: bool):
    """{(sku, factory, week): (value, kind)} -- the planned output per week.
    engine=True: the engine's cap_soft in the case's last run (run/capacity.csv; open weeks only).
    engine=False: from the inputs: the calendar's shifts where it has a row with shifts > 0, else capacity_plan's
    cap_soft."""
    import csv
    out = {}
    if engine:
        from wom.cockpit import compare_view_model as V
        e = V.engine_capacity(ws, cid)
        for r in e.to_dict("records"):
            k = (r["product"], r["factory"], r["week"])
            if str(r["closed"]) == "1":
                out[k] = ("", "closed")
            elif r["cap_soft"] != "":
                out[k] = (r["cap_soft"], "engine")
        return out
    mdir = os.path.join(C.case_dir(ws, cid), "model")
    with open(os.path.join(mdir, C.CAPACITY), encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            out[(r["sku_id"].strip(), r["node_name"].strip(), r["week"].strip())] = ((r.get("cap_soft") or "").strip(),
                                                                                    "cap_soft")
    cal = os.path.join(mdir, C.OPCAL)
    if os.path.exists(cal):
        with open(cal, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                k = (r["sku_id"].strip(), r["node_name"].strip(), r["week"].strip())
                sh = str(r.get("shifts", "")).strip()
                if sh == "0":
                    out[k] = ("", "closed")
                elif sh:
                    out[k] = (sh, "shifts")
    return out


KIND_TEXT = {"engine": "エンジンの計画値", "shifts": "シフト", "cap_soft": "cap_soft"}


def raised_ranges(ws: str, cid: str, against: Optional[str] = None) -> List[dict]:
    """段 4: the week ranges where the case's planned output is higher than in its parent case (consecutive weeks,
    per SKU x factory). When both cases have run (済み), the engine's values (run/capacity.csv) are compared, so a
    change of cap_soft and a change of shifts are found the same way; otherwise the inputs (shifts where the
    calendar decides, else cap_soft). [{sku, factory, first, last, span, in_report, outside, cap_from, cap_to, kind}]
    against: compare with this case instead of the parent (保有費の依頼：先祖の案と比べる)."""
    from wom.cockpit import compare_view_model as V
    case = C.read_case(ws, cid)
    parent = against or case.get("parent")
    if not parent:
        return []
    engine = V.engine_capacity(ws, cid) is not None and V.engine_capacity(ws, parent) is not None
    mine, theirs = _planned_values(ws, cid, engine), _planned_values(ws, parent, engine)

    def num(v):
        try:
            return Decimal(v)
        except (InvalidOperation, ValueError, TypeError):
            return None
    rp = (C._read_json(os.path.join(ws, C.WORKSPACE_FILE)).get("report_period") or {})
    rs, re_ = rp.get("start") or "", rp.get("end") or ""
    out = []
    for sku, node in sorted({(k[0], k[1]) for k in mine}):
        wk = sorted(k[2] for k in mine if k[:2] == (sku, node))
        run = None
        found = []
        for w in wk + [None]:
            up, key = False, None
            if w is not None:
                (va, ka), (vb, kb) = mine[(sku, node, w)], theirs.get((sku, node, w), ("", ""))
                if "closed" in (ka, kb):
                    continue    # a closed week inside a raised range does not end it (the raise is paid there too)
                a, b = num(va), num(vb)
                up = ka == kb and a is not None and b is not None and a > b
                key = (vb, va, ka) if up else None
            if run and (not up or key != run["key"]):
                found.append(run)
                run = None
            if up:
                if run is None:
                    run = {"sku": sku, "factory": node, "first": w, "last": w,
                           "key": key, "cap_from": key[0], "cap_to": key[1], "kind": key[2]}
                run["last"] = w
        for r in found:
            inside = [w for w in wk if r["first"] <= w <= r["last"]]   # closed weeks inside included
            r["span"] = len(inside)
            r["in_report"] = sum(1 for w in inside if rs and rs <= w <= re_)
            r["closed_inside"] = [w for w in inside if mine[(sku, node, w)][1] == "closed"]
            r.pop("key")
            r["outside"] = r["span"] - r["in_report"]
            out.append(r)
    return out


def raised_targets(ws: str, cid: str) -> List[tuple]:
    """The (SKU, factory) whose planned output the case raised: compared with its parent, then with the parent's
    parent, and so on, until a raise is found (a case whose parent already had the same raise, e.g. a demand
    variant of a raised case, finds it further up). [] when no ancestor is lower."""
    seen, a = {cid}, C.read_case(ws, cid).get("parent")
    while a and a not in seen:
        found = sorted({(r["sku"], r["factory"]) for r in raised_ranges(ws, cid, against=a)})
        if found:
            return found
        seen.add(a)
        a = C.read_case(ws, a).get("parent")
    return []


def _at_cap_in(ws: str, cid: str, rng: dict) -> Optional[int]:
    """Weeks the factory actually made exactly its planned output inside the range (from a comparison's
    factory_weekly.csv that contains the case); None when no comparison has been made."""
    import pandas as pd
    cdir = os.path.join(ws, "compare")
    for d in sorted(os.listdir(cdir)) if os.path.isdir(cdir) else []:
        p = os.path.join(cdir, d, "factory_weekly.csv")
        if cid not in d.split("__") or not os.path.exists(p):
            continue
        fw = pd.read_csv(p, dtype={"week": str})
        sel = (fw["case"] == cid) & (fw["product"] == rng["sku"])
        if "factory" in fw.columns:
            sel &= fw["factory"] == rng["factory"]
        g = fw[sel & (fw["week"] >= rng["first"]) & (fw["week"] <= rng["last"])]
        soft = pd.to_numeric(g["shippable_soft"], errors="coerce")
        return int((soft.notna() & (g["production_lots"] == soft)).sum())
    return None


def raise_week_candidates(ws: str, cid: str) -> List[dict]:
    """Candidates for the paid weeks of the raise cost. First (段 4) the week ranges where the planned output was
    raised versus the parent case (kind "raised", with the weeks the factory actually made exactly its planned
    output inside the range, when a comparison exists); then, from every comparison that contains the case, the
    first / last week the factory made exactly its planned output (kind "measured", planned_output_weeks.csv).
    Only candidates -- nothing is written until apply_raise_weeks."""
    import pandas as pd
    out = []
    for r in raised_ranges(ws, cid):
        at = _at_cap_in(ws, cid, r)
        out.append({"kind": "raised", "compare": "", "sku": r["sku"], "factory": r["factory"],
                    "cap": f"{r['cap_from']}→{r['cap_to']}（{KIND_TEXT[r['kind']]}）", "first": r["first"], "last": r["last"],
                    "span": r["span"], "in_report": r["in_report"], "outside": r["outside"],
                    "closed_inside": r.get("closed_inside", []),
                    "at_cap": at, "gaps": None if at is None else r["span"] - len(r.get("closed_inside", [])) - at})
    for d in sorted(os.listdir(os.path.join(ws, "compare"))) if os.path.isdir(os.path.join(ws, "compare")) else []:
        if cid not in d.split("__"):
            continue
        p = os.path.join(ws, "compare", d, "planned_output_weeks.csv")
        if not os.path.exists(p):
            continue
        t = pd.read_csv(p, dtype=str, keep_default_na=False)
        if "row" in t.columns:
            t = t[t["row"] != "値ごと"]
        for r in t[t["case"] == cid].itertuples():
            # a plan whose output differs by week mixes the values in its whole-case row (段 4 F4): not offered
            if r.first_week_at_cap and "," not in str(r.shippable_soft_values):
                out.append({"kind": "measured", "compare": d, "sku": r.product, "factory": r.factory, "cap": r.shippable_soft_values,
                            "first": r.first_week_at_cap, "last": r.last_week_at_cap, "span": int(r.span_weeks),
                            "in_report": int(r.span_weeks_in_report), "outside": int(r.span_weeks_outside_report),
                            "gaps": int(r.weeks_below_cap_inside_span or 0)})
    seen, uniq = set(), []
    for c in out:
        k = (c["sku"], c["first"], c["last"])
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def apply_raise_weeks(ws: str, cid: str, candidate: dict, entity: str, currency: str,
                      cost_item: str = RAISE_ITEM, display_name: str = RAISE_NAME) -> Result:
    """Put the candidate's weeks on the raise-cost row (count_outside_report = 1). A weekly amount already on the
    row is kept; a new row has none (未設定)."""
    from wom.cockpit import compare_view_model as V
    rows = [{"cost_item": f["cost_item"], "display_name": f["display_name"], "entity": f["entity"],
             "paid_start_week": f["paid_start_week"], "paid_end_week": f["paid_end_week"],
             "weekly_amount": f["weekly_amount_raw"], "currency": f["currency"],
             "count_outside_report": f["count_outside_report"], "note": f["note"]}
            for f in V.case_inputs(ws, cid)["fixed_cost"]]
    if candidate.get("kind") == "raised":
        note = (f"有償の週は {candidate['sku']} の計画の生産量を親の案より上げた週（{candidate['cap']}）")
    else:
        note = (f"有償の週は {candidate['sku']} の計画の生産量ちょうど作った最初の週〜最後の週（助走を含む、"
                f"比較 {candidate['compare']} の実測）")
    hit = [r for r in rows if r["cost_item"] == cost_item]
    if hit:
        hit[0].update({"paid_start_week": candidate["first"], "paid_end_week": candidate["last"],
                       "count_outside_report": True, "note": note,
                       "display_name": hit[0]["display_name"] or display_name})
    else:
        rows.append({"cost_item": cost_item, "display_name": display_name, "entity": entity,
                     "paid_start_week": candidate["first"], "paid_end_week": candidate["last"], "weekly_amount": "",
                     "currency": currency, "count_outside_report": True, "note": note})
    r = set_fixed_cost(ws, cid, rows)
    if r.ok:
        what = "上げた週" if candidate.get("kind") == "raised" else "助走を含む"
        r.message = (f"{cid}：{display_name}の有償の週を {candidate['first']}〜{candidate['last']}"
                     f"（{candidate['span']} 週、{what}）にした。比較は並べ直す")
    return r


# ── 施策の記録の案：施策の値を変える（需要計画 段 D3） ─────────────────────────────
# 入力欄の意味と単位。mode: edit（入力できる）／linked（ほかの欄から連動して決まる）／fixed（変えない）／unused（使わない）。
# 検証と需要の計算は道具 B（cases.set_measure_values が呼ぶ）に任せる。ここは欄の出し分けと、連動する行の組み立てだけ。
MEASURE_FIELDS = {
    "channel_launch": [("start_week", "開店週", "週", "edit"), ("end_week", "終了週", "", "unused"),
                       ("param_1", "定常需要", "lot／週", "edit"), ("param_2", "—", "", "unused")],
    "launch_ramp": [("start_week", "開始週", "週", "linked"), ("end_week", "終了週", "", "unused"),
                    ("param_1", "立ち上がり期間", "週", "edit"), ("param_2", "立ち上がりの割合", "割合", "edit")],
    "steady_level": [("start_week", "開始週", "週", "edit"), ("end_week", "終了週", "", "unused"),
                     ("param_1", "定常需要", "lot／週", "edit"), ("param_2", "—", "", "unused")],
    "channel_shift": [("start_week", "開始週", "", "unused"), ("end_week", "終了週", "", "unused"),
                      ("param_1", "移動率", "割合", "edit"), ("param_2", "移り元", "販路名", "fixed")],
    "promo_uplift": [("start_week", "開始週", "週", "edit"), ("end_week", "終了週", "週", "edit"),
                     ("param_1", "販促倍率", "倍", "edit"), ("param_2", "—", "", "unused")],
    "promo_rebound": [("start_week", "開始週", "週", "linked"), ("end_week", "終了週", "", "unused"),
                      ("param_1", "反動減の週数", "週", "edit"), ("param_2", "反動減率", "割合", "edit")],
}
LINKED_TEXT = {("launch_ramp", "start_week"): "開店週（channel_launch）と同じ。「開店週…」で一緒に変わる",
               ("promo_rebound", "start_week"): "販促の終了週の翌週。販促の終了週を変えると一緒に変わる"}
MEASURE_ONLY = "この案は施策の記録で需要を作っています。『開店週…』『施策の値…』を使ってください"
NOT_MEASURE = "この案は施策の記録（plan_measure_log.csv）を持っていません。需要は「需要の仮説…」で変える"
PREVIEW_STALE = "確認（需要の差を見る）の後に、入力か案が変わりました。もう一度「需要の差を見る（書かない）」を押してください"
MOVED_ONLY = "総量は同じですが、週別の配置が変わります"
PREVIEW_WEEKS_SHOWN = 12


def _next_week(w: str, n: int = 1) -> str:
    import datetime
    y, k = w.split("-W")
    d = datetime.date.fromisocalendar(int(y), int(k), 1) + datetime.timedelta(weeks=n)
    iy, iw, _ = d.isocalendar()
    return f"{iy}-W{iw:02d}"


def measure_rows(ws: str, cid: str) -> Result:
    """The rows of the case's measure log for the screen: id, version, kind, product, market, and per column the
    label, unit, mode and value. Fails (no rows) when the case has no measure log."""
    try:
        if C.demand_source(ws, cid) != C.SRC_MEASURE_LOG:
            return Result(False, NOT_MEASURE)
        _f, rows, _p = C.read_measure_log(ws, cid)
    except C.CaseError as e:
        return Result(False, str(e))
    out = []
    for r in rows:
        kind = (r.get("measure_kind") or "").strip()
        fields = [{"col": c, "label": lab, "unit": u, "mode": m, "value": (r.get(c) or "").strip(),
                   "note": LINKED_TEXT.get((kind, c), "")} for c, lab, u, m in MEASURE_FIELDS.get(kind, [])]
        out.append({"measure_id": (r.get("measure_id") or "").strip(), "version": (r.get("version") or "").strip(),
                    "kind": kind, "sku_id": (r.get("sku_id") or "").strip(), "region": (r.get("region") or "").strip(),
                    "fields": fields})
    return Result(True, "", {"rows": out})


def launch_targets(ws: str, cid: str) -> Result:
    """The open-week targets (product x market of each channel_launch) with their rows (channel_launch and the
    launch_ramp of the same product x market)."""
    m = measure_rows(ws, cid)
    if not m.ok:
        return m
    rows = m.data["rows"]
    out = []
    for r in rows:
        if r["kind"] != "channel_launch":
            continue
        ramps = [x for x in rows if x["kind"] == "launch_ramp" and (x["sku_id"], x["region"]) == (r["sku_id"], r["region"])]
        out.append({"sku_id": r["sku_id"], "region": r["region"], "week": r["fields"][0]["value"],
                    "version": r["version"], "rows": [r["measure_id"]] + [x["measure_id"] for x in ramps]})
    return Result(True, "", {"targets": out})


def launch_week_changes(ws: str, cid: str, targets: List[tuple], week: str) -> Result:
    """The change of the open week of several products x markets: channel_launch and launch_ramp start_week of
    each target, in one change (one version)."""
    week = (week or "").strip()
    if not targets:
        return _fail("対象が選ばれていない", "② 開店週", "製品 × 販路を 1 つ以上選ぶ")
    if not _week_ok(week):
        return _fail(f"開店週 {week!r} は週のラベルではない", "② 開店週", "2027-W27 の形で入れる")
    lt = launch_targets(ws, cid)
    if not lt.ok:
        return lt
    by_key = {(t["sku_id"], t["region"]): t for t in lt.data["targets"]}
    changes = {}
    for k in targets:
        t = by_key.get(tuple(k))
        if t is None:
            return _fail(f"{k[0]}:{k[1]} に開店（channel_launch）の行が無い", f"案 {cid} の施策の記録",
                         f"今ある対象 {sorted(by_key)} から選ぶ")
        for mid in t["rows"]:
            changes[mid] = {"start_week": week}
    return Result(True, "", {"changes": changes})


def value_changes(ws: str, cid: str, measure_id: str, values: dict) -> Result:
    """The change of one measure row's values (only the editable columns), with the rows that must change with
    it: channel_launch start_week -> the launch_ramp of the same product x market; promo_uplift end_week -> its
    promo_rebound start_week (the week after the end)."""
    m = measure_rows(ws, cid)
    if not m.ok:
        return m
    rows = {r["measure_id"]: r for r in m.data["rows"]}
    r = rows.get((measure_id or "").strip())
    if r is None:
        return _fail(f"施策 {measure_id!r} が無い", f"案 {cid} の施策の記録", f"今ある施策 {sorted(rows)} から選ぶ")
    spec = {f["col"]: f for f in r["fields"]}
    own = {}
    for col, v in (values or {}).items():
        f = spec.get(col)
        v = "" if v is None else str(v).strip()
        if f is None or f["mode"] != "edit":
            if f is not None and v == f["value"]:
                continue
            why = f["note"] if f and f["mode"] == "linked" else "この施策では使わない・変えない欄"
            return _fail(f"{measure_id} の {f['label'] if f else col} は入力できない", f"② 施策の値 {measure_id}", why)
        if v != f["value"]:
            if col in ("start_week", "end_week") and not _week_ok(v):
                return _fail(f"{f['label']} {v!r} は週のラベルではない", f"② 施策の値 {measure_id}", "2027-W30 の形で入れる")
            own[col] = v
    changes = {r["measure_id"]: own} if own else {}
    linked = []
    if r["kind"] == "channel_launch" and "start_week" in own:
        for x in rows.values():
            if x["kind"] == "launch_ramp" and (x["sku_id"], x["region"]) == (r["sku_id"], r["region"]):
                changes[x["measure_id"]] = {"start_week": own["start_week"]}
                linked.append(x["measure_id"])
    if r["kind"] == "promo_uplift" and "end_week" in own:
        old_next = _next_week(spec["end_week"]["value"]) if _week_ok(spec["end_week"]["value"]) else ""
        for x in rows.values():
            if x["kind"] == "promo_rebound" and (x["sku_id"], x["region"]) == (r["sku_id"], r["region"]) \
                    and x["fields"][0]["value"] == old_next:
                changes[x["measure_id"]] = {"start_week": _next_week(own["end_week"])}
                linked.append(x["measure_id"])
    return Result(True, "", {"changes": changes, "linked": linked})


def _file_sha(p: str) -> str:
    import hashlib
    return hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else ""


def _method_shas(mdir: str) -> dict:
    """段 U2 (R3): the method inputs and planning_config.csv (cpu_size) in the D3・D4 tokens. Only the files that
    exist (a case without either keeps the token's body of 段 D3〜D5)."""
    out = {}
    for key, f in (("method_inputs", C.METHOD_INPUTS), ("planning_config", "planning_config.csv")):
        if os.path.exists(os.path.join(mdir, C.METHOD_INPUTS)):
            out[key] = _file_sha(os.path.join(mdir, f))
    return out


def _token(ws: str, cid: str, changes: dict) -> str:
    """The preview is valid for this case, these changes, and the files as they were (log, demand and -- 段 D5 --
    the cost premises)."""
    import hashlib
    import json
    mdir = os.path.join(C.case_dir(ws, cid), "model")
    body = json.dumps({"case": cid, "changes": {k: dict(sorted(v.items())) for k, v in sorted(changes.items())},
                       "log": _file_sha(os.path.join(mdir, C.MEASURE_LOG)),
                       "demand": _file_sha(os.path.join(mdir, "demand_forecast.csv")),
                       "fixed_cost": _file_sha(C._fixed_cost_path(ws, cid)), **_method_shas(mdir)},
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _read_demand(p: str) -> dict:
    import csv
    with open(p, encoding="utf-8-sig", newline="") as f:
        return {(r["sku_id"], r["region"], r["week"]): int(r["quantity"]) for r in csv.DictReader(f)}


def _demand_diff(before: dict, after: dict) -> dict:
    keys = sorted(set(before) | set(after), key=lambda k: (k[2], k[0], k[1]))
    rows = [{"sku_id": s, "region": g, "week": w, "before": before.get((s, g, w), 0), "after": after.get((s, g, w), 0)}
            for s, g, w in keys if before.get((s, g, w), 0) != after.get((s, g, w), 0)]
    for r in rows:
        r["diff"] = r["after"] - r["before"]
    by_key = {}
    for (s, g, _w), q in before.items():
        by_key.setdefault((s, g), [0, 0])[0] += q
    for (s, g, _w), q in after.items():
        by_key.setdefault((s, g), [0, 0])[1] += q
    changed = sorted({(r["sku_id"], r["region"]) for r in rows})
    keys_out = [{"sku_id": s, "region": g, "before": by_key[(s, g)][0], "after": by_key[(s, g)][1],
                 "diff": by_key[(s, g)][1] - by_key[(s, g)][0],
                 "weeks": sum(1 for r in rows if (r["sku_id"], r["region"]) == (s, g))} for s, g in changed]
    weeks = {}
    for r in rows:
        weeks[r["week"]] = weeks.get(r["week"], 0) + r["diff"]
    tb, ta = sum(before.values()), sum(after.values())
    return {"total_before": tb, "total_after": ta, "total_diff": ta - tb, "keys": keys_out,
            "weeks": [{"week": w, "diff": d} for w, d in sorted(weeks.items())], "rows": rows,
            "moved_only": bool(rows) and ta == tb}


def _copy_case_to(ws: str, cid: str, tmp: str) -> None:
    """The case (case.json, model/ and -- 段 D5 -- inputs/, where the cost premises are) into a temporary workspace."""
    import shutil
    src = C.case_dir(ws, cid)
    shutil.copy2(os.path.join(ws, C.WORKSPACE_FILE), os.path.join(tmp, C.WORKSPACE_FILE))
    os.makedirs(os.path.join(tmp, cid))
    shutil.copy2(os.path.join(src, C.CASE_FILE), os.path.join(tmp, cid, C.CASE_FILE))
    shutil.copytree(os.path.join(src, "model"), os.path.join(tmp, cid, "model"))
    if os.path.isdir(os.path.join(src, "inputs")):
        shutil.copytree(os.path.join(src, "inputs"), os.path.join(tmp, cid, "inputs"))


def preview_measure_change(ws: str, cid: str, changes: dict, linked: Optional[List[str]] = None) -> Result:
    """The demand difference of a change of measure values, without writing anything to the case: the same change
    goes through cases.set_measure_values (the same checks, the same tool B, the same version rule) on a copy of
    the case in a temporary folder; the copy's demand is compared with the case's demand."""
    import shutil
    import tempfile
    g = _guard(ws, cid)
    if g:
        return g
    if not changes:
        return _fail("変える値がありません", "② 施策の値", "値を変えてから確かめる")
    try:
        src = C.case_dir(ws, cid)
    except C.CaseError as e:
        return Result(False, str(e))
    tmp = tempfile.mkdtemp(prefix="wom_preview_")
    try:
        _copy_case_to(ws, cid, tmp)
        try:
            res = C.set_measure_values(tmp, cid, changes)
        except C.CaseError as e:
            msg = str(e).replace(os.path.join(tmp, cid), C.case_dir(ws, cid)).replace(
                os.path.join(tmp, cid).replace("\\", "/"), C.case_dir(ws, cid))
            return Result(False, f"{msg}（確かめただけ。保存していない）")
        before = _read_demand(os.path.join(src, "model", "demand_forecast.csv"))
        after = _read_demand(os.path.join(tmp, cid, "model", "demand_forecast.csv"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    dd = _demand_diff(before, after)
    rows = [{"measure_id": mid, "column": col, "before": a, "after": b, "linked": mid in (linked or [])}
            for mid, d in res["changes"].items() for col, (a, b) in d.items()]
    pv = {**dd, "changes": rows, "version": res["version"], "from_versions": res["from_versions"],
          "cost": res.get("cost") or []}
    text = _preview_text(pv)
    if pv["cost"]:
        text += "\n" + "\n".join(cost_change_lines(ws, cid, pv["cost"]))
    return Result(True, text, {"preview": pv, "token": _token(ws, cid, changes)})


def _preview_text(pv: dict) -> str:
    L = [f"需要の差 {pv['total_diff']:+,} lot（全体 {pv['total_before']:,} → {pv['total_after']:,}）"]
    if pv["moved_only"]:
        L.append(MOVED_ONLY)
    if pv["keys"]:
        L.append("製品 × 販路：" + "、".join(f"{k['sku_id']}:{k['region']} {k['diff']:+,}（{k['weeks']} 週）"
                                          + ("（総量は同じ・週別の配置が変わる）" if k["diff"] == 0 else "")
                                          for k in pv["keys"]))
    if pv["weeks"]:
        wk = pv["weeks"]
        shown = "、".join(f"{w['week']} {w['diff']:+,}" for w in wk[:PREVIEW_WEEKS_SHOWN])
        more = f" ほか {len(wk) - PREVIEW_WEEKS_SHOWN} 週" if len(wk) > PREVIEW_WEEKS_SHOWN else ""
        L.append(f"差が出る週：{len(wk)} 週（{wk[0]['week']}〜{wk[-1]['week']}）。週ごとの差（全体）：{shown}{more}")
    elif not pv["rows"]:
        L.append("需要は変わらない（週別の需要が今と同じ）")
    lk = [c for c in pv["changes"] if c["linked"]]
    if lk:
        L.append("連動して変わる行：" + "、".join(f"{c['measure_id']} の {c['column']} {c['before'] or '（空）'} → "
                                             f"{c['after']}" for c in lk))
    L.append("版：" + "、".join(f"{m} {v} → {pv['version']}" for m, v in sorted(pv["from_versions"].items()))
             + "（保存したときだけ上がる）")
    return "\n".join(L)


def save_measure_change(ws: str, cid: str, changes: dict, token: Optional[str]) -> Result:
    """Save the change (cases.set_measure_values: the same checks; on a stop every file is put back and the
    version does not change). Needs the token of a preview of the same change on the same files."""
    g = _guard(ws, cid)
    if g:
        return g
    if not changes:
        return _fail("変える値がありません", "② 施策の値", "値を変える")
    try:
        if not token or token != _token(ws, cid, changes):
            return Result(False, PREVIEW_STALE)
    except C.CaseError as e:
        return Result(False, str(e))
    r = _call(C.set_measure_values, ws, cid, changes, ok_message="")
    if r.ok:
        res = r.data["result"]
        what = "、".join(f"{m} の {c} {a or '（空）'} → {b}" for m, d in res["changes"].items() for c, (a, b) in d.items())
        r.message = f"{cid}：施策の値を変えた（{what}。版 {res['version']}）。需要を作り直した。実行し直す"
        if res.get("cost"):
            r.message += "。結ばれた費用の行も変えた（" + "、".join(
                f"{c['before']['cost_item']} → {c['after']['cost_item']}" for c in res["cost"]) + "）"
    return r


# ── 施策の記録の案：販促を加える・この案では実施しない（需要計画 段 D4） ─────────────────
# 行の追加・削除は cases.add_measure_rows／remove_measure_rows。検証と需要の計算は道具 B。ここは、経営上の 1 件
# （販促と、必要なら反動減）を記録の行に組み立てることと、書かない確認・保存の印だけ。
PROMO_NOTE_DEFAULT = "画面から加えた仮定"
PROMO_EVIDENCE = "assumption"
PROMO_ONLY = "この段で外せるのは、販促（promo_uplift）と、その反動減（promo_rebound）だけです。開店・立ち上がり・" \
             "定常量・販路の移動は、この段では扱いません"
REBOUND_SELECT_PROMO = "反動減だけは外せません。対応する販促を選ぶと、反動減も一緒に外れます"
REMOVE_KEEP_ORIGINAL = "この案から販促を外します。元の案を残したい場合は、先に『複製…』で複製した案で行ってください"
PROMO_FIELDS = [("start_week", "開始週", "週"), ("end_week", "終了週", "週"), ("ratio", "販促倍率", "倍"),
                ("rebound_weeks", "反動減の週数", "週"), ("rebound_rate", "反動減率", "割合"),
                ("rebound_start", "反動減の開始週", "週（自動：販促の終了週の翌週）"), ("note", "根拠の文", "任意")]
_PR_RE = re.compile(r"^[PR](\d+)$")


def promo_targets(ws: str, cid: str) -> Result:
    """The products x markets a promotion can be added to: those of the case's log that have a launch or a steady
    level (no new product or market in this step)."""
    m = measure_rows(ws, cid)
    if not m.ok:
        return m
    keys = []
    for r in m.data["rows"]:
        k = (r["sku_id"], r["region"])
        if r["kind"] in ("channel_launch", "steady_level") and k not in keys:
            keys.append(k)
    return Result(True, "", {"targets": keys})


def next_promo_number(ws: str, cid: str) -> Result:
    """P<nn> and R<nn> of the next number: one more than the largest number of the log's P*/R* rows."""
    m = measure_rows(ws, cid)
    if not m.ok:
        return m
    ids = {r["measure_id"] for r in m.data["rows"]}
    nums = [int(x.group(1)) for x in (_PR_RE.match(i) for i in ids) if x]
    n = max(nums) + 1 if nums else 1
    p, r = f"P{n:02d}", f"R{n:02d}"
    used = sorted({p, r} & ids)
    if used:
        return _fail(f"施策の番号 {used} は、もう使われている", f"案 {cid} の施策の記録", "記録の番号を確かめる")
    return Result(True, "", {"promo_id": p, "rebound_id": r})


def promo_add_rows(ws: str, cid: str, sku: str, region: str, values: dict, rebound: bool) -> Result:
    """The rows of one promotion (and its rebound when `rebound`): promo_uplift start..end x ratio; promo_rebound from
    the week after the end, for rebound_weeks weeks at rebound_rate. Version v1, evidence assumption. The values are
    checked by tool B when the rows are tried (preview) or saved."""
    v = {k: ("" if x is None else str(x).strip()) for k, x in (values or {}).items()}
    where = "② 販促を加える"
    t = promo_targets(ws, cid)
    if not t.ok:
        return t
    if (sku, region) not in t.data["targets"]:
        return _fail(f"{sku}:{region} は、この案の記録に無い製品 × 販路", where,
                     f"今ある組 {[f'{a}:{b}' for a, b in t.data['targets']]} から選ぶ")
    for col, lab in (("start_week", "開始週"), ("end_week", "終了週")):
        if not _week_ok(v.get(col, "")):
            return _fail(f"{lab} {v.get(col, '')!r} は週のラベルではない", where, "2027-W30 の形で入れる")
    for col, lab, ok in (("ratio", "販促倍率", True), ("rebound_weeks", "反動減の週数", rebound),
                         ("rebound_rate", "反動減率", rebound)):
        if ok and not v.get(col, ""):
            return _fail(f"{lab}が空", where, "値を入れる")
    nx = next_promo_number(ws, cid)
    if not nx.ok:
        return nx
    note = v.get("note", "") or PROMO_NOTE_DEFAULT
    base = {"version": "v1", "p_type": "promotion", "sku_id": sku, "region": region, "evidence_class": PROMO_EVIDENCE,
            "basis_note": note}
    rows = [{**base, "measure_id": nx.data["promo_id"], "measure_kind": "promo_uplift", "start_week": v["start_week"],
             "end_week": v["end_week"], "param_1": v["ratio"], "param_2": ""}]
    if rebound:
        rows.append({**base, "measure_id": nx.data["rebound_id"], "measure_kind": "promo_rebound",
                     "start_week": _next_week(v["end_week"]), "end_week": "", "param_1": v["rebound_weeks"],
                     "param_2": v["rebound_rate"]})
    return Result(True, "", {"rows": rows})


def promo_list(ws: str, cid: str) -> Result:
    """The promotions of the case's log (promo_uplift) with the rebound tied to each (same product x market,
    starting the week after the promotion's end: tool B's rule)."""
    m = measure_rows(ws, cid)
    if not m.ok:
        return m
    rows = m.data["rows"]
    val = lambda r, c: next((f["value"] for f in r["fields"] if f["col"] == c), "")
    out = []
    for r in rows:
        if r["kind"] != "promo_uplift":
            continue
        end = val(r, "end_week")
        nx = _next_week(end) if _week_ok(end) else ""
        rb = [x for x in rows if x["kind"] == "promo_rebound" and (x["sku_id"], x["region"]) == (r["sku_id"], r["region"])
              and val(x, "start_week") == nx]
        out.append({"measure_id": r["measure_id"], "sku_id": r["sku_id"], "region": r["region"],
                    "start_week": val(r, "start_week"), "end_week": end, "ratio": val(r, "param_1"),
                    "rebounds": [x["measure_id"] for x in rb],
                    "rebound_text": "、".join(f"{x['measure_id']}（{val(x, 'param_1')} 週・{val(x, 'param_2')}）"
                                             for x in rb) or "なし"})
    return Result(True, "", {"promos": out})


def promo_remove_ids(ws: str, cid: str, measure_id: str) -> Result:
    """The rows that go out with one promotion: the promo_uplift and its rebound(s). Only promotions (a rebound alone
    or another kind is refused with the reason)."""
    m = measure_rows(ws, cid)
    if not m.ok:
        return m
    kinds = {r["measure_id"]: r["kind"] for r in m.data["rows"]}
    mid = (measure_id or "").strip()
    if mid not in kinds:
        return _fail(f"施策 {mid!r} が無い", f"案 {cid} の施策の記録", f"今ある施策 {sorted(kinds)} から選ぶ")
    if kinds[mid] == "promo_rebound":
        return Result(False, REBOUND_SELECT_PROMO)
    if kinds[mid] != "promo_uplift":
        return Result(False, PROMO_ONLY)
    p = next(x for x in promo_list(ws, cid).data["promos"] if x["measure_id"] == mid)
    return Result(True, "", {"ids": [mid] + p["rebounds"]})


def remove_warning(ws: str, cid: str, base: Optional[str] = None, alt: Optional[str] = None) -> str:
    """REMOVE_KEEP_ORIGINAL when the case is run (済み) and is a base or an alternative of a comparison (on the screen
    or in the workspace's compare folder); else ''."""
    try:
        st = C.status(ws, cid)["state"]
    except C.CaseError:
        return ""
    if st != C.ST_DONE:
        return ""
    used = cid in (base, alt)
    cdir = os.path.join(ws, "compare")
    if not used and os.path.isdir(cdir):
        used = any(cid in n.split("__") for n in os.listdir(cdir))
    return REMOVE_KEEP_ORIGINAL if used else ""


def _row_line(fields: List[str], r: dict) -> str:
    return ",".join(r.get(c, "") for c in fields)


def _token_op(ws: str, cid: str, op: dict) -> str:
    import hashlib
    import json
    mdir = os.path.join(C.case_dir(ws, cid), "model")
    body = json.dumps({"case": cid, "op": op, "log": _file_sha(os.path.join(mdir, C.MEASURE_LOG)),
                       "demand": _file_sha(os.path.join(mdir, "demand_forecast.csv")),
                       "fixed_cost": _file_sha(C._fixed_cost_path(ws, cid)), **_method_shas(mdir)},
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _op_call(ws: str, cid: str, op: dict):
    if "add" in op:
        return C.add_measure_rows(ws, cid, op["add"], cost=op.get("cost"))
    return C.remove_measure_rows(ws, cid, op["remove"])


def preview_measure_rows(ws: str, cid: str, op: dict) -> Result:
    """段 D4: the demand difference of adding rows ({"add": [rows]}) or taking rows out ({"remove": [ids]}), without
    writing anything to the case: the same cases function (the same checks, the same tool B) runs on a copy of the
    case in a temporary folder."""
    import shutil
    import tempfile
    g = _guard(ws, cid)
    if g:
        return g
    if not (op.get("add") or op.get("remove")):
        return _fail("加える・外す行がありません", "② 販促", "行を選ぶ・入れる")
    try:
        src = C.case_dir(ws, cid)
        fields, rows, _p = C.read_measure_log(ws, cid)
    except C.CaseError as e:
        return Result(False, str(e))
    tmp = tempfile.mkdtemp(prefix="wom_preview_")
    try:
        _copy_case_to(ws, cid, tmp)
        try:
            res = _op_call(tmp, cid, op)
        except C.CaseError as e:
            msg = str(e).replace(os.path.join(tmp, cid), C.case_dir(ws, cid)).replace(
                os.path.join(tmp, cid).replace("\\", "/"), C.case_dir(ws, cid))
            return Result(False, f"{msg}（確かめただけ。保存していない）")
        before = _read_demand(os.path.join(src, "model", "demand_forecast.csv"))
        after = _read_demand(os.path.join(tmp, cid, "model", "demand_forecast.csv"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    dd = _demand_diff(before, after)
    kind = "add" if "add" in op else "remove"
    lines = [_row_line(fields, r) for r in res["added" if kind == "add" else "removed"]]
    pv = {**dd, "kind": kind, "fields": fields, "lines": lines, "cost_rows": res.get("cost_rows") or [],
          "cost_mode": (op.get("cost") or {}).get("mode", "none") if kind == "add" else None}
    text = _preview_rows_text(pv)
    if kind == "add" and "cost" in op:
        text += "\n" + "\n".join(cost_add_lines(ws, cid, pv["cost_rows"]))
    elif kind == "remove" and pv["cost_rows"]:
        text += "\n" + "\n".join(cost_remove_lines(ws, cid, pv["cost_rows"]))
    return Result(True, text, {"preview": pv, "token": _token_op(ws, cid, op)})


def _preview_rows_text(pv: dict) -> str:
    L = [f"需要の差 {pv['total_diff']:+,} lot（全体 {pv['total_before']:,} → {pv['total_after']:,}）"]
    if pv["moved_only"]:
        L.append(MOVED_ONLY)
    if pv["keys"]:
        L.append("製品 × 販路：" + "、".join(f"{k['sku_id']}:{k['region']} {k['diff']:+,}（{k['weeks']} 週）"
                                          + ("（総量は同じ・週別の配置が変わる）" if k["diff"] == 0 else "")
                                          for k in pv["keys"]))
    if pv["weeks"]:
        wk = pv["weeks"]
        shown = "、".join(f"{w['week']} {w['diff']:+,}" for w in wk[:PREVIEW_WEEKS_SHOWN])
        more = f" ほか {len(wk) - PREVIEW_WEEKS_SHOWN} 週" if len(wk) > PREVIEW_WEEKS_SHOWN else ""
        L.append(f"差が出る週：{len(wk)} 週（{wk[0]['week']}〜{wk[-1]['week']}）。週ごとの差（全体）：{shown}{more}")
    elif not pv["rows"]:
        L.append("需要は変わらない（週別の需要が今と同じ）")
    L.append(("加わる行" if pv["kind"] == "add" else "外れる行") + f"（{len(pv['lines'])} 行）：")
    L.append("  列：" + ",".join(pv["fields"]))
    L.extend("  " + x for x in pv["lines"])
    return "\n".join(L)


# ── 販促の追加費用（需要計画 段 D5） ────────────────────────────────────────────────────
# 費用の行の作り方・検査は cases（promo_cost_row・check_promo_cost_rows）。ここは、入力の 3 つの選び方と、書かない確認の
# 文（この案の費用の前提の変更前 → 変更後。2 案の比較の差ではない。控除後の利益は出さない）だけ。
PROMO_COST_CHOICES = [("none", "評価しない（費用の行を作らない）"), ("zero", "0 円と確定"), ("amount", "週額と通貨を入れる")]
PROMO_COST_DEFINITION = ("追加費用：既存の P0 の費用に含まれず、この販促で追加に発生する費用（実施しなければ発生しない予定"
                         "の支出）。有償の週は販促の期間と同じ。円以外は、販促の週の為替で一度だけ円に換算する")
COST_NONE_TEXT = "追加費用：評価しない（費用の行を作らない。比較ではこの販促が「追加費用評価前」と出て、採算の判断は保留）"
AFTER_COST_LATER = "控除後の利益差：保存・実行・比較後に算定"
COST_SCOPE = "（この案の費用の前提の変更前 → 変更後。2 案の比較の差ではない）"
COST_FIELDS = ["cost_item", "entity", "paid_start_week", "paid_end_week", "weekly_amount", "currency", "note",
               "count_outside_report"]


def _yen(v) -> str:
    d = Decimal(str(v))
    return f"{int(d):,}" if d == d.to_integral_value() else f"{d:,}"


def _paid(ws: str, row: Optional[dict]) -> dict:
    """Paid weeks, the weeks inside the report period, and the amount (None when the weekly amount is blank)."""
    if not row:
        return {"weeks": 0, "inside": 0, "text": "なし", "amount": Decimal(0), "weekly": None}
    wk = C._week_list(row["paid_start_week"], row["paid_end_week"])
    rp = (C.open_workspace(ws).get("report_period") or {})
    inside = [w for w in wk if rp.get("start", w) <= w <= rp.get("end", w)]
    wa = (row.get("weekly_amount") or "").strip()
    amt = Decimal(wa) * len(wk) if wa != "" else None
    return {"weeks": len(wk), "inside": len(inside), "text": f"{row['paid_start_week']}〜{row['paid_end_week']}",
            "amount": amt, "weekly": wa or None}


def _amount_text(p: dict) -> str:
    if p["weeks"] and p["amount"] is None:
        return "未設定（週額が空欄）"
    return f"{_yen(p['amount'])} 円" + (f"（{_yen(p['weekly'])} 円／週 × {p['weeks']} 週）" if p["weeks"] else "")


def _paid_line(ws: str, before: Optional[dict], after: Optional[dict]) -> str:
    a, b = _paid(ws, before), _paid(ws, after)
    out = (f"有償の週：{a['weeks']} 週" + (f"（{a['text']}）" if a["weeks"] else "") + f" → {b['weeks']} 週"
           + (f"（{b['text']}）" if b["weeks"] else "") + f"。費用額（支出、正の値）：{_amount_text(a)} → {_amount_text(b)}")
    if a["amount"] is not None and b["amount"] is not None and b["amount"] != a["amount"]:
        out += f"。利益への寄与 {'−' if b['amount'] > a['amount'] else '+'}{_yen(abs(b['amount'] - a['amount']))} 円"
    for p, when in ((b, "変更後"), (a, "変更前")):
        if p["weeks"] and p["inside"] < p["weeks"]:
            out += f"。{when}の有償の週のうち {p['weeks'] - p['inside']} 週は報告期間の外（比較では引かない）"
            break
    return out


def cost_add_lines(ws: str, cid: str, cost_rows: List[dict]) -> List[str]:
    if not cost_rows:
        return [COST_NONE_TEXT]
    c = cost_rows[0]
    return [f"追加費用{COST_SCOPE}：", f"加わる費用の行（1 行）：", "  列：" + ",".join(COST_FIELDS),
            "  " + _row_line(COST_FIELDS, c), _paid_line(ws, None, c), AFTER_COST_LATER]


def cost_remove_lines(ws: str, cid: str, cost_rows: List[dict]) -> List[str]:
    out = [f"結ばれた追加費用{COST_SCOPE}：", f"外れる費用の行（{len(cost_rows)} 行。販促に結ばれた行だけ。手で書いた行・"
           "変換の行は外さない）：", "  列：" + ",".join(COST_FIELDS)]
    out += ["  " + _row_line(COST_FIELDS, c) for c in cost_rows]
    out += [_paid_line(ws, c, None) for c in cost_rows] + [AFTER_COST_LATER]
    return out


def cost_change_lines(ws: str, cid: str, changes: List[dict]) -> List[str]:
    out = [f"結ばれた追加費用の行{COST_SCOPE}：", "  列：" + ",".join(COST_FIELDS)]
    for c in changes:
        out += ["  前：" + _row_line(COST_FIELDS, c["before"]), "  後：" + _row_line(COST_FIELDS, c["after"]),
                _paid_line(ws, c["before"], c["after"]) + "（週額は円のまま。換算し直さない）"]
    return out + [AFTER_COST_LATER]


def promo_cost_spec(mode: str, weekly_amount: str = "", currency: str = "") -> Result:
    """The cost input of 「販促を加える…」 as the cases function takes it."""
    if mode not in dict(PROMO_COST_CHOICES):
        return _fail(f"追加費用の選び方 {mode!r} が無い", "② 販促を加える", "評価しない・0 円と確定・週額と通貨 から選ぶ")
    if mode == "amount":
        return Result(True, "", {"cost": {"mode": "amount", "weekly_amount": (weekly_amount or "").strip(),
                                          "currency": (currency or "").strip().upper()}})
    return Result(True, "", {"cost": {"mode": mode}})


def save_measure_rows(ws: str, cid: str, op: dict, token: Optional[str]) -> Result:
    """Save the addition or the removal (cases.add_measure_rows／remove_measure_rows: the same checks; on a stop every
    file is put back). Needs the token of a preview of the same operation on the same files."""
    g = _guard(ws, cid)
    if g:
        return g
    if not (op.get("add") or op.get("remove")):
        return _fail("加える・外す行がありません", "② 販促", "行を選ぶ・入れる")
    try:
        if not token or token != _token_op(ws, cid, op):
            return Result(False, PREVIEW_STALE)
    except C.CaseError as e:
        return Result(False, str(e))
    r = _call(_op_call, ws, cid, op, ok_message="")
    if r.ok:
        res = r.data["result"]
        if "add" in op:
            ids = "・".join(x["measure_id"] for x in res["added"])
            r.message = f"{cid}：販促を加えた（{ids}、版 v1）。需要を作り直した（総 {res['total_lots']:,} lot）。実行し直す"
            if res.get("cost_rows"):
                c = res["cost_rows"][0]
                r.message += f"。追加費用の行 {c['cost_item']}（{_yen(c['weekly_amount'])} 円／週）を結んだ"
            elif "cost" in op:
                r.message += f"。{COST_NONE_TEXT}"
        else:
            ids = "・".join(x["measure_id"] for x in res["removed"])
            r.message = (f"{cid}：この案では販促を実施しない（{ids} を記録から外した。全文は変更履歴に残る）。"
                         f"需要を作り直した（総 {res['total_lots']:,} lot）。実行し直す")
            if res.get("cost_rows"):
                r.message += "。結ばれた費用の行も外した（" + "、".join(c["cost_item"] for c in res["cost_rows"]) + "）"
    return r


def can_compare(ws: str, base: Optional[str], alt: Optional[str]) -> Result:
    if not (base and alt):
        return _fail("基準 ◎ と相手 ○ が選ばれていない", "① 案の表", "案を選んで「基準にする」「比べる相手にする」を押す")
    for cid in (base, alt):
        st = C.status(ws, cid)
        if st["state"] != C.ST_DONE:
            return _fail(f"案 {cid} は「{st['state']}」", "① 案の表", "その案を実行してから並べる")
    return Result(True, "")


# ── 需要の最初の案（需要計画 段 U1：M01 定常週販型） ────────────────────────────────────────
# 組立・検査・保存は cases（build_m01_case・create_m01_case）。値の検査は道具 B。ここは、画面の表の行を入力に直すこと、
# 書かない確認の文と、保存を許す印（入力・複製元・引き継ぐ入力・期間が確認のときと同じ）だけ。
M01_FIELDS = [("launch_week", "開店週", "週"), ("steady", "定常の週販", "lot／週・小数可"),
              ("ramp_weeks", "立ち上がり週数", "週・任意"), ("ramp_ratio", "立ち上がり係数", "割合・任意"),
              ("steady_nature", "値の性質（定常）", "観測／推計／仮定"),
              ("ramp_nature", "値の性質（立ち上がり）", "観測／推計／仮定"),
              ("evidence_class", "出典の種類", "5 区分"), ("note", "根拠の一言", "M02 は必須")]
# 段 U2：方式（M01／M02）と M02 の入力の列（表の 2 行目）
M02_FIELDS = [("visits_per_week", "来店件数", "件／週"), ("trial_rate", "試用実施率", "0〜1"),
              ("purchase_rate_after_trial", "試用後購入率", "0〜1"), ("units_per_purchase_visit", "1 件当たり個数", "個"),
              ("visits_nature", "性質（来店）", "観測／推計／仮定"), ("trial_nature", "性質（試用）", "観測／推計／仮定"),
              ("purchase_nature", "性質（購入）", "観測／推計／仮定"), ("units_nature", "性質（個数）", "観測／推計／仮定"),
              ("scope", "範囲", "二択・必須")]
M02_NOTE = ("M02（試用経由モデル）：基本数量＝来店件数 ×試用実施率 ×試用後購入率 ×購入来店 1 件当たり個数 ÷ cpu_size（途中で"
            "丸めない）。来店件数は延べ件数。来店件数・率は通常時（立ち上がり・販促の前）の値で入れる：販促の効果をすでに含めた"
            "値に、さらに販促倍率を掛けない。ブランドの倍率を重ねない。M02 の組は定常の週販を空欄にし、根拠の一言（対象店舗・"
            "期間・計測条件）を必ず書く")
M01_STALE = ("確認の後に、入力・複製元・引き継ぐ入力（能力・方針・費用など）・期間のどれかが変わりました。もう一度"
             "「需要を確かめる（書かない）」を押してください")
M01_STEADY_NOTE = ("定常の週販：追加施策の前の、通常時の週販（卸出荷・店舗補充・初期陳列を含めない）。欠品で抑えられた"
                   "実績は、補正の前後を根拠の一言に分けて書く。需要を 0 にする組は 0 と入れる（空欄は未入力）")
M01_ROUND_NOTE = ("定常の週販は小数も入れられる（例：週 103 個、1 lot＝24 個なら 4.2917）。lot への丸めは M01・M02 とも同じ：週ごとに、"
                  "立ち上がり・販促を掛けた後に一度だけ四捨五入（0.5 は切り上げ）")
M01_RAMP_NOTE = ("立ち上がり係数：開店週から「立ち上がり週数」のあいだ、毎週の定常の週販に掛ける割合（少しずつ増えるのではなく、"
                 "期間中ずっと同じ割合）。例：13 週・0.5 なら、13 週とも定常の半分。その次の週から定常の週販になる")
EVIDENCE_NOTE = ("出典の種類（数値の根拠がどこから来たか）：" + "、".join(f"{k}：{v}＝{C.EVIDENCE_NOTES[k]}" for k, v in C.EVIDENCE_LABELS.items())
                 + "。「値の性質」（観測・推計・仮定＝その数値をどう得たか）とは別に選ぶ")
M01_DEMAND_ONLY_NOTE = ("複製元は施策の記録を持ちません（需要 CSV だけ）。この 2 案を並べると、需要と計画は比べられますが、"
                        "施策の比較は対象外になり、その理由が出ます（複製元は施策の記録の案に変えません）")


def m01_evidence_choices() -> List[str]:
    import sys
    if C.REPO not in sys.path:
        sys.path.insert(0, C.REPO)
    from tools.gen_demand_from_measure_log import EVIDENCE
    return list(EVIDENCE)


def m01_form(ws: str, parent: str) -> Result:
    """What the dialog shows for a parent: the targets (display order: product, market; save order: the demand's
    order), the parent's conditions, and the parent check (ok False with the reason when it cannot be a parent)."""
    from wom.cockpit import compare_view_model as V
    try:
        order = C.demand_key_order(ws, parent)
        cond = V.source_conditions(ws, parent)
    except C.CaseError as e:
        return Result(False, str(e))
    data = {"targets": sorted(order), "save_order": order, "conditions": cond["lines"]}
    try:                                     # 段 U2：U1 以降の案なら、その記録から表を初期表示する
        data["initial"] = {k: v for k, v in C.initial_entries(ws, parent).items() if k in order}
    except C.CaseError:
        data["initial"] = {}
    try:
        info = C.m01_parent_check(ws, parent)
    except C.CaseError as e:
        return Result(False, str(e), data)
    data.update(info)
    return Result(True, "", data)


def m01_entries(rows: List[dict]) -> Result:
    """The table's rows (each with sku_id, region and the M01 fields) as {(sku, region): fields}. Stops on a product x
    market given twice."""
    out, dup = {}, []
    for r in rows or []:
        k = ((r.get("sku_id") or "").strip(), (r.get("region") or "").strip())
        if k in out:
            dup.append(f"{k[0]}:{k[1]}")
        out[k] = {c: ("" if r.get(c) is None else str(r.get(c)).strip()) for c in C.M01_ENTRY_COLS}
    if dup:
        return _fail(f"同じ製品 × 販路が 2 回あります {sorted(set(dup))}", "需要の最初の案", "1 組 1 行にする")
    return Result(True, "", {"entries": out})


def _m01_token(ws: str, parent: str, name: str, entries: dict, method: dict, guide: Optional[dict] = None) -> str:
    """The confirmation is valid for these inputs, this parent and the parent's files as they were (model/, inputs/,
    the inputs of case.json) and the workspace's periods."""
    import hashlib
    import json
    pdir = C.case_dir(ws, parent)
    files = {}
    for sub in ("model", "inputs"):
        for root, _ds, fs in os.walk(os.path.join(pdir, sub)):
            for f in fs:
                p = os.path.join(root, f)
                files[os.path.relpath(p, pdir).replace("\\", "/")] = _file_sha(p)
    w = C.open_workspace(ws)
    body = json.dumps({"parent": parent, "name": (name or "").strip(),
                       "entries": {f"{k[0]}:{k[1]}": v for k, v in sorted(entries.items())},
                       "method": {k: str((method or {}).get(k) or "").strip() for k in C.METHOD_TEXT_COLS},
                       "files": files, "parent_inputs": C.read_case(ws, parent).get("inputs"),
                       "periods": [w.get("demand_period"), w.get("report_period")],
                       **({"guide": guide} if guide is not None else {})},          # 段 U3：案内の答え・記録も
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _m01_text(ws: str, parent: str, b: dict) -> str:
    import csv
    import io
    rd = lambda raw: {(r["sku_id"], r["region"], r["week"]): int(r["quantity"])
                      for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))}
    after, before = rd(b["demand_bytes"]), rd(b["parent_demand_bytes"])
    dd = _demand_diff(before, after)
    nrow = b["demand_bytes"].decode("utf-8-sig").count("\n") - 1
    tot = {}
    for (s, g, _w), q in after.items():
        tot[(s, g)] = tot.get((s, g), 0) + q
    kinds = [r["measure_kind"] for r in b["rows"]]
    nm = len(b.get("method_rows") or [])
    L = [f"新しい案の需要：全体 {dd['total_after']:,} lot（{nrow:,} 行・{len(tot)} 組）",
         "製品 × 販路の合計：" + "、".join(f"{s}:{g} {q:,}" for (s, g), q in sorted(tot.items()))]
    if b["demand_bytes"] == b["parent_demand_bytes"]:
        L.append(f"複製元 {parent} との需要の差：なし（需要 CSV がバイト単位で同じ）")
    else:
        L.append(f"複製元 {parent} との需要の差：{dd['total_diff']:+,} lot（{dd['total_before']:,} → {dd['total_after']:,}）"
                 + ("。" + "、".join(f"{k['sku_id']}:{k['region']} {k['diff']:+,}（{k['weeks']} 週）" for k in dd["keys"])
                    if dd["keys"] else "。総量・週別とも同じ（行の並びだけが違う）"))
    L.append(f"保存する施策の記録：{len(kinds)} 行（開店 {kinds.count('channel_launch')}・立ち上がり "
             f"{kinds.count('launch_ramp')}）。施策 ID は LAUNCH:製品:販路／RAMP:製品:販路、版 v1。行の順は複製元の需要の順")
    if nm:
        L.append(f"保存する方式の入力（{C.METHOD_INPUTS}）：{nm} 行（M02 の組）。入力 ID は M02:製品:販路、版 v1")
    if b.get("method_rows"):
        L += m02_preview_lines(b.get("method_base") or {})
    L += m01_preview_lines(b.get("steady_base") or {})
    if b.get("dropped"):
        L.append(f"複製元の施策の記録のうち、新しい案に引き継がない行：{'、'.join(b['dropped'])}")
    if b.get("parent_source") == C.SRC_DEMAND_ONLY:
        L.append(M01_DEMAND_ONLY_NOTE)
    L.append("引き継ぐ条件：上の「複製元の条件」のとおり（需要だけを作り直す）")
    from wom.cockpit import compare_view_model as V
    L.append(V.M01_LATER)
    return "\n".join(L)


def m02_preview_lines(mb: dict) -> List[str]:
    """段 U2: the M02 pairs in the confirmation: the heading, the scope, the values, the base lots before rounding,
    the rounding gap (weekly range and cumulative) and 「丸め差が大きい」."""
    from wom.cockpit import compare_view_model as V
    if not mb:
        return []
    L = [f"■ {C.M02_HEADING}（M02 の組。基本数量は来店件数・率・個数から。丸め前＝立ち上がり・販促を掛けた後、丸めの直前）"]
    for key, x in sorted(mb.items()):                    # the table's order (product x channel)
        L += ["  " + s for s in V.m02_pair_lines(key, x)]
    big = [k for k, x in sorted(mb.items()) if x["rounding"]["large"]]
    if big:
        L.append(f"  ⚠ {V.ROUNDING_LARGE}：{'、'.join(big)}。{V.ROUNDING_HOLD}")
    return L


def m01_preview_lines(sb: dict) -> List[str]:
    """The M01 pairs whose steady lots are not integers: the rounding gap, as for the M02 pairs."""
    from wom.cockpit import compare_view_model as V
    if not sb:
        return []
    L = ["■ 定常の週販が小数の M01 の組（丸め前＝立ち上がり・販促を掛けた後、丸めの直前。整数の組は定常週の丸め差なし）"]
    for key, x in sorted(sb.items()):
        L += ["  " + s for s in V.m01_pair_lines(key, x)]
    big = [k for k, x in sorted(sb.items()) if x["rounding"]["large"]]
    if big:
        L.append(f"  ⚠ {V.ROUNDING_LARGE}：{'、'.join(big)}。{V.ROUNDING_HOLD}")
    return L


def m01_readiness(ws: str, parent: str, order: List[tuple], name: str, rows: List[dict], method: dict,
                  guide: Optional[dict] = None, initial: Optional[dict] = None) -> dict:
    """What is still to fill in or to correct before 「需要を確かめる」 (nothing is made or written), and the notes in
    full (the note's cell is narrow): {"missing": [...], "errors": [m01_field_errors], "records": [...], "notes": [...]}."""
    from wom.cockpit import method_guide as G
    e = m01_entries(rows)
    ent = e.data["entries"] if e.ok else {}
    period = C.open_workspace(ws).get("demand_period")
    out = {"missing": C.m01_missing(order, ent, name, method, guide is not None),
           "errors": C.m01_field_errors(order, ent, period), "records": [],
           "notes": [f"{k[0]}:{k[1]}：{(ent.get(k) or {}).get('note') or '（空欄）'}" for k in order]}
    if guide is not None:
        out["records"] = G.open_records(guide, ent, str((method or {}).get("reason") or ""), initial or {})
    return out


def readiness_text(r: dict) -> str:
    L = []
    L.append(f"未入力の欄（{len(r['missing'])} 件）：" + ("" if r["missing"] else "なし"))
    L += ["  ・" + s for s in r["missing"]]
    if r["errors"]:
        L.append(f"直す欄（{len(r['errors'])} 件）：")
        L += ["  ⚠ " + x["message"] for x in r["errors"]]
    if r["records"]:
        L.append(f"方式の案内の記録で、まだ書いていない・確かめていないもの（{len(r['records'])} 件）：")
        L += ["  ・" + s for s in r["records"]]
    L.append("根拠の一言の全文：")
    L += ["  " + s for s in r["notes"]]
    return "\n".join(L)


def preview_m01(ws: str, parent: str, name: str, rows: List[dict], method: dict, guide: Optional[dict] = None) -> Result:
    """段 U1: the new M01 case made in a temporary workspace (nothing of the workspace is written): the demand total,
    the totals per product x market, the difference from the parent, and the token that allows saving."""
    g = _guard(ws, parent)
    if g:
        return g
    e = m01_entries(rows)
    if not e.ok:
        return e
    try:
        b = C.preview_m01_case(ws, parent, name, e.data["entries"], method, guide)
        tok = _m01_token(ws, parent, name, e.data["entries"], method, guide)
    except C.CaseError as ex:
        return Result(False, f"{ex}（確かめただけ。保存していない）")
    return Result(True, _m01_text(ws, parent, b), {"token": tok, "preview": {k: v for k, v in b.items()
                                                                            if not k.endswith("_bytes")}})


def save_m01(ws: str, parent: str, name: str, rows: List[dict], method: dict, token: Optional[str],
             guide: Optional[dict] = None) -> Result:
    """Save the new case (cases.create_m01_case: the same build as the preview). Needs the token of a preview of the
    same inputs on the same parent files."""
    g = _guard(ws, parent)
    if g:
        return g
    e = m01_entries(rows)
    if not e.ok:
        return e
    try:
        if not token or token != _m01_token(ws, parent, name, e.data["entries"], method, guide):
            return Result(False, M01_STALE)
    except C.CaseError as ex:
        return Result(False, str(ex))
    r = _call(C.create_m01_case, ws, parent, name, e.data["entries"], method, guide, ok_message="")
    if r.ok:
        b = r.data["result"]
        r.data["id"] = b["id"]
        label = (C.demand_method(ws, b["id"]) or {}).get("label") or C.M01_LABEL     # 段 U2：M02 を含む案はその方式名
        r.message = (f"{parent} を元に {b['id']}（{name.strip()}）を作った（{label}。需要 {b['total_lots']:,} lot）。"
                     + (f"方式の案内（{guide.get('version')}）の記録を残した。" if guide is not None else "")
                     + "未実行。実行してから並べる")
    return r


# ── 段 U3：方式の案内（何も書かない） ─────────────────────────────────────────────────────
def guide_start(ws: str, parent: str, keep: Optional[dict] = None) -> Result:
    """The guide for `parent`: its products x channels and cpu_size (read only). The answers of `keep` stay for the
    pairs that are still there. Nothing of the workspace is written."""
    from wom.cockpit import method_guide as G
    try:
        g = G.new_guide(ws, parent, keep)
    except C.CaseError as e:
        return Result(False, str(e))
    return Result(True, "", {"guide": g})


def set_selection_texts(ws: str, cid: str, texts: dict) -> Result:
    g = _guard(ws, cid)
    if g:
        return g
    r = _call(C.set_selection_texts, ws, cid, texts, ok_message="")
    if r.ok:
        r.message = f"{cid}：方式の案内の記録の文を直した（{len(r.data['result']['changes'])} 件）。実行し直しは要らない"
    return r


def set_demand_method_text(ws: str, cid: str, texts: dict) -> Result:
    g = _guard(ws, cid)
    if g:
        return g
    r = _call(C.set_demand_method_text, ws, cid, texts, ok_message="")
    if r.ok:
        r.message = (f"{cid}：需要の作り方の説明を直した（{'、'.join(C.METHOD_TEXT_LABELS[k] for k in r.data['result']['changes'])}）。"
                     "実行し直しは要らない")
    return r


# ── 裏の実行（1 本ずつ） ─────────────────────────────────────────────────
class Worker:
    """One job at a time in a background thread. Events go to a queue; the screen reads them with poll().
    Event: {"kind": "start"|"progress"|"done"|"error", "job": "run"|"compare", "case"/"pair", "message", ...}."""

    def __init__(self):
        self.q: "queue.Queue[dict]" = queue.Queue()
        self.thread: Optional[threading.Thread] = None
        self.job: Optional[dict] = None
        self.t0 = 0.0

    @property
    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def poll(self) -> List[dict]:
        out = []
        while True:
            try:
                out.append(self.q.get_nowait())
            except queue.Empty:
                return out

    def _start(self, job: dict, target: Callable) -> Result:
        if self.busy:
            return _fail("ほかの実行が動いている", "画面の下の進み具合", "終わるのを待つ")
        self.job, self.t0 = job, time.perf_counter()
        self.q.put({"kind": "start", **job, "message": f"{job['label']} を始めた"})
        self.thread = threading.Thread(target=target, daemon=True)
        self.thread.start()
        return Result(True, f"{job['label']} を始めた")

    def start_run(self, ws: str, cid: str, tool: Callable = None, stage_funcs: dict = None) -> Result:
        g = _guard(ws, cid)
        if g:
            return g
        job = {"job": "run", "case": cid, "label": f"{cid} の実行"}

        def target():
            try:
                rec = R.run_case(ws, cid, on_progress=lambda e: self.q.put(
                    {"kind": "progress", **job, **e, "elapsed": round(time.perf_counter() - self.t0, 1)}),
                    tool=tool, stage_funcs=stage_funcs)
                if rec["state"] == C.ST_DONE:
                    self.q.put({"kind": "done", **job, "state": rec["state"],
                                "message": f"{cid}：済み（{time.perf_counter() - self.t0:.0f} 秒）"})
                else:
                    from wom.cockpit.compare_view_model import message_gist
                    self.q.put({"kind": "error", **job, "state": rec["state"],
                                "message": f"{cid}：{rec['state']}。{rec['reason']}：{message_gist(rec.get('message'))}"})
            except Exception as e:      # noqa: BLE001 -- a message, not a crash of the screen
                self.q.put({"kind": "error", **job, "state": C.ST_STOPPED, "message": f"{cid}：{type(e).__name__}: {e}"})
        return self._start(job, target)

    def start_compare(self, ws: str, base: str, alt: str) -> Result:
        r = can_compare(ws, base, alt)
        if not r.ok:
            return r
        job = {"job": "compare", "pair": f"{base}__{alt}", "label": f"{base} → {alt} を並べる"}

        def target():
            try:
                R.compare_cases(ws, base, alt)
                self.q.put({"kind": "done", **job, "message": f"{base} → {alt}：並べた（{time.perf_counter() - self.t0:.0f} 秒）"})
            except R.StageStop as e:
                self.q.put({"kind": "error", **job, "state": e.state, "message": f"{base} → {alt}：{e.state}。{e.message}"})
            except Exception as e:      # noqa: BLE001
                self.q.put({"kind": "error", **job, "message": f"{base} → {alt}：{type(e).__name__}: {e}"})
        return self._start(job, target)

    def wait(self, timeout: float = None) -> None:
        if self.thread:
            self.thread.join(timeout)
