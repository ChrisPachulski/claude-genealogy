#!/usr/bin/env python3
"""Fail closed when a genealogy tree or publish directory contains private data."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Self

from living_text import MESSAGES, contact_details, named_people, text_findings
from tree_validate import Issue


EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![\w.-])", re.I)
PHONE_RE = re.compile(
    r"(?<!\d)(?:"
    r"(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4}"
    r"|\+(?:\d[ .()\-]?){7,14}\d"
    r")(?!\d)"
)
STREET_ADDRESS_RE = re.compile(
    r"(?:\bP\.?\s*O\.?\s+BOX\s+\d+[A-Z-]*\b|"
    r"\b\d{1,6}\s+(?:RUE|CALLE|CARRER|VIA|ULICA|UL|ALEJA|CHEMIN|"
    r"STRASSE|STRAßE|AVENUE|AV|BOULEVARD)\s+(?:[\wÀ-ÿ.'-]+\s*){1,6}|"
    r"\b\d{1,6}\s+(?:[A-Z0-9.'-]+\s+){0,5}"
    r"(?:STREET|ST|AVENUE|AVE|ROAD|RD|LANE|LN|DRIVE|DR|BOULEVARD|BLVD|"
    r"COURT|CT|WAY|PLACE|PL|TERRACE|TER)\b\.?,?)",
    re.I,
)
LABELED_FINANCIAL_RE = re.compile(
    r"(?:\b\d{3}-\d{2}-\d{4}\b|"
    r"\b(?:bank\s+account|account\s+number|routing\s+number|credit\s+card|"
    r"debit\s+card|iban)\b[^\n\r]{0,32}\b[A-Z0-9][A-Z0-9 -]{5,24}\b)",
    re.I,
)
CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
LOCAL_FILE_URL_RE = re.compile(r"\bfile\s*:", re.I)
MACHINE_PATH_RE = re.compile(
    r"(?:(?:file://)|(?<![A-Z0-9:/]))(?:/(?:Users|home|tmp|private/tmp|var/folders)/[^\s\"')\]]+"
    r"|[A-Z]:[\\/]+Users[\\/]+[^\s\"')\]]+)",
    re.I,
)
BROWSER_STATE_RE = re.compile(
    r"(?:\b(?:browser|chrome|chromium|firefox|brave|playwright)[ _.-]*(?:profile|state)\b"
    r"|(?:^|[\\/])\.playwright(?:[\\/]|$)"
    r"|Library[\\/]Application Support[\\/](?:Google[\\/]Chrome|BraveSoftware|Firefox|Browser)"
    r"|AppData[\\/](?:Local|Roaming)[\\/](?:Google|BraveSoftware|Mozilla|Microsoft))",
    re.I,
)
CREDENTIAL_RE = re.compile(
    r"(?:\b(?:password|passwd|api[ _-]?key|access[ _-]?token|session[ _-]?token)\b"
    r"\s*[:=]\s*[^\s,;]{6,}"
    r"|\bAuthorization\s*:\s*Bearer\s+[^\s,;]{6,}"
    r"|\bCookie\s*:\s*[A-Za-z0-9_.-]+\s*=\s*[^\s,;]{4,}"
    r"|https?://[^/\s:@]+:[^@/\s]+@"
    r"|[?&](?:api[_-]?key|access[_-]?token|session[_-]?token|password|auth|token|"
    r"signature|sig|x-amz-signature)=[^&#\s]{6,}"
    r"|\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"
    r"|-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"
    r"|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b)",
    re.I,
)
# Markup and identifiers keep these plain patterns; free text goes through living_text instead.
MARKUP_PATTERNS = (
    ("PRIVACY_PHONE", PHONE_RE, "Possible phone number must not be published."),
    (
        "PRIVACY_STREET_ADDRESS",
        STREET_ADDRESS_RE,
        "Possible street address must not be published.",
    ),
)
IDENTIFIER_KEYS = frozenset(
    {"id", "from", "to", "path", "url", "type", "status", "confidence", "privacy", "schema_version"}
)
LABEL_KEYS = frozenset({"name", "place", "date"})  # names and places, never prose about a person
SENSITIVE_PATTERNS = (
    ("PRIVACY_EMAIL", EMAIL_RE, MESSAGES["PRIVACY_EMAIL"]),
    (
        "PRIVACY_LOCAL_FILE_URL",
        LOCAL_FILE_URL_RE,
        "Local file URLs must not be published.",
    ),
    (
        "PRIVACY_MACHINE_PATH",
        MACHINE_PATH_RE,
        "Machine-local filesystem paths must not be published.",
    ),
    (
        "PRIVACY_BROWSER_STATE",
        BROWSER_STATE_RE,
        "Browser profile or state material must not be published.",
    ),
    (
        "PRIVACY_CREDENTIAL",
        CREDENTIAL_RE,
        "Possible credential or session material must not be published.",
    ),
)
IMAGE_FORMAT_BY_SUFFIX = {
    ".gif": "gif",
    ".jpeg": "jpeg",
    ".jpg": "jpeg",
    ".png": "png",
    ".webp": "webp",
}
MEDIA_SUFFIXES = set(IMAGE_FORMAT_BY_SUFFIX)
CLEARED_PHOTO_RIGHTS = frozenset({"public-domain", "licensed", "permission"})
MAX_MEDIA_SCAN_BYTES = 64 * 1024 * 1024
MAX_MEDIA_STRUCTURE_ITEMS = 100_000
PNG_METADATA_CHUNKS = frozenset({b"eXIf", b"iTXt", b"tEXt", b"tIME", b"zTXt"})
MAX_PUBLISH_INDEX_BYTES = 64 * 1024 * 1024
TREE_DATA_ID = "genealogy-tree-data"
TREE_DATA_RE = re.compile(
    rf'<script id="{TREE_DATA_ID}" type="application/json">.*?</script>', re.S
)
CANONICAL_CSP_META = (
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
    "script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'\">"
)


@dataclass(frozen=True)
class MediaReference:
    kind: str | None
    relative: PurePosixPath | None
    issue: Issue | None


@dataclass(frozen=True)
class PublishEntry:
    path: Path
    relative: Path
    is_directory: bool
    is_symlink: bool


class _PublishHTMLPolicyParser(HTMLParser):
    """Collect real CSP and external-script tags, visible text, and the embedded tree."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_head = False
        self.raw_tag: str | None = None
        self.in_tree_data = False
        self.visible_text: list[str] = []
        self.tree_data: list[str] = []
        self.csp_tags: list[tuple[str, bool]] = []
        self.has_script_source = False

    def _record_tag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        tag = tag.casefold()
        if tag == "head":
            self.in_head = True
            return
        normalized = {name.casefold(): value for name, value in attrs}
        if tag == "meta" and (normalized.get("http-equiv") or "").casefold() == (
            "content-security-policy"
        ):
            self.csp_tags.append((self.get_starttag_text() or "", self.in_head))
        elif tag == "script" and "src" in normalized:
            self.has_script_source = True

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        self._record_tag(tag, attrs)
        if tag in {"script", "style"}:
            self.raw_tag = tag
            self.in_tree_data = dict(attrs).get("id") == TREE_DATA_ID
            if self.in_tree_data:
                self.tree_data.append("")

    def handle_data(self: Self, data: str) -> None:
        if self.in_tree_data:
            self.tree_data[-1] += data
        elif self.raw_tag is None and data.strip():
            self.visible_text.append(data)

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        self._record_tag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() == "head":
            self.in_head = False
        if tag == self.raw_tag:
            self.raw_tag = None
            self.in_tree_data = False


def _issue_sort_key(issue: Issue) -> tuple[str, str, str]:
    return issue.path, issue.code, issue.message


def _walk_strings(value: object, path: str = ""):
    if isinstance(value, str):
        yield path or "/", value
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk_strings(item, f"{path}/{index}")
    elif isinstance(value, dict):
        for key in sorted(value, key=str):
            yield from _walk_strings(value[key], f"{path}/{key}")


def _luhn_valid(digits: str) -> bool:
    total = 0
    parity = len(digits) % 2
    for index, character in enumerate(digits):
        value = int(character)
        if index % 2 == parity:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _contains_financial_identifier(text: str) -> bool:
    if LABELED_FINANCIAL_RE.search(text):
        return True
    for candidate in CARD_CANDIDATE_RE.finditer(text):
        digits = re.sub(r"\D", "", candidate.group())
        if 13 <= len(digits) <= 19 and _luhn_valid(digits):
            return True
    return False


def forbidden_path_category(relative: Path | PurePosixPath) -> str | None:
    """Classify path patterns forbidden both at source and in publish/."""
    parts = tuple(part.casefold() for part in relative.parts)
    # A media file's own name is caption-like ("family-research-trip.png"), not a
    # location, so the word-token categories below skip it. Every containing
    # directory is still checked, so img/research/portrait.png stays forbidden.
    is_media_leaf = relative.suffix.casefold() in MEDIA_SUFFIXES
    category_parts = parts[:-1] if is_media_leaf and len(parts) > 1 else parts
    normalized = tuple(part.lstrip(".").replace("_", "-") for part in category_parts)
    token_sets = tuple(set(re.findall(r"[a-z0-9]+", part)) for part in normalized)

    def has_token(token: str) -> bool:
        return any(token in tokens for tokens in token_sets)

    def has_pair(first: str, second: str) -> bool:
        return any({first, second}.issubset(tokens) for tokens in token_sets)

    if any({"private", "secret", "secrets"} & tokens for tokens in token_sets):
        return "private"
    if has_token("planning"):
        return "planning"
    if has_token("research"):
        return "research"
    if any(
        {
            "browser",
            "playwright",
            "cookie",
            "cookies",
            "localstorage",
            "sessionstorage",
        }
        & tokens
        for tokens in token_sets
    ) or any(
        (
            has_pair("local", "storage"),
            has_pair("session", "storage"),
            has_pair("storage", "state"),
        )
    ):
        return "browser"
    if has_token("raw") or has_token("evidence"):
        return "raw"
    if has_token("data"):
        return "data"
    if has_token("publish"):
        return "publish"
    suffix = relative.suffix.casefold()
    if (suffix == ".json" and "tree" in relative.stem.casefold()) or suffix in {
        ".ged",
        ".gedcom",
    }:
        return "source-tree"
    return None


def detected_image_format(header: bytes) -> str | None:
    """Return the raster format identified by magic bytes."""
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    return None


def _jpeg_metadata_present(data: bytes) -> bool:
    if not data.startswith(b"\xff\xd8"):
        raise ValueError("JPEG is missing its start marker.")
    position = 2
    saw_frame = False
    saw_jfif = False
    saw_scan = False
    in_scan = False
    structural_segments = {
        0xC4,  # Huffman table
        0xCC,  # arithmetic coding table
        0xDB,  # quantization table
        0xDC,  # number of lines
        0xDD,  # restart interval
        0xDE,  # hierarchical progression
        0xDF,  # reference component expansion
    }
    frame_markers = set(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}

    for _ in range(MAX_MEDIA_STRUCTURE_ITEMS):
        if position >= len(data):
            break
        if in_scan:
            marker_start = data.find(b"\xff", position)
            if marker_start < 0:
                break
            position = marker_start
        if data[position] != 0xFF:
            raise ValueError("JPEG marker stream is malformed.")
        while position < len(data) and data[position] == 0xFF:
            position += 1
        if position >= len(data):
            break
        marker = data[position]
        position += 1

        if in_scan and marker == 0x00:
            continue
        if in_scan and 0xD0 <= marker <= 0xD7:
            continue
        in_scan = False

        if marker == 0xD9:
            if position != len(data):
                raise ValueError("JPEG has bytes after its end marker.")
            if not saw_frame or not saw_scan:
                raise ValueError("JPEG has no complete frame and scan.")
            return False
        if marker == 0xD8 or 0xD0 <= marker <= 0xD7:
            raise ValueError("JPEG contains an unexpected standalone marker.")
        if position + 2 > len(data):
            raise ValueError("JPEG segment length is truncated.")
        length = int.from_bytes(data[position : position + 2], "big")
        if length < 2 or position + length > len(data):
            raise ValueError("JPEG segment extends beyond the file.")
        payload = data[position + 2 : position + length]
        position += length

        if marker == 0xE0:
            if (
                saw_jfif
                or len(payload) != 14
                or not payload.startswith(b"JFIF\x00")
                or payload[12:14] != b"\x00\x00"
            ):
                return True
            saw_jfif = True
        elif 0xE1 <= marker <= 0xEF or marker == 0xFE:
            return True
        elif marker in frame_markers:
            saw_frame = True
        elif marker == 0xDA:
            saw_scan = True
            in_scan = True
        elif marker not in structural_segments:
            return True
    raise ValueError("JPEG has no end marker or exceeds the segment limit.")


def _png_metadata_present(data: bytes) -> bool:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("PNG signature is invalid.")
    position = 8
    first_chunk = True
    saw_idat = False
    for _ in range(MAX_MEDIA_STRUCTURE_ITEMS):
        if position + 12 > len(data):
            break
        length = int.from_bytes(data[position : position + 4], "big")
        chunk_type = data[position + 4 : position + 8]
        chunk_end = position + 12 + length
        if chunk_end > len(data):
            raise ValueError("PNG chunk extends beyond the file.")
        if first_chunk and chunk_type != b"IHDR":
            raise ValueError("PNG does not begin with IHDR.")
        if first_chunk and length != 13:
            raise ValueError("PNG IHDR length is invalid.")
        if not first_chunk and chunk_type == b"IHDR":
            raise ValueError("PNG contains more than one IHDR chunk.")
        first_chunk = False
        if chunk_type in PNG_METADATA_CHUNKS or not chunk_type[:1].isupper():
            return True
        if chunk_type not in {b"IHDR", b"PLTE", b"IDAT", b"IEND"}:
            return True
        if chunk_type == b"IDAT":
            saw_idat = True
        position = chunk_end
        if chunk_type == b"IEND":
            if length != 0 or position != len(data):
                raise ValueError("PNG has an invalid end chunk or trailing bytes.")
            if not saw_idat:
                raise ValueError("PNG has no image data chunk.")
            return False
    raise ValueError("PNG has no end chunk or exceeds the chunk limit.")


def _webp_metadata_present(data: bytes) -> bool:
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("WebP RIFF header is invalid.")
    if int.from_bytes(data[4:8], "little") + 8 != len(data):
        raise ValueError("WebP declared size does not match the file.")
    position = 12
    saw_image = False
    structural_chunks = {b"VP8 ", b"VP8L"}
    for _ in range(MAX_MEDIA_STRUCTURE_ITEMS):
        if position == len(data):
            if not saw_image:
                raise ValueError("WebP has no image chunk.")
            return False
        if position + 8 > len(data):
            break
        chunk_type = data[position : position + 4]
        length = int.from_bytes(data[position + 4 : position + 8], "little")
        payload_start = position + 8
        payload_end = payload_start + length
        padded_end = payload_end + (length % 2)
        if padded_end > len(data):
            raise ValueError("WebP chunk extends beyond the file.")
        if chunk_type in {b"ALPH", b"ANIM", b"ANMF", b"VP8X"}:
            raise ValueError("Extended WebP is not supported by the safe publication policy.")
        if chunk_type not in structural_chunks:
            return True
        if chunk_type in {b"VP8 ", b"VP8L"}:
            if saw_image:
                raise ValueError("WebP contains more than one image chunk.")
            if chunk_type == b"VP8 " and (
                length < 10 or data[payload_start + 3 : payload_start + 6] != b"\x9d\x01\x2a"
            ):
                raise ValueError("WebP VP8 frame header is invalid.")
            if chunk_type == b"VP8L" and (
                length < 5 or data[payload_start] != 0x2F
            ):
                raise ValueError("WebP VP8L frame header is invalid.")
            saw_image = True
        if length % 2 and data[payload_end] != 0:
            raise ValueError("WebP chunk padding is invalid.")
        position = padded_end
    raise ValueError("WebP exceeds the chunk limit or is truncated.")


def _gif_skip_sub_blocks(data: bytes, position: int) -> int:
    for _ in range(MAX_MEDIA_STRUCTURE_ITEMS):
        if position >= len(data):
            break
        length = data[position]
        position += 1
        if length == 0:
            return position
        if position + length > len(data):
            break
        position += length
    raise ValueError("GIF data blocks are truncated or exceed the block limit.")


def _gif_metadata_present(data: bytes) -> bool:
    if len(data) < 13 or not data.startswith((b"GIF87a", b"GIF89a")):
        raise ValueError("GIF header is invalid.")
    packed = data[10]
    position = 13
    if packed & 0x80:
        position += 3 * (2 << (packed & 0x07))
    if position > len(data):
        raise ValueError("GIF global color table is truncated.")
    saw_image = False

    for _ in range(MAX_MEDIA_STRUCTURE_ITEMS):
        if position >= len(data):
            break
        block_type = data[position]
        position += 1
        if block_type == 0x3B:
            if position != len(data):
                raise ValueError("GIF has bytes after its trailer.")
            if not saw_image:
                raise ValueError("GIF has no image block.")
            return False
        if block_type == 0x21:
            if position >= len(data):
                break
            extension_label = data[position]
            position += 1
            if extension_label != 0xF9:
                return True
            if (
                position + 6 > len(data)
                or data[position] != 4
                or data[position + 5] != 0
            ):
                raise ValueError("GIF graphic control extension is malformed.")
            position += 6
            continue
        if block_type != 0x2C or position + 9 > len(data):
            raise ValueError("GIF contains an invalid block.")
        if saw_image:
            raise ValueError("GIF contains more than one image block.")
        descriptor = data[position : position + 9]
        position += 9
        if descriptor[8] & 0x80:
            position += 3 * (2 << (descriptor[8] & 0x07))
        if position >= len(data):
            break
        position += 1  # LZW minimum code size.
        position = _gif_skip_sub_blocks(data, position)
        saw_image = True
    raise ValueError("GIF has no trailer or exceeds the block limit.")


def embedded_metadata_present(
    media_file: BinaryIO, image_format: str, file_size: int
) -> tuple[bool, str | None]:
    """Inspect one bounded, seekable raster container for embedded metadata."""
    if file_size > MAX_MEDIA_SCAN_BYTES:
        return False, f"Media exceeds the {MAX_MEDIA_SCAN_BYTES}-byte inspection limit."
    parsers = {
        "gif": _gif_metadata_present,
        "jpeg": _jpeg_metadata_present,
        "png": _png_metadata_present,
        "webp": _webp_metadata_present,
    }
    parser = parsers.get(image_format)
    if parser is None:
        return False, "Media format has no metadata-safe parser."
    try:
        media_file.seek(0)
        data = media_file.read(MAX_MEDIA_SCAN_BYTES + 1)
        if len(data) != file_size:
            return False, "Media changed or could not be read completely during inspection."
        return parser(data), None
    except (OSError, ValueError) as error:
        return False, f"Could not validate the raster container: {error}"


def inspect_image_file(path: Path) -> tuple[str | None, bool, str | None]:
    """Read image magic and metadata safely without following a final symlink."""
    descriptor: int | None = None
    try:
        descriptor = os.open(
            path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        )
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            return None, False, "Referenced media is not a regular file."
        source_file = os.fdopen(descriptor, "rb", closefd=True)
        descriptor = None
        with source_file:
            detected = detected_image_format(source_file.read(32))
            if detected is None:
                return None, False, None
            metadata_present, scan_error = embedded_metadata_present(
                source_file, detected, metadata.st_size
            )
            return detected, metadata_present, scan_error
    except (OSError, ValueError) as error:
        return None, False, f"Could not inspect referenced media: {error}"
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass


def classify_media_reference(value: str, issue_path: str) -> MediaReference:
    """Classify one sanitized, project-local raster path."""
    if not isinstance(value, str) or not value:
        return MediaReference(
            None,
            None,
            Issue("MEDIA_PATH_INVALID", issue_path, "Media path must be a non-empty string."),
        )
    if (
        "\\" in value
        or re.search(r"[%\x00-\x1f\x7f]", value)
        or re.match(r"^[A-Za-z]:[/\\]", value)
    ):
        return MediaReference(
            None,
            None,
            Issue("MEDIA_PATH_INVALID", issue_path, "NUL and Windows-style media paths are forbidden."),
        )
    if value.startswith("//") or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", value):
        return MediaReference(
            None,
            None,
            Issue(
                "MEDIA_EXTERNAL_FORBIDDEN",
                issue_path,
                "Published photos must use a sanitized local img/ raster derivative.",
            ),
        )

    segments = value.split("/")
    if value.startswith("/") or any(segment in {"", ".", ".."} for segment in segments):
        return MediaReference(
            None,
            None,
            Issue("MEDIA_PATH_INVALID", issue_path, "Media path traversal is forbidden."),
        )
    try:
        relative = PurePosixPath(value)
    except (TypeError, ValueError, OSError) as error:
        return MediaReference(
            None,
            None,
            Issue("MEDIA_PATH_INVALID", issue_path, f"Media path is invalid: {error}"),
        )
    if len(relative.parts) < 2 or relative.parts[0] != "img":
        return MediaReference(
            None,
            None,
            Issue(
                "MEDIA_PATH_FORBIDDEN",
                issue_path,
                "Published photos must be sanitized derivatives under img/.",
            ),
        )
    if forbidden_path_category(relative) is not None:
        return MediaReference(
            None,
            None,
            Issue("MEDIA_PATH_FORBIDDEN", issue_path, "Media path enters a forbidden source area."),
        )
    if relative.suffix.casefold() not in MEDIA_SUFFIXES:
        return MediaReference(
            None,
            None,
            Issue(
                "MEDIA_TYPE_FORBIDDEN",
                issue_path,
                "Local media must be PNG, JPEG, GIF, or WebP.",
            ),
        )
    return MediaReference("local", relative, None)


def public_person_ids(data: dict) -> set[str]:
    """Person ids with at least one entry marked privacy public, order-independent.

    A duplicate id must never lose its public status just because a later (or
    earlier) entry under the same id omits or contradicts it, so this is a
    membership test ("any entry says public"), not a last-write-wins lookup.
    """
    people = data.get("people", [])
    if not isinstance(people, list):
        return set()
    return {
        person.get("id")
        for person in people
        if isinstance(person, dict) and person.get("privacy") == "public"
    }


def proven_deaths(data: dict, *, aliases: bool = False) -> tuple[tuple[str, int | None], ...]:
    """Names of the public people who have a death event, with the year when it is known."""
    people = data.get("people", [])
    deaths: list[tuple[str, int | None]] = []
    for person in people if isinstance(people, list) else []:
        if not isinstance(person, dict) or person.get("privacy") != "public":
            continue
        name, death = person.get("name"), person.get("death")
        if not isinstance(name, str) or not name.strip() or not isinstance(death, dict):
            continue
        year = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", str(death.get("date", "")))
        others = person.get("aliases") if aliases else None
        known = [name, *(other for other in others if isinstance(other, str))] if isinstance(others, list) else [name]
        deaths.extend((each, int(year.group()) if year else None) for each in known)
    return tuple(deaths)


def text_issues(data: dict, *, today: int, issue_path: str | None = None) -> list[Issue]:
    """Scan every string of a tree; issue_path replaces the string's own path when given."""
    deceased = proven_deaths(data)
    issues: list[Issue] = []
    for path, text in _walk_strings(data):
        reported = issue_path or path
        for code, pattern, message in SENSITIVE_PATTERNS:
            if pattern.search(text):
                issues.append(Issue(code, reported, message))
        if _contains_financial_identifier(text):
            issues.append(
                Issue(
                    "PRIVACY_FINANCIAL",
                    reported,
                    "Possible financial identifier must not be published.",
                )
            )
        key = path.rsplit("/", 1)[-1]
        if key in IDENTIFIER_KEYS:
            for code, pattern, message in MARKUP_PATTERNS:
                if pattern.search(text):
                    issues.append(Issue(code, reported, message))
            continue
        for code, message in text_findings(
            text,
            today=today,
            narrative=key not in LABEL_KEYS and not path.startswith("/sources/"),
            deceased=deceased,
        ):
            issues.append(Issue(code, reported, message))
    return issues


def _by_sentence(path: str, found: list[tuple[str, str]]) -> list[tuple[str, str, list[str]]]:
    """Group (item, sentence) pairs from one string, keeping the order and dropping repeats."""
    sentences: dict[str, list[str]] = {}
    for item, sentence in found:
        if item not in sentences.setdefault(sentence, []):
            sentences[sentence].append(item)
    return [(path, sentence, items) for sentence, items in sentences.items()]


def names_to_confirm(data: dict) -> list[tuple[str, str, list[str]]]:
    """Path, sentence, and names for every person in public text whom the tree does not prove dead."""
    deceased = proven_deaths(data, aliases=True)
    strings = [(path, path.rsplit("/", 1)[-1], text) for path, text in _walk_strings(data)]
    places = " | ".join(text for _, key, text in strings if key == "place")
    return [
        entry
        for path, key, text in strings
        if key not in IDENTIFIER_KEYS and key not in LABEL_KEYS
        for entry in _by_sentence(path, named_people(text, deceased=deceased, places=places))
    ]


def details_to_confirm(data: dict, *, today: int | None = None) -> list[tuple[str, str, list[str]]]:
    """Path, sentence, and items for every long number, address, or handle outside the source records."""
    year = today if today is not None else date.today().year
    strings = [(path, path.rsplit("/", 1)[-1], text) for path, text in _walk_strings(data)]
    record_ids = {text for _, key, text in strings if key == "id"}
    return [
        entry
        for path, key, text in strings
        if key not in IDENTIFIER_KEYS | LABEL_KEYS and text not in record_ids and not path.startswith("/sources/")
        for entry in _by_sentence(path, contact_details(text, today=year))
    ]


def people_by_source(data: dict) -> dict[str, set[str]]:
    """Return the people each source explicitly supports."""
    source_people_supports: dict[str, set[str]] = {}
    sources = data.get("sources", [])
    if isinstance(sources, list):
        for source in sources:
            if not isinstance(source, dict) or not isinstance(source.get("id"), str):
                continue
            supports_people = source.get("supports_people", [])
            if not isinstance(supports_people, list):
                # A malformed list supports nobody; skipping it instead would
                # leave a duplicate entry's claim standing unintersected.
                supports_people = ()
            source_id = source["id"]
            entry = {person_id for person_id in supports_people if isinstance(person_id, str)}
            # Duplicate ids must never widen a support claim: unioning the
            # entries lets a forged duplicate smuggle death evidence for a
            # person the real source never supported. Intersecting keeps only
            # what every entry under that id agrees on, in any order.
            if source_id in source_people_supports:
                source_people_supports[source_id] &= entry
            else:
                source_people_supports[source_id] = entry
    return source_people_supports


def proves_death(person: dict, source_people_supports: dict[str, set[str]]) -> bool:
    """Say whether a person has a death at primary or secondary confidence, cited to a source that supports them."""
    person_id = person.get("id")
    death = person.get("death")
    death_citations = death.get("citations") if isinstance(death, dict) else None
    return (
        isinstance(person_id, str)
        and isinstance(death, dict)
        and isinstance(death.get("confidence"), str)
        and death.get("confidence") in {"primary", "secondary"}
        and isinstance(death_citations, list)
        and any(
            isinstance(source_id, str)
            and person_id in source_people_supports.get(source_id, set())
            for source_id in death_citations
        )
    )


def scan_tree(data: dict, *, today: int | None = None) -> list[Issue]:
    """Return publication-privacy issues for a decoded tree, as of the given year."""
    if not isinstance(data, dict):
        return [Issue("ROOT_TYPE_INVALID", "/", "Tree root must be an object.")]

    issues: list[Issue] = []
    source_people_supports = people_by_source(data)
    people = data.get("people", [])
    if isinstance(people, list):
        for index, person in enumerate(people):
            if not isinstance(person, dict):
                continue
            privacy = person.get("privacy", "living")
            if "privacy" not in person:
                issues.append(
                    Issue(
                        "PERSON_PRIVACY_DEFAULT_LIVING",
                        f"/people/{index}/privacy",
                        "Missing privacy tier defaults to living.",
                    )
                )
            if privacy != "public":
                issues.append(
                    Issue(
                        "PERSON_NOT_PUBLISHABLE",
                        f"/people/{index}/privacy",
                        "Only people explicitly marked public may be published.",
                    )
                )
            else:
                if not proves_death(person, source_people_supports):
                    issues.append(
                        Issue(
                            "PUBLIC_PERSON_WITHOUT_DEATH_EVIDENCE",
                            f"/people/{index}/death",
                            "A public person requires a non-hypothesis death event cited to a "
                            "source that supports that person.",
                        )
                    )

    issues.extend(text_issues(data, today=today or date.today().year))

    photos = data.get("photos", {})
    if isinstance(photos, dict):
        public_ids = public_person_ids(data)
        for owner_id in sorted(photos, key=str):
            owner_photos = photos[owner_id]
            if not isinstance(owner_photos, list):
                continue
            for index, photo in enumerate(owner_photos):
                if not isinstance(photo, dict):
                    continue
                if owner_id in public_ids:
                    publication_rights = photo.get("publication_rights")
                    rights_status = (
                        publication_rights.get("status")
                        if isinstance(publication_rights, dict)
                        else None
                    )
                    if not (
                        isinstance(rights_status, str)
                        and rights_status in CLEARED_PHOTO_RIGHTS
                    ):
                        issues.append(
                            Issue(
                                "PHOTO_RIGHTS_NOT_CLEARED",
                                f"/photos/{owner_id}/{index}/publication_rights/status",
                                "A public photo requires cleared publication rights.",
                            )
                        )
                if not isinstance(photo.get("path"), str):
                    continue
                issue_path = f"/photos/{owner_id}/{index}/path"
                reference = classify_media_reference(photo["path"], issue_path)
                if reference.issue is not None:
                    issues.append(reference.issue)

    return sorted(set(issues), key=_issue_sort_key)


def public_local_media_paths(data: dict) -> tuple[set[Path], list[Issue]]:
    """Derive exact local publish media paths owned by explicitly public people."""
    if not isinstance(data, dict):
        return set(), [Issue("ROOT_TYPE_INVALID", "/", "Tree root must be an object.")]
    public_ids = public_person_ids(data)
    paths: set[Path] = set()
    issues: list[Issue] = []
    photos = data.get("photos", {})
    if not isinstance(photos, dict):
        return paths, issues
    for owner_id in sorted(photos, key=str):
        items = photos[owner_id]
        if owner_id not in public_ids or not isinstance(items, list):
            continue
        for index, photo in enumerate(items):
            if not isinstance(photo, dict) or not isinstance(photo.get("path"), str):
                continue
            issue_path = f"/photos/{owner_id}/{index}/path"
            reference = classify_media_reference(photo["path"], issue_path)
            if reference.issue is not None:
                issues.append(reference.issue)
            elif reference.kind == "local" and reference.relative is not None:
                paths.add(Path(*reference.relative.parts))
    return paths, sorted(set(issues), key=_issue_sort_key)


def publish_artifact_issue(relative: Path, is_directory: bool) -> Issue | None:
    path = "/publish/" + relative.as_posix()
    category = forbidden_path_category(relative)
    if category == "planning":
        return Issue("PUBLISH_PLANNING_ARTIFACT", path, "Planning files are forbidden in publish/.")
    if category == "research":
        return Issue("PUBLISH_RESEARCH_ARTIFACT", path, "Research files are forbidden in publish/.")
    if category == "browser":
        return Issue("PUBLISH_BROWSER_STATE", path, "Browser state is forbidden in publish/.")
    if category == "raw":
        return Issue("PUBLISH_RAW_EVIDENCE", path, "Raw evidence is forbidden in publish/.")
    if category in {"data", "source-tree"}:
        return Issue("PUBLISH_SOURCE_TREE", path, "Source tree files are forbidden in publish/.")
    if category == "private":
        return Issue("PUBLISH_PRIVATE_ARTIFACT", path, "Private artifacts are forbidden in publish/.")
    if category == "publish":
        return Issue("PUBLISH_FORBIDDEN_PATH", path, "Nested publish paths are forbidden.")
    if is_directory:
        return None
    is_img_raster = (
        len(relative.parts) >= 2
        and relative.parts[0] == "img"
        and relative.suffix.casefold() in MEDIA_SUFFIXES
    )
    if relative.as_posix() == "index.html" or is_img_raster:
        return None
    return Issue(
        "PUBLISH_FILE_NOT_ALLOWLISTED",
        path,
        "Publish files must be generated index.html or allowlisted local raster media.",
    )


def publish_entries(publish_dir: Path) -> tuple[list[PublishEntry], list[Issue]]:
    """List publish entries without following directory or file symlinks."""
    entries: list[PublishEntry] = []
    issues: list[Issue] = []

    def record_walk_error(error: OSError) -> None:
        issue_path = "/publish"
        if error.filename:
            try:
                relative = Path(error.filename).relative_to(publish_dir)
                issue_path += "/" + relative.as_posix()
            except ValueError:
                pass
        issues.append(
            Issue(
                "PUBLISH_READ_ERROR",
                issue_path,
                f"Could not inspect publish directory: {error}",
            )
        )

    try:
        for directory, directory_names, file_names in os.walk(
            publish_dir, topdown=True, onerror=record_walk_error, followlinks=False
        ):
            directory_path = Path(directory)
            directory_names.sort()
            file_names.sort()
            for name in tuple(directory_names):
                path = directory_path / name
                relative = path.relative_to(publish_dir)
                try:
                    mode = path.lstat().st_mode
                except OSError as error:
                    issues.append(
                        Issue(
                            "PUBLISH_READ_ERROR",
                            "/publish/" + relative.as_posix(),
                            f"Could not inspect publish entry: {error}",
                        )
                    )
                    directory_names.remove(name)
                    continue
                is_symlink = stat.S_ISLNK(mode)
                entries.append(PublishEntry(path, relative, stat.S_ISDIR(mode), is_symlink))
                if is_symlink or not stat.S_ISDIR(mode):
                    directory_names.remove(name)
            for name in file_names:
                path = directory_path / name
                relative = path.relative_to(publish_dir)
                try:
                    mode = path.lstat().st_mode
                except OSError as error:
                    issues.append(
                        Issue(
                            "PUBLISH_READ_ERROR",
                            "/publish/" + relative.as_posix(),
                            f"Could not inspect publish entry: {error}",
                        )
                    )
                    continue
                entries.append(
                    PublishEntry(path, relative, stat.S_ISDIR(mode), stat.S_ISLNK(mode))
                )
    except OSError as error:
        issues.append(
            Issue("PUBLISH_READ_ERROR", "/publish", f"Could not inspect publish directory: {error}")
        )
    return sorted(entries, key=lambda entry: entry.relative.as_posix()), sorted(
        issues, key=_issue_sort_key
    )


def scan_publish_index(index_path: Path, issue_path: str) -> list[Issue]:
    """Bounded-scan the generated standalone viewer as strict UTF-8."""
    descriptor: int | None = None
    try:
        descriptor = os.open(
            index_path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        )
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("Generated index is not a regular file.")
        if metadata.st_size > MAX_PUBLISH_INDEX_BYTES:
            raise ValueError(
                f"Generated index exceeds the {MAX_PUBLISH_INDEX_BYTES}-byte scan limit."
            )
        source_file = os.fdopen(descriptor, "rb", closefd=True)
        descriptor = None
        with source_file:
            content = source_file.read(MAX_PUBLISH_INDEX_BYTES + 1)
        if len(content) != metadata.st_size:
            raise ValueError(
                "Generated index changed or could not be read completely during inspection."
            )
        text = content.decode("utf-8")
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return [
            Issue(
                "PUBLISH_INDEX_SCAN_ERROR",
                issue_path,
                f"Could not safely inspect generated index.html: {error}",
            )
        ]
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass

    issues: list[Issue] = []
    markup = TREE_DATA_RE.sub(" ", text)
    for code, pattern, message in (*SENSITIVE_PATTERNS, *MARKUP_PATTERNS):
        if pattern.search(markup):
            issues.append(Issue(code, issue_path, message))
    if _contains_financial_identifier(markup):
        issues.append(
            Issue(
                "PRIVACY_FINANCIAL",
                issue_path,
                "Possible financial identifier must not be published.",
            )
        )

    parser = _PublishHTMLPolicyParser()
    try:
        parser.feed(text)
        parser.close()
    except (AssertionError, ValueError) as error:
        issues.append(
            Issue(
                "PUBLISH_INDEX_SCAN_ERROR",
                issue_path,
                f"Could not parse generated index.html: {error}",
            )
        )
        return sorted(set(issues), key=_issue_sort_key)

    today = date.today().year
    for visible in parser.visible_text:
        for code, message in text_findings(visible, today=today):
            issues.append(Issue(code, issue_path, message))
    for embedded in parser.tree_data:
        try:
            tree = json.loads(embedded)
        except (ValueError, RecursionError):
            tree = None
        if isinstance(tree, dict):
            issues.extend(text_issues(tree, today=today, issue_path=issue_path))
        else:
            issues.append(
                Issue(
                    "PUBLISH_INDEX_SCAN_ERROR",
                    issue_path,
                    "Could not read the tree embedded in generated index.html.",
                )
            )

    if parser.csp_tags != [(CANONICAL_CSP_META, True)]:
        issues.append(
            Issue(
                "PUBLISH_CSP_INVALID",
                issue_path,
                "Generated index.html must contain exactly one unaltered publication CSP in head.",
            )
        )
    if parser.has_script_source:
        issues.append(
            Issue(
                "PUBLISH_SCRIPT_SRC_FORBIDDEN",
                issue_path,
                "Generated index.html must not load scripts from separate resources.",
            )
        )
    return sorted(set(issues), key=_issue_sort_key)


def scan_publish_dir(
    publish_dir: Path, *, allowed_media: set[Path] | None = None
) -> list[Issue]:
    """Scan publish/, optionally enforcing exact tree-derived raster provenance."""
    publish_dir = Path(publish_dir)
    if publish_dir.is_symlink():
        return [Issue("PUBLISH_SYMLINK", "/publish", "publish/ must not be a symlink.")]
    if not publish_dir.exists():
        if allowed_media is None:
            return []
        expected = {Path("index.html"), *(Path(path) for path in allowed_media)}
        return [
            Issue(
                "PUBLISH_FILE_MISSING",
                "/publish/" + missing.as_posix(),
                "Tree-referenced public media is missing from publish/.",
            )
            for missing in sorted(expected, key=lambda item: item.as_posix())
        ]
    if not publish_dir.is_dir():
        return [Issue("PUBLISH_PATH_INVALID", "/publish", "Publish path must be a directory.")]

    entries, issues = publish_entries(publish_dir)
    actual_regular_files: set[Path] = set()
    exact_media = {Path(path) for path in allowed_media} if allowed_media is not None else None
    for entry in entries:
        path = "/publish/" + entry.relative.as_posix()
        if entry.is_symlink:
            issues.append(Issue("PUBLISH_SYMLINK", path, "Symlinks are forbidden in publish/."))
        artifact_issue = publish_artifact_issue(entry.relative, entry.is_directory)
        if artifact_issue is not None:
            issues.append(artifact_issue)
        if entry.is_directory or entry.is_symlink:
            continue
        try:
            mode = entry.path.lstat().st_mode
        except OSError as error:
            issues.append(Issue("PUBLISH_READ_ERROR", path, f"Could not inspect publish file: {error}"))
            continue
        if not stat.S_ISREG(mode):
            issues.append(
                Issue(
                    "PUBLISH_SPECIAL_FILE",
                    path,
                    "Special files are forbidden in publish/ and were not opened.",
                )
            )
            continue
        actual_regular_files.add(entry.relative)
        if entry.relative == Path("index.html"):
            issues.extend(scan_publish_index(entry.path, path))
            continue
        if exact_media is None or entry.relative.suffix.casefold() not in MEDIA_SUFFIXES:
            continue
        if entry.relative not in exact_media:
            issues.append(
                Issue(
                    "PUBLISH_FILE_NOT_REFERENCED",
                    path,
                    "Raster is not referenced by an explicitly public person in the tree.",
                )
            )
            continue
        detected, metadata_present, read_error = inspect_image_file(entry.path)
        if read_error is not None:
            issues.append(Issue("PUBLISH_MEDIA_SCAN_ERROR", path, read_error))
        elif detected != IMAGE_FORMAT_BY_SUFFIX[entry.relative.suffix.casefold()]:
            issues.append(
                Issue(
                    "PUBLISH_MEDIA_CONTENT_MISMATCH",
                    path,
                    "Published media content does not match its raster extension.",
                )
            )
        elif metadata_present:
            issues.append(
                Issue(
                    "MEDIA_METADATA_PRESENT",
                    path,
                    "Published media contains embedded metadata; use a sanitized derivative.",
                )
            )
    if exact_media is not None:
        expected_files = exact_media | {Path("index.html")}
        for missing in sorted(
            expected_files - actual_regular_files, key=lambda item: item.as_posix()
        ):
            issues.append(
                Issue(
                    "PUBLISH_FILE_MISSING",
                    "/publish/" + missing.as_posix(),
                    "Tree-referenced public media is missing from publish/.",
                )
            )
    return sorted(set(issues), key=_issue_sort_key)


def _read_tree(path: Path) -> tuple[dict | None, list[Issue]]:
    try:
        with path.open(encoding="utf-8") as tree_file:
            data = json.load(tree_file)
    except FileNotFoundError:
        return None, [Issue("FILE_NOT_FOUND", "/", f"Tree file not found: {path}")]
    except json.JSONDecodeError as error:
        return None, [Issue("INVALID_JSON", "/", f"Invalid JSON at line {error.lineno}: {error.msg}")]
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return None, [Issue("FILE_READ_ERROR", "/", f"Could not read tree file: {error}")]
    if not isinstance(data, dict):
        return None, [Issue("ROOT_TYPE_INVALID", "/", "Tree root must be an object.")]
    return data, []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path, help="tree JSON file")
    parser.add_argument("--publish-dir", type=Path, help="existing publish directory to inspect")
    parser.add_argument(
        "--names",
        action="store_true",
        help="list people the tree does not show as dead, and possible contact details, then stop",
    )
    parser.add_argument(
        "--leave-out-living",
        action="store_true",
        help="check the copy of the tree that bundle.py --leave-out-living would publish",
    )
    args = parser.parse_args()

    data, issues = _read_tree(args.tree)
    places: dict[str, str] = {}
    if args.leave_out_living and data is not None:
        from public_tree import named_places, own_issues, own_path, published_copy  # noqa: PLC0415 - it builds on this module

        whole = data
        data, copy_issues, places = published_copy(whole)
        issues.extend(copy_issues)
    if args.names and data is not None:
        for title, listed in (
            ("Names to confirm", names_to_confirm(data)),
            ("Contact details to confirm", details_to_confirm(data)),
        ):
            print(f"{title}: {len({item for *_, items in listed for item in items})}")
            for path, sentence, items in listed:
                print(f"{', '.join(items)}\n  {own_path(path, places) if places else path}: {sentence}")
        if args.leave_out_living:
            left = named_places(whole, data)
            print(f"Places that hold a word from the name of someone left out: {len(left)}")
            for path, around, words in left:
                print(f"{', '.join(words)}\n  {own_path(path, places)}: {around}")
        for issue in issues:
            print(f"{issue.code} {issue.path}: {issue.message}")
        return 1 if issues else 0
    allowed_media: set[Path] | None = None
    if data is not None:
        found = scan_tree(data)
        allowed_media, media_issues = public_local_media_paths(data)
        found.extend(media_issues)
        issues.extend(own_issues(found, places) if places else found)
    if args.publish_dir is not None:
        issues.extend(scan_publish_dir(args.publish_dir, allowed_media=allowed_media))
    issues = sorted(set(issues), key=_issue_sort_key)

    if issues:
        for issue in issues:
            print(f"{issue.code} {issue.path}: {issue.message}")
    else:
        print("Privacy scan passed.")
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
