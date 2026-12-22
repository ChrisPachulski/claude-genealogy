---
name: Daylight Register
description: A precise archival viewer shaped like a conservation light table.
colors:
  bg: "oklch(1 0 0)"
  surface: "oklch(0.975 0.008 160)"
  ink: "oklch(0.19 0.03 160)"
  muted: "oklch(0.40 0.035 160)"
  line: "oklch(0.86 0.018 160)"
  primary: "oklch(0.43 0.12 160)"
  evidence: "oklch(0.52 0.14 255)"
  hypothesis: "oklch(0.91 0.10 90)"
  conflict: "oklch(0.47 0.17 25)"
typography:
  archive-display:
    fontFamily: "Iowan Old Style, Palatino Linotype, Book Antiqua, Palatino, Georgia, serif"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: -0.01em
  archive-title:
    fontFamily: "Iowan Old Style, Palatino Linotype, Book Antiqua, Palatino, Georgia, serif"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: -0.01em
  section-title:
    fontFamily: "Iowan Old Style, Palatino Linotype, Book Antiqua, Palatino, Georgia, serif"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 1.2
  body:
    fontFamily: "system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 1.55
  small:
    fontFamily: "system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 1.5
  archive-id:
    fontFamily: "ui-monospace, SFMono-Regular, Consolas, Liberation Mono, monospace"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 1.4
rounded:
  control: 4px
  panel: 6px
spacing:
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 40px
---

# Daylight Register

## Overview

A historian lays a family out in daylight. The screen behaves like a clean conservation light table,
not a scrapbook. The first thing anyone sees is the family tree: one person in the middle, ancestors
above, children below, partners beside. The title takes one line so the family gets the room. Lists of
people, relationships, sources, and open questions sit one tap away, each in a reading column beside a
detail panel. A reader goes from a person to a claim to its source and back without losing their
place. The sole signature is the evidence seam: every line in the tree and in the lists shows how well
that link is proved.

## Colors

Pure white keeps the record neutral; the green-tinted surface separates working areas without
parchment nostalgia. Dark green-black carries text, archival green marks selection, and cobalt marks
evidence. Pale amber is reserved for hypotheses, while red appears only for conflicts or errors.
Status is always repeated in words and line patterns.

## Typography

System sans serves controls and body copy. A restrained system book-serif stack is limited to archive
names and headings. System monospace identifies records and source IDs. No network fonts are loaded.
Sizes stay on one ramp: 12px data, 14px small text, 16px body, 20px section titles, and a fluid 20-28px
archive title. Names in the tree are 16px and dates 14px when the tree opens. To fit four grandparents on
a small screen the cards may shrink, but names never go below 14px.

## Elevation

Hierarchy comes from tonal layers, hairline rules, spacing, and a restrained selected outline. There
are no floating glass surfaces, decorative shadows, gradients, or simulated paper textures.

## Components

The tree opens on a close view: one person, both parents, all four grandparents, and everyone below. Older
generations wait behind a "6 more above" button. "Whole tree" shows everyone. Where four cards do not fit
side by side, each pair of grandparents stands in one column. A phone held sideways is too low for three
rows, so it shows the person and the parents.

The tree is drawn on the green-tinted surface with white cards. A card holds a name and the years and
nothing else. Cards are 168 by 68 pixels, partners stand 32 pixels apart, and lines run only in the
space between cards, so no line crosses a card. The search box sits on a plain band, so no card shows
through behind it. Where the lines of two families cross, one passes over
the other with a small gap. The last stretch of line above a card is that link's own proof, and it
splits into two strands when the two parents are proved differently. A card's edge shows how well the person
is proved, in the same patterns as the lines. A question mark or a short line beside a date appears only
when the date is less certain than the person. An unproven person has an amber card among proved ones. When
nothing in the tree is proved, the cards stay white and one line at the top says so. It can be closed. An unknown parent is an open, dotted box that says "Parent unknown". A label
with an arrow stands in for a relative too far away to join with a line.

Seen from far away the tree is painted as small boxes with first names where they fit, and the current
person is named. A very wide family is drawn taller than it is wide so its rows stay apart.

The card for a chosen person is a side panel on a laptop and a bottom sheet on a phone, where the tree
stays visible above it. It leads with dates, proof in words, and links to each close relative. A date
is called a hypothesis only when it is less certain than the claim beside it, or has no claim beside it. On a
phone the search box and buttons step aside while a card is open. Controls are at least 44 pixels high.
Movement takes under half a second and stops entirely for readers who ask for reduced motion.

Relationship controls use the evidence seam, drawn as an inline SVG line so each pattern stays exact:
solid for primary evidence, dashed for secondary, amber dash-dot for hypotheses, and neutral dotted
for unresolved endpoints held at a research wall. The legend, the ledger, the detail panel and the
overview use the same four patterns, and print draws the same line beside the confidence words. Small
cobalt ticks count citations on cards and in lists. The tree leaves them out to stay readable.

Person controls give the name, a life line built only from recorded values ("1900–1970 ·
Exampleton" when both ends are plain years, "b. 1900", or "b. 1900-1905 · d. 1970" when either end is
shown as recorded), and the record ID in small type. Complete ISO dates read as "1 January 1900" inside a time element; anything partial
stays as recorded. Every citation title is an in-page link to its source. From the tree the source opens in the
card; from a list it opens its entry, which is outlined and says so on arrival. Every source and wall lists the records that use it, separating citations
from direct-support bindings. Wall statuses read as plain words with the code beside them. Native
buttons, links, and details preserve familiar interaction and keyboard behavior. The detail panel stays
pinned beside the lists on wide screens. Every person, claim, and source it names is a plain `#kind/id`
link, so the evidence trail is navigable, survives the back button, and can be shared as a URL. Larger
archives get one search field over both registers (names, record IDs, aliases) and a claim-confidence
select, each with a live count of what is shown.

## Do's and Don'ts

- Do show confidence and source state beside every relationship.
- Do use visible focus and a clear selected state.
- Do keep print output linear and provenance-rich.
- Do show recorded values as recorded; reformat only what is complete and never infer a date.
- Don't encode status by color alone.
- Don't add family names, places, or heritage-specific styling to viewer code.
- Don't use sepia, glass, gradients, identical card grids, or decorative entrance choreography.
