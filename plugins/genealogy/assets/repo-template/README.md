# Family archive workspace

This scaffold separates private research from the small, generated surface that may be shared.
`research/`, `data/tree.json`, `.planning/`, and local machine or browser state are private working
material. `publish/` is wholly tool-owned, disposable output: never edit it by hand, and deploy only
a freshly validated `publish/` snapshot.

Every generic file in this scaffold (`assets/repo-template/`) is offered under the MIT License in
`TEMPLATE-LICENSE`; the complete notice is also retained inside every standalone generated
`index.html`. Family data, source material, and media keep their own rights and are not relicensed by
the scaffold.

## Start locally

Most projects begin with `/genealogy:init` in Claude Code, which offers three ways in:

| What you have | What to type |
| --- | --- |
| A tree on a website or in a program | `/genealogy:init ~/Downloads/my-tree.ged` |
| A spreadsheet or a list | `/genealogy:init ~/Downloads/my-family.csv` |
| Only what you remember | `/genealogy:init from memory` |

If your project began that way, your family is already in `data/tree.json`. Open `research/imported/` to find:

- `import-summary.txt`: what came in, anything that cannot be true, and every open question;
- `not-brought-over.txt`: what was left out, with line numbers;
- your own file, unchanged.

Every imported person and link is marked `hypothesis`, and everyone is marked `living`, until you add a record.
You do not need to edit `data/tree.json` by hand. Tell Claude what you found, or use `/genealogy:pull`.

If the project holds Alex and Blair Example, it is the practice sample. Those two people are made up.

1. Six working-document templates are in `.planning/`; `RESUME-HERE.md` is where the next session picks up.
2. Keep original media under private research storage, never in a deployable path. Put only sanitized
   publication derivatives in `img/`, reference them as `img/name.png`, and record an explicit
   `publication_rights` status, basis, and supporting source for every cleared photo. Remove EXIF,
   IPTC, XMP, comments, location, device, and contact metadata before use; the publisher rejects
   metadata-bearing files rather than stripping originals silently. External photo URLs are not
   publishable.
3. Run `/genealogy:audit`, then `/genealogy:render`. After an import the privacy scan lists everyone as not
   publishable. That is expected, and it does not stop the preview.
4. Preview on the loopback interface with `python3 serve.py` and open the printed address.

The preview server binds only to `127.0.0.1` and exposes only `/`, `/data/tree.json`, and safe raster
files under `/img/`. It is a local inspection tool, not a production server. `MACHINE.example.md` documents optional local
conventions; copy it to `MACHINE.md`, which remains private.

### Preview server rules

Three of the preview server's rules will look like bugs if you meet them without warning.

**Use the printed address exactly.** `ArchiveRequestHandler` compares the request's `Host` header against
`127.0.0.1:<port>` and answers anything else with `400` and an empty body. `http://localhost:8000`
sends a different `Host` string, so it fails even though it reaches the same socket.

**Port 80 is refused.** `make_server` raises `ValueError` for a non-loopback host, for a port
outside `0`–`65535`, and specifically for port `80` — browsers omit the default port from `Host`,
which the check above would then reject. `serve.py --port` defaults to `8000`.

**Each route is checked on disk, not just by name.** `/img/<name>` serves a file only if its
suffix is `.gif`, `.jpeg`, `.jpg`, `.png`, or `.webp` *and* its leading bytes match that format's
signature. A symlink at any segment of the path resolves to `404`, as does any segment that is
empty, `.`, `..`, or dot-prefixed.

Every response carries a fixed `Content-Security-Policy` plus `X-Content-Type-Options: nosniff`,
`Referrer-Policy: no-referrer`, `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy`, and
`Cache-Control: no-store`. Request logging is silenced, so a quiet terminal does not mean the
server is idle. The root it serves is the directory containing `serve.py`.

`/data/tree.json` is served for one reader: you, previewing your own working tree. The route exists
only on the loopback preview and is not part of `publish/`; a published snapshot embeds its validated
public tree instead. While the server runs, any program on this machine that can reach
`127.0.0.1` can read that file, so stop the server when you finish. The page footer says "Working
preview of private data. Not cleared for publication." for as long as the tree comes from this route.

## Working boundary

| Area | Purpose | Public? |
| --- | --- | --- |
| `research/` | Source captures, transcriptions, correspondence, and negative searches | No |
| `data/tree.json` | Canonical evidence-bearing working tree | No |
| `.planning/` | Plans, agent handoffs, and resume state | No |
| `static/` | Generic viewer code and customization defaults | Code only |
| `img/` | Ignored, sanitized local publication derivatives; originals stay elsewhere | Private until the bundle verifies and copies cleared media |
| `publish/` | Generated, privacy-cleared standalone viewer | Yes, after explicit review |
| `private-share/` | Settings and steps for the optional page that only invited people can open; it holds no family data | No |

The publisher validates the strict tree, checks every identity and claim citation, explicit source
bindings, direct original/authoritative support for primary identities, events, and relationships,
affirmative person-bound death evidence, photo rights, embedded metadata, and privacy. It copies only
referenced sanitized local raster derivatives and replaces the entire disposable snapshot. A failed
gate retires prior generated output so stale public files cannot be mistaken for current results.

## Upgrade the viewer

This project keeps its own copy of the viewer in `static/index.html`, and a plugin update does not
change it. A copy from an older plugin release can reject a tree the current validator accepts: a
research wall with status `SUBSCRIPTION-REQUIRED` makes it show "Could not load archive." instead of
the tree.

The signal is `VIEWER_OUTDATED`. The publisher reads the wall statuses this copy declares and
refuses to bundle a tree that uses one it does not list, so the vocabulary of the tree has outgrown
the viewer. A custom viewer with no recognisable declaration is not checked. `/genealogy:render`
also compares this copy with the bundled one and offers the upgrade when they differ outside the
`genealogy-viewer-config` block. To upgrade without losing anything:

1. Copy `static/index.html` to a name that does not exist yet, for example
   `static/index.before-upgrade.html`.
2. Copy the installed plugin's `assets/repo-template/static/index.html` to `static/index.html`.
3. Carry the `genealogy-viewer-config` block across from the saved copy.
4. Run `/genealogy:render` again. Delete the saved copy once the new viewer shows the tree.

`serve.py` and `data/tree.schema.json` are project copies too and can be compared the same way. No
script reads the schema file; it is reference material.

## Customize without family-specific code

Edit the JSON block named `genealogy-viewer-config` in `static/index.html`. It controls the fallback
family label, palette, relationship vocabulary, and place formatting. A `heritageLabels` entry is
still accepted but no longer shown. The project
name in `data/tree.json` takes precedence. Keep individual names, places, stories, and source text in
the tree, never in viewer JavaScript or CSS.
