# -*- coding: utf-8 -*-
"""
財務層 第 2 段 段 3：需要の下振れ（依頼書 段 3）。縮め方と、得が 0 以下になる水準の挟み込み。
実データ（C1〜C4）は docs/development/WOM_FinancialLayer_Stage2_JudgmentTrial_appendix/ の stage3 の記録。
"""
import os

import pandas as pd
import pytest

from wom.finance import shock as S

MODEL = os.path.join(os.path.dirname(__file__), "..", "data", "sample", "cosmetics-sg-th-2027-2029")


def test_shrink_matches_the_trial_totals(tmp_path):
    src = os.path.join(MODEL, S.DEMAND)
    if not os.path.exists(src):
        pytest.skip("化粧品のモデルが無い")
    for pct, total in ((97, 3934), (95, 3853), (90, 3650), (80, 3245)):
        p = tmp_path / f"d{pct}.csv"
        p.write_bytes(open(src, "rb").read())
        assert S.shrink_demand(str(p), pct) == total
        assert (pd.read_csv(p).quantity >= 0).all()
    p = tmp_path / "d100.csv"
    p.write_bytes(open(src, "rb").read())
    assert S.shrink_demand(str(p), 100) == 4056
    assert p.read_bytes() == open(src, "rb").read()          # 100% は書き換えない


def test_shrink_is_cumulative_per_sku_and_region(tmp_path):
    p = tmp_path / "d.csv"
    pd.DataFrame({"sku_id": ["A"] * 4 + ["B"] * 2, "region": ["X"] * 4 + ["Y"] * 2,
                  "week": ["2027-W01", "2027-W02", "2027-W03", "2027-W04", "2027-W01", "2027-W02"],
                  "quantity": [1, 1, 1, 1, 3, 0]}).to_csv(p, index=False)
    assert S.shrink_demand(str(p), 50) == 2 + 2
    assert pd.read_csv(p).quantity.tolist() == [1, 0, 1, 0, 2, 0]   # 累積 0.5→1・1→1・1.5→2・2→2、3×0.5＝1.5→2


def test_bracket():
    rows = [{"case": "C03", "level": str(lv), "gain": g} for lv, g in ((100, 8.2e6), (95, -4.0e6), (90, -4.0e6),
                                                                     (85, -4.0e6), (80, -4.0e6), (97, 0.9e6))]
    b = S.bracket(rows, "C03", [100, 95, 90, 85, 80])
    assert (b["upper"], b["lower"]) == (100, 95) and b["text"] == "見込みどおりと5% 減の間"
    rows = [{"case": "C02", "level": str(lv), "gain": 1.0} for lv in (100, 95, 90, 85, 80)]
    assert S.bracket(rows, "C02", [100, 95, 90, 85, 80])["text"] == "20% 減でも得が残る"
    rows[0]["gain"] = -1.0
    assert S.bracket(rows, "C02", [100, 95, 90, 85, 80])["text"] == "見込みどおりで既に得が 0 以下"
