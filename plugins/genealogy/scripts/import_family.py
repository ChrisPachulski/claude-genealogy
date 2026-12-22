#!/usr/bin/env python3
"""Turn a family tree file (GEDCOM) or a CSV table into a new genealogy project.

The project must not exist yet. The original file is copied in unchanged. Nothing is sent anywhere.
"""

from __future__ import annotations

###############
# Imports and constants
###############

import argparse
import csv
import io
import json
import re
import shlex
import sys
import zipfile
from datetime import date
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit(
        "Nothing was created. This needs Python 3.11 or newer, and this computer used"
        f" {sys.version_info.major}.{sys.version_info.minor}. Get the current one from https://www.python.org/downloads/"
    )

from family_gedcom import gedcom_family, is_gedcom
from family_private import withhold_private
from family_table import table_family
from family_tree import build_tree, day_in_words, family_title, find_start, left_out_lines, summary_lines
from init_project import initialize
from tree_validate import validate_tree

KEPT = Path("research") / "imported"
LARGEST_FILE = 500_000_000  # bytes
TREE_SUFFIXES = (".ged", ".gedcom")
EXPORT_FIRST = (
    " Open it in the program that made it and export a GEDCOM file, or save a spreadsheet as CSV."
    " Then use that file here."
)
OTHER_FILES = (
    (b"%PDF", "This is a PDF, not a tree file."),
    (b"SQLite format 3", "This is the private database of a family tree program."),
    (b"\x1f\x8b", "This is a compressed file, perhaps a Gramps backup."),
    (b"\xd0\xcf\x11\xe0", "This is an old Excel or Office file."),
    (b"\x89PNG", "This is a picture, not a tree file."),
    (b"\xff\xd8\xff", "This is a picture, not a tree file."),
)
HELP = """Start a family history project from what you already have.

  From a tree file:    python3 import_family.py my-tree.ged my-family
  From a spreadsheet:  python3 import_family.py my-family.csv my-family

The second name is the new folder. It must not exist yet.
In Claude Code you can type /genealogy:init instead and answer the questions."""

###############
# Reading the file
###############


def unpack(data: bytes) -> tuple[bytes, str | None]:
    """Return the tree file inside a ZIP and its name, or the bytes as they are."""
    if not data.startswith(b"PK\x03\x04"):
        return data, None
    with zipfile.ZipFile(io.BytesIO(data)) as packed:
        entries = [entry for entry in packed.infolist() if not entry.filename.startswith("__MACOSX/")]
        if any(entry.filename.startswith(("xl/", "Index/", "content.xml")) for entry in entries):
            raise ValueError(
                "This is a spreadsheet in its own format. In the spreadsheet program, save or export it as CSV."
                " Then use the CSV file here."
            )
        trees = [entry for entry in entries if entry.filename.lower().endswith(TREE_SUFFIXES)]
        trees = [entry for entry in trees if entry.filename == "gedcom.ged"] or trees
        if len(trees) != 1:
            names = ", ".join(entry.filename for entry in trees) or "none"
            raise ValueError(f"The ZIP file must hold one tree file ending in .ged. Found: {names}.")
        if trees[0].file_size > LARGEST_FILE:
            raise ValueError("The tree file inside the ZIP is too large to read safely.")
        return packed.read(trees[0]), Path(trees[0].filename).name


def read_family(data: bytes) -> dict:
    """Read a GEDCOM file or a CSV table, whichever the bytes turn out to be."""
    for start, message in OTHER_FILES:
        if data.startswith(start):
            raise ValueError(message + EXPORT_FIRST)
    if not data.strip():
        raise ValueError("The file is empty.")
    family = gedcom_family(data) if is_gedcom(data) else table_family(data)
    if not family["people"]:
        raise ValueError("The file holds no people.")
    return family


def project_facts(folder: str, name: str | None, today: date, *, told: bool) -> dict[str, str]:
    """Return the project's ID, name, and description."""
    words = " ".join(re.sub(r"[-_.]+", " ", folder).split())
    slug = re.sub(r"[^a-z0-9]+", "-", folder.lower()).strip("-")
    came = "Written down from memory" if told else "Brought in from a family file"
    return {
        "id": slug or "family",
        "name": name or words[:1].upper() + words[1:] or "Family",
        "description": f"{came} on {day_in_words(today)}. A claim marked hypothesis is a lead to check.",
    }


###############
# Writing the project
###############


def write_project(staged: Path, tree: dict, originals: dict[str, bytes], reports: dict[str, list[str]]) -> None:
    """Fill a new project folder with the tree, the untouched original, and the two reports."""
    kept = staged / KEPT
    kept.mkdir(parents=True)
    for name, data in originals.items():
        (kept / name).write_bytes(data)
    for name, lines in reports.items():
        (kept / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    text = json.dumps(tree, ensure_ascii=False, indent=2)
    (staged / "data" / "tree.json").write_text(text + "\n", encoding="utf-8")


def import_family(source: Path, destination: Path, *, start: str | None, name: str | None, told: bool) -> list[str]:
    """Create the project and return the lines to show the reader."""
    path = source.expanduser()
    if path.is_dir():
        raise ValueError(f"{path.name} is a folder. Name the tree file or the CSV file itself.")
    if path.stat().st_size > LARGEST_FILE:
        raise ValueError("The file is too large to read safely.")
    original = path.read_bytes()
    data, inner = unpack(original)
    today = date.today()
    family = withhold_private(read_family(data), today)
    first = find_start(family, start)
    folder = destination.expanduser().absolute()
    read_name = inner or path.name
    title = name or family_title(family["people"][first])
    tree = build_tree(
        family, project=project_facts(folder.name, title, today, told=told), start=first,
        today=today, told=told,
    )
    issues = validate_tree(tree)
    if issues:
        shown = "; ".join(f"{issue.code} at {issue.path}" for issue in issues[:3])
        raise ValueError(f"The result did not pass the project's own checks ({shown}). Please report this as a fault.")
    where = KEPT.as_posix()
    reports = {
        "import-summary.txt": [f"Brought in from {read_name} on {day_in_words(today)}.", "", *summary_lines(family, first, today, report=where, told=told, limit=None)],
        "not-brought-over.txt": left_out_lines(family, read_name),
    }
    originals = {path.name: original} | ({inner: data} if inner else {})
    clash = set(originals) & set(reports)
    if clash:
        raise ValueError(f"Please rename {clash.pop()} first. The project uses that name for its own report.")
    target = initialize(folder, lambda staged: write_project(staged, tree, originals, reports))
    return [
        f"Your project is ready: {target}",
        f"Its title is: {tree['project']['name']}",
        "",
        *summary_lines(family, first, today, report=where, told=told),
        "",
        f"The full summary is in {where}/import-summary.txt. Your original file is kept beside it, unchanged.",
        "Every person and link is marked 'hypothesis' until you find a record for it.",
        "",
        "To look at your family, copy this line into a terminal, then open the address it prints:",
        f"  cd {shlex.quote(str(target))} && python3 serve.py",
    ]


###############
# Command line
###############

PARSER = argparse.ArgumentParser(description="Turn a GEDCOM or CSV file into a new genealogy project.")
PARSER.add_argument("source", type=Path, nargs="?", help="the tree file (.ged, or the .zip it came in) or CSV table")
PARSER.add_argument("project", type=Path, nargs="?", help="the new project folder; it must not exist")
PARSER.add_argument("--start", help="the person to start from, by name or ID; the first in the file if left out")
PARSER.add_argument("--name", help="a title for the project; the starting person's family name if left out")
PARSER.add_argument("--from-memory", action="store_true", help="the CSV holds answers from a family conversation")
ARGUMENTS = PARSER.parse_args()

if ARGUMENTS.source is None:
    print(HELP)
elif ARGUMENTS.project is None:
    PARSER.error("name the new project folder too, for example: my-family")
else:
    try:
        REPORT = import_family(
            ARGUMENTS.source, ARGUMENTS.project,
            start=ARGUMENTS.start, name=ARGUMENTS.name, told=ARGUMENTS.from_memory,
        )
    except FileNotFoundError as error:
        sys.exit(f"Nothing was created. There is no file at {error.filename or error}")
    except (OSError, ValueError, csv.Error, zipfile.BadZipFile) as error:
        sys.exit(f"Nothing was created. {error}")
    print("\n".join(REPORT))
