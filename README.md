# entity-graph-explorer

Turn messy public records into one linked graph of companies, people,
addresses, contracts and filings, then ask it questions: how are these two
connected, who sits within two hops of this company, which records were
merged into this entity and why.

![The explorer page with Leidos selected: the graph on the left, and on the right the three source rows that were merged, the reason for each merge, and a merge that was refused](docs/screenshot.png)

## What it is

A small Python tool (standard library only) plus a static web page.

- **Three public sources, no keys:** SEC EDGAR (company filings and Form 4
  insider reports), USAspending.gov (federal contract awards and recipient
  profiles), and Wikidata (company facts, CEOs). The sample covers twelve
  large US federal contractors and is about 130 KB of CSV in `data/raw/`.
- **Entity resolution** that decides which rows describe the same company
  or person, gives each decision a confidence score and plain reasons, and
  is measured against hand labels.
- **An ontology** of typed entities and typed links. Every link remembers
  which source row asserted it.
- **A CLI** for shortest paths, N-hop neighbourhoods, communities and
  "why were these merged".
- **A single HTML page** (vanilla JS + cytoscape.js) to look around the graph.

## Why I built it

The same company shows up as `LOCKHEED MARTIN CORP` in SEC filings, as both `LOCKHEED MARTIN CORP` and
`LOCKHEED MARTIN CORPORATION` under six different registration numbers in
federal spending data, and as `Lockheed Martin` on Wikidata. Its CEO is
`TAICLET JAMES D JR` in one place and `James D. Taiclet` in another. Before
you can ask any question across sources you have to decide which of these
are the same thing, and you have to be able to show your work, because a
wrong merge quietly corrupts every answer built on top of it.

I wanted to build the whole chain end to end on real data, small enough to
finish and check by hand: pull records, resolve them, give them a shape,
and make the result something a person can actually explore and question.

## How it works

```mermaid
flowchart LR
    subgraph Sources
        A[SEC EDGAR<br/>companies + Form 4]
        B[USAspending<br/>awards + recipients]
        C[Wikidata<br/>SPARQL]
    end
    A & B & C --> F[fetch.py<br/>small CSV sample]
    F --> R[records.py<br/>one record per row,<br/>file + row kept]
    R --> N[normalize.py<br/>names, people, addresses]
    N --> BL[blocking<br/>shared name prefix,<br/>address, identifier]
    BL --> S[scoring<br/>confidence + reasons]
    S --> CL[clustering<br/>best-first union-find<br/>with same-source guard]
    CL --> O[ontology.py<br/>typed entities + links<br/>with provenance]
    O --> Q[queries.py<br/>path, near,<br/>communities, explain]
    O --> W[web/index.html<br/>cytoscape explorer]
    L[hand labels] --> E[evaluate.py<br/>precision / recall]
    CL --> E
```

**Cleaning.** Names are upper-cased and stripped of punctuation and legal
suffixes (`INC`, `CORP`, `LLC`, the SEC's `/DE/` tag), so `The Boeing Company`
and `BOEING CO` both become `BOEING`. People are parsed in either order
(SEC writes `LAST FIRST MIDDLE`). Addresses drop `C/O ...` prefixes and
suite or floor numbers and use standard street abbreviations, so
`C/O GENERAL DYNAMICS CORPORATION 11011 SUNSET HILLS ROAD` and
`11011 SUNSET HILLS RD STE 100` land on the same key.

**Blocking.** Only records that share something cheap are compared: the
first five letters of the cleaned name, the first four letters of any
longer word, a normalised address, or an identifier. For organisations that
cuts 7,140 possible pairs to 1,196 and keeps every true pair.

**Scoring.** A pair of organisations scores 1.0 if the cleaned names are
equal. Otherwise it is the average of character similarity (`difflib`) and
word overlap, where words with a one-letter typo still count as shared. Two
rules carry most of the weight:

- If one name is the other plus extra words (`LOCKHEED MARTIN` vs
  `LOCKHEED MARTIN SERVICES`), the score is capped at 0.75. That pattern
  almost always means a subsidiary.
- A match on a former or alternate name counts at 0.8 of a match on the
  main name, so an alias alone never crosses the 0.85 merge threshold.

A shared street address adds 0.05. With identifiers switched on, a shared
CIK, UEI or Wikidata ID is a match, and two different CIKs are a hard no.
People score on surname, then first name (exact, a known nickname like
Alex/Alexander, an initial, or going by the middle name as with
`Ortberg Robert Kelly` and `Kelly Ortberg`), plus 0.15 if both records hang
off the same already-resolved company.

**Clustering.** Pairs above the threshold are merged best first. Before two
clusters join, every pair of records *from the same source* across them must
still score at least 0.6. That rule exists because of this case:

```
$ python3 -m ege explain "LEIDOS, INC."
...
  refused: 'LEIDOS, INC.' + 'Leidos' (scored 1.00) because 'LEIDOS, INC.' and
  'LEIDOS HOLDINGS, INC.' from the same source only scored 0.54
```

Wikidata's `Leidos` carries the holding company's CIK, and its short name
also matches `LEIDOS, INC.` exactly. Without the guard the operating
company and the holding company would be glued together through it.

**Ontology.** Six entity types (Organization, Agency, Person, Address,
Contract, Filing) and twelve link types (`OFFICER_OF`, `DIRECTOR_OF`,
`CEO_OF`, `SUBSIDIARY_OF`, `LOCATED_AT`, `AWARDED_TO`, `AWARDED_BY`, `FILED`
and so on), listed in `ege/ontology.py`. Link types are checked: a link
can only join the types it was declared for. Each link has a provenance list
of `{source, record, file#row, field}`; when two rows say the same thing it
is one link with two entries.

The sample builds into 518 entities and 873 links from 528 source rows.

## Results

Measured with `python3 -m ege eval` (full output in `docs/results.md`).
Every organisation and person record has a hand-assigned true entity in
`data/labels/`. SEC insiders are labelled by their SEC owner ID; the six
Wikidata people and all organisation records (12 SEC companies, 11
Wikidata items, 41 distinct USAspending names) were labelled by hand. The rule I labelled to: same legal entity. A holding company and its
operating subsidiary (`Booz Allen Hamilton Holding Corp` vs
`BOOZ ALLEN HAMILTON INC`) are different entities; several registrations of
the same corporation at different sites are one.

Pairwise scores, where a pair is two records the resolver put in the same
entity:

| mode | kind | records | true pairs | precision | recall | F1 |
|---|---|---|---|---|---|---|
| names and addresses only | Organization | 120 | 300 | 0.980 | 0.987 | 0.983 |
| names and addresses only | Person | 102 | 5 | 1.000 | 1.000 | 1.000 |
| with identifiers | Organization | 120 | 300 | 1.000 | 1.000 | 1.000 |
| with identifiers | Person | 102 | 5 | 1.000 | 1.000 | 1.000 |

Counted per entity instead of per pair, names-only gets 36 of 39 companies
exactly right. The misses are the interesting part:

- Wikidata's `Leidos` is merged into `LEIDOS, INC.` (the names are equal) when
  by the labels it is the holding company. Only the CIK can settle that.
- Wikidata's `CACI` is not matched to `CACI INTERNATIONAL INC`. The full
  name is only an alias on Wikidata, and aliases are deliberately not
  enough on their own.

**Noise test.** I also copied every organisation record, removed its
identifiers, damaged the name once (swapped letters, abbreviations, a
dropped word, case and punctuation noise), and checked where the copy
ended up. 96 of 120 (80%) joined the right entity. The failures are
mostly typos inside the legal suffix (`BOEING OC`, `RTX Crop`), which stop
the suffix being stripped and make the name look like a subsidiary, and
abbreviations (`NORTHROP GRUMMAN SYS CORP`).

Please read these numbers with the caveats in mind: the sample is small,
the person set has only five true pairs, and I tuned the thresholds while
looking at this same data. There is no held-out set, so treat the
identifier-free numbers as an optimistic estimate.

## Run it

Python 3.9 or newer. The code uses only the standard library; the tests need pytest.

```bash
git clone <this repo> && cd entity-graph-explorer
python3 -m pip install pytest      # or: make venv
python3 -m pytest -q               # 25 tests

python3 -m ege build               # writes build/graph.json and web/graph.js
open web/index.html                # or: make serve, then http://localhost:8000
```

Questions from the command line (the graph is rebuilt from the CSVs on each
call, which takes about a second):

```bash
python3 -m ege stats
python3 -m ege path "SIKORSKY AIRCRAFT CORPORATION" "Greg Hayes"
python3 -m ege path "Alex Karp" "Kathy J. Warden" --via-agencies
python3 -m ege near "Palantir Technologies" --hops 2 --types Person,Organization
python3 -m ege communities --top 5
python3 -m ege explain "Kelly Ortberg"
python3 -m ege why "Leidos" "LEIDOS, INC."            # add --names-only to hide identifiers
python3 -m ege eval
```

Example:

```
$ python3 -m ege path "SIKORSKY AIRCRAFT CORPORATION" "Greg Hayes"
2 hop(s) from 'SIKORSKY AIRCRAFT CORPORATION' to 'Greg Hayes':
  SIKORSKY AIRCRAFT CORPORATION -[SUBSIDIARY_OF]-> RTX   [from usa_recipients.csv#row4]
  Greg Hayes -[CEO_OF]-> RTX   [from wikidata_orgs.csv#row4]
```

Both of those links are out of date in the real world: Sikorsky has been
part of Lockheed Martin since 2015, and Greg Hayes is no longer RTX's
CEO. The graph faithfully reports what the sources say, and the provenance
tells you exactly which row to distrust. That is the point of keeping it.

To pull a fresh sample (needs network; SEC asks for a contact address in
the User-Agent):

```bash
EGE_USER_AGENT="your-name your@email" python3 -m ege fetch
```

## Limits

- **Small and narrow.** Twelve companies, 15 contracts and 8 insiders each.
  It shows the method; it says nothing about how the resolver behaves on a
  million rows with real name collisions.
- **Thresholds tuned on the evaluation data.** See above.
- **Pairwise metrics favour big clusters.** Northrop Grumman Systems
  Corporation alone has 14 records and so 91 of the 300 true pairs; the
  entity-level count is the fairer view.
- **Sources disagree and go stale.** USAspending lists RTX as Sikorsky's
  parent and lists Bath Iron Works as its own parent (it belongs to General
  Dynamics), so those links are wrong or missing. Wikidata's CEO for RTX is
  out of date. Nothing here checks facts against the world.
- **Paths and communities skip agencies by default.** The Department of
  Defense touches every contractor, so paths through it are true but
  uninformative. `--via-agencies` turns them back on.
- **Community detection is plain label propagation.** On this data it
  mostly recovers one community per company group, which is what you would
  expect; it is not tuned for anything subtler.
- **Name rules are English and US-centric**: legal suffixes, street
  abbreviations and the nickname table are hand-written and short.
- **The people in the sample are public company officers and directors**
  as named in SEC filings and on Wikidata. Nothing else about them is
  collected.

## Data and licence

Code is MIT licensed (see `LICENSE`). SEC EDGAR and USAspending data are US
government works in the public domain. Wikidata content is CC0. The sample
in `data/raw/` was fetched on 13 December 2026 with `ege/fetch.py`.
