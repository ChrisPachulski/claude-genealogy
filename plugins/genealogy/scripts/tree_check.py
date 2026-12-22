#!/usr/bin/env python3
"""Find the parent links in a GEDCOM file that are most likely to be wrong.

Every link between a child and a parent is weighed against what is usual for real families (ages,
gaps between births, marriages, deaths) and against the customs of the tree itself (how far families
move, how surnames and first names pass down). People elsewhere in the tree who fit the child better
are scored as rivals and named. Nothing leaves this machine, and the output can name living people.
"""

from __future__ import annotations

import argparse
import gc
import json
import math
import multiprocessing
import os
import random
import re
import shlex
import sys
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from html import escape
from pathlib import Path
from typing import Iterable

import gedcom
from tree_validate import Issue

YEAR = 365.2425
FATHER, MOTHER = 0, 1
PARALLEL_LINKS = 6000  # below this a single process is quicker
MANY = 16  # families of one person that are compared; only records shared by strangers have more


@dataclass(frozen=True)
class Finding:
    child: str
    parent: str
    family: str
    p_wrong: float
    at_risk: int
    reasons: list[str] = field(default_factory=list)
    settle: str = ""
    rival: str | None = None
    impossible: bool = False
    rival_family: str | None = None
    verdict: str = ""
    child_name: str = ""
    parent_name: str = ""
    rival_name: str | None = None


# ---------------------------------------------------------------- names


_LETTERS = str.maketrans({"ł": "l", "ø": "o", "æ": "ae", "œ": "oe", "đ": "d", "ð": "d", "þ": "th", "ı": "i"})
_UNKNOWN = {
    "",
    "unknown",
    "unk",
    "nn",
    "n",
    "unbekannt",
    "inconnu",
    "inconnue",
    "okand",
    "ukjent",
    "ukendt",
    "living",
    "private",
    "onbekend",
    "desconocido",
    "desconocida",
    "sconosciuto",
    "nieznany",
    "nieznana",
    "nieznane",
    "mr",
    "mrs",
    "miss",
    "unnamed",
    "stillborn",
    "infant",
    "baby",
    "child",
    "son",
    "daughter",
}
_PARTICLES = {
    "van",
    "von",
    "de",
    "der",
    "den",
    "het",
    "ten",
    "ter",
    "du",
    "des",
    "del",
    "della",
    "di",
    "da",
    "la",
    "le",
    "les",
    "af",
    "av",
    "zu",
    "zum",
    "zur",
    "of",
    "the",
    "y",
    "e",
    "i",
}
_NICKNAMES = {
    nick: full
    for full, nicks in {
        "william": "bill will wm willie billy willm",
        "elizabeth": "eliza betty beth lizzie elisabeth bess betsy bessie",
        "margaret": "maggie peggy margt meg margareta margaretha margarethe",
        "john": "jno jack johnny",
        "james": "jas jim jimmy",
        "robert": "bob rob robt bobby",
        "thomas": "thos tom tommy",
        "charles": "chas charlie",
        "george": "geo",
        "edward": "ed ned edw eddie",
        "richard": "dick rich richd",
        "joseph": "jos joe",
        "mary": "molly polly mollie",
        "sarah": "sally sallie sara",
        "ann": "anne anna annie nancy",
        "catherine": "katherine kate katharine cathrine kathryn katie",
        "samuel": "sam saml",
        "benjamin": "ben benj",
        "daniel": "dan danl",
        "henry": "harry hy",
        "frederick": "fred fredk",
        "alexander": "alex alexr sandy",
        "martha": "patsy",
        "jane": "jean",
        "ellen": "helen nellie",
        "michael": "mike",
        "johann": "johan joh johannes joannes",
        "maria": "marie",
        "jan": "ioannes",
        "jacobus": "jacob",
        "stanislaw": "stanislaus",
        "wojciech": "adalbertus",
        "agnieszka": "agnes",
    }.items()
    for nick in nicks.split()
}


@lru_cache(maxsize=None)
def plain(text: str) -> str:
    """Lower-case, without accents or punctuation, so spellings can be compared."""
    folded = unicodedata.normalize("NFKD", text.casefold().translate(_LETTERS))
    kept = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^\w\s]|_", " ", kept).split())


@lru_cache(maxsize=None)
def given_tokens(text: str) -> tuple[str, ...]:
    tokens = [token for token in plain(text).split() if token not in _UNKNOWN and not token.isdigit()]
    return tuple(_NICKNAMES.get(token, token) for token in tokens if len(token) > 1)


@lru_cache(maxsize=None)
def surname_key(text: str) -> str:
    words = plain(text).split()
    core = [word for word in words if word not in _PARTICLES] or words
    joined = "".join(core)
    return "" if joined in _UNKNOWN or len(joined) < 2 else joined


@lru_cache(maxsize=None)
def spelling(key: str) -> str:
    """A name with the usual spelling differences removed: Smyth is Smith, Kowalska is Kowalski."""
    text = key
    for old, new in (
        ("sch", "s"),
        ("sh", "s"),
        ("sz", "s"),
        ("ph", "f"),
        ("ck", "k"),
        ("ght", "t"),
        ("gh", "g"),
        ("th", "t"),
        ("dt", "t"),
        ("cz", "c"),
        ("tz", "z"),
        ("wr", "r"),
        ("kn", "n"),
    ):
        text = text.replace(old, new)
    text = re.sub(r"sk[aiey]$", "sk", text)
    text = re.sub(r"(ov|ev|in)a$", r"\1", text)
    text = text.translate(str.maketrans("cqzwyjdb", "kksviitp"))
    return re.sub(r"(.)\1+", r"\1", text)


@lru_cache(maxsize=None)
def sound(key: str) -> str:
    """Consonants only: a loose key for collecting names that might be the same."""
    if not key:
        return ""
    text = spelling(key)
    head = "a" if text[0] in "aeiou" else text[0]
    return re.sub(r"(.)\1+", r"\1", head + re.sub(r"[aeiouh]", "", text[1:]))


@lru_cache(maxsize=200_000)
def near_spelling(left: str, right: str) -> bool:
    left, right = spelling(left), spelling(right)
    if left == right:
        return True
    shorter = min(len(left), len(right))
    room = 0 if shorter < 4 else 1 if shorter < 8 else 2
    if abs(len(left) - len(right)) > room:
        return False
    previous = list(range(len(right) + 1))
    for row, a in enumerate(left, 1):
        current = [row]
        for column, b in enumerate(right, 1):
            current.append(min(previous[column] + 1, current[-1] + 1, previous[column - 1] + (a != b)))
        previous = current
    return previous[-1] <= room


_PATRONYMIC = re.compile(
    r"(sson|son|sen|zoon|sdr|sdatter|datter|sdotter|dotter|sdottir|dottir|sdochter|dochter|dr|szn|se|"
    r"sz|sd|ovich|evich|ovna|evna|owicz|ewicz|ov|ev|ova|eva|ides|poulos|opoulos|ian|yan|oglu|escu|ez|es|s|z)$"
)


@lru_cache(maxsize=200_000)
def is_patronymic_of(word: str, father_given: str) -> bool:
    """True when word reads as "child of father_given" (Hansen, Hansdotter, Petrovich, ap Rhys)."""
    if len(father_given) < 2 or len(word) < 3:
        return False
    match = _PATRONYMIC.search(word)
    if match is None:
        return False
    stem, name = word[: match.start()], father_given
    if len(stem) < 2:
        return False
    if stem == name or stem + "s" == name or stem == name.rstrip("aeious"):
        return True
    return (
        len(stem) >= 3
        and len(name) >= 3
        and (sound(stem) == sound(name) or sound(stem) == sound(name.rstrip("aeious")))
    )


# ---------------------------------------------------------------- how likely ages and gaps are


def _bell(x: float, mean: float, sd: float) -> float:
    return math.exp(-0.5 * ((x - mean) / sd) ** 2) / (sd * 2.5066282746)


def _birth_age(role: int, age: float) -> float:
    """Share of births per year of a parent's age, in recorded families."""
    if role == MOTHER:
        density = 0.8 * _bell(age, 27.5, 6.2) + 0.2 * _bell(age, 36, 5.0)
        return density / ((1 + math.exp((15.0 - age) * 1.6)) * (1 + math.exp((age - 46.5) * 1.3)))
    density = 0.72 * _bell(age, 30.5, 6.3) + 0.25 * _bell(age, 40, 8.0) + 0.03 * _bell(age, 54, 9.0)
    return density / ((1 + math.exp((16.5 - age) * 1.4)) * (1 + math.exp((age - 72) * 0.7)))


def _stray_age(_role: int, age: float) -> float:
    """The same for a wrongly attached parent: usually the right era, often not the right age."""
    return 0.70 * _bell(age, 32, 17) + 0.25 * _bell(age, 30, 45) + 0.0002


def _marriage_age(_role: int, age: float) -> float:
    density = 0.75 * _bell(age, 25.5, 4.8) + 0.25 * _bell(age, 36, 10)
    return density / (1 + math.exp((14.5 - age) * 1.5))


def _spouse_gap(_role: int, gap: float) -> float:
    return 0.8 * _bell(gap, 3, 4.5) + 0.2 * _bell(gap, 6, 11)


def _stray_gap(_role: int, gap: float) -> float:
    return 0.7 * _bell(gap, 2, 15) + 0.3 * _bell(gap, 0, 40)


def _since_marriage(_role: int, years: float) -> float:
    if years < 0:
        return 0.10 * math.exp(years / 3.0) / 3.0
    return 0.90 * max(0.0, 1 - years / 27.0) * (2 / 27.0) * (1.25 if years < 3 else 0.96)


def _stray_marriage(_role: int, years: float) -> float:
    return 0.85 * _bell(years, 8, 16) + 0.15 * _bell(years, 8, 45)


_CURVES = {
    "birth": (_birth_age, _stray_age),
    "marriage": (_marriage_age, _stray_age),
    "spouse": (_spouse_gap, _stray_gap),
    "since": (_since_marriage, _stray_marriage),
}
_SD_STEPS = (0.0, 0.4, 1.0, 2.0, 3.5, 5.5, 8.0, 12.0, 18.0)
_NODES = [(z / 2.0, _bell(z / 2.0, 0, 1) * 0.5) for z in range(-6, 7)]


@lru_cache(maxsize=None)
def _curve_cell(curve: str, role: int, step: int, half_years: int) -> float:
    usual, stray = _CURVES[curve]
    centre, sd = half_years / 2.0, _SD_STEPS[step]
    if sd == 0:
        good, bad = usual(role, centre), stray(role, centre)
    else:
        good = sum(weight * usual(role, centre + z * sd) for z, weight in _NODES)
        bad = sum(weight * stray(role, centre + z * sd) for z, weight in _NODES)
    return math.log((0.997 * good + 0.003 * bad) / bad)


def curve_score(curve: str, role: int, value: float, sd: float) -> float:
    """Log odds that this value belongs to a true link rather than a stray one (0 = no opinion)."""
    if sd > 20:
        return 0.0
    if value < -150 or value > 200:
        return -5.8
    return _curve_cell(curve, role, bisect_left(_SD_STEPS, sd * 0.8), round(value * 2))


def _gap_density(gap: float) -> float:
    if gap < 0.04:
        return 0.35  # twins, spread over a fortnight
    if gap < 0.7:
        return 0.0004
    base = 0.70 * _bell(math.log(gap / 2.2), 0, 0.38) / gap + 0.22 * _bell(math.log(gap / 5.0), 0, 0.55) / gap
    base += 0.08 * math.exp(-gap / 12.0) / 12.0
    return base * min(1.0, max(0.05, (gap - 0.7) * 5))


_GAP_BLUR = (0.0, 0.42, 0.7, 2.0)
_GAP_STEP = 0.1
_GAP_CELLS = 451


@lru_cache(maxsize=None)
def _gap_tables(level: int) -> tuple[list[float], list[float]]:
    blur = _GAP_BLUR[level]
    exact = [_gap_density(i * _GAP_STEP) for i in range(_GAP_CELLS)]
    if blur:
        reach = range(-int(3 * blur / _GAP_STEP), int(3 * blur / _GAP_STEP) + 1)
        kernel = [(k, _bell(k * _GAP_STEP, 0, blur) * _GAP_STEP) for k in reach]
        single = [
            sum(weight * exact[abs(i + k)] for k, weight in kernel if abs(i + k) < _GAP_CELLS)
            for i in range(_GAP_CELLS)
        ]
    else:
        single = exact
    single = [max(value, 0.0004) for value in single]
    room = []  # expected number of births that fit between two siblings this far apart
    for i in range(_GAP_CELLS):
        between = sum(single[j] * single[i - j] for j in range(i + 1)) * _GAP_STEP
        room.append(min(6.0, between / single[i]))
    return single, room


# ---------------------------------------------------------------- scores learned from the tree


class Custom:
    """How much each kind of match speaks for a true link, counted in this tree.

    Counts come from the tree's own links and from strangers of the same era; a tree too small to
    teach much falls back on the general shares given in `usual`.
    """

    def __init__(self, usual: dict, trust: float = 25.0, limit: float = 4.0) -> None:
        self.usual, self.trust, self.limit = usual, trust, limit
        self.linked: dict = defaultdict(Counter)
        self.strangers: dict = defaultdict(Counter)
        self.cache: dict = {}

    def learn(self, key: object, scopes: Iterable, linked: bool) -> None:
        if key is None:
            return
        table = self.linked if linked else self.strangers
        for scope in scopes:
            table[scope][key] += 1

    def _share(self, table: dict, key: object, scopes: tuple, side: int) -> float:
        share = self.usual.get(key, (0.01, 0.01))[side]
        for scope in scopes:
            counts = table.get(scope)
            if counts:
                share = (counts[key] + self.trust * share) / (counts.total() + self.trust)
        return share

    def score(self, key: object, scopes: tuple) -> float:
        if key is None:
            return 0.0
        slot = (key, scopes)
        value = self.cache.get(slot)
        if value is None:
            ratio = self._share(self.linked, key, scopes, 0) / self._share(self.strangers, key, scopes, 1)
            value = self.cache[slot] = max(-self.limit, min(self.limit, math.log(ratio)))
        return value


# General shares (among true links, among strangers) used until the tree has taught its own.
_SURNAME_USUAL = {
    "same": (0.80, 0.30),
    "close": (0.05, 0.05),
    "patronymic": (0.05, 0.02),
    "part": (0.03, 0.02),
    "mother": (0.01, 0.005),
    "married": (0.03, 0.05),
    "different": (0.03, 0.55),
}
_MATERNAL_USUAL = {"same": (0.03, 0.03), "close": (0.01, 0.02), "part": (0.02, 0.02), "different": (0.94, 0.93)}
_SIBLING_USUAL = {"same": (0.90, 0.35), "close": (0.05, 0.05), "part": (0.02, 0.02), "different": (0.03, 0.58)}
_TWIN_NAME_USUAL = {"none": (0.965, 0.90), "dead": (0.02, 0.01), "unclear": (0.012, 0.04), "alive": (0.003, 0.05)}
_OVERLAP_USUAL = {"no": (0.99, 0.80), "yes": (0.01, 0.20)}


def _place_usual() -> dict:
    table = {}
    # rank: 0 nothing shared, then rarer shared place parts; odd ranks could not be compared further
    linked = (0.10, 0.02, 0.10, 0.06, 0.12, 0.10, 0.10, 0.40)
    strangers = (0.45, 0.06, 0.24, 0.10, 0.07, 0.03, 0.02, 0.03)
    for rank in range(8):
        for extra in range(4):
            table[(rank, extra)] = (linked[rank] / 3, strangers[rank] / 3)
    return table


# ---------------------------------------------------------------- the model


# Every number from here to OUTSIDE, and the curve in recalibrated(), was fitted on five practice trees,
# none of which carries a notice against sharing: one of European royalty, one of US presidents, the
# example tree that comes with Gramps, and two invented parishes. None of their contents are here.

# How strongly each answer counts when two families compete for one child. Fitted by asking which
# weights let the recorded family win against its rivals in trees nobody had tampered with.
CONTEST: dict[str, float] = {
    "age": 0.25,
    "death": 0.2,
    "surname": 0.6,
    "home": 0.2,
    "naming": 0.9,
    "overlap": 0.6,
    "spacing": 0.85,
    "since": 0.65,
    "place": 0.7,
    "siblings": 0.4,
    "twin": 1.05,
    "later": 0.85,
}
FEATURES = (
    "age",
    "death",
    "surname",
    "home",
    "naming",
    "overlap",
    "spacing",
    "since",
    "place",
    "siblings",
    "twin",
    "later",
    "partner",
    "couple",
    "others",
    "rival",
    "namesake",
    "uncited",
)
# How strongly each answer counts towards the chance that a link is wrong. Fitted on the practice trees
# with known planted mistakes; leaving any one tree out of the fit changes these little. Surnames are
# not missing: they speak through "rival", which compares every answer for this family with the same
# answers for the others, and for parents outside the tree.
WEIGHTS: dict[str, float] = {
    "age": 0.05,
    "death": 0.3,
    "home": 0.3,
    "naming": 0.15,
    "spacing": 0.15,
    "place": 0.2,
    "twin": 0.35,
    "later": 0.2,
    "others": 0.15,
    "rival": 0.9,
    "uncited": 0.15,
}
BIAS = -5.3
OF_PARENT, OF_FAMILY = FEATURES[:6], FEATURES[6:12]
HEAD_START = {"remarried": 1.0, "namesake": 0.0, "kin": -1.5, "surname": -2.0}
OUTSIDE = -6.0  # head start of parents who are not in the tree at all, of whom nothing is known
REACH = 3  # how many steps of kinship a missing birth year is worked out from


def _combine(clues: list[tuple[float, float]]) -> tuple[float, float] | None:
    if not clues:
        return None
    weight = sum(1 / (spread * spread) for _, spread in clues)
    return sum(year / (spread * spread) for year, spread in clues) / weight, max(5.0, weight**-0.5)


class Model:
    """The tree in compact arrays, the customs learned from it, and the score of any child-parent pair."""

    def __init__(self, doc: gedcom.Document) -> None:
        self.doc = doc
        self.ids = list(doc.people)
        self.at = {person_id: index for index, person_id in enumerate(self.ids)}
        self.fam_ids = list(doc.families)
        self.fam_at = {family_id: index for index, family_id in enumerate(self.fam_ids)}
        self._places()
        self._people()
        self._families()
        self._index()
        self._learn()
        # how many children each parent's dates rule out: several at once point to a wrong date
        self.ruled_out = Counter(link[1] for link in self.links if _impossible(self, *link))

    # -- reading ----------------------------------------------------------

    def _places(self) -> None:
        self.place_ids: dict[str, int] = {}
        self.place_parts: list[frozenset[str]] = []
        self.place_last: list[str] = []
        self.part_count: Counter = Counter()
        self._similar: dict = {}

    def place(self, text: str | None) -> int:
        """A small number for a place, or -1; also counts how common each part of it is."""
        if not text:
            return -1
        found = self.place_ids.get(text)
        if found is None:
            parts = [_place_part(part) for part in re.split(r"[,;/()]", text)]
            parts = [part for part in parts if part]
            found = -1 if not parts else len(self.place_parts)
            self.place_ids[text] = found
            if parts:
                self.place_parts.append(frozenset(parts))
                self.place_last.append(parts[-1])
        if found >= 0:
            self.part_count.update(self.place_parts[found])
        return found

    def _people(self) -> None:
        count = len(self.ids)
        self.given: list[tuple[str, ...]] = []
        self.sur: list[str] = []
        self.words: list[tuple[str, ...]] = []
        self.sex: list[int] = []
        self.birth: list[tuple[float, float] | None] = []
        self.death: list[tuple[float, float] | None] = []
        self.alive: list[tuple[float, float] | None] = []
        self.birthplace: list[int] = []
        self.homes: list[tuple[int, ...]] = []
        self.cited: list[bool] = []
        self.child_of: list[list[int]] = [[] for _ in range(count)]
        self.spouse_of: list[list[int]] = [[] for _ in range(count)]
        for person_id in self.ids:
            person = self.doc.people[person_id]
            given, surname = person.given or "", person.surname or ""
            if not given and not surname:
                given = person.name or ""
            self.given.append(given_tokens(given))
            key = surname_key(surname)
            self.sur.append(key)
            words = tuple(word for word in plain(surname).split() if word not in _PARTICLES and len(word) > 2)
            self.words.append(words if key else ())
            self.sex.append({"M": FATHER, "F": MOTHER}.get(person.sex or "", -1))
            birth = _when(person.birth)
            if birth is None or birth[1] > 6:
                baptism = _when(person.baptism)
                if baptism and (birth is None or baptism[1] < birth[1]):
                    birth = (baptism[0] - 0.1, max(baptism[1], 0.35))
            self.birth.append(birth)
            death = _when(person.death)
            burial = _when(person.burial)
            self.death.append(burial if burial and (death is None or burial[1] < death[1]) else death)
            seen = [span for span in (_when(event) for event in person.events) if span and span[1] < 6]
            self.alive.append(min(seen) if seen else None)
            place = self.place(person.birth.place if person.birth else None)
            if place < 0:
                place = self.place(person.baptism.place if person.baptism else None)
            homes = [place] if place >= 0 else []
            for event in person.events:
                spot = self.place(event.place)
                if spot >= 0 and spot not in homes and len(homes) < 10:
                    homes.append(spot)
            self.birthplace.append(place)
            self.homes.append(tuple(homes))
            self.cited.append(bool(person.citations or any(event.citations for event in person.events)))

    def _families(self) -> None:
        count = len(self.fam_ids)
        self.pair: list[tuple[int, int]] = []  # (father, mother) or -1
        self.parents: list[tuple[int, ...]] = []
        self.kids: list[list[int]] = [[] for _ in range(count)]
        self.married: list[tuple[float, float] | None] = []
        self.wed_place: list[int] = []
        self.fam_cited: list[bool] = []
        for number, family_id in enumerate(self.fam_ids):
            family = self.doc.families[family_id]
            parents = [self.at[p] for p in dict.fromkeys(family.parents) if p in self.at]
            self.parents.append(tuple(parents))
            father = mother = -1
            for index in parents:
                role = self.sex[index]
                if role < 0:
                    role = MOTHER if family.wife == self.ids[index] else FATHER
                if role == FATHER and father < 0:
                    father = index
                elif role == MOTHER and mother < 0:
                    mother = index
                elif father < 0:
                    father = index
                else:
                    mother = index
            self.pair.append((father, mother))
            for index in parents:
                self.spouse_of[index].append(number)
            self.married.append(_when(family.marriage))
            self.wed_place.append(self.place(family.marriage.place if family.marriage else None))
            self.fam_cited.append(bool(family.citations or (family.marriage and family.marriage.citations)))
            for child in dict.fromkeys(family.children):
                if child in self.at:
                    self._attach(self.at[child], number)
        for index, person_id in enumerate(self.ids):
            for family_id in self.doc.people[person_id].child_of:
                if family_id in self.fam_at:
                    self._attach(index, self.fam_at[family_id])
        self.links = [
            (child, parent, number)
            for number in range(count)
            for child in self.kids[number]
            for parent in self.parents[number]
        ]
        self.above = [
            sorted({parent for number in homes for parent in self.parents[number] if parent != index})
            for index, homes in enumerate(self.child_of)
        ]
        self.reached, self.loop = climb_all(self.above)

    def _attach(self, child: int, number: int) -> None:
        if number not in self.child_of[child]:
            self.child_of[child].append(number)
            self.kids[number].append(child)

    def _index(self) -> None:
        mentions = max(len(self.place_ids), sum(len(homes) for homes in self.homes))
        self.rare = {part: math.log(mentions / hits) for part, hits in self.part_count.items()}
        self.finest = [max(sorted(parts), key=lambda part: self.rare.get(part, 0.0)) for parts in self.place_parts]
        self.later: list[tuple[int, ...]] = []
        for index, homes in enumerate(self.homes):
            found = [spot for spot in homes if spot != self.birthplace[index]]
            for number in self.spouse_of[index]:
                found.append(self.wed_place[number])
                found += [self.birthplace[kid] for kid in self.kids[number][:2]]
            self.later.append(tuple(dict.fromkeys(spot for spot in found if spot >= 0))[:3])
        self.fam_homes: list[dict[int, tuple[int, ...]]] = []
        for number, kids in enumerate(self.kids):
            spots: dict[int, tuple[int, ...]] = {}
            for person in self.parents[number]:
                for spot in self.homes[person][:4]:
                    spots[spot] = (*spots.get(spot, ()), person)
            if self.wed_place[number] >= 0:
                spots.setdefault(self.wed_place[number], (-1,))
            for kid in kids[:8]:
                for spot in self.homes[kid][:3]:
                    if kid not in spots.get(spot, ()):
                        spots[spot] = (*spots.get(spot, ()), kid)
            self.fam_homes.append(spots)
        self.fam_births: list[list[tuple[float, float, int]]] = []
        self.fam_spots: list[list[tuple[float, int, int]]] = []
        self.fam_time: list[float | None] = []
        for number, kids in enumerate(self.kids):
            births = sorted((*self.birth[kid], kid) for kid in kids if self.birth[kid] and self.birth[kid][1] <= 3)
            self.fam_births.append(births)
            self.fam_spots.append(
                [
                    (self.birth[kid][0] if self.birth[kid] else math.nan, self.birthplace[kid], kid)
                    for kid in kids
                    if self.birthplace[kid] >= 0
                ]
            )
            if births:
                self.fam_time.append(births[len(births) // 2][0])
            elif self.married[number]:
                self.fam_time.append(self.married[number][0] + 5)
            else:
                self.fam_time.append(None)
        self._beliefs: dict = {}
        self.guess = [self.belief(index, -1, REACH) for index in range(len(self.ids))]
        for number, moment in enumerate(self.fam_time):
            if moment is None:
                guesses = [self.guess[p][0] + 31 for p in self.parents[number] if self.guess[p]]
                guesses = guesses or [self.guess[kid][0] for kid in self.kids[number] if self.guess[kid]]
                self.fam_time[number] = sum(guesses) / len(guesses) if guesses else None
        self.scope = [self._scope(index) for index in range(len(self.ids))]
        # families by the father's (else mother's) surname, and people by first name and surname
        self.by_surname: dict[str, list[tuple[float, int]]] = defaultdict(list)
        self.by_home: dict[tuple[str, str], list[tuple[float, int]]] = defaultdict(list)
        for number, (father, mother) in enumerate(self.pair):
            head = father if father >= 0 else mother
            if head < 0 or not self.sur[head]:
                continue
            moment = self.fam_time[number]
            entry = (moment if moment is not None else 0.0, number)
            name = sound(self.sur[head])
            self.by_surname[name].append(entry)
            spots = {spot for _, spot, _ in self.fam_spots[number]} | set(self.homes[head][:3])
            for part in sorted({self.finest[spot] for spot in spots if spot >= 0}):
                self.by_home[(name, part)].append(entry)
        # where children are named after the father's first name, look fathers up by that instead
        self.by_first: dict[tuple[str, str], list[tuple[float, int]]] = defaultdict(list)
        self.first_names: dict[str, set[str]] = defaultdict(set)
        for number, (father, _) in enumerate(self.pair):
            if father < 0 or not self.given[father]:
                continue
            first, moment = self.given[father][0], self.fam_time[number]
            self.first_names[first[0]].add(first)
            spots = {spot for _, spot, _ in self.fam_spots[number]} | set(self.homes[father][:3])
            for part in sorted({self.finest[spot] for spot in spots if spot >= 0}):
                self.by_first[(first, part)].append((moment if moment is not None else 0.0, number))
        self._fathers_named: dict[str, list[str]] = {}
        self.by_name: dict[tuple[int, str, str], list[tuple[float, int]]] = defaultdict(list)
        for index in range(len(self.ids)):
            if self.given[index] and self.sur[index]:
                guess = self.guess[index]
                self.by_name[(self.sex[index], self.given[index][0], sound(self.sur[index]))].append(
                    (guess[0] if guess else 0.0, index)
                )
        for table in (self.by_surname, self.by_home, self.by_first, self.by_name):
            for entries in table.values():
                entries.sort()
        self._name_shares()

    def patronymic(self, child: int) -> list[str]:
        """First names a father should have, if the child's surname is made from one and that is usual here."""
        if not self.words[child]:
            return []
        counts = self.surname_custom.linked.get(self.scope[child][-1]) or self.surname_custom.linked.get("all")
        if not counts or counts["patronymic"] < 0.3 * counts.total():
            return []
        word = self.words[child][-1]
        if word not in self._fathers_named:
            self._fathers_named[word] = sorted(
                name for name in self.first_names[word[0]] if is_patronymic_of(word, name)
            )
        return self._fathers_named[word]

    def _scope(self, index: int) -> tuple:
        """Era and country, so customs of one branch are not forced on another."""
        guess = self.guess[index]
        era = int(guess[0] // 50) if guess else None
        homes = self.homes[index]
        spot = self.birthplace[index] if self.birthplace[index] >= 0 else (homes[0] if homes else -1)
        country = self.place_last[spot] if spot >= 0 else None
        return ("all", ("era", era), ("era", era, country))

    # Birth years are missing for many people, but relatives pin them down. A belief is a year and a
    # spread, gathered from everyone connected except through the family being judged, so a link is
    # never used as evidence for itself.

    def belief(self, person: int, without: int, reach: int) -> tuple[float, float] | None:
        """Birth year of a person from their record and relatives, ignoring one family."""
        own = self.birth[person]
        if own and own[1] <= 4:
            return own
        slot = (person, without, reach)
        if slot in self._beliefs:
            return self._beliefs[slot]
        self._beliefs[slot] = own  # answers a question that loops back to itself
        clues = [own] if own else []
        if self.death[person] and not own:
            clues.append((self.death[person][0] - 58, 20.0))
        if self.alive[person] and not own:
            clues.append((self.alive[person][0] - 32, 20.0))
        for number in self.spouse_of[person]:
            if number != without:
                clues += self._from_below(person, number, -1, reach)
        if reach > 0:
            for number in self.child_of[person]:
                if number == without:
                    continue
                for parent in self.parents[number]:
                    if parent != person:
                        seen = self.belief(parent, number, reach - 1)
                        if seen:
                            clues.append(
                                (seen[0] + (31 if self.sex[parent] == FATHER else 28), math.hypot(seen[1], 8))
                            )
                for kid in self.kids[number][:5]:
                    if kid != person:
                        seen = self.belief(kid, number, reach - 1)
                        if seen:
                            clues.append((seen[0], math.hypot(seen[1], 8)))
        self._beliefs[slot] = found = _combine(clues)
        return found

    def _from_below(self, person: int, number: int, child: int, reach: int) -> list[tuple[float, float]]:
        """What a person's marriage, partner and children say about their birth year."""
        clues = []
        man = self.sex[person] == FATHER
        if self.married[number]:
            wed = self.married[number]
            clues.append((wed[0] - (28 if man else 25), math.hypot(wed[1], 7.5)))
        if reach > 0:
            for spouse in self.parents[number]:
                if spouse != person:
                    seen = self.belief(spouse, number, reach - 1)
                    if seen:
                        clues.append((seen[0] + (-3 if man else 3), math.hypot(seen[1], 7)))
        for kid in self.kids[number][:6]:
            if kid != child and kid != person:
                seen = self.belief(kid, number, reach - 1) if reach > 0 else self.birth[kid]
                if seen:
                    clues.append((seen[0] - (32 if man else 28), math.hypot(seen[1], 8)))
        return clues

    def child_birth(self, child: int) -> tuple[float, float] | None:
        """Birth of a child as far as known without help from any parents."""
        own = self.birth[child]
        if own and own[1] <= 4:
            return own
        slot = (child, -2, REACH)
        if slot not in self._beliefs:
            clues = [own] if own else []
            if self.death[child] and not own:
                clues.append((self.death[child][0] - 55, 22.0))
            if self.alive[child] and not own:
                clues.append((self.alive[child][0] - 32, 20.0))
            for number in self.spouse_of[child]:
                clues += self._from_below(child, number, -1, REACH)
            self._beliefs[slot] = _combine(clues)
        return self._beliefs[slot]

    def parent_birth(self, parent: int, number: int, child: int) -> tuple[float, float] | None:
        """Birth of a parent as far as known without help from this child."""
        own = self.birth[parent]
        if own and own[1] <= 4:
            return own
        apart = self.belief(parent, number, REACH)
        clues = [apart] if apart else []
        return _combine(clues + self._from_below(parent, number, child, REACH))

    def _name_shares(self) -> None:
        self.name_count: dict = defaultdict(Counter)
        self._share_cache: dict = {}
        for index, given in enumerate(self.given):
            if given:
                era = self.scope[index][1][1]
                self.name_count[(self.sex[index], None)][given[0]] += 1
                self.name_count[(self.sex[index], era)][given[0]] += 1

    def name_share(self, index: int, name: str) -> float:
        """How common a first name is among people of the same sex and era as this person."""
        sex, era = self.sex[index], self.scope[index][1][1]
        slot = (sex, era, name)
        share = self._share_cache.get(slot)
        if share is None:
            everyone, peers = self.name_count[(sex, None)], self.name_count[(sex, era)]
            overall = (everyone[name] + 0.5) / (everyone.total() + 40)
            share = self._share_cache[slot] = min(0.9, (peers[name] + 20 * overall) / (peers.total() + 20))
        return share

    # -- learning the tree's customs --------------------------------------

    def _learn(self) -> None:
        self.surname_custom = Custom(_SURNAME_USUAL)
        self.maternal_custom = Custom(_MATERNAL_USUAL)
        self.sibling_custom = Custom(_SIBLING_USUAL)
        self.twin_custom = Custom(_TWIN_NAME_USUAL, trust=60)
        self.overlap_custom = Custom(_OVERLAP_USUAL, trust=60)
        self.place_custom = Custom(_place_usual(), trust=40)
        self.home_custom = Custom(_place_usual(), trust=40)
        self.later_custom = Custom(_place_usual(), trust=40)
        picker = random.Random(20261222)
        links = self.links if len(self.links) <= 16000 else picker.sample(self.links, 16000)
        dated = sorted(
            (moment, number)
            for number, moment in enumerate(self.fam_time)
            if moment is not None and self.kids[number]
        )
        hits: Counter = Counter()
        tries: Counter = Counter()
        expected: Counter = Counter()
        for child, parent, number in links:
            self._note(child, parent, number, True)
            for kind, match, share, many in self._namings(child, parent):
                hits[kind] += match
                tries[kind] += many
                expected[kind] += 1 - (1 - share) ** many
            moment = self.fam_time[number]
            if moment is None or len(dated) < 3:
                continue
            low, high = bisect_left(dated, (moment - 20, -1)), bisect_right(dated, (moment + 20, 1 << 60))
            pools = [dated[low:high] if high - low < 4 else [dated[picker.randrange(low, high)] for _ in range(2)]]
            head = self.pair[number][0]
            if head >= 0 and self.sur[head]:
                kin = self.by_surname[sound(self.sur[head])]
                if len(kin) > 1:
                    pools.append([kin[picker.randrange(len(kin))] for _ in range(2)])
            for pool in pools:
                for other_moment, other in pool[:2]:
                    if other == number or abs(other_moment - moment) > 30 or child in self.kids[other]:
                        continue
                    role = FATHER if parent == self.pair[number][FATHER] else MOTHER
                    stranger = self.pair[other][role]
                    if stranger >= 0 and stranger != child:
                        self._note(child, stranger, other, False)
        self.naming_rate = {}
        for kind, usual in (("grandparent", 0.12), ("parent", 0.10), ("grandchild", 0.10), ("maiden", 0.03)):
            surplus = (hits[kind] - expected[kind]) / max(1.0, tries[kind] - expected[kind])
            trust = tries[kind] / (tries[kind] + 80)
            self.naming_rate[kind] = min(0.6, max(0.01, trust * surplus + (1 - trust) * usual))
        cited = sum(self.fam_cited) / max(1, len(self.fam_cited))
        people_cited = sum(self.cited) / max(1, len(self.cited))
        self.uncited_score = (
            math.log((1 + 4 * cited)) if cited >= 0.3 else 0.0,
            math.log((1 + 4 * people_cited)) if people_cited >= 0.3 else 0.0,
        )

    def _note(self, child: int, parent: int, number: int, linked: bool) -> None:
        scope = self.scope[child]
        role = FATHER if parent == self.pair[number][FATHER] else MOTHER
        if role == FATHER:
            self.surname_custom.learn(self.surname_match(child, parent, number), scope, linked)
        else:
            self.maternal_custom.learn(self.maternal_match(child, parent), scope, linked)
        self.home_custom.learn(self.home_match(child, parent, number), scope[:2], linked)
        self.overlap_custom.learn(self.overlap_match(child, parent, number), ("all",), linked)
        if role == FATHER or self.pair[number][FATHER] < 0:
            self.place_custom.learn(self.place_match(child, number), scope[:2], linked)
            self.sibling_custom.learn(self.sibling_match(child, number), scope, linked)
            self.twin_custom.learn(self.twin_match(child, number), scope[:2], linked)
            self.later_custom.learn(self.later_match(child, number), scope[:2], linked)

    # -- the separate questions asked of a pair ---------------------------

    def surname_match(self, child: int, father: int, number: int) -> str | None:
        own, his = self.sur[child], self.sur[father]
        if not own:
            return None
        if his:
            if own == his:
                return "same"
        given = self.given[father]
        if given:
            for word in (*self.words[child], *self.given[child][1:]):
                if is_patronymic_of(word, given[0]):
                    return "patronymic"
        if not his:
            return None
        if near_spelling(own, his):
            return "close"
        if set(self.words[child]) & set(self.words[father]):
            return "part"
        mother = self.pair[number][MOTHER]
        if mother >= 0 and self.sur[mother] == own:
            return "mother"
        if self.sex[child] == MOTHER:
            for home in self.spouse_of[child]:
                husband = self.pair[home][FATHER]
                if husband >= 0 and self.sur[husband] == own:
                    return "married"
        return "different"

    def maternal_match(self, child: int, mother: int) -> str | None:
        own, hers = self.sur[child], self.sur[mother]
        if not own or not hers:
            return None
        if own == hers:
            return "same"
        if near_spelling(own, hers):
            return "close"
        return "part" if set(self.words[child]) & set(self.words[mother]) else "different"

    def sibling_match(self, child: int, number: int) -> str | None:
        own = self.sur[child]
        if not own:
            return None
        best = None
        for kid in self.kids[number]:
            if kid == child or not self.sur[kid]:
                continue
            if self.sex[kid] != self.sex[child] and best is None:
                best = "different" if self.sur[kid] != own else "same"
            if self.sur[kid] == own:
                return "same"
            if near_spelling(own, self.sur[kid]):
                best = "close"
            elif set(self.words[child]) & set(self.words[kid]) and best != "close":
                best = "part"
            elif best is None:
                best = "different"
        return best

    def twin_match(self, child: int, number: int) -> str | None:
        """Does the family already have a child with exactly this first name?"""
        own = self.given[child]
        if not own:
            return None
        found = "none"
        for kid in self.kids[number]:
            if kid == child or self.given[kid] != own:
                continue
            born, died = self.birth[child], self.death[kid]
            other_born, other_died = self.birth[kid], self.death[child]
            if born and other_born:
                first_died, second_born = (died, born) if other_born[0] <= born[0] else (other_died, other_born)
                first = kid if other_born[0] <= born[0] else child
                if first_died:
                    state = "dead" if first_died[0] <= second_born[0] + 1 else "alive"
                else:
                    state = "alive" if self.spouse_of[first] else "unclear"
            else:
                state = "unclear"
            if state == "alive" or found == "none":
                found = state
        return found

    def similar(self, left: int, right: int) -> int:
        """0..7: how closely two places agree, by the rarest part of the name they share."""
        if left == right:
            return 5 if self.rare[self.finest[left]] < 2.0 else 7
        slot = (left, right) if left < right else (right, left)
        rank = self._similar.get(slot)
        if rank is None:
            a, b = self.place_parts[left], self.place_parts[right]
            shared = max((self.rare[part] for part in a & b), default=None)
            floor = shared if shared is not None else 0.0
            further = any(self.rare[part] > floor + 0.5 for part in a - b) and any(
                self.rare[part] > floor + 0.5 for part in b - a
            )
            if shared is None:
                rank = 0 if further else 1
            else:
                step = 0 if shared < 1.2 else 1 if shared < 3.2 else 2
                rank = 2 + 2 * step + (0 if further else 1)
            self._similar[slot] = rank
        return rank

    def place_match(self, child: int, number: int) -> tuple[int, int] | None:
        """Child's birthplace against the brothers and sisters nearest in age (else the wedding)."""
        spot = self.birthplace[child]
        if spot < 0:
            return None
        spots = [entry for entry in self.fam_spots[number] if entry[2] != child]
        born = self.birth[child]
        if not spots:
            wed = self.wed_place[number]
            return (self.similar(spot, wed), 3) if wed >= 0 else None
        if born and len(spots) > 1:
            spots.sort(key=lambda entry: abs(entry[0] - born[0]) if entry[0] == entry[0] else 99.0)
        near = spots[:2]
        rank = max(self.similar(spot, entry[1]) for entry in near)
        if len(near) == 2 and rank < 7 and self.similar(near[0][1], near[1][1]) > max(rank, 3):
            return rank, 1
        return rank, 0

    def home_match(self, child: int, parent: int, number: int) -> tuple[int, int] | None:
        """Child's birthplace against the parent's own places and other families."""
        spot = self.birthplace[child]
        if spot < 0:
            return None
        best, count = -1, 0
        for home in self.homes[parent]:
            count += 1
            best = max(best, self.similar(spot, home))
        for other in self.spouse_of[parent][:MANY]:
            if other != number:
                for _, home, kid in self.fam_spots[other][:4]:
                    if kid != child:
                        count += 1
                        best = max(best, self.similar(spot, home))
        return None if best < 0 else (best, 0 if count == 1 else 1 if count < 4 else 2)

    def later_match(self, child: int, number: int) -> tuple[int, int] | None:
        """Where the child lived, married, had children and died, against places of the whole family."""
        spots = self.later[child]
        if not spots:
            return None
        best = -1
        for home, owners in self.fam_homes[number].items():
            if owners == (child,):
                continue
            for spot in spots:
                rank = self.similar(spot, home)
                if rank > best:
                    best = rank
        return None if best < 0 else (best, min(len(spots), 3) - 1)

    def overlap_match(self, child: int, parent: int, number: int) -> str | None:
        """Was the child born while the parent was having children with someone else?"""
        others = self.spouse_of[parent]
        born = self.birth[child]
        if len(others) < 2 or not born or born[1] > 1.5:
            return None
        partners = set(self.parents[number]) - {parent}
        for other in others[:MANY]:
            if other == number or not set(self.parents[other]) - {parent} - partners:
                continue
            births = [entry for entry in self.fam_births[other] if entry[2] != child and entry[1] <= 1.5]
            if len(births) >= 2 and births[0][0] + 0.8 < born[0] < births[-1][0] - 0.8:
                return "yes"
        return "no"

    def _namings(self, child: int, parent: int) -> list[tuple[str, bool, float, int]]:
        """Chances for names to repeat: (kind, repeated, share by luck, chances)."""
        found = []
        own, role = self.given[child], self.sex[parent]
        if own and self.sex[child] >= 0:
            if role == self.sex[child] and self.given[parent]:
                name = self.given[parent][0]
                found.append(("parent", name in own, self.name_share(child, name), 1))
            for number in self.child_of[parent]:
                elder = self.pair[number][self.sex[child]]
                if elder >= 0 and self.given[elder] and elder != child:
                    name = self.given[elder][0]
                    found.append(("grandparent", name in own, self.name_share(child, name), 1))
                    break
        if len(own) > 1:
            carried = []  # surnames that could reach the child as a middle name through this parent
            if role == MOTHER:
                carried.append(self.sur[parent])
            for number in self.child_of[parent][:1]:
                elder = self.pair[number][MOTHER]
                if elder >= 0:
                    carried.append(self.sur[elder])
            carried = [name for name in carried if len(name) > 3 and name != self.sur[child]]
            if carried:
                found.append(("maiden", any(name in own[1:] for name in carried), 0.0015, len(carried)))
        if role >= 0 and self.given[parent]:
            name = self.given[parent][0]
            heirs = [
                kid
                for number in self.spouse_of[child]
                for kid in self.kids[number]
                if self.sex[kid] == role and self.given[kid] and kid != parent
            ]
            if heirs:
                repeated = any(name in self.given[kid] for kid in heirs)
                found.append(("grandchild", repeated, self.name_share(heirs[0], name), len(heirs)))
        return found

    def naming_score(self, child: int, parent: int) -> float:
        total = 0.0
        for kind, repeated, share, many in self._namings(child, parent):
            rate = 1 - (1 - self.naming_rate[kind]) ** min(many, 4)
            luck = 1 - (1 - share) ** many
            total += math.log((rate + (1 - rate) * luck) / luck) if repeated else math.log(1 - rate)
        return max(-1.5, min(3.5, total))

    def age_score(self, child: int, parent: int, number: int, role: int) -> float:
        born = self.child_birth(child)
        own = self.parent_birth(parent, number, child) if born else None
        if born is None or own is None:
            return 0.0
        return curve_score("birth", role, born[0] - own[0], math.hypot(born[1], own[1]))

    def death_score(self, child: int, parent: int, role: int) -> float:
        died, born = self.death[parent], self.child_birth(child)
        if not died or not born:
            return 0.0
        margin = died[0] + (0.78 if role == FATHER else 0.03) - born[0]
        spread = math.hypot(died[1], born[1])
        if margin > 3 * spread + 0.05:
            return 0.12
        alive = 0.5 * (1 + math.erf(margin / (1.4142 * max(spread, 0.02))))
        return math.log(0.0025 + alive)

    def spacing_score(self, child: int, number: int) -> float:
        born = self.birth[child]
        if not born or born[1] > 3:
            return 0.0
        older = younger = None
        dates = []
        for moment, spread, kid in self.fam_births[number]:
            if kid == child:
                continue
            gap = moment - born[0]
            if abs(gap) < 0.025 and spread < 0.06 and born[1] < 0.06:
                return 1.0  # twins
            dates.append(moment)
            if gap <= 0:
                older = (-gap, spread)
            elif younger is None:
                younger = (gap, spread)
        if not dates:
            return 0.0
        worst = math.hypot(born[1], max(entry[1] for entry in (older, younger) if entry))
        level = 0 if worst < 0.12 else 1 if worst < 0.5 else 2 if worst < 1.0 else 3
        single, room = _gap_tables(level)
        cell = lambda gap: min(_GAP_CELLS - 1, round(gap / _GAP_STEP))  # noqa: E731
        slots = 2.0 + sum(room[cell(b - a)] for a, b in zip(dates, dates[1:]) if b > a)
        if older and younger:
            a, b = older[0], younger[0]
            chance = single[cell(a)] * single[cell(b)] / single[cell(a + b)]
        else:
            chance = single[cell((older or younger)[0])]
        return max(-5.5, min(3.0, math.log(max(chance / slots, 1e-5) * 40)))

    def since_score(self, child: int, number: int) -> float:
        wed, born = self.married[number], self.child_birth(child)
        if not wed or not born:
            return 0.0
        return max(-3.0, curve_score("since", 0, born[0] - wed[0], math.hypot(wed[1], born[1])))

    def couple_score(self, parent: int, number: int, role: int) -> float:
        """Does this parent fit the other parent and the wedding, whoever the child is?"""
        own = self.birth[parent]
        if not own or own[1] > 4:
            return 0.0
        total = 0.0
        wed = self.married[number]
        if wed:
            total += curve_score("marriage", role, wed[0] - own[0], math.hypot(wed[1], own[1]))
            died = self.death[parent]
            if died and died[0] + 2 * died[1] + 0.02 < wed[0] - 2 * wed[1]:
                total -= 4.0
        for other in self.parents[number]:
            theirs = self.birth[other]
            if other != parent and theirs and theirs[1] <= 4:
                gap = theirs[0] - own[0] if role == FATHER else own[0] - theirs[0]
                total += 0.5 * curve_score("spouse", 0, gap, math.hypot(own[1], theirs[1]))
        return max(-6.0, min(2.0, total))

    # -- putting the answers together -------------------------------------

    def parent_scores(self, child: int, parent: int, number: int, role: int) -> tuple[float, ...]:
        scope = self.scope[child]
        if role == FATHER:
            surname = self.surname_custom.score(self.surname_match(child, parent, number), scope)
        else:
            surname = self.maternal_custom.score(self.maternal_match(child, parent), scope)
        return (
            self.age_score(child, parent, number, role),
            self.death_score(child, parent, role),
            surname,
            self.home_custom.score(self.home_match(child, parent, number), scope[:2]),
            self.naming_score(child, parent),
            self.overlap_custom.score(self.overlap_match(child, parent, number), ("all",)),
        )

    def family_scores(self, child: int, number: int) -> tuple[float, ...]:
        scope = self.scope[child]
        return (
            self.spacing_score(child, number),
            self.since_score(child, number),
            self.place_custom.score(self.place_match(child, number), scope[:2]),
            self.sibling_custom.score(self.sibling_match(child, number), scope),
            self.twin_custom.score(self.twin_match(child, number), scope[:2]),
            self.later_custom.score(self.later_match(child, number), scope[:2]),
        )

    def others_score(self, child: int, parent: int, number: int, role: int) -> float:
        """The same parent against the other children of the family: a wrong parent misfits them all."""
        kids = [kid for kid in self.kids[number] if kid != child and kid != parent][:8]
        if not kids:
            return 0.0
        total = 0.0
        for kid in kids:
            fit = self.age_score(kid, parent, number, role) + self.death_score(kid, parent, role)
            total += max(-3.0, min(1.0, fit))
        return total / math.sqrt(len(kids))

    def rivals(self, child: int, number: int) -> list[tuple[int, float]]:
        """Other families that could plausibly be this child's: (family, head start)."""
        guess = self.child_birth(child)
        father, mother = self.pair[number]
        found: dict[int, float] = {}
        for parent in (father, mother):
            if parent < 0:
                continue
            homes = self.spouse_of[parent]
            if len(homes) > MANY:
                moment = guess[0] if guess else 0.0
                timed = [(abs((self.fam_time[one] or 0.0) - moment), one) for one in homes]
                homes = [one for _, one in sorted(timed)[: MANY + 1]]
            for other in homes:
                if other != number:
                    found[other] = HEAD_START["remarried"]  # the same parent with someone else
            if self.given[parent] and self.sur[parent]:
                key = (self.sex[parent], self.given[parent][0], sound(self.sur[parent]))
                entries = self.by_name.get(key, ())
                if len(entries) > 1:
                    if guess:
                        low = bisect_left(entries, (guess[0] - 72, -1))
                        high = bisect_right(entries, (guess[0] - 12, 1 << 60))
                        entries = _closest(entries[low:high], guess[0] - 31, 16)
                    for _, namesake in entries[:16]:
                        if namesake != parent and namesake != child:
                            for other in self.spouse_of[namesake][:3]:
                                found.setdefault(other, HEAD_START["namesake"])
            for home in self.child_of[parent][:2]:
                kin = [*self.parents[home], *self.kids[home][:12]]
                for relative in kin:
                    if relative not in (parent, child):
                        for other in self.spouse_of[relative][:3]:
                            found.setdefault(other, HEAD_START["kin"])
            for home in homes:
                for son in self.kids[home][:12]:
                    if son != child:
                        for other in self.spouse_of[son][:3]:
                            found.setdefault(other, HEAD_START["kin"])
        if guess and self.sur[child]:
            name, spot = sound(self.sur[child]), self.birthplace[child]
            pools = []
            if spot >= 0:
                pools.append((self.by_home.get((name, self.finest[spot]), ()), 14))
            pools.append((self.by_surname.get(name, ()), 10))
            if spot >= 0:
                pools += [
                    (self.by_first.get((first, self.finest[spot]), ()), 10) for first in self.patronymic(child)[:3]
                ]
            for entries, limit in pools:
                low = bisect_left(entries, (guess[0] - 25, -1))
                high = bisect_right(entries, (guess[0] + 25, 1 << 60))
                for _, other in _closest(entries[low:high], guess[0], limit):
                    found.setdefault(other, HEAD_START["surname"])
        found.pop(number, None)
        return [
            (other, start)
            for other, start in found.items()
            if child not in self.kids[other] and child not in self.parents[other] and self._could_be(guess, other)
        ]

    def _could_be(self, born: tuple[float, float] | None, number: int) -> bool:
        """Leave out couples whom dates rule out, before the slower questions are asked."""
        if not self.parents[number]:
            return False
        if born is None:
            return True
        for parent, oldest in zip(self.pair[number], (75, 52)):
            own = self.birth[parent] if parent >= 0 else None
            if own:
                age, slack = born[0] - own[0], 2 * (born[1] + own[1])
                if age + slack < 13 or age - slack > oldest:
                    return False
            died = self.death[parent] if parent >= 0 else None
            if died and born[0] - died[0] > 1 + 2 * (born[1] + died[1]):
                return False
        return True

    def family_total(self, child: int, number: int) -> float:
        total = 0.0
        for name, value in zip(OF_FAMILY, self.family_scores(child, number)):
            total += CONTEST[name] * value
        for role in (FATHER, MOTHER):
            parent = self.pair[number][role]
            if parent >= 0 and parent != child:
                scores = self.parent_scores(child, parent, number, role)
                total += sum(CONTEST[name] * value for name, value in zip(OF_PARENT, scores))
        return total

    def assess(self, child: int, number: int) -> list[tuple[int, list[float], tuple]]:
        """Feature values (positive = suspicious) for every parent of the child in this family."""
        father, mother = self.pair[number]
        family = self.family_scores(child, number)
        own = {
            role: self.parent_scores(child, parent, number, role)
            for role, parent in ((FATHER, father), (MOTHER, mother))
            if parent >= 0 and parent != child
        }
        rows = []
        rivals = self.rivals(child, number)
        here = sum(CONTEST[name] * value for name, value in zip(OF_FAMILY, family))
        for scores in own.values():
            here += sum(CONTEST[name] * value for name, value in zip(OF_PARENT, scores))
        contest = [(start + self.family_total(child, other) - here, other) for other, start in rivals]
        cited = self.fam_cited[number]
        for role, scores in own.items():
            parent = father if role == FATHER else mother
            against = [entry for entry in contest if parent not in self.parents[entry[1]]]
            pull = sum(math.exp(min(30.0, gain)) for gain, _ in against) + math.exp(min(30.0, OUTSIDE - here))
            rival, best = math.log1p(pull), max(against, default=None)
            namesake, double = self._namesake(child, parent, number, role, scores)
            partner = own.get(1 - role)
            values = [-value for value in scores]
            values += [-value for value in family]
            values += [
                max(0.0, -sum(partner[:4])) if partner else 0.0,
                -self.couple_score(parent, number, role),
                -self.others_score(child, parent, number, role),
                rival,
                namesake,
                (0.0 if cited else self.uncited_score[0]) + (0.0 if self.cited[child] else self.uncited_score[1]),
            ]
            rows.append((parent, values, (best, double)))
        return rows

    def _namesake(self, child: int, parent: int, number: int, role: int, scores: tuple) -> tuple[float, tuple | None]:
        """Someone of the same name who suits this child (and the family) better than the parent given."""
        if not self.given[parent] or not self.sur[parent]:
            return 0.0, None
        entries = self.by_name.get((self.sex[parent], self.given[parent][0], sound(self.sur[parent])), ())
        guess = self.child_birth(child)
        if len(entries) < 2 or not guess:
            return 0.0, None
        low, high = bisect_left(entries, (guess[0] - 72, -1)), bisect_right(entries, (guess[0] - 12, 1 << 60))
        here = sum(scores) - scores[2] + self.others_score(child, parent, number, role)
        gains = []
        for _, other in _closest(entries[low:high], guess[0] - 31, 12):
            if other in (parent, child):
                continue
            theirs = self.parent_scores(child, other, number, role)
            there = sum(theirs) - theirs[2] + self.others_score(child, other, number, role)
            gains.append((there - here, other))
        if not gains:
            return 0.0, None
        pull = math.log(sum(math.exp(min(30.0, gain)) for gain, _ in gains))
        return math.log1p(math.exp(min(30.0, pull))), max(gains)


def _closest(entries: list, target: float, limit: int) -> list:
    if len(entries) <= limit:
        return entries
    middle = bisect_left(entries, (target, -1))
    low = max(0, min(middle - limit // 2, len(entries) - limit))
    return entries[low : low + limit]


@lru_cache(maxsize=None)
def _place_part(text: str) -> str:
    words = [word for word in plain(text).split() if word not in _PLACE_FILLER]
    joined = " ".join(words)
    return _PLACE_SAME.get(joined, joined)


_PLACE_FILLER = {
    "co",
    "county",
    "parish",
    "township",
    "twp",
    "lan",
    "amt",
    "sogn",
    "gemeente",
    "kreis",
    "city",
    "of",
    "near",
}
_PLACE_SAME = {
    "usa": "united states",
    "us": "united states",
    "united states of america": "united states",
    "u s a": "united states",
    "uk": "united kingdom",
    "great britain": "united kingdom",
    "eng": "england",
    "scot": "scotland",
    "ger": "germany",
    "deutschland": "germany",
    "polska": "poland",
    "sverige": "sweden",
    "norge": "norway",
    "danmark": "denmark",
    "nederland": "netherlands",
    "the netherlands": "netherlands",
    "holland": "netherlands",
    "italia": "italy",
    "espana": "spain",
    "osterreich": "austria",
    "belgie": "belgium",
    "belgique": "belgium",
    "suomi": "finland",
    "al": "alabama",
    "ar": "arkansas",
    "ca": "california",
    "ct": "connecticut",
    "ga": "georgia",
    "il": "illinois",
    "ia": "iowa",
    "ks": "kansas",
    "ky": "kentucky",
    "ma": "massachusetts",
    "md": "maryland",
    "me": "maine",
    "mi": "michigan",
    "mn": "minnesota",
    "mo": "missouri",
    "ms": "mississippi",
    "nc": "north carolina",
    "ne": "nebraska",
    "nh": "new hampshire",
    "nj": "new jersey",
    "nv": "nevada",
    "ny": "new york",
    "oh": "ohio",
    "ok": "oklahoma",
    "pa": "pennsylvania",
    "ri": "rhode island",
    "sc": "south carolina",
    "tn": "tennessee",
    "tx": "texas",
    "ut": "utah",
    "va": "virginia",
    "vt": "vermont",
    "wa": "washington",
    "wi": "wisconsin",
}


def _year_at(day: float) -> float:
    """1 January 1850 is 1850.0; day 1 is 1 January of the year 1."""
    return 1.0 + (day - 0.5) / YEAR


def _when(event: gedcom.Event | None) -> tuple[float, float] | None:
    """An event's moment in years and its spread (one standard deviation)."""
    span = event.date if event else None
    if span is None or (span.lo is None and span.hi is None):
        return None
    if span.lo is None:
        return _year_at(span.hi) - 4, 6.0
    if span.hi is None:
        return _year_at(span.lo) + 4, 6.0
    spread = max((span.hi - span.lo) / YEAR / 3.46, 0.003)
    if span.kind == "about":
        spread = max(spread, 1.5)
    elif span.kind == "estimated":
        spread = max(spread, 3.0)
    elif span.kind == "calculated":
        spread = max(spread, 0.6)
    return _year_at((span.lo + span.hi) / 2), spread


# ---------------------------------------------------------------- ancestors


def ancestor_counts(parents: list[list[int]]) -> list[int]:
    """For each person, how many distinct people are reached by going up from them, them included."""
    return climb_all(parents)[0]


def climb_all(parents: list[list[int]]) -> tuple[list[int], list[int]]:
    """Ancestor counts, and a number for each person shared only by people in the same loop.

    People in a loop of parent links are taken together. Each set is an integer used as a bit field,
    numbered in the order the climb finishes people, so relatives sit close together and sets stay small.
    """
    count = len(parents)
    order = [0] * count  # 0 = not seen yet
    low = [0] * count
    done = [False] * count
    users = [0] * count
    for ups in parents:
        for up in ups:
            users[up] += 1
    sets: dict[int, tuple[int, int]] = {}  # component -> (offset, bits)
    waiting: dict[int, int] = {}  # component -> links from below still to be served
    component = [0] * count
    totals = [0] * count
    stack: list[int] = []
    clock = 0
    place = 0
    for start in range(count):
        if order[start]:
            continue
        clock += 1
        order[start] = low[start] = clock
        stack.append(start)
        climb = [(start, iter(parents[start]))]
        while climb:
            person, ups = climb[-1]
            step = next(ups, None)
            if step is not None:
                if not order[step]:
                    clock += 1
                    order[step] = low[step] = clock
                    stack.append(step)
                    climb.append((step, iter(parents[step])))
                elif not done[step]:
                    low[person] = min(low[person], order[step])
                continue
            climb.pop()
            if climb:
                below = climb[-1][0]
                low[below] = min(low[below], low[person])
            if low[person] != order[person]:
                continue
            members = []
            while True:
                member = stack.pop()
                done[member] = True
                component[member] = person
                members.append(member)
                if member == person:
                    break
            offset, bits = place, (1 << len(members)) - 1
            place += len(members)
            inside = 0
            for member in members:
                for up in parents[member]:
                    above = component[up]
                    if above == person:
                        inside += 1
                        continue
                    other_offset, other_bits = sets[above]
                    if other_offset < offset:
                        bits <<= offset - other_offset
                        offset = other_offset
                    bits |= other_bits << (other_offset - offset)
                    waiting[above] -= 1
                    if not waiting[above]:
                        del sets[above], waiting[above]
            size = bits.bit_count()
            for member in members:
                totals[member] = size
            left = sum(users[member] for member in members) - inside
            if left:
                sets[person], waiting[person] = (offset, bits), left
    return totals, component


# ---------------------------------------------------------------- ranking


_JOB: Model | None = None  # shared with forked workers, never sent to them


def _probability(values: list[float]) -> float:
    total = BIAS + sum(WEIGHTS.get(name, 0.0) * value for name, value in zip(FEATURES, values))
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, total))))


# The sum above is too sure of itself at the top. Fitted on practice trees whose own planted mistakes were
# kept out of the sum: past the knee the log odds rise more slowly, and nothing is ever quite certain.
# The curve only ever rises, so it never changes which link is ranked above which.
KNEE, BEND, CEILING = -3.0, 0.76, 0.975


def recalibrated(chance: float) -> float:
    if chance <= 0.0 or chance >= 1.0:
        return CEILING if chance > 0.5 else 0.0
    odds = math.log(chance) - math.log1p(-chance)
    if odds > KNEE:
        odds = KNEE + BEND * (odds - KNEE)
    return CEILING / (1 + math.exp(-odds))


ODD = 0.12  # sum at which a link is worth telling someone about
DOUBT = recalibrated(ODD)  # links at or above this chance of being wrong become findings


def _batch(pairs: list[tuple[int, int]]) -> list[tuple]:
    model = _JOB
    assert model is not None
    rows = []
    for child, number in pairs:
        assessed = model.assess(child, number)
        seen = {parent for parent, _, _ in assessed}
        # a third partner, or a person recorded as their own parent, has no part in the comparison
        assessed += [
            (parent, [0.0] * len(FEATURES), (None, None)) for parent in model.parents[number] if parent not in seen
        ]
        for parent, values, rivals in assessed:
            chance, least = _probability(values), _floor(model, child, parent, number, values[0])
            rows.append((child, parent, number, max(chance, least + (1 - least) * chance), values, rivals))
    return rows


def _floor(model: Model, child: int, parent: int, number: int, odd_age: float) -> float:
    """Least sum for links that cannot stand as recorded, whatever else fits."""
    if child == parent:
        return 0.99
    if model.loop[child] == model.loop[parent]:
        return 0.5
    if _impossible(model, child, parent, number):
        # in the public trees, a date was usually at fault when nothing but the dates disagreed
        return 0.2 if model.ruled_out[parent] > 1 else 0.35
    return ODD if odd_age > 4.0 else 0.0  # possible, but rare enough to be worth a look


def _stated_other(model: Model, child: int, number: int, parent: int) -> bool:
    """True where the file itself says this is an adoptive, foster or step link."""
    person = model.doc.people[model.ids[child]]
    family = model.doc.families[model.fam_ids[number]]
    stated = [getattr(person, "pedigree", {}).get(family.id)]
    relation = getattr(family, "relations", {}).get(person.id)
    if relation:
        stated.append(relation[0] if family.husband == model.ids[parent] else relation[1])
    return any(
        value and plain(value) not in {"birth", "natural", "biological", "unknown", "other", ""} for value in stated
    )


def _assess_all(model: Model, workers: int | None = None) -> list[tuple]:
    global _JOB
    pairs = [(child, number) for number, kids in enumerate(model.kids) for child in kids if model.parents[number]]
    if workers is None:
        workers = min(8, os.cpu_count() or 1) if len(pairs) >= PARALLEL_LINKS else 1
    if workers > 1 and "fork" not in multiprocessing.get_all_start_methods():
        workers = 1
    _JOB = model
    try:
        if workers == 1:
            rows = _batch(pairs)
        else:
            size = max(200, len(pairs) // (workers * 12))
            chunks = [pairs[i : i + size] for i in range(0, len(pairs), size)]
            with multiprocessing.get_context("fork").Pool(workers) as pool:
                rows = [row for part in pool.imap(_batch, chunks) for row in part]
    finally:
        _JOB = None
    settled = []
    for row in rows:
        if _stated_other(model, row[0], row[2], row[1]):
            row = (*row[:3], min(row[3], 0.005), [0.0] * len(FEATURES), (None, None))
        settled.append((*row[:3], recalibrated(row[3]), *row[4:]))
    return settled


def _measure(doc: gedcom.Document, workers: int | None = None) -> tuple[Model, list[tuple]]:
    collecting = gc.isenabled()
    gc.disable()  # millions of small objects, none of them circular garbage
    try:
        model = Model(doc)
        return model, _assess_all(model, workers)
    finally:
        if collecting:
            gc.enable()


# ---------------------------------------------------------------- saying why, in plain words


def _shown(text: str, limit: int = 60) -> str:
    clean = " ".join(text.split())
    return clean if len(clean) <= limit else clean[: limit - 1].rstrip() + "…"


LAST = -1.0  # weight of remarks that only fill in where stronger reasons are missing


class Teller:
    """Turns the scores of one doubtful link into sentences and a record to look for."""

    def __init__(self, model: Model) -> None:
        self.model = model

    def full(self, index: int) -> str:
        person = self.model.doc.people[self.model.ids[index]]
        return _shown(person.name or "") or f"unnamed person {person.id}"

    def names(self, *people: int) -> list[str]:
        """First names where they tell the people apart, full names where they do not."""
        short = []
        for index in people:
            words = (self.model.doc.people[self.model.ids[index]].given or "").split()
            short.append(words[0] if words and len(plain(words[0])) > 1 else self.full(index))
        if len({plain(name) for name in short}) == len(short):
            return short
        full = [self.full(index) for index in people]
        if len(set(full)) == len(full):
            return full
        return [f"{name} ({self.model.ids[index]})" for name, index in zip(full, people)]

    def label(self, index: int) -> str:
        """Full name, record ID and life years."""
        life = self.life(index)
        return f"{self.full(index)} ({self.model.ids[index]}{', ' + life if life else ''})"

    def life(self, index: int) -> str:
        born, died = self.year(self.model.birth[index]), self.year(self.model.death[index])
        if born and died:
            return f"{born}–{died}"
        return f"b. {born}" if born else f"d. {died}" if died else ""

    @staticmethod
    def year(moment: tuple[float, float] | None) -> str:
        if moment is None:
            return ""
        number = math.floor(moment[0])
        text = str(number) if number > 0 else f"{1 - number} BC"
        return text if moment[1] < 0.5 else f"about {text}"

    def place(self, spot: int) -> str:
        if not hasattr(self, "_texts"):
            self._texts = {number: text for text, number in self.model.place_ids.items() if number >= 0}
        parts = [part.strip() for part in re.split(r"[,;]", self._texts[spot]) if part.strip()]
        return _shown(", ".join(parts))

    @staticmethod
    def span(years: float) -> str:
        """A length of time as a person would say it."""
        if years < 1.95:
            months = round(years * 12)
            if months < 1:
                days = max(1, round(years * 365))
                return "1 day" if days == 1 else f"{days} days"
            return "1 month" if months == 1 else f"{months} months"
        return f"{round(years)} years"

    def reasons(self, child: int, parent: int, number: int, values: list[float], rivals: tuple) -> list[str]:
        return [text for _, text in self.points(child, parent, number, values, rivals)]

    def together(self, links: list[tuple]) -> tuple[list[str], list[list[str]]]:
        """Reasons for doubting both parents of a child at once, said once each, and the reasons link by link."""
        child, everyone = links[0][0], [link[1] for link in links]
        kid, *elders = self.names(child, *everyone)
        told, weights = [], {}
        for link, elder in zip(links, elders):
            lines = self.points(*link, [person for person in everyone if person != link[1]])
            told.append([text for weight, text in lines if weight > LAST])
            for weight, text in lines:
                for lead in ("places recorded for ", f"ties {kid} to "):
                    # the same thing said of the first parent and of this one becomes one sentence
                    twin = text.replace(lead + elder, lead + elders[0])
                    if elder != elders[0] and twin != text and twin in weights:
                        weight = max(weight, weights.pop(twin))
                        text = text.replace(lead + elder, f"{lead}{elders[0]} and {elder}")
                weights[text] = max(weight, weights.get(text, weight))
        if any(weight > LAST for weight in weights.values()):
            weights = {text: weight for text, weight in weights.items() if weight != LAST}
        return sorted(weights, key=lambda text: -weights[text]), told

    def between(self, one: tuple[float, float], other: tuple[float, float]) -> str:
        """The time between two dates, agreeing with the years printed beside it."""
        gap = abs(one[0] - other[0])
        if gap < 1.95:
            return self.span(gap)
        return f"{max(2, abs(math.floor(one[0]) - math.floor(other[0])))} years"

    def points(
        self, child: int, parent: int, number: int, values: list[float], rivals: tuple, along: list[int] | tuple = ()
    ) -> list[tuple[float, str]]:
        """Reasons for doubt with their weight, strongest first. Along: parents doubted with this one."""
        model = self.model
        score = dict(zip(FEATURES, values))
        kid, elder = self.names(child, parent, *along)[:2]
        role = FATHER if parent == model.pair[number][FATHER] else MOTHER
        word = "father" if role == FATHER else "mother"
        born = model.birth[child]
        found: list[tuple[float, str]] = []

        if child == parent:
            return [(99.0, f"{self.full(child)} is recorded as their own {word}.")]
        if model.loop[child] == model.loop[parent]:
            found.append(
                (
                    9.0,
                    f"{kid} is also recorded as an ancestor of {elder}, so at least one link in that loop is wrong.",
                )
            )
        misdated = model.ruled_out[parent] > 1 and _impossible(model, child, parent, number)
        if misdated:
            found.append(
                (
                    99.0,
                    f"The dates of {elder} rule out {model.ruled_out[parent]} recorded children in all, "
                    f"so a wrong date for {elder} may be the real mistake.",
                )
            )
        if score["age"] > 0.6:
            found.append((score["age"], self._age(child, parent, number, role, kid, elder)))
        died = model.death[parent]
        if score["death"] > 0.6 and died:
            when = model.child_birth(child)
            late = when[0] - died[0]
            if born and late > 0:
                text = f"{elder} died in {self.year(died)}, {self.between(died, born)} before {kid} was born in {self.year(born)}"
                text += "." if late > 0.8 or role == MOTHER else ", longer than a pregnancy."
            else:
                text = f"{elder} died in {self.year(died)}, probably before {kid} was born (about {round(when[0])}, judging by relatives)."
            found.append((score["death"] + 1, text))
        if score["spacing"] > 0.8 and born:
            text = self._spacing(child, number, kid)
            if text:
                found.append((score["spacing"], text))
        wed = model.married[number]
        if score["since"] > 0.8 and born and wed:
            gap = born[0] - wed[0]
            if gap < 0:
                text = f"{kid} was born {self.between(born, wed)} before the couple married in {self.year(wed)}."
            else:
                text = f"{kid} was born {self.between(born, wed)} after the couple married in {self.year(wed)}, late for a child of that marriage."
            found.append((score["since"], text))
        if score["place"] > 0.35:
            text = self._birthplace(child, number, kid)
            if text:
                found.append((score["place"], text))
        if score["home"] > 0.35:
            spots = [self.place(spot) for spot in model.homes[parent][:2]]
            if spots:
                told = any("was born in" in text and "away from" in text for _, text in found)
                lead = (
                    f"The places recorded for {elder} are elsewhere too"
                    if told
                    else (
                        f"{kid} was born in {self.place(model.birthplace[child])}, but the places recorded for {elder} are elsewhere"
                    )
                )
                found.append(
                    (
                        min(score["home"], score["place"] - 0.01) if told else score["home"],
                        f"{lead}: {'; '.join(spots)}.",
                    )
                )
        if score["later"] > 0.8 and len(found) < 4:
            spots = [self.place(spot) for spot in model.later[child][:2]]
            if spots:
                found.append(
                    (
                        score["later"],
                        f"Later in life {kid} is recorded in {'; '.join(spots)}, away from the places recorded for the rest of this family.",
                    )
                )
        if score["surname"] > 0.4:
            text = f"{kid} has the surname {self.surname(child)} and the {word} has {self.surname(parent)}"
            named = model.patronymic(child) if role == FATHER else []
            if named and not set(named) & set(model.given[parent]):
                text += f"; most children of that time and place are named after the father's first name, which points to a father called {named[0].title()}."
            elif role == FATHER:
                share = self._surname_share(child)
                usual = "nearly all" if share >= 0.9 else "most" if share >= 0.6 else ""
                text += (
                    f"; in this tree {usual} children of the time carry a surname taken from the father."
                    if usual
                    else "."
                )
            else:
                text += "."
            found.append((score["surname"], text))
        if score["siblings"] > 0.5:
            others = sorted({self.surname(k) for k in model.kids[number] if k != child and model.sur[k]})[:2]
            if others:
                found.append(
                    (
                        score["siblings"],
                        f"The other children here are called {' or '.join(others)}, but {kid} is called {self.surname(child)}.",
                    )
                )
        if score["overlap"] > 0.5:
            text = self._overlap(child, parent, number, kid, elder)
            if text:
                found.append((score["overlap"], text))
        if score["twin"] > 0.5:
            for other in model.kids[number]:
                if other != child and model.given[other] == model.given[child]:
                    since = f", born {self.year(model.birth[other])}" if model.birth[other] else ""
                    found.append(
                        (
                            score["twin"],
                            f"The family already has a child with the same first name ({self.label(other) if not since else self.full(other) + since}). "
                            "Two families, or two records of one person, may have been mixed.",
                        )
                    )
                    break
        if score["couple"] > 0.9:
            text = self._couple(parent, number, role, elder)
            if text:
                found.append((score["couple"], text))
        if score["others"] > 1.0 and not misdated and len(model.kids[number]) > 1:
            found.append(
                (
                    score["others"],
                    f"{elder} is also a poor fit by dates for the other children of this family, so the {word} may be wrong for all of them.",
                )
            )
        if score["partner"] > 1.5 and not found and not along:
            found.append(
                (
                    score["partner"],
                    f"The other parent in this family does not fit {kid}, so {kid} may belong to a different family.",
                )
            )
        text = self._rival(child, parent, number, kid, rivals, score)
        if text:
            found.append((max(score["rival"], score["namesake"]) + 0.5, text))
        found.sort(key=lambda entry: -entry[0])
        if not found:
            text = f"Nothing here is impossible, but little in the tree ties {kid} to {elder}, and several small signs point away from the link."
            return [(LAST, text)]
        if score["uncited"] > 0.5:
            text = f"No source is cited for {kid} or for this family, while most of this tree has sources."
            found.append((LAST - 1, text))
        return found

    def surname(self, index: int) -> str:
        return _shown(self.model.doc.people[self.model.ids[index]].surname or "") or "no surname"

    def _surname_share(self, child: int) -> float:
        table = self.model.surname_custom.linked
        for scope in reversed(self.model.scope[child]):
            counts = table.get(scope)
            if counts and counts.total() >= 20:
                usual = sum(counts[key] for key in ("same", "close", "patronymic", "part"))
                return usual / counts.total()
        return 0.0

    def _age(self, child: int, parent: int, number: int, role: int, kid: str, elder: str) -> str:
        model = self.model
        born, own = model.birth[child], model.birth[parent]
        if born and own and own[1] <= 4 and born[1] <= 4:
            age = born[0] - own[0]
            years = f"({self.year(own)} and {self.year(born)})"
            about = "" if born[1] < 0.5 and own[1] < 0.5 else "about "
            if age < 0:
                return f"{elder} was born {self.between(own, born)} after {kid} {years}."
            limit = "" if 14 < age else f", too young to be a {'father' if role == FATHER else 'mother'}"
            if role == MOTHER and age > 47:
                limit = ", and births after 47 are very rare"
            elif role == FATHER and age > 60:
                limit = ", older than nearly all fathers" if age < 95 else ", which cannot be right"
            return f"{elder} was {about}{int(age)} when {kid} was born {years}{limit}."
        early, late = model.parent_birth(parent, number, child), model.child_birth(child)
        if not early or not late:
            return f"The dates known for {elder}'s relatives do not fit a child born when {kid} was."
        age = late[0] - early[0]
        if age < 0:
            return f"Judging by the dates of relatives, {elder} was probably born after {kid}."
        return (
            f"Judging by the dates of relatives, {elder} was born about {round(early[0])} and {kid} about {round(late[0])}, "
            f"which would make {elder} about {round(age)} at the birth."
        )

    def _spacing(self, child: int, number: int, kid: str) -> str:
        model = self.model
        born = model.birth[child]
        near = sorted(
            (abs(moment - born[0]), moment, spread, other)
            for moment, spread, other in model.fam_births[number]
            if other != child
        )
        if not near:
            return ""
        gap, moment, spread, other = near[0]
        side = "after" if moment < born[0] else "before"
        name = self.full(other)
        if gap < 0.75 and spread < 0.12 and born[1] < 0.12:
            return f"{kid} was born only {self.span(gap)} {side} {name}, too close for one mother."
        if gap < 1.6:
            crowd = [entry for entry in near if entry[0] < 2.6]
            if len(crowd) > 1:
                years = ", ".join(sorted(self.year((entry[1], entry[2])) for entry in crowd))
                return f"There is little room for {kid} ({self.year(born)}) among the other births in this family ({years})."
            return f"{kid} was born about {self.span(gap)} {side} {name}, unusually close."
        return f"{kid} was born {self.between(born, (moment, spread))} {side} the nearest brother or sister ({name}, {self.year((moment, spread))})."

    def _birthplace(self, child: int, number: int, kid: str) -> str:
        model = self.model
        born = model.birth[child]
        spots = [entry for entry in model.fam_spots[number] if entry[2] != child]
        here = self.place(model.birthplace[child])
        if not spots:
            wed = model.wed_place[number]
            return f"{kid} was born in {here}, but the couple married in {self.place(wed)}." if wed >= 0 else ""
        if born:
            spots.sort(key=lambda entry: abs(entry[0] - born[0]) if entry[0] == entry[0] else 99.0)
        told = []
        for _, spot, other in spots[:2]:
            year = f" in {self.year(model.birth[other])}" if model.birth[other] else ""
            told.append(f"{self.full(other)} in {self.place(spot)}{year}")
        return f"{kid} was born in {here}, away from the nearest brothers and sisters: {'; '.join(told)}."

    def _overlap(self, child: int, parent: int, number: int, kid: str, elder: str) -> str:
        model = self.model
        for other in model.spouse_of[parent]:
            births = [entry for entry in model.fam_births[other] if entry[2] != child]
            if other == number or len(births) < 2 or not births[0][0] < model.birth[child][0] < births[-1][0]:
                continue
            partner = next((self.full(p) for p in model.parents[other] if p != parent), "another partner")
            return (
                f"{kid} was born in {self.year(model.birth[child])}, while {elder} was having children with {partner} "
                f"({self.year(births[0][:2])} to {self.year(births[-1][:2])})."
            )
        return ""

    def _couple(self, parent: int, number: int, role: int, elder: str) -> str:
        model = self.model
        own, wed, died = model.birth[parent], model.married[number], model.death[parent]
        if wed and died and died[0] < wed[0] - 0.05:
            return f"{elder} died in {self.year(died)}, before the marriage recorded here ({self.year(wed)})."
        if wed and own and (wed[0] - own[0] < 16 or wed[0] - own[0] > 50):
            age = wed[0] - own[0]
            if age < 0:
                return f"{elder} was born in {self.year(own)}, after the marriage recorded here ({self.year(wed)})."
            if age < 1:
                return f"{elder} was born in {self.year(own)}, the year of the marriage recorded here."
            return f"{elder} was about {int(age)} at the marriage recorded here ({self.year(wed)})."
        for other in model.parents[number]:
            theirs = model.birth[other]
            if other != parent and theirs and own and abs(theirs[0] - own[0]) > 15:
                return f"{elder} and the other parent, {self.full(other)}, were born {self.span(abs(theirs[0] - own[0]))} apart."
        return ""

    def _rival(self, child: int, parent: int, number: int, kid: str, rivals: tuple, score: dict) -> str:
        """Name the better candidate and say what speaks for them."""
        chosen = rival_of(rivals, score)
        if chosen is None:
            return ""
        model = self.model
        kind, target = chosen
        if kind == "namesake":
            family, people = None, [target]
        else:
            family, people = (
                target,
                [person for person in model.parents[target] if person not in model.parents[number]],
            )
            people = people or list(model.parents[target])
        points = []
        born = model.birth[child]
        for person in people:
            own = model.birth[person]
            if born and own and own[1] <= 4 and born[1] <= 4 and 15 <= born[0] - own[0] <= 60:
                name = self.names(
                    person, child, *(one for one in model.parents[number] if one not in (person, child))
                )[0]
                points.append(f"{name} was {int(born[0] - own[0])} when {kid} was born")
                break
        spot = model.birthplace[child]
        if family is not None:
            near = [entry for entry in model.fam_births[family] if entry[2] != child]
            if born and near:
                older = [entry for entry in near if entry[0] <= born[0]]
                younger = [entry for entry in near if entry[0] > born[0]]
                if older and younger and younger[0][0] - older[-1][0] < 9:
                    points.append(
                        f"{kid} fits between their children of {self.year(older[-1][:2])} and {self.year(younger[0][:2])}"
                    )
                else:
                    closest = min(near, key=lambda entry: abs(entry[0] - born[0]))
                    if abs(closest[0] - born[0]) < 6:
                        points.append(f"they had a child in {self.year(closest[:2])}")
            if spot >= 0 and any(model.similar(spot, other) >= 6 for _, other, _ in model.fam_spots[family]):
                points.append(f"their children were also born in or near {self.place(spot)}")
        if spot >= 0 and not any("born in or near" in point for point in points):
            if any(model.similar(spot, home) >= 6 for person in people for home in model.homes[person]):
                points.append(f"they have a recorded tie to {self.place(spot)}")
        for person in people:
            for kind_of, repeated, share, _ in model._namings(child, person):
                if repeated and share < 0.03 and len(points) < 4:
                    whom = {
                        "parent": "after that parent",
                        "grandparent": "after a grandparent there",
                        "maiden": "with a surname from that side",
                    }.get(kind_of)
                    points.append(
                        f"{kid} would be named {whom}"
                        if whom
                        else f"{kid} later used that parent's first name for a child"
                    )
        who = " and ".join(self.label(person) for person in people)
        lead = (
            "Someone else of the same name may be meant"
            if kind == "namesake"
            else "A better fit elsewhere in this tree"
        )
        return (
            f"{lead}: {who}. {'; '.join(points)[:1].upper() + '; '.join(points)[1:] + '.' if points else ''}".rstrip()
        )

    # -- the record that would settle it ----------------------------------

    def settle(self, child: int, parent: int, number: int) -> str:
        model = self.model
        kid = self.full(child)
        if model.ruled_out[parent] > 1 and _impossible(model, child, parent, number):
            homes = [self.place(spot) for spot in model.homes[parent][:1]]
            where = f" ({homes[0]})" if homes else ""
            return (
                f"A birth, baptism, marriage or burial record for {self.full(parent)}{where} that states an age or a "
                "birth date, to check the dates given here before doubting the children."
            )
        when = model.child_birth(child) or model.guess[child]
        spots = [model.birthplace[child], *(spot for _, spot, _ in model.fam_spots[number]), model.wed_place[number]]
        spots += [*model.homes[child], *model.homes[parent]]
        spots = [spot for spot in spots if spot >= 0]
        country = None
        for spot in spots:
            country = _country(self.place(spot))
            if country or len(model.place_parts[spot]) > 1:
                break  # a full place name in a country not listed here is better left general
        where = (
            f"{'' if spots and spots[0] == model.birthplace[child] else 'probably '}{self.place(spots[0])}"
            if spots
            else "place not recorded in this tree"
        )
        if when is None:
            return f"A birth or baptism record for {kid} that names the parents ({where}; no dates in this tree to narrow the years)."
        spread = max(1, math.ceil(2 * when[1]))
        first, last = math.floor(when[0]) - spread, math.floor(when[0]) + spread
        years = f"{first}–{last}"
        kind, note = _record_kind(country, when[0])
        if kind == "census":
            died = model.death[child]
            census = next(year for year in (1850, 1860, 1870, 1880, 1900, 1910, 1920) if year >= when[0])
            if died and died[0] < census + 0.5:
                return f"A birth, baptism, death or burial record for {kid} that names the parents ({where}, {years}); {kid} died before the next census."
            relation = (
                "states each person's relation to the head" if census >= 1880 else "lists the household by name"
            )
            return f"The {census} United States census for {kid} as a child ({where}): it {relation}. A birth or church record from {years} would be stronger if one was kept."
        if kind == "will":
            died = model.death[parent]
            span = f"{math.floor(died[0])}–{math.floor(died[0]) + 3}" if died and died[1] < 3 else f"after {first}"
            return f"The will or estate papers of {self.full(parent)} ({where}, {span}), to see whether {kid} is named as a child."
        return f"{kind} for {kid} ({where}, {years}){note}."


def rival_of(rivals: tuple, score: dict) -> tuple[str, int] | None:
    """The stronger of the two kinds of rival, if either beats the recorded parent."""
    family, double = rivals
    options = []
    if family and family[0] > 0.4 and score["rival"] > 0.6:
        options.append((family[0], "family", family[1]))
    if double and double[0] > 0.8 and score["namesake"] > 0.6:
        options.append((double[0] - 0.5, "namesake", double[1]))
    if not options:
        return None
    _, kind, target = max(options)
    return kind, target


_STATES = (
    "alabama alaska arizona arkansas california colorado connecticut delaware florida georgia hawaii idaho illinois indiana iowa "
    "kansas kentucky louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana nebraska nevada ohio "
    "oklahoma oregon pennsylvania tennessee texas utah vermont virginia washington wisconsin wyoming"
).split() + [
    "new hampshire",
    "new jersey",
    "new mexico",
    "new york",
    "north carolina",
    "north dakota",
    "rhode island",
    "south carolina",
    "south dakota",
    "west virginia",
    "district of columbia",
    "united states",
]
_COUNTRIES = {name: "united states" for name in _STATES}
_COUNTRIES |= {
    name: "england"
    for name in (
        "england",
        "wales",
        "yorkshire",
        "lancashire",
        "london",
        "kent",
        "devon",
        "cornwall",
        "united kingdom",
    )
}
_COUNTRIES |= {
    name: "canada"
    for name in (
        "canada",
        "ontario",
        "nova scotia",
        "new brunswick",
        "manitoba",
        "alberta",
        "saskatchewan",
        "british columbia",
    )
}
_COUNTRIES |= {
    name: "germany"
    for name in (
        "germany",
        "prussia",
        "preussen",
        "bavaria",
        "bayern",
        "sachsen",
        "saxony",
        "hessen",
        "wurttemberg",
        "baden",
    )
}
_COUNTRIES |= {
    name: "australia"
    for name in ("australia", "new south wales", "victoria", "queensland", "tasmania", "south australia")
}
_COUNTRIES |= {
    name: name
    for name in (
        "scotland",
        "ireland",
        "france",
        "belgium",
        "netherlands",
        "luxembourg",
        "austria",
        "switzerland",
        "italy",
        "spain",
        "portugal",
        "poland",
        "russia",
        "ukraine",
        "belarus",
        "lithuania",
        "latvia",
        "estonia",
        "norway",
        "sweden",
        "denmark",
        "finland",
        "iceland",
        "hungary",
        "mexico",
        "brazil",
        "argentina",
        "new zealand",
        "quebec",
    )
}
_COUNTRIES |= {
    "northern ireland": "ireland",
    "prince edward island": "canada",
    "czech republic": "bohemia",
    "czechia": "bohemia",
    "bohemia": "bohemia",
}

# First year in which civil birth registration can be expected, and what it is called there.
_CIVIL = {
    "england": (1838, "Civil birth certificate (General Register Office)"),
    "scotland": (1855, "Statutory birth register entry"),
    "ireland": (1864, "Civil birth registration"),
    "france": (1793, "Civil birth record (acte de naissance)"),
    "belgium": (1797, "Civil birth record"),
    "luxembourg": (1797, "Civil birth record"),
    "netherlands": (1812, "Civil birth record (geboorteakte)"),
    "germany": (1876, "Civil birth record (Geburtsurkunde)"),
    "switzerland": (1876, "Civil birth record"),
    "italy": (1866, "Civil birth record (atto di nascita)"),
    "spain": (1871, "Civil birth record"),
    "portugal": (1911, "Civil birth record"),
    "hungary": (1896, "Civil birth record"),
    "mexico": (1861, "Civil birth record"),
    "brazil": (1889, "Civil birth record"),
    "argentina": (1887, "Civil birth record"),
    "australia": (1856, "Birth certificate from the state registry"),
    "new zealand": (1848, "Civil birth registration"),
    "canada": (1870, "Provincial birth registration"),
    "united states": (1910, "State birth certificate"),
}
_CHURCH = {
    "poland": "Baptism entry in the church register, or its civil copy after 1808,",
    "russia": "Birth entry in the metrical book (metricheskaya kniga)",
    "ukraine": "Birth entry in the metrical book",
    "belarus": "Birth entry in the metrical book",
    "lithuania": "Baptism or birth entry in the metrical book",
    "sweden": "Birth and baptism entry in the parish register (födelsebok)",
    "norway": "Baptism entry in the parish register (kirkebok)",
    "denmark": "Baptism entry in the parish register (kirkebog)",
    "germany": "Baptism entry in the church book (Taufbuch)",
    "austria": "Baptism entry in the church book (Taufbuch)",
    "scotland": "Baptism entry in the Old Parish Register",
    "quebec": "Baptism entry in the parish register",
}


@lru_cache(maxsize=None)
def _country(place: str) -> str | None:
    for part in reversed(place.split(",")):
        name = _COUNTRIES.get(_place_part(part))
        if name == "canada" and "quebec" in plain(place):
            return "quebec"
        if name:
            return name
    return None


def _record_kind(country: str | None, year: float) -> tuple[str, str]:
    if country in _CIVIL and year >= _CIVIL[country][0]:
        return _CIVIL[country][1], ", which should name the parents"
    if country == "united states":
        return ("census", "") if year >= 1833 else ("will", "")
    if year < 1538:
        return (
            "A charter, will, inquest, or chronicle of the time",
            " that states the parents; registers of baptisms had hardly begun",
        )
    if country is None and year >= 1900:
        return "Birth certificate", ", which should name the parents"
    if year < 1650:
        return _CHURCH.get(
            country or "", "Baptism entry in the parish register"
        ), ", if a register that early survives; look for the parents' names"
    return _CHURCH.get(
        country or "", "Baptism entry in the parish or congregation register"
    ), ", to see which parents it names"


# ---------------------------------------------------------------- public functions


def rank_links(doc: gedcom.Document) -> list[tuple[str, str, float]]:
    """Every child-parent link with its chance of being wrong, highest first."""
    model, rows = _measure(doc)
    best: dict[tuple[str, str], float] = {}
    for child, parent, _, chance, _, _ in rows:
        pair = (model.ids[child], model.ids[parent])
        best[pair] = max(chance, best.get(pair, 0.0))
    return sorted(
        ((child, parent, chance) for (child, parent), chance in best.items()),
        key=lambda row: (-row[2], row[0], row[1]),
    )


def _impossible(model: Model, child: int, parent: int, number: int) -> bool:
    """Dates alone rule the link out, with room for vague dates."""
    born, own, died = model.birth[child], model.birth[parent], model.death[parent]
    if not born:
        return False
    father = parent == model.pair[number][FATHER]
    if own:
        slack = 2 * math.hypot(born[1], own[1])
        age = born[0] - own[0]
        if age + slack < 11 or (not father and age - slack > 58) or age - slack > 95:
            return True
    return bool(died and born[0] - died[0] - 2 * math.hypot(born[1], died[1]) > (0.9 if father else 0.05))


def _findings(model: Model, rows: list[tuple], focus: str | None = None) -> list[Finding]:
    wanted = None
    if focus is not None:
        focus = focus.strip("@")
        if focus not in model.at:
            raise ValueError(f"{focus} is not a person in this file")
        wanted, queue = {model.at[focus]}, [model.at[focus]]
        while queue:
            for up in model.above[queue.pop()]:
                if up not in wanted:
                    wanted.add(up)
                    queue.append(up)
    teller = Teller(model)
    findings = []
    for child, parent, number, chance, values, rivals in rows:
        if model.loop[child] == model.loop[parent]:
            chance = max(chance, 0.5)  # no guess: one link or another in the loop must be wrong
        if chance < DOUBT or (wanted is not None and child not in wanted):
            continue
        score = dict(zip(FEATURES, values))
        chosen = rival_of(rivals, score)
        rival = home = None
        if chosen:
            role = FATHER if parent == model.pair[number][FATHER] else MOTHER
            person = chosen[1] if chosen[0] == "namesake" else model.pair[chosen[1]][role]
            rival = model.ids[person] if person >= 0 else None
            home = model.fam_ids[chosen[1]] if chosen[0] == "family" else None
        findings.append(
            Finding(
                child=model.ids[child],
                parent=model.ids[parent],
                family=model.fam_ids[number],
                p_wrong=round(chance, 3),
                at_risk=model.reached[parent],
                reasons=teller.reasons(child, parent, number, values, rivals),
                settle=teller.settle(child, parent, number),
                rival=rival,
                impossible=_impossible(model, child, parent, number),
                rival_family=home,
                verdict=verdict_for(chance),
                child_name=teller.full(child),
                parent_name=teller.full(parent),
                rival_name=teller.full(person) if rival else None,
            )
        )
    findings.sort(key=lambda one: (*_urgency(one.verdict, one.p_wrong, one.at_risk), one.child, one.parent))
    return findings


def _urgency(verdict: str, chance: float, at_risk: int) -> tuple:
    """Strongest word first; within a word, the chance of a mistake times the ancestors lost if it is one."""
    return [word for word, _ in VERDICTS].index(verdict), -chance * at_risk, -chance


@dataclass(frozen=True)
class Entry:
    """One suspected mistake as told to a reader: one link, or both parents of a child in one family."""

    links: list[Finding]
    at_risk: int
    reasons: list[str]
    settle: str

    @property
    def lead(self) -> Finding:
        return max(self.links, key=lambda one: one.p_wrong)


def _entries(model: Model, rows: list[tuple], findings: list[Finding]) -> list[Entry]:
    """Findings grouped into mistakes, worst first: a child put in a wrong family is one mistake, not two."""
    teller = Teller(model)
    homes: dict[tuple[str, str], list[Finding]] = defaultdict(list)
    for one in findings:
        homes[one.child, one.family].append(one)
    several = {(model.at[child], model.fam_at[home]) for (child, home), links in homes.items() if len(links) > 1}
    scored = {(row[0], row[1], row[2]): row for row in rows if (row[0], row[2]) in several}
    entries = []
    for links in homes.values():
        while links:
            first, links = links[0], links[1:]
            for other in links:
                pair = sorted(
                    (first, other),
                    key=lambda one: model.parents[model.fam_at[one.family]].index(model.at[one.parent]),
                )
                keys = [(model.at[one.child], model.at[one.parent], model.fam_at[one.family]) for one in pair]
                reasons, told = teller.together([(*key, *scored[key][4:6]) for key in keys])
                if _one_mistake(model, *pair, *told):
                    links = [one for one in links if one is not other]
                    settle = max(pair, key=lambda one: one.p_wrong).settle
                    entries.append(Entry(pair, _reach(model, [key[1] for key in keys]), reasons, settle))
                    break
            else:
                entries.append(Entry([first], first.at_risk, first.reasons, first.settle))
    entries.sort(
        key=lambda one: (
            *_urgency(one.lead.verdict, one.lead.p_wrong, one.at_risk),
            one.links[0].child,
            one.links[0].parent,
        )
    )
    return entries


def _one_mistake(model: Model, left: Finding, right: Finding, reasons: list[str], others: list[str]) -> bool:
    """Do the doubts about two parents of a child point to the same better family, or rest on the same reasons?"""
    homes = {one.rival_family for one in (left, right) if one.rival_family}
    if len(homes) == 1 and left.rival_family == right.rival_family:
        return True
    couple = {model.at[left.parent], model.at[right.parent]}
    if len(homes) == 2 or any(couple & set(model.parents[model.fam_at[home]]) for home in homes):
        return False  # different mistakes, or one of the two parents is thought right
    shared = len(set(reasons) & set(others))
    return shared > 0 and 2 * shared >= min(len(reasons), len(others))


def _reach(model: Model, people: list[int]) -> int:
    """How many different people are reached going up from any of these, them included."""
    seen, queue = set(people), list(people)
    while queue:
        for up in model.above[queue.pop()]:
            if up not in seen:
                seen.add(up)
                queue.append(up)
    return len(seen)


def check(doc: gedcom.Document, focus: str | None = None) -> list[Finding]:
    """Doubtful parent links, strongest verdict first, then by chance of being wrong times ancestors lost.

    With focus, only links on the way up from that person are returned.
    """
    model, rows = _measure(doc)
    return _findings(model, rows, focus)


# ---------------------------------------------------------------- the page


PRIVATE = "Private: this can name living people. Keep it on your own machine and do not publish it."


# What a link is called from which chance on, and what that word was worth on nine trees the checker was
# never fitted on: 52%, 15% and 6% of the links given each word were planted mistakes. The rest include
# real mistakes those trees already had, so the figures are lower bounds.
VERDICTS = (("Check first", 0.5), ("Doubtful", 0.2), ("Worth a look", 0.0))
WORDS = (
    "What the words mean: in nine test trees where about 1 parent link in 100 had been made wrong on purpose, "
    "those mistakes made up about half of the links called Check first, 1 in 7 of those called Doubtful, and "
    "1 in 16 of those called Worth a look. Your tree may differ. Each is a reason to look for a record, "
    "not proof of a mistake."
)


def verdict_for(chance: float) -> str:
    return next(word for word, least in VERDICTS if chance >= least)


_STYLE = """
:root{--bg:oklch(1 0 0);--surface:oklch(0.975 0.008 160);--ink:oklch(0.19 0.03 160);--muted:oklch(0.40 0.035 160);
--line:oklch(0.86 0.018 160);--primary:oklch(0.43 0.12 160);--evidence:oklch(0.52 0.14 255);--hypothesis:oklch(0.91 0.10 90);
--conflict:oklch(0.47 0.17 25);--body:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
--book:"Iowan Old Style","Palatino Linotype","Book Antiqua",Palatino,Georgia,serif;
--data:ui-monospace,"SFMono-Regular",Consolas,"Liberation Mono",monospace}
*{box-sizing:border-box}
html{background:var(--bg);color:var(--ink);font-family:var(--body);line-height:1.55;scroll-behavior:smooth}
body{margin:0;min-width:18rem;overflow-wrap:anywhere}
a{color:var(--primary);text-underline-offset:.2em}
a:hover{text-decoration-thickness:2px}
:focus-visible{outline:2px solid var(--evidence);outline-offset:3px}
.skip{position:fixed;inset:0 auto auto 0;z-index:3;padding:.65rem 1rem;color:var(--bg);background:var(--ink);transform:translateY(-120%)}
.skip:focus{transform:translateY(0)}
header{border-bottom:1px solid var(--line);background:var(--surface)}
.wide{width:min(100% - 2rem,68rem);margin-inline:auto}
header .wide{padding-block:clamp(1.25rem,3vw,2.5rem) 1.25rem}
h1,h2,h3{font-family:var(--book);font-weight:600;text-wrap:balance}
h1{margin:0;font-size:clamp(2rem,5vw,3.75rem);line-height:1.05;letter-spacing:-.03em}
h2{margin:0 0 1rem;font-size:1.25rem;line-height:1.2}
h3{margin:0;font-size:1.25rem;line-height:1.25}
p{max-width:65ch;margin:.5rem 0 0;text-wrap:pretty}
header p{color:var(--muted)}
header .private{color:var(--ink);font-weight:600}
main{padding-block:1.5rem 3rem}
section+section{margin-top:2.5rem}
.ranked{margin:0;padding:0;list-style:none;border-top:1px solid var(--line)}
.ranked li{display:grid;grid-template-columns:2.5rem minmax(0,1fr) 11rem 9rem;gap:.25rem 1rem;align-items:baseline;padding:.6rem 0;border-bottom:1px solid var(--line)}
.rank,.id,code{font-family:var(--data);font-size:.75rem;color:var(--muted)}
.small{font-size:.875rem;color:var(--muted)}
.finding{padding-block:1.5rem;border-top:1px solid var(--line);scroll-margin-top:1rem}
.finding:target{outline:2px solid var(--primary);outline-offset:.75rem}
.body{display:grid;grid-template-columns:minmax(0,24rem) minmax(0,1fr);gap:1rem 2.5rem;margin-top:.75rem}
.sketch{display:block;width:100%;max-width:27rem;height:auto}
.sketch text{fill:var(--ink);font-family:var(--body);font-size:14px}
.sketch .life{fill:var(--muted);font-size:12px}
.sketch path{fill:none;stroke-width:2}
.sure{stroke:var(--muted)}
.doubt{stroke:var(--conflict);stroke-dasharray:6 4}
.maybe{stroke:oklch(0.62 0.13 80);stroke-dasharray:8 3 2 3}
.sketch .tag{fill:var(--conflict);font-size:12px;font-weight:600}
.sketch .other{fill:oklch(0.45 0.10 75);font-size:12px;font-weight:600}
h4{margin:0 0 .25rem;font-size:1rem}
.body ul{max-width:65ch;margin:0 0 1rem;padding-left:1.2rem}
.body li+li{margin-top:.35rem}
.body p{margin:0 0 1rem}
code{color:var(--ink);background:var(--surface);padding:.1rem .3rem;border-radius:4px}
@media(max-width:46rem){.body{grid-template-columns:minmax(0,1fr)}
.ranked li{grid-template-columns:2rem minmax(0,1fr)}.ranked li>:nth-child(n+3){grid-column:2}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
@media print{.skip{display:none}.finding{break-inside:avoid}.wide{width:100%}}
"""


def _sketch(teller: Teller, entry: Entry) -> str:
    """The child, the doubtful lines, and up to two generations that hang on them."""
    model = teller.model
    child, parents = model.at[entry.links[0].child], [model.at[one.parent] for one in entry.links]
    rivals = list(dict.fromkeys(model.at[one.rival] for one in entry.links if one.rival))
    # depth, row joined to, kind of line, name, life
    rows: list[tuple[int, int, str, str, str]] = [
        (1, len(rivals), "maybe", teller.full(rival), teller.life(rival)) for rival in rivals
    ]
    start = len(rows)
    rows.append((0, -1, "", teller.full(child), teller.life(child)))
    drawn = {child, *parents}

    def climb(person: int, row: int, depth: int) -> None:
        for home in model.child_of[person][:1]:
            for elder in model.parents[home][:2]:
                if elder not in drawn:
                    drawn.add(elder)
                    rows.append((depth, row, "sure", teller.full(elder), teller.life(elder)))
                    if depth < (3 if len(parents) == 1 else 2):
                        climb(elder, len(rows) - 1, depth + 1)

    for parent in parents:
        rows.append((1, start, "doubt", teller.full(parent), teller.life(parent)))
        climb(parent, len(rows) - 1, 2)
    more = entry.at_risk - len(drawn - {child})
    if more > 0:
        text = f"and {more:,} more {'person' if more == 1 else 'people'} above"
        rows.append((2, start + 1, "sure", text, "") if len(parents) == 1 else (1, -1, "", text, ""))
    height, step = 46, 22
    parts = []
    for row, (depth, joined, kind, name, life) in enumerate(rows):
        x, y = 6 + depth * step, row * height + 20
        if joined >= 0:
            # leave the other row below its text when going down, above it when going up
            edge = joined * height + (
                3 if joined > row else 42 if rows[joined][4] or rows[joined][2] in ("doubt", "maybe") else 26
            )
            parts.append(f'<path class="{kind}" d="M{x - 14} {edge}V{y - 4}H{x - 2}"/>')
        room = 40 - 3 * depth
        text = name if len(name) <= room else name[: room - 1].rstrip() + "…"
        parts.append(f'<text x="{x + 2}" y="{y}">{escape(text)}</text>')
        tag = {"doubt": ("tag", "doubtful link"), "maybe": ("other", "better fit")}.get(kind)
        extra = f'<tspan class="{tag[0]}">{tag[1]}</tspan>{" · " if life else ""}' if tag else ""
        if extra or life:
            parts.append(f'<text class="life" x="{x + 2}" y="{y + 16}">{extra}{escape(life)}</text>')
    title = f"{teller.full(child)}, the doubtful {'line' if len(parents) == 1 else 'lines'} to "
    title += f"{' and '.join(map(teller.full, parents))}, and {_count(entry.at_risk, 'person', 'people')} at stake"
    if rivals:
        title += f". Better fit: {' and '.join(map(teller.full, rivals))}"
    return f'<svg class="sketch" viewBox="0 0 340 {len(rows) * height}" role="img" aria-label="{escape(title, quote=True)}">{"".join(parts)}</svg>'


def _count(number: int, one: str, many: str) -> str:
    return f"{number:,} {one if number == 1 else many}"


def _heading(teller: Teller, entry: Entry, name) -> str:
    """Whose parents are in doubt, with people named by the function given."""
    model = teller.model
    role = "parents"
    if len(entry.links) == 1:
        one = entry.links[0]
        role = "father" if model.at[one.parent] == model.pair[model.fam_at[one.family]][FATHER] else "mother"
    parents = " and ".join(name(model.at[one.parent]) for one in entry.links)
    return f"{parents} as {role} of {name(model.at[entry.links[0].child])}"


def _stake(teller: Teller, entry: Entry) -> str:
    """The verdict and how much hangs on it, in one or two sentences."""
    at = teller.model.at
    text = f"{entry.lead.verdict}. {_count(entry.at_risk, 'ancestor hangs', 'ancestors hang')} on "
    people = [teller.full(at[one.parent]) for one in entry.links]
    text += f"{'this link' if len(people) == 1 else 'these two links'}, counting {' and '.join(people)}."
    for one, name in zip(entry.links, people):
        if one.verdict != entry.lead.verdict:
            text += f" The doubt about {name} is weaker."
    return text


def _cuts(entry: Entry) -> str:
    """Options to paste into a command. The ids come from the file, so they are quoted for the shell."""
    pairs = [f"{one.child}:{one.parent}" for one in entry.links]
    return " ".join(shlex.quote(f"--cut={pair}") if pair[0] == "-" else f"--cut {shlex.quote(pair)}" for pair in pairs) + (
        " --export NEW.ged"
    )


def _tally(model: Model, entries: list[Entry]) -> str:
    """Mistakes and links are counted apart, since one mistake often shows as two doubtful links."""
    links = sum(len(entry.links) for entry in entries)
    text = f"{_count(len(entries), 'possible mistake', 'possible mistakes')} found"
    return text + (f", in {_count(links, 'parent link', 'parent links')}." if links else ".")


def html_page(model: Model, entries: list[Entry], limit: int, source: str) -> str:
    teller = Teller(model)
    listed, details = [], []
    for rank, entry in enumerate(entries[:limit], 1):
        names = escape(_heading(teller, entry, teller.full))
        listed.append(
            f'<li><span class="rank">{rank}</span><a href="#finding-{rank}">{names}</a>'
            f'<span class="small">{entry.lead.verdict}</span>'
            f'<span class="small">{_count(entry.at_risk, "ancestor", "ancestors")}</span></li>'
        )
        reasons = "".join(f"<li>{escape(reason)}</li>" for reason in entry.reasons)
        ruled_out = [teller.full(model.at[one.parent]) for one in entry.links if one.impossible]
        conflict = (
            f" The dates as recorded rule out {' and '.join(ruled_out)}, so a date or the link is wrong."
            if ruled_out
            else ""
        )
        ids = f"{entry.links[0].child} → {' and '.join(one.parent for one in entry.links)}, family {entry.links[0].family}"
        pairs = json.dumps([[one.child, one.parent] for one in entry.links])
        details.append(
            f'<article class="finding" id="finding-{rank}" data-cuts="{escape(pairs)}" aria-labelledby="name-{rank}"><h3 id="name-{rank}">{rank}. {names}</h3>'
            f'<p class="small">{escape(_stake(teller, entry) + conflict)} <span class="id">{escape(ids)}</span></p>'
            f'<div class="body">{_sketch(teller, entry)}<div><h4>Why</h4><ul>{reasons}</ul>'
            f"<h4>Record most likely to settle it</h4><p>{escape(entry.settle)} This page cannot tell whether that record survives.</p>"
            f'<p class="small">To save a copy of the tree without {"this link" if len(entry.links) == 1 else "these links"}, '
            f'run the check again with <code>{escape(_cuts(entry))}</code> in place of <code>--html</code> and its file name. <a href="#list">Back to the list</a></p></div></div></article>'
        )
    summary = (
        f"{_count(len(model.ids), 'person', 'people')} and {_count(len(model.links), 'parent link', 'parent links')} checked in "
        f"{escape(source)}. {_tally(model, entries)}"
    )
    if limit < len(entries):
        summary += f" The first {limit:,} are shown."
    body = (
        f'<section aria-labelledby="list"><h2 id="list">Ranked list</h2><ol class="ranked">{"".join(listed)}</ol></section>'
        f'<section aria-labelledby="each"><h2 id="each">Each one in turn</h2>{"".join(details)}</section>'
        if listed
        else '<section><h2 id="list">No doubtful links found</h2><p>That is not proof that every link is right: a wrong parent who fits the dates, places and names leaves no trace in the tree itself.</p></section>'
        if not entries
        else '<section><h2 id="list">Nothing shown</h2><p>Raise --limit to see the possible mistakes.</p></section>'
    )
    guide = (
        "<p>The strongest doubts come first. Among those given the same word, the order weighs how likely a mistake is "
        f"against how many ancestors are lost if it is one.</p><p>{WORDS}</p>"
        if entries
        else ""
    )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'\">"
        '<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">'
        '<meta name="color-scheme" content="light"><link rel="icon" href="data:,"><title>Parent links to check</title>'
        f'<style>{_STYLE}</style></head><body><a class="skip" href="#list">Skip to the list</a>'
        f'<header><div class="wide"><h1>Parent links to check</h1><p>{summary}</p>'
        f'{guide}<p class="private">{PRIVATE}</p></div></header><main class="wide">{body}</main></body></html>\n'
    )


# ---------------------------------------------------------------- command line


_CONTROLS = re.compile("[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def human_lines(model: Model, entries: list[Entry], limit: int) -> list[str]:
    teller = Teller(model)
    lines = [
        PRIVATE,
        f"Checked {_count(len(model.ids), 'person', 'people')} and {_count(len(model.links), 'parent link', 'parent links')}. "
        f"{_tally(model, entries)}",
    ]
    if entries[:limit]:
        lines.append(WORDS)
    for rank, entry in enumerate(entries[:limit], 1):
        lines += [
            "",
            f"{rank}. {_heading(teller, entry, teller.label)}",
            f"   {_stake(teller, entry)}",
            *(f"   - {reason}" for reason in entry.reasons),
            f"   Look for: {entry.settle}",
            f"   To leave this out of a copy: {_cuts(entry)}",
        ]
    if limit < len(entries):
        lines += ["", f"{len(entries) - limit:,} more not shown. Raise --limit to see them."]
    return lines


def _write_new(path: Path, data: bytes) -> None:
    """Create a file only its owner can read; refuse if anything is already there."""
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(handle, "wb") as target:
            target.write(data)
    except OSError:
        path.unlink(missing_ok=True)
        raise


def _parse_cut(text: str) -> str:
    text = text.replace("@", "")
    if ":" not in text[1:-1]:
        raise argparse.ArgumentTypeError(f"{text!r} is not CHILD:PARENT, for example I12:I7")
    return text


def _split_cut(doc: gedcom.Document, text: str) -> tuple[str, str]:
    """Child and parent. An id may hold a colon itself, so every colon is tried against the file."""
    pairs = [(text[:at], text[at + 1 :]) for at, letter in enumerate(text) if letter == ":"]
    return next((pair for pair in pairs if pair[0] in doc.people and pair[1] in doc.people), pairs[0])


def _at_least_zero(text: str) -> int:
    number = int(text)
    if number < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return number


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tree", type=Path, metavar="FILE.ged", help="GEDCOM file (5.5, 5.5.1 or 7.0)")
    parser.add_argument("--json", action="store_true", dest="as_json", help="print the findings as JSON")
    parser.add_argument(
        "--limit",
        type=_at_least_zero,
        default=None,
        metavar="N",
        help="how many to show (default 25, 200 with --html, all with --json)",
    )
    parser.add_argument("--focus", metavar="ID", help="check only the ancestors of this person")
    parser.add_argument(
        "--cut",
        action="append",
        type=_parse_cut,
        default=[],
        metavar="CHILD:PARENT",
        help="link to leave out of the exported copy; can be repeated",
    )
    parser.add_argument(
        "--export", type=Path, metavar="OUT.ged", help="write a copy of the tree with the --cut links removed"
    )
    parser.add_argument("--html", type=Path, metavar="OUT.html", help="write a private page with every finding shown")
    args = parser.parse_args()
    if args.cut and not args.export:
        parser.error("--cut needs --export OUT.ged; the input file is never changed")

    issues: list[Issue] = []
    findings: list[Finding] = []
    report: dict = {"private": True, "note": PRIVATE}
    lines: list[str] = []
    for option, path in (("export", args.export), ("html", args.html)):
        if path is not None and (path.exists() or path.is_symlink()):
            issues.append(
                Issue(
                    "OUTPUT_EXISTS",
                    f"/{option}",
                    f"{path} already exists. Choose a new name; nothing is overwritten.",
                )
            )
    if args.export and args.html and args.export.absolute() == args.html.absolute():
        issues.append(Issue("OUTPUT_EXISTS", "/html", "--export and --html name the same file."))
    doc = None
    if not issues:
        try:
            doc = gedcom.load(args.tree)
        except (OSError, ValueError) as error:
            issues.append(Issue("FILE_READ_ERROR", "/", f"Could not read GEDCOM file: {error}"))
    if doc is not None:
        report["warnings"] = list(doc.warnings)
        if not doc.people:
            issues.append(
                Issue("NO_PEOPLE", "/", "No people were found in this file, so there was nothing to check.")
            )
        elif args.as_json or args.html or not args.export:
            model, rows = _measure(doc)
            try:
                every = _findings(model, rows, args.focus)
            except ValueError as error:
                issues.append(Issue("PERSON_NOT_FOUND", "/focus", str(error)))
            else:
                limit = (
                    args.limit if args.limit is not None else 200 if args.html else len(every) if args.as_json else 25
                )
                entries = _entries(model, rows, every) if args.html or not args.as_json else []
                findings = every[:limit]
                report |= {
                    "people": len(model.ids),
                    "families": len(model.fam_ids),
                    "links": len(model.links),
                    "doubtful": len(every),
                    "findings": [asdict(finding) for finding in findings],
                }
                lines += [PRIVATE, _tally(model, entries)] if args.html else human_lines(model, entries, limit)
                if args.html:
                    try:
                        _write_new(args.html, html_page(model, entries, limit, args.tree.name).encode("utf-8", "replace"))
                        report["html"] = str(args.html)
                        lines.append(f"Page written to {args.html}")
                    except OSError as error:
                        issues.append(Issue("OUTPUT_ERROR", "/html", f"Could not write the page: {error}"))
        packed = args.export is not None and args.export.suffix.casefold() == ".gdz"
        if packed and not doc.archived:
            issues.append(
                Issue("EXPORT_NAME", "/export", "The tree is not a .gdz archive. Give the copy a name ending in .ged.")
            )
        if args.export and not issues:
            try:
                cuts = [_split_cut(doc, text) for text in args.cut]
                for child, parent in cuts:
                    doc.cut_parent(child, parent)
                _write_new(args.export, doc.to_bytes(plain=not packed))
                report["export"] = str(args.export)
                report["cut"] = [{"child": child, "parent": parent} for child, parent in cuts]
                report["warnings"] = list(doc.warnings)
                if doc.archived and not packed:
                    lines.append("The copy holds the tree only. For a copy with the archive's media, name it .gdz.")
                lines.append(f"Copy with {_count(len(args.cut), 'link', 'links')} removed written to {args.export}")
            except (ValueError, KeyError) as error:
                issues.append(Issue("LINK_NOT_FOUND", "/cut", f"Nothing was written: {error}"))
            except OSError as error:
                issues.append(Issue("OUTPUT_ERROR", "/export", f"Could not write the copy: {error}"))
    if args.as_json:
        report["issues"] = [asdict(issue) for issue in issues]
        report.setdefault("findings", [])
        print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True))
    else:
        lines += [f"{issue.code} {issue.path}: {issue.message}" for issue in issues]
        for warning in list(doc.warnings)[:10] if doc else []:
            lines.append(f"Note on the file: {warning}")
        # names come from the file: control and text-direction characters in them must not reach the terminal
        text = "\n".join(_CONTROLS.sub("\ufffd", line) for line in lines)
        encoding = sys.stdout.encoding or "utf-8"
        print(text.encode(encoding, "replace").decode(encoding))
    return 1 if issues or report.get("doubtful") else 0


if __name__ == "__main__":
    raise SystemExit(main())
