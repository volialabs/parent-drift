# Journal

What I found, what I got wrong, and what I changed, in the order it happened. 13 December 2026.

**The idea came from a stale edge.** The first version of this repo answered
`path "SIKORSKY AIRCRAFT CORPORATION" "Greg Hayes"` with a two-hop path through RTX. Both links were out of
date. I had written that off as "the graph faithfully reports its sources". Then I wondered how many
contract dollars sit behind links like that, and that question became the project.

**USAspending already knows.** I expected to need an outside source to catch Sikorsky. The recipient profile
itself lists Lockheed Martin among Sikorsky's other parents on record; it just shows RTX as the current one.
Most of the cases look like this: the right answer is somewhere in the record and the displayed one is
stale.

**GLEIF was my main source for about ten minutes.** A sample of 28 recipient names found LEIs for 18, but
only 3 named a parent; the rest file reporting exceptions. The full run was the same (53 of 649). I moved
to 10-K Exhibit 21 lists, which every SEC registrant files and which name the subsidiaries directly.

**Exhibit 21 parsing is crude and that is fine.** I take every table cell or paragraph between 4 and 120
characters with three letters in a row. That keeps a lot of junk ("Delaware", "100%"), but junk never
matches a recipient name, so it costs nothing. 11,710 lines from 76 filings.

**Aliases would have given Sikorsky to Triumph.** While looking at the first Wikidata query I saw
"Vought-Sikorsky" listed as an alias of Vought, whose parent is Triumph Group. Matching reference names on
aliases would have produced a confident wrong case, so the reference matcher uses labels only.

**Wikidata has history without end dates.** General Atomics showed up as a General Dynamics subsidiary with
medium confidence. GD did own it, from 1955 to 1967. The statement has no end date, so my "current
statements only" filter let it through. I left the case in and counted it as a false alarm.

**The resolver did not beat the baseline.** On the 209 held-out names, the resolver and plain
cleaned-name equality got exactly the same scores. I went back and checked the original twelve-company
sample: same there, names only. The fuzzy scoring only pays off on damaged names (80% vs 54% in the noise
test). Most held-out misses are renames, like Vectrus to V2X, which neither approach can see. I had assumed
the scoring rules were doing more work than they were.

**Stripping legal suffixes merges entities that differ only by legal form.** `ACCENTURE INC.` and
`ACCENTURE PLC` both clean to `ACCENTURE` and were merged; they are different companies. The same rule is
what makes `LOCKHEED MARTIN CORP` match `LOCKHEED MARTIN CORPORATION`, so I left it and wrote it down.

**Joint ventures look like subsidiaries.** Amentum's Exhibit 21 lists Lawrence Livermore National
Security, LLC; Fluor's lists PanTexas Deterrence and several Savannah River and Hanford contractors. These
are partly owned JVs. My labels say USAspending is right to treat them as their own parents, so they are
false alarms, and they make up most of the long tail of reference cases. I did not add a JV filter because
I would have been tuning on the labels.

**The guardrail suite runs on a scratch copy.** Refused calls are logged like any other, which is the
point, but I did not want 19 refusals cluttering the demo log, so the build runs the suite on a separate
ontology and publishes its results next to the clean log.

**Rate limits.** USAspending returned 403 for some award searches when I ran six in parallel; 39 recipients
have no award rows. The obligation totals come from a different endpoint and are complete, so the numbers
are unaffected, but the "largest awards" table is missing for those cases.

**Headless Chrome lies at 390 px.** `--window-size=390,844` produced a page that looked fine but was
cropped; the real layout was 615 px wide because of long source-row references in the evidence table. I
measure phone width by loading the page in a 390 px iframe and checking `scrollWidth`.

**What I would do next for a real customer.** Start from their supplier master instead of USAspending's
parent field, add the SAM.gov entity API for immediate and highest-level owner with dates, label a few
hundred cases with their own analysts, and put the queue in front of the people who already do this in
spreadsheets.
