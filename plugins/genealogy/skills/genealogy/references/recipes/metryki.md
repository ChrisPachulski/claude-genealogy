---
name: Metryki and Skanoteka
last_verified: 2026-07-18
access_class: interactive
default_action: browse-record-images
official_urls:
  - https://metryki.genealodzy.pl/
  - https://skanoteka.genealodzy.pl/
---

# Metryki and Skanoteka

Use the interactive Metryki/Skanoteka catalogs to navigate from repository structure to record images.

This default class describes the frontmatter action, not the whole site.

## Safe bounded steps

1. Start with a known archive, parish or civil office, record type, and narrow year.
2. In an ordinary browser, browse one repository path at a time: archive, fonds or collection, unit, then image set.
3. Inspect the expected entry range plus only the adjacent images needed to resolve a page boundary or continuation.
4. Stop after the targeted unit or two plausible neighboring units; log missing years and unavailable images.

## Capture

- Capture repository, collection or fonds, unit, book year, record type, image number, stable URL, and access date.
- Record the act or entry number and a literal transcription separate from any translation or interpretation.
- Preserve any link between a Geneteka index row and the corresponding Metryki/Skanoteka image.

## Evidence limitations

- Image coverage is incomplete and navigation labels may describe a book rather than the person-level event.
- As verified here, there is **no documented API** for this research action. Treat navigation as `interactive` and do not automate undocumented endpoints.
- An absent year, unit, or image can mean it is not uploaded, not that the underlying record never existed.

## Publication boundary

Research access does not grant blanket permission to republish catalog screenshots, record scans,
or other provider media. Before placing any derivative in `img/`, capture the current provider or
item-level terms as a separate rights source bound to that photo through `supports_photo_rights`.
Without affirmative, item-specific clearance, record the rights as `unknown` or `restricted` and
keep the media private.

## Handoff or wall

If the current tools cannot complete the interactive image navigation, return `TOOLING-GATED` with the exact repository path and target year. Do not request, collect, replay, or transfer credentials, cookies, browser profiles, session tokens, or bot-bypass instructions. An incomplete browse is not `ONLINE-EXHAUSTED`.

```yaml
site: https://skanoteka.genealodzy.pl/
identifiers:
  - archive/fonds/unit/book/image
  - parish/event/year/act number
access_class: interactive
user_action: Open the specified unit and return the target image URL and image number.
```
