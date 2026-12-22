#!/usr/bin/env python3
"""Validate evidence-bearing genealogy tree JSON."""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path


CONFIDENCE_VALUES = {"primary", "secondary", "hypothesis"}
PRIVACY_VALUES = {"public", "private", "living"}
SOURCE_LAYER_VALUES = {"original", "authoritative", "derivative", "index", "other"}
PRIMARY_DIRECT_LAYERS = {"original", "authoritative"}
PHOTO_RIGHTS_VALUES = {"public-domain", "licensed", "permission", "restricted", "unknown"}
PHOTO_CLEARED_VALUES = {"public-domain", "licensed", "permission"}
WALL_STATUS_VALUES = {
    "ONLINE-EXHAUSTED",
    "OFFLINE-ONLY",
    "GATED",
    "TOOLING-GATED",
    "SUBSCRIPTION-REQUIRED",
}
ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
SHAPES = {
    "project": (("id", "name"), {"id", "name", "description", "start_person"}),
    "person": (
        ("id", "name", "confidence", "citations"),
        {
            "id",
            "name",
            "confidence",
            "citations",
            "aliases",
            "privacy",
            "birth",
            "death",
            "summary",
            "notes",
        },
    ),
    "known_relationship": (
        ("id", "from", "to", "type", "confidence", "citations"),
        {"id", "from", "to", "type", "confidence", "citations"},
    ),
    "unknown_relationship": (
        ("id", "from", "type", "unknown", "wall_id"),
        {"id", "from", "type", "unknown", "wall_id"},
    ),
    "wall": (
        ("id", "title", "status", "summary"),
        {"id", "title", "status", "summary"},
    ),
    "source": (
        ("id", "title", "citation", "layer"),
        {
            "id",
            "title",
            "citation",
            "layer",
            "supports_relationships",
            "supports_photo_rights",
            "supports_people",
            "url",
            "repository",
            "accessed",
            "notes",
        },
    ),
    "event": (("confidence", "citations"), {"date", "place", "confidence", "citations"}),
    "story": (
        ("id", "title", "text", "citations"),
        {"id", "title", "text", "date", "citations"},
    ),
    "photo": (
        ("id", "path", "alt", "citations", "publication_rights"),
        {"id", "path", "alt", "caption", "date", "citations", "publication_rights"},
    ),
    "publication_rights": (
        ("status", "basis"),
        {"status", "basis", "citations"},
    ),
}
ROOT_FIELDS = (
    ("schema_version", str),
    ("project", dict),
    ("people", list),
    ("relationships", list),
    ("walls", list),
    ("stories", dict),
    ("photos", dict),
    ("sources", list),
)


@dataclass(frozen=True)
class Issue:
    code: str
    path: str
    message: str


def _string_value(value: object, path: str, issues: list[Issue]) -> str | None:
    if isinstance(value, str) and value:
        return value
    issues.append(Issue("FIELD_TYPE_INVALID", path, "Field must be a non-empty string."))
    return None


def _id_value(value: object, path: str, issues: list[Issue]) -> str | None:
    if isinstance(value, str) and ID_PATTERN.fullmatch(value):
        return value
    issues.append(Issue("ID_INVALID", path, "ID does not match the required identifier syntax."))
    return None


def _reference_value(value: object, path: str, issues: list[Issue]) -> str | None:
    if not isinstance(value, str):
        issues.append(Issue("FIELD_TYPE_INVALID", path, "Reference must be a string."))
        return None
    return _id_value(value, path, issues)


def _shape(
    value: object, path: str, shape_name: str, issues: list[Issue]
) -> dict | None:
    if not isinstance(value, dict):
        issues.append(Issue("FIELD_TYPE_INVALID", path, "Value must be an object."))
        return None
    required, allowed = SHAPES[shape_name]
    for field in required:
        if field not in value:
            issues.append(Issue("FIELD_REQUIRED", f"{path}/{field}", "Required field is missing."))
    for field in sorted(set(value) - allowed):
        issues.append(Issue("FIELD_UNKNOWN", f"{path}/{field}", "Unknown field is not allowed."))
    return value


def _string_list(value: object, path: str, issues: list[Issue]) -> None:
    if not isinstance(value, list):
        issues.append(Issue("FIELD_TYPE_INVALID", path, "Field must be a list of strings."))
        return
    seen: set[str] = set()
    for index, item in enumerate(value):
        item_path = f"{path}/{index}"
        if not isinstance(item, str) or not item:
            issues.append(Issue("FIELD_TYPE_INVALID", item_path, "List item must be a string."))
        elif item in seen:
            issues.append(Issue("FIELD_VALUE_INVALID", item_path, "List items must be unique."))
        else:
            seen.add(item)


def _citations(
    value: object, path: str, sources: set[str], issues: list[Issue]
) -> list[str]:
    if not isinstance(value, list):
        issues.append(
            Issue("CITATION_MALFORMED", path, "Citations must be a list of source ID strings.")
        )
        return []
    valid: list[str] = []
    seen: set[str] = set()
    for index, source_id in enumerate(value):
        citation_path = f"{path}/{index}"
        if not isinstance(source_id, str) or not ID_PATTERN.fullmatch(source_id):
            issues.append(
                Issue("CITATION_MALFORMED", citation_path, "Citation must be a source ID string.")
            )
        elif source_id in seen:
            issues.append(
                Issue("CITATION_DUPLICATE", citation_path, "Citation source IDs must be unique.")
            )
        else:
            seen.add(source_id)
            valid.append(source_id)
            if source_id not in sources:
                issues.append(
                    Issue(
                        "CITATION_SOURCE_NOT_FOUND",
                        citation_path,
                        "Citation does not reference a known source.",
                    )
                )
    return valid


def _relationship_supports(
    value: object,
    path: str,
    relationships: set[str],
    issues: list[Issue],
) -> set[str]:
    if not isinstance(value, list):
        issues.append(Issue("FIELD_TYPE_INVALID", path, "Field must be a list of relationship IDs."))
        return set()
    supports: set[str] = set()
    for index, relationship_id in enumerate(value):
        item_path = f"{path}/{index}"
        valid_id = _reference_value(relationship_id, item_path, issues)
        if valid_id is None:
            continue
        if valid_id in supports:
            issues.append(
                Issue(
                    "FIELD_VALUE_INVALID",
                    item_path,
                    "Supported relationship IDs must be unique.",
                )
            )
            continue
        supports.add(valid_id)
        if valid_id not in relationships:
            issues.append(
                Issue(
                    "SOURCE_RELATIONSHIP_NOT_FOUND",
                    path,
                    "Source support does not reference a known relationship claim.",
                )
            )
    return supports


def _photo_rights_supports(
    value: object,
    path: str,
    photos: set[str],
    issues: list[Issue],
) -> set[str]:
    if not isinstance(value, list):
        issues.append(Issue("FIELD_TYPE_INVALID", path, "Field must be a list of photo IDs."))
        return set()
    supports: set[str] = set()
    for index, photo_id in enumerate(value):
        item_path = f"{path}/{index}"
        valid_id = _reference_value(photo_id, item_path, issues)
        if valid_id is None:
            continue
        if valid_id in supports:
            issues.append(
                Issue("FIELD_VALUE_INVALID", item_path, "Supported photo IDs must be unique.")
            )
            continue
        supports.add(valid_id)
        if valid_id not in photos:
            issues.append(
                Issue(
                    "SOURCE_PHOTO_NOT_FOUND",
                    path,
                    "Source rights support does not reference a known photo.",
                )
            )
    return supports


def _people_supports(
    value: object,
    path: str,
    people: set[str],
    issues: list[Issue],
) -> set[str]:
    if not isinstance(value, list):
        issues.append(Issue("FIELD_TYPE_INVALID", path, "Field must be a list of person IDs."))
        return set()
    supports: set[str] = set()
    for index, person_id in enumerate(value):
        item_path = f"{path}/{index}"
        valid_id = _reference_value(person_id, item_path, issues)
        if valid_id is None:
            continue
        if valid_id in supports:
            issues.append(
                Issue("FIELD_VALUE_INVALID", item_path, "Supported person IDs must be unique.")
            )
            continue
        supports.add(valid_id)
        if valid_id not in people:
            issues.append(
                Issue(
                    "SOURCE_PERSON_NOT_FOUND",
                    path,
                    "Source identity support does not reference a known person.",
                )
            )
    return supports


def _event(
    value: object,
    path: str,
    sources: set[str],
    issues: list[Issue],
) -> tuple[str | None, list[str]]:
    event = _shape(value, path, "event", issues)
    if event is None:
        return None, []
    if not event:
        issues.append(Issue("FIELD_VALUE_INVALID", path, "Event must not be empty."))
        return None, []
    for field in ("date", "place"):
        if field in event:
            _string_value(event[field], f"{path}/{field}", issues)
    confidence = event.get("confidence")
    valid_confidence = None
    if "confidence" in event:
        if not isinstance(confidence, str):
            issues.append(
                Issue("FIELD_TYPE_INVALID", f"{path}/confidence", "Confidence must be a string.")
            )
        elif confidence not in CONFIDENCE_VALUES:
            issues.append(
                Issue(
                    "FIELD_VALUE_INVALID",
                    f"{path}/confidence",
                    "Event confidence is not allowed.",
                )
            )
        else:
            valid_confidence = confidence
    citations = _citations(event.get("citations", []), f"{path}/citations", sources, issues)
    if not citations:
        issues.append(
            Issue(
                "EVENT_WITHOUT_CITATION",
                f"{path}/citations",
                "Every recorded event requires at least one source citation.",
            )
        )
    return valid_confidence, citations


def _owned_items(
    collection: dict,
    kind: str,
    people: set[str],
    sources: set[str],
    nonempty_fields: tuple[str, ...],
    plain_string_fields: tuple[str, ...],
    issues: list[Issue],
    source_photo_rights: dict[str, set[str]] | None = None,
    duplicate_photo_ids: set[str] | None = None,
) -> None:
    shape_name = {"stories": "story", "photos": "photo"}[kind]
    for person_id in sorted(collection, key=str):
        owner_path = f"/{kind}/{person_id}"
        valid_owner = _id_value(person_id, owner_path, issues)
        if valid_owner is not None and valid_owner not in people:
            issues.append(
                Issue(
                    f"{shape_name.upper()}_PERSON_NOT_FOUND",
                    owner_path,
                    f"{kind.title()} key does not reference a known person.",
                )
            )
        items = collection[person_id]
        if not isinstance(items, list):
            issues.append(Issue("FIELD_TYPE_INVALID", owner_path, "Value must be a list."))
            continue
        _ids(items, owner_path, issues)
        for index, item in enumerate(items):
            path = f"{owner_path}/{index}"
            item = _shape(item, path, shape_name, issues)
            if item is None:
                continue
            for field in nonempty_fields:
                if field in item:
                    _string_value(item[field], f"{path}/{field}", issues)
            for field in plain_string_fields:
                if field in item and not isinstance(item[field], str):
                    issues.append(
                        Issue("FIELD_TYPE_INVALID", f"{path}/{field}", "Field must be a string.")
                    )
            citations = _citations(item.get("citations", []), f"{path}/citations", sources, issues)
            if not citations:
                issues.append(
                    Issue(
                        f"{shape_name.upper()}_WITHOUT_CITATION",
                        f"{path}/citations",
                        f"Every {shape_name} requires at least one source citation.",
                    )
                )
            if shape_name == "photo":
                rights_path = f"{path}/publication_rights"
                rights = _shape(item.get("publication_rights"), rights_path, "publication_rights", issues)
                if rights is None:
                    continue
                status = rights.get("status")
                cleared = isinstance(status, str) and status in PHOTO_CLEARED_VALUES
                if not isinstance(status, str):
                    issues.append(
                        Issue("FIELD_TYPE_INVALID", f"{rights_path}/status", "Rights status must be a string.")
                    )
                elif status not in PHOTO_RIGHTS_VALUES:
                    issues.append(
                        Issue(
                            "PHOTO_RIGHTS_STATUS_INVALID",
                            f"{rights_path}/status",
                            "Photo rights status must be public-domain, licensed, permission, restricted, or unknown.",
                        )
                    )
                if "basis" in rights:
                    _string_value(rights["basis"], f"{rights_path}/basis", issues)
                rights_citations = (
                    _citations(
                        rights.get("citations", []),
                        f"{rights_path}/citations",
                        sources,
                        issues,
                    )
                    if "citations" in rights or cleared
                    else []
                )
                if (cleared or "citations" in rights) and not rights_citations:
                    issues.append(
                        Issue(
                            "PHOTO_RIGHTS_WITHOUT_CITATION",
                            f"{rights_path}/citations",
                            "Photo publication rights require at least one source citation.",
                        )
                    )
                photo_id = item.get("id")
                if (
                    cleared
                    and rights_citations
                    and isinstance(photo_id, str)
                    and (
                        photo_id in (duplicate_photo_ids or set())
                        or not any(
                            photo_id in (source_photo_rights or {}).get(source_id, set())
                            for source_id in rights_citations
                        )
                    )
                ):
                    issues.append(
                        Issue(
                            "PHOTO_WITHOUT_RIGHTS_SOURCE",
                            f"{rights_path}/citations",
                            "A cited source must explicitly support publication rights for this photo ID.",
                        )
                    )


def _ids(items: list[object], path: str, issues: list[Issue]) -> tuple[set[str], set[str]]:
    """Return (every id seen, the ids claimed by more than one entry)."""
    seen: set[str] = set()
    duplicates: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            issues.append(
                Issue(
                    "ITEM_TYPE_INVALID",
                    f"{path}/{index}",
                    f"Items in {path} must be objects.",
                )
            )
            continue
        item_id = _id_value(item.get("id"), f"{path}/{index}/id", issues)
        if item_id is None:
            continue
        if item_id in seen:
            duplicates.add(item_id)
            issues.append(
                Issue(
                    "DUPLICATE_ID",
                    f"{path}/{index}/id",
                    f"ID {item_id!r} is duplicated in {path}.",
                )
            )
        else:
            seen.add(item_id)
    return seen, duplicates


def validate_tree(data: dict) -> list[Issue]:
    """Return deterministic validation issues for a decoded tree."""
    if not isinstance(data, dict):
        return [Issue("ROOT_TYPE_INVALID", "/", "Tree root must be an object.")]

    issues: list[Issue] = []
    expected_keys = {name for name, _ in ROOT_FIELDS}
    for name, expected_type in ROOT_FIELDS:
        if name not in data:
            issues.append(
                Issue("ROOT_KEY_MISSING", f"/{name}", f"Required root key {name!r} is missing.")
            )
        elif not isinstance(data[name], expected_type):
            issues.append(
                Issue(
                    "FIELD_TYPE_INVALID",
                    f"/{name}",
                    f"Root field {name!r} must be {expected_type.__name__}.",
                )
            )
    for name in sorted(set(data) - expected_keys):
        issues.append(
            Issue("ROOT_KEY_UNKNOWN", f"/{name}", f"Unknown root key {name!r} is not allowed.")
        )

    if data.get("schema_version") != "1.0":
        issues.append(
            Issue("SCHEMA_VERSION_INVALID", "/schema_version", "Schema version must be '1.0'.")
        )

    project = data.get("project")
    if isinstance(project, dict):
        _shape(project, "/project", "project", issues)
        if "id" in project:
            _id_value(project["id"], "/project/id", issues)
        if "name" in project:
            _string_value(project["name"], "/project/name", issues)
        if "description" in project and not isinstance(project["description"], str):
            issues.append(
                Issue(
                    "FIELD_TYPE_INVALID",
                    "/project/description",
                    "Description must be a string.",
                )
            )

    people_items = data.get("people", [])
    source_items = data.get("sources", [])
    wall_items = data.get("walls", [])
    relationship_items = data.get("relationships", [])
    relationships = relationship_items if isinstance(relationship_items, list) else []
    # The full id sets still answer "does this id exist?" for reference checks.
    # The duplicate sets answer "is this id trustworthy?": when two entries claim
    # one id, a source bound to that id cannot say which entry it backs, so a
    # forged entry must not inherit the real entry's direct-source support.
    people, duplicate_people = _ids(
        people_items if isinstance(people_items, list) else [], "/people", issues
    )
    sources, _ = _ids(source_items if isinstance(source_items, list) else [], "/sources", issues)
    walls, _ = _ids(wall_items if isinstance(wall_items, list) else [], "/walls", issues)
    if isinstance(project, dict) and "start_person" in project:
        start_person = _reference_value(project["start_person"], "/project/start_person", issues)
        if start_person is not None and start_person not in people:
            issues.append(
                Issue(
                    "START_PERSON_NOT_FOUND",
                    "/project/start_person",
                    "Start person does not reference a known person.",
                )
            )
    relationship_ids, duplicate_relationship_ids = _ids(relationships, "/relationships", issues)
    known_relationship_ids = {
        relationship.get("id")
        for relationship in relationships
        if isinstance(relationship, dict)
        and "unknown" not in relationship
        and "wall_id" not in relationship
        and isinstance(relationship.get("id"), str)
        and relationship.get("id") in relationship_ids
    }
    photo_ids: set[str] = set()
    duplicate_photo_ids: set[str] = set()
    if isinstance(data.get("photos"), dict):
        for owner_id in sorted(data["photos"], key=str):
            owner_photos = data["photos"][owner_id]
            if not isinstance(owner_photos, list):
                continue
            for index, photo in enumerate(owner_photos):
                if not isinstance(photo, dict):
                    continue
                photo_id = photo.get("id")
                if not isinstance(photo_id, str) or not ID_PATTERN.fullmatch(photo_id):
                    continue
                if photo_id in photo_ids:
                    duplicate_photo_ids.add(photo_id)
                    issues.append(
                        Issue(
                            "DUPLICATE_PHOTO_ID",
                            f"/photos/{owner_id}/{index}/id",
                            "Photo IDs must be unique across every owner.",
                        )
                    )
                photo_ids.add(photo_id)

    person_claims: list[tuple[str, str, str | None, list[str]]] = []
    event_claims: list[tuple[str, str, str | None, list[str]]] = []
    public_death_claims: list[tuple[str, str | None, str | None, list[str]]] = []
    for index, person in enumerate(people_items if isinstance(people_items, list) else []):
        path = f"/people/{index}"
        person = _shape(person, path, "person", issues)
        if person is None:
            continue
        if "name" in person:
            _string_value(person["name"], f"{path}/name", issues)
        if "aliases" in person:
            _string_list(person["aliases"], f"{path}/aliases", issues)
        confidence = person.get("confidence")
        if not isinstance(confidence, str):
            issues.append(
                Issue("FIELD_TYPE_INVALID", f"{path}/confidence", "Confidence must be a string.")
            )
        elif confidence not in CONFIDENCE_VALUES:
            issues.append(
                Issue(
                    "FIELD_VALUE_INVALID",
                    f"{path}/confidence",
                    "Person confidence must be primary, secondary, or hypothesis.",
                )
            )
        citations = _citations(person.get("citations", []), f"{path}/citations", sources, issues)
        if not citations:
            issues.append(
                Issue(
                    "PERSON_WITHOUT_CITATION",
                    f"{path}/citations",
                    "Every person identity claim requires at least one source citation.",
                )
            )
        person_id = person.get("id")
        if isinstance(person_id, str) and person_id in people:
            person_claims.append((path, person_id, confidence if isinstance(confidence, str) else None, citations))
        if "privacy" in person:
            privacy = person["privacy"]
            if not isinstance(privacy, str):
                issues.append(
                    Issue("FIELD_TYPE_INVALID", f"{path}/privacy", "Privacy must be a string.")
                )
            elif privacy not in PRIVACY_VALUES:
                issues.append(
                    Issue(
                        "FIELD_VALUE_INVALID",
                        f"{path}/privacy",
                        "Privacy must be public, private, or living.",
                    )
                )
        for field in ("summary", "notes"):
            if field in person and not isinstance(person[field], str):
                issues.append(
                    Issue("FIELD_TYPE_INVALID", f"{path}/{field}", "Field must be a string.")
                )
        death_confidence: str | None = None
        death_citations: list[str] = []
        for field in ("birth", "death"):
            if field in person:
                event_confidence, event_citations = _event(
                    person[field],
                    f"{path}/{field}",
                    sources,
                    issues,
                )
                if isinstance(person_id, str) and person_id in people:
                    event_claims.append(
                        (
                            f"{path}/{field}",
                            person_id,
                            event_confidence,
                            event_citations,
                        )
                    )
                if field == "death":
                    death_confidence = event_confidence
                    death_citations = event_citations
        if person.get("privacy") == "public":
            public_death_claims.append(
                (
                    f"{path}/death",
                    person_id if isinstance(person_id, str) and person_id in people else None,
                    death_confidence,
                    death_citations,
                )
            )

    for index, wall in enumerate(wall_items if isinstance(wall_items, list) else []):
        path = f"/walls/{index}"
        wall = _shape(wall, path, "wall", issues)
        if wall is None:
            continue
        for field in ("title", "summary"):
            if field in wall:
                _string_value(wall[field], f"{path}/{field}", issues)
        if "status" in wall:
            status = wall["status"]
            if not isinstance(status, str):
                issues.append(
                    Issue("FIELD_TYPE_INVALID", f"{path}/status", "Status must be a string.")
                )
            elif status not in WALL_STATUS_VALUES:
                issues.append(
                    Issue("FIELD_VALUE_INVALID", f"{path}/status", "Wall status is not allowed.")
                )

    source_layer_is_direct: dict[str, bool] = {}
    source_relationship_supports: dict[str, set[str]] = {}
    source_photo_rights: dict[str, set[str]] = {}
    source_people_supports: dict[str, set[str]] = {}
    for index, source in enumerate(source_items if isinstance(source_items, list) else []):
        path = f"/sources/{index}"
        source = _shape(source, path, "source", issues)
        if source is None:
            continue
        source_id = source.get("id")
        for field in ("title", "citation", "url", "accessed"):
            if field in source:
                _string_value(source[field], f"{path}/{field}", issues)
        for field in ("repository", "notes"):
            if field in source and not isinstance(source[field], str):
                issues.append(
                    Issue("FIELD_TYPE_INVALID", f"{path}/{field}", "Field must be a string.")
                )
        layer = source.get("layer")
        if not isinstance(layer, str):
            issues.append(Issue("FIELD_TYPE_INVALID", f"{path}/layer", "Source layer must be a string."))
        elif layer not in SOURCE_LAYER_VALUES:
            issues.append(
                Issue(
                    "SOURCE_LAYER_INVALID",
                    f"{path}/layer",
                    "Source layer must be original, authoritative, derivative, index, or other.",
                )
            )
        supports = _relationship_supports(
            source.get("supports_relationships", []),
            f"{path}/supports_relationships",
            known_relationship_ids,
            issues,
        )
        photo_supports = _photo_rights_supports(
            source.get("supports_photo_rights", []),
            f"{path}/supports_photo_rights",
            photo_ids,
            issues,
        )
        people_supports = _people_supports(
            source.get("supports_people", []),
            f"{path}/supports_people",
            people,
            issues,
        )
        if isinstance(source_id, str) and source_id in sources:
            # Same rule as the support maps below: a first-wins default lets a
            # forged duplicate listed ahead of the real entry pass its stronger
            # layer off as the real source's. AND-accumulating keeps the id
            # direct only when every entry under it is, in any order.
            is_direct_layer = isinstance(layer, str) and layer in PRIMARY_DIRECT_LAYERS
            if source_id in source_layer_is_direct:
                source_layer_is_direct[source_id] &= is_direct_layer
            else:
                source_layer_is_direct[source_id] = is_direct_layer
            # Duplicate ids must never widen a support claim: a first-wins
            # default (or unioning) lets a forged duplicate smuggle support
            # for a relationship, photo, or person the real source never
            # backed. Intersecting keeps only what every entry under that id
            # agrees on, in any order.
            if source_id in source_relationship_supports:
                source_relationship_supports[source_id] &= supports
            else:
                source_relationship_supports[source_id] = supports
            if source_id in source_photo_rights:
                source_photo_rights[source_id] &= photo_supports
            else:
                source_photo_rights[source_id] = photo_supports
            if source_id in source_people_supports:
                source_people_supports[source_id] &= people_supports
            else:
                source_people_supports[source_id] = people_supports

    for path, person_id, confidence, citations in person_claims:
        if not citations:
            continue
        direct_sources = [
            source_id
            for source_id in citations
            if person_id in source_people_supports.get(source_id, set())
        ]
        if len(direct_sources) != len(citations) or person_id in duplicate_people:
            issues.append(
                Issue(
                    "PERSON_WITHOUT_DIRECT_SOURCE",
                    f"{path}/citations",
                    "Every cited identity source must explicitly support this person ID.",
                )
            )
        if confidence == "primary" and (
            person_id in duplicate_people
            or not any(
                source_layer_is_direct.get(source_id, False) for source_id in direct_sources
            )
        ):
            issues.append(
                Issue(
                    "PERSON_PRIMARY_WITHOUT_DIRECT_SOURCE",
                    f"{path}/citations",
                    "A primary person identity requires a bound original or authoritative source.",
                )
            )

    for path, person_id, confidence, citations in event_claims:
        if not citations:
            continue
        direct_sources = [
            source_id
            for source_id in citations
            if person_id in source_people_supports.get(source_id, set())
        ]
        if len(direct_sources) != len(citations) or person_id in duplicate_people:
            issues.append(
                Issue(
                    "EVENT_WITHOUT_DIRECT_SOURCE",
                    f"{path}/citations",
                    "Every cited event source must explicitly support the person who owns this event.",
                )
            )
        if confidence == "primary" and (
            person_id in duplicate_people
            or not any(
                source_layer_is_direct.get(source_id, False) for source_id in direct_sources
            )
        ):
            issues.append(
                Issue(
                    "EVENT_PRIMARY_WITHOUT_DIRECT_SOURCE",
                    f"{path}/citations",
                    "A primary event requires a bound original or authoritative source.",
                )
            )

    for path, person_id, confidence, citations in public_death_claims:
        has_affirmative_bound_death_evidence = (
            confidence in {"primary", "secondary"}
            and person_id is not None
            and person_id not in duplicate_people
            and any(
                person_id in source_people_supports.get(source_id, set())
                for source_id in citations
            )
        )
        if not has_affirmative_bound_death_evidence:
            issues.append(
                Issue(
                    "PUBLIC_PERSON_WITHOUT_DEATH_EVIDENCE",
                    path,
                    "A public person requires affirmative death evidence from a source bound to that person.",
                )
            )

    for index, relationship in enumerate(relationships):
        if not isinstance(relationship, dict):
            continue
        path = f"/relationships/{index}"
        is_unknown = "unknown" in relationship or "wall_id" in relationship
        shape_name = "unknown_relationship" if is_unknown else "known_relationship"
        _shape(relationship, path, shape_name, issues)
        if "type" in relationship:
            _string_value(relationship["type"], f"{path}/type", issues)
        from_id = (
            _reference_value(relationship["from"], f"{path}/from", issues)
            if "from" in relationship
            else None
        )
        if from_id is not None and from_id not in people:
            issues.append(
                Issue(
                    "RELATIONSHIP_FROM_NOT_FOUND",
                    f"{path}/from",
                    "Relationship origin does not reference a known person.",
                )
            )

        if is_unknown:
            if relationship.get("unknown") is not True:
                issues.append(
                    Issue(
                        "FIELD_VALUE_INVALID",
                        f"{path}/unknown",
                        "Unknown relationship marker must be true.",
                    )
                )
            wall_id = (
                _reference_value(relationship["wall_id"], f"{path}/wall_id", issues)
                if "wall_id" in relationship
                else None
            )
            if wall_id is not None and wall_id not in walls:
                issues.append(
                    Issue(
                        "UNKNOWN_EDGE_WALL_NOT_FOUND",
                        f"{path}/wall_id",
                        "Unknown relationship does not reference a known wall.",
                    )
                )
            continue

        to_id = (
            _reference_value(relationship["to"], f"{path}/to", issues)
            if "to" in relationship
            else None
        )
        if to_id is not None and to_id not in people:
            issues.append(
                Issue(
                    "RELATIONSHIP_TO_NOT_FOUND",
                    f"{path}/to",
                    "Relationship destination does not reference a known person.",
                )
            )

        confidence = relationship.get("confidence")
        if "confidence" in relationship:
            if not isinstance(confidence, str):
                issues.append(
                    Issue(
                        "FIELD_TYPE_INVALID",
                        f"{path}/confidence",
                        "Field must be a non-empty string.",
                    )
                )
            elif confidence not in CONFIDENCE_VALUES:
                issues.append(
                    Issue(
                        "EDGE_CONFIDENCE_INVALID",
                        f"{path}/confidence",
                        "Relationship confidence must be primary, secondary, or hypothesis.",
                    )
                )

        citations = _citations(relationship.get("citations", []), f"{path}/citations", sources, issues)
        if confidence == "primary" and not citations:
            issues.append(
                Issue(
                    "EDGE_PRIMARY_WITHOUT_CITATION",
                    f"{path}/citations",
                    "A primary relationship requires at least one source citation.",
                )
            )
        elif not citations:
            issues.append(
                Issue(
                    "RELATIONSHIP_WITHOUT_CITATION",
                    f"{path}/citations",
                    "Every relationship claim requires at least one source citation.",
                )
            )
        elif confidence == "primary":
            relationship_id = relationship.get("id")
            directly_supported = (
                isinstance(relationship_id, str)
                and relationship_id not in duplicate_relationship_ids
                and any(
                    source_layer_is_direct.get(source_id, False)
                    and relationship_id in source_relationship_supports.get(source_id, set())
                    for source_id in citations
                )
            )
            if not directly_supported:
                issues.append(
                    Issue(
                        "EDGE_PRIMARY_WITHOUT_DIRECT_SOURCE",
                        f"{path}/citations",
                        "A primary relationship requires a cited original or authoritative source that explicitly supports this relationship ID.",
                    )
                )

    stories = data.get("stories", {})
    if isinstance(stories, dict):
        _owned_items(stories, "stories", people, sources, ("title", "text", "date"), (), issues)

    photos = data.get("photos", {})
    if isinstance(photos, dict):
        _owned_items(
            photos,
            "photos",
            people,
            sources,
            ("path", "alt", "date"),
            ("caption",),
            issues,
            source_photo_rights,
            duplicate_photo_ids,
        )

    return issues


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="tree JSON file")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()

    try:
        with args.path.open(encoding="utf-8") as tree_file:
            issues = validate_tree(json.load(tree_file))
    except FileNotFoundError:
        issues = [Issue("FILE_NOT_FOUND", "/", f"Tree file not found: {args.path}")]
    except json.JSONDecodeError as error:
        issues = [
            Issue(
                "INVALID_JSON",
                "/",
                f"Invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}",
            )
        ]
    except UnicodeDecodeError as error:
        issues = [
            Issue(
                "INVALID_ENCODING",
                "/",
                f"Tree file must be UTF-8; invalid byte at offset {error.start}.",
            )
        ]
    except OSError as error:
        issues = [Issue("FILE_READ_ERROR", "/", f"Could not read tree file: {error}")]

    if args.as_json:
        print(json.dumps([asdict(issue) for issue in issues], indent=2))
    elif issues:
        for issue in issues:
            print(f"{issue.code} {issue.path}: {issue.message}")
    else:
        print("Tree is valid.")
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
