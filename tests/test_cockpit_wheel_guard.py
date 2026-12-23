# -*- coding: utf-8 -*-
"""
U4 試行前の直し：選択欄の上でホイールを回しても値が変わらず、窓のスクロールは続く
（requests/RequestLetter_U4_WheelGuard_to_CodeKun.md §3、W1〜W3）。計画は回さない。実際のマウスは動かさない。
"""
import tkinter as tk
from tkinter import ttk

import pytest

from wom.cockpit.wheel_guard import COMBOBOX_CLASS, WHEEL_EVENTS, guard_combobox_wheel

from test_cockpit_compare_view_model import _tk_root
from test_cockpit_finance import ws  # noqa: F401  (C01 元, C02 現状維持, C03 小規模)

SHIFT = 0x0001


@pytest.fixture
def root():
    r = _tk_root()
    if r is None:
        pytest.skip("no display available for tkinter")
    yield r
    r.destroy()


@pytest.fixture
def scr(root, ws):  # noqa: F811
    from wom.cockpit.compare_screen import CompareScreen
    s = CompareScreen(root, ws)
    root.update()
    s.select("C03")
    root.update()
    return s


def _all(w, kind):
    out = [w] if isinstance(w, kind) else []
    for c in w.winfo_children():
        out += _all(c, kind)
    return out


def _open(scr, name):
    old = set(_all(scr, tk.Toplevel))
    getattr(scr, name)()
    scr.update()
    new = [d for d in _all(scr, tk.Toplevel) if d not in old]
    assert len(new) == 1
    return new[0]


def _middle(cb):
    """Put the combobox on a value with a neighbour on both sides when it has one; its value."""
    n = len(cb.cget("values"))
    if n:
        cb.current(1 if n > 2 else 0)
    return cb.get()


def _wheel(w, delta, state=0):
    w.event_generate("<MouseWheel>", delta=delta, state=state)
    w.update()


# ── the cause：without the guard the wheel changes the value (so the events below really reach the box) ──────────
def test_without_the_guard_the_wheel_changes_the_value(root):
    cb = ttk.Combobox(root, state="readonly", values=["観測", "推計", "仮定"])
    cb.pack()
    root.update()
    for state in (0, SHIFT):
        cb.set("仮定")
        _wheel(cb, 120, state)
        assert cb.get() == "推計"                                              # R6 of the rehearsal
    guard_combobox_wheel(cb)
    guard_combobox_wheel(cb)                                                  # twice is the same as once
    for state in (0, SHIFT):
        cb.set("仮定")
        _wheel(cb, 120, state)
        assert cb.get() == "仮定"


# ── W1：every window that has a combobox ─────────────────────────────────────────
@pytest.mark.parametrize("name", ["_dlg_m01", "_dlg_guide", "_dlg_cash_params", "_dlg_promo_add", "_dlg_policy",
                                  "_dlg_output"])
def test_w1_wheel_keeps_the_value_in_the_dialogs(scr, name):
    boxes = _all(_open(scr, name), ttk.Combobox)
    assert boxes
    changed = []
    for cb in boxes:
        v = _middle(cb)
        for delta in (120, -120, -240):
            for state in (0, SHIFT):
                _wheel(cb, delta, state)
                if cb.get() != v:
                    changed.append((str(cb), v, cb.get()))
                    cb.set(v)
    assert not changed


def test_w1_wheel_keeps_the_value_on_the_main_screen(scr):
    boxes = _all(scr, ttk.Combobox)
    assert len(boxes) >= 5
    for cb in boxes:
        cb.configure(values=["a", "b", "c"])
        cb.set("b")
        for delta in (120, -120):
            _wheel(cb, delta)
            _wheel(cb, delta, SHIFT)
        assert cb.get() == "b"


# ── W2：the window scrolls while the pointer is on a combobox ──────────────────────────────────
@pytest.mark.parametrize("name", ["_dlg_m01", "_dlg_guide"])
def test_w2_the_window_scrolls_over_a_combobox(scr, name):
    d = _open(scr, name)
    sc = [c for c in d.winfo_children() if isinstance(c, tk.Canvas)][0]
    d.geometry("500x300")                                                     # smaller than the contents on any screen
    d.update()
    boxes = _all(d, ttk.Combobox)
    for cb in boxes:
        v = cb.get()
        sc.yview_moveto(0)
        sc.xview_moveto(0)
        _wheel(cb, -120)
        y = sc.yview()[0]
        assert y > 0 and sc.xview()[0] == 0                                   # down
        _wheel(cb, 120)
        assert sc.yview()[0] < y                                              # and back
        y = sc.yview()[0]
        _wheel(cb, -120, SHIFT)
        assert sc.xview()[0] > 0 and sc.yview()[0] == y                       # Shift：sideways only
        assert cb.get() == v


def test_w2_the_scroll_area_with_bind_all_scrolls_over_a_combobox(root):
    """③'s tabs bind the wheel with bind_all while the pointer is inside (`_scroll_area`)."""
    from wom.cockpit.compare_screen import CompareScreen
    guard_combobox_wheel(root)
    root.geometry("300x200")
    tab = ttk.Frame(root)
    tab.pack(fill="both", expand=True)
    sc, inner = CompareScreen._scroll_area(tab)
    cb = ttk.Combobox(inner, state="readonly", values=["a", "b", "c"])
    cb.set("b")
    cb.pack()
    ttk.Frame(inner, height=2000).pack()
    root.update()
    sc.event_generate("<Enter>")
    _wheel(cb, -120)
    assert sc.yview()[0] > 0 and cb.get() == "b"
    sc.event_generate("<Leave>")


# ── W3：the list and the keyboard ──────────────────────────────────────────────
def test_w3_only_the_wheel_bindings_of_the_class_change(root):
    def table():
        return {(c, s): root.bind_class(c, s) for c in (COMBOBOX_CLASS, "ComboboxListbox", "Listbox", "TEntry")
                for s in root.bind_class(c)}
    ttk.Combobox(root)
    before = table()
    guard_combobox_wheel(root)
    after = table()
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    assert changed == {(COMBOBOX_CLASS, s) for s in after_names(after) if "MouseWheel" in s}
    assert len(WHEEL_EVENTS) == len(changed)


def after_names(table):
    return [s for c, s in table if c == COMBOBOX_CLASS]


def _post(cb):
    """Open the list with the Down key (the class binding), as the keyboard does; the path of its Listbox."""
    cb.focus_force()
    cb.update()
    cb.event_generate("<Key-Down>")
    cb.update()
    pop = cb.tk.call("ttk::combobox::PopdownWindow", cb)
    assert int(cb.tk.call("winfo", "ismapped", pop))
    return f"{pop}.f.l"


def test_w3_list_and_keyboard_choose_as_before(root):
    guard_combobox_wheel(root)
    root.geometry("300x200+60+60")
    cb = ttk.Combobox(root, state="readonly", values=["観測", "推計", "仮定"])
    got = []
    cb.bind("<<ComboboxSelected>>", lambda _e: got.append(cb.get()))
    cb.pack()
    cb.set("観測")
    root.update()
    call = root.tk.call
    # the keyboard：Down opens the list, Down moves in it, Return takes the row
    lb = _post(cb)
    call("focus", "-force", lb)
    root.update()
    call("event", "generate", lb, "<Key-Down>")
    call("event", "generate", lb, "<Key-Return>")
    root.update()
    assert (cb.get(), got) == ("推計", ["推計"])
    # the mouse：a click on a row of the list takes it; the wheel in the list does not choose
    lb = _post(cb)
    call("event", "generate", lb, "<MouseWheel>", "-delta", -120)
    root.update()
    assert cb.get() == "推計"
    x, y, w, h = call(lb, "bbox", 2)
    for ev in ("<Motion>", "<Button-1>", "<ButtonRelease-1>"):
        call("event", "generate", lb, ev, "-x", x + 2, "-y", y + h // 2)
    root.update()
    assert (cb.get(), got) == ("仮定", ["推計", "仮定"])
