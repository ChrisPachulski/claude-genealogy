import codecs
import io
import json
import re
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from datetime import date
from pathlib import Path
from typing import Self


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "plugins" / "genealogy" / "scripts"
FIXTURES = ROOT / "tests" / "fixtures" / "import"
IMPORTED = Path("research") / "imported"
sys.path.insert(0, str(SCRIPTS))

from family_gedcom import gedcom_family, read_records  # noqa: E402
from family_private import private_kinds, take_out, withhold_private  # noqa: E402
from family_table import table_family  # noqa: E402
from family_text import date_span, decode_text, is_simplified, plain_words, tidy_date  # noqa: E402
from family_tree import build_tree, family_title, impossible_facts, living_counts, next_questions, summary_lines  # noqa: E402
from privacy_scan import scan_tree, text_issues  # noqa: E402
from tree_validate import validate_tree  # noqa: E402


TODAY = date(2026, 12, 22)


def run_import(source: Path, project: Path, *options: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "import_family.py"), str(source), str(project), *options],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def gedcom(body: str, *, version: str = "5.5.1", letters: str = "UTF-8") -> str:
    return f"0 HEAD\n1 GEDC\n2 VERS {version}\n1 CHAR {letters}\n{body.strip()}\n0 TRLR\n"


def person(number: int, name: str, *lines: str) -> str:
    return "\n".join([f"0 @I{number}@ INDI", f"1 NAME {name}", *lines])


def build(family: dict, *, start: int = 0) -> dict:
    return build_tree(
        family, project={"id": "test", "name": "Test"}, start=start, today=TODAY, told=False
    )


def names(family: dict) -> list[str]:
    return [entry["name"] for entry in family["people"]]


def links(family: dict) -> set[tuple[str, str, str]]:
    known = names(family)
    return {(known[one], kind, known[other]) for one, other, kind in [*family["parents"], *family["couples"]]}


class TextTests(unittest.TestCase):
    def test_every_encoding_gives_the_same_names(self: Self) -> None:
        text = gedcom(person(1, "Zoë /Łąka-Müller/"), letters="{}")
        accents = "Zoë Łąka-Müller"
        for label, data in {
            "UTF-8": text.format("UTF-8").encode(),
            "UTF-8 with a mark": codecs.BOM_UTF8 + text.format("UTF-8").encode(),
            "UTF-16 little": text.format("UNICODE").encode("utf-16-le"),
            "UTF-16 big": codecs.BOM_UTF16_BE + text.format("UNICODE").encode("utf-16-be"),
            "UTF-8 labelled ANSEL": text.format("ANSEL").encode(),
            "Windows-1250": text.format("WINDOWS-1250").encode("cp1250"),
        }.items():
            with self.subTest(label):
                self.assertEqual(names(gedcom_family(data)), [accents])

    def test_windows_letters_are_read_and_a_wrong_label_is_reported(self: Self) -> None:
        text = gedcom(person(1, "Zoë /Müller/"), letters="{}")
        right = gedcom_family(text.format("ANSI").encode("cp1252"))
        wrong = gedcom_family(text.format("UTF-8").encode("cp1252"))

        self.assertEqual(names(right), ["Zoë Müller"])
        self.assertEqual(right["checks"], [])
        self.assertEqual(names(wrong), ["Zoë Müller"])
        self.assertEqual(len(wrong["checks"]), 1)
        self.assertIn("look over names with accents", wrong["checks"][0])

    def test_ansel_accents_come_before_their_letter(self: Self) -> None:
        data = gedcom(person(1, "NAME"), letters="ANSEL").encode().replace(
            b"NAME NAME", b"NAME Zo\xe8e /\xa1\xf1aka-M\xe8uller \xe2\xb1 \xcf/"
        )
        text, used = decode_text(data, "ANSEL")

        self.assertEqual(used, "ANSEL")
        self.assertIn("Zoë /Łąka-Müller", text)
        self.assertIn("ß/", text)
        self.assertEqual(names(gedcom_family(data))[0][:15], "Zoë Łąka-Müller")

    def test_a_letter_cut_in_half_by_a_continued_line_is_mended(self: Self) -> None:
        data = gedcom(person(1, "Ann /Example/", "1 NOTE caf#")).encode()
        whole = "é".encode()
        cut = data.replace(b"caf#", b"caf" + whole[:1] + b"\n2 CONC " + whole[1:] + b" owner")

        self.assertIn("café owner", gedcom_family(cut)["people"][0]["notes"])

    def test_dates_are_written_in_plain_english(self: Self) -> None:
        self.assertEqual(tidy_date("4 JUN 1988"), "1988-06-04")
        self.assertEqual(tidy_date("jun 1988"), "1988-06")
        same = {
            "ABT 1850": "about 1850", "EST JUN 1850": "about June 1850", "CAL 1850": "about 1850", "bef 4 jun 1900": "before 4 June 1900",
            "AFT 1900": "after 1900", "Abt. 1850": "about 1850", "BET 1947 AND 1949": "between 1947 and 1949",
            "FROM MAY 1970 TO 1990": "from May 1970 to 1990", "FROM 1970": "from 1970", "TO 1990": "until 1990",
            "INT 1850 (after the flood)": "about 1850 (after the flood)", "31 FEB 1900": "31 February 1900",
            "44 B.C.": "44 B.C.", "BEF 144 B.C.": "before 144 B.C.",
        }
        for written, plain in same.items():
            with self.subTest(written):
                self.assertEqual((tidy_date(written), is_simplified(written)), (plain, False))
                self.assertEqual(date_span(plain), date_span(written))
        for written in ("(the great snow)", "1850", "12/05/1920", "1920/05", "To be checked, 1950", "from memory 1950",
                        "about 1850", "before the harvest", "4 June 1950"):
            with self.subTest(written):
                self.assertEqual((tidy_date(written), is_simplified(written)), (written, False))

    def test_double_years_and_other_calendars_are_simplified_but_still_true(self: Self) -> None:
        for written, plain in {
            "30 JAN 1899/00": "30 January 1899 or 1900", "BET 1699/1700 AND 1710": "between 1699 or 1700 and 1710",
            "BEF 1748/49": "before 1748 or 1749", "AFT 1748/9": "after 1748 or 1749",
            "@#DJULIAN@ 5 MAR 1868": "5 March 1868 (Julian calendar)",
            "BET @#DJULIAN@ 1700 AND @#DGREGORIAN@ 1710": "between 1700 (Julian calendar) and 1710",
            "@#DFRENCH R@ 3 VEND 12": "between 1803 and 1804", "@#DHEBREW@ 13 CSH 5760": "between 1999 and 2000",
            "BEF @#DHEBREW@ 5600": "before 1840", "AFT @#DHEBREW@ 5600": "after 1839",
        }.items():
            with self.subTest(written):
                self.assertEqual((tidy_date(written), is_simplified(written)), (plain, True))
                self.assertIsNotNone(date_span(plain))
                if "/" in written:
                    self.assertEqual(date_span(plain), date_span(written))
        self.assertEqual(date_span("1899 or 1900"), ((1899, 1, 1), (1900, 12, 31)))
        self.assertEqual(tidy_date("@#DGREGORIAN@ 4 JUN 1988"), "1988-06-04")
        self.assertEqual(plain_words("30 JAN 1899/00"), "30 January 1899/00")
        self.assertEqual(plain_words("@#DHEBREW@ 13 CSH 5760"), "Hebrew 13 CSH 5760")

    def test_dates_are_read_no_tighter_than_they_were_written(self: Self) -> None:
        for written, expected in {
            "1988-06-04": ((1988, 6, 4), (1988, 6, 4)),
            "12 May 1920": ((1920, 5, 12), (1920, 5, 12)),
            "May 12, 1920": ((1920, 5, 12), (1920, 5, 12)),
            "1920": ((1920, 1, 1), (1920, 12, 31)),
            "11 FEB 1699/00": ((1699, 2, 11), (1700, 2, 11)),
            "BET 1850 AND 1860": ((1850, 1, 1), (1860, 12, 31)),
            "1850-1860": ((1850, 1, 1), (1860, 12, 31)),
            "1850-60": ((1850, 1, 1), (1860, 12, 31)),
            "1850s": ((1850, 1, 1), (1859, 12, 31)),
            "ABT 1850": ((1845, 1, 1), (1855, 12, 31)),
            "BEF 1850": ((0, 1, 1), (1850, 12, 31)),
            "AFT 1850": ((1850, 1, 1), (9999, 12, 31)),
            "@#DHEBREW@ 1 TSH 5600": ((1839, 1, 1), (1840, 12, 31)),
            "French Republican 3 VEND 12": ((1803, 1, 1), (1804, 12, 31)),
            "MARRIED 1920": ((1920, 1, 1), (1920, 12, 31)),
        }.items():
            with self.subTest(written):
                self.assertEqual(date_span(written), expected)
        for written in ("", "44 B.C.", "12-May-20", "the great snow"):
            self.assertIsNone(date_span(written), written)


class GedcomTests(unittest.TestCase):
    def test_a_full_older_file_keeps_names_links_dates_and_leads(self: Self) -> None:
        family = gedcom_family((FIXTURES / "kestrel-551.ged").read_bytes())
        tree = build(family)
        people = {entry["name"]: entry for entry in tree["people"]}

        self.assertEqual(validate_tree(tree), [])
        self.assertEqual(
            links(family),
            {
                ("Tom Kestrel Jr", "parent", "Rose Kestrel"),
                ("Zoë Marrow", "parent", "Rose Kestrel"),
                ("Hester Marrow", "parent", "Zoë Marrow"),
                ("Ada Lark", "adoptive-parent", "Zoë Marrow"),
                ("Tom Kestrel", "parent", "Tom Kestrel Jr"),
                ("Orla Finch", "step-parent", "Tom Kestrel Jr"),
                ("Tom Kestrel Jr", "spouse", "Zoë Marrow"),
                ("Tom Kestrel", "partner", "Orla Finch"),
                ("Piet Heron", "partner", "Orla Finch"),
            },
        )
        self.assertEqual(people["Zoë Marrow"]["aliases"], ["Zoë Kestrel", "Zoe Marrow-Kestrel"])
        self.assertIn("Zoë Kestrel: married name.", people["Zoë Marrow"]["notes"])
        self.assertEqual(people["Hester Marrow"]["birth"]["date"], "30 January 1899 or 1900")
        self.assertIn("The file writes the birth date as 30 JAN 1899/00.", people["Hester Marrow"]["notes"])
        self.assertEqual(people["Ada Lark"]["birth"]["date"], "5 March 1868 (Julian calendar)")
        self.assertIn("The file writes the birth date as Julian 5 MAR 1868.", people["Ada Lark"]["notes"])
        self.assertNotIn("The file writes", people["Rose Kestrel"]["notes"])
        self.assertIn("Another birth given: 1901.", people["Hester Marrow"]["notes"])
        self.assertIn("She wrote a neat hand.\nHer books are lost.", people["Hester Marrow"]["notes"])
        self.assertIn("Lead to check, for birth: Register of the Invented Mill", people["Hester Marrow"]["notes"])
        self.assertIn("Married: 1 April 1980, Exampleton. Divorced.", people["Zoë Marrow"]["notes"])

    def test_everything_imported_is_an_unproved_claim_about_a_living_person(self: Self) -> None:
        for source in ("kestrel-551.ged", "kestrel-70.ged", "broken.ged"):
            tree = build(gedcom_family((FIXTURES / source).read_bytes()))
            with self.subTest(source):
                self.assertEqual(validate_tree(tree), [])
                self.assertEqual({entry["privacy"] for entry in tree["people"]}, {"living"})
                claims = [*tree["people"], *tree["relationships"]]
                claims += [entry[event] for entry in tree["people"] for event in ("birth", "death") if event in entry]
                self.assertEqual({claim["confidence"] for claim in claims}, {"hypothesis"})
                self.assertEqual({tuple(claim["citations"]) for claim in claims}, {("source-import",)})
                self.assertEqual([entry["layer"] for entry in tree["sources"]], ["derivative"])
                self.assertNotIn("supports_relationships", tree["sources"][0])

    def test_only_a_stated_death_or_burial_counts_as_one(self: Self) -> None:
        for lines, stated in {
            ("1 DEAT Y",): True,
            ("1 DEAT", "2 DATE 1950"): True,
            ("1 BURI", "2 PLAC Exampleton"): True,
            ("1 CREM Y",): True,
            ("1 DEAT",): False,
            ("1 DEAT N",): False,
            ("1 DEAT", "2 DATE"): False,
            ("1 DEAT", "2 PLAC , ,"): False,
            ("1 DEAT", "2 DATE Living"): False,
            ("1 DEAT", "2 DATE (still living)"): False,
        }.items():
            with self.subTest(lines):
                family = gedcom_family(gedcom(person(1, "Ann /Example/", *lines)).encode())
                self.assertEqual(family["people"][0]["death"] is not None, stated)

    def test_the_newer_format_keeps_phrases_shared_notes_and_things_that_did_not_happen(self: Self) -> None:
        family = gedcom_family((FIXTURES / "kestrel-70.ged").read_bytes())
        people = {entry["name"]: entry for entry in family["people"]}

        self.assertEqual(people["Lin Osprey"]["birth"]["date"], "30 January 1649 (30 January 1648/49)")
        self.assertIsNone(people["Lin Osprey"]["death"])
        self.assertEqual(people["Mei Osprey"]["death"]["date"], "before the harvest")
        self.assertIn("A shared note about Lin.", people["Lin Osprey"]["notes"])
        self.assertIn("@home she was called Mei\nwrite to mei@example.invalid", people["Mei Osprey"]["notes"])
        self.assertEqual(
            links(family),
            {
                ("Mei Osprey", "parent", "Lin Osprey"),
                ("Ida Teal", "adoptive-parent", "Lin Osprey"),
                ("Jon Teal", "partner", "Ida Teal"),
            },
        )

    def test_broken_lines_repeated_ids_and_loops_do_not_stop_the_import(self: Self) -> None:
        family = gedcom_family((FIXTURES / "broken.ged").read_bytes())
        found = " ".join(impossible_facts(family))

        self.assertEqual(names(family), ["Ned Loop", "Amy Loop", "Old Timer", "", "Second Amy"])
        self.assertIn(
            "Ned wrote to his sister\nand the letter broke across lines.\n1881 was the year he gave.",
            family["people"][0]["notes"],
        )
        self.assertEqual(family["people"][1]["birth"]["date"], "1905")
        self.assertIn("Ned Loop died (1890) before being born (1900).", found)
        self.assertIn("Old Timer lived more than 120 years (1800 to 1950).", found)
        self.assertIn("Old Timer (born 1800) is linked to themselves.", found)
        self.assertIn("own ancestors, which cannot be: Ned Loop (born 1900), Amy Loop (born 1905).", found)
        self.assertIn("Two records share the ID I2.", " ".join(family["checks"]))
        self.assertIn("cut short", " ".join(family["checks"]))

    def test_every_line_is_brought_over_or_listed(self: Self) -> None:
        for source in ("kestrel-551.ged", "kestrel-70.ged", "broken.ged"):
            text = (FIXTURES / source).read_text(encoding="utf-8")
            family = gedcom_family(text.encode())
            told = json.dumps(build(family), ensure_ascii=False)
            listed = {number for entry in family["left_out"] for number in entry["lines"]}
            with self.subTest(source):
                for number, line in enumerate(text.splitlines(), start=1):
                    value = re.sub(r"^\d+ (@\w+@ )?\w+ ?", "", line).replace("@@", "@").strip()
                    value = value.replace("/", "") if re.match(r"\d (NAME|TRAN) ", line) else value
                    if number in listed or not value or re.fullmatch(r"@\w+@|Y", value):
                        continue
                    if re.match(r"\d+ (CHAR|FORM|DATE|PEDI|_FREL|_MREL|PLAC|TYPE|ADOP|NO|CONC|STAT)\b", line):
                        continue
                    self.assertIn(json.dumps(value, ensure_ascii=False)[1:-1], told, f"{source} line {number}: {line}")

    def test_contact_details_are_named_but_never_copied(self: Self) -> None:
        family = gedcom_family((FIXTURES / "kestrel-551.ged").read_bytes())
        written = json.dumps([build(family), family["left_out"]])

        self.assertNotIn("202-555-0143", written)
        self.assertNotIn("rose@", written)
        self.assertIn("EMAIL", [entry["text"] for entry in family["left_out"]])

    def test_a_person_with_several_marriages_keeps_each_one(self: Self) -> None:
        body = "\n".join([
            person(1, "Ann /Example/"), person(2, "Bob /Example/"), person(3, "Cal /Example/"),
            "0 @F1@ FAM", "1 HUSB @I2@", "1 WIFE @I1@", "1 MARR", "2 DATE 1900",
            "0 @F2@ FAM", "1 HUSB @I3@", "1 WIFE @I1@", "1 MARR", "2 DATE 1910",
            "0 @F3@ FAM", "1 HUSB @I2@", "1 WIFE @I1@", "1 MARR", "2 DATE 1920",
        ])
        family = gedcom_family(gedcom(body).encode())
        tree = build(family)

        self.assertEqual([entry["type"] for entry in tree["relationships"]], ["spouse", "spouse"])
        self.assertEqual(
            re.findall(r"Married: (\d+)", tree["people"][0]["notes"]), ["1900", "1910", "1920"]
        )

    def test_a_disproven_parent_link_is_not_made(self: Self) -> None:
        body = "\n".join([
            person(1, "Ann /Example/", "1 FAMC @F1@", "2 STAT disproven"), person(2, "Bob /Example/"),
            "0 @F1@ FAM", "1 HUSB @I2@", "1 CHIL @I1@",
        ])
        family = gedcom_family(gedcom(body).encode())

        self.assertEqual(family["parents"], [])
        self.assertIn("disproven", " ".join(family["people"][0]["notes"]))
        self.assertTrue(any("disproven" in entry["text"] for entry in family["left_out"]))

    def test_long_lines_and_old_line_endings_are_read(self: Self) -> None:
        long = "word " * 5000 + "end"
        text = gedcom(person(1, "Ann /Example/", f"1 NOTE {long}"))
        for ending in ("\r", "\r\n"):
            family = gedcom_family(text.replace("\n", ending).encode())
            self.assertEqual(family["people"][0]["notes"], [long])

    def test_a_child_too_old_for_a_parent_is_reported_only_when_certain(self: Self) -> None:
        def facts(parent: str, child: str) -> list[str]:
            body = "\n".join([
                person(1, "Ann /Example/", "1 BIRT", f"2 DATE {parent}"),
                person(2, "Bob /Example/", "1 BIRT", f"2 DATE {child}"),
                "0 @F1@ FAM", "1 WIFE @I1@", "1 CHIL @I2@",
            ])
            return impossible_facts(gedcom_family(gedcom(body).encode()))

        self.assertIn("was younger than 12", facts("1900", "1908")[0])
        self.assertIn("was born after their child", facts("1900", "1880")[0])
        self.assertEqual(facts("ABT 1900", "1908"), [])
        self.assertEqual(facts("1900", "1912"), [])


class TableTests(unittest.TestCase):
    def test_forgiving_headings_answers_and_names(self: Self) -> None:
        family = table_family((FIXTURES / "family.csv").read_bytes())
        people = family["people"]

        self.assertEqual(validate_tree(build(family)), [])
        self.assertEqual([entry["death"] is not None for entry in people[:4]], [False, True, False, True])
        self.assertIsNone(people[2]["birth"])
        self.assertEqual(people[2]["unknown"], ["father", "born"])
        self.assertIn("Finch", people[7]["name"])
        self.assertIn(("Tom Kestrel", "spouse", "Orla Finch"), links(family))
        self.assertIn("Mother: not sure, maybe Ann.", people[6]["notes"])
        self.assertIn("Eye colour: green.", people[0]["notes"])
        self.assertNotIn("202-555-0143", json.dumps(build(family)))

    def test_namesakes_are_never_merged_or_guessed(self: Self) -> None:
        family = table_family((FIXTURES / "family.csv").read_bytes())
        checks = "\n".join(family["checks"])

        self.assertEqual(names(family).count("John Smith"), 2)
        self.assertEqual(names(family).count("Tom Kestrel"), 2)
        self.assertNotIn(("John Smith", "parent", "Mary Smith"), links(family))
        self.assertIn("can mean row 7 (born 1870) or row 8 (born 1901). No link was made.", checks)
        self.assertIn("John Smith is on rows 7, 8. They were kept as separate people.", checks)
        self.assertTrue(any("Which 'John Smith'" in text for text in next_questions(family, 6)[:3]))

    def test_an_id_column_settles_namesakes(self: Self) -> None:
        table = "id,name,born,father\np1,John Smith,1870,\np2,John Smith,1901,p1\np3,Mary Smith,1925,p2\np4,Al Smith,,p9\n"
        family = table_family(table.encode())

        self.assertEqual([(one, other) for one, other, _ in family["parents"]], [(0, 1), (1, 2)])
        self.assertIn("no row has that ID", " ".join(family["checks"]))
        self.assertEqual(len(family["people"]), 4)

    def test_a_shared_parent_without_a_row_is_added_once_and_reported(self: Self) -> None:
        family = table_family(b"name,father\nAnn Example,Bob Example\nCal Example,Bob Example\n")

        self.assertEqual(names(family), ["Ann Example", "Cal Example", "Bob Example"])
        self.assertEqual(len(family["parents"]), 2)
        self.assertIn("Bob Example has no row but is named on rows 2, 3.", " ".join(family["checks"]))

    def test_separators_and_encodings_that_spreadsheets_write(self: Self) -> None:
        rows = [["Name", "Mother's name", "Born"], ["Zoë Example", "Ann Example", "1920"]]
        for mark, codec in ((",", "utf-8-sig"), (";", "cp1252"), ("\t", "utf-16")):
            data = "\r\n".join(mark.join(row) for row in rows).encode(codec)
            with self.subTest(codec):
                family = table_family(data)
                self.assertIn(("Ann Example", "parent", "Zoë Example"), links(family))

    def test_an_answer_of_no_or_unknown_never_states_a_death(self: Self) -> None:
        for answer, stated in {
            "no": False, "No.": False, "still alive": False, "living": False, "unknown": False, "I don't know": False,
            "I don\N{RIGHT SINGLE QUOTATION MARK}t know": False, "?": False, "-": False, "not sure": False,
            "yes": True, "1950": True, "about 1950": True, "yes, don't know when": True, "in the war": True,
        }.items():
            with self.subTest(answer):
                family = table_family(f'name,died\nAnn Example,"{answer}"\n'.encode())
                self.assertEqual(family["people"][0]["death"] is not None, stated)

    def test_a_table_without_a_name_heading_says_what_is_needed(self: Self) -> None:
        with self.assertRaisesRegex(ValueError, "name, born, died, father, mother, partner, notes"):
            table_family(b"colour,size\nred,4\n")


class PrivateDetailTests(unittest.TestCase):
    TOLD = {
        "grew up in Enugu, mobile 07700 900123": ("grew up in Enugu, mobile", "07700 900123"),
        "Worked as a miller. Write to ada.finch@example.invalid": ("Worked as a miller.", "ada.finch"),
        "Lives at 12 Invented Road, Testford. Likes boats.": ("Likes boats.", "12 Invented Road"),
        "Passport number 123456789. Born by the sea.": ("Born by the sea.", "123456789"),
        "Met at the mill.\npassword: millwheel77": ("Met at the mill.", "millwheel77"),
        "Ring oh seven seven oh oh nine double oh one two three. Keeps bees.": ("Keeps bees.", "seven seven"),
    }

    def test_details_inside_notes_are_left_out_and_listed_in_every_way_in(self: Self) -> None:
        for note, (kept, gone) in self.TOLD.items():
            quoted = note.replace("\n", " ")
            continued = note.replace("@", "@@").replace("\n", "\n2 CONT ")
            ways = {
                "table": table_family(f'name,notes\nAnn Example,"{quoted}"\n'.encode()),
                "own column": table_family(f'name,hobbies\nAnn Example,"{quoted}"\n'.encode()),
                "how known": table_family(f'name,how known\nAnn Example,"{quoted}"\n'.encode()),
                "note": gedcom_family(gedcom(person(1, "Ann /Example/", f"1 NOTE {continued}")).encode()),
                "shared note": gedcom_family(
                    gedcom(person(1, "Ann /Example/", "1 NOTE @N1@") + f"\n0 @N1@ NOTE {continued.replace('2 CONT', '1 CONT')}").encode()
                ),
            }
            for way, read in ways.items():
                with self.subTest(note=note, way=way):
                    family = withhold_private(read, TODAY)
                    tree = json.dumps(build(family))
                    self.assertIn(kept, tree)
                    self.assertNotIn(gone, tree + json.dumps(family["left_out"]))
                    listed = [entry for entry in family["left_out"] if entry["kind"] == "private"]
                    self.assertEqual([entry["owner"] for entry in listed], ["Ann Example"])
                    found = {issue.code for issue in scan_tree(build(family), today=TODAY.year)}
                    self.assertLessEqual(found, {"PERSON_NOT_PUBLISHABLE", "PRIVACY_LIVING_PERSON"})

    def test_a_detail_in_a_name_or_place_is_left_out_too(self: Self) -> None:
        table = "name,birth place\nAnn Example 07700 900123,Testford 07700 900456\n"
        family = withhold_private(table_family(table.encode()), TODAY)

        self.assertEqual(names(family), ["Ann Example"])
        self.assertNotIn("900", json.dumps(build(family)))
        self.assertEqual({entry["text"].split(", ")[1] for entry in family["left_out"]}, {"in the name", "in the birth"})

    def test_the_listed_line_is_the_one_that_holds_the_detail(self: Self) -> None:
        body = person(1, "Ann /Example/", "1 NOTE Kept bees.", "2 CONT Call 07700 900123", "1 OCCU Miller")
        family = withhold_private(gedcom_family(gedcom(body).encode()), TODAY)

        self.assertEqual([entry["lines"] for entry in family["left_out"] if entry["kind"] == "private"], [[8]])

    def test_old_addresses_record_numbers_and_ordinary_notes_stay(self: Self) -> None:
        for note in (
            "In 1911 he lived at 9 Mill Lane, Testford.",
            "Film 004512345, page 12, entry 90.",
            "Married 4 June 1881 at Exampleton. They had 11 children.",
        ):
            self.assertEqual(take_out(note, TODAY), (note, []))

    def test_the_quick_check_never_misses_what_the_full_scan_finds(self: Self) -> None:
        texts = [*self.TOLD, "IBAN GB82WEST12345698765432", "card 4111 1111 1111 1111", "insta: ann_example", "PO Box 12, Testford"]
        for text in texts:
            full = {issue.code for issue in text_issues({"notes": text}, today=TODAY.year)} - {"PRIVACY_LIVING_PERSON"}
            self.assertTrue(full, text)
            self.assertEqual(private_kinds(text, TODAY), full, text)

    def test_the_summary_says_that_details_were_left_out(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            answers = Path(temporary_directory) / "answers.csv"
            answers.write_text('name,notes\nAnn Example,"mobile 07700 900123"\n', encoding="utf-8")
            project = Path(temporary_directory) / "ours"
            result = run_import(answers, project, "--from-memory")

            self.assertIn("1 row held contact details or identity numbers, which stay only in your own file.", result.stdout)
            self.assertNotIn("900123", (project / "data" / "tree.json").read_text(encoding="utf-8"))
            self.assertIn(
                "row 2: phone number, in the notes (Ann Example)",
                (project / IMPORTED / "not-brought-over.txt").read_text(encoding="utf-8"),
            )

    def test_lines_without_substance_do_not_read_as_a_loss(self: Self) -> None:
        for lines, told in {
            (): "Not brought over: nothing. Everything in the file is in the project.",
            ("1 SEX F",): "Nothing of substance was left out: 1 line only gives a sex, is empty, or is housekeeping by your old program.",
            ("1 SEX F", "1 RIN 7"): "Nothing of substance was left out: 2 lines only give a sex, are empty, or are housekeeping"
                                    " by your old program.",
            ("1 SEX F", "1 _COLOUR green"): "Not brought over: 1 line. The list, with line numbers, is in r/not-brought-over.txt."
                                            " Another 1 line only gives a sex, is empty, or is housekeeping by your old program.",
        }.items():
            family = gedcom_family(gedcom(person(1, "Ann /Example/", *lines)).encode())
            with self.subTest(lines):
                self.assertIn(told, summary_lines(family, 0, TODAY, report="r", told=False))


class TitleTests(unittest.TestCase):
    def test_a_tree_is_named_after_the_family_of_its_first_person(self: Self) -> None:
        for name, title in {
            "Rose /Kestrel/": "The Kestrel family", "Tom /van der Heron/ Jr": "The van der Heron family",
            "/Kestrel/ Rose": "The Kestrel family", "Zoë /O'Finch-Łark/": "The O'Finch-Łark family", "Sukarno": None,
            "Rose /Unknown/": None, "Rose /?/": None, "Rose /____/": None, "Rose /Kestrel (Finch)/": None,
        }.items():
            family = gedcom_family(gedcom(person(1, name)).encode())
            with self.subTest(name):
                self.assertEqual(family_title(family["people"][0]), title)
        for row, title in {
            "name\nRose Kestrel": "The Kestrel family", "name\n\"Kestrel, Rose\"": "The Kestrel family",
            "name\nTom Kestrel Jr.": "The Kestrel family", "name\nLudwig van der Heron": "The van der Heron family",
            "name\nRose": None, "name\nRose ?": None, "first name,last name\nRose,Finch Kestrel": "The Finch Kestrel family",
            "name\nI don't know": None,
        }.items():
            with self.subTest(row):
                self.assertEqual(family_title(table_family(f"{row.replace(chr(10), ',notes' + chr(10), 1)},x\n".encode())["people"][0]), title)

    def test_the_folder_names_the_tree_only_when_no_family_name_is_known(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            folder = Path(temporary_directory)
            (folder / "one.csv").write_text("name\nRose\n", encoding="utf-8")
            for source, project, title in (
                (FIXTURES / "kestrel-551.ged", "k", "The Kestrel family"), (folder / "one.csv", "our-people", "Our people"),
            ):
                result = run_import(source, folder / project)
                tree = json.loads((folder / project / "data" / "tree.json").read_text(encoding="utf-8"))
                self.assertEqual(tree["project"]["name"], title)
                self.assertIn(f"Its title is: {title}\n", result.stdout)


class CommandTests(unittest.TestCase):
    def test_a_tree_file_becomes_a_project_with_the_original_kept(self: Self) -> None:
        source = FIXTURES / "kestrel-551.ged"
        before = source.read_bytes()
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "my-family"
            result = run_import(source, project, "--start", "Zoë Marrow", "--name", "The Marrows")

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            tree = json.loads((project / "data" / "tree.json").read_text(encoding="utf-8"))
            self.assertEqual(validate_tree(tree), [])
            self.assertEqual(tree["project"]["start_person"], "p2")
            self.assertEqual(tree["project"]["name"], "The Marrows")
            self.assertEqual((project / IMPORTED / source.name).read_bytes(), before)
            self.assertEqual(source.read_bytes(), before)
            self.assertTrue((project / "serve.py").is_file())
            self.assertIn("line 130: HUSB @I99@", (project / IMPORTED / "not-brought-over.txt").read_text(encoding="utf-8"))
            for phrase in (
                "People: 8. Families: 5.",
                "Treated as living: all 8.",
                "3 died, according to the file.",
                "Impossible facts: none found.",
                "Its title is: The Marrows",
                "Not brought over: 10 lines.",
                "Another 9 lines only give a sex, are empty, or are housekeeping by your old program.",
                "  3. ",
                "python3 serve.py",
            ):
                self.assertIn(phrase, result.stdout)
            self.assertEqual([path.name for path in project.parent.iterdir()], ["my-family"])

    def test_a_conversation_is_cited_as_memory(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            answers = Path(temporary_directory) / "answers.csv"
            answers.write_text(
                "id,name,born,died,father,mother,how known\n"
                "p1,Ann Example,1990,no,p2,I don't know,She told me\n"
                "p2,Bob Example,I don't know,I don't know,,,Ann told me\n",
                encoding="utf-8",
            )
            result = run_import(answers, Path(temporary_directory) / "ours", "--from-memory")

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            tree = json.loads((Path(temporary_directory) / "ours" / "data" / "tree.json").read_text(encoding="utf-8"))
            self.assertEqual(tree["sources"][0]["layer"], "other")
            self.assertIn("Memory, not a record.", tree["sources"][0]["citation"])
            self.assertIn("How this is known: She told me.", tree["people"][0]["notes"])
            self.assertIn("1. Who was the mother of Ann Example?", result.stdout)
            self.assertIn("When was Bob Example born?", result.stdout)

    def test_the_zip_a_service_sends_can_be_used_as_it_is(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            packed = Path(temporary_directory) / "download.zip"
            with zipfile.ZipFile(packed, "w") as archive:
                archive.write(FIXTURES / "kestrel-551.ged", "my tree.ged")
            project = Path(temporary_directory) / "ours"
            result = run_import(packed, project)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((project / IMPORTED / "download.zip").read_bytes(), packed.read_bytes())
            self.assertEqual(
                (project / IMPORTED / "my tree.ged").read_bytes(), (FIXTURES / "kestrel-551.ged").read_bytes()
            )

    def test_refusals_say_why_and_leave_nothing_behind(self: Self) -> None:
        excel = io.BytesIO()
        with zipfile.ZipFile(excel, "w") as archive:
            archive.writestr("xl/workbook.xml", "<workbook/>")
        cases = {
            "empty.ged": (b"", "The file is empty."),
            "letter.pdf": (b"%PDF-1.7", "This is a PDF"),
            "family.xlsx": (excel.getvalue(), "save or export it as CSV"),
            "broken.zip": (b"PK\x03\x04 nonsense", "not a zip file"),
            "nobody.ged": (gedcom("0 @N1@ NOTE hello").encode(), "The file holds no people."),
            "letter.txt": (b"Dear Ann,\nI hope you are well.\n", "No heading called 'name' was found."),
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            folder = Path(temporary_directory)
            for name, (data, message) in cases.items():
                with self.subTest(name):
                    (folder / name).write_bytes(data)
                    result = run_import(folder / name, folder / "ours")
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("Nothing was created.", result.stderr)
                    self.assertIn(message, result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
            missing = run_import(folder / "none.ged", folder / "ours")
            self.assertIn("There is no file at", missing.stderr)
            stranger = run_import(FIXTURES / "kestrel-551.ged", folder / "ours", "--start", "Rose Kestral")
            self.assertIn("Did you mean Rose Kestrel?", stranger.stderr)
            namesake = run_import(FIXTURES / "family.csv", folder / "ours", "--start", "John Smith")
            self.assertIn("More than one person is called John Smith", namesake.stderr)
            self.assertEqual(sorted(path.name for path in folder.iterdir()), sorted(cases))

    def test_an_existing_folder_is_never_touched(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "ours"
            project.mkdir()
            (project / "keep.txt").write_text("preserve me", encoding="utf-8")
            result = run_import(FIXTURES / "kestrel-551.ged", project)

            self.assertEqual(result.returncode, 1)
            self.assertIn("already exists", result.stderr)
            self.assertEqual([path.name for path in project.iterdir()], ["keep.txt"])

    def test_without_any_file_it_explains_both_uses(self: Self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "import_family.py")], capture_output=True, text=True, check=False
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("From a tree file:", result.stdout)
        self.assertIn("/genealogy:init", result.stdout)


class LaterPublicationTests(unittest.TestCase):
    def test_the_words_and_ids_an_import_adds_do_not_look_like_private_details(self: Self) -> None:
        table = "name,father,partner,notes\n" + "".join(f"Ann Example,,,Note {'x' * 5}\n" for _ in range(1200))
        tree = build(table_family(table.encode()), start=1100)
        found = {(issue.code, issue.path) for issue in scan_tree(tree, today=TODAY.year)}

        self.assertEqual({code for code, _ in found}, {"PERSON_NOT_PUBLISHABLE"})

    def test_the_file_name_and_its_program_never_block_a_page(self: Self) -> None:
        for maker in ("Ancestry.com Family Trees", "MyHeritage Family Tree Builder", "Gramps", "RootsMagic", "FTM"):
            for version in ("(2026.10)", "8.0.0.8646", "v24_2", "6.0.1"):
                text = gedcom(person(1, "Ann /Example/")).replace("1 GEDC", f"1 SOUR X\n2 NAME {maker}\n2 VERS {version}\n1 GEDC", 1)
                tree = build(withhold_private(gedcom_family(text.encode()), TODAY))
                with self.subTest(maker=maker, version=version):
                    found = {issue.code for issue in scan_tree(tree, today=TODAY.year)}
                    self.assertEqual(found, {"PERSON_NOT_PUBLISHABLE"})
        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory) / "rose_kestrel1988.ged"
            source.write_bytes((FIXTURES / "kestrel-551.ged").read_bytes())
            project = Path(temporary_directory) / "ours"
            self.assertEqual(run_import(source, project).returncode, 0)
            self.assertNotIn("kestrel1988", (project / "data" / "tree.json").read_text(encoding="utf-8"))
            summary = (project / IMPORTED / "import-summary.txt").read_text(encoding="utf-8")
            self.assertIn("Brought in from rose_kestrel1988.ged on ", summary)

    def test_an_imported_project_is_refused_for_publication(self: Self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "ours"
            self.assertEqual(run_import(FIXTURES / "kestrel-551.ged", project).returncode, 0)
            result = subprocess.run(
                [
                    sys.executable, str(SCRIPTS / "bundle.py"), str(project),
                    "--output", str(project / "publish" / "index.html"),
                ],
                capture_output=True, text=True, check=False,
            )

            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout.count("PERSON_NOT_PUBLISHABLE"), 8)
            self.assertFalse((project / "publish" / "index.html").exists())


class StartPersonTests(unittest.TestCase):
    def test_the_start_person_must_be_someone_in_the_tree(self: Self) -> None:
        tree = build(table_family(b"name\nAnn Example\n"))
        self.assertEqual(validate_tree(tree), [])

        for value, code in (("person-9", "START_PERSON_NOT_FOUND"), ("not an id", "ID_INVALID"), (7, "FIELD_TYPE_INVALID")):
            with self.subTest(value=value):
                tree["project"]["start_person"] = value
                self.assertEqual([(issue.code, issue.path) for issue in validate_tree(tree)], [(code, "/project/start_person")])

        del tree["project"]["start_person"]
        self.assertEqual(validate_tree(tree), [])

    def test_the_schema_lists_the_start_person_as_optional(self: Self) -> None:
        path = ROOT / "plugins" / "genealogy" / "assets" / "repo-template" / "data" / "tree.schema.json"
        project = json.loads(path.read_text(encoding="utf-8"))["properties"]["project"]

        self.assertEqual(project["properties"]["start_person"]["$ref"], "#/$defs/id")
        self.assertNotIn("start_person", project["required"])

    def test_the_spreadsheet_example_in_the_guide_works(self: Self) -> None:
        guide = ROOT / "plugins" / "genealogy" / "skills" / "genealogy" / "references" / "starting-a-project.md"
        examples = re.findall(r"```csv\n(.*?)```", guide.read_text(encoding="utf-8"), re.DOTALL)
        family = table_family(examples[0].encode())
        headings = examples[1].strip()
        interview = table_family(f"{headings}\n{','.join('x' for _ in headings.split(','))}\n".encode())

        self.assertEqual(names(family), ["Rose Kestrel", "Tom Kestrel", "Zoe Marrow", "Hester Marrow"])
        self.assertEqual(len(family["parents"]), 3)
        self.assertFalse(any("not one this importer knows" in check for check in interview["checks"]))


class LargeFileTests(unittest.TestCase):
    def test_five_thousand_people_are_read_in_seconds(self: Self) -> None:
        count = 5000
        lines: list[str] = []
        for number in range(1, count + 1):
            generation = number.bit_length()
            lines.append(person(
                number, f"Given{number} /Family{number % 97}/", "1 SEX M", "1 BIRT", f"2 DATE {2000 - generation * 28}",
                "2 PLAC Exampleton", f"1 NOTE Invented person {number}.", f"1 FAMC @F{number}@",
            ))
        for child in range(1, count // 2):
            lines.append(f"0 @F{child}@ FAM\n1 HUSB @I{child * 2}@\n1 WIFE @I{child * 2 + 1}@\n1 CHIL @I{child}@\n1 MARR Y")
        data = gedcom("\n".join(lines)).encode()
        began = time.process_time()
        family = gedcom_family(data)
        tree = build(family)
        questions, impossible = next_questions(family, 0), impossible_facts(family)
        spent = time.process_time() - began

        self.assertEqual(len(tree["people"]), count)
        self.assertEqual(len(family["parents"]), (count // 2 - 1) * 2)
        self.assertEqual(len(family["couples"]), count // 2 - 1)
        self.assertEqual(impossible, [])
        self.assertTrue(questions)
        self.assertEqual(sum(living_counts(family, TODAY).values()), count)
        self.assertEqual(validate_tree(tree), [])
        # Processor seconds, so that other work on the machine does not fail the test.
        self.assertLess(spent, 10)

    def test_a_line_of_descent_longer_than_the_recursion_limit_is_read(self: Self) -> None:
        count = 3000
        lines = [person(number, f"Person{number} /Example/") for number in range(1, count + 1)]
        lines += [f"0 @F{n}@ FAM\n1 HUSB @I{n}@\n1 CHIL @I{n + 1}@" for n in range(1, count)]
        family = gedcom_family(gedcom("\n".join(lines)).encode())

        self.assertEqual(impossible_facts(family), [])
        self.assertEqual(len(family["parents"]), count - 1)


class RecordTests(unittest.TestCase):
    def test_a_continued_line_belongs_to_its_own_note(self: Self) -> None:
        roots, repairs = read_records("0 HEAD\n1 NOTE one\n2 CONT two\n2 CONC , three\n1 LANG en\n", seven=False)

        self.assertEqual(repairs, [])
        self.assertEqual([kid["value"] for kid in roots[0]["kids"]], ["one\ntwo , three".replace(" ,", ","), "en"])


if __name__ == "__main__":
    unittest.main()
