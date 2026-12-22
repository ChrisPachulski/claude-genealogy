# Regression evals

These small fixtures lock down safety failures that the genealogy workflow must keep detecting. The
structural and publication fixtures are exercised by `tests/test_integration.py` through the real
validator, privacy scanner, coverage checker, and bundle code. They are not a replacement for
reviewing a real research project.

All people, repositories, collections, queries, contact details, and incidents under `fixtures/` are
fictional. The `example.invalid` address and the North American `202-555-01xx` number range are used
deliberately so a regression fixture cannot expose a real person.

## Envelope

Validator and privacy incidents use this intentionally small shape:

```json
{
  "gate": "tree_validate",
  "tree": {},
  "expected_codes": ["EXAMPLE_CODE"]
}
```

`gate` selects existing product code, `tree` is the input, and `expected_codes` is the complete set
of issues expected from that input. The current gates are `tree_validate` and `privacy_scan`.

`churn.json` uses the same idea for the research registry, with `prior_searches`, one
`proposed_search`, and `expected_codes`. Its regression normalizes object-key order and the case and
internal whitespace of strings; it does not perform fuzzy identity matching. An exact normalized
repeat of an `ONLINE-EXHAUSTED` search yields `REJECT_REGRIND`, matching the source-menu rule that a
registered search needs a new identifier before it is run again.

Churn is a deterministic prompt-policy regression paired with that documented source-menu contract,
not an execution of live model behavior or separate production registry code. It proves the bounded
example and policy stay aligned; it does not measure an agent's compliance in an open-ended run.

## Incidents

- `confidence-laundering.json` rejects a relationship promoted to `primary` with a real but unrelated
  cited source that does not explicitly support the edge ID.
- `conflation.json` rejects two distinct fictional identities assigned one stable person ID, and
  strips the direct-source support both entries would otherwise borrow from the one bound source.
- `living-person.json` rejects default-living data and fictional contact details from publication.
- `churn.json` rejects an exact repeat of a bounded, exhausted online search.

## Showcase archive

`showcase-tree.json` is a synthetic archive built to exercise the viewer: the Marrow family of
Lindenfold, twelve people over three generations. Its nineteen relationship claims cover all four
states (12 primary, 4 secondary, 1 hypothesis, 2 unresolved), and each unresolved claim points to one
of its two research walls, one `OFFLINE-ONLY` and one `SUBSCRIPTION-REQUIRED`. It also carries five
stories, repeated given names, a year-only date, a hypothesis-confidence event, several claims with
more than one citation, and one person ID longer than sixty characters. It has no photos.

Every person, place, record, and repository in it is invented. Each citation begins "Fictional
example record." and each repository name ends "(fictional)". `tests/test_integration.py` checks
that it validates, passes the privacy scan, and bundles, and pins those counts. The root README's
screenshot and its manual viewer walk both use it.

## Public historical fixture

`public-domain-tree.json` is a deliberately tiny golden tree containing only George Washington and
Martha Washington. Its dates, places, and spouse relationship cite official National Park Service
and Library of Congress pages, all recorded as accessed on `2026-07-18`. The relationship is marked
`secondary`; the fixture does not manufacture a primary record. Both people have cited death events
and explicit `public` privacy tiers.

The file contains newly structured factual data, concise citations, and no copied narrative or
media. It intentionally has no stories or photos, so the coverage check must report those gaps rather
than imply complete coverage. Its golden metric is zero `primary` relationship claims. Coverage and
recall gaps are reported and never used to relax evidence rules. Run the focused integration evals
with:

```sh
python3 -m unittest tests.test_integration -v
```
