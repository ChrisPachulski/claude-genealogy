import datetime
import io
import random
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "plugins" / "genealogy" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from gedcom import Document, day_number, decode_ansel, load, loads, parse_date, year_of


FAMILY = """0 HEAD
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @I1@ INDI
1 NAME John /Smith/
2 GIVN John
2 SURN Smith
1 NAME Jack /Smith/
1 SEX M
1 BIRT
2 DATE ABT 1820
2 PLAC Leeds,  Yorkshire
2 SOUR @S1@
3 PAGE 4
1 FAMS @F1@
1 _VENDOR kept
0 @I2@ INDI
1 NAME Mary /Jones/
1 SEX F
1 FAMS @F1@
1 NOTE after the link
0 @I3@ INDI
1 NAME Ann /Smith/
1 SEX F
1 BIRT
2 DATE 3 MAR 1850
2 FAMC @F1@
1 CHR
2 DATE 10 MAR 1850
1 DEAT Y
1 BURI
2 PLAC Leeds
1 FAMC @F1@
2 PEDI birth
1 SOUR @S1@
0 @I4@ INDI
1 NAME Tom /Smith/
1 FAMC @F1@
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 CHIL @I3@
2 _FREL Natural
2 _MREL Step
1 CHIL @I4@
1 MARR
2 DATE 1 JAN 1849
2 SOUR @S1@
0 @S1@ SOUR
1 TITL Parish register
0 TRLR
"""


def family(newline: str = "\n") -> bytes:
    return FAMILY.replace("\n", newline).encode("utf-8")


def links(document: Document) -> set[tuple[str, str]]:
    return {
        (child.id, parent)
        for child in document.people.values()
        for home in child.child_of
        for parent in document.families[home].parents
    }


def model(document: Document) -> tuple[dict, dict]:
    people = {
        one.id: (
            one.name,
            one.sex,
            one.child_of,
            sorted(one.spouse_of),
            one.citations,
            one.pedigree,
        )
        for one in document.people.values()
    }
    families = {
        one.id: (one.husband, one.wife, one.others, one.children, one.citations, one.relations)
        for one in document.families.values()
    }
    return people, families


def span(raw: str) -> tuple[str | None, str | None, str]:
    """A date as ISO text, for dates after year 1."""
    date = parse_date(raw)
    first, last = (
        None if day is None else datetime.date.fromordinal(day).isoformat()
        for day in (date.lo, date.hi)
    )
    return first, last, date.kind


class ReadTests(unittest.TestCase):
    def test_people_and_families_are_read(self) -> None:
        document = loads(family())

        self.assertEqual(document.version, "5.5.1")
        self.assertEqual(document.encoding, "UTF-8")
        self.assertEqual(document.warnings, [])
        john, ann = document.people["I1"], document.people["I3"]
        self.assertEqual((john.name, john.given, john.surname), ("John Smith", "John", "Smith"))
        self.assertEqual(john.names, ["John Smith", "Jack Smith"])
        self.assertEqual((john.sex, john.citations, john.spouse_of), ("M", 1, ["F1"]))
        self.assertEqual(john.birth.place, "Leeds, Yorkshire")
        self.assertEqual((john.birth.date.kind, john.birth.date.year), ("about", 1820))
        self.assertEqual(john.birth.citations, 1)
        self.assertEqual(ann.child_of, ["F1"])
        self.assertEqual(ann.pedigree, {"F1": "birth"})
        self.assertEqual(ann.baptism.tag, "CHR")
        self.assertIsNone(ann.death.date)
        self.assertEqual(ann.burial.place, "Leeds")
        self.assertEqual([event.tag for event in ann.events], ["BIRT", "CHR", "DEAT", "BURI"])
        home = document.families["F1"]
        self.assertEqual((home.husband, home.wife, home.parents), ("I1", "I2", ("I1", "I2")))
        self.assertEqual(home.children, ["I3", "I4"])
        self.assertEqual(home.marriage.date.year, 1849)
        self.assertEqual(home.citations, 1)
        self.assertEqual(home.relations, {"I3": ("Natural", "Step")})

    def test_load_reads_a_path_and_a_missing_path_raises(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tree.ged"
            path.write_bytes(family())
            self.assertEqual(load(path).to_bytes(), family())
            self.assertEqual(len(load(str(path)).people), 4)
            with self.assertRaises(OSError):
                load(path.with_name("absent.ged"))

    def test_same_sex_and_swapped_parents(self) -> None:
        for roles in (("HUSB", "HUSB"), ("WIFE", "WIFE"), ("WIFE", "HUSB")):
            data = family().replace(
                b"1 HUSB @I1@\n1 WIFE @I2@",
                b"1 %s @I1@\n1 %s @I2@" % tuple(role.encode() for role in roles),
            )
            with self.subTest(roles=roles):
                home = loads(data).families["F1"]
                self.assertEqual(set(home.parents), {"I1", "I2"})
                self.assertIsNotNone(home.husband)
                self.assertIsNotNone(home.wife)

    def test_a_link_written_on_one_side_counts_on_both(self) -> None:
        document = loads(
            family().replace(b"1 CHIL @I4@\n", b"").replace(b"1 FAMS @F1@\n1 NOTE", b"1 NOTE")
        )

        self.assertIn("I4", document.families["F1"].children)
        self.assertEqual(document.people["I2"].spouse_of, ["F1"])
        self.assertEqual(len(document.warnings), 2)

    def test_void_pointer_is_nobody_and_is_no_fault(self) -> None:
        document = loads(
            family()
            .replace(b"1 WIFE @I2@", b"1 WIFE @VOID@")
            .replace(b"1 FAMS @F1@\n1 NOTE", b"1 NOTE")
        )

        self.assertEqual(document.families["F1"].parents, ("I1",))
        self.assertEqual(document.warnings, [])

    def test_long_text_is_joined_and_at_signs_undoubled(self) -> None:
        document = loads(b"0 HEAD\n0 @N1@ NOTE one\n1 CONC  two\n1 CONT a@@b\n0 TRLR\n")

        self.assertEqual(document.record("@N1@").tree().text, "one two\na@b")


class RoundTripTests(unittest.TestCase):
    def assert_same(self, data: bytes) -> Document:
        document = loads(data)
        self.assertEqual(document.to_bytes(), data)
        self.assertEqual(
            b"".join(line for record in document.records for line in record.lines),
            data[len(data) - sum(len(record.raw) for record in document.records) :],
        )
        return document

    def test_line_ends_blank_lines_indents_and_long_lines_survive(self) -> None:
        for newline in ("\n", "\r\n", "\r", "\n\r", "\n\n", "\n   "):
            with self.subTest(newline=newline):
                self.assertEqual(len(self.assert_same(family(newline)).people), 4)
        self.assert_same(family().rstrip(b"\n"))
        self.assert_same(family() + b"\n\n\x1a\0\0")
        self.assert_same(family().replace(b"Leeds", b"Leeds" * 9000))

    def test_character_sets(self) -> None:
        text = FAMILY.replace("Jones", "Bj\u00f8rn\u00e9")
        for label, codec, mark, encoding in (
            ("UTF-8", "utf-8", b"\xef\xbb\xbf", "UTF-8"),
            ("UTF-8", "utf-8", b"", "UTF-8"),
            ("UNICODE", "utf-16-le", b"\xff\xfe", "UTF-16LE"),
            ("UNICODE", "utf-16-be", b"\xfe\xff", "UTF-16BE"),
            ("UNICODE", "utf-16-le", b"", "UTF-16LE"),
            ("UNICODE", "utf-16-be", b"", "UTF-16BE"),
            ("ANSI", "cp1252", b"", "CP1252"),
            ("ASCII", "cp1252", b"", "CP1252"),
            ("MACINTOSH", "mac_roman", b"", "MACROMAN"),
            ("IBM DOS", "cp850", b"", "CP850"),
            ("ISO-8859-1", "latin-1", b"", "ISO-8859-1"),
        ):
            with self.subTest(label=label, codec=codec, mark=mark):
                data = mark + text.replace("CHAR UTF-8", f"CHAR {label}").encode(codec)
                document = self.assert_same(data)
                self.assertEqual(document.encoding, encoding)
                self.assertEqual(document.people["I2"].surname, "Bj\u00f8rn\u00e9")

    def test_wide_characters_in_utf16_do_not_shift_records(self) -> None:
        text = FAMILY.replace("John", "J\U0001f600hn")
        document = self.assert_same(b"\xff\xfe" + text.encode("utf-16-le"))

        self.assertEqual(document.people["I1"].given, "J\U0001f600hn")
        self.assertEqual(len(document.families), 1)

    def test_ansel_marks_move_behind_their_letter(self) -> None:
        self.assertEqual(
            decode_ansel(b"M\xe8uller \xe2E\xf0c \xb2\xa2 \xcf"),
            "M\u00fcller \u00c9\u00e7 \u00f8\u00d8 \u00df",
        )
        self.assertEqual(decode_ansel(b"\xe3\xe2a"), "\u1ea5")
        self.assertEqual(decode_ansel(b"end\xe2\nnext"), "end\u0301\nnext")
        data = family().replace(b"CHAR UTF-8", b"CHAR ANSEL").replace(b"Jones", b"M\xe8uller")
        document = self.assert_same(data)
        self.assertEqual(
            (document.encoding, document.people["I2"].surname), ("ANSEL", "M\u00fcller")
        )

    def test_a_wrong_character_set_label_is_noticed(self) -> None:
        utf8 = family().replace(b"CHAR UTF-8", b"CHAR ANSEL").replace(b"Jones", "Müller".encode())
        document = self.assert_same(utf8)
        self.assertEqual((document.encoding, document.people["I2"].surname), ("UTF-8", "Müller"))
        self.assertIn("ANSEL", document.warnings[0])

        mixed = family().replace(b"Jones", b"M\xfcller").replace(b"Ann", "Zoë".encode())
        document = self.assert_same(mixed)
        self.assertEqual(document.people["I2"].surname, "Müller")
        self.assertEqual(document.people["I3"].given, "Zoë")
        self.assertEqual(len(document.warnings), 1)

    def test_ansi_follows_the_language_of_the_header(self) -> None:
        data = family().replace(b"1 CHAR UTF-8", b"1 CHAR ANSI\n1 LANG Polish")
        document = self.assert_same(data.replace(b"Jones", "Wałęsa".encode("cp1250")))

        self.assertEqual(document.encoding, "CP1250")
        self.assertEqual(document.people["I2"].surname, "Wałęsa")

    def test_archive_comes_back_whole_and_keeps_its_media_after_a_cut(self) -> None:
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("gedcom.ged", family())
            archive.writestr("media/photo.jpg", b"\xff\xd8picture")
        document = loads(packed.getvalue())

        self.assertEqual(len(document.people), 4)
        self.assertEqual(document.to_bytes(), packed.getvalue())
        document.cut_parent("I3", "I2")
        with zipfile.ZipFile(io.BytesIO(document.to_bytes())) as archive:
            self.assertEqual(archive.read("media/photo.jpg"), b"\xff\xd8picture")
            self.assertNotIn(("I3", "I2"), links(loads(archive.read("gedcom.ged"))))


class CutParentTests(unittest.TestCase):
    def test_only_the_lines_of_the_link_change(self) -> None:
        document = loads(family())

        self.assertEqual(document.cut_parent("@I3@", "I2"), "F2")

        expected = (
            FAMILY.replace("1 CHIL @I3@\n2 _FREL Natural\n2 _MREL Step\n", "")
            .replace("2 FAMC @F1@", "2 FAMC @F2@")
            .replace("1 FAMC @F1@\n2 PEDI", "1 FAMC @F2@\n2 PEDI")
            .replace("1 FAMS @F1@\n1 _VENDOR", "1 FAMS @F1@\n1 FAMS @F2@\n1 _VENDOR")
            .replace(
                "0 @F1@ FAM\n",
                "0 @F2@ FAM\n1 HUSB @I1@\n1 CHIL @I3@\n2 _FREL Natural\n0 @F1@ FAM\n",
            )
        )
        self.assertEqual(document.to_bytes().decode(), expected)
        again = loads(document.to_bytes())
        self.assertEqual(model(again), model(document))
        self.assertEqual(again.warnings, [])
        self.assertEqual(again.families["F1"].marriage.date.year, 1849)

    def test_every_link_can_be_cut_in_any_format(self) -> None:
        for newline in ("\n", "\r\n", "\r"):
            for codec, mark in (
                ("utf-8", b""),
                ("utf-16-le", b"\xff\xfe"),
                ("utf-16-be", b"\xfe\xff"),
            ):
                data = mark + FAMILY.replace("\n", newline).encode(codec)
                before = loads(data)
                for child, parent in sorted(links(before)):
                    with self.subTest(newline=newline, codec=codec, child=child, parent=parent):
                        document = loads(data)
                        document.cut_parent(child, parent)
                        again = loads(document.to_bytes())
                        self.assertEqual(links(again), links(before) - {(child, parent)})
                        self.assertEqual(model(again), model(document))
                        self.assertEqual(again.warnings, [])
                        for old in before.records:
                            if old.xref not in {child, "F1", "I1", "I2"} - {parent} and old.xref:
                                self.assertEqual(again.record(old.xref).raw, old.raw)

    def test_a_lone_parent_leaves_no_family_behind(self) -> None:
        document = loads(
            family().replace(b"1 WIFE @I2@\n", b"").replace(b"1 FAMS @F1@\n1 NOTE", b"1 NOTE")
        )

        self.assertIsNone(document.cut_parent("I4", "I1"))

        self.assertEqual(document.people["I4"].child_of, [])
        self.assertNotIn(b"CHIL @I4@", document.to_bytes())
        self.assertEqual(len(document.families), 1)

    def test_cutting_both_parents_takes_the_new_family_back(self) -> None:
        document = loads(family())
        parents = {id: document.record(id).raw for id in ("I1", "I2")}

        document.cut_parent("I4", "I1")
        document.cut_parent("I4", "I2")

        self.assertEqual(list(document.families), ["F1"])
        self.assertEqual({id: document.record(id).raw for id in parents}, parents)
        self.assertEqual(document.record("I4").raw, b"0 @I4@ INDI\n1 NAME Tom /Smith/\n")

    def test_children_cut_from_the_same_parent_stay_together(self) -> None:
        document = loads(family())

        first, second = document.cut_parent("I3", "I1"), document.cut_parent("I4", "I1")

        self.assertEqual(first, second)
        again = loads(document.to_bytes())
        self.assertEqual(again.families[first].children, ["I3", "I4"])
        self.assertEqual(again.families[first].parents, ("I2",))
        self.assertEqual(again.families["F1"].children, [])
        self.assertEqual(again.families["F1"].parents, ("I1", "I2"))

    def test_a_new_id_never_answers_a_link_that_led_nowhere(self) -> None:
        document = loads(family().replace(b"1 _VENDOR kept", b"1 FAMS @F2@"))

        self.assertEqual(document.cut_parent("I3", "I1"), "F3")

        self.assertEqual(links(loads(document.to_bytes())), links(document))

    def test_a_file_without_a_last_line_end_stays_that_way(self) -> None:
        order = FAMILY.split("0 @I2@ INDI")
        mary, rest = order[1].split("0 @I3@ INDI")
        text = order[0] + "0 @I3@ INDI" + rest.replace("0 TRLR\n", "") + "0 @I2@ INDI" + mary
        document = loads(text.replace("1 NOTE after the link\n", "").rstrip("\n").encode())

        document.cut_parent("I3", "I1")

        self.assertTrue(document.to_bytes().endswith(b"1 FAMS @F1@\n1 FAMS @F2@"))
        self.assertEqual(links(loads(document.to_bytes())), links(document))

    def test_an_unknown_link_is_refused_and_changes_nothing(self) -> None:
        document = loads(family())
        for child, parent in (("I1", "I2"), ("I3", "I9"), ("I9", "I1")):
            with self.assertRaises(ValueError):
                document.cut_parent(child, parent)
        self.assertEqual(document.to_bytes(), family())


class CarefulCutTests(unittest.TestCase):
    PEOPLE = "".join(f"0 @{one}@ INDI\n1 NAME {one} /Fenn/\n" for one in "ABDEMS")
    HEAD = "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"

    def read(self, body: str) -> Document:
        return loads(f"{self.HEAD}{self.PEOPLE}{body}0 TRLR\n".encode())

    def test_mother_by_birth_is_not_replaced_by_the_same_mother_by_adoption(self) -> None:
        document = self.read(
            "0 @C@ INDI\n1 NAME C /Fenn/\n1 FAMC @F1@\n2 PEDI birth\n1 FAMC @F2@\n2 PEDI adopted\n"
            "0 @F1@ FAM\n1 HUSB @A@\n1 WIFE @M@\n1 CHIL @C@\n0 @F2@ FAM\n1 HUSB @S@\n1 WIFE @M@\n1 CHIL @C@\n"
        )
        made = document.cut_parent("C", "A")
        again = loads(document.to_bytes())

        self.assertNotIn(made, ("F1", "F2"))
        self.assertEqual(again.families[made].parents, ("M",))
        self.assertEqual(again.people["C"].pedigree[made], "birth")
        self.assertEqual(again.people["C"].pedigree["F2"], "adopted")

    def test_shared_ids_stop_the_cut_and_change_nothing(self) -> None:
        for body in (
            "0 @C@ INDI\n1 FAMC @F1@\n0 @F1@ FAM\n1 HUSB @A@\n1 WIFE @B@\n1 CHIL @C@\n"
            "0 @F1@ FAM\n1 HUSB @D@\n1 WIFE @E@\n1 CHIL @C@\n",
            "0 @C@ INDI\n1 FAMC @F1@\n0 @C@ INDI\n1 FAMC @F1@\n0 @F1@ FAM\n1 HUSB @A@\n1 CHIL @C@\n",
        ):
            document = self.read(body)
            before = document.to_bytes()
            with self.assertRaisesRegex(ValueError, "share the ID"):
                document.cut_parent("C", "A")
            self.assertEqual(document.to_bytes(), before)

    def test_a_missing_parent_lost_with_the_cut_is_mentioned(self) -> None:
        document = self.read("0 @C@ INDI\n1 FAMC @F1@\n0 @F1@ FAM\n1 HUSB @GONE@\n1 WIFE @B@\n1 CHIL @C@\n")
        document.cut_parent("C", "B")

        self.assertIn("GONE", document.warnings[0])

    def test_archives_that_unpack_absurdly_large_are_not_read(self) -> None:
        held = io.BytesIO()
        with zipfile.ZipFile(held, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("gedcom.ged", b"0 HEAD\n" + b"1 NOTE x\n" * (8 << 20))
        document = loads(held.getvalue())

        self.assertFalse(document.people)
        self.assertIn("unpacks to far more", " ".join(document.warnings))


class DamagedFileTests(unittest.TestCase):
    def test_each_fault_is_a_warning(self) -> None:
        for name, data, words in (
            ("empty", b"", "does not look like"),
            ("not a tree", b"<html>\n<p>hello\n", "does not look like"),
            ("no header", family()[family().index(b"0 @I1@") :], "no HEAD"),
            ("no trailer", family().replace(b"0 TRLR\n", b""), "no TRLR"),
            ("no version", family().replace(b"2 VERS 5.5.1\n", b""), "which GEDCOM version"),
            ("level jump", family().replace(b"2 DATE ABT", b"5 DATE ABT"), "skip a level"),
            ("stray text", family().replace(b"1 _VENDOR kept", b"stray text"), "not GEDCOM lines"),
            ("dangling", family().replace(b"CHIL @I4@", b"CHIL @I44@"), "I44"),
            ("same ID twice", family().replace(b"@I2@ INDI", b"@I1@ INDI"), "more than one record"),
            ("no ID", family().replace(b"0 TRLR", b"0 INDI\n0 TRLR"), "no ID"),
            ("bad archive", b"PK\x03\x04junk", "archive"),
            (
                "own parent",
                family().replace(b"1 FAMS @F1@\n1 _V", b"1 FAMS @F1@\n1 FAMC @F1@\n1 _V"),
                "own ancestor",
            ),
        ):
            with self.subTest(name=name):
                document = loads(data)
                self.assertTrue(any(words in line for line in document.warnings), document.warnings)
                self.assertEqual(document.to_bytes(), data)

    def test_a_long_loop_is_found_once(self) -> None:
        count = 5000
        lines = ["0 HEAD", "1 GEDC", "2 VERS 5.5.1"]
        for one in range(count):
            lines += [f"0 @I{one}@ INDI", f"1 FAMC @F{one}@", f"1 FAMS @F{(one - 1) % count}@"]
            lines += [f"0 @F{one}@ FAM", f"1 HUSB @I{(one + 1) % count}@", f"1 CHIL @I{one}@"]
        document = loads("\n".join([*lines, "0 TRLR", ""]).encode())

        self.assertEqual(len(document.warnings), 1)
        self.assertIn("own ancestor", document.warnings[0])

    def test_many_faults_of_a_kind_are_counted_not_listed(self) -> None:
        lines = b"".join(b"1 FAMS @F%d@\n" % number for number in range(100, 200))
        document = loads(family().replace(b"1 _VENDOR kept\n", lines))

        self.assertLess(len(document.warnings), 10)
        self.assertTrue(any(line.startswith("95 more") for line in document.warnings))

    def test_random_damage_never_raises(self) -> None:
        rng = random.Random(20261222)
        seeds = [family(), family("\r\n"), b"\xff\xfe" + FAMILY.encode("utf-16-le")]
        seeds.append(
            family().replace(b"CHAR UTF-8", b"CHAR ANSEL").replace(b"Jones", b"M\xe8uller")
        )
        for _ in range(1500):
            data = bytearray(rng.choice(seeds))
            for _ in range(rng.choice((1, 3, 20))):
                place = rng.randrange(len(data))
                action = rng.randrange(4)
                if action == 0:
                    data[place] = rng.randrange(256)
                elif action == 1:
                    del data[place : place + rng.randrange(1, 30)]
                elif action == 2:
                    data[place:place] = data[place : place + 40]
                else:
                    data[place:place] = rng.choice((b"@", b"0 ", b"\r", b"\n", b"\0", b"@I1@"))
            document = loads(bytes(data))
            self.assertEqual(document.to_bytes(), bytes(data))
            for person in document.people.values():
                for event in person.events:
                    self.assertTrue(event.date is None or event.date.raw)
            known = links(document)
            if known:
                child, parent = min(known)
                try:
                    document.cut_parent(child, parent)
                except ValueError as error:  # damage gave two records one ID: nothing may change
                    self.assertIn("share the ID", str(error))
                    self.assertEqual(document.to_bytes(), bytes(data))
                    continue
                self.assertEqual(links(loads(document.to_bytes())), known - {(child, parent)})


class DateTests(unittest.TestCase):
    def test_each_form_of_the_grammar(self) -> None:
        for raw, expected in {
            "3 MAR 1850": ("1850-03-03", "1850-03-03", "exact"),
            "FEB 1852": ("1852-02-01", "1852-02-29", "exact"),
            "1850": ("1850-01-01", "1850-12-31", "exact"),
            "ABT 1850": ("1850-01-01", "1850-12-31", "about"),
            "CAL MAR 1850": ("1850-03-01", "1850-03-31", "calculated"),
            "EST 1850": ("1850-01-01", "1850-12-31", "estimated"),
            "BEF 1850": (None, "1850-12-31", "before"),
            "AFT 3 MAR 1850": ("1850-03-03", None, "after"),
            "BET 1850 AND MAR 1852": ("1850-01-01", "1852-03-31", "between"),
            "FROM 1850 TO 1852": ("1850-01-01", "1852-12-31", "period"),
            "FROM 1850": ("1850-01-01", None, "period"),
            "TO 1850": (None, "1850-12-31", "period"),
            "INT 1850 (about fifty)": ("1850-01-01", "1850-12-31", "interpreted"),
            "(about fifty)": (None, None, "phrase"),
            "": (None, None, "phrase"),
        }.items():
            with self.subTest(raw=raw):
                self.assertEqual(span(raw), expected)
                self.assertEqual(parse_date(raw).raw, raw)

    def test_calendars(self) -> None:
        for raw, day in {
            "@#DGREGORIAN@ 5 OCT 1950": "1950-10-05",
            "GREGORIAN 5 OCT 1950": "1950-10-05",
            "@#DJULIAN@ 4 OCT 1582": "1582-10-14",
            "JULIAN 25 OCT 1917": "1917-11-07",
            "@#DJULIAN@ 29 FEB 1700": "1700-03-11",
            "@#DFRENCH R@ 1 VEND 1": "1792-09-22",
            "FRENCH_R 9 THER 2": "1794-07-27",
            "@#DFRENCH R@ 18 BRUM 8": "1799-11-09",
            "@#DFRENCH R@ 6 COMP 11": "1803-09-23",
            "@#DHEBREW@ 1 TSH 5784": "2023-09-16",
            "HEBREW 5 IYR 5708": "1948-05-14",
            "@#DHEBREW@ 14 ADR 5784": "2024-02-23",
            "@#DHEBREW@ 14 ADS 5784": "2024-03-24",
            "@#DHEBREW@ 14 ADR 5783": "2023-03-07",
            "@#DHEBREW@ 14 ADS 5783": "2023-03-07",
        }.items():
            with self.subTest(raw=raw):
                self.assertEqual(span(raw), (day, day, "exact"))
        self.assertEqual(span("@#DFRENCH R@ 8"), ("1799-09-23", "1800-09-22", "exact"))
        self.assertEqual(span("@#DHEBREW@ 5784"), ("2023-09-16", "2024-10-02", "exact"))
        self.assertEqual(span("@#DROMAN@ 5 JAN 700"), (None, None, "phrase"))
        self.assertEqual(
            span("BET @#DJULIAN@ 1 JAN 1700 AND 1 JAN 1701"),
            ("1700-01-11", "1701-01-01", "between"),
        )

    def test_years_before_the_common_era(self) -> None:
        for raw in ("44 BCE", "44 B.C.", "@#DJULIAN@ 15 MAR 44 B.C.", "44 BC"):
            with self.subTest(raw=raw):
                self.assertEqual(parse_date(raw).year, -43)
        self.assertEqual(parse_date("HEBREW 1 TSH 1").lo, day_number(-3760, 9, 7))
        self.assertEqual(parse_date("31 DEC 1 BCE").lo + 1, parse_date("1 JAN 1").lo)

    def test_dual_years(self) -> None:
        self.assertEqual(span("11 FEB 1731/32"), ("1732-02-11", "1732-02-11", "exact"))
        self.assertEqual(span("11 FEB 1699/00"), ("1700-02-11", "1700-02-11", "exact"))
        self.assertEqual(span("11 FEB 1731/2"), ("1732-02-11", "1732-02-11", "exact"))
        self.assertEqual(span("FEB 1731/1732"), ("1732-02-01", "1732-02-29", "exact"))
        self.assertEqual(parse_date("15 MAR 45/44 B.C.").lo, day_number(-43, 3, 15))
        self.assertEqual(parse_date("1401/8 B.C.").year, -1400)
        self.assertEqual(span("11 FEB 1519/14"), ("1519-02-11", "1519-02-11", "exact"))
        self.assertEqual(span("11/88"), (None, None, "phrase"))
        self.assertEqual(span("1731/32"), ("1731-01-01", "1732-12-31", "between"))

    def test_dates_no_standard_allows(self) -> None:
        for raw, expected in {
            "1850-03-04": ("1850-03-04", "1850-03-04", "exact"),
            "12/25/1850": ("1850-12-25", "1850-12-25", "exact"),
            "03/04/1850": ("1850-03-04", "1850-04-03", "between"),
            "4.3.1850": ("1850-03-04", "1850-03-04", "exact"),
            "March 4th, 1850": ("1850-03-04", "1850-03-04", "exact"),
            "c. 1850": ("1850-01-01", "1850-12-31", "about"),
            "1850?": ("1850-01-01", "1850-12-31", "about"),
            "1850-1860": ("1850-01-01", "1860-12-31", "between"),
            "1850s": ("1850-01-01", "1859-12-31", "between"),
            "Q1 1850": ("1850-01-01", "1850-03-31", "exact"),
            "BET JAN AND MAR 1850": ("1850-01-01", "1850-03-31", "between"),
            "BET 1860 AND 1850": ("1850-01-01", "1860-12-31", "between"),
            "31 FEB 1850": ("1850-02-01", "1850-02-28", "exact"),
        }.items():
            with self.subTest(raw=raw):
                self.assertEqual(span(raw), expected)

    def test_junk_is_kept_raw_and_dateless(self) -> None:
        for raw in (
            "Unknown",
            "20 MAR",
            "?",
            "0",
            "31 FOO 1850",
            "@#D",
            "BET AND",
            "99999",
            "x" * 9999,
        ):
            with self.subTest(raw=raw[:20]):
                self.assertEqual(span(raw), (None, None, "phrase"))
                self.assertIsNone(parse_date(raw).year)
                self.assertEqual(parse_date(raw).raw, raw)

    def test_day_numbers_agree_with_the_standard_library(self) -> None:
        rng = random.Random(7)
        for _ in range(2000):
            day = datetime.date.fromordinal(rng.randint(1, datetime.date.max.toordinal()))
            self.assertEqual(day_number(day.year, day.month, day.day), day.toordinal())
            self.assertEqual(year_of(day.toordinal()), day.year)

    def test_a_phrase_below_an_empty_date_is_kept(self) -> None:
        document = loads(b"0 HEAD\n0 @I1@ INDI\n1 BIRT\n2 DATE\n3 PHRASE harvest time\n0 TRLR\n")

        self.assertEqual(document.people["I1"].birth.date.raw, "(harvest time)")
        self.assertEqual(document.people["I1"].birth.date.kind, "phrase")


if __name__ == "__main__":
    unittest.main()
