#!/usr/bin/env python3
"""Replace disposable, tool-owned publish/ with a privacy-gated standalone bundle."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from privacy_scan import (
    IMAGE_FORMAT_BY_SUFFIX,
    classify_media_reference,
    detected_image_format,
    embedded_metadata_present,
    forbidden_path_category,
    public_person_ids,
    publish_artifact_issue,
    publish_entries,
    scan_publish_dir,
    scan_tree,
)
from public_tree import left_out_report, own_files, own_issues, published_copy
from tree_validate import Issue, validate_tree


TREE_MARKER = "<!-- GENEALOGY_TREE_DATA -->"
LOCAL_SOURCE_CONCURRENCY_ASSUMPTION = (
    "Tree, template, and media sources are local files in a non-hostile project directory. Media "
    "is opened with O_NOFOLLOW when available and copied from that descriptor; concurrent input "
    "or ancestor swaps by an adversary are outside this local publishing model."
)


VIEWER_WALL_STATUS_DECLARATION = re.compile(
    r"\bconst\s+WALL_STATUS_VALUES\s*=\s*new\s+Set\(\s*\[([^\]]*)\]\s*\)"
)
VIEWER_STRING_LIST_ITEM = re.compile(r"\s*\"([^\"\\]*)\"\s*(?:,|$)")


@dataclass(frozen=True)
class MediaSource:
    relative: Path
    source: Path
    expected_format: str
    issue_path: str


def _issue_sort_key(issue: Issue) -> tuple[str, str, str]:
    return issue.path, issue.code, issue.message


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _safe_output(project_root: Path, output: Path) -> tuple[Path | None, list[Issue]]:
    root = project_root.resolve()
    expected = root / "publish" / "index.html"
    candidate = output if output.is_absolute() else Path.cwd() / output
    if (root / "publish").is_symlink():
        return None, [Issue("OUTPUT_PATH_ESCAPE", "/publish", "publish/ must not be a symlink.")]
    try:
        parent = candidate.parent.resolve(strict=False)
    except (OSError, ValueError) as error:
        return None, [
            Issue("OUTPUT_PATH_INVALID", "/publish/index.html", f"Output path is invalid: {error}")
        ]
    if candidate.name != "index.html" or parent != expected.parent:
        return None, [
            Issue(
                "OUTPUT_PATH_INVALID",
                "/publish/index.html",
                "Output must be exactly PROJECT_ROOT/publish/index.html.",
            )
        ]
    if candidate.is_symlink():
        return expected, [
            Issue(
                "OUTPUT_PATH_ESCAPE",
                "/publish/index.html",
                "Output must not be a symlink.",
            )
        ]
    return expected, []


def _read_project_file(path: Path, root: Path, kind: str) -> tuple[str | None, list[Issue]]:
    try:
        resolved = path.resolve(strict=True)
        if not _inside(resolved, root):
            return None, [
                Issue(
                    "PROJECT_INPUT_ESCAPE",
                    f"/{path.relative_to(root).as_posix()}",
                    f"{kind} resolves outside PROJECT_ROOT.",
                )
            ]
        return resolved.read_text(encoding="utf-8"), []
    except FileNotFoundError:
        return None, [
            Issue("PROJECT_INPUT_MISSING", "/", f"Required {kind} file is missing: {path}")
        ]
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return None, [Issue("PROJECT_INPUT_READ_ERROR", "/", f"Could not read {kind}: {error}")]


def _viewer_wall_statuses(template: str) -> set[str] | None:
    """Wall statuses a project viewer declares, or None for an unrecognised (custom) viewer."""
    declarations = VIEWER_WALL_STATUS_DECLARATION.findall(template)
    if len(declarations) != 1:
        return None
    body = declarations[0].strip()
    statuses: set[str] = set()
    position = 0
    while position < len(body):
        item = VIEWER_STRING_LIST_ITEM.match(body, position)
        if item is None or item.end() == position:
            return None
        statuses.add(item.group(1))
        position = item.end()
    return statuses or None


def _viewer_outdated_issues(data: dict, template: str) -> list[Issue]:
    """Refuse a tree whose wall statuses the project's own viewer copy would reject."""
    supported = _viewer_wall_statuses(template)
    walls = data.get("walls")
    if supported is None or not isinstance(walls, list):
        return []
    return [
        Issue(
            "VIEWER_OUTDATED",
            f"/walls/{index}/status",
            f"Wall status {wall['status']!r} is not supported by this project's viewer "
            "(static/index.html), which predates it. Upgrade the project viewer to the "
            "bundled one before publishing; follow the \"Upgrade the viewer\" section of "
            "the project's README.md.",
        )
        for index, wall in enumerate(walls)
        if isinstance(wall, dict)
        and isinstance(wall.get("status"), str)
        and wall["status"] not in supported
    ]


def _retire_tool_owned_snapshot(publish_dir: Path) -> list[Issue]:
    """Retire disposable index/raster output while preserving unsafe user artifacts."""
    if publish_dir.is_symlink() or not publish_dir.exists() or not publish_dir.is_dir():
        return scan_publish_dir(publish_dir)

    entries, issues = publish_entries(publish_dir)
    for entry in entries:
        if entry.is_directory or entry.is_symlink:
            continue
        artifact_issue = publish_artifact_issue(entry.relative, False)
        if artifact_issue is not None:
            continue
        try:
            mode = entry.path.lstat().st_mode
            if not stat.S_ISREG(mode):
                issues.append(
                    Issue(
                        "PUBLISH_SPECIAL_FILE",
                        "/publish/" + entry.relative.as_posix(),
                        "Non-regular publish entries are preserved and require review.",
                    )
                )
                continue
            entry.path.unlink()
        except OSError as error:
            issues.append(
                Issue(
                    "PUBLISH_RETIRE_ERROR",
                    "/publish/" + entry.relative.as_posix(),
                    f"Could not retire generated publish file: {error}",
                )
            )

    for entry in reversed(entries):
        if not entry.is_directory or entry.is_symlink:
            continue
        if publish_artifact_issue(entry.relative, True) is not None:
            continue
        try:
            entry.path.rmdir()
        except OSError:
            pass

    issues.extend(scan_publish_dir(publish_dir))
    return sorted(set(issues), key=_issue_sort_key)


def _fail_and_retire_tool_owned_snapshot(
    publish_dir: Path, issues: list[Issue]
) -> list[Issue]:
    """Fail closed by retiring every regular index/raster presumed tool-owned."""
    issues.extend(_retire_tool_owned_snapshot(publish_dir))
    return sorted(set(issues), key=_issue_sort_key)


def _media_sources(
    data: dict, root: Path, files: dict[str, str] | None = None
) -> tuple[list[MediaSource], list[Issue]]:
    """Find the file behind each public photo; files maps a path in the page to the person's own file."""
    files = files or {}
    public_ids = public_person_ids(data)
    media: dict[Path, MediaSource] = {}
    issues: list[Issue] = []
    photos = data.get("photos", {})
    if not isinstance(photos, dict):
        return [], []

    for owner_id in sorted(photos, key=str):
        owner_photos = photos[owner_id]
        if owner_id not in public_ids or not isinstance(owner_photos, list):
            continue
        for index, photo in enumerate(owner_photos):
            if not isinstance(photo, dict) or not isinstance(photo.get("path"), str):
                continue
            issue_path = f"/photos/{owner_id}/{index}/path"
            reference = classify_media_reference(photo["path"], issue_path)
            if reference.issue is not None:
                issues.append(reference.issue)
                continue
            if reference.relative is None:
                issues.append(Issue("MEDIA_PATH_INVALID", issue_path, "Media path is invalid."))
                continue

            relative = Path(*reference.relative.parts)
            own_path = files.get(photo["path"], photo["path"])
            source = root.joinpath(*own_path.split("/"))
            try:
                resolved = source.resolve(strict=True)
            except FileNotFoundError:
                issues.append(
                    Issue(
                        "MEDIA_NOT_FOUND",
                        issue_path,
                        f"Referenced local media is missing: {own_path}",
                    )
                )
                continue
            except (OSError, ValueError) as error:
                issues.append(Issue("MEDIA_READ_ERROR", issue_path, f"Could not inspect media: {error}"))
                continue
            if not _inside(resolved, root):
                issues.append(
                    Issue("MEDIA_PATH_ESCAPE", issue_path, "Media symlink resolves outside PROJECT_ROOT.")
                )
                continue
            resolved_relative = resolved.relative_to(root)
            if (
                not resolved_relative.parts
                or resolved_relative.parts[0] != "img"
                or forbidden_path_category(resolved_relative) is not None
            ):
                issues.append(
                    Issue(
                        "MEDIA_PATH_FORBIDDEN",
                        issue_path,
                        "Media symlink resolves into a forbidden source area.",
                    )
                )
                continue
            try:
                mode = resolved.lstat().st_mode
            except (OSError, ValueError) as error:
                issues.append(Issue("MEDIA_READ_ERROR", issue_path, f"Could not inspect media: {error}"))
                continue
            if not stat.S_ISREG(mode):
                issues.append(
                    Issue("MEDIA_TYPE_INVALID", issue_path, "Media path must resolve to a regular file.")
                )
                continue
            expected_format = IMAGE_FORMAT_BY_SUFFIX.get(relative.suffix.casefold())
            if expected_format is None:
                issues.append(
                    Issue("MEDIA_TYPE_FORBIDDEN", issue_path, "Media extension is not allowlisted.")
                )
                continue
            media[relative] = MediaSource(relative, resolved, expected_format, issue_path)

    return [media[key] for key in sorted(media, key=lambda path: path.as_posix())], sorted(
        set(issues), key=_issue_sort_key
    )


def _copy_verified_media(media: MediaSource, destination: Path) -> Issue | None:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor: int | None = None
    try:
        descriptor = os.open(media.source, flags)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            return Issue(
                "MEDIA_TYPE_INVALID",
                media.issue_path,
                "Media source changed and is no longer a regular file.",
            )
        with os.fdopen(descriptor, "rb", closefd=True) as source_file:
            descriptor = None
            header = source_file.read(32)
            detected = detected_image_format(header)
            if detected != media.expected_format:
                return Issue(
                    "MEDIA_CONTENT_MISMATCH",
                    media.issue_path,
                    "Media content does not match its allowlisted file extension.",
                )
            metadata_present, scan_error = embedded_metadata_present(
                source_file, detected, metadata.st_size
            )
            if scan_error is not None:
                return Issue("MEDIA_METADATA_SCAN_ERROR", media.issue_path, scan_error)
            if metadata_present:
                return Issue(
                    "MEDIA_METADATA_PRESENT",
                    media.issue_path,
                    "Media contains embedded metadata; create a sanitized derivative.",
                )
            source_file.seek(0)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as destination_file:
                shutil.copyfileobj(source_file, destination_file)
    except (OSError, ValueError) as error:
        return Issue("MEDIA_READ_ERROR", media.issue_path, f"Could not safely copy media: {error}")
    finally:
        if descriptor is not None:
            os.close(descriptor)
    return None


def _inline_json(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return (
        payload.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _snapshot_issues(stage: Path, allowed: set[Path]) -> list[Issue]:
    issues = scan_publish_dir(stage, allowed_media=allowed - {Path("index.html")})
    entries, read_issues = publish_entries(stage)
    issues.extend(read_issues)
    actual: set[Path] = set()
    for entry in entries:
        if entry.is_directory and not entry.is_symlink:
            continue
        actual.add(entry.relative)
        if entry.relative not in allowed:
            issues.append(
                Issue(
                    "PUBLISH_FILE_NOT_REFERENCED",
                    "/publish/" + entry.relative.as_posix(),
                    "Staged file is not generated or referenced public media.",
                )
            )
    for missing in sorted(allowed - actual, key=lambda path: path.as_posix()):
        issues.append(
            Issue(
                "PUBLISH_FILE_MISSING",
                "/publish/" + missing.as_posix(),
                "Expected staged file is missing.",
            )
        )
    return sorted(set(issues), key=_issue_sort_key)


def _stage_tool_owned_snapshot(
    root: Path, data: dict, template: str, media: list[MediaSource]
) -> tuple[Path | None, list[Issue]]:
    try:
        stage = Path(tempfile.mkdtemp(prefix=".genealogy-stage-", dir=root))
    except (OSError, ValueError) as error:
        return None, [
            Issue("BUNDLE_WRITE_ERROR", "/publish", f"Could not create staging directory: {error}")
        ]
    issues: list[Issue] = []
    try:
        script = (
            '<script id="genealogy-tree-data" type="application/json">'
            + _inline_json(data)
            + "</script>"
        )
        (stage / "index.html").write_text(template.replace(TREE_MARKER, script), encoding="utf-8")
        for item in media:
            destination = stage / item.relative
            if not _inside(destination.resolve(strict=False), stage):
                issues.append(
                    Issue("MEDIA_PATH_ESCAPE", item.issue_path, "Staged media path escaped snapshot.")
                )
                continue
            issue = _copy_verified_media(item, destination)
            if issue is not None:
                issues.append(issue)
        allowed = {Path("index.html"), *(item.relative for item in media)}
        issues.extend(_snapshot_issues(stage, allowed))
    except (OSError, ValueError) as error:
        issues.append(Issue("BUNDLE_WRITE_ERROR", "/publish", f"Could not stage bundle: {error}"))
    if issues:
        shutil.rmtree(stage, ignore_errors=True)
        return None, sorted(set(issues), key=_issue_sort_key)
    return stage, []


def _replace_tool_owned_snapshot(stage: Path, publish_dir: Path, root: Path) -> list[Issue]:
    """Atomically replace disposable publish/ and preserve failed rollback recovery."""
    try:
        rollback_container = Path(tempfile.mkdtemp(prefix=".genealogy-rollback-", dir=root))
    except (OSError, ValueError) as error:
        return [
            Issue("BUNDLE_WRITE_ERROR", "/publish", f"Could not create rollback directory: {error}")
        ]
    rollback = rollback_container / "publish"
    moved_old = False
    installed = False
    try:
        if publish_dir.is_symlink():
            raise OSError("publish/ became a symlink")
        if publish_dir.exists():
            os.replace(publish_dir, rollback)
            moved_old = True
        os.replace(stage, publish_dir)
        installed = True
    except (OSError, ValueError) as error:
        issues = [
            Issue("BUNDLE_WRITE_ERROR", "/publish", f"Could not replace snapshot: {error}")
        ]
        rollback_failed = False
        if moved_old and not publish_dir.exists() and rollback.exists():
            try:
                os.replace(rollback, publish_dir)
            except OSError as rollback_error:
                rollback_failed = True
                issues.append(
                    Issue(
                        "BUNDLE_ROLLBACK_FAILED",
                        "/publish",
                        "Automatic restore failed; previous snapshot is preserved at "
                        f"{rollback} for manual recovery: {rollback_error}",
                    )
                )
        elif moved_old:
            rollback_failed = True
            issues.append(
                Issue(
                    "BUNDLE_ROLLBACK_FAILED",
                    "/publish",
                    f"Automatic restore could not run; inspect recovery path {rollback}.",
                )
            )
        if not rollback_failed:
            shutil.rmtree(rollback_container, ignore_errors=True)
        return issues
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)

    if installed:
        shutil.rmtree(rollback_container, ignore_errors=True)
        return []
    return [Issue("BUNDLE_WRITE_ERROR", "/publish", "Snapshot replacement did not complete.")]


def build_bundle(project_root: Path, output: Path, *, leave_out_living: bool = False) -> list[Issue]:
    """Replace wholly tool-owned, disposable publish/ or retire it on any failure.

    leave_out_living builds the page from a copy that holds only people whose death is proved.
    The copy passes the same gates as a whole tree, and data/tree.json is never written.
    """
    project_root = Path(project_root)
    if not project_root.exists() or not project_root.is_dir():
        return [Issue("PROJECT_ROOT_INVALID", "/", "PROJECT_ROOT must be an existing directory.")]
    root = project_root.resolve()
    safe_output, issues = _safe_output(root, Path(output))
    if issues:
        if safe_output is not None:
            return _fail_and_retire_tool_owned_snapshot(safe_output.parent, issues)
        return sorted(issues, key=_issue_sort_key)
    assert safe_output is not None
    publish_dir = safe_output.parent

    tree_text, tree_read_issues = _read_project_file(root / "data" / "tree.json", root, "tree")
    template, template_read_issues = _read_project_file(
        root / "static" / "index.html", root, "viewer template"
    )
    issues = tree_read_issues + template_read_issues
    data: dict | None = None
    if tree_text is not None:
        try:
            decoded = json.loads(tree_text)
            if isinstance(decoded, dict):
                data = decoded
            else:
                issues.append(Issue("ROOT_TYPE_INVALID", "/", "Tree root must be an object."))
        except (json.JSONDecodeError, ValueError) as error:
            issues.append(Issue("INVALID_JSON", "/", f"Invalid tree JSON: {error}"))
    places: dict[str, str] = {}
    files: dict[str, str] = {}
    if data is not None:
        try:
            if leave_out_living:
                whole = data
                data, copy_issues, places = published_copy(whole)
                issues.extend(copy_issues)
                files = own_files(whole, data, places) if data is not None else {}
            if data is not None:
                issues.extend(own_issues([*validate_tree(data), *scan_tree(data)], places))
        except Exception as error:  # noqa: BLE001 - fail closed on any validator fault
            return _fail_and_retire_tool_owned_snapshot(
                publish_dir,
                issues
                + [
                    Issue(
                        "BUNDLE_VALIDATION_ERROR",
                        "/",
                        f"Tree validation failed unexpectedly: {error}",
                    )
                ],
            )
    if issues:
        return _fail_and_retire_tool_owned_snapshot(publish_dir, issues)

    assert data is not None and template is not None
    if template.count(TREE_MARKER) != 1:
        return _fail_and_retire_tool_owned_snapshot(
            publish_dir,
            [
                Issue(
                    "TEMPLATE_MARKER_MISSING"
                    if TREE_MARKER not in template
                    else "TEMPLATE_MARKER_INVALID",
                    "/static/index.html",
                    "Viewer template must contain exactly one genealogy tree marker.",
                )
            ],
        )

    viewer_issues = _viewer_outdated_issues(data, template)
    if viewer_issues:
        return _fail_and_retire_tool_owned_snapshot(publish_dir, viewer_issues)

    media, media_issues = _media_sources(data, root, files)
    if media_issues:
        return _fail_and_retire_tool_owned_snapshot(publish_dir, own_issues(media_issues, places))

    existing_issues = scan_publish_dir(publish_dir)
    if existing_issues:
        return _fail_and_retire_tool_owned_snapshot(publish_dir, existing_issues)

    stage, stage_issues = _stage_tool_owned_snapshot(root, data, template, media)
    if stage_issues or stage is None:
        return _fail_and_retire_tool_owned_snapshot(publish_dir, own_issues(stage_issues, places))
    commit_issues = _replace_tool_owned_snapshot(stage, publish_dir, root)
    if commit_issues:
        return _fail_and_retire_tool_owned_snapshot(publish_dir, commit_issues)
    return []


def _left_out_lines(project_root: Path) -> list[str]:
    """Say who is left out, or nothing when the tree cannot be read; the bundle already reports that."""
    try:
        data = json.loads((project_root / "data" / "tree.json").read_text(encoding="utf-8"))
        copy, _, _ = published_copy(data)
        return left_out_report(data, copy) if not validate_tree(data) else []
    except (OSError, ValueError):
        return []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_root", type=Path, help="project containing data/ and static/")
    parser.add_argument(
        "--leave-out-living",
        action="store_true",
        help="show only people whose death is proved, and leave out everyone else with all that belongs to them",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="exact disposable, tool-owned PROJECT_ROOT/publish/index.html path",
    )
    args = parser.parse_args()

    try:
        issues = build_bundle(args.project_root, args.output, leave_out_living=args.leave_out_living)
    except (OSError, ValueError) as error:
        issues = [Issue("BUNDLE_ERROR", "/publish", f"Bundle failed safely: {error}")]
    if args.leave_out_living:
        for line in _left_out_lines(args.project_root):
            print(line)
    if issues:
        for issue in issues:
            print(f"{issue.code} {issue.path}: {issue.message}")
        return 1
    print(f"Bundle written to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
