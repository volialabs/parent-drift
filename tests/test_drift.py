import csv

import pytest

from ege import drift as D


@pytest.fixture(scope="module")
def world():
    return D.load()


def _reg(world, name):
    return next(r for r in world.registrations.values() if r.name == name)


def test_every_claim_points_at_a_real_source_row(world):
    rows = {}
    for c in world.claims:
        file, row = c.ref.split("#row")
        if file not in rows:
            with open(D.RAW / file, newline="", encoding="utf-8") as f:
                rows[file] = sum(1 for _ in csv.DictReader(f))
        assert 1 <= int(row) <= rows[file], c.ref
        assert c.subject in world.orgs and c.parent in world.orgs


def test_sikorsky_claims_disagree(world):
    sik = _reg(world, "SIKORSKY AIRCRAFT CORPORATION")
    by_kind = {}
    for c in world.claims_about(sik.org):
        by_kind.setdefault(c.kind, set()).add(world.orgs[c.parent].label)
    assert by_kind["primary"] == {"RTX Corp"}
    assert "LOCKHEED MARTIN CORP" in by_kind["ex21"]


def test_registrations_of_one_company_resolve_to_one_org(world):
    lm = {r.org for r in world.registrations.values() if r.name in ("LOCKHEED MARTIN CORP", "LOCKHEED MARTIN CORPORATION")}
    assert len(lm) == 1


def test_concentration_shares_add_up(world):
    rows = D.concentration(world, D.credited(world), top=10_000)
    assert abs(sum(r["share"] for r in rows) - 1.0) < 1e-3


def test_detector_finds_sikorsky_with_cited_rows(world):
    from ege import detect
    cases = detect.detect(world)
    sik = _reg(world, "SIKORSKY AIRCRAFT CORPORATION")
    case = next(c for c in cases if sik.rid in c.registrations)
    assert world.orgs[case.suggested_parent].label == "LOCKHEED MARTIN CORP"
    kinds = {next(c for c in world.claims if c.id == e).kind for e in case.evidence}
    assert {"primary", "ex21"} <= kinds
    assert case.confidence == "high"
