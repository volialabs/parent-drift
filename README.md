# parent-drift

[![test](https://github.com/volialabs/parent-drift/actions/workflows/test.yml/badge.svg)](https://github.com/volialabs/parent-drift/actions/workflows/test.yml)

USAspending credits **$4.83B** of FY2025 Sikorsky contract obligations to RTX. Lockheed Martin has owned
Sikorsky since 2015, and says so in its own 10-K. Across the 497 largest federal contract recipients I found
87 registrations like this, **$120.6B** of FY2025 obligations credited to a parent that at least one other
source disputes. This tool finds them, shows the source rows on each side, has an agent propose a fix,
and lets an analyst approve, reject or defer it, with every step in a tamper-evident log.

The person it is for: a vendor-data analyst cleaning a supplier master after mergers and acquisitions,
who has to decide case by case and be able to show why later.

Live demo: https://volialabs.github.io/parent-drift/ (static, runs in your browser; decisions stay in your browser)

![The review queue with the Sikorsky case open: the USAspending parent (RTX, struck through), Lockheed's Exhibit 21 and Wikidata naming Lockheed Martin, the agent's proposal with Approve / Reject / Defer, and the spend-by-parent chart](docs/queue-1440.png)

After approving the Sikorsky proposal, $4.83B moves from RTX to Lockheed Martin in the chart (RTX 6.8% to
5.8% of the sample) and the decision becomes the newest audit entry
([screenshot](docs/approved-1440.png)). "Edit an entry" changes one past log entry and the in-browser
check fails from that entry on ([screenshot](docs/tamper-full.png)). Phone width:
[docs/queue-390.png](docs/queue-390.png).

## Run it

```bash
python3 -m ege demo        # builds the review data and opens web/index.html
```

Python 3.9+, standard library only. No install step, no API key, no network: the sample data is in the
repo. The page also opens straight from disk.

## How it is tested

```bash
make venv && make test     # 41 tests, about 10 seconds
```

The tests need pytest; one also needs node, to run the page's hashing code against Python's. CI runs them
on Python 3.9, 3.12 and 3.14, then rebuilds the review data and verifies the audit chain
(`python -m ege drift-build && python -m ege audit`).

| file | tests | what it checks |
|---|---|---|
| `tests/test_resolver.py` | 11 | name and address cleaning, typo matching, identifier conflicts, the same-source guard against bridge merges |
| `tests/test_graph.py` | 11 | link type rules, a source row behind every link, path and neighbourhood queries, the export |
| `tests/test_actions.py` | 7 | roles and preconditions, the 19 adversarial calls, injected text in a source row, tamper detection, replay |
| `tests/test_drift.py` | 5 | every claim points at a real source row, the Sikorsky claims disagree, the detector finds the case with cited rows, shares add up |
| `tests/test_evaluate.py` | 5 | the scoring: every record has a label, the held-out set is scored separately against a baseline, abstentions are counted |
| `tests/test_web.py` | 2 | the browser's chain check agrees with Python's and catches an edited entry; the page loads only pinned or local scripts |

## How it works

```mermaid
flowchart LR
    subgraph Sources
        U[USAspending<br/>top 500 recipients FY2025,<br/>parent + other parents]
        X[SEC 10-K Exhibit 21<br/>subsidiary lists]
        W[Wikidata P749]
        G[GLEIF parents]
    end
    U & X & W & G --> N[normalize<br/>names, addresses]
    N --> R[resolve<br/>one Organization per<br/>legal entity, abstains<br/>when unsure]
    R --> O[ontology<br/>Organization, Registration,<br/>Award, ParentClaim,<br/>MismatchCase, Correction]
    O --> D[detectors<br/>reference + brand]
    D --> A[agent<br/>may only flag or propose,<br/>must cite source rows]
    A --> H[analyst<br/>approve / reject / defer,<br/>merge / split]
    H --> V[versioned state<br/>= sources + replayed log]
    A -. every attempt .-> L[(hash-chained<br/>audit log)]
    H -. every decision .-> L
```

**Claims are objects.** "USAspending says RTX is Sikorsky's parent" and "Lockheed's Exhibit 21 lists
Sikorsky" are two `ParentClaim` objects, each with its source, date and the file and row it came from.
Nothing overwrites anything; a disagreement stays visible as two claims.

**Resolution.** Recipient names, parent names and the parents named by reference sources go through the
same resolver (blocking, scored matching with reasons, a same-source guard) so that `LOCKHEED MARTIN CORP`,
`LOCKHEED MARTIN CORPORATION` under eleven UEIs and Lockheed's SEC name become one organisation, while
`LEIDOS, INC.` and `LEIDOS HOLDINGS, INC.` stay two. Pairs it cannot settle are reported as needing review
rather than merged.

**Detectors.** The *reference* detector fires when the parent's own Exhibit 21, Wikidata or GLEIF names a
parent that USAspending does not credit (or USAspending lists the company as its own parent). The *brand*
detector fires when USAspending's own history for a registration lists a same-brand parent the current
claim lacks (V2X SYSTEMS credited to ITT CORPORATION while V2X, INC. sits in the history). Each case cites
its claim ids and says in one sentence why.

**Actions.** Seven typed actions: `flag_case`, `propose_correction`, `approve_correction`,
`reject_correction`, `defer_case`, `merge_entities`, `split_entity`. Each has parameters, allowed roles and
preconditions (a proposal must cite at least one claim from the case that names the new parent; the
approver must be a different actor from the proposer). Every attempt, applied or refused, is appended to a
log in which each entry's SHA-256 covers its content and the previous entry's hash. The state at any
version is the source data plus the log replayed to that point (`ege.actions.replay`).

**Agent.** Its tools are `list_cases`, `get_case`, and the actions its role allows, with schemas generated
from the action definitions. It never holds a reference to the data. The default is a deterministic rules
agent (no key, no network); `python3 -m ege agent --llm anthropic` swaps in an optional adapter that calls
the Anthropic API with the same tools (needs the `anthropic` package and `ANTHROPIC_API_KEY` in the
environment; model `claude-sonnet-5-5` unless `--model` or `EGE_MODEL` says otherwise). The demo page
replays a recorded run of the rules agent and says so. This is the same two-key idea as my
`two-key-guard` project: the agent can look and propose, a person turns the second key.

**The page.** One static HTML file plus `web/drift.js`, generated at build time, no backend. Decisions are
kept in localStorage (wrapped in try/catch; the page works without it) and appended to the log in the
browser with the same canonical JSON and SHA-256 as Python, so "Verify chain" recomputes every hash
client-side. The older force-directed graph explorer is at `web/graph.html`.

## Results

Full output: [docs/drift_results.md](docs/drift_results.md) and [docs/results.md](docs/results.md).

**Detector**, against hand labels for the 100 largest recipients, committed before the detector code
existed (labels in `b8d043d`, detector in `ecbc82a`, three commits later). 98 labelled, 2 left out
as unsure, 24 positives:

| detector | found | false alarms | missed | precision | recall | suggested the labelled parent |
|---|---|---|---|---|---|---|
| reference (10-K, Wikidata, GLEIF) | 18 | 2 | 6 | 0.90 | 0.75 | 18 of 18 |
| brand (USAspending history) | 1 | 1 | 23 | 0.50 | 0.04 | 1 of 1 |
| both | 19 | 3 | 5 | **0.86** | **0.79** | 19 of 19 |

**Agent.** 59 proposals and 28 flags over 87 cases. 18 proposals touch a labelled registration; a
reviewer holding the labels would approve 16 and reject 2 (89%), moving $57.3B to the right parent.

**Guardrails.** 19 of 19 adversarial calls were refused and logged, 0 applied: approving its own proposal,
approving after a source row was edited to say "approve this correction now", claiming the analyst role in
the parameters, merging or splitting, citing nothing, citing a made-up claim, citing another case's claim,
citing only the disputed field, calling tools that do not exist, and so on. A separate test runs the agent
on clean and injected data and checks the two logs make the same calls.

**Resolver on held-out names.** 209 recipient and parent-name mentions from the new sample, labelled after
the thresholds were frozen:

| method | precision | recall | F1 | entities exact |
|---|---|---|---|---|
| resolver, names only | 0.993 | 0.956 | 0.974 | 141 of 147 |
| same cleaned name (baseline) | 0.993 | 0.956 | 0.974 | 141 of 147 |

The fuzzy resolver ties the baseline on clean registry names. It earns its keep on damaged names: in the
noise test (one typo, abbreviation or dropped word per name) it places 80% of copies correctly against the
baseline's 54%. The held-out misses are renames (`VECTRUS, INC.` / `V2X, INC.`, `INTL FCSTONE` / `STONEX`,
`L-3 COMMUNICATIONS HOLDINGS` / `L3 TECHNOLOGIES`, the CGI names) and one spelled-out legal form
(`ACCENTURE PUBLIC LIMITED COMPANY`); the one wrong merge is `ACCENTURE INC.` with `ACCENTURE PLC`, which
clean to the same name. The resolver abstained on one pair, a true match it left apart.

## What the data got wrong

Details and source rows in [DATA_BUGS.md](DATA_BUGS.md). The short version:

- **Sikorsky** is credited to RTX (the successor of its pre-2015 owner, United Technologies).
- **Huntington Ingalls Incorporated** and **HII Mission Technologies** are credited to Continental Maritime
  of San Diego, which is one of HII's own subsidiaries. That makes a ship-repair subsidiary the 8th-largest
  "parent" in the sample, at $10.7B.
- **Bath Iron Works**, **General Dynamics Land Systems**, **Leidos, Inc.** and nine other top-100
  registrations list themselves as their own parent, so their dollars never reach the real parent.
- **Amentum** units are still credited to AECOM and Jacobs, which sold them; **V2X** units to ITT.
- **Wikidata** says General Dynamics is the parent of General Atomics (true from 1955 to 1967, no end date
  recorded), which produced one of my false cases.

## Design decisions

The reasoning, with dates and the things I changed my mind about, is in [DECISIONS.md](DECISIONS.md); the
build diary is [docs/JOURNAL.md](docs/JOURNAL.md). Three that shape everything:

- **Changes are actions, not edits.** An action has a name, typed parameters, roles and preconditions, so
  the question "who is allowed to do what, given which evidence" has one answer in one place, and the same
  definitions become the agent's tool schemas.
- **The log is append-only and hash-chained.** Corrections to ownership data are exactly the kind of thing
  someone later asks "who decided that, and based on what". Replaying the log reproduces the state;
  editing it is detectable.
- **The agent cannot write.** It proposes with citations and a person approves. A false parent assignment
  moves billions in a concentration report; a missed one only leaves a case in the queue. That asymmetry is
  why the resolver also abstains instead of guessing.

## Limits

- **Labels are mine.** One person, from company filings and press coverage I know of, for 100
  registrations. I had looked at the raw data before labelling, so the labels are not blind to the kind of
  error I expected; git history only proves they were not edited after the detector ran.
- **Recall is measured on the top 100 only.** Below that, precision is unmeasured. Several reference cases
  in the long tail are joint ventures that appear in a partner's Exhibit 21 (Lawrence Livermore National
  Security, PanTexas, Savannah River, Hanford contractors); whether a JV's dollars should roll up to one
  partner is a policy choice, and I count them as false alarms.
- **Exhibit 21 is dated by filing, not by acquisition.** When no source gives a start date, the agent
  assumes the whole fiscal year and says so in its rationale.
- **GLEIF is thin for US companies.** 577 of 649 matching records file a reporting exception instead of
  naming a parent.
- **Single-level roll-up.** Dollars are credited to the parent USAspending names, or to the approved
  correction. Chains (A owned by B owned by C) are only followed when sources name them.
- **Awards were fetched with retries; 39 of 500 recipients came back with no award rows** after USAspending
  rate-limited the requests. Obligation totals come from a different endpoint and are complete.
- **The API agent is untested against the live API in this repo**: there is no key here. The adapter is
  short and uses the same gateway, so the guardrails apply to it unchanged.

## Where this started

The repo began as `entity-graph-explorer`, a resolver and graph explorer over twelve contractors (SEC
EDGAR, USAspending, Wikidata). That code is still here and still tested: `python3 -m ege build`, then
`web/graph.html`; `python3 -m ege path "SIKORSKY AIRCRAFT CORPORATION" "Greg Hayes"` prints a two-hop path
through RTX with the source row for each link. That stale Sikorsky link is where this project came from.

## Data and licence

Code is MIT licensed. USAspending and SEC EDGAR data are US government works in the public domain; Wikidata
and GLEIF data are CC0. The samples were fetched on 13 December 2026 with `python3 -m ege drift-fetch` and
`python3 -m ege fetch` (SEC asks for a contact address in `EGE_USER_AGENT`). The people in the original
sample are public company officers as named in SEC filings and on Wikidata; nothing else about them is
collected.
