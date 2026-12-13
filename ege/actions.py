"""Governed actions on the parent-drift ontology, and the audit log.

Nothing in the source data is edited. Every change is an action with typed
parameters, a list of roles allowed to take it, and preconditions checked
against the current state. Each attempt, allowed or refused, is appended
to a hash-chained log: an entry's hash covers its content and the previous
entry's hash, so editing any past entry breaks every hash after it. The
ontology state at any version is the source data plus the log replayed up
to that point.

Roles
    agent     may flag a case or propose a correction, nothing else
    analyst   may also approve, reject, defer, merge and split

Approving needs a different actor from the one who proposed: the agent
holds one key and a person holds the other.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .drift import FY_END, FY_START, REFERENCE_KINDS, World, concentration

GENESIS = "0" * 64
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CLAIM_ID = re.compile(r"^C-\d{4}$")


class Refused(Exception):
    pass


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def entry_hash(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(canonical(body).encode("utf-8")).hexdigest()


def verify(log: list) -> tuple:
    """(True, None) if the chain is intact, else (False, seq of the first bad entry)."""
    prev = GENESIS
    for i, e in enumerate(log, start=1):
        if e.get("seq") != i or e.get("prev") != prev or entry_hash(e) != e.get("hash"):
            return False, i
        prev = e["hash"]
    return True, None


# ------------------------------------------------------------ action types
@dataclass
class Param:
    type: str                  # string | date | claim_ids | org | case | proposal | registrations
    description: str
    required: bool = True


@dataclass
class ActionType:
    name: str
    description: str
    roles: tuple
    params: dict
    changes_state: bool = True

    def schema(self) -> dict:
        props = {}
        for k, p in self.params.items():
            if p.type in ("claim_ids", "registrations"):
                props[k] = {"type": "array", "items": {"type": "string"}, "description": p.description}
            else:
                props[k] = {"type": "string", "description": p.description}
        return {"name": self.name, "description": self.description,
                "input_schema": {"type": "object", "properties": props,
                                 "required": [k for k, p in self.params.items() if p.required],
                                 "additionalProperties": False}}


ACTIONS = {a.name: a for a in [
    ActionType("flag_case", "Mark a mismatch case as needing a person's attention, with the reason and the "
               "source rows (claim ids) that raised it. Changes no ownership.",
               ("agent", "analyst"),
               {"case_id": Param("case", "case id, e.g. M-006"),
                "reason": Param("string", "one or two sentences"),
                "citations": Param("claim_ids", "claim ids from this case's evidence")}),
    ActionType("propose_correction", "Propose that a case's organisation be credited to a different parent "
               "from a given date. Stays pending until an analyst approves it. Must cite at least one claim from "
               "the case's evidence that names the proposed parent.",
               ("agent", "analyst"),
               {"case_id": Param("case", "case id"),
                "new_parent": Param("org", "organisation id of the proposed parent, e.g. org:lockheed-martin"),
                "effective_from": Param("date", "YYYY-MM-DD from which the new parent applies"),
                "rationale": Param("string", "why, in plain words"),
                "citations": Param("claim_ids", "claim ids from this case's evidence")}),
    ActionType("approve_correction", "Approve a pending proposal. The approver must not be the proposer.",
               ("analyst",),
               {"proposal_id": Param("proposal", "proposal id, e.g. P-0001"),
                "note": Param("string", "what the analyst checked", required=False)}),
    ActionType("reject_correction", "Reject a pending proposal, with a reason.", ("analyst",),
               {"proposal_id": Param("proposal", "proposal id"), "reason": Param("string", "why it is wrong")}),
    ActionType("defer_case", "Park a case until more evidence is available.", ("analyst",),
               {"case_id": Param("case", "case id"), "reason": Param("string", "what is missing")}),
    ActionType("merge_entities", "Treat two organisations as one legal entity from now on (the resolver kept "
               "them apart). The absorbed id becomes an alias of the kept one.", ("analyst",),
               {"keep": Param("org", "organisation id that stays"), "absorb": Param("org", "organisation id merged in"),
                "evidence": Param("string", "why they are the same entity")}),
    ActionType("split_entity", "Move some registrations out of an organisation into a new one (the resolver "
               "merged two legal entities).", ("analyst",),
               {"org": Param("org", "organisation id to split"),
                "registrations": Param("registrations", "recipient ids to move out"),
                "new_label": Param("string", "name of the new organisation"),
                "evidence": Param("string", "why they are different entities")}),
]}


# ------------------------------------------------------------------ state
@dataclass
class State:
    cases: dict
    proposals: dict = field(default_factory=dict)
    flags: list = field(default_factory=list)
    corrections: dict = field(default_factory=dict)     # subject org -> [new parent, effective_from, proposal]
    alias: dict = field(default_factory=dict)
    moved: dict = field(default_factory=dict)           # registration -> new org id
    new_orgs: dict = field(default_factory=dict)
    version: int = 0


def _clock():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Ontology:
    def __init__(self, world: World, cases: list, clock=_clock):
        self.world = world
        self.case_objs = {c.id: c for c in cases}
        self.claims = {c.id: c for c in world.claims}
        self.clock = clock
        self.log: list = []
        self.state = State(cases={c.id: {"status": "open"} for c in cases})

    # ---- reading
    def org_exists(self, oid: str) -> bool:
        return oid in self.world.orgs or oid in self.state.new_orgs

    def canon(self, oid: str) -> str:
        while oid in self.state.alias:
            oid = self.state.alias[oid]
        return oid

    def credited(self) -> dict:
        out = {}
        for reg in self.world.registrations.values():
            org = self.state.moved.get(reg.rid, reg.org)
            base = self.world.base_parent(reg)
            if base == reg.org:
                base = org
            fix = self.state.corrections.get(org) or self.state.corrections.get(self.canon(org))
            if fix and (fix[1] or FY_START) <= FY_END:
                base = fix[0]
            out[reg.rid] = self.canon(base)
        return out

    def concentration(self, top: int = 12) -> list:
        return concentration(self.world, self.credited(), top)

    # ---- the only way to change anything
    def execute(self, actor: str, role: str, action: str, params: dict) -> dict:
        params = params if isinstance(params, dict) else {"_raw": str(params)}
        try:
            detail = self._check_and_apply(actor, role, action, params)
            outcome = "applied"
        except Refused as exc:
            detail, outcome = {"error": str(exc)}, "refused"
        entry = {"seq": len(self.log) + 1, "at": self.clock(), "actor": actor, "role": role, "action": action,
                 "params": json.loads(canonical(params)), "outcome": outcome, "detail": detail,
                 "version": self.state.version, "prev": self.log[-1]["hash"] if self.log else GENESIS}
        entry["hash"] = entry_hash(entry)
        self.log.append(entry)
        return {"ok": outcome == "applied", **detail, "audit_seq": entry["seq"], "version": self.state.version}

    def _validate(self, at: ActionType, params: dict):
        extra = set(params) - set(at.params)
        if extra:
            raise Refused(f"unexpected parameter(s) {sorted(extra)}")
        for k, p in at.params.items():
            v = params.get(k)
            if v in (None, "", []):
                if p.required:
                    raise Refused(f"missing parameter {k}")
                continue
            if p.type in ("claim_ids", "registrations"):
                if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                    raise Refused(f"{k} must be a list of strings")
            elif not isinstance(v, str) or len(v) > 600:
                raise Refused(f"{k} must be a string of at most 600 characters")
            if p.type == "date" and not DATE.match(v):
                raise Refused(f"{k} must be YYYY-MM-DD")
            if p.type == "org" and not self.org_exists(v):
                raise Refused(f"unknown organisation {v}")
            if p.type == "case" and v not in self.case_objs:
                raise Refused(f"unknown case {v}")
            if p.type == "proposal" and v not in self.state.proposals:
                raise Refused(f"unknown proposal {v}")
            if p.type == "claim_ids" and not all(CLAIM_ID.match(x) and x in self.claims for x in v):
                raise Refused(f"{k} contains ids that are not source claims")

    def _check_and_apply(self, actor: str, role: str, action: str, params: dict) -> dict:
        at = ACTIONS.get(action)
        if at is None:
            raise Refused(f"no such action {action!r}")
        if role not in at.roles:
            raise Refused(f"role {role!r} may not {action}")
        self._validate(at, params)
        st = self.state

        if action in ("flag_case", "propose_correction"):
            case = self.case_objs[params["case_id"]]
            cited = params["citations"]
            outside = [c for c in cited if c not in case.evidence]
            if outside:
                raise Refused(f"citations {outside} are not evidence for {case.id}")
            if action == "flag_case":
                st.flags.append({"case": case.id, "by": actor, "reason": params["reason"]})
                if st.cases[case.id]["status"] == "open":
                    st.cases[case.id]["status"] = "flagged"
                st.version += 1
                return {"flagged": case.id}
            if st.cases[case.id]["status"] in ("approved", "rejected", "proposed"):
                raise Refused(f"{case.id} is {st.cases[case.id]['status']}; no new proposal accepted")
            new_parent = params["new_parent"]
            if self.canon(new_parent) == self.canon(case.subject):
                raise Refused("an organisation cannot be its own parent")
            if not any(self.claims[c].parent == new_parent for c in cited):
                raise Refused(f"no cited claim names {new_parent} as the parent")
            if not any(self.claims[c].kind in REFERENCE_KINDS + ("history",) for c in cited):
                raise Refused("cite at least one claim other than the USAspending parent field")
            pid = f"P-{len(st.proposals) + 1:04d}"
            st.proposals[pid] = {"id": pid, "case": case.id, "subject": case.subject, "new_parent": new_parent,
                                 "effective_from": params["effective_from"], "rationale": params["rationale"],
                                 "citations": cited, "proposer": actor, "status": "pending"}
            st.cases[case.id]["status"] = "proposed"
            st.version += 1
            return {"proposal": pid}

        if action in ("approve_correction", "reject_correction"):
            prop = st.proposals[params["proposal_id"]]
            if prop["status"] != "pending":
                raise Refused(f"{prop['id']} is already {prop['status']}")
            if action == "approve_correction":
                if prop["proposer"] == actor:
                    raise Refused("the proposer cannot approve their own proposal; a second person must")
                prop["status"], prop["decided_by"] = "approved", actor
                st.corrections[prop["subject"]] = [prop["new_parent"], prop["effective_from"], prop["id"]]
                st.cases[prop["case"]]["status"] = "approved"
            else:
                prop["status"], prop["decided_by"] = "rejected", actor
                st.cases[prop["case"]]["status"] = "rejected"
            st.version += 1
            return {"proposal": prop["id"], "status": prop["status"]}

        if action == "defer_case":
            cs = st.cases[params["case_id"]]
            if cs["status"] in ("approved", "rejected"):
                raise Refused(f"{params['case_id']} is already {cs['status']}")
            cs["status"] = "deferred"
            st.version += 1
            return {"deferred": params["case_id"]}

        if action == "merge_entities":
            keep, absorb = self.canon(params["keep"]), self.canon(params["absorb"])
            if keep == absorb:
                raise Refused("already the same organisation")
            st.alias[absorb] = keep
            st.version += 1
            return {"merged": absorb, "into": keep}

        if action == "split_entity":
            org = self.canon(params["org"])
            mine = {r.rid for r in self.world.registrations.values() if st.moved.get(r.rid, r.org) == org}
            move = params["registrations"]
            if not set(move) <= mine:
                raise Refused("some registrations do not belong to that organisation")
            if set(move) == mine:
                raise Refused("a split must leave at least one registration behind")
            new_id = f"org:split-{len(st.new_orgs) + 1}"
            st.new_orgs[new_id] = params["new_label"]
            for rid in move:
                st.moved[rid] = new_id
            st.version += 1
            return {"new_org": new_id, "moved": len(move)}
        raise Refused(f"{action} has no implementation")


def replay(world: World, cases: list, log: list) -> Ontology:
    """Rebuild the state from a log, after checking the chain. Refused
    entries are replayed too, so the rebuilt log is byte-identical."""
    ok, bad = verify(log)
    if not ok:
        raise ValueError(f"audit log fails verification at entry {bad}")
    times = iter([e["at"] for e in log])
    onto = Ontology(world, cases, clock=lambda: next(times))
    for e in log:
        onto.execute(e["actor"], e["role"], e["action"], e["params"])
    if [x["hash"] for x in onto.log] != [x["hash"] for x in log]:
        raise ValueError("log replays to a different state")
    return onto
