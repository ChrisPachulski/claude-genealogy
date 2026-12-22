#!/usr/bin/env python3
"""Build a cited, unproved tree from an imported family, and write its summary in plain words."""

from __future__ import annotations

###############
# Imports and constants
###############

import difflib
import re
from collections import deque
from datetime import date

from family_table import plain_name
from family_text import date_span
from living_text import LIFESPAN_YEARS

SOURCE_ID = "source-import"
NO_NAME = "Name not recorded"
YOUNGEST_PARENT = 12  # years
LONGEST_LIFE = 120    # years
SHOWN = 5             # items printed before pointing to the full list
LEFT_OUT_HEADINGS = {
    "missing": "Links to a person or record that is not in the file",
    "other": "Facts with no place in the tree yet",
    "media": "Photos and documents. A tree file holds only their names, not the pictures",
    "sex": "Sex. The tree has no place for it",
    "private": "Contact details and identity numbers. They stay only in your original file",
    "empty": "Lines with nothing written on them. An empty death line does not say that someone died",
    "above": "Rows above the headings",
    "program": "Housekeeping that your old program wrote for itself",
}
COUNTED_ONLY = {"sex", "program", "empty"}
NOT_A_SURNAME = {"unknown", "unk", "lnu", "nn", "living", "private", "none"}

###############
# Finding people
###############


def short_name(person: dict) -> str:
    """Return a name, or where to find the person who has none."""
    return person["name"] or f"the person on {person['where']}"


def shown_name(person: dict) -> str:
    """Return a name, with the birth or death date that tells namesakes apart."""
    name = short_name(person)
    for event, word in (("birth", "born"), ("death", "died")):
        if person[event] and person[event]["date"]:
            return f"{name} ({word} {person[event]['date']})"
    return name


def family_title(person: dict) -> str | None:
    """Return a title such as 'The Kestrel family', or None when the person has no family name to use."""
    surname = person.get("surname", "")
    plain = "".join(mark for mark in surname if mark.isalpha())
    if not plain or plain.casefold() in NOT_A_SURNAME or surname not in person["name"] or not re.fullmatch(r"[^\d_()?@]+", surname):
        return None
    return f"The {surname} family"


def find_start(family: dict, wanted: str | None) -> int:
    """Return the person to start from: the one named, or the first in the file."""
    people = family["people"]
    if not wanted:
        return 0
    reference = wanted.strip().strip("@")
    matches = [index for index, person in enumerate(people) if person["ref"] and person["ref"] == reference]
    matches = matches or [
        index for index, person in enumerate(people)
        if plain_name(wanted) in {plain_name(name) for name in [person["name"], *person["aliases"]] if name}
    ]
    if len(matches) == 1:
        return matches[0]
    if matches:
        listed = "; ".join(
            f"{shown_name(people[index])}, {people[index]['where']}, ID {people[index]['ref'] or 'none'}"
            for index in matches[:SHOWN]
        )
        raise ValueError(f"More than one person is called {wanted}: {listed}. Give the ID instead of the name.")
    close = difflib.get_close_matches(wanted, [person["name"] for person in people if person["name"]], n=3, cutoff=0.8)
    hint = f" Did you mean {' or '.join(dict.fromkeys(close))}?" if close else ""
    raise ValueError(f"Nobody in the file is called {wanted}.{hint}")


def _unique_links(family: dict) -> tuple[list[tuple[int, int, str]], list[tuple[int, int, str]], list[int]]:
    """Return parent links and couples once each, and the people linked to themselves."""
    parents = list(dict.fromkeys(family["parents"]))
    couples: dict[frozenset[int], tuple[int, int, str]] = {}
    for one, other, kind in family["couples"]:
        pair = frozenset((one, other))
        if pair not in couples or kind == "spouse":
            couples[pair] = (one, other, kind)
    selves = [one for one, other, _ in [*parents, *couples.values()] if one == other]
    return (
        [link for link in parents if link[0] != link[1]],
        [link for link in couples.values() if link[0] != link[1]],
        list(dict.fromkeys(selves)),
    )


###############
# The tree
###############


def _event(facts: dict | None, *, keep_empty: bool) -> dict | None:
    """Return a birth or death as an unproved, cited event."""
    if facts is None or not (keep_empty or facts["date"] or facts["place"]):
        return None
    known = {field: facts[field] for field in ("date", "place") if facts[field]}
    return known | {"confidence": "hypothesis", "citations": [SOURCE_ID]}


def _ended(note: str) -> str:
    """Close a note with a full stop, so that notes shown in one paragraph stay apart."""
    return note if note[-1:] in ".!?:;\"')" else f"{note}."


def _person(person: dict, index: int) -> dict:
    """Return one person of the tree, living until a record of their death is found."""
    birth = _event(person["birth"], keep_empty=False)
    death = _event(person["death"], keep_empty=True)
    record = f", ID {person['ref']}" if person["ref"] else ""
    entry = {
        "id": f"p{index + 1}",
        "name": person["name"] or NO_NAME,
        "confidence": "hypothesis",
        "citations": [SOURCE_ID],
        "aliases": [alias for alias in dict.fromkeys(person["aliases"]) if alias != person["name"]],
        "privacy": "living",
        "birth": birth,
        "death": death,
        "notes": "\n".join([*map(_ended, person["notes"]), f"Original record: {person['where']}{record}."]),
    }
    return {field: value for field, value in entry.items() if value not in (None, [])}


def day_in_words(day: date) -> str:
    """Write a day as 4 June 2026."""
    return f"{day.day} {day:%B %Y}"


def _source(family: dict, today: date, *, told: bool) -> dict:
    """Describe the file or the conversation that every imported claim cites.

    The file's own name stays out of the tree, because it often holds the name of someone living.
    """
    origin, day = family["origin"], day_in_words(today)
    made = "".join([
        f", made by {origin['maker']}" if origin["maker"] else "",
        f", dated {origin['date']}" if origin["date"] else "",
    ])
    if told:
        title = "What the family remembers"
        citation = f"Family conversation, written down on {day}. Memory, not a record."
    else:
        word = "Family table" if origin["kind"] == "CSV table" else "Family tree file"
        title = f"{word}, brought in on {day}"
        citation = f"{word} ({origin['kind']}{made}), brought in on {day}. Its claims are unproved."
    return {
        "id": SOURCE_ID,
        "title": title,
        "citation": citation,
        "layer": "other" if told else "derivative",
        "supports_people": [f"p{index + 1}" for index in range(len(family["people"]))],
        "accessed": today.isoformat(),
        "notes": " ".join([
            "This says where the claims came from. It does not prove them. Look for a record of each one.",
            *origin["notes"],
        ]),
    }


def build_tree(family: dict, *, project: dict, start: int, today: date, told: bool) -> dict:
    """Return a tree in which every imported claim is an unproved lead."""
    parents, couples, _ = _unique_links(family)
    claim = {"confidence": "hypothesis", "citations": [SOURCE_ID]}
    links = [(one, other, kind) for one, other, kind in [*parents, *couples]]
    return {
        "schema_version": "1.0",
        "project": project | {"start_person": f"p{start + 1}"},
        "people": [_person(person, index) for index, person in enumerate(family["people"])],
        "relationships": [
            {"id": f"r{number}", "from": f"p{one + 1}", "to": f"p{other + 1}", "type": kind} | claim
            for number, (one, other, kind) in enumerate(links, start=1)
        ],
        "walls": [],
        "stories": {},
        "photos": {},
        "sources": [_source(family, today, told=told)],
    }


###############
# Impossible facts
###############


def _later(day: tuple[int, int, int], years: int) -> tuple[int, int, int]:
    """Return the same day some years later."""
    return day[0] + years, day[1], day[2]


def _finish_order(count: int, below: dict[int, list[int]]) -> list[int]:
    """Return people in the order a walk down the tree finishes with them."""
    order: list[int] = []
    seen: set[int] = set()
    for root in range(count):
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(below.get(root, [])))]
        while stack:
            person, rest = stack[-1]
            child = next((each for each in rest if each not in seen), None)
            if child is None:
                order.append(person)
                stack.pop()
            else:
                seen.add(child)
                stack.append((child, iter(below.get(child, []))))
    return order


def _loops(count: int, parents: list[tuple[int, int, str]]) -> list[list[int]]:
    """Return each group of people who are their own ancestors by birth."""
    below: dict[int, list[int]] = {}
    above: dict[int, list[int]] = {}
    for parent, child, kind in parents:
        if kind == "parent":
            below.setdefault(parent, []).append(child)
            above.setdefault(child, []).append(parent)
    groups: list[list[int]] = []
    placed: set[int] = set()
    for root in reversed(_finish_order(count, below)):
        if root in placed:
            continue
        placed.add(root)
        group, queue = [root], [root]
        while queue:
            fresh = [person for person in dict.fromkeys(above.get(queue.pop(), [])) if person not in placed]
            placed.update(fresh)
            group.extend(fresh)
            queue.extend(fresh)
        groups.extend([sorted(group)] if len(group) > 1 else [])
    return sorted(groups)


def impossible_facts(family: dict) -> list[str]:
    """List claims that cannot be true, reading every date as widely as it was written."""
    people = family["people"]
    parents, _, selves = _unique_links(family)
    births, deaths = (
        [date_span(person[event].get("written") or person[event]["date"]) if person[event] else None for person in people]
        for event in ("birth", "death")
    )
    found = [f"{shown_name(people[index])} is linked to themselves. That link was not brought over." for index in selves]
    for person, birth, death in zip(people, births, deaths, strict=True):
        if birth and death and death[1] < birth[0]:
            found.append(
                f"{short_name(person)} died ({person['death']['date']}) before being born"
                f" ({person['birth']['date']})."
            )
        elif birth and death and death[0] > _later(birth[1], LONGEST_LIFE):
            found.append(
                f"{short_name(person)} lived more than {LONGEST_LIFE} years ({person['birth']['date']} to"
                f" {person['death']['date']})."
            )
    for parent, child, kind in parents:
        if kind != "parent" or not births[parent] or not births[child]:
            continue
        if births[child][1] < _later(births[parent][0], YOUNGEST_PARENT):
            early = births[child][1] < births[parent][0]
            what = "was born after their child" if early else f"was younger than {YOUNGEST_PARENT} at the birth of"
            found.append(f"{shown_name(people[parent])} {what} {shown_name(people[child])}.")
    for group in _loops(len(people), parents):
        names = ", ".join(shown_name(people[index]) for index in group[:SHOWN])
        more = f", and {len(group) - SHOWN} more" if len(group) > SHOWN else ""
        found.append(f"These people are their own ancestors, which cannot be: {names}{more}.")
    return found


###############
# Living people
###############


def living_counts(family: dict, today: date) -> dict[str, int]:
    """Count people whose death is stated, people born too long ago to be living, and everyone else."""
    counts = {"stated": 0, "old": 0, "living": 0}
    for person in family["people"]:
        birth = date_span((person["birth"] or {}).get("date") or person["baptism"])
        old = birth is not None and birth[1][0] + LIFESPAN_YEARS <= today.year
        counts["stated" if person["death"] is not None else "old" if old else "living"] += 1
    return counts


###############
# Next questions
###############


def _distances(family: dict, start: int) -> dict[int, int]:
    """Return how many links each person is from the start, following blood lines upward first."""
    parents, couples, _ = _unique_links(family)
    near: dict[int, list[tuple[int, int]]] = {}
    for one, other, kind in [*parents, *couples]:
        up = 1 if kind == "parent" else 10
        near.setdefault(other, []).append((one, up))
        near.setdefault(one, []).append((other, 10))
    distances = {start: 0}
    buckets: dict[int, list[int]] = {0: [start]}
    while buckets:
        distance = min(buckets)
        for person in buckets.pop(distance):
            if distances[person] < distance:
                continue
            for other, step in near.get(person, []):
                if distance + step < distances.get(other, 1 << 30):
                    distances[other] = distance + step
                    buckets.setdefault(distance + step, []).append(other)
    return distances


def _parent_question(family: dict, person: int, known: list[int]) -> str:
    """Ask for the parent or parents of one person that are missing."""
    people = family["people"]
    name = shown_name(people[person])
    if not known:
        return f"Who were the parents of {name}?"
    role = family.get("roles", {}).get((known[0], person))
    parent = people[known[0]]["name"] or "a person with no name"
    if role:
        return f"Who was the {'mother' if role == 'father' else 'father'} of {name}?"
    return f"Who was the other parent of {name}? Only {parent} is recorded."


def next_questions(family: dict, start: int) -> list[str]:
    """List open questions, nearest to the start person first, with the three most useful at the top."""
    people = family["people"]
    distances = _distances(family, start)
    parents_of: dict[int, list[int]] = {}
    for parent, child, kind in _unique_links(family)[0]:
        if kind == "parent":
            parents_of.setdefault(child, []).append(parent)
    order = sorted(distances, key=lambda person: (distances[person], person))
    asked = [text for person, text in sorted(family["questions"], key=lambda pair: distances.get(pair[0], 1 << 30))]
    covered = {person for person, text in family["questions"] if re.search(r"father|mother|parents", text)}
    lines = [
        _parent_question(family, person, parents_of.get(person, []))
        for person in order
        if len(parents_of.get(person, [])) < 2 and person not in covered
    ]
    births = [
        f"When and where was {short_name(people[person])} born?"
        for person in order
        if not (people[person]["birth"] or {}).get("date") and "born" not in people[person]["unknown"]
    ]
    deaths = [
        f"When did {shown_name(people[person])} die? A death record is what proves it."
        for person in order
        if people[person]["death"] is not None and not people[person]["death"]["date"]
    ]
    record = [f"Which record shows when {short_name(people[start])} was born, and who the parents were?"]
    first = [*asked[:2], *lines[:1], *births[:1], *deaths[:1], *lines[1:2], *record]
    return list(dict.fromkeys([*first[:3], *asked, *lines, *births, *deaths, *record]))


###############
# Words for the reader
###############


def _many(count: int, one: str, many: str = "") -> str:
    """Write a count with its noun."""
    return f"{count:,} {one if count == 1 else many or one + 's'}"


def _bullets(items: list[str], limit: int | None) -> list[str]:
    """Write items as a list, cutting a long one short when a limit is given."""
    cut = items if limit is None else items[:limit]
    more = [f"  - and {len(items) - len(cut):,} more"] if len(cut) < len(items) else []
    return [f"  - {item}" for item in cut] + more


def _ranges(numbers: list[int]) -> str:
    """Write line numbers with runs shortened, such as 4-9, 12."""
    ordered = sorted(set(numbers))
    runs: list[list[int]] = []
    for number in ordered:
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return ", ".join(f"{first}-{last}" if last > first else str(first) for first, last in runs)


def _living_lines(family: dict, today: date, *, told: bool) -> list[str]:
    """Explain who is treated as living, and why."""
    counts, total = living_counts(family, today), len(family["people"])
    were = "was" if counts["old"] == 1 else "were"
    lines = [f"Treated as living: {'all ' if total > 1 else ''}{total:,}. Nobody can be published yet."]
    if counts["stated"]:
        lines.append(
            f"  - {counts['stated']:,} died, according to {'what was said' if told else 'the file'}."
            f" {'Memory' if told else 'A file'} is a claim, not proof, so find a record of each death."
        )
    if counts["old"]:
        lines.append(
            f"  - {counts['old']:,} {were} born {LIFESPAN_YEARS} or more years ago with no death given."
            " A record is needed here too."
        )
    if counts["living"]:
        lines.append(f"  - {counts['living']:,} may really be living. Take care with what you share about them.")
    return lines


def summary_lines(
    family: dict, start: int, today: date, *, report: str, told: bool, limit: int | None = SHOWN
) -> list[str]:
    """Write the summary, short for the screen or complete for the project folder."""
    parents, couples, _ = _unique_links(family)
    impossible, questions = impossible_facts(family), next_questions(family, start)
    repaired: dict[str, list[int]] = {}
    for number, what in family["repairs"]:
        repaired.setdefault(what, []).append(number)
    checks = [
        *family["checks"],
        *(f"{_many(len(numbers), 'line')} {what}: {_ranges(numbers)}." for what, numbers in repaired.items()),
    ]
    matter = {number for entry in family["left_out"] if entry["kind"] not in COUNTED_ONLY for number in entry["lines"]}
    routine = len({number for entry in family["left_out"] for number in entry["lines"]} - matter)
    private = len({number for entry in family["left_out"] if entry["kind"] == "private" for number in entry["lines"]})
    verb = "only gives a sex, is empty, or is" if routine == 1 else "only give a sex, are empty, or are"
    lesser = f"{_many(routine, family['unit'])} {verb} housekeeping by your old program"
    held = (
        f" {_many(private, family['unit'])} held contact details or identity numbers, which stay only in your own file."
        if private
        else ""
    )
    parts = "parts of " if family["unit"] == "row" else ""
    left = "Not brought over: nothing. Everything in the file is in the project."
    if matter:
        left = (
            f"Not brought over: {parts}{_many(len(matter), family['unit'])}.{held} The list, with {family['unit']} numbers,"
            f" is in {report}/not-brought-over.txt.{f' Another {lesser}.' if routine else ''}"
        )
    elif routine:
        left = f"Nothing of substance was left out: {lesser}."
    return [
        f"People: {len(family['people']):,}. Families: {family['families']:,}."
        f" Parent links: {len(parents):,}. Couples: {len(couples):,}.",
        f"Starting person: {shown_name(family['people'][start])}.",
        "",
        *_living_lines(family, today, told=told),
        "",
        left,
        "",
        f"Impossible facts: {len(impossible) or 'none found'}.",
        *_bullets(impossible, limit),
        *(["", f"Please check: {_many(len(checks), 'thing')}.", *_bullets(checks, limit)] if checks else []),
        "",
        "Good questions to start with:" if limit else "Open questions, nearest to the starting person first:",
        *(f"  {number}. {text}" for number, text in enumerate(questions[:3] if limit else questions, start=1)),
    ]


def left_out_lines(family: dict, file_name: str) -> list[str]:
    """Write the full list of what was not brought over, grouped by reason."""
    unit = family["unit"]
    lines = [
        f"What was not brought over from {file_name}",
        "",
        f"The {unit} numbers are those of your own file, which is kept beside this list and was not changed.",
    ]
    if not family["left_out"]:
        lines.extend(["", "Nothing. Everything in the file is in the project."])
    for kind, heading in LEFT_OUT_HEADINGS.items():
        entries = [entry for entry in family["left_out"] if entry["kind"] == kind]
        if not entries:
            continue
        numbers = [number for entry in entries for number in entry["lines"]]
        lines.extend(["", f"{heading}. {_many(len(set(numbers)), unit).capitalize()}:"])
        if kind in COUNTED_ONLY:
            lines.append(f"  {unit}{'s' if len(numbers) > 1 else ''} {_ranges(numbers)}")
            continue
        for entry in entries:
            owner = f" ({entry['owner']})" if entry["owner"] else ""
            text = " ".join(entry["text"].split())
            several = "s" if len(entry["lines"]) > 1 else ""
            lines.append(f"  {unit}{several} {_ranges(entry['lines'])}: {text}{owner}")
    return lines
