"""Measure the resolver against hand-made labels.

The labels in data/labels/ assign every organisation and person record a
"gold" entity. From that we get every true pair (two records that should
be merged) and compare it with the pairs the resolver actually merged.

Pairwise precision = merged pairs that are right / all merged pairs
Pairwise recall    = true pairs that were merged / all true pairs

There is also a noise test: copy the organisation records, damage the
names the way real data entry does (typos, dropped words, abbreviations),
and check how many copies still land in the right cluster.
"""
from __future__ import annotations

import csv
import random
from collections import defaultdict
from dataclasses import replace
from itertools import combinations
from pathlib import Path

from . import normalize as N
from .records import Record, load_records
from .resolve import resolve

LABELS = Path(__file__).resolve().parent.parent / "data" / "labels"


def load_gold(labels_dir: Path = LABELS) -> dict:
    """Return {(source, key): gold_entity} for orgs and people."""
    gold = {}
    for name in ("gold_orgs.csv", "gold_people.csv"):
        with open(labels_dir / name, newline="", encoding="utf-8") as f:
            rows = (line for line in f if not line.startswith("#"))
            for r in csv.DictReader(rows):
                gold[(r["source"], r["key"])] = r["gold_entity"]
    return gold


def gold_label(rec: Record, gold: dict):
    if rec.kind == "Organization":
        if rec.source == "sec":
            return gold.get(("sec", rec.ids["cik"]))
        if rec.source == "wikidata":
            return gold.get(("wikidata", rec.ids["wikidata"]))
        return gold.get(("usaspending", rec.name))
    if rec.kind == "Person":
        if rec.source == "sec":
            return "sec_owner:" + rec.ids["sec_owner_cik"]
        return gold.get(("wikidata", rec.ids["wikidata"]))
    return None


def _pairs_by(labels: dict) -> set:
    groups = defaultdict(list)
    for rid, lab in labels.items():
        groups[lab].append(rid)
    out = set()
    for members in groups.values():
        out |= set(combinations(sorted(members), 2))
    return out


def pair_scores(labels: dict, predicted: dict) -> dict:
    """Pairwise and entity-level agreement between two {rid: group} maps."""
    truth, pred = _pairs_by(labels), _pairs_by(predicted)
    tp, fp, fn = len(truth & pred), len(pred - truth), len(truth - pred)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    def groups(lab):
        g = defaultdict(set)
        for rid, x in lab.items():
            g[x].add(rid)
        return {frozenset(v) for v in g.values()}
    gg, pg = groups(labels), groups(predicted)
    return {"records": len(labels), "true_pairs": len(truth), "tp": tp, "fp": fp, "fn": fn,
            "precision": precision, "recall": recall, "f1": f1,
            "gold_entities": len(gg), "predicted_entities": len(pg), "entities_exact": len(gg & pg),
            "false_merges": sorted(pred - truth), "missed": sorted(truth - pred)}


def baseline_clusters(recs: list) -> dict:
    """The obvious alternative to a resolver: same cleaned name, same entity."""
    return {r.rid: "n:" + (N.org_name(r.name) or r.rid) for r in recs}


def score_kind(res, recs: list, gold: dict, kind: str) -> dict:
    rs = [r for r in recs if r.kind == kind]
    labels = {r.rid: gold_label(r, gold) for r in rs}
    missing = [r.rid for r, lab in zip(rs, labels.values()) if lab is None]
    if missing:
        raise ValueError(f"{len(missing)} {kind} records have no gold label, e.g. {missing[:3]}")
    truth = _pairs_by(labels)
    pred = _pairs_by({r.rid: res.cluster_of[r.rid] for r in rs})
    tp = len(truth & pred)
    fp = len(pred - truth)
    fn = len(truth - pred)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    def groups(lab):
        g = defaultdict(set)
        for rid, x in lab.items():
            g[x].add(rid)
        return {frozenset(v) for v in g.values()}
    gold_groups = groups(labels)
    pred_groups = groups({r.rid: res.cluster_of[r.rid] for r in rs})
    cand = res.candidates.get(kind, set())
    survived = len(truth & cand)
    return {
        "kind": kind, "records": len(rs), "true_pairs": len(truth),
        "all_pairs": len(rs) * (len(rs) - 1) // 2, "candidate_pairs": len(cand),
        "blocking_recall": survived / len(truth) if truth else 1.0,
        "tp": tp, "fp": fp, "fn": fn,
        "precision": precision, "recall": recall, "f1": f1,
        "gold_entities": len(gold_groups), "predicted_entities": len(pred_groups),
        "entities_exact": len(gold_groups & pred_groups),
        "false_merges": sorted(pred - truth), "missed": sorted(truth - pred),
    }


# --------------------------------------------------------------- noise test
_ABBREV = {"INTERNATIONAL": "INTL", "TECHNOLOGIES": "TECH", "CORPORATION": "CORP",
           "INCORPORATED": "INC", "SYSTEMS": "SYS", "COMPANY": "CO", "INDUSTRIES": "INDS",
           "APPLICATIONS": "APPS", "HOLDINGS": "HLDGS", "MISSION": "MSN"}


def damage(name: str, rng: random.Random) -> str:
    """One realistic mistake: typo, abbreviation, dropped suffix, or case/punctuation noise."""
    words = name.split()
    choice = rng.choice(["typo", "abbrev", "suffix", "punct"])
    if choice == "abbrev" and any(w.upper().strip(",.") in _ABBREV for w in words):
        return " ".join(_ABBREV.get(w.upper().strip(",."), w) for w in words)
    if choice == "suffix" and len(words) > 1:
        return " ".join(words[:-1])
    if choice == "punct":
        return name.lower().replace(",", "").replace(".", "") + " ."
    # typo: swap two neighbouring letters somewhere after the first two chars
    letters = list(name)
    idx = [i for i in range(2, len(letters) - 1) if letters[i].isalpha() and letters[i + 1].isalpha()]
    if not idx:
        return name + "X"
    i = rng.choice(idx)
    letters[i], letters[i + 1] = letters[i + 1], letters[i]
    return "".join(letters)


def noise_test(recs: list, gold: dict, seed: int = 7) -> dict:
    """Add a damaged, ID-free copy of every org record and see where it lands."""
    rng = random.Random(seed)
    orgs = [r for r in recs if r.kind == "Organization"]
    copies = []
    for r in orgs:
        copies.append(replace(
            r, rid=r.rid + ":noisy", name=damage(r.name, rng), aliases=[], ids={},
            addresses=list(r.addresses), attrs={**r.attrs, "copy_of": r.rid}))
    res = resolve(recs + copies, use_ids=True)
    ok = 0
    examples = []
    for c in copies:
        orig_gold = gold_label(next(o for o in orgs if o.rid == c.attrs["copy_of"]), gold)
        cluster = res.cluster_of[c.rid]
        mates = [m for m, root in res.cluster_of.items() if root == cluster and m != c.rid]
        mate_gold = {gold_label(res.records[m], gold) for m in mates if not m.endswith(":noisy")}
        if mate_gold == {orig_gold}:
            ok += 1
        elif len(examples) < 6:
            examples.append((res.records[c.attrs["copy_of"]].name, c.name, sorted(x or "?" for x in mate_gold)))
    by_clean = defaultdict(set)
    for o in orgs:
        by_clean[N.org_name(o.name)].add(gold_label(o, gold))
    base_ok = sum(1 for c in copies if by_clean.get(N.org_name(c.name)) ==
                  {gold_label(res.records[c.attrs["copy_of"]], gold)})
    return {"copies": len(copies), "placed_correctly": ok, "rate": ok / len(copies),
            "baseline_correct": base_ok, "examples": examples}


# ----------------------------------------------------------- held-out set
def load_heldout(path: Path = LABELS / "heldout_names.csv") -> tuple:
    recs, labels = [], {}
    with open(path, newline="", encoding="utf-8") as f:
        rows = (line for line in f if not line.startswith("#"))
        for i, r in enumerate(csv.DictReader(rows), start=1):
            rec = Record(rid=f"heldout:{i}", kind="Organization", source="usaspending", name=r["name"],
                         file="heldout_names.csv", row=i, ids={"uei": r["uei"]} if r["uei"] else {})
            recs.append(rec)
            labels[rec.rid] = r["gold_entity"]
    return recs, labels


def heldout() -> dict:
    """Score the frozen resolver on names it was never tuned on, next to the
    same-cleaned-name baseline, and count how often it abstains."""
    recs, labels = load_heldout()
    res = resolve(recs, use_ids=False)
    out = {"resolver": pair_scores(labels, {r.rid: res.cluster_of[r.rid] for r in recs}),
           "baseline": pair_scores(labels, baseline_clusters(recs))}
    review = res.needs_review("Organization")
    out["review"] = {"pairs": len(review),
                     "true_matches": sum(1 for x, y, _, _ in review if labels[x] == labels[y]),
                     "examples": [(res.records[x].name, res.records[y].name, round(s, 2), labels[x] == labels[y], why)
                                  for x, y, s, why in review[:8]]}
    out["names"] = {r.rid: r.name for r in recs}
    return out


def run(use_noise: bool = True, use_heldout: bool = True) -> dict:
    recs = load_records()
    gold = load_gold()
    out = {}
    for use_ids in (False, True):
        res = resolve(recs, use_ids=use_ids)
        out["ids" if use_ids else "names_only"] = {
            k: score_kind(res, recs, gold, k) for k in ("Organization", "Person")}
    orgs = [r for r in recs if r.kind == "Organization"]
    out["baseline_tuning"] = pair_scores({r.rid: gold_label(r, gold) for r in orgs}, baseline_clusters(orgs))
    if use_heldout:
        out["heldout"] = heldout()
    if use_noise:
        out["noise"] = noise_test(recs, gold)
    return out


def report(out: dict, recs=None) -> str:
    lines = []
    names = {r.rid: r.name for r in (recs or load_records())}
    for mode, title in (("names_only", "Names and addresses only (identifiers hidden)"),
                        ("ids", "With identifiers (CIK, UEI, Wikidata QID, SEC owner CIK)")):
        lines.append(f"## {title}")
        lines.append("| kind | records | true pairs | candidate pairs | blocking recall | precision | recall | F1 |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for k in ("Organization", "Person"):
            m = out[mode][k]
            lines.append(f"| {k} | {m['records']} | {m['true_pairs']} | {m['candidate_pairs']} of {m['all_pairs']} "
                         f"| {m['blocking_recall']:.3f} | {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} |")
        lines.append("")
        for k in ("Organization", "Person"):
            m = out[mode][k]
            lines.append(f"{k}: {m['entities_exact']} of {m['gold_entities']} true entities came out exactly right "
                         f"(resolver produced {m['predicted_entities']}).")
        lines.append("")
        for k in ("Organization", "Person"):
            m = out[mode][k]
            for label, pairs in (("wrong merge", m["false_merges"]), ("missed", m["missed"])):
                counts = defaultdict(int)
                for a, b in pairs:
                    counts[tuple(sorted((names[a], names[b])))] += 1
                for (x, y), c in sorted(counts.items()):
                    times = f" ({c} record pairs)" if c > 1 else ""
                    lines.append(f"- {label} ({k}): {x!r} / {y!r}{times}")
        lines.append("")
    if "baseline_tuning" in out:
        b = out["baseline_tuning"]
        lines.append("Baseline on the same records (merge only when the cleaned names are equal): "
                     f"precision {b['precision']:.3f}, recall {b['recall']:.3f}, F1 {b['f1']:.3f}, "
                     f"{b['entities_exact']} of {b['gold_entities']} entities exact.")
        lines.append("")
    if "heldout" in out:
        h = out["heldout"]
        lines.append("## Held-out names (thresholds frozen before these were labelled)")
        lines.append("| method | mentions | true pairs | precision | recall | F1 | entities exact |")
        lines.append("|---|---|---|---|---|---|---|")
        for key, title in (("resolver", "resolver, names only"), ("baseline", "same cleaned name")):
            m = h[key]
            lines.append(f"| {title} | {m['records']} | {m['true_pairs']} | {m['precision']:.3f} | {m['recall']:.3f} "
                         f"| {m['f1']:.3f} | {m['entities_exact']} of {m['gold_entities']} |")
        lines.append("")
        r = h["review"]
        lines.append(f"The resolver abstained on {r['pairs']} pairs (flagged for review instead of merging); "
                     f"{r['true_matches']} of them are true matches.")
        names = h["names"]
        for label, pairs in (("wrong merge", h["resolver"]["false_merges"]), ("missed", h["resolver"]["missed"])):
            counts = defaultdict(int)
            for a, b in pairs:
                counts[tuple(sorted((names[a], names[b])))] += 1
            for (x, y), c in sorted(counts.items()):
                lines.append(f"- {label}: {x!r} / {y!r}" + (f" ({c} pairs)" if c > 1 else ""))
        lines.append("")
    if "noise" in out:
        n = out["noise"]
        lines.append("## Noise test (damaged copies of every org name, identifiers removed)")
        lines.append(f"{n['placed_correctly']} of {n['copies']} copies landed in the right cluster ({n['rate']:.1%}). "
                     f"The same-cleaned-name baseline places {n['baseline_correct']} "
                     f"({n['baseline_correct'] / n['copies']:.1%}).")
        for orig, noisy, got in n["examples"]:
            where = "stayed on its own" if not got else f"joined {', '.join(got)}"
            lines.append(f"- {orig!r} -> {noisy!r} {where}")
    return "\n".join(lines)
