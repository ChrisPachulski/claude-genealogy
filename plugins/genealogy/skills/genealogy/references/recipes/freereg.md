---
name: FreeREG
last_verified: 2026-07-18
access_class: interactive
default_action: user-manual-search
official_urls:
  - https://www.freereg.org.uk/
  - https://www.freereg.org.uk/terms-and-conditions
---

# FreeREG

FreeREG terms permit access to its data **manually via the search page**. The user performs the search; the agent may prepare the query and interpret returned evidence.

This default class describes the frontmatter action, not the whole site.

## Safe bounded steps

1. Prepare the surname or forename, one county and place where possible, record type, and a narrow year range.
2. Ask the user to enter that query manually on the official search page. Do not submit the form, scrape results, or use a front-end program for them.
3. Ask for the result details page or a transcription of the relevant row, then propose at most two narrower manual variants.
4. Stop after the three user-run searches and record the fields, place coverage, and result count.

## Capture

- Capture the names and roles, event type and date, county, place, church or register, batch or entry identifiers, result URL, and access date.
- Record the manual query inputs and preserve uncertainty marks from the transcription.
- Follow the cited source or register image when available; keep the FreeREG entry as a finding aid until verified.

## Evidence limitations

- FreeREG describes its database as a finding tool, not proof of an event or a necessarily complete and exact transcription.
- Coverage varies, results are capped, and name/date search behavior can omit plausible variants.
- The terms prohibit automated access to the data, so a search not performed by the user yields no valid negative evidence.

## Publication boundary

Manual research access does not grant blanket permission to republish result screenshots,
transcriptions, or other provider media. Before placing any derivative in `img/`, capture the
current provider or item-level terms as a separate rights source bound to that photo through
`supports_photo_rights`. Without affirmative, item-specific clearance, record the rights as
`unknown` or `restricted` and keep the media private.

## Handoff or wall

This is a required `interactive` handoff: the user performs the search. If the user cannot do so, report the pending manual action and do not claim `ONLINE-EXHAUSTED`. Never collect or replay credentials, cookies, browser profiles, or session tokens, and do not supply bypass or automation instructions.

```yaml
site: https://www.freereg.org.uk/search_queries/new
identifiers:
  - person/name variants
  - county/place/record type/year range
access_class: interactive
user_action: Manually run the prepared searches and return the relevant details page or fields.
```
