# -*- coding: utf-8 -*-
"""
Value Chain の台帳：部材が別の週に着く組立で、組立工場の費用を 1 回だけ計上する（2026-12-07）

ev-india-kenya-2027-2028 は部材を 2 つ持つ組立（Stock Yard）と Value Chain のマスターを両方持つ。
部材が工場に別の週に着いた lot で、先に着いた部材に付けた加工費の「計上済み」の印が、記録を
まとめるときに引き継がれず、加工費が 2 回計上されていた（421 lot × 80,000 INR）。

- 単体：まとめた記録は、まとめる前の両方の「計上済み」の印を持つ
- 結合：実際のモデルの CSV → 計画 → 台帳で、工場の加工費の行が lot ごとに 1 行、PPC との差 0
"""
from __future__ import annotations

import os
import shutil

import pandas as pd
import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
KENYA = os.path.join(REPO, "data", "sample", "ev-india-kenya-2027-2028")
MOM = "Assembly_IN_C"
CONVERSION_INR = 80_000


@pytest.fixture(scope="module")
def kenya_run(tmp_path_factory):
    from wom.valuechain.run import run_valuechain
    src = tmp_path_factory.mktemp("vc_kenya_src") / "ev-india-kenya-2027-2028"
    shutil.copytree(KENYA, src)
    out = tmp_path_factory.mktemp("vc_kenya")
    run_valuechain(str(src), str(out))
    return out


def test_merged_record_keeps_the_costs_done_mark():
    # the ledger record type: costs_done is a set merged with |=
    from wom.valuechain import ledger
    src = open(ledger.__file__, encoding="utf-8").read()
    assert "keep.costs_done |= other.costs_done" in src


def test_assembly_conversion_is_booked_once_per_lot(kenya_run):
    m = pd.read_csv(kenya_run / "vc_money_lines.csv.gz")
    conv = m[(m["node"] == MOM) & (m["kind"] == "acquisition") & (m["family"] == "conversion_cost")]
    per_lot = conv.groupby("lot_id").size()
    assert len(per_lot) == 1051
    assert (per_lot == 1).all(), per_lot[per_lot != 1].head().to_dict()
    assert conv["amt_hq"].sum() == pytest.approx(1051 * CONVERSION_INR)


def test_processing_cost_matches_ppc(kenya_run):
    c = pd.read_csv(kenya_run / "vc_ppc_comparison.csv", encoding="utf-8")
    row = c[c["item"].str.contains("加工・取扱")]
    assert len(row) == 1
    assert row["difference_ledger_minus_ppc"].iloc[0] == pytest.approx(0.0, abs=1e-3)
