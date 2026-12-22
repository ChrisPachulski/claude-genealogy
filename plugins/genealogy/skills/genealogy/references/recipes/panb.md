---
name: Provincial Archives of New Brunswick VISSE
last_verified: 2026-07-18
access_class: interactive
default_action: run-visse-browser-search
official_urls:
  - https://archives2.gnb.ca/Search/VISSE/Default.aspx?culture=en-CA
  - https://archives.gnb.ca/en-ca/collections/search
  - https://archives.gnb.ca/Documents/FAQs_en-CA.pdf
---

# Provincial Archives of New Brunswick VISSE

Use the Provincial Archives of New Brunswick (PANB) legacy VISSE search for covered birth, marriage, and death indexes. VISSE is a public, interactive browser search.

This default class describes the frontmatter action, not the whole site.

## Safe bounded steps

1. Open legacy VISSE in an ordinary browser with one event type, name, county or place, and narrow year range.
2. Run the exact name and at most two documented variants; inspect only plausible results and linked images.
3. Use the separate new Collections Search portal only for broader collection descriptions, not as a replacement for VISSE vital-statistics indexes.
4. Stop after the bounded queries and record database coverage, filters, result counts, and any offline follow-up named by PANB.

## Capture

- Capture the VISSE database or series, person and roles, event date and place, registration or record number, image link, stable URL, and access date.
- Record whether the evidence came from an index entry, digitized registration, or an archive staff response.
- Preserve the exact search inputs and any stated year restrictions.

## Evidence limitations

- Online vital-statistics coverage has date limits; later records may remain with Vital Statistics and other records may require an archive request.
- Index entries can contain transcription errors and should be checked against the registration image when available.
- PANB's FAQ says the new Collections Search represents only part of its holdings; absence there is not a collection-level negative.

## Publication boundary

Research access does not grant blanket permission to republish portal screenshots, registrations,
scans, or other archive media. Before placing any derivative in `img/`, capture the current provider
or item-level terms as a separate rights source bound to that photo through
`supports_photo_rights`. Without affirmative, item-specific clearance, record the rights as
`unknown` or `restricted` and keep the media private.

## Handoff or wall

Classify the VISSE action as `interactive`. At verification, the separate new Collections portal returned a tool-specific `403`; only that collections-portal pointer or action is `TOOLING-GATED`, and the block is not evidence that its records are unavailable in an ordinary browser. Do not solicit or transfer credentials, cookies, browser profiles, session tokens, or bypass instructions. Only a completed, recorded search can support a bounded negative.

```yaml
site: https://archives2.gnb.ca/Search/VISSE/Default.aspx?culture=en-CA
identifiers:
  - VISSE event type and record/registration number
  - person/place/year range and name variants
access_class: interactive
user_action: Open VISSE in an ordinary browser, run the bounded query, and return result or registration links.
```
