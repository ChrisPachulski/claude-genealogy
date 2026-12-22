#!/usr/bin/env python3
"""Create a new genealogy workspace from the bundled template without overwriting."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path


TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "repo-template"
WORKING_DOCS = Path(__file__).resolve().parents[1] / "assets" / "docs"
WORKING_DOC_NAMES = (
    "RESUME-HERE.md",
    "STATUS.md",
    "SYNTHESIS.md",
    "FAMILY-TREE.md",
    "agent-report.md",
    "grist-brief.md",
)
NEXT_STEPS = (
    "Next steps:",
    "  1. This is a sample with two made-up people. To start with your own family, run"
    " /genealogy:init with no arguments.",
    "  2. In Claude Code, run /genealogy:audit, then /genealogy:render.",
    "  3. Preview: from the project directory run python3 serve.py, then open the exact"
    " address it prints.",
)


def initialize(destination: Path, fill: Callable[[Path], None] | None = None) -> Path:
    """Atomically create a fresh project and return its absolute path.

    fill receives the finished project before it is moved into place, so that a failure
    while adding a family leaves nothing behind.
    """
    requested = destination.expanduser()
    if not requested.is_absolute():
        requested = Path.cwd() / requested
    parent = requested.parent
    if not parent.exists() or not parent.is_dir():
        raise ValueError(f"Parent directory does not exist or is not a directory: {parent}")
    if os.path.lexists(requested):
        raise FileExistsError(f"Destination already exists; refusing to overwrite: {requested}")
    if not TEMPLATE.is_dir():
        raise FileNotFoundError(f"Bundled project template is missing: {TEMPLATE}")
    for name in WORKING_DOC_NAMES:
        if not (WORKING_DOCS / name).is_file():
            raise FileNotFoundError(f"Bundled working document is missing: {WORKING_DOCS / name}")

    resolved_parent = parent.resolve(strict=True)
    target = resolved_parent / requested.name
    if os.path.lexists(target):
        raise FileExistsError(f"Destination already exists; refusing to overwrite: {target}")

    temporary_root = Path(tempfile.mkdtemp(prefix=".genealogy-init-", dir=resolved_parent))
    staged = temporary_root / "project"
    try:
        shutil.copytree(
            TEMPLATE,
            staged,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        for private_directory in ("research", ".planning", "img"):
            (staged / private_directory).mkdir()
        for name in WORKING_DOC_NAMES:
            shutil.copyfile(WORKING_DOCS / name, staged / ".planning" / name)
        shutil.copyfile(staged / "data" / "tree.example.json", staged / "data" / "tree.json")
        if fill is not None:
            fill(staged)
        os.replace(staged, target)
    finally:
        shutil.rmtree(temporary_root, ignore_errors=True)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new project directory; must not exist")
    args = parser.parse_args()
    try:
        destination = initialize(args.destination)
    except (FileExistsError, FileNotFoundError, OSError, ValueError) as error:
        print(f"Initialization refused: {error}", file=sys.stderr)
        return 1
    print(f"Created genealogy workspace at {destination}")
    for line in NEXT_STEPS:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
