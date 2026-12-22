# Evidence rules

Classify every claim before writing narrative or tree data.

Every person identity, present vital event, known relationship, story, and photo must carry at least
one citation to a known source. An uncited claim is invalid, regardless of whether its confidence is
secondary or a hypothesis. Person-level citations cover the asserted identity, display name,
aliases, summary, and notes; use separate claims when one citation cannot support that scope.

## Claim classes

- **Extracted fact:** a statement transcribed from a cited source. Preserve its wording, scope, and citation locator; do not silently correct it.
- **Hypothesis:** an inference that explains facts but remains unproved. State what evidence would confirm or reject it.
- **Conflict:** incompatible source statements or interpretations. Keep both claims and their citations until resolved.
- **Negative search:** a bounded search that found nothing. Record repository, collection, date range, variants, filters, access date, and limitations.

An index hit is a pointer, not the underlying fact. Re-check the primary image or record whenever available.

## Relationship-edge evidence

Treat each relationship edge as its own claim. Store its confidence and source IDs independently of either person's names, dates, or places. Evidence for a birth does not automatically prove a parent, spouse, or same-person link.

For a `primary` edge, at least one cited source must have layer `original` or `authoritative` and must
explicitly list that relationship ID in `supports_relationships`. This binding prevents a real but
unrelated source from laundering the edge's confidence.

Use stable claim and person IDs. If an endpoint is unknown, create an unknown relationship linked to a research wall; never invent a person to complete the shape.

Bind each identity and event source through `supports_people`. A primary person identity or event
also requires a bound source whose layer is `original` or `authoritative`; a real but unrelated
source cannot satisfy either gate. Publishing a person requires affirmative death evidence at
`primary` or `secondary` confidence from a source bound to that person. A death hypothesis does not
unlock publication, and a death citation does not automatically prove that two records belong to
the same person.

## Commercial aggregator surfaces

A subscription platform is not one source. Classify the surface you actually viewed:

- **Record image** — the scanned page, register, or certificate. Layer `original` or `authoritative`
  depending on whether it is the record itself or the responsible repository's copy. This is the only
  surface that can support a `primary` identity, event, or relationship.
- **Transcription, index, or search hit** — layer `index`. A pointer to the record, never the record.
  Cite the index and keep retrieving the image as an open verification task.
- **Record match, hint, or smart suggestion** — layer `index` at best. An algorithmic proposal is a
  research lead, not evidence, and never a citation on its own.
- **User-submitted family tree** — layer `derivative`, always. It cannot satisfy a `primary` gate
  under any circumstances, no matter how many other trees agree with it.

That last rule is the one these platforms exist to break. Their trees copy each other by design, so a
claim appearing in fifty of them is one unsourced assertion repeated fifty times. Agreement across
user trees is evidence of copying, not of fact. Follow the tree to the record it cites; if it cites
none, the claim is a hypothesis with a popular following.

Record the platform and its access state in the citation. A paywalled record another researcher
cannot reach is still retrievable in principle, but the citation must say where it lives and what
access it needs.

## Promotion gate

Promote a hypothesis only when cited evidence supports that exact claim and competing identities or explanations have been checked. Repetition across derivative trees, indexes, or copied narratives is not independent corroboration.
