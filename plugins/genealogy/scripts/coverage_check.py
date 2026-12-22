#!/usr/bin/env python3
"""Report genealogy narrative, photo, citation, and research-wall coverage."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from tree_validate import Issue


def _objects(value: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _owned(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _item_count(collection: dict) -> int:
    return sum(len(items) for items in collection.values() if isinstance(items, list))


def _citation_count(value: object) -> int:
    if isinstance(value, list):
        return sum(_citation_count(item) for item in value)
    if not isinstance(value, dict):
        return 0
    total = 0
    for key, item in value.items():
        if key == "citations" and isinstance(item, list):
            total += len(item)
        else:
            total += _citation_count(item)
    return total


def _claim_key(value: object, index: int) -> str:
    if isinstance(value, dict) and isinstance(value.get("id"), str) and value["id"]:
        return value["id"]
    return str(index)


def _claims(data: dict) -> list[tuple[str, object]]:
    claims: list[tuple[str, object]] = []
    people = data.get("people")
    seen_person_ids: set[str] = set()
    for index, person in enumerate(people if isinstance(people, list) else []):
        if not isinstance(person, dict):
            continue
        person_id = person.get("id")
        if isinstance(person_id, str) and person_id:
            # One ID is one identity. First entry wins, matching the convention
            # tree_validate.py's DUPLICATE_ID check already uses, so a repeated
            # ID cannot inflate the claim denominator or emit a second
            # CLAIM_MISSING_CITATIONS at a path already covered.
            if person_id in seen_person_ids:
                continue
            seen_person_ids.add(person_id)
        person_key = _claim_key(person, index)
        claims.append((f"/people/{person_key}", person))
        for event_name in ("birth", "death"):
            if event_name in person:
                claims.append((f"/people/{person_key}/{event_name}", person[event_name]))

    relationships = data.get("relationships")
    for index, relationship in enumerate(
        relationships if isinstance(relationships, list) else []
    ):
        if not isinstance(relationship, dict):
            continue
        if "unknown" in relationship or "wall_id" in relationship:
            continue
        claims.append(
            (f"/relationships/{_claim_key(relationship, index)}", relationship)
        )

    for collection_name in ("stories", "photos"):
        collection = _owned(data.get(collection_name))
        for owner_id in sorted(collection, key=str):
            items = collection[owner_id]
            if not isinstance(items, list):
                continue
            for index, item in enumerate(items):
                claims.append(
                    (
                        f"/{collection_name}/{owner_id}/{_claim_key(item, index)}",
                        item,
                    )
                )
    return claims


def _claim_has_citations(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    citations = value.get("citations")
    return isinstance(citations, list) and any(
        isinstance(citation, str) and bool(citation.strip()) for citation in citations
    )


def coverage(data: dict) -> dict[str, int | float]:
    """Return numeric aggregate coverage metrics for a decoded tree."""
    if not isinstance(data, dict):
        data = {}
    people_items = _objects(data.get("people"))
    # An empty-string ID is not an identity: tree_validate.py's ID_PATTERN already
    # rejects it as ID_INVALID, and without the truthy check every such entry would
    # collapse onto the single set member "" instead of being skipped like an
    # entry with no ID at all.
    person_ids = {
        person["id"]
        for person in people_items
        if isinstance(person.get("id"), str) and person["id"]
    }
    stories = _owned(data.get("stories"))
    photos = _owned(data.get("photos"))
    walls = _objects(data.get("walls"))
    claims = _claims(data)
    claims_with_citations = sum(
        1 for _, claim in claims if _claim_has_citations(claim)
    )
    # Count distinct IDs, not raw entries: person_ids is the identity set used by
    # people_with_stories/photos and coverage_issues, so a duplicated ID would
    # otherwise inflate missing_stories/missing_photos against gaps that do not exist.
    people_count = len(person_ids)
    people_with_stories = sum(
        1
        for person_id in person_ids
        if isinstance(stories.get(person_id), list) and bool(stories[person_id])
    )
    people_with_photos = sum(
        1
        for person_id in person_ids
        if isinstance(photos.get(person_id), list) and bool(photos[person_id])
    )

    return {
        "people": people_count,
        "stories": _item_count(stories),
        "photos": _item_count(photos),
        "citations": _citation_count(data),
        "walls": len(walls),
        "claims": len(claims),
        "claims_with_citations": claims_with_citations,
        "uncited_claims": len(claims) - claims_with_citations,
        "people_with_stories": people_with_stories,
        "people_with_photos": people_with_photos,
        "missing_stories": max(people_count - people_with_stories, 0),
        "missing_photos": max(people_count - people_with_photos, 0),
        "broken_story_owners": sum(1 for owner in stories if owner not in person_ids),
        "broken_photo_owners": sum(1 for owner in photos if owner not in person_ids),
        "citation_coverage": (
            round(claims_with_citations / len(claims), 4) if claims else 1.0
        ),
        "story_coverage": round(people_with_stories / people_count, 4) if people_count else 1.0,
        "photo_coverage": round(people_with_photos / people_count, 4) if people_count else 1.0,
    }


def coverage_issues(data: dict) -> list[Issue]:
    """Return deterministic, ID-bearing coverage gaps."""
    if not isinstance(data, dict):
        return [Issue("ROOT_TYPE_INVALID", "/", "Tree root must be an object.")]
    people = _objects(data.get("people"))
    person_ids = {
        person["id"]
        for person in people
        if isinstance(person.get("id"), str) and person["id"]
    }
    stories = _owned(data.get("stories"))
    photos = _owned(data.get("photos"))
    issues: list[Issue] = []

    for path, claim in _claims(data):
        if not _claim_has_citations(claim):
            issues.append(
                Issue(
                    "CLAIM_MISSING_CITATIONS",
                    path,
                    "Factual claim has no non-empty source citation.",
                )
            )

    for person_id in sorted(person_ids):
        path = f"/people/{person_id}"
        if not isinstance(stories.get(person_id), list) or not stories[person_id]:
            issues.append(
                Issue("PERSON_MISSING_STORIES", path, f"Person {person_id!r} has no story coverage.")
            )
        if not isinstance(photos.get(person_id), list) or not photos[person_id]:
            issues.append(
                Issue("PERSON_MISSING_PHOTOS", path, f"Person {person_id!r} has no photo coverage.")
            )
    for owner_id in sorted(stories, key=str):
        if owner_id not in person_ids:
            issues.append(
                Issue(
                    "STORY_OWNER_NOT_FOUND",
                    f"/stories/{owner_id}",
                    f"Story owner {owner_id!r} is not a known person ID.",
                )
            )
    for owner_id in sorted(photos, key=str):
        if owner_id not in person_ids:
            issues.append(
                Issue(
                    "PHOTO_OWNER_NOT_FOUND",
                    f"/photos/{owner_id}",
                    f"Photo owner {owner_id!r} is not a known person ID.",
                )
            )
    # Sorting by path keeps owner IDs deterministic while preserving the
    # deliberate stories-before-photos order for two gaps on the same person.
    return sorted(issues, key=lambda issue: issue.path)


GAP_NOTE = "Missing stories and photos are gaps to report, not publish blockers."
NOT_READ_NOTE = "The tree could not be read, so no coverage was computed."
NOT_OBJECT_NOTE = "The tree is not a JSON object, so no coverage was computed."


def _percent(part: int, whole: int) -> str:
    """Whole percent that never shows 100% for a gap or 0% for some coverage."""
    value = round(100 * part / whole)
    if part < whole:
        value = min(value, 99)
    if part > 0:
        value = max(value, 1)
    return f"{value}%"


def _share(label: str, part: int, whole: int, noun: str, verb: str) -> str:
    if whole == 0:
        return f"  {label}: No records"
    return f"  {label}: {part} of {whole} {noun} {verb} ({_percent(part, whole)})"


def human_lines(report: dict[str, int | float], issues: list[Issue]) -> list[str]:
    """Return the grouped, plain-text report printed without --json."""
    lines = [
        "Counts",
        f"  People: {report['people']}",
        f"  Factual claims: {report['claims']}",
        f"  Citations: {report['citations']}",
        f"  Stories: {report['stories']}",
        f"  Photos: {report['photos']}",
        f"  Research walls: {report['walls']}",
        "Coverage",
        _share("Citations", int(report["claims_with_citations"]), int(report["claims"]), "claims", "cited"),
        _share("Stories", int(report["people_with_stories"]), int(report["people"]), "people", "with a story"),
        _share("Photos", int(report["people_with_photos"]), int(report["people"]), "people", "with a photo"),
    ]
    if issues:
        lines.append(f"Issues ({len(issues)})")
        lines.extend(f"{issue.code} {issue.path}: {issue.message}" for issue in issues)
    else:
        lines.append("Issues (0)")
    lines.append(GAP_NOTE)
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path, help="tree JSON file")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()

    try:
        with args.tree.open(encoding="utf-8") as tree_file:
            data = json.load(tree_file)
    except (FileNotFoundError, OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        issue = Issue("FILE_READ_ERROR", "/", f"Could not read tree file: {error}")
        if args.as_json:
            print(json.dumps({"coverage": {}, "issues": [asdict(issue)]}, indent=2))
        else:
            print(f"{issue.code} {issue.path}: {issue.message}")
            print(NOT_READ_NOTE)
        return 1

    report = coverage(data)
    issues = coverage_issues(data)
    if args.as_json:
        print(
            json.dumps(
                {"coverage": report, "issues": [asdict(issue) for issue in issues]},
                indent=2,
                sort_keys=True,
            )
        )
    elif not isinstance(data, dict):
        for issue in issues:
            print(f"{issue.code} {issue.path}: {issue.message}")
        print(NOT_OBJECT_NOTE)
    else:
        for line in human_lines(report, issues):
            print(line)
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
