---
name: Arolsen Archives person search
last_verified: 2026-07-18
access_class: gated
default_action: search-person-after-consent
official_urls:
  - https://collections.arolsen-archives.org/en/search/
  - https://collections.arolsen-archives.org/en/help/
  - https://arolsen-archives.org/en/materials/terms-of-use/
---

# Arolsen Archives person search

The person search exposes **sensitive personal data** about people persecuted by National Socialism and is gated by an explicit consent declaration.

This default class describes the frontmatter action, not the whole site.

## Safe bounded steps

1. Stop at the consent prompt. The user must read and accept it personally; do not click acceptance on their behalf.
2. Give the user a narrow name, birth detail, place, and at most two documented variants to search.
3. Ask the user to return non-secret result links, reference codes, or Doc-IDs for plausible matches.
4. Review only the returned candidates, applying privacy minimization and the site's terms before quoting or publishing details.

## Capture

- Capture the document title, sub-collection number, Doc-ID, person and role, relevant dates and places, stable URL, and access date.
- Record whether the document is an original or copy and whether another archive holds reuse rights.
- Keep sensitive facts out of public outputs unless necessary, lawful, and supported.

## Evidence limitations

- The collection and name indexing are not complete; some documents cannot be published for data-protection reasons.
- A name match can conflate people. Confirm with dates, places, prisoner numbers, relatives, and document context.
- Online access does not waive privacy, copyright, third-party rights, or the Arolsen terms of use.

## Handoff or wall

Until the user gives consent in the official interface, the exact wall is `GATED`. Do not request, collect, replay, or transfer consent state, credentials, cookies, browser profiles, or session tokens, and do not bypass the prompt. A no-result report is valid only after the user completes the consent-gated search.

```yaml
site: https://collections.arolsen-archives.org/en/search/
identifiers:
  - person/name/birth/place variants
  - sub-collection number and Doc-ID
access_class: gated
user_action: Read and accept the consent declaration, run the bounded search, and return non-secret result links or Doc-IDs.
```
