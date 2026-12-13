"""The parent-drift world: who got the money, who USAspending says owns
them, and what other sources claim.

Objects
    Organization   resolved from recipient names, parent names and the
                   parents named by reference sources (one entity per
                   legal entity, many registrations)
    Registration   one USAspending recipient (one UEI) with FY2025 dollars
    Award          one contract award, AWARDED_TO a registration's org
    ParentClaim    "source S says P is the parent of X", as of a date, with
                   the file and row it came from. Claims are objects, not
                   edges, because two sources disagreeing is the point.

Links
    CLAIMS_PARENT  ParentClaim -> parent Organization (claim.subject is the child)
    AWARDED_TO     Award -> Organization
    EVIDENCE_FOR   ParentClaim -> MismatchCase   (added by detect.py)

Nothing here is ever modified after loading. Analyst decisions live in the
action log (actions.py) and are replayed on top of this.
"""
from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import normalize as N
from .records import Record
from .resolve import ORG_THRESHOLD, resolve, score_orgs

RAW = Path(__file__).resolve().parent.parent / "data" / "drift" / "raw"
FY = "FY2025"
FY_START, FY_END = "2024-10-01", "2025-09-30"
FETCHED = "2026-12-13"

REFERENCE_KINDS = ("ex21", "wikidata", "gleif")
SOURCE_LABEL = {
    "primary": "USAspending recipient profile (parent)",
    "self": "USAspending recipient profile (lists itself as parent)",
    "history": "USAspending recipient profile (other parents on record)",
    "ex21": "SEC 10-K Exhibit 21 (subsidiary list)",
    "wikidata": "Wikidata P749 parent organization",
    "gleif": "GLEIF parent relationship",
}


@dataclass
class Registration:
    rid: str
    name: str
    uei: str
    rank: int
    obligations: float
    row: int
    parent_name: str
    parent_uei: str
    others: list
    city: str = ""
    state: str = ""
    org: str = ""

    @property
    def url(self) -> str:
        return f"https://www.usaspending.gov/recipient/{self.rid}/latest"


@dataclass
class Claim:
    id: str
    subject: str
    parent: str
    kind: str
    as_of: str
    ref: str
    url: str
    child_text: str
    parent_text: str
    registration: str = ""
    valid_from: str = ""

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("id", "subject", "parent", "kind", "as_of", "valid_from",
                                              "ref", "url", "child_text", "parent_text", "registration")}


@dataclass
class Org:
    id: str
    label: str
    names: list = field(default_factory=list)
    ids: dict = field(default_factory=dict)
    records: list = field(default_factory=list)


@dataclass
class World:
    orgs: dict
    registrations: dict
    claims: list
    awards: list
    record_org: dict
    resolution: object = None

    def claims_about(self, org: str) -> list:
        return [c for c in self.claims if c.subject == org]

    def regs_of(self, org: str) -> list:
        return sorted((r for r in self.registrations.values() if r.org == org), key=lambda r: r.rank)

    def base_parent(self, reg: Registration) -> str:
        """The parent USAspending credits this registration's dollars to."""
        for c in self.claims:
            if c.registration == reg.rid and c.kind in ("primary", "self"):
                return c.parent
        return reg.org

    def total(self) -> float:
        return sum(r.obligations for r in self.registrations.values())


def _rows(name: str, raw: Path):
    path = raw / name
    if not path.exists():
        return
    with open(path, newline="", encoding="utf-8") as f:
        for i, r in enumerate(csv.DictReader(f), start=1):
            yield i, r


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48] or "x"


def _split_others(text: str) -> list:
    out = []
    for x in (text or "").split("|"):
        if "=" in x:
            n, u = x.rsplit("=", 1)
            if n.strip():
                out.append((n.strip(), u.strip()))
    return out


def _ref_index(rows: list) -> dict:
    idx = defaultdict(list)
    for row in rows:
        key = N.org_name(row["child"])
        if key:
            idx[key.replace(" ", "")[:5]].append((key, row))
    return idx


def _match_refs(regs: list, rows: list) -> list:
    """Reference rows whose child is one of our registrations.

    Exact cleaned-name equality, or the resolver's names-only score at the
    merge threshold. Aliases are not used: Wikidata lists "Vought-Sikorsky"
    as an alias of Vought, which would otherwise claim Sikorsky for Triumph.
    """
    idx = _ref_index(rows)
    out = []
    for reg in regs:
        mine = N.org_name(reg.name)
        if not mine:
            continue
        probe = Record(rid="probe", kind="Organization", source="usaspending", name=reg.name, file="", row=0)
        for key, row in idx.get(mine.replace(" ", "")[:5], []):
            if key == mine:
                out.append((reg, row, 1.0))
                continue
            other = Record(rid="ref", kind="Organization", source="ref", name=row["child"], file="", row=0)
            s = score_orgs(probe, other, use_ids=False).score
            if s >= ORG_THRESHOLD:
                out.append((reg, row, s))
    return out


def load(raw: Path = RAW, extra_profiles: list | None = None) -> World:
    top = {r["recipient_id"]: r for _, r in _rows("usa_top_recipients.csv", raw)}
    regs: dict = {}
    for i, p in _rows("usa_profiles.csv", raw):
        t = top.get(p["recipient_id"])
        if not t or not p.get("name"):
            continue
        regs[p["recipient_id"]] = Registration(
            rid=p["recipient_id"], name=p["name"], uei=p["uei"], rank=int(t["rank"]),
            obligations=float(t["obligations"] or 0), row=i, parent_name=p["parent_name"],
            parent_uei=p["parent_uei"], others=_split_others(p["other_parents"]),
            city=p.get("city", ""), state=p.get("state", ""))
    for p in extra_profiles or []:
        regs[p.rid] = p

    # reference rows, normalised to {child, parent, cik/lei, ...}
    refs = []
    for i, r in _rows("sec_ex21.csv", raw):
        refs.append({"kind": "ex21", "child": r["subsidiary"], "parent": r["parent_name"],
                     "pid": {"cik": str(int(r["parent_cik"]))}, "as_of": r["filed"], "valid_from": "",
                     "ref": f"sec_ex21.csv#row{i}", "url": r["url"]})
    for i, r in _rows("wikidata_parents.csv", raw):
        refs.append({"kind": "wikidata", "child": r["sub_label"], "parent": r["parent_label"],
                     "pid": {"cik": str(int(r["parent_cik"])) if r["parent_cik"] else ""},
                     "as_of": FETCHED, "valid_from": r["start"], "ref": f"wikidata_parents.csv#row{i}",
                     "url": f"https://www.wikidata.org/wiki/{r['sub_qid']}"})
    for i, r in _rows("gleif_parents.csv", raw):
        if r.get("kind") != "ultimate-parent":
            continue
        refs.append({"kind": "gleif", "child": r["child_name"], "parent": r["parent_legal_name"],
                     "pid": {"lei": r["parent_lei"]}, "as_of": FETCHED, "valid_from": "",
                     "ref": f"gleif_parents.csv#row{i}",
                     "url": f"https://search.gleif.org/#/record/{r['child_lei']}"})
    matched = _match_refs(list(regs.values()), refs)

    # ---- resolve every organisation name we will talk about
    recs: dict = {}

    def add(rid, name, source, ids, file, row):
        if rid not in recs:
            recs[rid] = Record(rid=rid, kind="Organization", source=source, name=name, file=file, row=row,
                               ids={k: v for k, v in ids.items() if v})
        return rid

    for reg in regs.values():
        add(f"usa:reg:{reg.rid}", reg.name, "usaspending", {"uei": reg.uei}, "usa_profiles.csv", reg.row)
    for reg in regs.values():
        if reg.parent_name:
            add(f"usa:uei:{reg.parent_uei or _slug(reg.parent_name)}", reg.parent_name, "usaspending",
                {"uei": reg.parent_uei}, "usa_profiles.csv", reg.row)
        for n, u in reg.others:
            add(f"usa:uei:{u or _slug(n)}", n, "usaspending", {"uei": u}, "usa_profiles.csv", reg.row)
    for _, row, _ in matched:
        key = next(iter(row["pid"].values())) or _slug(row["parent"])
        add(f"{row['kind']}:parent:{key}", row["parent"], {"ex21": "sec", "wikidata": "wikidata",
            "gleif": "gleif"}[row["kind"]], row["pid"], row["ref"].split("#")[0], int(row["ref"].split("row")[1]))
    records = list(recs.values())
    res = resolve(records, use_ids=True)

    clusters = defaultdict(list)
    for r in records:
        clusters[res.cluster_of[r.rid]].append(r)
    orgs, record_org, used = {}, {}, set()
    for root, members in sorted(clusters.items()):
        members.sort(key=lambda r: r.rid)
        sec = [r.name for r in members if r.source == "sec"]
        usa = Counter(r.name for r in members if r.source == "usaspending")
        label = sec[0] if sec else (usa.most_common(1)[0][0] if usa else members[0].name)
        label = re.sub(r"\s*/[A-Z]{2}/\s*$", "", label).strip()
        oid = "org:" + _slug(N.org_name(label) or label)
        while oid in used:
            oid += "-2"
        used.add(oid)
        ids = defaultdict(set)
        for r in members:
            for k, v in r.ids.items():
                ids[k].add(v)
        orgs[oid] = Org(oid, label, sorted({r.name for r in members}),
                        {k: sorted(v) for k, v in sorted(ids.items())}, [r.rid for r in members])
        for r in members:
            record_org[r.rid] = oid
    for reg in regs.values():
        reg.org = record_org[f"usa:reg:{reg.rid}"]

    # ---- parent claims
    claims: list = []

    def claim(**kw):
        kw["id"] = f"C-{len(claims) + 1:04d}"
        claims.append(Claim(**kw))

    for reg in sorted(regs.values(), key=lambda r: r.rank):
        if reg.parent_name:
            pid = record_org[f"usa:uei:{reg.parent_uei or _slug(reg.parent_name)}"]
            kind = "self" if (pid == reg.org or reg.parent_uei == reg.uei) else "primary"
            claim(subject=reg.org, parent=reg.org if kind == "self" else pid, kind=kind, as_of=FETCHED,
                  ref=f"usa_profiles.csv#row{reg.row}", url=reg.url, child_text=reg.name,
                  parent_text=reg.parent_name, registration=reg.rid)
        else:
            claim(subject=reg.org, parent=reg.org, kind="self", as_of=FETCHED, ref=f"usa_profiles.csv#row{reg.row}",
                  url=reg.url, child_text=reg.name, parent_text="(no parent listed)", registration=reg.rid)
        for n, u in reg.others:
            pid = record_org[f"usa:uei:{u or _slug(n)}"]
            if pid != reg.org:
                claim(subject=reg.org, parent=pid, kind="history", as_of="", ref=f"usa_profiles.csv#row{reg.row}",
                      url=reg.url, child_text=reg.name, parent_text=n, registration=reg.rid)
    seen = set()
    for reg, row, _ in sorted(matched, key=lambda t: (t[0].rank, t[1]["ref"])):
        key = next(iter(row["pid"].values())) or _slug(row["parent"])
        pid = record_org[f"{row['kind']}:parent:{key}"]
        if pid == reg.org or (reg.org, pid, row["ref"]) in seen:
            continue
        seen.add((reg.org, pid, row["ref"]))
        claim(subject=reg.org, parent=pid, kind=row["kind"], as_of=row["as_of"], valid_from=row["valid_from"],
              ref=row["ref"], url=row["url"], child_text=row["child"], parent_text=row["parent"])

    awards = []
    for i, a in _rows("usa_awards.csv", raw):
        reg = regs.get(a["recipient_id"])
        if reg:
            awards.append({"key": a["award_key"], "award_id": a["award_id"], "org": reg.org, "registration": reg.rid,
                           "amount": float(a["amount"] or 0), "agency": a["agency"], "sub_agency": a["sub_agency"],
                           "start": a["start_date"], "description": a["description"],
                           "ref": f"usa_awards.csv#row{i}",
                           "url": f"https://www.usaspending.gov/award/{a['award_key']}"})
    return World(orgs, regs, claims, awards, record_org, res)


def credited(world: World, corrections: dict | None = None, alias: dict | None = None) -> dict:
    """{registration id: org its dollars roll up to}, after approved
    corrections ({subject org: (new parent, effective_from)}) that were in
    effect during the fiscal year, and after merges (alias)."""
    corrections, alias = corrections or {}, alias or {}

    def canon(o):
        while o in alias:
            o = alias[o]
        return o

    out = {}
    for reg in world.registrations.values():
        parent = world.base_parent(reg)
        fix = corrections.get(reg.org) or corrections.get(canon(reg.org))
        if fix and (fix[1] or FY_START) <= FY_END:
            parent = fix[0]
        out[reg.rid] = canon(parent)
    return out


def concentration(world: World, credit: dict, top: int = 12) -> list:
    sums = defaultdict(float)
    for rid, org in credit.items():
        sums[org] += world.registrations[rid].obligations
    total = sum(sums.values()) or 1.0
    ranked = sorted(sums.items(), key=lambda kv: (-kv[1], kv[0]))
    return [{"org": o, "label": world.orgs[o].label if o in world.orgs else o,
             "dollars": round(v), "share": round(v / total, 5)} for o, v in ranked[:top]]
