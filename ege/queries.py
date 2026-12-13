"""Questions you can ask the graph.

All traversals treat links as undirected (a person is "connected" to a
company whether the arrow points one way or the other) and can skip
entity types. Agencies are skipped by default in path and community
queries: the Department of Defense touches almost every contractor, so a
path through it is true but tells you nothing.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque

from .ontology import Graph

DEFAULT_SKIP = ("Agency",)


def shortest_path(g: Graph, a: str, b: str, skip_types=DEFAULT_SKIP, max_hops: int = 12):
    """Breadth-first search. Returns [(entity_id, link_used_to_get_here)] or None."""
    if a == b:
        return [(a, None)]
    skip = set(skip_types)
    prev = {a: (None, None)}
    q = deque([(a, 0)])
    while q:
        node, d = q.popleft()
        if d >= max_hops:
            continue
        # sorted for stable output when several shortest paths exist
        for nxt, link in sorted(g.neighbors(node), key=lambda t: (t[0], t[1].type)):
            if nxt in prev:
                continue
            if g.entities[nxt].type in skip and nxt != b:
                continue
            prev[nxt] = (node, link)
            if nxt == b:
                path = [(b, link)]
                cur = node
                while cur is not None:
                    p, l = prev[cur]
                    path.append((cur, l))
                    cur = p
                return list(reversed(path))
            q.append((nxt, d + 1))
    return None


def within(g: Graph, start: str, hops: int = 2, skip_types=(), only_types=None) -> dict:
    """Everything reachable from `start` in at most `hops` steps, by distance."""
    skip = set(skip_types)
    seen = {start: 0}
    q = deque([start])
    while q:
        node = q.popleft()
        if seen[node] >= hops:
            continue
        for nxt, _ in g.neighbors(node):
            if nxt in seen or g.entities[nxt].type in skip:
                continue
            seen[nxt] = seen[node] + 1
            q.append(nxt)
    out = defaultdict(list)
    for eid, d in seen.items():
        if d == 0:
            continue
        if only_types and g.entities[eid].type not in only_types:
            continue
        out[d].append(eid)
    return {d: sorted(v) for d, v in sorted(out.items())}


def communities(g: Graph, skip_types=DEFAULT_SKIP, max_rounds: int = 50) -> list:
    """Label propagation: every node repeatedly takes the most common label
    among its neighbours. Deterministic (fixed order, ties go to the smaller
    label). Returns communities as sorted lists, biggest first."""
    skip = set(skip_types)
    nodes = sorted(e for e, ent in g.entities.items() if ent.type not in skip)
    label = {n: n for n in nodes}
    for _ in range(max_rounds):
        changed = 0
        for n in nodes:
            counts = Counter(label[m] for m, _ in g.neighbors(n) if m in label)
            if not counts:
                continue
            top = max(counts.values())
            best = min(lab for lab, c in counts.items() if c == top)
            if best != label[n]:
                label[n] = best
                changed += 1
        if not changed:
            break
    groups = defaultdict(list)
    for n, lab in label.items():
        groups[lab].append(n)
    return sorted((sorted(v) for v in groups.values()), key=lambda v: (-len(v), v[0]))


def community_name(g: Graph, members: list) -> str:
    """Name a community after its best-connected organisation (or person)."""
    for t in ("Organization", "Person", "Address"):
        cands = [m for m in members if g.entities[m].type == t]
        if cands:
            return g.entities[max(cands, key=lambda m: (g.degree(m), m))].label
    return members[0]


def describe_link(g: Graph, link) -> str:
    s, d = g.entities[link.src].label, g.entities[link.dst].label
    extra = ""
    if link.props.get("title"):
        extra = f" ({link.props['title']})"
    srcs = ", ".join(sorted({p["ref"] for p in link.provenance}))
    return f"{s} -[{link.type}{extra}]-> {d}   [from {srcs}]"


def explain_entity(g: Graph, res, eid: str) -> str:
    """Why these source records were merged into one entity."""
    e = g.entities[eid]
    lines = [f"{e.label}  ({e.type}, id {e.id})", f"built from {len(e.records)} source record(s):"]
    for rid in e.records:
        r = res.records.get(rid)
        if r is not None:
            lines.append(f"  - {r.source:<11} {r.name!r:<50} {r.ref}")
        else:
            lines.append(f"  - {rid}")
    merges = e.props.get("merges", [])
    if merges:
        lines.append("merge decisions (best first):")
        for m in merges:
            na, nb = res.records[m["a"]].name, res.records[m["b"]].name
            lines.append(f"  * {na!r} + {nb!r}: confidence {m['score']:.2f}")
            for reason in m["reasons"]:
                lines.append(f"      - {reason}")
    elif e.type in ("Organization", "Person") and len(e.records) == 1:
        lines.append("no other record scored high enough to merge with it.")
    near_misses, seen = [], set()
    for x in res.rejections:
        if x.a in e.records or x.b in e.records:
            key = (res.records[x.a].name, res.records[x.b].name)
            if key not in seen:
                seen.add(key)
                near_misses.append(x)
    for x in near_misses[:5]:
        u, v, s = x.blocker
        lines.append(f"  refused: {res.records[x.a].name!r} + {res.records[x.b].name!r} "
                     f"(scored {x.evidence.score:.2f}) because {res.records[u].name!r} and "
                     f"{res.records[v].name!r} from the same source only scored {s:.2f}")
    if e.type == "Address":
        lines.append(f"records share the normalised address key {e.props['key']!r}")
    return "\n".join(lines)
