# -*- coding: utf-8 -*-
"""
経営コックピット「画面は 5 つ、計画は 1 つ」（設計 `requests/WOM_ManagementCockpit_FiveScreens_Design_v0.1.md`、
依頼書 `requests/RequestLetter_WOM_ManagementCockpit_FiveScreens_Stage1_to_CodeKun.md`、
段2 `requests/RequestLetter_WOM_ManagementCockpit_FiveScreens_Stage2_to_CodeKun.md`）。

    plan.py        計画のフォルダを読み、検査する（判断と見直しの条件は表に書く。コードに書かない）
    overhead.py    間接部門の費用（AI の比率は、人数ではなく仕事の量で数える）
    results.py     計算結果のフォルダ（WOM の実行済みの作業）から、資金と利益を wom/finance で計算する
    cost_ref.py    案の追加費用の参照先（案の費用・計画の費用）。自動の後ろ盾は無い（第 2 段 A §5）
    boundary.py    「判断の境目」の束の決まりと読み方、view_boundary.py その表と文（第 2 段 A）、
                   prep_view.py 準備期間の仮定から逆算した参考日（表示だけ。束の指紋に入れない）
    goods.py       モノと販路の数字を、案の実行の出力から集計する（段2 §5 の規則）
    view_model.py  画面に出す表を作る（全部の数字と文。最初の前提との差、固定した目盛。Tk を import しない）
    view_goods.py  全体の「モノ」・供給・需要の表（Tk なし）
    charts.py      図を描く関数（表を受け取って描くだけ）
    screen.py      画面（表を並べるだけ。計算しない）

道具は tools/plan_cockpit.py、起動は `python -m main --cockpit-plan --plan <計画のフォルダ>`。
"""


class PlanError(Exception):
    """A plan folder that cannot be read (the message says the file, the row and how to fix it)."""
