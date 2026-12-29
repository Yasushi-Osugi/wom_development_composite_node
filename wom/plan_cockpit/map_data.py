# -*- coding: utf-8 -*-
"""
地図と経営コックピットの接続デモ：保存済みの表から、地図のデータへの薄い変換（設計 接続デモ v0.2 §4）。計画は回さない。

    load_case(ws, cid, generation)   1 つの案の地図のデータ（MapCase）。読めない・由来が合わないときは MapDataError（理由）
    check_totals(mc)                 ② 全期間の納品・需要・計画の終わりの未納 ＝ 案の記録（case.json の summary）
    check_psi(mc, psi)               ① 出荷・到着 ＝ エンジンの PSI の出荷・P（製品 × 拠点 × 週） ③ 週末の未納 ＝ 数量編の数え方

出どころ：出荷・輸送中・到着・販売は run/vc/vc_shipments.csv.gz、在庫は vc_inventory_weekly.csv（完成品。工場の在庫は
Supply Point の週末の在庫 I と同じ数）、週末の未納は有効モデルの demand_forecast.csv と出荷の表の Lot_ID・納品の週。
PSI の S（要求）と CO は保存されていない：FlowData.missing に書き、UNKNOWN を入れる（0 で埋めない）。

計画の ID は、作業場 ＋ 案 ＋ 入力のハッシュ ＋ 読み込みの世代。表示を混ぜないための鍵で、由来の証明ではない。由来は、案の状態
（済み・入力が変わっていない）、有効なモデル、vc_run_info.json のハッシュ、上の照合を合わせて確かめる。
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

from wom.finance.weeks import week_range
from wom.valuechain.records import K_CONSUMER, NodeInfo, PlanRecords, Shipment
from wom.worldmap_ne.flows import CO_IDX, I_IDX, P_IDX, S_IDX, UNKNOWN, FlowData

Key = Tuple[str, str]                        # (product, node)


class MapDataError(Exception):
    """The map cannot be drawn from the stored tables of a case (the message says why)."""


@dataclass
class MapCase:
    case: str
    name: str
    model_dir: str
    flows: FlowData
    kind: Dict[str, str]                     # node -> 木の役割（leaf_in / mom / supply_point / dad / leaf_out）
    plant_sp: Dict[Key, str]                 # (product, 工場) -> その製品の Supply Point
    channel_type: Dict[str, str]             # 販路 -> external / own / online
    ship: Dict[Key, np.ndarray]              # 拠点から出た lot（週）
    receipt: Dict[Key, np.ndarray]           # 拠点に着いた lot（週）。計画の期間の中の到着だけ
    inventory: Dict[Key, np.ndarray]         # 週末の完成品の在庫。工場の在庫は Supply Point の鍵に 1 回だけ
    demand: Dict[Key, np.ndarray]            # 販路に求められた lot（週）
    sales: Dict[Key, np.ndarray]             # 販路で納品・販売が済んだ lot（週）
    unmet: Dict[Key, np.ndarray]             # 販路の週末の未納
    units_per_lot: float
    summary: dict
    source: Dict[str, str] = field(default_factory=dict)

    @property
    def weeks(self) -> List[str]:
        return self.flows.week_labels

    @property
    def products(self) -> List[str]:
        return sorted({p for p, _n in self.flows.node_keys})

    def channels(self, product: str) -> List[str]:
        return [n for p, n in self.unmet if p == product]


def plan_key(ws: str, cid: str, hashes: Dict[str, str], generation: int) -> str:
    h = hashlib.sha256(json.dumps(sorted(hashes.items())).encode("utf-8")).hexdigest()[:12]
    return f"{os.path.basename(os.path.normpath(ws))}/{cid}/{h}/{generation}"


def _tree(model: str) -> Dict[Key, NodeInfo]:
    st = pd.read_csv(os.path.join(model, "sc_tree_master.csv"), dtype=str, keep_default_na=False)
    out: Dict[Key, NodeInfo] = {}
    for r in st.to_dict("records"):
        lt = int(float(r["lt_wks"] or 0))
        tlt = int(float(r.get("transit_lt_wks") or 0)) or lt
        out[(r["product_name"], r["node_name"])] = NodeInfo(
            r["product_name"], r["node_name"], "", r["node_type"], r["parent_node"] or None, [], lt, tlt,
            side="in" if r["side"] == "inbound" else "out")
    for (p, n), ni in out.items():
        if ni.parent:
            out[(p, ni.parent)].children.append(n)
    return out


def _by_week(d: pd.DataFrame, node: str, week: str, keys: List[Key], n: int) -> Dict[Key, np.ndarray]:
    out = {k: np.zeros(n, dtype=np.int64) for k in keys}
    for (p, nd, w), lots in d.groupby(["product", node, week]).lots.sum().items():
        if (p, nd) in out:
            out[(p, nd)][int(w)] += int(lots)
    return out


def load_case(ws: str, cid: str, generation: int = 0) -> MapCase:
    from wom.cockpit import cases as C
    if not os.path.isdir(ws) or cid not in C.case_ids(ws):
        raise MapDataError(f"計算結果のフォルダ {ws} に案 {cid} が無い")
    st = C.status(ws, cid)
    if st["state"] != C.ST_DONE:
        raise MapDataError(f"案 {cid} は「{st['state']}」{('（' + st['reason'] + '）') if st['reason'] else ''}")
    case = C.read_case(ws, cid)
    run = case["run"]
    cdir = C.case_dir(ws, cid)
    model, vc = os.path.join(cdir, run.get("money_model") or "model"), os.path.join(cdir, "run", "vc")
    try:
        return _read(ws, cid, case, run, model, vc, generation)
    except (OSError, KeyError, ValueError) as e:
        raise MapDataError(f"案 {cid} の保存済みの表を読めない：{type(e).__name__} {e}") from e


def _check_source(cid: str, info: dict, model: str, run: dict) -> None:
    for name, want in info["model_hashes"].items():
        p = os.path.join(model, name)
        if not os.path.isfile(p):
            raise MapDataError(f"案 {cid} の出荷の表を作ったモデルのファイル {name} が、有効なモデルに無い")
        with open(p, "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != want:
                raise MapDataError(f"案 {cid} の出荷の表は、今の有効なモデルから作られていない（{name} が違う）")
    if set((info.get("plugins") or "").split(",")) != set((run.get("plugins") or "").split(",")):
        raise MapDataError(f"案 {cid} の出荷の表のプラグインの組が、案の記録と違う")


def _read(ws, cid, case, run, model, vc, generation) -> MapCase:
    with open(os.path.join(vc, "vc_run_info.json"), encoding="utf-8") as f:
        info = json.load(f)
    _check_source(cid, info, model, run)
    w0, w1, n = info["weeks"]
    weeks = week_range(w0, w1)
    if len(weeks) != n:
        raise MapDataError(f"案 {cid} の週の数 {n} が、{w0}〜{w1} と合わない")
    nodes = _tree(model)
    s = pd.read_csv(os.path.join(vc, "vc_shipments.csv.gz"), keep_default_na=False,
                    dtype={"arrival_week_index": str, "edge": str, "to": str})
    if len(s) != info["shipments"]:
        raise MapDataError(f"案 {cid} の出荷の表の行の数 {len(s):,} が、記録の {info['shipments']:,} と違う")
    if (s.lots != 1).any() or any(weeks[i] != w for i, w in s[["ship_week_index", "ship_week"]].drop_duplicates()
                                  .itertuples(index=False)):
        raise MapDataError(f"案 {cid} の出荷の表の lot か週の番号が、読める形でない")
    ships = [Shipment(a.ship_id, a.product, a.lot_id, a.node, a.node_id, int(a.ship_week_index), 0, a.kind, a.phys_from,
                      a.to, a.edge, int(float(a.arrival_week_index)) if a.arrival_week_index else None,
                      bool(a.arrival_in_horizon), float(a.units), a.item) for a in s.itertuples(index=False)]
    fl = FlowData.from_records(PlanRecords(plan_key(ws, cid, run["input_hashes"], generation), weeks,
                                           float(info["cpu_size"]), nodes, ships))
    fl.lot_flow_mode = info.get("lot_flow_mode", "")
    keys = list(fl.node_keys)

    ship = _by_week(s, "node", "ship_week_index", keys, n)
    arr = s[(s.arrival_in_horizon == 1) & (s.arrival_week_index != "")].copy()
    arr["arr"] = arr.arrival_week_index.astype(float).astype(int)
    receipt = _by_week(arr, "to", "arr", keys, n)
    sales = {k: v for k, v in _by_week(s[s.kind == K_CONSUMER], "node", "ship_week_index", keys, n).items()
             if nodes[k].node_type == "leaf_out"}

    plant_sp: Dict[Key, str] = {}
    for p in {p for p, _n in keys}:
        moms = [x for (q, x), ni in nodes.items() if q == p and ni.is_terminal_mom]
        sps = [x for (q, x), ni in nodes.items() if q == p and ni.node_type == "supply_point"]
        if len(moms) != 1 or len(sps) != 1:
            raise MapDataError(f"{p} の工場が {len(moms)} つ、Supply Point が {len(sps)} つある（工場の在庫を、工場ごとに分けられない）")
        plant_sp[(p, moms[0])] = sps[0]
    inv = pd.read_csv(os.path.join(vc, "vc_inventory_weekly.csv"), keep_default_na=False)
    inv = inv[inv.location_kind == "node"]
    done = _by_week(inv[inv["item"] == "finished"], "location", "week_index", keys, n)
    inventory = {k: v for k, v in done.items() if k not in plant_sp and nodes[k].node_type != "leaf_in"}
    for (p, mom), sp in plant_sp.items():
        inventory[(p, sp)] = done[(p, mom)]            # 工場の完成品の在庫 ＝ Supply Point の週末の在庫（1 回だけ）

    d = pd.read_csv(os.path.join(model, "demand_forecast.csv"), dtype={"week": str}, keep_default_na=False)
    pos = {w: i for i, w in enumerate(weeks)}
    demand = {k: np.zeros(n, dtype=np.int64) for k in sales}
    for r in d.itertuples(index=False):
        q = float(r.quantity or 0)
        if q == 0:
            continue
        if q != int(q) or (r.sku_id, r.region) not in demand or r.week not in pos:
            raise MapDataError(f"案 {cid} の需要の行（{r.sku_id} {r.region} {r.week} {r.quantity}）を、販路と週の lot に置けない")
        demand[(r.sku_id, r.region)][pos[r.week]] += int(q)
    unmet = _unmet(cid, s[s.kind == K_CONSUMER], demand, pos, n)

    # 地図の配列へ（保存されていないものは UNKNOWN のまま）
    fl.psi[:] = UNKNOWN
    fl.unmet = np.zeros((n, len(keys)), dtype=np.int64)
    fl.missing = ("S", "CO")
    for j, k in enumerate(keys):
        if nodes[k].node_type != "leaf_in":
            fl.psi[:, j, P_IDX] = receipt[k]
        if k in inventory:
            fl.psi[:, j, I_IDX] = inventory[k]
        if k in unmet:
            fl.unmet[:, j] = unmet[k]
    assert (fl.psi[:, :, [S_IDX, CO_IDX]] == UNKNOWN).all()

    a = pd.read_csv(os.path.join(model, "vc_node_assignment.csv"), dtype=str, keep_default_na=False)
    ctype = {r.node_id: r.channel_type for r in a.itertuples(index=False) if r.channel_type}
    return MapCase(cid, case.get("name", ""), model, fl, {nd: nodes[(p, nd)].node_type for p, nd in keys}, plant_sp, ctype,
                   ship, receipt, inventory, demand, sales, unmet, float(info["cpu_size"]), run.get("summary") or {},
                   {"workspace": ws, "code": (info.get("code") or {}).get("code_sha", ""), "vc_plan_id": info["plan_id"],
                    "model": model, "finished": run.get("finished", "")})


def _unmet(cid: str, sold: pd.DataFrame, demand: Dict[Key, np.ndarray], pos: Dict[str, int], n: int) -> Dict[Key, np.ndarray]:
    """週末の未納：その週末までに要求され、まだ納品されていない要求の ID の数（段3 §3.5 と同じ数え方。CO は使わない）。"""
    from wom.model.lot_generator import LotIDGenerator
    asked: Dict[Key, np.ndarray] = {k: np.zeros(n, dtype=np.int64) for k in demand}
    closed = {k: np.zeros(n, dtype=np.int64) for k in demand}
    seen = set()
    for lot, node, w in sold[["lot_id", "node", "ship_week_index"]].itertuples(index=False):
        sku, leaf, week, _seq = LotIDGenerator.parse(lot)
        k = (sku, leaf)
        if lot in seen or k not in demand or node != leaf or week not in pos:
            raise MapDataError(f"案 {cid} の納品の Lot_ID {lot} を、販路 {node} の要求に対応させられない")
        seen.add(lot)
        a = pos[week]
        asked[k][a] += 1
        closed[k][max(a, int(w))] += 1                 # 要求の前の納品は、未納にならない
    for k in demand:
        if (asked[k] > demand[k]).any():
            raise MapDataError(f"案 {cid} の {k[0]} {k[1]} に、需要より多い納品の ID がある週がある")
    return {k: np.cumsum(demand[k]) - np.cumsum(closed[k]) for k in demand}


# ── 照合 ──────────────────────────────────────────────────────────────
def check_totals(mc: MapCase) -> List[str]:
    out = []
    s = mc.summary
    for p in mc.products:
        ks = [k for k in mc.sales if k[0] == p]
        got = {"納品": sum(int(mc.sales[k].sum()) for k in ks), "需要": sum(int(mc.demand[k].sum()) for k in ks)}
        for what, rec in (("納品", "deliveries_by_sku"), ("需要", "demand_by_sku")):
            want = (s.get(rec) or {}).get(p)
            if want is None or int(want) != got[what]:
                out.append(f"②：案 {mc.case} の {p} の{what} {got[what]:,} lot が、案の記録の {want} と違う")
        end = sum(int(mc.unmet[k][-1]) for k in ks)
        if got["需要"] - got["納品"] != end:
            out.append(f"②：案 {mc.case} の {p} の計画の終わりの未納 {end:,} lot が、需要と納品の差 {got['需要'] - got['納品']:,} と違う")
    want = {k: int(v) for k, v in (s.get("backlog_end_by_key") or {}).items() if v}
    mine = {f"{p}:{c}": int(v[-1]) for (p, c), v in mc.unmet.items() if v[-1]}
    if want != mine:
        out.append(f"②：案 {mc.case} の計画の終わりの未納（販路ごと）が、案の記録と違う")
    return out


def _differs(mc: MapCase, no: str, what: str, k: Key, mine, theirs) -> List[str]:
    a, b = np.asarray(mine), np.asarray(theirs)
    if a.shape != b.shape:
        return [f"{no}：案 {mc.case} の {k[0]} {k[1]} の{what}の週の数が違う"]
    i = np.flatnonzero(a != b)
    return [] if not len(i) else [f"{no}：案 {mc.case} の {k[0]} {k[1]} {mc.weeks[i[0]]} の{what}が違う"
                                  f"（地図 {a[i[0]]}、5 画面の PSI {b[i[0]]}。違う週は {len(i)}）"]


def check_psi(mc: MapCase, psi: dict) -> List[str]:
    if psi["weeks"] != mc.weeks:
        return [f"①：案 {mc.case} の週の並びが、5 画面の PSI と違う"]
    want = {(p, nd) for p, x in psi["series"].items() for nd in x}
    if want != set(mc.flows.node_keys):
        return [f"①：案 {mc.case} の拠点が、5 画面の PSI と違う"]
    out: List[str] = []
    for k in mc.flows.node_keys:
        s = psi["series"][k[0]][k[1]]
        out += _differs(mc, "①", "出荷", k, mc.ship[k], s["ship"])
        if mc.kind[k[1]] != "leaf_in":                 # 原料の入りは、出荷の表に無い
            out += _differs(mc, "①", "到着", k, mc.receipt[k], s["P"])
        if k in mc.inventory:
            out += _differs(mc, "①", "在庫", k, mc.inventory[k], s["I"])
        if k in mc.unmet:
            out += _differs(mc, "③", "週末の未納", k, mc.unmet[k], psi["channels"][k[0]][k[1]]["unmet"])
    return out
