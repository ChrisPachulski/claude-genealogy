#!/usr/bin/env python3
"""Take contact details, identity numbers, and passwords out of an imported family before it becomes a tree."""

from __future__ import annotations

###############
# Imports and constants
###############

import functools
import re
from datetime import date

from living_text import (
    AT_HOME_RE,
    DIGIT_RUN_RE,
    FLAT_RE,
    HOUSE_LINE_RE,
    PLOT_NUMBER_RE,
    PO_BOX_RE,
    POSTCODES,
    SPOKEN_DIGITS_RE,
    STREET_CODES,
    contact_details,
    has_email,
    has_id_number,
    has_phone,
    normalize,
    sentences,
    unaccent,
)
from privacy_scan import text_issues

LEFT_OUT = "[private detail left out]"
KINDS = {
    "PRIVACY_PHONE": "phone number",
    "PRIVACY_EMAIL": "email address or online name",
    "PRIVACY_STREET_ADDRESS": "home address",
    "PRIVACY_ID_NUMBER": "identity number",
    "PRIVACY_FINANCIAL": "bank or card number",
    "PRIVACY_CREDENTIAL": "password or key",
}
SHOWN_KINDS = {"other", "media", "above"}  # left-out lines whose own words are printed
PLAIN_DATE = re.compile(r"(?:[A-Za-z]{2,10} )?\d{4}(?:-\d{2}){0,2}")
LONG_RUN = re.compile(r"(?:\d\W?){9,}|\baccount|\biban|\bcard|\brouting", re.IGNORECASE)
MAYBE_SECRET = re.compile(
    r"password|passwd|key|token|bearer|cookie|[?&](?:auth|sig)|://|-----BEGIN|gh[pousr]_|github_pat_|AKIA|ASIA|eyJ", re.IGNORECASE
)
MAIL_LIKE = re.compile(r"\S*@\S*")
SENTENCE = re.compile(r"[^.!?\n]+(?:[.!?](?!\s)[^.!?\n]*)*[.!?]*\s*|\s+|[.!?]+")
ADDRESS_RULES = (*POSTCODES, *STREET_CODES, PO_BOX_RE, PLOT_NUMBER_RE, HOUSE_LINE_RE, FLAT_RE)
MOST_TRIES = 25  # details in one text before whole sentences are taken out instead

###############
# One text
###############


def _may_hold_address(plain: str) -> bool:
    """Say whether any address rule matches, before asking whether the address is history."""
    joined = re.sub(r"\s*\n\s*", ", ", plain)
    return any(
        AT_HOME_RE.search(unaccent(sentence)) or any(rule.search(sentence) for rule in ADDRESS_RULES)
        for sentence in sentences(joined)
    )


@functools.lru_cache(maxsize=100_000)
def _may_be_private(text: str, today: date) -> bool:
    """Say quickly whether the publication scan could find a private detail in a text."""
    if PLAIN_DATE.fullmatch(text):
        return False
    plain = normalize(text)
    if has_email(plain) or SPOKEN_DIGITS_RE.search(plain) or MAYBE_SECRET.search(text):
        return True
    return any(mark.isdigit() for mark in plain) and (
        LONG_RUN.search(plain) is not None or has_phone(plain) or _may_hold_address(plain)
        or has_id_number(plain, today.year)
    )


def private_kinds(text: str, today: date) -> set[str]:
    """Return the kinds of private detail the publication scan sees in a text."""
    if not _may_be_private(text, today):
        return set()
    return {issue.code for issue in text_issues({"notes": text}, today=today.year)} & KINDS.keys()


def _without(text: str, details: list[str]) -> str:
    """Replace each detail with a plain marker."""
    for detail in details:
        text = text.replace(detail, LEFT_OUT)
    return text


def _details(text: str, today: date) -> list[str]:
    """Return the shortest set of details that makes a text clean, or nothing when taking details out is not enough."""
    likely = [
        *MAIL_LIKE.findall(text),
        *(match.group().strip(" (") for match in DIGIT_RUN_RE.finditer(text)),
        *(item for item, _ in contact_details(text, today=today.year)),
    ]
    found = sorted({item for item in likely if item and item in text}, key=len, reverse=True)
    if len(found) > MOST_TRIES or private_kinds(_without(text, found), today):
        return []
    for item in list(found):
        fewer = [other for other in found if other != item]
        if not private_kinds(_without(text, fewer), today):
            found = fewer
    return found


def take_out(text: str, today: date) -> tuple[str, list[str]]:
    """Return a text without its private details, and the words that were taken out."""
    if not private_kinds(text, today):
        return text, []
    details = _details(text, today)
    if details:
        return _without(text, details), details
    parts = SENTENCE.findall(text)
    private = [part.strip() for part in parts if private_kinds(part, today)]
    cleaned = "".join(f"{LEFT_OUT} " if private_kinds(part, today) else part for part in parts).strip()
    return (cleaned, private) if private and not private_kinds(cleaned, today) else (LEFT_OUT, [text])


###############
# The whole family
###############


def _line_of(family: dict, person: dict, taken: str) -> int:
    """Return the line or row of the file that holds a detail."""
    text, start = family.get("text", ""), family.get("starts", {}).get(person["line"], 0)
    wanted = taken.split("\n")[0][:40]
    found = text.find(wanted, start)
    found = text.find(wanted) if found < 0 else found
    return person["line"] if found < 0 else text.count("\n", 0, found) + 1


def _clean_person(family: dict, person: dict, today: date) -> tuple[dict, list[dict]]:
    """Return one person without private details, and an entry for each place one was found."""
    entries: list[dict] = []

    def clean(text: str, where: str, *, name: bool = False) -> str:
        if name and "@" not in text and not any(mark.isdigit() for mark in text):
            return text
        cleaned, taken = take_out(text, today)
        kinds = private_kinds(text, today) if taken else set()
        if not taken or (name and "@" not in text and kinds == {"PRIVACY_EMAIL"}):
            return text
        told = " and ".join(words for kind, words in KINDS.items() if kind in kinds)
        entries.extend(
            {"kind": "private", "lines": [_line_of(family, person, item)], "text": f"{told}, in {where}"} for item in taken
        )
        return " ".join(cleaned.replace(LEFT_OUT, " ").split()) if name else cleaned

    title = clean(person["name"], "the name", name=True)
    events = {
        event: person[event] and {part: clean(text, f"the {event}") for part, text in person[event].items()}
        for event in ("birth", "death")
    }
    cleaned = person | events | {
        "name": title,
        "aliases": [alias for alias in (clean(each, "another name", name=True) for each in person["aliases"]) if alias],
        "notes": [clean(note, "the notes") for note in person["notes"]],
    }
    unique = {(entry["lines"][0], entry["text"]): entry | {"owner": title} for entry in entries}
    return cleaned, list(unique.values())


def withhold_private(family: dict, today: date) -> dict:
    """Return a family whose every text would pass the contact detail rules of the publication scan."""
    results = [_clean_person(family, person, today) for person in family["people"]]
    entries = [entry for _, found in results for entry in found]
    told = [
        entry | {"text": take_out(entry["text"], today)[0]}
        if entry["kind"] in SHOWN_KINDS or (entry["kind"] == "missing" and family["unit"] == "row")
        else entry
        for entry in family["left_out"]
    ]
    origin = family["origin"]
    return family | {
        "people": [person for person, _ in results],
        "left_out": sorted([*told, *entries], key=lambda entry: entry["lines"][0]),
        "checks": [take_out(text, today)[0] for text in family["checks"]],
        "questions": [(person, take_out(text, today)[0]) for person, text in family["questions"]],
        "origin": origin | {
            "notes": [take_out(text, today)[0] for text in origin["notes"]],
            "maker": "" if private_kinds(f"made by {origin['maker']}, dated", today) else origin["maker"],
        },
    }
