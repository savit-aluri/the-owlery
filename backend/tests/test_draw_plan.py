"""The draw planner on its own: valid loops, families, blocked pairs, impossible groups."""
from __future__ import annotations

import random
from collections import Counter

import pytest

from app.draw import DrawImpossible, Rules, plan_cycle


def people(n, households=None):
    households = households or {}
    return [{"pid": f"p{i}", "bringerId": households.get(f"p{i}")} for i in range(n)]


def check_loop(order, rules):
    n = len(order)
    assert len(set(order)) == n
    for i in range(n):
        assert rules.allowed(order[i], order[(i + 1) % n])


def test_simple_loop_is_valid():
    group = people(8)
    rules = Rules(group, [])
    order = plan_cycle([p["pid"] for p in group], rules.allowed, households=rules.household)
    check_loop(order, rules)


def test_families_never_draw_each_other():
    group = people(9, {"p1": "p0", "p2": "p0", "p4": "p3"})
    rules = Rules(group, [])
    for seed in range(50):
        order = plan_cycle([p["pid"] for p in group], rules.allowed, rng=random.Random(seed),
                           households=rules.household)
        check_loop(order, rules)


def test_blocked_pairs_are_respected_both_ways():
    group = people(6)
    blocks = [["p0", "p1"], ["p2", "p3"], ["p4", "p5"]]
    rules = Rules(group, blocks)
    for seed in range(50):
        order = plan_cycle([p["pid"] for p in group], rules.allowed, rng=random.Random(seed))
        check_loop(order, rules)


def test_tight_constraints_fall_back_to_search():
    # p0's household is exactly half the group: only alternating loops work.
    group = people(6, {"p1": "p0", "p2": "p0"})
    rules = Rules(group, [])
    order = plan_cycle([p["pid"] for p in group], rules.allowed, rng=random.Random(1), tries=1,
                       households=rules.household)
    check_loop(order, rules)


def test_too_big_family_is_impossible():
    group = people(5, {"p1": "p0", "p2": "p0"})
    rules = Rules(group, [])
    with pytest.raises(DrawImpossible):
        plan_cycle([p["pid"] for p in group], rules.allowed, households=rules.household)


def test_fewer_than_three_is_impossible():
    with pytest.raises(DrawImpossible):
        plan_cycle(["a", "b"], lambda a, b: a != b)


def test_blocks_that_leave_no_loop_are_impossible():
    group = people(3)
    rules = Rules(group, [["p0", "p1"]])  # with 3 people every loop uses every pair
    with pytest.raises(DrawImpossible):
        plan_cycle([p["pid"] for p in group], rules.allowed, tries=50)


def test_shuffle_is_roughly_uniform():
    ids = ["a", "b", "c", "d"]
    counts = Counter()
    rng = random.Random(7)
    for _ in range(3000):
        order = plan_cycle(ids, lambda x, y: x != y, rng=rng)
        counts[order[(order.index("a") + 1) % 4]] += 1
    assert set(counts) == {"b", "c", "d"}
    assert min(counts.values()) > 800  # each about 1000
