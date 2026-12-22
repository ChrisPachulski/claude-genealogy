<h1 align="center">Claude Genealogy</h1>

<p align="center">
  <em>A date without a source is a rumor with a birthday.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-0.6.0-111111?style=flat-square" alt="Version 0.6.0">
  <img src="https://img.shields.io/badge/python-3.11%2B%20·%20stdlib%20only-111111?style=flat-square" alt="Python 3.11+, standard library only">
  <img src="https://img.shields.io/badge/hooks%20·%20agents%20·%20MCP-none-111111?style=flat-square" alt="No hooks, agents, or MCP servers">
  <img src="https://img.shields.io/badge/license-Apache--2.0-111111?style=flat-square" alt="Apache 2.0 license">
</p>

<p align="center">
  <strong>Every claim cited &middot; every living person withheld &middot; every publish gated</strong><br>
  <sub>Evidence-first family history for Claude Code.</sub>
</p>

---

Somewhere in your family tree is a birth date nobody can source. It came from another researcher's
tree, which took it from a third, and somewhere back down that chain a transcription slipped. By the
time it reached you it had the confidence of a fact and the provenance of a rumor. Genealogy's real
failure mode was never the missing record — it's the certain one that was never there.

The second failure is quieter and worse. You publish the tree, and a living cousin's street address
goes with it.

Claude Genealogy is a Claude Code marketplace for evidence-first family-history research. The
`genealogy` plugin keeps conclusions tied to sources, treats relationships as claims that need their
own support, and makes privacy a publication gate rather than an afterthought.

Version `0.6.0` starts a project from a family tree file, a spreadsheet, or a short interview, and opens it
as a family tree chart on a phone or a laptop. It shares a page two ways: with anyone, leaving out every
person whose death no record proves, or only with people you invite. It provides a core genealogy skill,
eight namespaced commands, a checker that finds parent links worth doubting in a tree you already have,
source-specific research recipes, strict evidence and privacy checks that read story text in four
languages, a list of names and contact details to confirm before publishing, and a fictional showcase
archive to try the viewer on. It contains no private family data or credentials and has no enabled hooks.

![The family tree of a fictional sample family. Grandparents stand at the top, parents below them, and children at the bottom. One person is selected, and a card beside the tree shows their dates, their relatives, and how well each link is proved.](docs/viewer.png)

<sub>Rendered from <code>plugins/genealogy/evals/showcase-tree.json</code>. Solid lines rest on original records, dashed lines on copies or indexes, and dash-dot lines are unproven. Every person, record, and citation is invented.</sub>

## Quick start

Run these commands inside Claude Code:

```text
/plugin marketplace add ChrisPachulski/claude-genealogy
/plugin install genealogy@claude-genealogy
/reload-plugins
```

Installed commands resolve bundled scripts and templates through `${CLAUDE_PLUGIN_ROOT}`; they do not
depend on this source checkout. You can also invoke the core router directly with
`/genealogy:genealogy <phase> [arguments]`.

### Start with your own family

Pick what you have. Each way takes one command, typed inside Claude Code, and ends with your family on a page
you can open.

| What you have | What to type |
| --- | --- |
| A tree on a website or in a program | `/genealogy:init ~/Downloads/my-tree.ged` |
| A spreadsheet or a list | `/genealogy:init ~/Downloads/my-family.csv` |
| Only what you remember | `/genealogy:init from memory` |

If you are not sure, type `/genealogy:init` on its own. It asks which of the three you have.

You do not need to know where a file is on your computer. Type `/genealogy:init` and a space, then drag the
file into the window.

**A tree file.** Ancestry, MyHeritage, Findmypast, Geneanet, Gramps, and most other services can save your tree
as a file called a GEDCOM, which ends in `.ged`. [Here is how to get it from each one](plugins/genealogy/skills/genealogy/references/starting-a-project.md#1-getting-a-tree-file-out-of-a-service).
Ancestry sends it inside a `.zip`, which works as it is.

**A spreadsheet.** Put one person on each row, with headings like name, born, died, father, mother, partner, and
notes. Save it as CSV. [The other headings it understands are listed here](plugins/genealogy/skills/genealogy/references/starting-a-project.md#2-spreadsheet-headings).

**Only what you remember.** You are asked one short question at a time, starting with you or a child in your
family. "I don't know" is a normal answer. It becomes a question to look into later.

At the end you see how many people came in, what was left out, anything that cannot be true, and three good
questions to start with. Your own file is not changed, and nothing is sent anywhere.

Three things may surprise you:

- **Everything is marked as unproved.** A tree file or a memory is a claim. A record is what proves it.
- **Everyone is treated as living,** even people your file says have died. That keeps them private until you
  add a record of the death.
- **Two people with the same name stay two people.** The summary lists them so that you can decide.

### Look for wrong parents

`/genealogy:check ~/Downloads/my-tree.ged` lists the parents most worth doubting in a tree file, says why, and names
the record that would settle each one. You can run it before or after you start a project.
[What it finds, and what it misses](#checking-a-tree-you-already-have).

### Look at your family

Claude opens the preview for you and gives you an address for your browser. To open it yourself, use the line
printed at the end of the import. Only your own computer can see the page.

After that, start Claude Code inside the new folder. `/genealogy:research` looks into one question,
`/genealogy:audit` checks the project, and `/genealogy:status` says where you are.

### Share a page

`/genealogy:publish` makes a page for the open web. It shows only people whose death you have a record for.
Everyone else is left out, with everything that belongs only to them, and you see a list of who and why. Your own
tree is not changed. If nobody has such a record yet, it says so, and finding one is the next step.

The same command offers a second choice: **a page only people you invite can open**. It can show everyone,
including the living, with only the year a living person was born. Your relatives sign in with an email address you
invited. This part is optional. It needs a free account at Netlify, Node.js, and Netlify's own program, and it walks
you through each step. You sign in, send the invitations, and approve each deploy yourself.

### Practise on made-up people

`/genealogy:init sample` makes a project with two fictional people, one parent link, and one open question.
Start Claude Code inside the new folder and try:

```text
/genealogy:research How do we know Alex Example was Blair Example's parent? Use only the sample records in data/tree.json.
/genealogy:audit
/genealogy:render
```

The research report gives the answer so far, the strongest citation, what is still open, and one next step. The
audit passes both checks and lists missing stories and photos as gaps.

## What a gate failure looks like

The scanner does not warn. It names the field, the rule, and why, and it exits non-zero:

```console
$ python3 plugins/genealogy/scripts/privacy_scan.py tests/fixtures/living-contact.json
PRIVACY_FINANCIAL /people/0/notes: Possible financial identifier must not be published.
PRIVACY_ID_NUMBER /people/0/notes: Possible identity or account number must not be published.
PRIVACY_LIVING_PERSON /people/0/notes: Possible living person in this text. State their death in the same sentence, or take them out.
PRIVACY_STREET_ADDRESS /people/0/notes: Possible street address must not be published.
PERSON_NOT_PUBLISHABLE /people/0/privacy: Only people explicitly marked public may be published.
PRIVACY_EMAIL /people/0/summary: Possible email address or online handle must not be published.
PRIVACY_PHONE /people/0/summary: Possible phone number must not be published.
MEDIA_EXTERNAL_FORBIDDEN /photos/person-living/0/path: Published photos must use a sanitized local img/ raster derivative.
$ echo $?
1
```

Nothing reaches `publish/` unless this scan prints `Privacy scan passed.` and exits 0. That is
necessary, not sufficient: the strict validator must also pass, and the generated snapshot is scanned
again after it is built.

**Read every summary, note, and story yourself before you publish.** The scan misses some leaks. On
1,252 invented leaks it had not been tuned on, it caught 95 in 100; version 0.3.0 caught 16. It also
stops some harmless text: about 3 in 100 honest notes, and 9 in 100 paragraphs copied from old
histories. When it stops a sentence about someone who has died, state the death in that sentence.

Before it builds anything, `/genealogy:publish` lists the people your text names whom the tree does not
show as dead, plus every long number, address-like phrase, and online handle, and asks you to confirm
each one. You can run the list yourself:

```console
$ python3 plugins/genealogy/scripts/privacy_scan.py plugins/genealogy/evals/showcase-tree.json --names
Names to confirm: 1
Rose
  /stories/person-hester-marrow/0/text: Eighteen years later her granddaughter Rose was baptised from the same address.
Contact details to confirm: 0
```

The scan missed 62 of the 1,252 leaks in that test. Of those, 53 put a name or a contact detail on this
list, including all 20 about living people. The other 9 showed nothing, so still read the text yourself.

## What it enforces

These are deterministic checks in Python, not instructions the model is asked to remember.

- **Every factual claim is cited** — including each person identity and vital event. Identity and event
  sources bind explicitly to the relevant person ID.
- **Relationships are claims too** — an edge needs its own confidence and citations, independently of
  either person's vital facts.
- **Primary means primary** — a primary identity, event, or relationship additionally needs a bound
  original or authoritative source.
- **Absent evidence means living** — a person without affirmative, person-bound evidence of death is
  treated as living, and a hypothesis does not unlock publication.
- **Living people can be left out** — `--leave-out-living` builds the page from a copy without them, their
  links, stories, photos, and sources. IDs and photo files that hold their names are renamed on the page, and
  text with the full name of someone who may be living stops it. Every other place with a word from their names is
  counted and listed for you to read.
- **Stories are read too** — the scan looks inside summaries, notes, and stories for living people,
  phone numbers, addresses, identity numbers, and disguised emails, in English, Polish, French, and
  German. Someone named in a story passes once the text or the tree states their death.
- **Photos carry rights** — globally unique IDs, sanitized local derivatives, and source-backed
  publication rights. External images, embedded metadata, credentials, browser state, and
  machine-local paths fail the publication gate.
- **Gaps stay visible** — coverage is an honest completeness report. Missing stories or photos remain
  gaps and do not become invented material.
- **The snapshot is disposable** — a failed gate retires the previous generated output rather than
  leaving stale public files behind.

## Checking a tree you already have

`/genealogy:check` reads a GEDCOM file from any program and ranks the parent links most worth
doubting. For each one it says why, names a better-fitting family if the tree holds one, counts the
ancestors that hang on it, and names the record that would settle it. It never changes your file, and
can write a corrected copy that keeps everything else byte for byte. The `.zip` from Ancestry works as it is.

The check itself runs on your computer and sends nothing. Claude then reads the findings to explain
them, so the names in those findings reach Claude as anything else in a session does. To keep a tree
entirely to yourself, clone this repository and run the script in a terminal from its folder, naming a
report outside it:

```sh
python3 plugins/genealogy/scripts/tree_check.py /path/to/tree.ged --html /path/to/report.html
```

Share of wrong parent links found in the first 5% of the list, on trees it was not built on:

| Test | `/genealogy:check` | Best free tool tested |
| --- | --- | --- |
| Planted mistakes, nine trees, 6,731 links | 55% | 13% |
| Planted mistakes made another way, six trees, 1,319 links | 58% | 25% |
| Real mistakes, found where published trees disagree, five trees, 135 links | 51% | 20% |

The free tools were gedcom-tools 1.4.1 and, in the first test, Gramps 6.0.8. Random order scores 5%.
Neither tool ranks links itself, so links were ordered by how many of its warnings touched them, using
whichever such order did best for it. Paid sites' own checkers were not tested.
Several trees appear in more than one test, with different mistakes. Most of the real mistakes were
judged by one reviewer without opening a source. The test trees lean towards European nobility. The
checker's settings were fitted on five other trees: one of European royalty, one of US presidents, the
Gramps example tree, and two invented parishes. Some royal people appear in both the fitting trees
and the test trees, compiled separately in most cases.

A real tree of 203,154 people takes about a minute on four processors. Windows uses one
processor and takes longer. Very large trees merged from many
sources give long lists, so work from the top.

A flagged link is a reason to look for a record, not proof of a mistake. Among the real mistakes, the
first 5% of the list held 91% of those whose dates are impossible and 31% of those whose dates fit. In
the first test, planted mistakes were 52% of the links marked "Check first", 15% of "Doubtful", and 6%
of "Worth a look". A mistake that fits the dates, places, and names around it can leave no trace, so an
unflagged link is not thereby proved.

## What the workflow asks of you

Research here is deliberately not fully automated. Across the eight source recipes, ten of the
sixteen access declarations are `interactive` — the search is one you run yourself.

- **An ordinary browser** — the web ladder is public fetch or official API first, then an ordinary
  browser for client-rendered pages. Geneteka returns `TOOLING-GATED` with the prepared query rather
  than guessing when the environment cannot render its form.
- **Searches you run by hand** — FreeREG is a required interactive handoff: you perform the search
  and return the fields. An unrun search is never reported as exhausted.
- **Consent you give yourself** — the Arolsen person search exposes sensitive personal data about
  people persecuted by National Socialism and is gated behind an explicit consent declaration. The
  workflow gives you the URL and the fields; it will not click through the prompt for you.
- **No credential handling, ever** — the workflow never collects, stores, or replays credentials,
  cookies, browser profiles, or session tokens, for any source.

> [!IMPORTANT]
> **Eight sources have recipes. Others are listed but not enabled.** A recipe is what lets the
> workflow bound a search, verify it, and register it as exhausted. Commercial platforms
> (newspapers.com, Geneanet, MyHeritage, FindMyPast, Ancestry) are modelled — access class
> `subscription`, wall verdict `SUBSCRIPTION-REQUIRED`, evidence rules per surface — but get **no
> recipe by design**: they refuse automated clients, and that refusal is respected rather than
> worked around. Free sources still awaiting a recipe (FamilySearch and others) are listed the same
> way. See [known sources without a recipe](plugins/genealogy/skills/genealogy/references/source-menu.md#known-sources-without-a-recipe).

## Commands

| Command | Purpose |
| --- | --- |
| `/genealogy:init` | Start a project from a tree file, a spreadsheet, or what you remember. |
| `/genealogy:research` | Investigate a person, place, relationship, or record question. |
| `/genealogy:pull` | Bring source material into the evidence workflow with provenance intact. |
| `/genealogy:check` | Find the parent links that are probably wrong in a GEDCOM file from any program. |
| `/genealogy:audit` | Check identities, claims, citations, conflicts, and privacy risks. |
| `/genealogy:render` | Prepare or inspect a family-tree viewer from validated public data. |
| `/genealogy:publish` | Run evidence and privacy gates before preparing public output. |
| `/genealogy:status` | Summarize progress, gaps, conflicts, walls, and next actions. |

## How it works

The core skill routes each command through one evidence model in which people keep stable IDs,
conflicts and negative searches stay visible, and work that runs out of records is recorded as a
research wall — an honest dead end, not a guess.

Source recipes cover official public archives, Geneteka, Metryki and Skanoteka, Provincial Archives
of New Brunswick, FreeREG, INSEE deaths, Arolsen Archives, and Internet Archive. Each recipe records
the source's actual query limits and verification path. Research waves use anchors, collateral
research on friends, associates, and neighbors (the FAN principle), migration inversion, new record
classes, and a do-not-re-grind registry so an exhausted
bounded search is not repeated without a new identifier.

The generated project separates private research and canonical tree data from generic viewer code.
Its `PRODUCT.md` describes the product and accessibility boundary, while the `DESIGN.md` design seed
defines “Daylight Register”: a quiet conservation-light-table style with system type, visible
evidence seams, color-independent confidence patterns, restrained archival green and cobalt, no
network fonts, and no sepia, glass, gradients, or family-specific decoration. `static/index.html`
is a single self-contained viewer. It opens on the family tree. Tap a person to see their card, then
tap a parent, partner, or child on the card to move the tree to them. Tap a line to see the sources
behind that link. The people, relationships, sources, and open questions each have their own list.
Selecting a person, claim, or source puts it in the address (`#person/ID`, `#relationship/ID`,
`#source/ID`), so a record can be linked to and the Back button retraces the path. `serve.py` provides a narrow loopback preview of the working tree,
and the publisher embeds validated public JSON into a standalone `publish/index.html`. The page
footer says which of the two you are looking at.

The working-to-public path is intentionally narrow:

```text
research/ + data/tree.json
          -> strict tree and privacy validation
          -> coverage report
          -> disposable publish/index.html
          -> exact generated-snapshot privacy rescan
```

Run the tools from this repository, substituting the generated project directory for `PROJECT_ROOT`:

```sh
python3 plugins/genealogy/scripts/import_family.py SOURCE_FILE PROJECT_ROOT
python3 plugins/genealogy/scripts/tree_validate.py PROJECT_ROOT/data/tree.json
python3 plugins/genealogy/scripts/privacy_scan.py PROJECT_ROOT/data/tree.json
python3 plugins/genealogy/scripts/coverage_check.py PROJECT_ROOT/data/tree.json --json
python3 plugins/genealogy/scripts/bundle.py PROJECT_ROOT --output PROJECT_ROOT/publish/index.html
python3 plugins/genealogy/scripts/privacy_scan.py PROJECT_ROOT/data/tree.json --publish-dir PROJECT_ROOT/publish
```

Add `--leave-out-living` to the bundle and to both privacy scans to publish only people whose death is proved.
Without it, one living person stops the page.

Validation and privacy are release gates; coverage is a report. The bundle accepts only an exact
`PROJECT_ROOT/publish/index.html` target, copies referenced safe raster media for explicitly public
people, and removes a stale generated snapshot when a gate fails. Run the privacy scan without
`--publish-dir` before the first bundle; the final command rescans the exact generated snapshot after
it exists.

## Trust boundary

Claude Code plugins are trusted components. Review this repository before installing it and review any proposed command before execution.

- Skills and commands are behavioral instructions, not a capability sandbox. The deterministic
  validators constrain the tree and generated publication artifact; they do not prove which sites
  or tools the model accessed while researching. When a source or tool prohibition needs technical
  enforcement, use least-privilege Claude Code permissions, an isolated workspace, and operating
  system or network controls that expose only the approved tools and destinations.
- This release ships prompt-based skills and commands with Python standard-library validators and a bundler. It has no enabled hooks and requests no credentials. Example hooks under `plugins/genealogy/hooks/examples/` are opt-in documentation only.
- DNA work, offline correspondence, and living-relative social research are not performed by default. They stay disabled unless the user explicitly enables that activity for the current run.
- `research/`, `data/`, and `.planning/` are private working areas. Only generated `publish/` content is eligible for
  deployment to the open web. The page for invited people goes out only through `share_privately.py`, which never
  writes it into the project and opens it only to a signed-in person while registration is set to Invite only.
  Contact details, identity numbers, credentials, and machine paths stop it.
- GEDCOM import is supported, for versions 5.5.1 and 7.0. Everything it brings in stays an unproved lead. A project
  cannot be exported to GEDCOM; `/genealogy:check` can only save a copy of the file you gave it with chosen links cut. Photos and records attached to a tree on a website do not come with the file.

## Generated publish directory

`publish/` is wholly tool-owned, disposable generated output. The publisher may remove or replace
every regular `index.html` and raster image there, including manually added rasters, because they
are presumed generated. Nonallowlisted files and symlinks are preserved, reported, and block a
publish rather than being followed or silently deleted.

Do not keep hand-authored material in `publish/`, and add `publish/` to the generated project's
`.gitignore`. Deploy only a freshly validated snapshot.

## Documentation

The README is the gateway; the depth lives beside the code it describes.

| Document | What it covers |
| --- | --- |
| [`skills/genealogy/SKILL.md`](plugins/genealogy/skills/genealogy/SKILL.md) | The core router, phase model, working documents, and the shape of each report |
| [`references/`](plugins/genealogy/skills/genealogy/references/) | Audit protocols, citation standard, confidence taxonomy, evidence rules, identity resolution, source menu, viewer, browser handoff |
| [`references/recipes/`](plugins/genealogy/skills/genealogy/references/recipes/) | Eight source-specific research recipes with their real query limits |
| [`scripts/README.md`](plugins/genealogy/scripts/README.md) | The contract the gate scripts share: `Issue`, exit status, and the `--json` envelope |
| [`repo-template/README.md`](plugins/genealogy/assets/repo-template/README.md) | The generated project: working boundary, preview server rules, viewer upgrade and customization |
| [`repo-template/DESIGN.md`](plugins/genealogy/assets/repo-template/DESIGN.md) | The “Daylight Register” design seed |
| [`evals/README.md`](plugins/genealogy/evals/README.md) | Regression fixtures that lock down safety failures, and the fictional showcase archive |
| [`hooks/examples/README.md`](plugins/genealogy/hooks/examples/README.md) | Opt-in Stop and pre-commit hook examples, disabled by default |

<details>
<summary><strong>Runtime and architecture</strong></summary>

The runtime dependency is Claude Code plus Python 3.11+. The non-overwriting initializer, importer, validator,
privacy scanner, coverage checker, bundler, and loopback-only local preview server use the Python
standard library only; there is no package installation or service required. The plugin itself is
prompt-based and contains no MCP servers or agents.

Node.js and Playwright are optional development verification aids, not runtime
dependencies. The one exception is the optional page for invited people, which needs Node.js, the Netlify CLI,
and a Netlify account. It uses Netlify's MIT-licensed sign-in widget, which is included. An ordinary browser is a different matter: it is rung two of the research web ladder,
not an optional extra. Authentication remains an interactive user boundary, not an automation
capability.

</details>

<details>
<summary><strong>Development and verification</strong></summary>

Run the standard-library test suite and validate both marketplace surfaces from the repository root:

```sh
python3 -m unittest discover -s tests -v
claude plugin validate .
claude plugin validate plugins/genealogy
```

Inspect a clean local component inventory without loading user configuration:

```sh
claude --bare --plugin-dir plugins/genealogy plugin details genealogy
```

The expected `0.6.0` inventory is the core `genealogy` skill plus `audit`, `check`, `init`, `publish`, `pull`,
`render`, `research`, and `status`, with zero agents, hooks, or MCP servers. Browser, Node.js, and
Playwright checks belong to development verification only.

If Playwright is unavailable, walk the viewer by hand, and do not treat the walk as an automated
pass. Initialize a scratch project, copy `plugins/genealogy/evals/showcase-tree.json` over its
`data/tree.json`, bundle it, and open the generated `publish/index.html` directly in a browser.
The snapshot embeds its tree, so it needs no server, and its footer calls it a generated snapshot.
`serve.py` previews the working project rather than the bundle, deliberately exposes `data/tree.json`
on loopback, and its footer calls the page a working preview of private data.

Start with the tree. Tap a person, then follow the links on their card to a parent, a partner, and a
child. Tap a line and open one of its sources. Tap a "Parent unknown" label and follow it to its open
question. Drag, pinch, double-tap, use the wheel, and press the plus, minus, Start, and Whole tree
buttons. With the keyboard, Tab to the tree, use the arrow keys to move between relatives, press Enter
to open a card, and press Escape to close it. Then open the People list, select a person, and follow a
citation to its entry in the source list and back. Repeat with the people filter hiding the person a
link leads to (following the link reveals them), on a phone-sized screen, and at 200% zoom on a short
display, where nothing should clip. Print with two different selections and confirm the printed
register does not change. Finally, check the browser console for errors and confirm
`publish/` holds only the generated `index.html` and any cleared raster media — never the private
source tree.

</details>

## License

The marketplace and plugin are licensed under the [Apache License 2.0](LICENSE); a complete copy is
also packaged at `plugins/genealogy/LICENSE`. Every generic file in the bundled project scaffold
under `plugins/genealogy/assets/repo-template/` is offered under the MIT License in
`TEMPLATE-LICENSE`; the complete notice also remains embedded in standalone generated HTML. User
data and media retain their own rights.
