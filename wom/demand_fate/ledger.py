# -*- coding: utf-8 -*-
"""
wom/demand_fate/ledger.py — 段階 A（案 X）：末端の要求の Lot_ID ごとの行方の分類と、台帳・週の収支
================================================================================================
設計：requests/WOM_DemandPlanning_StageA_Quantities_and_DemandFate_v0.1.md（§2 照合式、§3 指定表、§4 台帳、
§5.1 案 X、§6.1 繰越期限の数え方、§7 受入）。依頼：RequestLetter_DemandPlanning_StageA_DemandFateLedger_X。

計画は変えない。入力は、末端（leaf_out）の要求の Lot_ID（要求週は Lot_ID から）と、その実出荷週だけ。

区分（1 つの要求は 1 つの区分にだけ入る）：
    on_time                 当週に充足（実出荷週 ≦ 要求週。末端では前倒しの出荷は起きない）
    carried_fulfilled       期限内に繰り越して充足（fate=carry、要求週 ＜ 実出荷週 ≦ 要求週 ＋ 有効週数）
    fulfilled_undetermined  行き先未判定のまま、計画で出荷された（判定の前に届いた。方針上の充足に入れる）
    lost                    失った（lose：要求週に届かなかった〔not_available〕。carry：期限の週の終わりに残った
                            〔expired〕。未判定から判定で lose〔判定の理由〕）
    end_carry               期末の繰越（carry、最後の週の終わりに期限内で未出荷）
    undetermined            期末の行き先未判定（失った需要の台帳には入れない）

繰越期限（§6.1、2026-12-10 決定）：要求週 W10・有効週数 2 → W11・W12 まで充足でき、W12 の終わりに失効。
週の中では充足が先、失効があと。期限は元の要求週から数える（未判定から繰越へ移しても同じ）。

照合式（§2）：週ごと・製品×販路ごとに
    期首繰越 ＋ 期首の行き先未判定 ＋ 当週の新規要求 ＝ 当週の方針上の充足 ＋ 期末繰越 ＋ 当週の失った需要 ＋ 期末の行き先未判定
元の計画の出荷は別の数量：元の計画の出荷 ＝ 方針上の充足 ＋ 失った需要のうち計画上は後で出荷された量。
CO の全週の和は使わない（lot × 週で、数量ではない。調査報告 M1）。
"""
from __future__ import annotations

import csv
import hashlib
import math
import os
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple

POLICY_FILE = "demand_fate_policy.csv"
POLICY_COLS = ["sku_id", "region", "fate", "carry_expire_weeks", "reason"]
FATES = ("carry", "lose")
INF = math.inf

FULFILLED = ("on_time", "carried_fulfilled", "fulfilled_undetermined")
CATEGORIES = FULFILLED + ("lost", "end_carry", "undetermined")
DEFAULT_LOSE_REASON = "表に行がない製品×販路（指定表を置いたモデルの既定：失う。設計書 §6）"


class DemandFateError(ValueError):
    """The table cannot be read, or the classification cannot be made (stop, nothing is written)."""


# ── the policy table ─────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class FateRule:
    fate: str                       # carry / lose
    expire: Optional[int]           # carry_expire_weeks (None = no limit); only for carry
    reason: str
    from_table: bool


@dataclass
class FatePolicy:
    rules: Dict[Tuple[str, str], FateRule]
    version: str                    # policy_version: file name + sha256 (12)
    path: str = ""

    def rule(self, sku: str, region: str) -> FateRule:
        r = self.rules.get((sku, region))
        if r is not None:
            return r
        return FateRule("lose", None, DEFAULT_LOSE_REASON, False)


def read_policy(path: str) -> FatePolicy:
    """Read demand_fate_policy.csv. Stops (DemandFateError) on a missing column, an unknown fate, a
    non-integer or negative carry_expire_weeks, a carry_expire_weeks on a lose row, or a duplicate key."""
    with open(path, "rb") as f:
        raw = f.read()
    ver = f"{os.path.basename(path)}@sha256:{hashlib.sha256(raw).hexdigest()[:12]}"
    text = raw.decode("utf-8-sig")
    rows = list(csv.DictReader(text.splitlines()))
    cols = [c.strip() for c in (csv.DictReader(text.splitlines()).fieldnames or [])]
    miss = [c for c in POLICY_COLS if c not in cols]
    if miss:
        raise DemandFateError(f"{path}: 列が足りません {miss}（列は {POLICY_COLS}）")
    rules: Dict[Tuple[str, str], FateRule] = {}
    for i, r in enumerate(rows, start=2):
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
        key = (r["sku_id"], r["region"])
        if not key[0] or not key[1]:
            raise DemandFateError(f"{path} の {i} 行目：sku_id と region は空にできません")
        if key in rules:
            raise DemandFateError(f"{path} の {i} 行目：{key[0]} × {key[1]} の行が重複しています")
        fate = r["fate"].lower()
        if fate not in FATES:
            raise DemandFateError(f"{path} の {i} 行目：fate={r['fate']!r} は carry か lose")
        ex = r["carry_expire_weeks"]
        expire: Optional[int] = None
        if ex != "":
            if fate != "carry":
                raise DemandFateError(f"{path} の {i} 行目：carry_expire_weeks は fate=carry のときだけ書けます")
            try:
                expire = int(ex)
                if expire < 0 or str(expire) != ex.lstrip("+"):
                    raise ValueError
            except ValueError:
                raise DemandFateError(f"{path} の {i} 行目：carry_expire_weeks={ex!r} は 0 以上の整数（空欄＝期限なし）")
        rules[key] = FateRule(fate, expire, r["reason"], True)
    return FatePolicy(rules, ver, path)


# ── classification ───────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Request:
    lot_id: str
    sku_id: str
    region: str
    req: int                        # request week index (from the Lot_ID)
    ship: Optional[int]             # actual shipment week index of the leaf (None = not shipped in the plan)
    boundary: bool = False          # plan_boundary_flag: the upstream need falls before the plan start


@dataclass(frozen=True)
class Decision:
    """A change of an undetermined request (test data in stage A; §7-10): at the end of `week` it becomes
    carry or lose. The request week stays the original one."""
    week: int
    fate: str                       # carry / lose
    reason: str = "cancelled"
    basis: str = "assumed"


@dataclass
class LotFate:
    lot_id: str
    sku_id: str
    region: str
    req: int
    ship: Optional[int]
    fate: str                       # carry / lose / undetermined (the rule that judged it)
    expire: Optional[int]
    category: str
    event: Optional[int]            # fulfilled week or lost week (None for end_carry / undetermined)
    lost_reason: str = ""
    lost_basis: str = ""
    shipped_later: bool = False     # lost, but shipped later in the plan
    boundary: bool = False
    undet_from: Optional[int] = None
    decided: Optional[int] = None   # week the undetermined state ended (decision week)
    rule_reason: str = ""

    def state_end(self, w: int) -> str:
        """none / undet / carry / fulfilled / lost at the end of week w"""
        if w < self.req:
            return "none"
        if self.event is not None and w >= self.event:
            return "fulfilled" if self.category in FULFILLED else "lost"
        if self.category == "undetermined":
            return "undet"
        if self.undet_from is not None and (self.decided is None or w < self.decided):
            return "undet"
        return "carry"


def classify(requests: Iterable[Request], n_weeks: int, report_idx: int, policy: FatePolicy,
             undetermined: Optional[Set[str]] = None,
             decisions: Optional[Dict[str, Decision]] = None) -> List[LotFate]:
    """Classify every request (one category each). `report_idx`: requests whose week is before it are
    undetermined (§8 past_due (a)). `undetermined` / `decisions`: test data for §7-9/10 (stage A has no
    reader for judgement histories)."""
    undetermined = undetermined or set()
    decisions = decisions or {}
    last = n_weeks - 1
    out: List[LotFate] = []
    for q in requests:
        r, s = q.req, q.ship
        base = dict(lot_id=q.lot_id, sku_id=q.sku_id, region=q.region, req=r, ship=s, boundary=q.boundary)
        if r < report_idx or q.lot_id in undetermined:
            dec = decisions.get(q.lot_id)
            d = dec.week if dec else None
            if dec is not None and d < r:
                raise DemandFateError(f"{q.lot_id}: 判定の週（{d}）が要求週（{r}）より前です")
            if s is not None and (d is None or s <= d):          # fulfilment first in the week
                cat = "on_time" if s <= r else "fulfilled_undetermined"
                out.append(LotFate(**base, fate="undetermined", expire=None, category=cat, event=s,
                                   undet_from=r, decided=s if s > r else None,
                                   rule_reason="要求週が報告期間より前" if r < report_idx else "判定の変更（テストデータ）"))
                continue
            if dec is None:
                out.append(LotFate(**base, fate="undetermined", expire=None, category="undetermined", event=None,
                                   undet_from=r,
                                   rule_reason="要求週が報告期間より前" if r < report_idx else "判定の変更（テストデータ）"))
                continue
            if dec.fate not in FATES:
                raise DemandFateError(f"{q.lot_id}: 判定の fate={dec.fate!r} は carry か lose")
            common = dict(**base, undet_from=r, decided=d, rule_reason=f"判定の変更（{dec.reason}）")
            if dec.fate == "lose":
                out.append(LotFate(**common, fate="lose", expire=None, category="lost", event=d,
                                   lost_reason=dec.reason, lost_basis=dec.basis, shipped_later=s is not None))
                continue
            rule = policy.rule(q.sku_id, q.region)
            e = rule.expire if rule.fate == "carry" else None
            dl = r + e if e is not None else INF
            if s is not None and s <= dl:
                out.append(LotFate(**common, fate="carry", expire=e, category="carried_fulfilled", event=s))
            elif dl <= last:
                out.append(LotFate(**common, fate="carry", expire=e, category="lost", event=max(int(dl), d),
                                   lost_reason="expired", lost_basis=dec.basis, shipped_later=s is not None))
            else:
                out.append(LotFate(**common, fate="carry", expire=e, category="end_carry", event=None))
            continue
        rule = policy.rule(q.sku_id, q.region)
        if s is not None and s <= r:
            out.append(LotFate(**base, fate=rule.fate, expire=rule.expire, category="on_time", event=s,
                               rule_reason=rule.reason))
        elif rule.fate == "lose":
            out.append(LotFate(**base, fate="lose", expire=None, category="lost", event=r,
                               lost_reason="not_available", lost_basis="assumed", shipped_later=s is not None,
                               rule_reason=rule.reason))
        else:
            dl = r + rule.expire if rule.expire is not None else INF
            if s is not None and s <= dl:
                out.append(LotFate(**base, fate="carry", expire=rule.expire, category="carried_fulfilled",
                                   event=s, rule_reason=rule.reason))
            elif dl <= last:
                out.append(LotFate(**base, fate="carry", expire=rule.expire, category="lost", event=int(dl),
                                   lost_reason="expired", lost_basis="assumed", shipped_later=s is not None,
                                   rule_reason=rule.reason))
            else:
                out.append(LotFate(**base, fate="carry", expire=rule.expire, category="end_carry", event=None,
                                   rule_reason=rule.reason))
    return out


# ── weekly balance and ledger ────────────────────────────────────────────────────────────────────────
WEEKLY_COLS = ["sku_id", "region", "week_index", "week", "open_carried", "open_undetermined", "new_requests",
               "policy_fulfilled", "policy_fulfilled_on_time", "policy_fulfilled_carried",
               "policy_fulfilled_undetermined", "lost_demand", "lost_not_available", "lost_expired",
               "lost_other", "lost_shipped_later_in_plan", "end_carried", "end_undetermined",
               "undetermined_to_carried", "plan_shipped", "balance_ok"]


def weekly_table(fates: List[LotFate], labels: List[str]) -> List[dict]:
    """Per product × channel × week: the balance of §2 (lots). Requests carried over keep their request
    week and are not counted as new; a change of state (undetermined → carried / lost) is not new either."""
    n = len(labels)
    keys = sorted({(f.sku_id, f.region) for f in fates})
    by_key: Dict[Tuple[str, str], List[LotFate]] = {k: [] for k in keys}
    for f in fates:
        by_key[(f.sku_id, f.region)].append(f)
    rows = []
    for k in keys:
        lots = by_key[k]
        for w in range(n):
            prev = [f.state_end(w - 1) if w > 0 else "none" for f in lots]
            cur = [f.state_end(w) for f in lots]
            ful = [f for f in lots if f.category in FULFILLED and f.event == w]
            lost = [f for f in lots if f.category == "lost" and f.event == w]
            row = {"sku_id": k[0], "region": k[1], "week_index": w, "week": labels[w],
                   "open_carried": prev.count("carry"), "open_undetermined": prev.count("undet"),
                   "new_requests": sum(1 for f in lots if f.req == w),
                   "policy_fulfilled": len(ful),
                   "policy_fulfilled_on_time": sum(1 for f in ful if f.category == "on_time"),
                   "policy_fulfilled_carried": sum(1 for f in ful if f.category == "carried_fulfilled"),
                   "policy_fulfilled_undetermined": sum(1 for f in ful if f.category == "fulfilled_undetermined"),
                   "lost_demand": len(lost),
                   "lost_not_available": sum(1 for f in lost if f.lost_reason == "not_available"),
                   "lost_expired": sum(1 for f in lost if f.lost_reason == "expired"),
                   "lost_other": sum(1 for f in lost if f.lost_reason not in ("not_available", "expired")),
                   "lost_shipped_later_in_plan": sum(1 for f in lost if f.shipped_later),
                   "end_carried": cur.count("carry"), "end_undetermined": cur.count("undet"),
                   "undetermined_to_carried": sum(1 for a, b in zip(prev, cur) if a == "undet" and b == "carry"),
                   "plan_shipped": sum(1 for f in lots if f.ship == w)}
            row["balance_ok"] = (row["open_carried"] + row["open_undetermined"] + row["new_requests"] ==
                                 row["policy_fulfilled"] + row["lost_demand"] + row["end_carried"]
                                 + row["end_undetermined"])
            rows.append(row)
    return rows


LEDGER_COLS = ["source_demand_ref", "sku_id", "region", "request_week", "lost_week", "lost_demand_qty",
               "lost_demand_lots", "lot_id", "lost_reason", "lost_basis", "shipped_later_in_plan_qty",
               "shipped_later_week", "plan_boundary_flag", "policy_version"]


def ledger_rows(fates: List[LotFate], labels: List[str], policy_version: str, cpu_size: int = 1) -> List[dict]:
    """lost_demand_ledger.csv (§4): one row per lost request (lot). Undetermined requests are not written.
    Quantities are units (lots × cpu_size); lost_demand_lots is the lot count."""
    rows = []
    for f in sorted((f for f in fates if f.category == "lost"), key=lambda f: (f.sku_id, f.region, f.req, f.lot_id)):
        rows.append({"source_demand_ref": f"{f.sku_id}|{f.region}|{labels[f.req]}",
                     "sku_id": f.sku_id, "region": f.region, "request_week": labels[f.req],
                     "lost_week": labels[f.event], "lost_demand_qty": cpu_size, "lost_demand_lots": 1,
                     "lot_id": f.lot_id, "lost_reason": f.lost_reason, "lost_basis": f.lost_basis,
                     "shipped_later_in_plan_qty": cpu_size if f.shipped_later else 0,
                     "shipped_later_week": labels[f.ship] if (f.shipped_later and f.ship is not None) else "",
                     "plan_boundary_flag": int(f.boundary), "policy_version": policy_version})
    return rows


LOT_COLS = ["lot_id", "sku_id", "region", "request_week", "ship_week", "fate", "carry_expire_weeks", "category",
            "event_week", "lost_reason", "shipped_later_in_plan", "plan_boundary_flag", "undetermined_until",
            "rule_reason"]


def lot_rows(fates: List[LotFate], labels: List[str]) -> List[dict]:
    lab = lambda w: labels[w] if w is not None and 0 <= w < len(labels) else ""
    return [{"lot_id": f.lot_id, "sku_id": f.sku_id, "region": f.region, "request_week": lab(f.req),
             "ship_week": lab(f.ship), "fate": f.fate, "carry_expire_weeks": "" if f.expire is None else f.expire,
             "category": f.category, "event_week": lab(f.event), "lost_reason": f.lost_reason,
             "shipped_later_in_plan": int(f.shipped_later), "plan_boundary_flag": int(f.boundary),
             "undetermined_until": lab(f.decided) if f.undet_from is not None else "",
             "rule_reason": f.rule_reason}
            for f in sorted(fates, key=lambda f: (f.sku_id, f.region, f.req, f.lot_id))]


def check_balance(fates: List[LotFate], weekly: List[dict], n_weeks: int) -> dict:
    """§7-4/7/12: the weekly balance per product × channel; per request week, at every judgement week w ≥
    request week, requests = fulfilled (cumulative) + carried (end of w) + lost (cumulative) + undetermined;
    the period total; one category per request; original plan shipments = policy fulfilled + lost-but-shipped
    within the horizon. Returns {ok, problems[], totals{}}."""
    problems = []
    seen = {}
    for f in fates:
        if f.lot_id in seen:
            problems.append(f"{f.lot_id} が 2 回")
        seen[f.lot_id] = f.category
        if f.category not in CATEGORIES:
            problems.append(f"{f.lot_id} の区分 {f.category}")
    for r in weekly:
        if not r["balance_ok"]:
            problems.append(f"{r['sku_id']}×{r['region']} {r['week']} の収支が合わない")
    by_rw: Dict[Tuple[str, str, int], List[LotFate]] = {}
    for f in fates:
        by_rw.setdefault((f.sku_id, f.region, f.req), []).append(f)
    for (s, g, rq), lots in by_rw.items():
        for w in range(rq, n_weeks):
            st = [f.state_end(w) for f in lots]
            if st.count("none") or len(lots) != sum(st.count(x) for x in ("fulfilled", "carry", "lost", "undet")):
                problems.append(f"{s}×{g} 要求週 {rq} の {w} 週末の照合が合わない")
                break
    cnt = {c: sum(1 for f in fates if f.category == c) for c in CATEGORIES}
    policy_fulfilled = sum(cnt[c] for c in FULFILLED)
    lost_shipped_later = sum(1 for f in fates if f.category == "lost" and f.shipped_later)
    plan_shipped = sum(1 for f in fates if f.ship is not None)
    # a request that ends undetermined or carried was not shipped in the horizon
    if plan_shipped != policy_fulfilled + lost_shipped_later:
        problems.append(f"元の計画の出荷 {plan_shipped} ≠ 方針上の充足 {policy_fulfilled} ＋ 後で出荷 {lost_shipped_later}")
    totals = {"requests": len(fates), **cnt, "policy_fulfilled": policy_fulfilled, "lost_demand": cnt["lost"],
              "lost_shipped_later_in_plan": lost_shipped_later, "plan_shipped": plan_shipped,
              "identity": len(fates) == policy_fulfilled + cnt["end_carry"] + cnt["lost"] + cnt["undetermined"]}
    if not totals["identity"]:
        problems.append("期間の照合式が合わない")
    return {"ok": not problems, "problems": problems, "totals": totals}


# ── §7-9: purchase desire vs. plan (test data in stage A) ────────────────────────────────────────────
def desire_reconcile(planned_sellout: float, desired: float, sold: float, carried: float = 0.0,
                     undetermined: float = 0.0) -> dict:
    """Equation (2) of §2: desired = sold + carried + lost + undetermined, so lost (against the desire) is
    what is left; the demand-hypothesis error is planned − desired. The two differences are kept apart."""
    lost = desired - sold - carried - undetermined
    return {"planned_sellout_qty": planned_sellout, "desired_qty": desired, "simulated_sold_qty": sold,
            "carried_demand_qty": carried, "undetermined_demand_qty": undetermined,
            "lost_demand_qty": lost, "demand_hypothesis_error": planned_sellout - desired,
            "not_supplied_qty": desired - sold}


# ── reading the plan (identity: requests and actual shipments of the leaves) ─────────────────────────
def parse_lot(lot_id: str) -> Tuple[str, str, str]:
    p = lot_id.split(":")
    if len(p) != 4:
        raise DemandFateError(f"Lot_ID {lot_id!r} の形が {{sku_id}}:{{region}}:{{要求週}}:{{連番}} ではありません")
    return p[0], p[1], p[2]


def requests_from_tree(sc_tree, boundary_lots: Set[str], report_idx: int) -> Tuple[List[Request], dict]:
    """The leaf requests (S of the leaf, all weeks) and their actual shipment (node._actual_ship). Also
    returns per leaf the list of week-ends where the unshipped requests differ from CO[w+1] (identity:
    expected none; a check, not used for the quantities)."""
    from wom.model.plan_node import S, CO, NODE_TYPE_LEAF_OUT
    labels = list(sc_tree.week_labels)
    n = len(labels)
    reqs: List[Request] = []
    co_check = {}
    seen = set()
    for prod in sc_tree.products:
        for leaf in sc_tree.iter_all_nodes(prod):
            if leaf.node_type != NODE_TYPE_LEAF_OUT:
                continue
            ship: Dict[str, int] = {}
            for w, lots in (getattr(leaf, "_actual_ship", {}) or {}).items():
                for lot in lots:
                    ship.setdefault(lot, w)
            req: Dict[str, int] = {}
            for w in range(n):
                for lot in leaf.psi4supply[w][S]:
                    req.setdefault(lot, w)
            for lot, w in req.items():
                sku, region, rw = parse_lot(lot)
                if rw != labels[w]:
                    raise DemandFateError(f"{leaf.node_id}: Lot_ID {lot} の要求週が S の週 {labels[w]} と違います")
                if lot in seen:
                    raise DemandFateError(f"Lot_ID {lot} が 2 つの末端にあります")
                seen.add(lot)
                reqs.append(Request(lot, sku, region, w, ship.get(lot),
                                    boundary=(lot in boundary_lots and w >= report_idx)))
            bad = []
            for w in range(n - 1):
                outstanding = {l for l, r in req.items() if r <= w and not (l in ship and ship[l] <= w)}
                if outstanding != set(leaf.psi4supply[w + 1][CO]):
                    bad.append(labels[w])
            co_check[leaf.node_id] = bad
    return reqs, co_check


def carried_subset_of_co(sc_tree, fates: List[LotFate]) -> List[str]:
    """§7-2: the carried requests at each week-end are a subset of the leaf's CO[w+1] (identity)."""
    from wom.model.plan_node import CO, NODE_TYPE_LEAF_OUT
    n = len(sc_tree.week_labels)
    co_of: Dict[str, List[set]] = {}
    for prod in sc_tree.products:
        for leaf in sc_tree.iter_all_nodes(prod):
            if leaf.node_type == NODE_TYPE_LEAF_OUT:
                for w in range(n):
                    for lot in leaf.psi4supply[w][CO]:
                        co_of.setdefault(lot, set()).add(w)
    bad = []
    for f in fates:
        for w in range(f.req, n - 1):
            if f.state_end(w) == "carry" and (w + 1) not in co_of.get(f.lot_id, set()):
                bad.append(f"{f.lot_id}@{w}")
    return bad
