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

    channel_launch（place）     param_1 ＝ 定常の週あたり lot（0 以上。小数も可、例 4.2917）。開始週より前は 0
    launch_ramp   （promotion） param_1 ＝ 立ち上げの週数、param_2 ＝ 割合。start_week は channel_launch と同じ
    steady_level  （promotion） param_1 ＝ 新しい定常の週あたり lot（小数も可）。start_week 以降の定常を差し替える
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
        入力の記録の内容と sha256、期間、製品 × 販路ごとの合計、各週の量がどの施策の行から出たか。
        定常の lot が小数の組だけ、週ごとの丸め前（pre_round）・丸め後（rounded）と steady_base（丸め差のまとめ。
        M02 の method_base と同じ計算）を足す。整数だけの記録の出力は前と同じ（バイトで）

止める条件（ファイル・行・値と直し方を出す。黙った既定値を作らない）：
    列の不足、measure_id・version の空欄、鍵（measure_id・version）の重複、同じ measure_id の複数の版、
    p_type・measure_kind の未対応（price・product を含む）と組み合わせの違い、sku_id・region の空欄、
    販路が計画の木（sc_tree_master.csv の leaf_out の region）に無い、週のラベルが不正、end_week が空でない、
    数値が不正・負・整数でない（週数。定常の lot は小数も可）、使わない param_2 に値がある、evidence_class が空・未知の値、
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
         "channel_shift": "place", "promo_uplift": "promotion", "promo_rebound": "promotion"}
STEADY_KINDS = ("channel_launch", "steady_level")        # param_1 ＝ 定常の週あたり lot（小数も可）
P_TYPES = ("place", "promotion")
P_TYPES_LATER = ("price", "product")
EVIDENCE = ("primary", "party", "vendor", "secondary", "assumption")

# 段 U2：方式の入力（model/demand_method_inputs.csv）。あれば読む。無いモデルは段 B〜D と同じ道を通る
METHOD_INPUT_FILE = "demand_method_inputs.csv"
METHOD_INPUT_COLS = ["input_id", "version", "method_id", "sku_id", "region", "visits_per_week", "trial_rate",
                     "purchase_rate_after_trial", "units_per_purchase_visit", "visits_nature", "trial_nature",
                     "purchase_nature", "units_nature", "count_basis", "base_meaning", "scope", "evidence_class",
                     "basis_note"]
METHOD_IDS = ("M02",)
COUNT_BASIS = ("visit_count",)            # 延べ来店件数（固定）
BASE_MEANING = ("normal_time",)           # 通常時（立ち上がり・販促の前）の値（固定）
SCOPES = ("trial_route_only", "all_via_trial")
NATURES = ("観測", "推計", "仮定")         # 値の性質（出典の種類 evidence_class とは別の軸）
M02_VALUE_COLS = ("visits_per_week", "trial_rate", "purchase_rate_after_trial", "units_per_purchase_visit")
M02_RATE_COLS = ("trial_rate", "purchase_rate_after_trial")
M02_NATURE_COLS = {"visits_per_week": "visits_nature", "trial_rate": "trial_nature",
                   "purchase_rate_after_trial": "purchase_nature", "units_per_purchase_visit": "units_nature"}
M02_LABELS = {"visits_per_week": "来店件数", "trial_rate": "試用率", "purchase_rate_after_trial": "試用後購入率",
              "units_per_purchase_visit": "購入来店 1 件当たり個数"}
# 丸め差の目安（仮）：定常週（立ち上がり・販促・反動減のどれも掛からない週）のどれかで |丸め後−丸め前|÷丸め前 がこれ以上
ROUNDING_GAP_WARN = Decimal("0.10")
CONFIG_FILE = "planning_config.csv"


class MeasureLogError(ValueError):
    """The measure log cannot be turned into demand (the message says where and how to fix it)."""


def read_cpu_size_strict(model_dir: str) -> int:
    """cpu_size for M02 (段 U2): planning_config.csv の cpu_size が正の整数のときだけ返す。ファイル・キーが無い、
    空欄、0 以下、整数の書き方でない（24.0 など）は止める（wom.engine.warmup.read_cpu_size の黙った 1 は使わない）。"""
    path = os.path.join(model_dir, CONFIG_FILE)
    how = f"直し方：{path} に key,value の行 cpu_size,<正の整数> を書く（M02 は個数を lot に換えるのに使う）"
    if not os.path.exists(path):
        raise MeasureLogError(f"{path} がありません（M02 には cpu_size が要ります）。{how}")
    with open(path, encoding="utf-8-sig", newline="") as f:
        vals = [(r.get("value") or "").strip() for r in csv.DictReader(f) if (r.get("key") or "").strip() == "cpu_size"]
    if not vals:
        raise MeasureLogError(f"{path} に cpu_size がありません。{how}")
    v = vals[-1]
    if not v.isdigit() or int(v) <= 0:
        raise MeasureLogError(f"{path} の cpu_size={v!r} は正の整数ではありません（空欄・0・24.0 などは不可）。{how}")
    return int(v)


def read_method_inputs(model_dir: str, path: str = None, regions: Dict[str, set] = None):
    """段 U2: the method inputs, or None when the file does not exist (the model goes the way of 段 B〜D).
    Returns ({(sku, region): row}, rows, raw, path). Each row: the values as Decimal and the text of the file."""
    path = path or os.path.join(model_dir, METHOD_INPUT_FILE)
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        raw = f.read()
    reader = csv.DictReader(raw.decode("utf-8-sig").splitlines())
    cols = [c.strip() for c in (reader.fieldnames or [])]
    missing = [c for c in METHOD_INPUT_COLS if c not in cols]
    if missing:
        raise MeasureLogError(f"{path}: 列が足りません {missing}。直し方：見出しに {METHOD_INPUT_COLS} を置く")
    regions = regions if regions is not None else _leaf_out_regions(model_dir)
    out: Dict[Tuple[str, str], dict] = {}
    rows: List[dict] = []
    seen, versions = {}, {}
    for i, r in enumerate(reader, start=2):
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k is not None}
        where = f"{path} の {i} 行目（input_id={r['input_id']!r}）"
        if not r["input_id"] or not r["version"]:
            raise MeasureLogError(f"{where}: input_id・version が空です。直し方：値を書く（例 M02:製品:販路、v1）")
        key = (r["input_id"], r["version"])
        if key in seen:
            raise MeasureLogError(f"{where}: input_id・version が {seen[key]} 行目と重複しています。直し方：1 組 1 版 1 行にする")
        seen[key] = i
        versions.setdefault(r["input_id"], {})[r["version"]] = i
        if len(versions[r["input_id"]]) > 1:
            raise MeasureLogError(f"{where}: 同じ input_id の版が複数あります（{sorted(versions[r['input_id']].items())}、"
                                  "版: 行）。直し方：一度の生成には、採用する 1 版だけを渡す")
        for col, allowed in (("method_id", METHOD_IDS), ("count_basis", COUNT_BASIS), ("base_meaning", BASE_MEANING),
                             ("scope", SCOPES), ("evidence_class", EVIDENCE)):
            if r[col] not in allowed:
                raise MeasureLogError(f"{where}: {col}={r[col]!r} は未知の値です（{list(allowed)} のどれか。空欄は不可）")
        for col in M02_NATURE_COLS.values():
            if r[col] not in NATURES:
                raise MeasureLogError(f"{where}: {col}={r[col]!r} は未知の値です（{list(NATURES)} のどれか。空欄は不可）")
        if not r["sku_id"] or not r["region"]:
            raise MeasureLogError(f"{where}: sku_id・region が空です")
        if r["region"] not in regions.get(r["sku_id"], set()):
            raise MeasureLogError(
                f"{where}: 製品 {r['sku_id']} の販路 {r['region']} は計画の木の市場にありません（sc_tree_master.csv "
                f"の leaf_out の region は {sorted(regions.get(r['sku_id'], set()))}）。直し方：region を合わせる")
        vals = {}
        for col in M02_VALUE_COLS:
            d = _num(where, f"{col}（{M02_LABELS[col]}）", r[col], integer=False)
            if col in M02_RATE_COLS and d > 1:
                raise MeasureLogError(f"{where}: {col}（{M02_LABELS[col]}）={r[col]!r} は 0 以上 1 以下にしてください"
                                      "（分母が 0・未測定の率は 0 にせず、入れない）")
            vals[col] = d
        k = (r["sku_id"], r["region"])
        if k in out:
            raise MeasureLogError(f"{where}: {k[0]} × {k[1]} の方式の入力が {out[k]['row']} 行目と 2 行あります。"
                                  "直し方：1 組 1 行にする（製品 × 販路ごとに基本数量を決める元は 1 つ）")
        row = {"row": i, "input_id": r["input_id"], "version": r["version"], "method_id": r["method_id"],
               "sku_id": r["sku_id"], "region": r["region"], "values": vals, "scope": r["scope"], "raw": r}
        out[k] = row
        rows.append(row)
    if not rows:
        raise MeasureLogError(f"{path}: 行がありません。直し方：方式の入力を使わないならファイルを置かない")
    return out, rows, raw, path


def attach_method_inputs(keys: Dict[Tuple[str, str], dict], minputs: Dict[Tuple[str, str], dict], cpu_size: int,
                         log_path: str, inputs_path: str) -> None:
    """段 U2 §2 の重複防止：方式の入力のある組は、channel_launch があり、その param_1 が空欄で、steady_level が無い。
    方式の入力の無い組の channel_launch は param_1 が必須（read_log の検査のまま）。各組の基本量（丸め前の lot）を
    e['method'] に置く：V × T × B × U ÷ cpu_size（Decimal、途中で丸めない）。"""
    for k, m in minputs.items():
        where = f"{inputs_path} の {m['row']} 行目（input_id={m['input_id']!r}）"
        e = keys.get(k)
        if e is None or not e.get("launch"):
            raise MeasureLogError(f"{where}: {k[0]} × {k[1]} の channel_launch が {log_path} にありません（開店週と立ち上がりの"
                                  "起点が決まりません）。直し方：施策の記録に、param_1 を空欄にした channel_launch の行を足す")
        L = e["launch"]
        if L["param_1"] is not None:
            raise MeasureLogError(
                f"{log_path} の {L['row']} 行目（measure_id={L['measure_id']!r}）: {k[0]} × {k[1]} は方式の入力（{where}）で"
                f"基本数量を決めるのに、channel_launch の param_1 に {L['raw']['param_1']!r} があります（基本数量の元が 2 つ）。"
                "直し方：param_1 を空欄にする（方式から）か、方式の入力の行を外す")
        if e["steady"]:
            s = e["steady"][0]
            raise MeasureLogError(
                f"{log_path} の {s['row']} 行目（measure_id={s['measure_id']!r}）: {k[0]} × {k[1]} は方式の入力（{where}）で"
                "基本数量を決めるので、steady_level（定常量の差し替え）は置けません（基本数量の元が 2 つ）。"
                "直し方：steady_level の行を外す（量を変えるなら方式の入力の値を変えた新しい案を作る）")
        v = m["values"]
        units = (v["visits_per_week"] * v["trial_rate"] * v["purchase_rate_after_trial"]
                 * v["units_per_purchase_visit"])
        e["method"] = dict(m, units_per_week=units, cpu_size=cpu_size, lots=units / Decimal(cpu_size))
    for k, e in keys.items():
        if e.get("launch") and e["launch"]["param_1"] is None and k not in minputs:
            L = e["launch"]
            raise MeasureLogError(f"{log_path} の {L['row']} 行目（measure_id={L['measure_id']!r}）: param_1 が空欄です。"
                                  "直し方：値を明示する（空欄は、その組に方式の入力があるときだけ）")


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


def read_log(model_dir: str, log_path: str = None, method_keys=None
             ) -> Tuple[Dict[Tuple[str, str], dict], List[dict], bytes, str]:
    """Returns ({(sku, region): {launch, ramp, steady[]}} in channel_launch row order, all rows, raw, path).
    method_keys (段 U2): the products x markets that have a method input; only their channel_launch may leave param_1
    blank (param_1 is then None). None or empty: every check as in 段 B〜D."""
    method_keys = set(method_keys or ())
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
        if kind == "promo_uplift":
            # 段 C2：販促の期間（両端を含む）。end_week は必須
            if r["end_week"] == "":
                raise MeasureLogError(f"{where}: promo_uplift の end_week が空です（販促の期間は両端を含む）。"
                                      "直し方：終わる週を書く")
            try:
                parse_week(r["end_week"])
            except ValueError as e:
                raise MeasureLogError(f"{where}: end_week が不正です（{e}）")
            if parse_week(r["end_week"]) < parse_week(r["start_week"]):
                raise MeasureLogError(f"{where}: promo_uplift の end_week {r['end_week']} が start_week "
                                      f"{r['start_week']} より前です。直し方：週を直す")
        elif r["end_week"] != "":
            raise MeasureLogError(f"{where}: end_week={r['end_week']!r}。{kind} は空欄だけです"
                                  "（end_week を書けるのは promo_uplift だけ）。直し方：空欄にする")
        ev = r["evidence_class"]
        if ev == "":
            raise MeasureLogError(f"{where}: evidence_class が空です。直し方：{EVIDENCE} のどれかを書く"
                                  "（教育用の仮定なら assumption）")
        if ev not in EVIDENCE:
            raise MeasureLogError(f"{where}: evidence_class={ev!r} は未知の値です（{EVIDENCE}）")
        if kind == "promo_uplift":
            p1 = _num(where, "param_1（倍率 m）", r["param_1"], integer=False)
            if p1 < 1:
                raise MeasureLogError(f"{where}: param_1（倍率 m）={r['param_1']!r} は 1 以上にしてください"
                                      "（1 より小さい販促は段 C2 では扱いません）")
        elif kind == "channel_launch" and r["param_1"] == "" and (r["sku_id"], r["region"]) in method_keys:
            p1 = None                                   # 段 U2：基本数量は方式の入力から
        else:       # 定常の lot（channel_launch・steady_level）は小数も可。丸めは週ごとに最後の一度だけ（M02 と同じ）
            p1 = _num(where, "param_1", r["param_1"], integer=kind not in STEADY_KINDS)
        if kind == "promo_rebound" and p1 < 1:
            raise MeasureLogError(f"{where}: param_1（落ち込みの週数）={r['param_1']!r} は 1 以上の整数にしてください")
        if kind in ("launch_ramp", "promo_rebound"):
            p2 = _num(where, "param_2", r["param_2"], integer=False)
            if kind == "promo_rebound" and not (0 < p2 <= 1):
                raise MeasureLogError(f"{where}: param_2（落ち込みの割合 r）={r['param_2']!r} は 0 より大きく 1 以下に"
                                      "してください（販促がない場合のその週の基準需要に対する減少率）")
        else:
            if r["param_2"] != "":
                raise MeasureLogError(f"{where}: {kind} は param_2 を使いません（{r['param_2']!r}）。直し方：空欄にする")
            p2 = None
        rows.append({"row": i, "measure_id": r["measure_id"], "version": r["version"], "p_type": pt,
                     "measure_kind": kind, "sku_id": r["sku_id"], "region": r["region"],
                     "start_week": r["start_week"], "end_week": r["end_week"],
                     "param_1": p1 if kind == "promo_uplift" or p1 is None or p1 != p1.to_integral_value() else int(p1),
                     "param_2": p2, "raw": r})
    if not rows:
        raise MeasureLogError(f"{path}: 行がありません")
    keys: Dict[Tuple[str, str], dict] = {}
    for r in rows:
        k = (r["sku_id"], r["region"])
        if r["measure_kind"] == "channel_launch":
            if k in keys and keys[k].get("launch"):
                raise MeasureLogError(f"{path} の {r['row']} 行目: {k[0]} × {k[1]} の channel_launch が "
                                      f"{keys[k]['launch']['row']} 行目と重複しています。直し方：1 つにする")
            keys.setdefault(k, {"launch": None, "ramp": None, "steady": [], "shifts_out": [], "shifts_in": [],
                                  "promos": [], "rebounds": []})["launch"] = r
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
        elif r["measure_kind"] == "promo_uplift":
            if parse_week(r["start_week"]) < parse_week(launch["start_week"]):
                raise MeasureLogError(f"{path} の {r['row']} 行目: promo_uplift の start_week {r['start_week']} が "
                                      f"販売開始 {launch['start_week']}（{launch['row']} 行目）より前です。"
                                      "直し方：販売開始以降の週にする")
            e["promos"].append(dict(r, rebound=None))
        elif r["measure_kind"] == "promo_rebound":
            e["rebounds"].append(r)
    for k, e in keys.items():
        _link_rebounds(path, k, e)
    for e in keys.values():
        e["steady"].sort(key=lambda s: parse_week(s["start_week"]))
    ordered = dict(sorted(keys.items(), key=lambda kv: kv[1]["launch"]["row"]))
    return ordered, rows, raw, path


def _wo(label: str) -> int:
    """week ordinal (consecutive weeks differ by 1)"""
    return parse_week(label).toordinal() // 7


def _link_rebounds(path: str, k, e: dict) -> None:
    """段 C2：promo_rebound を、start_week ＝ 販促の end_week の翌週で promo_uplift に結ぶ。販促と落ち込みの
    期間が、別の販促の期間・落ち込みの期間と重なれば止める（自動で掛け合わせない）。"""
    for r in e["rebounds"]:
        hit = [p for p in e["promos"] if _wo(p["end_week"]) + 1 == _wo(r["start_week"])]
        if not hit:
            raise MeasureLogError(
                f"{path} の {r['row']} 行目: promo_rebound（start_week {r['start_week']}）に対応する販促がありません"
                f"（{k[0]} × {k[1]} の promo_uplift で end_week の翌週が {r['start_week']} のもの）。"
                "直し方：販促の終わった翌週を start_week にする")
        p = hit[0]
        if p["rebound"] is not None:
            raise MeasureLogError(f"{path} の {r['row']} 行目: 販促 {p['measure_id']}（{p['row']} 行目）の落ち込みが "
                                  f"{p['rebound']['row']} 行目と 2 つあります。直し方：1 つにする")
        p["rebound"] = r
    iv = []
    for p in e["promos"]:
        iv.append((_wo(p["start_week"]), _wo(p["end_week"]), p, "販促"))
        if p["rebound"] is not None:
            a = _wo(p["end_week"]) + 1
            iv.append((a, a + p["rebound"]["param_1"] - 1, p, "落ち込み"))
    for i in range(len(iv)):
        for j in range(i + 1, len(iv)):
            a, b = iv[i], iv[j]
            if a[2] is b[2] or a[1] < b[0] or b[1] < a[0]:
                continue
            ra = a[2] if a[3] == "販促" else a[2]["rebound"]
            rb = b[2] if b[3] == "販促" else b[2]["rebound"]
            kind = ("販促の期間が重なります" if a[3] == b[3] == "販促" else "落ち込みの期間がほかの販促（または落ち込み）の"
                    "期間に重なります")
            raise MeasureLogError(
                f"{path}: {k[0]} × {k[1]} の{a[3]}（{ra['measure_id']}、{ra['row']} 行目）と{b[3]}（{rb['measure_id']}、"
                f"{rb['row']} 行目）で、{kind}（自動で掛け合わせません）。直し方：期間をずらすか、1 つの販促にまとめる")


def fractional_steady(e: dict) -> bool:
    """The pair's steady lots / week come from the log (M01) and one of them is not an integer."""
    return not e.get("method") and any(r["param_1"] is not None and not isinstance(r["param_1"], int)
                                       for r in [e["launch"]] + e["steady"])


def _src(r: Optional[dict]) -> Optional[dict]:
    return None if r is None else {"measure_id": r["measure_id"], "version": r["version"], "row": r["row"]}


def generate(keys: Dict[Tuple[str, str], dict], weeks: List[str], log_path: str = ""):
    """Returns (lines [(sku, region, week, qty)] in the canonical order, trace {key: [per week]})."""
    pos = {w: i for i, w in enumerate(weeks)}
    for k, e in keys.items():
        for r in [e["launch"], e["ramp"]] + e["steady"] + e.get("promos", []):
            if r is not None and r["start_week"] not in pos:
                raise MeasureLogError(
                    f"{log_path} の {r['row']} 行目（measure_id={r['measure_id']!r}）: start_week {r['start_week']} が "
                    f"期間 {weeks[0]}〜{weeks[-1]} の外です。直し方：--plan-start・--plan-end を広げるか start_week を直す")
        for r in e.get("promos", []):
            if r["end_week"] not in pos:
                raise MeasureLogError(
                    f"{log_path} の {r['row']} 行目（measure_id={r['measure_id']!r}）: promo_uplift の end_week "
                    f"{r['end_week']} が期間 {weeks[0]}〜{weeks[-1]} の外です。直し方：期間を広げるか end_week を直す")
    q: Dict[Tuple[str, str, str], int] = {}
    trace: Dict[str, List[dict]] = {}
    for k, e in keys.items():
        L = e["launch"]
        li = pos[L["start_week"]]
        frac = fractional_steady(e)
        tr = []
        for wi, w in enumerate(weeks):
            if wi < li:
                q[(k[0], k[1], w)] = 0
                tr.append({"week": w, "quantity": 0, "launch": None, "steady": None, "ramp": None})
                continue
            m = e.get("method")                        # 段 U2：M02 の組は、方式の入力から作った基本量（丸め前の lot）
            steady_row, steady = None, (m["lots"] if m else Decimal(L["param_1"]))
            for s in e["steady"]:                      # (a) the effective steady level of this week
                if pos[s["start_week"]] <= wi:
                    steady_row, steady = s, Decimal(s["param_1"])
            ramp = e["ramp"]
            in_ramp = ramp is not None and wi - li < ramp["param_1"]
            val = steady * ramp["param_2"] if in_ramp else steady   # (b) the ramp ratio
            extra = {}
            for p in e.get("promos", []):                           # (c) promotion x m / rebound x (1 - r)
                if pos[p["start_week"]] <= wi <= pos[p["end_week"]]:
                    val = val * p["param_1"]
                    extra["promo"] = dict(_src(p), factor=str(p["param_1"]))
                rb = p["rebound"]
                if rb is not None:
                    a = pos[p["end_week"]] + 1
                    if a <= wi < a + rb["param_1"]:
                        val = val * (1 - rb["param_2"])
                        extra["rebound"] = dict(_src(rb), factor=str(1 - rb["param_2"]),
                                                truncated=a + rb["param_1"] > len(weeks))
            qty = round_half_up(val)                                # (d) one rounding at the end
            q[(k[0], k[1], w)] = qty
            if m:   # 段 U2：M02 の組の週だけ。base ＝ 方式の入力の行、丸め直前（Decimal）と丸め直後（移動前）の数量
                extra.update(base={"input_id": m["input_id"], "version": m["version"], "row": m["row"]},
                             pre_round=str(val), rounded=qty)
            elif frac:   # 定常の lot が小数の M01 の組だけ（整数の組のトレースは前と同じ）
                extra.update(pre_round=str(val), rounded=qty)
            tr.append({"week": w, "quantity": qty, "launch": _src(L), "steady": _src(steady_row),
                       "ramp": _src(ramp) if in_ramp else None, **extra})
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
                                "b_rows": {"launch": bt["launch"], "steady": bt["steady"], "ramp": bt["ramp"],
                                           **{x: bt[x] for x in ("promo", "rebound", "base") if bt.get(x)}}})
                q[(k[0], k[1], w)] = a0 - sum(x["T"] for x in lst)
                ent["quantity"] = q[(k[0], k[1], w)]
                ent["shift"] = lst
            if e["shifts_in"]:
                ent = tidx[f"{k[0]}:{k[1]}"][w]
                ent["shift_in"] = [{"measure_id": s["measure_id"], "version": s["version"], "row": s["row"],
                                    "from_region": s["param_2"], "T": detail[s["row"]]["t"],
                                    "new_part": detail[s["row"]]["b0"] - detail[s["row"]]["t"]}
                                   for s in e["shifts_in"]]


def _rebound_truncation(keys, weeks) -> List[dict]:
    """per promo_rebound: the weeks in and out of the plan period (out > 0 = the rebound is cut at the last week)."""
    pos = {w: i for i, w in enumerate(weeks)}
    out = []
    for k, e in keys.items():
        for p in e.get("promos", []):
            rb = p["rebound"]
            if rb is None:
                continue
            a = pos[p["end_week"]] + 1
            inside = max(0, min(len(weeks), a + rb["param_1"]) - a)
            out.append({"measure_id": rb["measure_id"], "version": rb["version"], "row": rb["row"], "sku_id": k[0],
                        "region": k[1], "promo_measure_id": p["measure_id"], "weeks": rb["param_1"],
                        "in_period_weeks": inside, "out_of_period_weeks": rb["param_1"] - inside})
    return out


def rounding_summary(entries: List[dict]) -> dict:
    """段 U2: one pair's rounding gap (M02, or M01 with fractional steady lots) from its trace entries (weeks with pre_round). gap = rounded − pre-round
    (rounded = before any channel_shift); relative = |gap| ÷ pre-round (weeks with pre-round 0 are not judged).
    Steady weeks = no ramp, promotion or rebound. large = a steady week's relative gap >= ROUNDING_GAP_WARN."""
    weeks, cum, max_rel, n_steady = [], Decimal(0), None, 0
    for t in entries:
        if "pre_round" not in t:
            continue
        pre = Decimal(t["pre_round"])
        gap = Decimal(t["rounded"]) - pre
        cum += gap
        steady = not (t.get("ramp") or t.get("promo") or t.get("rebound"))
        rel = abs(gap) / pre if pre > 0 else None
        if steady and rel is not None:
            n_steady += 1
            max_rel = rel if max_rel is None or rel > max_rel else max_rel
        weeks.append({"week": t["week"], "pre_round": t["pre_round"], "rounded": t["rounded"], "gap": str(gap),
                      "cumulative_gap": str(cum), "steady_week": steady})
    return {"weeks": weeks, "cumulative_gap": str(cum), "steady_weeks": n_steady,
            "max_steady_relative_gap": None if max_rel is None else str(max_rel),
            "large": max_rel is not None and max_rel >= ROUNDING_GAP_WARN}


def steady_trace(keys: Dict[Tuple[str, str], dict], trace: Dict[str, List[dict]]) -> dict:
    """The M01 pairs whose steady lots / week are not integers: {"steady_base": {pair: ...}}, or {} (no key added)."""
    base = {}
    for k, e in keys.items():
        if fractional_steady(e):
            base[f"{k[0]}:{k[1]}"] = {
                "steady": [{**_src(r), "start_week": r["start_week"], "lots_pre_round": r["raw"]["param_1"],
                            "evidence_class": r["raw"]["evidence_class"]} for r in [e["launch"]] + e["steady"]],
                "rounding": rounding_summary(trace[f"{k[0]}:{k[1]}"])}
    return {"steady_base": base, "rounding_gap_warn": str(ROUNDING_GAP_WARN)} if base else {}


def method_trace(keys: Dict[Tuple[str, str], dict], mi, trace: Dict[str, List[dict]]) -> dict:
    """The trace keys of 段 U2 (only when the model has method inputs)."""
    _by, mrows, mraw, mpath = mi
    base = {}
    for k, e in keys.items():
        m = e.get("method")
        if not m:
            continue
        r = m["raw"]
        base[f"{k[0]}:{k[1]}"] = {
            "input_id": m["input_id"], "version": m["version"], "row": m["row"], "method_id": m["method_id"],
            **{c: r[c] for c in M02_VALUE_COLS}, **{c: r[c] for c in M02_NATURE_COLS.values()},
            "scope": m["scope"], "count_basis": r["count_basis"], "base_meaning": r["base_meaning"],
            "evidence_class": r["evidence_class"], "units_per_week": str(m["units_per_week"]),
            "cpu_size": m["cpu_size"], "lots_pre_round": str(m["lots"]),
            "rounding": rounding_summary(trace[f"{k[0]}:{k[1]}"])}
    return {"method_inputs_path": os.path.abspath(mpath),
            "method_inputs_sha256": hashlib.sha256(mraw).hexdigest(),
            "method_input_rows": [dict(r["raw"], _row=r["row"]) for r in mrows],
            "method_rule": "M02: base lots per week = visits_per_week x trial_rate x purchase_rate_after_trial x "
                           "units_per_purchase_visit / cpu_size (Decimal, no rounding on the way); it takes the place "
                           "of the channel_launch steady level; the ramp, promotion and rebound multiply it; one "
                           "rounding at the end; channel_shift after the rounding. Per M02 week: base = the method "
                           "input row, pre_round = just before the rounding, rounded = after the rounding and before "
                           "any channel_shift, quantity = final",
            "rounding_gap_warn": str(ROUNDING_GAP_WARN),
            "method_base": base}


def run(model_dir: str, plan_start: str, plan_end: str, out: str = None, log_path: str = None) -> dict:
    for lab, v in (("--plan-start", plan_start), ("--plan-end", plan_end)):
        try:
            parse_week(v)
        except ValueError as e:
            raise MeasureLogError(f"{lab}: {e}")
    mi = read_method_inputs(model_dir)
    keys, rows, raw, lpath = read_log(model_dir, log_path, method_keys=set(mi[0]) if mi else None)
    if mi:
        attach_method_inputs(keys, mi[0], read_cpu_size_strict(model_dir), lpath, mi[3])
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
        **({"promo_rule": "promo_uplift: x m during start_week..end_week (both included); promo_rebound: x (1 - r) for "
                          "param_1 weeks from the week after the promotion; applied after the ramp, before the one "
                          "rounding and before channel_shift",
            "rebound_truncation": _rebound_truncation(keys, weeks)}
           if any(r["measure_kind"] in ("promo_uplift", "promo_rebound") for r in rows) else {}),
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
    log.update(steady_trace(keys, trace))       # 定常の lot が小数の組があるときだけ
    if mi:      # 段 U2：方式の入力があるときだけ（無いモデルのトレースは段 B〜D のまま。キーも増やさない）
        log.update(method_trace(keys, mi, trace))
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
