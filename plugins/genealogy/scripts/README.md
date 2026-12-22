# Gate scripts

The root `README.md` covers what `tree_validate.py`, `privacy_scan.py`, `coverage_check.py`, and
`bundle.py` each check, and how to invoke them. This page covers the contract they share — for
anyone wiring one into a hook or parsing its `--json` output.

## `Issue` is the shared exchange type

`Issue` is declared once, in `tree_validate.py`, as a frozen dataclass with three string fields:
`code`, `path`, and `message`. `privacy_scan.py`, `coverage_check.py`, and `bundle.py` all import
it rather than defining their own, so a single result shape crosses every gate.

`frozen=True` is load-bearing rather than decorative: it makes `Issue` hashable, and
`privacy_scan.py` deduplicates through `sorted(set(issues), key=_issue_sort_key)` at six separate
points. Adding a mutable field, or dropping `frozen`, would break that dedup at runtime rather
than at import.

## `living_text.py` holds the rules for free text

`privacy_scan.py` passes every summary, note, story, title, and citation to `text_findings` in
`living_text.py`, which returns `(code, message)` pairs. Source records skip the living-person
rules, and so do names, places, and dates. IDs, URLs, and other fixed fields keep the plain patterns.

Whether someone counts as living depends on the year, so `scan_tree` takes an optional `today` year
and tests pass one. The limits are constants at the top of the file: a birth 110 years ago, an adult
event 94 years ago, an address or old document 75 years ago. People the tree marks public with a
death event may be named in anyone's story, up to the year they died.

`privacy_scan.py TREE --names` prints every person in public text whom the tree does not prove dead, with
the path and sentence, and exits `0`. It is a list for a person to confirm, not a gate. It matches known
first names, titles, and runs of capitalised words, so it also shows some places and record titles, and
it can miss a lone first name it does not know. A grandchild who shares a dead ancestor's name is listed.

The same flag then prints contact details to confirm: long numbers, card-style codes, address-like
phrases, postcodes, and online handles outside the source records. In a sentence whose years are all 75
or more years old it shows only postcodes and handles, unless the sentence also speaks of today.

When a rule changes, measure both sides: leaks caught, and honest history blocked.

## `import_family.py` turns a file into a project

`import_family.py SOURCE NEW_PROJECT` reads a GEDCOM file (5.5.1 or 7.0, or a ZIP that holds one) or a CSV
table, and creates the project through `initialize` in `init_project.py`. Options: `--start` names the starting
person by name or ID, `--name` sets the title (without it, "The Marrow family" after the starting person, or the
folder name when no family name is known), and `--from-memory` cites a conversation instead of a file.

| File | What it does |
| --- | --- |
| `family_text.py` | Bytes to text, and a written date to the first and last day it can mean |
| `family_gedcom.py` | GEDCOM lines to people, links, and left-out lines |
| `family_table.py` | CSV rows to the same shape |
| `family_private.py` | Contact details, identity numbers, and passwords taken out of every text, by the rules of the privacy scan |
| `family_tree.py` | That shape to a cited tree, impossible facts, next questions, and the two reports |

The bytes decide the encoding, not the label in the file: text that is valid UTF-8 is read as UTF-8 whatever the
header says. Otherwise an ANSEL label is trusted, and anything else falls back to Windows-1252, line by line.

Dates reach the tree in plain English: "about 1950", "between 1947 and 1949". A plain day stays ISO. A double year
such as 1899/00 becomes "1899 or 1900", and a Hebrew or French Republican date becomes the years it can fall in. In both cases, and for
a Julian date, a note keeps the wording of the file, and the check for impossible facts reads that wording.

Every GEDCOM line is either marked as used or listed in `not-brought-over.txt`. A new mapping must call `_take`
only when the text really reaches the tree. A test walks each fixture line by line to check this.

`initialize` takes an optional function that fills the project before it is moved into place. The tree is
validated before that, so a failure at any point leaves no folder behind. The exit status is `1` for a refusal,
with the reason on standard error.

Relationship types written by an import are `parent`, `adoptive-parent`, `step-parent`, `foster-parent`, `spouse`
(the file states a marriage), and `partner` (it does not). `project.start_person` holds the ID of the starting
person, and the validator reports `START_PERSON_NOT_FOUND` when nobody has that ID.

## `public_tree.py` makes the copy that leaves living people out

`bundle.py --leave-out-living` and `privacy_scan.py --leave-out-living` both work on `published_copy(data)`. The
tree itself must pass the validator first. The copy then passes the validator and the privacy scan like any
other tree, with no rule relaxed, and one rule more: `LIVING_PERSON_NAMED` when kept text holds the full name of
someone left out who has no stated death and was not born 110 or more years ago.

- Shown: people marked `public` whose death `proves_death` in `privacy_scan.py` accepts.
- A source whose `supports_people` lists only people left out belongs to them and goes too. A story, photo, or
  link that rests on it loses that citation, and is left out when the rest cannot support it.
- A source that nothing on the page cites is left out.
- An ID that holds a name of someone left out is replaced by a neutral one, like `p-1` or `s-2`.
- `project.start_person` moves to the nearest person shown.
- IDs and photo files whose names hold a word found only in the names of people left out get neutral ones, such as
  `p-1` or `img/photo-1.png`. The person's own file keeps its name. A title of the form "The Marrow family" becomes
  "Family tree" when nobody shown is a Marrow.
- `named_places` finds such words in all other text. `--names --leave-out-living` lists them, and the bundle prints how
  many there are. They do not stop the page, because a surname can also be an ordinary word. A nickname that is
  nowhere in the tree is not found.
- Two people joined only through someone left out are not joined on the page. Nothing says that a person is missing.

Paths in issues point at the person's own tree, not at the copy. `NOBODY_TO_SHOW` means that no death is proved yet.

## `share_privately.py` makes the page for invited people

`share_privately.py PROJECT` checks the page and writes `private-share/`, which holds only settings, the steps, and a
`.gitignore`. `--site` saves the Netlify Project ID, `--look` serves the page on `127.0.0.1`, and `--deploy draft` or
`--deploy live` hands it to the Netlify program. `share_tree.py` holds the parts that tests can import.

- The page is never written into the project. A deploy puts it in a new temporary folder, inside the function in
  `assets/private-share/functions/`, runs the function's own tests, checks that the open part is byte for byte the
  sign-in card, and deletes the folder.
- The function answers only a signed-in person, and only while the site's own settings say that sign-up is closed.
  When it cannot tell, it stays shut.
- The tree must pass the validator and every rule of the privacy scan except the four in `OPEN_WEB_RULES`, which
  decide who may be on the open web.
- `LIVING_BIRTHDAY_SHOWN`: a living person's exact birthday is still in an ID or a file name. In texts it is
  shortened to the year.
- `netlify-identity-widget.js` is Netlify's own file under the MIT licence in `WIDGET-LICENSE`. One thing was changed: the
  decorative heart after "Coded by Netlify" was removed.
- The sign-in card and the family page share one document. The card's script must stay inside its own function, or its
  names collide with the viewer's.

## Read failures arrive as issues, not exceptions

A missing, unreadable, non-UTF-8, or malformed tree does not raise. `tree_validate.py` converts
each case into an ordinary issue — `FILE_NOT_FOUND`, `INVALID_JSON`, `INVALID_ENCODING`, or
`FILE_READ_ERROR` — and reports it in the same list as validation findings. `coverage_check.py`
collapses all four cases into a single `FILE_READ_ERROR`. `bundle.py` catches `OSError` and
`ValueError` from `build_bundle` and reports `BUNDLE_ERROR`.

A hook that inspects only the exit status therefore still fails closed on a broken file, and a
hook that parses `--json` gets one uniform shape either way.

## The bundle refuses a viewer older than the tree

A generated project keeps its own `static/index.html`. `bundle.py` reads the wall statuses that
copy declares in `WALL_STATUS_VALUES` and reports `VIEWER_OUTDATED` at `/walls/<index>/status` for
each wall whose status is not listed. The bundle fails and retires the stale snapshot like any other
gate failure. A viewer with no single recognisable declaration is treated as custom and is not
checked. The fix is the viewer upgrade in the generated project's `README.md`.

## Exit status

`tree_validate.py`, `privacy_scan.py`, and `coverage_check.py` each end with
`return 1 if issues else 0`. `bundle.py` returns `1` when any issue survives and `0` after
printing the written path.

`coverage_check.py` is the one worth knowing about: `coverage_issues` emits
`PERSON_MISSING_STORIES` and `PERSON_MISSING_PHOTOS` for every person lacking them, so a real
project exits `1` as a matter of course. Read that status as "gaps exist", not "the run failed".

The nonzero status is a report of gaps, not a release gate: `SKILL.md` lists `coverage_check.py`
as a non-blocking completeness report while `tree_validate.py` and `privacy_scan.py` are the strict
gates, and `commands/publish.md` blocks publication only on validation, privacy, media-metadata,
rights, or redistribution failures. A caller that wants a hard gate must read the `--json` coverage
ratios and choose its own threshold, because `1` here carries no severity.

## `coverage()` and the `--json` envelope

`coverage(data)` returns a flat dict of seventeen keys: `people`, `stories`, `photos`,
`citations`, `walls`, `claims`, `claims_with_citations`, `uncited_claims`, `people_with_stories`,
`people_with_photos`, `missing_stories`, `missing_photos`, `broken_story_owners`,
`broken_photo_owners`, `citation_coverage`, `story_coverage`, and `photo_coverage`. It never
raises on bad input — a non-dict argument is replaced with `{}`. With `--json`,
`coverage_check.py` prints `{"coverage": {...}, "issues": [...]}` with keys sorted.

Without `--json` it prints the same report for a reader: grouped counts, each coverage share as
"n of m" with a whole percent, the issues, and the closing line "Missing stories and photos are gaps
to report, not publish blockers." The percent never rounds a gap up to 100% or some coverage down to
0%, and a share with nothing to divide prints `No records`. The exit status is the same either way.

`people` counts **distinct string person IDs**, not raw `people` entries — the same identity set
`coverage_issues` reports gaps against. A tree that repeats one ID across two entries, or carries an
entry with no string `id`, therefore cannot report a `missing_stories`/`missing_photos` gap that has
no matching `PERSON_MISSING_STORIES`/`PERSON_MISSING_PHOTOS` issue behind it.

**An empty tree scores a perfect 100% in `--json`.** `citation_coverage`, `story_coverage`, and
`photo_coverage` are each computed as `round(x / n, 4) if n else 1.0`, so a tree with no people
and no claims reports `1.0` on all three — and `coverage_issues` finds nothing to report, so the
script exits `0` as well. Check `people` and `claims` before trusting a ratio.

## `tree_check.py` and `gedcom.py`

`tree_check.py` reads a GEDCOM file, not `data/tree.json`, and is not a gate. It exits `1` when it
lists a doubtful link or could not finish, and `0` otherwise. `--json` prints one entry per
parent link under `findings`, and any `Issue` under `issues`. Text and HTML output join both parents
of one child into a single entry when the reasons are the same, so their counts can be lower.

`p_wrong` orders links well but runs high at the top on trees the checker has not seen. Show people
`verdict` instead.

`gedcom.py` keeps every byte of the input. `Document.to_bytes()` returns the original file unless
`cut_parent` was called, and then only the lines of that link differ. It has no command line.
