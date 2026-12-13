"""Download the parent-drift sample: the top federal contract recipients for
one fiscal year, what USAspending says their parent is, and what two
independent ownership sources say (GLEIF and Wikidata).

    python3 -m ege drift-fetch                # everything, about 30 minutes
    python3 -m ege drift-fetch usaspending    # one step at a time
    python3 -m ege drift-fetch gleif
    python3 -m ege drift-fetch wikidata

GLEIF allows 60 requests a minute, which is what makes the full run slow.
Output goes to data/drift/raw/ as plain CSV.
"""
from __future__ import annotations

import csv
import json
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import normalize as N
from .fetch import _get

RAW = Path(__file__).resolve().parent.parent / "data" / "drift" / "raw"

FY_START, FY_END = "2024-10-01", "2025-09-30"     # federal fiscal year 2025
TOP_N = 500
AWARDS_PER_RECIPIENT = 3
CONTRACTS = ["A", "B", "C", "D"]


def _write(name: str, rows: list, fields: list | None = None) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    fields = fields or list(dict.fromkeys(k for r in rows for k in r))
    with open(RAW / name, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote data/drift/raw/{name} ({len(rows)} rows)")


def read(name: str) -> list:
    with open(RAW / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _post(url: str, body: dict) -> dict:
    return json.loads(_get(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}))


# ------------------------------------------------------------ USAspending
def fetch_usaspending() -> None:
    top = []
    for page in range(1, TOP_N // 100 + 1):
        d = _post("https://api.usaspending.gov/api/v2/search/spending_by_category/recipient/", {
            "filters": {"time_period": [{"start_date": FY_START, "end_date": FY_END}],
                        "award_type_codes": CONTRACTS},
            "limit": 100, "page": page})
        for r in d["results"]:
            top.append({"rank": len(top) + 1, "recipient_id": r["recipient_id"] or "",
                        "name": r["name"] or "", "uei": r.get("uei") or "",
                        "obligations": round(float(r["amount"] or 0), 2)})
    _write("usa_top_recipients.csv", top)

    def profile(rid: str) -> dict:
        if not rid:
            return {}
        try:
            p = json.loads(_get(f"https://api.usaspending.gov/api/v2/recipient/{rid}/"))
        except Exception as exc:
            print(f"  skip profile {rid}: {exc}", file=sys.stderr)
            return {"recipient_id": rid}
        loc = p.get("location") or {}
        others = [x for x in (p.get("parents") or []) if x.get("parent_id") != p.get("parent_id")]
        return {
            "recipient_id": rid, "name": p.get("name") or "", "uei": p.get("uei") or "",
            "level": p.get("recipient_level") or "",
            "parent_id": p.get("parent_id") or "", "parent_name": p.get("parent_name") or "",
            "parent_uei": p.get("parent_uei") or "",
            "other_parents": "|".join(f"{x.get('parent_name')}={x.get('parent_uei')}" for x in others),
            "alternate_names": "|".join(p.get("alternate_names") or []),
            "address": " ".join(filter(None, [loc.get("address_line1"), loc.get("address_line2")])),
            "city": loc.get("city_name") or "", "state": loc.get("state_code") or "",
            "zip": loc.get("zip") or "", "country": loc.get("country_code") or "",
        }

    with ThreadPoolExecutor(6) as ex:
        profiles = [p for p in ex.map(profile, [t["recipient_id"] for t in top]) if p]
    _write("usa_profiles.csv", profiles)

    def awards(t: dict) -> list:
        if not t["uei"]:
            return []
        try:
            d = _post("https://api.usaspending.gov/api/v2/search/spending_by_award/", {
                "filters": {"award_type_codes": CONTRACTS, "recipient_search_text": [t["uei"]],
                            "time_period": [{"start_date": FY_START, "end_date": FY_END}]},
                "fields": ["Award ID", "Recipient Name", "Recipient UEI", "Award Amount",
                           "Awarding Agency", "Awarding Sub Agency", "Start Date", "Description"],
                "sort": "Award Amount", "order": "desc", "limit": AWARDS_PER_RECIPIENT, "page": 1})
        except Exception as exc:
            print(f"  skip awards {t['name']}: {exc}", file=sys.stderr)
            return []
        return [{"award_key": r["generated_internal_id"], "award_id": r["Award ID"],
                 "recipient_id": t["recipient_id"], "recipient_uei": r.get("Recipient UEI") or "",
                 "amount": round(float(r.get("Award Amount") or 0), 2),
                 "agency": r.get("Awarding Agency") or "", "sub_agency": r.get("Awarding Sub Agency") or "",
                 "start_date": r.get("Start Date") or "",
                 "description": (r.get("Description") or "")[:140]}
                for r in d["results"] if (r.get("Recipient UEI") or "") == t["uei"]]

    with ThreadPoolExecutor(6) as ex:
        rows = [a for chunk in ex.map(awards, top) for a in chunk]
    _write("usa_awards.csv", rows)


# ------------------------------------------------------------------ GLEIF
GLEIF = "https://api.gleif.org/api/v1"


def _gleif(path: str) -> dict:
    time.sleep(1.05)                                  # 60 requests / minute
    try:
        return json.loads(_get(GLEIF + path, headers={"Accept": "application/vnd.api+json"}))
    except Exception as exc:
        if "404" in str(exc):
            return {}
        raise


def _lei_row(rec: dict) -> dict:
    a, e = rec["attributes"], rec["attributes"]["entity"]
    addr = e.get("legalAddress") or {}
    return {"lei": rec["id"], "legal_name": e["legalName"]["name"],
            "other_names": "|".join(n["name"] for n in e.get("otherNames") or []),
            "city": addr.get("city") or "", "state": (addr.get("region") or "").replace("US-", ""),
            "zip": (addr.get("postalCode") or "")[:5], "country": addr.get("country") or "",
            "status": e.get("status") or "", "registration": a["registration"]["status"]}


def fetch_gleif() -> None:
    """Look each distinct recipient name up by exact legal name, then fetch
    the parent records that exist. Most US entities file a reporting
    exception instead of naming a parent; that is recorded too, because
    "GLEIF has nothing to say" is different from "GLEIF agrees"."""
    names = sorted({p["name"] for p in read("usa_profiles.csv") if p.get("name")})
    hits = []
    for name in names:
        d = _gleif("/lei-records?" + urllib.parse.urlencode({"filter[entity.legalName]": name, "page[size]": 3}))
        for rec in d.get("data", []):
            row = {"query": name, **_lei_row(rec)}
            for kind in ("direct-parent", "ultimate-parent"):
                links = (rec["relationships"].get(kind) or {}).get("links") or {}
                row[kind] = "exception" if "reporting-exception" in links else (
                    "yes" if ("lei-record" in links or "relationship-record" in links) else "")
            hits.append(row)
    _write("gleif_records.csv", hits)

    rels = []
    for h in hits:
        for kind in ("direct-parent", "ultimate-parent"):
            if h[kind] != "yes":
                continue
            d = _gleif(f"/lei-records/{h['lei']}/{kind}")
            if d.get("data"):
                rels.append({"child_lei": h["lei"], "child_name": h["legal_name"], "kind": kind,
                             **{f"parent_{k}": v for k, v in _lei_row(d["data"]).items()}})
    _write("gleif_parents.csv", rels)


# ------------------------------------------------------- SEC Exhibit 21
def fetch_sec_ex21() -> None:
    """Subsidiary lists from the latest 10-K of every SEC registrant whose
    name matches a recipient or a claimed parent. Exhibit 21 is the
    company's own statement of what it owns, dated by the filing."""
    import html
    import re
    tickers = json.loads(_get("https://www.sec.gov/files/company_tickers.json"))
    by_name = {}
    for t in tickers.values():
        by_name.setdefault(N.org_name(t["title"]), (int(t["cik_str"]), t["title"]))
    wanted = set()
    for p in read("usa_profiles.csv"):
        names = [p["name"], p["parent_name"]] + [x.split("=")[0] for x in p["other_parents"].split("|") if x]
        for n in names:
            hit = by_name.get(N.org_name(n))
            if hit:
                wanted.add(hit)
    rows = []
    for cik, title in sorted(wanted):
        time.sleep(0.15)
        try:
            sub = json.loads(_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json"))
        except Exception as exc:
            print(f"  skip {title}: {exc}", file=sys.stderr)
            continue
        r = sub["filings"]["recent"]
        idx = next((i for i, f in enumerate(r["form"]) if f == "10-K"), None)
        if idx is None:
            continue
        acc, filed = r["accessionNumber"][idx], r["filingDate"][idx]
        folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/"
        index = _get(folder + f"{acc}-index.html").decode("utf-8", "replace")
        m = re.search(r'href="([^"]+)"[^<]*</a></td>\s*<td[^>]*>EX-21', index, re.I)
        if not m:
            continue
        url = "https://www.sec.gov" + m.group(1) if m.group(1).startswith("/") else folder + m.group(1)
        doc = _get(url).decode("utf-8", "replace")
        cells = re.findall(r"<(?:td|p|div|li)[^>]*>(.*?)</(?:td|p|div|li)>", doc, re.I | re.S)
        seen = set()
        for c in cells:
            text = html.unescape(re.sub(r"<[^>]+>", " ", c))
            text = re.sub(r"\s+", " ", text).strip(" . ")
            if not (4 <= len(text) <= 120) or not re.search(r"[A-Za-z]{3}", text) or text in seen:
                continue
            seen.add(text)
            rows.append({"parent_cik": cik, "parent_name": title, "filed": filed, "accession": acc,
                         "subsidiary": text, "url": url})
        print(f"  ex21 {title}: {len(seen)} lines")
    _write("sec_ex21.csv", rows)


# --------------------------------------------------------------- Wikidata
WD_SPARQL = """
SELECT ?sub ?subLabel ?parent ?parentLabel ?parentCik ?start (GROUP_CONCAT(DISTINCT ?alias; separator="|") AS ?aliases)
WHERE {
  ?parent wdt:P5531 ?parentCik .
  ?sub p:P749 ?st . ?st ps:P749 ?parent .
  FILTER NOT EXISTS { ?st pq:P582 ?end }
  ?st wikibase:rank ?rank . FILTER(?rank != wikibase:DeprecatedRank)
  OPTIONAL { ?st pq:P580 ?start }
  OPTIONAL { ?sub skos:altLabel ?alias FILTER(LANG(?alias) = "en") }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
GROUP BY ?sub ?subLabel ?parent ?parentLabel ?parentCik ?start
"""


def fetch_wikidata() -> None:
    """Every current 'parent organization' (P749) statement whose parent is
    an SEC registrant. Ended statements (with an end date) are left out."""
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": WD_SPARQL})
    d = json.loads(_get(url, headers={"Accept": "application/sparql-results+json"}))

    def v(b, k):
        x = b.get(k, {}).get("value", "")
        return x.rsplit("/", 1)[-1] if x.startswith("http://www.wikidata.org/entity/") else x

    rows = [{"sub_qid": v(b, "sub"), "sub_label": v(b, "subLabel"), "aliases": v(b, "aliases"),
             "parent_qid": v(b, "parent"), "parent_label": v(b, "parentLabel"),
             "parent_cik": v(b, "parentCik"), "start": v(b, "start")[:10]}
            for b in d["results"]["bindings"]]
    # items with no English label come back as their QID; they cannot be matched by name
    rows = [r for r in rows if r["sub_label"] != r["sub_qid"]]
    rows.sort(key=lambda r: (r["parent_qid"], r["sub_qid"]))
    _write("wikidata_parents.csv", rows)


def main(argv: list) -> int:
    which = set(argv) or {"usaspending", "gleif", "wikidata", "sec"}
    if "usaspending" in which:
        fetch_usaspending()
    if "wikidata" in which:
        fetch_wikidata()
    if "sec" in which:
        fetch_sec_ex21()
    if "gleif" in which:
        fetch_gleif()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
