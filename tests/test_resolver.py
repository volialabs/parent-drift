from ege import normalize as N
from ege.records import Record, load_records
from ege.resolve import name_similarity, resolve, score_orgs, score_people


def org(rid, name, source="usaspending", aliases=(), ids=None, street="", zipcode=""):
    a = N.address(street, "", "", zipcode) if street else None
    return Record(rid=rid, kind="Organization", source=source, name=name, file="t", row=1,
                  aliases=list(aliases), ids=ids or {}, addresses=[("x", a)] if a else [])


def person(rid, name, order, org_rid="", ids=None, source="sec"):
    return Record(rid=rid, kind="Person", source=source, name=name, file="t", row=1,
                  ids=ids or {}, org_rid=org_rid, name_order=order)


# ---------------------------------------------------------------- normalise
def test_org_name_strips_legal_noise():
    assert N.org_name("The Boeing Company") == "BOEING"
    assert N.org_name("NORTHROP GRUMMAN CORP /DE/") == "NORTHROP GRUMMAN"
    assert N.org_name("L3HARRIS TECHNOLOGIES, INC.") == N.org_name("L3Harris Technologies")


def test_person_name_orders():
    sec = N.person_name("TAICLET JAMES D JR", "last_first")
    wd = N.person_name("James D. Taiclet", "first_last")
    assert (sec.first, sec.last, sec.suffix) == ("JAMES", "TAICLET", "JR")
    assert sec.key == wd.key
    assert N.person_name("DE LEON RUDY F", "last_first").last == "DE LEON"


def test_address_normalisation_ignores_suite_and_co():
    a = N.address("C/O GENERAL DYNAMICS CORPORATION 11011 SUNSET HILLS ROAD", "Reston", "VA", "20190")
    b = N.address("11011 SUNSET HILLS RD STE 100", "RESTON", "VA", "20190-1234")
    assert a.key == b.key == "11011 SUNSET HILLS RD|20190"
    assert N.address("2980, FAIRVIEW PARK DRIVE", zipcode="22042").street == "2980 FAIRVIEW PARK DR"


# ------------------------------------------------------------------ scoring
def test_identical_after_cleaning_scores_one():
    s, _ = name_similarity(N.org_name("LOCKHEED MARTIN CORP"), N.org_name("Lockheed Martin Corporation"))
    assert s == 1.0


def test_subsidiary_name_is_capped_below_threshold():
    ev = score_orgs(org("a", "LOCKHEED MARTIN CORP"), org("b", "LOCKHEED MARTIN SERVICES, LLC"))
    assert ev.score < 0.85
    assert any("subsidiary" in r for r in ev.reasons)


def test_typo_in_one_word_still_matches():
    ev = score_orgs(org("a", "GENERAL DYNAMICS CORP"), org("b", "GENREAL DYNAMICS CORP"))
    assert ev.score >= 0.85


def test_shared_identifier_wins_and_conflict_blocks():
    a = org("a", "Leidos", source="wikidata", ids={"cik": "1336920"})
    b = org("b", "Leidos Holdings, Inc.", source="sec", ids={"cik": "1336920"})
    c = org("c", "Leidos", source="sec", ids={"cik": "999"})
    assert score_orgs(a, b).score == 1.0 and score_orgs(a, b).via_id
    assert score_orgs(a, c).score == 0.0
    # with identifiers hidden the same pair is judged on the name only
    assert score_orgs(a, b, use_ids=False).score < 0.85


def test_alias_alone_does_not_merge():
    a = org("a", "Leidos", source="wikidata", aliases=["SAIC"])
    b = org("b", "SAIC", source="sec")
    assert score_orgs(a, b).score < 0.85


def test_person_middle_name_and_nickname_with_org_context():
    ctx = {"o1": "O", "o2": "O"}
    a = person("a", "Ortberg Robert Kelly", "last_first", org_rid="o1")
    b = person("b", "Kelly Ortberg", "first_last", org_rid="o2", source="wikidata")
    assert score_people(a, b, ctx).score >= 0.88
    c = person("c", "Karp Alexander C.", "last_first", org_rid="o1")
    d = person("d", "Alex Karp", "first_last", org_rid="o2", source="wikidata")
    assert score_people(c, d, ctx).score >= 0.88
    # same names, no shared organisation: not enough on its own
    assert score_people(c, d, {}).score < 0.88


# --------------------------------------------------------------- clustering
def test_same_source_guard_stops_bridge_merges():
    recs = [
        org("usa:inc", "LEIDOS, INC.", street="1750 PRESIDENTS ST", zipcode="20190"),
        org("usa:hold", "LEIDOS HOLDINGS, INC.", street="1750 PRESIDENTS ST", zipcode="20190"),
        org("wd:leidos", "Leidos", source="wikidata", ids={"cik": "1336920"}),
        org("sec:leidos", "Leidos Holdings, Inc.", source="sec", ids={"cik": "1336920"},
            street="1750 PRESIDENTS STREET", zipcode="20190"),
    ]
    res = resolve(recs, use_ids=True)
    c = res.cluster_of
    assert c["wd:leidos"] == c["sec:leidos"] == c["usa:hold"]
    assert c["usa:inc"] != c["usa:hold"]


def test_real_sample_key_clusters():
    recs = load_records()
    res = resolve(recs, use_ids=True)
    by_name = {}
    for r in recs:
        by_name.setdefault((r.source, r.name), r.rid)
    c = res.cluster_of
    assert c[by_name[("sec", "LOCKHEED MARTIN CORP")]] == c[by_name[("wikidata", "Lockheed Martin")]]
    assert c[by_name[("sec", "LOCKHEED MARTIN CORP")]] == c[by_name[("usaspending", "LOCKHEED MARTIN CORPORATION")]]
    assert c[by_name[("usaspending", "RAYTHEON COMPANY")]] != c[by_name[("usaspending", "RTX CORPORATION")]]
    assert c[by_name[("sec", "Ortberg Robert Kelly")]] == c[by_name[("wikidata", "Kelly Ortberg")]]
