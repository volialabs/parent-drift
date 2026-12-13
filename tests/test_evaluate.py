from ege import evaluate as E
from ege.records import load_records


def test_every_org_and_person_record_has_a_gold_label():
    gold = E.load_gold()
    for r in load_records():
        if r.kind in ("Organization", "Person"):
            assert E.gold_label(r, gold), r.rid


def test_scores_are_sane_and_ids_help():
    out = E.run(use_noise=False)
    names, ids = out["names_only"]["Organization"], out["ids"]["Organization"]
    for m in (names, ids):
        assert 0.0 <= m["precision"] <= 1.0 and 0.0 <= m["recall"] <= 1.0
        assert m["candidate_pairs"] < m["all_pairs"]   # blocking actually prunes
    assert ids["f1"] >= names["f1"]


def test_damage_changes_the_name_deterministically():
    import random
    a = E.damage("GENERAL DYNAMICS CORP", random.Random(1))
    b = E.damage("GENERAL DYNAMICS CORP", random.Random(1))
    assert a == b and a != "GENERAL DYNAMICS CORP"


def test_heldout_is_scored_separately_and_against_a_baseline():
    out = E.heldout()
    assert out["resolver"]["records"] == out["baseline"]["records"] > 100
    assert 0.9 <= out["resolver"]["precision"] <= 1.0


def test_resolver_abstains_on_refused_merges():
    from ege.resolve import resolve
    recs = load_records()
    res = resolve(recs, use_ids=False)
    review = res.needs_review("Organization")
    assert any("same-source guard" in why for *_, why in review)
    assert all(res.cluster_of[x] != res.cluster_of[y] for x, y, _, _ in review)
