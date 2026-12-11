def would_cycle(edges, source, target):
    adjacency = {}
    for a,b in edges:
        adjacency.setdefault(a,set()).add(b)
    pending = [target]
    seen = set()
    while pending:
        node = pending.pop()
        if node == source:
            return True
        if node not in seen:
            seen.add(node)
            pending.extend(adjacency.get(node,()))
    return False
