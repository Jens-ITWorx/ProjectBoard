from time import perf_counter

from projectboard.graph import has_cycle


def test_cycles():
    assert has_cycle([("a", "b"), ("b", "c"), ("c", "a")])
    assert has_cycle([("a", "a")])
    assert has_cycle([("x", "a"), ("a", "b"), ("b", "a"), ("b", "y")])
    assert not has_cycle([])
    assert not has_cycle([("a", "b"), ("a", "c"), ("b", "d"), ("c", "d"), ("a", "b")])


def test_large_import_is_checked_in_linear_time():
    # 500 tasks with 100 prerequisites each is the import limit. Checking edge by edge took minutes here.
    edges = [(task, task - step) for task in range(500) for step in range(1, 101) if task >= step]
    assert len(edges) > 40_000
    started = perf_counter()
    assert not has_cycle(edges)
    assert has_cycle(edges + [(0, 499)])
    assert perf_counter() - started < 5
