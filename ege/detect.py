"""Find registrations whose dollars are credited to the wrong parent.

Two detectors, run per resolved organisation:

reference   An independent source (the parent's own 10-K Exhibit 21,
            Wikidata, GLEIF) names a parent, and USAspending credits some
            of this organisation's registrations to someone else, or to
            the organisation itself.
brand       No independent source says anything, but USAspending's own
            history for the registration lists a parent that carries the
            organisation's brand while the current parent does not
            (V2X SYSTEMS credited to ITT CORPORATION, with V2X, INC. in the
            history). Weaker, so these come out as low confidence.

Each case carries the claim ids it rests on (EVIDENCE_FOR) and a plain
sentence saying why. The detector never changes anything.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from . import normalize as N
from .drift import REFERENCE_KINDS, SOURCE_LABEL, World

WEIGHT = {"ex21": 2, "wikidata": 1, "gleif": 1}
GENERIC = {"THE", "GENERAL", "NATIONAL", "AMERICAN", "UNITED", "INTERNATIONAL", "GLOBAL", "SYSTEMS",
           "TECHNOLOGIES", "TECHNOLOGY", "SERVICES", "FEDERAL", "US", "USA", "NORTH", "SOUTH", "ADVANCED",
           "APPLIED", "HEALTH", "SCIENCE", "SOLUTIONS", "GROUP", "AND", "OF"}


@dataclass
class Case:
    id: str
    subject: str
    detector: str
    kind: str              # missing | intermediate | conflict
    confidence: str        # high | medium | low
    dollars: float
    registrations: list
    credited_to: list
    suggested_parent: str
    evidence: list = field(default_factory=list)
    explanation: str = ""
    valid_from: str = ""

    def to_dict(self, world: World) -> dict:
        d = {k: getattr(self, k) for k in ("id", "subject", "detector", "kind", "confidence", "registrations",
                                           "credited_to", "suggested_parent", "evidence", "explanation",
                                           "valid_from")}
        d["dollars"] = round(self.dollars)
        d["subject_label"] = world.orgs[self.subject].label
        d["suggested_label"] = world.orgs[self.suggested_parent].label
        d["credited_labels"] = [world.orgs[o].label for o in self.credited_to]
        return d


def brand(name: str) -> str:
    for w in N.org_name(name).split():
        if len(w) >= 3 and w not in GENERIC:
            return w
    return ""


def _owned_by(world: World, child: str, parent: str) -> bool:
    return any(c.parent == parent for c in world.claims_about(child) if c.kind not in ("self",))


def _top_parent(world: World, start: str, refs_of) -> str:
    seen, cur = {start}, start
    for _ in range(3):
        up = Counter()
        for c in refs_of(cur):
            up[c.parent] += WEIGHT[c.kind]
        if not up:
            break
        nxt = up.most_common(1)[0][0]
        if nxt in seen:
            break
        seen.add(nxt)
        cur = nxt
    return cur


def _clean(name: str) -> str:
    return re.sub(r"\s*/[A-Z]{2}/\s*$", "", name).rstrip(". ")


def _money(x: float) -> str:
    return f"${x / 1e9:.2f}B" if x >= 1e9 else f"${x / 1e6:.0f}M"


def detect(world: World) -> list:
    def refs_of(org):
        return [c for c in world.claims_about(org) if c.kind in REFERENCE_KINDS]

    cases = []
    for org in sorted({r.org for r in world.registrations.values()}):
        regs = world.regs_of(org)
        refs = refs_of(org)
        label = world.orgs[org].label
        if refs:
            votes = Counter()
            for c in refs:
                votes[c.parent] += WEIGHT[c.kind]
            best = max(votes, key=lambda p: (votes[p], any(c.kind == "ex21" and c.parent == p for c in refs), p))
            target = _top_parent(world, best, refs_of)
            affected = [r for r in regs if world.base_parent(r) != target]
            if not affected:
                continue
            support = [c for c in refs if c.parent in (best, target)]
            kinds = {c.kind for c in support}
            confidence = "high" if ("ex21" in kinds or len(support) >= 2) else "medium"
            credited_to = sorted({world.base_parent(r) for r in affected})
            if credited_to == [org]:
                kind = "missing"
            elif all(_owned_by(world, c, target) for c in credited_to if c != org):
                kind = "intermediate"
            else:
                kind = "conflict"
            parts = []
            for c in sorted(support, key=lambda c: c.ref):
                when = f", filed {c.as_of}" if c.kind == "ex21" else (f", since {c.valid_from}" if c.valid_from else "")
                parts.append(f"{SOURCE_LABEL[c.kind]} names {_clean(c.parent_text)}{when}")
            dollars = sum(r.obligations for r in affected)
            who = "itself" if kind == "missing" else " / ".join(_clean(world.orgs[c].label) for c in credited_to)
            text = (f"USAspending credits {_money(dollars)} of FY2025 obligations for {_clean(label)} to {who}. "
                    + "; ".join(parts) + ".")
            evidence = [c.id for c in world.claims if c.registration in {r.rid for r in affected}
                        and c.kind in ("primary", "self")]
            evidence += [c.id for c in support]
            evidence += [c.id for c in world.claims_about(org) if c.kind == "history" and c.parent == target
                         and c.registration in {r.rid for r in affected}]
            valid_from = min((c.valid_from for c in support if c.valid_from), default="")
            cases.append(Case("", org, "reference", kind, confidence, dollars, [r.rid for r in affected],
                              credited_to, target, sorted(set(evidence)), text, valid_from))
            continue

        tok = brand(label)
        if not tok:
            continue
        for r in regs:
            base = world.base_parent(r)
            base_names = " ".join(N.org_name(n) for n in world.orgs[base].names).split()
            if base != org and tok in base_names:
                continue
            hist = [c for c in world.claims if c.registration == r.rid and c.kind == "history"
                    and tok in " ".join(N.org_name(n) for n in world.orgs[c.parent].names).split()
                    and c.parent != org]
            if not hist:
                continue
            target = Counter(c.parent for c in hist).most_common(1)[0][0]
            kind = "missing" if base == org else "conflict"
            who = "itself" if kind == "missing" else world.orgs[base].label
            text = (f"USAspending credits {_money(r.obligations)} for {r.name} to {who}, but its own history for this "
                    f"registration lists {world.orgs[target].label}, which carries the {tok} name. "
                    "No independent source was found.")
            evidence = [c.id for c in world.claims if c.registration == r.rid and c.kind in ("primary", "self")]
            evidence += [c.id for c in hist if c.parent == target]
            cases.append(Case("", org, "brand", kind, "low", r.obligations, [r.rid], [base], target,
                              sorted(set(evidence)), text))

    # merge brand cases on the same organisation and target into one
    merged = {}
    for c in cases:
        key = (c.subject, c.suggested_parent, c.detector)
        if key in merged:
            m = merged[key]
            m.dollars += c.dollars
            m.registrations += c.registrations
            m.credited_to = sorted(set(m.credited_to) | set(c.credited_to))
            m.evidence = sorted(set(m.evidence) | set(c.evidence))
        else:
            merged[key] = c
    out = sorted(merged.values(), key=lambda c: (-c.dollars, c.subject))
    for i, c in enumerate(out, start=1):
        c.id = f"M-{i:03d}"
    return out
