# Source menu and research waves

Load only the recipe relevant to the current jurisdiction or source. Start official-repository-first, then use community indexes as pointers to retrievable records.

## Build the wave

1. Establish an **anchor**: the best-supported person, event, place, and date already known.
2. Run **FAN/collateral** research across family, associates, neighbors, witnesses, sponsors, and siblings.
3. Use **migration inversion**: search the destination for origin clues, then return to the origin with the new identifiers.
4. Run a **creative record-class wave** beyond vital records: land, probate, court, military, school, church, directory, newspaper, cemetery, tax, and occupational records.
5. Maintain a **do-not-re-grind registry** of query, variants, scope, source state, result, access date, and next trigger.
6. Require **primary-image verification** before promoting an index-derived claim when an image or original is available.

Stop a wave when it answers the bounded question, reaches a documented wall, or would repeat a registered search without a new identifier.

## Source recipes

- [Official and Polish public archives](recipes/public-archives.md)
- [Geneteka](recipes/geneteka.md)
- [Metryki and Skanoteka](recipes/metryki.md)
- [Provincial Archives of New Brunswick](recipes/panb.md)
- [FreeREG](recipes/freereg.md)
- [INSEE deaths](recipes/insee-deaths.md)
- [Arolsen Archives](recipes/arolsen.md)
- [Internet Archive](recipes/archive-org.md)

## Subscription sources

Commercial platforms — newspapers.com, Geneanet, MyHeritage, FindMyPast, and their peers — have **no
recipe yet**. Until one exists, treat them as `subscription` under
[browser handoff](browser-handoff.md): the user searches inside their own session and returns fields,
and an unreachable paywalled search is recorded as `SUBSCRIPTION-REQUIRED`, never `ONLINE-EXHAUSTED`.

Two rules apply to them now, recipe or not:

1. **Classify the surface, not the site.** Record image, index entry, and user-submitted tree are
   three different evidence layers on one platform. See
   [evidence rules](evidence-rules.md#commercial-aggregator-surfaces).
2. **Never automate them.** These hosts refuse automated clients, and that refusal is respected
   rather than routed around.

Without a recipe there is no verified bounded query set for these sources, so a search on them cannot
be registered in the do-not-re-grind registry as exhausted. Record what you ran and what you found;
do not claim coverage the recipe layer cannot bound.

## Known sources without a recipe

Listed so you know they exist, **not** enabled. None has a bounded query set, a `default_action`, or a
verification path, so none can be driven by this workflow — they are manual work you do yourself, in
your own session, and cite by hand.

**Commercial platforms — no recipe planned.** An ordinary request to these hosts is refused
(`HTTP 403`), and their own terms govern what any account holder may do. Treat the refusal as the
answer: do not fetch, crawl, script, or route around it.

| Source | Typical surfaces |
| --- | --- |
| newspapers.com | page images, OCR text, clippings |
| Geneanet | member trees, indexed civil records, premium library |
| MyHeritage | record matches, indexed collections, member trees |
| FindMyPast | transcriptions, record images |
| Ancestry | indexed collections, member trees |

**Free or public, recipe warranted but not yet written.** These carry no automated-access refusal
and are legitimate recipe candidates; they simply have not been verified and bounded yet.

| Source | Access shape |
| --- | --- |
| FamilySearch | free, account required — `gated`, not `subscription` |
| US National Archives census releases | public |
| Archives nationales d'outre-mer (ANOM) | public |
| FindAGrave | public, user-contributed |
| WikiTree | public, user-contributed |
| University and institutional repositories | public, varies by holder |
| Regional newspaper obituary archives | varies; often paywalled |

Two of those are user-contributed trees. FindAGrave and WikiTree entries are `derivative` under
[evidence rules](evidence-rules.md#commercial-aggregator-surfaces) no matter how well sourced they
look, and cannot support a `primary` claim.
