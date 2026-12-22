# Browser handoff and walls

Use this ladder for each bounded source action:

**public fetch/API → ordinary browser → interactive authenticated/consent handoff → honest wall**

Stop at the first safe level that works. Prefer a documented public API or normal page fetch. Use an ordinary browser for client-rendered pages. If authentication or sensitive-data consent is required, give the user the official URL, identifiers, fields to enter, and fields to return.

Never request, collect, store, extract, or replay credentials, cookies, browser profiles, session tokens, authentication headers, or secret material. Never copy a user's browser state or provide bot-evasion instructions.

## Access classes

Classify a specific pointer/action, not an entire site:

- `public`: fetchable without user interaction or secrets;
- `interactive`: ordinary user-driven search or navigation is required;
- `gated`: authentication, account access, or consent is required;
- `subscription`: a commercial account the **user already holds** is required to see the evidence;
- `offline`: an archive visit, mail request, or other offline action is required;
- `tooling-gated`: the online action is known, but current tools cannot complete it safely.

`subscription` is deliberately separate from `gated`. `gated` means the user can act now — sign in,
or accept a consent declaration. `subscription` means the evidence sits behind a commercial paywall,
and whether the user can act at all depends on an account and a payment state the workflow must never
inspect, assume, or ask about beyond "do you have access to this source right now?"

Return `{site, identifiers, access_class, user_action}`. Ask the user to return the record image, transcription, stable URL, repository identifiers, and any displayed rights or citation data—not session state.

## Subscription sources

Commercial genealogy platforms are `subscription` and `interactive` together: the user runs every
search inside their own authenticated session and returns fields.

- **Never fetch, crawl, or automate them.** These hosts actively refuse automated clients — an
  ordinary request to their public terms pages returns `403`. Treat that refusal as an answer, not
  an obstacle. Do not route around it with a browser profile, a bypass tool, or a header change.
- **Never assume the account exists.** Absence of a subscription is a legitimate, permanent wall for
  that source, not a failure to work around.
- **Distinguish the surface, not just the site.** One platform commonly serves three different
  evidence layers — a record image, a transcription or index entry, and a user-submitted family
  tree. They are not interchangeable, and the tree is never primary evidence.

## Honest wall verdicts

- `ONLINE-EXHAUSTED`: the documented online scope and planned variants were successfully searched with no result.
- `OFFLINE-ONLY`: the next identified evidence is offline.
- `GATED`: the next identified action requires user authentication or consent.
- `SUBSCRIPTION-REQUIRED`: the evidence is behind a commercial paywall the user does not currently have access to.
- `TOOLING-GATED`: access failed because of current tooling, rendering, or automation constraints.

A challenge page, HTTP block, missing browser capability, or login prompt is not `ONLINE-EXHAUSTED`. Preserve the attempted URL, identifiers, timestamp, failure, and next user action.

`SUBSCRIPTION-REQUIRED` exists so the do-not-re-grind registry can tell **"searched, found nothing"**
from **"never searched."** Recording an unrunnable paywalled search as `ONLINE-EXHAUSTED` is the worst
available error: it retires a search that was never performed, and no later wave will retry it. If
the user's access changes, every `SUBSCRIPTION-REQUIRED` wall becomes a live lead again.
