"""Cleaning rules for names and addresses.

These are deliberately plain: upper-case, strip punctuation, expand or
drop the handful of words that differ between sources for no reason
("CORP" vs "CORPORATION", "DRIVE" vs "DR"). Anything smarter belongs in
the resolver, where it can be explained.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Words that say what kind of legal wrapper a company is, not which company.
LEGAL_SUFFIXES = {
    "INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LLC",
    "LP", "LLP", "LTD", "LIMITED", "PLC",
}
STOP_LEADING = {"THE"}

_STATE_TAG = re.compile(r"/[A-Z]{2}/")         # SEC adds "/DE/" for Delaware
_NON_ALNUM = re.compile(r"[^A-Z0-9 ]+")
_SPACES = re.compile(r"\s+")


def _clean(text: str) -> str:
    t = (text or "").upper()
    t = _STATE_TAG.sub(" ", t)
    t = t.replace("&", " AND ")
    # "L.L.C." and "L.P." -> "LLC" / "LP" before punctuation becomes spaces
    t = re.sub(r"\bL\.\s?L\.\s?C\.?", "LLC", t)
    t = re.sub(r"\bL\.\s?P\.?", "LP", t)
    t = _NON_ALNUM.sub(" ", t)
    return _SPACES.sub(" ", t).strip()


def org_name(text: str) -> str:
    """Normalise an organisation name for comparison.

    >>> org_name("The Boeing Company")
    'BOEING'
    >>> org_name("NORTHROP GRUMMAN CORP /DE/")
    'NORTHROP GRUMMAN'
    """
    tokens = _clean(text).split()
    while tokens and tokens[0] in STOP_LEADING:
        tokens = tokens[1:]
    while tokens and tokens[-1] in LEGAL_SUFFIXES:
        tokens = tokens[:-1]
    # a suffix can also sit in the middle: "CACI INC FEDERAL"
    tokens = [t for t in tokens if t not in LEGAL_SUFFIXES] or tokens
    return " ".join(tokens)


# ------------------------------------------------------------------ people
NAME_SUFFIXES = {"JR", "SR", "II", "III", "IV"}
SURNAME_PARTICLES = {"ST", "DE", "DA", "DI", "DEL", "LA", "LE", "VAN", "VON"}
NICKNAMES = {
    # small, hand-written; enough to show the idea
    "ALEX": "ALEXANDER", "AL": "ALBERT", "BOB": "ROBERT", "ROB": "ROBERT",
    "BILL": "WILLIAM", "WILL": "WILLIAM", "JIM": "JAMES", "JIMMY": "JAMES",
    "GREG": "GREGORY", "KATHY": "KATHLEEN", "KATE": "KATHERINE",
    "MIKE": "MICHAEL", "TOM": "THOMAS", "DAN": "DANIEL", "DAVE": "DAVID",
    "STEVE": "STEVEN", "CHRIS": "CHRISTOPHER", "NICK": "NICHOLAS",
    "TONY": "ANTHONY", "PAT": "PATRICIA", "LIZ": "ELIZABETH", "BEN": "BENJAMIN",
}


@dataclass(frozen=True)
class PersonName:
    first: str
    last: str
    middles: tuple = field(default_factory=tuple)
    suffix: str = ""

    @property
    def key(self) -> str:
        return f"{self.last}|{self.first[:1]}"

    def display(self) -> str:
        parts = [self.first.title()] + [m.title() for m in self.middles] + [self.last.title()]
        return " ".join(p for p in parts if p)


def person_name(text: str, order: str = "first_last") -> PersonName:
    """Parse a person's name.

    order="last_first" is the SEC Form 4 style ("TAICLET JAMES D JR"),
    order="first_last" is the ordinary style ("James D. Taiclet").
    """
    tokens = _clean(text).split()
    suffix = ""
    while tokens and tokens[-1] in NAME_SUFFIXES:
        suffix = tokens.pop()
    if not tokens:
        return PersonName("", "")
    if order == "last_first":
        if len(tokens) >= 3 and tokens[0] in SURNAME_PARTICLES:
            last, rest = f"{tokens[0]} {tokens[1]}", tokens[2:]
        else:
            last, rest = tokens[0], tokens[1:]
        first = rest[0] if rest else ""
        middles = tuple(rest[1:])
    else:
        if len(tokens) >= 3 and tokens[-2] in SURNAME_PARTICLES:
            last, rest = f"{tokens[-2]} {tokens[-1]}", tokens[:-2]
        else:
            last, rest = tokens[-1], tokens[:-1]
        first = rest[0] if rest else ""
        middles = tuple(rest[1:])
    return PersonName(first=first, last=last, middles=middles, suffix=suffix)


def canonical_first(name: str) -> str:
    return NICKNAMES.get(name, name)


# --------------------------------------------------------------- addresses
STREET_WORDS = {
    "STREET": "ST", "AVENUE": "AVE", "AV": "AVE", "BOULEVARD": "BLVD",
    "DRIVE": "DR", "ROAD": "RD", "LANE": "LN", "COURT": "CT", "PLACE": "PL",
    "PARKWAY": "PKWY", "HIGHWAY": "HWY", "CIRCLE": "CIR", "SQUARE": "SQ",
    "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W",
    "SUITE": "STE", "FLOOR": "FL",
}
UNIT_WORDS = {"STE", "FL", "UNIT", "APT", "RM", "ROOM", "BLDG"}


@dataclass(frozen=True)
class Address:
    street: str      # normalised "6801 ROCKLEDGE DR"
    city: str
    state: str
    zip5: str

    @property
    def key(self) -> str:
        """Two addresses with the same key are treated as the same place."""
        return f"{self.street}|{self.zip5}" if self.zip5 else f"{self.street}|{self.city}|{self.state}"

    def display(self) -> str:
        return f"{self.street}, {self.city} {self.state} {self.zip5}".strip()


def address(street: str, city: str = "", state: str = "", zipcode: str = "") -> Address | None:
    """Normalise a street address. Returns None when there is no street.

    Drops "C/O <company>" prefixes and unit numbers (suite, floor), because
    a suite change does not make a different building for our purposes.
    """
    s = (street or "").upper()
    # "C/O GENERAL DYNAMICS CORPORATION 11011 SUNSET HILLS ROAD" -> from the number on
    if s.startswith("C/O"):
        m = re.search(r"\d", s)
        s = s[m.start():] if m else ""
    s = re.sub(r"(?<=\d),", "", s)       # "2980, FAIRVIEW" -> "2980 FAIRVIEW"
    s = s.replace("#", " UNIT ")
    tokens = _NON_ALNUM.sub(" ", s.replace(".", "")).split()
    tokens = [STREET_WORDS.get(t, t) for t in tokens]
    out: list[str] = []
    skip_next = False
    for t in tokens:
        if skip_next:
            skip_next = False
            continue
        if t in UNIT_WORDS:
            skip_next = True          # drop the unit word and its number
            continue
        out.append(t)
    norm = " ".join(out)
    if not norm:
        return None
    z = re.sub(r"\D", "", zipcode or "")[:5]
    return Address(street=norm, city=_clean(city), state=_clean(state), zip5=z)
