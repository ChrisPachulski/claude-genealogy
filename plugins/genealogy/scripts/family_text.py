#!/usr/bin/env python3
"""Turn the bytes of a family file into text, and a written date into the days it can mean."""

from __future__ import annotations

###############
# Imports and constants
###############

import calendar
import re
import unicodedata

Day = tuple[int, int, int]
FAMILY_TITLE = re.compile(r"The (.+) family")  # the title an import writes; a published copy may have to replace it

BYTE_ORDER_MARKS = (
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)
NAMED_ENCODINGS = {
    "ANSI": "cp1252",
    "WINDOWS": "cp1252",
    "IBM WINDOWS": "cp1252",
    "LATIN1": "cp1252",
    "MACINTOSH": "mac_roman",
    "MAC": "mac_roman",
    "IBMPC": "cp437",
    "IBM-PC": "cp437",
    "IBM": "cp437",
    "IBM DOS": "cp850",
    "MSDOS": "cp850",
}
NUMBERED_WINDOWS = re.compile(r"(?:CP|WINDOWS|ANSI)[-_ ]?(125\d)$")
SPLIT_LETTER = re.compile(rb"([\xc2-\xf4][\x80-\xbf]*)((?:\r\n|\r|\n)[ \t]*\d+ CONC )([\x80-\xbf]+)")
BYTE_LINE = re.compile(rb"[^\r\n]*(?:\r\n|\r|\n)?")
UNREADABLE = chr(0xFFFD)

# ANSEL (ANSI Z39.47) byte to Unicode, from GEDCOM 5.5.1 appendix C and the Library of Congress table.
ANSEL_LETTERS = {
    0xA1: 0x0141, 0xA2: 0x00D8, 0xA3: 0x0110, 0xA4: 0x00DE, 0xA5: 0x00C6, 0xA6: 0x0152, 0xA7: 0x02B9,
    0xA8: 0x00B7, 0xA9: 0x266D, 0xAA: 0x00AE, 0xAB: 0x00B1, 0xAC: 0x01A0, 0xAD: 0x01AF, 0xAE: 0x02BC,
    0xB0: 0x02BB, 0xB1: 0x0142, 0xB2: 0x00F8, 0xB3: 0x0111, 0xB4: 0x00FE, 0xB5: 0x00E6, 0xB6: 0x0153,
    0xB7: 0x02BA, 0xB8: 0x0131, 0xB9: 0x00A3, 0xBA: 0x00F0, 0xBC: 0x01A1, 0xBD: 0x01B0, 0xC0: 0x00B0,
    0xC1: 0x2113, 0xC2: 0x2117, 0xC3: 0x00A9, 0xC4: 0x266F, 0xC5: 0x00BF, 0xC6: 0x00A1, 0xC7: 0x00DF,
    0xC8: 0x20AC, 0xCF: 0x00DF,
}
ANSEL_MARKS = {
    0xE0: 0x0309, 0xE1: 0x0300, 0xE2: 0x0301, 0xE3: 0x0302, 0xE4: 0x0303, 0xE5: 0x0304, 0xE6: 0x0306,
    0xE7: 0x0307, 0xE8: 0x0308, 0xE9: 0x030C, 0xEA: 0x030A, 0xEB: 0x0361, 0xED: 0x0315, 0xEE: 0x030B,
    0xEF: 0x0310, 0xF0: 0x0327, 0xF1: 0x0328, 0xF2: 0x0323, 0xF3: 0x0324, 0xF4: 0x0325, 0xF5: 0x0333,
    0xF6: 0x0332, 0xF7: 0x0326, 0xF8: 0x031C, 0xF9: 0x032E, 0xFA: 0x0360, 0xFE: 0x0313,
}
ANSEL_SECOND_HALVES = {0xEC, 0xFB}  # the first half already covers both letters
ANSEL_RUN = re.compile("([\xe0-\xfe]+)([^\xe0-\xfe\r\n])|([\x80-\xff])")

EARLIEST: Day = (0, 1, 1)
LATEST: Day = (9999, 12, 31)
ROUGH_YEARS = 5
MONTHS = {name.upper(): number for number, name in enumerate(calendar.month_abbr) if name}
MONTH_WORD = (
    r"(JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUNE?|JULY?|AUG(?:UST)?|SEP(?:T|TEMBER)?"
    r"|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?)\b\.?"
)
YEAR = r"(\d{4})(?:/(\d{4}|\d{2}|\d))?(?!\d)"
ISO_DAY = re.compile(r"(?<!\d)(\d{4})-(\d{2})(?:-(\d{2}))?(?!\d)")
DAY_MONTH_YEAR = re.compile(rf"(?:(?<!\d)(\d{{1,2}})(?:ST|ND|RD|TH)?[ .-]+)?(?:OF )?\b{MONTH_WORD},?[ -]+{YEAR}")
MONTH_DAY_YEAR = re.compile(rf"\b{MONTH_WORD} (\d{{1,2}})(?:ST|ND|RD|TH)?,? {YEAR}")
DECADE = re.compile(r"(?<!\d)(\d{3})0'?S\b")
BARE_YEAR = re.compile(rf"(?<!\d){YEAR}")
YEAR_SHIFTS = (("HEBREW", -3761, -3760), ("FRENCH", 1791, 1792))
BEFORE_CHRIST = re.compile(r"\bB\. ?C\.|\bBCE?\b")
OPEN_START = re.compile(r"\b(?:BEF|BEFORE|TO|UNTIL|BY)\b|<")
OPEN_END = re.compile(r"\b(?:AFT|AFTER|FROM|SINCE)\b|>")
ROUGH = re.compile(
    r"\b(?:ABT|ABOUT|EST|ESTIMATED|CAL|CIRCA|CA|C|AROUND|ROUGHLY|APPROX\w*|MAYBE|PERHAPS|PROBABLY|POSSIBLY"
    r"|LIKELY|OR SO|NOT SURE|I THINK|INT|SAY|MID|EARLY|LATE)\b|[~?]"
)
ROUGH_PREFIX = re.compile(r"\bC\.?(?=\d{4})")
CALENDAR_CODE = re.compile(r"@#D(GREGORIAN|JULIAN|HEBREW|FRENCH R|ROMAN|UNKNOWN)@ *", re.IGNORECASE)
CALENDAR_WORDS = {"GREGORIAN": "", "FRENCH R": "French Republican ", "UNKNOWN": "Unknown calendar "}
FRENCH_YEAR = re.compile(r"(?:FRENCH.*|VEND|BRUM|FRIM|NIVO|PLUV|VENT|GERM|FLOR|PRAI|MESS|THER|FRUC|COMP) (\d{1,2})$")
MONTH_CODE = r"(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)"
PLAIN_DATE = re.compile(rf"(?:(\d{{1,2}}) )?{MONTH_CODE} (\d{{4}})", re.IGNORECASE)
CODED_DAY = re.compile(
    rf"(?:(JULIAN|ROMAN|UNKNOWN) (?:CALENDAR )?)?(?:(?:(\d{{1,2}}) )?{MONTH_CODE}\.? )?"
    r"(\d{3,4}(?:/\d{1,4})?)( ?B\.? ?C\.?)?",
    re.IGNORECASE,
)
CODED_SPAN = re.compile(r"(BET|FROM)\.? (.+?) (AND|TO) (.+)", re.IGNORECASE)
CODED_WORD = re.compile(r"(ABT|EST|CAL|BEF|AFT|INT|FROM|TO)\.? (.+)", re.IGNORECASE)
PLAIN_WORDS = {"ABT": "about", "EST": "about", "CAL": "about", "INT": "about", "BEF": "before", "AFT": "after",
               "FROM": "from", "TO": "until"}
ALSO_ENGLISH = {"INT", "FROM", "TO"}  # changed only in front of a date, because they also start ordinary answers
PHRASE = re.compile(r"(.*?)( \(.*\))", re.DOTALL)
TWO_YEARS = re.compile(r"(?<![\d/])(\d{4})/(\d{4}|\d{1,2})(?![\d/])")
EITHER_YEAR = re.compile(r"(?<!\d)(\d{4}) OR (\d{4})(?!\d)")
OTHER_YEARS = re.compile(r"\b(?:HEBREW|FRENCH REPUBLICAN)\b", re.IGNORECASE)  # calendars that count years differently

###############
# Bytes to text
###############


def _ansel_letter(match: re.Match[str]) -> str:
    """Decode one ANSEL letter, moving accents from before it to after it."""
    if match[3]:
        code = ord(match[3])
        return "" if code in ANSEL_SECOND_HALVES else chr((ANSEL_LETTERS | ANSEL_MARKS).get(code, 0xFFFD))
    marks = [ord(mark) for mark in match[1] if ord(mark) not in ANSEL_SECOND_HALVES]
    letter = chr(ANSEL_LETTERS.get(ord(match[2]), ord(match[2])))
    return letter + "".join(chr(ANSEL_MARKS.get(mark, 0xFFFD)) for mark in marks)


def decode_ansel(data: bytes) -> str:
    """Decode ANSEL, the accent-first letters of older family tree files."""
    return unicodedata.normalize("NFC", ANSEL_RUN.sub(_ansel_letter, data.decode("latin-1")))


def _decode_line(line: bytes) -> str:
    """Read one line as UTF-8, or as Windows-1252 when it is not UTF-8."""
    try:
        return line.decode("utf-8")
    except UnicodeDecodeError:
        return line.decode("cp1252", errors="replace")


def _codec(declared: str) -> str | None:
    """Return the Python codec for an encoding named in a file header."""
    numbered = NUMBERED_WINDOWS.match(declared)
    return f"cp{numbered[1]}" if numbered else NAMED_ENCODINGS.get(declared)


def decode_text(data: bytes, declared: str = "") -> tuple[str, str]:
    """Return the text and the encoding used, trusting the bytes over the label."""
    for mark, codec in BYTE_ORDER_MARKS:
        if data.startswith(mark):
            if codec == "utf-8":
                break
            return data[len(mark):].decode(codec, errors="replace"), "UTF-16"
    body = data.removeprefix(BYTE_ORDER_MARKS[0][0])
    if body[1:2] == b"\x00" or body[:1] == b"\x00":
        codec = "utf-16-le" if body[1:2] == b"\x00" else "utf-16-be"
        return body.decode(codec, errors="replace"), "UTF-16"
    for candidate in (body, SPLIT_LETTER.sub(rb"\1\3\2", body)):
        try:
            return candidate.decode("utf-8"), "ASCII" if candidate.isascii() else "UTF-8"
        except UnicodeDecodeError:
            continue
    label = declared.strip().upper()
    if label == "ANSEL":
        return decode_ansel(body), "ANSEL"
    codec = _codec(label)
    if codec and codec != "cp1252":
        return body.decode(codec, errors="replace"), codec
    return "".join(_decode_line(line) for line in BYTE_LINE.findall(body)), "Windows-1252"


###############
# Written dates
###############


def _calendar_word(match: re.Match[str]) -> str:
    """Name the calendar that a GEDCOM code such as @#DJULIAN@ stands for."""
    code = match[1].upper()
    return CALENDAR_WORDS.get(code, code.capitalize() + " ")


def plain_calendar(text: str) -> str:
    """Return a date as written, with a calendar code replaced by the calendar's name."""
    return CALENDAR_CODE.sub(_calendar_word, text).strip()


def _coded_day(text: str) -> str | None:
    """Write one date such as 30 JAN 1899 as 30 January 1899, or return None when it is not written in codes."""
    match = CODED_DAY.fullmatch(text.strip())
    if not match:
        return None
    named, day, month, year, before = match.groups()
    words = [str(int(day)) if day else "", calendar.month_name[MONTHS[month.upper()]] if month else "", year]
    told = " ".join(word for word in words if word) + (" B.C." if before else "")
    return f"{told} ({named.capitalize()} calendar)" if named else told


def plain_words(text: str) -> str:
    """Write the date codes of a tree file in plain English; leave any other wording as it is."""
    text = plain_calendar(text)
    phrase = PHRASE.fullmatch(text)
    if phrase and phrase[1]:
        return plain_words(phrase[1]) + phrase[2]
    span = CODED_SPAN.fullmatch(text)
    if span and (span[1].upper(), span[3].upper()) in {("BET", "AND"), ("FROM", "TO")}:
        first, last = _coded_day(span[2]), _coded_day(span[4])
        if span[1].upper() == "BET":
            return f"between {first or span[2]} and {last or span[4]}"
        return f"from {first} to {last}" if first and last else text
    coded = CODED_WORD.fullmatch(text)
    if coded:
        code, told = coded[1].upper(), _coded_day(coded[2])
        return f"{PLAIN_WORDS[code]} {told or coded[2]}" if told or code not in ALSO_ENGLISH else text
    return _coded_day(text) or text


def _both_years(match: re.Match[str]) -> str:
    """Write a double year such as 1899/00 as 1899 or 1900, or return the text as it was."""
    second = str(int(match[1]) + 1)
    return f"{match[1]} or {second}" if second.endswith(match[2]) else match[0]


def one_calendar(text: str) -> str:
    """Write a date in plain English, with both years of a double year, and years counted another way turned into ours."""
    named = plain_calendar(text)
    span = date_span(named) if OTHER_YEARS.search(named) else None
    if span is None:
        return TWO_YEARS.sub(_both_years, plain_words(named))
    if span[0] == EARLIEST:
        return f"before {span[1][0]}"
    return f"after {span[0][0]}" if span[1] == LATEST else f"between {span[0][0]} and {span[1][0]}"


def is_simplified(text: str) -> bool:
    """Say whether one_calendar says less than the file does, so that the file's own wording must be kept."""
    named = plain_calendar(text)
    return named != CALENDAR_CODE.sub("", text).strip() or TWO_YEARS.sub(_both_years, named) != named


def tidy_date(text: str) -> str:
    """Write a plain day or month and year as ISO, and every other date in plain English."""
    match = PLAIN_DATE.fullmatch(plain_calendar(text))
    if match:
        day, month, year = match[1], MONTHS[match[2].upper()], int(match[3])
        if day is None:
            return f"{year:04d}-{month:02d}"
        if year >= 1 and 1 <= int(day) <= calendar.monthrange(year, month)[1]:
            return f"{year:04d}-{month:02d}-{int(day):02d}"
    return one_calendar(text)


def _span(year: int, month: int = 0, day: int = 0) -> tuple[Day, Day]:
    """Return the first and last day of a year, a month, or a day."""
    if not 1 <= month <= 12:
        return (year, 1, 1), (year, 12, 31)
    if not 1 <= day <= 31:
        return (year, month, 1), (year, month, 31)
    return (year, month, day), (year, month, day)


def _year_span(year: str, other: str | None, month: str = "", day: str | None = None) -> tuple[Day, Day]:
    """Return the span of a year that may be written with two numbers, such as 1699/00."""
    first = _span(int(year), MONTHS.get(month[:3], 0), int(day or 0))
    if not other:
        return first
    follows = int(year) + 1
    second = int(other) if len(other) == 4 else follows if str(follows).endswith(other) else int(year)
    return first[0], (max(second, int(year)), *first[1][1:])


def _iso_span(year: int, month: int, day: int) -> tuple[Day, Day]:
    """Return the span of an ISO date, reading 1850-60 as the years 1850 to 1860."""
    ends = year // 100 * 100 + month
    return ((year, 1, 1), (ends, 12, 31)) if not day and month > 12 and ends > year else _span(year, month, day)


def date_span(text: str) -> tuple[Day, Day] | None:
    """Return the first and last day a written date can mean, or None when it gives no clear year."""
    words = " ".join(text.upper().replace("@#D", " ").replace("@", " ").split())
    words = EITHER_YEAR.sub(lambda years: f"{years[1]}/{years[2]}" if int(years[2]) == int(years[1]) + 1 else years[0], words)
    if BEFORE_CHRIST.search(words):
        return None
    republican = FRENCH_YEAR.search(words)
    if republican:
        return (int(republican[1]) + 1791, 1, 1), (int(republican[1]) + 1792, 12, 31)
    outside = re.sub(r"\([^)]*\)", " ", words)
    words = outside if BARE_YEAR.search(outside) or ISO_DAY.search(outside) else words
    spans: list[tuple[Day, Day]] = []
    for pattern in (ISO_DAY, MONTH_DAY_YEAR, DAY_MONTH_YEAR, DECADE, BARE_YEAR):
        for match in pattern.finditer(words):
            if pattern is ISO_DAY:
                spans.append(_iso_span(int(match[1]), int(match[2]), int(match[3] or 0)))
            elif pattern is MONTH_DAY_YEAR:
                spans.append(_year_span(match[3], match[4], match[1], match[2]))
            elif pattern is DAY_MONTH_YEAR:
                spans.append(_year_span(match[3], match[4], match[2], match[1]))
            elif pattern is DECADE:
                spans.append(((int(match[1]) * 10, 1, 1), (int(match[1]) * 10 + 9, 12, 31)))
            else:
                spans.append(_year_span(match[1], match[2]))
        words = pattern.sub(" ; ", words)
    if not spans:
        return None
    first, last = min(span[0] for span in spans), max(span[1] for span in spans)
    for name, low, high in YEAR_SHIFTS:
        if name in text.upper():
            first, last = (first[0] + low, 1, 1), (last[0] + high, 12, 31)
    if ROUGH.search(words) or ROUGH_PREFIX.search(text.upper()):
        first, last = (first[0] - ROUGH_YEARS, 1, 1), (last[0] + ROUGH_YEARS, 12, 31)
    if len(spans) == 1:
        first = EARLIEST if OPEN_START.search(words) else first
        last = LATEST if OPEN_END.search(words) else last
    return first, last
