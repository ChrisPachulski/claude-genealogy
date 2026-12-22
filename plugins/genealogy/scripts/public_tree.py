#!/usr/bin/env python3
"""Make a copy of a tree that holds only people whose death is proved, with everything about the others left out."""

from __future__ import annotations

###############
# Imports and constants
###############

import calendar
import re
import unicodedata
from collections import deque
from datetime import date
from pathlib import PurePosixPath

from family_text import FAMILY_TITLE, date_span
from living_text import LIFESPAN_YEARS, folded
from privacy_scan import classify_media_reference, people_by_source, proves_death
from tree_validate import Issue, validate_tree

DIRECT_LAYERS = {"original", "authoritative"}
SHORTEST_WORD = 3  # letters: initials and particles alone name nobody
WHOLE_WORD = 4     # letters: a shorter name must stand alone inside an ID, so 'ann' is not found in 'annual'
NEUTRAL_IDS = {"people": "p", "relationships": "r", "walls": "w", "sources": "s", "stories": "st", "photos": "ph"}
IMPORTED_LINKS = (
    "Family with ", "Father: ", "Mother: ", "Connected to ", "Sealed to ",
    "The file says this may be the same person as ",
)
ID_FIELDS = {"id", "from", "to", "wall_id", "start_person", "citations", "supports_people", "supports_relationships",
             "supports_photo_rights"}
FIXED_FIELDS = {"type", "status", "confidence", "privacy", "layer", "schema_version"}
DATE_FIELDS = {"date", "accessed"}
MONTHS = {name.casefold() for name in [*calendar.month_name, *calendar.month_abbr] if name}
PARTICLES = {"van", "von", "der", "den", "des", "del", "dos", "das", "della", "the", "and", "de", "di", "da", "du", "la", "le",
             "jr", "sr", "ii"}
LETTERS = re.compile(r"[^\W\d_]+")
JOINED_UP = re.compile(r"\S*[^\W_][./_@][^\W_]\S*")  # web addresses and file names, where names run into other words
AROUND = 40                                          # characters shown on each side of a word
NEUTRAL_TITLE = "Family tree"

###############
# Who may be shown
###############


def shown_people(data: dict) -> set[str]:
    """Return the IDs of people marked public whose death is proved; every entry under an ID must agree."""
    supports = people_by_source(data)
    proved = {
        person["id"] for person in data["people"] if person.get("privacy") == "public" and proves_death(person, supports)
    }
    return proved - {
        person["id"] for person in data["people"] if person.get("privacy") != "public" or not proves_death(person, supports)
    }


def why_left_out(person: dict, today: date) -> str:
    """Say in a few words why a person is left out."""
    if person.get("death") is not None:
        return "no cited record of the death yet"
    if not may_be_living(person, today):
        return f"born {LIFESPAN_YEARS} or more years ago, but no record of a death"
    return "treated as living"


def may_be_living(person: dict, today: date) -> bool:
    """Say whether a person has no stated death and was not born too long ago."""
    birth = date_span(person.get("birth", {}).get("date", ""))
    return person.get("death") is None and not (birth and birth[1][0] + LIFESPAN_YEARS <= today.year)


###############
# Names in text and IDs
###############


def _words(text: str) -> list[str]:
    """Return the words of a text without case or accents."""
    return re.findall(r"[^\W\d_]+", folded(text))


def _names(person: dict) -> list[list[str]]:
    """Return the full names of a person, and each first name with its last name, as words."""
    full = [_words(name) for name in [person["name"], *person.get("aliases", [])]]
    ends = [[name[0], name[-1]] for name in full if len(name) > 2]
    return [name for name in [*full, *ends] if name and any(len(word) >= SHORTEST_WORD for word in name)]


def _living_names(data: dict, shown: set[str], today: date) -> re.Pattern[str] | None:
    """Return a pattern for the names of people who may be living, unless a person who is shown has the same name."""
    known = {tuple(name) for person in data["people"] if person["id"] in shown for name in _names(person)}
    names = {
        tuple(name)
        for person in data["people"]
        if person["id"] not in shown and may_be_living(person, today)
        for name in _names(person)
    } - known
    if not names:
        return None
    ordered = sorted(names, key=len, reverse=True)
    return re.compile(r"(?<![^\W\d_])(?:" + "|".join(r"[\W\d_]+".join(name) for name in ordered) + r")(?![^\W\d_])")


def _private_words(data: dict, shown: set[str], *, shortest: int = SHORTEST_WORD) -> set[str]:
    """Return the words found only in the names of people left out."""
    words: dict[bool, set[str]] = {True: set(), False: set()}
    for person in data["people"]:
        for name in [person["name"], *person.get("aliases", [])]:
            words[person["id"] in shown].update(_words(name))
    return {word for word in words[False] - words[True] if len(word) >= shortest}


def _names_someone(identifier: str, private: set[str], living: re.Pattern[str] | None) -> bool:
    """Say whether an ID holds the name of someone left out."""
    parts = _words(identifier)
    joined = "".join(parts)
    if len(joined) < SHORTEST_WORD:
        return False
    return (
        any(word in parts or (len(word) >= WHOLE_WORD and word in joined) for word in private)
        or living is not None and living.search(" ".join(parts)) is not None
    )


def _new_ids(kind: str, wanted: list[str], taken: set[str], private: set[str], living: re.Pattern[str] | None) -> dict[str, str]:
    """Return a neutral ID for each ID that names someone left out, and the same ID for the rest."""
    renamed: dict[str, str] = {}
    number = 0
    for identifier in dict.fromkeys(wanted):
        if not _names_someone(identifier, private, living):
            renamed[identifier] = identifier
            continue
        number += 1
        while f"{NEUTRAL_IDS[kind]}-{number}" in taken:
            number += 1
        renamed[identifier] = f"{NEUTRAL_IDS[kind]}-{number}"
    return renamed


def _has_no_case(word: str) -> bool:
    """Say whether a word is in a script without capitals, such as Chinese, where words are not set apart."""
    return word.upper() == word.lower()


def _hidden_in(run: str, private: set[str]) -> bool:
    """Say whether a longer run of letters holds a private word."""
    return any(word in run for word in private if len(word) >= WHOLE_WORD or (len(word) > 1 and _has_no_case(word)))


def _private_spots(text: str, private: set[str], *, dated: bool) -> list[tuple[int, int]]:
    """Return where words from the names of people left out stand in a text."""
    plain, origin = "", []
    for index, mark in enumerate(text):
        letters = folded(mark)
        plain += letters
        origin += [index] * len(letters)
    joined_up = [match.span() for match in JOINED_UP.finditer(plain)]
    spots: list[tuple[int, int]] = []
    for match in LETTERS.finditer(plain):
        word, start, end = match[0], origin[match.start()], origin[match.end() - 1] + 1
        if word in PARTICLES or (dated and word in MONTHS):
            continue
        whole = word in private or (len(word) > SHORTEST_WORD and word.endswith("s") and word[:-1] in private)
        if whole and len(word) < SHORTEST_WORD and text[start].islower():
            continue
        inside = any(first <= match.start() < last for first, last in joined_up) or _has_no_case(word)
        if whole or (inside and _hidden_in(word, private)):
            spots.append((start, end))
    return spots


def named_places(data: dict, copy: dict) -> list[tuple[str, str, list[str]]]:
    """Return each place in the copy that holds a word found only in the names of people left out.

    Each entry is the path in the copy, the words around it, and the words found. A surname can also be an
    ordinary word, so this is a list for the owner to read and never a reason to stop.
    """
    private = _private_words(data, shown_people(data), shortest=2)
    found: list[tuple[str, str, list[str]]] = []
    for path, written in _texts(copy):
        key = path.rsplit("/", 1)[-1]
        if key in FIXED_FIELDS:
            continue
        text = unicodedata.normalize("NFC", " ".join(written.split()))
        shown_to = -1
        for start, end in _private_spots(text, private, dated=key in DATE_FIELDS):
            if start < shown_to:
                words = found[-1][2]
                words += [text[start:end]] if text[start:end] not in words else []
                continue
            first, shown_to = max(0, start - AROUND), min(len(text), end + AROUND)
            around = f"{'...' if first else ''}{text[first:shown_to]}{'...' if shown_to < len(text) else ''}"
            found.append((path, around, [text[start:end]]))
    return found


###############
# Names of files and of the project
###############


def _new_files(tree: dict, private: set[str], living: re.Pattern[str] | None) -> dict[str, str]:
    """Return a neutral path for each photo file whose name holds the name of someone left out."""
    paths = list(dict.fromkeys(photo["path"] for items in tree["photos"].values() for photo in items))
    taken = {path.casefold() for path in paths}
    renamed: dict[str, str] = {}
    number = 0
    for path in paths:
        named = _names_someone(str(PurePosixPath(path).with_suffix("")).removeprefix("img/"), private, living)
        if not named or classify_media_reference(path, "").issue is not None:
            continue
        number += 1
        while any(each.startswith(f"img/photo-{number}.") for each in taken):
            number += 1
        renamed[path] = f"img/photo-{number}{PurePosixPath(path).suffix}"
    return renamed


def own_files(data: dict, copy: dict, places: dict[str, str]) -> dict[str, str]:
    """Return, for each photo path in the copy, the path of the person's own file."""
    found: dict[str, str] = {}
    for owner, items in copy["photos"].items():
        for index, photo in enumerate(items):
            _, kind, own, at = places[f"/photos/{owner}/{index}"].split("/")
            found[photo["path"]] = data[kind][own][int(at)]["path"]
    return found


def _title(data: dict, shown: set[str]) -> str:
    """Return the project's title, or a neutral one for 'The Marrow family' when nobody shown is a Marrow."""
    title = data["project"]["name"]
    family = FAMILY_TITLE.fullmatch(title)
    named = family is not None and set(_words(family[1])) & _private_words(data, shown, shortest=1)
    return NEUTRAL_TITLE if named else title


###############
# Sources
###############


def _own_sources(data: dict, shown: set[str]) -> set[str]:
    """Return the sources that belong only to people who are left out."""
    return {
        source["id"]
        for source in data["sources"]
        if source.get("supports_people") and not set(source["supports_people"]) & shown
    }


def _rest_on(item: dict, gone: set[str], direct: set[str]) -> dict | None:
    """Return an item without the citations that are left out, or None when the rest cannot support it."""
    kept = [source for source in item["citations"] if source not in gone]
    if not kept or (item.get("confidence") == "primary" and not direct & set(kept)):
        return None
    return item | {"citations": kept}


def _photo_on(photo: dict, gone: set[str]) -> dict | None:
    """Return a photo without the citations that are left out, or None when it or its rights lose their source."""
    rights = photo["publication_rights"]
    shown = _rest_on(photo, gone, set())
    cleared = _rest_on(rights, gone, set()) if rights.get("citations") else rights
    return None if shown is None or cleared is None else shown | {"publication_rights": cleared}


def _direct_support(data: dict) -> dict[str, set[str]]:
    """Return, for each relationship, the original or authoritative sources that support it."""
    found: dict[str, set[str]] = {}
    for source in data["sources"]:
        if source["layer"] in DIRECT_LAYERS:
            for relationship in source.get("supports_relationships", []):
                found.setdefault(relationship, set()).add(source["id"])
    return found


def _cited(data: dict) -> set[str]:
    """Return every source that something in a tree cites."""
    claims = [*data["people"], *data["relationships"]]
    claims += [person[event] for person in data["people"] for event in ("birth", "death") if event in person]
    for items in [*data["stories"].values(), *data["photos"].values()]:
        claims += items
    claims += [photo["publication_rights"] for items in data["photos"].values() for photo in items]
    return {source for claim in claims for source in claim.get("citations", [])}


###############
# The copy
###############


def _start_person(data: dict, shown: set[str]) -> str | None:
    """Return the start person, or the nearest shown person when that one is left out."""
    start = data["project"].get("start_person")
    if start is None or start in shown:
        return start
    near: dict[str, list[str]] = {}
    for link in data["relationships"]:
        if "to" in link:
            near.setdefault(link["from"], []).append(link["to"])
            near.setdefault(link["to"], []).append(link["from"])
    seen, queue = {start}, deque([start])
    while queue:
        person = queue.popleft()
        if person in shown:
            return person
        fresh = [other for other in dict.fromkeys(near.get(person, [])) if other not in seen]
        seen.update(fresh)
        queue.extend(fresh)
    return next(person["id"] for person in data["people"] if person["id"] in shown)


def _own_notes(person: dict, left_out_names: set[str]) -> dict:
    """Drop the note lines an import wrote about a link to someone who is left out."""
    if "notes" not in person:
        return person
    lines = person["notes"].split("\n")
    kept = [
        line for line in lines
        if not any(
            line.startswith(start) and any(line[len(start):].startswith((f"{name}.", f"{name}:")) for name in left_out_names)
            for start in IMPORTED_LINKS
        )
    ]
    return person | {"notes": "\n".join(kept)} if len(kept) < len(lines) else person


def _select(data: dict, shown: set[str]) -> dict:
    """Return the tree with only the shown people and what belongs to them, under the IDs it had."""
    gone, direct = _own_sources(data, shown), _direct_support(data)
    names = [person["name"] for person in data["people"] if person["id"] in shown]
    left_out_names = {person["name"] for person in data["people"] if person["id"] not in shown} - set(names)
    links = [link for link in data["relationships"] if link["from"] in shown and link.get("to", link["from"]) in shown]
    links = [link if "unknown" in link else _rest_on(link, gone, direct.get(link["id"], set())) for link in links]
    links = [link for link in links if link is not None]
    walls_before = {link["wall_id"] for link in data["relationships"] if "wall_id" in link}
    walls_now = {link["wall_id"] for link in links if "wall_id" in link}
    owned = {
        kind: {
            owner: [item for item in (keep(each, gone) for each in items) if item is not None]
            for owner, items in data[kind].items()
            if owner in shown
        }
        for kind, keep in (("stories", lambda story, lost: _rest_on(story, lost, set())), ("photos", _photo_on))
    }
    chosen = data | owned | {
        "people": [_own_notes(person, left_out_names) for person in data["people"] if person["id"] in shown],
        "relationships": links,
        "walls": [wall for wall in data["walls"] if wall["id"] in walls_now or wall["id"] not in walls_before],
    }
    cited = _cited(chosen)
    kept = {
        "supports_people": shown,
        "supports_relationships": {link["id"] for link in links},
        "supports_photo_rights": {photo["id"] for photos in owned["photos"].values() for photo in photos},
    }
    start = _start_person(data, shown)
    return chosen | {
        "project": data["project"] | ({"start_person": start} if start else {}),
        "sources": [
            source | {field: [each for each in source[field] if each in ids] for field, ids in kept.items() if field in source}
            for source in data["sources"]
            if source["id"] in cited
        ],
    }


def _rename(tree: dict, private: set[str], living: re.Pattern[str] | None) -> dict:
    """Replace every ID and photo file name that names someone left out."""

    def ids(kind: str, items: list[dict]) -> dict[str, str]:
        found = [item["id"] for item in items]
        return _new_ids(kind, found, set(found), private, living)

    people, links = ids("people", tree["people"]), ids("relationships", tree["relationships"])
    walls, sources = ids("walls", tree["walls"]), ids("sources", tree["sources"])
    photos = ids("photos", [photo for items in tree["photos"].values() for photo in items])
    files = _new_files(tree, private, living)
    stories = ids("stories", [story for items in tree["stories"].values() for story in items])

    def cite(item: dict) -> dict:
        return item | ({"citations": [sources[each] for each in item["citations"]]} if "citations" in item else {})

    project = tree["project"]
    named = _names_someone(project["id"], private, living)
    supports = {"supports_people": people, "supports_relationships": links, "supports_photo_rights": photos}
    return tree | {
        "project": project | ({"id": "family"} if named else {})
        | ({"start_person": people[project["start_person"]]} if "start_person" in project else {}),
        "people": [
            cite(person) | {"id": people[person["id"]]}
            | {event: cite(person[event]) for event in ("birth", "death") if event in person}
            for person in tree["people"]
        ],
        "relationships": [
            cite(link) | {"id": links[link["id"]], "from": people[link["from"]]}
            | ({"to": people[link["to"]]} if "to" in link else {})
            | ({"wall_id": walls[link["wall_id"]]} if "wall_id" in link else {})
            for link in tree["relationships"]
        ],
        "walls": [wall | {"id": walls[wall["id"]]} for wall in tree["walls"]],
        "sources": [
            source | {"id": sources[source["id"]]}
            | {field: [known[each] for each in source[field]] for field, known in supports.items() if field in source}
            for source in tree["sources"]
        ],
        "stories": {
            people[owner]: [cite(story) | {"id": stories[story["id"]]} for story in items]
            for owner, items in tree["stories"].items()
        },
        "photos": {
            people[owner]: [
                cite(photo)
                | {"id": photos[photo["id"]], "path": files.get(photo["path"], photo["path"])}
                | {"publication_rights": cite(photo["publication_rights"])}
                for photo in items
            ]
            for owner, items in tree["photos"].items()
        },
    }


###############
# What still names someone living
###############


def _texts(value: object, path: str = "") -> list[tuple[str, str]]:
    """Return every text in a value with its path, except IDs."""
    if isinstance(value, str):
        return [(path, value)]
    pairs = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    return [found for key, item in pairs if key not in ID_FIELDS for found in _texts(item, f"{path}/{key}")]


def _places(data: dict, chosen: dict, copy: dict) -> dict[str, str]:
    """Return where each item of the copy stands in the person's own tree."""
    places: dict[str, str] = {}
    for kind in ("people", "relationships", "walls", "sources"):
        at = {item["id"]: index for index, item in enumerate(data[kind])}
        places |= {f"/{kind}/{new}": f"/{kind}/{at[item['id']]}" for new, item in enumerate(chosen[kind])}
    for kind in ("stories", "photos"):
        for (owner, items), renamed in zip(chosen[kind].items(), copy[kind], strict=True):
            at = {item["id"]: index for index, item in enumerate(data[kind][owner])}
            places |= {f"/{kind}/{renamed}/{new}": f"/{kind}/{owner}/{at[item['id']]}" for new, item in enumerate(items)}
    return places


def own_path(path: str, places: dict[str, str]) -> str:
    """Turn a path in the copy into the path of the same words in the person's own tree."""
    parts = path.split("/")
    for size in (4, 3):
        found = places.get("/".join(parts[:size]))
        if found:
            return "/".join([found, *parts[size:]])
    return path


def own_issues(issues: list[Issue], places: dict[str, str]) -> list[Issue]:
    """Point issues found in the copy at the person's own tree."""
    return [Issue(issue.code, own_path(issue.path, places), issue.message) for issue in issues]


###############
# Entry points
###############


def published_copy(data: dict, *, today: date | None = None) -> tuple[dict | None, list[Issue], dict[str, str]]:
    """Return a copy with only the people who may be shown, what blocks it, and where its items came from.

    The copy is None when it cannot be made at all.
    """
    day = today or date.today()
    faults = validate_tree(data)
    if faults:
        return None, faults, {}
    shown = shown_people(data)
    if not shown:
        return None, [
            Issue(
                "NOBODY_TO_SHOW",
                "/people",
                "Nobody can be shown yet. A record of a person's death is what lets them appear: cite it, and mark"
                " the person public.",
            )
        ], {}
    living = _living_names(data, shown, day)
    chosen = _select(data, shown)
    chosen["project"] = chosen["project"] | {"name": _title(data, shown)}
    copy = _rename(chosen, _private_words(data, shown), living)
    named = [
        Issue(
            "LIVING_PERSON_NAMED",
            path,
            "This names someone who is left out because they may be living. Take the name out, or cite a record"
            " of their death.",
        )
        for path, text in _texts(copy)
        if living is not None and living.search(folded(text))
    ]
    places = _places(data, chosen, copy)
    return copy, own_issues(named, places), places


def left_out_report(data: dict, copy: dict | None, *, today: date | None = None) -> list[str]:
    """List, for the owner's screen only, who and what a published copy leaves out."""
    day = today or date.today()
    shown = shown_people(data)
    out = [person for person in data["people"] if person["id"] not in shown]
    lines = [f"Shown on the page: {len(shown):,}. Left out: {len(out):,}."]
    lines += [f"  - {person['name']} ({person['id']}): {why_left_out(person, day)}" for person in out]
    if copy is not None:
        for kind, word in (("relationships", "links"), ("walls", "open questions"), ("sources", "sources")):
            fewer = len(data[kind]) - len(copy[kind])
            lines += [f"Also left out: {fewer:,} {word}."] if fewer else []
        for kind in ("stories", "photos"):
            fewer = sum(map(len, data[kind].values())) - sum(map(len, copy[kind].values()))
            lines += [f"Also left out: {fewer:,} {kind}."] if fewer else []
        if copy["project"]["name"] != data["project"]["name"]:
            lines.append(f"The title on the page is \"{copy['project']['name']}\", because your own title names someone left out.")
        found = len(named_places(data, copy))
        lines.append(
            f"Words from the names of people left out are still on the page in {found:,} {'place' if found == 1 else 'places'}."
            f" {'Read each one' if found else 'Read the other names it shows'} before you share the page: run"
            " privacy_scan.py on data/tree.json with --names --leave-out-living."
        )
    return [*lines, "This list is for you. It is not on the page, and data/tree.json was not changed."]
