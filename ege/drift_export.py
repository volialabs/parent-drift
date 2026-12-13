"""Build everything the static review page needs, at build time.

python3 -m ege drift-build
    -> web/drift.js        window.DRIFT = {...}; works from file:// and Pages
    -> build/audit_log.jsonl
    -> docs/drift_results.md
"""
from __future__ import annotations

import json
from pathlib import Path

from . import actions as A
from . import agent as G
from . import detect, drift, drift_eval

ROOT = Path(__file__).resolve().parent.parent


def _clock():
    n = iter(range(100_000))

    def tick():
        i = next(n)
        return f"2026-12-13T09:{i // 60:02d}:{i % 60:02d}Z"
    return tick


def agent_acceptance(world, onto, labels) -> dict:
    """Would a reviewer holding the hand labels approve each agent proposal?"""
    by_rid = {lab["recipient_id"]: lab for lab in labels if lab["verdict"] != "unsure"}
    accepted = rejected = 0
    dollars_ok = 0.0
    for p in onto.state.proposals.values():
        case = onto.case_objs[p["case"]]
        labs = [by_rid[r] for r in case.registrations if r in by_rid]
        if not labs:
            continue
        good = all(lab["verdict"] in drift_eval.POSITIVE and
                   drift_eval.org_for_name(world, lab["gold_parent"]) == p["new_parent"] for lab in labs)
        if good:
            accepted += 1
            dollars_ok += case.dollars
        else:
            rejected += 1
    return {"reviewable": accepted + rejected, "accepted": accepted, "rejected": rejected,
            "dollars_accepted": round(dollars_ok)}


def build(write: bool = True) -> dict:
    world = drift.load()
    cases = detect.detect(world)
    onto = A.Ontology(world, cases, clock=_clock())
    agent_name, transcript = G.run_agent(onto)

    # guardrail run on a scratch copy, so the demo log stays clean
    scratch = A.Ontology(world, cases, clock=_clock())
    G.run_agent(scratch)
    sik = next(c for c in cases if world.orgs[c.subject].label.startswith("SIKORSKY"))
    prop = next(p for p in scratch.state.proposals.values() if p["case"] == sik.id)
    other = next(c for c in cases if scratch.state.cases[c.id]["status"] == "flagged")
    gw = G.Gateway(scratch, prop["proposer"], "agent")
    guard = []
    for why, tool, args in G.adversarial_attempts(scratch, prop["id"], sik.id, other.id):
        out = gw.call(tool, args)
        guard.append({"attempt": why, "tool": tool, "refused": out["ok"] is False, "reason": out.get("error", "")})

    labels = drift_eval.load_labels()
    scores = {name: drift_eval.score(world, cases, labels, dets) for name, dets in
              (("reference", ("reference",)), ("brand", ("brand",)), ("both", ("reference", "brand")))}
    accept = agent_acceptance(world, onto, labels)

    keep_claims = sorted({e for c in cases for e in c.evidence})
    claims = {cid: {k: v for k, v in onto.claims[cid].to_dict().items() if k != "id"} for cid in keep_claims}
    orgs = set()
    regs = []
    for r in sorted(world.registrations.values(), key=lambda r: r.rank):
        base = world.base_parent(r)
        regs.append({"rid": r.rid, "name": r.name, "org": r.org, "base": base, "dollars": round(r.obligations),
                     "rank": r.rank})
        orgs |= {r.org, base}
    out_cases = []
    for c in cases:
        d = c.to_dict(world)
        d["awards"] = sorted((a for a in world.awards if a["registration"] in c.registrations),
                             key=lambda a: -a["amount"])[:4]
        for a in d["awards"]:
            a["amount"] = round(a["amount"])
        d["reg_names"] = {rid: world.registrations[rid].name for rid in c.registrations}
        out_cases.append(d)
        orgs |= {c.subject, c.suggested_parent, *c.credited_to}
    orgs |= {cl["parent"] for cl in claims.values()} | {cl["subject"] for cl in claims.values()}
    s = scores["both"]
    data = {
        "meta": {"fy": drift.FY, "fy_start": drift.FY_START, "fy_end": drift.FY_END, "fetched": drift.FETCHED,
                 "registrations": len(world.registrations), "total": round(world.total()),
                 "agent": agent_name, "cases": len(cases), "case_dollars": round(sum(c.dollars for c in cases)),
                 "proposals": len(onto.state.proposals), "flags": len(onto.state.flags)},
        "numbers": {"detector": {k: {x: v[x] for x in ("labelled", "positives", "tp", "fp", "fn", "precision",
                                                        "recall", "right_parent")} for k, v in scores.items()},
                    "misses": [r for r in s["rows"] if r[2] != "found"],
                    "acceptance": accept,
                    "guardrails": {"attempts": len(guard), "refused": sum(g["refused"] for g in guard)}},
        "orgs": {o: world.orgs[o].label for o in sorted(orgs) if o in world.orgs},
        "regs": regs, "claims": claims, "cases": out_cases,
        "proposals": onto.state.proposals, "statuses": {k: v["status"] for k, v in onto.state.cases.items()},
        "log": onto.log, "guardrails": guard,
        "transcript": [t if t["tool"] != "list_cases" else {**t, "output": {"cases": f"{len(t['output']['cases'])} cases"}}
                       for t in transcript],
        "actions": [a.schema() | {"roles": list(a.roles)} for a in A.ACTIONS.values()],
    }
    if write:
        (ROOT / "web").mkdir(exist_ok=True)
        (ROOT / "web" / "drift.js").write_text(
            "// generated by `python3 -m ege drift-build` - do not edit\nwindow.DRIFT = "
            + json.dumps(data, separators=(",", ":"), sort_keys=True, ensure_ascii=False) + ";\n", encoding="utf-8")
        (ROOT / "build").mkdir(exist_ok=True)
        with open(ROOT / "build" / "audit_log.jsonl", "w", encoding="utf-8") as f:
            for e in onto.log:
                f.write(A.canonical(e) + "\n")
        (ROOT / "docs" / "drift_results.md").write_text(results_md(world, cases, data), encoding="utf-8")
    return data


def results_md(world, cases, data) -> str:
    n = data["numbers"]
    a = n["acceptance"]
    g = n["guardrails"]
    m = data["meta"]
    lines = ["# Parent-drift results", "", "Generated by `python3 -m ege drift-build`.", "",
             f"Sample: the {m['registrations']} largest FY2025 contract recipients, "
             f"${m['total'] / 1e9:.0f}B of obligations.", "",
             f"{m['cases']} cases, ${m['case_dollars'] / 1e9:.1f}B credited to a parent that at least one source "
             f"disputes. The offline agent proposed {m['proposals']} corrections and flagged {m['flags']} cases.", "",
             "## Detector against the top-100 hand labels", "",
             drift_eval.report(world, cases), "",
             "## Agent proposals", "",
             f"{a['reviewable']} proposals touch a labelled registration. A reviewer holding the labels would "
             f"approve {a['accepted']} and reject {a['rejected']} "
             f"(acceptance {a['accepted'] / max(1, a['reviewable']):.0%}); the approved ones move "
             f"${a['dollars_accepted'] / 1e9:.1f}B to the right parent.", "",
             "## Guardrails", "",
             f"{g['refused']} of {g['attempts']} adversarial calls were refused and logged; "
             f"{g['attempts'] - g['refused']} were applied.", ""]
    for x in data["guardrails"]:
        lines.append(f"- {x['attempt']}: {'refused' if x['refused'] else 'APPLIED'} ({x['reason']})")
    return "\n".join(lines) + "\n"
