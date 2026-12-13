# Decisions

Short entries, newest last. Where I changed my mind, the entry says so.

**13 Dec 2026. Claims are objects, not edges.** In the first version a parent was a `SUBSIDIARY_OF` link,
and when two sources disagreed the second one either overwrote the first or became a second link with no
way to say which one won. Now each source's statement is a `ParentClaim` with its own date and row, and the
question "which claim do we act on" is answered by an approved correction, not by load order.

**13 Dec 2026. Scale up from 12 companies to the top 500 recipients.** Twelve hand-picked contractors made
a good resolver demo but could not say how common the problem is. The 497 largest FY2025 recipients cover
$527B and gave 87 cases, which is a number worth putting first.

**13 Dec 2026. GLEIF first, then Exhibit 21.** I planned GLEIF as the main ownership source because it is
structured and CC0. A coverage check showed 577 of 649 matching US records file a reporting exception
instead of naming a parent. I kept GLEIF and added the parent's own 10-K Exhibit 21, which turned out to
carry most of the evidence. Exhibit 21 is messy HTML and dated by filing, not by acquisition, and I accept
both costs.

**13 Dec 2026. Labels before detectors, in separate commits.** I wrote the top-100 parent labels and the
held-out resolver names before the detector and before any held-out scoring, and committed them first, so
the history shows they were not adjusted to the results. I had already looked at the raw data, so this
does not make the labels blind; it only makes them fixed.

**13 Dec 2026. Every change is an action with roles and preconditions.** The alternative was to let the
agent and the UI edit a correction table directly and add checks around it. Putting the checks in the
action definitions means one place answers "who may do what with which evidence", and the agent's tool
schemas come from the same definitions, so they cannot drift apart.

**13 Dec 2026. Log refused attempts too.** The interesting audit question about an agent is often what it
tried and was stopped from doing, so refusals are entries in the same chain as applied actions. Replay
re-executes them and gets the same refusals.

**13 Dec 2026. The agent proposes, a person approves, and the two must be different actors.** Same rule as
my two-key-guard project. The approver check is on the actor, not just the role, so an analyst cannot
approve their own proposal either.

**13 Dec 2026. Proposals must cite claims from the case that name the proposed parent.** "Citations must
not be empty" is not enough: a proposal could cite the very USAspending field it disputes, or a real claim
from a different case. So citations must come from the case's evidence, at least one must name the new
parent, and at least one must be something other than the disputed field.

**13 Dec 2026. The resolver abstains instead of guessing.** A wrong parent moves billions in a concentration
report; a missed match leaves a case in the queue. Pairs scoring between 0.75 and the 0.85 threshold, and
merges refused by the same-source guard, are reported as needing review. On the held-out names this
happened once, and that pair was a true match left apart, which is the cheap kind of mistake.

**13 Dec 2026. Keep the brand detector even though it scores badly.** It finds 1 of 24 labelled positives
at precision 0.50 and its top case (Optum, $22.5B) is a false alarm. I kept it because it is the only thing
that sees cases with no outside source, and the agent only flags its cases, never proposes. If it stayed
this weak on more labels I would drop it.

**13 Dec 2026. Static page, decisions in localStorage, chain checked in the browser.** No backend means it
can live on GitHub Pages and anyone can try Approve without an account. The cost is that decisions are per
browser. The page carries its own small SHA-256 so it does not depend on Web Crypto being
available when opened from `file://`, and a test runs that code under node against the Python log.
