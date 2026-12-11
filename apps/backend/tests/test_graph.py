from projectboard.graph import would_cycle

def test_cycles():
    assert would_cycle([("a","b"),("b","c")],"c","a")
    assert would_cycle([],"a","a")
    assert not would_cycle([("a","b")],"a","c")
