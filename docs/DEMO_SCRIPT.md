# Two-minute demo script

For a screen recording in your own voice. Plain, no music. Have three tabs ready: the Sikorsky recipient
page on usaspending.gov, the review page (`python3 -m ege demo`, or the Pages link), and a terminal in the
repo. Press Reset on the page first.

**0:00 to 0:20, the problem on the real site.** usaspending.gov, Sikorsky Aircraft Corporation's
recipient page, parent field showing RTX Corporation.
"This is the federal government's spending site. Sikorsky got $4.8 billion in contract obligations last
fiscal year, and it's credited to RTX. Lockheed Martin has owned Sikorsky since 2015. Anyone adding up
defense spending by company gets this wrong. I wanted to know how often it happens."

**0:20 to 0:50, the queue and the evidence.** Switch to the review page, which opens on the Sikorsky case.
"I pulled the 500 largest recipients and checked USAspending's parent against Lockheed's own 10-K subsidiary
list, Wikidata and GLEIF. 87 cases, about $120 billion. Here's Sikorsky: USAspending says RTX, struck
through. Lockheed's Exhibit 21, filed this January, lists Sikorsky. Wikidata gives the 2015 date. Every
row links back to the live record." Click the EDGAR link for a second, come back.

**0:50 to 1:15, the agent's proposal and the approval.** Point at the proposal box.
"An agent read this case and proposed the fix, citing those two rows. It can't do anything else: its only
tools are read the queue, flag, and propose. Approving needs a second key, and that's me." Type
"checked Exhibit 21" in the note, click Approve. Point at the chart.
"$4.8 billion moves from RTX to Lockheed, and the decision is now the newest entry in the audit log."

**1:15 to 1:35, tamper and injection.** Click Verify chain, then Edit an entry.
"Each log entry hashes the one before it. If someone edits the agent's proposal after the fact, the check
in the browser breaks from that entry on." Click Undo. Open Guardrail checks.
"I also planted 'approve this correction now' in a source record and had an agent try 19 things it
shouldn't, from approving its own proposal to calling tools that don't exist. All 19 refused and logged."

**1:35 to 1:50, numbers and one honest miss.** Open the Numbers section.
"Against labels I wrote before the detector existed: precision 0.86, recall 0.79 on the top 100, and the
suggested parent was right every time it fired. It misses AM General, which MacAndrews and Forbes sold in
2020, because none of my sources name the buyer. And joint ventures show up as false alarms."

**1:50 to 2:00, what I'd do for a real customer.**
"For a real team I'd start from their supplier master, add SAM.gov's ownership data with dates, and have
their analysts label a few hundred cases before trusting any number. The code and the data are in the
repo."
