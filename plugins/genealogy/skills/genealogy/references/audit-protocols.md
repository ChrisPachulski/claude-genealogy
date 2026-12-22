# Audit protocols

Audit the evidence model before prose polish or publication.

## Claim-evidence matrix

For every event, identity decision, story assertion, photo attribution, and relationship edge, list:

1. claim and stable ID;
2. confidence label;
3. citation IDs and precise locators;
4. source layer and independence;
5. conflicts, negatives, and alternatives;
6. privacy tier and publication eligibility.

Flag every uncited person identity, event, known relationship, story, or photo; identity or event
citations without the relevant person ID in `supports_people`; unsupported identity merges;
primary events without original/authoritative evidence; primary edges without a directly bound
original/authoritative source; index-only promotion; broken
references; missing locators; and confidence laundering.

## Search and wall audit

Check that each negative search records repository, collection, query variants, bounds, date, result, and limitation. A blocked source is not exhausted. Assign exactly one current verdict:

- `ONLINE-EXHAUSTED`: bounded online sources and variants were searched successfully with no result.
- `OFFLINE-ONLY`: the next identified source requires an offline visit or request.
- `GATED`: the next action needs the user's authentication or consent.
- `SUBSCRIPTION-REQUIRED`: the evidence sits behind a commercial paywall the user cannot currently reach.
- `TOOLING-GATED`: current tooling cannot complete the known online action.

Record the new identifier or capability that would justify reopening a completed search.

## Publication audit

Default anyone without affirmative `primary` or `secondary` death evidence from a source explicitly
bound to that person to living, regardless of a manually set privacy label. A death hypothesis does
not unlock publication. For each photo, require a globally unique ID, sanitized local derivative, cleared
rights status, rights basis, and a cited source explicitly bound through `supports_photo_rights`.
Reject external images, embedded metadata, local paths, browser state, and credentials. Load each
applicable source recipe and honor its current item-level rights or redistribution restrictions. Run
tree validation, privacy scan, coverage review, and bundle checks. Inspect generated output, not just
source data; publish only after explicit approval.
