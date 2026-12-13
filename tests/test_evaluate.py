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
