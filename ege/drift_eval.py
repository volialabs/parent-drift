"""Score the detectors against the hand labels for the top 100 recipients.

A labelled registration is a positive when its verdict is wrong_group,
within_group or missing (its dollars do not reach the true parent).
"unsure" rows are left out. The detector "finds" a registration when any
case lists it; a case's suggested parent is "right" when it resolves to
the labelled parent.
"""
from __future__ import annotations

import csv
from pathlib import Path

from . import normalize as N
from .drift import World

LABELS = Path(__file__).resolve().parent.parent / "data" / "drift" / "labels" / "top100_parents.csv"
POSITIVE = {"wrong_group", "within_group", "missing"}


def load_labels(path: Path = LABELS) -> list:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(line for line in f if not line.startswith("#")))


def org_for_name(world: World, name: str) -> str:
    key = N.org_name(name)
    for o in world.orgs.values():
        if key in {N.org_name(n) for n in o.names}:
            return o.id
    return ""


def score(world: World, cases: list, labels: list | None = None, detectors=("reference", "brand")) -> dict:
    labels = labels or load_labels()
    flagged = {}
    for c in cases:
        if c.detector in detectors:
            for rid in c.registrations:
                flagged[rid] = c
    tp = fp = fn = right = 0
    rows = []
    for lab in labels:
        if lab["verdict"] == "unsure":
            continue
        pos = lab["verdict"] in POSITIVE
        case = flagged.get(lab["recipient_id"])
        if pos and case:
            tp += 1
            ok = case.suggested_parent == org_for_name(world, lab["gold_parent"])
            right += ok
            rows.append((lab["rank"], lab["name"], "found", case.id, "right parent" if ok else "wrong parent"))
        elif pos:
            fn += 1
            rows.append((lab["rank"], lab["name"], "missed", "", lab["verdict"]))
        elif case:
            fp += 1
            rows.append((lab["rank"], lab["name"], "false alarm", case.id, lab["note"]))
    labelled = sum(1 for lab in labels if lab["verdict"] != "unsure")
    return {"labelled": labelled, "positives": tp + fn, "tp": tp, "fp": fp, "fn": fn,
            "precision": tp / (tp + fp) if tp + fp else 1.0, "recall": tp / (tp + fn) if tp + fn else 1.0,
            "right_parent": right, "rows": rows}


def report(world: World, cases: list) -> str:
    lines = ["| detector | labelled | positives | found | false alarms | missed | precision | recall | right parent |",
             "|---|---|---|---|---|---|---|---|---|"]
    for name, dets in (("reference only", ("reference",)), ("brand only", ("brand",)),
                       ("both", ("reference", "brand"))):
        s = score(world, cases, detectors=dets)
        lines.append(f"| {name} | {s['labelled']} | {s['positives']} | {s['tp']} | {s['fp']} | {s['fn']} "
                     f"| {s['precision']:.2f} | {s['recall']:.2f} | {s['right_parent']} of {s['tp']} |")
    s = score(world, cases)
    lines.append("")
    for rank, name, what, cid, note in s["rows"]:
        if what != "found" or note != "right parent":
            lines.append(f"- rank {rank} {name}: {what} {cid} ({note})")
    return "\n".join(lines)
