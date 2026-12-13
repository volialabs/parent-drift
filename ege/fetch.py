"""Download a small sample of public records from three sources.

Sources (no API keys needed):
  * SEC EDGAR    - company submissions + recent Form 4 insider filings
  * USAspending  - top federal contract awards and recipient profiles
  * Wikidata     - company facts via the public SPARQL endpoint

Everything is written as plain CSV under data/raw/. The sample is kept small
on purpose (a dozen companies, a few hundred rows) so it can live in git.

Run:  python3 -m ege.fetch
"""
from __future__ import annotations

import csv
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

RAW = Path(__file__).resolve().parent.parent / "data" / "raw"

# SEC asks automated clients to identify themselves. Set EGE_USER_AGENT to
# something with your own contact address before running this.
USER_AGENT = os.environ.get(
    "EGE_USER_AGENT", "entity-graph-explorer/0.1 (sample fetch; set EGE_USER_AGENT)"
)

# A dozen large US federal contractors. CIK = SEC Central Index Key.
COMPANIES = [
    # (ticker, cik, USAspending search text)
    ("LMT", 936468, "lockheed martin"),
    ("BA", 12927, "boeing"),
    ("GD", 40533, "general dynamics"),
    ("RTX", 101829, "raytheon"),
    ("NOC", 1133421, "northrop grumman"),
    ("LHX", 202058, "l3harris"),
    ("LDOS", 1336920, "leidos"),
    ("BAH", 1443646, "booz allen"),
    ("CACI", 16058, "caci"),
    ("SAIC", 1571123, "science applications"),
    ("PLTR", 1321655, "palantir"),
    ("HII", 1501585, "huntington ingalls"),
]

INSIDERS_PER_COMPANY = 8
AWARDS_PER_COMPANY = 15


def _get(url: str, data: bytes | None = None, headers: dict | None = None) -> bytes:
    h = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read()
        except Exception as exc:  # network hiccup: back off and retry
            if attempt == 2:
                raise
            print(f"  retry {url[:80]} ({exc})", file=sys.stderr)
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def _write(name: str, rows: list[dict]) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / name
    fields: list[str] = []
    for r in rows:
        for k in r:
            if k not in fields:
                fields.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {path.relative_to(RAW.parent.parent)} ({len(rows)} rows)")


# ---------------------------------------------------------------- SEC EDGAR
def fetch_sec() -> None:
    companies, insiders = [], []
    for ticker, cik, _ in COMPANIES:
        url = f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
        d = json.loads(_get(url))
        time.sleep(0.2)  # SEC fair-access limit is 10 req/s
        biz = d["addresses"].get("business") or {}
        mail = d["addresses"].get("mailing") or {}
        companies.append({
            "cik": cik,
            "name": d["name"],
            "ticker": ticker,
            "former_names": "|".join(f["name"] for f in d.get("formerNames", [])),
            "business_street": " ".join(filter(None, [biz.get("street1"), biz.get("street2")])),
            "business_city": biz.get("city") or "",
            "business_state": biz.get("stateOrCountry") or "",
            "business_zip": biz.get("zipCode") or "",
            "mailing_street": " ".join(filter(None, [mail.get("street1"), mail.get("street2")])),
            "mailing_city": mail.get("city") or "",
            "mailing_state": mail.get("stateOrCountry") or "",
            "mailing_zip": mail.get("zipCode") or "",
        })
        recent = d["filings"]["recent"]
        seen_owners: set[str] = set()
        for i, form in enumerate(recent["form"]):
            if form != "4" or len(seen_owners) >= INSIDERS_PER_COMPANY:
                continue
            acc = recent["accessionNumber"][i]
            doc = recent["primaryDocument"][i].split("/")[-1]
            xml_url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}"
            try:
                root = ET.fromstring(_get(xml_url))
            except Exception as exc:
                print(f"  skip {xml_url}: {exc}", file=sys.stderr)
                continue
            time.sleep(0.2)
            for ro in root.findall("reportingOwner"):
                owner_cik = (ro.findtext("reportingOwnerId/rptOwnerCik") or "").strip()
                if owner_cik in seen_owners:
                    continue
                seen_owners.add(owner_cik)
                rel = ro.find("reportingOwnerRelationship")
                addr = ro.find("reportingOwnerAddress")

                def t(node, tag):
                    return (node.findtext(tag) or "").strip() if node is not None else ""

                insiders.append({
                    "row_id": f"{acc}:{owner_cik}",
                    "accession": acc,
                    "filing_date": recent["filingDate"][i],
                    "issuer_cik": cik,
                    "issuer_name": root.findtext("issuer/issuerName") or "",
                    "owner_cik": owner_cik,
                    "owner_name": (ro.findtext("reportingOwnerId/rptOwnerName") or "").strip(),
                    "is_director": t(rel, "isDirector"),
                    "is_officer": t(rel, "isOfficer"),
                    "officer_title": t(rel, "officerTitle"),
                    "street": " ".join(filter(None, [t(addr, "rptOwnerStreet1"), t(addr, "rptOwnerStreet2")])),
                    "city": t(addr, "rptOwnerCity"),
                    "state": t(addr, "rptOwnerState"),
                    "zip": t(addr, "rptOwnerZipCode"),
                })
        print(f"  sec {ticker}: {len(seen_owners)} insiders")
    _write("sec_companies.csv", companies)
    _write("sec_insiders.csv", insiders)


# -------------------------------------------------------------- USAspending
def fetch_usaspending() -> None:
    awards, recipient_ids = [], []
    for ticker, _, text in COMPANIES:
        body = {
            "filters": {
                "award_type_codes": ["A", "B", "C", "D"],
                "recipient_search_text": [text],
                "time_period": [{"start_date": "2024-10-01", "end_date": "2025-09-30"}],
            },
            "fields": ["Award ID", "Recipient Name", "Recipient UEI", "recipient_id",
                       "Award Amount", "Awarding Agency", "Awarding Sub Agency",
                       "Start Date", "Description"],
            "sort": "Award Amount", "order": "desc",
            "limit": AWARDS_PER_COMPANY, "page": 1,
        }
        res = json.loads(_get("https://api.usaspending.gov/api/v2/search/spending_by_award/",
                              data=json.dumps(body).encode(),
                              headers={"Content-Type": "application/json"}))
        for r in res["results"]:
            awards.append({
                "award_key": r["generated_internal_id"],
                "award_id": r["Award ID"],
                "recipient_name": r["Recipient Name"],
                "recipient_uei": r.get("Recipient UEI") or "",
                "recipient_id": r.get("recipient_id") or "",
                "amount": r.get("Award Amount"),
                "agency": r.get("Awarding Agency") or "",
                "sub_agency": r.get("Awarding Sub Agency") or "",
                "start_date": r.get("Start Date") or "",
                "description": (r.get("Description") or "")[:160],
                "search_text": text,
            })
            if r.get("recipient_id") and r["recipient_id"] not in recipient_ids:
                recipient_ids.append(r["recipient_id"])
        print(f"  usaspending {ticker}: {len(res['results'])} awards")
    _write("usa_awards.csv", awards)

    recipients, queue, done = [], list(recipient_ids), set()
    while queue:
        rid = queue.pop(0)
        if rid in done:
            continue
        done.add(rid)
        try:
            p = json.loads(_get(f"https://api.usaspending.gov/api/v2/recipient/{rid}/"))
        except Exception as exc:
            print(f"  skip recipient {rid}: {exc}", file=sys.stderr)
            continue
        loc = p.get("location") or {}
        recipients.append({
            "recipient_id": rid,
            "name": p.get("name") or "",
            "uei": p.get("uei") or "",
            "level": p.get("recipient_level") or "",
            "alternate_names": "|".join(p.get("alternate_names") or []),
            "parent_id": p.get("parent_id") or "",
            "parent_name": p.get("parent_name") or "",
            "parent_uei": p.get("parent_uei") or "",
            "address_line1": " ".join(filter(None, [loc.get("address_line1"), loc.get("address_line2")])),
            "city": loc.get("city_name") or "",
            "state": loc.get("state_code") or "",
            "zip": loc.get("zip") or "",
        })
        # follow the parent one level so subsidiary links have something to point at
        if p.get("parent_id") and p["parent_id"] not in done and p["parent_id"] != rid:
            queue.append(p["parent_id"])
    _write("usa_recipients.csv", recipients)


# ---------------------------------------------------------------- Wikidata
SPARQL = """
SELECT ?org ?orgLabel ?cik ?hqLabel ?parent ?parentLabel ?ceo ?ceoLabel ?chair ?chairLabel
       (GROUP_CONCAT(DISTINCT ?alias; separator="|") AS ?aliases)
WHERE {
  VALUES ?cik { %s }
  ?org wdt:P5531 ?cik .
  OPTIONAL { ?org wdt:P159 ?hq }
  OPTIONAL { ?org wdt:P749 ?parent }
  OPTIONAL { ?org wdt:P169 ?ceo }
  OPTIONAL { ?org wdt:P488 ?chair }
  OPTIONAL { ?org skos:altLabel ?alias FILTER(LANG(?alias) = "en") }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
GROUP BY ?org ?orgLabel ?cik ?hqLabel ?parent ?parentLabel ?ceo ?ceoLabel ?chair ?chairLabel
"""


def fetch_wikidata() -> None:
    ciks = " ".join(f'"{cik:010d}"' for _, cik, _ in COMPANIES)
    q = SPARQL % ciks
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": q})
    d = json.loads(_get(url, headers={"Accept": "application/sparql-results+json"}))

    def v(b, k):
        x = b.get(k, {}).get("value", "")
        return x.rsplit("/", 1)[-1] if x.startswith("http://www.wikidata.org/entity/") else x

    rows = []
    for b in d["results"]["bindings"]:
        rows.append({
            "qid": v(b, "org"), "label": v(b, "orgLabel"), "cik": v(b, "cik"),
            "aliases": v(b, "aliases"), "hq": v(b, "hqLabel"),
            "parent_qid": v(b, "parent"), "parent_label": v(b, "parentLabel"),
            "ceo_qid": v(b, "ceo"), "ceo_label": v(b, "ceoLabel"),
            "chair_qid": v(b, "chair"), "chair_label": v(b, "chairLabel"),
        })
    rows.sort(key=lambda r: (r["cik"], r["qid"], r["ceo_qid"], r["chair_qid"]))
    _write("wikidata_orgs.csv", rows)


def main(argv: list[str]) -> int:
    which = set(argv) or {"sec", "usaspending", "wikidata"}
    if "sec" in which:
        fetch_sec()
    if "usaspending" in which:
        fetch_usaspending()
    if "wikidata" in which:
        fetch_wikidata()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
