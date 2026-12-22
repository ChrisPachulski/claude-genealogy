import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from typing import Self


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "genealogy"
SCRIPTS = PLUGIN / "scripts"
VIEWER = PLUGIN / "assets" / "repo-template" / "static" / "index.html"
SHOWCASE = PLUGIN / "evals" / "showcase-tree.json"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(ROOT / "tests"))

from privacy_scan import scan_tree  # noqa: E402
from public_tree import left_out_report, named_places, published_copy, shown_people  # noqa: E402
from test_bundle import PNG_BYTES  # noqa: E402
from tree_validate import validate_tree  # noqa: E402


TODAY = date(2026, 12, 22)


def event(source: str, when: str, confidence: str = "secondary") -> dict:
    return {"date": when, "confidence": confidence, "citations": [source]}


def someone(person_id: str, name: str, *, died: str | None = None, born: str = "1900", **more: object) -> dict:
    source = f"source-{person_id}"
    entry = {
        "id": person_id, "name": name, "confidence": "secondary", "citations": [source],
        "privacy": "public" if died else "living", "birth": event(source, born),
    }
    return entry | ({"death": event(source, died)} if died else {}) | more


def source_for(person_id: str, title: str) -> dict:
    return {
        "id": f"source-{person_id}", "title": title, "citation": "Fictional register, Exampleton.",
        "layer": "authoritative", "supports_people": [person_id],
    }


def link(link_id: str, one: str, kind: str, other: str, *sources: str, confidence: str = "secondary") -> dict:
    return {"id": link_id, "from": one, "to": other, "type": kind, "confidence": confidence, "citations": list(sources)}


def family() -> dict:
    """Hester (dead) is the parent of Rose (living), who is the parent of Edgar (dead); Silas (dead) married Hester."""
    return {
        "schema_version": "1.0",
        "project": {"id": "marrow", "name": "The Marrows", "start_person": "rose-kestrel"},
        "people": [
            someone("hester", "Hester Marrow", died="1970"),
            someone("silas", "Silas Marrow", died="1960"),
            someone("rose-kestrel", "Rose Kestrel", born="1960", aliases=["Rosie Marrow"]),
            someone("edgar", "Edgar Teal", born="1985", died="2005"),
        ],
        "relationships": [
            link("hester-rose", "hester", "parent", "rose-kestrel", "source-rose-kestrel"),
            link("rose-edgar", "rose-kestrel", "parent", "edgar", "source-edgar"),
            link("hester-silas", "hester", "spouse", "silas", "source-hester"),
            {"id": "rose-unknown", "from": "rose-kestrel", "type": "child", "unknown": True, "wall_id": "wall-rose"},
            {"id": "hester-unknown", "from": "hester", "type": "child", "unknown": True, "wall_id": "wall-hester"},
        ],
        "walls": [
            {"id": "wall-rose", "title": "Father not named", "status": "GATED", "summary": "The register is closed."},
            {"id": "wall-hester", "title": "Mother not named", "status": "GATED", "summary": "The register is lost."},
        ],
        "stories": {
            "hester": [
                {"id": "story-mill", "title": "The mill", "text": "Hester Marrow kept the mill books until she died in 1970.",
                 "citations": ["source-hester"]},
            ],
            "rose-kestrel": [
                {"id": "story-rose", "title": "Boats", "text": "Likes boats.", "citations": ["source-rose-kestrel"]},
            ],
        },
        "photos": {},
        "sources": [
            source_for("hester", "Burial entry 12"),
            source_for("silas", "Burial entry 9"),
            source_for("rose-kestrel", "Birth entry 40"),
            source_for("edgar", "Burial entry 77"),
        ],
    }


def make_copy(tree: dict) -> tuple[dict, list[str]]:
    made, issues, _ = published_copy(tree, today=TODAY)
    assert made is not None, issues
    return made, [f"{issue.code} {issue.path}" for issue in issues]


def reeds() -> dict:
    """Walter Reed and Agnes Holt are shown; Imogen, Daniel, and Ngozi may be living."""
    tree = family() | {
        "project": {"id": "reeds", "name": "Our people"},
        "people": [
            someone("walter", "Walter Reed", died="1970"),
            someone("agnes", "Agnes Holt", died="1960"),
            someone("imogen", "Imogen Okafor-Reed", born="1991"),
            someone("daniel", "Daniel Reed", born="1960"),
            someone("ngozi", "Ngozi Okafor", born="1962"),
        ],
        "relationships": [link("couple", "walter", "spouse", "agnes", "source-walter")],
        "walls": [], "stories": {},
    }
    return tree | {"sources": [source_for(person["id"], f"Entry {number}") for number, person in enumerate(tree["people"])]}


def photo_of(photo_id: str, path: str, source: str) -> dict:
    return {
        "id": photo_id, "path": path, "alt": "A house", "citations": [source],
        "publication_rights": {"status": "public-domain", "basis": "Expired.", "citations": [source]},
    }


class NamedPlacesTests(unittest.TestCase):
    def places(self: Self, tree: dict) -> list[tuple[str, list[str]]]:
        made, issues = make_copy(tree)
        self.assertEqual(issues, [])
        return [(path, words) for path, _, words in named_places(tree, made)]

    def test_a_first_name_in_a_title_an_address_or_the_project_name_is_listed(self: Self) -> None:
        tree = reeds()
        self.assertEqual(self.places(tree), [])
        tree["project"]["name"] = "Imogen's family"
        tree["sources"][0] |= {"title": "Letter from Ngozi", "url": "https://example.org/album/imogen"}
        tree["sources"][1]["url"] = "https://example.org/okaforalbum"

        self.assertEqual(self.places(tree), [
            ("/project/name", ["Imogen"]), ("/sources/0/title", ["Ngozi"]), ("/sources/0/url", ["imogen"]),
            ("/sources/1/url", ["okaforalbum"]),
        ])

    def test_a_surname_that_someone_shown_shares_is_not_listed(self: Self) -> None:
        tree = reeds()
        tree["people"][0]["notes"] = "The Reed house stood by the reeds. The Reeds left it in 1931."
        self.assertEqual(self.places(tree), [])

    def test_words_are_found_whatever_their_accents_case_or_script(self: Self) -> None:
        tree = reeds()
        tree["people"][2]["name"] = "Zoë Łucka"
        tree["people"][3]["name"] = "林小雨"
        tree["people"][4]["name"] = "Bo van May"
        for text, words in {
            "A gift from ZOE.": ["ZOE"], "Kept by Lucka's aunt": ["Lucka"], "由林小雨保存": ["由林小雨保存"], "Bo kept it.": ["Bo"],
            "The van came.": [], "He said bo.": [], "Zoes Haus": ["Zoes"],
        }.items():
            tree["sources"][0]["title"] = text
            with self.subTest(text):
                self.assertEqual([found for _, found in self.places(tree)], [words] if words else [])
        tree["sources"][0]["title"] = "Entry"
        tree["people"][0]["death"]["date"] = "4 May 1970"
        self.assertEqual(self.places(tree), [])

    def test_the_words_around_a_name_are_shown_and_a_long_text_is_cut(self: Self) -> None:
        tree = reeds()
        tree["sources"][0]["title"] = f"{'mill ' * 30}from Ngozi and Imogen {'mill ' * 30}by Ngozi"
        found = named_places(tree, make_copy(tree)[0])

        self.assertEqual([words for *_, words in found], [["Ngozi", "Imogen"], ["Ngozi"]])
        self.assertRegex(found[0][1], r"^\.\.\..{35,}from Ngozi and Imogen mill .*\.\.\.$")
        self.assertLess(len(found[0][1]), 100)

    def test_a_family_title_nobody_shown_shares_is_replaced(self: Self) -> None:
        tree = reeds()
        for title, shown in {
            "The Okafor family": "Family tree", "The Okafor-Reed family": "Family tree", "The Reed family": "The Reed family",
            "Our people": "Our people",
        }.items():
            tree["project"]["name"] = title
            made = make_copy(tree)[0]
            with self.subTest(title):
                self.assertEqual(made["project"]["name"], shown)
                self.assertEqual("because your own title names" in " ".join(left_out_report(tree, made)), title != shown)
        tree["people"][4]["name"] = "Ngozi Wu"
        tree["project"]["name"] = "The Wu family"
        self.assertEqual(make_copy(tree)[0]["project"]["name"], "Family tree")

    def test_a_photo_file_that_names_someone_left_out_gets_a_neutral_name(self: Self) -> None:
        tree = reeds()
        paths = ("img/imogen-1995.png", "img/okafor-reed-house.png", "img/reed-house.png", "img/photo-1.png", "img/daniel/house.png")
        tree["photos"] = {"walter": [photo_of(f"house-{at}", path, "source-walter") for at, path in enumerate(paths)]}
        tree["sources"][0]["supports_photo_rights"] = [f"house-{at}" for at in range(len(paths))]
        made, issues = make_copy(tree)

        self.assertEqual(issues, [])
        self.assertEqual([photo["path"] for photo in made["photos"]["walter"]],
                         ["img/photo-2.png", "img/photo-3.png", "img/reed-house.png", "img/photo-1.png", "img/photo-4.png"])
        self.assertEqual(validate_tree(made), [])


class PublishedCopyTests(unittest.TestCase):
    def test_a_living_person_between_two_dead_ones_leaves_no_trace(self: Self) -> None:
        tree = family()
        before = copy.deepcopy(tree)
        made, issues = make_copy(tree)

        self.assertEqual(tree, before)
        self.assertEqual(issues, [])
        self.assertEqual([person["name"] for person in made["people"]], ["Hester Marrow", "Silas Marrow", "Edgar Teal"])
        self.assertEqual([entry["type"] for entry in made["relationships"]], ["spouse", "child"])
        self.assertEqual([wall["title"] for wall in made["walls"]], ["Mother not named"])
        self.assertEqual(list(made["stories"]), ["hester"])
        self.assertEqual([source["title"] for source in made["sources"]], ["Burial entry 12", "Burial entry 9", "Burial entry 77"])
        self.assertNotRegex(json.dumps(made).casefold(), "rose|rosie|kestrel|boats")
        self.assertEqual(validate_tree(made), [])
        self.assertEqual(scan_tree(made, today=TODAY.year), [])

    def test_the_start_person_moves_to_the_nearest_person_shown(self: Self) -> None:
        self.assertEqual(make_copy(family())[0]["project"]["start_person"], "hester")

        tree = family()
        tree["project"]["start_person"] = "edgar"
        self.assertEqual(make_copy(tree)[0]["project"]["start_person"], "edgar")
        del tree["project"]["start_person"]
        self.assertNotIn("start_person", make_copy(tree)[0]["project"])

    def test_a_shared_source_stays_without_the_living_person(self: Self) -> None:
        tree = family()
        tree["sources"].append({
            "id": "source-census", "title": "Census page 3", "citation": "Fictional census.", "layer": "original",
            "supports_people": ["hester", "rose-kestrel"], "supports_relationships": ["hester-rose", "hester-silas"],
        })
        for index in (0, 2):
            tree["people"][index]["citations"].append("source-census")
        made, issues = make_copy(tree)
        census = next(source for source in made["sources"] if source["title"] == "Census page 3")

        self.assertEqual(issues, [])
        self.assertEqual(census["supports_people"], ["hester"])
        self.assertEqual(census["supports_relationships"], ["hester-silas"])
        self.assertEqual(validate_tree(made), [])

    def test_a_shared_source_that_names_the_living_person_blocks(self: Self) -> None:
        tree = family()
        tree["sources"][0]["title"] = "Burial entry 12, informant Rose Kestrel"
        self.assertEqual(make_copy(tree)[1], ["LIVING_PERSON_NAMED /sources/0/title"])

    def test_ids_that_name_someone_left_out_are_replaced_everywhere(self: Self) -> None:
        tree = family()
        text = json.dumps(tree).replace('"source-hester"', '"source-hester-told-by-rosekestrel1960"')
        text = text.replace('"hester-silas"', '"wedding-seen-by-rose"').replace('"story-mill"', '"story-rosie"')
        text = text.replace('"wall-hester"', '"wall-kestrel"').replace('"id": "marrow"', '"id": "rose-family"')
        made, issues = make_copy(json.loads(text))

        self.assertEqual(issues, [])
        self.assertNotRegex(json.dumps(made).casefold(), "rose|rosie|kestrel")
        self.assertEqual(validate_tree(made), [])
        self.assertEqual(scan_tree(made, today=TODAY.year), [])
        self.assertIn("hester", [person["id"] for person in made["people"]])

    def test_a_new_id_never_collides_with_an_old_one(self: Self) -> None:
        tree = json.loads(json.dumps(family()).replace('"hester-silas"', '"rose-r"').replace('"hester-unknown"', '"r-1"'))
        made, _ = make_copy(tree)

        self.assertEqual([entry["id"] for entry in made["relationships"]], ["r-2", "r-1"])

    def test_a_story_resting_on_a_living_persons_record_is_left_out(self: Self) -> None:
        tree = family()
        tree["stories"]["hester"].append({
            "id": "story-ring", "title": "The ring", "text": "Hester Marrow, who died in 1970, wore a silver ring.",
            "citations": ["source-rose-kestrel"],
        })
        tree["stories"]["hester"].append({
            "id": "story-bees", "title": "The bees", "text": "Hester Marrow, who died in 1970, kept bees.",
            "citations": ["source-rose-kestrel", "source-hester"],
        })
        made, issues = make_copy(tree)

        self.assertEqual(issues, [])
        self.assertEqual([story["title"] for story in made["stories"]["hester"]], ["The mill", "The bees"])
        self.assertEqual(made["stories"]["hester"][1]["citations"], ["source-hester"])
        self.assertEqual(validate_tree(made), [])

    def test_a_primary_link_without_its_direct_record_is_left_out(self: Self) -> None:
        tree = family()
        tree["sources"][2]["supports_relationships"] = ["hester-silas"]
        tree["relationships"][2] = link(
            "hester-silas", "hester", "spouse", "silas", "source-hester", "source-rose-kestrel", confidence="primary"
        )
        self.assertEqual(validate_tree(tree), [])
        made, _ = make_copy(tree)

        self.assertEqual([entry["id"] for entry in made["relationships"]], ["hester-unknown"])
        self.assertEqual(validate_tree(made), [])

    def test_text_about_a_living_person_still_blocks_and_points_at_the_real_tree(self: Self) -> None:
        tree = family()
        tree["people"][3]["summary"] = "Son of Rose Kestrel."
        tree["people"][0]["notes"] = "Her daughter lives in Testford now."
        made, issues = make_copy(tree)

        self.assertEqual(issues, ["LIVING_PERSON_NAMED /people/3/summary"])
        self.assertIn("PRIVACY_LIVING_PERSON", {issue.code for issue in scan_tree(made, today=TODAY.year)})

    def test_someone_else_with_the_same_name_does_not_block(self: Self) -> None:
        tree = family()
        tree["people"].append(someone("old-rose", "Rose Kestrel", born="1880", died="1940"))
        tree["sources"].append(source_for("old-rose", "Burial entry 3"))
        self.assertEqual(make_copy(tree)[1], [])

    def test_photos_of_and_by_people_left_out_go_too(self: Self) -> None:
        def photo(photo_id: str, path: str, source: str) -> dict:
            return {
                "id": photo_id, "path": path, "alt": "A mill", "citations": [source],
                "publication_rights": {"status": "public-domain", "basis": "Expired.", "citations": [source]},
            }

        tree = family()
        tree["photos"] = {
            "hester": [photo("mill", "img/mill.png", "source-hester"), photo("ring", "img/ring.png", "source-rose-kestrel")],
            "rose-kestrel": [photo("boat", "img/boat.png", "source-rose-kestrel")],
        }
        tree["sources"][0]["supports_photo_rights"] = ["mill"]
        tree["sources"][2]["supports_photo_rights"] = ["ring", "boat"]
        made, issues = make_copy(tree)

        self.assertEqual(issues, [])
        self.assertEqual({owner: [item["id"] for item in items] for owner, items in made["photos"].items()}, {"hester": ["mill"]})
        tree["photos"]["hester"][0]["path"] = "img/rose-kestrel-at-the-mill.png"
        made, issues = make_copy(tree)
        self.assertEqual((made["photos"]["hester"][0]["path"], issues), ("img/photo-1.png", []))

    def test_only_a_cited_death_lets_someone_be_shown(self: Self) -> None:
        for change in (
            {"privacy": "living"},
            {"privacy": "private"},
            {"death": event("source-hester", "1970", "hypothesis")},
        ):
            tree = family()
            tree["people"][0] |= change
            with self.subTest(change):
                self.assertNotIn("hester", shown_people(tree))
                self.assertNotIn("Hester", json.dumps(published_copy(tree, today=TODAY)[0]))

    def test_nobody_to_show_is_said_plainly(self: Self) -> None:
        tree = family()
        for entry in tree["people"]:
            entry["privacy"] = "living"
        made, issues, _ = published_copy(tree, today=TODAY)

        self.assertIsNone(made)
        self.assertEqual([issue.code for issue in issues], ["NOBODY_TO_SHOW"])
        self.assertIn("A record of a person's death is what lets them appear", issues[0].message)

    def test_lines_an_import_wrote_about_a_left_out_partner_are_dropped(self: Self) -> None:
        tree = family()
        tree["people"][0]["notes"] = "Kept bees.\nFamily with Rose Kestrel. Married: 1950.\nFather: Silas Marrow."
        made, issues = make_copy(tree)

        self.assertEqual(issues, [])
        self.assertEqual(made["people"][0]["notes"], "Kept bees.\nFather: Silas Marrow.")

    def test_a_tree_with_only_proven_dead_people_is_unchanged(self: Self) -> None:
        tree = json.loads(SHOWCASE.read_text(encoding="utf-8"))
        made, issues = make_copy(tree)

        self.assertEqual(issues, [])
        self.assertEqual(made, tree)

    def test_the_report_says_who_and_why(self: Self) -> None:
        tree = family()
        tree["people"].append(someone("ned", "Ned Teal", born="1850"))
        tree["sources"].append(source_for("ned", "Birth entry 1"))
        report = "\n".join(left_out_report(tree, make_copy(tree)[0], today=TODAY))

        self.assertIn("Shown on the page: 3. Left out: 2.", report)
        self.assertIn("Rose Kestrel (rose-kestrel): treated as living", report)
        self.assertIn("Ned Teal (ned): born 110 or more years ago, but no record of a death", report)


class LeaveOutCommandTests(unittest.TestCase):
    def project(self: Self, folder: Path, tree: dict) -> Path:
        for name in ("data", "static"):
            (folder / name).mkdir(parents=True)
        (folder / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")
        (folder / "static" / "index.html").write_bytes(VIEWER.read_bytes())
        return folder

    def run_script(self: Self, name: str, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPTS / name), *arguments], capture_output=True, text=True, encoding="utf-8", check=False
        )

    def bundle(self: Self, project: Path, *options: str) -> subprocess.CompletedProcess[str]:
        return self.run_script("bundle.py", str(project), "--output", str(project / "publish" / "index.html"), *options)

    def test_the_page_holds_nothing_about_the_people_left_out(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = self.project(Path(temporary_directory) / "ours", family())
            before = (project / "data" / "tree.json").read_bytes()
            plain = self.bundle(project)
            self.assertEqual(plain.returncode, 1)
            self.assertIn("PERSON_NOT_PUBLISHABLE /people/2/privacy", plain.stdout)
            self.assertNotIn("Left out", plain.stdout)

            result = self.bundle(project, "--leave-out-living")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Shown on the page: 3. Left out: 1.", result.stdout)
            self.assertIn("Rose Kestrel", result.stdout)
            page = (project / "publish" / "index.html").read_text(encoding="utf-8")
            self.assertIn("Hester Marrow", page)
            self.assertIsNone(re.search(r"rose|kestrel|rosie", page.casefold().replace("prose", "")))
            self.assertEqual([path.name for path in (project / "publish").iterdir()], ["index.html"])
            self.assertEqual((project / "data" / "tree.json").read_bytes(), before)

            tree, publish = str(project / "data" / "tree.json"), str(project / "publish")
            scan = self.run_script("privacy_scan.py", tree, "--publish-dir", publish, "--leave-out-living")
            self.assertEqual((scan.returncode, scan.stdout), (0, "Privacy scan passed.\n"))

    def test_what_is_still_named_is_counted_listed_and_its_photo_renamed(self: Self) -> None:
        tree = reeds()
        tree["sources"][0] |= {"title": "Letter from Ngozi", "supports_photo_rights": ["house"]}
        tree["photos"] = {"walter": [photo_of("house", "img/imogen-1995.png", "source-walter")]}
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = self.project(Path(temporary_directory) / "ours", tree)
            (project / "img").mkdir(exist_ok=True)
            missing = self.bundle(project, "--leave-out-living")
            self.assertIn("MEDIA_NOT_FOUND /photos/walter/0/path: Referenced local media is missing: img/imogen-1995.png",
                          missing.stdout)
            (project / "img" / "imogen-1995.png").write_bytes(PNG_BYTES)
            result = self.bundle(project, "--leave-out-living")

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("still on the page in 1 place. Read each one before you share the page: run", result.stdout)
            self.assertIn("--names --leave-out-living", result.stdout)
            self.assertEqual((project / "publish" / "img" / "photo-1.png").read_bytes(), PNG_BYTES)
            self.assertEqual([path.name for path in (project / "publish" / "img").iterdir()], ["photo-1.png"])
            self.assertEqual([path.name for path in (project / "img").iterdir()], ["imogen-1995.png"])
            self.assertNotIn("imogen", (project / "publish" / "index.html").read_text(encoding="utf-8").casefold())

            path = str(project / "data" / "tree.json")
            listed = self.run_script("privacy_scan.py", path, "--names", "--leave-out-living")
            self.assertEqual(listed.returncode, 0, listed.stdout)
            self.assertIn("name of someone left out: 1\nNgozi\n  /sources/0/title: Letter from Ngozi\n", listed.stdout)
            self.assertNotIn("left out", self.run_script("privacy_scan.py", path, "--names").stdout)
            scan = self.run_script("privacy_scan.py", path, "--publish-dir", str(project / "publish"), "--leave-out-living")
            self.assertEqual((scan.returncode, scan.stdout), (0, "Privacy scan passed.\n"))

    def test_nobody_left_retires_the_old_page_and_explains(self: Self) -> None:
        tree = family()
        for entry in tree["people"]:
            entry["privacy"] = "living"
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = self.project(Path(temporary_directory) / "ours", family())
            self.assertEqual(self.bundle(project, "--leave-out-living").returncode, 0)
            (project / "data" / "tree.json").write_text(json.dumps(tree), encoding="utf-8")
            result = self.bundle(project, "--leave-out-living")

            self.assertEqual(result.returncode, 1)
            self.assertIn("Nobody can be shown yet.", result.stdout)
            self.assertFalse((project / "publish" / "index.html").exists())

    def test_the_confirmation_list_covers_the_copy_and_points_at_the_real_tree(self: Self) -> None:
        tree = family()
        tree["people"].insert(0, tree["people"].pop(2))
        tree["people"][3]["summary"] = "Named after his uncle Barnaby Quill."
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = self.project(Path(temporary_directory) / "ours", tree)
            result = self.run_script("privacy_scan.py", str(project / "data" / "tree.json"), "--names", "--leave-out-living")

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Barnaby Quill\n  /people/3/summary:", result.stdout)
            self.assertNotIn("Likes boats", result.stdout)

    def test_blocked_text_stops_the_page(self: Self) -> None:
        tree = family()
        tree["stories"]["hester"][0]["text"] += " Rose Kestrel has the books."
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = self.project(Path(temporary_directory) / "ours", tree)
            result = self.bundle(project, "--leave-out-living")

            self.assertEqual(result.returncode, 1)
            self.assertIn("LIVING_PERSON_NAMED /stories/hester/0/text", result.stdout)
            self.assertFalse((project / "publish" / "index.html").exists())


if __name__ == "__main__":
    unittest.main()
