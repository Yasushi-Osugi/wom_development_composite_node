# -*- coding: utf-8 -*-
"""判断のつながりの点検（試行版）。前提が変わったのに見直していない判断を一覧に出す。

    python -m tools.decision_network_check                    今日の時点
    python -m tools.decision_network_check --as-of 2026-12-20 その日までの記録だけで点検
    python -m tools.decision_network_check --mermaid          つながりの図（Mermaid）

読むのは docs/decisions/ の CSV 5 本と、その出典の文書だけ。何も書かない。
終了コード：0＝見直しなし、1＝見直しあり、2＝表に誤りあり。
前提の状態は人か AI が premise_states.csv に書く。書かれない変化は見つけられない。
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import os
import re
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
TABLES = ("decisions", "premises", "premise_states", "links", "reviews")
LINK_TYPES = ("前提", "条件", "衝突", "上書き")


def load(folder):
    net = {}
    for name in TABLES:
        with open(os.path.join(folder, name + ".csv"), encoding="utf-8-sig", newline="") as f:
            net[name] = list(csv.DictReader(f))
    return net


def table_errors(net, repo=REPO):
    """ID の重複・宛先の無い線・日付の形・出典に無い引用を返す。"""
    errors = []
    dec = [d["decision_id"] for d in net["decisions"]]
    pre = [p["premise_id"] for p in net["premises"]]
    for ids in (dec + pre, [l["link_id"] for l in net["links"]]):
        errors += [f"{i}：番号が重複" for i in sorted({i for i in ids if ids.count(i) > 1})]
    dated = [(d["decision_id"], d["decided_on"]) for d in net["decisions"]]
    dated += [(s["premise_id"], s["since"]) for s in net["premise_states"]]
    dated += [(l["link_id"], l["since"]) for l in net["links"]]
    dated += [(r["decision_id"], r["reviewed_on"]) for r in net["reviews"]]
    for i, day in dated:
        try:
            if dt.date.fromisoformat(day).isoformat() != day:
                raise ValueError
        except ValueError:
            errors.append(f"{i}：日付は YYYY-MM-DD で書く（{day}）")
    for l in net["links"]:
        lid, kind, to = l["link_id"], l["link_type"], l["to_id"]
        if kind not in LINK_TYPES:
            errors.append(f"{lid}：線の種類が不明（{kind}）")
        if l["from_id"] not in dec or to not in dec + pre:
            errors.append(f"{lid}：つなぐ先が表に無い")
        if to in pre and (kind not in ("前提", "条件") or not l["expected_state"]):
            errors.append(f"{lid}：前提への線には、種類（前提・条件）と成り立つ状態が要る")
        if l["when_premise"] and l["when_premise"] not in pre:
            errors.append(f"{lid}：when_premise が表に無い")
    for s in net["premise_states"]:
        if s["premise_id"] not in pre:
            errors.append(f"{s['premise_id']}：前提の表に無い状態")
    for r in net["reviews"]:
        if r["decision_id"] not in dec:
            errors.append(f"{r['decision_id']}：判断の表に無い見直し")
    for row in net["decisions"] + net["premise_states"]:
        i = row.get("decision_id") or row["premise_id"]
        path = os.path.join(repo, row["source"])
        if not os.path.isfile(path):
            errors.append(f"{i}：出典が無い（{row['source']}）")
            continue
        with open(path, encoding="utf-8") as f:
            if not row["quote"] or row["quote"] not in f.read():
                errors.append(f"{i}：引用が出典の中に無い")
    return errors


def check(net, as_of):
    """as_of までに書かれた行だけで点検し、見直す・確かめる・影響・衝突を返す。"""
    dec = {d["decision_id"]: d for d in net["decisions"] if d["decided_on"] <= as_of}
    states = {}
    for s in sorted(net["premise_states"], key=lambda s: s["since"]):
        if s["since"] <= as_of:
            states[s["premise_id"]] = s
    name = {p["premise_id"]: p["one_line"] for p in net["premises"]}
    links = [l for l in net["links"] if l["since"] <= as_of and l["from_id"] in dec
             and (l["to_id"] in dec or l["to_id"] in name)]
    reviewed = {}
    for r in net["reviews"]:
        if r["reviewed_on"] <= as_of:
            reviewed[r["decision_id"]] = max(r["reviewed_on"], reviewed.get(r["decision_id"], ""))
    replaced = {l["to_id"]: l for l in links if l["link_type"] == "上書き"}
    out = {"見直す": [], "確かめる": [], "影響": [], "衝突": [], "上書き済み": sorted(replaced)}
    for l in links:
        src, to = l["from_id"], l["to_id"]
        if src in replaced:
            continue
        last = max(dec[src]["decided_on"], reviewed.get(src, ""))
        if l["link_type"] in ("前提", "条件"):
            if to in name:
                st = states.get(to)
                if st and st["state"] == l["expected_state"]:
                    continue
                # 見直しと同じ日の変化は、見直しの前か後か分からないので、安全側で「見直す」に出す
                if st and st["since"] > dec[src]["decided_on"] and st["since"] >= last:
                    out["見直す"].append((src, l["link_id"], st["since"],
                                       f"{name[to]} → {st['state']}（{st['since']}）"))
                elif not (st and st["since"] > dec[src]["decided_on"]):   # 変化の後に見直し済みなら出さない
                    out["確かめる"].append((src, l["link_id"], "",
                                        f"{name[to]} → {st['state'] if st else '記録なし'}"))
            elif to in replaced and replaced[to]["since"] > last:
                out["見直す"].append((src, l["link_id"], replaced[to]["since"],
                                   f"よりどころの {to} が {replaced[to]['from_id']} に置き換わった"))
        elif l["link_type"] == "衝突" and to not in replaced:
            st = states.get(l["when_premise"])
            if not l["when_premise"] or (st and st["state"] == l["when_state"]):
                out["衝突"].append((src, l["link_id"], "", f"{to} と同時に守れない：{l['note']}"))
    # 見直す判断をよりどころにしている判断へ、順にたどる
    hit = {x[0] for x in out["見直す"]}
    seen, frontier = set(hit), set(hit)
    while frontier:
        step = set()
        for l in links:
            if l["link_type"] in ("前提", "条件") and l["to_id"] in frontier and l["from_id"] not in replaced:
                if l["from_id"] not in seen:
                    step.add(l["from_id"])
                out["影響"].append((l["from_id"], l["link_id"], "", f"よりどころの {l['to_id']} が見直しの対象"))
        seen |= step
        frontier = step
    return out


def stale_texts(net, as_of, repo=REPO):
    """上書き済みの判断の古い言い回しが残る行（「上書き」と書かれた行は除く）。"""
    phrases = {d["decision_id"]: d["stale_phrase"] for d in net["decisions"] if d["stale_phrase"]}
    found = []
    for i in check(net, as_of)["上書き済み"]:
        if i not in phrases:
            continue
        for top in ("docs", "requests"):
            for base, dirs, files in os.walk(os.path.join(repo, top)):
                rel = os.path.relpath(base, repo).replace(os.sep, "/")
                if rel in ("docs/business", "docs/decisions"):
                    dirs[:] = []
                    continue
                for fn in sorted(files):
                    if fn.endswith(".md"):
                        with open(os.path.join(base, fn), encoding="utf-8", errors="replace") as f:
                            for n, line in enumerate(f, 1):
                                if re.search(phrases[i], line) and "上書き" not in line:
                                    found.append((i, f"{rel}/{fn}:{n}"))
    return found


def mermaid(net):
    lines = ["flowchart LR"]
    for d in net["decisions"]:
        lines.append(f'  {d["decision_id"]}["{d["decision_id"]} {d["one_line"]}"]')
    for p in net["premises"]:
        lines.append(f'  {p["premise_id"]}(["{p["premise_id"]} {p["one_line"]}"])')
    for l in net["links"]:
        arrow = "-->" if l["basis"] != "案" else "-.->"
        lines.append(f'  {l["from_id"]} {arrow}|{l["link_type"]}| {l["to_id"]}')
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="判断のつながりの点検（試行版）")
    ap.add_argument("--folder", default=os.path.join(REPO, "docs", "decisions"))
    ap.add_argument("--as-of", default=dt.date.today().isoformat())
    ap.add_argument("--mermaid", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        dt.date.fromisoformat(a.as_of)
    except ValueError:
        ap.error("--as-of は YYYY-MM-DD で書く")
    net = load(a.folder)
    errors = table_errors(net)
    if errors:
        print("表の誤り（先に直す）\n" + "\n".join("  " + e for e in errors))
        return 2
    if a.mermaid:
        print(mermaid(net))
        return 0
    title = {d["decision_id"]: d["one_line"] for d in net["decisions"]}
    res = check(net, a.as_of)
    print(f"判断のつながりの点検：{a.as_of} までの記録")
    heads = (("見直す", "前提が変わったのに、見直しの記録が無い"), ("衝突", "同時に守れない"),
             ("影響", "見直す判断をよりどころにしている"), ("確かめる", "決めた時から、前提が確かめられていない"))
    for key, text in heads:
        print(f"\n■ {key}（{text}）：{len(res[key])} 件")
        for i, link, _, why in res[key]:
            print(f"  {i} {title[i]}\n      {why}［{link}］")
    stale = stale_texts(net, a.as_of)
    print(f"\n■ 古い記述の候補（上書き済みの判断が残る行。経緯の記録も含む）：{len(stale)} 行")
    for i, where in stale:
        print(f"  {i} {where}")
    return 1 if res["見直す"] or res["衝突"] else 0


if __name__ == "__main__":
    sys.exit(main())
