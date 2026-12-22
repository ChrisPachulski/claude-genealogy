import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from typing import Self
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "genealogy"
SCRIPT = PLUGIN / "scripts" / "init_project.py"
TEMPLATE = PLUGIN / "assets" / "repo-template"
WORKING_DOCS = PLUGIN / "assets" / "docs"
WORKING_DOC_NAMES = (
    "RESUME-HERE.md",
    "STATUS.md",
    "SYNTHESIS.md",
    "FAMILY-TREE.md",
    "agent-report.md",
    "grist-brief.md",
)


class InitProjectTests(unittest.TestCase):
    def run_init(self, destination: Path, *, cwd: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(destination)],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_scaffolds_from_bundled_template_when_called_outside_source_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            parent = Path(temporary_directory)
            destination = parent / "new-archive"

            result = self.run_init(destination, cwd=parent)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(str(destination.resolve()), result.stdout)
            for relative in (
                "README.md",
                "PRODUCT.md",
                "DESIGN.md",
                "MACHINE.example.md",
                "TEMPLATE-LICENSE",
                ".gitignore",
                "serve.py",
                "static/index.html",
                "data/tree.schema.json",
                "data/tree.example.json",
                "data/tree.json",
            ):
                self.assertTrue((destination / relative).is_file(), relative)
            for relative in ("research", ".planning", "img"):
                self.assertTrue((destination / relative).is_dir(), relative)
            self.assertFalse((destination / "publish").exists())
            self.assertEqual(
                json.loads((destination / "data" / "tree.json").read_text(encoding="utf-8")),
                json.loads((TEMPLATE / "data" / "tree.example.json").read_text(encoding="utf-8")),
            )
            self.assertFalse(any(destination.rglob("__pycache__")))
            self.assertFalse(any(destination.rglob("*.pyc")))

    def test_copies_the_working_document_templates_into_planning(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            parent = Path(temporary_directory)
            destination = parent / "new-archive"

            result = self.run_init(destination, cwd=parent)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            planning = destination / ".planning"
            self.assertEqual(
                sorted(path.name for path in planning.iterdir()),
                sorted(WORKING_DOC_NAMES),
            )
            for name in WORKING_DOC_NAMES:
                self.assertEqual(
                    (planning / name).read_bytes(),
                    (WORKING_DOCS / name).read_bytes(),
                    name,
                )

    def test_prints_the_created_path_then_three_next_steps(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            parent = Path(temporary_directory)
            destination = parent / "new-archive"

            result = self.run_init(destination, cwd=parent)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(
                result.stdout.splitlines(),
                [
                    f"Created genealogy workspace at {destination.resolve()}",
                    "Next steps:",
                    "  1. This is a sample with two made-up people. To start with your own family, run"
                    " /genealogy:init with no arguments.",
                    "  2. In Claude Code, run /genealogy:audit, then /genealogy:render.",
                    "  3. Preview: from the project directory run python3 serve.py, then open the"
                    " exact address it prints.",
                ],
            )

    def test_a_missing_working_document_refuses_without_creating_anything(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            parent = Path(temporary_directory)
            plugin = parent / "installed-plugin"
            (plugin / "scripts").mkdir(parents=True)
            shutil.copyfile(SCRIPT, plugin / "scripts" / "init_project.py")
            shutil.copytree(TEMPLATE, plugin / "assets" / "repo-template")
            shutil.copytree(WORKING_DOCS, plugin / "assets" / "docs")
            (plugin / "assets" / "docs" / "STATUS.md").unlink()
            workspace = parent / "workspace"
            workspace.mkdir()
            destination = workspace / "new-archive"

            result = subprocess.run(
                [sys.executable, str(plugin / "scripts" / "init_project.py"), str(destination)],
                cwd=workspace,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("STATUS.md", result.stderr)
            self.assertFalse(destination.exists())
            self.assertEqual(list(workspace.iterdir()), [])

    def test_refuses_every_existing_destination_without_modifying_it(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            parent = Path(temporary_directory)
            destination = parent / "existing"
            destination.mkdir()
            sentinel = destination / "keep.txt"
            sentinel.write_text("preserve me", encoding="utf-8")

            result = self.run_init(destination, cwd=parent)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("already exists", result.stderr.casefold())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve me")
            self.assertEqual(sorted(path.name for path in destination.iterdir()), ["keep.txt"])

    def test_refuses_a_symlink_destination_without_following_it(self) -> None:
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks are unavailable")
        with tempfile.TemporaryDirectory() as temporary_directory:
            parent = Path(temporary_directory)
            target = parent / "target"
            target.mkdir()
            sentinel = target / "keep.txt"
            sentinel.write_text("preserve me", encoding="utf-8")
            destination = parent / "linked-archive"
            destination.symlink_to(target, target_is_directory=True)

            result = self.run_init(destination, cwd=parent)

            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve me")
            self.assertEqual(sorted(path.name for path in target.iterdir()), ["keep.txt"])

    def test_requires_an_existing_real_parent_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            parent = Path(temporary_directory)
            destination = parent / "missing" / "archive"

            result = self.run_init(destination, cwd=parent)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("parent directory", result.stderr.casefold())
            self.assertFalse(destination.exists())


if __name__ == "__main__":
    unittest.main()
