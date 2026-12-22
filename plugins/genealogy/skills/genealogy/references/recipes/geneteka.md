---
name: Geneteka
last_verified: 2026-07-18
access_class: interactive
default_action: run-bounded-form-search
official_urls:
  - https://geneteka.genealodzy.pl/
  - https://genealodzy.pl/
---

# Geneteka

Treat Geneteka as an interactive Polish Genealogical Society index and finding aid.

This default class describes the frontmatter action, not the whole site.

## Safe bounded steps

1. Open the official form in an ordinary browser; do not infer or reverse-engineer private endpoints.
2. Select one region, event type, parish or locality, and narrow year range.
3. Run at most three name forms: exact, one documented variant, and surname-only with tighter place and date filters.
4. Inspect plausible rows and follow any scan or repository link; then stop and log the searched scope.

## Capture

- Capture the indexed names and roles, event type and date, parish, entry or act number, row URL, linked scan URL, and access date.
- Record the exact form inputs and whether each row was verified against an image.
- Carry the archive, fonds, unit, and scan identifiers forward when the result links to them.

## Evidence limitations

- Geneteka is a contributed index. Transcription and identity errors are possible, and coverage varies by parish, event, and year.
- As verified here, there is **no documented API** for this research action. Keep the access class `interactive`; do not invent API calls or automate undocumented endpoints.
- A zero-result search is only a bounded negative, not proof that the event or record does not exist.

## Publication boundary

Research access does not grant blanket permission to republish index screenshots, scans, or other
provider media. Before placing any derivative in `img/`, capture the current provider or item-level
terms as a separate rights source bound to that photo through `supports_photo_rights`. Without
affirmative, item-specific clearance, record the rights as `unknown` or `restricted` and keep the
media private.

## Handoff or wall

Use the ordinary-browser form first. If the current environment cannot complete the form or render results, return `TOOLING-GATED` with the prepared query. Do not request, collect, replay, or transfer credentials, cookies, browser profiles, session tokens, or bypass instructions. Never label an unrun interactive search `ONLINE-EXHAUSTED`.

```yaml
site: https://geneteka.genealodzy.pl/
identifiers:
  - person/name variants
  - region/parish/event/year range
access_class: interactive
user_action: Run the bounded form searches and return the result row plus any scan link.
```
