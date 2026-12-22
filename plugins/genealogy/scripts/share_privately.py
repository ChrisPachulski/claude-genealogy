#!/usr/bin/env python3
"""Share a family page that only invited people can open, through a Netlify site the owner controls.

The page with living people is never written into the project. It is put together in a temporary folder for one
deploy, inside a server function that checks who is signed in, and deleted afterwards.
"""

from __future__ import annotations

###############
# Imports and constants
###############

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from functools import partial
from pathlib import Path
from wsgiref.simple_server import make_server

if sys.version_info < (3, 11):
    sys.exit("This needs Python 3.11 or newer. Get the current one from https://www.python.org/downloads/")

from share_tree import TEMPLATE, check_stage, family_page, fill_stage, living_people

FOLDER = "private-share"
MARK = "claude-genealogy private share"
SITE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{2,62}")
SHOWN = 30  # names of living people printed before the rest are counted
HELP = """Share your family page with people you invite, and nobody else.

  Set it up or check it:  python3 share_privately.py my-family
  Look at it yourself:    python3 share_privately.py my-family --look
  Put it online:          python3 share_privately.py my-family --deploy live

Nothing goes online until you use --deploy. In Claude Code, type /genealogy:publish instead."""

###############
# Settings in the project
###############


def read_settings(folder: Path) -> dict:
    """Return the saved settings, refusing a folder that this script did not make."""
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise ValueError(f"{folder.name} is not an ordinary folder. Move it away first.")
    if not folder.exists():
        return {"made_by": MARK, "site": "", "full_dates": False}
    try:
        settings = json.loads((folder / "settings.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        settings = None
    if not isinstance(settings, dict) or settings.get("made_by") != MARK:
        raise ValueError(f"There is already a folder called {folder.name} that this command did not make. Nothing was changed.")
    return {"made_by": MARK, "site": str(settings.get("site", "")), "full_dates": settings.get("full_dates") is True}


def save_settings(folder: Path, settings: dict) -> None:
    """Write the folder: settings, the steps, and a rule that keeps it all out of Git. No family data goes in it."""
    folder.mkdir(exist_ok=True)
    (folder / ".gitignore").write_text("*\n", encoding="utf-8")
    (folder / "settings.json").write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    shutil.copyfile(TEMPLATE / "STEPS.md", folder / "STEPS.md")


###############
# The temporary copy
###############


def tool(name: str, advice: str) -> str:
    """Return the path of a program, or say how to get it."""
    found = shutil.which(name)
    if found is None:
        raise ValueError(f"This step needs {name}, which is not on this computer. {advice}")
    return found


def deploy(page: str, site: str, *, live: bool) -> None:
    """Test the temporary copy, hand it to the Netlify program, and delete it."""
    node = tool("node", "Get Node.js from https://nodejs.org/ and try again.")
    netlify = tool("netlify", "After installing Node.js, run: npm install -g netlify-cli")
    stage = Path(tempfile.mkdtemp(prefix="family-page-"))
    try:
        fill_stage(stage, page)
        check_stage(stage)
        tests = subprocess.run(
            [node, "--test", "test/tree.test.mjs"], cwd=stage, capture_output=True, text=True, encoding="utf-8", check=False
        )
        if tests.returncode:
            raise ValueError(f"The sign-in check failed its own tests, so nothing was deployed.\n{tests.stdout[-2000:]}")
        print("The sign-in check passed its tests. Handing over to Netlify.", flush=True)
        command = [netlify, "deploy", "--no-build", "--dir=public", "--functions=functions", f"--site={site}"]
        result = subprocess.run([*command, *(["--prod"] if live else [])], cwd=stage, check=False)
        if result.returncode:
            raise ValueError("Netlify did not finish. Its message is above. The page may not be online.")
    finally:
        shutil.rmtree(stage, ignore_errors=True)


###############
# A look on this computer
###############


def answer(page: bytes, address: str, environ: dict, start_response: object) -> list[bytes]:
    """Send the page to this computer's own browser only."""
    known = environ.get("HTTP_HOST") == address and environ.get("PATH_INFO") == "/" and environ["REQUEST_METHOD"] == "GET"
    start_response("200 OK" if known else "404 Not Found", [
        ("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
    ])
    return [page if known else b""]


def look(page: str, port: int) -> None:
    """Show the page on this computer until the reader stops it."""
    with make_server("127.0.0.1", port, None) as server:
        address = f"127.0.0.1:{server.server_port}"
        server.set_app(partial(answer, page.encode("utf-8"), address))
        print(f"This is what invited family would see: http://{address}/\nOnly this computer can open it."
              " Press Control and C to stop.", flush=True)
        server.serve_forever()


###############
# Words for the owner
###############


def describe(tree: dict, settings: dict) -> list[str]:
    """Say who is on the page and how much it shows about living people."""
    living = living_people(tree)
    more = [f"  - and {len(living) - SHOWN:,} more"] if len(living) > SHOWN else []
    dates = "their full birth dates" if settings["full_dates"] else "only the year they were born"
    photos = sum(map(len, tree["photos"].values()))
    pictures = f"{photos:,} photo{'' if photos == 1 else 's'}"
    return [
        f"On the page: {len(tree['people']):,} people, {len(tree['relationships']):,} links, {pictures}.",
        f"Treated as living, because no record proves a death: {len(living):,}. The page shows {dates}.",
        *(f"  - {name}" for name in living[:SHOWN]), *more,
        "The page was checked for phone numbers, emails, home addresses, identity numbers, and passwords.",
        "Read the notes and stories yourself too. The check can miss something.",
    ]


def next_step(project: Path, settings: dict) -> str:
    """Say what to do now."""
    if not settings["site"]:
        return f"Nothing is online. Next: follow the steps in {project.name}/{FOLDER}/STEPS.md to make your Netlify site."
    return "Nothing was put online just now. To do that, add: --deploy live"


###############
# Command line
###############

PARSER = argparse.ArgumentParser(description="Share a family page that only invited people can open.")
PARSER.add_argument("project", type=Path, nargs="?", help="your project folder")
PARSER.add_argument("--site", help="the Project ID from Netlify; it is remembered")
DATES = PARSER.add_mutually_exclusive_group()
DATES.add_argument("--full-dates", action="store_true", help="show the full birth dates of living people")
DATES.add_argument("--years-only", action="store_true", help="show only the birth year of living people (the usual)")
ACTION = PARSER.add_mutually_exclusive_group()
ACTION.add_argument("--look", action="store_true", help="show the page on this computer only")
ACTION.add_argument("--deploy", choices=("draft", "live"), help="hand the page to Netlify")
PARSER.add_argument("--port", type=int, default=8010, help="the port for --look")
ARGUMENTS = PARSER.parse_args()

if ARGUMENTS.project is None:
    print(HELP)
else:
    try:
        PROJECT = ARGUMENTS.project.expanduser().resolve()
        if not (PROJECT / "data" / "tree.json").is_file():
            raise ValueError(f"{PROJECT.name} is not a genealogy project. It has no data/tree.json.")
        SETTINGS = read_settings(PROJECT / FOLDER)
        if ARGUMENTS.site is not None and not SITE_ID.fullmatch(ARGUMENTS.site):
            raise ValueError("That does not look like a Project ID. Copy it from your project's settings on Netlify.")
        SETTINGS |= {"site": ARGUMENTS.site} if ARGUMENTS.site else {}
        SETTINGS |= {"full_dates": ARGUMENTS.full_dates} if ARGUMENTS.full_dates or ARGUMENTS.years_only else {}
        PAGE, TREE, ISSUES = family_page(PROJECT, full_dates=SETTINGS["full_dates"])
        if ISSUES:
            LISTED = "\n".join(f"{issue.code} {issue.path}: {issue.message}" for issue in ISSUES)
            raise ValueError(f"The page cannot be shared yet:\n{LISTED}")
        if ARGUMENTS.deploy and not SETTINGS["site"]:
            raise ValueError(f"There is no Netlify site yet. Follow {FOLDER}/STEPS.md, then add: --site YOUR-PROJECT-ID")
        save_settings(PROJECT / FOLDER, SETTINGS)
        print("\n".join(describe(TREE, SETTINGS)), flush=True)
        if ARGUMENTS.look:
            look(PAGE, ARGUMENTS.port)
        elif ARGUMENTS.deploy:
            deploy(PAGE, SETTINGS["site"], live=ARGUMENTS.deploy == "live")
            print("Netlify has the page. The temporary copy was deleted. The page opens only for people you invited,"
                  " and only while registration is set to Invite only.")
        else:
            print(next_step(PROJECT, SETTINGS))
    except KeyboardInterrupt:
        print("\nStopped.")
    except (OSError, ValueError) as error:
        sys.exit(f"{error}")
