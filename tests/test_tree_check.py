import copy
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from dataclasses import replace
from html import unescape
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "plugins" / "genealogy" / "scripts"
SCRIPT = SCRIPTS / "tree_check.py"
sys.path.insert(0, str(SCRIPTS))

import gedcom  # noqa: E402
import tree_check  # noqa: E402
from tree_check import Finding, ancestor_counts, check, is_patronymic_of, near_spelling, rank_links  # noqa: E402


class Tree:
    """Builds small GEDCOM files; every person in them is invented."""

    def __init__(self) -> None:
        self.people: dict[str, list[str]] = {}
        self.families: dict[str, list[str]] = {}

    def person(self, key, name, sex, born=None, place=None, died=None, extra=()):
        lines = [f"1 NAME {name}", f"1 SEX {sex}"]
        if born or place:
            lines.append("1 BIRT")
            lines += [f"2 DATE {born}"] if born else []
            lines += [f"2 PLAC {place}"] if place else []
        if died:
            lines += ["1 DEAT", f"2 DATE {died}"]
        self.people[key] = [*lines, *extra]
        return key

    def family(self, key, father, mother, children, married=None, place=None):
        lines = []
        if father:
            lines.append(f"1 HUSB @{father}@")
            self.people[father].append(f"1 FAMS @{key}@")
        if mother:
            lines.append(f"1 WIFE @{mother}@")
            self.people[mother].append(f"1 FAMS @{key}@")
        for child in children:
            lines.append(f"1 CHIL @{child}@")
            self.people[child].append(f"1 FAMC @{key}@")
        if married:
            lines += ["1 MARR", f"2 DATE {married}"]
            lines += [f"2 PLAC {place}"] if place else []
        self.families[key] = lines

    def text(self) -> str:
        lines = ["0 HEAD", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED", "1 CHAR UTF-8"]
        for key, body in self.people.items():
            lines += [f"0 @{key}@ INDI", *body]
        for key, body in self.families.items():
            lines += [f"0 @{key}@ FAM", *body]
        return "\n".join([*lines, "0 TRLR"]) + "\n"

    def document(self):
        return gedcom.loads(self.text().encode("utf-8"))


NAMES = "Ann John Mary William Jane George Ellen Peter Ruth Henry Alice Edwin".split()


def village(couples: int = 14) -> Tree:
    """Couples in different parishes, each with five well-spaced children, and two generations."""
    tree = Tree()
    for number in range(couples):
        surname = ("Marlow", "Tanfield", "Oakhurst", "Pellow", "Quarrie", "Venning", "Hathern")[number % 7]
        place = f"Parish{number}, County{number % 4}, England"
        born = 1780 + 3 * (number % 5)
        tree.person(
            f"H{number}", f"{NAMES[(number * 2 + 1) % 12]} /{surname}/", "M", f"4 MAR {born}", place, str(born + 68)
        )
        tree.person(
            f"W{number}",
            f"{NAMES[(number * 2) % 12]} /Bride{number}/",
            "F",
            f"9 JUN {born + 3}",
            place,
            str(born + 70),
        )
        children = []
        for child in range(5):
            sex = "MF"[child % 2]
            first = NAMES[(number + child * 2 + (1 if sex == "M" else 0) + (number % 2)) % 12]
            key = tree.person(
                f"C{number}x{child}", f"{first} /{surname}/", sex, f"{child + 3} MAY {born + 26 + 2 * child}", place
            )
            children.append(key)
        tree.family(f"F{number}", f"H{number}", f"W{number}", children, f"2 FEB {born + 25}", place)
    return tree


def swapped_father() -> Tree:
    """Two men called William Marlow; the child of the Leeds one hangs on the Truro one."""
    tree = village()
    leeds, truro = "Leeds, Yorkshire, England", "Truro, Cornwall, England"
    tree.person("LF", "William /Marlow/", "M", "1 JAN 1801", leeds, "1870")
    tree.person("LM", "Sarah /Booth/", "F", "1 JAN 1804", leeds, "1872")
    tree.person("TF", "William /Marlow/", "M", "1 JAN 1795", truro, "1868")
    tree.person("TM", "Grace /Penrose/", "F", "1 JAN 1797", truro, "1866")
    leeds_children = [
        tree.person(f"L{y}", f"{n} /Marlow/", s, f"6 JUL {y}", leeds)
        for y, n, s in ((1828, "Amos", "M"), (1830, "Clara", "F"), (1834, "Hugh", "M"), (1836, "Dora", "F"))
    ]
    truro_children = [
        tree.person(f"T{y}", f"{n} /Marlow/", s, f"6 JUL {y}", truro)
        for y, n, s in ((1822, "Jory", "M"), (1824, "Tamsin", "F"), (1826, "Petroc", "M"))
    ]
    tree.person("X", "Thomas /Marlow/", "M", "11 JUL 1832", leeds)
    tree.family("FL", "LF", "LM", leeds_children, "3 MAR 1827", leeds)
    tree.family("FT", "TF", "TM", [*truro_children, "X"], "5 MAY 1821", truro)
    return tree


class PageReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids, self.targets, self.tags, self.sources, self.attributes = [], [], [], [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        self.attributes += attrs
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if attrs.get("href", "").startswith("#"):
            self.targets.append(attrs["href"][1:])
        self.sources += [
            value for key, value in attrs.items() if key in ("src", "href") and not value.startswith(("#", "data:"))
        ]


class RankingTests(unittest.TestCase):
    def test_every_link_is_ranked_once_highest_first(self) -> None:
        doc = swapped_father().document()
        ranked = rank_links(doc)
        expected = {
            (child, parent)
            for family in doc.families.values()
            for child in family.children
            for parent in family.parents
        }

        self.assertEqual({(child, parent) for child, parent, _ in ranked}, expected)
        self.assertEqual(len(ranked), len(expected))
        chances = [chance for _, _, chance in ranked]
        self.assertEqual(chances, sorted(chances, reverse=True))
        self.assertTrue(all(0 <= chance <= 1 for chance in chances))

    def test_swapped_father_is_found_and_the_right_man_is_named(self) -> None:
        doc = swapped_father().document()

        self.assertEqual({row[:2] for row in rank_links(doc)[:2]}, {("X", "TF"), ("X", "TM")})
        finding = next(one for one in check(doc) if (one.child, one.parent) == ("X", "TF"))
        self.assertEqual(finding.rival, "LF")
        self.assertGreater(finding.p_wrong, 0.5)
        self.assertFalse(finding.impossible)
        told = " ".join(finding.reasons)
        self.assertIn("William Marlow (LF", told)
        self.assertIn("Leeds", told)
        self.assertRegex(finding.settle, r"^Baptism.*Thomas Marlow \(Leeds, Yorkshire, England, 1831–1833\)")

    def test_a_sound_tree_is_left_alone(self) -> None:
        self.assertEqual(check(village().document()), [])

    def test_impossible_mother_is_explained_with_the_numbers(self) -> None:
        tree = village()
        tree.person("M", "Mary /Reed/", "F", "1 JAN 1850", "Parish1, County1, England")
        tree.person("K", "Thomas /Reed/", "M", "1 FEB 1859", "Parish1, County1, England")
        tree.family("FX", None, "M", ["K"])
        finding = next(one for one in check(tree.document()) if one.child == "K")

        self.assertTrue(finding.impossible)
        self.assertEqual(finding.verdict, "Doubtful")  # the dates clash, but nothing else speaks against her
        self.assertIn("Mary was 9 when Thomas was born (1850 and 1859), too young to be a mother.", finding.reasons)

    def test_child_born_after_the_mothers_death(self) -> None:
        tree = village()
        tree.person("M", "Mary /Reed/", "F", "1 JAN 1830", None, "5 MAR 1856")
        tree.person("K", "Thomas /Reed/", "M", "1 FEB 1859")
        tree.family("FX", None, "M", ["K"])
        finding = next(one for one in check(tree.document()) if one.child == "K")

        self.assertTrue(finding.impossible)
        self.assertIn("Mary died in 1856, 3 years before Thomas was born in 1859.", finding.reasons)

    def test_vague_dates_are_not_called_impossible(self) -> None:
        tree = village()
        tree.person("M", "Mary /Reed/", "F", "ABT 1846", None, "1859")
        tree.person("K", "Thomas /Reed/", "M", "ABT 1860")
        tree.family("FX", None, "M", ["K"])

        self.assertFalse(any(one.impossible for one in check(tree.document())))

    def test_a_link_the_file_calls_adoptive_is_not_accused(self) -> None:
        tree = village()
        tree.person("M", "Mary /Reed/", "F", "1 JAN 1850")
        tree.person("K", "Thomas /Reed/", "M", "1 FEB 1859")
        tree.family("FX", None, "M", ["K"])
        text = tree.text().replace("1 FAMC @FX@", "1 FAMC @FX@\n2 PEDI adopted")
        doc = gedcom.loads(text.encode())

        self.assertFalse(any(one.child == "K" for one in check(doc)))
        self.assertIn(("K", "M"), {row[:2] for row in rank_links(doc)})

    def test_strongest_word_first_then_harm(self) -> None:
        tree = swapped_father()
        tree.person("M", "Mary /Reed/", "F", "1 JAN 1850", "Parish1, County1, England")
        tree.person("K", "Thomas /Reed/", "M", "1 FEB 1859", "Parish1, County1, England")
        tree.family("FX", None, "M", ["K"])
        above = "K0", "M"
        for step in range(1, 40):  # a long line above the doubtful mother, so that much hangs on a vague doubt
            tree.person(f"K{step}", f"Ada{step} /Reed/", "F", f"{1850 - 30 * step}" if step < 25 else None)
            tree.family(f"FK{step}", None, f"K{step}", [above[1]])
            above = above[1], f"K{step}"
        findings = check(tree.document())
        order = [word for word, _ in tree_check.VERDICTS]
        ranks = [(order.index(one.verdict), -one.p_wrong * one.at_risk) for one in findings]
        doubt = next(one for one in findings if one.child == "K")
        sure = next(one for one in findings if one.child == "X")

        self.assertEqual(ranks, sorted(ranks))
        self.assertGreater(doubt.p_wrong * doubt.at_risk, sure.p_wrong * sure.at_risk)
        self.assertLess(findings.index(sure), findings.index(doubt))

    def test_verdict_follows_the_chance(self) -> None:
        for chance, word in (
            (0.98, "Check first"),
            (0.5, "Check first"),
            (0.499, "Doubtful"),
            (0.12, "Worth a look"),
        ):
            self.assertEqual(tree_check.verdict_for(chance), word)

    def test_recalibration_never_changes_an_order(self) -> None:
        chances = [10.0**-power for power in range(12, 1, -1)] + [step / 1000 for step in range(11, 1000)]
        chances += [1 - 10.0**-power for power in range(4, 13)]
        final = [tree_check.recalibrated(chance) for chance in chances]

        self.assertTrue(all(low < high for low, high in zip(final, final[1:])))
        self.assertTrue(
            all(0 <= chance <= tree_check.CEILING for chance in (*final, *map(tree_check.recalibrated, (0, 1))))
        )
        self.assertAlmostEqual(tree_check.recalibrated(0.01), 0.01, places=3)
        self.assertLess(tree_check.recalibrated(0.97), 0.92)

    def test_focus_keeps_only_links_above_that_person(self) -> None:
        tree = swapped_father()
        tree.person("G", "Edith /Marlow/", "F", "1 MAY 1860", "Leeds, Yorkshire, England")
        tree.family("FG", "X", None, ["G"])
        doc = tree.document()

        self.assertEqual({one.child for one in check(doc, focus="@G@")}, {"X"})
        self.assertEqual(check(doc, focus="TF"), [])
        with self.assertRaises(ValueError):
            check(doc, focus="NOBODY")

    def test_results_do_not_depend_on_hash_order_or_process_count(self) -> None:
        text = swapped_father().text()
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); import gedcom, tree_check; "
            "print(tree_check.rank_links(gedcom.loads(sys.stdin.buffer.read())))"
        )
        outputs = {
            subprocess.run(
                [sys.executable, "-c", code, str(SCRIPTS)],
                input=text.encode(),
                capture_output=True,
                check=True,
                env={**os.environ, "PYTHONHASHSEED": seed},
            ).stdout
            for seed in ("1", "2", "3")
        }
        self.assertEqual(len(outputs), 1)
        doc = gedcom.loads(text.encode())
        single = tree_check._measure(doc, workers=1)[1]
        several = tree_check._measure(doc, workers=3)[1]
        self.assertEqual(single, several)

    def test_loops_and_self_parents_are_reported(self) -> None:
        tree = village()
        tree.person("A", "Ann /Loop/", "F")
        tree.person("B", "Bo /Loop/", "M")
        tree.person("S", "Sid /Self/", "M")
        tree.family("L1", "B", None, ["A"])
        tree.family("L2", None, "A", ["B"])
        tree.family("L3", "S", None, ["S"])
        findings = {(one.child, one.parent): one for one in check(tree.document())}

        self.assertIn("loop", " ".join(findings["A", "B"].reasons))
        self.assertIn("their own father", findings["S", "S"].reasons[0])
        self.assertTrue(all(findings[pair].p_wrong >= 0.5 for pair in (("A", "B"), ("B", "A"), ("S", "S"))))

    def test_same_sex_and_third_parents_are_covered(self) -> None:
        tree = village()
        for key in ("P1", "P2"):
            tree.person(key, f"{key} /Pair/", "M", "1 JAN 1950")
        tree.person("K", "Kim /Pair/", "F", "1 JAN 1980")
        tree.family("FP", "P1", "P2", ["K"])

        self.assertLessEqual({("K", "P1"), ("K", "P2")}, {row[:2] for row in rank_links(tree.document())})

    def test_awkward_trees_do_not_crash(self) -> None:
        loop = Tree()
        loop.person("A", "Ann /Loop/", "F", "1800")
        loop.person("B", "Bo /Loop/", "M", "1820")
        loop.family("F1", "B", None, ["A"])
        loop.family("F2", None, "A", ["B"])
        self_parent = Tree()
        self_parent.person("A", "Ann /Self/", "F")
        self_parent.family("F1", None, "A", ["A"])
        bare = Tree()
        for key in "ABCD":
            bare.person(key, "//", "U", "sometime")
        bare.family("F1", "A", "B", ["C", "D"])
        for tree in (loop, self_parent, bare, Tree()):
            doc = tree.document()
            rank_links(doc)
            for finding in check(doc):
                self.assertIsInstance(finding, Finding)
                self.assertTrue(finding.reasons)
                self.assertTrue(finding.settle)


class GroupingTests(unittest.TestCase):
    @staticmethod
    def entries(tree):
        model, rows = tree_check._measure(tree.document())
        findings = tree_check._findings(model, rows)
        return model, findings, tree_check._entries(model, rows, findings)

    def test_a_child_in_the_wrong_family_is_one_mistake(self) -> None:
        model, findings, entries = self.entries(swapped_father())
        entry = entries[0]

        self.assertEqual([one.parent for one in entry.links], ["TF", "TM"])
        self.assertEqual({one.rival_family for one in entry.links}, {"FL"})
        self.assertEqual(entry.at_risk, 2)
        self.assertEqual(len(entry.reasons), len(set(entry.reasons)))
        self.assertEqual(sum("A better fit elsewhere" in reason for reason in entry.reasons), 1)
        self.assertEqual(sum("The places recorded for" in reason for reason in entry.reasons), 1)
        self.assertIn("places recorded for William and Grace", " ".join(entry.reasons))
        for one in entry.links:  # nothing said of either parent alone is lost
            self.assertLessEqual({r for r in one.reasons if "places recorded" not in r}, set(entry.reasons))
        self.assertEqual(sum(len(one.links) for one in entries), len(findings))

    def test_reasons_about_the_brothers_and_sisters_are_told_once(self) -> None:
        text = swapped_father().text().replace("Thomas /Marlow/", "Thomas /Harker/")
        model, rows = tree_check._measure(gedcom.loads(text.encode()))
        entries = tree_check._entries(model, rows, tree_check._findings(model, rows))
        entry = next(one for one in entries if one.links[0].child == "X")

        self.assertEqual(len(entry.links), 2)
        self.assertEqual(sum("The other children here are called" in reason for reason in entry.reasons), 1)

    def test_one_wrong_parent_stays_a_single_link(self) -> None:
        tree = village()
        place = "Leeds, Yorkshire, England"
        tree.person("F", "Amos /Fenn/", "M", "1 JAN 1800", place, "1 MAR 1870")
        tree.person("W1", "Jane /Wick/", "F", "1 JAN 1802", place, "1 MAR 1830")
        tree.person("W2", "Agnes /Sayle/", "F", "1 JAN 1808", place, "1 MAR 1880")
        first = [
            tree.person(f"A{y}", f"{n} /Fenn/", "F", f"3 MAY {y}", place) for y, n in ((1826, "Ann"), (1828, "Ruth"))
        ]
        second = [
            tree.person(f"B{y}", f"{n} /Fenn/", "F", f"3 MAY {y}", place) for y, n in ((1836, "Ada"), (1838, "Eve"))
        ]
        tree.person("X", "Emma /Fenn/", "F", "3 MAY 1834", place)
        tree.family("FW1", "F", "W1", [*first, "X"], "1 FEB 1825", place)
        tree.family("FW2", "F", "W2", second, "1 FEB 1833", place)
        entry = next(one for one in self.entries(tree)[2] if one.links[0].child == "X")

        self.assertEqual([one.parent for one in entry.links], ["W1"])
        self.assertEqual(entry.links[0].rival, "W2")

    def test_different_doubts_about_two_parents_are_kept_apart(self) -> None:
        model, findings, _ = self.entries(swapped_father())
        left, right = (next(one for one in findings if one.parent == key) for key in ("TF", "TM"))
        elsewhere = replace(right, rival_family="F1")
        plain = [replace(one, rival_family=None) for one in (left, right)]

        self.assertTrue(tree_check._one_mistake(model, left, right, ["a"], ["b"]))
        self.assertFalse(tree_check._one_mistake(model, left, elsewhere, ["a"], ["a"]))
        self.assertTrue(tree_check._one_mistake(model, *plain, ["a", "b"], ["b", "a", "c"]))
        self.assertFalse(tree_check._one_mistake(model, *plain, ["a", "b", "c"], ["d", "e", "c"]))
        self.assertTrue(tree_check._one_mistake(model, *plain, ["a", "b"], ["c", "b", "d", "e"]))
        self.assertFalse(tree_check._one_mistake(model, *plain, [], []))


class AncestorTests(unittest.TestCase):
    @staticmethod
    def slow(parents: list[list[int]]) -> list[int]:
        totals = []
        for start in range(len(parents)):
            seen, queue = {start}, [start]
            while queue:
                for up in parents[queue.pop()]:
                    if up not in seen:
                        seen.add(up)
                        queue.append(up)
            totals.append(len(seen))
        return totals

    def test_matches_a_plain_walk_on_random_graphs_with_loops(self) -> None:
        import random

        picker = random.Random(5)
        for size in (1, 2, 5, 30, 80):
            for loops in (False, True):
                parents = [
                    sorted({picker.randrange(size if loops else i) for _ in range(picker.randrange(3))})
                    if loops or i
                    else []
                    for i in range(size)
                ]
                before = copy.deepcopy(parents)
                self.assertEqual(ancestor_counts(parents), self.slow(parents))
                self.assertEqual(parents, before)

    def test_a_long_line_does_not_exhaust_the_stack(self) -> None:
        count = 30_000
        parents = [[i + 1] if i + 1 < count else [] for i in range(count)]
        totals = ancestor_counts(parents)
        self.assertEqual((totals[0], totals[-1]), (count, 1))


class NameTests(unittest.TestCase):
    def test_spellings(self) -> None:
        for left, right in (
            ("smith", "smyth"),
            ("kowalski", "kowalska"),
            ("ivanov", "ivanova"),
            ("bradbury", "bradbery"),
            ("jansen", "janssen"),
        ):
            self.assertTrue(near_spelling(left, right), (left, right))
        for left, right in (("smith", "jones"), ("hall", "hill"), ("brown", "browning")):
            self.assertFalse(near_spelling(left, right), (left, right))

    def test_patronymics(self) -> None:
        for word, father in (
            ("hansen", "hans"),
            ("hansdotter", "hans"),
            ("jonsdottir", "jon"),
            ("petrovich", "petr"),
            ("jansz", "jan"),
            ("nielsen", "niels"),
        ):
            self.assertTrue(is_patronymic_of(word, father), (word, father))
        for word, father in (("hansen", "peder"), ("mason", "john"), ("olsen", "hans")):
            self.assertFalse(is_patronymic_of(word, father), (word, father))


class CommandTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.tree = self.folder / "tree.ged"
        self.tree.write_bytes(swapped_father().text().encode())

    def run_script(self, *arguments, tree=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(tree or self.tree), *map(str, arguments)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

    def test_report_for_a_reader(self) -> None:
        result = self.run_script("--limit", "1")

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(result.stdout.startswith("Private: "))
        self.assertIn("Look for: ", result.stdout)
        self.assertNotIn("\n2. ", result.stdout)

    def test_readers_get_words_and_one_entry_per_mistake(self) -> None:
        page_file = self.folder / "page.html"
        text = self.run_script().stdout
        self.run_script("--html", page_file)
        page = re.sub(r"<style>.*?</style>", "", page_file.read_text(encoding="utf-8"), flags=re.S)
        report = json.loads(self.run_script("--json").stdout)

        self.assertEqual({(one["child"], one["parent"]) for one in report["findings"]}, {("X", "TF"), ("X", "TM")})
        self.assertTrue(all(0.5 <= one["p_wrong"] < 1 for one in report["findings"]))
        self.assertIn("William Marlow and Grace Penrose as parents of Thomas Marlow", page)
        self.assertRegex(
            text, r"1\. William Marlow \(TF.*\) and Grace Penrose \(TM.*\) as parents of Thomas Marlow \(X"
        )
        self.assertNotIn("\n2. ", text)
        for shown in (text, page):
            self.assertNotIn("%", shown)
            self.assertIn("Check first", shown)
            self.assertIn("1 possible mistake found, in 2 parent links.", shown)
            self.assertIn("--cut X:TF --cut X:TM --export NEW.ged", shown)
            self.assertEqual(shown.count("What the words mean"), 1)
        self.assertEqual(page.count("The strongest doubts come first."), 1)
        self.assertEqual(page.count("<article"), 1)

    def test_the_command_shown_removes_both_links(self) -> None:
        out = self.folder / "out.ged"
        shown = re.search(r"copy: (.*) --export", self.run_script().stdout).group(1)
        result = self.run_script(*shown.split(), "--export", out)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("X", {child for family in gedcom.load(out).families.values() for child in family.children})

    def test_a_sound_tree_exits_zero(self) -> None:
        sound = self.folder / "sound.ged"
        sound.write_bytes(village().text().encode())
        result = self.run_script("--json", tree=sound)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["findings"], [])

    def test_json_envelope(self) -> None:
        report = json.loads(self.run_script("--json").stdout)

        self.assertIs(report["private"], True)
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["doubtful"], len(report["findings"]))
        self.assertLessEqual(
            {"child", "parent", "family", "p_wrong", "at_risk", "reasons", "settle"}, set(report["findings"][0])
        )

    def test_unreadable_file_is_an_issue(self) -> None:
        result = self.run_script("--json", tree=self.folder / "missing.ged")

        self.assertEqual(result.returncode, 1)
        self.assertEqual([issue["code"] for issue in json.loads(result.stdout)["issues"]], ["FILE_READ_ERROR"])

    def test_empty_file_is_an_issue(self) -> None:
        empty = self.folder / "empty.ged"
        empty.write_bytes(b"")
        result = self.run_script(tree=empty)

        self.assertEqual(result.returncode, 1)
        self.assertIn("NO_PEOPLE", result.stdout)

    def test_cut_and_export_removes_only_that_link(self) -> None:
        before = self.tree.read_bytes()
        out = self.folder / "out.ged"
        result = self.run_script("--cut", "@X@:@TF@", "--export", out)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.tree.read_bytes(), before)
        old, new = gedcom.loads(before), gedcom.load(out)
        parents = lambda doc: {  # noqa: E731
            (child, parent)
            for family in doc.families.values()
            for child in family.children
            for parent in family.parents
        }
        self.assertEqual(parents(old) - parents(new), {("X", "TF")})
        self.assertEqual(parents(new) - parents(old), set())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)

    def test_nothing_is_ever_overwritten(self) -> None:
        kept = self.folder / "kept"
        kept.write_text("mine", encoding="utf-8")
        before = self.tree.read_bytes()
        for option in ("--export", "--html"):
            for target in (kept, self.tree):
                result = self.run_script(option, target)
                self.assertEqual(result.returncode, 1)
                self.assertIn("OUTPUT_EXISTS", result.stdout)
        self.assertEqual(kept.read_text(encoding="utf-8"), "mine")
        self.assertEqual(self.tree.read_bytes(), before)

    def test_cutting_an_unknown_link_writes_nothing(self) -> None:
        out = self.folder / "out.ged"
        result = self.run_script("--cut", "X:LF", "--export", out)

        self.assertEqual(result.returncode, 1)
        self.assertIn("LINK_NOT_FOUND", result.stdout)
        self.assertFalse(out.exists())
        self.assertEqual(self.run_script("--cut", "X:TF").returncode, 2)
        self.assertEqual(self.run_script("--cut", "nonsense", "--export", out).returncode, 2)

    def test_page_is_self_contained_private_and_linked(self) -> None:
        out = self.folder / "page.html"
        self.assertEqual(self.run_script("--html", out).returncode, 1)
        page = out.read_text(encoding="utf-8")
        reader = PageReader()
        reader.feed(page)

        self.assertIn("Private: this can name living people", page)
        self.assertEqual(reader.sources, [])
        self.assertNotIn("script", reader.tags)
        self.assertNotRegex(page, r"https?://")
        self.assertEqual(len(reader.ids), len(set(reader.ids)))
        self.assertLessEqual(set(reader.targets), set(reader.ids))
        self.assertIn("svg", reader.tags)
        self.assertIn("doubtful link", page)

    def test_page_escapes_everything_from_the_file(self) -> None:
        nasty = "<img src=x onerror=alert(1)>\"'&"
        text = (
            swapped_father()
            .text()
            .replace("Thomas /Marlow/", f"Thomas{nasty} /Marlow{nasty}/")
            .replace("Leeds,", f"Leeds{nasty},")
        )
        tree = self.folder / f"a{'<b>' if os.name == 'posix' else ''}.ged"
        tree.write_bytes(text.encode())
        out = self.folder / "page.html"
        self.run_script("--html", out, tree=tree)
        page = out.read_text(encoding="utf-8")

        self.assertNotIn("<img", page)
        self.assertNotIn("<b>", page)
        self.assertIn("&lt;img", page)
        reader = PageReader()
        reader.feed(page)
        self.assertFalse([name for name in reader.attributes if name.startswith("on")])

    def test_nothing_from_the_file_can_run_when_a_suggested_command_is_pasted(self) -> None:
        text = swapped_father().text()
        for number, name in enumerate(re.findall(r"^0 @([^@]+)@ INDI", text, re.M)):
            text = text.replace(f"@{name}@", f"@P{number}$(touch pwned)`id`;x@")
        tree = self.folder / "odd-ids.ged"
        tree.write_text(text, encoding="utf-8")
        shown = self.run_script(tree=tree).stdout
        options = re.search(r"To leave this out of a copy: (.+) --export", shown).group(1)
        words = shlex.split(options)

        self.assertNotRegex(re.sub(r"'[^']*'", "", options), r"[$`;(]")
        self.assertEqual(self.run_script(*words, "--export", self.folder / "out.ged", tree=tree).returncode, 0)

    def test_control_characters_in_names_never_reach_the_terminal(self) -> None:
        tree = self.folder / "escape.ged"
        tree.write_text(swapped_father().text().replace("Thomas /", "Tho\x1b[31mmas\u202e /"), encoding="utf-8")
        shown = self.run_script(tree=tree).stdout

        self.assertIn("Tho", shown)
        self.assertNotRegex(shown, "[\x00-\x09\x0b-\x1f\x7f-\x9f\u202a-\u202e]")

    def test_exit_status_counts_doubts_that_were_not_shown(self) -> None:
        self.assertEqual(self.run_script("--limit", "0").returncode, 1)

    def test_page_tells_how_to_save_a_copy_in_a_way_that_works(self) -> None:
        out = self.folder / "page.html"
        self.run_script("--html", out)
        page = out.read_text(encoding="utf-8")
        pairs = json.loads(unescape(re.search(r'data-cuts="([^"]+)"', page).group(1)))
        cuts = [word for child, parent in pairs for word in ("--cut", f"{child}:{parent}")]

        self.assertIn("in place of <code>--html</code>", page)
        self.assertEqual(self.run_script(*cuts, "--export", self.folder / "new.ged").returncode, 0)

    def test_archive_becomes_a_plain_tree_when_the_copy_is_named_ged(self) -> None:
        packed = self.folder / "tree.gdz"
        with zipfile.ZipFile(packed, "w") as archive:
            archive.writestr("gedcom.ged", swapped_father().text())
            archive.writestr("photo.jpg", b"picture")
        plain, kept, odd = (self.folder / name for name in ("a.ged", "b.gdz", "c.gdz"))

        self.assertEqual(self.run_script("--cut", "X:TF", "--export", plain, tree=packed).returncode, 0)
        self.assertEqual(self.run_script("--cut", "X:TF", "--export", kept, tree=packed).returncode, 0)
        self.assertTrue(plain.read_bytes().startswith(b"0 HEAD"))
        with zipfile.ZipFile(kept) as archive:
            self.assertEqual(archive.read("photo.jpg"), b"picture")
            self.assertEqual(archive.read("gedcom.ged"), plain.read_bytes())
        self.assertIn("EXPORT_NAME", self.run_script("--cut", "X:TF", "--export", odd).stdout)
        self.assertFalse(odd.exists())

    def test_half_a_character_in_a_name_does_not_stop_the_page(self) -> None:
        tree = self.folder / "half.ged"
        text = swapped_father().text().replace("CHAR UTF-8", "CHAR UNICODE").replace("Thomas /", "Tho\ud83d /")
        tree.write_bytes(b"\xff\xfe" + text.encode("utf-16-le", "surrogatepass"))
        out = self.folder / "page.html"

        self.assertEqual(self.run_script("--html", out, tree=tree).returncode, 1)
        self.assertIn("Tho", out.read_text(encoding="utf-8"))

    def test_json_names_the_people_in_each_link(self) -> None:
        found = json.loads(self.run_script("--json").stdout)["findings"]

        self.assertEqual({one["parent_name"] for one in found}, {"William Marlow", "Grace Penrose"})
        self.assertEqual({one["child_name"] for one in found}, {"Thomas Marlow"})
        self.assertIn("Sarah Booth", {one["rival_name"] for one in found})

    def test_ids_with_colons_and_dashes_can_be_cut_as_suggested(self) -> None:
        for odd in ("I:9", "-9"):
            with self.subTest(id=odd):
                tree = self.folder / f"odd{ord(odd[0])}.ged"
                tree.write_text(swapped_father().text().replace("@X@", f"@{odd}@"), encoding="utf-8")
                shown = self.run_script(tree=tree).stdout
                words = shlex.split(re.search(r"To leave this out of a copy: (.+) --export", shown).group(1))
                result = self.run_script(*words, "--export", self.folder / f"new{ord(odd[0])}.ged", tree=tree)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_one_person_standing_in_hundreds_of_families_is_not_slow(self) -> None:
        tree = Tree()
        tree.person("U", "Unknown /Unknown/", "F")
        for number in range(600):
            place = f"Parish{number % 40}, Kent, England"
            tree.person(f"H{number}", f"John /Name{number}/", "M", str(1700 + number % 150), place)
            tree.person(f"K{number}", f"Ann /Name{number}/", "F", str(1730 + number % 150), place)
            tree.family(f"F{number}", f"H{number}", "U", [f"K{number}"])
        started = time.perf_counter()
        check(tree.document())
        self.assertLess(time.perf_counter() - started, 20)


if __name__ == "__main__":
    unittest.main()
