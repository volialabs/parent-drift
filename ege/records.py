"""Load the raw CSVs into one flat list of source records.

A record is one row from one source, before any matching. Every record
keeps a pointer back to the file and row it came from, so anything built
on top of it can say where a fact was read.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

from . import normalize as N

DATA = Path(__file__).resolve().parent.parent / "data" / "raw"


@dataclass
class Record:
    rid: str                 # "sec:company:936468"
    kind: str                # Organization | Person | Contract | Filing | Agency
    source: str              # sec | usaspending | wikidata
    name: str                # name exactly as the source wrote it
    file: str                # raw file it came from
    row: int                 # 1-based data row in that file
    aliases: list = field(default_factory=list)
    ids: dict = field(default_factory=dict)        # {"cik": "936468"} etc.
    addresses: list = field(default_factory=list)  # [(label, Address)]
    city: str = ""                                 # when only a city is known
    attrs: dict = field(default_factory=dict)
    # person-only: the org record this person was listed under, and how
    org_rid: str = ""
    name_order: str = "first_last"

    @property
    def ref(self) -> str:
        return f"{self.file}#row{self.row}"


def _rows(name: str, data_dir: Path):
    with open(data_dir / name, newline="", encoding="utf-8") as f:
        for i, r in enumerate(csv.DictReader(f), start=1):
            yield i, r


def _split(text: str) -> list:
    return [x for x in (text or "").split("|") if x.strip()]


def _cik(x) -> str:
    return str(int(x)) if str(x).strip() else ""


def load_records(data_dir: Path = DATA) -> list:
    recs: list = []

    # --- SEC companies
    for i, r in _rows("sec_companies.csv", data_dir):
        addrs = []
        for label in ("business", "mailing"):
            a = N.address(r[f"{label}_street"], r[f"{label}_city"], r[f"{label}_state"], r[f"{label}_zip"])
            if a:
                addrs.append((label, a))
        recs.append(Record(
            rid=f"sec:company:{_cik(r['cik'])}", kind="Organization", source="sec",
            name=r["name"], file="sec_companies.csv", row=i,
            aliases=[n for n in _split(r["former_names"]) if n != r["name"]],
            ids={"cik": _cik(r["cik"])}, addresses=addrs,
            attrs={"ticker": r["ticker"]},
        ))

    # --- SEC Form 4 insiders: each row is a person and a filing
    for i, r in _rows("sec_insiders.csv", data_dir):
        a = N.address(r["street"], r["city"], r["state"], r["zip"])
        org_rid = f"sec:company:{_cik(r['issuer_cik'])}"
        recs.append(Record(
            rid=f"sec:insider:{r['row_id']}", kind="Person", source="sec",
            name=r["owner_name"], file="sec_insiders.csv", row=i,
            ids={"sec_owner_cik": _cik(r["owner_cik"])},
            addresses=[("reported", a)] if a else [],
            org_rid=org_rid, name_order="last_first",
            attrs={
                "title": r["officer_title"],
                "is_director": r["is_director"].lower() in ("1", "true"),
                "is_officer": r["is_officer"].lower() in ("1", "true"),
                "accession": r["accession"],
            },
        ))
        recs.append(Record(
            rid=f"sec:form4:{r['accession']}", kind="Filing", source="sec",
            name=f"Form 4 {r['accession']}", file="sec_insiders.csv", row=i,
            ids={"accession": r["accession"]}, org_rid=org_rid,
            attrs={"form": "4", "filing_date": r["filing_date"],
                   "url": f"https://www.sec.gov/Archives/edgar/data/{_cik(r['issuer_cik'])}/"
                          f"{r['accession'].replace('-', '')}/"},
        ))

    # --- USAspending recipients
    for i, r in _rows("usa_recipients.csv", data_dir):
        a = N.address(r["address_line1"], r["city"], r["state"], r["zip"])
        recs.append(Record(
            rid=f"usa:recipient:{r['recipient_id']}", kind="Organization", source="usaspending",
            name=r["name"], file="usa_recipients.csv", row=i,
            # Parent-level ("P") profiles list the names of their children as
            # alternate names, which would make every subsidiary look like the
            # parent. Only child-level alternates (mostly former names) are kept.
            aliases=[n for n in _split(r["alternate_names"]) if n != r["name"]]
            if r["level"] == "C" else [],
            ids={"uei": r["uei"]} if r["uei"] else {},
            addresses=[("registered", a)] if a else [],
            attrs={"level": r["level"], "parent_id": r["parent_id"],
                   "parent_name": r["parent_name"]},
        ))

    # --- USAspending awards (contracts) and the agencies that made them
    agencies: dict = {}
    for i, r in _rows("usa_awards.csv", data_dir):
        recs.append(Record(
            rid=f"usa:award:{r['award_key']}", kind="Contract", source="usaspending",
            name=r["award_id"], file="usa_awards.csv", row=i,
            ids={"award_key": r["award_key"]},
            attrs={"amount": float(r["amount"] or 0), "start_date": r["start_date"],
                   "description": r["description"], "recipient_id": r["recipient_id"],
                   "agency": r["agency"], "sub_agency": r["sub_agency"]},
        ))
        for name in (r["agency"], r["sub_agency"]):
            if name and name not in agencies:
                agencies[name] = Record(
                    rid=f"usa:agency:{N.org_name(name).replace(' ', '_').lower()}",
                    kind="Agency", source="usaspending", name=name,
                    file="usa_awards.csv", row=i,
                )
    recs.extend(agencies.values())

    # --- Wikidata: one row per (org, ceo, chair) combination; fold by QID
    seen_org: set = set()
    seen_person: set = set()
    for i, r in _rows("wikidata_orgs.csv", data_dir):
        org_rid = f"wd:org:{r['qid']}"
        if r["qid"] not in seen_org:
            seen_org.add(r["qid"])
            recs.append(Record(
                rid=org_rid, kind="Organization", source="wikidata",
                name=r["label"], file="wikidata_orgs.csv", row=i,
                aliases=[a for a in _split(r["aliases"]) if a != r["label"]],
                ids={"cik": _cik(r["cik"]), "wikidata": r["qid"]}, city=r["hq"],
                attrs={"parent_qid": r["parent_qid"], "parent_label": r["parent_label"]},
            ))
        for role in ("ceo", "chair"):
            qid = r[f"{role}_qid"]
            if not qid or (qid, r["qid"]) in seen_person:
                continue
            seen_person.add((qid, r["qid"]))
            recs.append(Record(
                rid=f"wd:person:{qid}:{r['qid']}", kind="Person", source="wikidata",
                name=r[f"{role}_label"], file="wikidata_orgs.csv", row=i,
                ids={"wikidata": qid}, org_rid=org_rid, name_order="first_last",
                attrs={"title": "Chief Executive Officer" if role == "ceo" else "Chair",
                       "role": role},
            ))
    return recs
