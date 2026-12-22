import copy
import json
import subprocess
import sys
import tempfile
import unittest
from typing import Self
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
SCRIPTS = ROOT / "plugins" / "genealogy" / "scripts"
SCRIPT = SCRIPTS / "coverage_check.py"
sys.path.insert(0, str(SCRIPTS))

from coverage_check import coverage, coverage_issues


def load_fixture(name: str) -> dict:
    with (FIXTURES / name).open(encoding="utf-8") as fixture:
        return json.load(fixture)


class CoverageCheckTests(unittest.TestCase):
    def test_coverage_aggregates_core_evidence_counts(self) -> None:
        report = coverage(load_fixture("valid-tree.json"))

        self.assertEqual(
            report,
            {
                "people": 2,
                "stories": 1,
                "photos": 1,
                "citations": 10,
                "walls": 1,
                "claims": 9,
                "claims_with_citations": 9,
                "uncited_claims": 0,
                "people_with_stories": 1,
                "people_with_photos": 1,
                "missing_stories": 1,
                "missing_photos": 1,
                "broken_story_owners": 0,
                "broken_photo_owners": 0,
                "citation_coverage": 1.0,
                "story_coverage": 0.5,
                "photo_coverage": 0.5,
            },
        )
        self.assertTrue(all(isinstance(value, (int, float)) for value in report.values()))

    def test_coverage_gap_reports_missing_and_broken_owner_ids_deterministically(self) -> None:
        tree = load_fixture("coverage-gap.json")

        report = coverage(tree)
        first = coverage_issues(tree)
        second = coverage_issues(tree)

        self.assertEqual(first, second)
        self.assertEqual(report["missing_stories"], 2)
        self.assertEqual(report["missing_photos"], 2)
        self.assertEqual(report["broken_story_owners"], 1)
        self.assertEqual(report["broken_photo_owners"], 1)
        self.assertEqual(report["claims"], 5)
        self.assertEqual(report["claims_with_citations"], 3)
        self.assertEqual(report["uncited_claims"], 2)
        self.assertEqual(report["citation_coverage"], 0.6)
        self.assertEqual(
            [(issue.code, issue.path) for issue in first],
            [
                ("PERSON_MISSING_PHOTOS", "/people/person-one"),
                ("PERSON_MISSING_STORIES", "/people/person-three"),
                ("PERSON_MISSING_PHOTOS", "/people/person-three"),
                ("PERSON_MISSING_STORIES", "/people/person-two"),
                ("PHOTO_OWNER_NOT_FOUND", "/photos/person-ghost-photo"),
                ("CLAIM_MISSING_CITATIONS", "/photos/person-two/photo-two"),
                ("STORY_OWNER_NOT_FOUND", "/stories/person-ghost-story"),
                ("CLAIM_MISSING_CITATIONS", "/stories/person-one/story-one"),
            ],
        )

    def test_claim_issues_cover_each_factual_claim_but_not_unknown_walls(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        for person in tree["people"]:
            for event_name in ("birth", "death"):
                person[event_name]["citations"] = []
        tree["relationships"][0]["citations"] = []
        tree["stories"]["person-alex"][0]["citations"] = []
        tree["photos"]["person-alex"][0]["citations"] = []

        first = coverage_issues(tree)
        second = coverage_issues(tree)

        self.assertEqual(first, second)
        self.assertEqual(
            [issue.path for issue in first if issue.code == "CLAIM_MISSING_CITATIONS"],
            [
                "/people/person-alex/birth",
                "/people/person-alex/death",
                "/people/person-blair/birth",
                "/people/person-blair/death",
                "/photos/person-alex/photo-alex",
                "/relationships/relationship-parent",
                "/stories/person-alex/story-alex",
            ],
        )
        self.assertNotIn(
            "/relationships/relationship-unknown-parent",
            {issue.path for issue in first},
        )

    def test_claim_citation_requires_a_nonempty_source_id_string(self) -> None:
        uncited_values = (None, {}, "source-birth-register", [], [42], [""], ["   "])
        for citations in uncited_values:
            with self.subTest(citations=citations):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["people"][0]["birth"]["citations"] = citations

                report = coverage(tree)
                issues = coverage_issues(tree)

                self.assertEqual(report["claims"], 9)
                self.assertEqual(report["claims_with_citations"], 8)
                self.assertEqual(report["uncited_claims"], 1)
                self.assertEqual(report["citation_coverage"], 0.8889)
                self.assertIn(
                    ("CLAIM_MISSING_CITATIONS", "/people/person-alex/birth"),
                    {(issue.code, issue.path) for issue in issues},
                )

        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["people"][0]["birth"]["citations"] = [42, "", "source-birth-register"]

        self.assertEqual(coverage(tree)["claims_with_citations"], 9)
        self.assertNotIn(
            ("CLAIM_MISSING_CITATIONS", "/people/person-alex/birth"),
            {(issue.code, issue.path) for issue in coverage_issues(tree)},
        )

    def test_duplicate_person_id_does_not_inflate_missing_counts(self) -> None:
        tree = {
            "people": [
                {"id": "p1", "name": "First Entry"},
                {"id": "p1", "name": "Duplicate Entry"},
            ],
            "stories": {
                "p1": [{"id": "story-one", "citations": ["source-one"]}],
            },
            "photos": {},
            "walls": [],
        }

        report = coverage(tree)

        self.assertEqual(report["people"], 1)
        self.assertEqual(report["people_with_stories"], 1)
        self.assertEqual(report["missing_stories"], 0)
        self.assertEqual(report["story_coverage"], 1.0)
        self.assertEqual(report["missing_photos"], 1)
        self.assertEqual(report["photo_coverage"], 0.0)

    def test_duplicate_person_id_does_not_double_count_claims(self) -> None:
        # One ID is one identity: the second entry must not add a second
        # /people/p1 claim, which would inflate the denominator and emit a
        # duplicate CLAIM_MISSING_CITATIONS at a path already covered.
        tree = {
            "people": [
                {"id": "p1", "name": "First Entry", "citations": ["source-one"]},
                {"id": "p1", "name": "Duplicate Entry"},
            ],
            "stories": {},
            "photos": {},
            "walls": [],
        }

        report = coverage(tree)
        issues = coverage_issues(tree)

        self.assertEqual(report["claims"], 1)
        self.assertEqual(report["claims_with_citations"], 1)
        self.assertEqual(report["uncited_claims"], 0)
        self.assertEqual(report["citation_coverage"], 1.0)
        self.assertEqual(
            [issue.path for issue in issues if issue.code == "CLAIM_MISSING_CITATIONS"],
            [],
        )

    def test_duplicate_person_id_does_not_double_count_birth_and_death_claims(self) -> None:
        tree = {
            "people": [
                {"id": "p1", "birth": {"date": "1900"}, "death": {"date": "1970"}},
                {"id": "p1", "birth": {"date": "1901"}, "death": {"date": "1971"}},
            ],
            "stories": {},
            "photos": {},
            "walls": [],
        }

        report = coverage(tree)

        self.assertEqual(report["claims"], 3)
        self.assertEqual(
            [issue.path for issue in coverage_issues(tree)
             if issue.code == "CLAIM_MISSING_CITATIONS"],
            ["/people/p1", "/people/p1/birth", "/people/p1/death"],
        )

    def test_people_stat_matches_the_identity_set_coverage_issues_reports_on(self) -> None:
        # Duplicated and ID-less entries must not create gaps that have no issue.
        tree = {
            "people": [
                {"id": "p1"},
                {"id": "p1"},
                {"name": "No ID At All"},
                {"id": 7},
            ],
            "stories": {},
            "photos": {},
            "walls": [],
        }

        report = coverage(tree)
        issues = coverage_issues(tree)

        self.assertEqual(report["people"], 1)
        self.assertEqual(
            report["missing_stories"],
            sum(1 for issue in issues if issue.code == "PERSON_MISSING_STORIES"),
        )
        self.assertEqual(
            report["missing_photos"],
            sum(1 for issue in issues if issue.code == "PERSON_MISSING_PHOTOS"),
        )

    def test_empty_string_person_id_is_not_treated_as_a_shared_identity(self) -> None:
        # "" is not an identity (tree_validate rejects it as ID_INVALID), so two
        # such entries must be handled like ID-less entries, not merged into one.
        tree = {
            "people": [{"id": ""}, {"id": ""}],
            "stories": {},
            "photos": {},
            "walls": [],
        }

        report = coverage(tree)
        issues = coverage_issues(tree)

        self.assertEqual(report["people"], 0)
        self.assertEqual(report["missing_stories"], 0)
        self.assertEqual(report["missing_photos"], 0)
        self.assertEqual(report["people_with_stories"], 0)
        self.assertEqual(report["people_with_photos"], 0)
        self.assertEqual(
            [
                issue.code
                for issue in issues
                if issue.code in {"PERSON_MISSING_STORIES", "PERSON_MISSING_PHOTOS"}
            ],
            [],
        )
        # Excluded from the identity set, but still distinct citation claims:
        # index-keyed, exactly as _claim_key already handles ID-less entries.
        self.assertEqual(report["claims"], 2)
        self.assertEqual(
            [issue.path for issue in issues if issue.code == "CLAIM_MISSING_CITATIONS"],
            ["/people/0", "/people/1"],
        )

    def test_empty_string_story_owner_is_not_matched_by_an_empty_person_id(self) -> None:
        tree = {
            "people": [{"id": ""}],
            "stories": {"": [{"id": "s1"}]},
            "photos": {"": [{"id": "ph1"}]},
            "walls": [],
        }

        report = coverage(tree)
        codes = {issue.code for issue in coverage_issues(tree)}

        self.assertEqual(report["broken_story_owners"], 1)
        self.assertEqual(report["broken_photo_owners"], 1)
        self.assertIn("STORY_OWNER_NOT_FOUND", codes)
        self.assertIn("PHOTO_OWNER_NOT_FOUND", codes)

    def test_empty_tree_uses_vacuous_full_percentages(self) -> None:
        report = coverage({"people": [], "stories": {}, "photos": {}, "walls": []})

        self.assertEqual(report["story_coverage"], 1.0)
        self.assertEqual(report["photo_coverage"], 1.0)
        self.assertEqual(report["citation_coverage"], 1.0)

    def test_cli_human_output_groups_counts_coverage_and_issues(self: Self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(FIXTURES / "valid-tree.json")],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "Counts",
                "  People: 2",
                "  Factual claims: 9",
                "  Citations: 10",
                "  Stories: 1",
                "  Photos: 1",
                "  Research walls: 1",
                "Coverage",
                "  Citations: 9 of 9 claims cited (100%)",
                "  Stories: 1 of 2 people with a story (50%)",
                "  Photos: 1 of 2 people with a photo (50%)",
                "Issues (2)",
                "PERSON_MISSING_STORIES /people/person-blair: Person 'person-blair' has no story coverage.",
                "PERSON_MISSING_PHOTOS /people/person-blair: Person 'person-blair' has no photo coverage.",
                "Missing stories and photos are gaps to report, not publish blockers.",
            ],
        )

    def test_cli_human_output_never_rounds_a_gap_to_full_or_some_coverage_to_none(self: Self) -> None:
        # 200 of 201 is 99.5%, 1 of 201 is 0.5%: plain rounding would print 100% and 0%.
        tree = {
            "people": [{"id": f"p{index}"} for index in range(201)],
            "stories": {
                f"p{index}": [{"id": f"s{index}", "citations": ["source-one"]}]
                for index in range(200)
            },
            "photos": {"p0": [{"id": "ph0", "citations": ["source-one"]}]},
            "walls": [],
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "tree.json"
            path.write_text(json.dumps(tree), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(path)],
                capture_output=True,
                text=True,
                check=False,
            )

        lines = result.stdout.splitlines()
        self.assertIn("  Stories: 200 of 201 people with a story (99%)", lines)
        self.assertIn("  Photos: 1 of 201 people with a photo (1%)", lines)

    def test_cli_human_output_says_no_records_for_an_empty_denominator(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "tree.json"
            path.write_text(
                json.dumps({"people": [], "stories": {}, "photos": {}, "walls": []}),
                encoding="utf-8",
            )
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(path)],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = result.stdout.splitlines()
        for line in (
            "  Citations: No records",
            "  Stories: No records",
            "  Photos: No records",
            "Issues (0)",
            "Missing stories and photos are gaps to report, not publish blockers.",
        ):
            self.assertIn(line, lines)
        self.assertNotIn("%", result.stdout)

    def test_cli_unreadable_input_stays_an_explicit_error(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            missing = Path(temporary_directory) / "missing.json"
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(missing)],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(result.returncode, 1)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 2, result.stdout)
        self.assertTrue(lines[0].startswith("FILE_READ_ERROR /: Could not read tree file:"))
        self.assertEqual(lines[1], "The tree could not be read, so no coverage was computed.")
        self.assertNotIn("gaps to report", result.stdout)
        self.assertNotIn("Counts", result.stdout)
        self.assertNotIn("No records", result.stdout)

    def test_cli_malformed_json_human_output_says_no_coverage_was_computed(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "tree.json"
            path.write_text("{not json", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(path)],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(result.returncode, 1)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 2, result.stdout)
        self.assertTrue(lines[0].startswith("FILE_READ_ERROR /: Could not read tree file:"))
        self.assertEqual(lines[1], "The tree could not be read, so no coverage was computed.")

    def test_cli_non_object_root_human_output_is_an_error_not_a_gap_report(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "tree.json"
            path.write_text("[1]", encoding="utf-8")
            human = subprocess.run(
                [sys.executable, str(SCRIPT), str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            machine = subprocess.run(
                [sys.executable, str(SCRIPT), str(path), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(human.returncode, 1)
        self.assertEqual(
            human.stdout.splitlines(),
            [
                "ROOT_TYPE_INVALID /: Tree root must be an object.",
                "The tree is not a JSON object, so no coverage was computed.",
            ],
        )
        self.assertEqual(machine.returncode, 1)
        self.assertEqual(
            [issue["code"] for issue in json.loads(machine.stdout)["issues"]],
            ["ROOT_TYPE_INVALID"],
        )

    def test_cli_json_read_error_shape_is_unchanged(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            missing = Path(temporary_directory) / "missing.json"
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(missing), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["coverage"], {})
        self.assertEqual([issue["code"] for issue in payload["issues"]], ["FILE_READ_ERROR"])

    def test_cli_json_reports_metrics_and_issues(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(FIXTURES / "coverage-gap.json"), "--json"],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["coverage"]["people"], 3)
        self.assertIn(
            "STORY_OWNER_NOT_FOUND",
            {issue["code"] for issue in payload["issues"]},
        )


if __name__ == "__main__":
    unittest.main()
