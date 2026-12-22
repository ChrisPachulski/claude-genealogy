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
SCRIPT = ROOT / "plugins" / "genealogy" / "scripts" / "tree_validate.py"
DATA_ASSETS = ROOT / "plugins" / "genealogy" / "assets" / "repo-template" / "data"
SCHEMA = DATA_ASSETS / "tree.schema.json"
EXAMPLE = DATA_ASSETS / "tree.example.json"
sys.path.insert(0, str(SCRIPT.parent))

from tree_validate import Issue, validate_tree


def load_fixture(name: str) -> dict:
    with (FIXTURES / name).open(encoding="utf-8") as fixture:
        return json.load(fixture)


class TreeValidateTests(unittest.TestCase):
    def test_valid_tree_has_no_issues(self) -> None:
        self.assertEqual(validate_tree(load_fixture("valid-tree.json")), [])

    def test_primary_relationship_requires_citation(self) -> None:
        issues = validate_tree(load_fixture("uncited-primary-edge.json"))

        self.assertTrue(all(isinstance(issue, Issue) for issue in issues))
        self.assertIn("EDGE_PRIMARY_WITHOUT_CITATION", {issue.code for issue in issues})

    def test_primary_relationship_requires_a_direct_original_or_authoritative_source(self) -> None:
        cases = (
            (
                "unrelated source",
                lambda tree: tree["sources"][0].update({"supports_relationships": []}),
            ),
            (
                "derivative source",
                lambda tree: tree["sources"][0].update({"layer": "derivative"}),
            ),
        )
        for label, mutate in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                mutate(tree)

                issues = validate_tree(tree)

                self.assertIn(
                    "EDGE_PRIMARY_WITHOUT_DIRECT_SOURCE",
                    {issue.code for issue in issues},
                )

    def test_every_factual_claim_requires_a_nonempty_citation_list(self) -> None:
        cases = (
            (
                "event",
                lambda tree: tree["people"][0]["birth"].update({"citations": []}),
                "EVENT_WITHOUT_CITATION",
            ),
            (
                "secondary relationship",
                lambda tree: tree["relationships"][0].update(
                    {"confidence": "secondary", "citations": []}
                ),
                "RELATIONSHIP_WITHOUT_CITATION",
            ),
            (
                "story",
                lambda tree: tree["stories"]["person-alex"][0].update({"citations": []}),
                "STORY_WITHOUT_CITATION",
            ),
            (
                "photo",
                lambda tree: tree["photos"]["person-alex"][0].update({"citations": []}),
                "PHOTO_WITHOUT_CITATION",
            ),
        )
        for label, mutate, code in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                mutate(tree)

                issues = validate_tree(tree)

                self.assertIn(code, {issue.code for issue in issues})

    def test_public_person_requires_cited_death_evidence(self) -> None:
        cases = (
            ("missing death", lambda person: person.pop("death")),
            ("uncited death", lambda person: person["death"].update({"citations": []})),
            (
                "hypothesis is not affirmative death evidence",
                lambda person: person["death"].update({"confidence": "hypothesis"}),
            ),
        )
        for label, mutate in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                mutate(tree["people"][0])

                issues = validate_tree(tree)

                self.assertIn(
                    "PUBLIC_PERSON_WITHOUT_DEATH_EVIDENCE",
                    {issue.code for issue in issues},
                )

        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["sources"][0]["supports_people"] = ["person-jordan"]

        issues = validate_tree(tree)

        self.assertIn(
            "PUBLIC_PERSON_WITHOUT_DEATH_EVIDENCE",
            {issue.code for issue in issues},
        )

    def test_duplicate_ids_are_rejected(self) -> None:
        issues = validate_tree(load_fixture("duplicate-id.json"))

        self.assertIn("DUPLICATE_ID", {issue.code for issue in issues})

    def test_missing_references_are_rejected(self) -> None:
        issues = validate_tree(load_fixture("missing-ref.json"))
        codes = {issue.code for issue in issues}

        self.assertIn("RELATIONSHIP_TO_NOT_FOUND", codes)
        self.assertIn("CITATION_SOURCE_NOT_FOUND", codes)

    def test_unknown_relationship_requires_existing_wall(self) -> None:
        issues = validate_tree(load_fixture("unknown-wall.json"))

        self.assertIn("UNKNOWN_EDGE_WALL_NOT_FOUND", {issue.code for issue in issues})

    def test_subscription_required_is_an_accepted_wall_status(self: Self) -> None:
        tree = load_fixture("subscription-wall.json")

        self.assertEqual(tree["walls"][0]["status"], "SUBSCRIPTION-REQUIRED")
        self.assertEqual(validate_tree(tree), [])

    def test_every_documented_wall_status_is_accepted_and_others_are_rejected(self: Self) -> None:
        for status in (
            "ONLINE-EXHAUSTED",
            "OFFLINE-ONLY",
            "GATED",
            "TOOLING-GATED",
            "SUBSCRIPTION-REQUIRED",
        ):
            with self.subTest(status=status):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["walls"][0]["status"] = status

                self.assertEqual(validate_tree(tree), [])

        for status in ("SUBSCRIPTION", "subscription-required", "PAYWALLED", ""):
            with self.subTest(status=status):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["walls"][0]["status"] = status

                self.assertIn(
                    ("FIELD_VALUE_INVALID", "/walls/0/status"),
                    {(issue.code, issue.path) for issue in validate_tree(tree)},
                )

    def test_citations_must_be_source_id_strings(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["relationships"][0]["citations"] = [42]

        issues = validate_tree(tree)

        self.assertIn("CITATION_MALFORMED", {issue.code for issue in issues})

    def test_relationship_confidence_must_be_known(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["relationships"][0]["confidence"] = "certain"

        issues = validate_tree(tree)

        self.assertIn("EDGE_CONFIDENCE_INVALID", {issue.code for issue in issues})

    def test_malformed_relationship_references_return_deterministic_issues(self) -> None:
        cases = (
            ("from type", 0, "from", [], "FIELD_TYPE_INVALID", "/relationships/0/from"),
            ("to type", 0, "to", {}, "FIELD_TYPE_INVALID", "/relationships/0/to"),
            (
                "confidence type",
                0,
                "confidence",
                [],
                "FIELD_TYPE_INVALID",
                "/relationships/0/confidence",
            ),
            ("wall type", 1, "wall_id", {}, "FIELD_TYPE_INVALID", "/relationships/1/wall_id"),
            ("from syntax", 0, "from", "bad id", "ID_INVALID", "/relationships/0/from"),
            ("to syntax", 0, "to", "bad id", "ID_INVALID", "/relationships/0/to"),
            ("wall syntax", 1, "wall_id", "bad id", "ID_INVALID", "/relationships/1/wall_id"),
        )
        for label, relationship_index, field, value, code, expected_path in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["relationships"][relationship_index][field] = value
                try:
                    first = validate_tree(tree)
                    second = validate_tree(tree)
                except (TypeError, ValueError) as error:
                    self.fail(f"malformed {field} raised {type(error).__name__}: {error}")

                self.assertEqual(first, second)
                self.assertIn(
                    (code, expected_path),
                    {(issue.code, issue.path) for issue in first},
                )

    def test_known_relationship_shape_matches_schema(self) -> None:
        required = ("id", "from", "to", "type", "confidence", "citations")
        for field in required:
            with self.subTest(missing=field):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["relationships"][0].pop(field)

                issues = validate_tree(tree)

                self.assertIn(
                    ("FIELD_REQUIRED", f"/relationships/0/{field}"),
                    {(issue.code, issue.path) for issue in issues},
                )

        cases = (
            ("extra", "unexpected", True, "FIELD_UNKNOWN"),
            ("type", "type", [], "FIELD_TYPE_INVALID"),
            ("citations type", "citations", {}, "CITATION_MALFORMED"),
            (
                "duplicate citation",
                "citations",
                ["source-birth-register", "source-birth-register"],
                "CITATION_DUPLICATE",
            ),
        )
        for label, field, value, code in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["relationships"][0][field] = value

                issues = validate_tree(tree)

                self.assertIn(
                    (code, f"/relationships/0/{field}"),
                    {(issue.code, issue.path.rsplit("/", 1)[0] if code == "CITATION_DUPLICATE" else issue.path) for issue in issues},
                )

    def test_unknown_relationship_shape_matches_schema(self) -> None:
        required = ("id", "from", "type", "unknown", "wall_id")
        for field in required:
            with self.subTest(missing=field):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["relationships"][1].pop(field)

                issues = validate_tree(tree)

                self.assertIn(
                    ("FIELD_REQUIRED", f"/relationships/1/{field}"),
                    {(issue.code, issue.path) for issue in issues},
                )

        cases = (
            ("extra", "to", "person-blair", "FIELD_UNKNOWN"),
            ("type", "type", [], "FIELD_TYPE_INVALID"),
            ("unknown const", "unknown", False, "FIELD_VALUE_INVALID"),
        )
        for label, field, value, code in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["relationships"][1][field] = value

                issues = validate_tree(tree)

                self.assertIn(
                    (code, f"/relationships/1/{field}"),
                    {(issue.code, issue.path) for issue in issues},
                )

    def test_wall_shape_matches_schema(self) -> None:
        required = ("id", "title", "status", "summary")
        for field in required:
            with self.subTest(missing=field):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["walls"][0].pop(field)

                issues = validate_tree(tree)

                self.assertIn(
                    ("FIELD_REQUIRED", f"/walls/0/{field}"),
                    {(issue.code, issue.path) for issue in issues},
                )

        cases = (
            ("extra", "unexpected", True, "FIELD_UNKNOWN"),
            ("invalid id", "id", "bad id", "ID_INVALID"),
            ("title type", "title", [], "FIELD_TYPE_INVALID"),
            ("status type", "status", [], "FIELD_TYPE_INVALID"),
            ("status value", "status", "CLOSED", "FIELD_VALUE_INVALID"),
            ("summary type", "summary", {}, "FIELD_TYPE_INVALID"),
        )
        for label, field, value, code in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["walls"][0][field] = value

                issues = validate_tree(tree)

                self.assertIn(
                    (code, f"/walls/0/{field}"),
                    {(issue.code, issue.path) for issue in issues},
                )

    def test_source_shape_matches_schema(self) -> None:
        required = ("id", "title", "citation", "layer")
        for field in required:
            with self.subTest(missing=field):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["sources"][0].pop(field)

                issues = validate_tree(tree)

                self.assertIn(
                    ("FIELD_REQUIRED", f"/sources/0/{field}"),
                    {(issue.code, issue.path) for issue in issues},
                )

        cases = (
            ("extra", "unexpected", True, "FIELD_UNKNOWN"),
            ("invalid id", "id", "bad id", "ID_INVALID"),
            ("title type", "title", [], "FIELD_TYPE_INVALID"),
            ("citation type", "citation", {}, "FIELD_TYPE_INVALID"),
            ("layer type", "layer", [], "FIELD_TYPE_INVALID"),
            ("layer value", "layer", "website", "SOURCE_LAYER_INVALID"),
            ("url type", "url", [], "FIELD_TYPE_INVALID"),
            ("repository type", "repository", 42, "FIELD_TYPE_INVALID"),
            ("accessed type", "accessed", {}, "FIELD_TYPE_INVALID"),
            ("notes type", "notes", [], "FIELD_TYPE_INVALID"),
            (
                "supports type",
                "supports_relationships",
                {},
                "FIELD_TYPE_INVALID",
            ),
            (
                "supports unknown relationship",
                "supports_relationships",
                ["relationship-missing"],
                "SOURCE_RELATIONSHIP_NOT_FOUND",
            ),
            (
                "supports unknown photo rights",
                "supports_photo_rights",
                ["photo-missing"],
                "SOURCE_PHOTO_NOT_FOUND",
            ),
            (
                "supports unknown person",
                "supports_people",
                ["person-missing"],
                "SOURCE_PERSON_NOT_FOUND",
            ),
        )
        for label, field, value, code in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["sources"][0][field] = value

                issues = validate_tree(tree)

                self.assertIn(
                    (code, f"/sources/0/{field}"),
                    {(issue.code, issue.path) for issue in issues},
                )

    def test_cli_json_handles_unhashable_relationship_references(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["relationships"][0]["from"] = []
        with tempfile.TemporaryDirectory() as temporary_directory:
            tree_path = Path(temporary_directory) / "tree.json"
            tree_path.write_text(json.dumps(tree), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(tree_path), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("FIELD_TYPE_INVALID", {issue["code"] for issue in payload})

    def test_story_keys_must_reference_people(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["stories"]["person-missing"] = []

        issues = validate_tree(tree)

        self.assertIn("STORY_PERSON_NOT_FOUND", {issue.code for issue in issues})

    def test_photo_keys_must_reference_people(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["photos"]["person-missing"] = []

        issues = validate_tree(tree)

        self.assertIn("PHOTO_PERSON_NOT_FOUND", {issue.code for issue in issues})

    def test_photo_ids_are_unique_across_every_owner(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        duplicate = copy.deepcopy(tree["photos"]["person-alex"][0])
        duplicate["path"] = "img/duplicate-owner.png"
        tree["photos"]["person-blair"] = [duplicate]

        issues = validate_tree(tree)

        self.assertIn("DUPLICATE_PHOTO_ID", {issue.code for issue in issues})

    def test_synthetic_example_is_valid(self) -> None:
        self.assertTrue(EXAMPLE.is_file(), "tree.example.json is missing")
        with EXAMPLE.open(encoding="utf-8") as example_file:
            self.assertEqual(validate_tree(json.load(example_file)), [])

    def test_schema_declares_strict_root_and_relationship_contracts(self) -> None:
        self.assertTrue(SCHEMA.is_file(), "tree.schema.json is missing")
        with SCHEMA.open(encoding="utf-8") as schema_file:
            schema = json.load(schema_file)

        root_keys = {
            "schema_version",
            "project",
            "people",
            "relationships",
            "walls",
            "stories",
            "photos",
            "sources",
        }
        self.assertEqual(set(schema["required"]), root_keys)
        self.assertEqual(set(schema["properties"]), root_keys)
        self.assertFalse(schema["additionalProperties"])

        relationships = schema["properties"]["relationships"]["items"]["oneOf"]
        self.assertEqual(len(relationships), 2)
        self.assertTrue(all(branch["additionalProperties"] is False for branch in relationships))
        self.assertIn("allOf", relationships[0])
        primary_rule = relationships[0]["allOf"][0]
        self.assertEqual(primary_rule["if"]["properties"]["confidence"]["const"], "primary")
        self.assertEqual(primary_rule["then"]["properties"]["citations"]["minItems"], 1)
        self.assertEqual(schema["$defs"]["citations"]["minItems"], 1)
        self.assertEqual(
            set(schema["$defs"]["event"]["required"]),
            {"confidence", "citations"},
        )
        self.assertEqual(
            set(schema["$defs"]["person"]["required"]),
            {"id", "name", "confidence", "citations"},
        )
        self.assertIn("layer", schema["$defs"]["source"]["required"])
        self.assertEqual(
            set(schema["$defs"]["source"]["properties"]["layer"]["enum"]),
            {"original", "authoritative", "derivative", "index", "other"},
        )
        self.assertIn("publication_rights", schema["$defs"]["photo"]["required"])
        self.assertEqual(
            set(schema["$defs"]["publicationRights"]["properties"]["status"]["enum"]),
            {"public-domain", "licensed", "permission", "restricted", "unknown"},
        )
        self.assertEqual(
            set(schema["$defs"]["publicationRights"]["required"]),
            {"status", "basis"},
        )
        rights_rule = schema["$defs"]["publicationRights"]["allOf"][0]
        self.assertEqual(
            set(rights_rule["if"]["properties"]["status"]["enum"]),
            {"public-domain", "licensed", "permission"},
        )
        self.assertEqual(rights_rule["then"]["required"], ["citations"])
        self.assertEqual(
            set(schema["$defs"]["wall"]["properties"]["status"]["enum"]),
            {
                "ONLINE-EXHAUSTED",
                "OFFLINE-ONLY",
                "GATED",
                "TOOLING-GATED",
                "SUBSCRIPTION-REQUIRED",
            },
        )

    def test_root_contract_rejects_missing_and_unknown_keys(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        del tree["sources"]
        tree["unexpected"] = []

        issues = validate_tree(tree)
        codes = {issue.code for issue in issues}

        self.assertIn("ROOT_KEY_MISSING", codes)
        self.assertIn("ROOT_KEY_UNKNOWN", codes)

    def test_root_fields_must_have_declared_types(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["project"] = []

        issues = validate_tree(tree)

        self.assertIn("FIELD_TYPE_INVALID", {issue.code for issue in issues})

    def test_schema_version_must_be_one(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["schema_version"] = "2.0"

        issues = validate_tree(tree)

        self.assertIn(
            ("SCHEMA_VERSION_INVALID", "/schema_version"),
            {(issue.code, issue.path) for issue in issues},
        )

    def test_project_shape_matches_schema(self) -> None:
        cases = (
            ("missing name", lambda project: project.pop("name"), "FIELD_REQUIRED", "/project/name"),
            (
                "unknown field",
                lambda project: project.update({"unexpected": True}),
                "FIELD_UNKNOWN",
                "/project/unexpected",
            ),
            ("invalid id", lambda project: project.update({"id": "bad id"}), "ID_INVALID", "/project/id"),
            (
                "invalid name type",
                lambda project: project.update({"name": []}),
                "FIELD_TYPE_INVALID",
                "/project/name",
            ),
            (
                "invalid description type",
                lambda project: project.update({"description": 42}),
                "FIELD_TYPE_INVALID",
                "/project/description",
            ),
        )
        for label, mutate, code, path in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                mutate(tree["project"])

                issues = validate_tree(tree)

                self.assertIn((code, path), {(issue.code, issue.path) for issue in issues})

    def test_person_shape_matches_schema(self) -> None:
        required = ("id", "name", "confidence", "citations")
        for field in required:
            with self.subTest(missing=field):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["people"][0].pop(field)

                issues = validate_tree(tree)

                self.assertIn(
                    ("FIELD_REQUIRED", f"/people/0/{field}"),
                    {(issue.code, issue.path) for issue in issues},
                )

        cases = (
            ("missing name", lambda person: person.pop("name"), "FIELD_REQUIRED", "/people/0/name"),
            (
                "unknown field",
                lambda person: person.update({"unexpected": True}),
                "FIELD_UNKNOWN",
                "/people/0/unexpected",
            ),
            ("invalid id", lambda person: person.update({"id": "bad id"}), "ID_INVALID", "/people/0/id"),
            (
                "invalid name type",
                lambda person: person.update({"name": []}),
                "FIELD_TYPE_INVALID",
                "/people/0/name",
            ),
            (
                "invalid aliases",
                lambda person: person.update({"aliases": "Alex"}),
                "FIELD_TYPE_INVALID",
                "/people/0/aliases",
            ),
            (
                "invalid privacy",
                lambda person: person.update({"privacy": "secret"}),
                "FIELD_VALUE_INVALID",
                "/people/0/privacy",
            ),
            (
                "invalid confidence",
                lambda person: person.update({"confidence": "certain"}),
                "FIELD_VALUE_INVALID",
                "/people/0/confidence",
            ),
            (
                "empty citations",
                lambda person: person.update({"citations": []}),
                "PERSON_WITHOUT_CITATION",
                "/people/0/citations",
            ),
        )
        for label, mutate, code, path in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                mutate(tree["people"][0])

                issues = validate_tree(tree)

                self.assertIn((code, path), {(issue.code, issue.path) for issue in issues})

    def test_person_identity_citation_must_explicitly_support_that_person(self) -> None:
        cases = (
            (
                "unbound source",
                lambda tree: tree["sources"][0].update({"supports_people": []}),
                "PERSON_WITHOUT_DIRECT_SOURCE",
            ),
            (
                "primary identity with derivative source",
                lambda tree: tree["sources"][0].update({"layer": "derivative"}),
                "PERSON_PRIMARY_WITHOUT_DIRECT_SOURCE",
            ),
        )
        for label, mutate, expected in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                mutate(tree)

                issues = validate_tree(tree)

                self.assertIn(
                    (expected, "/people/0/citations"),
                    {(issue.code, issue.path) for issue in issues},
                )

        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["sources"].append(
            {
                "id": "source-unrelated",
                "title": "Unrelated record",
                "citation": "Synthetic unrelated record.",
                "layer": "original",
                "supports_people": ["person-blair"],
            }
        )
        tree["people"][0]["citations"].append("source-unrelated")

        issues = validate_tree(tree)

        self.assertIn(
            ("PERSON_WITHOUT_DIRECT_SOURCE", "/people/0/citations"),
            {(issue.code, issue.path) for issue in issues},
        )

    def test_duplicate_source_id_cannot_smuggle_relationship_or_photo_support(self) -> None:
        for label, forged_first in (("forged entry first", True), ("forged entry second", False)):
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                real_source = tree["sources"][0]
                self.assertEqual(real_source["id"], "source-birth-register")
                # The real entry never supports person-blair; the forged
                # duplicate claims it does.
                real_source["supports_people"] = ["person-alex"]
                forged_source = copy.deepcopy(real_source)
                forged_source["supports_people"] = ["person-alex", "person-blair"]
                tree["sources"] = (
                    [forged_source, real_source] if forged_first else [real_source, forged_source]
                )

                issues = validate_tree(tree)

                self.assertIn(
                    ("PERSON_WITHOUT_DIRECT_SOURCE", "/people/1/citations"),
                    {(issue.code, issue.path) for issue in issues},
                )

    def test_duplicate_source_id_cannot_smuggle_a_stronger_layer(self) -> None:
        for label, forged_first in (("forged entry first", True), ("forged entry second", False)):
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                real_source = tree["sources"][0]
                self.assertEqual(real_source["id"], "source-birth-register")
                # The real entry is derivative; the forged duplicate claims the
                # original layer every primary claim in the fixture leans on.
                real_source["layer"] = "derivative"
                forged_source = copy.deepcopy(real_source)
                forged_source["layer"] = "original"
                tree["sources"] = (
                    [forged_source, real_source] if forged_first else [real_source, forged_source]
                )

                issues = validate_tree(tree)

                found = {(issue.code, issue.path) for issue in issues}
                for code, path in (
                    ("PERSON_PRIMARY_WITHOUT_DIRECT_SOURCE", "/people/0/citations"),
                    ("EVENT_PRIMARY_WITHOUT_DIRECT_SOURCE", "/people/0/birth/citations"),
                    ("EDGE_PRIMARY_WITHOUT_DIRECT_SOURCE", "/relationships/0/citations"),
                ):
                    self.assertIn((code, path), found)

    def test_duplicate_entry_id_cannot_borrow_another_entrys_direct_source(self) -> None:
        def forge_person(tree: dict, forged_first: bool) -> list[tuple[str, str]]:
            real, other = tree["people"]
            forged = copy.deepcopy(real)
            forged["name"] = "Forged Example"
            forged["birth"]["place"] = "Forgeton"
            forged["death"]["date"] = "1899-12-31"
            tree["people"] = [forged, real, other] if forged_first else [real, other, forged]
            index = 0 if forged_first else 2
            return [
                ("PERSON_WITHOUT_DIRECT_SOURCE", f"/people/{index}/citations"),
                ("PERSON_PRIMARY_WITHOUT_DIRECT_SOURCE", f"/people/{index}/citations"),
                ("EVENT_WITHOUT_DIRECT_SOURCE", f"/people/{index}/birth/citations"),
                ("EVENT_PRIMARY_WITHOUT_DIRECT_SOURCE", f"/people/{index}/birth/citations"),
                ("PUBLIC_PERSON_WITHOUT_DEATH_EVIDENCE", f"/people/{index}/death"),
            ]

        def forge_relationship(tree: dict, forged_first: bool) -> list[tuple[str, str]]:
            real, unknown_edge = tree["relationships"]
            forged = copy.deepcopy(real)
            forged["from"], forged["to"] = real["to"], real["from"]
            tree["relationships"] = (
                [forged, real, unknown_edge] if forged_first else [real, unknown_edge, forged]
            )
            index = 0 if forged_first else 2
            return [("EDGE_PRIMARY_WITHOUT_DIRECT_SOURCE", f"/relationships/{index}/citations")]

        def forge_photo(tree: dict, forged_first: bool) -> list[tuple[str, str]]:
            real = tree["photos"]["person-alex"][0]
            forged = copy.deepcopy(real)
            forged["path"] = "img/forged-example.png"
            forged["alt"] = "A forged portrait placeholder"
            tree["photos"]["person-alex"] = [forged, real] if forged_first else [real, forged]
            index = 0 if forged_first else 1
            return [
                (
                    "PHOTO_WITHOUT_RIGHTS_SOURCE",
                    f"/photos/person-alex/{index}/publication_rights/citations",
                )
            ]

        for collection, forge in (
            ("people", forge_person),
            ("relationships", forge_relationship),
            ("photos", forge_photo),
        ):
            for order, forged_first in (("forged first", True), ("forged second", False)):
                with self.subTest(collection=collection, order=order):
                    tree = copy.deepcopy(load_fixture("valid-tree.json"))
                    # Same id, same citations, different content: a source bound
                    # to that id cannot say which entry it backs, so the forged
                    # entry must not inherit the real entry's direct support.
                    expected = forge(tree, forged_first)

                    found = {(issue.code, issue.path) for issue in validate_tree(tree)}

                    for code, path in expected:
                        self.assertIn((code, path), found)

    def test_person_event_shape_matches_schema(self) -> None:
        cases = (
            ("event type", [], "FIELD_TYPE_INVALID", "/people/0/birth"),
            ("empty event", {}, "FIELD_VALUE_INVALID", "/people/0/birth"),
            (
                "unknown field",
                {"unexpected": True},
                "FIELD_UNKNOWN",
                "/people/0/birth/unexpected",
            ),
            ("date type", {"date": []}, "FIELD_TYPE_INVALID", "/people/0/birth/date"),
            (
                "confidence type",
                {"confidence": []},
                "FIELD_TYPE_INVALID",
                "/people/0/birth/confidence",
            ),
            (
                "confidence value",
                {"confidence": "certain"},
                "FIELD_VALUE_INVALID",
                "/people/0/birth/confidence",
            ),
            (
                "citations type",
                {"citations": {}},
                "CITATION_MALFORMED",
                "/people/0/birth/citations",
            ),
            (
                "citations empty",
                {"confidence": "secondary", "citations": []},
                "EVENT_WITHOUT_CITATION",
                "/people/0/birth/citations",
            ),
        )
        for label, event, code, path in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["people"][0]["birth"] = event

                issues = validate_tree(tree)

                self.assertIn((code, path), {(issue.code, issue.path) for issue in issues})

    def test_person_event_citations_are_source_references(self) -> None:
        for event_name in ("birth", "death"):
            for citation, code in ((42, "CITATION_MALFORMED"), ("source-missing", "CITATION_SOURCE_NOT_FOUND")):
                with self.subTest(event=event_name, citation=citation):
                    tree = copy.deepcopy(load_fixture("valid-tree.json"))
                    tree["people"][0][event_name]["citations"] = [citation]

                    issues = validate_tree(tree)

                    self.assertIn(
                        code,
                        {issue.code for issue in issues},
                    )

    def test_primary_event_requires_an_original_or_authoritative_source(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["sources"][0]["layer"] = "derivative"

        issues = validate_tree(tree)

        self.assertIn("EVENT_PRIMARY_WITHOUT_DIRECT_SOURCE", {issue.code for issue in issues})

    def test_event_citation_must_explicitly_support_its_person(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["sources"][0]["supports_people"] = ["person-jordan"]

        issues = validate_tree(tree)

        event_issue_paths = {
            issue.path
            for issue in issues
            if issue.code == "EVENT_WITHOUT_DIRECT_SOURCE"
        }
        self.assertIn("/people/0/birth/citations", event_issue_paths)
        self.assertIn("/people/0/death/citations", event_issue_paths)
        self.assertIn(
            "EVENT_PRIMARY_WITHOUT_DIRECT_SOURCE",
            {issue.code for issue in issues},
        )

        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["sources"].append(
            {
                "id": "source-unrelated",
                "title": "Unrelated record",
                "citation": "Synthetic unrelated record.",
                "layer": "original",
                "supports_people": ["person-blair"],
            }
        )
        tree["people"][0]["birth"]["citations"].append("source-unrelated")

        issues = validate_tree(tree)

        self.assertIn(
            ("EVENT_WITHOUT_DIRECT_SOURCE", "/people/0/birth/citations"),
            {(issue.code, issue.path) for issue in issues},
        )

    def test_story_shape_and_citations_match_schema(self) -> None:
        required = ("id", "title", "text", "citations")
        for field in required:
            with self.subTest(missing=field):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["stories"]["person-alex"][0].pop(field)

                issues = validate_tree(tree)

                self.assertIn(
                    ("FIELD_REQUIRED", f"/stories/person-alex/0/{field}"),
                    {(issue.code, issue.path) for issue in issues},
                )

        cases = (
            ("container type", {}, "FIELD_TYPE_INVALID", "/stories/person-alex"),
            ("item type", [42], "FIELD_TYPE_INVALID", "/stories/person-alex/0"),
            (
                "invalid owner id",
                None,
                "ID_INVALID",
                "/stories/bad person",
            ),
            ("extra", {"unexpected": True}, "FIELD_UNKNOWN", "/stories/person-alex/0/unexpected"),
            ("invalid id", {"id": "bad id"}, "ID_INVALID", "/stories/person-alex/0/id"),
            ("title type", {"title": []}, "FIELD_TYPE_INVALID", "/stories/person-alex/0/title"),
            ("text type", {"text": {}}, "FIELD_TYPE_INVALID", "/stories/person-alex/0/text"),
            ("date type", {"date": []}, "FIELD_TYPE_INVALID", "/stories/person-alex/0/date"),
            (
                "citations type",
                {"citations": {}},
                "CITATION_MALFORMED",
                "/stories/person-alex/0/citations",
            ),
            (
                "missing source",
                {"citations": ["source-missing"]},
                "CITATION_SOURCE_NOT_FOUND",
                "/stories/person-alex/0/citations/0",
            ),
        )
        for label, mutation, code, path in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                if label == "container type":
                    tree["stories"]["person-alex"] = mutation
                elif label == "item type":
                    tree["stories"]["person-alex"] = mutation
                elif label == "invalid owner id":
                    tree["stories"]["bad person"] = []
                else:
                    tree["stories"]["person-alex"][0].update(mutation)

                issues = validate_tree(tree)

                self.assertIn((code, path), {(issue.code, issue.path) for issue in issues})

    def test_photo_shape_and_citations_match_schema(self) -> None:
        required = ("id", "path", "alt", "citations", "publication_rights")
        for field in required:
            with self.subTest(missing=field):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["photos"]["person-alex"][0].pop(field)

                issues = validate_tree(tree)

                self.assertIn(
                    ("FIELD_REQUIRED", f"/photos/person-alex/0/{field}"),
                    {(issue.code, issue.path) for issue in issues},
                )

        cases = (
            ("container type", {}, "FIELD_TYPE_INVALID", "/photos/person-alex"),
            ("item type", [42], "FIELD_TYPE_INVALID", "/photos/person-alex/0"),
            ("invalid owner id", None, "ID_INVALID", "/photos/bad person"),
            ("extra", {"unexpected": True}, "FIELD_UNKNOWN", "/photos/person-alex/0/unexpected"),
            ("invalid id", {"id": "bad id"}, "ID_INVALID", "/photos/person-alex/0/id"),
            ("path type", {"path": []}, "FIELD_TYPE_INVALID", "/photos/person-alex/0/path"),
            ("alt type", {"alt": {}}, "FIELD_TYPE_INVALID", "/photos/person-alex/0/alt"),
            ("caption type", {"caption": []}, "FIELD_TYPE_INVALID", "/photos/person-alex/0/caption"),
            ("date type", {"date": []}, "FIELD_TYPE_INVALID", "/photos/person-alex/0/date"),
            (
                "citations type",
                {"citations": {}},
                "CITATION_MALFORMED",
                "/photos/person-alex/0/citations",
            ),
            (
                "missing source",
                {"citations": ["source-missing"]},
                "CITATION_SOURCE_NOT_FOUND",
                "/photos/person-alex/0/citations/0",
            ),
            (
                "rights type",
                {"publication_rights": []},
                "FIELD_TYPE_INVALID",
                "/photos/person-alex/0/publication_rights",
            ),
            (
                "rights status",
                {
                    "publication_rights": {
                        "status": "available-online",
                        "basis": "Not sufficient.",
                        "citations": ["source-birth-register"],
                    }
                },
                "PHOTO_RIGHTS_STATUS_INVALID",
                "/photos/person-alex/0/publication_rights/status",
            ),
            (
                "rights citations empty",
                {
                    "publication_rights": {
                        "status": "permission",
                        "basis": "Synthetic permission.",
                        "citations": [],
                    }
                },
                "PHOTO_RIGHTS_WITHOUT_CITATION",
                "/photos/person-alex/0/publication_rights/citations",
            ),
        )
        for label, mutation, code, path in cases:
            with self.subTest(label=label):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                if label == "container type":
                    tree["photos"]["person-alex"] = mutation
                elif label == "item type":
                    tree["photos"]["person-alex"] = mutation
                elif label == "invalid owner id":
                    tree["photos"]["bad person"] = []
                else:
                    tree["photos"]["person-alex"][0].update(mutation)

                issues = validate_tree(tree)

                self.assertIn((code, path), {(issue.code, issue.path) for issue in issues})

        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["sources"][0]["supports_photo_rights"] = []
        self.assertIn(
            "PHOTO_WITHOUT_RIGHTS_SOURCE",
            {issue.code for issue in validate_tree(tree)},
        )

        for status in ("restricted", "unknown"):
            with self.subTest(honest_uncleared_status=status):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["photos"]["person-alex"][0]["publication_rights"] = {
                    "status": status,
                    "basis": "Publication clearance has not been established.",
                }
                self.assertEqual(validate_tree(tree), [])

                tree["photos"]["person-alex"][0]["publication_rights"]["citations"] = []
                self.assertIn(
                    "PHOTO_RIGHTS_WITHOUT_CITATION",
                    {issue.code for issue in validate_tree(tree)},
                )

    def test_unhashable_photo_rights_status_fails_closed(self) -> None:
        for malformed in ([], {}):
            with self.subTest(malformed_status=malformed):
                tree = copy.deepcopy(load_fixture("valid-tree.json"))
                tree["photos"]["person-alex"][0]["publication_rights"]["status"] = (
                    copy.deepcopy(malformed)
                )

                issues = validate_tree(tree)

                self.assertTrue(all(isinstance(issue, Issue) for issue in issues))
                self.assertIn(
                    Issue(
                        "FIELD_TYPE_INVALID",
                        "/photos/person-alex/0/publication_rights/status",
                        "Rights status must be a string.",
                    ),
                    issues,
                )

    def test_cli_reports_malformed_json_as_an_issue(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            tree_path = Path(temporary_directory) / "tree.json"
            tree_path.write_text("{not json", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(tree_path), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(result.returncode, 1)
        self.assertIn("INVALID_JSON", result.stdout)

    def test_cli_json_reports_invalid_utf8_as_an_issue(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            tree_path = Path(temporary_directory) / "tree.json"
            tree_path.write_bytes(b"\xff")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(tree_path), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload[0]["code"], "INVALID_ENCODING")

    def test_cli_reports_a_missing_file_as_an_issue(self) -> None:
        missing_path = FIXTURES / "does-not-exist.json"
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(missing_path), "--json"],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 1)
        self.assertIn("FILE_NOT_FOUND", result.stdout)

    def test_cli_returns_zero_for_valid_tree(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(FIXTURES / "valid-tree.json")],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_cli_json_returns_one_for_invalid_tree(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                str(FIXTURES / "uncited-primary-edge.json"),
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 1, result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("EDGE_PRIMARY_WITHOUT_CITATION", {issue["code"] for issue in payload})


if __name__ == "__main__":
    unittest.main()
