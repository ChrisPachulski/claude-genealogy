import copy
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from typing import Self


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
SCRIPTS = ROOT / "plugins" / "genealogy" / "scripts"
SCRIPT = SCRIPTS / "privacy_scan.py"
sys.path.insert(0, str(SCRIPTS))

from privacy_scan import (
    _gif_metadata_present,
    details_to_confirm,
    names_to_confirm,
    public_local_media_paths,
    public_person_ids,
    scan_publish_dir,
    scan_tree,
)
from tree_validate import Issue


PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
JPEG_BYTES = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9"
    "PDkzODdASFxOQERXRTc4UG1RV19iZ2hnPk1xeXBkeFxlZ2P/wAALCAABAAEBAREA/8QAFAAB"
    "AAAAAAAAAAAAAAAAAAAAB//EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AQH//2Q=="
)


def jpeg_with_segment(marker: bytes, payload: bytes) -> bytes:
    return (
        JPEG_BYTES[:-2]
        + marker
        + (len(payload) + 2).to_bytes(2, "big")
        + payload
        + JPEG_BYTES[-2:]
    )


def png_with_chunk(chunk_type: bytes, payload: bytes) -> bytes:
    chunk = (
        len(payload).to_bytes(4, "big")
        + chunk_type
        + payload
        + (zlib.crc32(chunk_type + payload) & 0xFFFFFFFF).to_bytes(4, "big")
    )
    return PNG_BYTES[:-12] + chunk + PNG_BYTES[-12:]


def webp_with_chunk(chunk_type: bytes, payload: bytes) -> bytes:
    chunk = chunk_type + len(payload).to_bytes(4, "little") + payload
    if len(payload) % 2:
        chunk += b"\x00"
    body = b"WEBP" + chunk
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def webp_with_chunks(*chunks: bytes) -> bytes:
    body = b"WEBP" + b"".join(chunks)
    return b"RIFF" + len(body).to_bytes(4, "little") + body


GIF_BYTES = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==")
WEBP_BYTES = base64.b64decode("UklGRiQAAABXRUJQVlA4IBgAAAAwAQCdASoBAAEAAUAmJaQAA3AA/vz0AAA=")
WEBP_LOSSLESS_BYTES = base64.b64decode("UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==")
CANONICAL_CSP_META = (
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
    "script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'\">"
)
SAFE_INDEX_HTML = (
    '<!doctype html><html><head><meta charset="utf-8">' + CANONICAL_CSP_META + "</head>"
)


def load_fixture(name: str) -> dict:
    with (FIXTURES / name).open(encoding="utf-8") as fixture:
        return json.load(fixture)


class PrivacyScanTests(unittest.TestCase):
    def test_public_synthetic_tree_has_no_privacy_issues(self) -> None:
        self.assertEqual(scan_tree(load_fixture("valid-tree.json")), [])

    def test_living_contact_fixture_detects_every_sensitive_class(self) -> None:
        issues = scan_tree(load_fixture("living-contact.json"))

        self.assertTrue(all(isinstance(issue, Issue) for issue in issues))
        self.assertTrue(
            {
                "PERSON_NOT_PUBLISHABLE",
                "PRIVACY_EMAIL",
                "PRIVACY_PHONE",
                "PRIVACY_STREET_ADDRESS",
                "PRIVACY_FINANCIAL",
                "MEDIA_EXTERNAL_FORBIDDEN",
            }.issubset({issue.code for issue in issues})
        )

    def test_missing_privacy_tier_defaults_to_living(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["people"][0].pop("privacy")

        issues = scan_tree(tree)

        self.assertIn(
            ("PERSON_PRIVACY_DEFAULT_LIVING", "/people/0/privacy"),
            {(issue.code, issue.path) for issue in issues},
        )
        self.assertIn("PERSON_NOT_PUBLISHABLE", {issue.code for issue in issues})

    def test_public_tier_does_not_override_missing_death_evidence(self) -> None:
        cases = (
            ("missing death", lambda tree: tree["people"][0].pop("death")),
            (
                "uncited death",
                lambda tree: tree["people"][0]["death"].update({"citations": []}),
            ),
            (
                "unknown death source",
                lambda tree: tree["people"][0]["death"].update(
                    {"citations": ["source-missing"]}
                ),
            ),
            (
                "hypothesis death",
                lambda tree: tree["people"][0]["death"].update(
                    {"confidence": "hypothesis"}
                ),
            ),
            (
                "source supports another person",
                lambda tree: tree["sources"][0].update(
                    {"supports_people": ["person-blair"]}
                ),
            ),
        )
        for label, mutate in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                mutate(tree)

                issues = scan_tree(tree)

                self.assertIn(
                    "PUBLIC_PERSON_WITHOUT_DEATH_EVIDENCE",
                    {issue.code for issue in issues},
                )

    def test_operational_secrets_browser_state_and_machine_paths_are_rejected(self) -> None:
        local_home = "/" + "Users/example/Library/Application Support/Browser/Profile/source.pdf"
        windows_home = "C:" + "\\Users\\example\\Browser\\Profile\\source.pdf"
        cases = (
            ("file:" + "//" + local_home, "PRIVACY_LOCAL_FILE_URL"),
            (local_home, "PRIVACY_MACHINE_PATH"),
            (windows_home, "PRIVACY_MACHINE_PATH"),
            ("https://user:" + "fictional-secret@example.test/source", "PRIVACY_CREDENTIAL"),
            ("https://example.test/source?" + "access_token=fictional-secret", "PRIVACY_CREDENTIAL"),
            ("Cook" + "ie: sessionid=fictional-secret", "PRIVACY_CREDENTIAL"),
            ("session " + "token: fictional-secret", "PRIVACY_CREDENTIAL"),
            ("browser profile: Default", "PRIVACY_BROWSER_STATE"),
        )
        for value, expected_code in cases:
            with self.subTest(value=value):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["sources"][0]["notes"] = value

                issues = scan_tree(tree)

                self.assertIn(expected_code, {issue.code for issue in issues})

    def test_known_shape_credentials_and_signed_urls_are_rejected(self) -> None:
        github_token = "gh" + "p_" + "A" * 32
        aws_access_id = "AK" + "IA" + "B" * 16
        private_key_header = "-----BEGIN " + "PRIVATE KEY-----"
        jwt = ".".join(
            (
                "ey" + "JhbGciOiJIUzI1NiJ9",
                "ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0",
                "fictional-signature",
            )
        )
        signed_urls = (
            "https://example.test/file?" + "token=fictional-token",
            "https://example.test/file?" + "signature=fictional-signature",
            "https://example.test/file?" + "sig=fictional-signature",
            "https://example.test/file?X-Amz-" + "Signature=fictional-signature",
        )
        for value in (github_token, aws_access_id, private_key_header, jwt, *signed_urls):
            with self.subTest(value=value):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["sources"][0]["notes"] = value

                self.assertIn(
                    "PRIVACY_CREDENTIAL",
                    {issue.code for issue in scan_tree(tree)},
                )

    def test_public_photo_requires_cleared_publication_rights(self) -> None:
        for publication_rights in (
            None,
            {"status": "unknown"},
            {"status": "restricted"},
        ):
            with self.subTest(publication_rights=publication_rights):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                photo = tree["photos"]["person-alex"][0]
                if publication_rights is None:
                    photo.pop("publication_rights", None)
                else:
                    photo["publication_rights"] = publication_rights

                self.assertIn(
                    "PHOTO_RIGHTS_NOT_CLEARED",
                    {issue.code for issue in scan_tree(tree)},
                )

    def test_duplicate_person_id_keeps_the_public_photo_rights_gate(self) -> None:
        public_person = {
            "id": "person-alex",
            "name": "Alex Example",
            "privacy": "public",
            "death": {
                "date": "1970-02-03",
                "confidence": "primary",
                "citations": ["source-birth-register"],
            },
        }
        living_person = {"id": "person-alex", "name": "Alex Example", "privacy": "living"}
        for label, people in (
            ("public first", [public_person, living_person]),
            ("public second", [living_person, public_person]),
        ):
            with self.subTest(label=label):
                tree = {
                    "people": copy.deepcopy(people),
                    "photos": {
                        "person-alex": [
                            {
                                "id": "photo-alex",
                                "path": "img/alex-example.png",
                                "publication_rights": {"status": "restricted"},
                            }
                        ]
                    },
                    "sources": [
                        {
                            "id": "source-birth-register",
                            "supports_people": ["person-alex"],
                        }
                    ],
                }

                issues = scan_tree(tree)

                self.assertIn(
                    (
                        "PHOTO_RIGHTS_NOT_CLEARED",
                        "/photos/person-alex/0/publication_rights/status",
                    ),
                    {(issue.code, issue.path) for issue in issues},
                )
                self.assertNotIn(
                    "PUBLIC_PERSON_WITHOUT_DEATH_EVIDENCE",
                    {issue.code for issue in issues},
                )

    def test_duplicate_source_id_cannot_smuggle_death_evidence_support(self) -> None:
        for label, order in (("forged entry first", True), ("forged entry second", False)):
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                real_source = tree["sources"][0]
                self.assertEqual(real_source["id"], "source-birth-register")
                # The real entry never supports person-alex; the forged
                # duplicate claims it does.
                real_source["supports_people"] = ["person-blair"]
                forged_source = copy.deepcopy(real_source)
                forged_source["supports_people"] = ["person-alex", "person-blair"]
                tree["sources"] = (
                    [forged_source, real_source] if order else [real_source, forged_source]
                )

                codes_by_path = {(issue.code, issue.path) for issue in scan_tree(tree)}

                self.assertIn(
                    ("PUBLIC_PERSON_WITHOUT_DEATH_EVIDENCE", "/people/0/death"),
                    codes_by_path,
                )
                # person-blair is supported by both entries, so intersecting
                # must not strip support the duplicate genuinely agrees on.
                self.assertNotIn(
                    ("PUBLIC_PERSON_WITHOUT_DEATH_EVIDENCE", "/people/1/death"),
                    codes_by_path,
                )

    def test_malformed_supports_people_entry_fails_closed_against_a_twin(self) -> None:
        for label, malformed in (("null", None), ("string", "person-alex")):
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                broken_source = copy.deepcopy(tree["sources"][0])
                broken_source["supports_people"] = malformed
                tree["sources"].append(broken_source)

                self.assertIn(
                    ("PUBLIC_PERSON_WITHOUT_DEATH_EVIDENCE", "/people/0/death"),
                    {(issue.code, issue.path) for issue in scan_tree(tree)},
                )

    def test_unhashable_publication_rights_status_fails_closed(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["photos"]["person-alex"][0]["publication_rights"]["status"] = []

        issues = scan_tree(tree)

        self.assertTrue(all(isinstance(issue, Issue) for issue in issues))
        self.assertIn(
            "PHOTO_RIGHTS_NOT_CLEARED",
            {issue.code for issue in issues},
        )

    def test_percent_encoded_media_path_is_rejected_but_plain_space_is_accepted(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["photos"]["person-alex"][0]["path"] = "img/a%20b.jpg"
        self.assertIn(
            "MEDIA_PATH_INVALID",
            {issue.code for issue in scan_tree(tree)},
        )

        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["photos"]["person-alex"][0]["path"] = "img/a b.jpg"
        self.assertNotIn(
            "MEDIA_PATH_INVALID",
            {issue.code for issue in scan_tree(tree)},
        )

    def test_publish_directory_rejects_non_allowlisted_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            (publish_dir / "index.html").write_text(SAFE_INDEX_HTML, encoding="utf-8")
            (publish_dir / "tree.json").write_text("{}", encoding="utf-8")
            (publish_dir / "raw-evidence.pdf").write_bytes(b"private")
            (publish_dir / "browser-state.json").write_text("{}", encoding="utf-8")
            (publish_dir / "private-notes.txt").write_text("private", encoding="utf-8")
            (publish_dir / "research").mkdir()
            (publish_dir / "research" / "notes.md").write_text("private", encoding="utf-8")
            (publish_dir / ".planning").mkdir()
            (publish_dir / ".planning" / "plan.md").write_text("private", encoding="utf-8")

            issues = scan_publish_dir(publish_dir)

        self.assertEqual(issues, sorted(issues, key=lambda item: (item.path, item.code)))
        self.assertIn("PUBLISH_SOURCE_TREE", {issue.code for issue in issues})
        self.assertIn("PUBLISH_RAW_EVIDENCE", {issue.code for issue in issues})
        self.assertIn("PUBLISH_BROWSER_STATE", {issue.code for issue in issues})
        self.assertIn("PUBLISH_PRIVATE_ARTIFACT", {issue.code for issue in issues})
        self.assertIn("PUBLISH_RESEARCH_ARTIFACT", {issue.code for issue in issues})
        self.assertIn("PUBLISH_PLANNING_ARTIFACT", {issue.code for issue in issues})

    def test_publish_index_content_scan_rejects_private_text_and_script_sources(self) -> None:
        email = "hidden" + "@example.test"
        machine_path = "/" + "Users/example/Library/Application Support/Browser/Profile/source.pdf"
        credential = "Cook" + "ie: sessionid=fictional-secret"
        hostile_index = (
            SAFE_INDEX_HTML
            + f"<p>{email}</p>"
            + f"<p>{machine_path}</p>"
            + f"<p>{credential}</p>"
            + '<script src="https://cdn.example.test/tracker.js"></script>'
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            (publish_dir / "index.html").write_text(hostile_index, encoding="utf-8")

            issues = scan_publish_dir(publish_dir)

        self.assertTrue(
            {
                "PRIVACY_EMAIL",
                "PRIVACY_MACHINE_PATH",
                "PRIVACY_BROWSER_STATE",
                "PRIVACY_CREDENTIAL",
                "PUBLISH_SCRIPT_SRC_FORBIDDEN",
            }
            <= {issue.code for issue in issues}
        )

    def test_publish_index_allows_ordinary_citation_urls(self) -> None:
        citation = '<a href="https://archives.example.test/home/catalog">Source</a>'
        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            (publish_dir / "index.html").write_text(
                SAFE_INDEX_HTML + citation, encoding="utf-8"
            )

            issues = scan_publish_dir(publish_dir)

        self.assertNotIn("PRIVACY_MACHINE_PATH", {issue.code for issue in issues})
        self.assertNotIn("PUBLISH_SCRIPT_SRC_FORBIDDEN", {issue.code for issue in issues})

    def test_publish_index_requires_exact_csp_and_bounded_utf8_text(self) -> None:
        cases = (
            ("missing", "<!doctype html>"),
            (
                "altered",
                SAFE_INDEX_HTML.replace("default-src 'none'", "default-src 'self'"),
            ),
            ("duplicate", SAFE_INDEX_HTML + CANONICAL_CSP_META),
            (
                "comment-only",
                "<!doctype html><html><head><!--" + CANONICAL_CSP_META + "--></head>",
            ),
            (
                "body-only",
                "<!doctype html><html><head></head><body>" + CANONICAL_CSP_META,
            ),
        )
        for label, content in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as temporary_directory:
                publish_dir = Path(temporary_directory)
                (publish_dir / "index.html").write_text(content, encoding="utf-8")

                issues = scan_publish_dir(publish_dir)

                self.assertIn("PUBLISH_CSP_INVALID", {issue.code for issue in issues})

        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            index = publish_dir / "index.html"
            index.write_text(SAFE_INDEX_HTML, encoding="utf-8")
            with index.open("r+b") as index_file:
                index_file.truncate(64 * 1024 * 1024 + 1)

            oversized_issues = scan_publish_dir(publish_dir)

        self.assertIn(
            "PUBLISH_INDEX_SCAN_ERROR",
            {issue.code for issue in oversized_issues},
        )

        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            (publish_dir / "index.html").write_bytes(b"\xff" + SAFE_INDEX_HTML.encode())

            invalid_utf8_issues = scan_publish_dir(publish_dir)

        self.assertIn(
            "PUBLISH_INDEX_SCAN_ERROR",
            {issue.code for issue in invalid_utf8_issues},
        )

    def test_cli_fails_when_tree_or_publish_directory_is_private(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            (publish_dir / "source-tree.json").write_text("{}", encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    str(FIXTURES / "living-contact.json"),
                    "--publish-dir",
                    str(publish_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(result.returncode, 1)
        self.assertIn("PRIVACY_EMAIL", result.stdout)
        self.assertIn("PUBLISH_SOURCE_TREE", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_worldwide_contact_and_luhn_card_patterns_are_conservative(self) -> None:
        cases = (
            ("Call 4155550137.", "PRIVACY_PHONE"),
            ("Call +44 20 7946 0958.", "PRIVACY_PHONE"),
            ("Mail PO Box 123, Exampletown.", "PRIVACY_STREET_ADDRESS"),
            ("Formerly at 12 rue de Rivoli, Paris.", "PRIVACY_STREET_ADDRESS"),
            ("Card 4111 1111 1111 1111.", "PRIVACY_FINANCIAL"),
        )
        for text, expected_code in cases:
            with self.subTest(text=text):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["people"][0]["notes"] = text
                self.assertIn(expected_code, {issue.code for issue in scan_tree(tree)})

        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["people"][0]["notes"] = "Inventory 4111 1111 1111 1112 is not a valid card."
        self.assertNotIn("PRIVACY_FINANCIAL", {issue.code for issue in scan_tree(tree)})

    def _codes_for_note(self: Self, text: str, field: str = "notes") -> set[str]:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["people"][0][field] = text
        return {issue.code for issue in scan_tree(tree, today=2026)}

    def test_leaks_that_version_0_3_0_let_through_are_rejected(self: Self) -> None:
        cases = (
            ("Her granddaughter Emily Carter (b. 1988) lives in Leeds.", "PRIVACY_LIVING_PERSON"),
            ("Tel. 06 12 34 56 78", "PRIVACY_PHONE"),
            ("tel. 601 234 567", "PRIVACY_PHONE"),
            ("Call her on 0113 496 0123.", "PRIVACY_PHONE"),
            ("Lives at ul. Długa 14/3, 00-238 Warszawa", "PRIVACY_STREET_ADDRESS"),
            ("PESEL 88010112345", "PRIVACY_ID_NUMBER"),
        )
        for text, expected_code in cases:
            for field in ("summary", "notes"):
                with self.subTest(text=text, field=field):
                    self.assertIn(expected_code, self._codes_for_note(text, field))

    def test_living_people_are_found_without_a_birth_year(self: Self) -> None:
        cases = (
            "Farmer; great-grandfather of Emily Carter, who teaches in Leeds.",
            "Photo courtesy of his granddaughter Emily Carter.",
            "Jego wnuczka Emilia mieszka w Krakowie.",
            "Sa petite-fille Camille habite à Lyon.",
            "Seine Enkelin Sabine wohnt in Bremen.",
            "He was born in 1861. His grandson Peter sold the farm in 1994.",
        )
        for text in cases:
            with self.subTest(text=text):
                self.assertIn("PRIVACY_LIVING_PERSON", self._codes_for_note(text))

    def test_disguised_contact_details_are_rejected(self: Self) -> None:
        cases = (
            ("emily dot carter at gmail dot com", "PRIVACY_EMAIL"),
            ("emily.carter [at] example [dot] org", "PRIVACY_EMAIL"),
            ("e m i l y @ e x a m p l e . o r g", "PRIVACY_EMAIL"),
            ("emily.carter&#64;example.org", "PRIVACY_EMAIL"),
            ("emily.carter\N{ZERO WIDTH SPACE}@\N{ZERO WIDTH SPACE}example.org", "PRIVACY_EMAIL"),
            ("Instagram: emily_carter", "PRIVACY_EMAIL"),
            ("Phone: oh one one three, four nine six, oh one two three", "PRIVACY_PHONE"),
        )
        for text, expected_code in cases:
            with self.subTest(text=text):
                self.assertIn(expected_code, self._codes_for_note(text))

    def test_honest_history_is_not_blocked(self: Self) -> None:
        cases = (
            "In 1881 he moved to St Andrews.",
            "Married 1863 at St Mary's church.",
            "In 1881 the family lived at 14 Mill Row, Leeds.",
            "Son Walter Carter (1899-1971) kept the forge until 1936.",
            "Her daughter Joan, born 1921, died in 1999.",
            "Ur. 1862 w Krakowie, zm. 1931; pochowany na cmentarzu Rakowickim.",
            "Né en 1870, mort pour la France en 1915.",
            "Geboren 1866 in Bremen, gestorben 1940.",
            "Baptism register, folio 118, entry 4; microfilm 1234567.",
        )
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(self._codes_for_note(text), set())

    def test_a_person_the_tree_proves_dead_may_be_named(self: Self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["people"][0].update({"name": "Rose Marrow", "notes": "In 1956 his granddaughter Rose sold the farm."})
        found = ("PRIVACY_LIVING_PERSON", "/people/0/notes")
        tree["people"][0]["death"]["date"] = "1977"
        self.assertNotIn(found, {(issue.code, issue.path) for issue in scan_tree(tree, today=2026)})

        tree["people"][0]["death"]["date"] = "1950"
        self.assertIn(found, {(issue.code, issue.path) for issue in scan_tree(tree, today=2026)})

    def _tree_naming(self: Self, text: str) -> dict:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        person = tree["people"][0]
        person.update({"name": "Rose Marrow", "aliases": ["Rose Quill"], "notes": text, "summary": "Weaver."})
        person["death"]["date"] = "1950"
        return tree

    def test_names_list_shows_a_living_person_the_scan_misses(self: Self) -> None:
        text = "The sampler Rose finished in 1867 hangs in Susan Tranter's front hall."
        tree = self._tree_naming(text)
        self.assertIn(("/people/0/notes", text, ["Susan Tranter's"]), names_to_confirm(tree))

    def test_names_list_leaves_out_only_people_the_tree_proves_dead(self: Self) -> None:
        cases = (
            ("Rose Marrow kept the mill.", []),
            ("Born Rose Quill, she kept the mill.", []),
            ("The mill went to her granddaughter Rose Marrow.", ["Rose Marrow"]),
            ("Mrs Marrow kept the mill.", ["Mrs Marrow"]),
            ("Rose Tranter kept the mill.", ["Rose Tranter"]),
            ("Praca magisterska, autorka Hanna Kubiak.", ["Hanna Kubiak"]),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                listed = names_to_confirm(self._tree_naming(text))
                names = [name for path, _, found in listed if path == "/people/0/notes" for name in found]
                self.assertEqual(names, expected)

    def test_details_list_shows_numbers_addresses_and_handles(self: Self) -> None:
        cases = (
            ("Medical card A820503D, found among the papers.", ["A820503D"]),
            ("CHI number 280779 1794, Raigmore.", ["280779 1794"]),
            ("Fastest by mail, mbrzozowska48 na wp.", ["mbrzozowska48 na wp"]),
            ("The tree belongs to doerrwol1956 there.", ["doerrwol1956"]),
            ("Ask at Skalnik 131, the green gate.", ["Skalnik 131"]),
            ("The box is at 57 quai de la Charité.", ["57 quai de la Charité"]),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                listed = details_to_confirm(self._tree_naming(text), today=2026)
                self.assertEqual([item for _, _, items in listed for item in items], expected)

    def test_details_list_leaves_out_history_and_record_ids(self: Self) -> None:
        cases = (
            "In 1881 the family lived at 14 Mill Row, Lindenfold.",
            "Certificate 176308, issued 1857.",
            "She lived 1862-1939 and kept 12 cows.",
            "Married 14 March 1881; buried 3 June 1902.",
            "See folio 12 Smith and page 45 Jones.",
        )
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(details_to_confirm(self._tree_naming(text), today=2026), [])
        showcase = json.loads((SCRIPTS.parent / "evals" / "showcase-tree.json").read_text(encoding="utf-8"))
        self.assertEqual(details_to_confirm(showcase, today=2026), [])

    def test_names_flag_prints_the_list_without_failing(self: Self) -> None:
        tree = self._tree_naming("Rose taught Hanna Kubiak to weave.")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tree.json"
            command = [sys.executable, str(SCRIPT), str(path), "--names"]
            path.write_text(json.dumps(tree), encoding="utf-8")
            listed = subprocess.run(command, capture_output=True, text=True, check=False)
            path.write_text("{", encoding="utf-8")
            broken = subprocess.run(command, capture_output=True, text=True, check=False)
        self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
        self.assertIn("Hanna Kubiak\n  /people/0/notes: Rose taught Hanna Kubiak to weave.", listed.stdout)
        self.assertIn("Contact details to confirm: 0", listed.stdout)
        self.assertNotIn("Privacy scan passed.", listed.stdout)
        self.assertEqual(broken.returncode, 1)
        self.assertIn("INVALID_JSON", broken.stdout)

    def test_publish_index_scans_the_embedded_tree(self: Self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        opening = '<script id="genealogy-tree-data" type="application/json">'
        cases = (
            ("clean tree", json.dumps(tree), set()),
            ("not json", "{", {"PUBLISH_INDEX_SCAN_ERROR"}),
        )
        tree["people"][0]["notes"] = "Her granddaughter Emily Carter lives in Leeds."
        cases += (("living person", json.dumps(tree), {"PRIVACY_LIVING_PERSON"}),)
        for label, payload, expected_codes in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as directory:
                publish_dir = Path(directory) / "publish"
                publish_dir.mkdir()
                (publish_dir / "index.html").write_text(
                    SAFE_INDEX_HTML + f"<body>{opening}{payload}</script></body></html>", encoding="utf-8"
                )
                self.assertEqual({issue.code for issue in scan_publish_dir(publish_dir)}, expected_codes)

    def test_malformed_and_forbidden_media_references_return_issues_without_traceback(self) -> None:
        cases = (
            ("http://[bad", "MEDIA_EXTERNAL_FORBIDDEN"),
            ("img/bad\x00name.png", "MEDIA_PATH_INVALID"),
            ("file:///tmp/photo.png", "MEDIA_EXTERNAL_FORBIDDEN"),
            ("data:image/png;base64,AAAA", "MEDIA_EXTERNAL_FORBIDDEN"),
            ("javascript:alert(1)", "MEDIA_EXTERNAL_FORBIDDEN"),
            (r"C:\\Users\\Example\\photo.png", "MEDIA_PATH_INVALID"),
            ("https:///photo.png", "MEDIA_EXTERNAL_FORBIDDEN"),
            ("https://user:" + "pass@example.test/photo.png", "MEDIA_EXTERNAL_FORBIDDEN"),
        )
        for media_path, expected_code in cases:
            with self.subTest(media_path=repr(media_path)):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["photos"]["person-alex"][0]["path"] = media_path
                first = scan_tree(tree)
                second = scan_tree(tree)
                self.assertEqual(first, second)
                self.assertIn(expected_code, {issue.code for issue in first})

                with tempfile.TemporaryDirectory() as temporary_directory:
                    tree_path = Path(temporary_directory) / "tree.json"
                    tree_path.write_text(json.dumps(tree), encoding="utf-8")
                    result = subprocess.run(
                        [sys.executable, str(SCRIPT), str(tree_path)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                self.assertEqual(result.returncode, 1)
                self.assertIn(expected_code, result.stdout)
                self.assertNotIn("Traceback", result.stderr)

    def test_external_and_embedded_photo_references_are_forbidden(self) -> None:
        for media_path in (
            "http://images.example.test/photo.png",
            "https://images.example.test/photo.png",
            "//images.example.test/photo.png",
            "data:image/png;base64,AAAA",
            "file:///tmp/photo.png",
        ):
            with self.subTest(media_path=media_path):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["photos"]["person-alex"][0]["path"] = media_path
                self.assertIn(
                    "MEDIA_EXTERNAL_FORBIDDEN",
                    {issue.code for issue in scan_tree(tree)},
                )

    def test_publish_scan_rejects_embedded_raster_metadata(self) -> None:
        jpeg_exif = jpeg_with_segment(b"\xff\xe1", b"Exif\x00\x00GPS=fictional")
        jpeg_xmp = jpeg_with_segment(
            b"\xff\xe1", b"http://ns.adobe.com/xap/1.0/\x00fictional"
        )
        jpeg_unknown_app = jpeg_with_segment(b"\xff\xe2", b"fictional private payload")
        jpeg_extra_jfif = jpeg_with_segment(
            b"\xff\xe0", b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00private"
        )
        thumbnail_payload = (
            b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x01\x01" + b"\x01\x02\x03"
        )
        jpeg_thumbnail = (
            JPEG_BYTES[:2]
            + b"\xff\xe0"
            + (len(thumbnail_payload) + 2).to_bytes(2, "big")
            + thumbnail_payload
            + JPEG_BYTES[20:]
        )
        jpeg_iptc = jpeg_with_segment(b"\xff\xed", b"IPTC fictional")
        jpeg_comment = jpeg_with_segment(b"\xff\xfe", b"fictional note")
        gif_comment = GIF_BYTES[:-1] + b"\x21\xfe\x0efictional note\x00" + GIF_BYTES[-1:]
        gif_xmp = GIF_BYTES[:-1] + b"\x21\xff\x0bXMP DataXMP\x00" + GIF_BYTES[-1:]
        cases = (
            ("photo-exif.jpg", jpeg_exif),
            ("photo-xmp.jpg", jpeg_xmp),
            ("photo-unknown-app.jpg", jpeg_unknown_app),
            ("photo-extra-jfif.jpg", jpeg_extra_jfif),
            ("photo-jfif-thumbnail.jpg", jpeg_thumbnail),
            ("photo-iptc.jpg", jpeg_iptc),
            ("photo-comment.jpg", jpeg_comment),
            ("photo-exif.png", png_with_chunk(b"eXIf", b"fictional")),
            ("photo-text.png", png_with_chunk(b"tEXt", b"Comment\x00fictional")),
            ("photo-ztext.png", png_with_chunk(b"zTXt", b"Comment\x00\x00fictional")),
            ("photo-itext.png", png_with_chunk(b"iTXt", b"Comment\x00fictional")),
            ("photo-time.png", png_with_chunk(b"tIME", b"\x07\xe8\x01\x01\x00\x00\x00")),
            ("photo-private.png", png_with_chunk(b"pRIV", b"fictional")),
            ("photo-exif.webp", webp_with_chunk(b"EXIF", b"fictional")),
            ("photo-xmp.webp", webp_with_chunk(b"XMP ", b"fictional")),
            ("photo-private.webp", webp_with_chunk(b"META", b"fictional")),
            ("photo-comment.gif", gif_comment),
            ("photo-xmp.gif", gif_xmp),
        )
        for filename, content in cases:
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as temporary_directory:
                publish_dir = Path(temporary_directory)
                (publish_dir / "index.html").write_text(SAFE_INDEX_HTML, encoding="utf-8")
                media_path = Path("img") / filename
                media = publish_dir / media_path
                media.parent.mkdir()
                media.write_bytes(content)

                issues = scan_publish_dir(publish_dir, allowed_media={media_path})

                self.assertIn("MEDIA_METADATA_PRESENT", {issue.code for issue in issues})

    def test_publish_scan_accepts_sanitized_png_jpeg_gif_and_webp(self) -> None:
        for filename, content in (
            ("photo.png", PNG_BYTES),
            ("photo.jpg", JPEG_BYTES),
            ("photo.gif", GIF_BYTES),
            ("photo.webp", WEBP_BYTES),
            ("photo-lossless.webp", WEBP_LOSSLESS_BYTES),
        ):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as temporary_directory:
                publish_dir = Path(temporary_directory)
                (publish_dir / "index.html").write_text(SAFE_INDEX_HTML, encoding="utf-8")
                media_path = Path("img") / filename
                media = publish_dir / media_path
                media.parent.mkdir()
                media.write_bytes(content)

                self.assertEqual(
                    scan_publish_dir(publish_dir, allowed_media={media_path}),
                    [],
                )

    def test_malformed_or_oversized_media_metadata_scan_fails_closed(self) -> None:
        malformed_png = b"\x89PNG\r\n\x1a\n\xff\xff\xff\xffIDAT"
        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            (publish_dir / "index.html").write_text(SAFE_INDEX_HTML, encoding="utf-8")
            media_path = Path("img/photo.png")
            media = publish_dir / media_path
            media.parent.mkdir()
            media.write_bytes(malformed_png)

            malformed_issues = scan_publish_dir(publish_dir, allowed_media={media_path})

            media.write_bytes(PNG_BYTES)
            with media.open("r+b") as media_file:
                media_file.truncate(64 * 1024 * 1024 + 1)
            oversized_issues = scan_publish_dir(publish_dir, allowed_media={media_path})

        self.assertIn("PUBLISH_MEDIA_SCAN_ERROR", {issue.code for issue in malformed_issues})
        self.assertIn("PUBLISH_MEDIA_SCAN_ERROR", {issue.code for issue in oversized_issues})

    def test_raster_containers_require_structural_end_and_renderable_payload(self) -> None:
        png_without_idat = PNG_BYTES[:33] + PNG_BYTES[-12:]
        duplicate_png_header = png_with_chunk(b"IHDR", b"\x00" * 13)
        animated_webp = webp_with_chunk(b"ANMF", b"\x00" * 16 + b"EXIFfictional")
        alpha_chunk = b"ALPH" + (14).to_bytes(4, "little") + b"EXIFfictional!"
        extended_webp = webp_with_chunks(alpha_chunk, WEBP_BYTES[12:])
        malformed_gif_control = (
            GIF_BYTES[:-1] + b"\x21\xf9\x05abcde\x00" + GIF_BYTES[-1:]
        )
        gif_image_block = GIF_BYTES[19:33]
        animated_gif = GIF_BYTES[:19] + gif_image_block * 2 + GIF_BYTES[33:]
        cases = (
            ("missing-idat.png", png_without_idat),
            ("duplicate-header.png", duplicate_png_header),
            ("animated.webp", animated_webp),
            ("extended.webp", extended_webp),
            ("empty.webp", webp_with_chunk(b"VP8 ", b"")),
            ("bad-control.gif", malformed_gif_control),
            ("animated.gif", animated_gif),
            ("trailing.jpg", JPEG_BYTES + b"private"),
            ("trailing.png", PNG_BYTES + b"private"),
            ("trailing.gif", GIF_BYTES + b"private"),
            ("trailing.webp", WEBP_BYTES + b"private"),
        )
        for filename, content in cases:
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as temporary_directory:
                publish_dir = Path(temporary_directory)
                (publish_dir / "index.html").write_text(SAFE_INDEX_HTML, encoding="utf-8")
                media_path = Path("img") / filename
                media = publish_dir / media_path
                media.parent.mkdir()
                media.write_bytes(content)

                issues = scan_publish_dir(publish_dir, allowed_media={media_path})

                self.assertIn("PUBLISH_MEDIA_SCAN_ERROR", {issue.code for issue in issues})

    def test_gif_parser_allows_one_image_block_and_rejects_extra_frames(self) -> None:
        image_block = GIF_BYTES[19:33]
        self.assertFalse(_gif_metadata_present(GIF_BYTES))
        for frames in (2, 3):
            with self.subTest(frames=frames):
                with self.assertRaisesRegex(ValueError, "more than one image block"):
                    _gif_metadata_present(
                        GIF_BYTES[:19] + image_block * frames + GIF_BYTES[33:]
                    )

    def test_avif_is_not_a_publishable_media_type(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["photos"]["person-alex"][0]["path"] = "img/portrait.avif"

        self.assertIn("MEDIA_TYPE_FORBIDDEN", {issue.code for issue in scan_tree(tree)})

    def test_photo_paths_and_publish_rasters_must_be_under_img(self) -> None:
        for media_path in ("portrait.png", "assets/portrait.png", "metadata/portrait.png"):
            with self.subTest(media_path=media_path):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["photos"]["person-alex"][0]["path"] = media_path
                self.assertIn(
                    "MEDIA_PATH_FORBIDDEN",
                    {issue.code for issue in scan_tree(tree)},
                )

        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            (publish_dir / "index.html").write_text(SAFE_INDEX_HTML, encoding="utf-8")
            (publish_dir / "portrait.png").write_bytes(PNG_BYTES)

            issues = scan_publish_dir(
                publish_dir, allowed_media={Path("portrait.png")}
            )

        self.assertIn("PUBLISH_FILE_NOT_ALLOWLISTED", {issue.code for issue in issues})

    def test_media_and_publish_scans_share_forbidden_path_policy(self) -> None:
        forbidden_paths = (
            "private-photo.png",
            "secret/portrait.png",
            "browser-profile/portrait.png",
            "cookies.json/portrait.png",
            "localStorage/portrait.png",
            "sessionStorage/portrait.png",
            "raw/portrait.png",
            "evidence/portrait.png",
            "research/portrait.png",
            ".planning/portrait.png",
            "data/portrait.png",
            "publish/portrait.png",
            "family-research/portrait.png",
            "old-browser-state/portrait.png",
            "local-storage/portrait.png",
            "session-storage/portrait.png",
            "old.storage.state/portrait.png",
            "cookie/portrait.png",
            "my-evidence/portrait.png",
            "old-publish/portrait.png",
        )
        for media_path in forbidden_paths:
            with self.subTest(media_path=media_path), tempfile.TemporaryDirectory() as temporary_directory:
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["photos"]["person-alex"][0]["path"] = media_path
                self.assertIn("MEDIA_PATH_FORBIDDEN", {issue.code for issue in scan_tree(tree)})

                publish_dir = Path(temporary_directory)
                artifact = publish_dir.joinpath(*Path(media_path).parts)
                artifact.parent.mkdir(parents=True, exist_ok=True)
                artifact.write_bytes(b"not relevant")
                self.assertTrue(scan_publish_dir(publish_dir))

        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["photos"]["person-alex"][0]["path"] = "metadata/portrait.png"
        self.assertIn("MEDIA_PATH_FORBIDDEN", {issue.code for issue in scan_tree(tree)})

    def test_forbidden_category_words_in_a_photo_filename_do_not_block_it(self) -> None:
        for media_path in (
            "img/family-research-trip.png",
            "img/family-data.png",
            "img/raw-scan.png",
        ):
            with self.subTest(media_path=media_path):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["photos"]["person-alex"][0]["path"] = media_path
                self.assertNotIn(
                    "MEDIA_PATH_FORBIDDEN", {issue.code for issue in scan_tree(tree)}
                )

        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            (publish_dir / "index.html").write_text(SAFE_INDEX_HTML, encoding="utf-8")
            (publish_dir / "img").mkdir()
            (publish_dir / "img" / "family-research-trip.png").write_bytes(PNG_BYTES)

            issues = scan_publish_dir(
                publish_dir, allowed_media={Path("img/family-research-trip.png")}
            )

        self.assertEqual(issues, [])

        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["photos"]["person-alex"][0]["path"] = "img/research/portrait.png"
        self.assertIn("MEDIA_PATH_FORBIDDEN", {issue.code for issue in scan_tree(tree)})

    def test_private_and_secret_substrings_in_a_photo_filename_do_not_block_it(self) -> None:
        for media_path in ("img/family-secretary.png", "img/privateers-cove.png"):
            with self.subTest(media_path=media_path):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["photos"]["person-alex"][0]["path"] = media_path
                self.assertNotIn(
                    "MEDIA_PATH_FORBIDDEN", {issue.code for issue in scan_tree(tree)}
                )

        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            (publish_dir / "index.html").write_text(SAFE_INDEX_HTML, encoding="utf-8")
            (publish_dir / "img").mkdir()
            (publish_dir / "img" / "family-secretary.png").write_bytes(PNG_BYTES)

            issues = scan_publish_dir(
                publish_dir, allowed_media={Path("img/family-secretary.png")}
            )

        self.assertEqual(issues, [])

        for media_path in (
            "img/private/portrait.png",
            "img/secret/portrait.png",
            "img/secrets/portrait.png",
        ):
            with self.subTest(media_path=media_path):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["photos"]["person-alex"][0]["path"] = media_path
                self.assertIn(
                    "MEDIA_PATH_FORBIDDEN", {issue.code for issue in scan_tree(tree)}
                )

    def test_svg_is_not_a_publishable_media_type(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            (publish_dir / "active.svg").write_text(
                "<svg><script>alert(1)</script></svg>", encoding="utf-8"
            )

            issues = scan_publish_dir(publish_dir)

        self.assertIn("PUBLISH_FILE_NOT_ALLOWLISTED", {issue.code for issue in issues})

    def test_cli_publish_gate_uses_tree_exact_media_and_sniffs_referenced_content(self) -> None:
        tree = load_fixture("valid-tree.json")
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            tree_path = root / "tree.json"
            tree_path.write_text(json.dumps(tree), encoding="utf-8")
            publish_dir = root / "publish"
            (publish_dir / "img").mkdir(parents=True)
            (publish_dir / "index.html").write_text(SAFE_INDEX_HTML, encoding="utf-8")
            referenced = publish_dir / "img" / "alex-example.png"
            referenced.write_bytes(PNG_BYTES)
            unreferenced = publish_dir / "unreferenced.png"
            unreferenced.write_bytes(b'<svg><script>alert(1)</script></svg>')

            unreferenced_result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    str(tree_path),
                    "--publish-dir",
                    str(publish_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            unreferenced.unlink()
            referenced.write_bytes(b'<svg><script>alert(1)</script></svg>')
            mismatch_result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    str(tree_path),
                    "--publish-dir",
                    str(publish_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            referenced.unlink()
            missing_result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    str(tree_path),
                    "--publish-dir",
                    str(publish_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(unreferenced_result.returncode, 1)
        self.assertIn("PUBLISH_FILE_NOT_REFERENCED", unreferenced_result.stdout)
        self.assertNotIn("Traceback", unreferenced_result.stderr)
        self.assertEqual(mismatch_result.returncode, 1)
        self.assertIn("PUBLISH_MEDIA_CONTENT_MISMATCH", mismatch_result.stdout)
        self.assertEqual(missing_result.returncode, 1)
        self.assertIn("PUBLISH_FILE_MISSING", missing_result.stdout)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO regression requires POSIX mkfifo")
    def test_referenced_fifo_is_rejected_quickly_without_sniffing(self) -> None:
        tree = load_fixture("valid-tree.json")
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            tree_path = root / "tree.json"
            tree_path.write_text(json.dumps(tree), encoding="utf-8")
            publish_dir = root / "publish"
            (publish_dir / "img").mkdir(parents=True)
            (publish_dir / "index.html").write_text(SAFE_INDEX_HTML, encoding="utf-8")
            os.mkfifo(publish_dir / "img" / "alex-example.png")

            started = time.monotonic()
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    str(tree_path),
                    "--publish-dir",
                    str(publish_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            elapsed = time.monotonic() - started

        self.assertEqual(result.returncode, 1)
        self.assertLess(elapsed, 10)
        self.assertIn("PUBLISH_SPECIAL_FILE", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_tree_aware_publish_scan_requires_regular_index(self) -> None:
        tree = load_fixture("valid-tree.json")
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            tree_path = root / "tree.json"
            tree_path.write_text(json.dumps(tree), encoding="utf-8")
            empty_publish = root / "empty-publish"
            empty_publish.mkdir()
            media_only_publish = root / "media-only-publish"
            (media_only_publish / "img").mkdir(parents=True)
            (media_only_publish / "img" / "alex-example.png").write_bytes(PNG_BYTES)

            empty_result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    str(tree_path),
                    "--publish-dir",
                    str(empty_publish),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            media_only_result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    str(tree_path),
                    "--publish-dir",
                    str(media_only_publish),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            path_only_issues = scan_publish_dir(empty_publish)

        self.assertIn("PUBLISH_FILE_MISSING /publish/index.html", empty_result.stdout)
        self.assertIn("PUBLISH_FILE_MISSING /publish/index.html", media_only_result.stdout)
        self.assertEqual(path_only_issues, [])


class PublicMediaAllowlistTests(unittest.TestCase):
    def test_allowlist_covers_only_explicitly_public_owners(self) -> None:
        tree = {
            "people": [
                {"id": "public-person", "privacy": "public"},
                {"id": "private-person", "privacy": "private"},
                {"id": "unmarked-person"},
            ],
            "photos": {
                "public-person": [{"path": "img/cleared.png"}],
                "private-person": [{"path": "img/withheld.png"}],
                "unmarked-person": [{"path": "img/unmarked.png"}],
                "absent-person": [{"path": "img/unowned.png"}],
            },
        }

        paths, issues = public_local_media_paths(tree)

        self.assertEqual(paths, {Path("img/cleared.png")})
        self.assertEqual(issues, [])

    def test_allowlist_reports_unpublishable_references_without_allowing_them(self) -> None:
        tree = {
            "people": [{"id": "public-person", "privacy": "public"}],
            "photos": {
                "public-person": [
                    {"path": "https://cdn.example.test/photo.png"},
                    {"path": "img/cleared.png"},
                ]
            },
        }

        paths, issues = public_local_media_paths(tree)

        self.assertEqual(paths, {Path("img/cleared.png")})
        self.assertTrue(issues)
        self.assertTrue(all(isinstance(issue, Issue) for issue in issues))

    def test_allowlist_rejects_a_non_object_tree(self) -> None:
        paths, issues = public_local_media_paths([])

        self.assertEqual(paths, set())
        self.assertEqual([issue.code for issue in issues], ["ROOT_TYPE_INVALID"])


class PublicPersonIdsTests(unittest.TestCase):
    def test_any_public_entry_wins_regardless_of_duplicate_order(self) -> None:
        public_entry = {"id": "person-alex", "privacy": "public"}
        living_entry = {"id": "person-alex", "privacy": "living"}
        unmarked_entry = {"id": "person-alex"}
        for label, people in (
            ("public first", [public_entry, living_entry, unmarked_entry]),
            ("public last", [unmarked_entry, living_entry, public_entry]),
            ("public between", [living_entry, public_entry, unmarked_entry]),
        ):
            with self.subTest(label=label):
                self.assertEqual(
                    public_person_ids({"people": copy.deepcopy(people)}),
                    {"person-alex"},
                )

    def test_malformed_people_container_yields_no_public_ids(self) -> None:
        for label, people in (
            ("null", None),
            ("object", {"person-alex": {"id": "person-alex", "privacy": "public"}}),
            ("number", 7),
            ("string", "person-alex"),
        ):
            with self.subTest(label=label):
                self.assertEqual(public_person_ids({"people": people}), set())

    def test_media_allowlist_survives_a_malformed_people_container(self) -> None:
        # scan_tree has always guarded a non-list people; the allowlist derived
        # the same fact inline and raised TypeError on `"people": null` instead.
        tree = {
            "people": None,
            "photos": {"person-alex": [{"path": "img/alex-example.png"}]},
        }

        self.assertEqual(scan_tree(tree), [])
        paths, issues = public_local_media_paths(tree)

        self.assertEqual(paths, set())
        self.assertEqual(issues, [])

    def test_photo_rights_gate_and_media_allowlist_agree_on_public_owners(self) -> None:
        public_entry = {"id": "person-alex", "privacy": "public"}
        living_entry = {"id": "person-alex", "privacy": "living"}
        other_entry = {"id": "person-blake", "privacy": "living"}
        for label, people in (
            ("public first", [public_entry, living_entry, other_entry]),
            ("public last", [other_entry, living_entry, public_entry]),
        ):
            with self.subTest(label=label):
                tree = {
                    "people": copy.deepcopy(people),
                    "photos": {
                        "person-alex": [
                            {
                                "path": "img/alex-example.png",
                                "publication_rights": {"status": "restricted"},
                            }
                        ],
                        "person-blake": [
                            {
                                "path": "img/blake-example.png",
                                "publication_rights": {"status": "restricted"},
                            }
                        ],
                    },
                }

                gated_owners = {
                    issue.path.split("/")[2]
                    for issue in scan_tree(tree)
                    if issue.code == "PHOTO_RIGHTS_NOT_CLEARED"
                }
                paths, _ = public_local_media_paths(tree)

                # Both derivations must name the same owner: a gate that fires
                # for an owner the allowlist withholds (or the reverse) is the
                # divergence the shared helper exists to prevent.
                self.assertEqual(gated_owners, {"person-alex"})
                self.assertEqual(paths, {Path("img/alex-example.png")})


class SelfClosingPublishTagTests(unittest.TestCase):
    def scan_index(self, html: str) -> set[str]:
        with tempfile.TemporaryDirectory() as temporary_directory:
            publish_dir = Path(temporary_directory)
            (publish_dir / "index.html").write_text(html, encoding="utf-8")
            return {issue.code for issue in scan_publish_dir(publish_dir)}

    def test_self_closing_external_script_still_fails_the_gate(self) -> None:
        codes = self.scan_index(
            SAFE_INDEX_HTML + '<script src="https://cdn.example.test/tracker.js" />'
        )

        self.assertIn("PUBLISH_SCRIPT_SRC_FORBIDDEN", codes)

    def test_self_closing_csp_meta_is_not_accepted_as_the_canonical_policy(self) -> None:
        self_closing_csp = CANONICAL_CSP_META[:-1] + " />"
        codes = self.scan_index(
            '<!doctype html><html><head><meta charset="utf-8">' + self_closing_csp + "</head>"
        )

        self.assertIn("PUBLISH_CSP_INVALID", codes)


if __name__ == "__main__":
    unittest.main()
