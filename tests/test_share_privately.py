import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from typing import Self
from urllib.error import HTTPError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "genealogy"
SCRIPTS = PLUGIN / "scripts"
SHARE = SCRIPTS / "share_privately.py"
TEMPLATE = PLUGIN / "assets" / "private-share"
VIEWER = PLUGIN / "assets" / "repo-template" / "static" / "index.html"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(ROOT / "tests"))

from family_gedcom import gedcom_family  # noqa: E402
from family_tree import build_tree  # noqa: E402
from share_tree import check_stage, family_copy, family_page, fill_stage, living_people  # noqa: E402
from test_bundle import JPEG_WITH_PRIVATE_METADATA, PNG_BYTES  # noqa: E402
from test_public_tree import family  # noqa: E402


TODAY = date(2026, 12, 22)
NAMES = re.compile(r"Rose Kestrel|Hester|Silas|Edgar|Marrow", re.IGNORECASE)
FAKE_NETLIFY = """#!{python}
import json, os, pathlib, sys
here = pathlib.Path.cwd()
files = {{str(path.relative_to(here)): path.read_text(encoding="utf-8") for path in here.rglob("*") if path.is_file()}}
report = {{"arguments": sys.argv[1:], "folder": str(here), "files": files}}
pathlib.Path(os.environ["FAKE_REPORT"]).write_text(json.dumps(report), encoding="utf-8")
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""


def living_family() -> dict:
    tree = family()
    del tree["project"]["start_person"]  # the viewer on this branch may not know the field yet
    tree["people"][2]["birth"]["date"] = "1960-06-04"
    return tree


def make_project(folder: Path, tree: dict) -> Path:
    for name in ("data", "static", "img"):
        (folder / name).mkdir(parents=True)
    (folder / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")
    (folder / "static" / "index.html").write_bytes(VIEWER.read_bytes())
    return folder


def run_share(*arguments: object, **more: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SHARE), *map(str, arguments)],
        capture_output=True, text=True, encoding="utf-8", check=False, env=os.environ | more,
    )


class FamilyCopyTests(unittest.TestCase):
    def test_everyone_is_on_the_page_and_living_people_show_only_a_birth_year(self: Self) -> None:
        tree = living_family()
        before = copy.deepcopy(tree)
        made, issues = family_copy(tree, full_dates=False, today=TODAY)

        self.assertEqual((tree, issues), (before, []))
        self.assertEqual([entry["name"] for entry in made["people"]], [entry["name"] for entry in tree["people"]])
        self.assertEqual(made["people"][2]["birth"]["date"], "1960")
        self.assertEqual(made["people"][0], tree["people"][0])
        self.assertEqual(living_people(made), ["Rose Kestrel"])
        self.assertEqual(family_copy(tree, full_dates=True, today=TODAY), (tree, []))

    def test_a_living_birthday_is_shortened_wherever_it_is_written(self: Self) -> None:
        for written in (
            "4 June 1960", "4th of June 1960", "June 4, 1960", "4 JUN 1960", "1960-06-04", "04/06/1960", "6/4/60",
            "4.6.1960", "4 juin 1960", "4. Juni 1960", "4 czerwca 1960", "4 June",
        ):
            tree = living_family()
            tree["people"][0]["notes"] = f"Her daughter came on {written}, a hot day."
            tree["sources"][2]["title"] = f"Birth entry, {written}"
            made, issues = family_copy(tree, full_dates=False, today=TODAY)
            with self.subTest(written):
                self.assertEqual(issues, [])
                self.assertNotIn(written, json.dumps(made, ensure_ascii=False))
                self.assertIn("a hot day", made["people"][0]["notes"])

    def test_other_wordings_of_a_birth_date_that_an_import_kept_are_left_out(self: Self) -> None:
        text = (
            "0 HEAD\n1 CHAR UTF-8\n0 @I1@ INDI\n1 NAME Rose /Kestrel/\n1 BIRT\n2 DATE @#DHEBREW@ 13 CSH 5760\n"
            "1 BIRT\n2 DATE 4 JUN 1999\n1 BIRT\n2 DATE 1998\n1 NOTE Likes boats.\n0 TRLR\n"
        )
        project = {"id": "test", "name": "Test"}
        tree = build_tree(gedcom_family(text.encode()), project=project, start=0, today=TODAY, told=False)
        self.assertIn("13 CSH 5760", tree["people"][0]["notes"])
        made, issues = family_copy(tree, full_dates=False, today=TODAY)

        self.assertEqual(issues, [])
        self.assertNotRegex(json.dumps(made), "CSH|4 June")
        self.assertIn("Another birth given: 1998.\nLikes boats.", made["people"][0]["notes"])

    def test_both_days_of_a_double_year_are_shortened(self: Self) -> None:
        tree = living_family()
        tree["people"][2]["birth"]["date"] = "30 January 1899 or 1900"
        tree["people"][0]["notes"] = "Her daughter came on 30 January 1899, or was it 30 JAN 1900?"
        made, issues = family_copy(tree, full_dates=False, today=TODAY)

        self.assertEqual((made["people"][2]["birth"]["date"], issues), ("1899 to 1900", []))
        self.assertEqual(made["people"][0]["notes"], "Her daughter came on 1899, or was it 1900?")

    def test_other_dates_stay(self: Self) -> None:
        tree = living_family()
        tree["people"][0]["notes"] = "Married 14 June 1960. Moved on 4 July 1961. Sailed on 4 June 1935 and June 4, 1936. Buried 2 May 1970."
        made, _ = family_copy(tree, full_dates=False, today=TODAY)

        self.assertIn("14 June 1960", made["people"][0]["notes"])
        for kept in ("4 July 1961", "4 June 1935", "June 4, 1936"):
            self.assertIn(kept, made["people"][0]["notes"])

    def test_someone_old_without_a_death_record_still_counts_as_living(self: Self) -> None:
        tree = living_family()
        tree["people"][2]["birth"]["date"] = "1850-06-04"
        made, issues = family_copy(tree, full_dates=False, today=TODAY)

        self.assertEqual((made["people"][2]["birth"]["date"], issues), ("1850", []))
        self.assertEqual(living_people(made), ["Rose Kestrel"])

    def test_rough_and_unclear_birth_dates(self: Self) -> None:
        for written, shown in {
            "ABT 1950": "ABT 1950", "1950s": "1950s", "BET 4 JUN 1960 AND 8 JUN 1961": "1960 to 1961", "JUN 1960": "1960",
            "4 June": None, "12-May-60": None,
        }.items():
            tree = living_family()
            tree["people"][2]["birth"]["date"] = written
            with self.subTest(written):
                made, issues = family_copy(tree, full_dates=False, today=TODAY)
                self.assertEqual(issues, [])
                self.assertEqual(made["people"][2]["birth"].get("date"), shown)

    def test_a_birthday_in_an_id_stops_the_page(self: Self) -> None:
        tree = json.loads(json.dumps(living_family()).replace('"rose-kestrel"', '"rose-1960-06-04"'))
        _, issues = family_copy(tree, full_dates=False, today=TODAY)

        self.assertIn("LIVING_BIRTHDAY_SHOWN", {issue.code for issue in issues})

    def test_private_details_still_stop_the_page(self: Self) -> None:
        for note, code in {
            "Her mobile is 07700 900123.": "PRIVACY_PHONE",
            "Write to rose@example.invalid.": "PRIVACY_EMAIL",
            "Rose lives at 12 Invented Road, Testford.": "PRIVACY_STREET_ADDRESS",
            "Her national insurance number is QQ123456C.": "PRIVACY_ID_NUMBER",
            "password: millwheel77": "PRIVACY_CREDENTIAL",
            "Scan at /Users/example/Desktop/rose.png": "PRIVACY_MACHINE_PATH",
        }.items():
            tree = living_family()
            tree["people"][2]["notes"] = note
            with self.subTest(code):
                self.assertIn(code, {issue.code for issue in family_copy(tree, full_dates=False, today=TODAY)[1]})

    def test_an_invalid_tree_is_refused(self: Self) -> None:
        tree = living_family()
        tree["relationships"][0]["to"] = "nobody"
        self.assertTrue(family_copy(tree, full_dates=False, today=TODAY)[1])


class FamilyPageTests(unittest.TestCase):
    def photo_project(self: Self, folder: Path, data: bytes) -> Path:
        tree = living_family()
        tree["photos"] = {"rose-kestrel": [{
            "id": "photo-boat", "path": "img/boat.png", "alt": "A boat", "citations": ["source-rose-kestrel"],
            "publication_rights": {"status": "unknown", "basis": "Family photo"},
        }]}
        project = make_project(folder, tree)
        (project / "img" / "boat.png").write_bytes(data)
        return project

    def test_the_page_says_that_it_is_private_and_carries_its_photos(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            page, _, issues = family_page(self.photo_project(Path(temporary_directory) / "ours", PNG_BYTES), full_dates=False)

        self.assertEqual(issues, [])
        self.assertIn("Private copy for invited family. It includes living people", page)
        self.assertIn('href="/?signout"', page)
        self.assertIn("data:image/png;base64,", page)
        self.assertNotIn("passed the project's evidence and privacy checks", page)

    def test_the_notice_is_inside_the_header_so_the_viewer_leaves_room_for_it(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = make_project(Path(temporary_directory) / "ours", living_family())
            page, _, issues = family_page(project, full_dates=False)
            viewer = project / "static" / "index.html"
            viewer.write_text(VIEWER.read_text(encoding="utf-8").replace("<header", "<div").replace("</header>", "</div>"),
                              encoding="utf-8")
            without = family_page(project, full_dates=False)[2]

        self.assertEqual(issues, [])
        self.assertRegex(page, r'<header class="finding-aid"[^>]*>\n<p [^>]*>Private copy for invited family\.')
        self.assertEqual((page.count('href="/?signout"'), page.count("<header")), (1, 1))
        self.assertLess(page.index('href="/?signout"'), page.index("</header>"))
        self.assertNotIn("Private copy for invited family", VIEWER.read_text(encoding="utf-8"))
        self.assertEqual([issue.code for issue in without], ["TEMPLATE_MARKER_INVALID"])

    def test_a_photo_with_hidden_details_or_a_missing_photo_stops_the_page(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = self.photo_project(Path(temporary_directory) / "ours", PNG_BYTES)
            tree_path = project / "data" / "tree.json"
            tree_path.write_text(tree_path.read_text(encoding="utf-8").replace("boat.png", "boat.jpg"), encoding="utf-8")
            self.assertEqual([issue.code for issue in family_page(project, full_dates=False)[2]], ["MEDIA_NOT_FOUND"])
            (project / "img" / "boat.jpg").write_bytes(JPEG_WITH_PRIVATE_METADATA)
            self.assertEqual([issue.code for issue in family_page(project, full_dates=False)[2]], ["MEDIA_METADATA_PRESENT"])

    def test_the_open_part_of_the_site_is_only_the_sign_in_card(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            page = family_page(make_project(Path(temporary_directory) / "ours", living_family()), full_dates=False)[0]
            stage = Path(temporary_directory) / "stage"
            stage.mkdir()
            fill_stage(stage, page)
            check_stage(stage)
            holding = {path.relative_to(stage).as_posix() for path in stage.rglob("*")
                       if path.is_file() and NAMES.search(path.read_text(encoding="utf-8"))}
            self.assertEqual(holding, {"functions/tree/pages/part-0.mjs"})

            for name, change in {
                "public/family.html": page, "public/index.html": page, "netlify.toml": '[build]\n  publish = "."\n',
                "functions/tree/tree.mjs": "export const handler = () => ({ statusCode: 200 });\n",
            }.items():
                shutil.rmtree(stage)
                stage.mkdir()
                fill_stage(stage, page)
                (stage / name).write_text(change, encoding="utf-8")
                with self.subTest(name), self.assertRaisesRegex(ValueError, "nothing was deployed"):
                    check_stage(stage)

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_a_large_page_in_many_letters_comes_back_whole(self: Self) -> None:
        page = "".join(["<p>", '"\\ é 林 \N{CROSSED SWORDS} \N{GRINNING FACE}' * 160_000, "</p>"])
        with tempfile.TemporaryDirectory() as temporary_directory:
            stage = Path(temporary_directory)
            parts = fill_stage(stage, page)
            result = subprocess.run(
                ["node", "--test", "test/tree.test.mjs"], cwd=stage, capture_output=True, text=True, check=False
            )

        self.assertGreater(parts, 1)
        self.assertEqual(result.returncode, 0, result.stdout[-3000:])


class ShareCommandTests(unittest.TestCase):
    def test_setting_up_puts_no_family_data_in_the_folder(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = make_project(Path(temporary_directory) / "ours", living_family())
            before = {path: path.read_bytes() for path in project.rglob("*") if path.is_file()}
            result = run_share(project)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("On the page: 4 people, 5 links, 0 photos.", result.stdout)
            self.assertIn("Treated as living, because no record proves a death: 1. The page shows only the year they were born.\n  - Rose Kestrel", result.stdout)
            self.assertIn("Nothing is online.", result.stdout)
            made = {path for path in project.rglob("*") if path.is_file()} - set(before)
            self.assertEqual({path.name for path in made}, {".gitignore", "settings.json", "STEPS.md"})
            self.assertFalse(any(NAMES.search(path.read_text(encoding="utf-8")) for path in made))
            self.assertTrue(all(path.read_bytes() == data for path, data in before.items()))

    @unittest.skipUnless(shutil.which("git"), "Git is not installed")
    def test_git_never_sees_the_folder_even_in_an_older_project(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = make_project(Path(temporary_directory) / "ours", living_family())
            self.assertEqual(run_share(project).returncode, 0)
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)
            seen = subprocess.run(
                ["git", "status", "--porcelain", "--untracked-files=all"], cwd=project, capture_output=True, text=True, check=True
            )
            self.assertNotIn("private-share", seen.stdout)
        self.assertIn("/private-share/", (PLUGIN / "assets" / "repo-template" / ".gitignore").read_text(encoding="utf-8"))

    def test_a_folder_that_belongs_to_someone_else_is_left_alone(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = make_project(Path(temporary_directory) / "ours", living_family())
            (project / "private-share").mkdir()
            (project / "private-share" / "keep.txt").write_text("mine", encoding="utf-8")
            result = run_share(project)

            self.assertEqual(result.returncode, 1)
            self.assertIn("did not make", result.stderr)
            self.assertEqual([path.name for path in (project / "private-share").iterdir()], ["keep.txt"])

    def test_nothing_is_deployed_without_a_site_or_with_a_blocked_page(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            folder = Path(temporary_directory)
            environment = self.fake_netlify(folder)
            project = make_project(folder / "ours", living_family())
            result = run_share(project, "--deploy", "live", **environment)
            self.assertEqual(result.returncode, 1)
            self.assertIn("There is no Netlify site yet.", result.stderr)

            tree = living_family()
            tree["people"][2]["notes"] = "Her mobile is 07700 900123."
            (project / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")
            result = run_share(project, "--site", "quiet-mill-page", "--deploy", "live", **environment)
            self.assertEqual(result.returncode, 1)
            self.assertIn("PRIVACY_PHONE /people/2/notes", result.stderr)
            self.assertFalse((folder / "report.json").exists())

    def fake_netlify(self: Self, folder: Path) -> dict[str, str]:
        tools = folder / "tools"
        tools.mkdir()
        (tools / "netlify").write_text(FAKE_NETLIFY.format(python=sys.executable), encoding="utf-8")
        (tools / "netlify").chmod(0o755)
        return {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "FAKE_REPORT": str(folder / "report.json")}

    @unittest.skipUnless(shutil.which("node") and os.name == "posix", "Node.js is not installed")
    def test_a_deploy_hands_over_only_the_card_and_the_locked_page(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            folder = Path(temporary_directory)
            environment = self.fake_netlify(folder)
            project = make_project(folder / "ours", living_family())
            before = {path for path in project.rglob("*")}
            result = run_share(project, "--site", "quiet-mill-page", "--deploy", "live", **environment)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["arguments"], [
                "deploy", "--no-build", "--dir=public", "--functions=functions", "--site=quiet-mill-page", "--prod",
            ])
            public = {name for name in report["files"] if name.startswith("public/")}
            self.assertEqual(public, {"public/index.html", "public/netlify-identity-widget.js", "public/robots.txt"})
            holding = {name for name, text in report["files"].items() if NAMES.search(text)}
            self.assertEqual(holding, {"functions/tree/pages/part-0.mjs"})
            self.assertNotIn("1960-06-04", "".join(report["files"].values()))
            self.assertFalse(Path(report["folder"]).exists())
            made = {path.name for path in project.rglob("*") if path not in before}
            self.assertEqual(made, {"private-share", ".gitignore", "settings.json", "STEPS.md"})

            draft = run_share(project, "--deploy", "draft", **environment)
            self.assertEqual(draft.returncode, 0, draft.stderr)
            self.assertNotIn("--prod", json.loads((folder / "report.json").read_text(encoding="utf-8"))["arguments"])
            failed = run_share(project, "--deploy", "draft", FAKE_EXIT="3", **environment)
            self.assertEqual(failed.returncode, 1)
            self.assertIn("Netlify did not finish.", failed.stderr)

    def test_the_look_is_for_this_computer_only(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = make_project(Path(temporary_directory) / "ours", living_family())
            running = subprocess.Popen(
                [sys.executable, str(SHARE), str(project), "--look", "--port", "0"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            )
            try:
                address = next(found[0] for line in running.stdout if (found := re.search(r"http://127\.0\.0\.1:\d+/", line)))
                with urlopen(address, timeout=20) as response:
                    self.assertIn("Rose Kestrel", response.read().decode("utf-8"))
                for request in (Request(address, headers={"Host": "elsewhere.example"}), Request(f"{address}data/tree.json")):
                    with self.assertRaises(HTTPError) as refused:
                        urlopen(request, timeout=20)
                    self.assertEqual(refused.exception.code, 404)
                    refused.exception.close()
            finally:
                running.terminate()
                running.wait(timeout=20)
                running.stdout.close()

    def test_without_a_project_it_explains_itself(self: Self) -> None:
        self.assertIn("Nothing goes online until you use --deploy.", run_share().stdout)


class TemplateTests(unittest.TestCase):
    def test_registration_is_closed_before_anyone_is_invited(self: Self) -> None:
        steps = (TEMPLATE / "STEPS.md").read_text(encoding="utf-8")
        order = [steps.index(words) for words in (
            "Make an account", "netlify login", "netlify sites:create", "Enable Identity", "choose **Invite only**",
            "Claude puts it online", "Powered by Netlify", "invite your own email address first", "open **Usage**",
            "Then invite your family",
        )]

        self.assertEqual(order, sorted(order))
        self.assertIn("Do this before anything else.", steps)
        self.assertIn("Claude never asks for a password", steps)

    def test_the_card_keeps_its_names_to_itself_and_signs_out_for_good(self: Self) -> None:
        card = (TEMPLATE / "public" / "index.html").read_text(encoding="utf-8")
        script = card.rsplit("<script>", 1)[1]

        self.assertRegex(script, r"\(\(\) => \{\n\"use strict\";")
        self.assertIn('localStorage.removeItem("gotrue.user")', script)
        self.assertIn("if (!leaving)", script)

    def test_the_widget_keeps_its_licence_and_the_site_asks_not_to_be_listed(self: Self) -> None:
        self.assertIn("Copyright (c) 2017 Netlify", (TEMPLATE / "WIDGET-LICENSE").read_text(encoding="utf-8"))
        settings = (TEMPLATE / "netlify.toml").read_text(encoding="utf-8")
        for words in ('publish = "public"', "noindex", "frame-ancestors 'none'", "connect-src 'self'"):
            self.assertIn(words, settings)


if __name__ == "__main__":
    unittest.main()
