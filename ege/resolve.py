"""Entity resolution: decide which source records describe the same thing.

Three steps, each small enough to read in one sitting:

1. Blocking. Only compare records that share a cheap key (first word of
   the cleaned name, a surname, an identifier). This keeps the number of
   comparisons low and is where recall is most easily lost, so the
   evaluation reports how many true pairs survive it.
2. Scoring. Each candidate pair gets a confidence in [0, 1] and a list of
   plain-English reasons. The reasons are what `ege why` prints.
3. Clustering. Pairs are merged best-first with union-find. Before two
   clusters are joined, every cross pair of records *from the same source*
   must clear a lower floor. That stops a chain like
   "LEIDOS, INC." -> "Leidos" (Wikidata) -> "Leidos Holdings, Inc." from
   gluing two different companies together through one short name.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from itertools import combinations

from . import normalize as N
from .records import Record

ORG_THRESHOLD = 0.85     # merge at or above this
ORG_FLOOR = 0.60         # every cross pair in a merge must reach this
PERSON_THRESHOLD = 0.88
PERSON_FLOOR = 0.50
ALIAS_WEIGHT = 0.80      # a former/alternate-name match alone stays under the threshold
REVIEW_ABOVE = 0.75      # unmerged pairs scoring above this (and below the threshold) need a human


@dataclass
class Evidence:
    score: float
    reasons: list = field(default_factory=list)
    via_id: bool = False


# ------------------------------------------------------------ name scoring
def name_similarity(n1: str, n2: str) -> tuple:
    """Similarity of two already-cleaned names, with a short reason."""
    if not n1 or not n2:
        return 0.0, "a name is empty"
    if n1 == n2:
        return 1.0, f"names identical after cleaning ('{n1}')"
    if n1.replace(" ", "") == n2.replace(" ", ""):
        return 0.97, f"names identical apart from spacing ('{n1}' / '{n2}')"
    w1, w2 = n1.split(), n2.split()
    shared, left1, left2 = _match_words(w1, w2)
    jacc = shared / (shared + len(left1) + len(left2))
    ratio = SequenceMatcher(None, n1, n2).ratio()
    s = 0.5 * ratio + 0.5 * jacc
    if shared and (not left1 or not left2) and (left1 or left2):
        extra = sorted(left1 or left2)
        s = min(s, 0.75)
        return s, (f"'{n1}' and '{n2}' differ only by extra word(s) {extra}; "
                   "that usually means a subsidiary or division, so capped at 0.75")
    return s, f"'{n1}' vs '{n2}': character similarity {ratio:.2f}, shared words {jacc:.2f}"


def _match_words(w1: list, w2: list) -> tuple:
    """Pair up words exactly, then allow one-typo matches for longer words.

    Returns (number matched, unmatched words of w1, unmatched words of w2).
    """
    a, b = list(dict.fromkeys(w1)), list(dict.fromkeys(w2))
    shared = 0
    for w in list(a):
        if w in b:
            a.remove(w)
            b.remove(w)
            shared += 1
    for w in list(a):
        if len(w) < 5:
            continue
        for v in b:
            if len(v) >= 5 and SequenceMatcher(None, w, v).ratio() >= 0.80:
                a.remove(w)
                b.remove(v)
                shared += 1
                break
    return shared, a, b


def _org_names(r: Record) -> list:
    out = [(N.org_name(r.name), 1.0, "name")]
    out += [(N.org_name(a), ALIAS_WEIGHT, "alias") for a in r.aliases]
    return [x for x in out if x[0]]


def _cities(r: Record) -> set:
    c = {a.city for _, a in r.addresses if a.city}
    if r.city:
        c.add(N._clean(r.city))
    return c


def score_orgs(a: Record, b: Record, use_ids: bool = True) -> Evidence:
    if use_ids:
        for k in ("cik", "uei", "wikidata"):
            va, vb = a.ids.get(k), b.ids.get(k)
            if va and vb and va == vb:
                return Evidence(1.0, [f"same {k.upper()} {va} on both records"], via_id=True)
        if a.ids.get("cik") and b.ids.get("cik") and a.ids["cik"] != b.ids["cik"]:
            return Evidence(0.0, [f"different CIKs ({a.ids['cik']} vs {b.ids['cik']})"])

    best, why = 0.0, ""
    for na, wa, la in _org_names(a):
        for nb, wb, lb in _org_names(b):
            s, reason = name_similarity(na, nb)
            s *= min(wa, wb)
            if s > best:
                best = s
                kind = "" if la == lb == "name" else f" (matched on {la} vs {lb}, weight {min(wa, wb):.2f})"
                why = reason + kind
    reasons = [why] if why else []

    keys_a = {x.key for _, x in a.addresses}
    keys_b = {x.key for _, x in b.addresses}
    if keys_a & keys_b:
        best += 0.05
        reasons.append(f"same street address ({sorted(keys_a & keys_b)[0]}): +0.05")
    elif _cities(a) & _cities(b):
        best += 0.02
        reasons.append(f"same city ({sorted(_cities(a) & _cities(b))[0]}): +0.02")
    return Evidence(round(min(best, 1.0), 4), reasons)


# ---------------------------------------------------------- person scoring
def _pname(r: Record) -> N.PersonName:
    return N.person_name(r.name, r.name_order)


def score_people(a: Record, b: Record, org_cluster: dict, use_ids: bool = True) -> Evidence:
    if use_ids:
        for k in ("sec_owner_cik", "wikidata"):
            va, vb = a.ids.get(k), b.ids.get(k)
            if va and vb and va == vb:
                return Evidence(1.0, [f"same {k} {va} on both records"], via_id=True)
        if a.ids.get("sec_owner_cik") and b.ids.get("sec_owner_cik"):
            return Evidence(0.0, ["different SEC owner CIKs"])

    pa, pb = _pname(a), _pname(b)
    reasons = []
    if pa.last == pb.last:
        last = 1.0
        reasons.append(f"same surname {pa.last}")
    else:
        r = SequenceMatcher(None, pa.last, pb.last).ratio()
        last = r if r >= 0.9 else 0.0
        reasons.append(f"surnames {pa.last} / {pb.last} similarity {r:.2f}")
    if last == 0.0:
        return Evidence(0.0, reasons)

    fa, fb = N.canonical_first(pa.first), N.canonical_first(pb.first)
    if pa.first == pb.first:
        first = 1.0
        reasons.append(f"same first name {pa.first}")
    elif fa == fb:
        first = 0.9
        reasons.append(f"first names {pa.first} / {pb.first} are a known nickname pair")
    elif pa.first[:1] == pb.first[:1] and min(len(pa.first), len(pb.first)) == 1:
        first = 0.8
        reasons.append(f"first initial matches ({pa.first} / {pb.first})")
    elif pa.first in pb.middles or pb.first in pa.middles:
        first = 0.75
        reasons.append(f"one record goes by the middle name ({pa.first} / {pb.first})")
    else:
        first = 0.0
        reasons.append(f"first names differ ({pa.first} / {pb.first})")

    s = 0.5 * last + 0.35 * first
    ma = {m[:1] for m in pa.middles}
    mb = {m[:1] for m in pb.middles}
    if ma and mb and not (ma & mb) and first < 0.75:
        s -= 0.2
        reasons.append(f"middle initials conflict ({sorted(ma)} / {sorted(mb)}): -0.20")
    ca, cb = org_cluster.get(a.org_rid), org_cluster.get(b.org_rid)
    if ca is not None and ca == cb:
        s += 0.15
        reasons.append("both listed under the same (resolved) organisation: +0.15")
    return Evidence(round(max(0.0, min(s, 1.0)), 4), reasons)


# ----------------------------------------------------------------- blocking
def org_block_keys(r: Record, use_ids: bool = True) -> set:
    keys = set()
    for n, _, _ in _org_names(r):
        keys.add("c:" + n.replace(" ", "")[:5])
        # every longer word's first four letters, so a typo in one word
        # does not hide the record from its twin
        keys |= {"w:" + w[:4] for w in n.split() if len(w) >= 4}
        keys.add("w:" + n.split()[0])
    keys |= {"a:" + a.key for _, a in r.addresses}
    if use_ids:
        keys |= {f"{k}:{v}" for k, v in r.ids.items() if v}
    return keys


def person_block_keys(r: Record, use_ids: bool = True) -> set:
    p = _pname(r)
    keys = {"l:" + p.last, "l4:" + p.last.replace(" ", "")[:4]} if p.last else set()
    if use_ids:
        keys |= {f"{k}:{v}" for k, v in r.ids.items() if v}
    return keys


def candidate_pairs(recs: list, keyfn) -> set:
    blocks = defaultdict(list)
    for r in recs:
        for k in keyfn(r):
            blocks[k].append(r.rid)
    pairs = set()
    for members in blocks.values():
        for x, y in combinations(sorted(set(members)), 2):
            pairs.add((x, y))
    return pairs


# --------------------------------------------------------------- clustering
@dataclass
class Merge:
    a: str
    b: str
    evidence: Evidence


@dataclass
class Rejection:
    a: str
    b: str
    evidence: Evidence
    blocker: tuple       # (x, y, score) cross pair that fell below the floor


def cluster(recs: list, pairs: set, scorer, threshold: float, floor: float):
    by_id = {r.rid: r for r in recs}
    cache: dict = {}

    def sc(x, y):
        k = (x, y) if x < y else (y, x)
        if k not in cache:
            cache[k] = scorer(by_id[k[0]], by_id[k[1]])
        return cache[k]

    scored = [(sc(x, y), x, y) for x, y in pairs]
    scored = [t for t in scored if t[0].score >= threshold]
    scored.sort(key=lambda t: (-t[0].score, not t[0].via_id, t[1], t[2]))

    parent = {r.rid: r.rid for r in recs}
    members = {r.rid: [r.rid] for r in recs}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    merges, rejections = [], []
    for ev, x, y in scored:
        rx, ry = find(x), find(y)
        if rx == ry:
            continue
        blocker = None
        for u in members[rx]:
            for v in members[ry]:
                # Only same-source pairs are checked. Inside one source a
                # different name means a different entity ("LEIDOS, INC." vs
                # "LEIDOS HOLDINGS, INC."), while across sources short common
                # names ("Leidos" on Wikidata) are normal and not a warning sign.
                if by_id[u].source != by_id[v].source:
                    continue
                s = sc(u, v)
                if s.score < floor and not s.via_id:
                    blocker = (u, v, s.score)
                    break
            if blocker:
                break
        if blocker:
            rejections.append(Rejection(x, y, ev, blocker))
            continue
        parent[ry] = rx
        members[rx].extend(members.pop(ry))
        merges.append(Merge(x, y, ev))

    clusters = {}
    for r in recs:
        clusters[r.rid] = find(r.rid)
    return clusters, merges, rejections, sc


# ------------------------------------------------------------------ driver
@dataclass
class Resolution:
    cluster_of: dict                 # rid -> cluster root rid
    merges: list
    rejections: list
    candidates: dict                 # kind -> set of candidate pairs from blocking
    records: dict                    # rid -> Record
    use_ids: bool
    _scorers: dict = field(default_factory=dict, repr=False)

    def needs_review(self, kind: str = "Organization") -> list:
        """Pairs the resolver declined to merge but could not rule out.

        Two kinds: a score between REVIEW_ABOVE and the merge threshold, or
        a merge refused by the same-source guard. A false merge silently
        corrupts every answer downstream, a missed one only leaves two rows
        apart, so the resolver abstains and asks rather than guessing.
        """
        out = []
        threshold = ORG_THRESHOLD if kind == "Organization" else PERSON_THRESHOLD
        fn = self._scorers.get(kind)
        for x, y in sorted(self.candidates.get(kind, ())):
            if self.cluster_of[x] == self.cluster_of[y]:
                continue
            ev = fn(x, y)
            if REVIEW_ABOVE < ev.score < threshold:
                out.append((x, y, ev.score, "score in the review band"))
        for rej in self.rejections:
            if self.records[rej.a].kind == kind and self.cluster_of[rej.a] != self.cluster_of[rej.b]:
                out.append((rej.a, rej.b, rej.evidence.score, "merge refused by the same-source guard"))
        return out

    def members(self) -> dict:
        out = defaultdict(list)
        for rid, root in self.cluster_of.items():
            out[root].append(rid)
        return out

    def why(self, a: str, b: str) -> Evidence:
        """Score breakdown for any two records of the same kind."""
        ra, rb = self.records[a], self.records[b]
        if ra.kind != rb.kind:
            return Evidence(0.0, [f"different kinds ({ra.kind} vs {rb.kind}); never compared"])
        fn = self._scorers.get(ra.kind)
        if fn is None:
            return Evidence(0.0, [f"{ra.kind} records are not fuzzy-matched"])
        return fn(a, b) if a < b else fn(b, a)


def resolve(recs: list, use_ids: bool = True) -> Resolution:
    orgs = [r for r in recs if r.kind == "Organization"]
    people = [r for r in recs if r.kind == "Person"]

    org_pairs = candidate_pairs(orgs, lambda r: org_block_keys(r, use_ids))
    org_clusters, org_merges, org_rej, org_sc = cluster(
        orgs, org_pairs, lambda a, b: score_orgs(a, b, use_ids), ORG_THRESHOLD, ORG_FLOOR)

    person_pairs = candidate_pairs(people, lambda r: person_block_keys(r, use_ids))
    p_clusters, p_merges, p_rej, p_sc = cluster(
        people, person_pairs, lambda a, b: score_people(a, b, org_clusters, use_ids),
        PERSON_THRESHOLD, PERSON_FLOOR)

    cluster_of = {r.rid: r.rid for r in recs}
    cluster_of.update(org_clusters)
    cluster_of.update(p_clusters)
    return Resolution(
        cluster_of=cluster_of,
        merges=org_merges + p_merges,
        rejections=org_rej + p_rej,
        candidates={"Organization": org_pairs, "Person": person_pairs},
        records={r.rid: r for r in recs},
        use_ids=use_ids,
        _scorers={"Organization": org_sc, "Person": p_sc},
    )
