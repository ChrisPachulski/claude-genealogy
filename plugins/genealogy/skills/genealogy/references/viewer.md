# Viewer and publication boundary

Preview any tree that passes the validator. Publish only a privacy-cleared one. The preview runs on this computer only, so living people may appear in it. The viewer must expose confidence and citations for each relationship claim, preserve unknown relationships and walls, and keep facts, stories, photos, conflicts, and provenance auditable in screen and print views.

## Boundary

- Keep `research/`, `data/`, and `.planning/` private.
- Treat `publish/` as disposable, tool-owned generated output and the only deployable surface.
- In a published page, include only people with affirmative, non-hypothesis death evidence from a source bound to that person, plus explicitly referenced sanitized local raster derivatives.
- Require source-backed photo publication rights. `public-domain`, `licensed`, and `permission` are
  cleared states; `restricted` and `unknown` remain honest working states and block publication.
- Never deploy source trees, external photo requests, local originals, metadata-bearing media, notes,
  browser state, or validator logs.

Run validation and privacy checks before bundling, then inspect the generated snapshot. Publication or deployment requires the user's explicit approval of what will leave the private boundary.

## Interaction contract

Provide semantic landmarks, pointer and keyboard parity, visible focus, readable status text, reduced-motion behavior, responsive details, and a linear complete print register. Do not encode confidence by color alone.

The bundled viewer opens on the family tree. It keeps these promises; keep them when adapting the template.

- **Start person.** The tree opens on `project.start_person` when that names someone in the tree. Otherwise it opens on the person with the most recorded ancestors.
- **Close view.** The tree shows one person with both parents and all four grandparents, on a laptop and on an upright phone, with names at 14 pixels or more. The same holds after tapping someone else. Older generations wait behind a button that says how many there are. "Whole tree" shows everyone.
- **Layout.** Parents stand above, children below, partners beside. Nobody appears twice. On a narrow screen each pair of grandparents stands in one column. No line crosses a card.
- **Far relatives.** When a relative stands too far away to join with a line, a label with an arrow names them. Tapping it moves the tree to them.
- **Kinds of parent.** Adoptive, step, and foster parents are drawn as parent links. The card says which kind each one is.
- **Dates on cards.** A card shows years only: "about 1950", "1947–49", "before 1900". A phrase with no year is left off. The opened card keeps the date as recorded.
- **Doubt.** The edge of a card shows how well the person is proved. A date is marked only when it is less certain than the person. On an opened card, a date is marked only when it is less certain than the claim beside it, or when no claim stands beside it. When nothing in the tree is proved, one line at the top says so, and it can be closed.
- **Walking.** Every parent, partner, and child on a card is a link that moves the tree to that person. If their close relatives are not close by, the tree rearranges itself around them.
- **Proof on every line.** Lines use the same four patterns as the evidence seam. The last stretch of line above a card is that link's own proof. It splits in two when the two parents are proved differently.
- **Search box.** Cards never show through behind the search box and buttons at the top.
- **Unknown people.** An unknown parent held at a research wall is an open end that says so. Tapping it shows the open question.
- **Several families.** Unconnected families are all drawn, with a menu to move between them.
- **Lists.** People, relationships, sources, and open questions each have a list. Long lists show 200 entries at a time.
- **Speed.** Only what is near the screen is built. The print register is built when someone prints, and removed afterwards.

A reader can go from a person to a relationship claim, from the claim's citation to its source, and back. Every source entry lists what cites it. Selecting a person, claim, or source puts it in the address as `#person/ID`, `#relationship/ID`, or `#source/ID`, so a link opens the page on that record and the browser's Back button retraces the path. The footer states whether the page is a generated snapshot or a working preview of private data served on loopback.

## Upgrade an existing project's viewer

A project keeps its own copy of the viewer in `static/index.html`; updating the plugin does not change it. An older copy rejects a wall with status `SUBSCRIPTION-REQUIRED`, which the current validator accepts, and shows "Could not load archive." instead of the tree.

Treat `VIEWER_OUTDATED` from `bundle.py` as the signal that the project viewer is older than the tree's vocabulary: the tree uses a wall status that the project's `static/index.html` does not list in `WALL_STATUS_VALUES`. The bundle refuses until the viewer is upgraded. A custom viewer with no recognisable declaration is not checked, so also compare files.

1. Compare the project's `static/index.html` with `${CLAUDE_PLUGIN_ROOT}/assets/repo-template/static/index.html` (`diff`).
2. If the only difference is inside the `genealogy-viewer-config` block, the viewer is current: say so and stop. Otherwise tell the user and offer the upgrade. Replace nothing without their approval.
3. Copy the project file to `static/index.before-upgrade.html`, or to another unused name if that one exists.
4. Copy `${CLAUDE_PLUGIN_ROOT}/assets/repo-template/static/index.html` to `static/index.html`.
5. Carry the project's `genealogy-viewer-config` block across from the saved copy.
6. Run `/genealogy:render` again and confirm the viewer shows the tree before suggesting the saved copy be deleted.

Use [the design seed](design-seed.md) when starting from the bundled template; adapt it when the user's archive or existing design system calls for another direction.
