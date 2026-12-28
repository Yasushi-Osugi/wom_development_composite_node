# -*- coding: utf-8 -*-
"""
計画を 1 回だけ回し、PSI の表を一時フォルダに書く子プロセス（段3 §3.1。psi.py が呼ぶ。人は使わない）。

    python -m wom.plan_cockpit.psi_run --model-dir <有効モデルの一時の写し> --plugins <案の記録の組> --out <一時フォルダ>

案の実行（wom/cockpit/case_runner.py の plan_ppc）と同じ入口 tools.run_headless_from_folder.run を、同じモデルと
プラグインで呼ぶ。PPC は切る（PSI は PPC の前に決まる。案の記録との一致は psi.py が確かめる）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m wom.plan_cockpit.psi_run")
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--plugins", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    from tools.run_headless_from_folder import run
    snap = run(a.model_dir, plugins_spec=a.plugins, ppc=False, verbose=False, flow_check_dir=a.out,
               capacity_out=os.path.join(a.out, "capacity.csv"), psi_out=os.path.join(a.out, "psi.csv"),
               requests_out=os.path.join(a.out, "requests.csv"))
    with open(os.path.join(a.out, "snapshot.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(snap, f, ensure_ascii=False, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
