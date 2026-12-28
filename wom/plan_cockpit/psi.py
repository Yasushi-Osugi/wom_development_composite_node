# -*- coding: utf-8 -*-
"""
エンジンの PSI を、開くたびに計画を回して読む（設計 段3 §2・§3・§5）。

    PsiRun(ws, cid)       案の有効モデル（run の money_model：model か run/model_alloc）を一時フォルダへ写し、子プロセス
                          （psi_run.py）で計画を回す。.result() が表を読み、照合 K1〜K4 をして、一時フォルダを消す
    read_tables(folder)   PSI・作れる量・要求の ID の表 → 週の並びの dict
    check_balance(t)      K2：前週の I ＋ P − 出荷 ＝ I（最初の週の前は Flow Check の期首の在庫）。工場から出た良品と
                          Supply Point の入荷が同じ週に同じ数であること

PSI は保存しない（output/ に何も残さない）。元の案のフォルダは読むだけ。照合が 1 つでも通らなければ PsiError
（理由と直し方）で、数字を返さない。工場と Supply Point の読み元は view_psi.py（§3.4）。

週末の未納は、要求の ID（Lot_ID）ごとの要求週と納品週から数える：その週末までに要求され、まだ納品されていない ID の数。
分け方は Flow Check の表 2（期限内・早い・遅れ・期末の未納）と同じで、合計が表 2 と同じことを確かめる。CO は使わない。
"""
from __future__ import annotations

import atexit
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BUCKETS = ("P", "S", "ship", "CO", "I")
SNAP_KEYS = ("config", "period", "products", "forward", "backward")     # ppc は回さない。psi は表から作り直して比べる
NODE_KEYS = ("opening_I", "receipt_sum", "ship_sum", "closing_I")
MARKET_KEYS = ("demand", "on_time", "early", "late", "backlog_end")


class PsiError(Exception):
    """The plan could not be rerun, or the rerun is not the plan of the case (the message says why and how to fix)."""


class PsiCancelled(Exception):
    pass


def _rows(path: str) -> List[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _hash_dir(d: str) -> Dict[str, str]:
    out = {}
    for root, _ds, fs in os.walk(d):
        for fn in fs:
            p = os.path.join(root, fn)
            with open(p, "rb") as f:
                out[os.path.relpath(p, d).replace("\\", "/")] = hashlib.sha256(f.read()).hexdigest()
    return out


# ── 表を読む ──────────────────────────────────────────────────────────
def read_capable(path: str) -> Dict[str, Dict[str, List[Optional[float]]]]:
    """{product: {factory: 作れる量（良品）の週の並び}} of a capacity.csv: shippable_soft, 0 in a closed week, None
    when not set."""
    out: Dict[str, Dict[str, list]] = {}
    for r in _rows(path):
        v = 0.0 if r.get("closed") == "1" else (float(r["shippable_soft"]) if r["shippable_soft"] else None)
        out.setdefault(r["product"], {}).setdefault(r["factory"], []).append(v)
    return out


def read_tables(folder: str) -> dict:
    series: Dict[str, Dict[str, dict]] = {}
    kind: Dict[str, str] = {}
    weeks: List[str] = []
    seen = set()
    for r in _rows(os.path.join(folder, "psi.csv")):
        if r["week"] not in seen:
            seen.add(r["week"])
            weeks.append(r["week"])
        kind[r["node_id"]] = r["node_type"]
        s = series.setdefault(r["product"], {}).setdefault(r["node_id"], {b: [] for b in BUCKETS})
        for b in BUCKETS:
            if r[b] == "":
                raise PsiError(f"{r['product']} {r['node_id']} {r['week']} の出荷の記録が無い（要求では埋めない）")
            s[b].append(int(r[b]))
    widx = {w: i for i, w in enumerate(weeks)}
    n = len(weeks)
    channels: Dict[str, Dict[str, dict]] = {p: {} for p in series}
    for p, nodes in series.items():
        for nd in nodes:
            if kind[nd] == "leaf_out":
                channels[p][nd] = dict({k: 0 for k in MARKET_KEYS}, unmet=[0] * n, undelivered=[0] * n)
    for r in _rows(os.path.join(folder, "requests.csv")):
        c = channels[r["product"]][r["node_id"]]
        a = widx[r["request_week"]]
        z = widx[r["ship_week"]] if r["ship_week"] else None
        c["demand"] += 1
        c["backlog_end" if z is None else "on_time" if z == a else "early" if z < a else "late"] += 1
        for w in range(a, n if z is None else z):          # 週末に未納：要求した週から、納品した週の前の週まで
            c["unmet"][w] += 1
        if z is None:
            c["undelivered"][a] += 1                        # 計画の期間に届かない要求（要求の週）
    fc = {(r["product"], r["node"]): r for r in _rows(os.path.join(folder, "flow_check_nodes.csv"))}
    opening = {p: {nd: int(fc[(p, nd)]["opening_I"]) for nd in nodes} for p, nodes in series.items()}
    return {"weeks": weeks, "products": list(series), "kind": kind, "series": series, "channels": channels,
            "opening": opening, "capable": read_capable(os.path.join(folder, "capacity.csv"))}


# ── 照合 ──────────────────────────────────────────────────────────────
def check_balance(t: dict) -> None:
    """K2."""
    for p, nodes in t["series"].items():
        for nd, s in nodes.items():
            prev = t["opening"][p][nd]
            for i, w in enumerate(t["weeks"]):
                if prev + s["P"][i] - s["ship"][i] != s["I"][i]:
                    raise PsiError(f"K2：{p} {nd} {w} の在庫が合わない（前週の在庫 {prev} ＋ 入り {s['P'][i]} − 出荷 "
                                   f"{s['ship'][i]} ≠ 在庫 {s['I'][i]}）")
                prev = s["I"][i]
        moms = [nd for nd in nodes if t["kind"][nd] == "mom"]
        for sp in [nd for nd in nodes if t["kind"][nd] == "supply_point"]:
            out = [sum(nodes[m]["ship"][i] for m in moms) for i in range(len(t["weeks"]))]
            if out != nodes[sp]["P"]:
                i = next(i for i, x in enumerate(out) if x != nodes[sp]["P"][i])
                raise PsiError(f"K2：{p} {t['weeks'][i]} の、工場から出た良品 {out[i]} と、{sp} の入り "
                               f"{nodes[sp]['P'][i]} が違う")


def psi_summary(t: dict) -> dict:
    """The psi part of snapshot.json, made again from the tables (P・S・I・CO, sums and the weekly md5)."""
    out: Dict[str, dict] = {}
    for p, nodes in t["series"].items():
        for nd, s in nodes.items():
            h = hashlib.md5(json.dumps([s["P"], s["S"], s["I"], s["CO"]]).encode()).hexdigest()[:12]
            out.setdefault(p, {})[nd] = {"P": sum(s["P"]), "S": sum(s["S"]), "I_sum": sum(s["I"]),
                                         "I_max": max(s["I"], default=0), "CO": sum(s["CO"]), "series_md5": h}
    return out


def _check_record(t: dict, folder: str, run_dir: str, model_name: str) -> None:
    """K1: the PSI summary, the period, the plugins and Flow Check's shipments and deliveries equal the record."""
    with open(os.path.join(folder, "snapshot.json"), encoding="utf-8") as f:
        new = json.load(f)
    with open(os.path.join(run_dir, "snapshot.json"), encoding="utf-8") as f:
        old = json.load(f)
    bad = [k for k in SNAP_KEYS if new.get(k) != old.get(k)]
    if bad:
        raise PsiError(f"K1：回した計画の {'・'.join(bad)} が、案の記録（run/snapshot.json）と違う")
    mine = psi_summary(t)
    if mine != old.get("psi"):
        diff = [f"{p} {nd}" for p in sorted(set(mine) | set(old.get("psi") or {}))
                for nd in sorted(set(mine.get(p, {})) | set((old.get("psi") or {}).get(p, {})))
                if mine.get(p, {}).get(nd) != (old.get("psi") or {}).get(p, {}).get(nd)]
        raise PsiError(f"K1：回した計画の PSI の要約が、案の記録（run/snapshot.json）と違う（{'・'.join(diff[:4])}"
                       f"{' …' if len(diff) > 4 else ''}）")
    rec = os.path.join(run_dir, "flow_check", model_name)
    for name, idc, keys in (("flow_check_nodes.csv", ("product", "node"), NODE_KEYS),
                            ("flow_check_market.csv", ("product", "leaf"), MARKET_KEYS)):
        if not os.path.exists(os.path.join(rec, name)):
            raise PsiError(f"K1：案の記録に run/flow_check/{model_name}/{name} が無い")
        a, b = ({tuple(r[k] for k in idc): tuple(int(float(r[k])) for k in keys) for r in _rows(os.path.join(d, name))}
                for d in (folder, rec))
        if a != b:
            k = next(k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k))
            raise PsiError(f"K1：回した計画の Flow Check が、案の記録と違う（{' '.join(k)}：{a.get(k)} と {b.get(k)}）")
    # 表そのもの（画面に出す数）も、同じ Flow Check と合うこと
    nodes = {(r["product"], r["node"]): int(r["ship_sum"]) for r in _rows(os.path.join(rec, "flow_check_nodes.csv"))}
    market = {(r["product"], r["leaf"]): r for r in _rows(os.path.join(rec, "flow_check_market.csv"))}
    for p, sr in t["series"].items():
        for nd, s in sr.items():
            if sum(s["ship"]) != nodes[(p, nd)]:
                raise PsiError(f"K1：{p} {nd} の出荷の合計 {sum(s['ship'])} が、Flow Check の {nodes[(p, nd)]} と違う")
        for nd, c in t["channels"][p].items():
            if any(c[k] != int(market[(p, nd)][k]) for k in MARKET_KEYS):
                raise PsiError(f"K1：{p} {nd} の要求の ID の分け方が、Flow Check の表 2 と違う")


def _check_inventory(t: dict, run_dir: str) -> None:
    """K3: the stock at the Supply Point = 段2's factory stock (vc_inventory_weekly.csv, finished), every week."""
    inv: Dict[tuple, float] = {}
    for r in _rows(os.path.join(run_dir, "vc", "vc_inventory_weekly.csv")):
        if r["location_kind"] == "node" and r["item"] == "finished":
            k = (r["product"], r["location"], r["week"])
            inv[k] = inv.get(k, 0.0) + float(r["lots"])
    for p, nodes in t["series"].items():
        moms = [nd for nd in nodes if t["kind"][nd] == "mom"]
        for sp in [nd for nd in nodes if t["kind"][nd] == "supply_point"]:
            for i, w in enumerate(t["weeks"]):
                vc = sum(inv.get((p, m, w), 0.0) for m in moms)
                if abs(vc - nodes[sp]["I"][i]) > 1e-6:
                    raise PsiError(f"K3：{p} {w} の工場の在庫が違う（PSI の {sp} は {nodes[sp]['I'][i]}、"
                                   f"vc_inventory_weekly.csv の {'・'.join(moms)} は {vc:g}）。どちらを正とするかは設計で決める")


def _check_deliveries(t: dict, summary: dict) -> None:
    """K4: deliveries counted by the request's Lot_ID (every request of the plan period, as the case's summary does)."""
    want = {k: int(v) for k, v in (summary.get("deliveries_by_sku") or {}).items()}
    got = {p: sum(c["on_time"] + c["early"] + c["late"] for c in ch.values()) for p, ch in t["channels"].items()}
    if want != got:
        raise PsiError(f"K4：販路の納品 {got} が、案の記録の納品 {want} と違う")


# ── 回す ──────────────────────────────────────────────────────────────
_LIVE: set = set()                 # 回している途中のもの（窓を閉じて終わるときも、子プロセスと一時フォルダを残さない）


@atexit.register
def _close_all() -> None:
    for x in list(_LIVE):
        x.close()


class PsiRun:
    """One rerun of a case's plan in a child process, on a temporary copy of its effective model."""

    def __init__(self, ws: str, cid: str):
        from wom.cockpit import cases as C
        self.ws, self.cid, self.proc, self.tmp = ws, cid, None, None
        self.cdir = C.case_dir(ws, cid)
        self.case = C.read_case(ws, cid)
        self.run = self.case.get("run") or {}
        ch = C.changed_files(ws, cid)
        if ch:
            raise PsiError(f"K1：案 {cid} の入力が、実行の後に変わった（{', '.join(ch[:4])}{' …' if len(ch) > 4 else ''}）")
        if self.run.get("state") != C.ST_DONE or not self.run.get("plugins"):
            raise PsiError(f"K1：案 {cid} に、済みの実行の記録（プラグインの組）が無い")
        self.model = os.path.join(self.cdir, self.run.get("money_model") or "model")
        self.before = self._state()
        self.tmp = tempfile.mkdtemp(prefix="wom_psi_")
        _LIVE.add(self)
        try:
            name = os.path.basename(self.model)
            copy = os.path.join(self.tmp, name)
            shutil.copytree(self.model, copy)
            self.out = os.path.join(self.tmp, "out")
            os.makedirs(self.out)
            self.log = open(os.path.join(self.tmp, "log.txt"), "wb")
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
            self.proc = subprocess.Popen(
                [sys.executable, "-m", "wom.plan_cockpit.psi_run", "--model-dir", copy, "--plugins",
                 self.run["plugins"], "--out", self.out], cwd=REPO, env=env, stdout=self.log, stderr=self.log,
                stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except BaseException:
            self.close()
            raise

    def _state(self) -> tuple:
        with open(os.path.join(self.cdir, "case.json"), "rb") as f:
            return _hash_dir(self.model), _hash_dir(os.path.join(self.cdir, "model")), f.read()

    def result(self, cancel=None) -> dict:
        """The tables after K1〜K4. Raises PsiError; the temporary files are gone either way."""
        try:
            while True:
                try:
                    code = self.proc.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if cancel is not None and cancel.is_set():
                        raise PsiCancelled() from None
            self.log.close()
            if code != 0:
                with open(os.path.join(self.tmp, "log.txt"), encoding="utf-8", errors="replace") as f:
                    tail = [x for x in f.read().splitlines() if x.strip()][-3:]
                raise PsiError("計画を回せなかった：" + "／".join(tail))
            t = read_tables(self.out)
            run_dir = os.path.join(self.cdir, "run")
            _check_record(t, self.out, run_dir, os.path.basename(self.model))
            check_balance(t)
            _check_inventory(t, run_dir)
            _check_deliveries(t, self.run.get("summary") or {})
            if self._state() != self.before:
                raise PsiError(f"K1：計画を回している間に、案 {self.cid} の入力が変わった")
            t["computed"] = True
            return t
        except (OSError, KeyError, ValueError) as e:
            raise PsiError(f"PSI の表を読めない：{type(e).__name__} {e}") from e
        finally:
            self.close()

    def close(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        if getattr(self, "log", None) is not None:
            self.log.close()
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
        _LIVE.discard(self)
