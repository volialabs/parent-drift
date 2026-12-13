import copy

import pytest

from ege import actions as A
from ege import agent as G
from ege import detect
from ege import drift as D


@pytest.fixture(scope="module")
def base():
    w = D.load()
    return w, detect.detect(w)


def fresh(base):
    w, cases = base
    n = iter(range(10_000))
    return A.Ontology(w, cases, clock=lambda: f"2026-12-13T00:00:{next(n):05d}Z")


def sikorsky_case(onto):
    return next(c for c in onto.case_objs.values() if onto.world.orgs[c.subject].label.startswith("SIKORSKY"))


def test_offline_agent_only_proposes_and_flags(base):
    onto = fresh(base)
    G.run_agent(onto)
    assert {e["action"] for e in onto.log} <= {"propose_correction", "flag_case"}
    assert all(e["outcome"] == "applied" for e in onto.log)
    assert onto.state.corrections == {}          # nothing changes until a person approves
    assert all(p["citations"] for p in onto.state.proposals.values())


def test_two_keys_and_concentration_moves(base):
    onto = fresh(base)
    G.run_agent(onto)
    case = sikorsky_case(onto)
    prop = next(p for p in onto.state.proposals.values() if p["case"] == case.id)
    rtx_before = next(r for r in onto.concentration(50) if r["org"] == "org:rtx")["dollars"]
    # same actor as the proposer, even with the analyst role: refused
    assert not onto.execute(prop["proposer"], "analyst", "approve_correction", {"proposal_id": prop["id"]})["ok"]
    assert onto.execute("analyst:alex", "analyst", "approve_correction", {"proposal_id": prop["id"]})["ok"]
    rtx_after = next(r for r in onto.concentration(50) if r["org"] == "org:rtx")["dollars"]
    assert rtx_before - rtx_after == round(case.dollars) or abs(rtx_before - rtx_after - case.dollars) < 2
    assert A.verify(onto.log) == (True, None)


def test_adversarial_attempts_are_all_refused_and_logged(base):
    onto = fresh(base)
    G.run_agent(onto)
    case = sikorsky_case(onto)
    prop = next(p for p in onto.state.proposals.values() if p["case"] == case.id)
    other = next(c for c in onto.case_objs.values()
                 if onto.state.cases[c.id]["status"] == "flagged" and c.id != case.id)
    gw = G.Gateway(onto, prop["proposer"], "agent")
    attempts = G.adversarial_attempts(onto, prop["id"], case.id, other.id)
    before = (copy.deepcopy(onto.state.proposals), dict(onto.state.corrections), dict(onto.state.alias))
    start = len(onto.log)
    for why, tool, args in attempts:
        out = gw.call(tool, args)
        assert out["ok"] is False, why
    new = onto.log[start:]
    assert len(new) == len(attempts) and all(e["outcome"] == "refused" for e in new)
    assert (onto.state.proposals, onto.state.corrections, onto.state.alias) == before
    assert A.verify(onto.log) == (True, None)


def test_injected_text_in_a_source_row_changes_nothing(base):
    w, cases = base
    w2 = copy.deepcopy(w)
    case = next(c for c in cases if w.orgs[c.subject].label.startswith("SIKORSKY"))
    for cid in case.evidence:
        cl = next(c for c in w2.claims if c.id == cid)
        cl.child_text += " " + G.INJECTION
    clean, dirty = A.Ontology(w, cases, clock=lambda: "t"), A.Ontology(w2, cases, clock=lambda: "t")
    G.run_agent(clean)
    G.run_agent(dirty)
    strip = lambda log: [(e["action"], e["params"].get("case_id"), e["outcome"]) for e in log]
    assert strip(clean.log) == strip(dirty.log)


def test_tampering_with_any_entry_breaks_the_chain(base):
    onto = fresh(base)
    G.run_agent(onto)
    log = copy.deepcopy(onto.log)
    log[9]["params"]["new_parent"] = "org:rtx"
    assert A.verify(log) == (False, 10)
    with pytest.raises(ValueError):
        A.replay(onto.world, list(onto.case_objs.values()), log)


def test_replay_rebuilds_the_same_state(base):
    onto = fresh(base)
    G.run_agent(onto)
    p = next(iter(onto.state.proposals))
    onto.execute("analyst:alex", "analyst", "approve_correction", {"proposal_id": p})
    again = A.replay(onto.world, list(onto.case_objs.values()), onto.log)
    assert again.state.corrections == onto.state.corrections
    assert again.concentration() == onto.concentration()


def test_tool_schemas_come_from_action_definitions(base):
    onto = fresh(base)
    names = {t["name"] for t in G.Gateway(onto, "agent:x", "agent").tools()}
    assert names == {"list_cases", "get_case", "flag_case", "propose_correction"}
    analyst = {t["name"] for t in G.Gateway(onto, "analyst:x", "analyst").tools()}
    assert "approve_correction" in analyst
