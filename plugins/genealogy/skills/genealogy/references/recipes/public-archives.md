---
name: Public archives and Archives Portal Europe
last_verified: 2026-07-18
access_class: interactive
default_action: search-archives-portal-ui
official_urls:
  - https://www.archivesportaleurope.net/
  - https://www.archivesportaleurope.net/advanced-search/search-in-archives/
  - https://www.archivesportaleurope.net/metadata-usage-guidelines/
  - https://www.archivesportaleurope.net/terms-of-use/
  - https://www.szukajwarchiwach.gov.pl/
  - https://archiwa.gov.pl/
---

# Public archives and Archives Portal Europe

Use the official repository first and an aggregator second. Search the responsible archive's catalog when it is known; use **Archives Portal Europe** for bounded cross-repository discovery, then follow its metadata back to the content provider.

This default class describes the frontmatter action, not the whole site.

## Safe bounded steps

1. Establish the locality, historical jurisdiction, responsible archive, record class, and a narrow date range.
2. Search that official repository first. If it is unknown, cross-border, or yields no catalog lead, run at most three Archives Portal Europe advanced-search queries: exact terms, one documented variant, and locality plus date.
3. Filter by country, institution, dates, and digital-object availability. Open only plausible descriptions, then follow the named content provider and reference code to its official catalog.
4. Stop after the bounded queries. Record repositories, filters, variants, result counts, and coverage instead of repeatedly widening the search.

### Poland: Szukaj w Archiwach

For Poland, search **Szukaj w Archiwach** as the official repository catalog and preserve its archive, fonds, unit, reference, and scan identifiers. Use the Polish State Archives portal for repository guidance; do not collapse historical jurisdictions into modern place names.

## Capture

- Capture the holding archive or content provider, collection or fonds, unit title, reference code, dates, stable URL, image number, and access date.
- Transcribe only what the image supports; distinguish catalog description, index data, and image-derived facts.
- Preserve the search scope and zero-result queries as bounded negative searches.
- If Archives Portal Europe supplied the lead, cite the content provider and aggregator, retain the source link, and follow its current metadata usage guidance and item-specific rights.

## Evidence limitations

- A catalog hit is a locator, not proof of every indexed fact. Prefer the primary image when one is available.
- Archives Portal Europe aggregates dynamic metadata and usually links to, rather than stores, digital objects. Coverage and rights remain provider-specific.
- Not every archive or unit is described or digitized online. Name spelling, language, and historical boundaries vary.
- A result from a secondary index should lead back to the official repository before it is treated as the citation anchor.
- The portal's metadata usage guidance requires attribution and its terms reject unreasonable systematic downloading; inspect the current provider and item terms before reuse.

## Handoff or wall

If a described unit has no online image, return `OFFLINE-ONLY` with the holding archive and call number. If the public interface works in an ordinary browser but the current tool cannot render it, return `TOOLING-GATED`, not an exhaustion claim. Use `ONLINE-EXHAUSTED` only for the explicitly recorded online scope and query set.

```yaml
site: https://www.archivesportaleurope.net/advanced-search/search-in-archives/
identifiers:
  - content provider/archive/fonds/unit/reference code
  - country/place/record class/date range and query variants
access_class: interactive
user_action: Follow the cited content provider and request or inspect the referenced unit if no scan is online.
```
