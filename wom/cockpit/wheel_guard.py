# -*- coding: utf-8 -*-
"""
wom/cockpit/wheel_guard.py — 選択欄（ttk.Combobox）の値を、マウスのホイールで変えない（U4 試行前の直し）
==========================================================================
requests/RequestLetter_U4_WheelGuard_to_CodeKun.md。

Tk は、選択欄のクラス（TCombobox）のホイールに「値を 1 つ進める」を割り当てている。窓をスクロールする途中で
ポインタの下に来た選択欄の値が、黙って変わる。ここでそのクラスの割り当てを、何もしないものに一度だけ差し替える。
この画面の選択欄はすべて同じクラスなので、窓ごとに書く必要は無い。

イベントは止めない（"break" を返さない）：続けて窓（`d.bind("<MouseWheel>", …)`）と全体（`bind_all`）の割り当てが動き、
窓のスクロールは選択欄の上でも続く。クリックで開く一覧（別の Listbox）と、キーボードの割り当ては変えない。
"""
from __future__ import annotations

COMBOBOX_CLASS = "TCombobox"
WHEEL_EVENTS = ("<MouseWheel>", "<Shift-MouseWheel>")


def _ignore(_event) -> None:
    """Does nothing and does not stop the event: the window's own wheel bindings run next."""


def guard_combobox_wheel(widget) -> None:
    """Replace the wheel bindings of the combobox class for the whole Tk application `widget` belongs to (once)."""
    root = widget._root()
    if getattr(root, "_wom_wheel_guard", False):
        return
    for ev in WHEEL_EVENTS:
        root.bind_class(COMBOBOX_CLASS, ev, _ignore)
    root._wom_wheel_guard = True
