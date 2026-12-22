#!/usr/bin/env python3
"""Make the page that only invited family can open: everyone is on it, with less detail about living people."""

from __future__ import annotations

###############
# Imports and constants
###############

import base64
import calendar
import hashlib
import json
import re
import shutil
from datetime import date
from pathlib import Path

from bundle import TREE_MARKER, _inline_json, _viewer_outdated_issues
from family_text import date_span
from privacy_scan import (
    IMAGE_FORMAT_BY_SUFFIX,
    SENSITIVE_PATTERNS,
    classify_media_reference,
    inspect_image_file,
    people_by_source,
    proves_death,
    scan_tree,
)
from public_tree import ID_FIELDS
from tree_validate import Issue, validate_tree

TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "private-share"
PUBLIC_FILES = {"index.html", "netlify-identity-widget.js", "robots.txt"}
# These rules decide who may be on the open web. A page for invited family shows everyone.
OPEN_WEB_RULES = {
    "PERSON_NOT_PUBLISHABLE",
    "PERSON_PRIVACY_DEFAULT_LIVING",
    "PUBLIC_PERSON_WITHOUT_DEATH_EVIDENCE",
    "PRIVACY_LIVING_PERSON",
}
PART_CHARACTERS = 900_000        # a function may return 6 MB, and one character can take 6 bytes
LARGEST_PHOTOS = 30_000_000      # bytes
MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
DAY_OR_MONTH = re.compile(rf"\b(?:{MONTHS})[a-z]*\b|\d{{4}}-\d{{2}}|\d[./]\d", re.IGNORECASE)
BIRTH_NOTES = re.compile(r"The file writes the birth date as |Another birth given")  # lines an import writes
FOUR_DIGITS = re.compile(r"(?<!\d)\d{4}(?!\d)")
FOOTER = re.compile(r'const EMBEDDED_FOOTER = "(?:[^"\\]|\\.)*";')
FAMILY_FOOTER = (
    'const EMBEDDED_FOOTER = "Private copy for invited family. It was checked for contact details and identity'
    ' numbers, and it includes living people.";'
)
HEADER = re.compile(r"<header\b[^>]*>")
# The notice goes inside the header: the viewer sizes the tree by what the header leaves free on the screen.
NOTICE = (
    '<p style="margin:0;padding:10px 16px;border-bottom:1px solid;font:14px/1.5 system-ui,sans-serif">'
    "Private copy for invited family. It includes living people, so please do not pass it on. "
    '<a href="/?signout" style="color:inherit">Sign out</a></p>\n'
)
PHOTO_SCRIPT = """<script>
(() => {
  const photos = %s;
  const source = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, "src");
  Object.defineProperty(HTMLImageElement.prototype, "src", { ...source, set(value) {
    const path = decodeURIComponent(new URL(String(value), location.origin + "/").pathname).slice(1);
    source.set.call(this, Object.hasOwn(photos, path) ? photos[path] : value);
  } });
})();
</script>
"""

###############
# Birthdays of living people
###############


def _year_only(written: str) -> str:
    """Return a birth date without its day and month."""
    if not DAY_OR_MONTH.search(written) and FOUR_DIGITS.search(written):
        return written
    return " to ".join(dict.fromkeys(FOUR_DIGITS.findall(written)))


def _each_year(written: str) -> list[str]:
    """Return the two dates that '30 January 1899 or 1900' can mean, or any other date as it is."""
    either = re.fullmatch(r"(.*\D)(\d{4}) or (\d{4})", written)
    return [either[1] + either[2], either[1] + either[3]] if either else [written]


def _birthday_pattern(written: str) -> str | None:
    """Return a pattern for one birthday in the ways people write it, or None when no exact day is known."""
    span = date_span(written)
    if span is None or span[0] != span[1]:
        return None
    year, month, day = span[0]
    name = calendar.month_name[month]
    word = rf"{name}|{name[:3]}|{name[:4]}"
    short = f"{year % 100:02d}"
    ending = r"(?:st|nd|rd|th|er|\.)?"
    return "|".join([
        rf"{year}[-/.]?{month:02d}[-/.]?{day:02d}",
        rf"0?{day}[./ -]\s?0?{month}[./ -]\s?(?:{year}|{short})",
        rf"0?{month}[./ -]\s?0?{day}[./ -]\s?(?:{year}|{short})",
        rf"0?{day}{ending}\s+(?:of\s+|de\s+)?[^\W\d_]{{3,}}\.?,?\s+(?:de\s+)?{year}",
        rf"[^\W\d_]{{3,}}\.?\s+0?{day}{ending},?\s+{year}",
        rf"0?{day}{ending}\s+(?:of\s+)?(?:{word})\b(?!\.?,?\s+\d{{4}})",
        rf"(?:{word})\.?\s+0?{day}{ending}(?!\d|,?\s+\d{{4}})",
    ])


def _replace_texts(value: object, pattern: re.Pattern[str]) -> object:
    """Shorten every birthday inside the texts of a value, leaving IDs and photo paths alone."""
    if isinstance(value, str):
        return pattern.sub(lambda found: (FOUR_DIGITS.search(found[0]) or [""])[0] or "[day left out]", value)
    if isinstance(value, list):
        return [_replace_texts(item, pattern) for item in value]
    if isinstance(value, dict):
        return {
            key: item if key in ID_FIELDS | {"path"} else _replace_texts(item, pattern) for key, item in value.items()
        }
    return value


def _without_birth_notes(person: dict) -> dict:
    """Drop the note lines in which an import kept another wording of a birth date with its day or month."""
    kept = [
        line for line in person.get("notes", "").split("\n")
        if not (BIRTH_NOTES.match(line) and (DAY_OR_MONTH.search(line) or line.startswith("The file")))
    ]
    return person | {"notes": "\n".join(kept)} if "notes" in person else person


def _hide_birthdays(data: dict) -> tuple[dict, re.Pattern[str] | None]:
    """Return a tree in which living people have only a birth year, and a stricter pattern to check it with."""
    supports = people_by_source(data)
    living = {person["id"] for person in data["people"] if not proves_death(person, supports)}
    written = [person["birth"]["date"] for person in data["people"] if person["id"] in living and "date" in person.get("birth", {})]
    days = [day for each in written for day in _each_year(each)]
    known = [pattern for pattern in dict.fromkeys(map(_birthday_pattern, days)) if pattern]
    people = []
    for person in data["people"]:
        birth = person.get("birth", {})
        person = _without_birth_notes(person) if person["id"] in living else person
        if person["id"] in living and "date" in birth:
            year = _year_only(birth["date"])
            rest = {key: value for key, value in birth.items() if key != "date"}
            person = person | {"birth": ({"date": year} if year else {}) | rest}
        people.append(person)
    if not known:
        return data | {"people": people}, None
    pattern = re.compile(rf"(?<![\w-])(?:{'|'.join(known)})(?![\w-])", re.IGNORECASE)
    return _replace_texts(data | {"people": people}, pattern), re.compile(rf"(?<!\d)(?:{'|'.join(known)})(?!\d)", re.IGNORECASE)


###############
# Photos
###############


def _photos(data: dict, root: Path) -> tuple[dict[str, str], list[Issue]]:
    """Return every photo of the tree as embedded data, refusing files with hidden details such as a location."""
    found: dict[str, str] = {}
    issues: list[Issue] = []
    size = 0
    for owner, photos in data["photos"].items():
        for index, photo in enumerate(photos):
            place = f"/photos/{owner}/{index}/path"
            reference = classify_media_reference(photo["path"], place)
            if reference.issue is not None or reference.relative is None:
                issues.append(reference.issue or Issue("MEDIA_PATH_INVALID", place, "Media path is invalid."))
                continue
            path = root.joinpath(*reference.relative.parts)
            if path.is_symlink() or not path.is_file() or (root / "img").resolve() not in path.resolve().parents:
                issues.append(Issue("MEDIA_NOT_FOUND", place, "The photo is missing from the project's img/ folder."))
                continue
            kind, hidden, fault = inspect_image_file(path)
            if fault or kind != IMAGE_FORMAT_BY_SUFFIX.get(path.suffix.casefold()):
                issues.append(Issue("MEDIA_CONTENT_MISMATCH", place, fault or "The photo is not the type its name says."))
            elif hidden:
                issues.append(Issue(
                    "MEDIA_METADATA_PRESENT", place,
                    "The photo file holds hidden details, which can include where it was taken. Save a clean copy.",
                ))
            else:
                data_bytes = path.read_bytes()
                size += len(data_bytes)
                found[reference.relative.as_posix()] = f"data:image/{kind};base64,{base64.b64encode(data_bytes).decode()}"
    if size > LARGEST_PHOTOS:
        issues.append(Issue("PHOTOS_TOO_LARGE", "/photos", f"The photos are {size // 1_000_000} MB together. The most is"
                            f" {LARGEST_PHOTOS // 1_000_000} MB. Use smaller copies."))
    return found, issues


###############
# The page
###############


def family_copy(data: dict, *, full_dates: bool, today: date | None = None) -> tuple[dict, list[Issue]]:
    """Return the tree that invited family may see, and whatever still blocks it."""
    day = today or date.today()
    faults = validate_tree(data)
    if faults:
        return data, faults
    copy, pattern = (data, None) if full_dates else _hide_birthdays(data)
    issues = [issue for issue in scan_tree(copy, today=day.year) if issue.code not in OPEN_WEB_RULES]
    if pattern is not None and pattern.search(json.dumps(copy, ensure_ascii=False)):
        issues.append(Issue(
            "LIVING_BIRTHDAY_SHOWN", "/",
            "A living person's full birth date is still in an ID or a file name. Rename it, or choose full dates.",
        ))
    return copy, issues + validate_tree(copy)


def family_page(root: Path, *, full_dates: bool, today: date | None = None) -> tuple[str, dict, list[Issue]]:
    """Return the page, the tree on it, and whatever blocks it. Nothing is written to disk."""
    data = json.loads((root / "data" / "tree.json").read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return "", {}, [Issue("ROOT_TYPE_INVALID", "/", "Tree root must be an object.")]
    copy, issues = family_copy(data, full_dates=full_dates, today=today)
    if issues:
        return "", copy, issues
    viewer = (root / "static" / "index.html").read_text(encoding="utf-8")
    photos, issues = _photos(copy, root)
    issues += _viewer_outdated_issues(copy, viewer)
    issues += [Issue(code, "/static/index.html", message) for code, rule, message in SENSITIVE_PATTERNS if rule.search(viewer)]
    if viewer.count(TREE_MARKER) != 1 or not HEADER.search(viewer):
        issues.append(Issue("TEMPLATE_MARKER_INVALID", "/static/index.html", "The viewer must hold one tree marker and a header."))
    if issues:
        return "", copy, issues
    script = f'<script id="genealogy-tree-data" type="application/json">{_inline_json(copy)}</script>'
    page = HEADER.sub(lambda header: f"{header[0]}\n{NOTICE}", FOOTER.sub(lambda _: FAMILY_FOOTER, viewer), count=1)
    pictures = PHOTO_SCRIPT % _inline_json(photos) if photos else ""
    return page.replace(TREE_MARKER, f"{script}\n{pictures}"), copy, []


def living_people(tree: dict) -> list[str]:
    """Return the names of everyone on the page who counts as living: all whose death is not proved."""
    supports = people_by_source(tree)
    return [person["name"] for person in tree["people"] if not proves_death(person, supports)]


def write_parts(page: str, stage: Path) -> int:
    """Write the page into the function's own folder, in parts small enough to send, and return their number."""
    parts = [page[start:start + PART_CHARACTERS] for start in range(0, len(page), PART_CHARACTERS)]
    pages = stage / "functions" / "tree" / "pages"
    pages.mkdir(parents=True)
    for index, part in enumerate(parts):
        (pages / f"part-{index}.mjs").write_text(f"export default {json.dumps(part)};\n", encoding="utf-8")
    names = [f"part{index}" for index in range(len(parts))]
    lines = [f'import {name} from "./part-{index}.mjs";' for index, name in enumerate(names)]
    (pages / "index.mjs").write_text("\n".join([*lines, f"export default [{', '.join(names)}];", ""]), encoding="utf-8")
    expected = {"parts": len(parts), "sha256": hashlib.sha256(page.encode("utf-8")).hexdigest()}
    (stage / "test" / "expected.json").write_text(json.dumps(expected), encoding="utf-8")
    return len(parts)


def fill_stage(stage: Path, page: str) -> int:
    """Copy the sign-in site into an empty folder and put the page inside its function."""
    for name in ("public", "functions", "test"):
        shutil.copytree(TEMPLATE / name, stage / name, ignore=shutil.ignore_patterns(".DS_Store"))
    shutil.copyfile(TEMPLATE / "netlify.toml", stage / "netlify.toml")
    return write_parts(page, stage)


def check_stage(stage: Path) -> None:
    """Refuse a copy whose open part is anything but the untouched sign-in card."""
    public = {path.relative_to(stage / "public").as_posix() for path in (stage / "public").rglob("*")}
    changed = [
        name for name in ("netlify.toml", "functions/tree/tree.mjs", *(f"public/{name}" for name in PUBLIC_FILES))
        if (stage / name).read_bytes() != (TEMPLATE / name).read_bytes()
    ]
    if public != PUBLIC_FILES or changed:
        raise ValueError("The temporary copy is not what it should be, so nothing was deployed.")
