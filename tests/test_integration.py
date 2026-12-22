import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from typing import Self
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "genealogy"
SCRIPTS = PLUGIN / "scripts"
EVALS = PLUGIN / "evals"
FIXTURES = EVALS / "fixtures"
GOLDEN_TREE = EVALS / "public-domain-tree.json"
SHOWCASE_TREE = EVALS / "showcase-tree.json"
TEMPLATE = PLUGIN / "assets" / "repo-template"
SOURCE_MENU = PLUGIN / "skills" / "genealogy" / "references" / "source-menu.md"
README = ROOT / "README.md"
ROOT_GITIGNORE = ROOT / ".gitignore"

sys.path.insert(0, str(SCRIPTS))

from bundle import build_bundle
from coverage_check import coverage, coverage_issues
from privacy_scan import scan_publish_dir, scan_tree
from tree_validate import validate_tree


def load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as source:
        return json.load(source)


def canonical_search(value: object) -> object:
    """Normalize an exact registered search without inventing fuzzy matching."""
    if isinstance(value, str):
        return " ".join(value.casefold().split())
    if isinstance(value, list):
        return tuple(canonical_search(item) for item in value)
    if isinstance(value, dict):
        return tuple(
            (key, canonical_search(value[key]))
            for key in sorted(value)
        )
    return value


def copy_template(destination: Path) -> None:
    shutil.copytree(
        TEMPLATE,
        destination,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )


class IncidentRegressionTests(unittest.TestCase):
    def test_validator_and_privacy_incidents_fail_with_declared_codes(self) -> None:
        runners = {
            "tree_validate": validate_tree,
            "privacy_scan": scan_tree,
        }
        for filename in (
            "confidence-laundering.json",
            "conflation.json",
            "living-person.json",
        ):
            with self.subTest(filename=filename):
                envelope = load_json(FIXTURES / filename)
                self.assertIn(envelope["gate"], runners)
                actual_codes = {
                    issue.code for issue in runners[envelope["gate"]](envelope["tree"])
                }
                self.assertEqual(actual_codes, set(envelope["expected_codes"]))

    def test_online_exhausted_search_rejects_regrind(self) -> None:
        envelope = load_json(FIXTURES / "churn.json")
        exhausted = {
            canonical_search(entry["search"])
            for entry in envelope["prior_searches"]
            if entry["status"] == "ONLINE-EXHAUSTED"
        }
        actual_codes = (
            ["REJECT_REGRIND"]
            if canonical_search(envelope["proposed_search"]) in exhausted
            else []
        )

        self.assertEqual(envelope["gate"], "research_registry")
        self.assertEqual(actual_codes, envelope["expected_codes"])
        policy = SOURCE_MENU.read_text(encoding="utf-8").casefold()
        self.assertIn("do-not-re-grind registry", policy)
        self.assertIn("repeat a registered search without a new identifier", policy)


class PublicDomainGoldenTests(unittest.TestCase):
    def test_golden_tree_passes_strict_validation_and_privacy(self) -> None:
        tree = load_json(GOLDEN_TREE)

        self.assertEqual(validate_tree(tree), [])
        self.assertEqual(scan_tree(tree), [])
        self.assertEqual(
            {person["name"] for person in tree["people"]},
            {"George Washington", "Martha Washington"},
        )
        self.assertTrue(all(person.get("privacy") == "public" for person in tree["people"]))
        self.assertTrue(
            all(person.get("death", {}).get("citations") for person in tree["people"])
        )
        self.assertEqual(tree["relationships"][0]["confidence"], "secondary")
        self.assertTrue(tree["relationships"][0]["citations"])
        self.assertFalse(
            any(
                relationship.get("confidence") == "primary"
                for relationship in tree["relationships"]
            )
        )
        self.assertEqual(tree["photos"], {})
        self.assertEqual(
            {source.get("accessed") for source in tree["sources"]},
            {"2026-07-18"},
        )
        self.assertEqual(
            {source["url"] for source in tree["sources"]},
            {
                "https://www.nps.gov/gewa/learn/historyculture/george-washington.htm",
                "https://www.nps.gov/people/martha-washington.htm",
                "https://www.loc.gov/collections/george-washington-papers/articles-and-essays/timeline/the-colonial-period/",
            },
        )

    def test_coverage_reports_missing_narratives_and_photos_honestly(self) -> None:
        tree = load_json(GOLDEN_TREE)
        report = coverage(tree)
        issues = coverage_issues(tree)

        self.assertEqual(report["people"], 2)
        self.assertEqual(report["stories"], 0)
        self.assertEqual(report["photos"], 0)
        self.assertEqual(report["missing_stories"], 2)
        self.assertEqual(report["missing_photos"], 2)
        self.assertEqual(report["story_coverage"], 0.0)
        self.assertEqual(report["photo_coverage"], 0.0)
        self.assertEqual(
            {issue.code for issue in issues},
            {"PERSON_MISSING_STORIES", "PERSON_MISSING_PHOTOS"},
        )

        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "coverage_check.py"), str(GOLDEN_TREE), "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        cli_report = json.loads(result.stdout)
        self.assertEqual(cli_report["coverage"], report)
        self.assertEqual(len(cli_report["issues"]), 4)

    def test_golden_tree_bundles_to_one_public_file_with_exact_embedded_data(self) -> None:
        golden = load_json(GOLDEN_TREE)
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "project"
            copy_template(project)
            (project / "data" / "tree.json").write_text(
                json.dumps(golden, indent=2) + "\n",
                encoding="utf-8",
            )
            output = project / "publish" / "index.html"

            pre_bundle_privacy = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "privacy_scan.py"),
                    str(project / "data" / "tree.json"),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                pre_bundle_privacy.returncode,
                0,
                pre_bundle_privacy.stdout + pre_bundle_privacy.stderr,
            )
            self.assertEqual(build_bundle(project, output), [])

            publish = output.parent
            public_files = sorted(
                path.relative_to(publish).as_posix()
                for path in publish.rglob("*")
                if path.is_file() or path.is_symlink()
            )
            self.assertEqual(public_files, ["index.html"])
            self.assertEqual(scan_publish_dir(publish), [])
            post_bundle_privacy = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "privacy_scan.py"),
                    str(project / "data" / "tree.json"),
                    "--publish-dir",
                    str(publish),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                post_bundle_privacy.returncode,
                0,
                post_bundle_privacy.stdout + post_bundle_privacy.stderr,
            )
            self.assertFalse(any(project.glob(".genealogy-stage-*")))
            html = output.read_text(encoding="utf-8")
            embedded = html.split(
                '<script id="genealogy-tree-data" type="application/json">', 1
            )[1].split("</script>", 1)[0]
            embedded_tree = json.loads(embedded)
            self.assertEqual(embedded_tree, golden)
            public_surface = "\n".join(
                [*public_files, json.dumps(embedded_tree, sort_keys=True)]
            ).casefold()
            for private_marker in (
                "research/",
                ".planning/",
                "data/tree.json",
                "browser-state",
                "cookie",
                "session",
                "profile",
                "raw-evidence",
                str(ROOT).casefold(),
            ):
                self.assertNotIn(private_marker, public_surface)

    def test_failed_private_bundle_leaves_no_public_artifact(self) -> None:
        private_tree = load_json(FIXTURES / "living-person.json")["tree"]
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "project"
            copy_template(project)
            (project / "data" / "tree.json").write_text(
                json.dumps(private_tree, indent=2) + "\n",
                encoding="utf-8",
            )
            output = project / "publish" / "index.html"

            issues = build_bundle(project, output)

            self.assertIn("PERSON_NOT_PUBLISHABLE", {issue.code for issue in issues})
            self.assertFalse(output.exists())
            self.assertFalse(output.parent.exists())
            self.assertFalse(any(project.glob(".genealogy-stage-*")))

    def test_malformed_photo_rights_status_retires_stale_snapshot_without_raising(self) -> None:
        malformed_tree = load_json(ROOT / "tests" / "fixtures" / "valid-tree.json")
        malformed_tree["photos"]["person-alex"][0]["publication_rights"]["status"] = []
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "project"
            copy_template(project)
            (project / "data" / "tree.json").write_text(
                json.dumps(malformed_tree, indent=2) + "\n",
                encoding="utf-8",
            )
            output = project / "publish" / "index.html"
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text("<html>stale generated snapshot</html>", encoding="utf-8")

            issues = build_bundle(project, output)

            self.assertIn(
                "FIELD_TYPE_INVALID",
                {issue.code for issue in issues},
            )
            self.assertFalse(output.exists())
            self.assertFalse(any(project.glob(".genealogy-stage-*")))

    def test_operational_secret_and_machine_path_cannot_reach_bundle_output(self) -> None:
        tree = load_json(GOLDEN_TREE)
        local_home = "/" + "Users/example/Library/Application Support/Browser/Profile/source.pdf"
        tree["sources"][0]["url"] = "file:" + "//" + local_home
        tree["sources"][0]["notes"] = "Cookie: sessionid=fictional-secret"

        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "project"
            copy_template(project)
            (project / "data" / "tree.json").write_text(
                json.dumps(tree, indent=2) + "\n",
                encoding="utf-8",
            )
            output = project / "publish" / "index.html"

            issues = build_bundle(project, output)

            self.assertTrue(
                {"PRIVACY_LOCAL_FILE_URL", "PRIVACY_MACHINE_PATH", "PRIVACY_CREDENTIAL"}
                <= {issue.code for issue in issues}
            )
            self.assertFalse(output.exists())
            self.assertFalse(output.parent.exists())


class ShowcaseArchiveTests(unittest.TestCase):
    def test_showcase_validates_scans_clean_and_bundles(self: Self) -> None:
        tree = load_json(SHOWCASE_TREE)

        self.assertEqual(validate_tree(tree), [])
        self.assertEqual(scan_tree(tree), [])
        for script in ("tree_validate.py", "privacy_scan.py"):
            with self.subTest(script=script):
                result = subprocess.run(
                    [sys.executable, str(SCRIPTS / script), str(SHOWCASE_TREE)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "project"
            copy_template(project)
            (project / "data" / "tree.json").write_text(
                json.dumps(tree, indent=2) + "\n",
                encoding="utf-8",
            )
            output = project / "publish" / "index.html"

            self.assertEqual(build_bundle(project, output), [])
            self.assertEqual(scan_publish_dir(output.parent), [])
            html = output.read_text(encoding="utf-8")
            embedded = html.split(
                '<script id="genealogy-tree-data" type="application/json">', 1
            )[1].split("</script>", 1)[0]
            self.assertEqual(json.loads(embedded), tree)

    def test_showcase_headline_counts_and_states(self: Self) -> None:
        tree = load_json(SHOWCASE_TREE)
        relationships = tree["relationships"]
        states = [
            "unresolved" if relationship.get("unknown") else relationship["confidence"]
            for relationship in relationships
        ]

        self.assertEqual(len(tree["people"]), 12)
        self.assertEqual(len(relationships), 19)
        self.assertEqual(
            {state: states.count(state) for state in set(states)},
            {"primary": 12, "secondary": 4, "hypothesis": 1, "unresolved": 2},
        )
        self.assertEqual(len(tree["walls"]), 2)
        self.assertEqual(
            sorted(wall["status"] for wall in tree["walls"]),
            ["OFFLINE-ONLY", "SUBSCRIPTION-REQUIRED"],
        )
        self.assertEqual(len(tree["sources"]), 9)
        self.assertEqual(sum(len(items) for items in tree["stories"].values()), 5)
        self.assertEqual(tree["photos"], {})
        report = coverage(tree)
        self.assertEqual(report["claims"], 58)
        self.assertEqual(report["uncited_claims"], 0)
        self.assertEqual(report["citations"], 80)

    def test_showcase_exercises_the_viewer_edge_cases(self: Self) -> None:
        tree = load_json(SHOWCASE_TREE)
        people = tree["people"]
        events = [person[name] for person in people for name in ("birth", "death")]
        given_names = [person["name"].split()[0] for person in people]

        self.assertTrue(all(person["privacy"] == "public" for person in people))
        self.assertTrue(
            all(person["death"]["confidence"] in {"primary", "secondary"} for person in people)
        )
        self.assertTrue(any(given_names.count(name) > 1 for name in given_names))
        self.assertTrue(any(len(person["id"]) >= 60 for person in people))
        self.assertTrue(any(len(event["date"]) == 4 for event in events))
        self.assertTrue(any(event["confidence"] == "hypothesis" for event in events))
        multi_cited = [
            claim
            for claim in [*people, *events, *tree["relationships"]]
            if len(claim.get("citations", [])) > 1
        ]
        self.assertGreaterEqual(len(multi_cited), 3)
        unresolved_walls = {
            relationship["wall_id"]
            for relationship in tree["relationships"]
            if relationship.get("unknown")
        }
        self.assertEqual(unresolved_walls, {wall["id"] for wall in tree["walls"]})

    def test_showcase_unknown_parent_edges_point_from_the_child(self: Self) -> None:
        # An unknown edge reads "from, <type> of, Unknown person": a wall about
        # someone's parent must therefore be typed "child", never "parent".
        tree = load_json(SHOWCASE_TREE)
        people = {person["id"]: person["name"] for person in tree["people"]}
        walls = {wall["id"]: wall for wall in tree["walls"]}
        parent_words = ("parent", "parents", "father", "mother")
        checked = 0
        for relationship in tree["relationships"]:
            if relationship.get("unknown") is not True:
                continue
            title = walls[relationship["wall_id"]]["title"].casefold()
            names_a_parent = any(f"{word} of" in title for word in parent_words)
            names_from_person = any(
                part in title for part in people[relationship["from"]].casefold().split()
            )
            if names_a_parent and names_from_person:
                checked += 1
                with self.subTest(relationship=relationship["id"]):
                    self.assertEqual(relationship["type"], "child")
        self.assertEqual(checked, 2)

    def test_showcase_is_visibly_fictional(self: Self) -> None:
        tree = load_json(SHOWCASE_TREE)

        self.assertIn("fictional", tree["project"]["description"].casefold())
        for source in tree["sources"]:
            with self.subTest(source=source["id"]):
                self.assertTrue(source["citation"].startswith("Fictional example record."))
                self.assertIn("fictional", source["title"].casefold())
                self.assertIn("(fictional)", source["repository"])
                self.assertNotIn("url", source)


class ReleaseIdentityTests(unittest.TestCase):
    def test_plugin_and_generated_template_license_notices_are_packaged(self) -> None:
        root_license = (ROOT / "LICENSE").read_text(encoding="utf-8")
        plugin_license = (PLUGIN / "LICENSE").read_text(encoding="utf-8")
        template_license = (TEMPLATE / "TEMPLATE-LICENSE").read_text(encoding="utf-8")

        self.assertEqual(plugin_license, root_license)
        self.assertIn("Apache License", plugin_license)
        self.assertIn("MIT License", template_license)
        self.assertIn("Permission is hereby granted", template_license)

    def test_python_verification_artifacts_are_ignored(self) -> None:
        rules = ROOT_GITIGNORE.read_text(encoding="utf-8").splitlines()

        self.assertIn("__pycache__/", rules)
        self.assertIn("*.py[cod]", rules)

    def test_manifest_readme_and_marketplace_share_one_version(self: Self) -> None:
        manifest = load_json(PLUGIN / ".claude-plugin" / "plugin.json")
        marketplace = load_json(ROOT / ".claude-plugin" / "marketplace.json")
        readme = README.read_text(encoding="utf-8")

        self.assertEqual(manifest["name"], "genealogy")
        self.assertEqual(manifest["version"], "0.6.1")
        self.assertEqual(marketplace["version"], manifest["version"])
        self.assertEqual(marketplace["plugins"][0]["name"], manifest["name"])
        self.assertIn("0.6.1", readme)
        self.assertNotIn("0.6.1` scaffold", readme)

    def test_readme_documents_release_runtime_and_verification_boundaries(self) -> None:
        readme = README.read_text(encoding="utf-8")
        lowered = " ".join(readme.casefold().split())
        for command in ("init", "research", "pull", "check", "audit", "render", "publish", "status"):
            self.assertIn(f"/genealogy:{command}", readme)
        for phrase in (
            "python 3.11+",
            "standard library",
            "claude code",
            "development verification",
            "no enabled hooks",
            "gedcom",
            "dna",
            "offline",
            "living-relative",
            "source recipes",
            "design seed",
            "`publish/` is wholly tool-owned",
            "nonallowlisted files and symlinks are preserved",
            "deploy only a freshly validated snapshot",
            "behavioral instructions, not a capability sandbox",
            "do not prove which sites or tools the model accessed",
            "least-privilege",
            "the snapshot embeds its tree, so it needs no server",
        ):
            self.assertIn(phrase, lowered)
        for command in (
            "python3 plugins/genealogy/scripts/tree_validate.py PROJECT_ROOT/data/tree.json",
            "python3 plugins/genealogy/scripts/privacy_scan.py PROJECT_ROOT/data/tree.json",
            "python3 plugins/genealogy/scripts/coverage_check.py PROJECT_ROOT/data/tree.json --json",
            "python3 plugins/genealogy/scripts/bundle.py PROJECT_ROOT --output PROJECT_ROOT/publish/index.html",
            "python3 plugins/genealogy/scripts/privacy_scan.py PROJECT_ROOT/data/tree.json --publish-dir PROJECT_ROOT/publish",
            "python3 -m unittest discover -s tests -v",
            "claude --bare --plugin-dir plugins/genealogy plugin details genealogy",
        ):
            self.assertIn(command, readme)

    @unittest.skipUnless(shutil.which("claude"), "Claude CLI is not installed")
    def test_clean_local_plugin_inventory_has_only_the_documented_components(self) -> None:
        result = subprocess.run(
            [
                "claude",
                "--bare",
                "--plugin-dir",
                "plugins/genealogy",
                "plugin",
                "details",
                "genealogy",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output = result.stdout.casefold()
        self.assertIn("genealogy (genealogy) 0.6.1", output)
        self.assertIn(
            "skills (9)  audit, check, genealogy, init, publish, pull, render, research, status",
            output,
        )
        self.assertIn("agents (0)", output)
        self.assertIn("hooks (0)", output)
        self.assertIn("mcp servers (0)", output)


if __name__ == "__main__":
    unittest.main()
