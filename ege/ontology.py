"""The ontology: typed entities, typed links, and where each one came from.

Entity types
    Organization  a company or other non-government body
    Agency        a government buyer (a kind of organisation, kept separate
                  because it connects to almost everything)
    Person        an officer, director, CEO or chair
    Address       a normalised street address
    Contract      one federal contract award
    Filing        one SEC Form 4 filing

Link types (always source -> target as written)
    LOCATED_AT     Organization -> Address
    USES_ADDRESS   Person -> Address        (address given on a Form 4)
    SUBSIDIARY_OF  Organization -> Organization
    OFFICER_OF     Person -> Organization
    DIRECTOR_OF    Person -> Organization
    CEO_OF         Person -> Organization
    CHAIR_OF       Person -> Organization
    FILED          Person -> Filing
    FILED_ABOUT    Filing -> Organization
    AWARDED_TO     Contract -> Organization
    AWARDED_BY     Contract -> Agency
    PART_OF        Agency -> Agency

Every link carries a provenance list: one entry per source row that
asserted it. If two rows say the same thing the link is stored once with
two provenance entries.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from . import normalize as N
from .records import Record
from .resolve import Resolution

ENTITY_TYPES = ("Organization", "Agency", "Person", "Address", "Contract", "Filing")
LINK_TYPES = {
    "LOCATED_AT": ("Organization", "Address"),
    "USES_ADDRESS": ("Person", "Address"),
    "SUBSIDIARY_OF": ("Organization", "Organization"),
    "OFFICER_OF": ("Person", "Organization"),
    "DIRECTOR_OF": ("Person", "Organization"),
    "CEO_OF": ("Person", "Organization"),
    "CHAIR_OF": ("Person", "Organization"),
    "FILED": ("Person", "Filing"),
    "FILED_ABOUT": ("Filing", "Organization"),
    "AWARDED_TO": ("Contract", "Organization"),
    "AWARDED_BY": ("Contract", "Agency"),
    "PART_OF": ("Agency", "Agency"),
}


@dataclass
class Entity:
    id: str
    type: str
    label: str
    props: dict = field(default_factory=dict)
    records: list = field(default_factory=list)     # source record ids merged here


@dataclass
class Link:
    src: str
    dst: str
    type: str
    props: dict = field(default_factory=dict)
    provenance: list = field(default_factory=list)

    @property
    def key(self) -> tuple:
        return (self.src, self.dst, self.type)


class Graph:
    def __init__(self):
        self.entities: dict = {}
        self.links: dict = {}                     # key -> Link
        self.adj: dict = defaultdict(list)        # entity id -> [Link]
        self.record_entity: dict = {}             # record id -> entity id

    # ---- building
    def add_entity(self, e: Entity) -> Entity:
        if e.type not in ENTITY_TYPES:
            raise ValueError(f"unknown entity type {e.type}")
        self.entities[e.id] = e
        for rid in e.records:
            self.record_entity[rid] = e.id
        return e

    def add_link(self, src: str, dst: str, type_: str, rec: Record, field_: str, **props) -> Link | None:
        if src == dst:
            return None
        want = LINK_TYPES[type_]
        st, dt = self.entities[src].type, self.entities[dst].type
        if (st, dt) != want:
            raise ValueError(f"{type_} must link {want[0]} -> {want[1]}, got {st} -> {dt}")
        prov = {"source": rec.source, "record": rec.rid, "ref": rec.ref, "field": field_}
        key = (src, dst, type_)
        link = self.links.get(key)
        if link is None:
            link = Link(src, dst, type_, dict(props), [prov])
            self.links[key] = link
            self.adj[src].append(link)
            self.adj[dst].append(link)
        else:
            if prov not in link.provenance:
                link.provenance.append(prov)
            for k, v in props.items():
                link.props.setdefault(k, v)
        return link

    # ---- reading
    def neighbors(self, eid: str):
        for link in self.adj.get(eid, []):
            yield (link.dst if link.src == eid else link.src), link

    def degree(self, eid: str) -> int:
        return len(self.adj.get(eid, []))

    def find(self, query: str) -> Entity | None:
        """Look an entity up by id, exact name, or the closest name."""
        if query in self.entities:
            return self.entities[query]
        q = query.strip().upper()
        qn = N.org_name(query)
        exact, cleaned, partial = [], [], []
        for e in self.entities.values():
            names = {e.label.upper()} | {n.upper() for n in e.props.get("names", [])}
            if q in names:
                exact.append(e)
            elif qn and qn in {N.org_name(n) for n in names}:
                cleaned.append(e)
            elif any(q in n for n in names):
                partial.append(e)
        rank = {"Organization": 0, "Person": 1, "Agency": 2, "Address": 3, "Filing": 4, "Contract": 5}
        for pool in (exact, cleaned, partial):
            if pool:
                return sorted(pool, key=lambda e: (rank[e.type], len(e.label), -self.degree(e.id)))[0]
        return None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "x"


def _org_label(recs: list) -> str:
    wd = [r.name for r in recs if r.source == "wikidata"]
    if wd:
        return wd[0]
    sec = [r.name for r in recs if r.source == "sec"]
    if sec:
        return re.sub(r"\s*/[A-Z]{2}/\s*$", "", sec[0]).strip()
    counts = Counter(r.name for r in recs)
    return sorted(counts, key=lambda n: (-counts[n], -len(n), n))[0]


def _person_label(recs: list) -> str:
    wd = [r.name for r in recs if r.source == "wikidata"]
    if wd:
        return wd[0]
    p = N.person_name(recs[0].name, recs[0].name_order)
    return p.display() + (f" {p.suffix.title()}" if p.suffix else "")


def build(records: list, res: Resolution) -> Graph:
    g = Graph()
    by_id = {r.rid: r for r in records}
    used_ids: set = set()

    def unique(eid: str) -> str:
        base, n = eid, 2
        while eid in used_ids:
            eid = f"{base}-{n}"
            n += 1
        used_ids.add(eid)
        return eid

    # ---- 1. resolved organisations and people
    groups = defaultdict(list)
    for r in records:
        if r.kind in ("Organization", "Person"):
            groups[res.cluster_of[r.rid]].append(r)
    merges_by_root = defaultdict(list)
    for m in res.merges:
        merges_by_root[res.cluster_of[m.a]].append(m)
    refused_by_root = defaultdict(list)
    for x in res.rejections:
        u, v, low = x.blocker
        note = {"a": x.a, "b": x.b, "score": x.evidence.score,
                "blocker": [by_id[u].name, by_id[v].name, low]}
        for root in {res.cluster_of[x.a], res.cluster_of[x.b]}:
            seen = {(n["a_name"], n["b_name"]) for n in refused_by_root[root]}
            key = (by_id[x.a].name, by_id[x.b].name)
            if key not in seen:
                refused_by_root[root].append({**note, "a_name": key[0], "b_name": key[1]})

    for root, recs in sorted(groups.items(), key=lambda kv: kv[0]):
        recs.sort(key=lambda r: r.rid)
        kind = recs[0].kind
        if kind == "Organization":
            label = _org_label(recs)
            eid = unique("org:" + _slug(N.org_name(label) or label))
        else:
            label = _person_label(recs)
            eid = unique("person:" + _slug(label))
        ids = defaultdict(set)
        for r in recs:
            for k, v in r.ids.items():
                if v:
                    ids[k].add(v)
        props = {
            "names": sorted({r.name for r in recs}),
            "sources": sorted({r.source for r in recs}),
            "ids": {k: sorted(v) for k, v in sorted(ids.items())},
            "merges": [
                {"a": m.a, "b": m.b, "score": m.evidence.score, "reasons": m.evidence.reasons}
                for m in merges_by_root.get(root, [])
            ],
            "refused": refused_by_root.get(root, []),
        }
        if kind == "Organization":
            tick = sorted({r.attrs.get("ticker") for r in recs if r.attrs.get("ticker")})
            if tick:
                props["ticker"] = tick[0]
            hq = [r.city for r in recs if r.city]
            if hq:
                props["hq"] = hq[0]
        else:
            titles = sorted({r.attrs.get("title") for r in recs if r.attrs.get("title")})
            if titles:
                props["titles"] = titles
        g.add_entity(Entity(eid, kind, label, props, [r.rid for r in recs]))

    # ---- 2. addresses: same normalised key = same place
    addr_entities: dict = {}

    def address_entity(a: N.Address, rec: Record) -> str:
        if a.key not in addr_entities:
            eid = unique("addr:" + _slug(a.key))
            addr_entities[a.key] = eid
            g.add_entity(Entity(eid, "Address", a.display(),
                                {"key": a.key, "city": a.city, "state": a.state, "zip5": a.zip5}, []))
        e = g.entities[addr_entities[a.key]]
        e.records.append(rec.rid)
        return e.id

    # ---- 3. agencies, contracts, filings (no fuzzy matching needed)
    for r in records:
        if r.kind == "Agency":
            g.add_entity(Entity(unique("agency:" + _slug(r.name)), "Agency", r.name,
                                {"names": [r.name], "sources": [r.source]}, [r.rid]))
        elif r.kind == "Contract":
            g.add_entity(Entity(unique("contract:" + _slug(r.name)), "Contract", r.name,
                                {"amount": r.attrs["amount"], "start_date": r.attrs["start_date"],
                                 "description": r.attrs["description"], "sources": [r.source]},
                                [r.rid]))
        elif r.kind == "Filing":
            g.add_entity(Entity(unique("filing:" + _slug(r.ids["accession"])), "Filing", r.name,
                                {**r.attrs, "sources": [r.source]}, [r.rid]))
    agency_by_name = {e.label: e.id for e in g.entities.values() if e.type == "Agency"}

    # ---- 4. links, each with the row that produced it
    ent = g.record_entity
    for r in records:
        me = ent.get(r.rid)
        if r.kind == "Organization":
            for role, a in r.addresses:
                aid = address_entity(a, r)
                g.add_link(me, aid, "LOCATED_AT", r, f"{role} address", role=role)
            pid = r.attrs.get("parent_id")
            if pid:
                parent = ent.get(f"usa:recipient:{pid}")
                if parent and parent != me:
                    g.add_link(me, parent, "SUBSIDIARY_OF", r, "parent_id",
                               parent_name_in_source=r.attrs.get("parent_name"))
            pq = r.attrs.get("parent_qid")
            if pq and ent.get(f"wd:org:{pq}"):
                g.add_link(me, ent[f"wd:org:{pq}"], "SUBSIDIARY_OF", r, "P749 parent organization")
        elif r.kind == "Person":
            org = ent.get(r.org_rid)
            if r.source == "sec":
                filing = ent[f"sec:form4:{r.attrs['accession']}"]
                if r.attrs.get("is_officer"):
                    g.add_link(me, org, "OFFICER_OF", r, "isOfficer", title=r.attrs.get("title", ""))
                if r.attrs.get("is_director"):
                    g.add_link(me, org, "DIRECTOR_OF", r, "isDirector")
                if not (r.attrs.get("is_officer") or r.attrs.get("is_director")):
                    g.add_link(me, org, "OFFICER_OF", r, "reportingOwner (other)",
                               title=r.attrs.get("title", "") or "reporting owner")
                g.add_link(me, filing, "FILED", r, "reportingOwner")
                g.add_link(filing, org, "FILED_ABOUT", by_id[f"sec:form4:{r.attrs['accession']}"], "issuer")
                for role, a in r.addresses:
                    g.add_link(me, address_entity(a, r), "USES_ADDRESS", r, "reportingOwnerAddress")
            else:
                rel = "CEO_OF" if r.attrs.get("role") == "ceo" else "CHAIR_OF"
                g.add_link(me, org, rel, r, "P169 chief executive officer" if rel == "CEO_OF" else "P488 chairperson")
        elif r.kind == "Contract":
            rec_ent = ent.get(f"usa:recipient:{r.attrs['recipient_id']}")
            if rec_ent:
                g.add_link(me, rec_ent, "AWARDED_TO", r, "recipient_id")
            sub, top = r.attrs.get("sub_agency"), r.attrs.get("agency")
            buyer = agency_by_name.get(sub) or agency_by_name.get(top)
            if buyer:
                g.add_link(me, buyer, "AWARDED_BY", r, "awarding_sub_agency" if sub else "awarding_agency")
            if sub and top and sub != top:
                g.add_link(agency_by_name[sub], agency_by_name[top], "PART_OF", r, "awarding_agency")
    return g
