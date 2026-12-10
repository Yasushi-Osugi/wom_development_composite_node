# -*- coding: utf-8 -*-
"""
tools/demand_fate_ledger.py — 末端の需要の行方の台帳（需要計画 段階 A・案 X。計画は変えない）

    python -m tools.demand_fate_ledger --model-dir data\\sample\\<モデル> --out output\\demand_fate\\<モデル> [--plugins …]

モデルのフォルダに demand_fate_policy.csv（列 sku_id,region,fate,carry_expire_weeks,reason）が無ければ、
何もしない（終了コード 0）。あれば、写しで計画して、末端の要求の Lot_ID と実出荷から、
lost_demand_ledger.csv・demand_fate_weekly.csv・demand_fate_lots.csv・demand_fate_summary.json を書く。
終了コード：0 成功（または指定表なし）、2 止めた（理由を出す。何も書いていない）。
"""
from __future__ import annotations

import argparse
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Demand fate ledger (stage A, option X)")
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--plugins", default=None, help="default: the model's recommended plugins")
    a = ap.parse_args(argv)
    from wom.demand_fate.ledger import DemandFateError
    from wom.demand_fate.run import run_demand_fate
    try:
        r = run_demand_fate(a.model_dir, a.out, plugins=a.plugins)
    except DemandFateError as e:
        print(f"[demand_fate] 止めました（何も書いていません）: {e}", file=sys.stderr)
        return 2
    if r["state"] == "no_policy":
        print(f"[demand_fate] {r['message']}")
        return 0
    t = r["totals"]
    print(f"[demand_fate] 要求 {t['requests']:,} lot：当週 {t['on_time']:,}・期限内の繰越で充足 {t['carried_fulfilled']:,}・"
          f"未判定のまま充足 {t['fulfilled_undetermined']:,}・失った {t['lost']:,}（うち計画上は後で出荷 "
          f"{t['lost_shipped_later_in_plan']:,}）・期末の繰越 {t['end_carry']:,}・未判定 {t['undetermined']:,}　"
          f"照合 {'OK' if r['checks_ok'] else 'NG'}")
    print(f"[demand_fate] -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
