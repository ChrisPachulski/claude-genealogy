# Citation standard

Cite the source actually viewed and give another researcher enough detail to retrieve the same evidence.

## Citation locator

Capture, when available:

- repository and collection, fonds, or database;
- record type, jurisdiction, creator, and date range;
- subject name as written and event date/place;
- volume, book, certificate, file, or record number;
- page, image, frame, entry, or line;
- stable URL or item identifier and date accessed;
- local source ID used by events, stories, photos, and relationship edges.

Keep the human-readable citation in `source.citation`; use repository, URL, accessed date, and notes
fields for retrievability and limitations. Record `source.layer` as `original`, `authoritative`,
`derivative`, `index`, or `other`. List each directly supported person ID in `supports_people`. When a
source directly proves a relationship, list that exact edge ID in `supports_relationships`. When it
documents photo publication rights, list that exact globally unique photo ID in
`supports_photo_rights`.

## Source layers

Distinguish catalog description, index, transcription, image, and original record. If only an index was viewed, cite it as an index and retain the record or image as a verification task. Never cite a search-results page as though it were the underlying record.

A source's existence is not support for every claim. Direct-support lists are explicit bindings and
must be audited against the record itself; never add an ID merely to satisfy validation.

For a negative search, cite the searched collection and record exact date/name/place bounds. “No result” without a reproducible scope is not evidence.
