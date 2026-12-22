---
name: Internet Archive
last_verified: 2026-07-18
access_class: public
default_action: bounded-documented-search
official_urls:
  - https://archive.org/developers/index-apis.html
  - https://archive.org/developers/internetarchive/cli.html
  - https://archive.org/about/terms.php
---

# Internet Archive

Use only a **documented API** or **documented CLI** for bounded, rate-aware discovery and retrieval of Internet Archive items.

This default class describes the frontmatter action, not the whole site.

## Safe bounded steps

1. Run one focused documented search with a single page of at most 20 results; add at most two narrower query variants.
2. Inspect metadata for no more than five plausible item identifiers before selecting files.
3. Download only the smallest file needed for verification. Send the required descriptive user agent, space requests, and honor `429` plus `Retry-After`.
4. Stop after the bounded set and log queries, identifiers, result counts, retries, and files inspected.

## Capture

- Capture the item identifier, title, creator, date, collection, file name and format, page or image locator, stable URL, and access date.
- Capture uploader-supplied source and rights fields without treating them as independently verified.
- Record the item's access restrictions and **item-level rights** before reuse or publication.

## Evidence limitations

- Search metadata and OCR can be incomplete or wrong; verify claims against the scanned page or original source.
- Internet Archive does not grant rights merely by hosting an item. Rights and access can differ by item and file.
- A bounded search miss covers only the recorded query and result window, not all Internet Archive holdings.

## Handoff or wall

For a login- or borrow-restricted item, return `GATED` with the item identifier and let the user act in the official interface; never collect credentials, cookies, profiles, or tokens. A `429` is a retry wall, not exhaustion. Use `ONLINE-EXHAUSTED` only for the explicit bounded query set after compliant retries, and never bypass access controls.

```yaml
site: https://archive.org/developers/index-apis.html
identifiers:
  - search query and page/rows
  - item identifier/file/page locator
access_class: public
user_action: Open the cited item in the official interface if its file is gated or rights need review.
```
