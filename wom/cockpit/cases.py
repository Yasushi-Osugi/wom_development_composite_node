# -*- coding: utf-8 -*-
"""
wom/cockpit/cases.py — 事業計画の案の置き場と記録（画面に依存しない。Tk を import しない）
==========================================================================================
RequestLetter_Cockpit_Stage3_Step1_CasesAndRunner（2026-11-13）、設計書
`requests/Cockpit_Stage3_DesignMD_PlanCompareScreen_v0.1.md` §2.2・§3。

置き場：

    <作業>/
      workspace.json       元のモデル、作った時刻、Git の SHA、需要の期間、報告期間、年齢の上限
      <案の ID>/            C01, C02, …（連番）
        case.json          案の名前、親の案、入力の要点、入力のファイルの hash、実行の記録
        model/             モデルの写し（投入の表・需要・能力 …）
        inputs/            数量枠・最低供給量・知識・費用の前提（使う案だけ）
        run/               計画・PPC・Value Chain・年齢の検査・Flow Check の出力（case_runner）
        udp/               上位 Demand Plan の出力（方針ありの案だけ、case_runner）
      compare/<基準>__<相手>/   道具 2 の出力（case_runner.compare_cases）

規則：
- 元のモデルには書かない（作業を作るときに写すだけ）。
- 投入の表を変えたら、そのたびに道具 1（tools.gen_demand_from_entry_plan）で需要を作り直す
  （需要 CSV を直接書き換えない）。
- 需要計画 段 D1：案は、投入の表のかわりに施策の記録（plan_measure_log.csv）で需要を持てる。需要を作る元は
  投入の表か施策の記録の一方だけ（両方は止める）。施策の記録の案は、変えるたびに道具 B
  （tools.gen_demand_from_measure_log）で需要とトレース（demand_measure_trace.json）を作り直す。
  どちらも持たず需要 CSV だけを持つ案は、従来どおり（その需要をそのまま使う）。
- 実行の状態は記録から導く：実行の記録なし＝未実行、実行の記録の hash と今の入力の hash が違う＝
  入力が変わった（実行し直す）。入力を変えると hash が変わるので状態は「入力が変わった」になり、
  元に戻すと「済み」に戻る（実行の記録は消さない）。
- 記録の中のパスは、作業のフォルダからの相対パス（作業ごと別の場所に写しても同じ表が出る）。
- 止めるときは CaseError（ファイル・値・直し方を出す。黙った既定値を作らない）。
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

WORKSPACE_FILE = "workspace.json"
CASE_FILE = "case.json"
ENTRY_PLAN = "market_entry_plan.csv"
NOTE_COLS = ("basis_note", "promotion_note")   # 到達点 5: text only -- not part of the run's inputs
HYPOTHESIS_COLS = {"launch_week": "launch_week", "steady": "steady_lots_per_week", "ramp_weeks": "ramp_weeks",
                   "ramp_ratio": "ramp_ratio", "basis_note": "basis_note", "promotion_note": "promotion_note"}
CAPACITY = "capacity_plan.csv"
OPCAL = "operating_calendar.csv"               # 段 4 A1: the shift plan (the planned output where it has rows)
MAX_SHIFTS = 21                                # 3 shifts x 7 days (wom.model.plan_node.MAX_SHIFTS)
DEMAND = "demand_forecast.csv"
MEASURE_LOG = "plan_measure_log.csv"           # 需要計画 段 D1: the measure log (tools.gen_demand_from_measure_log)
MEASURE_TRACE = "demand_measure_trace.json"    # derived from the log (written by the tool next to the demand)
METHOD_INPUTS = "demand_method_inputs.csv"     # 段 U2: the method inputs (M02), used with the measure log
SAVED_DIR = "before_measure_log"               # inputs/<this>/: the entry plan / demand kept when switching
MEASURE_EDIT_COLS = ("start_week", "end_week", "param_1", "param_2")
SRC_ENTRY_PLAN, SRC_MEASURE_LOG, SRC_DEMAND_ONLY = "entry_plan", "measure_log", "demand_only"
_VERSION_RE = re.compile(r"^v(\d+)$")
FIXED_COST_FILE = "fixed_cost.csv"            # inputs/ ; only the comparison reads it
FIXED_COST_COLS = ["cost_item", "entity", "paid_start_week", "paid_end_week", "weekly_amount",
                   "currency", "note"]
COUNT_OUTSIDE_COL = "count_outside_report"    # optional (段 2): 1 = the paid weeks include the warm-up weeks
DISPLAY_COL = "display_name"                  # optional (段 3): the name shown on the screen (blank = cost_item)
OPTIONAL_COST_COLS = [COUNT_OUTSIDE_COL, DISPLAY_COL]
PAYMENT_WEEK_COL = "payment_week"             # optional (財務層 第 1 段): the week the total is paid once (blank = 未設定)
FINANCE_COST_COLS = [PAYMENT_WEEK_COL]        # read only by the cash comparison (wom/finance); not by the comparison
FINANCE_PARAMS_FILE = "finance_params.csv"    # inputs/ ; the premises of the cash comparison (wom/finance/params.py)
POLICY_FILES = ("allocation_file", "policy_file", "knowledge_file")
_ID_RE = re.compile(r"^C(\d{2,})$")
_WEEK_RE = re.compile(r"^\d{4}-W\d{2}$")

# run states (status())
ST_NOT_RUN = "未実行"
ST_RUNNING = "実行中"
ST_DONE = "済み"
ST_STOPPED = "止まった"
ST_CONFLICT = "衝突"
ST_SHORT = "未達"
ST_INCONSISTENT = "不整合"
ST_CHANGED = "入力が変わった"


class CaseError(ValueError):
    """The case cannot be created / changed / read (the message says where and how to fix it)."""


# ── 小道具 ─────────────────────────────────────────────────────────────
def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _git_head() -> Optional[str]:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True,
                              text=True, timeout=10).stdout.strip() or None
    except Exception:
        return None


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _read_json(path: str) -> dict:
    if not os.path.exists(path):
        raise CaseError(f"{path} がありません")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: str, body: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(body, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def _read_rows(path: str):
    """(fieldnames, rows as list of dict of str, line terminator) -- keeps the values as text."""
    if not os.path.exists(path):
        raise CaseError(f"{path} がありません")
    with open(path, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-8-sig")
    term = "\r\n" if "\r\n" in text else "\n"
    rd = csv.DictReader(io.StringIO(text, newline=""))
    rows = [dict(r) for r in rd]
    return list(rd.fieldnames or []), rows, term, raw.startswith(b"\xef\xbb\xbf")


def _write_rows(path: str, fields, rows, term: str, bom: bool) -> None:
    buf = io.StringIO(newline="")
    wr = csv.DictWriter(buf, fieldnames=fields, lineterminator=term)
    wr.writeheader()
    for r in rows:
        wr.writerow({k: r.get(k, "") for k in fields})
    data = buf.getvalue().encode("utf-8")
    with open(path, "wb") as f:
        f.write((b"\xef\xbb\xbf" if bom else b"") + data)


def _num_text(v, what: str) -> str:
    """A non-negative number as the text written to the CSV (integers without '.0')."""
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation:
        raise CaseError(f"{what}={v!r} は数値ではありません")
    if d < 0:
        raise CaseError(f"{what}={v!r} は負です。0 以上にしてください")
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")


def _check_week(label: str, what: str) -> str:
    label = str(label).strip()
    if not _WEEK_RE.match(label):
        raise CaseError(f"{what}={label!r} は週のラベルではありません（例 2027-W27）")
    y, w = label.split("-W")
    try:
        datetime.date.fromisocalendar(int(y), int(w), 1)
    except ValueError:
        raise CaseError(f"{what}={label!r} は存在しない週です")
    return label


# ── 作業 ───────────────────────────────────────────────────────────────
def _demand_period(model_dir: str):
    p = os.path.join(model_dir, DEMAND)
    _f, rows, _t, _b = _read_rows(p)
    weeks = sorted({r["week"].strip() for r in rows})
    if not weeks:
        raise CaseError(f"{p}: 行がありません（需要の期間が決まりません）")
    return weeks[0], weeks[-1]


def _report_start(model_dir: str) -> str:
    p = os.path.join(model_dir, "vc_config.csv")
    if os.path.exists(p):
        _f, rows, _t, _b = _read_rows(p)
        for r in rows:
            if r.get("key", "").strip() == "report_start" and r.get("value", "").strip():
                return r["value"].strip()
    raise CaseError(f"{p} に report_start がありません。直し方：vc_config.csv に report_start を書く"
                    "（報告期間の始まり。黙った既定値は作らない）")


def create_workspace(ws_dir: str, model_dir: str, *, max_age_weeks: int, first_name: str = "基準") -> str:
    """Copy the model into <ws_dir>/C01/model and write workspace.json. Returns the first case id."""
    model_dir = os.path.abspath(model_dir)
    ws_dir = os.path.abspath(ws_dir)
    if not os.path.exists(os.path.join(model_dir, "sc_tree_master.csv")):
        raise CaseError(f"{model_dir} はモデルのフォルダではありません（sc_tree_master.csv がありません）")
    if os.path.exists(ws_dir) and os.listdir(ws_dir):
        raise CaseError(f"{ws_dir} は空ではありません。直し方：別の名前にするか、中を片付ける")
    if os.path.commonpath([model_dir, ws_dir]) == model_dir:
        raise CaseError(f"作業の置き場 {ws_dir} が元のモデル {model_dir} の中にあります")
    if int(max_age_weeks) <= 0:
        raise CaseError(f"max_age_weeks={max_age_weeks} は正の整数にしてください（年齢の検査の上限）")
    start, end = _demand_period(model_dir)
    report_start = _report_start(model_dir)
    os.makedirs(ws_dir, exist_ok=True)
    before = {f: _sha256_file(os.path.join(model_dir, f)) for f in sorted(os.listdir(model_dir))
              if os.path.isfile(os.path.join(model_dir, f))}
    ws = {"source_model": model_dir, "created": _now(), "git_sha": _git_head(),
          "demand_period": {"start": start, "end": end},
          "report_period": {"start": report_start, "end": end},
          "max_age_weeks": int(max_age_weeks),
          "source_model_sha256": before}
    _write_json(os.path.join(ws_dir, WORKSPACE_FILE), ws)
    cid = "C01"
    cdir = os.path.join(ws_dir, cid)
    os.makedirs(cdir)
    shutil.copytree(model_dir, os.path.join(cdir, "model"),
                    ignore=shutil.ignore_patterns("__pycache__", "output"))
    os.makedirs(os.path.join(cdir, "inputs"))
    case = {"id": cid, "name": first_name, "parent": None, "created": _now(),
            "inputs": {"policy": None, "fixed_cost": None}, "changes": [], "run": None}
    _write_json(os.path.join(cdir, CASE_FILE), case)
    return cid


def open_workspace(ws_dir: str) -> dict:
    ws = _read_json(os.path.join(ws_dir, WORKSPACE_FILE))
    ws["dir"] = os.path.abspath(ws_dir)
    return ws


def case_ids(ws_dir: str) -> List[str]:
    out = []
    for n in os.listdir(ws_dir):
        m = _ID_RE.match(n)
        if m and os.path.exists(os.path.join(ws_dir, n, CASE_FILE)):
            out.append((int(m.group(1)), n))
    return [n for _i, n in sorted(out)]


def case_dir(ws_dir: str, cid: str) -> str:
    d = os.path.join(ws_dir, cid)
    if not os.path.exists(os.path.join(d, CASE_FILE)):
        raise CaseError(f"案 {cid} がありません（{d}）。今ある案：{case_ids(ws_dir)}")
    return d


def read_case(ws_dir: str, cid: str) -> dict:
    return _read_json(os.path.join(case_dir(ws_dir, cid), CASE_FILE))


def write_case(ws_dir: str, cid: str, case: dict) -> None:
    _write_json(os.path.join(case_dir(ws_dir, cid), CASE_FILE), case)


def copy_case(ws_dir: str, parent: str, name: str) -> str:
    """Copy model/ and inputs/ of `parent` (not run/ or udp/) into the next id."""
    pdir = case_dir(ws_dir, parent)
    ids = case_ids(ws_dir)
    nxt = max(int(_ID_RE.match(i).group(1)) for i in ids) + 1
    cid = f"C{nxt:02d}"
    cdir = os.path.join(ws_dir, cid)
    os.makedirs(cdir)
    shutil.copytree(os.path.join(pdir, "model"), os.path.join(cdir, "model"))
    shutil.copytree(os.path.join(pdir, "inputs"), os.path.join(cdir, "inputs"))
    pc = read_case(ws_dir, parent)
    case = {"id": cid, "name": name, "parent": parent, "created": _now(),
            "inputs": json.loads(json.dumps(pc.get("inputs") or {})), "changes": [], "run": None}
    _write_json(os.path.join(cdir, CASE_FILE), case)
    return cid


def _record_change(ws_dir: str, cid: str, what: str, detail: dict) -> dict:
    case = read_case(ws_dir, cid)
    case.setdefault("changes", []).append({"at": _now(), "what": what, **detail})
    write_case(ws_dir, cid, case)
    return case


def _guard_not_running(ws_dir: str, cid: str) -> None:
    if (read_case(ws_dir, cid).get("run") or {}).get("state") == ST_RUNNING:
        raise CaseError(f"案 {cid} は実行中です。終わってから変えてください")


# ── 入力を変える ─────────────────────────────────────────────────────────
def demand_source(ws_dir: str, cid: str) -> str:
    """Where the case's demand comes from (段 D1): 'entry_plan' (tool 1), 'measure_log' (tool B of 需要計画 段 B) or
    'demand_only' (neither: the model's demand CSV is used as it is). Stops when the case has both."""
    mdir = os.path.join(case_dir(ws_dir, cid), "model")
    ep, ml = os.path.exists(os.path.join(mdir, ENTRY_PLAN)), os.path.exists(os.path.join(mdir, MEASURE_LOG))
    if os.path.exists(os.path.join(mdir, METHOD_INPUTS)) and not ml:
        raise CaseError(f"案 {cid} は方式の入力（{mdir}/{METHOD_INPUTS}）を持つのに、施策の記録（{MEASURE_LOG}）がありません。"
                        "方式の入力は施策の記録と組で使います（開店週・立ち上がりは施策の記録から）。直し方：施策の記録を"
                        "置く（set_measure_log）か、方式の入力を外す")
    if ep and ml:
        raise CaseError(f"案 {cid} は投入の表（{mdir}/{ENTRY_PLAN}）と施策の記録（{MEASURE_LOG}）の両方を持っています。"
                        "需要を作る元は一方だけです。直し方：施策の記録に切り替えるなら set_measure_log（投入の表を案から"
                        "外して残す）、投入の表に戻すなら restore_entry_plan")
    return SRC_MEASURE_LOG if ml else SRC_ENTRY_PLAN if ep else SRC_DEMAND_ONLY


def _gen_measure(ws_dir: str, cid: str, out: str = None) -> dict:
    """Tool B (tools.gen_demand_from_measure_log) on the case's measure log. out: default the case's demand CSV
    (the trace is written next to it)."""
    import sys
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from tools.gen_demand_from_measure_log import run as gen_run, MeasureLogError
    ws = open_workspace(ws_dir)
    mdir = os.path.join(case_dir(ws_dir, cid), "model")
    try:
        return gen_run(mdir, ws["demand_period"]["start"], ws["demand_period"]["end"], out=out)
    except MeasureLogError as e:
        raise CaseError(f"案 {cid} の需要を作れません（施策の記録・道具 B）：{e}")


def regenerate_demand(ws_dir: str, cid: str) -> dict:
    """The only way the demand CSV is written: tool 1 on the entry plan, or (段 D1) tool B on the measure log."""
    if demand_source(ws_dir, cid) == SRC_MEASURE_LOG:
        return _gen_measure(ws_dir, cid)
    import sys
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from tools.gen_demand_from_entry_plan import run as gen_run, EntryPlanError
    ws = open_workspace(ws_dir)
    mdir = os.path.join(case_dir(ws_dir, cid), "model")
    try:
        return gen_run(mdir, ws["demand_period"]["start"], ws["demand_period"]["end"])
    except EntryPlanError as e:
        raise CaseError(f"案 {cid} の需要を作れません（道具 1）：{e}")


# ── 施策の記録（需要計画 段 D1） ─────────────────────────────────────────
def _snapshot(paths: List[str]) -> Dict[str, Optional[bytes]]:
    return {p: (open(p, "rb").read() if os.path.exists(p) else None) for p in paths}


def _restore(snap: Dict[str, Optional[bytes]]) -> None:
    for p, b in snap.items():
        if b is None:
            if os.path.exists(p):
                os.remove(p)
        else:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(b)


def set_measure_log(ws_dir: str, cid: str, log_file: str, method_inputs: Optional[str] = None,
                    remove_method_inputs: bool = False) -> dict:
    """Place a measure log (plan_measure_log.csv) in the case and regenerate the demand with tool B.

    段 U2: method_inputs = a demand_method_inputs.csv to place with the log; remove_method_inputs = take the case's
    method inputs out (a M01-only log made from a case with M02). Neither: the case's method inputs stay as they are.
    The demand source is checked and kept first; then the log and the method inputs are placed in one step and tool B
    runs with both (so a case with only a demand CSV or an entry plan is not stopped by its own new method inputs).

    - A case with an entry plan switches to the log: the entry plan is taken out of model/ and kept (with the demand
      CSV of that moment) in inputs/before_measure_log/ (restore_entry_plan puts them back).
    - A case with only a demand CSV: the demand CSV is kept there the same way.
    - A case that already has a log: the file is replaced as a whole.
    If tool B stops, every file is put back as it was and the stop is raised."""
    _guard_not_running(ws_dir, cid)
    if not os.path.exists(log_file):
        raise CaseError(f"{log_file} がありません")
    if method_inputs is not None and remove_method_inputs:
        raise CaseError("方式の入力を置くのと外すのを同時には指定できません")
    if method_inputs is not None and not os.path.exists(method_inputs):
        raise CaseError(f"{method_inputs} がありません")
    src = demand_source(ws_dir, cid)
    cdir = case_dir(ws_dir, cid)
    mdir, sdir = os.path.join(cdir, "model"), os.path.join(cdir, "inputs", SAVED_DIR)
    files = {k: os.path.join(mdir, k) for k in (ENTRY_PLAN, MEASURE_LOG, MEASURE_TRACE, DEMAND, METHOD_INPUTS)}
    saved = {k: os.path.join(sdir, k) for k in (ENTRY_PLAN, DEMAND)}
    snap = _snapshot(list(files.values()) + list(saved.values()))
    data = open(log_file, "rb").read()
    mdata = open(method_inputs, "rb").read() if method_inputs is not None else None
    kept = []
    try:
        if src != SRC_MEASURE_LOG:
            if os.path.exists(sdir) and os.listdir(sdir):
                raise CaseError(f"{sdir} に前の切り替えで残したファイルがあります。直し方：restore_entry_plan で戻すか、"
                                "中身を確かめて片付ける")
            os.makedirs(sdir, exist_ok=True)
            for k in ((ENTRY_PLAN, DEMAND) if src == SRC_ENTRY_PLAN else (DEMAND,)):
                shutil.copyfile(files[k], saved[k])
                kept.append(os.path.relpath(saved[k], cdir).replace("\\", "/"))
            if src == SRC_ENTRY_PLAN:
                os.remove(files[ENTRY_PLAN])
        with open(files[MEASURE_LOG], "wb") as f:
            f.write(data)
        if mdata is not None:                     # 段 U2：施策の記録と方式の入力を 1 つの操作で置く
            with open(files[METHOD_INPUTS], "wb") as f:
                f.write(mdata)
        elif remove_method_inputs and os.path.exists(files[METHOD_INPUTS]):
            os.remove(files[METHOD_INPUTS])
        log = _gen_measure(ws_dir, cid)
    except Exception:
        _restore(snap)
        if src != SRC_MEASURE_LOG and os.path.isdir(sdir) and not os.listdir(sdir):
            os.rmdir(sdir)
        raise
    detail = {"file": os.path.abspath(log_file), "sha256": _sha256_file(files[MEASURE_LOG]),
              "total_lots": log["total_lots"], "from_source": src, "kept": kept}
    if mdata is not None:
        detail["method_inputs"] = {"file": os.path.abspath(method_inputs), "sha256": _sha256_file(files[METHOD_INPUTS])}
    elif snap[files[METHOD_INPUTS]] is not None and remove_method_inputs:
        detail["method_inputs_removed"] = True
    _record_change(ws_dir, cid, "measure_log", detail)
    return {"total_lots": log["total_lots"], "from_source": src, "kept": kept, "rows": len(log["measure_log_rows"])}


def restore_entry_plan(ws_dir: str, cid: str) -> dict:
    """Undo set_measure_log on a case that was switched from an entry plan or a demand CSV: the kept files go back
    to model/, the measure log and its trace are removed, and (with an entry plan) tool 1 regenerates the demand."""
    _guard_not_running(ws_dir, cid)
    if demand_source(ws_dir, cid) != SRC_MEASURE_LOG:
        raise CaseError(f"案 {cid} は施策の記録を持っていません（戻すものがありません）")
    cdir = case_dir(ws_dir, cid)
    mdir, sdir = os.path.join(cdir, "model"), os.path.join(cdir, "inputs", SAVED_DIR)
    if not os.path.exists(os.path.join(sdir, DEMAND)):
        raise CaseError(f"{sdir} に切り替える前のファイルがありません（この案は最初から施策の記録で需要を作っています）")
    files = [os.path.join(mdir, k) for k in (ENTRY_PLAN, MEASURE_LOG, MEASURE_TRACE, DEMAND, METHOD_INPUTS)]
    snap = _snapshot(files + [os.path.join(sdir, k) for k in (ENTRY_PLAN, DEMAND)])
    try:
        for k in (MEASURE_LOG, MEASURE_TRACE, METHOD_INPUTS):     # 段 U2：方式の入力も一緒に外す
            if os.path.exists(os.path.join(mdir, k)):
                os.remove(os.path.join(mdir, k))
        for k in (ENTRY_PLAN, DEMAND):
            if os.path.exists(os.path.join(sdir, k)):
                shutil.move(os.path.join(sdir, k), os.path.join(mdir, k))
        log = regenerate_demand(ws_dir, cid) if os.path.exists(os.path.join(mdir, ENTRY_PLAN)) else None
    except Exception:
        _restore(snap)
        raise
    os.rmdir(sdir)
    src = demand_source(ws_dir, cid)
    _record_change(ws_dir, cid, "restore_entry_plan", {"to_source": src,
                                                       "total_lots": log["total_lots"] if log else None})
    return {"to_source": src, "total_lots": log["total_lots"] if log else None}


def read_measure_log(ws_dir: str, cid: str):
    """(fields, rows, path) of the case's measure log (values as text). Stops when the case has none."""
    if demand_source(ws_dir, cid) != SRC_MEASURE_LOG:
        raise CaseError(f"案 {cid} は施策の記録（{MEASURE_LOG}）を持っていません。直し方：set_measure_log で置く")
    p = os.path.join(case_dir(ws_dir, cid), "model", MEASURE_LOG)
    fields, rows, _t, _b = _read_rows(p)
    return fields, rows, p


def set_measure_values(ws_dir: str, cid: str, changes: Dict[str, Dict[str, str]], version: str = None) -> dict:
    """Change columns of measure rows and raise their version (段 D1 §1). changes = {measure_id: {column: value}},
    columns from MEASURE_EDIT_COLS. All the changed rows get the same new version: `version` when given, else
    v<n+1> where n is the largest version number of the changed rows (stops if a version is not 'v<number>').
    The tool's own checks still apply (e.g. launch_ramp must start on the channel_launch week: change both rows
    in one call). On a stop every file is put back. Returns {"version", "changes", "total_lots"}."""
    _guard_not_running(ws_dir, cid)
    if not changes:
        raise CaseError("変える施策がありません（{measure_id: {列: 値}}）")
    fields, rows, p = read_measure_log(ws_dir, cid)
    _f, _r, term, bom = _read_rows(p)
    by_id = {}
    for r in rows:
        by_id.setdefault((r.get("measure_id") or "").strip(), []).append(r)
    diff: Dict[str, dict] = {}
    for mid, cols in changes.items():
        hit = by_id.get(str(mid).strip(), [])
        if len(hit) != 1:
            raise CaseError(f"{p}: measure_id {mid!r} の行が {len(hit)} 行です（1 行のはず）。今ある施策：{sorted(by_id)}")
        if not cols:
            raise CaseError(f"measure_id {mid}: 変える列がありません（{list(MEASURE_EDIT_COLS)}）")
        row = hit[0]
        d = {}
        for col, v in cols.items():
            if col not in MEASURE_EDIT_COLS:
                raise CaseError(f"measure_id {mid}: 列 {col!r} は変えられません（変えられる列：{list(MEASURE_EDIT_COLS)}。"
                                "施策の種類・販路を変えるときは、記録のファイルを置き換える）")
            if col not in fields:
                raise CaseError(f"{p}: 列 {col} がありません")
            t = "" if v is None else str(v).strip()
            if col in ("start_week", "end_week") and t:
                t = _check_week(t, f"measure_id {mid} の {col}")
            if t != (row.get(col) or "").strip():
                d[col] = [(row.get(col) or "").strip(), t]
        if d:
            diff[str(mid).strip()] = d
    if not diff:
        raise CaseError("値は今と同じです（変える値がありません）")
    olds = {mid: (by_id[mid][0].get("version") or "").strip() for mid in diff}
    if version is None:
        nums = []
        for mid, v in olds.items():
            m = _VERSION_RE.match(v)
            if not m:
                raise CaseError(f"measure_id {mid} の版 {v!r} は v<数> の形ではありません。直し方：新しい版を version で指定する")
            nums.append(int(m.group(1)))
        version = f"v{max(nums) + 1}"
    version = str(version).strip()
    same = [mid for mid, v in olds.items() if v == version]
    if not version or same:
        raise CaseError(f"新しい版 {version!r} が今の版と同じ施策があります：{same}。直し方：別の版にする")
    mdir = os.path.dirname(p)
    cost = promo_cost_changes(ws_dir, cid, rows, diff, version)
    cdir = case_dir(ws_dir, cid)
    paths = [p, os.path.join(mdir, MEASURE_TRACE), os.path.join(mdir, DEMAND)]
    if cost:
        paths += [_fixed_cost_path(ws_dir, cid), os.path.join(cdir, CASE_FILE)]
    snap = _snapshot(paths)
    for mid, d in diff.items():
        row = by_id[mid][0]
        for col, (_a, b) in d.items():
            row[col] = b
        row["version"] = version
    _write_rows(p, fields, rows, term, bom)
    try:
        log = _gen_measure(ws_dir, cid)
        if cost:
            after = {c["before"]["cost_item"]: c["after"] for c in cost}
            out = _fixed_cost_checked([after.get(r["cost_item"], r) for r in read_fixed_cost(ws_dir, cid)])
            check_promo_cost_rows(mdir, out, rows)
            case = read_case(ws_dir, cid)
            _write_fixed_cost(cdir, case, out)
            case.setdefault("changes", []).append({"at": _now(), "what": "measure_values", "version": version,
                                                   "from_versions": olds, "changes": diff, "sha256": _sha256_file(p),
                                                   "total_lots": log["total_lots"], "cost": cost})
            write_case(ws_dir, cid, case)
    except Exception:
        _restore(snap)
        raise
    if not cost:
        _record_change(ws_dir, cid, "measure_values", {"version": version, "from_versions": olds, "changes": diff,
                                                        "sha256": _sha256_file(p), "total_lots": log["total_lots"]})
    return {"version": version, "from_versions": olds, "changes": diff, "total_lots": log["total_lots"], "cost": cost}


def promo_cost_changes(ws_dir: str, cid: str, log_rows: List[dict], diff: Dict[str, dict], version: str) -> List[dict]:
    """段 D5: how the cost rows tied to the changed promotions change with them -- the cost code and the paid weeks
    follow the promotion's start and end weeks; the tag's version becomes the new version; the weekly amount stays
    (in yen; no new conversion). [{"before", "after"}]. Stops when the new cost code is already another row's."""
    fc = read_fixed_cost(ws_dir, cid)
    by_mid = {(r.get("measure_id") or "").strip(): r for r in log_rows}
    out = []
    for r in fc:
        tag = promo_cost_tag(r.get("note", ""))
        if not tag or tag["measure"] not in diff:
            continue
        pr = dict(by_mid.get(tag["measure"], {}))
        for col, (_a, b) in diff[tag["measure"]].items():
            pr[col] = b
        if (pr.get("measure_kind") or "").strip() != "promo_uplift":
            continue
        start, end = pr["start_week"].strip(), pr["end_week"].strip()
        new = dict(r, cost_item=promo_cost_item(pr["sku_id"].strip(), pr["region"].strip(), start),
                   paid_start_week=start, paid_end_week=end, note=_retag(r["note"], version))
        if start != r["paid_start_week"] and (r.get(PAYMENT_WEEK_COL) or "").strip():
            new[PAYMENT_WEEK_COL] = ""      # 財務層 第 1 段：開始週が変われば支払週は未設定に戻す（決め直す）
        if new["cost_item"] != r["cost_item"] and new["cost_item"] in {x["cost_item"] for x in fc}:
            raise CaseError(f"販促 {tag['measure']} の費用の行の費目コードが {new['cost_item']} に変わりますが、同じ費目コードの"
                            "行が既にあります。上書きしません。直し方：別の開始週にするか、その行を「費用の前提…」で除く")
        out.append({"before": r, "after": new})
    return out


def _row_text(fields, row: dict) -> dict:
    return {c: ("" if row.get(c) is None else str(row.get(c)).strip()) for c in fields}


def add_measure_rows(ws_dir: str, cid: str, new_rows: List[dict], cost: Optional[dict] = None) -> dict:
    """Add rows at the end of the case's measure log and regenerate the demand with tool B (段 D4). Each row is
    {column: value} with the log's columns (a missing column is empty). The measure_id must be new. The rows of the
    log that are there stay as they are (their versions do not change). On a stop every file is put back. The change
    history gets `measure_add` with the full text of the added rows. Returns {"added", "total_lots"}.
    段 D5: `cost` (promo_cost_row: none / zero / amount) ties one additional cost row to the added promotion; the rows
    and the cost row are written in one operation (a stop puts back the log, the cost premises -- also whether the file
    exists --, the demand, the trace and case.json). The same cost code already in the case stops it (no overwrite).
    Returns also "cost_rows" (the added cost row, or [])."""
    _guard_not_running(ws_dir, cid)
    if not new_rows:
        raise CaseError("加える行がありません")
    fields, rows, p = read_measure_log(ws_dir, cid)
    _f, _r, term, bom = _read_rows(p)
    have = {(r.get("measure_id") or "").strip() for r in rows}
    added, seen = [], set()
    for nr in new_rows:
        extra = [c for c in nr if c not in fields]
        if extra:
            raise CaseError(f"{p}: 列 {extra} がありません（記録の列：{list(fields)}）")
        row = _row_text(fields, nr)
        mid = row.get("measure_id", "")
        if not mid:
            raise CaseError("加える行の measure_id が空です")
        if mid in have or mid in seen:
            raise CaseError(f"measure_id {mid} は、もう使われています。直し方：別の番号にする")
        seen.add(mid)
        added.append(row)
    mdir = os.path.dirname(p)
    cost_row = None
    if (cost or {}).get("mode", "none") != "none":
        promos = [r for r in added if r.get("measure_kind") == "promo_uplift"]
        if len(promos) != 1:
            raise CaseError(f"追加費用を結ぶには、加える行に販促（promo_uplift）が 1 行要ります（{len(promos)} 行）")
        cost_row = promo_cost_row(mdir, promos[0], cost)
        have_items = {r["cost_item"] for r in read_fixed_cost(ws_dir, cid)}
        if cost_row["cost_item"] in have_items:
            raise CaseError(f"費用の前提に同じ費目コード {cost_row['cost_item']} があります（同じ製品・販路・開始週）。"
                            "上書きしません。直し方：開始週を変えるか、今ある行を「費用の前提…」で除いてから加える")
    if cost_row is None:
        snap = _snapshot([p, os.path.join(mdir, MEASURE_TRACE), os.path.join(mdir, DEMAND)])
        _write_rows(p, fields, rows + added, term, bom)
        try:
            log = _gen_measure(ws_dir, cid)
        except Exception:
            _restore(snap)
            raise
        _record_change(ws_dir, cid, "measure_add", {"rows": added, "sha256": _sha256_file(p),
                                                    "total_lots": log["total_lots"]})
        return {"added": added, "total_lots": log["total_lots"], "cost_rows": []}
    cdir = case_dir(ws_dir, cid)
    snap = _snapshot([p, os.path.join(mdir, MEASURE_TRACE), os.path.join(mdir, DEMAND),
                      _fixed_cost_path(ws_dir, cid), os.path.join(cdir, CASE_FILE)])
    try:
        _write_rows(p, fields, rows + added, term, bom)
        log = _gen_measure(ws_dir, cid)
        out = _fixed_cost_checked(read_fixed_cost(ws_dir, cid) + [cost_row])
        check_promo_cost_rows(mdir, out, rows + added)
        case = read_case(ws_dir, cid)
        _write_fixed_cost(cdir, case, out)
        case.setdefault("changes", []).append({"at": _now(), "what": "measure_add", "rows": added,
                                               "sha256": _sha256_file(p), "total_lots": log["total_lots"],
                                               "cost_rows": [cost_row]})
        write_case(ws_dir, cid, case)
    except Exception:
        _restore(snap)
        raise
    return {"added": added, "total_lots": log["total_lots"], "cost_rows": [cost_row]}


def remove_measure_rows(ws_dir: str, cid: str, measure_ids: List[str]) -> dict:
    """Take rows out of the case's measure log and regenerate the demand with tool B (段 D4). The other rows stay as
    they are. On a stop (e.g. a row that another row depends on) every file is put back. The change history gets
    `measure_remove` with the full text of the removed rows (they can be put back from it). Returns
    {"removed", "total_lots"}.
    段 D5: the cost rows tied to a removed promotion (the measure_log_promo tag; never a row written by hand or one
    of the conversion) go out in the same operation, so no cost is left alone; their full text is kept in the history
    ("cost_rows"). When no cost row is left, the cost premises file goes too (the case had none before the addition).
    Returns also "cost_rows" (the removed cost rows, or [])."""
    _guard_not_running(ws_dir, cid)
    ids = [str(m).strip() for m in (measure_ids or []) if str(m).strip()]
    if not ids:
        raise CaseError("外す行がありません")
    fields, rows, p = read_measure_log(ws_dir, cid)
    _f, _r, term, bom = _read_rows(p)
    by_id = {}
    for r in rows:
        by_id.setdefault((r.get("measure_id") or "").strip(), []).append(r)
    for mid in ids:
        if len(by_id.get(mid, [])) != 1:
            raise CaseError(f"{p}: measure_id {mid!r} の行が {len(by_id.get(mid, []))} 行です（1 行のはず）。"
                            f"今ある施策：{sorted(by_id)}")
    removed = [_row_text(fields, by_id[mid][0]) for mid in ids]
    keep = [r for r in rows if (r.get("measure_id") or "").strip() not in set(ids)]
    mdir = os.path.dirname(p)
    fc_rows = read_fixed_cost(ws_dir, cid)
    linked = [r for r in fc_rows if (promo_cost_tag(r.get("note", "")) or {}).get("measure") in set(ids)]
    if not linked:
        snap = _snapshot([p, os.path.join(mdir, MEASURE_TRACE), os.path.join(mdir, DEMAND)])
        _write_rows(p, fields, keep, term, bom)
        try:
            log = _gen_measure(ws_dir, cid)
        except Exception:
            _restore(snap)
            raise
        _record_change(ws_dir, cid, "measure_remove", {"rows": removed, "sha256": _sha256_file(p),
                                                       "total_lots": log["total_lots"]})
        return {"removed": removed, "total_lots": log["total_lots"], "cost_rows": []}
    cdir = case_dir(ws_dir, cid)
    snap = _snapshot([p, os.path.join(mdir, MEASURE_TRACE), os.path.join(mdir, DEMAND),
                      _fixed_cost_path(ws_dir, cid), os.path.join(cdir, CASE_FILE)])
    try:
        _write_rows(p, fields, keep, term, bom)
        log = _gen_measure(ws_dir, cid)
        out = _fixed_cost_checked([r for r in fc_rows if r not in linked]) if len(linked) < len(fc_rows) else []
        check_promo_cost_rows(mdir, out, keep)
        case = read_case(ws_dir, cid)
        _write_fixed_cost(cdir, case, out)
        case.setdefault("changes", []).append({"at": _now(), "what": "measure_remove", "rows": removed,
                                               "sha256": _sha256_file(p), "total_lots": log["total_lots"],
                                               "cost_rows": linked})
        write_case(ws_dir, cid, case)
    except Exception:
        _restore(snap)
        raise
    return {"removed": removed, "total_lots": log["total_lots"], "cost_rows": linked}


# ── 販促の追加費用（需要計画 段 D5） ────────────────────────────────────────────
# 販促 1 件（promo_uplift）に、追加費用 1 費目（inputs/fixed_cost.csv の 1 行）を結ぶ。費目コードと印の作り方・読み方は、
# この節の関数だけ（施策の行 ↔ 費用の行の対応づけを、ほかへ散らさない）。費目コードは D5 限定の照合キーで、販促の永続 ID
# ではない（開始週は変えられる属性）。
PROMO_COST_PREFIX = "promo_add"
PROMO_COST_TAG = "measure_log_promo"          # the note's head (the conversion's tag is 'strategy_convert')
PROMO_COST_RECORD = "換算時の記録"            # the conversion text is a record of that time, not the current amount
PROMO_COST_EDITED = "週額は後で変更（変更履歴の fixed_cost）"
PROMO_COST_MODES = ("none", "zero", "amount")   # 評価しない（費用の行を作らない）・0 円と確定・週額と通貨


def promo_cost_item(sku: str, region: str, start_week: str) -> str:
    """The cost code of the promotion that starts on start_week at sku x region (段 D5 only)."""
    return f"{PROMO_COST_PREFIX}:{sku}:{region}:{start_week}"


def parse_promo_cost_item(item: str) -> Optional[tuple]:
    """(sku, region, start_week) of a promo cost code, else None."""
    p = str(item or "").strip().split(":")
    if len(p) == 4 and p[0] == PROMO_COST_PREFIX and all(p[1:]) and _WEEK_RE.match(p[3]):
        return p[1], p[2], p[3]
    return None


def promo_cost_note(measure_id: str, version: str, text: str) -> str:
    return f"{PROMO_COST_TAG}; measure={measure_id}; version={version}; {text}"


def promo_cost_tag(note: str) -> Optional[dict]:
    """{"measure", "version", "text"} of a note that starts with the D5 tag, else None."""
    parts = [x.strip() for x in str(note or "").split(";")]
    if not parts or parts[0] != PROMO_COST_TAG:
        return None
    kv, rest = {}, []
    for x in parts[1:]:
        k, sep, v = x.partition("=")
        if sep and k.strip() in ("measure", "version") and k.strip() not in kv:
            kv[k.strip()] = v.strip()
        else:
            rest.append(x)
    return {"measure": kv.get("measure", ""), "version": kv.get("version", ""), "text": "; ".join(rest)}


def is_promo_cost_row(r: dict) -> bool:
    """A row of the cost premises tied to a promotion (D5): the cost code or the note's tag."""
    return parse_promo_cost_item(r.get("cost_item", "")) is not None or promo_cost_tag(r.get("note", "")) is not None


def _retag(note: str, version: str) -> str:
    t = promo_cost_tag(note)
    return promo_cost_note(t["measure"], version, t["text"])


def _kv(path: str) -> Dict[str, str]:
    if not os.path.exists(path):
        return {}
    _f, rows, _t, _b = _read_rows(path)
    return {(r.get("key") or "").strip(): (r.get("value") or "").strip() for r in rows}


def _week_list(a: str, b: str) -> List[str]:
    da = datetime.date.fromisocalendar(*map(int, a.split("-W")), 1)
    db = datetime.date.fromisocalendar(*map(int, b.split("-W")), 1)
    out = []
    while da <= db:
        y, w, _d = da.isocalendar()
        out.append(f"{y}-W{w:02d}")
        da += datetime.timedelta(weeks=1)
    return out


def promo_cost_currency(mdir: str) -> str:
    hq = _kv(os.path.join(mdir, "vc_config.csv")).get("hq_currency", "")
    if not hq:
        raise CaseError(f"{mdir}/vc_config.csv に hq_currency がありません（費用の通貨＝報告通貨が決まらない）。"
                        "直し方：vc_config.csv に hq_currency を書く")
    return hq


def promo_cost_entity(mdir: str, sku: str, region: str) -> str:
    """The entity that bears the promotion's cost, by the rule of the conversion (wom.strategy.convert §2.3): the market's
    entity when it is consolidated (vc_entity consolidated = 1); the entity of the parent node that sells to it when the
    market's entity is external (0); otherwise stop. Never assumed without the files."""
    _f, tree, _t, _b = _read_rows(os.path.join(mdir, "sc_tree_master.csv"))
    nodes = [r for r in tree if (r.get("product_name") or "").strip() == sku
             and (r.get("node_type") or "").strip() == "leaf_out" and (r.get("region") or "").strip() == region]
    if len(nodes) != 1:
        raise CaseError(f"追加費用の法人が決まりません：{sku} × {region} が計画の木（sc_tree_master.csv）の leaf_out で "
                        f"1 つに解決できません（{len(nodes)} 件）")
    node = nodes[0]["node_name"].strip()
    pa, pe = os.path.join(mdir, "vc_node_assignment.csv"), os.path.join(mdir, "vc_entity.csv")
    if not (os.path.exists(pa) and os.path.exists(pe)):
        raise CaseError(f"追加費用の法人が決まりません：{mdir} に vc_node_assignment.csv と vc_entity.csv が要ります"
                        "（販路の法人と、連結の内か外かで決める）。直し方：費用を「評価しない」にするか、ファイルを置く")
    _f, asg, _t, _b = _read_rows(pa)
    _f, ent, _t, _b = _read_rows(pe)
    cons = {(r.get("entity_id") or "").strip(): (r.get("consolidated") or "").strip() for r in ent}

    def entity_of(n):
        e = [(r.get("entity_id") or "").strip() for r in asg
             if (r.get("node_id") or "").strip() == n and (r.get("product_id") or "").strip() == sku]
        return e[0] if len(e) == 1 else None
    e = entity_of(node)
    flag = cons.get(e or "")
    if flag == "1":
        return e
    if flag == "0":
        par = [(r.get("parent_node") or "").strip() for r in tree if (r.get("node_name") or "").strip() == node
               and (r.get("product_name") or "").strip() == sku]
        parent = par[0] if len(par) == 1 else ""
        pent = entity_of(parent) if parent else None
        if pent and cons.get(pent) == "1":
            return pent
        raise CaseError(f"追加費用の法人が決まりません：販路 {node} の法人 {e} は外部ですが、その販路へ売る親のノード "
                        f"{parent or '（不明）'} の連結の法人が vc_node_assignment.csv・vc_entity.csv で決まりません")
    raise CaseError(f"追加費用の法人が決まりません：販路 {node}（{sku}）の法人 {e!r} が vc_node_assignment.csv・vc_entity.csv "
                    "で連結の内か外か決まりません。直し方：費用を「評価しない」にするか、ファイルを直す")


def promo_cost_row(mdir: str, promo: dict, cost: Optional[dict]) -> Optional[dict]:
    """The cost row of one promotion row (promo_uplift) from the cost input: None for {"mode": "none"} (or no input);
    {"mode": "zero"} = 0 yen fixed; {"mode": "amount", "weekly_amount", "currency"} = the weekly amount, converted to
    the report currency once (wom.strategy.rules.fx_rate_for_weeks over the paid weeks; the text kept in the note).
    The paid weeks are the promotion's weeks; count_outside_report = 0."""
    mode = (cost or {}).get("mode", "none")
    if mode not in PROMO_COST_MODES:
        raise CaseError(f"追加費用の入力 {mode!r} は {list(PROMO_COST_MODES)} のどれでもありません")
    if mode == "none":
        return None
    sku, region = (promo.get("sku_id") or "").strip(), (promo.get("region") or "").strip()
    start, end = (promo.get("start_week") or "").strip(), (promo.get("end_week") or "").strip()
    if (promo.get("measure_kind") or "").strip() != "promo_uplift":
        raise CaseError("追加費用を結べるのは販促（promo_uplift）の行だけです")
    _check_week(start, "販促の開始週")
    _check_week(end, "販促の終了週")
    weeks = _week_list(start, end)
    if not weeks:
        raise CaseError(f"販促の終了週 {end} が開始週 {start} より前です")
    hq = promo_cost_currency(mdir)
    if mode == "zero":
        amount, text = "0", f"{PROMO_COST_RECORD} 0 {hq}/週（0 円と確定）"
    else:
        cur = str(cost.get("currency") or "").strip().upper()
        raw = str(cost.get("weekly_amount") or "").strip()
        if not cur:
            raise CaseError("追加費用の通貨が空です。直し方：JPY・SGD などを入れる")
        if not raw:
            raise CaseError("追加費用の週額が空です。直し方：週額を入れる（0 円なら「0 円と確定」を選ぶ）")
        v = Decimal(_num_text(raw, "追加費用の週額"))
        if cur == hq:
            yen = v
            text = f"{PROMO_COST_RECORD} {_num_text(v, '週額')} {hq}/週（換算なし）"
        else:
            from wom.strategy import StrategyError
            from wom.strategy import rules as RU
            fp = os.path.join(mdir, "ppc_fx_rate.csv")
            if not os.path.exists(fp):
                raise CaseError(f"{fp} がありません（{cur} を {hq} に換算できない）")
            _f, fx, _t, _b = _read_rows(fp)
            try:
                rate = RU.fx_rate_for_weeks(fx, cur, hq, weeks)
            except StrategyError as e:
                raise CaseError(f"追加費用の換算：{e}")
            yen = v * rate
            text = (f"{PROMO_COST_RECORD} {_num_text(v, '週額')} {cur}/週 × {_num_text(rate, 'レート')} {hq}/{cur} = "
                    f"{_num_text(yen, '週額')} {hq}/週（ppc_fx_rate.csv、{start}〜{end}）")
        amount = _num_text(yen, "追加費用の週額（換算後）")
    return {"cost_item": promo_cost_item(sku, region, start), "entity": promo_cost_entity(mdir, sku, region),
            "paid_start_week": start, "paid_end_week": end, "weekly_amount": amount, "currency": hq,
            "note": promo_cost_note((promo.get("measure_id") or "").strip(), (promo.get("version") or "").strip(), text),
            COUNT_OUTSIDE_COL: "0", DISPLAY_COL: ""}


def _fixed_cost_path(ws_dir: str, cid: str) -> str:
    """The cost premises file of the case (the one case.json names, else inputs/fixed_cost.csv)."""
    cdir = case_dir(ws_dir, cid)
    fc = (read_case(ws_dir, cid).get("inputs") or {}).get("fixed_cost")
    return os.path.join(cdir, fc) if fc else os.path.join(cdir, "inputs", FIXED_COST_FILE)


def read_fixed_cost(ws_dir: str, cid: str) -> List[dict]:
    """The rows of the case's cost premises (values as text; optional columns present, blank when absent). The
    payment week (財務層) is in the rows only when the file has its column, so a file without it reads as before."""
    p = _fixed_cost_path(ws_dir, cid)
    fc = (read_case(ws_dir, cid).get("inputs") or {}).get("fixed_cost")
    if not fc or not os.path.exists(p):
        return []
    fields, rows, _t, _b = _read_rows(p)
    cols = FIXED_COST_COLS + OPTIONAL_COST_COLS + [c for c in FINANCE_COST_COLS if c in (fields or [])]
    return [{c: (r.get(c) or "").strip() for c in cols} for r in rows]


def promo_cost_rows(ws_dir: str, cid: str) -> List[dict]:
    """The case's cost rows tied to a promotion (D5)."""
    return [r for r in read_fixed_cost(ws_dir, cid) if is_promo_cost_row(r)]


def check_promo_cost_rows(mdir: str, cost_rows: List[dict], log_rows: List[dict]) -> None:
    """Every D5 row of the cost premises must match its promotion (the save side's check, §3.4): the tag names a
    promo_uplift of the log at its version, the cost code is made from it, the paid weeks are its weeks, the currency
    is the report currency, count_outside_report is 0, the entity is the rule's. Also one cost row per promotion."""
    promos = {(r.get("measure_id") or "").strip(): r for r in log_rows
              if (r.get("measure_kind") or "").strip() == "promo_uplift"}
    seen = {}
    for r in cost_rows:
        if not is_promo_cost_row(r):
            continue
        item = r.get("cost_item", "")
        tag = promo_cost_tag(r.get("note", ""))
        where = f"費用の前提の行 {item}"
        if tag is None or parse_promo_cost_item(item) is None:
            raise CaseError(f"{where}：販促に結ばれた費用は、費目コード（{PROMO_COST_PREFIX}:製品:販路:開始週）と note の印"
                            f"（{PROMO_COST_TAG}; measure=…; version=…）の両方が要ります。直し方：「販促を加える…」で結ぶ")
        p = promos.get(tag["measure"])
        if p is None:
            raise CaseError(f"{where}：結ばれた販促 {tag['measure']!r} が施策の記録の販促（promo_uplift）にありません。"
                            "直し方：その行を除く（「この案では販促を実施しない…」は費用の行も一緒に外す）")
        if tag["measure"] in seen:
            raise CaseError(f"{where}：販促 {tag['measure']} に費用の行が 2 行あります（{seen[tag['measure']]}）。"
                            "販促 1 件に追加費用は 1 費目")
        seen[tag["measure"]] = item
        want = {"cost_item": promo_cost_item(p["sku_id"].strip(), p["region"].strip(), p["start_week"].strip()),
                "paid_start_week": p["start_week"].strip(), "paid_end_week": p["end_week"].strip(),
                "currency": promo_cost_currency(mdir), COUNT_OUTSIDE_COL: "0",
                "entity": promo_cost_entity(mdir, p["sku_id"].strip(), p["region"].strip())}
        have = {k: (r.get(k) or "").strip() for k in want}
        if have[COUNT_OUTSIDE_COL] == "":
            have[COUNT_OUTSIDE_COL] = "0"
        bad = [f"{k} {have[k]!r}（販促 {tag['measure']} からは {v!r}）" for k, v in want.items() if have[k] != v]
        if tag["version"] != (p.get("version") or "").strip():
            bad.append(f"印の版 {tag['version']!r}（販促 {tag['measure']} は {p.get('version')!r}）")
        if bad:
            raise CaseError(f"{where}：販促と合いません：{'、'.join(bad)}。販促に結ばれた費用で変えられるのは、週額"
                            "（変更・空欄＝未設定・0）と、行を除くことだけです")


def measure_launch_weeks(ws_dir: str, cid: str) -> Dict[str, str]:
    """{'sku:region': start_week of channel_launch} of the case's measure log (empty without one)."""
    p = os.path.join(case_dir(ws_dir, cid), "model", MEASURE_LOG)
    if not os.path.exists(p):
        return {}
    _f, rows, _t, _b = _read_rows(p)
    return {f"{(r.get('sku_id') or '').strip()}:{(r.get('region') or '').strip()}": (r.get("start_week") or "").strip()
            for r in rows if (r.get("measure_kind") or "").strip() == "channel_launch"}


def set_entry_plan(ws_dir: str, cid: str, plan_file: str) -> dict:
    """Place an entry plan file (market_entry_plan.csv) in the case, then regenerate the demand."""
    _guard_not_running(ws_dir, cid)
    if not os.path.exists(plan_file):
        raise CaseError(f"{plan_file} がありません")
    mdir = os.path.join(case_dir(ws_dir, cid), "model")
    dst = os.path.join(mdir, ENTRY_PLAN)
    old = open(dst, "rb").read() if os.path.exists(dst) else None
    shutil.copyfile(plan_file, dst)
    try:
        log = regenerate_demand(ws_dir, cid)
    except CaseError:
        if old is None:
            os.remove(dst)
        else:
            open(dst, "wb").write(old)
        raise
    _record_change(ws_dir, cid, "entry_plan", {"file": os.path.abspath(plan_file),
                                                "sha256": _sha256_file(dst), "total_lots": log["total_lots"]})
    return log


def set_launch_week(ws_dir: str, cid: str, sku: str, region: str, week: str) -> dict:
    """(a) one key's launch_week in the entry plan; regenerate the demand."""
    _guard_not_running(ws_dir, cid)
    week = _check_week(week, "launch_week")
    p = os.path.join(case_dir(ws_dir, cid), "model", ENTRY_PLAN)
    fields, rows, term, bom = _read_rows(p)
    hit = [r for r in rows if r.get("sku_id", "").strip() == sku and r.get("region", "").strip() == region]
    if len(hit) != 1:
        keys = sorted(f"{r.get('sku_id')}:{r.get('region')}" for r in rows)
        raise CaseError(f"{p}: 鍵 {sku}:{region} の行が {len(hit)} 行です（1 行のはず）。今ある鍵：{keys}")
    old_bytes = open(p, "rb").read()
    old = hit[0]["launch_week"]
    hit[0]["launch_week"] = week
    _write_rows(p, fields, rows, term, bom)
    try:
        log = regenerate_demand(ws_dir, cid)
    except CaseError:
        open(p, "wb").write(old_bytes)
        regenerate_demand(ws_dir, cid)
        raise
    _record_change(ws_dir, cid, "launch_week", {"key": f"{sku}:{region}", "from": old, "to": week,
                                                 "total_lots": log["total_lots"]})
    return log


def _hypothesis_values(changes: dict) -> dict:
    """Checked text values per entry-plan column (到達点 5). steady / ramp_weeks: integers >= 0; ramp_ratio: a
    number >= 0 (kept as written, e.g. '1.0'); launch_week: a week label; the two notes: any text."""
    out = {}
    for k, v in changes.items():
        if v is None:
            continue
        if k not in HYPOTHESIS_COLS:
            raise CaseError(f"{k} は需要の仮説の列ではありません（{sorted(HYPOTHESIS_COLS)}）")
        col = HYPOTHESIS_COLS[k]
        t = str(v).strip()
        if k in ("steady", "ramp_weeks"):
            try:
                d = Decimal(t)
            except InvalidOperation:
                raise CaseError(f"{col}={v!r} は数ではありません（0 以上の整数）")
            if d < 0 or d != d.to_integral_value():
                raise CaseError(f"{col}={v!r} は 0 以上の整数にしてください")
            t = str(int(d))
        elif k == "ramp_ratio":
            try:
                d = Decimal(t)
            except InvalidOperation:
                raise CaseError(f"ramp_ratio={v!r} は数ではありません（0 以上の数、例 1.0）")
            if d < 0 or not d.is_finite():
                raise CaseError(f"ramp_ratio={v!r} は 0 以上の数にしてください")
        elif k == "launch_week":
            t = _check_week(t, "launch_week")
        out[col] = t
    return out


def _entry_row(p: str, rows, sku: str, region: str) -> dict:
    hit = [r for r in rows if r.get("sku_id", "").strip() == sku and r.get("region", "").strip() == region]
    if len(hit) != 1:
        keys = sorted(f"{r.get('sku_id')}:{r.get('region')}" for r in rows)
        raise CaseError(f"{p}: 鍵 {sku}:{region} の行が {len(hit)} 行です（1 行のはず）。今ある鍵：{keys}")
    return hit[0]


def _same_value(col: str, a: str, b: str) -> bool:
    if col in NOTE_COLS or col == "launch_week":
        return (a or "").strip() == (b or "").strip()
    try:
        return Decimal((a or "").strip()) == Decimal((b or "").strip())
    except InvalidOperation:
        return (a or "").strip() == (b or "").strip()


def set_demand_hypothesis(ws_dir: str, cid: str, sku: str, region: str, **changes) -> dict:
    """到達点 5: change only the given columns of one key of the entry plan (launch_week, steady, ramp_weeks,
    ramp_ratio, basis_note, promotion_note). When a number (or the launch week) changes the demand is
    regenerated; a change of the two text columns only does not touch the demand, and the case stays 済み
    (the text columns are not part of the run's inputs, see input_hashes). Stops when the key is not one row,
    a value is wrong, or nothing changes. The change (before / after) is recorded in case.json."""
    _guard_not_running(ws_dir, cid)
    vals = _hypothesis_values(changes)
    if not vals:
        raise CaseError("変える値がありません（launch_week・steady・ramp_weeks・ramp_ratio・basis_note・promotion_note）")
    p = os.path.join(case_dir(ws_dir, cid), "model", ENTRY_PLAN)
    fields, rows, term, bom = _read_rows(p)
    for col in vals:
        if col not in fields:
            raise CaseError(f"{p}: 列 {col} がありません")
    row = _entry_row(p, rows, sku, region)
    diff = {col: [row.get(col, ""), v] for col, v in vals.items() if not _same_value(col, row.get(col, ""), v)}
    if not diff:
        raise CaseError(f"鍵 {sku}:{region} の値は今と同じです（変える値がありません）")
    numbers = [c for c in diff if c not in NOTE_COLS]
    old_bytes = open(p, "rb").read()
    for col, (_a, b) in diff.items():
        row[col] = b
    _write_rows(p, fields, rows, term, bom)
    log = None
    if numbers:
        try:
            log = regenerate_demand(ws_dir, cid)
        except CaseError:
            open(p, "wb").write(old_bytes)
            regenerate_demand(ws_dir, cid)
            raise
    _record_change(ws_dir, cid, "demand_hypothesis",
                   {"key": f"{sku}:{region}", "changes": diff, "demand_regenerated": bool(numbers),
                    **({"total_lots": log["total_lots"]} if log else {})})
    return {"key": f"{sku}:{region}", "changes": diff, "demand_regenerated": bool(numbers),
            "total_lots": log["total_lots"] if log else None}


def preview_demand_change(ws_dir: str, cid: str, sku: str, region: str, **changes) -> dict:
    """到達点 5: the demand of the key after the change, without writing anything (tool 1's own functions).
    {"weeks": [{"week", "before", "after", "diff"}] (weeks whose demand changes), "total_before", "total_after",
    "total_diff" (the key), "all_before", "all_after" (every key), "numbers_changed", "reason"}. With total_diff 0 after a change of the numbers, "reason" says why
    (e.g. rounding: '3 × 0.6 ＝ 1.8 → 2')."""
    import sys
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from tools import gen_demand_from_entry_plan as G
    vals = _hypothesis_values(changes)
    ws = open_workspace(ws_dir)
    mdir = os.path.join(case_dir(ws_dir, cid), "model")
    try:
        rows, _raw, path = G.read_plan(mdir)
    except G.EntryPlanError as e:
        raise CaseError(str(e))
    hit = [r for r in rows if r["sku_id"] == sku and r["region"] == region]
    if len(hit) != 1:
        raise CaseError(f"鍵 {sku}:{region} の行が {len(hit)} 行です（1 行のはず）")
    old = hit[0]
    new = dict(old)
    if "launch_week" in vals:
        new["launch_week"] = vals["launch_week"]
    if "steady_lots_per_week" in vals:
        new["steady"] = int(vals["steady_lots_per_week"])
    if "ramp_weeks" in vals:
        new["ramp_weeks"] = int(vals["ramp_weeks"])
    if "ramp_ratio" in vals:
        new["ramp_ratio"] = Decimal(vals["ramp_ratio"])
    weeks = G.week_range(ws["demand_period"]["start"], ws["demand_period"]["end"])
    try:
        before = {(s, g, w): q for s, g, w, q in G.generate(rows, weeks, path)}
        after = {(s, g, w): q for s, g, w, q in G.generate([new if r is old else r for r in rows], weeks, path)}
    except G.EntryPlanError as e:
        raise CaseError(str(e))
    wk = [{"week": w, "before": before[(sku, region, w)], "after": after[(sku, region, w)],
           "diff": after[(sku, region, w)] - before[(sku, region, w)]} for w in weeks
          if after[(sku, region, w)] != before[(sku, region, w)]]
    tb = sum(v for (s, g, _w), v in before.items() if (s, g) == (sku, region))
    ta = sum(v for (s, g, _w), v in after.items() if (s, g) == (sku, region))
    ab, aa = sum(before.values()), sum(after.values())
    numbers = any(new[k] != old[k] for k in ("launch_week", "steady", "ramp_weeks", "ramp_ratio"))
    reason = ""
    if numbers and ta == tb and not wk:
        parts = []
        if new["ramp_ratio"] != old["ramp_ratio"] or new["steady"] != old["steady"]:
            for lab, r in (("今", old), ("変えた後", new)):
                x = Decimal(r["steady"]) * r["ramp_ratio"]
                parts.append(f"{lab} {r['steady']} × {r['ramp_ratio']} ＝ {x.normalize():f} → {G.round_half_up(x)}")
        reason = "四捨五入で需要は変わらない（立ち上がりの週：" + "、".join(parts) + "）" if parts else             "需要は変わらない（週別の需要が今と同じ）"
    elif numbers and ta == tb:
        reason = "合計は同じ（週の配置だけが変わる）"
    return {"key": f"{sku}:{region}", "weeks": wk, "total_before": tb, "total_after": ta, "total_diff": ta - tb,
            "all_before": ab, "all_after": aa, "numbers_changed": numbers, "reason": reason}


def entry_notes(ws_dir: str, cid: str) -> Dict[str, dict]:
    """{'sku:region': {'basis_note': …, 'promotion_note': …}} of the case's entry plan (empty without one)."""
    p = os.path.join(case_dir(ws_dir, cid), "model", ENTRY_PLAN)
    if not os.path.exists(p):
        return {}
    _f, rows, _t, _b = _read_rows(p)
    return {f"{r.get('sku_id', '').strip()}:{r.get('region', '').strip()}": {c: (r.get(c) or "").strip()
                                                                           for c in NOTE_COLS} for r in rows}


def _entry_plan_digest(path: str) -> str:
    """The entry plan's hash without the text columns (basis_note, promotion_note): changing only the text
    does not change the run's inputs (到達点 5 A0-3). Prefixed so it is never mistaken for a file sha256."""
    _f, rows, _t, _b = _read_rows(path)
    fields = [c for c in _f if c not in NOTE_COLS]
    body = json.dumps([fields] + [[(r.get(c) or "") for c in fields] for r in rows], ensure_ascii=False)
    return "nonote:" + hashlib.sha256(body.encode("utf-8")).hexdigest()


def _capacity_rows_for(p: str, rows, sku: str, node: Optional[str]):
    mine = [r for r in rows if r.get("sku_id", "").strip() == sku]
    if not mine:
        raise CaseError(f"{p}: SKU {sku} の行がありません。今ある SKU：{sorted({r.get('sku_id') for r in rows})}")
    nodes = sorted({r.get("node_name", "").strip() for r in mine})
    if node is None:
        if len(nodes) != 1:
            raise CaseError(f"{p}: SKU {sku} の工場が {nodes} の {len(nodes)} つです。直し方：工場を指定する")
        node = nodes[0]
    sel = [r for r in mine if r.get("node_name", "").strip() == node]
    if not sel:
        raise CaseError(f"{p}: SKU {sku}・工場 {node} の行がありません（今ある工場：{nodes}）")
    return sel, node


def set_planned_output(ws_dir: str, cid: str, sku: str, cap_soft, node: Optional[str] = None,
                       from_week: Optional[str] = None, to_week: Optional[str] = None) -> dict:
    """(b) the SKU's planned output: cap_soft of every row of the SKU's factory (warm-up rows included), or only
    of the rows from_week..to_week (both ends included; 段 4). The rows outside the range are not touched.
    Stops if the value exceeds max_supply on a changed row, or if from_week / to_week is not a week of the rows."""
    _guard_not_running(ws_dir, cid)
    p = os.path.join(case_dir(ws_dir, cid), "model", CAPACITY)
    fields, rows, term, bom = _read_rows(p)
    val = _num_text(cap_soft, "cap_soft")
    sel, node = _capacity_rows_for(p, rows, sku, node)
    sel, rng = _select_weeks(p, sel, sku, node, from_week, to_week)
    gov = calendar_weeks(ws_dir, cid, sku, node) & {r["week"].strip() for r in sel}
    if gov:
        raise CaseError(f"SKU {sku}・工場 {node} の計画値は操業カレンダーのシフトで決まります（{len(gov)} 週、"
                        f"例 {sorted(gov)[0]}。cap_soft は計画の読み込みでシフトから作り直される）。"
                        "直し方：「シフト…」（CLI は set … shifts）でシフトの数を変える")
    for c in ("max_supply", "cap_soft"):
        if c not in fields:
            raise CaseError(f"{p}: 列 {c} がありません")
    over = []
    for r in sel:
        ms = r["max_supply"].strip()
        if ms != "" and Decimal(val) > Decimal(ms):
            over.append(f"{r['week']}（max_supply {ms}）")
    if over:
        raise CaseError(f"{p}: SKU {sku}・工場 {node} の cap_soft={val} が max_supply を超える週があります："
                        f"{over[:5]}{' …' if len(over) > 5 else ''}（{len(over)} 週）。直し方：cap_soft を "
                        "max_supply 以下にするか、max_supply と cap_soft の組を変える")
    old = sorted({r["cap_soft"] for r in sel})
    for r in sel:
        r["cap_soft"] = val
    _write_rows(p, fields, rows, term, bom)
    _record_change(ws_dir, cid, "planned_output", {"sku": sku, "node": node, "cap_soft_from": old,
                                                    "cap_soft_to": val, "rows": len(sel),
                                                    "weeks": list(rng) if rng else "all"})
    return {"sku": sku, "node": node, "rows": len(sel), "cap_soft": val, "weeks": list(rng) if rng else "all"}


def _select_weeks(p: str, sel: List[dict], sku: str, node: str, from_week, to_week):
    """The rows of from_week..to_week (both ends included); all rows when both are omitted. Stops if only one end is
    given, an end is not a week of the rows, or the range is reversed."""
    if (from_week is None) != (to_week is None):
        raise CaseError("週の範囲は from_week と to_week の両方を指定してください（省略すると全週）")
    if from_week is None:
        return sel, None
    a, b = _check_week(from_week, "from_week"), _check_week(to_week, "to_week")
    weeks = sorted({r["week"].strip() for r in sel})
    missing = [w for w in (a, b) if w not in weeks]
    if missing:
        raise CaseError(f"{p}: SKU {sku}・工場 {node} の行に週 {missing} がありません（行の週は {weeks[0]}〜{weeks[-1]}）。"
                        "直し方：行のある週を指定する")
    if b < a:
        raise CaseError(f"週の範囲の終わり {b} が始まり {a} より前です")
    return [r for r in sel if a <= r["week"].strip() <= b], (a, b)


def calendar_weeks(ws_dir: str, cid: str, sku: str, node: str) -> set:
    """Weeks where the operating calendar decides the node's planned output (a row with shifts > 0)."""
    p = os.path.join(case_dir(ws_dir, cid), "model", OPCAL)
    if not os.path.exists(p):
        return set()
    _f, rows, _t, _b = _read_rows(p)
    out = set()
    for r in rows:
        if r.get("sku_id", "").strip() == sku and r.get("node_name", "").strip() == node:
            try:
                if int(str(r.get("shifts", "")).strip()) > 0:
                    out.add(r["week"].strip())
            except ValueError:
                pass
    return out


def set_shifts(ws_dir: str, cid: str, sku: str, node: str, shifts, from_week: Optional[str] = None,
               to_week: Optional[str] = None) -> dict:
    """段 4 A1: the number of shifts of the SKU x node in the copy's operating_calendar.csv (all weeks, or
    from_week..to_week, both ends included). 1..21. Weeks with 0 shifts (closed) are kept closed and returned.
    Stops when the model has no operating calendar or no row for the SKU x node (the file is never created)."""
    _guard_not_running(ws_dir, cid)
    p = os.path.join(case_dir(ws_dir, cid), "model", OPCAL)
    if not os.path.exists(p):
        raise CaseError(f"このモデルには操業カレンダー（{OPCAL}）がありません。シフトは変えられません。"
                        "直し方：計画の生産量は「生産量…」（cap_soft）で変える")
    fields, rows, term, bom = _read_rows(p)
    try:
        n = int(str(shifts).strip())
        if str(n) != str(shifts).strip():
            raise ValueError
    except ValueError:
        raise CaseError(f"shifts={shifts!r} は整数ではありません（1〜{MAX_SHIFTS}）")
    if not 1 <= n <= MAX_SHIFTS:
        raise CaseError(f"shifts={n} は 1〜{MAX_SHIFTS} の外です（0 は休業。休業はシフトの操作では作らない・消さない）")
    if not node:
        raise CaseError("工場（ノード）を指定してください")
    sel = [r for r in rows if r.get("sku_id", "").strip() == sku and r.get("node_name", "").strip() == node]
    if not sel:
        have = sorted({f"{r.get('sku_id')}@{r.get('node_name')}" for r in rows})
        raise CaseError(f"{p}: SKU {sku}・工場 {node} の行がありません（今ある行：{have}）")
    sel, rng = _select_weeks(p, sel, sku, node, from_week, to_week)
    closed = sorted(r["week"].strip() for r in sel if str(r.get("shifts", "")).strip() == "0")
    change = [r for r in sel if str(r.get("shifts", "")).strip() != "0"]
    old = sorted({r["shifts"].strip() for r in change}, key=lambda v: (len(v), v))
    for r in change:
        r["shifts"] = str(n)
    _write_rows(p, fields, rows, term, bom)
    _record_change(ws_dir, cid, "shifts", {"sku": sku, "node": node, "shifts_from": old, "shifts_to": str(n),
                                           "rows": len(change), "weeks": list(rng) if rng else "all",
                                           "closed_kept": closed})
    return {"sku": sku, "node": node, "rows": len(change), "shifts": n, "weeks": list(rng) if rng else "all",
            "closed_kept": closed}


def capacity_runs(rows: List[dict]) -> List[dict]:
    """Consecutive weeks with the same (max_supply, cap_soft), in week order: [{from, to, weeks, max_supply, cap_soft}]."""
    out = []
    for r in sorted(rows, key=lambda x: x["week"]):
        ms, cs = (r.get("max_supply") or "").strip(), (r.get("cap_soft") or "").strip()
        if out and (out[-1]["max_supply"], out[-1]["cap_soft"]) == (ms, cs):
            out[-1]["to"] = r["week"]
            out[-1]["weeks"] += 1
        else:
            out.append({"from": r["week"], "to": r["week"], "weeks": 1, "max_supply": ms, "cap_soft": cs})
    return out


def capacity_text(rows: List[dict]) -> str:
    """'13/11' when one pair, else '13/11・12（週で違う）' (never shown as one pair)."""
    ms = sorted({(r.get("max_supply") or "").strip() for r in rows}, key=lambda v: (len(v), v))
    cs = sorted({(r.get("cap_soft") or "").strip() for r in rows}, key=lambda v: (len(v), v))
    if len(ms) == 1 and len(cs) == 1:
        return f"{ms[0]}/{cs[0]}"
    return f"{'・'.join(ms)}/{'・'.join(cs)}（週で違う）"


def set_capacity(ws_dir: str, cid: str, sku: str, max_supply, cap_soft, node: Optional[str] = None) -> dict:
    """(c) the pair max_supply / cap_soft of every row of the SKU's factory."""
    _guard_not_running(ws_dir, cid)
    p = os.path.join(case_dir(ws_dir, cid), "model", CAPACITY)
    fields, rows, term, bom = _read_rows(p)
    ms, cs = _num_text(max_supply, "max_supply"), _num_text(cap_soft, "cap_soft")
    if Decimal(cs) > Decimal(ms):
        raise CaseError(f"cap_soft={cs} が max_supply={ms} を超えています。直し方：cap_soft ≦ max_supply にする")
    sel, node = _capacity_rows_for(p, rows, sku, node)
    old = sorted({(r["max_supply"], r["cap_soft"]) for r in sel})
    for r in sel:
        r["max_supply"], r["cap_soft"] = ms, cs
    _write_rows(p, fields, rows, term, bom)
    _record_change(ws_dir, cid, "capacity", {"sku": sku, "node": node, "from": [list(x) for x in old],
                                              "max_supply": ms, "cap_soft": cs, "rows": len(sel)})
    return {"sku": sku, "node": node, "rows": len(sel), "max_supply": ms, "cap_soft": cs}


def set_policy(ws_dir: str, cid: str, *, none: bool = False, allocation_file: str = None,
               policy_file: str = None, week_rule: str = None, knowledge_file: str = None,
               unallocated_note: str = None) -> dict:
    """(d) supply policy: none, or quantity quota + minimum supply files and the week rule."""
    _guard_not_running(ws_dir, cid)
    cdir = case_dir(ws_dir, cid)
    idir = os.path.join(cdir, "inputs")
    case = read_case(ws_dir, cid)
    for k in POLICY_FILES:                    # drop the old policy files
        old = (case["inputs"].get("policy") or {}).get(k)
        if old and os.path.exists(os.path.join(cdir, old)):
            os.remove(os.path.join(cdir, old))
    if none:
        if any([allocation_file, policy_file, week_rule, knowledge_file, unallocated_note]):
            raise CaseError("方針なし（--none）とファイルは一緒に指定できません")
        case["inputs"]["policy"] = None
    else:
        import sys
        if REPO not in sys.path:
            sys.path.insert(0, REPO)
        from wom.allocation.upper_demand_plan import WEEK_RULES, CAPACITY_RULE
        if not allocation_file:
            raise CaseError("数量枠のファイル（--allocation-file）がありません。方針をやめるなら --none")
        if not week_rule:
            raise CaseError(f"週の規則（--week-rule）がありません。選べる規則：{sorted(WEEK_RULES)}")
        if week_rule not in WEEK_RULES:
            raise CaseError(f"week_rule={week_rule!r} は使えません。選べる規則：{sorted(WEEK_RULES)}")
        if policy_file and week_rule != CAPACITY_RULE:
            raise CaseError(f"最低供給量のファイルは週の規則 {CAPACITY_RULE} と一緒にだけ使えます"
                            f"（今 {week_rule}）")
        pol = {"week_rule": week_rule, "unallocated_note": unallocated_note}
        for k, src in (("allocation_file", allocation_file), ("policy_file", policy_file),
                       ("knowledge_file", knowledge_file)):
            if src:
                if not os.path.exists(src):
                    raise CaseError(f"{src} がありません（{k}）")
                dst = os.path.join(idir, os.path.basename(src))
                shutil.copyfile(src, dst)
                pol[k] = os.path.relpath(dst, cdir).replace("\\", "/")
            else:
                pol[k] = None
        case["inputs"]["policy"] = pol
    case.setdefault("changes", []).append({"at": _now(), "what": "policy", "policy": case["inputs"]["policy"]})
    write_case(ws_dir, cid, case)
    return case["inputs"]["policy"]


def _fixed_cost_checked(rows: List[dict]) -> List[dict]:
    """The rows of the cost premises, checked and normalized (FIXED_COST_COLS + the optional columns)."""
    out = []
    seen = set()
    for i, r in enumerate(rows, start=1):
        miss = [c for c in FIXED_COST_COLS if c not in r]
        if miss:
            raise CaseError(f"費用の前提の {i} 行目：列が足りません {miss}（列は {FIXED_COST_COLS}）")
        x = {c: (r.get(c) or "").strip() for c in FIXED_COST_COLS}
        for c in ("cost_item", "entity", "currency"):
            if not x[c]:
                raise CaseError(f"費用の前提の {i} 行目：{c} が空欄です")
        _check_week(x["paid_start_week"], f"{i} 行目の paid_start_week")
        _check_week(x["paid_end_week"], f"{i} 行目の paid_end_week")
        if x["weekly_amount"] != "":
            x["weekly_amount"] = _num_text(x["weekly_amount"], f"{i} 行目の weekly_amount")
        x[COUNT_OUTSIDE_COL] = (r.get(COUNT_OUTSIDE_COL) or "").strip()
        x[DISPLAY_COL] = (r.get(DISPLAY_COL) or "").strip()
        x[PAYMENT_WEEK_COL] = (r.get(PAYMENT_WEEK_COL) or "").strip()
        if x[PAYMENT_WEEK_COL]:
            _check_week(x[PAYMENT_WEEK_COL], f"{i} 行目の {PAYMENT_WEEK_COL}")
        if x[COUNT_OUTSIDE_COL] not in ("", "0", "1"):
            raise CaseError(f"費用の前提の {i} 行目：{COUNT_OUTSIDE_COL}={x[COUNT_OUTSIDE_COL]!r} は 0・1・空欄"
                            "（空欄は 0 ＝ 報告期間だけを数える）")
        if x["cost_item"] in seen:
            raise CaseError(f"費用の前提：cost_item {x['cost_item']} が重複しています")
        seen.add(x["cost_item"])
        out.append(x)
    return out


def _write_fixed_cost(cdir: str, case: dict, out: List[dict]) -> Optional[str]:
    """Write the cost premises of the case (case["inputs"]["fixed_cost"] is set; the caller writes case.json).
    No rows: the file is removed and the case has no cost premises (段 D5: the last promo cost row taken out)."""
    dst = os.path.join(cdir, "inputs", FIXED_COST_FILE)
    fc = (case.get("inputs") or {}).get("fixed_cost")
    if fc:
        dst = os.path.join(cdir, fc)
    if not out:
        if os.path.exists(dst):
            os.remove(dst)
        case["inputs"]["fixed_cost"] = None
        return None
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    cols = FIXED_COST_COLS + [c for c in OPTIONAL_COST_COLS + FINANCE_COST_COLS if any(x.get(c) for x in out)]
    _write_rows(dst, cols, out, "\n", False)
    case["inputs"]["fixed_cost"] = os.path.relpath(dst, cdir).replace("\\", "/")
    return dst


def set_fixed_cost(ws_dir: str, cid: str, *, file: str = None, side: str = None, rows: List[dict] = None,
                   clear: bool = False) -> Optional[str]:
    """(e) cost premises (channel weekly fixed cost). Either rows (FIXED_COST_COLS), or a comparison
    table of tool 2 (column case base/alt) and the side to take. weekly_amount blank = 未設定.
    段 D5: a row tied to a promotion (promo_add: code / measure_log_promo tag) must match its promotion
    (check_promo_cost_rows); only its weekly amount can change, or the row be taken out. A changed amount is kept in
    the history (before and after) and the note says the conversion text is of that time."""
    _guard_not_running(ws_dir, cid)
    cdir = case_dir(ws_dir, cid)
    dst = os.path.join(cdir, "inputs", FIXED_COST_FILE)
    case = read_case(ws_dir, cid)
    if clear:
        gone = [r for r in read_fixed_cost(ws_dir, cid) if is_promo_cost_row(r)]
        if os.path.exists(dst):
            os.remove(dst)
        case["inputs"]["fixed_cost"] = None
        rec = {"at": _now(), "what": "fixed_cost", "cleared": True}
        if gone:
            rec["promo_cost_removed"] = gone                       # 段 D5: the full text stays in the history
        case.setdefault("changes", []).append(rec)
        write_case(ws_dir, cid, case)
        return None
    if file:
        fields, src_rows, _t, _b = _read_rows(file)
        if "case" in fields:
            if side not in ("base", "alt"):
                raise CaseError(f"{file} は 2 案の表（case 列あり）です。直し方：side に base か alt を指定する")
            src_rows = [r for r in src_rows if r["case"].strip() == side]
            if not src_rows:
                raise CaseError(f"{file}: case={side} の行がありません")
        rows = src_rows
    if not rows:
        raise CaseError("費用の前提の行がありません")
    out = _fixed_cost_checked(rows)
    keep = {r["cost_item"]: r.get(PAYMENT_WEEK_COL, "") for r in read_fixed_cost(ws_dir, cid)}
    for r, x in zip(rows, out):
        if PAYMENT_WEEK_COL not in r:          # a row without the column keeps the payment week it had
            x[PAYMENT_WEEK_COL] = keep.get(x["cost_item"], "")
    promo_changes = []
    if any(is_promo_cost_row(x) for x in out):
        mdir = os.path.join(cdir, "model")
        log_rows = _read_rows(os.path.join(mdir, MEASURE_LOG))[1] if os.path.exists(os.path.join(mdir, MEASURE_LOG)) else []
        check_promo_cost_rows(mdir, out, log_rows)
    before = {r["cost_item"]: r for r in read_fixed_cost(ws_dir, cid) if is_promo_cost_row(r)}
    for x in out:
        b = before.get(x["cost_item"])
        if b is not None and b["weekly_amount"] != x["weekly_amount"]:
            if PROMO_COST_EDITED not in x["note"]:
                x["note"] = f"{x['note']}; {PROMO_COST_EDITED}"
            promo_changes.append({"cost_item": x["cost_item"], "weekly_amount": [b["weekly_amount"], x["weekly_amount"]]})
    gone = [b for k, b in before.items() if k not in {x["cost_item"] for x in out}]
    dst = _write_fixed_cost(cdir, case, out)
    rec = {"at": _now(), "what": "fixed_cost", "rows": out}
    if promo_changes:
        rec["promo_cost_amounts"] = promo_changes
    if gone:
        rec["promo_cost_removed"] = gone
    case.setdefault("changes", []).append(rec)
    write_case(ws_dir, cid, case)
    return dst


# ── 財務層 第 1 段：資金の比較の入力（支払週・資金の前提）。どちらも実行の hash・比較の hash に入らない ─────────
def set_payment_week(ws_dir: str, cid: str, cost_item: str, week: str) -> dict:
    """The week the total of one cost row is paid once (blank = 未設定: the cash of the case is not computed).
    Recorded in the history (before and after). {"cost_item", "before", "after"}."""
    rows = read_fixed_cost(ws_dir, cid)
    hit = [r for r in rows if r["cost_item"] == cost_item]
    if not hit:
        raise CaseError(f"案 {cid} に費目 {cost_item} の費用の行がありません")
    week = (week or "").strip()
    if week:
        _check_week(week, "支払週")
    before = hit[0].get(PAYMENT_WEEK_COL, "")
    if before == week:
        return {"cost_item": cost_item, "before": before, "after": week, "changed": False}
    hit[0][PAYMENT_WEEK_COL] = week
    out = _fixed_cost_checked(rows)
    case = read_case(ws_dir, cid)
    _write_fixed_cost(case_dir(ws_dir, cid), case, out)
    case.setdefault("changes", []).append({"at": _now(), "what": "payment_week", "cost_item": cost_item,
                                           "before": before, "after": week})
    write_case(ws_dir, cid, case)
    return {"cost_item": cost_item, "before": before, "after": week, "changed": True}


def finance_params_path(ws_dir: str, cid: str) -> str:
    return os.path.join(case_dir(ws_dir, cid), "inputs", FINANCE_PARAMS_FILE)


def read_finance_params(ws_dir: str, cid: str) -> List[dict]:
    """The rows of the case's cash premises ([] without the file)."""
    from wom.finance import params as FP
    p = finance_params_path(ws_dir, cid)
    return FP.read_rows(p) if os.path.exists(p) else []


def set_finance_params(ws_dir: str, cid: str, updates: List[dict], remove: List[str] = ()) -> dict:
    """Set (or take out) rows of the case's cash premises: each update is {key, value, nature, source, reason}.
    All rows are checked (wom.finance.params.check_rows); nothing is written on an error. The history keeps the
    rows before and after for every changed key. {"changed": [{"key", "before", "after"}]}."""
    from wom.finance import FinanceError
    from wom.finance import params as FP
    cur = read_finance_params(ws_dir, cid)
    by = {r["key"]: dict(r) for r in cur}
    order = [r["key"] for r in cur]
    for k in remove:
        if k not in by:
            raise CaseError(f"案 {cid} の資金の前提に {k} はありません")
    changed = []
    for k in remove:
        changed.append({"key": k, "before": by.pop(k), "after": None})
        order.remove(k)
    for u in updates:
        k = (u.get("key") or "").strip()
        row = {c: str(u.get(c, "") if u.get(c) is not None else "").strip() for c in FP.COLS}
        row["key"] = k
        b = by.get(k)
        if b is not None and all(b.get(c, "") == row[c] for c in FP.COLS):
            continue
        changed.append({"key": k, "before": b, "after": row})
        by[k] = row
        if k not in order:
            order.append(k)
    rows = [by[k] for k in order]
    try:
        checked = FP.check_rows(rows)
    except FinanceError as e:
        raise CaseError(f"案 {cid} の資金の前提：{e}")
    if not changed:
        return {"changed": []}
    FP.write_rows(finance_params_path(ws_dir, cid), checked)
    after = {r["key"]: r for r in checked}
    for c in changed:
        if c["after"] is not None:
            c["after"] = after[c["key"]]
    _record_change(ws_dir, cid, "finance_params", {"changes": changed})
    return {"changed": changed}


# ── hash と状態 ─────────────────────────────────────────────────────────
def input_hashes(ws_dir: str, cid: str) -> Dict[str, str]:
    """sha256 of every file that the run reads: model/ (all files) and the policy files in inputs/.
    The cost premises (inputs/fixed_cost.csv) are read only by the comparison and are not included."""
    cdir = case_dir(ws_dir, cid)
    out = {}
    mdir = os.path.join(cdir, "model")
    for root, _dirs, files in os.walk(mdir):
        for fn in files:
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, cdir).replace("\\", "/")
            if rel == f"model/{MEASURE_TRACE}":
                # 段 D1: derived from the measure log (hashed) and the demand period; it holds absolute paths.
                # The run's demand stage checks that it matches the log.
                continue
            # 到達点 5 A0-3: the entry plan without its text columns; every other file as a whole
            out[rel] = _entry_plan_digest(p) if rel == f"model/{ENTRY_PLAN}" else _sha256_file(p)
    case = read_case(ws_dir, cid)
    pol = case["inputs"].get("policy") or {}
    for k in POLICY_FILES:
        rel = pol.get(k)
        if rel:
            p = os.path.join(cdir, rel)
            out[rel] = _sha256_file(p) if os.path.exists(p) else "missing"
    out["(policy)"] = hashlib.sha256(json.dumps(pol, sort_keys=True, ensure_ascii=False)
                                     .encode("utf-8")).hexdigest()
    return dict(sorted(out.items()))


def fixed_cost_hash(ws_dir: str, cid: str) -> Optional[str]:
    """sha256 of the case's cost premises (inputs/fixed_cost.csv), None without one. Not part of the run hash:
    the comparison records it, so a change of the cost premises asks for comparing again (段 3 B3-2)."""
    fc = (read_case(ws_dir, cid).get("inputs") or {}).get("fixed_cost")
    p = os.path.join(case_dir(ws_dir, cid), fc) if fc else None
    if not (p and os.path.exists(p)):
        return None
    fields, rows, term, bom = _read_rows(p)
    if PAYMENT_WEEK_COL not in fields:
        return _sha256_file(p)
    # 財務層 第 1 段：支払週は資金の比較だけが読む。比較の hash は支払週の列を除いた内容（列が無いファイルと同じ）
    keep = [f for f in fields if f != PAYMENT_WEEK_COL]
    buf = io.StringIO(newline="")
    wr = csv.DictWriter(buf, fieldnames=keep, lineterminator=term)
    wr.writeheader()
    for r in rows:
        wr.writerow({k: r.get(k, "") for k in keep})
    data = (b"\xef\xbb\xbf" if bom else b"") + buf.getvalue().encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def changed_files(ws_dir: str, cid: str) -> List[str]:
    run = read_case(ws_dir, cid).get("run") or {}
    then = run.get("input_hashes") or {}
    now = input_hashes(ws_dir, cid)
    ep = f"model/{ENTRY_PLAN}"
    out = []
    for k in set(then) | set(now):
        if then.get(k) == now.get(k):
            continue
        # a run recorded before 到達点 5 holds the entry plan's file sha256: unchanged if the file is the same
        if k == ep and then.get(k) and not str(then[k]).startswith("nonote:") and \
                then[k] == _sha256_file(os.path.join(case_dir(ws_dir, cid), ep)):
            continue
        out.append(k)
    return sorted(out)


def status(ws_dir: str, cid: str) -> dict:
    """{"state": …, "reason": …, "changed_files": […]} -- derived from the run record and the hashes."""
    run = read_case(ws_dir, cid).get("run")
    if not run:
        return {"state": ST_NOT_RUN, "reason": "", "changed_files": []}
    st = run.get("state")
    if st == ST_RUNNING:
        return {"state": ST_RUNNING, "reason": run.get("stage", ""), "changed_files": []}
    ch = changed_files(ws_dir, cid)
    if ch:
        return {"state": ST_CHANGED, "reason": f"実行の後に入力が変わった。実行し直す（{', '.join(ch[:6])}"
                f"{' …' if len(ch) > 6 else ''}）", "changed_files": ch, "last_state": st}
    return {"state": st, "reason": run.get("reason", ""), "changed_files": []}


# ── 入力の要点・一覧 ─────────────────────────────────────────────────────
def input_summary(ws_dir: str, cid: str) -> dict:
    cdir = case_dir(ws_dir, cid)
    s = {"launch_week": {}, "capacity": {}, "policy": None, "fixed_cost": []}
    ep = os.path.join(cdir, "model", ENTRY_PLAN)
    if os.path.exists(ep):
        _f, rows, _t, _b = _read_rows(ep)
        s["launch_week"] = {f"{r['sku_id'].strip()}:{r['region'].strip()}": r["launch_week"].strip() for r in rows}
    else:       # 段 D1: a case with a measure log shows the start week of its channel_launch rows
        s["launch_week"] = measure_launch_weeks(ws_dir, cid)
    _f, rows, _t, _b = _read_rows(os.path.join(cdir, "model", CAPACITY))
    by = {}
    for r in rows:
        k = f"{r['sku_id'].strip()}@{r['node_name'].strip()}"
        by.setdefault(k, []).append(r)
    s["capacity"] = {k: capacity_text(v) for k, v in sorted(by.items())}
    case = read_case(ws_dir, cid)
    pol = case["inputs"].get("policy")
    if pol:
        s["policy"] = {"allocation": os.path.basename(pol.get("allocation_file") or ""),
                       "min_supply": os.path.basename(pol.get("policy_file") or "") or None,
                       "week_rule": pol.get("week_rule")}
    fc = case["inputs"].get("fixed_cost")
    if fc and os.path.exists(os.path.join(cdir, fc)):
        _f, rows, _t, _b = _read_rows(os.path.join(cdir, fc))
        s["fixed_cost"] = [{"cost_item": r["cost_item"], "paid": f"{r['paid_start_week']}〜{r['paid_end_week']}",
                            "weekly_amount": r["weekly_amount"] if r["weekly_amount"] != "" else "未設定",
                            "count_outside_report": (r.get(COUNT_OUTSIDE_COL) or "").strip() == "1",
                            "display_name": (r.get(DISPLAY_COL) or "").strip() or r["cost_item"]}
                           for r in rows]
    return s


def list_cases(ws_dir: str) -> List[dict]:
    """One row per case: id, name, parent, input summary, state and (done cases) the result summary.
    Results of a case whose inputs changed after the run are not shown (design §2.2 rule 1)."""
    out = []
    for cid in case_ids(ws_dir):
        case = read_case(ws_dir, cid)
        st = status(ws_dir, cid)
        row = {"id": cid, "name": case["name"], "parent": case.get("parent"), "inputs": input_summary(ws_dir, cid),
               "state": st["state"], "reason": st["reason"], "result": None}
        run = case.get("run") or {}
        if st["state"] == ST_DONE:
            row["result"] = run.get("summary")
        out.append(row)
    return out


def format_list(rows: List[dict]) -> str:
    """The case table as text: only the inputs that differ between cases, then the results."""
    def varying(getter):
        keys = sorted({k for r in rows for k in getter(r)})
        return [k for k in keys if len({getter(r).get(k) for r in rows}) > 1]
    lw = varying(lambda r: r["inputs"]["launch_week"])
    cap = varying(lambda r: r["inputs"]["capacity"])
    head = ["id", "name", "parent"] + [f"launch {k}" for k in lw] + [f"cap {k}" for k in cap] + \
        ["policy", "deliveries", "unallocated", "backlog_end", "P0", "state"]
    lines = ["\t".join(head)]
    for r in rows:
        pol = r["inputs"]["policy"]
        res = r["result"] or {}
        def kv(d):
            return " ".join(f"{k}={v}" for k, v in sorted((d or {}).items()) if v) or "0"
        cells = [r["id"], r["name"], r["parent"] or "—"] + [r["inputs"]["launch_week"].get(k, "") for k in lw] + \
            [r["inputs"]["capacity"].get(k, "") for k in cap] + \
            [("なし" if not pol else f"{pol['allocation']}+{pol['min_supply'] or '-'}/{pol['week_rule']}")]
        if res:
            cells += [kv(res.get("deliveries_by_sku")),
                      ("—" if res.get("unallocated_by_key") is None else kv(res.get("unallocated_by_key"))),
                      kv(res.get("backlog_end_by_key")), f"{res.get('P0_report', 0):,.0f}"]
        else:
            cells += ["", "", "", ""]
        cells.append(r["state"] + (f"（{r['reason']}）" if r["reason"] and r["state"] != ST_DONE else ""))
        lines.append("\t".join(str(c) for c in cells))
    return "\n".join(lines)


# ── 需要の最初の案（需要計画 段 U1：M01 定常週販型） ─────────────────────────────────────────
# 画面の入力（製品 × 販路ごとの開店週・定常の週販・立ち上がり）から施策の記録の行を組み立て、copy_case →
# set_measure_log で案を作る。需要の計算は道具 B だけ（ここに別の計算の規則を作らない。値の検査も道具 B）。
# 案は、一時の作業（作業の外）で組み立ててから、作業の中の仮の名前（C 番号でない＝case_ids が数えない）に写し、
# 最後に一度の rename で C 番号にする。途中で止まっても、完成した案も、次の採番を妨げる残りも作らない。
# 書かない確認（preview_m01_case）と保存（create_m01_case）は、同じ組立（build_m01_case）を通る。
DEMAND_METHOD = "demand_method"                # case.json の inputs の下（複製で写る。実行の hash に入らない）
M01_METHOD = {"method_id": "M01", "version": "v1"}
M01_LABEL = "M01 定常週販型"
METHOD_TEXT_COLS = ("business", "reason", "assumptions")   # 後から直せるのはこの 3 つだけ（方式 ID・版は固定）
METHOD_TEXT_LABELS = {"business": "対象事業の説明", "reason": "選んだ理由", "assumptions": "根拠と仮定"}
VALUE_NATURES = ("観測", "推計", "仮定")       # 値の性質（施策の記録の evidence_class＝出典の種類とは別の軸）
# 出典の種類（施策の記録の evidence_class。区分は段 B の設計書 §3：一次・当事者・vendor・二次・仮定）の短い説明
EVIDENCE_LABELS = {"primary": "一次", "party": "当事者", "vendor": "業者", "secondary": "二次", "assumption": "仮定"}
EVIDENCE_NOTES = {"primary": "自分たちが直接取った記録・調査", "party": "取引先など、当事者の申告・資料",
                  "vendor": "売り手・調査会社などの業者の資料", "secondary": "ほかの資料からの引用・公表の統計",
                  "assumption": "資料が無く、仮に置いた値"}
# 段 U2：表の行の列（方式・M01・M02 の全列。確認印と入力の取り込みはこの全部を見る）
M02_VALUE_COLS = ("visits_per_week", "trial_rate", "purchase_rate_after_trial", "units_per_purchase_visit")
M02_NATURE_COLS = ("visits_nature", "trial_nature", "purchase_nature", "units_nature")
M02_ENTRY_COLS = M02_VALUE_COLS + M02_NATURE_COLS + ("scope",)
M01_ENTRY_COLS = ("method", "launch_week", "steady", "ramp_weeks", "ramp_ratio", "steady_nature", "ramp_nature",
                  "evidence_class", "note") + M02_ENTRY_COLS
METHOD_CHOICES = ("M01", "M02")                 # 組ごとに一方式（空欄は M01）
M02_METHOD = {"method_id": "M02", "version": "v1"}
M02_LABEL = "M02 来店・試用・購入型"
M02_HEADING = "試用経由モデル"
SCOPE_LABELS = {"trial_route_only": "試用経由の販売だけを評価する（部分評価）",
                "all_via_trial": "対象 SKU の購入はすべて試用経由（店舗全体の需要として使う。その仮定を記録）"}
SCOPE_SHORT = {"trial_route_only": "試用経由の部分評価", "all_via_trial": "すべて試用経由"}     # 要点の短い言い方
M02_VALUE_LABELS = {"visits_per_week": "来店件数／週", "trial_rate": "試用実施率", "purchase_rate_after_trial": "試用後購入率",
                    "units_per_purchase_visit": "購入来店 1 件当たり個数"}
M02_LOG_FILE_NOTE = "画面の M02 の入力から組み立てた方式の入力（一時ファイル。案の model/demand_method_inputs.csv に置いた）"
STRATEGY_CHANGE_LOG = "strategy_change_log.csv"   # wom.strategy.convert の変更記録（inputs/）
STRATEGY_TAG = "strategy_convert"                 # その費用の行の note の印
LOG_COLS = ["measure_id", "version", "p_type", "measure_kind", "sku_id", "region", "start_week", "end_week",
            "param_1", "param_2", "evidence_class", "basis_note"]
M01_LOG_FILE_NOTE = "画面の M01 の入力から組み立てた記録（一時ファイル。案の model/plan_measure_log.csv に置いた）"
_STAGE_PREFIX = "_new_"                        # 作業の中の仮の名前（C 番号でない）


def demand_key_order(ws_dir: str, cid: str) -> List[tuple]:
    """The products x markets of the case's demand CSV (the targets of the demand plan), in the order the new
    measure log is saved: the order in which each one first appears from the first week whose demand is not 0
    (tool B writes the weeks from there key by key in channel_launch row order, so the same order gives the same
    file); keys that never appear there follow in the order of their first row. Same input -> same order."""
    p = os.path.join(case_dir(ws_dir, cid), "model", DEMAND)
    _f, rows, _t, _b = _read_rows(p)
    if not rows:
        raise CaseError(f"{p}: 行がありません（需要計画の対象の製品 × 販路が決まりません）")
    nz = []
    for i, r in enumerate(rows, start=2):
        try:
            q = Decimal((r.get("quantity") or "").strip())
        except InvalidOperation:
            raise CaseError(f"{p} の {i} 行目：quantity={r.get('quantity')!r} は数値ではありません")
        if q != 0:
            nz.append(r["week"].strip())
    fw = min(nz) if nz else None
    order: List[tuple] = []
    for r in rows:
        k = (r["sku_id"].strip(), r["region"].strip())
        if (fw is None or r["week"].strip() >= fw) and k not in order:
            order.append(k)
    for r in rows:
        k = (r["sku_id"].strip(), r["region"].strip())
        if k not in order:
            order.append(k)
    return order


def entry_method(e: dict) -> str:
    """The method of one row of the table: M02, or M01 (blank = M01)."""
    return str((e or {}).get("method") or "").strip() or "M01"


def m02_input_id(key: tuple) -> str:
    return f"M02:{key[0]}:{key[1]}"


def m01_measure_id(role: str, key: tuple) -> str:
    """LAUNCH:<sku>:<region> / RAMP:<sku>:<region> -- unique and stable per product x market x role (not a version)."""
    return f"{role}:{key[0]}:{key[1]}"


def _basis_note(nature: str, note: str) -> str:
    return f"値の性質：{nature}" + (f"。{note}" if note else "")


def m01_log_rows(order: List[tuple], entries: Dict[tuple, dict]) -> List[dict]:
    """The measure log rows of the M01 inputs, in `order`: per product x market a channel_launch (open week, steady
    lots / week) and -- when the ramp weeks or ratio is given -- a launch_ramp from the open week. The values go in as
    typed (tool B checks them). The value's nature goes into basis_note; the source kind is evidence_class."""
    out = []
    for k in order:
        e = {c: str(entries[k].get(c) or "").strip() for c in M01_ENTRY_COLS}
        m02 = entry_method(e) == "M02"            # 段 U2：基本数量は方式の入力から（param_1 は空欄）
        out.append({"measure_id": m01_measure_id("LAUNCH", k), "version": "v1", "p_type": "place",
                    "measure_kind": "channel_launch", "sku_id": k[0], "region": k[1], "start_week": e["launch_week"],
                    "end_week": "", "param_1": "" if m02 else e["steady"], "param_2": "",
                    "evidence_class": e["evidence_class"],
                    "basis_note": (f"基本数量は方式の入力（{m02_input_id(k)}）から" + (f"。{e['note']}" if e["note"] else ""))
                    if m02 else _basis_note(e["steady_nature"], e["note"])})
        if e["ramp_weeks"] or e["ramp_ratio"]:
            out.append({"measure_id": m01_measure_id("RAMP", k), "version": "v1", "p_type": "promotion",
                        "measure_kind": "launch_ramp", "sku_id": k[0], "region": k[1], "start_week": e["launch_week"],
                        "end_week": "", "param_1": e["ramp_weeks"], "param_2": e["ramp_ratio"],
                        "evidence_class": e["evidence_class"], "basis_note": _basis_note(e["ramp_nature"], e["note"])})
    return out


def m02_input_rows(order: List[tuple], entries: Dict[tuple, dict]) -> List[dict]:
    """段 U2: the method input rows (demand_method_inputs.csv) of the M02 pairs, in `order`. Values as typed (tool B
    checks them); count_basis and base_meaning are fixed."""
    out = []
    for k in order:
        e = {c: str(entries[k].get(c) or "").strip() for c in M01_ENTRY_COLS}
        if entry_method(e) != "M02":
            continue
        out.append({"input_id": m02_input_id(k), "version": "v1", "method_id": "M02", "sku_id": k[0], "region": k[1],
                    **{c: e[c] for c in M02_VALUE_COLS + M02_NATURE_COLS}, "count_basis": "visit_count",
                    "base_meaning": "normal_time", "scope": e["scope"], "evidence_class": e["evidence_class"],
                    "basis_note": e["note"]})
    return out


def _write_inputs_file(path: str, rows: List[dict]) -> None:
    import sys
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from tools.gen_demand_from_measure_log import METHOD_INPUT_COLS
    with open(path, "w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=METHOD_INPUT_COLS, lineterminator="\n")
        wr.writeheader()
        for r in rows:
            wr.writerow({c: r.get(c, "") for c in METHOD_INPUT_COLS})


def method_base(ws_dir: str, cid: str) -> Optional[dict]:
    """段 U2: the M02 pairs' base calculation and rounding from the case's trace ({"sku:region": ...}), or None."""
    p = os.path.join(case_dir(ws_dir, cid), "model", MEASURE_TRACE)
    if not os.path.exists(p):
        return None
    return _read_json(p).get("method_base")


def steady_base(ws_dir: str, cid: str) -> Optional[dict]:
    """The M01 pairs whose steady lots / week are not integers: their rounding from the case's trace, or None."""
    p = os.path.join(case_dir(ws_dir, cid), "model", MEASURE_TRACE)
    if not os.path.exists(p):
        return None
    return _read_json(p).get("steady_base")


def initial_entries(ws_dir: str, parent: str) -> Dict[tuple, dict]:
    """段 U2: the table's first values from a parent made by U1 or later (inputs.demand_method): per product x market
    the method, the open week and ramp (channel_launch・launch_ramp of the measure log), the steady lots (M01) or the
    method input values (M02), the natures, source kind and note. Other parents: {} (the table starts blank)."""
    dm = demand_method(ws_dir, parent)
    if not dm or demand_source(ws_dir, parent) != SRC_MEASURE_LOG:
        return {}
    _f, rows, _p = read_measure_log(ws_dir, parent)
    mp = os.path.join(case_dir(ws_dir, parent), "model", METHOD_INPUTS)
    minp = {}
    if os.path.exists(mp):
        _mf, mrows, _t, _b = _read_rows(mp)
        minp = {((r.get("sku_id") or "").strip(), (r.get("region") or "").strip()): r for r in mrows}
    basis = {(b.get("sku_id"), b.get("region")): b for b in dm.get("basis") or []}
    out: Dict[tuple, dict] = {}
    for r in rows:
        k = ((r.get("sku_id") or "").strip(), (r.get("region") or "").strip())
        kind = (r.get("measure_kind") or "").strip()
        e = out.setdefault(k, {c: "" for c in M01_ENTRY_COLS})
        if kind == "channel_launch" and not e["launch_week"]:
            e["launch_week"] = (r.get("start_week") or "").strip()
            e["steady"] = (r.get("param_1") or "").strip()
            e["evidence_class"] = (r.get("evidence_class") or "").strip()
        elif kind == "launch_ramp" and not e["ramp_weeks"]:
            e["ramp_weeks"] = (r.get("param_1") or "").strip()
            e["ramp_ratio"] = (r.get("param_2") or "").strip()
    for k, e in out.items():
        b = basis.get(k) or {}
        e["method"] = "M02" if k in minp else "M01"
        for c in ("steady_nature", "ramp_nature", "evidence_class", "note"):
            if b.get(c):
                e[c] = b[c]
        if k in minp:
            m = minp[k]
            for c in M02_ENTRY_COLS:
                e[c] = (m.get(c) or "").strip()
            e["evidence_class"] = (m.get("evidence_class") or "").strip() or e["evidence_class"]
            e["note"] = (m.get("basis_note") or "").strip() or e["note"]
            e["steady"] = ""
    return out


def strategy_marks(ws_dir: str, cid: str) -> List[str]:
    """Where the case shows the conversion (wom.strategy.convert: demand rewritten outside the entry plan and the
    measure log): its change log in inputs/, cost rows with its tag, its change records."""
    cdir = case_dir(ws_dir, cid)
    out = []
    if os.path.exists(os.path.join(cdir, "inputs", STRATEGY_CHANGE_LOG)):
        out.append(f"inputs/{STRATEGY_CHANGE_LOG}")
    tagged = [r["cost_item"] for r in read_fixed_cost(ws_dir, cid) if (r.get("note") or "").startswith(STRATEGY_TAG)]
    if tagged:
        out.append(f"費用の前提の行 {tagged}（印 {STRATEGY_TAG}）")
    if any(c.get("what") == STRATEGY_TAG for c in read_case(ws_dir, cid).get("changes") or []):
        out.append(f"変更履歴 {STRATEGY_TAG}")
    return out


def m01_parent_check(ws_dir: str, parent: str) -> dict:
    """Stops (CaseError) when a M01 case cannot be made from `parent`: running; a demand source that stops (both an
    entry plan and a measure log); the conversion's marks (its demand change would be lost with its cost rows left);
    cost rows tied to a promotion (D5: the new log has no promotion, the rows would be left without one).
    Returns {"demand_source", "dropped": the parent's measure rows that the new case does not carry}."""
    _guard_not_running(ws_dir, parent)
    src = demand_source(ws_dir, parent)
    marks = strategy_marks(ws_dir, parent)
    if marks:
        raise CaseError(f"案 {parent} は、施策シートの変換（{STRATEGY_TAG}）で需要と費用を書き換えています（{'、'.join(marks)}）。"
                        "M01 の新しい記録で需要を作り直すと、変換の需要だけが消え、変換の費用の行が残ります（この段では未対応）。"
                        "直し方：変換していない案（元の基準の案など）を複製元に選ぶ")
    promo = promo_cost_rows(ws_dir, parent)
    if promo:
        raise CaseError(f"案 {parent} の費用の前提に、販促に結ばれた費用の行があります（{[r['cost_item'] for r in promo]}）。"
                        "M01 の新しい記録には販促が無いので、この行は結ぶ販促の無い費用になります（費用は黙って消しません）。"
                        "直し方：販促を持たない案を複製元に選ぶ。またはその案を複製し、「この案では販促を実施しない…」で販促と"
                        "費用の行を外してから、その案を複製元にする")
    dropped = []
    if src == SRC_MEASURE_LOG:
        _f, rows, _p = read_measure_log(ws_dir, parent)
        dropped = [f"{(r.get('measure_id') or '').strip()}（{(r.get('measure_kind') or '').strip()}）" for r in rows
                   if (r.get("measure_kind") or "").strip() not in ("channel_launch", "launch_ramp")]
    return {"demand_source": src, "dropped": dropped}


M01_FIELD_LABELS = {"launch_week": "開店週", "steady": "定常の週販", "ramp_weeks": "立ち上がり週数",
                    "ramp_ratio": "立ち上がり係数", "steady_nature": "値の性質（定常）",
                    "ramp_nature": "値の性質（立ち上がり）", "evidence_class": "出典の種類", "note": "根拠の一言",
                    "visits_per_week": "来店件数", "trial_rate": "試用実施率", "purchase_rate_after_trial": "試用後購入率",
                    "units_per_purchase_visit": "1 件当たり個数", "visits_nature": "性質（来店）",
                    "trial_nature": "性質（試用）", "purchase_nature": "性質（購入）", "units_nature": "性質（個数）",
                    "scope": "範囲", "method": "方式"}
_FIELD_AT = {"launch_week": "start_week", "steady": "param_1", "ramp_weeks": "param_1", "ramp_ratio": "param_2"}


def m01_field_errors(order: List[tuple], entries: Dict[tuple, dict], period: dict = None) -> List[dict]:
    """The values of the table that are given but cannot be used, each with its pair and field: [{"key", "col", "label",
    "message"}]. Only the fields that the pair's method uses. A blank field is not here (m01_missing). The rules are
    tool B's (which still checks what it reads); here only so that the message names the field and the screen marks it."""
    out = []

    def add(k, col, why, at=None):
        if at is None:
            role = "RAMP" if col.startswith("ramp") else "LAUNCH"
            at = (f"{METHOD_INPUTS} の {col}" if col in M02_ENTRY_COLS else
                  f"{MEASURE_LOG} の {m01_measure_id(role, k)} の {_FIELD_AT.get(col, col)}")
        label = M01_FIELD_LABELS[col]
        out.append({"key": k, "col": col, "label": label, "message": f"{k[0]}:{k[1]} の{label}：{why}（詳細：{at}）"})

    def number(k, col, v, integer=False, top=None, hint=""):
        try:
            d = Decimal(v)
        except InvalidOperation:
            return add(k, col, f"{v!r} は数値ではありません。{hint}")
        if not d.is_finite() or d < 0 or (integer and d != d.to_integral_value()) or (top is not None and d > top):
            add(k, col, f"{v!r} は使えません。{hint}")

    for k in order:
        e = {c: str((entries.get(k) or {}).get(c) or "").strip() for c in M01_ENTRY_COLS}
        w = e["launch_week"]
        if w:
            try:
                _check_week(w, "開店週")
                if period and not period["start"] <= w <= period["end"]:
                    add(k, "launch_week", f"{w!r} は需要の期間 {period['start']}〜{period['end']} の外です")
            except CaseError:
                add(k, "launch_week", f"{w!r} は週の書き方ではありません。2027-W14 のように入れてください")
        if entry_method(e) == "M02":
            for c in M02_VALUE_COLS:
                if e[c]:
                    rate = c in ("trial_rate", "purchase_rate_after_trial")
                    number(k, c, e[c], top=1 if rate else None, hint="0 以上 1 以下の数で入れてください（25% は 0.25）" if rate
                           else "0 以上の数で入れてください")
        elif e["steady"]:
            number(k, "steady", e["steady"], hint="0 以上の数（lot／週。小数も可、例 4.2917）で入れてください")
        if e["ramp_weeks"]:
            number(k, "ramp_weeks", e["ramp_weeks"], integer=True, hint="0 以上の整数（週）で入れてください")
        if e["ramp_ratio"]:
            number(k, "ramp_ratio", e["ramp_ratio"], hint="0 以上の数（割合。半分は 0.5）で入れてください")
        for c, o in (("ramp_weeks", "ramp_ratio"), ("ramp_ratio", "ramp_weeks")):
            if e[o] and not e[c]:
                add(k, c, f"空欄です。{M01_FIELD_LABELS[o]}を入れるときは両方入れてください（立ち上がりを置かないなら両方空欄）")
        if e["evidence_class"] and e["evidence_class"] not in EVIDENCE_LABELS:
            add(k, "evidence_class", f"{e['evidence_class']!r} は未知の値です。{list(EVIDENCE_LABELS)} のどれかを選んでください")
    return out


def m01_missing(order: List[tuple], entries: Dict[tuple, dict], name: str, method: dict,
                need_method: bool = False) -> List[str]:
    """The required fields that are still blank, by the names on the screen (the list shown before 「需要を確かめる」).
    need_method: the case is made from the guide (a blank method is not taken as M01)."""
    out = [] if str(name or "").strip() else ["新しい案の名前"]
    out += [f"事業の記録の「{METHOD_TEXT_LABELS[c]}」" for c in METHOD_TEXT_COLS if not str((method or {}).get(c) or "").strip()]
    for k in order:
        e = {c: str((entries.get(k) or {}).get(c) or "").strip() for c in M01_ENTRY_COLS}
        if need_method and not e["method"]:
            out.append(f"{k[0]}:{k[1]} の方式")
            continue
        cols = ["launch_week"] + (list(M02_ENTRY_COLS) + ["evidence_class", "note"] if entry_method(e) == "M02"
                                  else ["steady", "steady_nature", "evidence_class"])
        if e["ramp_weeks"] or e["ramp_ratio"]:
            cols.append("ramp_nature")
        lack = [M01_FIELD_LABELS[c] for c in cols if not e[c]]
        if lack:
            out.append(f"{k[0]}:{k[1]} の{'・'.join(lack)}")
    return out


def carry_blocked(ws_dir: str, parent: str) -> Dict[tuple, List[str]]:
    """The pairs that cannot be carried over 'as in the parent': the parent has measures on them (a later steady level,
    a promotion, a shift) that a new M01／M02 case does not carry. {pair: [measure ids]}"""
    if demand_source(ws_dir, parent) != SRC_MEASURE_LOG:
        return {}
    _f, rows, _p = read_measure_log(ws_dir, parent)
    out: Dict[tuple, List[str]] = {}
    for r in rows:
        kind, sku = (r.get("measure_kind") or "").strip(), (r.get("sku_id") or "").strip()
        if kind in ("channel_launch", "launch_ramp"):
            continue
        for g in [(r.get("region") or "").strip()] + ([(r.get("param_2") or "").strip()] if kind == "channel_shift" else []):
            out.setdefault((sku, g), []).append((r.get("measure_id") or "").strip())
    return out


def m01_check_inputs(order: List[tuple], entries: Dict[tuple, dict], method: dict, period: dict = None) -> None:
    """The checks of U1 that are not tool B's: every target has its base quantity (the steady lots / week; 0 is a value,
    blank is not entered), no product x market outside the targets, the value's nature of each value given, the three
    texts of the business record. A wrong value is reported with the pair and the field's name (m01_field_errors);
    tool B still checks everything it reads."""
    extra = [f"{k[0]}:{k[1]}" for k in entries if k not in order]
    if extra:
        raise CaseError(f"需要計画の対象に無い製品 × 販路 {extra}。対象は複製元の需要の組 "
                        f"{[f'{a}:{b}' for a, b in order]}。直し方：対象の組だけに入れる")
    unknown = [f"{k[0]}:{k[1]} の方式 {entry_method(entries.get(k))!r}" for k in order
               if entry_method(entries.get(k)) not in METHOD_CHOICES]
    if unknown:
        raise CaseError(f"未知の方式：{'、'.join(unknown)}。直し方：{list(METHOD_CHOICES)} のどれかを選ぶ")
    m02 = [k for k in order if entry_method(entries.get(k)) == "M02"]
    two = [f"{k[0]}:{k[1]}" for k in m02 if str(entries[k].get("steady") or "").strip()]
    if two:
        raise CaseError(f"M02 の組に定常の週販も入っています {two}（基本数量の元が 2 つ）。直し方：M02 の組は定常の週販を空欄に"
                        "する（基本数量は来店件数・率・個数から）か、方式を M01 にする")
    blank = []
    for k in m02:
        e = entries[k]
        miss = [M02_VALUE_LABELS[c] for c in M02_VALUE_COLS if str(e.get(c) or "").strip() == ""]
        if miss:
            blank.append(f"{k[0]}:{k[1]} の {'・'.join(miss)}")
    if blank:
        raise CaseError(f"M02 の値が未入力です：{'、'.join(blank)}（未入力・分母が 0・未測定は 0 とみなしません）。"
                        "直し方：値を入れる（0 と決めた値は 0 と入れる）")
    missing = [f"{k[0]}:{k[1]}" for k in order if entry_method(entries.get(k)) != "M02"
               and str((entries.get(k) or {}).get("steady") or "").strip() == ""]
    if missing:
        raise CaseError(f"定常の週販が未入力の組があります {missing}（未入力は 0 とも対象外ともみなしません。複製元の需要からも"
                        "補いません）。直し方：各組に値を入れる（需要を 0 にする組は 0 と入れる）")
    open_f = [f"{k[0]}:{k[1]} の{'・'.join(M01_FIELD_LABELS[c] for c in ('launch_week', 'evidence_class') if not str(entries[k].get(c) or '').strip())}"
              for k in order if not all(str(entries[k].get(c) or "").strip() for c in ("launch_week", "evidence_class"))]
    if open_f:
        raise CaseError(f"未入力の欄があります：{'、'.join(open_f)}。直し方：値を入れる（詳細：{MEASURE_LOG} の start_week・"
                        "evidence_class）")
    wrong = m01_field_errors(order, entries, period)
    if wrong:
        raise CaseError("入力に直すところがあります：" + "。".join(x["message"] for x in wrong))
    bad = []
    for k in order:
        e = {c: str(entries[k].get(c) or "").strip() for c in M01_ENTRY_COLS}
        if entry_method(e) == "M02":
            for c, n in zip(M02_VALUE_COLS, M02_NATURE_COLS):
                if e[n] not in VALUE_NATURES:
                    bad.append(f"{k[0]}:{k[1]} の{M02_VALUE_LABELS[c]}の値の性質 {e[n]!r}")
        elif e["steady_nature"] not in VALUE_NATURES:
            bad.append(f"{k[0]}:{k[1]} の定常の週販の値の性質 {e['steady_nature']!r}")
        if (e["ramp_weeks"] or e["ramp_ratio"]) and e["ramp_nature"] not in VALUE_NATURES:
            bad.append(f"{k[0]}:{k[1]} の立ち上がりの値の性質 {e['ramp_nature']!r}")
    if bad:
        raise CaseError(f"値の性質が選ばれていません：{'、'.join(bad)}。直し方：{list(VALUE_NATURES)} のどれかを選ぶ"
                        "（立ち上がりの係数は、定常の週販と別に選ぶ。通常の週販を観測しても、係数まで観測とはしない）")
    scope = [f"{k[0]}:{k[1]}" for k in m02 if str(entries[k].get("scope") or "").strip() not in SCOPE_LABELS]
    if scope:
        raise CaseError(f"M02 の組の範囲が選ばれていません {scope}。直し方：{list(SCOPE_LABELS.values())} のどちらかを選ぶ")
    nonote = [f"{k[0]}:{k[1]}" for k in m02 if not str(entries[k].get("note") or "").strip()]
    if nonote:
        raise CaseError(f"M02 の組の根拠の一言が空です {nonote}。直し方：来店件数・率の出どころ（対象店舗・期間・計測条件）と、"
                        "通常時の値であること（販促の効果を含めていない）を書く")
    empty = [METHOD_TEXT_LABELS[c] for c in METHOD_TEXT_COLS if not str((method or {}).get(c) or "").strip()]
    if empty:
        raise CaseError(f"事業の記録が空です：{empty}。直し方：書く（教育用の仮定なら、そう書く）")


def _write_log_file(path: str, rows: List[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=LOG_COLS, lineterminator="\n")
        wr.writeheader()
        for r in rows:
            wr.writerow({c: r.get(c, "") for c in LOG_COLS})


def build_m01_case(ws_dir: str, parent: str, name: str, entries: Dict[tuple, dict], method: dict,
                   guide: Optional[dict] = None) -> dict:
    """Make the M01 case in ws_dir: copy_case -> the measure log from the inputs -> set_measure_log (tool B) -> the
    business record (inputs.demand_method) and its change record. Used on a temporary copy of the workspace (by
    preview_m01_case and create_m01_case). Returns {"id", "total_lots", "rows", "order", "parent"}.
    段 U3: `guide` = the method guide's state when the case is made from the guide; its record (selection) is checked
    first (method_guide.check_selection: unapplied, unselected pairs, differences without a record) and kept in
    inputs.demand_method.selection (not part of the run's inputs)."""
    if not (name or "").strip():
        raise CaseError("新しい案の名前が空です。直し方：名前を入れる")
    info = m01_parent_check(ws_dir, parent)
    order = demand_key_order(ws_dir, parent)
    sel = None
    if guide is not None:
        from wom.cockpit import method_guide as G
        cpu, _why = G.case_cpu_size(ws_dir, parent)
        sel = G.check_selection(guide, parent, order, entries, cpu, initial_entries(ws_dir, parent),
                                str((method or {}).get("reason") or ""))
    m01_check_inputs(order, entries, method, open_workspace(ws_dir)["demand_period"])
    rows = m01_log_rows(order, entries)
    mrows = m02_input_rows(order, entries)
    cid = copy_case(ws_dir, parent, name.strip())
    import tempfile
    fd, lp = tempfile.mkstemp(prefix="wom_m01_log_", suffix=".csv")
    os.close(fd)
    ip = None
    try:
        _write_log_file(lp, rows)
        if mrows:
            fd, ip = tempfile.mkstemp(prefix="wom_m02_inputs_", suffix=".csv")
            os.close(fd)
            _write_inputs_file(ip, mrows)
        # 段 U2：施策の記録と方式の入力を一度に置く。M02 の組が無ければ、複製した古い方式の入力を外す
        res = set_measure_log(ws_dir, cid, lp, method_inputs=ip, remove_method_inputs=not mrows)
    finally:
        os.remove(lp)
        if ip:
            os.remove(ip)
    cdir = case_dir(ws_dir, cid)
    _f, log_rows, _p = read_measure_log(ws_dir, cid)
    check_promo_cost_rows(os.path.join(cdir, "model"), read_fixed_cost(ws_dir, cid), log_rows)
    case = read_case(ws_dir, cid)
    for c in case.get("changes") or []:
        if c.get("what") == "measure_log":
            c["file"] = M01_LOG_FILE_NOTE
            if "method_inputs" in c:
                c["method_inputs"]["file"] = M02_LOG_FILE_NOTE
    texts = {c: str(method[c]).strip() for c in METHOD_TEXT_COLS}
    basis = [{"sku_id": k[0], "region": k[1], "steady_nature": str(entries[k].get("steady_nature") or "").strip(),
              "ramp_nature": str(entries[k].get("ramp_nature") or "").strip(),
              "evidence_class": str(entries[k].get("evidence_class") or "").strip(),
              "note": str(entries[k].get("note") or "").strip()} for k in order]
    if mrows:    # 段 U2：方式の一覧と、組ごとの方式・範囲（M01 だけの案の記録は U1 のまま）
        for b in basis:
            k = (b["sku_id"], b["region"])
            b["method"] = entry_method(entries[k])
            if b["method"] == "M02":
                b["steady_nature"] = ""
                b.update({c: str(entries[k].get(c) or "").strip() for c in M02_NATURE_COLS + ("scope",)},
                         input_id=m02_input_id(k))
        used = [m for m in METHOD_CHOICES if any(b["method"] == m for b in basis)]
        head = M02_METHOD if used == ["M02"] else {"method_id": "+".join(used), "version": "v1"}
        dm = {**head, "label": "＋".join(M01_LABEL if m == "M01" else M02_LABEL for m in used) +
              ("（組ごと）" if len(used) > 1 else ""),
              "methods": [M01_METHOD if m == "M01" else M02_METHOD for m in used], **texts, "basis": basis}
    else:
        head, dm = M01_METHOD, {**M01_METHOD, "label": M01_LABEL, **texts, "basis": basis}
    if sel is not None:                                  # 段 U3：案内の記録（実行の hash に入らない）
        dm["selection"] = sel
    case["inputs"][DEMAND_METHOD] = dm
    ch = {"at": _now(), "what": DEMAND_METHOD, **head, "from_case": parent, **texts,
          "measure_log_sha256": _sha256_file(os.path.join(cdir, "model", MEASURE_LOG)), "total_lots": res["total_lots"]}
    if mrows:
        ch["method_inputs_sha256"] = _sha256_file(os.path.join(cdir, "model", METHOD_INPUTS))
    if sel is not None:
        ch["guide_version"] = sel["guide_version"]
    case["changes"].append(ch)
    write_case(ws_dir, cid, case)
    return {"id": cid, "total_lots": res["total_lots"], "rows": rows, "order": order, "parent": parent,
            "dropped": info["dropped"], "parent_source": info["demand_source"], "method_rows": mrows}


def _temp_workspace(ws_dir: str, parent: str) -> str:
    """A temporary workspace (outside ws_dir) holding workspace.json and the parent case (case.json, model/, inputs/)."""
    import tempfile
    src = case_dir(ws_dir, parent)
    tmp = tempfile.mkdtemp(prefix="wom_m01_")
    shutil.copy2(os.path.join(ws_dir, WORKSPACE_FILE), os.path.join(tmp, WORKSPACE_FILE))
    os.makedirs(os.path.join(tmp, parent))
    shutil.copy2(os.path.join(src, CASE_FILE), os.path.join(tmp, parent, CASE_FILE))
    shutil.copytree(os.path.join(src, "model"), os.path.join(tmp, parent, "model"))
    shutil.copytree(os.path.join(src, "inputs"), os.path.join(tmp, parent, "inputs"))
    return tmp


def _in_temp(tmp: str, ws_dir: str, fn, *a):
    try:
        return fn(tmp, *a)
    except CaseError as e:
        raise CaseError(str(e).replace(tmp, os.path.abspath(ws_dir)).replace(tmp.replace("\\", "/"), ws_dir))


def preview_m01_case(ws_dir: str, parent: str, name: str, entries: Dict[tuple, dict], method: dict,
                     guide: Optional[dict] = None) -> dict:
    """The M01 case made in a temporary workspace (nothing of ws_dir is written): build_m01_case's result plus the
    new demand CSV's bytes and the parent's."""
    tmp = _temp_workspace(ws_dir, parent)
    try:
        b = _in_temp(tmp, ws_dir, build_m01_case, parent, name, entries, method, guide)
        b["method_base"] = method_base(tmp, b["id"])                 # 段 U2：丸め前後（M02 の組だけ。無ければ None）
        b["steady_base"] = steady_base(tmp, b["id"])                 # 定常の週販が小数の M01 の組（無ければ None）
        b["demand_bytes"] = open(os.path.join(tmp, b["id"], "model", DEMAND), "rb").read()
        b["parent_demand_bytes"] = open(os.path.join(case_dir(ws_dir, parent), "model", DEMAND), "rb").read()
        b["id"] = None
        return b
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def create_m01_case(ws_dir: str, parent: str, name: str, entries: Dict[tuple, dict], method: dict,
                    guide: Optional[dict] = None) -> dict:
    """Save the M01 case: build it in a temporary workspace, copy it into ws_dir under a stage name (not a case id),
    set its id and the absolute paths of the trace's two informational fields, then rename it to the next case id in
    one step. On any stop nothing is left as a case (a stage folder that could not be removed is not counted by
    case_ids and does not take a number)."""
    import uuid
    ws_dir = os.path.abspath(ws_dir)
    tmp = _temp_workspace(ws_dir, parent)
    try:
        b = _in_temp(tmp, ws_dir, build_m01_case, parent, name, entries, method, guide)
        _guard_not_running(ws_dir, parent)
        ids = case_ids(ws_dir)
        new = f"C{max(int(_ID_RE.match(i).group(1)) for i in ids) + 1:02d}"
        final = os.path.join(ws_dir, new)
        if os.path.exists(final):
            raise CaseError(f"{final} が、案でないフォルダとしてあります（次の案の番号 {new} に使えません）。"
                            "直し方：中を確かめて片付ける")
        stage = os.path.join(ws_dir, f"{_STAGE_PREFIX}{new}_{uuid.uuid4().hex[:8]}")
        try:
            shutil.copytree(os.path.join(tmp, b["id"]), stage)
            cp = os.path.join(stage, CASE_FILE)
            case = _read_json(cp)
            case["id"] = new
            _write_json(cp, case)
            tp = os.path.join(stage, "model", MEASURE_TRACE)
            with open(tp, encoding="utf-8") as f:
                t = json.load(f)
            t["measure_log_path"] = os.path.join(final, "model", MEASURE_LOG)
            t["out"] = os.path.join(final, "model", DEMAND)
            if "method_inputs_path" in t:                       # 段 U2
                t["method_inputs_path"] = os.path.join(final, "model", METHOD_INPUTS)
            with open(tp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(t, f, ensure_ascii=False, indent=1)
                f.write("\n")
            os.rename(stage, final)
        except Exception:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        b["id"] = new
        return b
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def demand_method(ws_dir: str, cid: str) -> Optional[dict]:
    return (read_case(ws_dir, cid).get("inputs") or {}).get(DEMAND_METHOD)


def set_demand_method_text(ws_dir: str, cid: str, texts: Dict[str, str]) -> dict:
    """Change the texts of the business record (business, reason, assumptions). The method id and version do not
    change here. Not part of the run's inputs: the state and the comparisons do not ask to run again. Recorded in the
    change history (what = demand_method_text) with the texts before and after."""
    _guard_not_running(ws_dir, cid)
    case = read_case(ws_dir, cid)
    dm = (case.get("inputs") or {}).get(DEMAND_METHOD)
    if not dm:
        raise CaseError(f"案 {cid} には需要の作り方の記録（{DEMAND_METHOD}）がありません")
    diff = {}
    for k, v in (texts or {}).items():
        if k not in METHOD_TEXT_COLS:
            raise CaseError(f"{k!r} は変えられません（変えられるのは {[METHOD_TEXT_LABELS[c] for c in METHOD_TEXT_COLS]}。"
                            "方式 ID・版は固定）")
        v = str(v or "").strip()
        if not v:
            raise CaseError(f"{METHOD_TEXT_LABELS[k]}が空です。直し方：書く")
        if v != dm.get(k, ""):
            diff[k] = [dm.get(k, ""), v]
    if not diff:
        raise CaseError("説明は今と同じです（変える文がありません）")
    for k, (_a, b) in diff.items():
        dm[k] = b
    case.setdefault("changes", []).append({"at": _now(), "what": "demand_method_text", "changes": diff})
    write_case(ws_dir, cid, case)
    return {"changes": diff}


SELECTION_TEXT_FIELDS = ("reason", "source", "calc", "period")     # 段 U3：selection で後から直せる文（方式・範囲は変えない）


def set_selection_texts(ws_dir: str, cid: str, texts: Dict[str, Dict[str, str]]) -> dict:
    """段 U3: change the texts of the guide's record (inputs.demand_method.selection): per difference from the guide
    (its id) the reason, source, calculation and period. The adopted method and scope are not here (they come from the
    final inputs); not part of the run's inputs. Recorded in the change history (what = demand_method_selection_text)."""
    _guard_not_running(ws_dir, cid)
    case = read_case(ws_dir, cid)
    sel = ((case.get("inputs") or {}).get(DEMAND_METHOD) or {}).get("selection")
    if not sel:
        raise CaseError(f"案 {cid} には方式の案内の記録（selection）がありません")
    devs = {d["id"]: d for d in sel.get("deviations") or []}
    diff = {}
    for did, fields in (texts or {}).items():
        if did not in devs:
            raise CaseError(f"案内と違う選択 {did!r} はありません（あるのは {sorted(devs)}）")
        for f, v in (fields or {}).items():
            if f not in SELECTION_TEXT_FIELDS:
                raise CaseError(f"{f!r} は変えられません（変えられるのは理由・出所・算出方法・対象期間の文だけ。方式・範囲・"
                                "値の性質は最終の入力から記録する）")
            v = str(v or "").strip()
            if not v:
                raise CaseError(f"{did} の {f} が空です。直し方：書く")
            if v != devs[did].get(f, ""):
                diff.setdefault(did, {})[f] = [devs[did].get(f, ""), v]
    if not diff:
        raise CaseError("記録の文は今と同じです（変える文がありません）")
    for did, fs in diff.items():
        for f, (_a, b) in fs.items():
            devs[did][f] = b
            if f == "reason":
                devs[did].pop("reason_from", None)
                devs[did].pop("reason_confirmed", None)             # 段 U4a：組ごとの理由を書いたら代用の確かめは要らない
                if devs[did].get("kind") in ("method", "carry"):                   # 組ごとの「選んだ理由」もそろえる
                    for p in sel.get("pairs") or []:
                        if f"{p['sku_id']}:{p['region']}" == devs[did].get("pair"):
                            p["reason"] = b
    case.setdefault("changes", []).append({"at": _now(), "what": "demand_method_selection_text", "changes": diff})
    write_case(ws_dir, cid, case)
    return {"changes": diff}
