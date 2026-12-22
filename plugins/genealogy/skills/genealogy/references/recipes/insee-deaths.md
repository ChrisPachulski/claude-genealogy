---
name: INSEE death files
last_verified: 2026-07-18
access_class: public
default_action: query-public-death-resources
official_urls:
  - https://www.insee.fr/fr/information/4190491
  - https://www.insee.fr/fr/information/4769950
  - https://www.data.gouv.fr/datasets/fichier-des-personnes-decedees
  - https://www.data.gouv.fr/api/1/datasets/fichier-des-personnes-decedees/
---

# INSEE death files

The official INSEE files and the data.gouv API/catalog are public resources for recorded deaths since 1970.

This default class describes the frontmatter action, not the whole site.

## Safe bounded steps

1. Establish a candidate's full name, birth date or year, birthplace, and plausible death period before querying.
2. Use the public data.gouv API or dataset page only to enumerate current official resources; select the smallest relevant monthly, annual, or decennial files.
3. Check the exact identity tuple and at most two normalized name variants in the relevant files.
4. Before any third-party redistribution or publication, retrieve INSEE's current opposition-to-redistribution exclusion list from its official guidance and exclude every listed death.
5. Stop after the defined files and variants. Record their publication dates, coverage, resource identifiers, and results.

## Capture

- Capture surname, forenames, sex, birth date and place, death date and place, act number, source file, resource URL or ID, and access date.
- Record normalization choices and enough fields to distinguish namesakes.
- Record the version and access date of the opposition-to-redistribution exclusion list when preparing public output.
- Preserve a no-match only as a bounded negative tied to named files and versions.

## Evidence limitations

- Monthly files reflect when INSEE received and processed a death; delayed reports, omissions, and errors are possible.
- A match still requires identity resolution. A missing match is not evidence that a person is alive.
- These resources **must not certify life status** and must not be used to make that claim.
- Public availability does not cancel redistribution objections. Third-party redistribution or publication must apply INSEE's current opposition-to-redistribution exclusion list and honor direct objections.

## Handoff or wall

A confirmed row supports a death finding, subject to identity checks. After all named files and variants are checked, `ONLINE-EXHAUSTED` may describe only that exact online scope; it still must not certify life status. If the public resource endpoint fails, return `TOOLING-GATED` with its resource ID rather than infer a negative.

```yaml
site: https://www.data.gouv.fr/datasets/fichier-des-personnes-decedees
identifiers:
  - dataset/resource ID and file period
  - person/birth tuple and name variants
access_class: public
user_action: Provide a narrower identity tuple if multiple rows remain plausible.
```
