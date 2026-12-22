#!/usr/bin/env python3
"""Read a GEDCOM 5.5.1 or 7.0 family tree file into a plain family: people, links, and what was left out."""

from __future__ import annotations

###############
# Imports and constants
###############

import re
from itertools import combinations

from family_text import UNREADABLE, decode_text, is_simplified, one_calendar, plain_calendar, plain_words, tidy_date

LINE_END = re.compile(r"\r\n|\r|\n")
LINE = re.compile(r"[ \t]*(\d{1,3})[ \t]+(?:@([^@\s][^@]*)@[ \t]+)?([A-Z][A-Z0-9_]*|_[A-Za-z0-9_]+)(?:[ \t](.*))?")
POINTER = re.compile(r"@([^@#\s][^@]*)@")
HEADER_START = re.compile(r"\s*0[ \t]+HEAD\b")
HEADER_CHARACTERS = re.compile(rb"\n?\s*1[ \t]+CHAR[ \t]+([^\r\n]+)")
HEADER_VERSION = re.compile(r"\bGEDC\b.*?\bVERS[ \t]+(\d[\d.]*)", re.DOTALL)
HEADER_BYTES = 20_000
DEEPEST_JUMP = 1  # levels: a bigger step is ordinary text that starts with a number, unless the tag is well known
WELL_KNOWN = {"DATE", "PLAC", "NOTE", "SOUR", "PAGE", "TYPE", "TEXT", "DATA", "QUAY", "ADDR", "TITL", "FILE", "FORM"}
WINDOWS_LABELS = {"ANSI", "WINDOWS", "WINDOWS-1252", "CP1252", "IBM WINDOWS", "LATIN1", "ISO-8859-1"}

FACT_WORDS = {
    "CHR": "Christened", "CHRA": "Christened as an adult", "BAPM": "Baptised", "BLES": "Blessed",
    "BARM": "Bar mitzvah", "BASM": "Bat mitzvah", "CONF": "Confirmed", "FCOM": "First communion",
    "ORDN": "Ordained", "NATU": "Naturalised", "EMIG": "Emigrated", "IMMI": "Immigrated", "CENS": "Census",
    "PROB": "Probate", "WILL": "Will", "GRAD": "Graduated", "RETI": "Retired", "EVEN": "Event",
    "CAST": "Caste", "DSCR": "Description", "EDUC": "Education", "NATI": "Nationality or people",
    "NCHI": "Number of children", "NMR": "Number of marriages", "OCCU": "Occupation", "PROP": "Property",
    "RELI": "Religion", "RESI": "Lived", "TITL": "Title", "FACT": "Fact", "_MILT": "Military service",
    "_MILTSVC": "Military service", "_MILI": "Military service", "_EMPLOY": "Employment",
    "_FUN": "Funeral", "_INTE": "Interred", "_DCAUSE": "Cause of death", "_ORIG": "Origin",
    "_EXCM": "Excommunicated", "_ELEC": "Elected", "_DEST": "Destination", "_NAMS": "Named after",
}
COUPLE_WORDS = {
    "MARR": "Married", "DIV": "Divorced", "ANUL": "Marriage annulled", "ENGA": "Engaged",
    "MARB": "Marriage banns", "MARC": "Marriage contract", "MARL": "Marriage licence",
    "MARS": "Marriage settlement", "DIVF": "Filed for divorce", "SEPA": "Separated", "_SEPR": "Separated",
    "CENS": "Census", "RESI": "Lived", "NCHI": "Number of children", "EVEN": "Event", "FACT": "Fact",
}
DENIED_WORDS = {"DEAT": "death", "BIRT": "birth", "MARR": "marriage", "DIV": "divorce", "BURI": "burial", "NATU": "naturalisation"}
MARRIAGE_TAGS = {"MARR", "DIV", "ANUL", "DIVF"}
BURIAL_WORDS = {"BURI": "Buried", "CREM": "Cremated"}
NAME_KINDS = {
    "aka": "also known as", "immigrant": "name used after immigrating", "maiden": "maiden name",
    "married": "married name", "birth": "birth name", "professional": "professional name",
}
NAME_FORMS = {"FONE": "spelled by sound", "ROMN": "in Latin letters", "TRAN": "another spelling"}
CUSTOM_NAMES = {
    "_MARNM": "married name", "_AKA": "also known as", "_AKAN": "also known as", "_RNAME": "religious name",
    "_FORMERNAME": "former name", "_NICK": "nickname",
}
PARENT_TYPES = {
    "": "parent", "birth": "parent", "natural": "parent", "biological": "parent",
    "adopted": "adoptive-parent", "adoptive": "adoptive-parent", "foster": "foster-parent",
    "guardian": "foster-parent", "step": "step-parent", "stepchild": "step-parent",
}
NEVER_HAPPENED = {"N", "NO"}
STILL_LIVING = re.compile(r"\(?\s*(?:still\s+)?(?:living|alive)\s*\)?", re.IGNORECASE)
PRIVATE_TAGS = {"PHON", "EMAIL", "FAX", "WWW", "ADDR", "SSN", "IDNO", "SUBM", "_EMAIL", "_PHONE", "_ADDR", "_MDCL"}
PROGRAM_TAGS = {
    "HEAD", "TRLR", "CHAN", "CREA", "RIN", "REFN", "UID", "_UID", "EXID", "AFN", "RFN", "SUBN", "_APID", "LANG",
    "FORM", "TIME", "RESN", "MIME", "ANCI", "DESI", "SCHMA", "TAG", "SDATE", "_OID", "_TREE", "_ENV", "_CREA",
}

###############
# Lines to records
###############


def _continue(lines: list[dict], owner: dict | None, glue: str, text: str, number: int) -> None:
    """Add a continued line to the value it belongs to."""
    target = owner if owner is not None else lines[-1]
    target["pieces"].append(glue + text)
    target["lines"].append(number)


def read_records(text: str, *, seven: bool) -> tuple[list[dict], list[tuple[int, str]]]:
    """Return the nested records of a GEDCOM text, and each line that had to be repaired."""
    roots: list[dict] = []
    everything: list[dict] = []
    path: list[dict] = []
    repairs: list[tuple[int, str]] = []
    for number, raw in enumerate(LINE_END.split(text), start=1):
        line = raw.replace("\x00", "")
        if not line.strip():
            continue
        match = LINE.fullmatch(line)
        level = int(match[1]) if match else 0
        jumped = match is not None and level > len(path) + DEEPEST_JUMP and match[3] not in WELL_KNOWN
        if everything and (not match or jumped):
            repairs.append((number, "without a level number and tag, read as more of the line above"))
            _continue(everything, None, "\n", line.strip(), number)
            continue
        if not match:
            raise ValueError("The file does not start like a family tree file.")
        tag, value = match[3], match[4] or ""
        pointer = POINTER.fullmatch(value.strip())
        if seven:
            value = value[1:] if value.startswith("@@") else value
        else:
            value = value.replace("@@", "@")
        if tag in ("CONC", "CONT") and everything:
            owner = path[level - 1] if 0 < level <= len(path) else None
            _continue(everything, owner, "\n" if tag == "CONT" else "", value, number)
            continue
        if level > len(path):
            repairs.append((number, "that skipped a level, read as part of the line above"))
            level = len(path)
        node = {
            "tag": tag, "ref": match[2], "to": pointer[1] if pointer else None, "pieces": [value],
            "line": number, "lines": [number], "kids": [],
        }
        del path[level:]
        (path[-1]["kids"] if path else roots).append(node)
        path.append(node)
        everything.append(node)
    for node in everything:
        node["value"] = "".join(node.pop("pieces")).strip()
    return roots, repairs


def _kids(node: dict, *tags: str) -> list[dict]:
    """Return the lines directly under a line that have one of these tags."""
    return [kid for kid in node["kids"] if kid["tag"] in tags]


def _take(book: dict, node: dict) -> str:
    """Mark a line as brought over and return its text."""
    book["used"].add(node["line"])
    return node["value"]


def _take_kid(book: dict, node: dict, tag: str) -> str:
    """Mark the first line with this tag under a line as brought over and return its text."""
    found = _kids(node, tag)
    return _take(book, found[0]) if found else ""


###############
# Pieces of a fact
###############


def _place_text(book: dict, node: dict) -> str:
    """Return the place under an event, without the empty parts some programs write."""
    return ", ".join(part.strip() for part in _take_kid(book, node, "PLAC").split(",") if part.strip())


def _date_text(book: dict, node: dict, *, tidy: bool = False) -> str:
    """Return the date under an event in plain English, with any wording kept beside it; tidy also simplifies it."""
    dates = _kids(node, "DATE")
    if not dates:
        return ""
    value, phrase = _take(book, dates[0]), _take_kid(book, dates[0], "PHRASE")
    if not phrase:
        return tidy_date(value) if tidy else plain_words(value)
    return f"{one_calendar(value) if tidy else plain_words(value)} ({phrase})" if value else phrase


def _address_text(book: dict, node: dict) -> str:
    """Return the postal address under an event as one line."""
    found = _kids(node, "ADDR")
    if not found:
        return ""
    parts = [_take(book, found[0])] + [_take(book, kid) for kid in found[0]["kids"] if kid["tag"] in {
        "ADR1", "ADR2", "ADR3", "CITY", "STAE", "POST", "CTRY"}]
    words = [part.strip() for text in parts for part in re.split(r"[\n,]", text) if part.strip()]
    return ", ".join(dict.fromkeys(words))


def _notes(book: dict, node: dict) -> list[str]:
    """Return the notes under a line, following pointers to shared notes."""
    texts: list[str] = []
    for note in _kids(node, "NOTE", "SNOTE"):
        target = book["records"].get(note["to"]) if note["to"] else note
        if target is None or target["tag"] not in ("NOTE", "SNOTE"):
            continue
        _take(book, note)
        texts.append(_take(book, target))
    return [text for text in texts if text]


def _source_record_text(book: dict, record: dict) -> str:
    """Return title, author, publisher, and holder of a source record."""
    title = _take_kid(book, record, "TITL") or _take_kid(book, record, "ABBR") or "Source without a title"
    details = [_take_kid(book, record, "AUTH"), _take_kid(book, record, "PUBL")]
    for holder in _kids(record, "REPO"):
        repository = book["records"].get(holder["to"])
        if repository is not None:
            _take(book, holder)
            _take(book, repository)
            details.append(f"held at {_take_kid(book, repository, 'NAME') or 'an unnamed archive'}")
            details.extend(f"reference {_take(book, call)}" for call in _kids(holder, "CALN"))
    _take(book, record)
    return ", ".join([title, *(detail for detail in details if detail)])


def _lead_text(book: dict, citation: dict) -> str | None:
    """Return one source reference as a lead to check, or None when its record is missing."""
    if citation["to"]:
        record = book["records"].get(citation["to"])
        if record is None or record["tag"] != "SOUR":
            return None
        if citation["to"] not in book["sources"]:
            book["sources"][citation["to"]] = _source_record_text(book, record)
        title = book["sources"][citation["to"]]
    else:
        title = citation["value"] or "Source without a title"
    _take(book, citation)
    details = [title]
    page, quality = _take_kid(book, citation, "PAGE"), _take_kid(book, citation, "QUAY")
    if page:
        details.append(page)
    for data in _kids(citation, "DATA"):
        _take(book, data)
        date = _date_text(book, data)
        details.extend([f"dated {date}"] if date else [])
        details.extend(f'text: "{_take(book, text)}"' for text in _kids(data, "TEXT"))
    details.extend(f'text: "{_take(book, text)}"' for text in _kids(citation, "TEXT"))
    details.extend(_notes(book, citation))
    if quality:
        details.append(f"the file rates it {quality} on a scale of 0 to 3")
    return ", ".join(details)


def _leads(book: dict, node: dict, about: str, leads: dict[str, list[str]]) -> None:
    """Collect the source references under a line, grouped by source."""
    for citation in _kids(node, "SOUR"):
        text = _lead_text(book, citation)
        if text is not None:
            facts = leads.setdefault(text, [])
            facts.extend([about] if about not in facts else [])


def _lead_lines(leads: dict[str, list[str]]) -> list[str]:
    """Write each collected source reference as one line."""
    return [f"Lead to check, for {', '.join(facts)}: {text}." for text, facts in leads.items()]


def _sentence(label: str, parts: list[str]) -> str:
    """Join a label and its details into one plain sentence."""
    told = ", ".join(part.rstrip(". ") for part in parts if part.strip(". "))
    return f"{label}: {told}." if told else f"{label}."


def _details(book: dict, node: dict, *, history: bool) -> list[str]:
    """Return the smaller facts under an event: type, age, cause, address, and so on."""
    age = _take_kid(book, node, "AGE")
    cause = _take_kid(book, node, "CAUS")
    parts = [
        _take_kid(book, node, "TYPE"),
        f"age {age}" if age else "",
        f"cause {cause}" if cause else "",
        _take_kid(book, node, "AGNC"),
        _take_kid(book, node, "RELI") if node["tag"] != "RELI" else "",
        _address_text(book, node) if history else "",
    ]
    for tag, who in (("HUSB", "husband"), ("WIFE", "wife")):
        for partner in _kids(node, tag):
            _take(book, partner)
            parts.append(f"{who} aged {_take_kid(book, partner, 'AGE')}")
    return [part for part in parts if part]


def _fact(book: dict, node: dict, label: str, leads: dict[str, list[str]], *, history: bool) -> str:
    """Write one event or attribute as a plain sentence."""
    value = _take(book, node)
    parts = ["" if value.upper() == "Y" else value, _date_text(book, node), _place_text(book, node)]
    text = _sentence(label, parts + _details(book, node, history=history))
    _leads(book, node, label.lower(), leads)
    return " ".join([text, *_notes(book, node)])


###############
# One person
###############


def _name_text(node: dict) -> str:
    """Return a name without the slashes that mark the family name."""
    return " ".join(node["value"].replace("/", " ").split())


def _pieces_name(node: dict) -> str:
    """Build a name from its separate parts when the name line itself is empty."""
    parts = [kid["value"] for tag in ("NPFX", "GIVN", "SPFX", "SURN", "NSFX") for kid in _kids(node, tag)[:1]]
    return " ".join(" ".join(parts).split())


def _surname(node: dict) -> str:
    """Return the family name of a person's first name line, which tree files put between slashes."""
    for entry in _kids(node, "NAME")[:1]:
        marked = re.search(r"/([^/]+)/", entry["value"])
        parts = [kid["value"] for tag in ("SPFX", "SURN") for kid in _kids(entry, tag)[:1]]
        return " ".join((marked[1] if marked else " ".join(parts)).split())
    return ""


def _read_names(book: dict, node: dict, leads: dict[str, list[str]]) -> tuple[str, list[str], list[str]]:
    """Return the main name, the other names, and notes that say what the other names are."""
    names: list[str] = []
    notes: list[str] = []
    for entry in _kids(node, "NAME"):
        full = _name_text(entry) or _pieces_name(entry)
        _take(book, entry)
        kind = _take_kid(book, entry, "TYPE").strip()
        words = NAME_KINDS.get(kind.lower(), kind)
        names.append(full)
        if full and words and not (len(names) == 1 and kind.lower() == "birth"):
            notes.append(f"{full}: {words}.")
        for tag in ("NPFX", "GIVN", "SPFX", "SURN", "NSFX", "NICK"):
            for piece in _kids(entry, tag):
                text = _take(book, piece).replace("/", " ")
                if text and not set(re.split(r"[\s,]+", text.lower())) <= set(re.split(r"[\s,]+", full.lower())):
                    label = {"NICK": "Nickname", "NPFX": "Title before the name", "NSFX": "Suffix"}.get(tag, "Name part")
                    notes.append(f"{label}: {text}.")
        for form in _kids(entry, *NAME_FORMS, *CUSTOM_NAMES):
            text = _name_text(form)
            _take(book, form)
            if text:
                names.append(text)
                notes.append(f"{text}: {(NAME_FORMS | CUSTOM_NAMES)[form['tag']]}.")
        notes.extend(_notes(book, entry))
        _leads(book, entry, "name", leads)
    for other in _kids(node, "ALIA", *CUSTOM_NAMES):
        if not other["to"]:
            names.append(_name_text(other))
            _take(book, other)
            notes.append(f"{names[-1]}: {CUSTOM_NAMES.get(other['tag'], 'also known as')}.")
    given = [name for name in dict.fromkeys(names) if name]
    return (given[0] if given else ""), given[1:], notes


def _states(node: dict) -> bool:
    """Say whether an event line states that the event happened."""
    if node["value"].upper() in NEVER_HAPPENED:
        return False
    if any(STILL_LIVING.fullmatch(text) for text in [node["value"], *(kid["value"] for kid in _kids(node, "DATE"))]):
        return False
    return bool(node["value"] or any(kid["value"].strip(" ,") or kid["kids"] for kid in node["kids"]))


def _vital(
    book: dict, node: dict, tags: tuple[str, str], leads: dict[str, list[str]], notes: list[str], *, history: bool
) -> dict | None:
    """Return the first birth or death that is stated, and put every other version in the notes."""
    tag, label = tags
    found: dict | None = None
    for event in _kids(node, tag):
        if not _states(event):
            continue
        if found is not None:
            notes.append(_fact(book, event, f"Another {label} given", leads, history=history))
            continue
        value = _take(book, event)
        found = {"date": _date_text(book, event, tidy=True), "place": _place_text(book, event)}
        written = next((kid["value"] for kid in _kids(event, "DATE") if is_simplified(kid["value"])), None)
        if written:
            found["written"] = plain_calendar(written)
            notes.append(f"The file writes the {label} date as {found['written']}.")
        more = _details(book, event, history=history) + ([value] if value.upper() not in ("", "Y") else [])
        notes.extend([_sentence(label.capitalize(), more)] if more else [])
        notes.extend(_notes(book, event))
        _leads(book, event, label, leads)
    return found


def _denied(book: dict, node: dict) -> str:
    """Write a GEDCOM 7 'this did not happen' line as a sentence."""
    what = _take(book, node).upper()
    return f"The file says this did not happen: {DENIED_WORDS.get(what, FACT_WORDS.get(what, what)).lower()}."


def _read_person(book: dict, node: dict) -> dict:
    """Turn one person record into plain facts and notes."""
    leads: dict[str, list[str]] = {}
    name, aliases, notes = _read_names(book, node, leads)
    history = any(_states(event) for event in _kids(node, "DEAT", *BURIAL_WORDS))
    birth = _vital(book, node, ("BIRT", "birth"), leads, notes, history=history)
    death = _vital(book, node, ("DEAT", "death"), leads, notes, history=history)
    baptisms = [kid["value"] for event in _kids(node, "CHR", "BAPM") for kid in _kids(event, "DATE")]
    for event in _kids(node, *BURIAL_WORDS):
        if _states(event):
            death = death or {"date": "", "place": ""}
            notes.append(_fact(book, event, BURIAL_WORDS[event["tag"]], leads, history=history))
    notes.extend(
        _fact(book, event, FACT_WORDS[event["tag"]], leads, history=history)
        for event in _kids(node, *FACT_WORDS)
        if event["value"] or event["kids"]
    )
    for event in _kids(node, "NO"):
        notes.append(_denied(book, event))
    notes.extend(_notes(book, node))
    _leads(book, node, "this person", leads)
    _take(book, node)
    return {
        "ref": node["ref"], "where": f"line {node['line']}", "line": node["line"], "name": name, "aliases": aliases,
        "surname": _surname(node),
        "birth": birth, "death": death, "baptism": baptisms[0] if baptisms else "", "unknown": [],
        "notes": notes + _lead_lines(leads),
    }


###############
# Families
###############


def _parent_type(book: dict, node: dict | None, notes: list[str]) -> str | None:
    """Return the kind of parent link a line states, or None when it states none."""
    if node is None:
        return None
    word = node["value"].strip().lower()
    phrase = _take_kid(book, node, "PHRASE")
    _take(book, node)
    if word in PARENT_TYPES:
        return PARENT_TYPES[word]
    if word != "sealing":
        notes.append(f"The file describes a parent link as: {phrase or node['value']}.")
        return "parent"
    return "sealing"


def _child_links(book: dict, people: list[dict], numbers: dict[int, int]) -> dict[str, dict[int, dict]]:
    """Return, for each family and child, what the file says about the link to each parent."""
    links: dict[str, dict[int, dict]] = {reference: {} for reference in book["families"]}
    for record in book["people"]:
        child = numbers[record["line"]]
        notes = people[child]["notes"]
        for link in _kids(record, "FAMC"):
            if link["to"] not in book["families"]:
                continue
            state = _kids(link, "STAT")
            status = state[0]["value"].lower() if state else ""
            if status == "disproven":
                notes.append("The file marks one set of parents as disproven, so that link was not brought over.")
                links[link["to"]][child] = {"skip": True}
                continue
            _take(book, link)
            if status:
                notes.append(f"The file calls one parent link {_take(book, state[0]).lower()}.")
            kind = _parent_type(book, next(iter(_kids(link, "PEDI")), None), notes)
            links[link["to"]][child] = {"HUSB": kind, "WIFE": kind}
            notes.extend(_notes(book, link))
    for family in book["families"].values():
        for link in _kids(family, "CHIL"):
            target = book["records"].get(link["to"])
            if target is None or target["line"] not in numbers:
                continue
            child = numbers[target["line"]]
            stated = links[family["ref"]].setdefault(child, {})
            if stated.get("skip"):
                continue
            _take(book, link)
            for tag, slot in (("_FREL", "HUSB"), ("_MREL", "WIFE")):
                kind = _parent_type(book, next(iter(_kids(link, tag)), None), people[child]["notes"])
                stated[slot] = kind if kind not in (None, "parent") else stated.get(slot)
    for record in book["people"]:
        child = numbers[record["line"]]
        for event in _kids(record, "ADOP"):
            leads: dict[str, list[str]] = {}
            people[child]["notes"].extend([_fact(book, event, "Adopted", leads, history=False), *_lead_lines(leads)])
            for link in _kids(event, "FAMC"):
                if link["to"] not in book["families"]:
                    continue
                _take(book, link)
                who = _take_kid(book, link, "ADOP").upper()
                known = child in links[link["to"]]
                stated = links[link["to"]].setdefault(child, {})
                for slot in ("HUSB", "WIFE"):
                    if who in (slot, "BOTH", ""):
                        stated[slot] = "adoptive-parent"
                    elif not known:
                        stated[slot] = "none"
    return links


def _read_family(
    book: dict, family: dict, people: list[dict], numbers: dict[int, int], links: dict[str, dict[int, dict]]
) -> dict:
    """Return the couples and parent links one family record states."""
    partners: dict[int, str] = {}
    for link in _kids(family, "HUSB", "WIFE"):
        target = book["records"].get(link["to"])
        if target is not None and target["line"] in numbers:
            partners.setdefault(numbers[target["line"]], link["tag"])
            _take(book, link)
    for person, slot in book["one_sided"].get(family["ref"], []):
        partners.setdefault(person, slot)
    children = links.get(family["ref"], {})
    if not partners and not children:
        return {"couples": [], "parents": [], "found": False}
    _take(book, family)
    leads: dict[str, list[str]] = {}
    history = bool(partners) and all(people[partner]["death"] for partner in partners)
    married = any(event["tag"] in MARRIAGE_TAGS and event["value"].upper() not in NEVER_HAPPENED
                  for event in family["kids"])
    facts = [
        _fact(book, event, COUPLE_WORDS[event["tag"]], leads, history=history)
        for event in _kids(family, *COUPLE_WORDS)
        if event["value"].upper() not in NEVER_HAPPENED
    ]
    for event in _kids(family, "NO"):
        facts.append(_denied(book, event))
    _leads(book, family, "this family", leads)
    facts.extend(_notes(book, family) + _lead_lines(leads))
    for person in partners or children:
        others = " and ".join(people[other]["name"] or "a person with no name" for other in partners if other != person)
        heading = f"Family with {others}" if others and person in partners else "Family"
        people[person]["notes"].extend([f"{heading}. {' '.join(facts)}"] if facts else [])
    return {
        "couples": [(a, b, "spouse" if married else "partner") for a, b in combinations(partners, 2)],
        "parents": _family_parents(people, partners, children),
        "found": True,
    }


def _family_parents(
    people: list[dict], partners: dict[int, str], children: dict[int, dict]
) -> list[tuple[int, int, str]]:
    """Return each parent, child, and kind of link in one family."""
    parents: list[tuple[int, int, str]] = []
    for child, stated in children.items():
        for partner, slot in partners.items():
            kind = stated.get(slot) or "parent"
            if kind == "sealing":
                people[child]["notes"].append(f"Sealed to {people[partner]['name']}. Not a birth link, so not drawn.")
            elif not stated.get("skip") and kind != "none":
                parents.append((partner, child, kind))
    return parents


def _one_sided(book: dict, numbers: dict[int, int]) -> dict[str, list[tuple[int, str]]]:
    """Return partners that name a family which does not name them back."""
    found: dict[str, list[tuple[int, str]]] = {}
    for record in book["people"]:
        for link in _kids(record, "FAMS"):
            family = book["families"].get(link["to"])
            if family is None:
                continue
            _take(book, link)
            named = {kid["to"] for kid in _kids(family, "HUSB", "WIFE")}
            if record["ref"] not in named:
                taken = {kid["tag"] for kid in _kids(family, "HUSB", "WIFE")}
                slot = "WIFE" if "HUSB" in taken else "HUSB"
                found.setdefault(link["to"], []).append((numbers[record["line"]], slot))
    return found


def _associates(book: dict, people: list[dict], numbers: dict[int, int]) -> None:
    """Write links to friends, witnesses, and possible duplicates into the notes."""
    for record in book["people"]:
        notes = people[numbers[record["line"]]]["notes"]
        for link in _kids(record, "ASSO", "ALIA"):
            target = book["records"].get(link["to"])
            if target is None or target["line"] not in numbers:
                continue
            _take(book, link)
            other = people[numbers[target["line"]]]["name"] or "a person with no name"
            role = _take_kid(book, link, "RELA") or _take_kid(book, link, "ROLE").lower()
            if link["tag"] == "ALIA":
                notes.append(f"The file says this may be the same person as {other}. They were kept apart.")
            else:
                notes.append(" ".join([_sentence("Connected to " + other, [role]), *_notes(book, link)]))


###############
# What was left out
###############


def _tree_lines(node: dict) -> list[int]:
    """Return every line number in a record."""
    return node["lines"] + [line for kid in node["kids"] for line in _tree_lines(kid)]


def _tree_text(node: dict) -> str:
    """Return a record as one line of text."""
    return "; ".join([" ".join([node["tag"], node["value"]]).strip(), *(_tree_text(kid) for kid in node["kids"])])


def _any_used(book: dict, node: dict) -> bool:
    """Say whether any line under a record was brought over."""
    return any(kid["line"] in book["used"] or _any_used(book, kid) for kid in node["kids"])


def _kind(book: dict, node: dict, inside: str) -> str:
    """Choose the heading a left-out line belongs under."""
    if node["to"] and node["to"] not in book["records"]:
        return "missing"
    if inside in ("private", "program"):
        return inside
    if not node["value"] and not node["to"] and not any(kid["value"] for kid in node["kids"]):
        return "program" if node["tag"] in PROGRAM_TAGS else "empty"
    if node["tag"] in PRIVATE_TAGS:
        return "private"
    if node["tag"] in PROGRAM_TAGS:
        return "program"
    return {"OBJE": "media", "SEX": "sex", "_PHOTO": "media", "_PRIM": "media"}.get(node["tag"], "other")


def _left_out(book: dict, node: dict, owner: str, inside: str = "") -> list[dict]:
    """List the lines of a record that were not brought over."""
    if node["line"] not in book["used"] and not _any_used(book, node):
        kind = _kind(book, node, inside)
        text = node["tag"] if kind == "private" else _tree_text(node)
        return [{"kind": kind, "lines": _tree_lines(node), "text": text, "owner": owner}]
    kind = _kind(book, node, inside)
    passed = kind if kind in ("private", "program") else ""
    own = [] if node["line"] in book["used"] else [
        {"kind": kind, "lines": node["lines"], "text": f"{node['tag']} {node['value']}".strip(), "owner": owner}
    ]
    return own + [entry for kid in node["kids"] for entry in _left_out(book, kid, owner, passed)]


###############
# The whole file
###############


def is_gedcom(data: bytes) -> bool:
    """Say whether bytes start like a GEDCOM file."""
    return HEADER_START.match(decode_text(data[: HEADER_BYTES * 2])[0]) is not None


def _origin(book: dict, header: dict, version: str) -> dict:
    """Describe the file itself: the program that made it, its version, and its date."""
    _take(book, header)
    program = next(iter(_kids(header, "SOUR")), None)
    maker = ""
    if program is not None:
        named = _take_kid(book, program, "NAME")
        maker = " ".join(part for part in (named or _take(book, program), _take_kid(book, program, "VERS")) if part)
    for tag in ("GEDC", "CHAR"):
        for entry in _kids(header, tag):
            _take(book, entry)
            _take_kid(book, entry, "VERS")
            _take_kid(book, entry, "FORM")
    return {
        "kind": "GEDCOM " + (version or "of an unnamed version"),
        "maker": maker,
        "date": _date_text(book, header),
        "notes": _notes(book, header),
    }


def _checks(book: dict, text: str, used: str, declared: str, roots: list[dict]) -> list[str]:
    """List what the reader should look over: odd letters, repeated IDs, a missing ending."""
    checks: list[str] = []
    guessed = used == "Windows-1252" and declared.upper() not in WINDOWS_LABELS
    if guessed or used.startswith(("cp4", "cp8")):
        said = f"says its letters are {declared}" if declared else "does not say which letters it uses"
        checks.append(f"The file {said}. They were read as {used}, so look over names with accents.")
    odd = [number for number, line in enumerate(LINE_END.split(text), start=1) if UNREADABLE in line]
    if odd:
        checks.append(f"Some letters could not be read on {len(odd)} lines, starting at line {odd[0]}.")
    checks.extend(f"Two records share the ID {ref}. Links go to the first one." for ref in book["repeated"])
    if roots[-1]["tag"] != "TRLR":
        checks.append("The file stops without its closing line (0 TRLR), so it may have been cut short.")
    return checks


def _line_starts(text: str, wanted: set[int]) -> dict[int, int]:
    """Return where each wanted line begins once every line ends in one character."""
    starts: dict[int, int] = {}
    position = 0
    for number, line in enumerate(LINE_END.split(text), start=1):
        if number in wanted:
            starts[number] = position
        position += len(line) + 1
    return starts


def gedcom_family(data: bytes) -> dict:
    """Read a GEDCOM file into people, parent links, couples, left-out lines, and things to check."""
    found = HEADER_CHARACTERS.search(data[:HEADER_BYTES])
    declared = found[1].decode("latin-1").strip() if found else ""
    text, used = decode_text(data, declared)
    version = HEADER_VERSION.search(text[:HEADER_BYTES])
    number = version[1] if version else ""
    roots, repairs = read_records(text, seven=number.startswith("7"))
    if not roots or roots[0]["tag"] != "HEAD":
        raise ValueError("The file does not start like a family tree file.")
    records: dict[str, dict] = {}
    repeated = [root["ref"] for root in roots if root["ref"] and records.setdefault(root["ref"], root) is not root]
    for root in roots:
        if root["tag"] == "FAM" and records.get(root["ref"]) is not root:
            root["ref"] = f"line {root['line']}"
    book = {
        "records": records, "repeated": repeated, "used": set(), "sources": {},
        "people": [root for root in roots if root["tag"] == "INDI"],
        "families": {root["ref"]: root for root in roots if root["tag"] == "FAM"},
    }
    people = [_read_person(book, record) for record in book["people"]]
    numbers = {record["line"]: index for index, record in enumerate(book["people"])}
    links = _child_links(book, people, numbers)
    book["one_sided"] = _one_sided(book, numbers)
    results = [_read_family(book, root, people, numbers, links) for root in roots if root["tag"] == "FAM"]
    _associates(book, people, numbers)
    origin = _origin(book, roots[0], number)
    for root in roots[-1:]:
        if root["tag"] == "TRLR":
            _take(book, root)
    names = {record["line"]: people[index]["name"] for index, record in enumerate(book["people"])}
    return {
        "people": people,
        "parents": [link for result in results for link in result["parents"]],
        "couples": [couple for result in results for couple in result["couples"]],
        "families": sum(result["found"] for result in results),
        "left_out": [entry for root in roots for entry in _left_out(book, root, names.get(root["line"], ""))],
        "repairs": repairs,
        "checks": _checks(book, text, used, declared, roots),
        "questions": [],
        "origin": origin | {"letters": used},
        "unit": "line",
        "text": "\n".join(LINE_END.split(text)),
        "starts": _line_starts(text, {person["line"] for person in people}),
    }
