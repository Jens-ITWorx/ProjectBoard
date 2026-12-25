"""Cycle check for the parent and prerequisite edges of an import."""


def has_cycle(edges):
    """True when the directed edges contain a cycle. Kahn's algorithm: every edge is looked at once, so the time
    grows with the number of edges and not with its square."""
    following, incoming = {}, {}
    for source, target in edges:
        following.setdefault(source, []).append(target)
        incoming.setdefault(source, 0)
        incoming[target] = incoming.get(target, 0) + 1
    free = [node for node, count in incoming.items() if count == 0]
    sorted_nodes = 0
    while free:
        sorted_nodes += 1
        for target in following.get(free.pop(), ()):
            incoming[target] -= 1
            if incoming[target] == 0:
                free.append(target)
    return sorted_nodes < len(incoming)
