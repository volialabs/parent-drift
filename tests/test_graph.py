import pytest

from ege import queries as Q
from ege.export import to_dict
from ege.ontology import LINK_TYPES, Entity, Graph, build
from ege.records import Record, load_records
from ege.resolve import resolve


@pytest.fixture(scope="module")
def real():
    recs = load_records()
    res = resolve(recs, use_ids=True)
    return recs, res, build(recs, res)


def _rec(rid="r1"):
    return Record(rid=rid, kind="Organization", source="test", name="x", file="t.csv", row=3)


def tiny():
    """A -- B -- C -- D, plus E hanging off an agency hub."""
    g = Graph()
    for eid, t in [("a", "Person"), ("b", "Organization"), ("c", "Address"),
                   ("d", "Organization"), ("e", "Organization"), ("gov", "Agency"),
                   ("k1", "Contract"), ("k2", "Contract")]:
        g.add_entity(Entity(eid, t, eid.upper()))
    g.add_link("a", "b", "OFFICER_OF", _rec(), "f")
    g.add_link("b", "c", "LOCATED_AT", _rec(), "f")
    g.add_link("d", "c", "LOCATED_AT", _rec(), "f")
    g.add_link("k1", "d", "AWARDED_TO", _rec(), "f")
    g.add_link("k1", "gov", "AWARDED_BY", _rec(), "f")
    g.add_link("k2", "e", "AWARDED_TO", _rec(), "f")
    g.add_link("k2", "gov", "AWARDED_BY", _rec(), "f")
    return g


# ----------------------------------------------------------------- ontology
def test_link_type_rules_are_enforced():
    g = tiny()
    with pytest.raises(ValueError):
        g.add_link("c", "b", "OFFICER_OF", _rec(), "f")   # Address cannot be an officer


def test_duplicate_assertions_share_one_link_with_two_provenance_rows():
    g = tiny()
    g.add_link("a", "b", "OFFICER_OF", _rec("r2"), "f")
    link = g.links[("a", "b", "OFFICER_OF")]
    assert [p["record"] for p in link.provenance] == ["r1", "r2"]
    assert link.provenance[0]["ref"] == "t.csv#row3"


def test_every_real_link_has_provenance_and_valid_types(real):
    _, _, g = real
    assert g.links
    for link in g.links.values():
        assert link.provenance, link.key
        assert (g.entities[link.src].type, g.entities[link.dst].type) == LINK_TYPES[link.type]


def test_every_record_lands_in_exactly_one_entity(real):
    recs, _, g = real
    seen = [rid for e in g.entities.values() for rid in e.records
            if not e.type == "Address"]
    non_addr = [r.rid for r in recs]
    assert sorted(seen) == sorted(non_addr)


def test_merged_entities_keep_their_merge_reasons(real):
    _, _, g = real
    lm = g.find("Lockheed Martin")
    assert lm.type == "Organization"
    assert {"sec", "usaspending", "wikidata"} <= set(lm.props["sources"])
    assert lm.props["merges"] and all(m["reasons"] for m in lm.props["merges"])


# ------------------------------------------------------------------ queries
def test_shortest_path_skips_agencies_by_default():
    g = tiny()
    path = Q.shortest_path(g, "a", "d")
    assert [eid for eid, _ in path] == ["a", "b", "c", "d"]
    assert Q.shortest_path(g, "a", "e") is None
    via = Q.shortest_path(g, "a", "e", skip_types=())
    assert [eid for eid, _ in via] == ["a", "b", "c", "d", "k1", "gov", "k2", "e"]


def test_within_hops():
    g = tiny()
    assert Q.within(g, "a", 2) == {1: ["b"], 2: ["c"]}
    assert Q.within(g, "a", 3, only_types={"Organization"}) == {1: ["b"], 3: ["d"]}


def test_communities_split_at_the_agency_hub():
    g = tiny()
    groups = Q.communities(g)
    flat = sorted(x for grp in groups for x in grp)
    assert "gov" not in flat
    as_sets = [set(x) for x in groups]
    assert {"k2", "e"} in as_sets


def test_real_path_uses_sourced_links(real):
    _, _, g = real
    s = g.find("SIKORSKY AIRCRAFT CORPORATION")
    t = g.find("RTX")
    path = Q.shortest_path(g, s.id, t.id)
    assert path is not None and len(path) == 2
    assert path[1][1].type == "SUBSIDIARY_OF"
    assert path[1][1].provenance[0]["source"] == "usaspending"


def test_explain_mentions_refused_merge(real):
    _, res, g = real
    text = Q.explain_entity(g, res, g.find("LEIDOS, INC.").id)
    assert "refused" in text and "LEIDOS HOLDINGS" in text


def test_export_is_consistent(real):
    _, res, g = real
    data = to_dict(g, res)
    ids = {n["id"] for n in data["nodes"]}
    assert all(e["source"] in ids and e["target"] in ids for e in data["edges"])
    assert len(data["nodes"]) == len(g.entities)
