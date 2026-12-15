# -*- coding: utf-8 -*-
"""段 U0 の調査（§2-9）：案の model/ のファイルを、作業場が記録した元のモデルの sha256（workspace.json の
source_model_sha256）と比べ、変わったファイル・増えたファイルを出す。読むだけ（何も書かない）。

    python docs/development/WOM_DemandPlanning_StageU0_appendix/model_diff_from_source.py <作業場> <案>...
"""
import hashlib
import json
import os
import sys


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def diff(ws, cid):
    src = json.load(open(os.path.join(ws, "workspace.json"), encoding="utf-8"))["source_model_sha256"]
    mdir = os.path.join(ws, cid, "model")
    now = {f: sha(os.path.join(mdir, f)) for f in sorted(os.listdir(mdir)) if os.path.isfile(os.path.join(mdir, f))}
    return {"changed": sorted(f for f in now if f in src and now[f] != src[f]),
            "added": sorted(f for f in now if f not in src),
            "removed": sorted(f for f in src if f not in now)}


if __name__ == "__main__":
    ws = sys.argv[1]
    for cid in sys.argv[2:]:
        case = json.load(open(os.path.join(ws, cid, "case.json"), encoding="utf-8"))
        d = diff(ws, cid)
        print(f"{cid}（{case['name']}、親 {case.get('parent')}）：変わった {d['changed']}・増えた {d['added']}・"
              f"無くなった {d['removed']}・変更履歴 {[c['what'] for c in case.get('changes', [])]}")
