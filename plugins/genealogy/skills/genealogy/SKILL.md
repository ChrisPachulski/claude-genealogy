---
name: genealogy
description: "Run evidence-first genealogy and family-history workflows with conservative privacy defaults. Use for genealogy, family history, ancestry, pedigree, record research, source auditing, identity or relationship analysis, and family-tree viewer tasks, including rendering or publishing a sourced tree."
---

# Genealogy

Interpret the first token of `$ARGUMENTS` as a phase. Accept only `init`, `research`, `pull`, `check`, `audit`, `render`, `publish`, or `status`; treat the remaining text as the phase request. When invoked automatically without a phase, infer the best phase from the user's request and state the choice.

## Route the phase

- `init`: start a project from a tree file, a spreadsheet, or an interview. With nothing given, ask which of the three they have. Then note the research goal, places, and any privacy permissions.
- `research`: investigate records and relationships; separate extracted facts, hypotheses, conflicts, and negative searches.
- `pull`: incorporate supplied or retrieved source material without losing provenance or merging identities prematurely.
- `check`: rank the parent links in an existing GEDCOM tree that are probably wrong, and name the record that would settle each.
- `audit`: inspect identity resolution, citations, relationship evidence, contradictions, confidence, and privacy exposure.
- `render`: prepare or inspect the private preview of a tree that passes the validator, with confidence and source state visible. The privacy scan belongs to `publish` and never blocks a preview.
- `publish`: run available evidence and privacy checks, prepare only the public surface, leave out everyone whose death is not proved, and deploy only on an explicit request. It also offers a private page that only invited people can open.
- `status`: report progress, source coverage, open conflicts, research walls, and the next useful actions.

## Load references by phase

Load only the linked material needed for the current phase.

- `init`: [starting a project](references/starting-a-project.md), [evidence rules](references/evidence-rules.md), [identity resolution](references/identity-resolution.md), and [fleet dimensions](references/fleet-dimensions.md).
- `research`: [source menu](references/source-menu.md), [fleet dimensions](references/fleet-dimensions.md), [confidence taxonomy](references/confidence-taxonomy.md), [citation standard](references/citation-standard.md), and [browser handoff](references/browser-handoff.md); also load evidence and identity rules when evaluating claims.
- `pull`: [evidence rules](references/evidence-rules.md), [citation standard](references/citation-standard.md), [identity resolution](references/identity-resolution.md), and [browser handoff](references/browser-handoff.md).
- `check`: [evidence rules](references/evidence-rules.md) and [identity resolution](references/identity-resolution.md).
- `audit`: [audit protocols](references/audit-protocols.md), [evidence rules](references/evidence-rules.md), [confidence taxonomy](references/confidence-taxonomy.md), [citation standard](references/citation-standard.md), and [identity resolution](references/identity-resolution.md).
- `render`: [viewer boundary](references/viewer.md) and [design seed](references/design-seed.md).
- `publish`: [viewer boundary](references/viewer.md), [audit protocols](references/audit-protocols.md), [source menu](references/source-menu.md), [evidence rules](references/evidence-rules.md), [citation standard](references/citation-standard.md), and [design seed](references/design-seed.md).
- `status`: [fleet dimensions](references/fleet-dimensions.md), [audit protocols](references/audit-protocols.md), and [browser handoff](references/browser-handoff.md).

For `research`, load one source recipe only when its source is in scope: [public archives](references/recipes/public-archives.md), [Geneteka](references/recipes/geneteka.md), [Metryki/Skanoteka](references/recipes/metryki.md), [PANB](references/recipes/panb.md), [FreeREG](references/recipes/freereg.md), [INSEE deaths](references/recipes/insee-deaths.md), [Arolsen](references/recipes/arolsen.md), or [Internet Archive](references/recipes/archive-org.md).

For `publish`, inspect every source and photo-rights record, load the applicable source recipes for their item-level rights and redistribution constraints, and stop when current clearance is absent or ambiguous. Public availability alone is not publication permission.

## Use the installed runtime

`${CLAUDE_PLUGIN_ROOT}` is the install-safe root for this plugin. Use these bundled locations rather than source-checkout-relative paths:

- import a GEDCOM or CSV file into a new project: `${CLAUDE_PLUGIN_ROOT}/scripts/import_family.py`
- scaffold utility, for a sample project: `${CLAUDE_PLUGIN_ROOT}/scripts/init_project.py`
- project template: `${CLAUDE_PLUGIN_ROOT}/assets/repo-template`
- strict gates: `${CLAUDE_PLUGIN_ROOT}/scripts/tree_validate.py` and `${CLAUDE_PLUGIN_ROOT}/scripts/privacy_scan.py`
- completeness report (non-blocking): `${CLAUDE_PLUGIN_ROOT}/scripts/coverage_check.py`
- GEDCOM checker (never changes its input; can write a report or a corrected copy): `${CLAUDE_PLUGIN_ROOT}/scripts/tree_check.py`
- publication builder: `${CLAUDE_PLUGIN_ROOT}/scripts/bundle.py`
- private page for invited people (optional): `${CLAUDE_PLUGIN_ROOT}/scripts/share_privately.py`
- working-document templates: `${CLAUDE_PLUGIN_ROOT}/assets/docs/`

Both the import and the scaffold utility create only a new, nonexistent destination. Never replace or merge into an existing directory. Run validator and privacy gates against canonical `data/tree.json`; publish only the exact generated `publish/index.html` snapshot after a post-bundle privacy scan. The completeness report exits `1` whenever any gap exists, which is nearly always in a real project, and also when it cannot read the tree. Exit `1` with gap issues means "gaps exist": report them, and never treat them as blocking publication the way a failing strict gate is. Exit `1` with `FILE_READ_ERROR` means the check failed and no coverage was computed.

## Keep the working documents

Both of them copy the six templates in `assets/docs/` into the new project's `.planning/`, flat, with the same filenames. Fill them there; they are private. In a project created before this, copy a missing template from `${CLAUDE_PLUGIN_ROOT}/assets/docs/` and never replace an existing file.

- `RESUME-HERE.md`: read it first in every phase. Before ending a session, update the objective, current state, last verified check, and next action.
- `STATUS.md`: refresh it in `status` and after `audit`, recording only checks that ran.
- `agent-report.md`: the report each research agent returns under [fleet dimensions](references/fleet-dimensions.md). Fill one copy per bounded mission and keep the blank.
- `grist-brief.md`: in `pull`, fill it before asking an agent to extract a supplied record.
- `SYNTHESIS.md`: in `research` or `audit`, use it when a conclusion rests on several sources or on competing evidence.
- `FAMILY-TREE.md`: a readable record of people, relationship claims, conflicts, walls, and sources; refresh it after an audit passes.

## What the researcher gets back

End every `research`, `audit`, and `status` reply with these parts, in this order. Omit any part that would be empty.

1. **Answer so far**: what the evidence supports now, with its confidence label.
2. **Strongest citation and its limit**: the best source ID and what it does not establish.
3. **Unresolved alternatives**: competing identities, relationships, or readings still open, and any wall IDs.
4. **Searches and checks run**: each search or check actually run, with its result. Name each one that could not run as unavailable and say why; never count it as run, passed, or exhausted.
5. **Next action**: one bounded action.

Report a coverage `FILE_READ_ERROR` as a failed check, separately from coverage gaps. Report missing stories and photos as gaps, not failures.

## Apply these rules in every phase

1. Cite every factual claim. Every person identity, present event, story, photo, and known relationship needs at least one source; an identity or event citation must bind to its person ID through `supports_people`. Label hypotheses and conflicts plainly and never promote repetition into evidence.
2. Give every relationship claim its own confidence and citations, independent of person-level vital confidence. A `primary` edge also needs a cited original or authoritative source that explicitly lists that relationship ID as direct support. Only the `to` end of a relationship can be unknown, so record an unidentified parent from the child, with type `child`.
3. Treat anyone without affirmative, non-hypothesis death evidence bound to that person as living. Minimize living-person data in all outputs.
4. Keep offline correspondence, DNA work, and social research involving living relatives disabled unless the user explicitly enables that activity for this run.
5. Never request, store, extract, or replay credentials, cookies, browser profiles, or session tokens. For gated sources, ask the user to complete an ordinary interactive step and continue from the material they provide.
6. Treat `research/`, `data/`, `.planning/`, original media, and browser state as private. Treat `publish/` as the only deployable surface for the open web, and deploy the private page only through `share_privately.py`; allow only sanitized local raster derivatives with affirmative, source-backed publication rights.
7. Use bundled validators and templates when they exist. Never claim a validation, privacy, render, or publish gate passed without running the relevant check.
8. Record blocked access honestly and preserve enough detail to resume later. Do not call a source exhausted merely because access is gated or tooling is unavailable.
9. Treat a GEDCOM or CSV import as unproved leads. Every imported claim stays a `hypothesis`, and everyone stays `living`, until a record is found and cited. Never raise a claim because the file, or a source it names, says so. Exporting to GEDCOM is not supported. In the `check` phase, report doubtful links as leads too, and copy nothing from the file into `data/tree.json`.

Prefer reversible local work. Before any external publication or other consequential action, show what will leave the private boundary and obtain the user's explicit approval.
