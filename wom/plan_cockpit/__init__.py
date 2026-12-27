# -*- coding: utf-8 -*-
"""
経営コックピット「画面は 5 つ、計画は 1 つ」（設計 `requests/WOM_ManagementCockpit_FiveScreens_Design_v0.1.md`、
依頼書 `requests/RequestLetter_WOM_ManagementCockpit_FiveScreens_Stage1_to_CodeKun.md`）。

    plan.py        計画のフォルダを読み、検査する（判断と見直しの条件は表に書く。コードに書かない）
    overhead.py    間接部門の費用（AI の比率は、人数ではなく仕事の量で数える）
    results.py     計算結果のフォルダ（WOM の実行済みの作業）から、資金と利益を wom/finance で計算する
    view_model.py  画面に出す表を作る（全部の数字と文。Tk を import しない）
    screen.py      画面（表を並べるだけ。計算しない）

道具は tools/plan_cockpit.py、起動は `python -m main --cockpit-plan --plan <計画のフォルダ>`。
"""


class PlanError(Exception):
    """A plan folder that cannot be read (the message says the file, the row and how to fix it)."""
