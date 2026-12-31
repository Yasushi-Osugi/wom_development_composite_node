# -*- coding: utf-8 -*-
"""
段4「資金の回転の日数（CCC）と、時間の価値（NPV）」の表（設計 段4 §5・§6。資金の画面）。計算は cash_value.py。Tk を import しない。

    ccc / ccc_table   四半期の在庫日数・回収日数・支払日数・CCC の線と、期末の残高の表
    npv / npv_chart   計画の資金の NPV（この計画・基準の案・差）と、四半期の出入りの現在価値

決まり：出せない値は「未算定」と理由（0 にしない）。割引率は前提の表（premises.csv の role=discount）だけから取る。
NPV は判断の条件の一つ。「正だから採る」とは書かない。割引率を変えても、ほかの数字は変わらない。
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional

from wom.finance.weeks import week_ord
from wom.plan_cockpit import cash_value as CV
from wom.plan_cockpit import goods as GD
from wom.plan_cockpit import view_goods as VG
from wom.plan_cockpit import view_quarters as VQ

YEAR = 365.0                  # 日数の図の上の端。これを超える値は、線にせず、図の上に数字で書く
MIN_DAY = 0.05                # これ未満の日数の差は出さない（小数 1 桁の表示で 0 になる）
LINE_DAY = 0.5                # 図に最初の前提の点線を出す差（日）
KEYS = ("dio", "dso", "dpo", "ccc")
ROW = {"dio": "在庫日数（DIO）", "dso": "回収日数（DSO）", "dpo": "支払日数（DPO）", "ccc": "CCC＝在庫＋回収−支払"}
LINE = {"dio": "在庫日数", "dso": "回収日数", "dpo": "支払日数", "ccc": "CCC（在庫＋回収−支払）"}
STOCKS = (("inventory", "在庫"), ("receivable", "売掛金"), ("payable", "買掛金"))
KIND = {("material", "node"): "原料の保管中", ("material", "transit"): "原料の輸送中", ("wip", "node"): "仕掛品",
        ("wip", "transit"): "仕掛品の輸送中", ("finished", "node"): "完成品の保管中", ("finished", "transit"): "完成品の輸送中"}
CCC_TITLE = "お金が戻るまでの日数（CCC）"
NPV_TITLE = "計画の資金のNPV（税・資金調達・計画の後の価値を含まない／後の決済を含む）"


def _day(x: float) -> str:
    return f"{x:,.1f}".replace("-", "−")


def _buckets(weeks: List[str]) -> List[dict]:
    return [dict(b, n=len(b["weeks"])) for b in GD.buckets(weeks)]


# ── CCC ───────────────────────────────────────────────────────────────
def _cycles(cycle: dict, buckets: List[dict]) -> List[dict]:
    return [CV.cycle_days(cycle, b["weeks"]) for b in buckets]


def _sentence(q: List[dict], bk: List[dict]) -> str:
    """CCC が、いつからいつまでに、どう変わり、どの日数がいちばん動いたか（1 年を超える四半期と、最後の四半期を除く）。"""
    ok = [i for i, x in enumerate(q[:-1]) if x["ccc"][0] is not None and abs(x["ccc"][0]) <= YEAR and x["dio"][0] <= YEAR]
    if not ok:
        return "CCCを出せる四半期が無い" if all(x["ccc"][0] is None for x in q) else ""
    a, z = ok[0], ok[-1]
    va, vz = q[a]["ccc"][0], q[z]["ccc"][0]
    s = f"お金が戻るまでの日数は、{bk[a]['label']}の{va:,.0f}日"
    if a == z:
        return s.replace("-", "−")
    if abs(vz - va) < 1:
        return (s + f"から、{bk[z]['label']}までほぼ同じ").replace("-", "−")
    s += f"から、{bk[z]['label']}の{vz:,.0f}日へ{'短く' if vz < va else '長く'}なる"
    p = max(("dio", "dso", "dpo"), key=lambda k: abs(q[z][k][0] - q[a][k][0]))
    return (s + f"。いちばん動くのは{CV.PART_NAME[p]}（{q[a][p][0]:,.0f}日から{q[z][p][0]:,.0f}日）").replace("-", "−")


def ccc_scale(cycles: List[dict]) -> List[float]:
    """日数の図の目盛（全部の選択肢が収まる。上は 1 年まで）。"""
    v = [x[k][0] for c in cycles for x in _cycles(c, _buckets(c["weeks"])) for k in KEYS if x[k][0] is not None]
    v = [x for x in v if abs(x) <= YEAR]
    if not v:
        return [0.0, 100.0]
    lo, hi = min(0.0, min(v)), max(v)
    return [round(lo * 1.1, 1), round(hi * 1.12, 1)]


def ccc(values: dict, base: Optional[dict], sc: dict) -> tuple:
    """(図の表, 四半期の表)。base：最初の前提の値（違うときだけ）。"""
    cy = values.get("cycle")
    if not cy:
        why = ["財務層の週ごとの残高と取引が無い"]
        return ({"computed": False, "title": CCC_TITLE, "sub": "", "reasons": why},
                {"computed": False, "title": "四半期ごとの日数と、期末の残高", "sub": why[0], "reasons": why})
    bk = _buckets(cy["weeks"])
    q = _cycles(cy, bk)
    bq = None
    if base is not None and base.get("cycle") and base["cycle"]["weeks"] == cy["weeks"]:
        bq = _cycles(base["cycle"], bk)
    end = len(bk) - 1
    ok = cy["scope"]["ok"]
    line = lambda k: [None if x[k][0] is None or abs(x[k][0]) > YEAR else round(x[k][0], 3) for x in q]
    over = []
    for i, x in enumerate(q):
        big = [f"{CV.PART_NAME[k]}\n{x[k][0]:,.0f}日" for k in KEYS if x[k][0] is not None and abs(x[k][0]) > YEAR]
        if big:
            over.append({"index": i, "text": "\n".join(big)})
    ch = {"computed": True, "title": CCC_TITLE,
          "sub": "四半期ごと（日）。週末の残高の平均÷四半期の合計×日数。短いほど、お金が早く戻る",
          "labels": [b["label"] for b in bk], "ticks": VG._ticks(bk), "end": end, "ylim": sc.get("days") or [0.0, YEAR],
          "series": [{"name": LINE[k], "values": line(k)} for k in KEYS], "over": over, "baseline": None,
          "conclusion": _sentence(q, bk)}
    if bq is not None:
        bl = [None if x["ccc"][0] is None or abs(x["ccc"][0]) > YEAR else round(x["ccc"][0], 3) for x in bq]
        if any((a is None) != (b is None) or (a is not None and abs(a - b) >= LINE_DAY)
               for a, b in zip(ch["series"][-1]["values"], bl)):
            ch["baseline"] = bl
            ch["sub"] += "。灰色の点線は、最初の前提のCCC"
    if over:
        ch["sub"] += "。1年を超える日数は、線にせず数字で書く"

    # 表
    def cell(k, i):
        v, why = q[i][k]
        if v is None:
            return CV.NO_TRADE if why == CV.NO_TRADE else CV.UNKNOWN
        b = bq[i][k][0] if bq is not None else None
        return VQ.cell(_day(v), "" if b is None or abs(v - b) < MIN_DAY else VQ.signed(v - b, f"{abs(v - b):,.1f}"))

    pos = {w: i for i, w in enumerate(cy["weeks"])}
    bcy = base["cycle"] if bq is not None else None

    def stock(k, i):
        j = pos[bk[i]["weeks"][-1]]
        return VQ.cell(VQ.man(cy[k][j]), VQ.d_man(cy[k][j], bcy[k][j] if bcy else None))

    ps = VQ._periods(bk)
    views = {}
    for pid, _lb, cols in ps:
        cells = [["日数（日）"] + [f"{bk[i]['label']}\n{bk[i]['n']}週" for i in cols]]
        for k in KEYS:
            name = "在庫日数\n（範囲が足りない在庫）" if k == "dio" and not ok else ROW[k]
            cells.append([name] + [cell(k, i) for i in cols])
        cells.append(["期末の残高（万円）"] + [""] * len(cols))
        cells += [["　" + n] + [stock(k, i) for i in cols] for k, n in STOCKS]
        views[pid if len(ps) > 1 else ""] = {"cells": cells, "bold": [0, len(KEYS), len(KEYS) + 1],
                                            "end_col": cols.index(end) + 1 if end in cols else None}
    kinds = [KIND.get(tuple(x), "・".join(x)) for x in cy["scope"]["kinds"]]
    notes = [VQ.quarter_note(bk) if len(bk) > 1 else "",
             "回転の日数の近似で、特定のlotの回収の日数ではない。追加で要る資金は、CCCではなく、上の資金の図で見る",
             "支払日数の分母は、取得（仕入・加工・運賃・関税）。売上原価や支払の額では代わりにしない。販促などの未払の費用は、買掛金に入れない"]
    if ok:
        notes.append(f"在庫は、グループが持つ在庫の全部（{'・'.join(kinds)}）。グループの原価で数え、台帳の在庫と全部の週で一致"
                     if kinds else "グループの在庫は、どの週にも無い")
    else:
        notes += [f"CCCは未算定（対象の在庫の範囲が足りない）：{x}" for x in cy["scope"]["reasons"]]
    for i, x in enumerate(q):                                          # 出せない理由（取引が無いだけのものは、表の文で足りる）
        why = [f"{CV.PART_NAME[k]}は{x[k][1]}" for k in KEYS[:3] if x[k][0] is None and x[k][1] != CV.NO_TRADE]
        if why:
            notes.append(f"{bk[i]['label']}：" + "、".join(why))
    big = [bk[o["index"]]["label"] for o in over]
    if big:
        notes.append(f"{'・'.join(big)}は、その四半期の売上に比べて残高が大きいので、日数がとても長く出る（売り始めの前後に起きる）")
    notes.append(VQ.END_COL_NOTE.replace("低く出る", "在庫と仕入が減り、日数も変わる"))
    sub = "上の図の数字と、四半期の最後の週末の残高"
    if any("\n" in x for v in views.values() for row in v["cells"][1:] for x in row[1:]):
        sub += "。数字の下は、最初の前提との差"
    groups = [] if len(ps) == 1 else [{"key": "year", "label": "表示する年", "default": ps[0][0],
                                       "options": [{"id": p, "label": lb} for p, lb, _c in ps]}]
    return ch, {"computed": True, "title": "四半期ごとの日数と、期末の残高", "sub": sub, "groups": groups, "views": views,
                "compact": True, "notes": [x for x in notes if x]}


# ── NPV ───────────────────────────────────────────────────────────────
def discount(plan: dict, sel: Dict[str, str]) -> Optional[dict]:
    """The chosen discount rate {"rate", "label"} (None = the plan has no premise of role discount)."""
    pid = plan.get("discount_premise")
    if not pid:
        return None
    p = next(x for x in plan["premises"] if x["id"] == pid)
    o = next(x for x in p["options"] if x["id"] == sel[pid])
    return {"rate": o["value"], "label": o["label"], "all": [x["label"] for x in p["options"]]}


def _quarter_sums(weekly: List[float], buckets: List[dict]) -> List[float]:
    out, i = [], 0
    for b in buckets:
        out.append(math.fsum(weekly[i:i + b["n"]]))
        i += b["n"]
    return out


def npv_scale(plan: dict, vs: List[dict], overheads: List[Optional[List[float]]]) -> List[float]:
    """現在価値の図の目盛（円。結果 × 間接部門の費用 × 割引率の全部が収まる）。"""
    lo = hi = 0.0
    p = next((x for x in plan["premises"] if x["id"] == plan.get("discount_premise")), None)
    for v in vs if p else []:
        fl = (v.get("flows") or {}).get("case")
        if not fl:
            continue
        bk = _buckets(fl["weeks"])
        for oh in overheads:
            for o in p["options"]:
                pv = CV.present_values(fl, o["value"], oh)
                qs, run = _quarter_sums(pv["weekly"], bk), 0.0
                for x in qs + ([pv["after"]] if pv["after"] is not None else []):
                    run += x
                    lo, hi = min(lo, x, run), max(hi, x, run)
    pad = (hi - lo or 1.0) * 0.1
    return [round(lo - pad), round(hi + pad)]


def npv_gap(values: Optional[dict], rate: Optional[dict], oh: Optional[dict]) -> Optional[float]:
    """案 − 基準の NPV の差（円）。下の表の ③ の差と同じ計算。出せなければ None（未算定）。"""
    fl = (values or {}).get("flows")
    if rate is None or not fl:
        return None
    ohw = [float(x) for x in oh["weekly"]] if oh is not None and oh["computed"] else None
    a, b = (CV.present_values(fl[k], rate["rate"], ohw)["total"] for k in ("case", "base"))
    return None if a is None or b is None else a - b


# ── 増産の必要資金の内訳 ───────────────────────────────────────────────
FUNDING_TITLE = "増産の必要資金の内訳"


def funding(fd: Optional[dict]) -> dict:
    """財務層の増分の、資金がいちばん苦しい週の値を並べた表。行の合計が必要資金と合わなければ、表を出さず理由を出す。"""
    no = lambda why: {"computed": False, "title": FUNDING_TITLE, "sub": why, "reasons": [why], "head": [], "rows": []}
    if not fd:
        return no("内訳を出せない：財務層の増分の週の系列が無い")
    if fd["required"] <= CV.TOL:
        return no("増産しない案と比べて、資金は足りなくならない（必要資金は 0 円）")
    b, ob = fd["balances"], fd["opening"]
    sign = {"payable": 1, "accrued_expense": 1}        # 残高が増えると資金が残るもの。ほかは、増えた分だけ資金が出ている
    eff = {k: sign.get(k, -1) * b[k] for k in b}
    start = -math.fsum(sign.get(k, -1) * ob[k] for k in ob)
    total = math.fsum([fd["cum_profit"], start] + list(eff.values()))
    if abs(total - fd["cum_cf"]) > 1.0 or abs(total + fd["required"]) > 1.0:
        return no(f"内訳を出せない：行の合計 {VQ.man(total)}万円が、必要資金 {VQ.man(fd['required'])}万円と合わない")
    rows = [("その週までの増分の損益（累計。増産の費用を引いた後）", fd["cum_profit"]), ("増えた在庫（作り置きなど）", eff["inventory"]),
            ("増えた売掛金（売ったが、まだ回収していない）", eff["receivable"]),
            ("増えた買掛金（仕入れたが、まだ払っていない。資金が残る）", eff["payable"])]
    rows += [(t, eff[k]) for k, t in (("prepaid_expense", "増えた前払の費用"), ("accrued_expense", "増えた未払の費用（資金が残る）"),
                                      ("fixed_asset", "増えた固定資産")) if abs(eff[k]) > CV.TOL]
    if abs(start) > CV.TOL:
        rows.append(("計画の最初の週より前からの残高の差（戻し）", start))
    s = lambda v: "0" if round(v / 1e4) == 0 else VQ.signed(v, f"{abs(round(v / 1e4)):,}")
    return {"computed": True, "title": FUNDING_TITLE + f"（資金がいちばん苦しい週 {fd['week']} まで）",
            "sub": "増産の案 − 増産しない案の差だけを足したもの。＋は資金が増える向き、−は減る向き",
            "head": ["中身", "資金への影響（万円）"], "bold_row": len(rows) + 1,
            "rows": [[t, s(v)] for t, v in rows] + [["＝ 増分の資金の累計（この額の − が、必要資金）", s(total)],
                     [f"（参考）増産の費用の合計（{fd['cost_weeks']}週の全部。上の週までの額とは違い、合計に足さない）", VQ.man(fd["cost"])]],
            "notes": [VQ.ROUND_NOTE]}


def npv(plan: dict, values: dict, rate: Optional[dict], oh: Optional[dict], sc: dict) -> tuple:
    """(現在価値の表, 四半期の図)。oh：overhead.compute の結果（None ＝ 計画に間接部門の費用が無い）。"""
    fl = values.get("flows")
    why = []
    if rate is None:
        why.append("計画の前提（premises.csv）に、割引率（role=discount）が無い")
    if not fl:
        why.append("財務層の週ごとの資金の出入りが無い")
    if why:
        no = {"computed": False, "reasons": why}
        return dict(no, title=NPV_TITLE, sub="／".join(why)), dict(no, title="四半期ごとの、資金の出入りの現在価値", sub="")
    ohw = [float(x) for x in oh["weekly"]] if oh is not None and oh["computed"] else None      # 案と基準に、同じ費用を一度ずつ
    unset = oh is not None and not oh["computed"]
    a, b = (CV.present_values(fl[k], rate["rate"], ohw) for k in ("case", "base"))
    raw = [CV.present_values(fl[k], 0.0, ohw) for k in ("case", "base")]
    tag = VG.PROV

    def row(name, x, y, prov=""):
        if x is None or y is None:
            t = lambda v: CV.UNKNOWN if v is None else VQ.man(v) + prov
            return [name, t(x), t(y), CV.UNKNOWN]
        d = x - y
        n = round(d / 1e4)
        return [name, VQ.man(x) + prov, VQ.man(y) + prov, (VQ.signed(n, f"{abs(n):,}") if n else "0") + prov]

    cells = [["中身", f"この計画\n（案 {plan['case']}、万円）", f"基準の案\n（{plan['base_case']}、万円）", f"差{tag}\nこの計画−基準（万円）"],
             row("① 計画の期間の中の資金の現在価値", a["inside"], b["inside"]),
             row("② 期間の後の予定の決済の現在価値", a["after"], b["after"]),
             row("③ 計画の資金のNPV（①＋②）", a["total"], b["total"], tag),
             row("④ 期末に残る在庫（帳簿の額。③に足さない）", fl["case"]["end_inventory"], fl["base"]["end_inventory"])]
    if abs(fl["case"]["end_fixed_asset"]) > 0.5 or abs(fl["base"]["end_fixed_asset"]) > 0.5:
        cells.append(row("④ 期末に残る固定資産（帳簿の額。③に足さない）", fl["case"]["end_fixed_asset"], fl["base"]["end_fixed_asset"]))
    alone = bool(plan.get("plan_case"))                # 基準の案を中心に見るとき（地図のデモ）：比べる相手は無い
    if alone:
        cells = [["中身", f"基準の案\n（案 {plan['case']}、万円）"]] + [r[:2] for r in cells[1:]]
        head = "この画面は、基準の案だけの値。増産の案との差は、増産の案に切り替えるか、案の比較の画面で見る"
    elif a["total"] is not None and b["total"] is not None:
        d, d0 = a["total"] - b["total"], raw[0]["total"] - raw[1]["total"]
        t = lambda v: "同じ" if round(v / 1e4) == 0 else f"{abs(round(v / 1e4)):,}万円{'多い' if v > 0 else '少ない'}"
        head = f"{rate['label']}で割り引くと、この計画のNPVは、基準の案{'と' if round(d / 1e4) == 0 else 'より'}{t(d)}{tag}。割り引かなければ、{t(d0)}"
    else:
        head = f"②と③は{CV.UNKNOWN}：期間の後の決済を全部は読めない"
    start, last = fl["case"]["weeks"][0], max((x["last_week"] for x in (a, b) if x["last_week"]), key=week_ord, default="")
    notes = [f"割引率は、年の実効率{rate['label']}{tag}。前提のボタンで{'・'.join(rate['all'])}を選ぶ。基準日は{start}の始まり。入金と支払は、予定の週の週末に置いて割り引いた",
             "税・資金調達・計画の後の価値は含まない。期末の在庫は換金しない。企業の価値ではない",
             "期首の資金・最低の資金・資金枠は入れない。NPVは判断の条件の一つで、資金の谷や納品は別に見る"]
    if last:
        n_inv = fl["case"]["investment_pending_out"] + fl["base"]["investment_pending_out"]
        notes.append(f"②は、期間の後に決まっている入金と支払だけ（最後は{last}）。新しい売上は足さない。期間の後の投資の支払は、"
                     + ("②に入れた" if n_inv else "無い"))
    elif not (fl["case"]["gaps"] or fl["base"]["gaps"]):
        notes.append("期間の後に残る決済は、無い")
    if oh is not None:
        notes.append("間接部門の人とAIの費用は未設定のため、入れていない" if unset else
                     "間接部門の人とAIの費用は、両方の案で同じなので差では消える（同じ週に同じ額）。割引率・需要・回収と支払の条件などの仮定は、差にも残る")
    notes += [f"{n}：{g}" for n, k in (("この計画", "case"), ("基準の案", "base")) for g in fl[k]["gaps"]]
    notes.append(VQ.ROUND_NOTE)
    table = {"computed": True, "title": NPV_TITLE, "sub": "時間の価値を入れて、入金と支払を今の額に直して足したもの",
             "conclusion": head, "groups": [], "views": {"": {"cells": cells, "bold": [0, 3], "bold_col": 1 if alone else 3, "end_col": None}},
             "notes": notes}

    bk = _buckets(fl["case"]["weeks"])
    qs = _quarter_sums(a["weekly"], bk)
    run = [math.fsum(qs[:i + 1]) for i in range(len(qs))]
    r0 = lambda x: None if x is None else int(round(x))
    chart = {"computed": True, "title": "四半期ごとの、資金の出入りの現在価値（この計画）",
             "sub": "棒は四半期の出入り、線はその累計（今の額）。いちばん右の棒は、期間の後の決済。線の終わりは、期間の中が①、後の決済を足すと③",
             "labels": [b["label"] for b in bk], "ticks": VG._ticks(bk), "end": len(bk) - 1, "ylim": sc.get("pv") or [-1.0, 1.0],
             "values": [r0(x) for x in qs], "cum": [r0(x) for x in run], "after": r0(a["after"]), "total": r0(a["total"]),
             "inside_label": f"① {VQ.man(run[-1])}万円", "total_label": "" if a["total"] is None else f"③ {VQ.man(a['total'])}万円{tag}"}
    if a["after"] is None:
        chart["sub"] = "棒は四半期の出入り、線はその累計（今の額、期間の中だけ）"
    return table, chart


# ── 目盛・文 ───────────────────────────────────────────────────────────
def scales(plan: dict, vs: List[dict], overheads: List[Optional[List[float]]]) -> dict:
    out = {}
    cy = [v["cycle"] for v in vs if v.get("cycle")]
    if cy:
        out["days"] = ccc_scale(cy)
    if any(v.get("flows") for v in vs):
        out["pv"] = npv_scale(plan, vs, overheads)
    return out


def report_lines(cash: dict) -> List[str]:
    """道具の文（画面と同じ表）。"""
    L = []
    c = cash["ccc"]
    L.append(f"  {c['title']}" + (f"（{c['sub']}）" if c["sub"] else "") + ("" if c["computed"] else "：" + "／".join(c["reasons"])))
    if c.get("conclusion"):
        L.append("    " + c["conclusion"])
    L += VQ.report_lines(cash["ccc_table"])
    n = cash["npv"]
    L += VQ.report_lines(n)
    if n.get("conclusion"):
        L.append("    " + n["conclusion"])
    p = cash["npv_chart"]
    if p["computed"]:
        L.append(f"  {p['title']}（{p['sub']}）")
        m = lambda xs: "　".join(VQ.man(x) for x in xs)
        L.append("    四半期　" + "　".join(p["labels"]))
        L.append("    出入り（万円）　" + m(p["values"]))
        L.append("    累計（万円）　" + m(p["cum"]) + (f"　後の決済を足すと {VQ.man(p['total'])}" if p["total"] is not None else ""))
    return L
