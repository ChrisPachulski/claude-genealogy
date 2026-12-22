#!/usr/bin/env python3
"""Read any GEDCOM file (5.5, 5.5.1, 7.0) and write it back without losing a byte.

``load(path)`` returns a ``Document``. ``Document.to_bytes()`` returns exactly the bytes that
were read until ``Document.cut_parent`` changes something, and then only the lines that hold
the cut link differ. A damaged file produces ``Document.warnings``, never an exception; only
a path that cannot be opened raises ``OSError``.

IDs are the text between the at signs (``I1`` for ``@I1@``). Every ID held by a ``Person`` or
``Family`` resolves in ``Document.people`` or ``Document.families``.

A GEDCOM names living people. This module opens no network connection and writes no file.
"""

from __future__ import annotations

import bisect
import codecs
import gc
import io
import re
import unicodedata
import zipfile
import zlib
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path


# --------------------------------------------------------------------------- dates
#
# Days are counted like datetime.date.toordinal(): 1 January of year 1 is day 1 in the
# proleptic Gregorian calendar. Unlike datetime, days before that are zero and negative.

EXACT = "exact"
ABOUT = "about"
CALCULATED = "calculated"
ESTIMATED = "estimated"
BEFORE = "before"
AFTER = "after"
BETWEEN = "between"
PERIOD = "period"
INTERPRETED = "interpreted"
PHRASE = "phrase"

_MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_JULIAN_OFFSET = 1721425  # Julian Day Number of day 0


def _gregorian_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _month_length(year: int, month: int, julian: bool) -> int:
    if month == 2 and (year % 4 == 0 if julian else _gregorian_leap(year)):
        return 29
    return _MONTH_DAYS[month - 1]


def _solar_day(year: int, month: int, day: int, julian: bool) -> int:
    """Day number of a Gregorian or Julian date; 1 BCE is year 0, 2 BCE is year -1."""
    shift = (14 - month) // 12
    y = year + 4800 - shift
    m = month + 12 * shift - 3
    number = day + (153 * m + 2) // 5 + 365 * y + y // 4
    if julian:
        return number - 32083 - _JULIAN_OFFSET
    return number - y // 100 + y // 400 - 32045 - _JULIAN_OFFSET


def day_number(year: int, month: int = 1, day: int = 1) -> int:
    """Return the day number of a Gregorian date (1 BCE is year 0)."""
    return _solar_day(year, month, day, False)


def year_of(day: int) -> int:
    """Return the Gregorian year that holds a day number (1 BCE is year 0)."""
    z = day + 305  # days since 1 March of year 0
    era = z // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    return yoe + era * 400 + (1 if doy >= 306 else 0)


def _hebrew_leap(year: int) -> bool:
    return (7 * year + 1) % 19 < 7


def _hebrew_new_year(year: int) -> int:
    months = (235 * year - 234) // 19
    parts = 12084 + 13753 * months
    days = 29 * months + parts // 25920
    if 3 * (days + 1) % 7 < 3:
        days += 1
    return days


@lru_cache(maxsize=4096)
def _hebrew_year(year: int) -> tuple[int, tuple[int, ...]]:
    """Return the first day of a Hebrew year and its month lengths, Tishrei first.

    There are always 13 lengths; Adar Sheni is 0 days long in a common year.
    """
    before, this, after, later = (_hebrew_new_year(year + step) for step in (-1, 0, 1, 2))

    def correction(previous: int, current: int, following: int) -> int:
        if following - current == 356:
            return 2
        return 1 if current - previous == 382 else 0

    start = this + correction(before, this, after)
    length = after + correction(this, after, later) - start
    leap = _hebrew_leap(year)
    heshvan = 30 if length % 10 == 5 else 29
    kislev = 29 if length % 10 == 3 else 30
    lengths = (30, heshvan, kislev, 29, 30, 30 if leap else 29, 29 if leap else 0)
    return start - 1373427, lengths + (30, 29, 30, 29, 30, 29)


def _french_leaps_before(year: int) -> int:
    """Leap years of the French Republican calendar before the given year.

    Years 3, 7 and 11 were leap while the calendar was in use. Later years follow the
    arithmetic rule proposed by Romme, which nobody needed before the Commune of 1871.
    """
    count = sum(1 for leap in (3, 7, 11, 15) if leap < year)
    last = year - 1
    if last >= 20:
        count += (last // 4 - 4) - (last // 100) + (last // 400)
    return count


def _french_day(year: int, month: int, day: int) -> int:
    return 654415 + 365 * (year - 1) + _french_leaps_before(year) + 30 * (month - 1) + day - 1


_SOLAR_MONTHS: dict[str, int] = {}
for _number, _names in enumerate(
    (
        # GEDCOM's own three letters, then names met in real files (English, French,
        # German, Dutch, Spanish, Italian, Portuguese, Scandinavian).
        "JAN JANUARY JANVIER JANUAR JANUARI ENERO ENE GENNAIO GEN JANEIRO JÄNNER JANV",
        "FEB FEBRUARY FÉVRIER FEVRIER FÉV FEV FÉVR FEVR FEBRUAR FEBRUARI FEBRERO FEBBRAIO FEVEREIRO",
        "MAR MARCH MARS MÄRZ MAERZ MRZ MAART MRT MARZO MARÇO MARTS MÄR",
        "APR APRIL AVRIL AVR ABRIL ABR APRILE",
        "MAY MAI MEI MAYO MAGGIO MAG MAIO MAJ",
        "JUN JUNE JUIN JUNI JUNIO GIUGNO GIU JUNHO",
        "JUL JULY JUILLET JUIL JULI JULIO LUGLIO LUG JULHO",
        "AUG AUGUST AOÛT AOUT AUGUSTUS AGOSTO AGO AUGUSTI",
        "SEP SEPT SEPTEMBER SEPTEMBRE SEPTIEMBRE SETTEMBRE SET SETEMBRO",
        "OCT OCTOBER OCTOBRE OKTOBER OKT OCTUBRE OTTOBRE OTT OUTUBRO OUT",
        "NOV NOVEMBER NOVEMBRE NOVIEMBRE NOVEMBRO",
        "DEC DECEMBER DÉCEMBRE DECEMBRE DÉC DEZEMBER DEZ DICIEMBRE DIC DICEMBRE DEZEMBRO DESEMBER DES",
    ),
    1,
):
    for _name in _names.split():
        _SOLAR_MONTHS[_name] = _number
_FRENCH_MONTHS = {
    name: number
    for number, name in enumerate(
        "VEND BRUM FRIM NIVO PLUV VENT GERM FLOR PRAI MESS THER FRUC COMP".split(), 1
    )
}
_HEBREW_MONTHS = {
    name: number
    for number, name in enumerate("TSH CSH KSL TVT SHV ADR ADS NSN IYR SVN TMZ AAV ELL".split(), 1)
}

_CALENDARS = {
    "GREGORIAN": "G",
    "JULIAN": "J",
    "FRENCH R": "F",
    "FRENCH_R": "F",
    "FRENCH": "F",
    "HEBREW": "H",
}
_ESCAPE = re.compile(r"@#D?([^@]*)@ ?")
_CALENDAR_WORD = re.compile(r"(GREGORIAN|JULIAN|FRENCH_R|HEBREW) ")
_BCE = re.compile(r"(?<=[0-9]) ?\(?(?:B\. ?C\.?(?: ?E\.?)?|BCE?)\)?$")
_CE = re.compile(r"(?<=[0-9]) (?:A\.?D\.?|C\.?E\.?)$")
_DUAL = re.compile(r"([0-9]{2,4})/([0-9]{1,4})$")
_ISO = re.compile(r"([0-9]{4})[-/.]([0-9]{1,2})(?:[-/.]([0-9]{1,2}))?$")
_NUMERIC = re.compile(r"([0-9]{1,2})([-/.])([0-9]{1,2})\2([0-9]{4})$")
_NUMERIC_MONTH = re.compile(r"([0-9]{1,2})[-/.]([0-9]{4})$")
_MONTH_FIRST = re.compile(
    r"([^\W\d_]+)\.? ([0-9]{1,2})(?:ST|ND|RD|TH)?,? ([0-9]{3,4}(?:/[0-9]{1,4})?)$"
)
_QUARTER = re.compile(r"(?:Q([1-4])|([1-4])Q)[ /]?([0-9]{4})$")
_DECADE = re.compile(r"([0-9]{3}0)'?S$")
_YEAR_RANGE = re.compile(r"([0-9]{4}) ?[-–—] ?([0-9]{4})$")
_ROMAN = re.compile(r"(?:AN )?([IVXL]+)$")
_DAY_SUFFIX = re.compile(r"\b([0-9]{1,2})(?:ST|ND|RD|TH|\.)(?= )")

Span = tuple[int, int]


def _roman(text: str) -> int:
    values = [{"I": 1, "V": 5, "X": 10, "L": 50}[letter] for letter in text]
    return sum(
        -value if index + 1 < len(values) and value < values[index + 1] else value
        for index, value in enumerate(values)
    )


def _solar_span(year: int, month: int | None, day: int | None, julian: bool) -> Span:
    if month is None:
        return _solar_day(year, 1, 1, julian), _solar_day(year, 12, 31, julian)
    length = _month_length(year, month, julian)
    if day is None or not 1 <= day <= length:
        # An impossible day such as 31 FEB still says which month was meant.
        return _solar_day(year, month, 1, julian), _solar_day(year, month, length, julian)
    number = _solar_day(year, month, day, julian)
    return number, number


def _dual_years(first: str, second: str) -> tuple[int, int]:
    year = int(first)
    if len(second) >= len(first):
        return year, int(second)
    size = 10 ** len(second)
    other = year - year % size + int(second)
    return year, other + size if other < year else other


def _solar(text: str, julian: bool) -> Span | None:
    bce = _BCE.search(text)
    if bce:
        text = text[: bce.start()]
    else:
        ce = _CE.search(text)
        if ce:
            text = text[: ce.start()]
    words = text.split(" ")
    if len(words) > 3:
        return None
    if words[-1].isdigit() and words[-1].isascii() and len(words[-1]) <= 4:
        first = last = int(words[-1])
    else:
        dual = _DUAL.match(words[-1])
        if not dual or (len(dual[1]) < 3 and len(words) == 1):
            return None  # 11/88 alone is more likely a month than the year 11.
        first, last = _dual_years(*dual.groups())
        if bce:
            # Years before 1 count down: the one after 45 B.C. is 44, written 45/44 B.C.
            size = 10 ** len(dual[2])
            last = first - 1 if int(dual[2]) == (first - 1) % size and first > 1 else first
        elif not 0 <= last - first <= 10:
            last = first  # 1519/14 is a slip, not a century of doubt.
    if not first and not bce:
        return None
    if bce:
        if not first:
            return None
        first, last = 1 - first, 1 - last
    month = day = None
    if len(words) > 1:
        month = _SOLAR_MONTHS.get(words[-2].rstrip(".,"))
        if month is None:
            return None
    if len(words) == 3:
        if not (words[0].isdigit() and words[0].isascii() and len(words[0]) <= 2):
            return None
        day = int(words[0])
    if last == first + 1 and month is not None:
        # 11 FEB 1700/01: the year still turned on 25 March, so by our count it was 1701.
        # From April on both styles agree and the first year is the one that is right.
        first = last = last if month <= 3 else first
    start = _solar_span(first, month, day, julian)
    return start if first == last else (start[0], _solar_span(last, month, day, julian)[1])


def _french(text: str) -> Span | None:
    words = text.split(" ")
    if "AN" in words[:-1]:
        words.remove("AN")
    if len(words) > 3:
        return None
    if words[-1].isdigit() and words[-1].isascii() and len(words[-1]) <= 4:
        year = int(words[-1])
    else:
        roman = _ROMAN.match(words[-1])
        if not roman:
            return None
        year = _roman(roman.group(1))
    if year < 1:
        return None
    if len(words) == 1:
        return _french_day(year, 1, 1), _french_day(year + 1, 1, 1) - 1
    month = _FRENCH_MONTHS.get(words[-2])
    if month is None:
        return None
    start = _french_day(year, month, 1)
    end = _french_day(year + 1, 1, 1) - 1 if month == 13 else start + 29
    return _day_within(words, start, end)


def _hebrew(text: str) -> Span | None:
    words = text.split(" ")
    if len(words) > 3 or not (words[-1].isdigit() and words[-1].isascii() and len(words[-1]) <= 4):
        return None
    year = int(words[-1])
    if year < 1:
        return None
    start, lengths = _hebrew_year(year)
    if len(words) == 1:
        return start, start + sum(lengths) - 1
    month = _HEBREW_MONTHS.get(words[-2])
    if month is None:
        return None
    if month == 7 and not lengths[6]:
        month = 6  # A common year has one Adar; some programs write it as ADS.
    start += sum(lengths[: month - 1])
    return _day_within(words, start, start + lengths[month - 1] - 1)


def _day_within(words: list[str], start: int, end: int) -> Span | None:
    if len(words) < 3:
        return start, end
    if not (words[0].isdigit() and words[0].isascii() and len(words[0]) <= 2):
        return None
    day = start + int(words[0]) - 1
    return (day, day) if start <= day <= end else (start, end)


def _loose(text: str, julian: bool) -> Span | None:
    """Spans for dates no GEDCOM version allows but real files hold."""
    match = _ISO.match(text)
    if match:
        year, month, day = (int(part) if part else None for part in match.groups())
        if year and month and 1 <= month <= 12:
            return _solar_span(year, month, day, julian)
        return None
    match = _NUMERIC.match(text)
    if match:
        first, second, year = int(match[1]), int(match[3]), int(match[4])
        if not year:
            return None
        # 12/25/1850 has one reading, 03/04/1850 has two and the span covers both.
        spans = [
            _solar_span(year, month, day, julian)
            for day, month in {(first, second), (second, first)}
            if 1 <= month <= 12 and 1 <= day <= 31
        ]
        if match[2] == "." and 1 <= second <= 12:
            spans = [_solar_span(year, second, first, julian)]
        return (min(s[0] for s in spans), max(s[1] for s in spans)) if spans else None
    match = _NUMERIC_MONTH.match(text)
    if match:
        month, year = int(match[1]), int(match[2])
        return _solar_span(year, month, None, julian) if year and 1 <= month <= 12 else None
    match = _MONTH_FIRST.match(text)
    if match:
        return _solar(f"{match[2]} {match[1]} {match[3]}", julian)
    match = _QUARTER.match(text)
    if match:
        quarter, year = int(match[1] or match[2]), int(match[3])
        if not year:
            return None
        return (
            _solar_span(year, 3 * quarter - 2, None, julian)[0],
            _solar_span(year, 3 * quarter, None, julian)[1],
        )
    return None


def _calendar_of(text: str, calendar: str) -> tuple[str, str]:
    """Split a leading calendar off a date: (calendar letter or '?', rest)."""
    escape = _ESCAPE.match(text)
    if escape:
        return _CALENDARS.get(escape.group(1).strip(), "?"), text[escape.end() :]
    word = _CALENDAR_WORD.match(text)
    if word:
        return _CALENDARS[word.group(1)], text[word.end() :]
    return calendar, text


def _single(text: str, calendar: str = "G") -> Span | None:
    calendar, text = _calendar_of(text, calendar)
    if calendar == "G":
        # Months of the other calendars have names of their own, so a lost escape does no harm.
        words = text.split(" ")
        if len(words) in (2, 3):
            calendar = (
                "F" if words[-2] in _FRENCH_MONTHS else "H" if words[-2] in _HEBREW_MONTHS else "G"
            )
    if calendar == "F":
        return _french(text)
    if calendar == "H":
        return _hebrew(text)
    if calendar == "?":
        return None
    julian = calendar == "J"
    return (
        _solar(text, julian)
        or _loose(text, julian)
        or (_solar(_DAY_SUFFIX.sub(r"\1", text), julian))
    )


_PREFIXES = {
    "ABT": ABOUT, "ABOUT": ABOUT, "CIRCA": ABOUT, "CA": ABOUT, "C": ABOUT, "CIR": ABOUT,
    "AROUND": ABOUT, "UM": ABOUT, "VERS": ABOUT, "ENV": ABOUT, "ABT:": ABOUT, "SAY": ABOUT,
    "CAL": CALCULATED, "CALC": CALCULATED, "CALCULATED": CALCULATED,
    "EST": ESTIMATED, "ESTIMATED": ESTIMATED,
    "BEF": BEFORE, "BEFORE": BEFORE, "BY": BEFORE, "VOR": BEFORE, "AVANT": BEFORE,
    "AFT": AFTER, "AFTER": AFTER, "SINCE": AFTER, "NACH": AFTER, "APRÈS": AFTER,
}  # fmt: skip
_PREFIX = re.compile(r"([^\W\d_]+)(?:\.:?|:)?(?: |(?=[0-9]))")
_BETWEEN = re.compile(
    r"(?:BETWEEN|BET|BTWN|BTW|ENTRE|ZWISCHEN)\.? (?:LE )?(.+?)"
    r"(?: AND | ?& ?| - |-(?=[0-9]{4}$)| TO | ET (?:LE )?| UND )(.+)$"
)
_BLANKED = re.compile(r"[_?.<>/ -]+([0-9]{4})$")  # __.__.1945
_TRAILING = re.compile(r"(.*[0-9]{3}(?: B\.?C\.?E?\.?)?)(?:[ ,;(][^0-9]*)$")
_FROM_TO = re.compile(r"FROM (.+?) TO (.+)$")
_SPACES = re.compile(r"\s+")


def _pair(first: str, second: str, calendar: str) -> tuple[int | None, int | None] | None:
    lower = _single(first, calendar)
    if lower is None:
        # BET 3 AND 9 MAR 1850, BET JAN AND MAR 1850: the rest is in the second half.
        words = second.split(" ")
        for take in range(1, min(3, len(words))):
            lower = _single(f"{first} {' '.join(words[-take:])}", calendar)
            if lower is not None:
                break
    upper = _single(second, calendar)
    if lower is None or upper is None:
        # One end in a calendar nobody can read still leaves the other end.
        if lower is None and upper is None:
            return None
        return (lower[0] if lower else None), (upper[1] if upper else None)
    return min(lower[0], upper[0]), max(lower[1], upper[1])


def _parse(raw: str) -> tuple[int | None, int | None, str]:
    text = _SPACES.sub(" ", raw.strip()).upper()
    if not text or text[0] == "(" or len(text) > 200:
        return None, None, PHRASE
    span = _single(text)
    if span:
        if span[0] != span[1] and ("/" in text or "-" in text):
            # A dual year left open, or 03/04/1850: two readings, not one period.
            if (_DUAL.search(text) and span[1] - span[0] > 366) or _NUMERIC.match(text):
                return (*span, BETWEEN)
        return (*span, EXACT)

    # @#DJULIAN@ BET 1700 AND 1710 puts the calendar first; take it for both dates.
    calendar = "G"
    if _ESCAPE.match(text) or _CALENDAR_WORD.match(text):
        calendar, rest = _calendar_of(text, calendar)
        if not re.match(r"[^\W\d]", rest):
            rest = text
            calendar = "G"
        text = rest

    if text.startswith("INT"):
        match = re.match(r"INT(?:ERPRETED)?\.? ([^(]*)", text)
        span = _single(match.group(1).strip(), calendar) if match else None
        return (*span, INTERPRETED) if span else (None, None, PHRASE)
    match = _BETWEEN.match(text)
    if match:
        span = _pair(match[1], match[2], calendar)
        return (*span, BETWEEN) if span else (None, None, PHRASE)
    match = _FROM_TO.match(text)
    if match:
        span = _pair(match[1], match[2], calendar)
        return (*span, PERIOD) if span else (None, None, PHRASE)
    if text.startswith("FROM "):
        span = _single(text[5:], calendar)
        return (span[0], None, PERIOD) if span else (None, None, PHRASE)
    if text.startswith("TO "):
        span = _single(text[3:], calendar)
        return (None, span[1], PERIOD) if span else (None, None, PHRASE)

    match = _PREFIX.match(text)
    kind = _PREFIXES.get(match.group(1)) if match else None
    if match and kind:
        rest = text[match.end() :]
        span = _single(rest, calendar)
        if span is None:
            years = _YEAR_RANGE.match(rest)
            span = _pair(years[1], years[2], calendar) if years else None
        if span is None:
            inner = _PREFIX.match(rest)  # BEF ABT 1850
            if inner and inner.group(1) in _PREFIXES:
                span = _single(rest[inner.end() :], calendar)
        if span is None:
            return None, None, PHRASE
        if kind == BEFORE:
            return None, span[1], kind
        if kind == AFTER:
            return span[0], None, kind
        return (*span, kind)

    match = _YEAR_RANGE.match(text)
    if match:
        span = _pair(match[1], match[2], calendar)
        return (*span, BETWEEN) if span else (None, None, PHRASE)
    match = _DECADE.match(text)
    if match:
        year = int(match[1])
        if year:
            return day_number(year), day_number(year + 9, 12, 31), BETWEEN
    if text.endswith("?") or (text[0] == "<" and text[-1] == ">"):
        span = _single(text.strip("<>? "), calendar)
        if span:
            return (*span, ABOUT)
    match = _BLANKED.match(text)
    if match and int(match[1]):
        return (*_solar_span(int(match[1]), None, None, calendar == "J"), EXACT)
    if text.startswith("BET "):
        span = _single(text[4:], calendar)  # The second date is missing.
        return (*span, ABOUT) if span else (None, None, PHRASE)
    match = _TRAILING.match(text)
    if match:
        # 21 NOV 1952 SLAKE: a date with a remark behind it.
        lo, hi, kind = _parse(match[1])
        return lo, hi, INTERPRETED if kind == EXACT else kind
    return None, None, PHRASE


class DateSpan:
    """What a date says, as the first and last day it allows.

    ``lo`` and ``hi`` are day numbers as in ``datetime.date.toordinal()``, always converted to
    the Gregorian calendar, zero or negative before year 1, ``None`` where the date is open.
    ``BEF 1850`` ends on 31 December 1850 and ``AFT 1850`` starts on 1 January 1850, the reading
    GEDCOM 7 gives them. ``ABT``, ``CAL`` and ``EST`` keep the span as written: how much slack
    to allow is the caller's decision, and ``kind`` says that some is needed.
    """

    __slots__ = ("raw", "lo", "hi", "kind")

    def __init__(self, raw: str, lo: int | None, hi: int | None, kind: str) -> None:
        self.raw = raw
        self.lo = lo
        self.hi = hi
        self.kind = kind

    @property
    def year(self) -> int | None:
        """Gregorian year in the middle of the span, or of its one known end.

        Years count through zero so they can be subtracted: 1 BCE is 0 and 44 BCE is -43.
        """
        if self.lo is None:
            return None if self.hi is None else year_of(self.hi)
        return year_of(self.lo if self.hi is None else (self.lo + self.hi) // 2)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, DateSpan):
            return NotImplemented
        return (self.raw, self.lo, self.hi, self.kind) == (
            other.raw,
            other.lo,
            other.hi,
            other.kind,
        )

    def __hash__(self) -> int:
        return hash((self.raw, self.lo, self.hi, self.kind))

    def __repr__(self) -> str:
        return f"DateSpan({self.raw!r}, lo={self.lo}, hi={self.hi}, kind={self.kind!r})"


@lru_cache(maxsize=65536)
def parse_date(raw: str) -> DateSpan:
    """Read one GEDCOM date value. Text that is no date comes back as kind 'phrase'."""
    return DateSpan(raw, *_parse(raw))


# --------------------------------------------------------------------- character sets

# ANSEL (ANSI/NISO Z39.47) as GEDCOM 5.5 extends it. Bytes not listed have no meaning.
_ANSEL_LETTERS = {
    0x8D: 0x200D, 0x8E: 0x200C, 0xA1: 0x0141, 0xA2: 0x00D8, 0xA3: 0x0110, 0xA4: 0x00DE,
    0xA5: 0x00C6, 0xA6: 0x0152, 0xA7: 0x02B9, 0xA8: 0x00B7, 0xA9: 0x266D, 0xAA: 0x00AE,
    0xAB: 0x00B1, 0xAC: 0x01A0, 0xAD: 0x01AF, 0xAE: 0x02BC, 0xB0: 0x02BB, 0xB1: 0x0142,
    0xB2: 0x00F8, 0xB3: 0x0111, 0xB4: 0x00FE, 0xB5: 0x00E6, 0xB6: 0x0153, 0xB7: 0x02BA,
    0xB8: 0x0131, 0xB9: 0x00A3, 0xBA: 0x00F0, 0xBC: 0x01A1, 0xBD: 0x01B0, 0xBE: 0x25A1,
    0xBF: 0x25A0, 0xC0: 0x00B0, 0xC1: 0x2113, 0xC2: 0x2117, 0xC3: 0x00A9, 0xC4: 0x266F,
    0xC5: 0x00BF, 0xC6: 0x00A1, 0xC7: 0x00DF, 0xC8: 0x20AC, 0xCD: 0x0065, 0xCE: 0x006F,
    0xCF: 0x00DF,
}  # fmt: skip
# ANSEL writes these before the letter they sit on; Unicode writes them after it.
_ANSEL_MARKS = {
    0xE0: 0x0309, 0xE1: 0x0300, 0xE2: 0x0301, 0xE3: 0x0302, 0xE4: 0x0303, 0xE5: 0x0304,
    0xE6: 0x0306, 0xE7: 0x0307, 0xE8: 0x0308, 0xE9: 0x030C, 0xEA: 0x030A, 0xEB: 0xFE20,
    0xEC: 0xFE21, 0xED: 0x0315, 0xEE: 0x030B, 0xEF: 0x0310, 0xF0: 0x0327, 0xF1: 0x0328,
    0xF2: 0x0323, 0xF3: 0x0324, 0xF4: 0x0325, 0xF5: 0x0333, 0xF6: 0x0332, 0xF7: 0x0326,
    0xF8: 0x031C, 0xF9: 0x032E, 0xFA: 0xFE22, 0xFB: 0xFE23, 0xFC: 0x0338, 0xFE: 0x0313,
}  # fmt: skip
_ANSEL = {
    byte: _ANSEL_LETTERS.get(byte, _ANSEL_MARKS.get(byte, 0xFFFD)) for byte in range(0x80, 0x100)
}
_ANSEL_PREFIXED = re.compile("(?<![\xe0-\xfc\xfe])([\xe0-\xfc\xfe]+)([^\xe0-\xfc\xfe\r\n])")
_ANSEL_NOISE = re.compile("[\xe0-\xfc\xfe]{16}")


def decode_ansel(data: bytes) -> str:
    """Decode ANSEL to composed Unicode, moving each mark behind its letter."""
    text = data.decode("latin-1")
    if text.isascii():
        return text
    if _ANSEL_NOISE.search(text):
        return text.translate(_ANSEL)  # Damage, not writing; composing long runs is very slow.
    text = _ANSEL_PREFIXED.sub(r"\2\1", text).translate(_ANSEL)
    return unicodedata.normalize("NFC", text)


def _decode_single(data: bytes, codec: str) -> str:
    try:
        return data.decode(codec)
    except UnicodeDecodeError:
        # cp1252 and a few others leave holes; a stray control byte is better than none.
        return "".join(
            bytes((byte,)).decode(codec, "ignore") or chr(byte) if byte > 127 else chr(byte)
            for byte in data
        )


def _decode_utf8(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        lines = data.splitlines(keepends=True)
        if len(lines) > 1:
            return "".join(_decode_utf8(line) for line in lines)
        return _decode_single(data, "cp1252")


# HEAD.CHAR value -> (label, Python codec). Only sets that keep ASCII bytes as ASCII.
_CHARSETS = {
    "UTF-8": ("UTF-8", "utf-8"), "UTF8": ("UTF-8", "utf-8"), "UNICODE": ("UTF-8", "utf-8"),
    "UTF-16": ("UTF-8", "utf-8"), "ASCII": ("ASCII", "utf-8"), "ANSEL": ("ANSEL", "ansel"),
    "ANSI": ("CP1252", "cp1252"), "WINDOWS": ("CP1252", "cp1252"), "IBM WINDOWS": ("CP1252", "cp1252"),
    "IBMPC": ("CP437", "cp437"), "IBM": ("CP437", "cp437"), "IBM-PC": ("CP437", "cp437"),
    "IBM DOS": ("CP850", "cp850"), "MSDOS": ("CP850", "cp850"), "OEM": ("CP850", "cp850"),
    "MACINTOSH": ("MACROMAN", "mac_roman"), "MAC": ("MACROMAN", "mac_roman"),
    "LATIN1": ("ISO-8859-1", "latin-1"), "LATIN-1": ("ISO-8859-1", "latin-1"),
}  # fmt: skip
# "ANSI" is whatever code page Windows used where the file was made. HEAD.LANG can tell.
_ANSI_BY_LANGUAGE = {
    "POLISH": "CP1250", "CZECH": "CP1250", "SLOVAK": "CP1250", "HUNGARIAN": "CP1250",
    "SLOVENE": "CP1250", "SLOVENIAN": "CP1250", "CROATIAN": "CP1250", "ROMANIAN": "CP1250",
    "RUSSIAN": "CP1251", "UKRAINIAN": "CP1251", "BELORUSIAN": "CP1251", "BULGARIAN": "CP1251",
    "MACEDONIAN": "CP1251", "SERBIAN": "CP1251", "GREEK": "CP1253", "TURKISH": "CP1254",
    "HEBREW": "CP1255", "ARABIC": "CP1256", "ESTONIAN": "CP1257", "LATVIAN": "CP1257",
    "LITHUANIAN": "CP1257",
}  # fmt: skip
_CODE_PAGE = re.compile(r"(?:WINDOWS|CP|IBM|MS|X-CP)?[- _]?(125[0-8]|437|85[0-9]|86[0-9])$")
_ISO_8859 = re.compile(r"ISO[- _]?8859[- _]?([0-9]{1,2})$")


def _charset(name: str) -> tuple[str, str] | None:
    key = " ".join(name.upper().split())
    if key in _CHARSETS:
        return _CHARSETS[key]
    match = _CODE_PAGE.match(key)
    label = f"CP{match[1]}" if match else ""
    if not match:
        match = _ISO_8859.match(key)
        label = f"ISO-8859-{match[1]}" if match else ""
    if not label:
        return None
    try:
        codecs.lookup(label)
    except LookupError:
        return None
    return label, label


class _Text:
    """How a document turns bytes into text, and text it holds back into the same bytes."""

    __slots__ = ("label", "codec", "carrier")

    def __init__(self, label: str, codec: str) -> None:
        self.label = label
        self.codec = codec
        # The carrier maps bytes to characters one to one, so editing through it is lossless.
        self.carrier = codec if codec.startswith("utf-16") else "latin-1"

    def decode(self, data: bytes) -> str:
        if self.carrier != "latin-1":
            return data.decode(self.codec, "surrogatepass")
        if data.isascii():
            return data.decode("ascii")
        if self.codec == "utf-8":
            return _decode_utf8(data)
        if self.codec == "ansel":
            return decode_ansel(data)
        return _decode_single(data, self.codec)

    def unpack(self, data: bytes) -> str:
        return data.decode(self.carrier, *self._errors())

    def pack(self, text: str) -> bytes:
        return text.encode(self.carrier, *self._errors())

    def _errors(self) -> tuple[str, ...]:
        return () if self.carrier == "latin-1" else ("surrogatepass",)


# ------------------------------------------------------------------------ line tree

# One physical line: level, xref, tag, value, or the whole text when it is no GEDCOM line.
_LINE = re.compile(
    r"^[ \t]*(?:([0-9]{1,3})[ \t]+(?:@([^@\n]+)@[ \t]*)?([A-Za-z0-9_]+)(?:[ \t]([^\n]*))?|([^\n]*))$",
    re.MULTILINE,
)
_PHYSICAL = re.compile(r"[^\r\n]*(?:\r\n|\n|\r)|[^\r\n]+")
# A record starts at level 0 with an xref or a tag; "0 apples" inside a broken note does not.
_RECORD = (
    r"(?:^|(?<=[\r\n]))(?=[ \t]*0+[ \t]+(?:@[^@\r\n]+@[ \t]*[A-Za-z_]"
    r"|(?:HEAD|TRLR|head|trlr)\b|_[A-Za-z0-9_]|[A-Z][A-Z0-9_]{2,}[ \t]*(?:[\r\n]|$)))"
)
_RECORD_TEXT = re.compile(_RECORD)
_RECORD_BYTES = re.compile(_RECORD.encode("ascii"))
_POINTER = re.compile(r"@([^@#\n][^@\n]*)@\s*$")
_VOID = "VOID"


def pointer(value: str) -> str | None:
    """Return the ID a value points at, or None when it is text or points at nothing."""
    if "@" not in value:
        return None
    match = _POINTER.match(value.strip())
    target = match.group(1) if match else _VOID
    return None if target == _VOID else target


class Node:
    """One line of a record with the lines below it."""

    __slots__ = ("level", "xref", "tag", "value", "children", "line")

    def __init__(self, level: int, xref: str | None, tag: str, value: str, line: int) -> None:
        self.level = level
        self.xref = xref
        self.tag = tag  # upper case; empty for a line that is not GEDCOM
        self.value = value
        self.line = line  # index into Record.lines
        self.children: list[Node] | tuple = ()

    def first(self, tag: str) -> Node | None:
        """Return the first child with this tag."""
        for child in self.children:
            if child.tag == tag:
                return child
        return None

    def every(self, tag: str) -> list[Node]:
        """Return all children with this tag."""
        return [child for child in self.children if child.tag == tag]

    def walk(self) -> Iterator[Node]:
        """Yield this node and all below it in file order."""
        stack = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    @property
    def text(self) -> str:
        """The value with CONT and CONC lines joined and doubled at signs undone."""
        value = self.value
        if self.children:
            parts = [value]
            for child in self.children:
                if child.tag == "CONT":
                    parts.append("\n" + child.value)
                elif child.tag == "CONC":
                    parts.append(child.value)
            value = "".join(parts)
        return value.replace("@@", "@") if "@@" in value else value

    def __repr__(self) -> str:
        return f"Node({self.level} {self.tag} {self.value!r}, {len(self.children)} below)"


class Record:
    """One level 0 record, held as the bytes it had in the file."""

    __slots__ = ("raw", "xref", "tag", "_text")

    def __init__(self, raw: bytes, text: _Text) -> None:
        self.raw = raw
        self._text = text
        self.xref: str | None = None
        self.tag = ""  # empty for bytes before the first record

    @property
    def text(self) -> str:
        """The record as Unicode, with every line end turned into a newline."""
        text = self._text.decode(self.raw)
        return text.replace("\r\n", "\n").replace("\r", "\n") if "\r" in text else text

    @property
    def lines(self) -> list[bytes]:
        """The record's physical lines, line ends included. Joined, they equal ``raw``."""
        text = self._text
        return [text.pack(line) for line in _PHYSICAL.findall(text.unpack(self.raw))]

    def tree(self) -> Node:
        """Parse the record. A line with no level or tag becomes a node with an empty tag."""
        return self._parse()[0]

    def _parse(self, pointers: dict[str, str] | None = None) -> tuple[Node, int, int]:
        """Return the tree, the number of unreadable lines, and the number of level jumps.

        ``pointers`` collects every ID the record points at, with the tag of the line.
        """
        root = None
        stack: list[Node] = []
        bad = jumps = 0
        for index, (level, xref, tag, value, junk) in enumerate(_LINE.findall(self.text)):
            if tag and (level := int(level)) + (root is None):
                node = Node(
                    level, xref or None, tag if tag.isupper() else tag.upper(), value, index
                )
                if root is None:
                    root = node
                    stack = [node]
                    continue
                while len(stack) > 1 and stack[-1].level >= level:
                    stack.pop()
                parent = stack[-1]
                if level > parent.level + 1:
                    jumps += 1
                if pointers is not None and value and value[0] == "@":
                    target = pointer(value)
                    if target is not None and target not in pointers:
                        pointers[target] = node.tag
                if parent.children:
                    parent.children.append(node)
                else:
                    parent.children = [node]
                stack.append(node)
                continue
            if tag:
                junk = f"{level} {tag} {value}"
            if root is None:
                root = Node(0, None, "", junk, index)
                stack = [root]
                bad += bool(junk.strip())
            elif junk and not junk.isspace():
                bad += 1
                node = Node(stack[-1].level + 1, None, "", junk, index)
                if stack[-1].children:
                    stack[-1].children.append(node)
                else:
                    stack[-1].children = [node]
        return root or Node(0, None, "", "", 0), bad, jumps

    def __repr__(self) -> str:
        return f"Record({self.tag or 'text'} {self.xref or ''}, {len(self.raw)} bytes)"


# ---------------------------------------------------------------------- family model


class Event:
    """Something that happened to a person or a couple."""

    __slots__ = ("tag", "type", "place", "age", "citations", "_date")

    def __init__(
        self,
        tag: str,
        date: str | DateSpan | None = None,
        place: str | None = None,
        citations: int = 0,
        type: str | None = None,
        age: str | None = None,
    ) -> None:
        self.tag = tag
        self.type = type  # the TYPE line, which says what an EVEN or FACT is
        self.place = place
        self.age = age  # the AGE line as written, such as "72y"
        self.citations = citations
        self._date = date

    @property
    def date(self) -> DateSpan | None:
        # Most callers never look at most dates, so the text is read on first use.
        if isinstance(self._date, str):
            self._date = parse_date(self._date)
        return self._date

    def __repr__(self) -> str:
        return f"Event({self.tag}, {self.date!r}, {self.place!r}, citations={self.citations})"


class Person:
    """One INDI record."""

    __slots__ = (
        "id", "name", "given", "surname", "names", "sex", "birth", "baptism", "death", "burial",
        "events", "child_of", "spouse_of", "citations", "pedigree",
    )  # fmt: skip

    def __init__(self, id: str) -> None:
        self.id = id
        self.name = ""
        self.given = ""
        self.surname = ""
        self.names: list[str] = []
        self.sex: str | None = None
        self.birth: Event | None = None
        self.baptism: Event | None = None
        self.death: Event | None = None
        self.burial: Event | None = None  # burial or cremation
        self.events: list[Event] = []  # every event and fact, those four included
        self.child_of: list[str] = []
        self.spouse_of: list[str] = []
        self.citations = 0  # SOUR lines anywhere in the record
        self.pedigree: dict[str, str] = {}  # family ID -> "adopted", "foster", ... if stated

    def __repr__(self) -> str:
        return f"Person({self.id!r}, {self.name!r})"


class Family:
    """One FAM record. ``parents`` holds everyone recorded as a parent, in any role."""

    __slots__ = (
        "id", "husband", "wife", "others", "children", "marriage", "events", "citations", "relations",
    )  # fmt: skip

    def __init__(self, id: str) -> None:
        self.id = id
        self.husband: str | None = None
        self.wife: str | None = None
        self.others: list[str] = []  # partners past the two the format has room for
        self.children: list[str] = []
        self.marriage: Event | None = None
        self.events: list[Event] = []
        self.citations = 0
        # child ID -> (link to father, link to mother) where a program wrote _FREL or _MREL
        self.relations: dict[str, tuple[str | None, str | None]] = {}

    @property
    def parents(self) -> tuple[str, ...]:
        found = [one for one in (self.husband, self.wife, *self.others) if one is not None]
        return tuple(dict.fromkeys(found))

    def __repr__(self) -> str:
        return f"Family({self.id!r}, parents={self.parents}, children={self.children})"


def _tie(child: Person, family: Family, parent: str) -> str:
    """How the file says this child belongs to this parent: "birth" unless it says otherwise."""
    relation = family.relations.get(child.id)
    stated = None
    if relation:
        stated = relation[0] if parent == family.husband else relation[1]
    stated = (stated or child.pedigree.get(family.id) or "").strip().casefold()
    return "birth" if stated in ("", "natural", "biological") else stated


_PERSON_EVENTS = frozenset(
    "BIRT CHR BAPM DEAT BURI CREM ADOP BARM BASM BLES CHRA CONF FCOM ORDN NATU EMIG IMMI CENS PROB "
    "WILL GRAD RETI EVEN CAST DSCR EDUC IDNO NATI NCHI NMR OCCU PROP RELI RESI SSN TITL FACT "
    "BAPL CONL ENDL SLGC INIL WAC _MILT _MILI _MIL _ELEC _EXCM _FNRL _INTE _MISN _DEG _DCAUSE".split()
)
_FAMILY_EVENTS = frozenset(
    "MARR ANUL CENS DIV DIVF ENGA MARB MARC MARL MARS EVEN RESI NCHI FACT SLGS _SEPR".split()
)
_NAME = re.compile(r"([^/]*)/([^/]*)/?(.*)", re.DOTALL)


def _count_sources(node: Node) -> int:
    total = 0
    stack = [node]
    while stack:
        for child in stack.pop().children:
            if child.tag == "SOUR":
                total += 1
            if child.children:
                stack.append(child)
    return total


class Document:
    """A GEDCOM file: its records as bytes, and the people and families they describe."""

    def __init__(self) -> None:
        self.version: str | None = None  # as written in HEAD.GEDC.VERS
        self.encoding = "UTF-8"
        self.warnings: list[str] = []
        self.records: list[Record] = []
        self.people: dict[str, Person] = {}
        self.families: dict[str, Family] = {}
        self._text = _Text("UTF-8", "utf-8")
        self._bom = b""
        self._tail = b""  # half a character at the end of a cut-off UTF-16 file
        self._index: dict[str, list[Record]] = {}
        self._last_number: dict[str, int] = {}  # highest number used in IDs starting "F"
        self._missing: list[str] = []  # IDs that lines point at and no record has
        self._archive: bytes | None = None
        self._changed = False
        self._split: dict[tuple[str, frozenset[str]], str] = {}  # families cut_parent made

    # ........................................................................ output

    @property
    def archived(self) -> bool:
        """True when the file was a .gdz archive."""
        return self._archive is not None

    def to_bytes(self, plain: bool = False) -> bytes:
        """Return the file. A .gdz archive comes back as an archive with its media intact.

        With ``plain``, only the GEDCOM file inside an archive is returned.
        """
        if self._archive is not None and not self._changed and not plain:
            return self._archive
        data = b"".join((self._bom, *(record.raw for record in self.records), self._tail))
        return data if self._archive is None or plain else _replace_member(self._archive, data)

    def record(self, id: str) -> Record | None:
        """Return the first record with this ID."""
        found = self._index.get(id.strip("@"))
        return found[0] if found else None

    # ....................................................................... editing

    def cut_parent(self, child_id: str, parent_id: str) -> str | None:
        """Remove the link between one child and one parent, and nothing else.

        When the child has another parent in the same family, the child moves to a new family
        holding only that parent, and the new family's ID is returned. Brothers and sisters cut
        from the same parent share it. The couple, their marriage, and their other children stay
        as they were. Raises ``ValueError`` when the file records no such link, or when two records
        share an ID the cut would touch, since the link could then belong to either.
        """
        child_id, parent_id = child_id.strip("@"), parent_id.strip("@")
        child = self.people.get(child_id)
        if child is None:
            raise ValueError(f"{child_id} is not a person in this file")
        linked = [one for one in child.child_of if parent_id in self.families[one].parents]
        if not linked:
            raise ValueError(f"{parent_id} is not recorded as a parent of {child_id}")
        touched = [(child_id, "INDI")]
        for one in linked:
            touched += [(one, "FAM"), *((parent, "INDI") for parent in self.families[one].parents)]
        for one, tag in touched:
            if len(self._records(one, tag)) > 1:
                raise ValueError(
                    f"two records in this file share the ID {one}, so the link cannot be cut safely"
                )
        moved_to = None
        for family_id in linked:
            moved_to = self._leave_family(child, self.families[family_id], parent_id) or moved_to
        self._changed = True
        return moved_to

    def _leave_family(self, child: Person, family: Family, parent_id: str) -> str | None:
        rest = [one for one in family.parents if one != parent_id]
        key = (family.id, frozenset(rest))
        target = self._split.get(key) if rest else None
        for other in child.child_of:
            parents = self.families[other].parents
            if (
                other != family.id
                and parent_id not in parents
                and rest
                and set(rest) <= set(parents)
                and len(self._records(other, "FAM")) == 1
                and all(
                    _tie(child, family, one) == _tie(child, self.families[other], one)
                    for one in rest
                )
            ):
                target = other  # Already recorded with the remaining parent elsewhere.
        listed = target is not None and child.id in self.families[target].children

        # The child's line leaves the family, with anything written below it.
        block: list[str] = []
        about_parent = {
            tag
            for tag, holder in (("_FREL", family.husband), ("_MREL", family.wife))
            if holder == parent_id
        }
        for record in self._records(family.id, "FAM"):
            lines, root = self._open(record)
            gone: set[int] = set()
            for node in root.children:
                absent = pointer(node.value) if node.tag in ("HUSB", "WIFE") else None
                if absent and not rest and absent != parent_id and absent not in self.people:
                    self.warnings.insert(
                        0,
                        f"{child.id} also left {absent}, named as the other parent in family "
                        f"{family.id}, because this file holds no record of {absent}",
                    )
                if node.tag == "CHIL" and pointer(node.value) == child.id:
                    taken = sorted(one.line for one in node.walk())
                    gone.update(taken)
                    if not block:
                        unwanted = {
                            one.line
                            for part in node.children
                            if part.tag in about_parent
                            for one in part.walk()
                        }
                        block = [lines[index] for index in taken if index not in unwanted]
            if gone:
                self._close(record, [line for i, line in enumerate(lines) if i not in gone])
        family.children = [one for one in family.children if one != child.id]
        relation = family.relations.pop(child.id, None)
        family.citations = self._sources(family.id, "FAM")

        if rest and target is None:
            target = self._add_family(family, rest, child, block)
            self._split[key] = target
            listed = True
        elif target is not None and not listed:
            for record in self._records(target, "FAM"):
                self._append(record, "CHIL", self._line(record, "CHIL", child.id), block)
            home = self.families[target]
            home.children.append(child.id)
            if relation:
                home.relations[child.id] = (
                    None if family.husband == parent_id else relation[0],
                    None if family.wife == parent_id else relation[1],
                )
            home.citations = self._sources(target, "FAM")

        self._repoint(child, family.id, target)
        if not family.children and family.id in self._split.values():
            self._drop_family(family)
        return target

    def _repoint(self, child: Person, old: str, new: str | None) -> None:
        """Turn the child's own links to a family into links to another, or remove them."""
        keep = new is not None and new not in child.child_of
        for record in self._records(child.id, "INDI"):
            lines, root = self._open(record)
            gone: set[int] = set()
            found = False
            for node in root.children:
                links = [node] if node.tag == "FAMC" else []
                if node.tag in ("BIRT", "CHR", "ADOP"):  # events that name their own family
                    links = node.every("FAMC")
                for link in links:
                    if pointer(link.value) != old:
                        continue
                    if new is not None and (keep or link is not node):
                        name = self._carried(new, "FAM")
                        lines[link.line] = re.sub(
                            r"@[^@]*@", lambda _: f"@{name}@", lines[link.line], count=1
                        )
                        found = found or link is node
                    else:
                        gone.update(one.line for one in link.walk())
            self._close(record, [line for i, line in enumerate(lines) if i not in gone])
            if keep and new is not None and not found:
                self._append(record, "FAMC", self._line(record, "FAMC", new), [])
        place = child.child_of.index(old)
        child.child_of[place : place + 1] = [new] if keep and new is not None else []
        stated = child.pedigree.pop(old, None)
        if keep and new is not None and stated:
            child.pedigree[new] = stated
        child.citations = self._sources(child.id, "INDI")

    def _add_family(self, family: Family, rest: list[str], child: Person, block: list[str]) -> str:
        """Write a new family beside the old one, for the parents that remain."""
        old = self._records(family.id, "FAM")[0]
        roles = {
            pointer(node.value): node.tag
            for node in old.tree().children
            if node.tag in ("HUSB", "WIFE")
        }
        name = self._new_id(family.id)
        lines = [self._line(old, "FAM", name, level=0)]
        for parent in rest:
            role = roles.get(parent) or ("WIFE" if parent == family.wife else "HUSB")
            lines.append(self._line(old, role, parent))
        if block:
            if not block[-1].endswith(("\r", "\n")):
                block = [*block[:-1], block[-1] + self._line_end(old)]
            lines += block
        else:
            lines.append(self._line(old, "CHIL", child.id))
        record = Record(self._text.pack("".join(lines)), self._text)
        record.xref, record.tag = name, "FAM"
        self._index[name] = [record]
        # Placed ahead of the old record, which may be the last and lack a line end.
        self.records.insert(next(i for i, one in enumerate(self.records) if one is old), record)
        self.families[name] = _read_family(record, record.tree(), {}).family
        for parent in rest:
            for own in self._records(parent, "INDI"):
                self._append(own, "FAMS", self._line(own, "FAMS", name), [])
            self.people[parent].spouse_of.append(name)
        return name

    def _drop_family(self, family: Family) -> None:
        """Take back a family cut_parent made, once its last child has left it."""
        for record in self._index.pop(family.id):
            self.records.remove(record)
        for parent in family.parents:
            for record in self._records(parent, "INDI"):
                lines, root = self._open(record)
                gone = {
                    node.line
                    for node in root.children
                    if node.tag == "FAMS" and pointer(node.value) == family.id
                }
                self._close(record, [line for i, line in enumerate(lines) if i not in gone])
            person = self.people[parent]
            person.spouse_of = [one for one in person.spouse_of if one != family.id]
        del self.families[family.id]
        self._split = {key: one for key, one in self._split.items() if one != family.id}

    def _records(self, id: str, tag: str) -> list[Record]:
        return [record for record in self._index.get(id, ()) if record.tag == tag]

    def _sources(self, id: str, tag: str) -> int:
        return _count_sources(self._records(id, tag)[0].tree())

    def _open(self, record: Record) -> tuple[list[str], Node]:
        return _PHYSICAL.findall(self._text.unpack(record.raw)), record.tree()

    def _close(self, record: Record, lines: list[str]) -> None:
        record.raw = self._text.pack("".join(lines))

    def _carried(self, id: str, tag: str) -> str:
        """The ID as the characters that stand for its bytes in this file."""
        records = self._records(id, tag)
        if records:
            match = re.match(r"\s*0+[ \t]+@([^@]+)@", self._text.unpack(records[0].raw))
            if match:
                return match.group(1)
        return id  # An ID made here, which is plain ASCII.

    def _line_end(self, record: Record) -> str:
        for one in (record, *self.records):
            match = re.search(r"\r\n|\n|\r", self._text.unpack(one.raw))
            if match:
                return match.group()
        return "\n"

    def _line(self, record: Record, tag: str, id: str, level: int = 1) -> str:
        name = self._carried(id, "INDI" if tag in ("HUSB", "WIFE", "CHIL") else "FAM")
        body = f"0 @{name}@ {tag}" if level == 0 else f"{level} {tag} @{name}@"
        return body + self._line_end(record)

    def _append(self, record: Record, tag: str, line: str, block: list[str]) -> None:
        """Add a line, or a block in its place, after the last one of its kind in a record."""
        lines, root = self._open(record)
        nodes = root.every(tag) or list(root.children)[-1:] or [root]
        place = max(node.line for node in nodes[-1].walk()) + 1
        added = list(block) or [line]
        end = self._line_end(record)
        if not added[-1].endswith(("\r", "\n")):
            added[-1] += end
        if not lines[place - 1].endswith(("\r", "\n")):
            # The file stopped without a line end, and still does.
            lines[place - 1] += end
            added[-1] = added[-1].rstrip("\r\n")
        lines[place:place] = added
        self._close(record, lines)

    def _new_id(self, like: str) -> str:
        lead = re.match(r"[A-Za-z_]*", like).group()  # type: ignore[union-attr]
        lead = lead if 0 < len(lead) <= 10 else "F"
        if lead not in self._last_number:
            pattern = re.compile(re.escape(lead) + r"0*([0-9]{1,9})$", re.IGNORECASE)
            # A link to a record that is missing must not start pointing at the new one.
            taken = map(pattern.match, (*self._index, *self._missing))
            self._last_number[lead] = max((int(match[1]) for match in taken if match), default=0)
        self._last_number[lead] += 1
        return f"{lead}{self._last_number[lead]}"


# -------------------------------------------------------------------------- reading


class _Warnings:
    """Collects warnings, showing the first few of a kind and counting the rest."""

    SHOWN = 5

    def __init__(self) -> None:
        self._kinds: dict[str, list[str]] = {}
        self._counts: dict[str, int] = {}

    def add(self, kind: str, message: str) -> None:
        self._counts[kind] = self._counts.get(kind, 0) + 1
        shown = self._kinds.setdefault(kind, [])
        if len(shown) < self.SHOWN:
            shown.append(message)

    def listed(self) -> list[str]:
        result: list[str] = []
        for kind, messages in self._kinds.items():
            result.extend(messages)
            more = self._counts[kind] - len(messages)
            if more:
                result.append(f"{more} more like this: {kind}")
        return result


class _FamilyDraft:
    __slots__ = ("family", "fathers", "mothers", "children")

    def __init__(self, family: Family) -> None:
        self.family = family
        self.fathers: list[str] = []  # HUSB lines
        self.mothers: list[str] = []  # WIFE lines
        self.children: list[str] = []


def _clean(text: str) -> str | None:
    return " ".join(text.split()) or None


def _read_event(node: Node, shared: dict[str, str]) -> Event:
    date = place = kind = age = None
    citations = 0
    for child in node.children:
        tag = child.tag
        if tag == "DATE":
            if date is None:
                date = child.value.strip()
                if not date:
                    phrase = child.first("PHRASE")  # GEDCOM 7: DATE left empty, PHRASE below
                    date = phrase.text.strip() if phrase else ""
                    date = f"({date})" if date else None
        elif tag == "PLAC":
            if place is None:
                place = _clean(child.text)
        elif tag == "SOUR":
            citations += 1
        elif tag == "TYPE":
            kind = kind or _clean(child.text)
        elif tag == "AGE":
            age = age or _clean(child.value)
    if date:
        date = shared.setdefault(date, date)
    if place:
        place = shared.setdefault(place, place)
    if kind:
        kind = shared.setdefault(kind, kind)
    return Event(shared.setdefault(node.tag, node.tag), date, place, citations, kind, age)


def _read_name(node: Node) -> tuple[str, str, str]:
    """Return a NAME line as (display, given, surname)."""
    text = node.text
    match = _NAME.match(text)
    given, surname = (match[1], match[2]) if match else (text, "")
    display = " ".join(text.replace("/", " ").split())
    given, surname = " ".join(given.split()), " ".join(surname.split())
    parts = {child.tag: _clean(child.text) for child in node.children if child.value}
    if not surname:
        surname = parts.get("SURN") or ""
        if surname and given.endswith(f" {surname}"):
            given = given[: -len(surname)].rstrip()
    given = parts.get("GIVN") or given
    if not display:
        display = " ".join(part for part in (given, surname) if part)
    return display, given, surname


def _best(events: list[Event], *tags: str) -> Event | None:
    """The first event of a kind that says when, else where, else that it happened."""
    found = [event for event in events if event.tag in tags]
    if len(found) < 2:
        return found[0] if found else None
    for wanted in ("_date", "place"):
        for event in found:
            if getattr(event, wanted):
                return event
    return found[0]


def _read_person(id: str, root: Node, shared: dict[str, str]) -> Person:
    person = Person(id)
    for node in root.children:
        tag = node.tag
        if tag in _PERSON_EVENTS:
            person.events.append(_read_event(node, shared))
        elif tag == "NAME":
            display, given, surname = _read_name(node)
            if display:
                if not person.names:
                    person.name = display
                    person.given = shared.setdefault(given, given)
                    person.surname = shared.setdefault(surname, surname)
                person.names.append(display)
        elif tag == "SEX":
            sex = node.value.strip().upper()
            if person.sex is None:
                person.sex = {"M": "M", "MALE": "M", "F": "F", "FEMALE": "F"}.get(sex)
        elif tag == "FAMC":
            family = pointer(node.value)
            if family:
                if family not in person.child_of:
                    person.child_of.append(family)
                stated = node.first("PEDI")
                if stated and stated.value.strip():
                    person.pedigree.setdefault(family, stated.value.strip().lower())
        elif tag == "FAMS":
            family = pointer(node.value)
            if family and family not in person.spouse_of:
                person.spouse_of.append(family)
    events = person.events
    if events:
        person.birth = _best(events, "BIRT")
        person.baptism = _best(events, "CHR", "BAPM")
        person.death = _best(events, "DEAT")
        person.burial = _best(events, "BURI", "CREM")
    person.citations = _count_sources(root)
    return person


def _read_family(record: Record, root: Node, shared: dict[str, str]) -> _FamilyDraft:
    family = Family(record.xref or "")
    draft = _FamilyDraft(family)
    for node in root.children:
        tag = node.tag
        if tag in ("HUSB", "WIFE", "CHIL"):
            person = pointer(node.value)
            if not person:
                continue
            if tag != "CHIL":
                (draft.fathers if tag == "HUSB" else draft.mothers).append(person)
            elif person not in draft.children:
                draft.children.append(person)
                if node.children:
                    links = tuple(
                        _clean(part.value) if part else None
                        for part in (node.first("_FREL"), node.first("_MREL"))
                    )
                    if any(links):
                        family.relations[person] = links  # type: ignore[assignment]
        elif tag in _FAMILY_EVENTS:
            family.events.append(_read_event(node, shared))
    family.marriage = _best(family.events, "MARR")
    family.citations = _count_sources(root)
    family.children = list(draft.children)
    _seat_parents(draft)
    return draft


def _seat_parents(draft: _FamilyDraft) -> None:
    """Give two partners the two places, even when both are written as HUSB or both as WIFE."""
    family = draft.family
    fathers = list(dict.fromkeys(draft.fathers))
    mothers = [one for one in dict.fromkeys(draft.mothers) if one not in fathers]
    family.husband = fathers.pop(0) if fathers else None
    family.wife = mothers.pop(0) if mothers else None
    if family.wife is None and fathers:
        family.wife = fathers.pop(0)
    elif family.husband is None and mothers:
        family.husband = family.wife
        family.wife = mothers.pop(0)
    family.others = fathers + mothers


def _link(document: Document, drafts: dict[str, _FamilyDraft], warnings: _Warnings) -> None:
    """Drop links that lead nowhere and complete those written on one side only."""
    people, families = document.people, document.families
    for draft in drafts.values():
        family = draft.family
        lost = [one for one in (*family.parents, *family.children) if one not in people]
        if lost:
            draft.fathers = [one for one in draft.fathers if one in people]
            draft.mothers = [one for one in draft.mothers if one in people]
            family.children = [one for one in family.children if one in people]
            _seat_parents(draft)
    one_sided = "one side of a family link is missing"
    for person in people.values():
        for ids in (person.child_of, person.spouse_of):
            if any(one not in families for one in ids):
                ids[:] = [one for one in ids if one in families]
        if person.pedigree:
            person.pedigree = {k: v for k, v in person.pedigree.items() if k in families}
    listed_children = {id: set(family.children) for id, family in families.items()}
    for person in people.values():
        for id in person.child_of:
            if person.id not in listed_children[id]:
                families[id].children.append(person.id)
                warnings.add(
                    one_sided,
                    f"Person {person.id} names family {id} as parents, but {id} does not list them",
                )
        for id in person.spouse_of:
            family = families[id]
            if person.id in (family.husband, family.wife) or person.id in family.others:
                continue
            warnings.add(
                one_sided,
                f"Person {person.id} names family {id} as a partner, but {id} does not list them",
            )
            if family.wife is None and (person.sex == "F" or family.husband is not None):
                family.wife = person.id
            elif family.husband is None:
                family.husband = person.id
            else:
                family.others.append(person.id)
    for family in families.values():
        for kind, ids in (("child_of", family.children), ("spouse_of", family.parents)):
            for id in ids:
                links = getattr(people[id], kind)
                if family.id not in links:
                    links.append(family.id)
                    role = "child" if kind == "child_of" else "partner"
                    warnings.add(
                        one_sided,
                        f"Family {family.id} lists {id} as a {role}, but {id} does not name {family.id}",
                    )


def _find_loops(document: Document, warnings: _Warnings) -> None:
    """Warn about people who are their own ancestor."""
    people, families = document.people, document.families
    done: set[str] = set()
    for start in people:
        if start in done:
            continue
        open_now = {start}
        stack = [(start, _parents(people[start], families))]
        while stack:
            person, parents = stack[-1]
            for parent in parents:
                if parent in open_now:
                    warnings.add(
                        "a person is their own ancestor",
                        f"Person {parent} is recorded as their own ancestor, through {person}",
                    )
                elif parent not in done:
                    open_now.add(parent)
                    stack.append((parent, _parents(people[parent], families)))
                    break
            else:
                stack.pop()
                open_now.discard(person)
                done.add(person)


def _parents(person: Person, families: dict[str, Family]) -> Iterator[str]:
    for family in person.child_of:
        yield from families[family].parents


def _detect(data: bytes, warnings: _Warnings) -> tuple[bytes, _Text]:
    """Return the byte order mark and the character set, by the bytes before the label."""
    if data.startswith(codecs.BOM_UTF8):
        return codecs.BOM_UTF8, _Text("UTF-8", "utf-8")
    if data.startswith(codecs.BOM_UTF16_LE):
        return codecs.BOM_UTF16_LE, _Text("UTF-16LE", "utf-16-le")
    if data.startswith(codecs.BOM_UTF16_BE):
        return codecs.BOM_UTF16_BE, _Text("UTF-16BE", "utf-16-be")
    if data[:4] == b"0\0 \0":
        return b"", _Text("UTF-16LE", "utf-16-le")
    if data[:4] == b"\0000\0 ":
        return b"", _Text("UTF-16BE", "utf-16-be")

    head = re.split(rb"[\r\n][ \t]*0+[ \t]", data[:65536], maxsplit=1)[0]
    match = re.search(rb"(?:^|[\r\n])[ \t]*1[ \t]+CHAR[ \t]+([^\r\n]+)", head)
    named = match.group(1).decode("latin-1").strip() if match else ""
    known = _charset(named) if named else None
    if named and known is None:
        warnings.add(
            "charset", f"The file names a character set this reader does not know: {named[:40]}"
        )
    if data.isascii():
        return b"", _Text(*(known or ("UTF-8", "utf-8")))
    try:
        data.decode("utf-8")
        valid = True
    except UnicodeDecodeError:
        valid = False
    if valid:
        # Accented text that is valid UTF-8 by accident is all but impossible.
        if known and known[1] != "utf-8":
            warnings.add(
                "charset", f"The file says it is {named} but its text is UTF-8; read as UTF-8"
            )
        return b"", _Text("UTF-8", "utf-8")
    if known and known[0] == "CP1252":
        spoken = re.search(rb"[\r\n][ \t]*1[ \t]+LANG[ \t]+([A-Za-z]+)", head)
        page = _ANSI_BY_LANGUAGE.get(spoken.group(1).decode("ascii").upper()) if spoken else None
        known = (page, page.lower()) if page else known
    if known and known[0] != "ASCII":
        if known[1] == "utf-8":
            warnings.add(
                "charset",
                f"The file says it is {named} but some lines are not; those are read as Windows-1252",
            )
        return b"", _Text(*known)
    if known is None:
        warnings.add(
            "charset", "The file does not say which character set it uses; read as Windows-1252"
        )
    else:
        warnings.add(
            "charset", f"The file says it is {named} but has accented letters; read as Windows-1252"
        )
    return b"", _Text("CP1252", "cp1252")


def _cut_records(document: Document, body: bytes) -> None:
    text = document._text
    if text.carrier == "latin-1":
        starts = [match.start() for match in _RECORD_BYTES.finditer(body)]
    else:
        if len(body) % 2:
            body, document._tail = body[:-1], body[-1:]
        whole = text.unpack(body)
        starts = [match.start() for match in _RECORD_TEXT.finditer(whole)]
        if not whole.isascii():
            # Characters past U+FFFF take four bytes, so positions shift behind each of them.
            wide = [match.start() for match in re.finditer("[\U00010000-\U0010ffff]", whole)]
            if wide:
                starts = [start + bisect.bisect_left(wide, start) for start in starts]
        starts = [2 * start for start in starts]
    if body and (not starts or starts[0]):
        starts.insert(0, 0)
    ends = [*starts[1:], len(body)]
    document.records = [
        Record(body[start:end], text) for start, end in zip(starts, ends, strict=False)
    ]


_LARGEST = 2 << 30
_SUSPECT, _DENSEST = 64 << 20, 60  # family trees shrink five to twenty times when zipped
_ARCHIVE_ERRORS = (
    zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, NotImplementedError,
    ValueError, LookupError, MemoryError, OverflowError,
)  # fmt: skip


def _read_archive(data: bytes, warnings: _Warnings) -> bytes | None:
    """Return gedcom.ged from a GEDCOM 7 .gdz archive."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            name = _member(names)
            if name is None:
                warnings.add("archive", "The archive holds no gedcom.ged")
                return None
            if name != "gedcom.ged":
                warnings.add(
                    "archive", f"The archive holds no gedcom.ged; read {name[:80]} instead"
                )
            if archive.getinfo(name).file_size > _LARGEST:
                warnings.add(
                    "archive", f"{name[:80]} is larger than {_LARGEST >> 30} GB and was not read"
                )
                return None
            packed = archive.getinfo(name)
            if packed.file_size > max(_SUSPECT, _DENSEST * packed.compress_size):
                warnings.add(
                    "archive", f"{name[:80]} unpacks to far more than a tree would and was not read"
                )
                return None
            return archive.read(name)
    except _ARCHIVE_ERRORS as error:
        warnings.add("archive", f"The archive cannot be read: {str(error)[:120]}")
        return None


def _member(names: list[str]) -> str | None:
    if "gedcom.ged" in names:
        return "gedcom.ged"
    return next((name for name in names if name.lower().endswith(".ged")), None)


def _replace_member(archive: bytes, data: bytes) -> bytes:
    """Return the archive with its GEDCOM replaced and every other member kept.

    Raises ``ValueError`` when a member is damaged, since leaving it out would lose it.
    """
    output = io.BytesIO()
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as old, zipfile.ZipFile(output, "w") as new:
            new.comment = old.comment
            name = _member(old.namelist())
            if sum(info.file_size for info in old.infolist()) > _LARGEST:
                raise ValueError(f"it unpacks to more than {_LARGEST >> 30} GB")
            for info in old.infolist():
                content = data if info.filename == name else old.read(info)
                new.writestr(info, content, compress_type=info.compress_type)
    except _ARCHIVE_ERRORS as error:
        raise ValueError(f"A file inside the archive cannot be copied: {error}") from error
    return output.getvalue()


def loads(data: bytes) -> Document:
    """Read a GEDCOM file, or a .gdz archive holding one, from bytes."""
    # Hundreds of thousands of objects are made and all are kept; collecting is wasted work.
    collecting = gc.isenabled()
    gc.disable()
    try:
        return _loads(bytes(data))
    finally:
        if collecting:
            gc.enable()


def _loads(data: bytes) -> Document:
    document = Document()
    warnings = _Warnings()
    if data.startswith(b"PK\x03\x04"):
        document._archive = data
        data = _read_archive(data, warnings) or b""
    document._bom, document._text = _detect(data, warnings)
    document.encoding = document._text.label
    _cut_records(document, data[len(document._bom) :])

    drafts: dict[str, _FamilyDraft] = {}
    shared: dict[str, str] = {}
    pointers: dict[str, str] = {}
    index = document._index
    head = None
    for record in document.records:
        root, bad, jumps = record._parse(pointers)
        id, tag = root.xref, root.tag
        record.xref, record.tag = id, shared.setdefault(tag, tag)
        where = f"record {id}" if id else f"the {tag} record" if tag else "the start of the file"
        if bad:
            warnings.add(
                "lines that are not GEDCOM",
                f"{bad} line(s) in {where} are not GEDCOM lines; kept as they are",
            )
        if jumps:
            warnings.add("skipped levels", f"{jumps} line(s) in {where} skip a level")
        if tag == "HEAD" and head is None:
            head = root
            continue
        if id:
            if id in index:
                warnings.add(
                    "IDs used twice",
                    f"The ID {id} is used by more than one record; the first one counts",
                )
                index[id].append(record)
            else:
                index[id] = [record]
            if tag == "INDI":
                if id not in document.people:
                    document.people[id] = _read_person(id, root, shared)
            elif tag == "FAM" and id not in document.families:
                draft = drafts[id] = _read_family(record, root, shared)
                document.families[id] = draft.family
        elif tag in ("INDI", "FAM"):
            warnings.add(
                "records with no ID", f"One {tag} record has no ID, so nothing can link to it"
            )

    if not any(record.tag for record in document.records):
        warnings.add("header", "This does not look like a GEDCOM file")
    elif head is None:
        warnings.add("header", "The file has no HEAD record")
    else:
        source = head.first("GEDC")
        version = source.first("VERS") if source else None
        document.version = (version.value.strip() if version else "") or None
        if document.version is None:
            warnings.add("header", "The header does not say which GEDCOM version this is")
    if not any(record.tag == "TRLR" for record in reversed(document.records)):
        warnings.add("trailer", "The file has no TRLR record at its end; it may be cut short")
    for id, tag in pointers.items():
        if id not in index:
            document._missing.append(id)
            warnings.add(
                "links to missing records", f"A {tag} line points at {id}, which is not in the file"
            )
    _link(document, drafts, warnings)
    _find_loops(document, warnings)
    document.warnings = warnings.listed()
    return document


def load(path: str | Path) -> Document:
    """Read a GEDCOM file or .gdz archive. Raises OSError when the path cannot be read."""
    return loads(Path(path).read_bytes())
