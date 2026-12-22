#!/usr/bin/env python3
"""Read a spreadsheet saved as CSV into a plain family: people, links, and what was left out."""

from __future__ import annotations

###############
# Imports and constants
###############

import csv
import io
import re
import unicodedata

from family_text import date_span, decode_text, plain_words

HEADER_ROWS = 10         # rows: some spreadsheets have a title above the headings
CELL_LIMIT = 10_000_000  # characters
FIELDS = {
    "id": "id|ref|reference|number|person id|person number|key",
    "name": "name|full name|person|persons name|names|who",
    "first": "first name|first names|given name|given names|forename|forenames|christian name|first|given",
    "last": "last name|surname|family name|last",
    "alias": "maiden name|birth name|nickname|other name|other names|also known as|aka|alias|married name",
    "born": "born|birth|birth date|birthdate|date of birth|birthday|dob|birth year|year of birth|when born",
    "born_place": "birth place|birthplace|place of birth|born in|born at|where born",
    "died": "died|death|death date|date of death|dod|death year|year of death|when died|deceased|dead",
    "died_place": "death place|place of death|died in|died at|where died",
    "buried": "buried|burial|burial place|place of burial|grave|cemetery",
    "living": "living|alive|still alive|still living",
    "father": "father|dad|papa|fathers name|father name|father id",
    "mother": "mother|mum|mom|mam|mama|mothers name|mother name|mother id",
    "parent": "parent|parents|parents names",
    "partner": "partner|partners|partner name|partner id",
    "spouse": "spouse|spouses|husband|wife|husband or wife|spouse name|spouse id|married to",
    "married": "married|marriage|marriage date|date of marriage|wedding|wedding date",
    "notes": "notes|note|comments|comment|remarks|story|details|about",
    "how": "how known|how do you know|how you know|how we know|how do we know|how i know|source|sources|evidence",
}
FIELD_OF = {word: field for field, words in FIELDS.items() for word in words.split("|")}
OTHER_PARENT = re.compile(r"(step|adoptive|adopted|adopting|foster)\s*(father|mother|dad|mum|mom|parent)s?")
PARENT_KIND = {"step": "step-parent", "foster": "foster-parent"}
PRIVATE_HEADING = re.compile(r"\b(phone|telephone|mobile|cell|e ?mail|address|postcode|zip|ssn|social security|passport)\b")
PARENT_FIELDS = ("father", "mother", "parent")
UNKNOWN_WORDS = r"(?:don.?t know|do not know|dunno|unknown|not known|no idea|not sure|unsure|can.?t remember|tbd)"
UNKNOWN = re.compile(rf"\W*(?:i\s+)?(?:{UNKNOWN_WORDS}\b.*|\?+)", re.IGNORECASE | re.DOTALL)
UNKNOWN_ONLY = re.compile(
    rf"\W*(?:i\s+)?(?:{UNKNOWN_WORDS}(?: (?:when|where|who|yet|exactly|his name|her name|the name|the date))?\W*|\?+)",
    re.IGNORECASE,
)
UNKNOWN_INSIDE = re.compile(rf"\b{UNKNOWN_WORDS}\b", re.IGNORECASE)
NOTHING = re.compile(r"(?:none|n/?a|nil|-+|\.+)", re.IGNORECASE)
STILL_LIVING = re.compile(r"(?:no|n|not dead|(?:is |she is |he is |they are )?(?:still )?(?:living|alive))\W*", re.IGNORECASE)
YES = re.compile(r"(?:yes|y|true|x|dead|deceased|died)\b[\s,.:;-]*", re.IGNORECASE)
SEVERAL = re.compile(r"\s*(?:;|\n|\s/\s|\s&\s|\sand\s)\s*", re.IGNORECASE)
SUFFIXES = {"jr", "sr", "junior", "senior", "ii", "iii", "iv", "esq", "md", "phd"}
LABELS = {
    "born": "Born", "died": "Died", "born_place": "Birth place", "died_place": "Death place", "father": "Father",
    "mother": "Mother", "parent": "Parents", "buried": "Buried", "partner": "Partner", "spouse": "Partner",
}
QUESTION = {
    "father": "Who was the father of {name}?", "mother": "Who was the mother of {name}?",
    "parent": "Who were the parents of {name}?", "name": "What was the name of {name}?",
    "born": "When was {name} born?", "died": "Has {name} died, and if so when?",
    "born_place": "Where was {name} born?", "died_place": "Where did {name} die?",
}

###############
# Cells and headings
###############


def plain_name(name: str) -> str:
    """Return a name in the form used to compare it: one case, one order, single spaces."""
    text = unicodedata.normalize("NFC", name).replace("\N{RIGHT SINGLE QUOTATION MARK}", "'").casefold()
    return " ".join(turn_name(text).replace(".", " ").replace(",", " ").split())


def turn_name(name: str) -> str:
    """Write 'Marrow, Rose' as 'Rose Marrow'."""
    parts = [part.strip() for part in name.split(",")]
    if len(parts) == 2 and all(parts) and parts[1].strip(".").casefold() not in SUFFIXES:
        return f"{parts[1]} {parts[0]}"
    return " ".join(name.split())


def _heading(cell: str) -> str:
    """Reduce a heading to plain words, so 'Mother's name 2' reads as 'mothers name'."""
    text = re.sub("['\N{RIGHT SINGLE QUOTATION MARK}]", "", cell.casefold())
    return re.sub(r"\s*\d+$", "", " ".join(re.sub(r"[\W_]+", " ", text).split()))


def _field(cell: str) -> str:
    """Return the field a heading stands for, or an empty string."""
    heading = _heading(cell)
    other = OTHER_PARENT.fullmatch(heading)
    if other:
        return PARENT_KIND.get(other[1], "adoptive-parent")
    return FIELD_OF.get(heading, "")


def _rows(text: str) -> list[list[str]]:
    """Split a CSV text into rows, whichever mark separates its columns."""
    csv.field_size_limit(CELL_LIMIT)
    head = "\n".join(text.splitlines()[:HEADER_ROWS])
    mark = max(",;\t|", key=lambda each: max((_known(row) for row in _read(head, each)), default=0))
    return _read(text, mark)


def _read(text: str, mark: str) -> list[list[str]]:
    """Read rows with one separator and trim every cell."""
    return [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(text, newline=""), delimiter=mark)]


def _known(row: list[str]) -> int:
    """Count the headings in a row that this importer knows."""
    return sum(bool(_field(cell)) for cell in row)


def _find_headings(rows: list[list[str]]) -> int:
    """Return the position of the heading row, or fail with a plain example."""
    for index, row in enumerate(rows[:HEADER_ROWS]):
        fields = {_field(cell) for cell in row}
        if fields & {"name", "first", "last"}:
            return index
    raise ValueError(
        "No heading called 'name' was found. The first row should hold headings, for example:"
        " name, born, died, father, mother, partner, notes"
    )


###############
# One row
###############


def _joined(cells: dict[str, list[str]], field: str) -> str:
    """Return the text of a field, joining repeated columns."""
    return "; ".join(cells.get(field, []))


def _death(cells: dict[str, list[str]], notes: list[str]) -> dict | None:
    """Return the stated death, if any. 'I don't know' does not state one."""
    died, place, buried = _joined(cells, "died"), _joined(cells, "died_place"), _joined(cells, "buried")
    gone = re.match(r"(?:no|n|false)\b", _joined(cells, "living"), re.IGNORECASE) is not None
    stated = bool(died) and not _unsure(died) and not STILL_LIVING.fullmatch(died)
    if buried and not UNKNOWN.fullmatch(buried):
        notes.append(f"Buried: {buried.rstrip('.')}.")
        gone = True
    if not (stated or gone or (place and not UNKNOWN.fullmatch(place))):
        return None
    rest = YES.sub("", died, count=1) if YES.match(died) else died
    if not stated or UNKNOWN_INSIDE.search(rest) and date_span(rest) is None:
        rest = ""
    return {"date": plain_words(rest), "place": "" if UNKNOWN.fullmatch(place) else place}


def _unsure(text: str) -> bool:
    """Say whether an answer amounts to 'I don't know'."""
    return UNKNOWN.fullmatch(text) is not None and date_span(text) is None


def _birth(cells: dict[str, list[str]]) -> dict | None:
    """Return the stated birth, if any."""
    known = {
        field: "" if _unsure(text) else text
        for field, text in (("date", _joined(cells, "born")), ("place", _joined(cells, "born_place")))
    }
    return known | {"date": plain_words(known["date"])} if any(known.values()) else None


def _surname(cells: dict[str, list[str]], name: str) -> str:
    """Return the family name from its own column, or else the last word of a name of two or more words."""
    if cells.get("last"):
        return _joined(cells, "last")
    words = [word for word in name.split() if word.strip(".,").casefold() not in SUFFIXES]
    if len(words) < 2 or words[-1].upper() == words[-1].lower():
        return ""
    first = len(words) - 1
    while first > 1 and words[first - 1][0].islower():
        first -= 1
    return " ".join(words[first:])


def _read_person(cells: dict[str, list[str]], extra: list[str], row: int) -> dict | None:
    """Turn one row into plain facts and notes, or None when it names nobody and says nothing."""
    parts = " ".join(cells.get("first", []) + cells.get("last", []))
    name = turn_name(_joined(cells, "name") or parts)
    nameless = not name or bool(UNKNOWN_ONLY.fullmatch(name))
    if nameless and not set(cells) - {"id", "name"}:
        return None
    notes = [text for text in cells.get("notes", [])]
    death = _death(cells, notes)
    aliases = [text for text in dict.fromkeys(cells.get("alias", [])) if text != name and not UNKNOWN.fullmatch(text)]
    unknown = [
        field for field in QUESTION
        if cells.get(field) and all(_unsure(text) for text in cells[field]) and (field != "name" or nameless)
    ]
    notes.extend(
        f"{label}: {text.rstrip('.')}."
        for field, label in LABELS.items()
        for text in cells.get(field, [])
        if _unsure(text) and not UNKNOWN_ONLY.fullmatch(text)
    )
    married = _joined(cells, "married")
    notes.extend([f"Married: {plain_words(married).rstrip('.')}."] if married else [])
    notes.extend(extra)
    notes.extend(f"How this is known: {text.rstrip('.')}." for text in cells.get("how", []))
    if unknown:
        words = {"born": "birth date", "died": "death", "born_place": "birth place", "died_place": "death place"}
        notes.append(f"Asked and not known yet: {', '.join(words.get(field, field) for field in unknown)}.")
    return {
        "ref": _joined(cells, "id") or None, "where": f"row {row}", "line": row, "name": "" if nameless else name,
        "surname": "" if nameless else _surname(cells, name), "aliases": aliases, "birth": _birth(cells), "death": death, "baptism": "",
        "unknown": [field for field in QUESTION if field in unknown or (nameless and field == "name")], "notes": notes,
    }


###############
# Links between rows
###############


def _find(book: dict, text: str, person: int) -> tuple[list[int], str]:
    """Return every row a name or ID can mean, and how it was matched."""
    by_id = book["ids"].get(text.casefold(), [])
    if by_id:
        return by_id, "id"
    return [other for other in book["names"].get(plain_name(text), []) if other != person], "name"


def _looks_like_id(book: dict, text: str) -> bool:
    """Say whether a cell looks like the IDs this file uses, such as p12 or 12."""
    shape = re.sub(r"\d+", "0", text.casefold())
    return "0" in shape and shape in book["shapes"]


def _resolve(book: dict, text: str, person: int, role: str) -> int | None:
    """Return the person a cell names, adding someone new or reporting a doubt instead of guessing."""
    people = book["people"]
    row, name = people[person]["line"], people[person]["name"] or "a person with no name"
    found, how = _find(book, text, person)
    if len(found) > 1:
        rows = " or ".join(
            f"row {people[other]['line']}" + (f" (born {people[other]['birth']['date']})"
                                              if people[other]["birth"] and people[other]["birth"]["date"] else "")
            for other in found
        )
        book["checks"].append(
            f"Row {row}: the {role} of {name} is '{text}', which can mean {rows}. No link was made."
            " Add an id column to say which one."
        )
        book["questions"].append((person, f"Which '{text}' is the {role} of {name}: {rows}?"))
        return None
    if found:
        shared = len(book["names"].get(plain_name(text), [])) > 1
        if how == "name" and shared:
            book["checks"].append(
                f"Row {row}: the {role} of {name} has the same name, so it was read as row {people[found[0]]['line']}."
            )
        return found[0]
    if not re.search(r"[^\W\d_]", text):
        book["checks"].append(f"Row {row}: the {role} of {name} is '{text}', which is not a name. No link was made.")
        book["left_out"].append({"kind": "missing", "lines": [row], "text": f"{role} {text}", "owner": name})
        return None
    if _looks_like_id(book, text):
        book["checks"].append(f"Row {row}: the {role} of {name} is ID '{text}', and no row has that ID.")
        book["left_out"].append({"kind": "missing", "lines": [row], "text": f"{role} {text}", "owner": name})
        return None
    key = plain_name(text)
    if key not in book["added"]:
        book["added"][key] = len(people)
        people.append({
            "ref": None, "where": f"named on row {row}", "line": row, "name": turn_name(text), "aliases": [],
            "birth": None, "death": None, "baptism": "", "unknown": [], "notes": [],
        })
        if plain_name(name) == key:
            book["checks"].append(f"Row {row}: {name} has a {role} of the same name. They were kept as two people.")
    book["mentions"].setdefault(key, []).append(row)
    return book["added"][key]


def _several(text: str, book: dict) -> list[str]:
    """Split a cell that names more than one person."""
    if text.casefold() in book["ids"] or plain_name(text) in book["names"]:
        return [text]
    return [part for part in SEVERAL.split(text) if part and not NOTHING.fullmatch(part) and not UNKNOWN.fullmatch(part)]


def _link(book: dict, person: int, cells: dict[str, list[str]]) -> None:
    """Add the parent and partner links stated on one row."""
    notes = book["people"][person]["notes"]
    for field in (*PARENT_FIELDS, "step-parent", "adoptive-parent", "foster-parent"):
        for text in cells.get(field, []):
            single = field in ("father", "mother")
            named = [] if UNKNOWN.fullmatch(text) else [text] if single else _several(text, book)
            for part in named:
                parent = _resolve(book, part, person, field.replace("-", " "))
                if parent is not None:
                    book["parents"].append((parent, person, field if field.endswith("-parent") else "parent"))
                    if single:
                        book["roles"][(parent, person)] = field
                        notes.append(f"{field.capitalize()}: {book['people'][parent]['name'] or 'name not known'}.")
    married = bool(cells.get("married"))
    for field in ("partner", "spouse"):
        for text in cells.get(field, []):
            for part in _several(text, book):
                partner = _resolve(book, part, person, "partner")
                if partner is not None:
                    book["couples"].append((person, partner, "spouse" if married or field == "spouse" else "partner"))


###############
# The whole table
###############


def _split_row(row: list[str], headings: list[str]) -> tuple[dict[str, list[str]], list[str], list[str]]:
    """Return the known cells of a row by field, the other cells as notes, and the private headings used."""
    cells: dict[str, list[str]] = {}
    extra: list[str] = []
    private: list[str] = []
    for heading, cell in zip(headings, row, strict=False):
        if not cell or NOTHING.fullmatch(cell):
            continue
        field = _field(heading)
        if field == "married" and not re.search(r"\d", cell) and not UNKNOWN.fullmatch(cell) and not YES.fullmatch(cell):
            field = "spouse"
        if field:
            cells.setdefault(field, []).append(cell)
        elif PRIVATE_HEADING.search(_heading(heading)):
            private.append(heading)
        else:
            extra.append(f"{heading or 'Cell without a heading'}: {cell.rstrip('.')}.")
    extra.extend(f"Cell without a heading: {cell}." for cell in row[len(headings):] if cell)
    return cells, extra, private


def _index(people: list[dict]) -> tuple[dict[str, list[int]], dict[str, list[int]]]:
    """Return the rows for each ID and for each name."""
    ids: dict[str, list[int]] = {}
    names: dict[str, list[int]] = {}
    for index, person in enumerate(people):
        if person["ref"]:
            ids.setdefault(person["ref"].casefold(), []).append(index)
        for name in dict.fromkeys(plain_name(each) for each in [person["name"], *person["aliases"]] if each):
            names.setdefault(name, []).append(index)
    return ids, names


def _name_checks(book: dict) -> list[str]:
    """Report rows that share a name, and unlisted people named on several rows."""
    people = book["people"]
    shared = [
        f"{people[rows[0]]['name']} is on rows {', '.join(str(people[row]['line']) for row in rows)}."
        " They were kept as separate people."
        for rows in book["names"].values()
        if len(rows) > 1 and len({plain_name(people[row]["name"]) for row in rows}) == 1
    ]
    named = [
        f"{people[book['added'][key]]['name']} has no row but is named on rows"
        f" {', '.join(str(row) for row in dict.fromkeys(rows))}. This was read as one person."
        for key, rows in book["mentions"].items()
        if len(set(rows)) > 1
    ]
    return shared + named


def table_family(data: bytes) -> dict:
    """Read a CSV file into people, parent links, couples, left-out cells, and things to check."""
    text, letters = decode_text(data)
    rows = _rows(text.replace("\x00", ""))
    start = _find_headings(rows)
    headings = rows[start]
    people: list[dict] = []
    cells_of: list[dict[str, list[str]]] = []
    left_out = [
        {"kind": "above", "lines": [number], "text": ", ".join(cell for cell in row if cell), "owner": ""}
        for number, row in enumerate(rows[:start], start=1)
        if any(row)
    ]
    for number, row in enumerate(rows[start + 1:], start=start + 2):
        cells, extra, private = _split_row(row, headings)
        person = _read_person(cells, extra, number)
        owner = person["name"] if person else ""
        left_out.extend({"kind": "private", "lines": [number], "text": heading, "owner": owner} for heading in private)
        if person is None:
            told = "; ".join(extra)
            left_out.extend([{"kind": "other", "lines": [number], "text": told, "owner": ""}] if told else [])
            continue
        people.append(person)
        cells_of.append(cells)
    if not people:
        raise ValueError("The table has headings but no people under them.")
    ids, names = _index(people)
    strange = [cell for cell in headings if cell and not _field(cell) and not PRIVATE_HEADING.search(_heading(cell))]
    book = {
        "people": people, "ids": ids, "names": names, "added": {}, "mentions": {}, "parents": [], "couples": [],
        "roles": {}, "shapes": {re.sub(r"\d+", "0", key) for key in ids}, "questions": [], "left_out": left_out,
        "checks": [f"The heading '{cell}' is not one this importer knows. Its text is in the notes." for cell in strange]
        + [f"The ID {people[rows[0]]['ref']} is on more than one row, so links to it were not made."
           for rows in ids.values() if len(rows) > 1],
    }
    for person, cells in enumerate(cells_of):
        _link(book, person, cells)
        shown = people[person]["name"] or f"the person on row {people[person]['line']}"
        book["questions"].extend((person, QUESTION[field].format(name=shown)) for field in people[person]["unknown"])
    groups = {frozenset(pair[:2]) for pair in book["couples"]}
    parents_of: dict[int, set[int]] = {}
    for parent, child, _ in book["parents"]:
        parents_of.setdefault(child, set()).add(parent)
    groups |= {frozenset(group) for group in parents_of.values()}
    return {
        "people": people,
        "parents": book["parents"],
        "couples": book["couples"],
        "families": sum(not any(group < other for other in groups if len(group) == 1) for group in groups),
        "left_out": book["left_out"],
        "repairs": [],
        "checks": book["checks"] + _name_checks(book),
        "questions": book["questions"],
        "roles": book["roles"],
        "origin": {"kind": "CSV table", "maker": "", "date": "", "notes": [], "letters": letters},
        "unit": "row",
    }
