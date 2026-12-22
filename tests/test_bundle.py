import copy
import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from typing import Self
from unittest import mock
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
SCRIPTS = ROOT / "plugins" / "genealogy" / "scripts"
SCRIPT = SCRIPTS / "bundle.py"
README = ROOT / "README.md"
PUBLISH_COMMAND = ROOT / "plugins" / "genealogy" / "commands" / "publish.md"
TEMPLATE = ROOT / "plugins" / "genealogy" / "assets" / "repo-template"
OLDER_WALL_STATUSES = '["ONLINE-EXHAUSTED", "OFFLINE-ONLY", "GATED", "TOOLING-GATED"]'
sys.path.insert(0, str(SCRIPTS))

import bundle as bundle_module
from privacy_scan import public_local_media_paths


TREE_MARKER = bundle_module.TREE_MARKER
build_bundle = bundle_module.build_bundle
LOCAL_SOURCE_CONCURRENCY_ASSUMPTION = getattr(
    bundle_module, "LOCAL_SOURCE_CONCURRENCY_ASSUMPTION", ""
)


PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
CANONICAL_CSP_META = (
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
    "script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'\">"
)
JPEG_BYTES = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9"
    "PDkzODdASFxOQERXRTc4UG1RV19iZ2hnPk1xeXBkeFxlZ2P/wAALCAABAAEBAREA/8QAFAAB"
    "AAAAAAAAAAAAAAAAAAAAB//EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AQH//2Q=="
)


def jpeg_segment(marker: bytes, payload: bytes) -> bytes:
    return marker + (len(payload) + 2).to_bytes(2, "big") + payload


JPEG_WITH_PRIVATE_METADATA = JPEG_BYTES[:-2] + jpeg_segment(
    b"\xff\xe1", b"Exif\x00\x00GPSLatitude=fictional;email=hidden" + b"@example.test"
) + jpeg_segment(b"\xff\xfe", b"fictional comment") + JPEG_BYTES[-2:]


def load_fixture(name: str) -> dict:
    with (FIXTURES / name).open(encoding="utf-8") as fixture:
        return json.load(fixture)


def make_project(root: Path, tree: dict, *, media: bool = True) -> Path:
    (root / "data").mkdir(parents=True)
    (root / "static").mkdir()
    (root / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")
    (root / "static" / "index.html").write_text(
        '<!doctype html><html><head><meta charset="utf-8">'
        + CANONICAL_CSP_META
        + "<title>Archive</title>"
        + "</head><body>"
        + TREE_MARKER,
        encoding="utf-8",
    )
    if media:
        (root / "img").mkdir()
        (root / "img" / "alex-example.png").write_bytes(PNG_BYTES)
    return root / "publish" / "index.html"


def run_bundle(project: Path, output: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(project), "--output", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )


class BundleTests(unittest.TestCase):
    def test_valid_tree_inlines_safe_json_and_copies_only_referenced_media(self) -> None:
        tree = load_fixture("valid-tree.json")
        tree["people"][0]["summary"] = "Safe even with </script><script>bad()</script> text."
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, tree)
            (project / "img" / "unreferenced.png").write_bytes(PNG_BYTES)

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            html = output.read_text(encoding="utf-8")
            self.assertIn('id="genealogy-tree-data"', html)
            self.assertIn("Alex Example", html)
            self.assertNotIn("</script><script>bad()", html)
            self.assertIn("\\u003c/script\\u003e", html)
            embedded = html.split('type="application/json">', 1)[1].split("</script>", 1)[0]
            self.assertEqual(
                json.loads(embedded)["people"][0]["summary"],
                tree["people"][0]["summary"],
            )
            self.assertEqual(
                (project / "publish" / "img" / "alex-example.png").read_bytes(),
                PNG_BYTES,
            )
            self.assertFalse((project / "publish" / "img" / "unreferenced.png").exists())
            self.assertFalse((project / "publish" / "data" / "tree.json").exists())

    def test_private_tree_fails_closed_and_removes_stale_index(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, load_fixture("private-publish.json"), media=False)
            output.parent.mkdir()
            output.write_text("stale private output", encoding="utf-8")

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1)
            self.assertIn("PERSON_NOT_PUBLISHABLE", result.stdout)
            self.assertFalse(output.exists())

    def test_invalid_evidence_tree_fails_closed(self) -> None:
        tree = load_fixture("valid-tree.json")
        tree["relationships"][0]["citations"] = []
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, tree)

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1)
            self.assertIn("EDGE_PRIMARY_WITHOUT_CITATION", result.stdout)
            self.assertFalse(output.exists())

    def test_output_must_be_exact_publish_index_inside_project(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            make_project(project, load_fixture("valid-tree.json"))
            output = project / "elsewhere" / "index.html"

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1)
            self.assertIn("OUTPUT_PATH_INVALID", result.stdout)
            self.assertFalse(output.exists())

    def test_output_symlink_cannot_escape_publish(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            container = Path(temporary_directory)
            project = container / "project"
            project.mkdir()
            output = make_project(project, load_fixture("valid-tree.json"))
            output.parent.mkdir()
            outside = container / "outside.html"
            outside.write_text("do not overwrite", encoding="utf-8")
            output.symlink_to(outside)

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1)
            self.assertIn("OUTPUT_PATH_ESCAPE", result.stdout)
            self.assertIn("PUBLISH_SYMLINK", result.stdout)
            self.assertTrue(output.is_symlink())
            self.assertEqual(outside.read_text(encoding="utf-8"), "do not overwrite")

    def test_media_traversal_is_rejected_without_output(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["photos"]["person-alex"][0]["path"] = "../secret.jpg"
        with tempfile.TemporaryDirectory() as temporary_directory:
            container = Path(temporary_directory)
            project = container / "project"
            project.mkdir()
            output = make_project(project, tree, media=False)
            (container / "secret.jpg").write_bytes(b"secret")

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1)
            self.assertIn("MEDIA_PATH_INVALID", result.stdout)
            self.assertFalse(output.exists())

    def test_media_symlink_escape_is_rejected_without_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            container = Path(temporary_directory)
            project = container / "project"
            project.mkdir()
            output = make_project(project, load_fixture("valid-tree.json"), media=False)
            (project / "img").mkdir()
            outside = container / "outside.png"
            outside.write_bytes(PNG_BYTES)
            (project / "img" / "alex-example.png").symlink_to(outside)

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1)
            self.assertIn("MEDIA_PATH_ESCAPE", result.stdout)
            self.assertFalse(output.exists())

    def test_media_symlink_cannot_bypass_forbidden_source_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, load_fixture("valid-tree.json"), media=False)
            (project / "img").mkdir()
            (project / "research").mkdir()
            private_media = project / "research" / "portrait.png"
            private_media.write_bytes(PNG_BYTES)
            (project / "img" / "alex-example.png").symlink_to(private_media)

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1)
            self.assertIn("MEDIA_PATH_FORBIDDEN", result.stdout)
            self.assertFalse(output.exists())

    def test_media_symlink_must_resolve_inside_img_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, load_fixture("valid-tree.json"), media=False)
            (project / "img").mkdir()
            (project / "assets").mkdir()
            outside_img = project / "assets" / "portrait.png"
            outside_img.write_bytes(PNG_BYTES)
            (project / "img" / "alex-example.png").symlink_to(outside_img)

            issues = build_bundle(project, output)

            self.assertIn("MEDIA_PATH_FORBIDDEN", {issue.code for issue in issues})
            self.assertFalse(output.exists())

    def test_tree_input_symlink_escape_is_rejected_without_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            container = Path(temporary_directory)
            project = container / "project"
            project.mkdir()
            output = make_project(project, load_fixture("valid-tree.json"))
            outside = container / "outside-tree.json"
            outside.write_text(json.dumps(load_fixture("valid-tree.json")), encoding="utf-8")
            (project / "data" / "tree.json").unlink()
            (project / "data" / "tree.json").symlink_to(outside)

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1)
            self.assertIn("PROJECT_INPUT_ESCAPE", result.stdout)
            self.assertFalse(output.exists())

    def test_forbidden_media_directory_and_existing_publish_artifact_are_rejected(self) -> None:
        tree = copy.deepcopy(load_fixture("valid-tree.json"))
        tree["photos"]["person-alex"][0]["path"] = "research/portrait.png"
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, tree, media=False)
            (project / "research").mkdir()
            (project / "research" / "portrait.png").write_bytes(PNG_BYTES)
            output.parent.mkdir()
            secret = output.parent / "private-notes.txt"
            secret.write_text("leave me alone", encoding="utf-8")

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1)
            self.assertTrue(
                "MEDIA_PATH_FORBIDDEN" in result.stdout
                or "PUBLISH_PRIVATE_ARTIFACT" in result.stdout
            )
            self.assertFalse(output.exists())
            self.assertTrue(secret.exists())

    def test_existing_source_tree_in_publish_is_rejected_by_allowlist(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, load_fixture("valid-tree.json"))
            output.parent.mkdir()
            source_tree = output.parent / "source-tree.json"
            source_tree.write_text("{}", encoding="utf-8")

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1)
            self.assertIn("PUBLISH_SOURCE_TREE", result.stdout)
            self.assertFalse(output.exists())
            self.assertTrue(source_tree.exists())

    def test_missing_template_marker_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, load_fixture("valid-tree.json"))
            (project / "static" / "index.html").write_text(
                "<!doctype html><title>No marker</title>", encoding="utf-8"
            )

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1)
            self.assertIn("TEMPLATE_MARKER_MISSING", result.stdout)
            self.assertFalse(output.exists())

    def test_hostile_custom_template_fails_and_retires_generated_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, load_fixture("valid-tree.json"))
            self.assertEqual(build_bundle(project, output), [])
            email = "hidden" + "@example.test"
            machine_path = "/" + "Users/example/Library/Application Support/Browser/Profile/source.pdf"
            credential = "Cook" + "ie: sessionid=fictional-secret"
            hostile_template = (
                '<!doctype html><html><head><meta charset="utf-8">'
                + CANONICAL_CSP_META
                + "</head><body>"
                + f"<p>{email}</p>"
                + f"<p>{machine_path}</p>"
                + f"<p>{credential}</p>"
                + '<script src="https://cdn.example.test/tracker.js"></script>'
                + TREE_MARKER
            )
            (project / "static" / "index.html").write_text(
                hostile_template, encoding="utf-8"
            )

            issues = build_bundle(project, output)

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
            self.assertFalse(output.exists())
            self.assertFalse((project / "publish" / "img" / "alex-example.png").exists())

    def test_missing_or_altered_csp_template_fails_without_output(self) -> None:
        cases = (
            ("missing", "<!doctype html>" + TREE_MARKER),
            (
                "altered",
                '<!doctype html><html><head><meta charset="utf-8">'
                + CANONICAL_CSP_META.replace("default-src 'none'", "default-src 'self'")
                + "</head><body>"
                + TREE_MARKER,
            ),
        )
        for label, template in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as temporary_directory:
                project = Path(temporary_directory)
                output = make_project(project, load_fixture("valid-tree.json"))
                (project / "static" / "index.html").write_text(
                    template, encoding="utf-8"
                )

                issues = build_bundle(project, output)

                self.assertIn("PUBLISH_CSP_INVALID", {issue.code for issue in issues})
                self.assertFalse(output.exists())

    def test_malformed_media_strings_never_traceback_and_retire_stale_snapshot(self) -> None:
        cases = (
            ("http://[bad", "MEDIA_EXTERNAL_FORBIDDEN"),
            ("img/bad\x00name.png", "MEDIA_PATH_INVALID"),
        )
        for raw_path, expected_code in cases:
            with self.subTest(raw_path=repr(raw_path)), tempfile.TemporaryDirectory() as temporary_directory:
                project = Path(temporary_directory)
                output = make_project(project, load_fixture("valid-tree.json"))
                self.assertEqual(build_bundle(project, output), [])
                self.assertTrue((project / "publish" / "img" / "alex-example.png").exists())

                tree = load_fixture("valid-tree.json")
                tree["photos"]["person-alex"][0]["path"] = raw_path
                (project / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")

                direct_issues = build_bundle(project, output)
                cli_result = run_bundle(project, output)

                self.assertIn(expected_code, {issue.code for issue in direct_issues})
                self.assertEqual(cli_result.returncode, 1)
                self.assertIn(expected_code, cli_result.stdout)
                self.assertNotIn("Traceback", cli_result.stderr)
                self.assertFalse(output.exists())
                self.assertFalse((project / "publish" / "img" / "alex-example.png").exists())

    def test_public_snapshot_is_retired_when_person_becomes_living_or_private(self) -> None:
        for privacy in ("living", "private"):
            with self.subTest(privacy=privacy), tempfile.TemporaryDirectory() as temporary_directory:
                project = Path(temporary_directory)
                tree = load_fixture("valid-tree.json")
                output = make_project(project, tree)
                self.assertEqual(build_bundle(project, output), [])

                tree["people"][0]["privacy"] = privacy
                (project / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")
                issues = build_bundle(project, output)

                self.assertIn("PERSON_NOT_PUBLISHABLE", {issue.code for issue in issues})
                self.assertFalse(output.exists())
                self.assertFalse((project / "publish" / "img" / "alex-example.png").exists())

    def test_nonallowlisted_artifact_is_preserved_and_reported_while_snapshot_retires(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            tree = load_fixture("valid-tree.json")
            output = make_project(project, tree)
            self.assertEqual(build_bundle(project, output), [])
            private_note = project / "publish" / "private-notes.txt"
            private_note.write_text("preserve me", encoding="utf-8")
            tree["people"][0]["privacy"] = "living"
            (project / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")

            issues = build_bundle(project, output)

            self.assertIn("PUBLISH_PRIVATE_ARTIFACT", {issue.code for issue in issues})
            self.assertTrue(private_note.exists())
            self.assertFalse(output.exists())
            self.assertFalse((project / "publish" / "img" / "alex-example.png").exists())

    def test_successful_rebuild_replaces_snapshot_and_removes_unreferenced_media(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            tree = load_fixture("valid-tree.json")
            tree["photos"]["person-alex"].append(
                {
                    "id": "photo-second",
                    "path": "img/second.png",
                    "alt": "Second synthetic image",
                    "citations": ["source-birth-register"],
                    "publication_rights": tree["photos"]["person-alex"][0][
                        "publication_rights"
                    ],
                }
            )
            tree["sources"][0]["supports_photo_rights"].append("photo-second")
            output = make_project(project, tree)
            (project / "img" / "second.png").write_bytes(PNG_BYTES)
            self.assertEqual(build_bundle(project, output), [])
            self.assertTrue((project / "publish" / "img" / "second.png").exists())

            tree["photos"]["person-alex"] = tree["photos"]["person-alex"][:1]
            tree["sources"][0]["supports_photo_rights"].remove("photo-second")
            (project / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")

            self.assertEqual(build_bundle(project, output), [])
            self.assertFalse((project / "publish" / "img" / "second.png").exists())
            self.assertTrue((project / "publish" / "img" / "alex-example.png").exists())

    def test_write_failure_retires_prior_generated_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, load_fixture("valid-tree.json"))
            self.assertEqual(build_bundle(project, output), [])

            with mock.patch.object(bundle_module.os, "replace", side_effect=OSError("simulated")):
                issues = build_bundle(project, output)

            self.assertIn("BUNDLE_WRITE_ERROR", {issue.code for issue in issues})
            self.assertFalse(output.exists())
            self.assertFalse((project / "publish" / "img" / "alex-example.png").exists())
            self.assertFalse(
                any(path.name.startswith(".genealogy-") for path in project.iterdir())
            )

    def test_snapshot_retirement_preserves_non_img_raster_and_user_text(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            tree = load_fixture("valid-tree.json")
            output = make_project(project, tree)
            self.assertEqual(build_bundle(project, output), [])
            manual_raster = project / "publish" / "manual-family.png"
            manual_raster.write_bytes(PNG_BYTES)
            user_text = project / "publish" / "notes.txt"
            user_text.write_text("preserve", encoding="utf-8")
            tree["people"][0]["privacy"] = "living"
            (project / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")

            issues = build_bundle(project, output)

            self.assertTrue(manual_raster.exists())
            self.assertTrue(user_text.exists())
            self.assertIn("PUBLISH_FILE_NOT_ALLOWLISTED", {issue.code for issue in issues})
            self.assertFalse(output.exists())
            self.assertFalse((project / "publish" / "img" / "alex-example.png").exists())

    def test_failed_install_and_failed_restore_preserve_recovery_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, load_fixture("valid-tree.json"))
            self.assertEqual(build_bundle(project, output), [])
            real_replace = bundle_module.os.replace
            calls = 0

            def fail_install_and_restore(source, destination):
                nonlocal calls
                calls += 1
                if calls == 1:
                    return real_replace(source, destination)
                raise OSError(f"simulated replace failure {calls}")

            with mock.patch.object(
                bundle_module.os, "replace", side_effect=fail_install_and_restore
            ):
                issues = build_bundle(project, output)

            self.assertIn("BUNDLE_ROLLBACK_FAILED", {issue.code for issue in issues})
            recovery_dirs = list(project.glob(".genealogy-rollback-*"))
            self.assertEqual(len(recovery_dirs), 1)
            recovery_snapshot = recovery_dirs[0] / "publish"
            self.assertTrue((recovery_snapshot / "index.html").exists())
            self.assertTrue((recovery_snapshot / "img" / "alex-example.png").exists())
            rollback_issue = next(
                issue for issue in issues if issue.code == "BUNDLE_ROLLBACK_FAILED"
            )
            self.assertIn(str(recovery_snapshot), rollback_issue.message)

    def test_failed_install_with_successful_restore_cleans_recovery_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, load_fixture("valid-tree.json"))
            self.assertEqual(build_bundle(project, output), [])
            real_replace = bundle_module.os.replace
            calls = 0

            def fail_install_only(source, destination):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("simulated install failure")
                return real_replace(source, destination)

            with mock.patch.object(bundle_module.os, "replace", side_effect=fail_install_only):
                issues = build_bundle(project, output)

            self.assertIn("BUNDLE_WRITE_ERROR", {issue.code for issue in issues})
            self.assertNotIn("BUNDLE_ROLLBACK_FAILED", {issue.code for issue in issues})
            self.assertFalse(list(project.glob(".genealogy-rollback-*")))
            self.assertFalse(output.exists())

    def test_publish_ownership_is_explicit_in_docs_and_cli_help(self) -> None:
        readme = README.read_text(encoding="utf-8").casefold()
        publish_command = PUBLISH_COMMAND.read_text(encoding="utf-8").casefold()
        help_result = subprocess.run(
            [sys.executable, str(SCRIPT), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )

        for content in (readme, publish_command, help_result.stdout.casefold()):
            self.assertIn("tool-owned", content)
            self.assertIn("disposable", content)
            self.assertIn("publish/", content)
        self.assertIn(".gitignore", readme)

    def test_svg_and_extension_content_mismatch_are_rejected(self) -> None:
        cases = (
            ("img/active.svg", b'<svg><script>alert(1)</script></svg>', "MEDIA_TYPE_FORBIDDEN"),
            ("img/alex-example.png", b'<svg><script>alert(1)</script></svg>', "MEDIA_CONTENT_MISMATCH"),
        )
        for media_path, content, expected_code in cases:
            with self.subTest(media_path=media_path), tempfile.TemporaryDirectory() as temporary_directory:
                project = Path(temporary_directory)
                tree = load_fixture("valid-tree.json")
                tree["photos"]["person-alex"][0]["path"] = media_path
                output = make_project(project, tree, media=False)
                target = project.joinpath(*Path(media_path).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)

                issues = build_bundle(project, output)

                self.assertIn(expected_code, {issue.code for issue in issues})
                self.assertFalse(output.exists())

    def test_external_http_media_is_rejected_without_output(self) -> None:
        tree = load_fixture("valid-tree.json")
        tree["photos"]["person-alex"][0]["path"] = "https://images.example.test/photo.png"
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, tree, media=False)

            issues = build_bundle(project, output)

            self.assertIn("MEDIA_EXTERNAL_FORBIDDEN", {issue.code for issue in issues})
            self.assertFalse(output.exists())
            self.assertFalse((project / "publish" / "img").exists())

    def test_sanitized_jpeg_is_copied(self) -> None:
        tree = load_fixture("valid-tree.json")
        tree["photos"]["person-alex"][0]["path"] = "img/alex-example.jpg"
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, tree, media=False)
            (project / "img").mkdir()
            (project / "img" / "alex-example.jpg").write_bytes(JPEG_BYTES)

            issues = build_bundle(project, output)

            self.assertEqual(issues, [])
            self.assertEqual(
                (project / "publish" / "img" / "alex-example.jpg").read_bytes(),
                JPEG_BYTES,
            )

    def test_jpeg_metadata_fails_before_copy_retires_snapshot_and_publish_scan_rejects(self) -> None:
        tree = load_fixture("valid-tree.json")
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, tree)
            self.assertEqual(build_bundle(project, output), [])

            tree["photos"]["person-alex"][0]["path"] = "img/alex-example.jpg"
            (project / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")
            (project / "img" / "alex-example.jpg").write_bytes(JPEG_WITH_PRIVATE_METADATA)

            issues = build_bundle(project, output)

            self.assertIn("MEDIA_METADATA_PRESENT", {issue.code for issue in issues})
            self.assertFalse(output.exists())
            self.assertFalse((project / "publish" / "img" / "alex-example.png").exists())
            self.assertFalse((project / "publish" / "img" / "alex-example.jpg").exists())

            publish_dir = project / "publish"
            (publish_dir / "img").mkdir(parents=True, exist_ok=True)
            (publish_dir / "index.html").write_text(
                '<!doctype html><html><head><meta charset="utf-8">'
                + CANONICAL_CSP_META
                + "</head>",
                encoding="utf-8",
            )
            (publish_dir / "img" / "alex-example.jpg").write_bytes(
                JPEG_WITH_PRIVATE_METADATA
            )
            publish_issues = bundle_module.scan_publish_dir(
                publish_dir, allowed_media={Path("img/alex-example.jpg")}
            )

            self.assertIn(
                "MEDIA_METADATA_PRESENT",
                {issue.code for issue in publish_issues},
            )

    def test_source_copy_documents_local_non_hostile_concurrency_boundary(self) -> None:
        self.assertIn("non-hostile", LOCAL_SOURCE_CONCURRENCY_ASSUMPTION.casefold())


def make_template_project(root: Path, tree: dict, *, older_viewer: bool) -> Path:
    """A project with the bundled viewer, optionally rewritten to predate SUBSCRIPTION-REQUIRED."""
    shutil.copytree(
        TEMPLATE, root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"), dirs_exist_ok=True
    )
    (root / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")
    (root / "img").mkdir(exist_ok=True)
    (root / "img" / "alex-example.png").write_bytes(PNG_BYTES)
    if older_viewer:
        viewer = root / "static" / "index.html"
        html, count = re.subn(
            r"(const WALL_STATUS_VALUES = new Set\()\[[^\]]*\](\))",
            lambda match: match.group(1) + OLDER_WALL_STATUSES + match.group(2),
            viewer.read_text(encoding="utf-8"),
        )
        assert count == 1, "bundled viewer no longer declares WALL_STATUS_VALUES"
        viewer.write_text(html, encoding="utf-8")
    return root / "publish" / "index.html"


class ViewerOutdatedGuardTests(unittest.TestCase):
    def test_older_viewer_refuses_a_newer_wall_status_and_retires_stale_output(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "project"
            output = make_template_project(
                project, load_fixture("subscription-wall.json"), older_viewer=True
            )
            output.parent.mkdir()
            output.write_text("stale generated snapshot", encoding="utf-8")

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("VIEWER_OUTDATED /walls/0/status:", result.stdout)
            self.assertIn("'SUBSCRIPTION-REQUIRED'", result.stdout)
            self.assertIn("predates it", result.stdout)
            self.assertIn("Upgrade the project viewer", result.stdout)
            self.assertIn(
                'follow the "Upgrade the viewer" section of the project\'s README.md.',
                result.stdout,
            )
            readme = (project / "README.md").read_text(encoding="utf-8")
            self.assertIn("\n## Upgrade the viewer\n", readme)
            self.assertFalse(output.exists())
            self.assertFalse(any(project.glob(".genealogy-stage-*")))

    def test_older_viewer_still_bundles_the_statuses_it_declares(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "project"
            output = make_template_project(
                project, load_fixture("valid-tree.json"), older_viewer=True
            )

            result = run_bundle(project, output)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(output.is_file())

    def test_custom_viewer_without_a_declaration_is_not_blocked_by_the_guard(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            output = make_project(project, load_fixture("subscription-wall.json"))

            issues = build_bundle(project, output)

            self.assertEqual(issues, [])
            self.assertTrue(output.is_file())

    def test_current_bundled_viewer_accepts_a_subscription_required_wall(self: Self) -> None:
        # Needs the viewer lane's static/index.html edit adding SUBSCRIPTION-REQUIRED.
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "project"
            output = make_template_project(
                project, load_fixture("subscription-wall.json"), older_viewer=False
            )

            issues = build_bundle(project, output)

            self.assertEqual(issues, [])
            self.assertTrue(output.is_file())

    def test_declaration_parsing_recognises_only_a_plain_string_set(self: Self) -> None:
        parse = bundle_module._viewer_wall_statuses
        self.assertEqual(
            parse('const WALL_STATUS_VALUES = new Set(["GATED", "OFFLINE-ONLY",]);'),
            {"GATED", "OFFLINE-ONLY"},
        )
        self.assertIsNone(parse("<script>const other = 1;</script>"))
        self.assertIsNone(parse("const WALL_STATUS_VALUES = new Set([LIST]);"))
        self.assertIsNone(parse("const WALL_STATUS_VALUES = new Set([]);"))


class MediaOwnerDerivationTests(unittest.TestCase):
    """The bundle copier and the privacy allowlist must derive one public set."""

    def media_project(self, root: Path) -> None:
        (root / "img").mkdir()
        (root / "img" / "alex-example.png").write_bytes(PNG_BYTES)
        (root / "img" / "blake-example.png").write_bytes(PNG_BYTES)

    def test_media_sources_survive_a_malformed_people_container(self) -> None:
        # The copier derived its public set inline and raised TypeError on a
        # non-list people, while scan_tree already fail-closed on the same tree.
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory).resolve()
            self.media_project(root)
            tree = {
                "people": None,
                "photos": {"person-alex": [{"path": "img/alex-example.png"}]},
            }

            media, issues = bundle_module._media_sources(tree, root)

            self.assertEqual(media, [])
            self.assertEqual(issues, [])

    def test_copied_media_matches_the_allowlist_across_duplicate_id_orders(self) -> None:
        public_entry = {"id": "person-alex", "privacy": "public"}
        living_entry = {"id": "person-alex", "privacy": "living"}
        other_entry = {"id": "person-blake", "privacy": "living"}
        for label, people in (
            ("public first", [public_entry, living_entry, other_entry]),
            ("public last", [other_entry, living_entry, public_entry]),
        ):
            with self.subTest(label=label):
                with tempfile.TemporaryDirectory() as temporary_directory:
                    root = Path(temporary_directory).resolve()
                    self.media_project(root)
                    tree = {
                        "people": copy.deepcopy(people),
                        "photos": {
                            "person-alex": [{"path": "img/alex-example.png"}],
                            "person-blake": [{"path": "img/blake-example.png"}],
                        },
                    }

                    media, issues = bundle_module._media_sources(tree, root)
                    allowed, _ = public_local_media_paths(tree)

                    self.assertEqual(issues, [])
                    # A copier that widens past the allowlist publishes a
                    # non-public person's photo; one that narrows drops a
                    # cleared image. Both derivations must name the same file.
                    self.assertEqual({source.relative for source in media}, allowed)
                    self.assertEqual(allowed, {Path("img/alex-example.png")})


if __name__ == "__main__":
    unittest.main()
