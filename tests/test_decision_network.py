# -*- coding: utf-8 -*-
"""判断のつながりの点検（tools/decision_network_check.py）。"""
import copy
import os

import pytest

from tools import decision_network_check as dn

NET = dn.load(os.path.join(dn.REPO, "docs", "decisions"))


def ids(as_of, key="見直す", net=NET):
    return {x[0] for x in dn.check(net, as_of)[key]}


def test_tables_and_quotes_are_sound():
    assert dn.table_errors(NET) == []


@pytest.mark.parametrize("day,expected", [
    ("2026-11-12", set()), ("2026-11-16", set()),
    ("2026-11-17", {"N07"}), ("2026-11-23", {"N07", "N11"}),
    ("2026-12-19", {"N07", "N11"}), ("2026-12-20", {"N06", "N07", "N11"}),
    ("2026-12-27", {"N11"}),
])
def test_missed_reviews_appear_on_the_day_the_premise_changed(day, expected):
    assert ids(day) == expected


def test_a_recorded_review_clears_the_warning_only_from_its_day():
    net = copy.deepcopy(NET)
    net["reviews"].append({"decision_id": "N06", "reviewed_on": "2026-12-22", "result": "", "source": ""})
    assert "N06" in ids("2026-12-21", net=net)
    assert "N06" not in ids("2026-12-22", net=net)
    assert "N06" not in ids("2026-12-22", "確かめる", net)


def test_superseded_decision_flags_what_rests_on_it():
    net = copy.deepcopy(NET)
    row = dict(net["links"][0], link_id="LX", since="2026-12-10", from_id="N13", link_type="前提",
               to_id="N08", expected_state="")
    net["links"].append(row)
    assert "N13" not in ids("2026-12-20", net=net)
    assert "N13" in ids("2026-12-21", net=net)


def test_conflict_only_when_real_data_is_used():
    assert ids("2026-12-27", "衝突") == set()
    net = copy.deepcopy(NET)
    net["premise_states"].append({"premise_id": "P06", "since": "2026-12-27", "state": "実データあり"})
    assert ids("2026-12-27", "衝突", net) == {"N06"}


@pytest.mark.parametrize("table,field,value", [
    ("decisions", "quote", "出典に無い文"), ("links", "to_id", "Z99"),
    ("links", "link_type", "関係"), ("decisions", "decided_on", "2026/12/27"),
])
def test_bad_rows_are_reported(table, field, value):
    net = copy.deepcopy(NET)
    net[table][0][field] = value
    assert dn.table_errors(net)


def test_circular_links_do_not_hang():
    net = copy.deepcopy(NET)
    net["links"].append(dict(net["links"][2], link_id="LX", from_id="N06", to_id="N07"))
    assert dn.check(net, "2026-12-20")["影響"]


def test_raise_decision_is_flagged_when_it_exceeds_the_funds():
    """WOM の計算結果につなぐ 1 本：資金枠を超えたら、増産の判断を見直す。"""
    net = copy.deepcopy(NET)
    net["premise_states"].append({"premise_id": "P09", "since": "2026-12-28", "state": "枠を超える"})
    assert "N11" in ids("2026-12-28", net=net)
    net["premise_states"][-1]["state"] = "枠内"
    assert "N11" not in ids("2026-12-28", net=net)


def test_funds_were_unknown_until_computed():
    assert ("N11", "L17") in {x[:2] for x in dn.check(NET, "2026-12-27")["見直す"]}


def test_change_on_the_day_of_a_review_is_not_hidden():
    net = copy.deepcopy(NET)
    net["reviews"].append({"decision_id": "N06", "reviewed_on": "2026-12-20", "result": "", "source": ""})
    net["reviews"] = [r for r in net["reviews"] if r["reviewed_on"] <= "2026-12-20"]
    assert "N06" in ids("2026-12-20", net=net)
