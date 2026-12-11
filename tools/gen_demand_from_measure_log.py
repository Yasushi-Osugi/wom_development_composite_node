# -*- coding: utf-8 -*-
"""
tools/gen_demand_from_measure_log.py — 施策の変更記録から週別需要を作る（需要計画 段 B）
==========================================================================================
RequestLetter_DemandPlanning_StepB_MeasureLog（2026-12-11）。設計：
requests/WOM_DemandPlanning_StepB_MeasureLog_to_WeeklyDemand_v0.1.md。

    python -m tools.gen_demand_from_measure_log --model-dir <モデル> --plan-start 2026-W37 --plan-end 2029-W52
        [--log <plan_measure_log.csv>] [--out <CSV>]

入力：plan_measure_log.csv（既定はモデルのフォルダ。1 行 ＝ 1 つの施策）

    measure_id, version, p_type, measure_kind, sku_id, region, start_week, end_week,
    param_1, param_2, evidence_class, basis_note

    channel_launch（place）     param_1 ＝ 定常の週あたり lot。開始週より前は 0
    launch_ramp   （promotion） param_1 ＝ 立ち上げの週数、param_2 ＝ 割合。start_week は channel_launch と同じ
    steady_level  （promotion） param_1 ＝ 新しい定常の週あたり lot。start_week 以降の定常を差し替える
    channel_shift （place）     段 C（RequestLetter_DemandPlanning_StepC）。region ＝ 移り先 B、param_1 ＝ 移る割合 f
                                （0〜1）、param_2 ＝ 移り元 A の販路（同じ製品）。start_week・end_week は空欄。
                                週ごとに T ＝ 四捨五入(f × B0)、A ＝ A0 − T、B ＝ B0（段 B の量 A0・B0 が基準）。
                                T が A0 を超える・移り先ごとの T の合計が B0 を超える週は止める。連鎖・重複も止める。
                                channel_shift の行が無い記録の出力は、段 B と同じ（バイトで）

規則（製品 × 販路ごと・週ごと。設計書 §5 の 1）：
    (a) 当週に有効な定常量（channel_launch の定常を、steady_level が週の順に差し替える）
    (b) 当週が立ち上げ期間（開始から param_1 週）なら、その定常に割合を掛ける
    (c) 最後に一度だけ四捨五入（0.5 は切り上げ。tools.gen_demand_from_entry_plan と同じ関数）
    開始週より前は 0。

出力：
    demand_forecast.csv（既定はモデルの demand_forecast.csv。既存と同じ形：4 列、LF。並びは助走の正規形：
        最初の非ゼロ需要週より前は週ごとに sku_id・region の昇順、それ以降は channel_launch の行の順に週の昇順）
    demand_measure_trace.json（出力と同じフォルダ。既存の道具の demand_generation_log.json とは別の名前）：
        入力の記録の内容と sha256、期間、製品 × 販路ごとの合計、各週の量がどの施策の行から出たか

止める条件（ファイル・行・値と直し方を出す。黙った既定値を作らない）：
    列の不足、measure_id・version の空欄、鍵（measure_id・version）の重複、同じ measure_id の複数の版、
    p_type・measure_kind の未対応（price・product を含む）と組み合わせの違い、sku_id・region の空欄、
    販路が計画の木（sc_tree_master.csv の leaf_out の region）に無い、週のラベルが不正、end_week が空でない、
    数値が不正・負・整数でない（lot・週数）、使わない param_2 に値がある、evidence_class が空・未知の値、
    channel_launch が無い／重複、launch_ramp が複数、launch_ramp の start_week が channel_launch と違う、
    steady_level の開始週が channel_launch より前、同じ開始週の steady_level の重複、start_week が期間の外。

対象外：価格・通貨の照合（この表に価格・通貨は無い）。実在名の検出（commit する記録の表は
tests/test_no_real_names.py の対象）。WOM のエンジンは import しない（CSV を読んで CSV を書くだけ）。
既存の tools/gen_demand_from_entry_plan.py・market_entry_plan.csv は変えない。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Tuple

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from tools.gen_demand_from_entry_plan import (  # noqa: E402  (same week / rounding / writing rules)
    _leaf_out_regions, parse_week, round_half_up, week_range, write_demand)

LOG_FILE = "plan_measure_log.csv"
TRACE_FILE = "demand_measure_trace.json"
REQUIRED_COLS = ["measure_id", "version", "p_type", "measure_kind", "sku_id", "region", "start_week",
                 "end_week", "param_1", "param_2", "evidence_class", "basis_note"]
KINDS = {"channel_launch": "place", "launch_ramp": "promotion", "steady_level": "promotion",
         "channel_shift": "place"}
P_TYPES = ("place", "promotion")
P_TYPES_LATER = ("price", "product")
EVIDENCE = ("primary", "party", "vendor", "secondary", "assumption")


class MeasureLogError(ValueError):
    """The measure log cannot be turned into demand (the message says where and how to fix it)."""


def _num(where: str, col: str, v: str, integer: bool) -> Decimal:
    if v == "":
        raise MeasureLogError(f"{where}: {col} が空欄です。直し方：値を明示する（空欄は不可）")
    try:
        d = Decimal(v)
    except InvalidOperation:
        raise MeasureLogError(f"{where}: {col}={v!r} は数値ではありません")
    if not d.is_finite() or d < 0:
        raise MeasureLogError(f"{where}: {col}={v!r} は 0 以上の数にしてください")
    if integer and d != d.to_integral_value():
        raise MeasureLogError(f"{where}: {col}={v!r} は 0 以上の整数にしてください")
    return d


def read_log(model_dir: str, log_path: str = None) -> Tuple[Dict[Tuple[str, str], dict], List[dict], bytes, str]:
    """Returns ({(sku, region): {launch, ramp, steady[]}} in channel_launch row order, all rows, raw, path)."""
    path = log_path or os.path.join(model_dir, LOG_FILE)
    if not os.path.exists(path):
        raise MeasureLogError(f"{path} がありません。直し方：{LOG_FILE} をモデルのフォルダに置くか --log で渡す")
    with open(path, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(text.splitlines())
    cols = [c.strip() for c in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED_COLS if c not in cols]
    if missing:
        raise MeasureLogError(f"{path}: 列が足りません {missing}。直し方：見出しに {REQUIRED_COLS} を置く"
                              "（値が無い列も見出しは要ります）")
    regions = _leaf_out_regions(model_dir)
    rows: List[dict] = []
    seen_key: Dict[Tuple[str, str], int] = {}
    versions: Dict[str, Dict[str, int]] = {}
    for i, r in enumerate(reader, start=2):
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k is not None}
        where = f"{path} の {i} 行目（measure_id={r['measure_id']!r}）"
        if not r["measure_id"] or not r["version"]:
            raise MeasureLogError(f"{where}: measure_id・version が空です。直し方：値を書く")
        key = (r["measure_id"], r["version"])
        if key in seen_key:
            raise MeasureLogError(f"{where}: measure_id・version が {seen_key[key]} 行目と重複しています。"
                                  "直し方：1 施策 1 版 1 行にする")
        seen_key[key] = i
        versions.setdefault(r["measure_id"], {})[r["version"]] = i
        if len(versions[r["measure_id"]]) > 1:
            raise MeasureLogError(
                f"{where}: 同じ measure_id の版が複数あります（{sorted(versions[r['measure_id']].items())}、"
                "版: 行）。直し方：一度の生成には、採用する 1 版だけを渡す（自動で最新版は選びません）")
        pt, kind = r["p_type"], r["measure_kind"]
        if pt in P_TYPES_LATER:
            raise MeasureLogError(f"{where}: p_type={pt!r} は段 B では扱いません（place・promotion だけ）。"
                                  "直し方：この行を外す（price・product の施策は段 E で定義する）")
        if pt not in P_TYPES:
            raise MeasureLogError(f"{where}: p_type={pt!r} は未対応です（{P_TYPES + P_TYPES_LATER} のどれか）")
        if kind not in KINDS:
            raise MeasureLogError(f"{where}: measure_kind={kind!r} は段 B では扱いません（{list(KINDS)} だけ）")
        if KINDS[kind] != pt:
            raise MeasureLogError(f"{where}: measure_kind={kind} の p_type は {KINDS[kind]} です（{pt!r} ではない）")
        if not r["sku_id"] or not r["region"]:
            raise MeasureLogError(f"{where}: sku_id・region が空です")
        if r["region"] not in regions.get(r["sku_id"], set()):
            raise MeasureLogError(
                f"{where}: 製品 {r['sku_id']} の販路 {r['region']} は計画の木の市場にありません（sc_tree_master.csv "
                f"の leaf_out の region は {sorted(regions.get(r['sku_id'], set()))}）。直し方：region を合わせる")
        if kind == "channel_shift":
            # 段 C：region ＝ 移り先 B、param_1 ＝ 移る割合 f（0〜1）、param_2 ＝ 移り元 A の販路（同じ製品）
            if r["start_week"] != "" or r["end_week"] != "":
                raise MeasureLogError(f"{where}: channel_shift の start_week・end_week は空欄だけです（移り先の "
                                      "channel_launch の開始週から効く）。直し方：空欄にする")
            ev = r["evidence_class"]
            if ev == "" or ev not in EVIDENCE:
                raise MeasureLogError(f"{where}: evidence_class={ev!r} は {EVIDENCE} のどれか（空欄は不可。"
                                      "移る割合は根拠の弱い係数なので、通常は assumption）")
            f = _num(where, "param_1（移る割合 f）", r["param_1"], integer=False)
            if f > 1:
                raise MeasureLogError(f"{where}: param_1（移る割合 f）={r['param_1']!r} は 0 以上 1 以下にしてください")
            src = r["param_2"]
            if src == "":
                raise MeasureLogError(f"{where}: param_2（移り元の販路）が空欄です。直し方：同じ製品の販路の region を書く")
            if src not in regions.get(r["sku_id"], set()):
                raise MeasureLogError(
                    f"{where}: 移り元の販路 param_2={src!r} は、製品 {r['sku_id']} の計画の木の市場にありません"
                    f"（{sorted(regions.get(r['sku_id'], set()))}）。移り元と移り先は同じ製品（同じ sku_id の行でしか"
                    "書けない）。直し方：同じ製品の販路の region を書く")
            if src == r["region"]:
                raise MeasureLogError(f"{where}: 移り元と移り先が同じ販路 {src} です。直し方：別の販路にする")
            rows.append({"row": i, "measure_id": r["measure_id"], "version": r["version"], "p_type": pt,
                         "measure_kind": kind, "sku_id": r["sku_id"], "region": r["region"], "start_week": "",
                         "param_1": f, "param_2": src, "raw": r})
            continue
        try:
            parse_week(r["start_week"])
        except ValueError as e:
            raise MeasureLogError(f"{where}: start_week が不正です（{e}）")
        if r["end_week"] != "":
            raise MeasureLogError(f"{where}: end_week={r['end_week']!r}。段 B は空欄だけです"
                                  "（終了後の復帰を伴う施策は段 C で定義する）。直し方：空欄にする")
        ev = r["evidence_class"]
        if ev == "":
            raise MeasureLogError(f"{where}: evidence_class が空です。直し方：{EVIDENCE} のどれかを書く"
                                  "（教育用の仮定なら assumption）")
        if ev not in EVIDENCE:
            raise MeasureLogError(f"{where}: evidence_class={ev!r} は未知の値です（{EVIDENCE}）")
        p1 = _num(where, "param_1", r["param_1"], integer=True)
        if kind == "launch_ramp":
            p2 = _num(where, "param_2", r["param_2"], integer=False)
        else:
            if r["param_2"] != "":
                raise MeasureLogError(f"{where}: {kind} は param_2 を使いません（{r['param_2']!r}）。直し方：空欄にする")
            p2 = None
        rows.append({"row": i, "measure_id": r["measure_id"], "version": r["version"], "p_type": pt,
                     "measure_kind": kind, "sku_id": r["sku_id"], "region": r["region"],
                     "start_week": r["start_week"], "param_1": int(p1), "param_2": p2, "raw": r})
    if not rows:
        raise MeasureLogError(f"{path}: 行がありません")
    keys: Dict[Tuple[str, str], dict] = {}
    for r in rows:
        k = (r["sku_id"], r["region"])
        if r["measure_kind"] == "channel_launch":
            if k in keys and keys[k].get("launch"):
                raise MeasureLogError(f"{path} の {r['row']} 行目: {k[0]} × {k[1]} の channel_launch が "
                                      f"{keys[k]['launch']['row']} 行目と重複しています。直し方：1 つにする")
            keys.setdefault(k, {"launch": None, "ramp": None, "steady": [], "shifts_out": [], "shifts_in": []})["launch"] = r
    shift_rows = [r for r in rows if r["measure_kind"] == "channel_shift"]
    for r in shift_rows:
        dest, src = (r["sku_id"], r["region"]), (r["sku_id"], r["param_2"])
        if dest not in keys:
            raise MeasureLogError(f"{path} の {r['row']} 行目: channel_shift の移り先 {dest[0]} × {dest[1]} に "
                                  "channel_launch がありません。直し方：移り先の販売開始の行を足す")
        if src not in keys:
            raise MeasureLogError(f"{path} の {r['row']} 行目: channel_shift の移り元 {src[0]} × {src[1]} に "
                                  "channel_launch がありません（移り元の量が無い）。直し方：移り元の販売開始の行を足す")
        dup = [s for s in keys[dest]["shifts_in"] if s["param_2"] == r["param_2"]]
        if dup:
            raise MeasureLogError(f"{path} の {r['row']} 行目: 同じ（製品 {dest[0]}・移り先 {dest[1]}・移り元 "
                                  f"{src[1]}）の channel_shift が {dup[0]['row']} 行目と重複しています。直し方：1 つにする")
        keys[dest]["shifts_in"].append(r)
        keys[src]["shifts_out"].append(r)
    for r in shift_rows:
        sku = r["sku_id"]
        dests = {s["region"] for s in shift_rows if s["sku_id"] == sku}
        srcs = {s["param_2"] for s in shift_rows if s["sku_id"] == sku}
        both = sorted(dests & srcs)
        if both:
            raise MeasureLogError(f"{path} の {r['row']} 行目: 製品 {sku} の販路 {both} が、channel_shift の移り元と"
                                  "移り先の両方になっています（連鎖）。段 C では連鎖を作りません。直し方：どちらかの行を外す")
    for r in rows:
        if r["measure_kind"] == "channel_shift":
            continue
        k = (r["sku_id"], r["region"])
        if k not in keys:
            raise MeasureLogError(f"{path} の {r['row']} 行目: {k[0]} × {k[1]} に channel_launch がありません。"
                                  "直し方：販路の販売開始（channel_launch）の行を足す")
        e = keys[k]
        launch = e["launch"]
        if r["measure_kind"] == "launch_ramp":
            if e["ramp"]:
                raise MeasureLogError(f"{path} の {r['row']} 行目: {k[0]} × {k[1]} の launch_ramp が "
                                      f"{e['ramp']['row']} 行目と 2 つあります。直し方：1 つにする")
            if r["start_week"] != launch["start_week"]:
                raise MeasureLogError(f"{path} の {r['row']} 行目: launch_ramp の start_week {r['start_week']} が "
                                      f"channel_launch（{launch['row']} 行目）の {launch['start_week']} と違います。"
                                      "直し方：同じ週にする（立ち上がりの期間は param_1 の週数で決まる）")
            e["ramp"] = r
        elif r["measure_kind"] == "steady_level":
            if parse_week(r["start_week"]) < parse_week(launch["start_week"]):
                raise MeasureLogError(f"{path} の {r['row']} 行目: steady_level の start_week {r['start_week']} が "
                                      f"販売開始 {launch['start_week']}（{launch['row']} 行目）より前です。"
                                      "直し方：販売開始以降の週にする")
            dup = [s for s in e["steady"] if s["start_week"] == r["start_week"]]
            if dup:
                raise MeasureLogError(f"{path} の {r['row']} 行目: {k[0]} × {k[1]} の steady_level が同じ開始週 "
                                      f"{r['start_week']} で {dup[0]['row']} 行目と重複しています。"
                                      "直し方：1 つにする（行の順で勝ち負けを決めません）")
            e["steady"].append(r)
    for e in keys.values():
        e["steady"].sort(key=lambda s: parse_week(s["start_week"]))
    ordered = dict(sorted(keys.items(), key=lambda kv: kv[1]["launch"]["row"]))
    return ordered, rows, raw, path


def _src(r: Optional[dict]) -> Optional[dict]:
    return None if r is None else {"measure_id": r["measure_id"], "version": r["version"], "row": r["row"]}


def generate(keys: Dict[Tuple[str, str], dict], weeks: List[str], log_path: str = ""):
    """Returns (lines [(sku, region, week, qty)] in the canonical order, trace {key: [per week]})."""
    pos = {w: i for i, w in enumerate(weeks)}
    for k, e in keys.items():
        for r in [e["launch"], e["ramp"]] + e["steady"]:
            if r is not None and r["start_week"] not in pos:
                raise MeasureLogError(
                    f"{log_path} の {r['row']} 行目（measure_id={r['measure_id']!r}）: start_week {r['start_week']} が "
                    f"期間 {weeks[0]}〜{weeks[-1]} の外です。直し方：--plan-start・--plan-end を広げるか start_week を直す")
    q: Dict[Tuple[str, str, str], int] = {}
    trace: Dict[str, List[dict]] = {}
    for k, e in keys.items():
        L = e["launch"]
        li = pos[L["start_week"]]
        tr = []
        for wi, w in enumerate(weeks):
            if wi < li:
                q[(k[0], k[1], w)] = 0
                tr.append({"week": w, "quantity": 0, "launch": None, "steady": None, "ramp": None})
                continue
            steady_row, steady = None, Decimal(L["param_1"])
            for s in e["steady"]:                      # (a) the effective steady level of this week
                if pos[s["start_week"]] <= wi:
                    steady_row, steady = s, Decimal(s["param_1"])
            ramp = e["ramp"]
            in_ramp = ramp is not None and wi - li < ramp["param_1"]
            val = steady * ramp["param_2"] if in_ramp else steady   # (b) the ramp ratio
            qty = round_half_up(val)                                # (c) one rounding at the end
            q[(k[0], k[1], w)] = qty
            tr.append({"week": w, "quantity": qty, "launch": _src(L), "steady": _src(steady_row),
                       "ramp": _src(ramp) if in_ramp else None})
        trace[f"{k[0]}:{k[1]}"] = tr
    if any(e["shifts_out"] for e in keys.values()):
        _apply_shifts(keys, weeks, q, trace, log_path)
    nz = [pos[w] for (_s, _g, w), v in q.items() if v != 0]
    real_i = min(nz) if nz else len(weeks)
    out = []
    for w in weeks[:real_i]:                       # warm-up part: the existing tool's order
        for k in sorted(keys):
            out.append((k[0], k[1], w, q[(k[0], k[1], w)]))
    for k in keys:                                 # from the first non-zero week: channel_launch row order
        for w in weeks[real_i:]:
            out.append((k[0], k[1], w, q[(k[0], k[1], w)]))
    return out, trace


def _apply_shifts(keys, weeks, q, trace, log_path):
    """段 C channel_shift（設計書 §5）：段 B の整数の量を基準に、週ごとに
        T ＝ 四捨五入（0.5 切り上げ）( f × B0 )、A の量 ＝ A0 − T、B の量 ＝ B0（内訳：移動分 T ＋ 新規分 B0 − T）。
    T（合計）が A0 を超える、移り先ごとの T の合計が B0 を超える週は止める。トレースに、移り元の週ごとに shift
    （丸め前の f × B0・T・丸めの差・A0・B0・新規分と、その量が依存した移り先の施策の行）、移り先に shift_in を足す。"""
    base = {k: v for k, v in q.items()}                     # stage B quantities (A0, B0)
    tidx = {k: {t["week"]: t for t in lst} for k, lst in trace.items()}
    for wi, w in enumerate(weeks):
        T: Dict[int, int] = {}
        detail: Dict[int, dict] = {}
        for k, e in keys.items():
            for s in e["shifts_out"]:
                b0 = base[(s["sku_id"], s["region"], w)]
                fb = s["param_1"] * Decimal(b0)
                t = round_half_up(fb)
                T[s["row"]] = t
                detail[s["row"]] = {"fb": fb, "b0": b0, "t": t}
        for k, e in keys.items():                           # per source: the sum of T within A0
            if not e["shifts_out"]:
                continue
            a0 = base[(k[0], k[1], w)]
            tot = sum(T[s["row"]] for s in e["shifts_out"])
            if tot > a0:
                if len(e["shifts_out"]) == 1:
                    s = e["shifts_out"][0]
                    raise MeasureLogError(
                        f"{log_path} の {s['row']} 行目（measure_id={s['measure_id']!r}）: {w} に、移動量 T ＝ "
                        f"四捨五入({s['param_1']} × 移り先 {s['region']} の {detail[s['row']]['b0']}) ＝ {tot} が、"
                        f"移り元 {k[0]} × {k[1]} の量 A0 ＝ {a0} を超えます（0 に切り上げて通しません）。"
                        "直し方：f を小さくするか、移り元・移り先の量を見直す")
                raise MeasureLogError(
                    f"{log_path}: {w} に、移り元 {k[0]} × {k[1]} からの移動量 T の合計 {tot}（行 "
                    f"{[s['row'] for s in e['shifts_out']]}）が A0 ＝ {a0} を超えます。直し方：f を見直す")
        for k, e in keys.items():                           # per destination: the sum of T within B0
            if len(e["shifts_in"]) > 1:
                b0 = base[(k[0], k[1], w)]
                tot = sum(T[s["row"]] for s in e["shifts_in"])
                if tot > b0:
                    raise MeasureLogError(
                        f"{log_path}: {w} に、移り先 {k[0]} × {k[1]} への移動量 T の合計 {tot}（行 "
                        f"{[s['row'] for s in e['shifts_in']]}）が B0 ＝ {b0} を超えます。直し方：f を見直す")
        for k, e in keys.items():
            if e["shifts_out"]:
                a0 = base[(k[0], k[1], w)]
                ent = tidx[f"{k[0]}:{k[1]}"][w]
                lst = []
                for s in e["shifts_out"]:
                    d = detail[s["row"]]
                    bt = tidx[f"{s['sku_id']}:{s['region']}"][w]
                    lst.append({"measure_id": s["measure_id"], "version": s["version"], "row": s["row"],
                                "to_region": s["region"], "f": str(s["param_1"]), "f_times_b0": str(d["fb"]),
                                "T": d["t"], "rounding_diff": str(Decimal(d["t"]) - d["fb"]), "a0": a0,
                                "b0": d["b0"], "new_part": d["b0"] - d["t"],
                                "b_rows": {"launch": bt["launch"], "steady": bt["steady"], "ramp": bt["ramp"]}})
                q[(k[0], k[1], w)] = a0 - sum(x["T"] for x in lst)
                ent["quantity"] = q[(k[0], k[1], w)]
                ent["shift"] = lst
            if e["shifts_in"]:
                ent = tidx[f"{k[0]}:{k[1]}"][w]
                ent["shift_in"] = [{"measure_id": s["measure_id"], "version": s["version"], "row": s["row"],
                                    "from_region": s["param_2"], "T": detail[s["row"]]["t"],
                                    "new_part": detail[s["row"]]["b0"] - detail[s["row"]]["t"]}
                                   for s in e["shifts_in"]]


def run(model_dir: str, plan_start: str, plan_end: str, out: str = None, log_path: str = None) -> dict:
    for lab, v in (("--plan-start", plan_start), ("--plan-end", plan_end)):
        try:
            parse_week(v)
        except ValueError as e:
            raise MeasureLogError(f"{lab}: {e}")
    keys, rows, raw, lpath = read_log(model_dir, log_path)
    weeks = week_range(plan_start, plan_end)
    lines, trace = generate(keys, weeks, lpath)
    out = out or os.path.join(model_dir, "demand_forecast.csv")
    write_demand(lines, out)
    totals: Dict[str, int] = {}
    for s, g, _w, qq in lines:
        totals[f"{s}:{g}"] = totals.get(f"{s}:{g}", 0) + qq
    log = {
        "tool": "tools.gen_demand_from_measure_log",
        "measure_log_path": os.path.abspath(lpath),
        "measure_log_sha256": hashlib.sha256(raw).hexdigest(),
        "measure_log_rows": [dict(r["raw"], _row=r["row"]) for r in rows],
        **({"shift_rule": "channel_shift: T = round_half_up(f x B0) per week; A = A0 - T; B = B0 "
                          "(T moved + B0 - T new); stop when T > A0 or the T into one destination > B0"}
           if any(r["measure_kind"] == "channel_shift" for r in rows) else {}),
        "plan_start": plan_start, "plan_end": plan_end, "weeks": len(weeks),
        "rule": "(a) effective steady (channel_launch, replaced by steady_level in week order); "
                "(b) times the ramp ratio during the first param_1 weeks of launch_ramp; "
                "(c) round half up once; 0 before channel_launch",
        "totals_by_key": totals,
        "total_lots": sum(totals.values()),
        "rows_written": len(lines),
        "out": os.path.abspath(out),
        "out_sha256": hashlib.sha256(open(out, "rb").read()).hexdigest(),
        "trace_note": "per key and week: the quantity and the measure rows it came from "
                      "(launch = channel_launch, steady = the steady_level applied that week or null = the "
                      "launch level, ramp = launch_ramp when the week is in the ramp; row = line in the log)",
        "trace": trace,
    }
    with open(os.path.join(os.path.dirname(os.path.abspath(out)), TRACE_FILE), "w", encoding="utf-8",
              newline="\n") as f:
        json.dump(log, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return log


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Generate weekly demand from plan_measure_log.csv")
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--plan-start", required=True)
    ap.add_argument("--plan-end", required=True)
    ap.add_argument("--log", default=None, help=f"default: <model-dir>/{LOG_FILE}")
    ap.add_argument("--out", default=None, help="default: <model-dir>/demand_forecast.csv")
    a = ap.parse_args(argv)
    try:
        log = run(a.model_dir, a.plan_start, a.plan_end, a.out, a.log)
    except MeasureLogError as e:
        print(f"[gen_demand_measures] 止めました: {e}", file=sys.stderr)
        return 2
    print(f"[gen_demand_measures] {log['rows_written']} rows, {log['weeks']} weeks, total {log['total_lots']} lots "
          f"-> {log['out']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
